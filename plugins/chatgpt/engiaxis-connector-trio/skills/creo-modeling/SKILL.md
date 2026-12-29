---
name: creo-modeling
description: Parametric 3D part modeling, batch feature-graph creation, dimension/parameter editing, surfacing, sheetmetal, plastics, 2D-to-3D reconstruction, and 3D DFM audit in PTC Creo Parametric. 适用于 Creo 三维建模、新建零件、参数化改尺寸、工业曲面、钣金、塑胶特征、2D翻模及三维 DFM 可制造性检查。
---

# Creo 3D Modeling Skill (三维参数化建模与改模规范)

## 1. 自然语言意图匹配与负向消歧规则 (Intent Matching & Disambiguation)

### 优先匹配规则
- **新建零件 / 多特征三维建模**（如“建一个法兰/支架/底座/阶梯轴”“画一个带孔和倒角的零件”“Create a parametric 3D part”）→ 直接调用 L1 **`creo_execute_feature_graph`**（单次批量成型，世界坐标投影 + 语义选面选边）。
- **二维图纸(DXF/PDF)翻模建三维**（“2D转3D”“DXF翻模”）→ L1 **`creo_reconstruct_3d_from_2d`**（先 `dry_run=true` 预览）。
- **三维可制造性(DFM)/壁厚/拔模/倒扣/干涉审查** → L1 只读 **`creo_dfm_audit_model`**。
- **查询模型尺寸/单位/包围盒/质量** → L1 只读 **`creo_inspect_model_summary`**。
- **已有模型仅修改个别尺寸/参数/材料** → L2 `creo_edit_dimension` / `creo_edit_dimension_batch` / `creo_edit_parameter` / `creo_material_assign`。
- **已有零件仅追加单个特征**（如仅加一个 R3 圆角、M8 攻丝孔、2mm 抽壳、螺旋螺纹/弹簧、塑胶螺丝柱/卡扣、钣金折弯）→ 对应 L2 单步原生特征工具。

### 负向消歧
- 用户要求**出工程图/三视图/二维图纸** → 转 `creo-engineering-drawing`（L1 `creo_generate_engineering_drawing`）。
- 用户要求**审查工程图** → 转 `creo-drawing-review`（L1 `creo_review_drawing`）。
- 用户仅要求**导出 STEP/IGES** → 直接调用 L1 `creo_exchange_model`，勿修改特征。
- 用户仅要求**解释能力/咨询参数** → 纯文字回答，严禁创建或改动任何模型。

## 2. 首选 L1 高级工具 (Primary L1 Tools)
1. **`creo_session_ensure_ready`** — 单次调用完成连接检查、自动启动、`toolkit_protocol: 7` 检测与窗口隔离（`open_new_window` vs `use_current_empty_window`）。
2. **`creo_execute_feature_graph`** — 多特征参数化三维建模与骨架主控建模首选入口（支持新建零件或直接在已有 `*_skel.prt` 骨架上运行，1 次调用完成拉伸/旋转/扫描/混合（含 `geometry_type="surface"` 开放截面）/孔/攻丝孔/阵列/圆角/倒角/抽壳/拔模/筋/镜像/基准轴点坐标系/3D曲线/曲面修剪合并加厚实体化/发布几何 + 跨步追踪 datum/curve/quilt ID + 赋材料 + 保存 + 质量包围盒回读）。
3. **`creo_inspect_model_summary`** — 只读模型单位、包围盒与质量摘要。
4. **`creo_dfm_audit_model`** — 只读注塑/压铸/CNC 3D DFM 审查。
5. **`creo_reconstruct_3d_from_2d`** — 2D DXF/PDF 翻模建 3D。
6. **`creo_surface_quality_audit`** / **`creo_sheetmetal_export_flat_dxf`** — 曲面 G0/G1/G2 质量审计与钣金 1:1 展开导出。

