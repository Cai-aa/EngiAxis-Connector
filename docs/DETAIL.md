# EngiAxis Connector — All-in-One Suite (CAD + CAE + EDA + IA)

> Version `v1.18.2-beta.1` · SKU `EA-CONN-SUITE` · Package `engiaxis-connector-suite`

> ✅ **Multi-Edition Coexistence & Independent Activation**: Every `engiaxis-connector-*` edition uses isolated sidebar slots, routes, and per-edition license storage (`~/.engiaxis-connector/licenses/<edition>.key`), so you can install multiple editions side-by-side (e.g. `cad` + `eda`) and activate each independently without collisions.
> 💡 **Installing right after a release**: DeepSeek Harness uses pnpm's 24h cooldown; to install the latest release immediately, specify `engiaxis-connector-suite@1.18.2-beta.1` in **+ Add Plugin** or install from the offline `*-dsh-bundle.zip`.

EngiAxis Connector integrates local industrial CAD, CAE, and EDA engineering software directly into **DeepSeek Harness** (Web & Desktop) through a native sidebar workspace, live `mcp-manager` fleet orchestration, in-process agent tools, and curated reproducible Case Space workflows.

## Key Capabilities

- **Native DSH Sidebar Panel**: Adds an **EngiAxis Connector** entry in the left sidebar opening the full Software Connections, Case Space (21 curated workflows), and Product License & Multi-Host Sync workspace.
- **Live `mcp-manager` Integration**: One-click setup provisions isolated Python/Node MCP runtimes, probes stdio tools, and writes revision-checked `mcp-manager` Settings so tools appear live in DeepSeek sessions without restarting.
- **Direct Session Dispatch**: Send any unlocked Case Space reproduction prompt straight into your active DeepSeek Harness chat session in one click.
- **In-Process Agent Tools & Skills**: Exposes `connector_status`, `connector_setup`, `connector_probe`, `connector_toggle`, `connector_uninstall`, `connector_list_cases`, `connector_get_case_prompt`, and `connector_sync_host` directly to the agent alongside domain engineering skills.
- **Product Licensing**: Supports online redeem codes (`EA-...`, permanently bound on activation) and offline Ed25519 keys (`EA1.xxx`).

## Supported Engineering Software (28 Ready / 34 Total)

| Software | Adapter ID | Domain | Status | Notes |
| :--- | :--- | :---: | :---: | :--- |
| **SolidWorks** | `solidworks` | CAD | Ready | 3D mechanical and assembly design |
| **CATIA V5** | `catia` | CAD | Ready | High-end surfacing and product design |
| **UG / Siemens NX** | `nx` | CAD | Ready | Advanced modeling and CAM |
| **Creo Parametric** | `creo` | CAD | Ready | Parametric solid and mechanism design |
| **Inventor** | `inventor` | CAD | Planned | Mechanical and sheet-metal design |
| **AutoCAD** | `autocad` | CAD | Ready | 2D mechanical & architectural drafting, audit & PDF plotting |
| **Autodesk Fusion** | `fusion` | CAD | Planned | 3D modeling, surfacing, and CAM |
| **EPLAN** | `eplan` | CAD | Ready | Electrical schematics and wiring |
| **Abaqus** | `abaqus` | CAE | Ready | Nonlinear structural FEA |
| **Ansys Workbench** | `ansys-workbench` | CAE | Ready | Structural, modal, and thermal FEA |
| **Ansys Fluent** | `ansys-fluent` | CAE | Ready | General-purpose fluid dynamics (CFD) |
| **Ansys ICEM CFD** | `ansys-icem` | CAE | Ready | Hexahedral and CFD mesh generation |
| **Ansys Electronics Desktop** | `ansys-aedt` | CAE | Ready | 3D electromagnetics and motor CAE |
| **COMSOL Multiphysics** | `comsol` | CAE | Ready | Coupled multiphysics simulation |
| **CST Studio Suite** | `cst` | CAE | Ready | Full-wave EM and antenna analysis |
| **BETA CAE ANSA** | `ansa` | CAE | Ready | Geometry cleanup and FEA meshing |
| **HyperWorks** | `hyperworks` | CAE | Ready | FEA pre/post and topology optimization |
| **STAR-CCM+** | `star-ccm` | CAE | Planned | Multiphase CFD and aero-thermal |
| **FloTHERM** | `flotherm` | CAE | Planned | Electronics and IC thermal CFD |
| **Adams** | `adams` | CAE | Ready | Multibody dynamics and kinematics |
| **FLAC3D** | `flac3d` | CAE | Planned | 3D geotechnical and rock mechanics |
| **CalculiX** | `calculix` | CAE | Ready | Open-source structural and thermal FEA |
| **DIgSILENT PowerFactory** | `powerfactory` | CAE | Ready | Native API power-system modeling and load flow |
| **EasyEDA Pro (JLC EDA)** | `easyeda-pro` | EDA | Ready | Schematic, PCB, and library design |
| **KiCad** | `kicad` | EDA | Ready | Open-source schematic and PCB EDA |
| **Altium Designer** | `altium-designer` | EDA | Planned | High-speed multi-layer PCB design |
| **Keysight ADS** | `ads` | EDA | Ready | RF, microwave, and high-speed EDA |
| **Siemens TIA PLC** | `siemens-tia-plc` | IA | Ready | TIA Portal V21 ladder & PLC design |
| **Siemens TIA HMI** | `siemens-tia-hmi` | IA | Ready | WinCC Classic screen & tag audit |
| **Upper Computer (Visual Studio)** | `siemens-upper-computer` | IA | Ready | Modbus TCP & WinForms starter |
| **CAXA 2D Exchange** | `caxa-cad-2d` | IA | Ready | Electrical & 2D EXB drawing exchange |
| **Inovance Offline Review** | `inovance-offline-review` | IA | Ready | Offline CSV point-table and HMI binding review |
| **PCSCHEMATIC Automation V17** | `pcschematic-automation` | IA | Ready | Electrical schematic, pneumatic & report automation |
| **ABB RobotStudio Offline** | `robotstudio-offline` | IA | Ready | Offline robot station & RAPID simulation |

## Quick Start

> **Install via DeepSeek Harness Desktop**: Open **Plugins** in the left sidebar → **Add Plugin** → choose a mirror, then enter the exact edition package name `engiaxis-connector-suite` (not browser web ChatGPT/DeepSeek tabs).

1. Open **EngiAxis Connector** from the left sidebar.
2. Go to **License & Settings** and activate your redeem code (`EA-...`) or offline key (`EA1.xxx`).
3. In **Connections**, click **+** (or **One-Click Connect**) on any detected local software.
4. Open **Case Space** to browse verified engineering workflows and click **Run in Chat**.

## Independent Third-Party Notice

EngiAxis Connector is an independent third-party integration tool and is not affiliated with, endorsed by, or sponsored by any CAD, CAE, or EDA software vendor. Product names are used solely to indicate compatibility and remain the trademarks of their respective owners.
