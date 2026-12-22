$ErrorActionPreference="Stop"
$src=Join-Path $PSScriptRoot 'verify-install.ps1'
$err=$null
$tree=[Management.Automation.Language.Parser]::ParseFile($src,[ref]$null,[ref]$err)
if ($err.Count) {throw $err[0]}
foreach ($fn in $tree.FindAll({param($m) $m -is [Management.Automation.Language.FunctionDefinitionAst]},$false)) {
 if ($fn.Name -in @("Stop-Verification","Complete-Verification","Read-Baseline","New-PrivateFolder","Confirm-Binary","Assert-Verified")) { . ([scriptblock]::Create($fn.Extent.Text)) }
}
$name="IsolatedFake"
$program=Join-Path $PSScriptRoot 'failed-phase'
$data=Join-Path $PSScriptRoot 'unmoved'
$exe=Join-Path $program 'VerifyService.exe'
$account="fake"
$BinarySha256=(Get-FileHash (Join-Path $PSScriptRoot "VerifyService.exe")).Hash
function Get-Registration { $script:mock }
function Get-Service { return [pscustomobject]@{Status=$script:mock.State} }
function Stop-Service { $script:mock.State='Stopped' }
function Invoke-ServiceControl { if (($args -join ' ') -ne 'config IsolatedFake start= disabled'){throw 'unknown'};$script:mock.StartMode='Disabled' }
$script:mock=$null
$readback=@(& {
 try {
  New-PrivateFolder $program '(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911)'
  [IO.File]::Copy((Join-Path $PSScriptRoot 'VerifyService.exe'),$exe,$false)
  throw 'simulated before move'
 } catch {if ($_.Exception.Message -ne 'simulated before move'){throw}} finally {Complete-Verification}
})
if ('unregistered' -notin $readback -or !($readback -match 'present .*VerifyService.exe')){throw 'missing residual'}
$script:mock=[pscustomobject]@{PathName=('"'+$exe+'"');StartName=$account;StartMode='Manual';State='Running'}
$r=@(Complete-Verification)
if ($mock.State -ne 'Stopped' -or $mock.StartMode -ne 'Disabled'){throw 'lost registration ack'}
$mock.StartName='different'
$mock.State='Running'
$denied=$false
try {Complete-Verification|Out-Null} catch {$denied=$_.Exception.Message -eq 'unrelated service'}
if (!$denied -or $mock.State -ne 'Running'){throw 'unknown ownership'}
'PASS pre-move residue, simulated lost registration ACK, foreign identity preserved; SCM mocked'

