# Creo Parametric 3D-to-2D Engineering Drawing & 3-Layer Review Guide (`creo-mcp` v1.2.0 / Protocol v6)

Use this reference (together with the dedicated `creo-engineering-drawing` and `creo-drawing-review` skills) when generating standardized GB/T (first-angle default), ISO, or ANSI engineering drawings (`.drw`) from Creo Parametric `.prt`/`.asm` models, performing incremental `.drw` edits, or running read-only drawing audits.

## 0. L1 / L2 / L3 Disambiguation & Anti-Bypass Rules

- **Clear 3D → 2D Drawing Requests (`PRT`/`ASM` active)**: Call L1 **`creo_generate_engineering_drawing`** directly in one step (never chain L3 `creo_drawing_create` + `creo_drawing_add_view`, never write custom Python drawing scripts, never switch CAD tools).
- **Existing `.drw` Export Only**: Call L1 **`creo_drawing_export_native`** (or `creo_exchange_pdf` when protocol < 5) — NEVER regenerate the drawing.
- **Existing `.drw` Incremental Edit Only** (e.g. add a section view, detail view, note, GD&T, BOM, or show dims): Call the targeted L2 tool (`creo_drawing_add_section_view`, `creo_drawing_add_detail_view`, `creo_drawing_show_annotations`, `creo_drawing_add_note`, `creo_drawing_add_gdt`, `creo_drawing_add_bom_and_balloons`) — NEVER regenerate the entire drawing.
- **Drawing Review / Query Only**: Call read-only L1 **`creo_review_drawing`** / **`creo_inspect_drawing`** / **`creo_query_drawing_items`** (`allow_model_mutation=false`).
- **Ambiguous / Multi-Turn Requests**: Call **`creo_route_task`** or **`creo_get_workflow`** first.

## 1. Capability Check & Graceful Degradation

Always call `creo_drawing_capabilities` and `creo_list_drawing_templates` first:
- **Level 1 (`creoson_orchestrated`, all Creo 4–13+ users with J-Link)**:
  - Auto sheet sizing (A4–A0 / ANSI A–D) & GB/T 14690 standard scale selection;
  - Native `.drw` creation from local templates, Front/Top/Left(or Right)/Isometric view placement, closed-loop bounding-box collision resolution;
  - Title block parameter sync (`creo_drawing_sync_title_block`) & PDF/DXF/DWG export;
  - Complete 3-layer drawing query & audit (`creo_inspect_drawing`, `creo_query_drawing_items`, `creo_review_drawing`, `creo_apply_drawing_fixes`).
- **Level 2 (`toolkit_v5_native`, when Pro/TOOLKIT SDK + MSVC built `creo_skeleton.exe` Protocol v5)**:
  - Native planar section views (`creo_drawing_add_section_view`) & circular detail views (`creo_drawing_add_detail_view`);
  - Auto-show 3D model dimensions, centerlines/axes, datum tags, GD&T & surface finish + `ProDrawingDimensionsCleanup` (`creo_drawing_show_annotations`);
  - Native GD&T feature control frames (`creo_drawing_add_gdt`) & multi-line technical notes (`creo_drawing_add_note`);
  - Native assembly BOM tables & collision-cleaned auto-balloons (`creo_drawing_add_bom_and_balloons`);
  - Native searchable TrueType PDF + DXF/DWG export without launching viewer popups (`creo_drawing_export_native`) & full native entity inspection (`creo_drawing_inspect_native`).

## 2. One-Click 3D -> 2D Drawing Pipeline

1. Run `creo_generate_engineering_drawing`:
   - Pass `model` (e.g. `flange_demo.prt` or `gearbox.asm`), `standard="GB"` (or `"ISO"` / `"ANSI"`), and `export_directory` + `export_formats=["PDF", "DXF"]`.
   - For parts with internal bores/steps, enable `include_section=true`, `section_datum_plane="RIGHT"` (or target datum), `show_annotations=true`, `include_notes=true`.
   - For assemblies, set `include_bom=true` and `create_balloons=true` (optionally supply `bom_table_template` pointing to a `.tbl` repeat-region template for native balloons).
2. Verify `layout_audit.collision_free == true` (`overlap_count == 0`, no title-block or border violations).
3. Refine individual views/GD&T/notes using the atomic tools (`creo_drawing_add_section_view`, `creo_drawing_add_detail_view`, `creo_drawing_add_gdt`, `creo_drawing_add_note`) if requested.

## 3. Three-Layer Drawing Query & Audit Pipeline

1. **Inspect & Query**:
   - Call `creo_inspect_drawing` to read sheets, views, bounding boxes, linked 3D model mass/material/features/BOM, and (with v5) all displayed dimensions, notes, GD&T frames, and tables.
   - Use `creo_query_drawing_items` to filter by `max_tolerance_mm` (e.g. `0.05`), `only_fits=true` (`H7/g6`), `only_roughness=true` (`Ra 1.6`), `gtol_type`, `view`, or `keyword` (works both on live `.drw` and offline `.dxf`/`.pdf`).
2. **Audit (`creo_review_drawing`)**:
   - Evaluates 7 mechanical engineering rule categories:
     1. **Model-Drawing Sync**: failed/suppressed 3D features, title block `MASS` & `MATERIAL` mismatch vs live 3D properties.
     2. **View & Sheet Layout**: view overlaps, out-of-bounds views, title-block hits, tight clearance, non-standard scale, projection standard mismatch.
     3. **Text / Annotation Collisions**: text-vs-text overlap, text-vs-geometry line crossing, undersized text height (< 2.2mm).
     4. **Overall Envelope & Duplicate Dimensions**: checks 3D `(Lx, Ly, Lz)` envelope dimensions against sheet dims; flags duplicate dims per view.
     5. **Title Block Completeness**: checks required `DRAWING_NO`, `PART_NAME`, `MATERIAL`, `SCALE`, `MASS`.
     6. **Assembly BOM Reconciliation**: verifies every 3D component and quantity matches the drawing BOM table.
     7. **GD&T Datum Integrity & Technical Notes**: flags orientation/location/runout GD&T missing datums, referenced datums absent on sheet, and missing/incomplete technical notes.
   - Pass `output_directory` to automatically export audit DXF/PDF and (when `pymupdf` + `pillow` are installed) render `*_review_annotated.png` + per-view ROI crops for visual verification.
3. **Safe Auto-Fix (`creo_apply_drawing_fixes`)**:
   - Always preview first with `dry_run=true` (default), present the planned fixes to the user, and only execute with `dry_run=false, confirm=true`.
