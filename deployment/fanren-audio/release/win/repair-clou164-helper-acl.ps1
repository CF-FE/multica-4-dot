#requires -Version 5.1
[CmdletBinding()]
param(
    [ValidateSet('Check','Repair')][string] $Mode = 'Check',
    [string] $ApprovedSignedInstallerSha256
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = 'D:\fanren-workspace\audio-speed-bridge'
$target = Join-Path $root 'audio_managed_profiles.py'
$original = Join-Path $root 'clou164-approval-id-rollback\audio_managed_profiles.py'
$peer = Join-Path $root 'audio_managed_voice.py'
$config = Join-Path $root 'audio-speed-bridge.json'
$python = 'D:\fanren-work\_preparation\qwen-quant-1p7b-20261030-1\venv\Scripts\python.exe'
$helperSha = '543fad38dda6d854ef70b40f001a7cfa6fffb41daa539dff6be93dc0500a1c50'
$oldSha = '4bfeef8081e637e88e357ec3615d468bb72952c846f8bdb5fe2c8cc57b760d6f'
$configSha = '58a4bd46fbaab736bea7428bc66ce98704373ff52bd872473f0f40835ba4f46a'
$pythonSha = '0acbe84debc5175fe30a88112f01c612f8a6f42b62e3fbf2eeb889249ddd09b0'
$peerSha = '7f1642a7db03792dc707c5f05bfc71309432e689baf5ce4b6e93f0cdf7568389'

function Digest([string] $Path) {
    $file = Get-Item -LiteralPath $Path -Force
    if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a physical file: $Path"
    }
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Assert-Quiet {
    $runners = @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -like 'python*' -and $_.CommandLine -match '(?:audio_speed_bridge\.py.*\bwin\b|retake_p028_[a-z0-9]+\.py).*\b(run|_worker)\b'
    })
    if ($runners.Count) { throw 'Existing supervised audio action in progress' }
}

if ($Mode -eq 'Repair') {
    $signature = Get-AuthenticodeSignature -LiteralPath $PSCommandPath
    if ($ApprovedSignedInstallerSha256 -cnotmatch '^[0-9a-f]{64}$' -or
        (Digest $PSCommandPath) -cne $ApprovedSignedInstallerSha256 -or
        $signature.Status -ne 'Valid' -or $signature.SignatureType -ne 'Authenticode' -or
        $signature.SignerCertificate.Thumbprint -cne '638A0F7007E1116C158996E6FE06CB9190CF6D55') {
        throw 'The independently reviewed workspace signature is required for writes'
    }
}

$mutex = [Threading.Mutex]::new($false, 'Global\FanrenAudioEpisodeOpsRelease')
$held = $false
try {
    $held = $mutex.WaitOne(0)
    if (-not $held) { throw 'Existing Fanren audio host release in progress' }
    foreach ($directory in @($root,(Split-Path -Parent $original))) {
        $entry = Get-Item -LiteralPath $directory -Force
        if (-not $entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Expected the exact physical bridge and rollback directories'
        }
    }
    if ((Digest $target) -cne $helperSha -or (Digest $original) -cne $oldSha -or
        (Digest $config) -cne $configSha -or (Digest $python) -cne $pythonSha -or (Digest $peer) -cne $peerSha) {
        throw 'Active helper, old backup, configuration, runtime or peer changed'
    }
    $expected = Get-Acl -LiteralPath $original
    $before = Get-Acl -LiteralPath $target
    $duplicated = Get-Acl -LiteralPath $config
    if ($expected.AreAccessRulesProtected -or @($expected.Access | Where-Object { -not $_.IsInherited }).Count -ne 0 -or
        (Get-Acl -LiteralPath $peer).Sddl -cne $expected.Sddl -or
        $before.Sddl -cnotin @($expected.Sddl,$duplicated.Sddl)) {
        throw 'ACL no longer matches either observed state or the untouched peer'
    }
    if ($Mode -eq 'Repair' -and $before.Sddl -cne $expected.Sddl) {
        Assert-Quiet
        $next = $target + '.clou164-repair-' + [Guid]::NewGuid().ToString('N') + '.tmp'
        try {
            [IO.File]::Copy($target,$next)
            if ((Digest $next) -cne $helperSha -or (Get-Acl -LiteralPath $next).Sddl -cne $expected.Sddl) {
                throw 'Candidate did not inherit the original ACL and retain current helper bytes'
            }
            Assert-Quiet
            if ((Digest $target) -cne $helperSha -or (Get-Acl -LiteralPath $target).Sddl -cne $before.Sddl -or
                (Digest $config) -cne $configSha) {
                throw 'Target or config changed during guarded replacement'
            }
            & $python -I -B -c 'import os,sys; os.replace(sys.argv[1],sys.argv[2])' $next $target
            if ($LASTEXITCODE -ne 0) { throw 'Same-volume atomic replacement failed' }
        } finally {
            if (Test-Path -LiteralPath $next) { Remove-Item -LiteralPath $next }
        }
    }
    $restored = (Get-Acl -LiteralPath $target).Sddl -ceq $expected.Sddl
    if ((Digest $target) -cne $helperSha -or (Digest $original) -cne $oldSha -or ($Mode -eq 'Repair' -and -not $restored)) {
        throw 'Live helper or its original ACL differs after replacement'
    }
    [pscustomobject]@{ mode=$Mode; active_sha256=$helperSha; backup_sha256=$oldSha; config_sha256=$configSha;
        original_acl=$restored; additional_explicit_entries=(@((Get-Acl -LiteralPath $target).Access | Where-Object { -not $_.IsInherited }).Count) } |
        ConvertTo-Json -Compress
} finally {
    if ($held) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
