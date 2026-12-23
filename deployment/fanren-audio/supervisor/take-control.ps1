# One T001 invocation under the existing SCM account. Never start the old binary.
param([Parameter(Mandatory)][ValidateSet('Inspect','Run','Watch','Restore')][string]$Action,
      [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$ScriptPin,
      [string]$Run)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$name='Multica179Supervisor'
$sid='S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911'
$old="C:\Program Files\$name\Plan179-25a535b0.exe"
$oldPin='25a535b0e419628449fda3014d12bd9b20e53787d9ca341ba37dfed9d3ad39cd'

$manifest='1e482b4503e127e274e4f9a6a91894af9ae7cf7d2c5e498dcc794c7223b18498'
$dir="C:\Program Files\VoiceTake-$($manifest.Substring(0,16))"
$ps="$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$script="$dir\take-control.ps1"
$pin='7948f251e577f283440f6aa5ee2d0b7a7478e736637252ba9401c80833b1e126'
$binary="$dir\Take179.exe"
$ledger='C:\ProgramData\Multica179Ledger\clou179-1201'
$marker="$ledger\stop-new"
$stopPin='4b7afb0b2dba732aec743bb50ba376e0f3100fdcc917ba0cac6b0d53a7c11e36'
$held="$ledger\stop-new.held-$Run"
$out='C:\Users\admin\.multica\integrations\clou179-1201'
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
    if (Test-Path -LiteralPath $held) {
        Assert-Pin $held $stopPin
        [IO.File]::Move($held,$marker)
    }
    Assert-Pin $marker $stopPin
    $s=Read-179
    if ($s.PathName -eq ('"'+$binary+'"')) {
        if ((Read-Text "$dir\attempt") -cne $pin) {throw 'foreign attempt'}
        if ($s.StartMode -ne 'Disabled') {Change-179 $s @{StartMode='Disabled'}}
        $timer=[Diagnostics.Stopwatch]::StartNew()
        $requested=$false
        do {
            $s=Read-179
            if ($s.PathName -ne ('"'+$binary+'"') -or $s.StartMode -ne 'Disabled') {throw 'service changed during restore'}
            if ($s.State -eq 'Stopped' -and !$s.ProcessId) {break}
            if ($s.ProcessId -and (Test-Path "$dir\started") -and $s.ProcessId -ne [int](Read-Text "$dir\started")) {throw 'foreign service instance'}
            if ($timer.Elapsed.TotalSeconds -gt 20) {throw 'service drain timeout'}
            if (!$requested -and $timer.Elapsed.TotalSeconds -gt 4 -and $s.State -eq 'Running') {
                $requested=$true
                $result=Invoke-CimMethod -InputObject $s -MethodName StopService
                if ($result.ReturnValue -ne 0 -and (Read-179).State -notin @('Stop Pending','Stopped')) {throw "SCM stop $($result.ReturnValue)"}
            }
            Start-Sleep -Milliseconds 200
        } while ($true)
        if ($s.State -ne 'Stopped' -or $s.ProcessId -ne 0 -or $s.StartMode -ne 'Disabled' -or $s.PathName -ne ('"'+$binary+'"')) {throw 'take not stopped'}
        Assert-Pin $old $oldPin
        Change-179 $s @{PathName=('"'+$old+'"')}
    }
    Assert-Original

    if (Get-CimInstance Win32_Process -Filter "Name='Take179.exe'" | Where-Object {$_.ExecutablePath -eq $binary}) {throw 'service residual'}
}
Assert-Pin $script $ScriptPin
if ($PSCommandPath -ine $script) {throw 'wrong build'}
if ($Action -ne 'Inspect' -and ([Guid]::ParseExact($Run,'D').ToString() -cne $Run -or $Run -eq [Guid]::Empty.ToString())) {throw 'invalid Run'}
if ($Action -in @('Watch','Restore')) {
    if ((Read-Text "$dir\task") -cne $Run -or (Read-Text "$dir\attempt") -cne $pin) {throw 'foreign task'}
    if ($Action -eq 'Restore') {Restore-179; 'restored';return}
    Write-New "$dir\watch-ready" ([string]$PID)
    $timer=[Diagnostics.Stopwatch]::StartNew()
    try {
        while ($timer.Elapsed.TotalSeconds -lt 1450) {
            if (Test-Path "$dir\close") {break}
            if (Test-Path "$dir\started") {
                $s=Read-179
                if ($s.State -eq 'Stopped') {break}
                if ($s.ProcessId -ne [int](Read-Text "$dir\started")) {throw 'foreign process'}
            } elseif ($timer.Elapsed.TotalSeconds -gt 60) {break}
            Start-Sleep -Milliseconds 800
        }
    } catch {
        Write-New "$dir\watch-fault" ("watch "+$_.InvocationInfo.ScriptLineNumber+" "+$_.Exception.GetType().Name)
        throw
    } finally {
        try {
            Restore-179
            Write-New "$dir\restored" $Run
        } catch {
            Write-New "$dir\restore-fault" ("restore "+$_.InvocationInfo.ScriptLineNumber+" "+$_.Exception.GetType().Name)
            throw
        }
    }
    return
}
Assert-Original
Assert-Pin "$dir\manifest.json" $manifest
Assert-Pin $marker $stopPin
Assert-Pin "$ledger\first-quota.sqlite3" '10b48e8359c00ea37e0c715b73e07f4b5cd3db0360ccbca890c2d8108ad65512'
Assert-Pin "$ledger\workspace.json" '54d1aa72762e95cf919b86e1c4cac3f97349e976f5b5d789bd34fd8036de140d'
if ((Test-Path "$ledger\..\stop-new") -or (Test-Path "$ledger\first-quota.sqlite3-*")) {throw 'existing output or unresolved ledger'}
$items=(Get-Content -Raw "$dir\manifest.json"|ConvertFrom-Json).PSObject.Properties
$all=@(Get-ChildItem -LiteralPath $dir -Recurse -Force)
if (@($all|Where-Object {!$_.PSIsContainer}).Count -ne 495 -or @($all|Where-Object {$_.Attributes -band 1024}).Count) {throw 'package changed'}
foreach ($f in $items) {Assert-Pin "$dir\$($f.Name)" $f.Value}
foreach ($f in @((Get-Item $dir))+$all) {
    $a=Get-Acl -LiteralPath $f.FullName
    if ($a.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin @('S-1-5-32-544','S-1-5-18')) {throw 'package owner'}
    foreach ($rule in $a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.IdentityReference.Value -notin @('S-1-5-32-544','S-1-5-18') -and ($rule.FileSystemRights.value__ -band 0x000d0156)) {throw 'package writable'}
    }
}
# Continue from exactly the prior charged output root.
$prev='C:\Program Files\VoiceTake-587fc1aa96534f6e'
$priorRun='01a29df4-6dd7-74e0-8e77-8bea7e0753b2'
if ($Run -eq $priorRun -or (Test-Path "$prev\writer-ready") -or (Test-Path "$prev\operator.pid")) {throw 'prior admission'}
foreach ($n in 'task','close','restored') {
    if ((Read-Text "$prev\$n") -cne $priorRun) {throw 'prior handoff'}
}
$last='C:\Program Files\VoiceTake-9e53314fbd151a66'
$lastRun='01a29dfe-1360-729e-9efe-878691b4b2f2'
if ($Run -eq $lastRun -or (Test-Path "$last\restored")) {throw 'prior restore record changed'}
foreach ($n in 'task','close','writer-ready') {
    if ((Read-Text "$last\$n") -cne $lastRun) {throw 'wrong prior task'}
}
if ((Read-Text "$last\operator.pid") -cne "$lastRun 48944" -or (Read-Text "$last\started") -cne '48132') {throw 'wrong prior instance'}
Assert-Pin "$last\take-control.ps1" '243cbf9d80cb82c159955022a5b2d2bc03b533f5d322f72ced1e36876c1f1fbd'
$issued='C:\Program Files\VoiceTake-a1a12b7903cee6fb'
$claimed='01a29e05-b952-7f23-8622-d37d82b1f477'
if ($Run -eq $claimed -or (Test-Path "$issued\verified-worker.json")) {throw 'old worker record'}
foreach ($n in 'task','writer-ready','close','restored') {
    if ((Read-Text "$issued\$n") -cne $claimed) {throw 'old claim service mismatch'}
}
Assert-Pin "$issued\take-control.ps1" 'c393a58a12e8f34f1e375d0be1713d98362dc2e167655c7e153e2159e6642e36'
$expected="O:BAG:S-1-5-21-102671858-3169360785-2002725090-513D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1301bf;;;S-1-5-21-102671858-3169360785-2002725090-1001)(A;OICI;0x1200a9;;;$sid)"
function Assert-Retained {
    Assert-Pin "$ledger\first-claim.pending.json" '2d6b08a0d17ba71c6e9bde85238299543c8320a884aa6757cc0244d410288186'
    Assert-Pin "$ledger\first-quota.sqlite3" '10b48e8359c00ea37e0c715b73e07f4b5cd3db0360ccbca890c2d8108ad65512'
    $parts="$out\role-first-v1"
    if ((Get-ChildItem -LiteralPath $parts -Force -Filter 'carry-*') -or
        !(Test-Path "$parts\claims\T001_000_089\attempt.json") -or
        !(Test-Path "$parts\native\T001_000_089\request.json") -or
        (Test-Path "$parts\native\T001_000_089\run.json") -or
        (Test-Path "$parts\native\T001_000_089\*.wav")) {throw 'prior take changed'}
    $p=Get-Item -LiteralPath $out -Force
    if (!$p.PSIsContainer -or $p.CreationTimeUtc.Ticks -ne 639335431966748220 -or
        (Get-Acl -LiteralPath $out).Sddl -cne $expected) {throw 'changed output'}
    for (; $p; $p=$p.Parent) {if ($p.Attributes -band 1024) {throw 'redirected output'}}
    $fileID=fsutil file queryFileID $out
    if ($LASTEXITCODE -ne 0 -or $fileID -notmatch '0x0000000000000000000200000010c37f\s*$') {throw 'wrong output identity'}
}
Assert-Retained
if ($Action -eq 'Inspect') {'verified inactive';return}
if ($Action -ne 'Run') {throw 'unknown action'}
Write-New "$dir\task" $Run
Write-New "$dir\attempt" $pin
$cmd='"'+$ps+'" -NoProfile -NonInteractive -File "'+$script+'" -Action Watch -ScriptPin '+$ScriptPin+' -Run '+$Run
$guard=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$cmd}
if ($guard.ReturnValue -ne 0) {throw 'watchdog unavailable'}
$watch=Get-Process -Id $guard.ProcessId
for ($i=0;$i -lt 80 -and !(Test-Path "$dir\watch-ready");$i++) {Start-Sleep -Milliseconds 100}
if ((Read-Text "$dir\watch-ready") -ne [string]$guard.ProcessId -or $watch.Path -ine $ps -or $watch.HasExited) {throw 'wrong watchdog'}
try {
    Assert-Original
    Assert-Pin $binary $pin
    Assert-Retained
    Change-179 (Read-179) @{PathName=('"'+$binary+'"');StartMode='Manual'}
    $s=Read-179
    if ($s.PathName -ne ('"'+$binary+'"') -or $s.StartMode -ne 'Manual' -or $s.ProcessId -or $watch.HasExited) {throw 'wrong staged service'}
    Start-Service -Name $name -ErrorAction Stop
    Change-179 (Read-179) @{StartMode='Disabled'}
    $s=Read-179
    if ($s.State -ne 'Running' -or !$s.ProcessId -or $s.PathName -ne ('"'+$binary+'"') -or $s.StartMode -ne 'Disabled' -or $watch.HasExited) {throw 'service not running'}
    Assert-Pin $marker $stopPin
    [IO.File]::Move($marker,$held)
    Assert-Pin $held $stopPin
    Write-New "$dir\started" ([string]$s.ProcessId)
    "started $Run $($s.ProcessId)"
} catch {
    Write-New "$dir\close" $Run
    throw
}
