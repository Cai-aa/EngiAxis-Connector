# EngiAxis Connector — All-in-One Suite (CAD + CAE + EDA + IA) — Tencent WorkBuddy Desktop Plugin

EngiAxis 工程连接器 · 全能版（CAD + CAE + EDA + 工业自动化） · `v1.6.42` · SKU `EA-CONN-SUITE`

## Features / 核心特性

- **Persistent Right-Tab Browser Docking + Native MCP Apps UI**: Starts a token-authenticated loopback workspace with a fixed preferred port and per-user persisted token (`http://127.0.0.1:48765/?token=...`, stored under `~/.engiaxis-connector/workbuddy-ui-token`) so you can click once to dock it in WorkBuddy's native right-hand multi-tab browser and reuse the exact same URL across computer or WorkBuddy restarts.
- **3-Tier Skills Management**: Manage `~/.workbuddy-ai/skills` + `~/.agents/skills`, 6 free engineering templates, and license-gated domain Skills (such as `fluent-aircraft-cfd`) in both Split and Bento views.
- **One-Click Online Auto-Update**: Check and apply new releases directly from 「授权与设置」 via GitHub Releases ZIP (SHA-256) or `npmmirror` mirror tarball while preserving license & settings.
- **Direct `~/.workbuddy-ai/mcp.json` Sync**: One-click setup, enable/disable toggle, probe, and uninstall write directly into WorkBuddy Desktop's MCP config.
- **Slash Command**: Run `/engiaxis-connector-suite:connector` or ask *"打开 EngiAxis 软件连接面板"* to launch and dock the visual workspace anytime.

## Quick Install / 快速安装

### Method 1: WorkBuddy Plugin Marketplace (Recommended)

In WorkBuddy Desktop / CodeBuddy, add the marketplace or import this plugin folder containing `.codebuddy-plugin/plugin.json`:

```text
/plugin marketplace add Cai-aa/EngiAxis-Connector
/plugin install engiaxis-connector-suite
```

### Method 2: One-Click PowerShell / Shell Script

```powershell
.\Install-WorkBuddy.ps1
# Optional: open standalone browser wizard immediately
.\Install-WorkBuddy.ps1 -OpenWizard
```

## Supported Engineering Software (29)

- **SolidWorks** (SolidWorks) — `solidworks`
- **CATIA V5** (CATIA V5) — `catia`
- **UG / Siemens NX** (UG / Siemens NX) — `nx`
- **Creo Parametric** (Creo Parametric) — `creo`
- **Inventor** (Inventor) — `inventor`
- **AutoCAD** (AutoCAD) — `autocad`
- **Autodesk Fusion** (Autodesk Fusion) — `fusion`
- **EPLAN** (EPLAN) — `eplan`
- **Abaqus** (Abaqus) — `abaqus`
- **Ansys Workbench** (Ansys Workbench) — `ansys-workbench`
- **Ansys Fluent** (Ansys Fluent) — `ansys-fluent`
- **Ansys Electronics Desktop** (Ansys Electronics Desktop (AEDT)) — `ansys-aedt`
- **COMSOL Multiphysics** (COMSOL Multiphysics) — `comsol`
- **CST Studio Suite** (CST Studio Suite) — `cst`
- **BETA CAE ANSA** (BETA CAE ANSA) — `ansa`
- **HyperWorks** (HyperWorks) — `hyperworks`
- **STAR-CCM+** (STAR-CCM+) — `star-ccm`
- **FloTHERM** (FloTHERM) — `flotherm`
- **Adams** (Adams) — `adams`
- **FLAC3D** (FLAC3D) — `flac3d`
- **CalculiX** (CalculiX (开源有限元)) — `calculix`
- **EasyEDA Pro (JLC EDA)** (嘉立创EDA 专业版 (EasyEDA Pro)) — `easyeda-pro`
- **KiCad** (KiCad) — `kicad`
- **Altium Designer** (Altium Designer) — `altium-designer`
- **Keysight ADS** (Keysight ADS (先进设计系统)) — `ads`
- **Siemens TIA PLC** (西门子博途 PLC) — `siemens-tia-plc`
- **Siemens TIA HMI** (西门子博途 HMI) — `siemens-tia-hmi`
- **Upper Computer (Visual Studio)** (上位机（Visual Studio）) — `siemens-upper-computer`
- **CAXA 2D Exchange** (CAXA 电子图板 (2D)) — `caxa-cad-2d`
