# EngiAxis Connector — Industrial Automation Edition — Tencent WorkBuddy Desktop Plugin

EngiAxis 工程连接器 · 工业自动化版 · `v1.6.49` · SKU `EA-CONN-IA`

## Features / 核心特性

- **Persistent Right-Tab Browser Docking + Native MCP Apps UI**: Starts a token-authenticated loopback workspace with a fixed preferred port and per-user persisted token (`http://127.0.0.1:48765/?token=...`, stored under `~/.engiaxis-connector/workbuddy-ui-token`) so you can click once to dock it in WorkBuddy's native right-hand multi-tab browser and reuse the exact same URL across computer or WorkBuddy restarts.
- **3-Tier Skills Management**: Manage `~/.workbuddy-ai/skills` + `~/.agents/skills`, 6 free engineering templates, and license-gated domain Skills (such as `fluent-aircraft-cfd`) in both Split and Bento views.
- **One-Click Online Auto-Update**: Check and apply new releases directly from 「授权与设置」 via GitHub Releases ZIP (SHA-256) or `npmmirror` mirror tarball while preserving license & settings.
- **Direct `~/.workbuddy-ai/mcp.json` Sync**: One-click setup, enable/disable toggle, probe, and uninstall write directly into WorkBuddy Desktop's MCP config.
- **Slash Command**: Run `/engiaxis-connector-ia:connector` or ask *"打开 EngiAxis 软件连接面板"* to launch and dock the visual workspace anytime.

## Quick Install / 快速安装

### Method 1: WorkBuddy Plugin Marketplace (Recommended)

In WorkBuddy Desktop / CodeBuddy, add the marketplace or import this plugin folder containing `.codebuddy-plugin/plugin.json`:

```text
/plugin marketplace add Cai-aa/EngiAxis-Connector
/plugin install engiaxis-connector-ia
```

### Method 2: One-Click PowerShell / Shell Script

```powershell
.\Install-WorkBuddy.ps1
# Optional: open standalone browser wizard immediately
.\Install-WorkBuddy.ps1 -OpenWizard
```

## Supported Engineering Software (5)

- **EPLAN** (EPLAN) — `eplan`
- **Siemens TIA PLC** (西门子博途 PLC) — `siemens-tia-plc`
- **Siemens TIA HMI** (西门子博途 HMI) — `siemens-tia-hmi`
- **Upper Computer (Visual Studio)** (上位机（Visual Studio）) — `siemens-upper-computer`
- **CAXA 2D Exchange** (CAXA 电子图板 (2D)) — `caxa-cad-2d`
