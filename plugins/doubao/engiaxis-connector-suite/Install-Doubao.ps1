<#
.SYNOPSIS
  One-click setup for EngiAxis Connector - All-in-One Suite (CAD + CAE + EDA + IA) on Doubao Desktop (Windows).
#>
[CmdletBinding(PositionalBinding=$false)]
param(
  [string]$LicenseKey = "",
  [string]$DoubaoUserDataDir = "",
  [switch]$NoClipboard,
  [switch]$NoAutoStart,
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

$UserData = if ($DoubaoUserDataDir) { $DoubaoUserDataDir } else { Join-Path (Join-Path $env:LOCALAPPDATA "Doubao") "User Data" }

$SetupScript = @'
const fs = require('fs');
const path = require('path');
const os = require('os');
const { execFileSync } = require('child_process');
const [pluginRoot, connectorJs, bundledDir, pubKey, userData, serverName, edition] = process.argv.slice(2);
const homeDir = process.env.ENGIAXIS_CONNECTOR_HOME || path.join(os.homedir(), '.engiaxis-connector');
fs.mkdirSync(homeDir, { recursive: true });

// 1. Materialize zero-arg, zero-env Doubao launcher (.cmd + doubao-mcp.mjs) pinned to current node.exe
const entryMjsPath = path.join(pluginRoot, 'doubao-mcp.mjs');
const entryMjs = [
  '// Zero-arg, zero-env MCP entry for Doubao Desktop.',
  "import { dirname, join } from 'node:path'",
  "import { fileURLToPath, pathToFileURL } from 'node:url'",
  'const pluginRoot = dirname(fileURLToPath(import.meta.url))',
  "process.env.ENGIAXIS_PRIMARY_HOST ||= 'doubao'",
  'process.env.ENGIAXIS_PLUGIN_ROOT ||= pluginRoot',
  "process.env.ENGIAXIS_BUNDLED_MCP_DIR ||= join(pluginRoot, 'bundled-mcp')",
  "process.env.ENGIAXIS_PUBLIC_KEY_PATH ||= join(pluginRoot, 'runtime', 'public-key.pem')",
  `process.argv.splice(2, 0, 'mcp', '--edition', ${JSON.stringify(edition)}, '--primary-host', 'doubao')`,
  "await import(pathToFileURL(join(pluginRoot, 'runtime', 'connector.mjs')).href)",
  ''
].join('\n');
fs.writeFileSync(entryMjsPath, entryMjs, 'utf8');
const nodeExe = process.execPath;
const escapedNode = nodeExe.replace(/%/g, '%%');
const cmdLines = ['@echo off', 'setlocal'];
if (/[^\x00-\x7F]/.test(nodeExe)) cmdLines.push('chcp 65001 >nul');
cmdLines.push(`set "NODE_EXE=${escapedNode}"`, 'if not exist "%NODE_EXE%" set "NODE_EXE=node"', '"%NODE_EXE%" "%~dp0doubao-mcp.mjs"', '');
const launcherCmdPath = path.join(pluginRoot, 'engiaxis-doubao.cmd');
fs.writeFileSync(launcherCmdPath, cmdLines.join('\r\n'), 'utf8');
const vbsEsc = (s) => s.replace(/"/g, '""');
const uiVbsPath = path.join(pluginRoot, 'engiaxis-doubao-ui.vbs');
const uiVbsCmd = `""${vbsEsc(nodeExe)}"" ""${vbsEsc(connectorJs)}"" doubao-ui --edition ${edition} --primary-host doubao`;
fs.writeFileSync(uiVbsPath, ["' Silent background UI server launcher for EngiAxis Connector (Doubao Desktop).", 'Set WshShell = CreateObject("WScript.Shell")', `WshShell.Run "${uiVbsCmd}", 0, False`, ''].join('\r\n'), 'utf8');

// 2. Generate simplified single-command MCP JSON reference (0 args, 0 env vars)
const mcpEntry = {
  mcpServers: {
    [serverName]: {
      type: 'stdio',
      command: launcherCmdPath,
      args: []
    }
  }
};
const mcpOutPath = path.join(pluginRoot, 'doubao-mcp-config.json');
fs.writeFileSync(mcpOutPath, JSON.stringify(mcpEntry, null, 2) + '\n', 'utf8');

// 3. Ensure persistent fixed UI token & write doubao-extension/local-url.json
const fixedUrl = execFileSync(process.execPath, [connectorJs, 'doubao-url', '--edition', edition], { encoding: 'utf8' }).trim();
const extDir = path.join(pluginRoot, 'doubao-extension');
if (fs.existsSync(extDir) && fixedUrl) {
  fs.writeFileSync(path.join(extDir, 'local-url.json'), JSON.stringify({ url: fixedUrl }, null, 2) + '\n', 'utf8');
}

// 4. Sync portable SKILL.md folders into Doubao active profile(s) .user_skills
const skillsSrc = path.join(pluginRoot, 'skills');
const syncedTargets = [];
if (fs.existsSync(skillsSrc) && fs.existsSync(userData)) {
  const profiles = [];
  try {
    const lsPath = path.join(userData, 'Local State');
    if (fs.existsSync(lsPath)) {
      const ls = JSON.parse(fs.readFileSync(lsPath, 'utf8'));
      const p = ls && ls.profile;
      if (p && Array.isArray(p.last_active_profiles)) profiles.push(...p.last_active_profiles);
      if (p && typeof p.last_used === 'string') profiles.push(p.last_used);
    }
  } catch {}
  try {
    for (const ent of fs.readdirSync(userData, { withFileTypes: true })) {
      if (ent.isDirectory() && (ent.name === 'Default' || /^Profile \d+$/i.test(ent.name))) profiles.push(ent.name);
    }
  } catch {}
  const uniqueProfiles = [...new Set(profiles)];
  for (const prof of uniqueProfiles) {
    const ws = path.join(userData, prof, '.doubao', 'agent_mode', 'workspace');
    if (!fs.existsSync(ws)) continue;
    const dstRoot = path.join(ws, '.user_skills');
    fs.mkdirSync(dstRoot, { recursive: true });
    for (const sk of fs.readdirSync(skillsSrc, { withFileTypes: true })) {
      if (!sk.isDirectory()) continue;
      fs.cpSync(path.join(skillsSrc, sk.name), path.join(dstRoot, sk.name), { recursive: true, force: true });
    }
    syncedTargets.push(dstRoot);
  }
}
console.log(JSON.stringify({ launcherCmdPath, entryMjsPath, uiVbsPath, mcpOutPath, fixedUrl, extDir, syncedTargets }));
'@
$SetupOut = ($SetupScript | & node - $PluginRoot $ConnectorJs $BundledDir $PubKey $UserData "engiaxis-connector-suite" "suite") -join "`n"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$Parsed = $SetupOut | ConvertFrom-Json

# 5. Register silent user-level Windows login auto-start & start always-on loopback UI service
$AutoStartRegistered = $false
if (-not $NoAutoStart) {
  try {
    $RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    if (-not (Test-Path $RunKey)) { New-Item -Path $RunKey -Force | Out-Null }
    $RunValue = 'wscript.exe //B "' + $Parsed.uiVbsPath + '"'
    Set-ItemProperty -Path $RunKey -Name "EngiAxisDoubaoUI-suite" -Value $RunValue
    $AutoStartRegistered = $true
  } catch {}
}
try {
  Start-Process -FilePath "wscript.exe" -ArgumentList @("//B", $Parsed.uiVbsPath) -WindowStyle Hidden
} catch {}
$UiOnline = $false
for ($i = 0; $i -lt 15; $i++) {
  Start-Sleep -Milliseconds 250
  try {
    $h = Invoke-RestMethod -Uri "http://127.0.0.1:48766/health" -TimeoutSec 1 -ErrorAction Stop
    if ($h -and $h.ok) { $UiOnline = $true; break }
  } catch {}
}

if (-not $NoClipboard) {
  try {
    Set-Clipboard -Value $Parsed.launcherCmdPath
    Write-Host "[OK] Copied 1-line Doubao STDIO command to clipboard (0 args, 0 env vars)." -ForegroundColor Green
  } catch {}
}

Write-Host "[OK] Prepared engiaxis-connector-suite for Doubao Desktop." -ForegroundColor Green
Write-Host ("  1-Line Command : " + $Parsed.launcherCmdPath) -ForegroundColor Cyan
Write-Host ("  Fallback Entry : node " + $Parsed.entryMjsPath + " (0 env vars)") -ForegroundColor DarkCyan
Write-Host ("  MCP JSON file  : " + $Parsed.mcpOutPath) -ForegroundColor Cyan
Write-Host ("  Fixed UI URL   : " + $Parsed.fixedUrl) -ForegroundColor Cyan
$UiStatus = if ($UiOnline) { "ONLINE (http://127.0.0.1:48766)" } else { "starting..." }
if ($AutoStartRegistered) { $UiStatus = $UiStatus + " + Windows login auto-start enabled" }
Write-Host ("  Always-On UI   : " + $UiStatus) -ForegroundColor Green
Write-Host ("  MV3 SidePanel  : " + $Parsed.extDir) -ForegroundColor Cyan
if ($Parsed.syncedTargets.Count -gt 0) {
  Write-Host ("  Synced Skills  : " + ($Parsed.syncedTargets -join ", ")) -ForegroundColor Green
}
Write-Host ""
Write-Host "In Doubao Desktop (Local PC mode) -> Connectors -> Add Custom Connector (STDIO):" -ForegroundColor Yellow
Write-Host "  1. Name      : engiaxis-connector-suite" -ForegroundColor Yellow
Write-Host "  2. Transport : STDIO" -ForegroundColor Yellow
Write-Host ("  3. Command   : " + $Parsed.launcherCmdPath + "  (already copied -> Ctrl+V)") -ForegroundColor Yellow
Write-Host "  4. Args / Env: Leave ALL empty!" -ForegroundColor Yellow

if ($OpenWizard) {
  Start-Process "http://127.0.0.1:48760"
  & node $ConnectorJs wizard --edition suite --primary-host doubao --bundled-mcp $BundledDir --public-key $PubKey
}
