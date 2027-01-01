====================================================================
EngiAxis Connector — EDA Edition
EngiAxis 工程连接器 · EDA 版
SKU: EA-CONN-EDA | Version: v1.18.2-beta.1 | Target: doubao
====================================================================

Included Engineering Software Adapters:
  - EasyEDA Pro (JLC EDA) (嘉立创EDA 专业版 (EasyEDA Pro)) [easyeda-pro]
  - KiCad (KiCad) [kicad]
  - Altium Designer (Altium Designer) [altium-designer]
  - Keysight ADS (Keysight ADS (先进设计系统)) [ads]

Quick Start:
  1. Run .\Install-Doubao.ps1 (creates 0-arg engiaxis-doubao.cmd & copies the 1-line path to clipboard), paste into Doubao -> Custom Connector (STDIO, leave Args & Env empty!), and open the Fixed UI URL or load doubao-extension/
  2. Activate your offline license key (EA1.xxx) in the Setup Wizard or ask the AI to call connector_activate_license.
  3. Run Setup on your installed CAD / CAE / EDA software.

Visual Configuration Wizard (anytime):
  node runtime\connector.mjs wizard --edition eda

Trademark Notice:
  EngiAxis Connector is an independent third-party integration tool and is not affiliated
  with, endorsed by, or sponsored by any CAD/CAE/EDA software vendor. All product names
  are referenced for compatibility only and remain the trademarks of their respective owners.
