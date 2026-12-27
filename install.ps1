[CmdletBinding(PositionalBinding=$false)]
param(
  [ValidateSet('Install','Uninstall')][string]$Mode = 'Install',
  [string]$LicenseKey = '',
  [Parameter(ValueFromRemainingArguments=$true)][string[]]$Arguments
)
$ErrorActionPreference = 'Stop'
$eaCandidates = @()
$eaNode = Get-Command node -CommandType Application -ErrorAction SilentlyContinue
if ($eaNode) { $eaCandidates += $eaNode.Source }
if ($env:ANTIGRAVITY_USER_DATA_DIR) {
  $eaCandidates += (Join-Path $env:ANTIGRAVITY_USER_DATA_DIR 'bin/agy-node.cmd')
}
$eaAppData = [Environment]::GetFolderPath('ApplicationData')
$eaCandidates += (Join-Path $eaAppData 'Antigravity/bin/agy-node.cmd')
$eaRuntime = $null
foreach ($candidate in $eaCandidates) {
  if (-not (Test-Path -LiteralPath $candidate)) { continue }
  $ok = & $candidate -p "Number(process.versions.node.split('.')[0])>20||(Number(process.versions.node.split('.')[0])===20&&Number(process.versions.node.split('.')[1])>=17)" 2>$null
  if ($LASTEXITCODE -eq 0 -and "$ok".Trim() -eq 'true') { $eaRuntime = $candidate; break }
}
if (-not $eaRuntime) {
  throw 'Node.js 20.17+ not found. Please install Node.js 20.17+ or launch Antigravity first.'
}
$eaScript = if ($Mode -eq 'Uninstall') { 'scripts/uninstall.mjs' } else { 'scripts/install.mjs' }
$eaForward = @()
if ($LicenseKey -and $Mode -eq 'Install') { $eaForward += @('--license', $LicenseKey) }
if ($Arguments) { $eaForward += $Arguments }
& $eaRuntime (Join-Path $PSScriptRoot $eaScript) @eaForward
exit $LASTEXITCODE
