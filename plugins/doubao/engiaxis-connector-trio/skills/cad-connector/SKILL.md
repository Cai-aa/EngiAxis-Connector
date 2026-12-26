---
name: cad-connector
description: Parametric CAD modeling, Siemens NX CAM toolpaths, complex assembly engineering drawing rules, and AutoCAD 2D drafting/audit/plotting workflows for SolidWorks, CATIA V5, UG / Siemens NX, Creo Parametric, AutoCAD, and EPLAN connected via EngiAxis Connector.
---

# CAD Connector Workflow (SolidWorks / CATIA V5 / Siemens NX / Creo Parametric / AutoCAD / EPLAN)

1. **Use Target CAD MCP Directly**: When the target software's dedicated MCP tools (`creo_*`, `solidworks_*`, `nx_*`, `autocad_*`, `catia_*`) are already available in the session, invoke that software's lightweight health/session tool directly — do **not** call `connector_status` or proxy through `connector_call_adapter_tool` unnecessarily.
2. **Core Modeling Discipline**: Always inspect the active document, units, and feature tree before modifying geometry. Follow right-hand Z-up millimeter conventions unless the document specifies otherwise (note SolidWorks COM APIs use meters internally: `0.001 m = 1 mm`). Build features in stable topological order: primary base solid → datum bosses/cuts → patterns → fillets and chamfers last.
3. **Creo Parametric (Creo MCP v1.0.0 protocol v5: 152 built-in CREOSON/drawing/review/2D-to-3D/Windchill + 13 Mapkey overlay; +50 local Pro/TOOLKIT v5 native = 202 built-in / 215 local, up to 264 with optional `--provider` backends)**:
   - Start with `creo_session_ensure_ready(auto_launch=true, working_directory=...)` for auto-launch and window isolation (`open_new_window` vs `use_current_empty_window`), then `creo_session_health`.
   - Read `references/creo-modeling-surfacing.md` for native Pro/TOOLKIT v3–v5 feature-tree modeling (`creo_sketch_create` + shared 9-kind 2D `section`, `creo_sweep_feature`, `creo_blend_feature`, `creo_shell_feature`, `creo_draft_feature`, `creo_rib_feature`, `creo_mirror_feature`, `creo_tapped_hole_feature`, `creo_helical_sweep_feature`, native datums, surfacing/plastics/FMX/sheetmetal/2D-to-3D/DFM Pro, known local Pro/TOOLKIT boundaries), CREOSON dimension edits, and the 13 Mapkey Boundary Blend / Style ISDX / Mechanism overlay tools.
   - Read `references/creo-engineering-drawing.md` for GB/T·ISO·ANSI 3D→2D drawings (`creo_generate_engineering_drawing`) and 3-layer drawing query/audit/auto-fix (`creo_inspect_drawing`, `creo_review_drawing`).
4. **Siemens NX (`siemens-nx`, NX MCP v1.0.0 `:48161`, 9-domain NX CAM Pro + Assembly Drawings)**:
   - Start with `ping` + `get_part_summary` / `inspect_assembly`; prefer dedicated NXOpen tools before `run_python`.
   - **NX CAM Pro** (read `references/nx-cam-toolpath.md`): Run `analyze_cam_part_features` + `recommend_cam_cutting_parameters`, then `plan_cam_machining_process(execute=false)` (or compose via `create_cam_cutting_tool`, `create_cam_standard_operation` / `create_cam_3axis_operation`, multi-axis/turning/WEDM tools) → `generate_cam_toolpath` → `audit_cam_toolpaths` → guarded `postprocess_cam_program_locked(..., confirmation="I_HAVE_VERIFIED_MACHINE_KINEMATICS_AND_POST")` or `export_cam_manufacturing_pack`.
   - **Complex Assembly Drawings** (read `references/nx-assembly-drawing.md`): Run `inspect_assembly` → `generate_assembly_engineering_drawing` → `inspect_drawing_sheet` (`collision_free=true`) → `export_drawing_pdf`.
5. **SolidWorks (2016–2026+, MCP v0.7.0)**:
   - Supports English/Chinese/custom plane names and native `.SLDDRW` drawings (`solidworks_list_drawing_templates` → `solidworks_generate_engineering_drawing` → `solidworks_inspect_drawing` → `solidworks_export_drawing`). Read `references/solidworks-modeling-drawing.md` for details.
6. **AutoCAD (MCP Pro v1.0.0 — 38 tools, 2019–2027)**:
   - Start with `autocad_ensure_ready(auto_launch=true)` + `autocad_status` (`bridge_version >= "1.0.0"`), apply standard layer presets, and follow `references/autocad-2d-drafting.md` for 2D drafting, blocks, GB/T 14689 layouts, audit/takeoff, PDF plot, and headless batch.
7. **Deterministic Verification**: Verify bounding-box dimensions, body count, toolpath/drawing readback evidence, and exported STEP/STL/PDF/NC paths before reporting completion.