## 3. 标准执行流程 (Standard Execution Workflow)
1. **单次会话就绪**：先调 `creo_session_ensure_ready(auto_launch=true, working_directory=...)` 感知活动文档与 `window_action`（已有模型打开时传 `new_window=true` 保护原模型；无需串行重复调用 `creo_session_health`）。
2. **多特征建模一次成型**：构造声明式 `steps[]` 调用 `creo_execute_feature_graph`，统一使用 `section_frame="world"`、`direction_world` 与语义选择器（`top_face`、`outer_vertical_edges` 等），避免每步全量拉取 `creo_inspect_references`。
3. **已有模型改尺寸**：先调 `creo_inspect_dimensions` 读取精确尺寸名与当前值，再传 `expected_value` 调用 `creo_edit_dimension` / `creo_edit_dimension_batch`，最后 `creo_edit_regenerate` + `creo_document_save`。
4. **纯解释护栏**：咨询类请求零写操作。

## 4. 参数默认值 (Default Parameters)
- `units`: `"mmns"`（右手法则 Z-up 毫米制）
- `create_default_datums`: `true`
- `section_frame`: `"world"`
- `new_window`: 当 `window_action == "open_new_window"` 时默认 `true`
- 特征顺序：主基体（拉伸/旋转）→ 凸台/切除/孔 → 阵列/镜像 → 抽壳/拔模/筋 → 圆角/倒角放最后。
- 盘/环/带孔类零件防踩坑：创建带中心通孔的法兰、套筒或垫片时，优先拆分为「外圆实心拉伸 → 中心通孔切除/打孔」两步，不要在单草绘中画同心双圆直接拉伸（易触发草绘求解失败重试）。

## 5. 失败恢复与防绕过策略 (Failure Recovery & Anti-Bypass Guardrails)
- **严禁 Shell 绕行与翻读源码**：所有建模/查询/导出操作必须直接调用已连接的 `creo_*` MCP 工具；**严禁**使用 PowerShell/Bash 翻读 `creo_mcp` 插件源码、手工冷启动 `python -m creo_mcp.server` 或自行拉起 Java 桥接进程。如遇连接超时或桥接异常，最多重试 1 次 `creo_session_ensure_ready`；仍失败时立即向用户报告具体错误与端口状态，切勿长时间在终端自救绕行。
- **严禁绕过**：若原生建模或某类特征受限（例如局部 Pro/TOOLKIT 不支持变截面扫描 VSS、不支持拉伸内置拔模、不支持草图驱动约束编辑）：
  - **严禁**自行编译/修改 Pro/TOOLKIT 辅助程序；
  - **严禁**切换到其他 CAD 软件或用外部脚本偷换模型；
  - **严禁**在未报告原因的情况下盲目调用未校准 Mapkey 宏。
- **正确恢复**：先使用已知等价原生组合（如拔模在拉伸后用 `creo_draft_feature`，多截面过渡用 `creo_surface_boundary_blend` / `creo_blend_feature`），若仍受限则明确向用户报告具体边界和缺失项。

## 6. 结果验证要求 (Verification Requirements)
- 全部新建/修改特征状态为 `ACTIVE` 且无再生失败特征；
- 包围盒 `(Lx, Ly, Lz)` 与目标设计尺寸一致，实体体积 `> 0`；
- 已保存 `.prt` 文件（及用户请求的 STEP/STL 导出文件）在磁盘存在且非空；
- **精简校验**：直接以 `creo_execute_feature_graph` / `creo_inspect_model_summary` 的返回结果做核验即可；除非用户明确要求，否则**不要**手写脚本逐行解析 `.stp` 文本，也**不要**额外生成 Markdown 校验报告。

## 7. 允许回退到 L2 / L3 工具的具体条件 (Allowed L2/L3 Fallback Conditions)
- **允许用 L2**：(1) 已有零件仅追加 1–2 个局部特征（圆角、倒角、攻丝孔、螺旋扫描螺纹/弹簧、塑胶特征、钣金折弯、原生曲面编辑）；(2) 精确尺寸/参数/材料定向修改；(3) 局部参考检查（`creo_preview_sketch_frame` / `creo_resolve_references` / 过滤版 `creo_inspect_references`）。
- **允许用 L3**：仅当构建复杂工业曲面需要先创建独立 2D 草绘曲线/3D 基准点轴坐标系，或进行 Family Table/层/关系式细粒度操作时，经 `creo_search_capabilities` 精准调用。
