param([ValidateSet('init','owner','writer','verify')][string]$Role)
$ErrorActionPreference = 'Stop'
$root = 'C:\ProgramData\FanrenAudio'
$admin = @('S-1-5-18','S-1-5-32-544')
function Test-Protection($path,$allowed) {
    $item = Get-Item -LiteralPath $path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'reparse' }
    $a = Get-Acl -LiteralPath $path
    if ($allowed -notcontains $a.GetOwner([Security.Principal.SecurityIdentifier]).Value) { throw 'owner' }
    foreach ($rule in $a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -eq 'Allow' -and
            ($rule.FileSystemRights.value__ -band 0x500d0156) -and
            $allowed -notcontains $rule.IdentityReference.Value) { throw 'unexpected write access' }
    }
}
Test-Protection $root $admin
$config = Join-Path $root 'principals.json'
Test-Protection $config $admin
$principals = Get-Content -Raw -LiteralPath $config | ConvertFrom-Json
$owner = [string]$principals.owner
$writer = [string]$principals.writer
if ($owner -notmatch '^S-1-5-[0-9-]+$' -or $writer -notmatch '^S-1-5-[0-9-]+$' -or
    $writer -eq $owner -or $admin -contains $owner -or $admin -contains $writer) { throw 'missing principals' }
$me = [Security.Principal.WindowsIdentity]::GetCurrent()
if ($Role -in 'owner','writer') {
    if ($me.User.Value -ne (Get-Variable -Name $Role -ValueOnly) -or
        ($me.Groups.Value -contains 'S-1-5-32-544')) { throw 'wrong runtime' }
}
if ($Role -eq 'init' -and -not ([Security.Principal.WindowsPrincipal]::new($me)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'admin required' }
Test-Protection $PSScriptRoot $admin
foreach ($entry in Get-ChildItem -Force -LiteralPath $PSScriptRoot) { Test-Protection $entry.FullName $admin }
Test-Protection (Join-Path $root 'active.json') $admin
Test-Protection (Join-Path $root 'tasks') $admin
$issue = (Get-Content -Raw -LiteralPath (Join-Path $root 'active.json') | ConvertFrom-Json).issue
if ($issue -notmatch '^[0-9a-f-]{36}$') { throw 'invalid task' }
$root = Join-Path (Join-Path $root 'tasks') $issue
Test-Protection $root $admin
Test-Protection (Join-Path $root 'contract.json') $admin
foreach ($name in 'work','inputs','owner') {
    $allowed = switch ($name) { 'work' { $admin + $owner + $writer } 'owner' { $admin + $owner } default { $admin } }
    $p = Join-Path $root $name
    Test-Protection $p $allowed
    foreach ($entry in Get-ChildItem -Force -LiteralPath $p -Recurse) { Test-Protection $entry.FullName $allowed }
}
if ($Role -ne 'init') {
    foreach ($name in 'once','anchor') { Test-Protection (Join-Path $root $name) $admin }
}
