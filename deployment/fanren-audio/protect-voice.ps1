# Run on win-work as the existing host administrator. Default is inventory only.
[CmdletBinding()]
param([Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$Revision,
      [switch]$Apply)
$ErrorActionPreference = 'Stop'
$root = 'D:\fanren-workspace\audio-speed-runtime\role-readers'
$downloads = 'D:\fanren-work\_preparation\model-readiness-20261026\downloads'
$sections = [System.Security.AccessControl.AccessControlSections]::Access
$targets = [ordered]@{}
# Preserve existing reader access, remove inherited writes to role modules.
$targets[$root] = 'D:PAI(D;CI;DT;;;WD)(A;OICI;RC;;;OW)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)'
foreach ($model in 'base','custom_voice') {
    # Protect the weights and tokenizer together, including replacement files.
    $targets[(Join-Path $downloads $model)] = 'D:PAI(A;OICI;RC;;;OW)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)'
}
$packages = @(Get-ChildItem -LiteralPath $root -Force)
if ($packages.Count -ne 1 -or $packages[0].Name -ne $Revision -or !$packages[0].PSIsContainer) {
    throw 'Unexpected role package inventory'
}
$before = @()
foreach ($path in $targets.Keys) {
    for ($p = Get-Item -LiteralPath $path; $p; $p = $p.Parent) {
        if ($p.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Redirected $p" }
    }
    $top = Get-Acl -LiteralPath $path
    $old = $top.GetSecurityDescriptorSddlForm($sections)
    if ($top.AreAccessRulesProtected -and $old -ne $targets[$path]) { throw "Custom ACL: $path" }
    if (!$top.AreAccessRulesProtected -and @($top.Access | Where-Object { !$_.IsInherited }).Count) {
        throw "Explicit rules: $path"
    }
    $items = @(Get-ChildItem -Force -LiteralPath $path -Recurse)
    if ($path -ne $root -and @($items | Where-Object Name -eq model.safetensors).Count -ne 2) {
        throw "Unexpected model layout: $path"
    }
    foreach ($file in $items) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Redirected $file" }
        $acl = Get-Acl -LiteralPath $file.FullName
        if ($acl.AreAccessRulesProtected -or @($acl.Access | Where-Object { !$_.IsInherited }).Count) {
            throw "Custom child ACL: $file"
        }
        if (!$file.PSIsContainer -and (@(fsutil hardlink list $file.FullName).Count -ne 1 -or $LASTEXITCODE)) {
            throw "Check shared links: $file"
        }
    }
    $before += [pscustomobject]@{path=$path; original=$old; desired=$targets[$path]; descendants=$items.Count}
}
if (!$Apply) { $before | Select-Object path,descendants,@{n='sealed';e={$_.original -eq $_.desired}}; return }
if (!($before | Where-Object { $_.original -ne $_.desired })) { Write-Output 'Already protected'; return }
if (Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and $_.CommandLine -match 'audio_speed_|win_assembly|win_role|role-readers|qwen_int4_accept|production_worker|generate_custom_voice'
}) { throw 'Check active voice processes' }
$save = Join-Path $env:LOCALAPPDATA ("voice-acl-" + [guid]::NewGuid() + ".json")
$before | ConvertTo-Json | Set-Content -LiteralPath $save -Encoding UTF8
Write-Output $save
foreach ($entry in $before) {
    $acl = Get-Acl -LiteralPath $entry.path
    if ($acl.GetSecurityDescriptorSddlForm($sections) -ne $entry.original) { throw 'ACL changed' }
    if ($entry.original -eq $entry.desired) { continue }
    $acl.SetSecurityDescriptorSddlForm($entry.desired, $sections)
    Set-Acl -LiteralPath $entry.path -AclObject $acl
    if ((Get-Acl -LiteralPath $entry.path).GetSecurityDescriptorSddlForm($sections) -ne $entry.desired) {
        throw "Check applied ACL: $($entry.path)"
    }
}
