---
name: connector-setup
description: Quick Start onboarding guide, license activation, project directory setup, and troubleshooting for EngiAxis Connector CAD, CAE, and EDA adapters.
---

# EngiAxis Connector Quick Start, Setup & Troubleshooting

Use this workflow whenever a user asks how to use EngiAxis Connector (Quick Start / 新手引导), wants to connect an engineering desktop application, activate a product license key, choose a project directory, or debug an MCP bridge.

## Prerequisite: Desktop AI Client & Host Quick Reference (宿主安装与避坑)
- **Desktop AI Client Required (必须使用桌面端客户端)**: Local engineering software bridges cannot be installed in browser web tabs for ChatGPT, DeepSeek, or Doubao. Always confirm the user is running a Desktop AI client first.
- **Exact Edition Package Names (精确版本包名)**: `engiaxis-connector-cad`, `engiaxis-connector-cae`, `engiaxis-connector-eda`, `engiaxis-connector-ia`, `engiaxis-connector-trio`, `engiaxis-connector-suite`.
- **Doubao Desktop (豆包桌面端)**: Configure once in **Local PC Mode → Connectors → Add Custom Connector (STDIO)** (via `npx` / `npx.cmd` with `--registry=https://registry.npmmirror.com -y engiaxis-connector-<edition>` or offline `Install-Doubao.ps1`). Once enabled, it stays available — **no need to reconnect for each new task**; simply open the target engineering software and prompt Doubao directly.
- **WorkBuddy Desktop**: Send the two commands as **two separate messages in order (分两次依次发送)** — ① `/plugin marketplace add Cai-aa/EngiAxis-Connector`, then ② `/plugin install engiaxis-connector-<edition>` — and **restart WorkBuddy (重启 WorkBuddy)** before running `/engiaxis-connector-<edition>:connector`.
- **ChatGPT Desktop / Codex**: When selecting a local plugin directory, pick the **marketplace root** containing `.agents/plugins/marketplace.json` (e.g. `C:\Users\<user>\Downloads\engiaxis-connector-vX.Y.Z-chatgpt-marketplace`), **NOT** the inner `...\plugins` subfolder.
- **DeepSeek Harness Desktop**: Left sidebar **Plugins (插件) → Add Plugin (添加插件) → choose a mirror (选择镜像)** and enter the exact edition package name; enable only one EngiAxis edition per profile.
- **Claude Desktop / Claude Cowork & Claude Code**:
  - **Option A (Recommended · `.mcpb` 1-click offline extension)**: Download `engiaxis-connector-<edition>-vX.Y.Z-claude-desktop.mcpb` and double-click (or **Settings → Extensions → Install Extension...**). Runs the single-entry on-demand MCP hub + native inline MCP Apps UI + local fixed Web UI fallback (`http://127.0.0.1:48766`).
  - **Option B (Cowork / Claude Code `.claude-plugin` marketplace)**: Run `/plugin marketplace add Cai-aa/EngiAxis-Connector`, then `/plugin install engiaxis-connector-<edition>`.
  - **Option C (`claude_desktop_config.json` via `npx`)**: Add `npx -y engiaxis-connector-<edition> --primary-host claude-desktop` under `mcpServers`.

## 4-Step Quick Start Guide (新手引导)
1. **Activate License (激活授权)**: Open **License & Settings (授权与设置)** and activate with a redeem code (`EA-...`) or offline key (`EA1...`). One machine-bound license works across all supported desktop hosts.
2. **Connect Local Software (一键接入)**: Open **Connections (连接)** and click `+` next to any locally installed CAD/CAE/EDA software. EngiAxis automatically provisions an isolated Python/Node runtime and configures MCP.
3. **Verify Bridge / In-App Plugin (桥接与插件就绪)**:
   - SolidWorks connects via Windows COM directly (keep privilege level matching the host).
   - Creo Parametric uses J-Link (`pfcasync.jar`) + CREOSON (`:9056`) and optionally Pro/TOOLKIT v6 native modeling & engineering drawings; check the built-in 5-item Prerequisite Check in the Creo modal.
   - NX (`:48161`), AutoCAD, Abaqus (`:48152`), Ansys Workbench (`:9885`), and Keysight ADS (`:48326`) require restarting the engineering software once after installing the user-level in-app plugin.
4. **Use in Chat with Project Directory (选目录并实战对话)**: Click **Use in Chat (在对话中使用)** on any connected software to create a new project folder (`~/EngiAxis-Projects/<software>-<timestamp>`) or choose an existing project folder, pick a starter modeling/drafting/simulation template (or write custom dimensions/BCs), and launch directly into a fresh chat session.

## Agent Tool Workflow
1. **Use Target Software MCP Directly When Available**: If the target engineering software's own MCP tools (e.g. `creo_*`, `solidworks_*`, `nx_*`, `autocad_*`, `easyeda_*`, `kicad_*`, `abaqus_*`) are already directly mounted in the current session, invoke that software's lightweight health/session tool directly — **do NOT** call `connector_status` or route through `connector_call_adapter_tool` unnecessarily.
2. **When to Call `connector_status`**: Only call `connector_status` when the user explicitly asks about connector status, licensing, or updates, or when the target software MCP is missing/offline and needs setup or troubleshooting. Always pass `software_id` (e.g. `connector_status(software_id="creo")`) when inspecting a single software to keep responses compact.
3. If the license is not yet active and the user provides an `EA-...` or `EA1...` key, call `connector_activate_license`.
4. Call `connector_setup` with `software_id` to provision the isolated runtime and verify the stdio MCP handshake.
5. Use `connector_prepare_project_dir` when creating or validating an engineering project folder, and distinguish MCP transport health from downstream desktop app bridges (`48161`, `9056`, `48152`, `9885`, `48326`).
