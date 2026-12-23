# Run on win-work as the existing host administrator. Default is inventory only.
[CmdletBinding()]
param([Parameter(Mandatory,ParameterSetName='Legacy')][ValidatePattern('^[0-9a-f]{64}$')][string]$Revision,
      [Parameter(Mandatory,ParameterSetName='Base')][ValidateSet('Inspect','Share','Restore')][string]$BaseRead,
      [switch]$Apply)
$ErrorActionPreference = 'Stop'
$root = 'D:\fanren-workspace\audio-speed-runtime\role-readers'
$downloads = 'D:\fanren-work\_preparation\model-readiness-20261026\downloads'
$sections = [System.Security.AccessControl.AccessControlSections]::Access
$targets = [ordered]@{}
# Preserve existing reader access, remove inherited writes to role modules.
$targets[$root] = 'D:PAI(D;CI;DT;;;WD)(A;OICI;RC;;;OW)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)'
foreach ($model in 'base','custom_voice') {
    # Protect the weights and tokenizer together, including replacement files.
    $targets[(Join-Path $downloads $model)] = 'D:PAI(A;OICI;RC;;;OW)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)'
}
$base=Join-Path $downloads 'base'
function Get-BasePlan {
    # Only the reviewed files receive explicit read access. Replacement files
    # do not acquire access by inheritance. Preserve the original protected root.
    if ($env:COMPUTERNAME -ne 'DESKTOP-URC4GN2') {throw 'Unknown Base host'}
    $manifest=Join-Path (Split-Path $downloads) 'source-plan\model-preparation-source-manifest.json'
    if ((Get-FileHash -LiteralPath $manifest).Hash -ne 'cb8764bcf3f25b12aa544f2803778dddeb3e92424405c4d745f77956dbd6c9f2') {
        throw 'Changed model manifest'
    }
    $model=@((Get-Content -LiteralPath $manifest -Raw -Encoding UTF8|ConvertFrom-Json).models|Where-Object id -eq 'base')
    if ($model.Count -ne 1 -or $model[0].files.Count -ne 12) {throw 'Unexpected Base inventory'}
    $files=@{}
    foreach ($entry in $model[0].files) {$files[(Join-Path $base $entry.path.Replace('/','\'))]=$entry}
    if (Get-SmbShare | Where-Object {!$_.Special -and $_.Path -and
        ($base.StartsWith($_.Path,[StringComparison]::OrdinalIgnoreCase) -or $_.Path.StartsWith($base,[StringComparison]::OrdinalIgnoreCase))}) {
        throw 'Shared network path'
    }
    for ($p=Get-Item -LiteralPath $base; $p; $p=$p.Parent) {
        if ($p.Attributes -band 1024) {throw 'Redirected Base path'}
    }
    $rootItem=Get-Item -LiteralPath $base
    $items=@(Get-ChildItem -LiteralPath $base -Force)
    $sub=@($items|Where-Object PSIsContainer)
    if ($sub.Count -ne 1 -or $sub[0].Name -cne 'speech_tokenizer' -or ($sub[0].Attributes -band 1024)) {
        throw 'Unexpected Base subdirectory'
    }
    $items+=@(Get-ChildItem -LiteralPath $sub[0].FullName -Force)
    if ($items.Count -ne 13) {throw 'Base tree changed'}
    foreach ($obj in (@($rootItem)+$items)) {
        $path=$obj.FullName
        if (($obj.Attributes -band 1024) -or $obj.LinkType) {throw 'Linked Base entry'}
        if ($path -eq $base) {$original=$targets[$base]}
        elseif ($path -eq $sub[0].FullName) {$original='D:AI(A;OICIID;RC;;;OW)(A;OICIID;FA;;;SY)(A;OICIID;FA;;;BA)'}
        else {
            $entry=$files[$path]
            if (!$entry -or $obj.PSIsContainer -or $obj.Length -ne $entry.bytes -or
                (@(fsutil hardlink list $path).Count -ne 1) -or $LASTEXITCODE) {throw 'Unknown Base file'}
            if ($Apply -and $BaseRead -eq 'Share' -and (Get-FileHash -LiteralPath $path).Hash -ne $entry.sha256) {
                throw 'Base content changed'
            }
            $original='D:AI(A;ID;RC;;;OW)(A;ID;FA;;;SY)(A;ID;FA;;;BA)'
        }
        $mask=if ($obj.PSIsContainer) {'0x1200a9'} else {'FR'}
        $extra="(A;;$mask;;;BU)(A;;$mask;;;S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911)"
        $shared=$original.Insert($original.IndexOf('('),$extra)
        $descriptor=New-Object Security.AccessControl.RawSecurityDescriptor -ArgumentList $shared
        if ($descriptor.GetSddlForm($sections) -cne $shared) {throw 'Base descriptor does not round-trip'}
        $actual=(Get-Acl -LiteralPath $path).GetSecurityDescriptorSddlForm($sections)
        # Windows retained the three explicit original root grants first.
        # This alternative never applies to the inherited child descriptors.
        if ($path -eq $base -and $actual -cne $shared) {$shared=$original+$extra}
        if ($actual -cnotin @($original,$shared)) {throw "Unexpected Base ACL: $path"}
        $bytes=if ($obj.PSIsContainer) {0} else {$obj.Length}
        [pscustomobject]@{path=$path;original=$original;shared=$shared;actual=$actual;bytes=$bytes}
    }
}
$baseAcl=Get-Acl -LiteralPath $base
if ($BaseRead -or ($baseAcl.AreAccessRulesProtected -and $baseAcl.GetSecurityDescriptorSddlForm($sections) -ne $targets[$base])) {
    $plan=@(Get-BasePlan)
    $open=@($plan|Where-Object {$_.actual -ceq $_.shared}).Count
    if (!$BaseRead -and $open -ne 14) {throw 'Incomplete Base protection; inspect explicitly'}
    if ($BaseRead) {
        if (!$Apply -or $BaseRead -eq 'Inspect') {
            [pscustomobject]@{items=$plan.Count;shared=$open;bytes=($plan | Measure-Object bytes -Sum).Sum}
            return
        }
        if ($BaseRead -eq 'Share' -and $open -notin @(0,14)) {
            $prior=Join-Path $env:LOCALAPPDATA 'voice-base-acl-8a4c94ca-04e4-4005-a473-5bff1206f786.json'
            if ($open -ne 1 -or $plan[0].path -cne $base -or $plan[0].actual -cne $plan[0].shared -or
                (Get-Item -LiteralPath $prior -Force).Attributes -band 1024 -or
                (Get-FileHash -LiteralPath $prior).Hash -ne '750ACC289E20FA4538682F4BA4AC4AD76DECBAE428016A10833630C2FFE866EA') {
                throw 'Reconcile incomplete Base change'
            }
            $saved=Get-Content -LiteralPath $prior -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($saved.Count -ne 14) {throw 'Incomplete prior manifest'}
            foreach ($item in $plan) {
                $row=@($saved | Where-Object {$_.path -ceq $item.path})
                if ($row.Count -ne 1 -or $row[0].original -cne $item.original -or $row[0].actual -cne $item.original -or
                    $row[0].bytes -ne $item.bytes -or ($item.path -ne $base -and
                    ($row[0].shared -cne $item.shared -or $item.actual -cne $item.original))) {throw 'Prior state changed'}
            }
        }
        if (($BaseRead -eq 'Share' -and $open -eq 14) -or ($BaseRead -eq 'Restore' -and !$open)) {return}
        $save=Join-Path $env:LOCALAPPDATA ("voice-base-acl-"+[guid]::NewGuid()+".json")
        $plan | ConvertTo-Json | Set-Content -LiteralPath $save -Encoding UTF8
        Write-Output $save
        foreach ($entry in $plan) {
            $desired=if ($BaseRead -eq 'Share') {$entry.shared} else {$entry.original}
            if ($desired -ceq $entry.actual) {continue}
            $acl=Get-Acl -LiteralPath $entry.path
            if ($acl.GetSecurityDescriptorSddlForm($sections) -cne $entry.actual) {throw 'ACL drift'}
            $acl.SetSecurityDescriptorSddlForm($desired,$sections)
            Set-Acl -LiteralPath $entry.path -AclObject $acl
            $after=(Get-Acl -LiteralPath $entry.path).GetSecurityDescriptorSddlForm($sections)
            if ($after -cne $desired) {
                throw "Check applied Base ACL: $($entry.path)"
            }
        }
        $final=@(Get-BasePlan)
        $wanted=if ($BaseRead -eq 'Share') {14} else {0}
        if (@($final|Where-Object {$_.actual -ceq $_.shared}).Count -ne $wanted) {throw 'Base verification failed'}
        return
    }
    $targets.Remove($base)
}
$packages = @(Get-ChildItem -LiteralPath $root -Force)
if ($packages.Count -ne 1 -or $packages[0].Name -ne $Revision -or !$packages[0].PSIsContainer) {
    throw 'Unexpected role package inventory'
}
$before = @()
foreach ($path in $targets.Keys) {
    for ($p = Get-Item -LiteralPath $path; $p; $p = $p.Parent) {
        if ($p.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Redirected $p" }
    }
    $top = Get-Acl -LiteralPath $path
    $old = $top.GetSecurityDescriptorSddlForm($sections)
    if ($top.AreAccessRulesProtected -and $old -ne $targets[$path]) { throw "Custom ACL: $path" }
    if (!$top.AreAccessRulesProtected -and @($top.Access | Where-Object { !$_.IsInherited }).Count) {
        throw "Explicit rules: $path"
    }
    $items = @(Get-ChildItem -Force -LiteralPath $path -Recurse)
    if ($path -ne $root -and @($items | Where-Object Name -eq model.safetensors).Count -ne 2) {
        throw "Unexpected model layout: $path"
    }
    foreach ($file in $items) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Redirected $file" }
        $acl = Get-Acl -LiteralPath $file.FullName
        if ($acl.AreAccessRulesProtected -or @($acl.Access | Where-Object { !$_.IsInherited }).Count) {
            throw "Custom child ACL: $file"
        }
        if (!$file.PSIsContainer -and (@(fsutil hardlink list $file.FullName).Count -ne 1 -or $LASTEXITCODE)) {
            throw "Check shared links: $file"
        }
    }
    $before += [pscustomobject]@{path=$path; original=$old; desired=$targets[$path]; descendants=$items.Count}
}
if (!$Apply) { $before | Select-Object path,descendants,@{n='sealed';e={$_.original -eq $_.desired}}; return }
if (!($before | Where-Object { $_.original -ne $_.desired })) { Write-Output 'Already protected'; return }
if (Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and $_.CommandLine -match 'audio_speed_|win_assembly|win_role|role-readers|qwen_int4_accept|production_worker|generate_custom_voice'
}) { throw 'Check active voice processes' }
$save = Join-Path $env:LOCALAPPDATA ("voice-acl-" + [guid]::NewGuid() + ".json")
$before | ConvertTo-Json | Set-Content -LiteralPath $save -Encoding UTF8
Write-Output $save
foreach ($entry in $before) {
    $acl = Get-Acl -LiteralPath $entry.path
    if ($acl.GetSecurityDescriptorSddlForm($sections) -ne $entry.original) { throw 'ACL changed' }
    if ($entry.original -eq $entry.desired) { continue }
    $acl.SetSecurityDescriptorSddlForm($entry.desired, $sections)
    Set-Acl -LiteralPath $entry.path -AclObject $acl
    if ((Get-Acl -LiteralPath $entry.path).GetSecurityDescriptorSddlForm($sections) -ne $entry.desired) {
        throw "Check applied ACL: $($entry.path)"
    }
}
