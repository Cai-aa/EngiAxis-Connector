---
name: connector-setup
description: Quick Start onboarding guide, license activation, project directory setup, and troubleshooting for EngiAxis Connector CAD, CAE, and EDA adapters.
---

# EngiAxis Connector Quick Start, Setup & Troubleshooting

Use this workflow whenever a user asks how to use EngiAxis Connector (Quick Start / 新手引导), wants to connect an engineering desktop application, activate a commercial license key, choose a project directory, or debug an MCP bridge.

## 4-Step Quick Start Guide (新手引导)
1. **Activate License (激活授权)**: Open **License & Settings (授权与设置)** and activate with a redeem code (`EA-...`) or offline key (`EA1...`). One machine-bound license works across all supported desktop hosts.
2. **Connect Local Software (一键接入)**: Open **Connections (连接)** and click `+` next to any locally installed CAD/CAE/EDA software. EngiAxis automatically provisions an isolated Python/Node runtime and configures MCP.
3. **Verify Bridge / In-App Plugin (桥接与插件就绪)**:
   - SolidWorks connects via Windows COM directly (keep privilege level matching the host).
   - Creo Parametric uses J-Link (`pfcasync.jar`) + CREOSON (`:9056`) and optionally Pro/TOOLKIT v3 native modeling; check the built-in 5-item Prerequisite Check in the Creo modal.
   - NX (`:48161`), AutoCAD, Abaqus (`:48152`), Ansys Workbench (`:9885`), and Keysight ADS (`:48326`) require restarting the engineering software once after installing the user-level in-app plugin.
4. **Use in Chat with Project Directory (选目录并实战对话)**: Click **Use in Chat (在对话中使用)** on any connected software to create a new project folder (`~/EngiAxis-Projects/<software>-<timestamp>`) or choose an existing project folder, pick a starter modeling/drafting/simulation template (or write custom dimensions/BCs), and launch directly into a fresh chat session.

## Agent Tool Workflow
1. Call `connector_status` to check edition (`cad`, `cae`, `eda`, or `suite`), license state, machine fingerprint, detected software executables, prerequisite checklist, and bridge port status.
2. If the license is not yet active and the user provides an `EA-...` or `EA1...` key, call `connector_activate_license`.
3. Call `connector_setup` with `software_id` to provision the isolated runtime and verify the stdio MCP handshake.
4. Use `connector_prepare_project_dir` when creating or validating an engineering project folder, and distinguish MCP transport health from downstream commercial app bridges (`48161`, `9056`, `48152`, `9885`, `48326`).
