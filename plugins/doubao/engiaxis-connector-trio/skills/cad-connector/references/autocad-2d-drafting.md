# AutoCAD 2D Drafting, Audit, Takeoff & Plotting Reference (v1.0.0)

## 1. Startup & Compatibility
- Call `autocad_ensure_ready(auto_launch=true)` before mutating a drawing; verify `bridge_version >= "1.0.0"` via `autocad_status`.
- Named pipe: `CadAgentHub.AutoCAD.v1.<PID>`. Status commands inside AutoCAD: `CADAGENTSTATUS` / `ENGIAXISAUTOCADSTATUS`.
- Works across **AutoCAD 2019–2027** via prebuilt version-matched DLLs (`net47`, `net48`, `net8.0-windows`, `net10.0-windows`) deployed automatically in `%APPDATA%\Autodesk\ApplicationPlugins\EngiAxisAutoCADMCP.bundle`.
- Closed `.dwg` files can be audited, quantified, purged, converted to DXF, or plotted to PDF without opening AutoCAD GUI via `autocad_batch_process` (`accoreconsole.exe`).

## 2. Layer Presets (`autocad_manage_layers`)
- **`gb_mechanical`**: `0_OUTLINE` (0.50 mm), `1_HIDDEN` (`HIDDEN`, 0.25 mm), `2_CENTER` (`CENTER`, 0.18 mm), `3_DIM` (0.18 mm), `4_HATCH` (0.18 mm), `5_TEXT` (0.25 mm), `6_TITLEBLOCK` (0.35 mm), `7_SECTION` (`PHANTOM`, 0.50 mm).
- **`gb_architectural`**: `A-WALL` (0.50 mm), `A-WALL-PATT` (0.13 mm), `A-DOOR` (0.25 mm), `A-WIND` (0.25 mm), `A-AXIS` (`CENTER`, 0.18 mm), `A-DIM` (0.18 mm), `A-TEXT` (0.25 mm), `A-FURN` (0.18 mm), `A-AREA` (`DASHED`, non-plot), `A-TITLEBLOCK` (0.35 mm).
- **`iso_general`**: `ISO-VISIBLE`, `ISO-HIDDEN`, `ISO-CENTER`, `ISO-DIM`, `ISO-HATCH`, `ISO-TEXT`, `ISO-BORDER`.

## 3. Recommended Drafting Workflows

### Mechanical 2D Engineering Drawing (GB/T 14689)
1. `autocad_document_manage(action="set_units", units="mm")`
2. `autocad_manage_layers(action="apply_preset", preset="gb_mechanical")`
3. `autocad_manage_styles(action="upsert_text_style", name="GB_CN", typeface="SimSun", set_current=true)`
4. Draw views using `autocad_draw`, `autocad_draw_mechanical_features` (`bolt_circle`, `slotted_hole`, `keyway_bore`, `gear_schematic`, `section_cut_line`), `autocad_draw_centerlines`, and `autocad_draw_hatch` (`ANSI31` / `ANSI37`).
5. Annotate with `autocad_draw_dimensions` (7 types), `autocad_draw_leaders` (`mleader` / `balloon`), and `autocad_draw_table` (BOM).
6. Frame with `autocad_create_title_block(paper_size="A3", standard="GB", fields={...})`, optionally place inside a PaperSpace layout viewport (`autocad_manage_layouts` + `autocad_manage_viewports`).
7. Run `autocad_audit_drawing` -> preview/confirm `autocad_cleanup_drawing` if needed -> export `autocad_view_capture` (SVG), `autocad_plot_pdf` (native PDF), and `autocad_save_copy` (DWG & DXF).

### Architectural 2D Floor Plan & Quantity Takeoff
1. `autocad_manage_layers(action="apply_preset", preset="gb_architectural")`
2. Build walls/doors/windows with `autocad_draw_walls_and_openings` (auto-splits segments and adds core hatch).
3. Create and insert attributed door/window/fixture symbols (`autocad_create_block` + `autocad_insert_block`).
4. Draw closed room boundaries on `A-AREA` with interior `MText` / `DBText` room names.
5. Run `autocad_quantity_takeoff(export_path=".../takeoff.csv", insert_table_at=[x, y])` to aggregate lengths, room areas (m²), and block+attribute BOMs.
6. Create an A3 layout with a standard `1:50` or `1:100` locked viewport and export PDF.

## 4. Safety Guardrails
- Always preview destructive actions first (`autocad_erase_entities` and `autocad_cleanup_drawing` default to `dry_run=true`, requiring `dry_run=false` + `confirm=true`).
- Never overwrite an original DWG unintentionally; `autocad_save_copy` defaults to `overwrite=false`.
- Always check `bytes > 0` on exported PDF/SVG/DWG/DXF outputs.
