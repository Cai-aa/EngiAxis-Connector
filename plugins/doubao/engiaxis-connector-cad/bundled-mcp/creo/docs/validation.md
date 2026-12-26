# Creo MCP 验证记录

## 1.0.0 / EngiAxis Connector v1.13.0 — 原生工业曲面 P0–P2 全链路实机验证（2026-12-26 · Creo Parametric 13.4.0.0）

- **测试环境**：Windows 11 x64，PTC Creo Parametric `13.4.0.0`（含 Pro/TOOLKIT SDK），MSVC x64（Visual Studio 2026 Build Tools v18.7.3），CREOSON `:9056` + 编译部署的协议 `v5` 原生助手 `creo_skeleton.exe`（9 个 C 模块，0 编译错误）。
- **工具规模与 Schema 预算**：`creo_session_health` 报告 `native_modeling_available: true`、`toolkit_protocol: 5`；内置工具总计 **211** 个（152 CREOSON + 59 Pro/TOOLKIT），叠加默认 10 个 overlay 共 **221** 个本地工具（含可选 `--provider` 最高 270 个）；`tools/list` 全量 JSON Schema 体积 **221,449 字节**（严格低于 225 KB 预算门禁），123 项 Python `pytest` 100% 通过。
- **端到端实机验收结果（49 / 49 检查项全部 `PASS`，所有特征状态 `ACTIVE`，并在独立窗口与临时工作目录执行，测试结束后完整保留用户原有模型 `CROSS_BORE_60.prt` / `CROSS_BORE_60.drw` 与工作目录）**：
  - **P0 基础建面、3D 周期样条与全类型曲面检视（`SURF_E2E_P0.prt`）**：
    - `creo_native_part_create`：新建毫米制零件 `SURF_E2E_P0.prt`（独立窗口 `opened_in_new_window: true`）。
    - `creo_extrude_feature(..., geometry_type="surface")`：开放圆弧截面拉伸生成开放面组（`feature_id=10`，`quilt_id=27`，`surface_ids=[19]`）。
    - `creo_revolve_feature(..., geometry_type="surface")`：开放折线 240° 旋转生成开放面组（`feature_id=35`，`quilt_id=58`，`surface_ids=[48, 46]`）。
    - `creo_sketch_create`（`feature_id=67`，`curve_ids=[70, 72]`）+ `creo_datum_curve_3d_points(..., method="thru_points", closed=True)`（`feature_id=73`，`curve_id=74`）+ `creo_sweep_feature(..., geometry_type="surface")`（`feature_id=75`，`quilt_id=94`，`surface_ids=[90, 88]`）。
    - `creo_blend_feature(..., geometry_type="surface", cap_ends=False)`：双平行截面放样开放面组（`feature_id=123`，`quilt_id=144`，`surface_ids=[124, 126, 128, 130]`）。
    - `creo_surface_boundary_blend`：单方向 2 曲线边界混合（`feature_id=134`，`quilt_id=140`，面积 `2794.94 mm²`）与双方向 2×2 曲线网边界混合（`feature_id=146`，`quilt_id=152`，面积 `3152.34 mm²`）。
    - `creo_surface_fill`：内联封闭矩形平面填充（`feature_id=158`，`quilt_id=191`，面积精确 `2000.0 mm²`）。
    - `creo_inspect_references`：回读 `quilts[]` 共 **7** 个面组、`surfaces[]` 共 **12** 张面，准确识别 5 类真实曲面几何类型：`['b_spline', 'cone', 'cylinder', 'plane', 'ruled']`。
  - **P1 工业 B 面编辑与曲线投影（`SURF_E2E_P1.prt`）**：
    - `creo_surface_offset_copy`：`mode="copy"` 复制生成独立面组（`feature_id=36`，`quilt_id=44`，`pro_feat_geom_copy_local`）；`mode="offset"`（`5.0 mm`）生成独立偏置面组（`feature_id=54`，`quilt_id=53`，`pro_feat_geom_copy_plus_flx_ogf`）。
    - `creo_surface_extend`：开放面组 4 条自由边界向外延伸 `10.0 mm`（`feature_id=89`，`quilt_id=27`，`extend_mode="same"`）。
    - `creo_curve_project`：将 TOP 基准面圆草绘（`feature_id=94`）沿 TOP 方向投影至曲面面组 `Q1`（`feature_id=122`，`curve_ids=[125, 126, 127]`）。
    - `creo_quilt_merge` + `creo_surface_round`：相交两面组 `intersect` 合并（`feature_id=178`，`quilt_id=145`，`surface_ids=[137, 162]`）并对公共边倒 R4 圆角（`feature_id=185`，`quilt_id=145`，`edge_ids=[179]`）。
    - `creo_quilt_trim`：依次验证基准面修剪（`feature_id=247`，`trim_mode="plane"`）、面组修剪（`feature_id=306`，`trim_mode="quilt"`）与投影曲线修剪（`feature_id=321`，`trim_mode="curve"`）。
  - **P2 质量审计、抽壳/加厚实体化、周期 NURBS STEP 与 FMX（`SURF_E2E_P1/THICKEN/SOLIDIFY/NURBS/FMX.prt`）**：
    - `creo_surface_quality_audit`（合并+R4 倒圆面组 `quilt_id=145`）：`surface_count=3`，`shared_edge_count=2`，`max_g0_gap_mm=0`（PASS），`max_g1_angle_deg=0°`（PASS），`max_g2_curvature_jump=0.25 mm⁻¹`（精确等于 $1/R=1/4$），`min_mean_curvature=-0.125 mm⁻¹`，`min_curvature_radius_mm=4.0 mm`，`thicken_recommended_max_mm=3.6 mm`。
    - `creo_check_shellability`（`target_thickness_mm=1.5`）：`shellable=true`，`min_concave_radius_mm=4.0 mm`，`max_safe_thickness_mm=3.8 mm`。
    - `creo_quilt_thicken_solidify`：开放弧面加厚 `2.5 mm` 成实体（`feature_id=35`，`delta_volume_mm3=8513.83 mm³`）；封闭封盖长方体面组实体化（`feature_id=38`，`delta_volume_mm3=30000.0 mm³`，精确吻合 `40×30×25 mm`）。
    - `creo_generate_freeform_nurbs_step(..., preset="dome", closed_v=True, import_to_creo=True)`：生成周期无折痕 B-Spline STEP（`31,187 B`，`periodic_v=true`）并成功导入 Creo `SURF_E2E_NURBS.prt`；实机 `creo_surface_quality_audit` 测得接缝处 `max_g0_gap_mm=0`、`max_g1_angle_deg=0°`、`max_g2_curvature_jump=0`（G0/G1/G2 全通过），高斯曲率 $K \in [2.33\times 10^{-4}, 1.64\times 10^{-3}]\ \text{mm}^{-2}$，最小曲率半径 `22.70 mm`；随后 `creo_quilt_thicken_solidify(thickness_mm=1.5)` 加厚成实体（`feature_id=42`，`delta_volume_mm3=9769.66 mm³`）。
    - `creo_fmx_offset_surfaces`：对 `50×40×30 mm` 实体面偏置 `+3.0 mm`（`feature_id=37`，体积由 `60000.0 mm³` 精确增至 `66000.0 mm³`，`delta_volume_mm3=+6000.0 mm³`）。
