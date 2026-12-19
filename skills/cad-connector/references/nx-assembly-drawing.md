# Siemens NX Complex Assembly Engineering Drawing Guide (`nx-mcp` v0.23.0)

Use this reference when creating standardized GB/ISO or ANSI multi-view assembly engineering drawings in Siemens NX with Exploded Views, automatic metric sheet sizing & scaling, Section/Detail views, Parts List / BOM tables, Auto Balloons, and collision-free overall & key mating/fit dimensions.

## Cohesive Assembly Drawing Pipeline

### Stage 1 — Inspect Assembly Hierarchy & Exploded State
1. Call `ping` and `inspect_assembly` to obtain exact component `name`, `display_name`, `journal_id`, and occurrence counts.
2. Optionally create or activate a deterministic 3D exploded view via `create_exploded_view(name="SERVICE_EXPLOSION", moves=[...])` and `activate_exploded_view`.

### Stage 2 — One-Click or Step-by-Step Sheet Composition
- **One-Click Orchestrator (`generate_assembly_engineering_drawing`)**:
  - **Sheet & Scale**: Keep `size="auto"` (automatically selects `A3`–`A0` for multi-view assemblies) and `scale="auto"` (chooses standard ISO 5455 / GB/T 14690 ratios such as `1:1`, `1:2`, `1:2.5`, `1:5`, `1:10`). Default projection is GB/ISO first-angle (`projection="first"`).
  - **Views**:
    - Unexploded orthographic 3-views (`Front`, `Top`, `Left` for first-angle; `Right` for third-angle)
    - Optional assembled `Isometric` view (`include_isometric=True`)
    - Exploded Isometric view (`include_exploded_view=True`, `explosion_name="SERVICE_EXPLOSION"`, `explosion_moves=[...]`) — automatically hides the explosion in orthographic views so standard views remain assembled!
    - Section views (`include_section_view=True`, `section_spec={"orientation": "vertical", "section_label": "A"}`)
    - Detail views (`include_detail_view=True`, `detail_spec={"radius_mm": 15.0, "detail_label": "B"}`)
  - **Parts List / BOM & Auto Balloons**:
    - `include_parts_list=True` (`bom_scope="top_level"` or `"leaves_only"`) stacks the BOM table above the title block and groups duplicate prototypes with accurate `QTY`.
    - `include_auto_balloons=True` places collision-free circular (or divided-circle `item / qty`) `IdSymbol` balloons around the exploded view in polar order so leader lines never cross.
  - **Overall & Key Fit Dimensions**:
    - `include_overall_dimensions=True` resolves extreme occurrence edges across the assembly for Overall Length, Overall Height, and Overall Width.
    - `fit_dimensions=[...]` adds staggered key mating/mounting dimensions (e.g. `fit_tolerance="H7/g6"`, `"+/-0.02"`, `prefix="Ø"`).
- **Step-by-Step Composable Tools**:
  - `create_drawing_sheet` -> `create_base_drawing_view` -> `create_projected_view` -> `create_section_drawing_view` -> `create_detail_drawing_view` -> `place_exploded_drawing_view(hide_in_other_views=True)` -> `create_drawing_parts_list` -> `create_drawing_auto_balloons` -> `create_assembly_drawing_dimensions`.

### Stage 3 — Collision Audit & PDF Delivery
1. Call `inspect_drawing_sheet` and verify `layout_audit.collision_free == true` (`overlap_count == 0`).
2. Call `export_drawing_pdf(file_name="assembly_drawing.pdf", overwrite=False)` (or pass `export_pdf_file="assembly_drawing.pdf"` directly to `generate_assembly_engineering_drawing`) and report final sheet size, scale, view count, BOM item count, balloon count, and exported PDF path.

## One-Line Copyable Prompt Examples

- **中文（减速器/复杂装配体全套工程图：爆炸图 + 三视图/剖视/放大图 + BOM + 球标 + 配合尺寸 + PDF）**：
  `请先检查当前 NX 装配体组件树，调用 generate_assembly_engineering_drawing 生成国标第一视角复杂装配工程图：创建分层爆炸视图并放置在图纸右上区（保持正交三视图为未爆炸装配状态），自动匹配图幅与标准比例排布主/俯/左三视图、A-A 剖视图和 B 局部放大图，在标题栏上方插入 BOM 明细表并围绕爆炸视图添加防碰撞自动球标，标注总体外形长宽高及关键配合尺寸（如轴承孔 H7/g6 与轴距 ±0.02），通过 inspect_drawing_sheet 确认无重叠后导出 assembly_drawing.pdf。`
- **English (Complex Assembly Drawing with Exploded View, BOM, Balloons, Fit Dimensions & PDF)**:
  `Inspect the active Siemens NX assembly and run generate_assembly_engineering_drawing with GB/ISO first-angle projection, auto sheet size, and standard scale: place unexploded Front/Top/Left orthographic, Section A-A, and Detail B views alongside an exploded isometric view, insert a Parts List (BOM) table above the title block with collision-free circular Auto Balloons, add overall envelope and key mating fit dimensions (H7/g6, +/-0.02), verify layout_audit.collision_free via inspect_drawing_sheet, and export assembly_drawing.pdf.`
