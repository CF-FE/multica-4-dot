# Run from the staged private venv root after checking both DSH entry points are idle.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$MulticaHash, [Parameter(Mandatory)][string]$SshHash)
$ErrorActionPreference = 'Stop'
$homeDir = Join-Path $env:USERPROFILE '.multica'
$dsh = Join-Path $homeDir 'integrations\dsh'
$release = Join-Path $dsh 'python-tempfile-v1'
if ($PSScriptRoot -ne $release) { throw 'Wrong DSH Python release root' }
$exe = Join-Path $release 'Scripts\python.exe'
$package = Join-Path $dsh 'ssh-cli-0.3.0-rc.2\node_modules\@deepseek-ai\dsh-sandbox-windows-acl\lib\index.js'
$launchers = @{
    (Join-Path $dsh 'dsh-multica-workspace.cmd') = $MulticaHash
    (Join-Path $homeDir 'bin\dsh-ssh.cmd') = $SshHash
}
$site = Join-Path $release 'Lib\site-packages\sitecustomize.py'
if ((Get-FileHash $site).Hash -ne (Get-FileHash "$release\dsh_tempfile.py").Hash) { throw 'Adapter mismatch' }
& $exe -IB -c "import sys,sitecustomize,tempfile,os; assert sys.version_info[:2]==(3,11) and tempfile._os is os; print(sitecustomize.__file__)"
if ($LASTEXITCODE) { throw 'Host isolation failed' }
& "$dsh\ssh-cli-0.3.0-rc.2\node.exe" "$release\check.cjs" $package $exe
if ($LASTEXITCODE) { throw 'DSH sandbox check failed' }
$backup = Join-Path $dsh ('backups\tempfile-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $backup | Out-Null
Write-Output "Backup: $backup"
$done = @()
try {
    foreach ($cmd in $launchers.Keys) {
        $old = Join-Path $backup (Split-Path $cmd -Leaf)
        $next = "$cmd.tempfile-next"
        $bytes = [IO.File]::ReadAllBytes($cmd)
        $source = [Text.Encoding]::ASCII.GetString($bytes)
        if ($source.Contains('MULTICA_DSH_PYTHON') -or ($bytes -gt 127).Count -or (Test-Path $next)) {
            throw "Unexpected launcher: $cmd"
        }
        $anchor = 'setlocal DisableDelayedExpansion'
        if (($source.Split([string[]]@($anchor),[StringSplitOptions]::None)).Length -ne 2) { throw 'Missing or ambiguous anchor' }
        $insert = @(
            $anchor,
            ('set "MULTICA_DSH_PYTHON=' + $exe + '"'),
            ('if not defined VIRTUAL_ENV if not defined CONDA_PREFIX set "PATH=' + $release + '\Scripts;%PATH%"')
        ) -join "`r`n"
        [IO.File]::WriteAllText($next, $source.Replace($anchor, $insert), [Text.Encoding]::ASCII)
        if ((Get-FileHash $cmd).Hash -ne $launchers[$cmd]) { throw "Launcher drift: $cmd" }
        [IO.File]::Replace($next, $cmd, $old)
        $done += $cmd
        if ((Get-FileHash $old).Hash -ne $launchers[$cmd]) { throw 'Backup drift' }
        Get-FileHash $cmd | Select-Object Hash,Path
    }
} catch {
    foreach ($cmd in $done) { Copy-Item (Join-Path $backup (Split-Path $cmd -Leaf)) $cmd -Force }
    throw
}
