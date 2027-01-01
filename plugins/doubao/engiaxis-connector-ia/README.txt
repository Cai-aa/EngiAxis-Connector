====================================================================
EngiAxis Connector — Industrial Automation Edition
EngiAxis 工程连接器 · 工业自动化版
SKU: EA-CONN-IA | Version: v1.18.2-beta.1 | Target: doubao
====================================================================

Included Engineering Software Adapters:
  - EPLAN (EPLAN) [eplan]
  - Siemens TIA PLC (西门子博途 PLC) [siemens-tia-plc]
  - Siemens TIA HMI (西门子博途 HMI) [siemens-tia-hmi]
  - Upper Computer (Visual Studio) (上位机（Visual Studio）) [siemens-upper-computer]
  - CAXA 2D Exchange (CAXA 电子图板 (2D)) [caxa-cad-2d]
  - Inovance Offline Review (汇川离线点表审阅) [inovance-offline-review]
  - PCSCHEMATIC Automation V17 (PCSCHEMATIC 电气自动化 V17) [pcschematic-automation]
  - ABB RobotStudio Offline (ABB RobotStudio 离线仿真) [robotstudio-offline]

Quick Start:
  1. Run .\Install-Doubao.ps1 (creates 0-arg engiaxis-doubao.cmd & copies the 1-line path to clipboard), paste into Doubao -> Custom Connector (STDIO, leave Args & Env empty!), and open the Fixed UI URL or load doubao-extension/
  2. Activate your offline license key (EA1.xxx) in the Setup Wizard or ask the AI to call connector_activate_license.
  3. Run Setup on your installed CAD / CAE / EDA software.

Visual Configuration Wizard (anytime):
  node runtime\connector.mjs wizard --edition ia

Trademark Notice:
  EngiAxis Connector is an independent third-party integration tool and is not affiliated
  with, endorsed by, or sponsored by any CAD/CAE/EDA software vendor. All product names
  are referenced for compatibility only and remain the trademarks of their respective owners.
