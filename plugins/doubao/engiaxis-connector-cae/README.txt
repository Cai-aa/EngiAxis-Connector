====================================================================
EngiAxis Connector — CAE Edition
EngiAxis 工程连接器 · CAE 版
SKU: EA-CONN-CAE | Version: v1.18.1-beta.1 | Target: doubao
====================================================================

Included Engineering Software Adapters:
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

Quick Start:
  1. Run .\Install-Doubao.ps1 (creates 0-arg engiaxis-doubao.cmd & copies the 1-line path to clipboard), paste into Doubao -> Custom Connector (STDIO, leave Args & Env empty!), and open the Fixed UI URL or load doubao-extension/
  2. Activate your offline license key (EA1.xxx) in the Setup Wizard or ask the AI to call connector_activate_license.
  3. Run Setup on your installed CAD / CAE / EDA software.

Visual Configuration Wizard (anytime):
  node runtime\connector.mjs wizard --edition cae

Trademark Notice:
  EngiAxis Connector is an independent third-party integration tool and is not affiliated
  with, endorsed by, or sponsored by any CAD/CAE/EDA software vendor. All product names
  are referenced for compatibility only and remain the trademarks of their respective owners.
