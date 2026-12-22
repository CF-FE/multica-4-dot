# Maintenance only. Compile with the local Framework compiler before submitting the
# binary and exact source manifest to independent review. Never compile at install.
param(
    [Parameter(Mandatory)][ValidateSet('Build','Preflight','Install','Stop')][string]$Action,
    [ValidatePattern('^[a-f0-9]{64}$')][string]$BinarySha256
)
$ErrorActionPreference = 'Stop'
$name='Multica179Supervisor'
$id='S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911'
$program="C:\Program Files\$name"
$data="C:\ProgramData\$name"
$exe="$program\VerifyService.exe"
$account="NT SERVICE\$name"
$sc="$env:SystemRoot\System32\sc.exe"
function Assert-Verified([bool]$ok,[string]$reason) { if (!$ok) { throw $reason } }
function Invoke-ServiceControl {
    & $sc @args | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "SCM failure $LASTEXITCODE" }
}
function Confirm-Binary([string]$path) {
    Assert-Verified ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -eq $BinarySha256) 'unexpected executable'
}
function Get-Registration {
    Get-CimInstance Win32_Service -Filter "Name='Multica179Supervisor'"
}
function Stop-Verification {
    $service=Get-Registration
    if (!$service) { 'unregistered';return }
    Assert-Verified ($service.PathName -eq ('"'+$exe+'"') -and $service.StartName -eq $account) 'unrelated service'
    Confirm-Binary $exe
    Invoke-ServiceControl config $name 'start=' disabled
    if ((Get-Service $name).Status -ne 'Stopped') { Stop-Service -Name $name -ErrorAction Stop }
    $service=Get-Registration
    Assert-Verified ($service.StartMode -eq 'Disabled' -and $service.State -eq 'Stopped') 'not stopped'
}
function New-PrivateFolder([string]$path,[string]$rights) {
    $acl=New-Object System.Security.AccessControl.DirectorySecurity
    $acl.SetSecurityDescriptorSddlForm("O:BAG:BAD:P(A;OICI;FA;;;SY)$rights")
    [void][IO.Directory]::CreateDirectory($path,$acl)
    Assert-Verified (!((Get-Item -LiteralPath $path).Attributes -band 1024)) 'unexpected redirect'
    $live=Get-Acl -LiteralPath $path
    $sections=[Security.AccessControl.AccessControlSections]'Owner,Access'
    Assert-Verified ($live.GetSecurityDescriptorSddlForm($sections) -eq $acl.GetSecurityDescriptorSddlForm($sections)) 'unexpected ACL'
}
function Read-Baseline {
    $live=Get-Registration
    if ($live) {
        [ordered]@{path=$live.PathName;identity=$live.StartName;mode=$live.StartMode;state=$live.State} | ConvertTo-Json -Compress
    } else { 'no_registered_service' }
    foreach ($item in @($program,$exe,"$program\private",$data,"$data\supervision.sqlite3")) {
        try {
            if (!(Test-Path -LiteralPath $item)) { "absent $item";continue }
            if ((Get-Item -Force -LiteralPath $item).Attributes -band 1024) { "redirected $item"; continue }
            $acl=(Get-Acl -LiteralPath $item).Sddl
            "present $item $acl"
        } catch { "unconfirmed $item $($_.Exception.Message)" }
    }
}
function Complete-Verification {
    try { Stop-Verification } finally { Read-Baseline }
}
function Build-Reviewed {
    $compiler="$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    Assert-Verified ((Get-AuthenticodeSignature $compiler).Status -eq 'Valid') 'compiler signature'
    $pin=(Get-FileHash $compiler).Hash
    Assert-Verified ($pin -eq 'AAE1DB57F898CA8BDA18590C56F86CED6D0EAD80C22033B76FDFE9119706F116') 'compiler hash'
    $source=Join-Path $PSScriptRoot 'VerifyService.cs'
    $target=Join-Path $PSScriptRoot 'VerifyService.exe'
    Assert-Verified (!(Test-Path $target)) 'no rebuild'
    $bytes=[IO.File]::Open($source,'Open','Read','Read')
    try {
        $sourceHash=(Get-FileHash $source).Hash
        Assert-Verified ($sourceHash -eq '3a0b800cddf8152ef0836d25f4e5a36438fd85b48111a9057cc3b81870babc0e') 'source mismatch'
        $framework=Split-Path $compiler
        $opts=@('/nologo','/noconfig','/target:exe','/platform:x64','/nostdlib')
        $refs=@{}
        foreach ($lib in @('mscorlib.dll','System.dll','System.ServiceProcess.dll')) {
            $ref=Join-Path $framework $lib
            $refs[$lib]=(Get-FileHash $ref).Hash
            $opts+="/reference:$ref"
        }
        $opts+="/out:$target"
        $opts+=$source
        & $compiler @opts
        Assert-Verified ($LASTEXITCODE -eq 0) 'build failed'
        $result=[ordered]@{source=$sourceHash;compiler=$pin;version=(Get-Item $compiler).VersionInfo.FileVersion;
                          options=$opts;references=$refs;binary=(Get-FileHash $target).Hash}
        $result|ConvertTo-Json -Compress|Set-Content -Path "$PSScriptRoot\build.json" -Encoding Ascii
        $result.binary
        (Get-FileHash "$PSScriptRoot\build.json").Hash
    } finally { $bytes.Dispose() }
}
if ($Action -eq 'Build') {Build-Reviewed;return}
Assert-Verified ([bool]$BinarySha256) 'binary pin required'
Assert-Verified ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) 'maintenance administrator only'
if ($Action -eq 'Stop') { Complete-Verification; return }
Assert-Verified ([DateTime]::UtcNow -lt [datetimeoffset]::Parse('2027-01-03T03:41:00Z').UtcDateTime) 'expired'
Assert-Verified ($env:COMPUTERNAME -eq 'DESKTOP-URC4GN2' -and $env:SystemRoot -eq 'C:\Windows') 'wrong host'
Assert-Verified ((& $sc showsid $name | Out-String).Contains($id)) 'wrong SID'
foreach ($p in @('C:\Program Files','C:\ProgramData')) {
    Assert-Verified (!((Get-Item -LiteralPath $p -Force).Attributes -band 1024)) 'redirected parent'
}
Assert-Verified (!(Get-Registration) -and !(Test-Path -LiteralPath $data) -and !(Test-Path -LiteralPath $program)) 'already registered or staged'
$inputExe=Join-Path $PSScriptRoot 'VerifyService.exe'
Confirm-Binary $inputExe
$jobs=@(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | Where-Object {
    !$_.CommandLine -or $_.CommandLine -match 'first_cast[.]py|win_role[.]py|audio_speed_supervisor[.]py'
})
Assert-Verified ($jobs.Count -eq 0) 'active or unreadable job'
if ($Action -eq 'Preflight') { 'fresh_target_only';return }
try {
    New-PrivateFolder $program "(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;$id)"
    [IO.File]::Copy($inputExe,$exe,$false)
    Confirm-Binary $exe
    # Stage below the protected program directory; atomically move without replacement.
    $temp=Join-Path $program 'private'
    New-PrivateFolder $temp "(A;;0x1200a9;;;BA)(A;OICI;0x1301bf;;;$id)"
    [IO.Directory]::Move($temp,$data)
    $spec=@{Name=$name;DisplayName=$name;PathName=('"'+$exe+'"');ServiceType=[byte]16;
            ErrorControl=[byte]1;StartMode='Manual';StartName=$account;DesktopInteract=$false}
    $out=Invoke-CimMethod -ClassName Win32_Service -MethodName Create -Arguments $spec
    Assert-Verified ($out.ReturnValue -eq 0) ("registration failed "+$out.ReturnValue)
    Invoke-ServiceControl sidtype $name unrestricted
    Invoke-ServiceControl sdset $name 'D:P(A;;GA;;;SY)(A;;GA;;;BA)'
    $service=Get-Registration
    Assert-Verified ($service.PathName -eq $spec.PathName -and $service.StartName -eq $account -and $service.State -eq 'Stopped') 'registration drift'
    Confirm-Binary $exe
    Start-Service -Name $name -ErrorAction Stop
    $service=Get-Registration
    Assert-Verified ($service.State -eq 'Running' -and $service.ProcessId -gt 0) 'service checks not complete'
    $proc=Get-CimInstance Win32_Process -Filter ("ProcessId="+$service.ProcessId)
    Assert-Verified ((Invoke-CimMethod -InputObject $proc -MethodName GetOwnerSid).Sid -eq $id) 'wrong process owner'
    'service_identity_acl_exclusion_reopen_passed'
} finally {
    Complete-Verification
}
'stopped_disabled'
