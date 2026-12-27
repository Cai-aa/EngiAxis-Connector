---
name: creo-engineering-drawing
description: Generate standardized GB/ISO/ANSI 2D engineering drawings (.drw), three-view orthographic layouts, dimensioned manufacturing drawings, sections, BOMs, and PDF/DXF/DWG exports from PTC Creo Parametric models. 适用于 Creo 一键出工程图、三维转二维、生成带尺寸标注的三视图、出零件加工图、国标工程图、已有图纸局部增补剖视/局放/标注及图纸导出 PDF/DXF/DWG。
---

# Creo Engineering Drawing Skill (工程图生成与增量编辑规范)

## 1. 自然语言意图匹配与负向消歧规则 (Intent Matching & Disambiguation)

### 直接触发 L1 `creo_generate_engineering_drawing`（1 步直达，无需先调路由）
当活动文档为 `.prt` / `.asm`（或用户明确从三维模型出新图纸），以下全部表达及同义改写均直接调用 **`creo_generate_engineering_drawing`**：
- `帮我出一份工程图` / `生成二维图纸` / `生成三视图` / `生成带尺寸标注的三视图`
- `把当前模型转成二维图` / `出零件加工图` / `生成国标工程图` / `给这个零件出图`
- `Create engineering drawing` / `Generate dimensioned orthographic views` / `3D to 2D drawing`
- 整套装配体及全部子零件批量出图 → 直接调用 L1 **`creo_batch_generate_assembly_drawings`**。

### 严格负向消歧（禁止误触发全量重生成）
| 场景 / 当前活动文档 | 正确首选工具 | 严禁行为 |
| :--- | :--- | :--- |
| 当前活动文档为 **`.drw`**，用户仅要求**导出 PDF / DXF / DWG** | L1 `creo_drawing_export_native`（无 v5 时回退 `creo_exchange_pdf`） | **严禁**调用 `creo_generate_engineering_drawing` 重生成图纸 |
| 用户要求**检查/审查/校对图纸**或查公差/粗糙度 | 转用 `creo-drawing-review`（L1 `creo_review_drawing` / `creo_query_drawing_items`），只读零修改 | **严禁**重生成或修改图纸 |
| 已有 **`.drw`** 仅要求**增加剖视图**（如 A-A 剖面） | L2 `creo_drawing_add_section_view` | **严禁**重生成整张工程图 |
| 已有 **`.drw`** 仅要求**增加局部放大图 / 投影视图 / 技术要求 / GD&T / BOM** | 对应 L2（`creo_drawing_add_detail_view` / `creo_drawing_project_views` / `creo_drawing_add_note` / `creo_drawing_add_gdt` / `creo_drawing_add_bom_and_balloons`） | **严禁**重生成整张工程图 |
| 仅填写/更新企业图框标题栏 | L1 `creo_drawing_fill_enterprise_template` 或 L2 `creo_drawing_sync_title_block` | **严禁**重生成视图 |
| 用户仅要求**解释工具功能/能力咨询** | 直接文字回答（或只读查 `creo_get_workflow` / `creo_search_capabilities`） | **严禁**创建或修改任何模型与图纸 |

## 2. 首选 L1 高级工具 (Primary L1 Tools)
1. **`creo_generate_engineering_drawing`** — 单件/单装配体一键 3D→2D 全自动工程图（图幅、比例、三视图+等轴测、剖视、标注、标题栏、技术要求、BOM/球标、防重叠布局与导出）。
2. **`creo_batch_generate_assembly_drawings`** — 装配体及全部子零件一键批量出图与 BOM 汇总。
3. **`creo_drawing_export_native`** / **`creo_exchange_pdf`** — 已有 `.drw` 无损导出 PDF / DXF / DWG。
4. **`creo_drawing_fill_enterprise_template`** — 企业 `.frm`/`.drw` 图框标题栏自动识别与填充。

