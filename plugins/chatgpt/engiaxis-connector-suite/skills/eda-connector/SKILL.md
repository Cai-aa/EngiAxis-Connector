---
name: eda-connector
description: Schematic, PCB layout, and RF/microwave simulation workflow rules for EasyEDA Pro (JLC EDA), KiCad, and Keysight ADS.
---

# EDA Connector Workflow (EasyEDA Pro / KiCad / Keysight ADS)

1. Query the active project, schematic sheets, PCB stackup, or RF workspace before mutating nets or components.
2. For **EasyEDA Pro (JLCEDA Pro 4.1.70+ / 4.1.128+, Autonomous MCP v1.0.0 — 24 tools)**, follow the **zero-click end-to-end pipeline** — NEVER ask the user to manually create `.eprj3` projects, switch windows, or click schematic tabs:
   - **Bootstrap**: Call `easyeda_ensure_workspace(project_name=...)` to reuse an alive window (or launch JLCEDA Pro automatically), create a `.eprj3` project + linked board if needed, and activate the target schematic/PCB tab. Use `easyeda_session_control(action="deduplicate")` if duplicate windows ever exist.
   - **Library Selection**: Call `easyeda_lib_resolve_parts(queries=[...])` to batch-resolve LCSC/system library parts (preferring basic/in-stock parts with verified symbol & footprint pin geometry). Use `easyeda_lib_create_part` for datasheet-driven custom symbols/footprints.
   - **Declarative Schematic**: Call `easyeda_sch_build_circuit(components=[...], nets={...}, blocks=[...])` to compile the full circuit in one call (zoned non-overlapping layout, orthogonal net-labeled stubs, official POWER/GROUND NetFlags, automatic save + authoritative `eda.sch_Netlist` & ERC verification). Refine with `easyeda_sch_edit` / `easyeda_sch_tidy` / `easyeda_sch_audit`.
   - **Constraint PCB Layout**: Call `easyeda_pcb_initialize(width_mm=..., height_mm=..., add_corner_m3_holes=True)` to auto-switch to PCB, force-import schematic netlist/footprints, and draw the Layer 11 board outline + M3 mounting holes. Apply JLCPCB DFM & power trace width rules via `easyeda_pcb_apply_rules(...)`, run `easyeda_pcb_place(auto_place=True, strategy="power_flow")` (or explicit mm placements), and audit via `easyeda_pcb_layout_lint()`.
   - **Hybrid Routing & Pour**: Call `easyeda_pcb_route(engine="hybrid", power_nets=[...], power_width_mm=...)` (Native `ULTRA_FAST` async job + optional FreeRouting DSN/SES + deterministic 2-layer A* refinement), then `easyeda_pcb_power_pour(net="GND", layers=["bottom", "top"])` with GND stitching vias.
   - **Closed-Loop Verification & Delivery**: Verify 0 DRC errors, 0 unrouted ratlines, and 100% schematic↔PCB netlist parity via `easyeda_pcb_drc_and_parity()`, inspect visually via `easyeda_capture_canvas(view="pcb_2d"|"pcb_3d"|"schematic")`, and deliver verified Gerber/Drill/BOM/CPL/3D STEP/iBOM/PDF + SHA-256 manifest via `easyeda_export_manufacturing_pack()` (optionally handing off to EngiAxis Unified Offline Viewer via `easyeda_open_in_viewer()`).
3. For **KiCad**, verify the KiCad installation and embedded `pcbnew` / `kicad-cli` / KiCad 10+ IPC API before running layout or fabrication exports.
4. For **Keysight ADS**, confirm the ADS Addon uses the same `bridge_config.json` token on `127.0.0.1:48326`.
5. Run ERC/DRC checks and report any unresolved violations explicitly without fabricating results.
