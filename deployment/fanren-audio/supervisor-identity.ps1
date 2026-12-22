# Read only. Inspect a nominated service and its private database location.
# Never traverse the old task workspace, inspect secrets or create a service.
param(
    [ValidatePattern('^[A-Za-z][A-Za-z0-9_-]{1,55}$')]
    [string] $Name = 'Multica179Supervisor'
)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramData $Name
$sidLine = & "$env:SystemRoot\System32\sc.exe" showsid $Name
if ($LASTEXITCODE -ne 0 -or ($sidLine -join ' ') -notmatch 'S-1-5-80(-\d+){5}') { throw 'Cannot resolve service SID' }
$sid = $Matches[0]
$svc = @(Get-CimInstance Win32_Service -Filter "Name='$Name'")
$daemons = @(Get-CimInstance Win32_Process -Filter "Name='multica.exe'" | Where-Object { $_.CommandLine -match 'daemon' })
$session = [Security.Principal.WindowsIdentity]::GetCurrent()
$shared = @($daemons | Where-Object {
    $owner = Invoke-CimMethod -InputObject $_ -MethodName GetOwnerSid
    if ($owner.ReturnValue -ne 0) { throw 'Unknown daemon owner' }
    $owner.Sid -eq $session.User.Value
})
function Get-SupervisorBoundary([string]$Path) {
    if (!(Test-Path -LiteralPath $Path)) { return 'absent' }
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected target' }
    $acl = Get-Acl -LiteralPath $Path
    $type = [Security.Principal.SecurityIdentifier]
    $owner = $acl.GetOwner($type).Value
    $rules = @($acl.GetAccessRules($true,$true,$type))
    $effective = @($rules | Where-Object { !($_.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly) })
    $unsafe = @($rules | Where-Object { $_.AccessControlType -eq 'Allow' -and $_.IdentityReference.Value -notin @($sid,'S-1-5-18') })
    $service = @($effective | Where-Object { $_.AccessControlType -eq 'Allow' -and $_.IdentityReference.Value -eq $sid -and ($_.FileSystemRights -band [Security.AccessControl.FileSystemRights]::Modify) -eq [Security.AccessControl.FileSystemRights]::Modify })
    if ($owner -notin @($sid,'S-1-5-18') -or $unsafe.Count -or !$service.Count) { return 'unconfirmed' }
    return 'restricted_acl_only'
}
$result = [ordered]@{
    name=$Name
    service_sid=$sid
    registered=($svc.Count -eq 1)
    service_account=($svc.Count -eq 1 -and $svc[0].StartName -eq "NT SERVICE\$Name")
    daemon_count=$daemons.Count
    same_login=$shared.Count
    directory=Get-SupervisorBoundary $root
    database=Get-SupervisorBoundary (Join-Path $root 'supervision.sqlite3')
    execution_permitted=$false
}
$result | ConvertTo-Json -Compress
