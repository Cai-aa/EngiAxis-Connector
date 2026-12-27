<#
.SYNOPSIS
  Uninstall EngiAxis Connector - All-in-One Suite (CAD + CAE + EDA + IA) from Tencent WorkBuddy Desktop (Windows).
#>
[CmdletBinding(PositionalBinding=$false)]
param(
  [string]$WorkBuddyHome = ""
)
$ErrorActionPreference = "Stop"
if ($WorkBuddyHome) {
  $TargetDir = $WorkBuddyHome
} elseif (Test-Path (Join-Path $env:USERPROFILE ".workbuddy-ai")) {
  $TargetDir = Join-Path $env:USERPROFILE ".workbuddy-ai"
} else {
  $TargetDir = Join-Path $env:USERPROFILE ".workbuddy"
}
$McpJsonPath = Join-Path $TargetDir "mcp.json"
if (Test-Path -LiteralPath $McpJsonPath) {
  $RemoveScript = @'
const fs = require('fs');
const [file, name] = process.argv.slice(1);
try {
  const root = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (root && root.mcpServers && name in root.mcpServers) {
    delete root.mcpServers[name];
    fs.writeFileSync(file, JSON.stringify(root, null, 2) + '\n', 'utf8');
  }
} catch {}
'@
  & node -e $RemoveScript -- $McpJsonPath "engiaxis-connector-suite"
}
Write-Host "[OK] Removed engiaxis-connector-suite from $McpJsonPath" -ForegroundColor Green
