# SolidWorks Modeling & Native Engineering Drawing Guide

- **Supported Versions & Locale Planes (2016–2026+, English/Chinese/multi-locale UIs)**: Standard reference planes accept canonical English names (`Front Plane`, `Top Plane`, `Right Plane`), Chinese names (`前视基准面`, `上视基准面`, `右视基准面`), or custom template `RefPlane` names; if a custom template renames default planes, inspect the feature tree first to read the actual `RefPlane` names.
- **Units**: Remember SolidWorks COM APIs operate in meters internally (`0.001 m = 1 mm`).
- **Native 3D -> 2D Engineering Drawings (SolidWorks MCP v0.7.0, 14 drawing tools)**:
  1. Call `solidworks_list_drawing_templates` first rather than guessing `.drwdot` / `.sldbomtbt` paths.
  2. Use `solidworks_generate_engineering_drawing` for one-click GB/ISO first-angle `.SLDDRW` drawings (3-views, isometric, section/detail views, model & overall dimensions, centerlines, surface finish, GD&T, title block, BOM & auto-balloons) or compose sheets step-by-step (`solidworks_create_drawing`, `solidworks_manage_sheet`, `solidworks_add_drawing_views`, `solidworks_add_section_view`, `solidworks_add_detail_view`, `solidworks_insert_model_items`, `solidworks_add_drawing_dimensions_and_marks`, `solidworks_add_drawing_annotation`, `solidworks_insert_drawing_table`).
  3. Always pass the returned `document_token` and unique `request_id` on follow-up edits, keep `overwrite=false` by default, verify view outlines & BOM via `solidworks_inspect_drawing`, and batch-export `PDF`/`DWG`/`DXF`/`BMP` via `solidworks_export_drawing` for visual verification.
