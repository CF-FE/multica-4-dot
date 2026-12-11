#requires -Version 5.1
[CmdletBinding()]
param(
    [ValidateSet('Check', 'Enable', 'StopNew')][string] $Mode = 'Check',
    [string] $ApprovedSignedInstallerSha256
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$Root = 'D:\fanren-workspace\audio-speed-bridge'
$Config = Join-Path $Root 'audio-speed-bridge.json'
$Backup = Join-Path $Root 'clou164-audio-bridge-rollback\original-audio-speed-bridge.json'
$Dormant = '58a4bd46fbaab736bea7428bc66ce98704373ff52bd872473f0f40835ba4f46a'
$Active = '12a63b43ecd972bd401afa268853688b5a5cd2d90d52b52ad83247109d296021'
$Stopped = '7fa28328e5bb2b369ea460b5b31cfb23bf72f26b4f90a3b610d848b8f975ddb6'
$Publisher = '638A0F7007E1116C158996E6FE06CB9190CF6D55'
$Code = @{
    'audio_speed_bridge.py' = '14b3c1fde0cc397767c76ab8422e738856f96b5e0755c8fc021b041abff2c1c0'
    'audio_speed_supervisor.py' = '439dcad34d4bc5181efd8697c1e11cc89a49ac30c83beb3d8244e010acaa7170'
    'audio_managed_profiles.py' = '543fad38dda6d854ef70b40f001a7cfa6fffb41daa539dff6be93dc0500a1c50'
    'audio_managed_voice.py' = '7f1642a7db03792dc707c5f05bfc71309432e689baf5ce4b6e93f0cdf7568389'
    'audio-managed-cast-profiles.json' = '50ff9112c03c0272f95bddeafb8f4aec3145573c53c83118d68b7c5141b991bb'
}
$Modes = @(
    @{ Name='active'; Delta='afbbb72d42ce6641b0c376191bbfab51d3d183b4046a05b06a8c8b004a3204d4'; Desired=$Active },
    @{ Name='stopped'; Delta='f16daba6bca5ca1fd7e5eb785eb4b9ab1d16619268aa83881a0659a9b30cdf18'; Desired=$Stopped }
)

function Get-Digest([string] $Path, [switch] $Optional) {
    if ($Optional -and -not (Test-Path -LiteralPath $Path)) { return $null }
    $entry = Get-Item -LiteralPath $Path -Force
    if ($entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a physical configuration file: $Path"
    }
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Assert-Directory([string] $Path) {
    $entry = Get-Item -LiteralPath $Path -Force
    if (-not $entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a physical directory: $Path"
    }
}

function Assert-Quiet {
    $processes = @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -like 'python*' -and $_.CommandLine -match '(?:audio_speed_bridge\.py.*\bwin\b|retake_p028_[a-z0-9]+\.py).*\b(run|_worker)\b'
    })
    if ($processes.Count -ne 0) { throw 'Existing supervised audio action in progress' }
}

function Convert-Catalogue([byte[]] $Original, [byte[]] $Delta) {
    $encoding = [Text.UTF8Encoding]::new($false, $true)
    $oldText = $encoding.GetString($Original)
    $deltaText = $encoding.GetString($Delta).Trim()
    $oldObject = $oldText | ConvertFrom-Json
    $deltaObject = $deltaText | ConvertFrom-Json
    if ($oldObject.PSObject.Properties['audio_managed_profiles'] -or
        @($deltaObject.PSObject.Properties.Name).Count -ne 1 -or
        -not $deltaObject.PSObject.Properties['audio_managed_profiles']) {
        throw 'Expected exactly one previously undefined managed-audio field'
    }
    $end = $oldText.LastIndexOf('}')
    if ($end -lt 0 -or -not $deltaText.StartsWith('{') -or -not $deltaText.EndsWith('}')) {
        throw 'Expected a JSON object on both sides'
    }
    $next = $oldText.Insert($end, ',' + $deltaText.Substring(1,$deltaText.Length-2))
    $obj = $next | ConvertFrom-Json
    if (@($obj.PSObject.Properties.Name).Count -ne (@($oldObject.PSObject.Properties.Name).Count + 1)) {
        throw 'Projected configuration did not preserve all existing fields'
    }
    return ,($encoding.GetBytes($next))
}

