# Industrial Automation Software-Specific Rules (Siemens TIA PLC/HMI, Upper Computer, CAXA 2D, Inovance Offline Review, PCSCHEMATIC V17 & ABB RobotStudio)

## Siemens TIA PLC (`siemens-tia-plc`, MCP 2.3.0 / 33 tools)
- Convert spoken/written control requirements into verifiable criteria (inputs, active polarity, outputs, start/stop rules, interlocks, reversal conditions, fault handling, reset, power-recovery) and separate confirmed facts from assumptions.
- Enforce a single writer per output and deterministic PLC scan order; never guess physical output addresses or safety circuits.
- For global-Bool ladder logic, write editable `design.json` and validate with `plc_check_lad_design` before calling `plc_build_lad_design` into a fresh offline directory. For complex FB/DB/technology objects, use `plc_build_logic_plan`.
- For existing project maintenance, inspect via `plc_health` and `plc_software_summary`, export blocks to a fresh local directory for diffing before import, and always compile + inspect native readback.
- In PLC 2.3.0, use `plc_build_scl_offline` only in `create` mode with a UTF-8 `.scl` file and a NEW local absolute output directory. Success requires vendor compilation, save/close and a distinct native worker reopening the AP21; the tested SCL scope is two synthetic FCs on V21 2100.0.121.1 / S7-1214C V4.2. SCL jobs reject concurrent requests and never automatically retry.
- For an already open authorized test AP21, `plc_compile_report` requires `write` mode and the exact target, preserving diagnostic paths/severity/ancestry; any `COMPILE_FAILED` or `isError=true` must be reported with its original diagnostic text. `plc_export_source_bundle` accepts SCL blocks, writes only a new directory, optionally includes dependencies and reports actual file size/SHA-256. Sample dependency evidence does not prove arbitrary library closure, other CPU/builds or physical runtime.

## Siemens TIA HMI (`siemens-tia-hmi`)
- Call `hmi_bridge_health` first, then `Hmi_List` to verify exact project paths and targets; always use `targets[].name` (the WinCC software name) as `hmiName` rather than guessing the device name.
- Export target screens/templates and keep the original SimaticML XML as a reference baseline.
- Verify layout changes visually before importing. Ensure Classic WinCC test projects have a start screen configured, and only run `Hmi_ImportScreen` / `Hmi_SaveProject` on explicitly authorized closed test AP21 copies without overwriting prior copies.

## Upper Computer / Visual Studio (`siemens-upper-computer`)
- Call `upper_health` (and `upper_environment` for greenfield WinForms projects) first; if the profile/config is invalid, fix config only without connecting to field devices.
- Keep Modbus TCP registers (`offset` is 0-based PDU) strictly separate from direct S7 I-area input bit decoding.
- Verify UI control bindings via `upper_check_bindings` before modifying screens, validate contracts via `upper_contract` + `upper_read_snapshot`, and preview write sequences via `upper_plan_writes` before any authorized live writes.
- Build and verify WinForms starters (`upper_new_winforms_starter`) in isolated output directories and validate normal, idle, fault, and disconnected/stale states.

## CAXA 2D Exchange (`caxa-cad-2d`, Trial)
- Call `caxa_health` first to inspect workspace readiness, read-only mode (`CAXA_MCP_MODE` unset by default), and local CAXA 2024 (`24.0.0.17670`) detection (`DETECTED` only proves the build exists, never an active user document).
- Work in millimeters inside exact user-approved workspace files (`CAXA_MCP_WORKSPACE`); offline drafting (`caxa_example`, `caxa_plate`, `caxa_insert_blocks`, `caxa_plan`, `caxa_preview`), DXF/PDF review, and vector assembly PDF rebuild (`caxa_assembly_plan` → `caxa_assembly_export`) work even without local CAXA installed.
- For isolated CAXA EXB copy operations, always call `caxa_host_plan` first, then pass the exact fields, `job_id`, and `digest` to `caxa_host_execute`; never click desktop approval dialogs automatically, keep original EXB files untouched, inspect completed jobs with `caxa_host_inventory` / `caxa_host_snapshot`, and after any timeout or `RESULT_UNKNOWN` always reconcile via `caxa_host_result` before retrying.
- Disclose conversion limitations honestly: PDF rebuild does not recover native parametric assemblies, associative dimensions, or original layer names, and explicit `WIRE` topology is required for wiring checks.

