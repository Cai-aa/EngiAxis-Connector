---
name: eda-connector
description: Schematic, PCB layout, and RF/microwave simulation workflow rules for EasyEDA Pro (JLC EDA), KiCad, and Keysight ADS.
---

# EDA Connector Workflow (EasyEDA Pro / KiCad / Keysight ADS)

1. Query the active project, schematic sheets, PCB stackup, or RF workspace before mutating nets or components.
2. For **EasyEDA Pro (JLCEDA Pro 4.1.128+)**, call `easyeda_detect_environment`, `easyeda_list_sessions`, `easyeda_list_documents`, and `easyeda_bind_target` first. Treat `eda.sch_Netlist` as the sole authoritative schematic connectivity source; run `easyeda_preview_change` → `easyeda_apply_change(confirm=true)` → `easyeda_save_and_verify` for controlled writes (schematic edit/place/connect, PCB move/sync, 2-layer A* routing, copper pour & rollback), and use `easyeda_build_fabrication_package` for zero-mutation verified Gerber/Drill/BOM/CPL/3D STEP exports.
3. For **KiCad**, verify the KiCad installation and embedded `pcbnew` / `kicad-cli` / KiCad 10+ IPC API before running layout or fabrication exports.
4. For **Keysight ADS**, confirm the ADS Addon uses the same `bridge_config.json` token on `127.0.0.1:48326`.
5. Run ERC/DRC checks and report any unresolved violations or `OUTCOME_UNKNOWN` / `PERSISTENCE_UNVERIFIED` states explicitly without guessing.
