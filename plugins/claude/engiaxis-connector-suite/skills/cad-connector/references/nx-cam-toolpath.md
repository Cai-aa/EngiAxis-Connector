# Siemens NX CAM Pro Workflow Guide (`nx-mcp` v1.0.0 · All 9 Domains)

Use this reference when automating Siemens NX CAM across 2.5D/3-axis milling, Hole Making, 3+2 indexed multi-sided setups, 4-axis rotary, 5-axis simultaneous, multi-blade (impeller/blisk), turning/mill-turn, 2/4-axis wire EDM, probing, generic motion, additive deposition, toolpath audit, simulation, and shop-floor deliverable packs.

## Domain Tool Matrix

| Domain | Key Tools |
| :--- | :--- |
| **Feature Analysis & Material DB** | `analyze_cam_part_features` (true concave hole vs convex boss outward-normal classification, tap-drill matches, corner radii, steep/shallow faces, rotational symmetry), `list_cam_materials` (14 materials), `recommend_cam_cutting_parameters` |
| **Multi-MCS Context & Lifecycle** | `create_cam_mcs_setup` (G54–G59 / tilted MCS + AutoBlock/Offset/Cylinder/explicit blank + clearance plane), `list_cam_mcs_setups`, `manage_cam_operation` (suppress/unsuppress/rename/delete/copy/move), `create_cam_milling_context` |
| **Full-Spectrum Tooling** | `create_cam_tool_pro` (mill, ball, bull-nose, face, chamfer, T-slot, dovetail, barrel, lollipop, thread mill, spot/center/twist/step drill, counterbore, countersink, reamer, boring bar, tap, OD/ID turning, grooving, parting, OD/ID threading, touch probe, wire electrode, deposition head), `inspect_cam_tools`, `create_cam_cutting_tool` |
| **2.5D / 3-Axis Milling + NCM** | `create_cam_3axis_operation` (`face_milling`, `floor_wall`, `pocketing`, `wall_profiling`, `planar_mill`, `planar_profile`, `groove_milling`, `planar_deburring`, `cavity_mill`, `adaptive_roughing`, `plunge_milling`, `rest_milling`, `zlevel_profile`, `zlevel_undercut`, `area_mill`, `fixed_contour`, `contour_surface_area`, `streamline`, `curve_drive`, `flow_mill_single`/`multiple`/`ref_tool`, `deburring_3axis`), `configure_cam_non_cutting_moves` (helical/ramp/arc/plunge, safe clearance, transfer, G41/G42 cutcom) |
| **Hole Making** | `create_cam_hole_operation` (`spot_drilling`, `drilling`, `peck_drilling`, `sequential_drilling`, `spot_facing`, `hole_milling`, `boss_milling`, `countersinking`, `counterboring`, `chamfer_hole`, `radial_groove_milling`, `boring_reaming`, `tapping`, `thread_milling`) using true concave-hole filtering & NX 2412 `CycleTable.AxialStepover` |
| **One-Click Process Planner** | `plan_cam_machining_process` (`execute=False` preview, `execute=True` builds MCS + tools + complete ordered rough → rest → floor/wall → Z-level → spot → peck → tap → chamfer chain & generates toolpaths) |
| **3+2 / 4-Axis / 5-Axis / Multi-Blade** | `create_cam_3plus2_setup`, `create_cam_rotary_operation` (`rotary_roughing`, `rotary_floor`, `rotary_deburring`, `turn_milling`), `create_cam_5axis_operation` (`variable_contour`, `variable_guiding_curves`, `variable_streamline`, `swarf_drive`, `contour_profile`, `zlevel_5axis`, `multi_axis_roughing`, `multi_axis_deburring`, `tube_rough`, `tube_finish`), `create_cam_multiblade_operation` (`impeller_*`, `blisk_*`) |
| **Turning & Mill-Turn** | `create_cam_turning_context`, `create_cam_turning_operation` (`facing`, `rough_turn_od`, `finish_turn_od`, `rough_bore_id`, `finish_bore_id`, `groove_od`/`id`/`face`, `thread_od`/`id`, `part_off`, `centerline_drill`), `create_cam_millturn_context` |
| **Wire EDM & Special** | `create_cam_wedm_context`, `create_cam_wedm_operation` (`internal_trim`, `external_trim`, `nocore`, `open_profile`), `create_cam_probing_operation`, `create_cam_generic_motion`, `create_cam_additive_operation` |
| **Audit, Sim, Post & Shop Docs** | `audit_cam_toolpaths`, `list_builtin_sim_machines` (`sim01`–`sim18`), `mount_builtin_sim_machine` (safe `dry_run=True` default), `list_cam_postprocessors`, `inspect_cam_nc_output` (G-code safety rules: M30/M02, G54–G59, G43/H match, spindle-before-cut, rapid Z floor, machine limits), `generate_cam_shop_docs` (zero-CDN bilingual HTML + CSV + JSON), `export_cam_manufacturing_pack` (NC + CLSF + Shop Docs + `manifest.json` + `SHA256SUMS.txt`), `postprocess_cam_program_locked` |

## Safety Discipline

- Always preview with `plan_cam_machining_process(execute=False)` or `mount_builtin_sim_machine(dry_run=True)` before mutating complex shop setups.
- Postprocessing requires `NX_MCP_ENABLE_POSTPROCESS=1` AND exact confirmation string `I_HAVE_VERIFIED_MACHINE_KINEMATICS_AND_POST`.
- Every exported NC program & Shop Doc carries `production_certified: false` — operators must perform machine simulation, tool-length verification, and reduced-feed dry-run before shop-floor cutting.

## One-Line Copyable Prompt Examples

- **三轴智能规划 + 体检 + 工艺单交付包**：
  `请先调用 analyze_cam_part_features 体检当前 NX 零件（区分内孔与外凸台、识别圆角与陡峭面），再用 plan_cam_machining_process(material="AL6061", execute=true) 自动创建 G54 坐标系、刀具与粗/二粗/精/孔加工全套刀路，调用 audit_cam_toolpaths 完成刀轨体检后，用 MILL_3_AXIS 导出含 NC、CLSF、双语程序单 HTML/CSV 与 SHA256SUMS.txt 的加工交付包。`
- **3+2 定轴 + 五轴联动**：
  `请为当前 NX 零件建立 G54 主坐标系与倾斜 30° 的 3+2 局部坐标系（create_cam_3plus2_setup），创建球头刀与鼓形刀，并分别配置 variable_contour（前倾 10° / 侧倾 5°）与 swarf_drive 五轴精加工工序。`
- **车铣复合 / 线切割**：
  `请初始化车铣复合上下文（create_cam_millturn_context），创建 OD 车刀、切槽刀与螺纹刀，并依次建立端面、粗车、精车、切槽、车螺纹与切断工序。`
