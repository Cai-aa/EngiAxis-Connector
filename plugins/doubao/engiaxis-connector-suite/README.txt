====================================================================
EngiAxis Connector — All-in-One Suite (CAD + CAE + EDA + IA)
EngiAxis 工程连接器 · 全能版（CAD + CAE + EDA + 工业自动化）
SKU: EA-CONN-SUITE | Version: v1.18.2-beta.1 | Target: doubao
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
  - Abaqus (Abaqus) [abaqus]
  - Ansys Workbench (Ansys Workbench) [ansys-workbench]
  - Ansys Fluent (Ansys Fluent) [ansys-fluent]
  - Ansys ICEM CFD (Ansys ICEM CFD) [ansys-icem]
  - Ansys Electronics Desktop (Ansys Electronics Desktop (AEDT)) [ansys-aedt]
  - COMSOL Multiphysics (COMSOL Multiphysics) [comsol]
  - CST Studio Suite (CST Studio Suite) [cst]
  - BETA CAE ANSA (BETA CAE ANSA) [ansa]
  - HyperWorks (HyperWorks) [hyperworks]
  - STAR-CCM+ (STAR-CCM+) [star-ccm]
  - FloTHERM (FloTHERM) [flotherm]
  - Adams (Adams) [adams]
  - FLAC3D (FLAC3D) [flac3d]
  - CalculiX (CalculiX (开源有限元)) [calculix]
  - DIgSILENT PowerFactory (PowerFactory 电力系统仿真) [powerfactory]
  - EasyEDA Pro (JLC EDA) (嘉立创EDA 专业版 (EasyEDA Pro)) [easyeda-pro]
  - KiCad (KiCad) [kicad]
  - Altium Designer (Altium Designer) [altium-designer]
  - Keysight ADS (Keysight ADS (先进设计系统)) [ads]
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
  node runtime\connector.mjs wizard --edition suite

Trademark Notice:
  EngiAxis Connector is an independent third-party integration tool and is not affiliated
  with, endorsed by, or sponsored by any CAD/CAE/EDA software vendor. All product names
  are referenced for compatibility only and remain the trademarks of their respective owners.
