# One maintenance attempt. No production files except read-only checks of the installed service binary.
param([Parameter(Mandatory)][ValidateSet('Inspect','Run','Watch','Restore')][string]$Action,
      [string]$ScriptPin)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$name='Multica179Supervisor'
$sid='S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911'
$old="C:\Program Files\$name\Plan179-25a535b0.exe"
$oldPin='25a535b0e419628449fda3014d12bd9b20e53787d9ca341ba37dfed9d3ad39cd'
$dir='C:\Program Files\T001IsolationV2'
$root='C:\ProgramData\T001IsolationV2'
$proof="$root\proof"
$binary="$dir\Isolation179.exe"
$pin='4091544fd1ae1f1fda5835ceba47ca82c77937ae5b80f22b43800a7cc7ae974f'
$build='C:\Program Files\T001Build-aadc6e1c8ae2b53f'
$script="$build\isolation-test.ps1"
$ps="$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
if ($env:COMPUTERNAME -ne 'DESKTOP-URC4GN2' -or ![Environment]::Is64BitProcess) {throw 'wrong host'}
$id=[Security.Principal.WindowsIdentity]::GetCurrent()
if ($id.Name -ine "$env:COMPUTERNAME\admin" -or !([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {throw 'maintenance identity required'}
function Assert-Pin($path,$expected) {
    if (((Get-Item -LiteralPath $path -Force).Attributes -band 1024) -or
        (Get-FileHash -LiteralPath $path).Hash -ne $expected) {throw "wrong pin $path"}
}
function Read-179 {
    $s=Get-CimInstance Win32_Service -Filter "Name='Multica179Supervisor'"
    if (!$s -or $s.StartName -ne "NT SERVICE\$name" -or $s.PathName -notin @(('"'+$old+'"'),('"'+$binary+'"'))) {throw 'registration changed'}
    $s
}
function Assert-Original {
    $s=Read-179
    Assert-Pin $old $oldPin
    if ($s.State -ne 'Stopped' -or $s.ProcessId -ne 0 -or $s.StartMode -ne 'Disabled' -or $s.PathName -ne ('"'+$old+'"')) {throw 'not at baseline'}
}
function Write-New($path,$value) {
    $file=[IO.File]::Open($path,'CreateNew','Write','None')
    try {$bytes=[Text.Encoding]::ASCII.GetBytes($value);$file.Write($bytes,0,$bytes.Length);$file.Flush($true)}
    finally {$file.Dispose()}
}
function Read-Text($path) { [IO.File]::ReadAllText($path,[Text.Encoding]::ASCII) }
function Get-Digest($text) {
    $hash=[Security.Cryptography.SHA256]::Create()
    try { [BitConverter]::ToString($hash.ComputeHash([Text.Encoding]::ASCII.GetBytes($text))).Replace('-','').ToLowerInvariant() }
    finally {$hash.Dispose()}
}
function Change-179($state,$arguments) {
    $r=Invoke-CimMethod -InputObject $state -MethodName Change -Arguments $arguments
    if ($r.ReturnValue -ne 0) {throw "SCM change failed $($r.ReturnValue)"}
}
function Restore-179 {
    $s=Read-179
    if ($s.PathName -eq ('"'+$binary+'"')) {
        if ((Read-Text "$dir\attempt") -cne $pin) {throw 'foreign attempt'}
        if ($s.StartMode -ne 'Disabled') {Change-179 $s @{StartMode='Disabled'}}
        if ((Read-179).State -ne 'Stopped') {Stop-Service -Name $name -ErrorAction Stop}
        $s=Read-179
        if ($s.State -ne 'Stopped' -or $s.ProcessId -ne 0 -or $s.StartMode -ne 'Disabled' -or $s.PathName -ne ('"'+$binary+'"')) {throw 'test not stopped'}
        Assert-Pin $old $oldPin
        Change-179 $s @{PathName=('"'+$old+'"')}
    }
    Assert-Original
    if (Get-CimInstance Win32_Process -Filter "Name='Isolation179.exe'" | Where-Object {$_.ExecutablePath -eq $binary}) {throw 'test residual'}
}
function Read-Descriptor($path) {
    $item=Get-Item -LiteralPath $path -Force
    if (($item.Attributes -band 1024) -or $item.LinkType) {throw "linked item $path"}
    (Get-Acl -LiteralPath $path).GetSecurityDescriptorSddlForm([Security.AccessControl.AccessControlSections]'Owner,Access')
}
function Assert-Directory($path,$descriptor,$entries) {
    if ((Read-Descriptor $path) -cne $descriptor) {throw "directory ACL $path"}
    $names=@(Get-ChildItem -Force -LiteralPath $path | Select-Object -ExpandProperty Name | Sort-Object)
    if (($names -join '|') -cne $entries) {throw "unexpected contents $path"}
}
function Test-MockDescriptor([string]$actual) {
    $rules="(A;;FA;;;SY)(A;;FA;;;BA)(A;;0x12019f;;;$sid)"
    return ($actual -ceq "O:BAD:P$rules" -or $actual -ceq "O:BAD:PAI$rules")
}
function Assert-Mock($path) {
    if (!(Test-MockDescriptor (Read-Descriptor $path))) {throw 'mock ACL'}
    Assert-Pin $path 'f4c36cf16fdc46c1853018e13c43a69be0dfcafddd5cc1f1c9b30b75e1ddf5aa'
}
function Wait-File($path,$seconds) {
    $timer=[Diagnostics.Stopwatch]::StartNew()
    while (!(Test-Path -LiteralPath $path)) {
        if (Test-Path -LiteralPath "$proof\failed") {throw (Read-Text "$proof\failed")}
        if ($timer.Elapsed.TotalSeconds -ge $seconds) {throw "timeout $path"}
        Start-Sleep -Milliseconds 100
    }
    Start-Sleep -Milliseconds 100
}
if ($PSCommandPath -ine $script -or $ScriptPin -notmatch '^[a-f0-9]{64}$') {throw 'unreviewed runner'}
Assert-Pin $script $ScriptPin
if ($Action -eq 'Restore') {Restore-179;return}
if ($Action -eq 'Watch') {
    Assert-Original
    if ((Read-Text "$dir\attempt") -cne $pin) {throw 'wrong test'}
    $timer=[Diagnostics.Stopwatch]::StartNew()
    Write-New "$dir\ready" ([string]$PID)
    while ($timer.Elapsed.TotalSeconds -lt 80) {
        if (Test-Path -LiteralPath "$dir\restored") {Assert-Original;Write-New "$dir\watch-ok" $pin;return}
        Start-Sleep -Milliseconds 250
    }
    Restore-179
    Write-New "$dir\watch-restored" $pin
    return
}
Assert-Original
Assert-Pin "$build\Isolation179.exe" $pin
Assert-Pin "$build\Isolation179.cs" 'aadc6e1c8ae2b53f9622f666fcbdb0697b564e32b9665f36ff4ed307ee2fb179'
Assert-Pin "$build\CountProbe.exe" '96ae50a375c73c5cf7e5d44eb181b575ccabfc1830c7925dfa5f19e8035dbbb1'
if ([datetime]::UtcNow -ge [datetimeoffset]::Parse('2027-01-03T03:41:00Z').UtcDateTime) {throw 'expired'}
$admins='(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)'
$rx="O:BAD:P(A;OICI;0x1200a9;;;RC)$admins(A;OICI;0x1200a9;;;$sid)"
$inherited="O:BAD:(A;ID;0x1200a9;;;RC)(A;ID;FA;;;SY)(A;ID;FA;;;BA)(A;ID;0x1200a9;;;$sid)"
if ((Test-Path $dir) -or (Test-Path $root)) {throw 'not a fresh V2 test'}
if (Get-CimInstance Win32_Process -Filter "Name='Isolation179.exe' OR (Name='powershell.exe' AND CommandLine LIKE '%T001Build-aadc6e1c8ae2b53f% -Action Watch %')") {throw 'existing test process'}
$acl=New-Object Security.AccessControl.FileSecurity
$acl.SetSecurityDescriptorSddlForm("O:BAG:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;0x12019f;;;$sid)")
if ($Action -eq 'Inspect') {
    $p=$acl.GetSecurityDescriptorSddlForm([Security.AccessControl.AccessControlSections]'Owner,Access')
    if (!(Test-MockDescriptor $p) -or !(Test-MockDescriptor ($p.Replace('D:P','D:PAI'))) -or
        (Test-MockDescriptor ($p.Replace('D:P','D:'))) -or (Test-MockDescriptor ($p+'(A;;FR;;;BU)')) -or
        (Test-MockDescriptor ($p.Replace('0x12019f','0x1201bf')))) {throw 'mock descriptor controls'}
    'ready for review only';return
}
function New-TestFolder($path,$descriptor) {
    if (Test-Path -LiteralPath $path) {throw 'existing path'}
    $permissions=New-Object Security.AccessControl.DirectorySecurity
    $permissions.SetSecurityDescriptorSddlForm("O:BAG:BA"+$descriptor.Substring(4))
    $null=[IO.Directory]::CreateDirectory($path,$permissions)
    Assert-Directory $path $descriptor ''
}
New-TestFolder $dir $rx
New-TestFolder $root $rx
New-TestFolder $proof "O:BAD:P$admins(A;OICI;0x1301bf;;;$sid)"
New-TestFolder "$root\out" "O:BAD:P(A;OICI;0x1301bf;;;RC)$admins(A;OICI;0x1301bf;;;$sid)"
[IO.File]::Copy("$build\Isolation179.exe",$binary,$false)
Write-New "$root\input.txt" 'T001_000_089.synthetic.noaudio.v1'
foreach ($file in 'ledger.mock','credential.mock') {
    $path="$root\$file"
    Write-New $path 'synthetic-ignored'
    [IO.File]::SetAccessControl($path,$acl)
    Assert-Mock $path
}
Assert-Directory $dir $rx 'Isolation179.exe'
Assert-Directory $root $rx 'credential.mock|input.txt|ledger.mock|out|proof'
if ((Read-Descriptor $binary) -cne $inherited -or (Read-Descriptor "$root\input.txt") -cne $inherited) {throw 'inherited ACL'}
Assert-Pin $binary $pin
Assert-Pin "$root\input.txt" '3eb174f567748a616195628299e15f6cd9c89cb4bb415aeba9b9b8353783c3ee'
Write-New "$dir\attempt" $pin
# Separate local watchdog survives loss of the maintenance transport. No task or new service.
$cmd='"'+$ps+'" -NoProfile -NonInteractive -File "'+$script+'" -Action Watch -ScriptPin '+$ScriptPin
$guard=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$cmd}
if ($guard.ReturnValue -ne 0) {throw 'watchdog unavailable'}
Wait-File "$dir\ready" 8
$watch=Get-Process -Id $guard.ProcessId
if ((Read-Text "$dir\ready") -ne [string]$guard.ProcessId -or $watch.Path -ine $ps -or $watch.HasExited) {throw 'wrong watchdog'}
try {
    Assert-Original
    Assert-Pin $binary $pin
    Change-179 (Read-179) @{PathName=('"'+$binary+'"');StartMode='Manual'}
    $s=Read-179
    if ($s.PathName -ne ('"'+$binary+'"') -or $s.StartMode -ne 'Manual' -or $s.ProcessId -or $watch.HasExited) {throw 'wrong staged test'}
    Start-Service -Name $name -ErrorAction Stop
    Change-179 (Read-179) @{StartMode='Disabled'}
    $s=Read-179
    if ($s.State -ne 'Running' -or !$s.ProcessId -or $s.PathName -ne ('"'+$binary+'"') -or $s.StartMode -ne 'Disabled') {throw 'test not running'}
    Wait-File "$proof\challenge" 19
    $challenge=Read-Text "$proof\challenge"
    if ($challenge -cnotmatch '^([a-f0-9]{32}) ([1-9][0-9]*) ([1-9][0-9]*) ([a-f0-9]{64}) ([a-f0-9]{64})$') {throw 'bad challenge'}
    $nonce=$Matches[1];$childId=[uint32]$Matches[2];$threadId=[uint32]$Matches[3]
    if ($Matches[4] -cne (Get-Digest 'T001_000_089.synthetic.noaudio.v1') -or $Matches[5] -cne $pin) {throw 'wrong binding'}
    $child=Get-CimInstance Win32_Process -Filter "ProcessId=$childId"
    if ($child.ParentProcessId -ne $s.ProcessId -or $child.ExecutablePath -ine $binary -or $child.SessionId -ne 0 -or
        (Invoke-CimMethod -InputObject $child -MethodName GetOwnerSid).Sid -ne $sid) {throw 'unverified test child'}
    $threads=@((Get-Process -Id $childId).Threads | Where-Object {$_.Id -eq $threadId})
    if ($threads.Count -ne 1 -or $threads[0].ThreadState -ne 'Wait' -or $threads[0].WaitReason -ne 'Suspended') {throw 'not suspended'}
    foreach ($mode in 'deny','disconnect') {
        $line=Read-Text "$proof\$mode.ok"
        $suffix=if ($mode -eq 'deny') {' exit=61 active=0'} else {' single_process_exited'}
        if (!$line.EndsWith($suffix) -or !$line.Contains($pin)) {throw 'control did not drain'}
    }
    if ((Test-Path "$root\out\$nonce.entered") -or $watch.HasExited) {throw 'early execution'}
    Write-New "$dir\pending" ('permit '+(Get-Digest $challenge))
    [IO.File]::Move("$dir\pending","$dir\permit")
    Wait-File "$proof\done" 12
    if ((Read-Text "$proof\done") -cne $pin -or (Read-Text "$proof\permit.ok") -cne "$challenge exit=0 active=0") {throw 'incomplete success'}
    foreach ($file in 'ledger.mock','credential.mock') {
        if ((Read-Text "$root\$file") -cne 'synthetic-ignored') {throw 'mock changed'}
    }
} finally {
    Restore-179
    Write-New "$dir\restored" $pin
    Wait-File "$dir\watch-ok" 6
    Assert-Original
}
[ordered]@{result='isolated';challenge=$challenge;deny=(Read-Text "$proof\deny.ok");disconnect=(Read-Text "$proof\disconnect.ok");permit=(Read-Text "$proof\permit.ok");restored=$true}|ConvertTo-Json -Compress