## Inovance Offline Review (`inovance-offline-review`, Pure Offline)
- Call `inovance_offline_health` first to confirm workspace readiness (`INOVANCE_OFFLINE_WORKSPACE`); no local AutoShop/InoTouchPad installation or device connection is required.
- Treat all CSV/TSV/JSON files strictly as untrusted data, pass only workspace-relative paths, preserve source row numbers, SHA-256 digests, and `UNKNOWN` statuses whenever direction/address/scale/type evidence is missing—never guess Modbus addresses from symbolic/UB tags.
- Only `inovance_generate_report` writes new JSON/Markdown reports under `reports/<uuid>/` and never overwrites source exports. Clearly state that snapshot diffs and binding checks do NOT prove PLC program equivalence, native HMI compilation, or live device runtime behavior.

## PCSCHEMATIC Automation V17 (`pcschematic-automation`, MCP 0.6.6 / 46 tools)
- Call `pcschematic_health` first (passive check; does not launch V17 or prove a native session is attached). All 46 tools accept an `arguments` object envelope.
- Default sessions run read-only under `PCSCHEMATIC_MCP_WORKSPACE`. Native V17 authoring, monostable 5/2 pneumatic composition, associated MECTYPE mechanical envelopes, and `UpdateLists` formula report regeneration require explicit `PCSCHEMATIC_CONFIG` with `allow_write: true`, an initialized isolated workspace marker, and a recorded task-private V17 installation copy (verified baseline: Automation `17.0.2.56` x86 / typelib `2.6` / Python `3.12` x64). Never attach to or kill pre-existing user CAD instances, and never modify COM registration, vendor binaries, or system PATH.
- Preserve source SHA-256 hashes, immutable `job_id` bindings, real installed-library identities, native relationship/isolation readback, and save/close/reopen verification. Treat timeouts as `UNKNOWN` and reconcile via `pcschematic_job` before retrying.
- Do not use GUI mouse/keyboard authoring or external image substitutes. Native CAD pneumatic paths are not fluid/pressure/flow simulation; mechanical envelopes are not certified cabinet mounting clearances or thermal designs; native report design quantities are not procurement/packaging quantities; unsupported PLC macros and remote/cloud libraries must never be fabricated.

## ABB RobotStudio Offline (`robotstudio-offline`, MCP 0.3.1 / 47 tools)
- Call `rs_environment` then `rs_health` first; missing bridge settings/data means unavailable, never a successful station result. Strictly verified against `RobotStudio 2025.3 Build 25.3.11371.0 / net48 x64 / RW 6.16.0025 / IRB6700-235/2.65` (other 2025 builds/RobotWare variants are unverified; `2026/.NET 10` is incompatible).
- Never scan controller networks or connect to physical robots; only dedicated plugin-provisioned local loopback virtual controllers (`IsVirtual && IsLoopback` with `.engiaxis-vc.json` receipt) are permitted. Native writes default OFF; deploying the Station Add-In into `<RobotStudioRoot>\Bin\Addins` requires explicit user execution of `scripts/install.ps1` with directory write permissions sharing `ENGIAXIS_RS_SETTINGS` (pass `-AllowOfflineWrites` only for authorized dedicated offline tests and restart RobotStudio).
- Public translations are in `mm` and quaternions in `w,x,y,z`. Define TCP, non-zero load CoG, and workobject before creating editable native paths. Validate (`rs_path_validate`) against explicit obstacles, synchronize (`rs_rapid_sync`), and read back the native module before running; any geometry, load, attachment, identity, or joint change invalidates prior validation.
- Note that `rs_plan_export` writes a new offline draft folder (`path.json` + `path.mod`, `exist_ok=False`) inside `workspace` without loading ABB even when `allow_offline_writes=false`. On IPC/worker timeout (`OUTCOME_UNKNOWN`), reconcile via `rs_request_status` with the exact `request_id` and never blindly retry mutations. Discrete obstacle sampling is NOT continuous collision certification, self-collision proof, or force/material physics; `pen_down` is planning metadata only and measured ink requires explicit `render_ink=true`.
