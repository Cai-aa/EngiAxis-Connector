---
name: ia-connector
description: Engineering conventions and safety rules for Industrial Automation MCP servers (Siemens TIA Portal V21 PLC, Siemens TIA Classic WinCC HMI, Windows Upper Computer / Modbus TCP & WinForms, CAXA 2D Exchange, Inovance Offline Review, and PCSCHEMATIC Automation V17).
---

# Industrial Automation Connector Rules (Siemens PLC / HMI / Upper Computer / CAXA 2D / Inovance Offline Review / PCSCHEMATIC V17)

## Global Safety & Verification Principles
- **Use target MCP directly & check health first**: Start with the software's own read-only health tool (`plc_bridge_health`, `hmi_bridge_health`, `upper_health`, `caxa_health`, `inovance_offline_health`, or `pcschematic_health`) before inspecting projects or generating artifacts; do not call `connector_status` when the target IA MCP is already mounted. MCP readiness alone does NOT prove a TIA Portal project, CAXA active document, PCSCHEMATIC V17 instance, or field device is attached.
- **Offline-first & copy protection**: Default sessions do NOT grant project write permissions or configure live field endpoints. Never overwrite production PLC/HMI/electrical projects or write to live field devices without explicit user authorization, target absolute path / device identity confirmation, and dry-run review.
- **Distinguish verification tiers**: Separate offline logic/binding checks, TIA Portal compilation/readback, PCSCHEMATIC native COM readback, loopback simulation, and real field-device acceptance. Never fabricate compile results, tag addresses, or live register values.

## Software-Specific Playbooks (Read `references/siemens-tia-and-caxa.md` on demand)
- **Siemens TIA PLC (`siemens-tia-plc`, MCP 2.3.0 / 33 tools)**: Validate ladder `design.json` via `plc_check_lad_design` before `plc_build_lad_design` / `plc_build_logic_plan`; use `plc_build_scl_offline` (create mode only, fresh dir, no concurrent retries), `plc_compile_report`, and `plc_export_source_bundle` per `references/siemens-tia-and-caxa.md`.
- **Siemens TIA HMI (`siemens-tia-hmi`)**: Call `hmi_bridge_health` → `Hmi_List` (use `targets[].name` as `hmiName`); preserve SimaticML XML baselines and edit isolated AP21 copies only.
- **Upper Computer (`siemens-upper-computer`)**: Call `upper_health`; separate 0-based PDU Modbus registers from S7 I-area inputs; verify via `upper_check_bindings` and `upper_plan_writes` before authorized writes.
- **CAXA 2D Exchange (`caxa-cad-2d`)**: Call `caxa_health`; stay within `CAXA_MCP_WORKSPACE`, use `caxa_host_plan` → `caxa_host_execute` on isolated EXB copies, and reconcile timeouts with `caxa_host_result`.
- **Inovance Offline Review (`inovance-offline-review`, Pure Offline, MCP 0.1.0 / 7 tools)**: Call `inovance_offline_health`; pass workspace-relative paths under `INOVANCE_OFFLINE_WORKSPACE`, preserve `UNKNOWN` when evidence is missing, and write reports only via `inovance_generate_report` under `reports/<uuid>/` (see `references/siemens-tia-and-caxa.md`).
- **PCSCHEMATIC Automation V17 (`pcschematic-automation`, MCP 0.6.6 / 46 tools)**: Call `pcschematic_health` first (passive check); defaults to read-only under `PCSCHEMATIC_MCP_WORKSPACE`, requires explicit `PCSCHEMATIC_CONFIG` (`allow_write` + isolated workspace marker + task-private V17 copy) for native authoring/writes, preserves source hashes, real installed-library identities, save/reopen readback, and native UpdateLists report verification; never conflates CAD pneumatic paths, mechanical envelopes, or design quantities with fluid simulation, cabinet mounting clearance, or procurement quantities (see `references/siemens-tia-and-caxa.md`).
