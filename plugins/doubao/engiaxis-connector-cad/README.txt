====================================================================
EngiAxis Connector — CAD Edition
EngiAxis 工程连接器 · CAD 版
SKU: EA-CONN-CAD | Version: v1.18.1-beta.1 | Target: doubao
====================================================================

Included Engineering Software Adapters:
  - SolidWorks (SolidWorks) [solidworks]
  - CATIA V5 (CATIA V5) [catia]
  - UG / Siemens NX (UG / Siemens NX) [nx]
  - Creo Parametric (Creo Parametric) [creo]
  - Inventor (Inventor) [inventor]
  - AutoCAD (AutoCAD) [autocad]
  - Autodesk Fusion (Autodesk Fusion) [fusion]
  - EPLAN (EPLAN) [eplan]

Quick Start:
  1. Run .\Install-Doubao.ps1 (creates 0-arg engiaxis-doubao.cmd & copies the 1-line path to clipboard), paste into Doubao -> Custom Connector (STDIO, leave Args & Env empty!), and open the Fixed UI URL or load doubao-extension/
  2. Activate your offline license key (EA1.xxx) in the Setup Wizard or ask the AI to call connector_activate_license.
  3. Run Setup on your installed CAD / CAE / EDA software.

Visual Configuration Wizard (anytime):
  node runtime\connector.mjs wizard --edition cad

Trademark Notice:
  EngiAxis Connector is an independent third-party integration tool and is not affiliated
  with, endorsed by, or sponsored by any CAD/CAE/EDA software vendor. All product names
  are referenced for compatibility only and remain the trademarks of their respective owners.