- **真机实测期间完成并复验通过的 5 项 C Pro/TOOLKIT 校准修复**：
  1. `features_ext.c`（`ext_populate_feature_section` & `op_sweep_feature`）：已投射双正交参考平面的特征草绘将刚体求解原点固定至 `(0, 0)` 并补齐圆心落轴 Intent Manager 分支，解决 `sketch_create` / `surface_fill` / `blend_feature` / `sweep_feature` 触发 `ProSectionSolveRigid(-1)` 的问题。
  2. `features_ext.c`（`ext_merge_two_quilts_ex`）：Creo `PRO_FEAT_DATUM_QUILT` 面组合并原地吸收次面组至主面组而不新建独立 `PRO_QUILT` 几何项，修正回读顺序（特征面组 → 特征面所属面组 → 活跃主面组 `q1`），消除误删特征并返回 `-4` 的问题。
  3. `surfacing_p1_p2.c`（`op_surface_extend`）：按 Creo 13.4 `ProElemtreeWrite` 实导 XML 校准 `PRO_FEAT_EXTEND` 元素树——使用 `PRO_E_STD_CURVE_COLLECTION_APPL` 替代过时的 `PRO_E_SURF_EXTEND_CHAIN_OF_EDGES`，对齐 `PRO_E_SURF_EXTEND_TYPE`（`2`=相同曲面/`1`=相切/`3`=逼近）、`DIST_STATE=1`、`WAY_OF_MEASURING=1`、`FLIP=1/-1`，消除 `-18`（`PRO_TK_INVALID_TYPE`）。
  4. `surfacing_p1_p2.c`（`op_surface_offset_copy`）：针对 Creo 13.4 中 `PRO_FEAT_OFFSET` 未公开元素树创建的问题，升级 `mode="offset"` 主链路为 `PRO_FEAT_GEOM_COPY`（局部复制独立面组）+ `PRO_FEAT_FLX_OGF`（柔性建模法向偏置，保留原面组完整不变）。
  5. `surfacing_p1_p2.c`（`op_curve_project`）：针对 `ProDtmCrv.h` 中 `PRO_CURVE_TYPE_PROJECTED` 为保留枚举的问题，主链路改用草绘对称拉伸辅助面组 + 原生关联曲面求交曲线（`PRO_CURVE_TYPE_INTSRF`，直接兼容 `ProTrim` 曲线修剪），并辅以 `ProSurfaceParamEval` + Newton 射线-曲面求交生成原生 C2 样条曲线的通用兜底路径。

## 0.8.0 扩展工具

