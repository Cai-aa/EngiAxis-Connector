---
name: ia-connector
description: Engineering conventions and safety rules for Industrial Automation MCP servers (Siemens TIA Portal V21 PLC, Siemens TIA Classic WinCC HMI, Windows Upper Computer / Modbus TCP & WinForms, CAXA 2D Exchange, and Inovance Offline Review).
---

# Industrial Automation Connector Rules (Siemens PLC / HMI / Upper Computer / CAXA 2D / Inovance Offline Review)

## Global Safety & Verification Principles
- **Use target MCP directly & check health first**: Start with the software's own read-only health tool (`plc_bridge_health`, `hmi_bridge_health`, `upper_health`, `caxa_health`, or `inovance_offline_health`) before inspecting projects or generating artifacts; do not call `connector_status` when the target IA MCP is already mounted. MCP readiness alone does NOT prove a TIA Portal project, CAXA active document, or field device is attached.
- **Offline-first & copy protection**: Default sessions do NOT grant project write permissions or configure live field endpoints. Never overwrite production PLC/HMI projects or write to live field devices without explicit user authorization, target absolute path / device identity confirmation, and dry-run review.
- **Distinguish verification tiers**: Separate offline logic/binding checks, TIA Portal compilation/readback, loopback simulation, and real field-device acceptance. Never fabricate compile results, tag addresses, or live register values.

## Software-Specific Playbooks (Read `references/siemens-tia-and-caxa.md` on demand)
- **Siemens TIA PLC (`siemens-tia-plc`, MCP 2.3.0 / 33 tools)**: Validate ladder `design.json` via `plc_check_lad_design` before `plc_build_lad_design` / `plc_build_logic_plan`; use `plc_build_scl_offline` (create mode only, fresh dir, no concurrent retries), `plc_compile_report`, and `plc_export_source_bundle` per `references/siemens-tia-and-caxa.md`.
- **Siemens TIA HMI (`siemens-tia-hmi`)**: Call `hmi_bridge_health` → `Hmi_List` (use `targets[].name` as `hmiName`); preserve SimaticML XML baselines and edit isolated AP21 copies only.
- **Upper Computer (`siemens-upper-computer`)**: Call `upper_health`; separate 0-based PDU Modbus registers from S7 I-area inputs; verify via `upper_check_bindings` and `upper_plan_writes` before authorized writes.
- **CAXA 2D Exchange (`caxa-cad-2d`)**: Call `caxa_health`; stay within `CAXA_MCP_WORKSPACE`, use `caxa_host_plan` → `caxa_host_execute` on isolated EXB copies, and reconcile timeouts with `caxa_host_result`.
- **Inovance Offline Review (`inovance-offline-review`, Pure Offline, MCP 0.1.0 / 7 tools)**: Call `inovance_offline_health`; pass workspace-relative paths under `INOVANCE_OFFLINE_WORKSPACE`, preserve `UNKNOWN` when evidence is missing, and write reports only via `inovance_generate_report` under `reports/<uuid>/` (see `references/siemens-tia-and-caxa.md`).

## Candidate source integration: PCSCHEMATIC Automation V17

PCSCHEMATIC0.6.6 is an independently tested source candidate, pending formal Suite
software/source-profile registration. Read `docs/PCSCHEMATIC_AUTOMATION.zh.md` and
its immutable source lock before setup. It is not an additional active software
or edition/license capability merely because these proposal files exist.

If its dedicated MCP is already mounted, use `pcschematic_health` directly, then
explicit native connection and isolated-workspace tools. Preserve source hashes,
real installed-library identities, native relationship/isolation evidence and
save/reopen/report checks. No mouse/keyboard authoring or external image substitute.
Native pneumatic paths are not fluid simulation; mechanical envelopes and design
quantities are not certified mounting or purchase data. Do not fabricate unsupported
macros/remote sources or use another software ID to force current Suite setup.
