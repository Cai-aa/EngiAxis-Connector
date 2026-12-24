# EngiAxis AutoCAD MCP Pro v1.0.0

Commercial 2D mechanical and architectural drafting, inspection, editing, standards management, GB/T 14689 & ISO 5457 title blocks, PaperSpace layouts/viewports, native PDF plotting, drawing QA audit, quantity takeoff, and headless `accoreconsole.exe` batch processing for **AutoCAD 2019–2027**.

## Architecture

- **Node.js MCP STDIO Server (`src/server.mjs`)**: Exposes **38 flat-schema tools** grouped into 9 cohesive modules (`@modelcontextprotocol/sdk` + `zod` only).
- **AutoCAD .NET Bridge (`plugin/AutoCAD.Agent.dll`)**: Clean-room C# 7.3 plugin using `AcCoreMgd` / `AcDbMgd` / `AcMgd` over a 16 MiB length-prefixed named pipe (`CadAgentHub.AutoCAD.v1.<PID>`), plus headless `CADAGENTBATCH` execution via `accoreconsole.exe`.
- **Zero-SDK Prebuilt Matrix (`plugin/prebuilt/`)**: 11 precompiled DLLs covering AutoCAD 2019–2020 (`net47`), 2021–2024 (`net48`), 2025–2026 (`net8.0-windows` & `net10.0-windows`), and 2027 (`net10.0-windows`).

## Tool Groups (38 Tools)

1. **Session & Document (6)**: `autocad_instances`, `autocad_ensure_ready`, `autocad_status`, `autocad_document_manage`, `autocad_save_copy`, `autocad_batch_process`
2. **Inspect & Measure (4)**: `autocad_inspect`, `autocad_query_entities`, `autocad_measure`, `autocad_view_capture`
3. **2D Geometry Drafting (5)**: `autocad_draw`, `autocad_draw_hatch`, `autocad_draw_centerlines`, `autocad_draw_walls_and_openings`, `autocad_draw_mechanical_features`
4. **Annotations, Dimensions & Tables (4)**: `autocad_draw_text`, `autocad_draw_dimensions`, `autocad_draw_leaders`, `autocad_draw_table`
5. **Entity Editing (5)**: `autocad_modify_entities`, `autocad_transform_entities`, `autocad_array_entities`, `autocad_geometry_ops`, `autocad_erase_entities`
6. **Layers & Styles (3)**: `autocad_manage_layers`, `autocad_manage_styles`, `autocad_standardize_layers`
7. **Blocks & Attributes (4)**: `autocad_list_blocks`, `autocad_create_block`, `autocad_insert_block`, `autocad_manage_attributes`
8. **Title Blocks, Layouts, Viewports & Plot (4)**: `autocad_create_title_block`, `autocad_manage_layouts`, `autocad_manage_viewports`, `autocad_plot_pdf`
9. **Audit, Cleanup & Quantity Takeoff (3)**: `autocad_audit_drawing`, `autocad_cleanup_drawing`, `autocad_quantity_takeoff`

## Build Prebuilt Matrix

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build-matrix.ps1 -UpdatePrebuilt
```

## Status Commands Inside AutoCAD

- `CADAGENTSTATUS`
- `ENGIAXISAUTOCADSTATUS`
