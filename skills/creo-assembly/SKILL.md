---
name: creo-assembly
description: Inspect assembly BOM trees, count component quantities, place constrained components (mate/align/offset/insert/csys), check interference, and batch-generate assembly engineering drawings in PTC Creo Parametric. 适用于 Creo 装配体结构查看、BOM 清单统计、零件约束装配、装配干涉检查及装配体出图。
---

# Creo Assembly Skill (装配体管理、约束装配与协同规范)

## 1. 自然语言意图匹配与负向消歧规则 (Intent Matching & Disambiguation)

### 优先匹配规则
- **查看装配体层级 / BOM 树 / 子装配结构** → L1 只读 **`creo_assembly_tree`**。
- **统计每个零件数量 / 装配清单 / BOM 数量** → L1 只读 **`creo_assembly_component_inventory`**。
- **装入零件或子装配并添加工程约束（重合/对齐/偏距/插入/坐标系）** → L1 **`creo_assembly_place_constrained`**。
- **检查装配干涉** → L1 只读 **`creo_dfm_audit_model`**。
- **为整套装配体及全部子零件批量出工程图** → L1 **`creo_batch_generate_assembly_drawings`**；仅出单张总装图（含 BOM 与球标）→ L1 **`creo_generate_engineering_drawing`**（`include_bom=true, create_balloons=true`）。
- **对比两个装配体 BOM 数量差异** → L2 只读 `creo_assembly_compare_quantities`。

### 负向消歧
- 仅查看装配结构/数量/干涉时严格**只读零修改**；
- 已有装配工程图(`.drw`)仅导出 PDF → 直接用 L1 `creo_drawing_export_native` / `creo_exchange_pdf`；
- 咨询类问题仅文字解释，不修改装配体。

## 2. 首选 L1 高级工具 (Primary L1 Tools)
1. **`creo_assembly_tree`** — 读取装配体层级 BOM 树、路径与变换矩阵（只读）。
2. **`creo_assembly_component_inventory`** — 汇总去重零件数量与全部实例路径（只读）。
3. **`creo_assembly_place_constrained`** — 带工程约束（`mate`/`align`/`mate_offset`/`align_offset`/`insert`/`csys`）装入元件并自动回读校验。
4. **`creo_dfm_audit_model`** — 装配干涉与失败特征只读检查。
5. **`creo_batch_generate_assembly_drawings`** / **`creo_generate_engineering_drawing`** — 装配体批量或单张工程图出图。

## 3. 标准执行流程 (Standard Execution Workflow)
1. **先感知再操作**：确认目标 `.asm` 为活动或已加载模型，先调 `creo_assembly_tree` / `creo_assembly_component_inventory` 了解现有层级与实例路径。
2. **约束装入与验证**：使用 `creo_assembly_place_constrained` 传入清晰约束列表（如 `align` 轴线 + `mate` 端面），核对返回的 `occurrence` 与 `transform`。
3. **再生与干涉复核**：执行 `creo_edit_regenerate`，必要时调 `creo_dfm_audit_model` 核验零干涉后 `creo_document_save`。
4. **纯解释护栏**：咨询类请求不改动任何 `.asm` 文件。

## 4. 参数默认值 (Default Parameters)
- `include_skeletons`: `false`（自顶向下骨架设计任务时设为 `true`）
- `paths`: `true`
- 约束推荐组合：轴类件用 `align`（轴线）+ `mate`（端面）；定位件用 `mate` + `align` + `align` 或 `csys`。

## 5. 失败恢复与防绕过策略 (Failure Recovery & Anti-Bypass Guardrails)
- 若约束参考面/基准名缺失或再生失败，先调 `creo_inspect_references` 读取目标组件真实基准/面名称并向用户确认，**严禁**编造不存在的基准名、**严禁**改用未校准 Mapkey 强行点菜单、**严禁**切换其他 CAD 软件。

## 6. 结果验证要求 (Verification Requirements)
- 装入元件后 `verified == true`，且 `occurrence` 路径与空间变换矩阵读回正常；
- 装配体再生无报错、无缺失参照；
- 若进行 BOM 核对或出图，元件总数与实际装配体一致。

## 7. 允许回退到 L2 / L3 工具的具体条件 (Allowed L2/L3 Fallback Conditions)
- **允许用 L2**：装配级跨件切除（`creo_assembly_cutout`）、骨架模型查看/创建（`creo_assembly_inspect_skeleton` / `creo_assembly_create_skeleton`）、实例位姿批量复核（`creo_assembly_review_placements`）、两版装配 BOM 对比（`creo_assembly_compare_quantities`）。
- **允许用 L3**：仅当明确只需要单 CSYS 坐标系重合装入（`creo_assembly_insert`）或替换族表实例（`creo_family_replace_occurrence`）时使用。
