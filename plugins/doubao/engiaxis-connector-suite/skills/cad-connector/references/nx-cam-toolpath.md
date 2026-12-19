# Siemens NX CAM Toolpath (刀路) Workflow Guide (`nx-mcp` v0.23.0)

Use this reference when automating 2.5D/3-axis CNC milling, hole making, toolpath verification, and NC G-code post-processing in Siemens NX via EngiAxis Connector.

## Recommended 4-Stage Pipeline

### Stage 1 — Inspect Geometry & Initialize Non-Template CAM Context
1. Call `ping`, `get_part_summary`, and `inspect_work_part_geometry` to obtain solid body indices and XYZ stock dimensions in mm.
2. Call `initialize_cam_setup(template_name="mill_planar", switch_to_manufacturing=True)`.
3. Call `create_cam_milling_context`:
   - Set `origin` (e.g. top-center or corner of stock), orthogonal `x_axis` / `y_axis`, and `fixture_offset` (`1` = G54, `2` = G55).
   - Assign `part_body_indices` (e.g. `[0]`) and either explicit `blank_body_indices` or AutoBlock `blank_offset` / `blank_offsets`.
   - Always parent subsequent operations under the returned non-template `program_name` (`MCP_PROGRAM`), `method_name` (`MCP_METHOD`), and `geometry_name` (`MCP_WORKPIECE`).

### Stage 2 — Create Parameterized Cutting Tools (`create_cam_cutting_tool`)
Create dedicated, numbered cutters (`flute_length <= overall_length`):
- **Roughing End Mill**: `tool_type="end_mill"`, `diameter=12.0`, `flute_length=36.0`, `overall_length=80.0`, `flute_count=4`, `tool_number=1`
- **Finishing Ball Mill**: `tool_type="ball_mill"`, `diameter=6.0`, `flute_length=18.0`, `overall_length=60.0`, `flute_count=2`, `tool_number=2` (auto `corner_radius = 3.0`)
- **Bull-Nose Mill**: `tool_type="bull_nose"`, `diameter=10.0`, `corner_radius=1.0`, `tool_number=3`
- **Twist / Spot Drill**: `tool_type="drill"`, `diameter=8.0`, `tip_angle_deg=118.0`, `flute_length=40.0`, `overall_length=85.0`, `tool_number=4`
*(Pre-v0.23.0 fallback: use `create_cam_mill_tool` for end mills and `run_python` if `create_cam_cutting_tool` is not listed in the active server tools.)*

### Stage 3 — Create & Configure Operations (`create_cam_standard_operation`)
Build operations in shop-floor machining sequence with explicit speeds & feeds (disabling feed inheritance):
1. **Top Facing / Planar Milling (`operation_type="planar_mill"`)**: `depth_per_cut=1.5`, `stepover_percent=65.0`, `spindle_rpm=4500`, `cut_feed=1000`.
2. **3D Roughing (`operation_type="cavity_mill"`)**: `depth_per_cut=2.0`, `stepover_percent=50.0`, `cut_pattern="follow_part"`, `part_stock=0.3`, `floor_stock=0.2`, `spindle_rpm=6000`, `cut_feed=1200`, `engage_feed=400`.
3. **3D Contour Finishing (`operation_type="fixed_contour"` or `"zlevel_profile"`)**: `stepover_percent=15.0` (or `stepover_mm=0.8`), `part_stock=0.0`, `spindle_rpm=8000`, `cut_feed=900`.
4. **Hole Making (`operation_type="drilling"`)**: `auto_detect_holes=True`, `hole_diameter=8.0` (or explicit `hole_face_selectors`), `peck_depth=3.0`, `total_depth=25.0`, `spindle_rpm=2200`, `cut_feed=240`.

### Stage 4 — Generate, Inspect & Post-Process to NC G-Code
1. Call `generate_cam_toolpath(backend="auto")` (automatically falls back to `UF_PARAM_generate` if NX high-level foreground generation returns empty).
2. Call `inspect_cam_operations` / `inspect_cam_operation_details` and verify `all_have_toolpaths == true` plus non-zero `toolpath_length` and `cutting_time_minutes`.
3. Call `list_cam_postprocessors` to inspect installed `machine_type` postprocessors (or `export_cam_clsf` for neutral CLSF).
4. Call `postprocess_cam_program_locked(file_name="part_machining.nc", machine_type="MILL_3_AXIS", confirmation="I_HAVE_VERIFIED_MACHINE_KINEMATICS_AND_POST")` and verify G/M codes, axis motion bounds, and `M30`/`M02` termination via `inspect_cam_nc_output`. Always remind the operator to run independent machine simulation and dry-run verification before shop-floor cutting.

## One-Line Copyable Prompt Examples

- **中文（三轴粗精铣 + 自动找孔啄钻 + NC 后处理）**：
  `请检查当前 NX 零件几何包围盒，使用 initialize_cam_setup 和 create_cam_milling_context 配置 G54 加工坐标系与 2mm 毛坯余量，通过 create_cam_cutting_tool 创建 T1 Ø12 平底铣刀、T2 Ø6 球头刀和 T3 Ø8 钻头，通过 create_cam_standard_operation 依次建立型腔铣开粗（切深 2mm/步距 50%/余量 0.3mm）、固定轮廓铣精加工（步距 15%/零余量）和 Ø8 自动找孔啄钻（啄深 3mm），调用 generate_cam_toolpath 与 inspect_cam_operations 核验刀路长度与时间后，用 MILL_3_AXIS 输出 part_machining.nc 并回读 G 代码摘要。`
- **English (3-Axis Rough + Contour Finish + Peck Drill + NC Post)**:
  `Inspect the active Siemens NX work part, initialize CAM setup with G54 MCS and 2mm AutoBlock stock via create_cam_milling_context, create T01 D12 end mill, T02 D6 ball mill, and T03 D8 drill via create_cam_cutting_tool, configure Cavity Mill roughing (2mm cut depth, 50% stepover, 0.3mm stock), Fixed Contour finishing (15% stepover, 0 stock), and auto-detected D8 Peck Drilling (3mm peck) via create_cam_standard_operation, generate & inspect toolpaths, and post-process to part_machining.nc.`
