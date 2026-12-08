# EngiAxis Connector — CAD Edition — Tencent WorkBuddy Desktop Plugin

EngiAxis 工程连接器 · CAD 版 · `v1.6.18` · SKU `EA-CONN-CAD`

## Features / 核心特性

- **Persistent Right-Tab Browser Docking + Native MCP Apps UI**: Starts a token-authenticated loopback workspace with a fixed preferred port and per-user persisted token (`http://127.0.0.1:48765/?token=...`, stored under `~/.engiaxis-connector/workbuddy-ui-token`) so you can click once to dock it in WorkBuddy's native right-hand multi-tab browser and reuse the exact same URL across computer or WorkBuddy restarts.
- **3-Tier Skills Management**: Manage `~/.workbuddy-ai/skills` + `~/.agents/skills`, 6 free engineering templates, and license-gated commercial Skills (such as `fluent-aircraft-cfd`) in both Split and Bento views.
- **One-Click Online Auto-Update**: Check and apply new releases directly from 「授权与设置」 via GitHub Releases ZIP (SHA-256) or `npmmirror` mirror tarball while preserving license & settings.
- **Direct `~/.workbuddy-ai/mcp.json` Sync**: One-click setup, enable/disable toggle, probe, and uninstall write directly into WorkBuddy Desktop's MCP config.
- **Slash Command**: Run `/engiaxis-connector-cad:connector` or ask *"打开 EngiAxis 软件连接面板"* to launch and dock the visual workspace anytime.

## Quick Install / 快速安装

### Method 1: WorkBuddy Plugin Marketplace (Recommended)

In WorkBuddy Desktop / CodeBuddy, add the marketplace or import this plugin folder containing `.codebuddy-plugin/plugin.json`:

```text
/plugin marketplace add Cai-aa/EngiAxis-Connector
/plugin install engiaxis-connector-cad
```

### Method 2: One-Click PowerShell / Shell Script

```powershell
.\Install-WorkBuddy.ps1
# Optional: open standalone browser wizard immediately
.\Install-WorkBuddy.ps1 -OpenWizard
```

## Supported Engineering Software (8)

- **SolidWorks** (SolidWorks) — `solidworks`
- **CATIA V5** (CATIA V5) — `catia`
- **UG / Siemens NX** (UG / Siemens NX) — `nx`
- **Creo Parametric** (Creo Parametric) — `creo`
- **Inventor** (Inventor) — `inventor`
- **AutoCAD** (AutoCAD) — `autocad`
- **Autodesk Fusion** (Autodesk Fusion) — `fusion`
- **EPLAN** (EPLAN) — `eplan`