## 3. 标准执行流程 (Standard Execution Workflow)
1. **感知活动文档上下文**：若用户未指明文件名或不确定当前窗口是 `PRT`/`ASM` 还是 `DRW`，先只读调用 `creo_session_active_model`（或 `creo_session_ensure_ready`）；若需求模糊或跨阶段，调用 `creo_route_task` 获取推荐方案。
2. **明确出图任务一步直达**：确认目标 `.prt`/`.asm` 后，直接调用 L1 `creo_generate_engineering_drawing`（无需先串联 `creo_drawing_create` + `creo_drawing_add_view`）。
3. **增量编辑精准分流**：若在已有 `.drw` 上仅追加剖视、局放、尺寸显示、注释或 GD&T，先用 `creo_inspect_drawing` 获取父视图名与坐标，再调用对应 L2 工具。
4. **纯解释护栏**：遇到“解释一下/有哪些功能/不要改模型”等咨询请求，严格保持只读零改动。

## 4. 参数默认值 (Default Parameters)
- `standard`: `"GB"`（中国国标第一视角；用户要求欧标/美标时切 `"ISO"` 或 `"ANSI"`）
- `projection`: `"first_angle"`（`ANSI` 自动切 `"third_angle"`）
- `sheet_size` / `scale`: 省略以启用 GB/T 14689 & GB/T 14690 自动选图幅与标准比例
- `include_iso`: `true`、`show_annotations`: `true`、`include_notes`: `true`
- `include_section`: 有内部孔/阶梯结构或用户要求剖视时设为 `true`（指定 `section_datum_plane`）
- `include_bom` / `create_balloons`: 装配体(`.asm`)默认 `true`
- `export_formats`: 用户需要交付文件时传 `["PDF", "DXF"]`

## 5. 失败恢复与防绕过策略 (Failure Recovery & Anti-Bypass Guardrails)
- **严禁绕过**：若 `creo_generate_engineering_drawing` 或 Pro/TOOLKIT v5/v6 能力报错或返回降级提示：
  1. **严禁**自行编写 Python 绘图程序（如 `matplotlib`、`ezdxf`、`reportlab`、`svgwrite`）伪造工程图；
  2. **严禁**自行编译/修改 Creo Pro/TOOLKIT 辅助程序；
  3. **严禁**切换到 SolidWorks / AutoCAD / Build123d 等其他 CAD 软件替代 Creo；
  4. **严禁**改用大量 L3 底层原语（`creo_drawing_create` + `creo_drawing_add_view` 等）手工拼装整张工程图。
- **正确恢复**：如实报告具体失败原因与缺失前置条件（如缺少本地 `.drw` 模板、未连接 Creo、或 `toolkit_protocol < 5` 导致原生剖视/自动尺寸不可用），优先使用返回的 `creoson_orchestrated` 降级能力或请用户补充缺失项。

## 6. 结果验证要求 (Verification Requirements)
- 核对返回的 `layout_audit.collision_free == true`、`overlap_count == 0`、无标题栏或图框越界；
- 核对视图清单、标准比例、标题栏同步参数（`MATERIAL`/`MASS`/`SCALE`）；
- 若导出了 PDF / DXF / DWG，核对返回的绝对路径存在且 `size_bytes > 0`。

## 7. 允许回退到 L2 / L3 工具的具体条件 (Allowed L2/L3 Fallback Conditions)
- **允许用 L2**：(1) 已有 `.drw` 仅增补单个剖视图/局部放大图/投影视图/注释/GD&T/BOM；(2) `creo_generate_engineering_drawing` 完成后用户要求微调单个视图位置、比例或合并重复孔标注（`creo_drawing_place_view` / `creo_drawing_resize_view` / `creo_drawing_polish_annotations`）；(3) 审图后经确认执行 `creo_apply_drawing_fixes`。
- **允许用 L3**：仅在 L1/L2 确实无法覆盖某项特殊模板/页签/符号底层操作（如删除指定页、切换 `.dtl` 细则）且已向用户说明原因时，通过 `creo_search_capabilities` 定向检索调用。
