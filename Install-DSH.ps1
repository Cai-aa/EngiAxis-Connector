<#
.SYNOPSIS
  Install EngiAxis Connector - All-in-One Suite (CAD + CAE + EDA + IA) (engiaxis-connector-suite) into DeepSeek Harness (Windows).
#>
[CmdletBinding(PositionalBinding=$false)]
param(
  [string]$Profile = "web",
  [string]$LicenseKey = "",
  [string]$DshCommand = "dsh"
)
$ErrorActionPreference = "Stop"
$BundleRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$ConnectorJs = Join-Path (Join-Path $BundleRoot "runtime") "connector.mjs"
$PubKey = Join-Path (Join-Path $BundleRoot "runtime") "public-key.pem"

if ($LicenseKey) {
  & node $ConnectorJs activate $LicenseKey --edition suite --public-key $PubKey
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host ("Installing " + "engiaxis-connector-suite" + " into DeepSeek Harness profile [" + $Profile + "]...") -ForegroundColor Cyan
if (Get-Command $DshCommand -ErrorAction SilentlyContinue) {
  & $DshCommand plugin --profile $Profile add $BundleRoot
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  Write-Host "[OK] Installed engiaxis-connector-suite into profile '$Profile'." -ForegroundColor Green
  Write-Host ("Start DeepSeek Harness: " + $DshCommand + " --profile " + $Profile) -ForegroundColor Cyan
} else {
  Write-Host "dsh CLI not found on PATH." -ForegroundColor Yellow
  Write-Host "Install this bundle manually via DeepSeek Harness -> Plugins -> Install Local Bundle, or run:"
  Write-Host ("  dsh plugin --profile " + $Profile + " add `"$BundleRoot`"")
}
