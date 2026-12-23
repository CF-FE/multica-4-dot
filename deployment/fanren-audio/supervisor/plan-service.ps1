# Existing service only. Staging never starts it. The original operator retains all lifecycle writes.
param([ValidateSet('Read','Stage','Arm','Observe','Finish','Rollback')][string]$Action='Read',
      [string]$Run,[string]$Window,[string]$Proof,[long]$Until,[int]$Session=-1)
$ErrorActionPreference='Stop'
$name='Multica179Supervisor'
$dir="$env:ProgramFiles\$name"
$key='01a29c96-2588-7175-ab78-545976a11ce4'
$old="$dir\RoleService-b66ec664.exe"
$prior="$dir\Plan179-8088ff56.exe"
$new="$dir\Plan179-25a535b0.exe"
$pin='25a535b0e419628449fda3014d12bd9b20e53787d9ca341ba37dfed9d3ad39cd'
$ld='C:\ProgramData\Multica179Ledger\clou179-1201'
$sc="$env:windir\System32\sc.exe"
function Inspect-179 {
    $s=Get-CimInstance Win32_Service -Filter "Name='Multica179Supervisor'"
    if ($s.StartName -ne "NT SERVICE\$name" -or $s.PathName -notin @(('"'+$old+'"'),('"'+$prior+'"'),('"'+$new+'"'))) {throw 'service changed'}
    $s
}
function Stop-179 {
    $null=Inspect-179
    & $sc config $name 'start=' disabled | Out-Null
    if ($LASTEXITCODE) {throw 'mode change failed'}
    if ((Inspect-179).State -ne 'Stopped') {Stop-Service $name}
    $v=Inspect-179
    if ($v.StartMode -ne 'Disabled' -or $v.State -ne 'Stopped' -or $v.ProcessId) {throw 'stop not confirmed'}
}
function Check-179($file,$hash) {
    if (((Get-Item -Force -LiteralPath $file).Attributes -band 1024) -or (Get-FileHash -LiteralPath $file).Hash -ne $hash) {throw 'wrong file'}
}
function Set-179($file) {
    $s=Inspect-179
    if ($s.State -ne 'Stopped' -or $s.StartMode -ne 'Disabled') {throw 'not disabled'}
    $path='"'+$file+'"'
    $r=Invoke-CimMethod -InputObject $s -MethodName Change -Arguments @{PathName=$path}
    if ($r.ReturnValue -ne 0 -or (Inspect-179).PathName -ne $path) {throw 'switch failed'}
}
function Write-179($path,$line) {
    $f=[IO.File]::Open($path,'CreateNew','Write','None')
    try {$b=[Text.Encoding]::ASCII.GetBytes($line);$f.Write($b,0,$b.Length);$f.Flush($true)} finally {$f.Dispose()}
}
if ($env:COMPUTERNAME -ne 'DESKTOP-URC4GN2') {throw 'foreign host'}
if ($Action -in @('Finish','Rollback')) {Stop-179}
Check-179 $old '021196b316eb89ee25c824e51cb3383b2d5b2f327c4c429d18ac811282d3cc19'
if ($Action -eq 'Rollback') {Set-179 $old}
Check-179 "$dir\dispatch.cer" 'ddf3768a31edcd2308c02390cb77398f513dfee85b8afcff886fb2ebbf8bf8f5'
Check-179 "$ld\workspace.json" '54d1aa72762e95cf919b86e1c4cac3f97349e976f5b5d789bd34fd8036de140d'
if (!(Test-Path -PathType Leaf "$ld\stop-new") -or (Test-Path "$ld\first-claim.pending.json")) {throw 'baseline changed'}
$state=Inspect-179
if ($Action -in @('Stage','Arm','Observe') -and [DateTimeOffset]::UtcNow -ge [DateTimeOffset]::Parse('2027-01-03T03:41:00Z')) {throw 'expired'}
if ($Action -eq 'Stage') {
    if ($state.PathName -ne ('"'+$prior+'"') -or $state.State -ne 'Stopped' -or $state.StartMode -ne 'Disabled') {throw 'wrong baseline'}
    Check-179 $prior '8088ff56a4d86f5da43eee710bb7434d9719589dc9e387a8e1a8318065f97785'
    Check-179 "$PSScriptRoot\Plan179.exe" $pin
    if (!(Test-Path $new)) {[IO.File]::Copy("$PSScriptRoot\Plan179.exe",$new,$false)}
    Check-179 $new $pin
    try {Set-179 $new} catch {Set-179 $old;throw}
}
if ((Inspect-179).PathName -eq ('"'+$new+'"')) {Check-179 $new $pin}
if ($Action -in @('Arm','Observe')) {
    if ($state.PathName -ne ('"'+$new+'"') -or $Run -cne ([guid]$Run).ToString() -or $state.StartMode -ne 'Disabled') {throw 'wrong Run or service'}
    if ($Action -eq 'Arm') {
        if ($state.State -ne 'Stopped') {throw 'already started'}
        Write-179 "$dir\$key.run" $Run
        try {
            & $sc config $name 'start=' demand | Out-Null
            if ($LASTEXITCODE) {throw 'mode failed'}
            Start-Service $name
            & $sc config $name 'start=' disabled | Out-Null
            if ($LASTEXITCODE) {throw 'disable failed'}
            $s=Inspect-179
            $proc=Get-CimInstance Win32_Process -Filter ("ProcessId="+$s.ProcessId)
            if ($s.State -ne 'Running' -or $s.StartMode -ne 'Disabled' -or
                (Invoke-CimMethod -InputObject $proc -MethodName GetOwnerSid).Sid -ne 'S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911') {throw 'wrong token'}
        } catch {Stop-179;throw}
    } else {
        if ($state.State -ne 'Running' -or [IO.File]::ReadAllText("$dir\$key.run") -cne $Run -or
            $Window -cne ([guid]$Window).ToString() -or $Session -lt 0 -or $Proof -cnotmatch '^[a-f0-9]{64}$') {throw 'wrong window'}
        Write-179 "$dir\$key.window" "$Run $Session $Window $Proof $Until"
    }
}
Inspect-179 | Select-Object State,StartMode,ProcessId,PathName,ExitCode | ConvertTo-Json -Compress
