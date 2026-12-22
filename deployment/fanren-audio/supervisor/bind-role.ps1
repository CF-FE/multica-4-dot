# The installed service is the only listener. No new service, users or port.
param([Parameter(Mandatory)][ValidateSet('Bind','Disable','Rollback','Read')][string]$Action)
$ErrorActionPreference='Stop'
$name='Multica179Supervisor'
$sc="$env:windir\System32\sc.exe"
$root=Join-Path $env:ProgramFiles $name
$old="$root\VerifyService.exe"
$oldHash='761cfb00e2fed51b442bab954a217bf47b82ff1c5cd3ad09df53195475e74d33'
$package='role-179-b66ec664c036f886'
$source=Join-Path $HOME ".multica\integrations\$package"
$bin="$root\RoleService-b66ec664.exe"
$hash='021196b316eb89ee25c824e51cb3383b2d5b2f327c4c429d18ac811282d3cc19'
$cert="$root\dispatch.cer"
$certificateHash='ddf3768a31edcd2308c02390cb77398f513dfee85b8afcff886fb2ebbf8bf8f5'
function Check-File($File,$Pin) {
    if (((Get-Item -LiteralPath $File -Force).Attributes -band 1024) -or (Get-FileHash -LiteralPath $File).Hash -ne $Pin) { throw 'file drift' }
}
function Read-Current {
    $v=Get-CimInstance Win32_Service -Filter "Name='Multica179Supervisor'"
    if ($v.StartName -ne "NT SERVICE\$name" -or $v.PathName -notin @(('"'+$old+'"'), ('"'+$bin+'"'))) { throw 'service drift' }
    return $v
}
function Set-Mode($mode) {
    & $sc config $name 'start=' $mode | Out-Null
    if ($LASTEXITCODE) { throw 'service config failed' }
}
function Pin-Binary($path) {
    $v=Read-Current
    if ($v.State -ne 'Stopped' -or $v.StartMode -ne 'Disabled') {throw 'not disabled'}
    $r=Invoke-CimMethod -InputObject $v -MethodName Change -Arguments @{PathName=('"'+$path+'"')}
    if ($r.ReturnValue -ne 0 -or (Read-Current).PathName -ne ('"'+$path+'"')){throw 'binding failed'}
}
function Disable-Current {
    $v=Read-Current
    Set-Mode disabled
    if ($v.State -ne 'Stopped') {Stop-Service -Name $name}
    $v=Read-Current
    if ($v.State -ne 'Stopped' -or $v.StartMode -ne 'Disabled') {throw 'stop unconfirmed'}
}
Check-File $old $oldHash
$v=Read-Current
if ($Action -eq 'Bind') {
    if ($v.State -ne 'Stopped' -or $v.StartMode -ne 'Disabled' -or $v.PathName -ne ('"'+$old+'"') -or
        [datetime]::UtcNow -ge [DateTimeOffset]::Parse('2027-01-03T03:41:00Z').UtcDateTime) {throw 'inactive baseline required'}
    Check-File "$source.exe" $hash
    Check-File "$source\dispatch.cer" $certificateHash
    foreach ($pair in @(@("$source.exe",$bin),@("$source\dispatch.cer",$cert))) {
        if (!(Test-Path -LiteralPath $pair[1])) {[IO.File]::Copy($pair[0],$pair[1],$false)}
    }
    Check-File $bin $hash
    Check-File $cert $certificateHash
    try {
        Pin-Binary $bin
        Set-Mode demand
        Start-Service $name
        $v=Read-Current
        if ($v.State -ne 'Running' -or $v.PathName -ne ('"'+$bin+'"')) {throw 'wrong process'}
        $proc=Get-CimInstance Win32_Process -Filter ("ProcessId="+$v.ProcessId)
        $sid=(Invoke-CimMethod -InputObject $proc -MethodName GetOwnerSid).Sid
        if ($sid -ne 'S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911') {throw 'process owner mismatch'}
        # Keep existing service live for approved checks only; never auto-start.
        Set-Mode disabled
    } catch {
        Disable-Current
        Pin-Binary $old
        throw
    }
} elseif ($Action -in @('Disable','Rollback')) {
    Disable-Current
    if ($Action -eq 'Rollback') { Pin-Binary $old }
}
$v=Read-Current
if ($v.PathName -eq ('"'+$bin+'"')) {Check-File $bin $hash; Check-File $cert $certificateHash}
$v|Select-Object State,StartMode,ProcessId,StartName,PathName,ExitCode|ConvertTo-Json -Compress
