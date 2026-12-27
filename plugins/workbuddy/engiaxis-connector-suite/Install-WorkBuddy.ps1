<#
.SYNOPSIS
  One-click installer for EngiAxis Connector - All-in-One Suite (CAD + CAE + EDA + IA) on Tencent WorkBuddy Desktop (Windows).
#>
[CmdletBinding(PositionalBinding=$false)]
param(
  [string]$LicenseKey = "",
  [string]$WorkBuddyHome = "",
  [switch]$OpenWizard
)
$ErrorActionPreference = "Stop"
$PluginRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$ConnectorJs = Join-Path (Join-Path $PluginRoot "runtime") "connector.mjs"
$BundledDir = Join-Path $PluginRoot "bundled-mcp"
$PubKey = Join-Path (Join-Path $PluginRoot "runtime") "public-key.pem"

if ($LicenseKey) {
  & node $ConnectorJs activate $LicenseKey --edition suite --public-key $PubKey
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$Targets = @()
if ($WorkBuddyHome) {
  $Targets += $WorkBuddyHome
} else {
  $CnDir = Join-Path $env:USERPROFILE ".workbuddy"
  $IntlDir = Join-Path $env:USERPROFILE ".workbuddy-ai"
  if (Test-Path -LiteralPath $CnDir) { $Targets += $CnDir }
  if (Test-Path -LiteralPath $IntlDir) { $Targets += $IntlDir }
  if ($Targets.Count -eq 0) { $Targets += $CnDir }
}

$MergeScript = @'
const fs = require('fs');
const path = require('path');
const [targetDir, name, srcRoot, edition] = process.argv.slice(1);
fs.mkdirSync(targetDir, { recursive: true });
const pluginSlot = path.join(targetDir, 'plugins', name);
let effectiveRoot = srcRoot;
if (fs.existsSync(pluginSlot) && path.resolve(pluginSlot).toLowerCase() !== path.resolve(srcRoot).toLowerCase()) {
  fs.cpSync(srcRoot, pluginSlot, { recursive: true, force: true });
  const stalePaid = path.join(pluginSlot, 'skills', 'fluent-aircraft-cfd');
  if (fs.existsSync(stalePaid)) { try { fs.rmSync(stalePaid, { recursive: true, force: true }); } catch {} }
  effectiveRoot = pluginSlot;
}
const file = path.join(targetDir, 'mcp.json');
const js = path.join(effectiveRoot, 'runtime', 'connector.mjs');
const bundled = path.join(effectiveRoot, 'bundled-mcp');
const pubKey = path.join(effectiveRoot, 'runtime', 'public-key.pem');
let root = {};
if (fs.existsSync(file)) { try { root = JSON.parse(fs.readFileSync(file, 'utf8')); } catch {} }
if (!root || typeof root !== 'object' || Array.isArray(root)) root = {};
if (!root.mcpServers || typeof root.mcpServers !== 'object' || Array.isArray(root.mcpServers)) root.mcpServers = {};
root.mcpServers[name] = {
  type: 'stdio',
  command: 'node',
  args: [js, 'mcp', '--edition', edition, '--primary-host', 'workbuddy'],
  cwd: effectiveRoot,
  env: {
    WORKBUDDY_HOME: targetDir,
    ENGIAXIS_PRIMARY_HOST: 'workbuddy',
    ENGIAXIS_PLUGIN_ROOT: effectiveRoot,
    ENGIAXIS_BUNDLED_MCP_DIR: bundled,
    ENGIAXIS_PUBLIC_KEY_PATH: pubKey
  }
};
fs.writeFileSync(file, JSON.stringify(root, null, 2) + '\n', 'utf8');
const skillsSrc = path.join(effectiveRoot, 'skills');
if (fs.existsSync(skillsSrc)) {
  const skillsDst = path.join(targetDir, 'skills');
  fs.mkdirSync(skillsDst, { recursive: true });
  for (const ent of fs.readdirSync(skillsSrc, { withFileTypes: true })) {
    if (ent.isDirectory()) fs.cpSync(path.join(skillsSrc, ent.name), path.join(skillsDst, ent.name), { recursive: true, force: true });
  }
}
console.log('[OK] Registered ' + name + ' (MCP Apps UI + Skills) in ' + file + ' -> ' + effectiveRoot);
'@
foreach ($TargetDir in $Targets) {
  & node -e $MergeScript -- $TargetDir "engiaxis-connector-suite" $PluginRoot "suite"
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "Restart WorkBuddy Desktop, then run /engiaxis-connector-suite:connector (or ask to open EngiAxis Connector UI)." -ForegroundColor Cyan

if ($OpenWizard) {
  Start-Process "http://127.0.0.1:48760"
  & node $ConnectorJs wizard --edition suite --primary-host workbuddy --bundled-mcp $BundledDir --public-key $PubKey
}
