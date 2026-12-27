<#
.SYNOPSIS
  Remove synced base skills and local URL preset for EngiAxis Connector - All-in-One Suite (CAD + CAE + EDA + IA) on Doubao Desktop (Windows).
#>
[CmdletBinding(PositionalBinding=$false)]
param(
  [string]$DoubaoUserDataDir = ""
)
$ErrorActionPreference = "Stop"
$PluginRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$TokenFile = Join-Path (Join-Path $env:USERPROFILE ".engiaxis-connector") "doubao-ui-token"
if (Test-Path -LiteralPath $TokenFile) {
  try {
    $Tok = (Get-Content -LiteralPath $TokenFile -Raw).Trim()
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:48766/api/shutdown" -Headers @{ "x-connector-token" = $Tok } -TimeoutSec 2 -ErrorAction SilentlyContinue | Out-Null
  } catch {}
}
try {
  Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "EngiAxisDoubaoUI-suite" -ErrorAction SilentlyContinue
} catch {}
$UiVbs = Join-Path $PluginRoot "engiaxis-doubao-ui.vbs"
if (Test-Path -LiteralPath $UiVbs) { Remove-Item -LiteralPath $UiVbs -Force }
$LocalUrlFile = Join-Path (Join-Path $PluginRoot "doubao-extension") "local-url.json"
if (Test-Path -LiteralPath $LocalUrlFile) { Remove-Item -LiteralPath $LocalUrlFile -Force }
$McpGenFile = Join-Path $PluginRoot "doubao-mcp-config.json"
if (Test-Path -LiteralPath $McpGenFile) { Remove-Item -LiteralPath $McpGenFile -Force }
Write-Host "[OK] Cleaned generated Doubao helper files for engiaxis-connector-suite. Remove the custom connector inside Doubao settings if desired." -ForegroundColor Green