- 使用本机 Codex 配置重新启动 MCP，通过标准输入输出枚举到 188 个公开工具。0.7.0 的 112 个入口全部保留，新增 76 个入口。增加的建模步骤和文件格式沿用已有入口。
- 在同一个 MCP 进程中通过 `creo_inspect_native_connection` 确认 Creo Toolkit 已连接，再在 Creo 13.4.0.0 创建椭圆实体和工程图。椭圆截面半轴 18 × 11 mm、拉伸 5 mm。保存重载得到单个实体，实测体积 3110.163350 mm³。
- `creo_assembly_insert_batch` 在一次作业中插入 3 个组件，保存重载回读同样的组件数。用原生导出和交付入口生成装配 ZIP，核验了文件清单中的 SHA-256。
- `creo_drawing_start_native` 从已保存零件创建工程图，再用 `creo_drawing_build_table` 写入两行两列的原生表格。图纸和表格作业均通过保存重载。
- 35 项回归测试通过，包含多模型改型的旧值检查与回滚、装配包装哈希校验、钣金旧版本处理参数和 Windchill 内容下载。CREOSON 会话和实际 Windchill 站点未完成端到端验证，以上代表性实机结果仅覆盖列出的原生作业。

## 0.7.0 主体、面组和建模步骤

- 本机新启动 MCP 后发现 112 个公开工具。新增入口覆盖空主体、主体分割或修剪、收缩包络和 UDF 扫描。新的基准、布尔、复制、镜像、筋、曲面和特征删除步骤通过 `creo_build_submit` 调用。
- Creo 13.4.0.0 实机创建并保存重载了带基准点、坐标系和 200 mm² 平面填充的独立测试零件。回读到面组 ID、基准 ID、特征名称以及 1000 mm³ 实体体积。
- 通过当前 Creo 会话的新 Toolkit 入口验证了空主体、主体分割、主体修剪和零件曲面子集收缩包络。分割把一个活跃主体变成两个。修剪生成了可回读的特征并保持一个活跃主体。收缩包络生成了一个可读的面组。用于测试这些会话工具的模型均已从会话清除。
- 实机测试发现，修剪或偏移后的面组无法始终通过生成步骤的名称再次定位。后续编辑通过保存版本的 `quilt_id` 确认引用。单独的曲面修剪复测在连接阶段停滞。已释放测试作业的通道占用并校验试件原保存版本的 SHA-256，原生服务仍保留这份试件的待处理作业记录。
- 29 项回归测试通过。UDF、镜像、布尔、筋、实体化、面组编辑和几何投影等新请求通过原生输入协议检查。这些操作及装配合并实体收缩包络仍需实机验证。

## 0.6.1 原生骨架

- 用 Creo 13.4.0.0 的 PTC Pro/TOOLKIT SDK 编译并启动项目自己的骨架助手。本机配置新启动 MCP 后发现 107 个公开工具，含新增的骨架创建与检查两个入口。
- 在桌面账户下通过 MCP 创建了临时装配中的空标准骨架。独立查询确认装配内的骨架名称和 Creo 子类型。重复提交同名请求返回已有骨架，未创建第二个。
- 从会话中清除了测试装配和骨架，再次查询确认两者均已移除。模板复制分支未在本次实机测试中执行。
- 23 项回归测试通过。测试涵盖骨架结果身份、写后回读失败和超时状态。沙箱账户下直接发起的检查仍可能无法附加桌面 Creo 会话。

## 0.6.0 本机检查

- 使用本机 Codex 的 Creo 配置新启动 MCP，发现 105 个公开工具，其中 97 个随主服务提供，8 个由可用的原生连接启用。
- 重新读取在 Creo 13.4.0.0 中保存并重载过的零件。新版参考索引读回了特征 ID、平面 ID 和面 ID，并返回分页信息。
- 20 项回归测试通过。新增测试覆盖批量改型的写前冲突检查、投影视图的父视图核对、族表列类型校验、材料回读、工作区切换与检出状态、多约束装配的发生项路径。测试中的这些操作使用模拟后端。
- 新增原生步骤的请求已通过本机原生连接的输入协议验证。本轮尝试连接当前 Creo 时，J-Link 返回 `XToolkitNotFound`，因此实际新建特征和工程图仍待实机验证。

## 0.5.0 本机检查

- 使用本机 Codex 的 Creo 配置重新启动 MCP，经 `tools/list` 发现 59 个公开工具。其中 53 个随主服务提供，6 个由可用的原生连接启用。检查了工具名、说明、输入定义和能力清单。
- 通过 `creo_build_job` 和 `creo_build_review` 读取此前在 Creo 13.4.0.0 中创建、保存并重载验证的测试零件。回读为 1 个实体，包络为 20 × 10 × 5 mm，体积约 1000 mm³。
- 使用 `creo_build_deliver` 将该零件复制到新的绝对路径，交付文件与保存文件逐字节一致。
- 本轮检查时会话连接服务未响应，原生会话也未完成连接确认。新提交接口的建模请求由测试后端验证，当前 Creo 会话中的新建、旋转、钣金等操作仍需实机验证。

## 回归测试

从 `MCP/Creo` 目录运行。

```powershell
& .\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

测试覆盖工具发现、原生协议隔离、建模步骤校验、作业和保存快照回读、交付文件检查、Creo 编辑回读、文件交换以及 PLM 请求。
