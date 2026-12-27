---
name: creo-drawing-review
description: Read-only three-layer engineering drawing inspection, 7-category quality audit (model sync, collisions, dimensions, title block, BOM, GD&T, notes), tolerance/fit/roughness querying, FAI balloon reporting, and user-confirmed safe fixes for Creo .drw/.dxf/.pdf drawings. 适用于 Creo 工程图审查、审图、检查标注重叠/漏标/标题栏/BOM、按公差或粗糙度检索图纸条款及 FAI 首件检验气泡图。
---

# Creo Drawing Review & Audit Skill (工程图三层只读审查与受控修复规范)

## 1. 自然语言意图匹配与负向消歧规则 (Intent Matching & Disambiguation)

### 优先匹配规则（默认严格只读零修改！）
- **工程图全面质量审查 / 审图 / 校对**（“检查图纸有没有问题”“审图”“查标注重叠和漏标”“核对标题栏和BOM”“Review/Audit drawing”）→ L1 只读 **`creo_review_drawing`**。
- **按条件检索尺寸/公差/配合/粗糙度/GD&T**（“找公差小于 0.05 的尺寸”“查图纸里所有 Ra 1.6”“查 H7/g6 配合”“Query tolerances/roughness/fits”）→ L1 只读 **`creo_query_drawing_items`**。
- **只读查看当前图纸的视图/图幅/尺寸/注释结构**（“看看这张图纸有哪些视图”“Inspect active drawing”）→ L1 只读 **`creo_inspect_drawing`**。
- **生成首件检验(FAI)气泡图与检验报表** → L1 **`creo_generate_fai_balloon_report`**。

### 负向消歧
- **严格只读默认**：只要用户说“审查/检查/校对/看看有没有问题”，`allow_model_mutation = false`，**严禁**顺手修改图纸、**严禁**调用 `creo_generate_engineering_drawing` 重生成图纸。
- **仅导出 PDF/DXF/DWG** → 直接调用 L1 `creo_drawing_export_native` / `creo_exchange_pdf`。
- **仅在已有图纸加剖视/局放/注释** → 转 `creo-engineering-drawing` 的定向 L2 工具。
- **纯解释能力/规则咨询** → 文字说明，不改动任何文件。

## 2. 首选 L1 高级工具 (Primary L1 Tools)
1. **`creo_review_drawing`** — 7 大类机械制图规则三层审计（3D 同步、视图防重叠、文字/标注碰撞、外形与重复尺寸、标题栏完整性、装配 BOM 核对、GD&T 基准与技术要求），支持活页 `.drw` 及离线 `.dxf`/`.pdf`。
2. **`creo_inspect_drawing`** — 活页 `.drw` 全景只读快照（图页、视图包围盒、关联 3D 属性、显示尺寸/注释/GD&T/表格）。
3. **`creo_query_drawing_items`** — 按关键词、公差阈值、ISO 配合、粗糙度、GD&T 或视图精准筛选条目。
4. **`creo_generate_fai_balloon_report`** — 气泡编号图与首件全尺寸检验报表生成。

## 3. 标准执行流程 (Standard Execution Workflow)
1. **识别审图目标**：若用户未指定文件名，先只读调 `creo_session_active_model` 确认当前是否为 `.drw`（若为离线 `.dxf`/`.pdf` 路径则直接传入 `creo_review_drawing`）。
2. **执行只读三层审计**：调用 L1 `creo_review_drawing`（传入 `standard="GB"`/`"ISO"`/`"ANSI"`，需要可视化标注截图时传入 `output_directory` 生成 `*_review_annotated.png` 与各视图 ROI 裁切图）。
3. **结构化汇报**：按 `error` / `warning` / `info` 逐类汇报 7 项规则检查结果、问题坐标/视图与建议方案；未出错项亦简明标注“通过”。
4. **受控修复（仅在用户明确授权时）**：先调 L2 `creo_apply_drawing_fixes(dry_run=true)` 展示待改清单；经用户确认后再传 `dry_run=false, confirm=true` 执行，并自动复审确认问题清零。

## 4. 参数默认值 (Default Parameters)
- `standard`: `"GB"`（按图纸标准切 `"ISO"` / `"ANSI"`）
- `creo_apply_drawing_fixes`: 强制默认 `dry_run=true`（预览不写入），严禁未经确认直接 `confirm=true`

## 5. 失败恢复与防绕过策略 (Failure Recovery & Anti-Bypass Guardrails)
- 若当前 Creo 未打开 `.drw` 或缺少 `pymupdf`/`pillow` 渲染可选依赖：
  - 如实说明缺失项（内置纯 Python DXF 矢量解析始终可用，活页 `.drw` 结构审查始终可用）；
  - **严禁**编造不存在的审查通过结论或伪造尺寸/公差数值；
  - **严禁**自行写外部脚本解析或重绘替代 Creo 审图引擎。

## 6. 结果验证要求 (Verification Requirements)
- 审图过程中对模型与图纸 **0 次未授权写入**；
- 报告完整覆盖 7 大类审计维度并引用真实读回数据；
- 若用户授权执行了自动修复，必须附带复审（re-audit）前后的错误数量对比。

## 7. 允许回退到 L2 / L3 工具的具体条件 (Allowed L2/L3 Fallback Conditions)
- **允许用 L2**：(1) 用户明确授权修复审图问题 → `creo_apply_drawing_fixes`；(2) 需要读取底层全量原生实体细节 → `creo_drawing_inspect_native` / `creo_drawing_inspect_sheet`；(3) 审图后按用户要求手工调整单个视图位置/比例或合并重复孔标注 → `creo_drawing_place_view` / `creo_drawing_resize_view` / `creo_drawing_polish_annotations`。
- **允许用 L3**：仅在查验特定图层/符号/关联模型列表且已说明用途时调用对应只读底层工具。
