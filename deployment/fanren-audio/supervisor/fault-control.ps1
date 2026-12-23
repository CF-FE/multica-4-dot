# One fixed diagnostic under the existing SCM account. Never start the old binary.
param([Parameter(Mandatory)][ValidateSet('Inspect','Run','Watch','Restore')][string]$Action,
      [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$ScriptPin)

$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$name='Multica179Supervisor'
$sid='S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911'
$old="C:\Program Files\$name\Plan179-25a535b0.exe"
$oldPin='25a535b0e419628449fda3014d12bd9b20e53787d9ca341ba37dfed9d3ad39cd'

$dir='C:\Program Files\VoiceFaultBuild-684138c4a85398ce'
$Run='01a29e05-b952-7f23-8622-d37d82b1f477'
$ps="$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$script="$dir\fault-control.ps1"
$pin='6974437a6334eddb68b03da35758fb2f77cb43da7836d1da4e4a368ca608dd1c'
$binary="$dir\Fault179.exe"
$marker='C:\ProgramData\Multica179Ledger\clou179-1201\stop-new'
$stopPin='4b7afb0b2dba732aec743bb50ba376e0f3100fdcc917ba0cac6b0d53a7c11e36'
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

    if (Get-CimInstance Win32_Process -Filter "Name='Fault179.exe'" | Where-Object {$_.ExecutablePath -eq $binary}) {throw 'service residual'}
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
        while ($timer.Elapsed.TotalSeconds -lt 55) {
            if (Test-Path "$dir\close") {break}
            if (Test-Path "$dir\started") {
                $s=Read-179
                if ($s.State -eq 'Stopped') {break}
                if ($s.ProcessId -ne [int](Read-Text "$dir\started")) {throw 'foreign process'}
            } elseif ($timer.Elapsed.TotalSeconds -gt 25) {break}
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
Assert-Pin $marker $stopPin
Assert-Pin $binary $pin
Assert-Pin "$dir\Fault179.cs" '684138c4a85398ce4dedb4b0f406d74ea427c06d9e6b5d0fbee3859e705edf30'
$all=@(Get-ChildItem -LiteralPath $dir -Recurse -Force)
if ($all.Count -ne 3 -or @($all|Where-Object {$_.Attributes -band 1024}).Count) {throw 'package changed'}
foreach ($f in @((Get-Item $dir))+$all) {
    $a=Get-Acl -LiteralPath $f.FullName
    if ($a.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin @('S-1-5-32-544','S-1-5-18')) {throw 'package owner'}
    foreach ($rule in $a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        # Standard Program Files parent grants the Windows servicing identity full access.
        if ($f.FullName -eq $dir -and $rule.IsInherited -and
            $rule.IdentityReference.Value -eq 'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464') {continue}
        if ($rule.IdentityReference.Value -notin @('S-1-5-32-544','S-1-5-18') -and ($rule.FileSystemRights.value__ -band 0x000d0156)) {throw 'package writable'}
    }
}
if ($Action -eq 'Inspect') {'verified inactive';return}
if ($Action -ne 'Run') {throw 'unknown action'}
Write-New "$dir\operator.pid" ($Run+" "+$PID)
Write-New "$dir\task" $Run
Write-New "$dir\attempt" $pin
$cmd='"'+$ps+'" -NoProfile -NonInteractive -File "'+$script+'" -Action Watch -ScriptPin '+$ScriptPin
$guard=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$cmd}
if ($guard.ReturnValue -ne 0) {throw 'watchdog unavailable'}
$watch=Get-Process -Id $guard.ProcessId
for ($i=0;$i -lt 80 -and !(Test-Path "$dir\watch-ready");$i++) {Start-Sleep -Milliseconds 100}
if ((Read-Text "$dir\watch-ready") -ne [string]$guard.ProcessId -or $watch.Path -ine $ps -or $watch.HasExited) {throw 'wrong watchdog'}
try {
    Assert-Original
    Assert-Pin $binary $pin
    Assert-Pin $marker $stopPin
    Change-179 (Read-179) @{PathName=('"'+$binary+'"');StartMode='Manual'}
    $s=Read-179
    if ($s.PathName -ne ('"'+$binary+'"') -or $s.StartMode -ne 'Manual' -or $s.ProcessId -or $watch.HasExited) {throw 'wrong staged service'}
    Start-Service -Name $name -ErrorAction Stop
    Change-179 (Read-179) @{StartMode='Disabled'}
    $s=Read-179
    if ($s.State -ne 'Running' -or !$s.ProcessId -or $s.PathName -ne ('"'+$binary+'"') -or $s.StartMode -ne 'Disabled' -or $watch.HasExited) {throw 'service not running'}
    Assert-Pin $marker $stopPin
    Write-New "$dir\started" ([string]$s.ProcessId)
    Assert-Pin $marker $stopPin
    $channel=[IO.Pipes.NamedPipeClientStream]::new('.', 'Multica179.Fault.01a29e05-b952',
        [IO.Pipes.PipeAccessRights]::ReadData,[IO.Pipes.PipeOptions]::None,
        [Security.Principal.TokenImpersonationLevel]::Anonymous,[IO.HandleInheritability]::None)
    try {
        $channel.Connect(6000)
        $reader=[IO.StreamReader]::new($channel,[Text.UTF8Encoding]::new($false,$true))
        $line=$reader.ReadLine()
        if (!$line -or $line.Length -gt 1024) {throw 'missing diagnostic'}
        $doc=$line|ConvertFrom-Json
        if (($doc.PSObject.Properties.Name -join ',') -cne 'error,code,stack' -or !$doc.error -or !$doc.stack) {throw 'wrong diagnostic'}
        $line
    } finally {$channel.Dispose()}
} finally {
    Write-New "$dir\close" $Run
    if (!$watch.WaitForExit(30000)) {throw 'watch result unknown'}
    if ((Read-Text "$dir\restored") -cne $Run) {throw 'restore unconfirmed'}
    Assert-Original
    Assert-Pin $marker $stopPin
    'restored disabled'
}
