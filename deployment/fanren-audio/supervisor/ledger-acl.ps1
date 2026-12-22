# Offline maintenance only. Run under the original scheduler lock after independent review.
[CmdletBinding()]
param([ValidateSet('Inspect','Bind','Rollback')][string]$Action='Inspect')
$ErrorActionPreference='Stop'
$root='C:\ProgramData\Multica179Ledger'
$folder="$root\clou179-1201"
$db="$folder\first-quota.sqlite3"
$note="$folder\workspace.json"
$stop="$folder\stop-new"
$marker="$root\commission-01a29102-9ef6-7976-830f-79c2f0d475af.json"
$sid=[Security.Principal.SecurityIdentifier]'S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911'
$deadline=[datetime]::new(2027,1,3,3,41,0,[DateTimeKind]::Utc)
# Explicit, non-inheriting. No delete, delete-child, write-DACL, subdirectory or owner grants.
$masks=[ordered]@{}
$masks[$root]=0x1200a9
$masks[$note]=0x120089
$masks[$folder]=0x1200ab
$masks[$db]=0x12019f
$masks[$marker]=0
$masks[$stop]=0
function Check-Host {
    $v=Get-CimInstance Win32_Service -Filter "Name='Multica179Supervisor'"
    $binary='C:\Program Files\Multica179Supervisor\RoleService-b66ec664.exe'
    if ($env:COMPUTERNAME -ne 'DESKTOP-URC4GN2' -or $v.State -ne 'Stopped' -or
        $v.StartMode -ne 'Disabled' -or $v.ProcessId -ne 0 -or
        $v.StartName -ne 'NT SERVICE\Multica179Supervisor' -or
        ([Security.Principal.NTAccount]$v.StartName).Translate([Security.Principal.SecurityIdentifier]).Value -ne $sid.Value) {
        throw 'unexpected service state'
    }
    if ($Action -ne 'Rollback' -and ($v.PathName -ne ('"'+$binary+'"') -or
        (Get-FileHash -LiteralPath $binary).Hash -ne '021196b316eb89ee25c824e51cb3383b2d5b2f327c4c429d18ac811282d3cc19')) {
        throw 'unreviewed service image'
    }
}
# Open the original NTFS file without FILE_SHARE_DELETE. Keep it pinned
# through all ACL changes, final inspection and any partial rollback.
Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class Ledger179 {
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle h, [Out] uint[] info);
    public static void Check(FileStream file) {
        uint[] info=new uint[13];
        if (!GetFileInformationByHandle(file.SafeFileHandle,info) || info[10]!=1 ||
            info[7]!=283561023U || (((ulong)info[11]<<32)|info[12])!=844424931227707UL)
            throw new IOException("unknown or different ledger_id");
    }
}
'@
function Check-Ledger {
    [Ledger179]::Check($held)
    $current=[IO.File]::Open($db,'Open','Read','ReadWrite')
    try { [Ledger179]::Check($current) } finally { $current.Dispose() }
}
function Check-Objects {
    foreach($p in @('C:\ProgramData')+@($masks.Keys)){
        $item=Get-Item -LiteralPath $p -Force
        if (($item.Attributes -band 1024) -or $item.FullName -cne $p) {throw 'path changed'}
    }
    Check-Ledger
    if ($Action -ne 'Rollback') {
        if (@(Get-ChildItem -LiteralPath $folder -Force).Count -ne 3 -or
            @(Get-ChildItem -LiteralPath $root -Force).Count -ne 2 -or
            (Get-FileHash -LiteralPath $db).Hash -ne '0e26c5b8a216917ff3563673b44931c3ce0c60823282e3228e5dcf2c8e18d59e' -or
            (Get-FileHash -LiteralPath $note).Hash -ne '54d1aa72762e95cf919b86e1c4cac3f97349e976f5b5d789bd34fd8036de140d' -or
            (Get-FileHash -LiteralPath $marker).Hash -ne '291fad2ae9c02659e84df5888589c466b3ee54abbbd84d4577226b98e018228e') {throw 'handoff changed'}
    }
}
function Rule($p) {
    return [Security.AccessControl.FileSystemAccessRule]::new($sid,[Security.AccessControl.FileSystemRights]$masks[$p],'Allow')
}
function Creator-Rule {
    $owner=[Security.Principal.SecurityIdentifier]'S-1-3-0'
    return [Security.AccessControl.FileSystemAccessRule]::new($owner,0x13019f,'ObjectInherit','InheritOnly','Allow')
}
function Status($p) {
    $acl=Get-Acl -LiteralPath $p
    $entries=@($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]))
    $ours=@($entries|Where-Object {$_.IdentityReference.Value -eq $sid.Value})
    if ($ours.Count) {
        if ($ours.Count -ne 1 -or !$masks[$p] -or $ours[0].IsInherited -or
            $ours[0].AccessControlType -ne 'Allow' -or [int]$ours[0].InheritanceFlags -or
            [int]$ours[0].PropagationFlags -or [int]$ours[0].FileSystemRights -ne $masks[$p]) { throw 'unexpected service ACE' }
        $acl.RemoveAccessRuleSpecific((Rule $p))
    }
    if ($ours.Count -and $p -eq $folder) {
        $acl.RemoveAccessRuleSpecific((Creator-Rule))
        if ($entries.Count -ne 4) {throw 'missing creator-only rights'}
    }
    $expected=if ($p -eq $root) {'D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)'}
              elseif ($p -eq $folder) {'D:(A;OICIID;FA;;;SY)(A;OICIID;FA;;;BA)'}
              else {'D:(A;ID;FA;;;SY)(A;ID;FA;;;BA)'}
    if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne 'S-1-5-32-544' -or
        ($acl.GetSecurityDescriptorSddlForm('Access') -creplace '\(A;ID;0x13019f;;;BA\)','' -creplace '^D:(P?)AI\(','D:$1(') -cne $expected) {throw "ACL baseline mismatch $p"}
    return $ours.Count
}
function Remove-Binding {
    Check-Ledger
    $paths=@($masks.Keys)
    [array]::Reverse($paths)
    foreach($p in $paths) {
        if (!$masks[$p]) {continue}
        $acl=Get-Acl -LiteralPath $p
        if ($acl.GetAccessRules($true,$false,[Security.Principal.SecurityIdentifier]) |
                Where-Object {$_.IdentityReference.Value -eq $sid.Value}) {
            $acl.RemoveAccessRuleSpecific((Rule $p))
            if ($p -eq $folder) {$acl.RemoveAccessRuleSpecific((Creator-Rule))}
            Set-Acl -LiteralPath $p -AclObject $acl
        }
    }
    foreach($p in $paths) {if ((Status $p) -ne 0) {throw 'rollback unconfirmed'}}
}
Check-Host
$held=[IO.File]::Open($db,'Open','Read','ReadWrite')
try {
Check-Objects
if ($Action -eq 'Rollback') {Remove-Binding}
if ($Action -eq 'Bind') {
    foreach($p in $masks.Keys) {if ((Status $p) -ne 0) {throw 'existing binding; inspect only'}}
    try {
        foreach($p in $masks.Keys) {
            if (!$masks[$p]) {continue}
            if ([datetime]::UtcNow -ge $deadline -or (Status $p) -ne 0) {throw 'stale binding'}
            $acl=Get-Acl -LiteralPath $p
            Check-Ledger
            $acl.AddAccessRule((Rule $p))
            if ($p -eq $folder) {$acl.AddAccessRule((Creator-Rule))}
            Set-Acl -LiteralPath $p -AclObject $acl
        }
        Check-Host
        Check-Objects
        foreach($p in $masks.Keys) {if ((Status $p) -ne [int][bool]$masks[$p]) {throw 'incomplete binding'}}
    } catch {
        Remove-Binding
        throw
    }
}
$result=foreach($p in $masks.Keys) {(Status $p)*$masks[$p]}
Check-Ledger
[ordered]@{ledger_id=@(283561023,844424931227707);masks=@($result)} | ConvertTo-Json -Compress
} finally { $held.Dispose() }
