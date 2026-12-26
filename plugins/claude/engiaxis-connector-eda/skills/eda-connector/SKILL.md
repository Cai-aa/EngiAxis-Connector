---
name: eda-connector
description: Schematic, PCB layout, and RF/microwave simulation workflow rules for EasyEDA Pro (JLC EDA), KiCad, and Keysight ADS.
---

# EDA Connector Workflow (EasyEDA Pro / KiCad / Keysight ADS)

1. Use each EDA tool's dedicated MCP directly when mounted — do not call `connector_status` or proxy through `connector_call_adapter_tool` unnecessarily.
2. Query the active project, schematic sheets, PCB stackup, or RF workspace before mutating nets or components.
3. **EasyEDA Pro (JLCEDA Pro Autonomous MCP v1.0.0 — 24 tools)**: Follow the zero-click end-to-end pipeline (`easyeda_ensure_workspace` → `easyeda_lib_resolve_parts` → `easyeda_sch_build_circuit` → `easyeda_pcb_initialize` → `easyeda_pcb_place` → `easyeda_pcb_route` → `easyeda_pcb_power_pour` → `easyeda_pcb_drc_and_parity` → `easyeda_export_manufacturing_pack`). Read `references/easyeda-pro-workflow.md` for full parameters and rules.
4. **KiCad**: Verify the KiCad installation and embedded `pcbnew` / `kicad-cli` / KiCad 10+ IPC API before running layout or fabrication exports.
5. **Keysight ADS**: Confirm the ADS Addon uses the same `bridge_config.json` token on `127.0.0.1:48326`.
6. Run ERC/DRC checks and report any unresolved violations explicitly without fabricating results.
