# EngiAxis Connector — Industrial Automation Edition — Tencent WorkBuddy Desktop Plugin

EngiAxis 工程连接器 · 工业自动化版 · `v1.18.2-beta.1` · SKU `EA-CONN-IA`

## Features / 核心特性

- **Persistent Right-Tab Browser Docking + Native MCP Apps UI**: Starts a token-authenticated loopback workspace with an edition-dedicated fixed preferred port and per-user persisted token (`http://127.0.0.1:48774/?token=...`, stored under `~/.engiaxis-connector/`) so multiple editions can coexist and dock side-by-side in WorkBuddy's right-hand multi-tab browser across restarts.
- **3-Tier Skills Management**: Manage `~/.workbuddy-ai/skills` + `~/.agents/skills`, 6 free engineering templates, and license-gated domain Skills (such as `fluent-aircraft-cfd`) in both Split and Bento views.
- **One-Click Online Auto-Update**: Check and apply new releases directly from 「授权与设置」 via GitHub Releases ZIP (SHA-256) or `npmmirror` mirror tarball while preserving license & settings.
- **Direct `~/.workbuddy-ai/mcp.json` Sync**: One-click setup, enable/disable toggle, probe, and uninstall write directly into WorkBuddy Desktop's MCP config.
- **Slash Command**: Run `/engiaxis-connector-ia:connector` or ask *"打开 EngiAxis 软件连接面板"* to launch and dock the visual workspace anytime.

## Quick Install / 快速安装

> **Desktop Client Required / 必须使用桌面端**：Install inside **WorkBuddy Desktop** (not a web browser tab).

### Method 1: WorkBuddy Plugin Marketplace (Recommended / 推荐)

**重要：以下两条命令必须分两次依次发送，切勿合并在同一条消息中；安装完成后重启 WorkBuddy：**
**Important: Send these two commands as two separate messages in order (do NOT paste both in one message), then restart WorkBuddy:**

1. First message / 第 1 条消息：
```text
/plugin marketplace add Cai-aa/EngiAxis-Connector
```
2. Second message (after step 1 completes) / 第 2 条消息（等第 1 步完成后再发）：
```text
/plugin install engiaxis-connector-ia
```
3. **Restart WorkBuddy Desktop / 重启 WorkBuddy 桌面端**，then send `/engiaxis-connector-ia:connector` to open the panel.

> Exact edition package names / 精确版本包名：`engiaxis-connector-cad` / `engiaxis-connector-cae` / `engiaxis-connector-eda` / `engiaxis-connector-ia` / `engiaxis-connector-trio` / `engiaxis-connector-suite`.

### Method 2: One-Click PowerShell / Shell Script

```powershell
.\Install-WorkBuddy.ps1
# Optional: open standalone browser wizard immediately
.\Install-WorkBuddy.ps1 -OpenWizard
```

## Supported Engineering Software (8)

- **EPLAN** (EPLAN) — `eplan`
- **Siemens TIA PLC** (西门子博途 PLC) — `siemens-tia-plc`
- **Siemens TIA HMI** (西门子博途 HMI) — `siemens-tia-hmi`
- **Upper Computer (Visual Studio)** (上位机（Visual Studio）) — `siemens-upper-computer`
- **CAXA 2D Exchange** (CAXA 电子图板 (2D)) — `caxa-cad-2d`
- **Inovance Offline Review** (汇川离线点表审阅) — `inovance-offline-review`
- **PCSCHEMATIC Automation V17** (PCSCHEMATIC 电气自动化 V17) — `pcschematic-automation`
- **ABB RobotStudio Offline** (ABB RobotStudio 离线仿真) — `robotstudio-offline`