function Write-RestrictedFile([string] $Path, [byte[]] $Bytes, $Access) {
    $stream = [IO.File]::Open($Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    $stream.Dispose()
    Set-Acl -LiteralPath $Path -AclObject $Access
    if ((Get-Acl -LiteralPath $Path).Sddl -cne $Access.Sddl) {
        throw 'Staged config access metadata differs'
    }
    [IO.File]::WriteAllBytes($Path,$Bytes)
}

if ($Mode -ne 'Check') {
    $signature = Get-AuthenticodeSignature -LiteralPath $PSCommandPath
    if ($ApprovedSignedInstallerSha256 -cnotmatch '^[0-9a-f]{64}$' -or
        (Get-Digest $PSCommandPath) -cne $ApprovedSignedInstallerSha256 -or
        $signature.Status -ne 'Valid' -or $signature.SignatureType -ne 'Authenticode' -or
        $signature.SignerCertificate.Thumbprint -cne $Publisher) {
        throw 'The independently reviewed workspace signature is required for writes'
    }
}

$mutex = [Threading.Mutex]::new($false, 'Global\FanrenAudioEpisodeOpsRelease')
$held = $false
try {
    $held = $mutex.WaitOne(0)
    if (-not $held) { throw 'Existing Fanren audio host release in progress' }
    Assert-Directory $Root
    Assert-Directory (Split-Path $Backup -Parent)
    foreach ($file in $Code.Keys) {
        if ((Get-Digest (Join-Path $Root $file)) -cne $Code[$file]) { throw "Approved bridge code is missing: $file" }
    }
    $old = Get-Digest $Config
    if ($old -cnotin @($Dormant,$Active,$Stopped)) { throw 'Configuration changed after independent review' }
    $saved = Get-Digest $Backup -Optional
    if (($null -ne $saved -and $saved -cne $Dormant) -or ($old -cne $Dormant -and $saved -cne $Dormant)) {
        throw 'Original configuration snapshot differs'
    }
    $originalPath = if ($old -ceq $Dormant) { $Config } else { $Backup }
    $original = [IO.File]::ReadAllBytes($originalPath)
    $candidate = @{}
    foreach ($item in $Modes) {
        $path = Join-Path $PSScriptRoot ('audio-managed-profiles-' + $item.Name + '.json')
        if ((Get-Digest $path) -cne $item.Delta) { throw 'Approved routing catalogue differs' }
        [byte[]] $bytes = Convert-Catalogue $original ([IO.File]::ReadAllBytes($path))
        $hasher = [Security.Cryptography.SHA256]::Create()
        try { $digest = [BitConverter]::ToString($hasher.ComputeHash($bytes)).Replace('-','').ToLowerInvariant() }
        finally { $hasher.Dispose() }
        if ($digest -cne $item.Desired) { throw 'Projected configuration differs' }
        $candidate[$item.Desired] = $bytes
    }
    if ($Mode -eq 'Enable' -and $old -ceq $Stopped) { throw 'Re-enablement after stop requires a new reviewed cutover' }
    $next = $old
    if ($Mode -eq 'Enable') { $next = $Active }
    if ($Mode -eq 'StopNew' -and $old -ceq $Active) { $next = $Stopped }
    if ($next -cne $old) {
        if ($Mode -eq 'Enable') { Assert-Quiet }
        $access = Get-Acl -LiteralPath $Config
        $acl = $access.Sddl
        if ($null -eq $saved) {
            $backupTemp = $Config + '.clou164-backup-' + [Guid]::NewGuid().ToString('N') + '.tmp'
            try {
                Write-RestrictedFile $backupTemp $original $access
                if ((Get-Digest $backupTemp) -cne $Dormant) { throw 'Staged rollback digest differs' }
                [IO.File]::Move($backupTemp, $Backup)
            } finally {
                if (Test-Path -LiteralPath $backupTemp) { Remove-Item -LiteralPath $backupTemp }
            }
        }
        if ((Get-Digest $Backup) -cne $Dormant -or (Get-Acl -LiteralPath $Backup).Sddl -cne $acl) {
            throw 'Original config backup or its access metadata differs'
        }
        $temp = $Config + '.clou164-profile-' + [Guid]::NewGuid().ToString('N') + '.tmp'
        try {
            Write-RestrictedFile $temp $candidate[$next] $access
            if ($Mode -eq 'Enable') { Assert-Quiet }
            if ((Get-Digest $Config) -cne $old -or (Get-Digest $temp) -cne $next -or
                (Get-Acl -LiteralPath $Config).Sddl -cne $acl) { throw 'Config changed while preparing the original replacement' }
            [IO.File]::Replace($temp, $Config, [System.Management.Automation.Language.NullString]::Value)
            if ((Get-Acl -LiteralPath $Config).Sddl -cne $acl) { throw 'Active config access metadata differs' }
        } finally {
            if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
        }
    }
    if ((Get-Digest $Config) -cne $next) { throw 'Live configuration does not match the intended mode' }
    $catalogue = if ($next -ceq $Dormant) { 'dormant' } elseif ($next -ceq $Active) { 'active' } else { 'stopped' }
    [pscustomobject]@{
        mode = $Mode; catalogue = $catalogue; configuration_sha256 = $next
        rollback_original_sha256 = Get-Digest $Backup -Optional
    } | ConvertTo-Json -Compress
} finally {
    if ($held) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
