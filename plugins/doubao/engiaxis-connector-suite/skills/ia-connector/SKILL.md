---
name: ia-connector
description: Engineering conventions and safety rules for Industrial Automation MCP servers (Siemens TIA Portal V21 PLC, Siemens TIA Classic WinCC HMI, and Windows Upper Computer / Modbus TCP & WinForms).
---

# Industrial Automation Connector Rules (Siemens PLC / HMI / Upper Computer)

## Global Safety & Verification Principles
- **Health check first**: Always start with the read-only health tool (`plc_bridge_health`, `hmi_bridge_health`, or `upper_health`) before inspecting projects or generating artifacts. MCP protocol readiness alone does NOT prove a TIA Portal project or field device is attached.
- **Offline-first & copy protection**: Default sessions do NOT grant project write permissions or configure live field endpoints. Never overwrite production PLC/HMI projects or write to live field devices without explicit user authorization, target project absolute path / device identity confirmation, and dry-run review.
- **Distinguish verification tiers**: Clearly separate offline logic/binding checks, TIA Portal compilation/readback, loopback simulation, and real field-device acceptance. Never fabricate compile results, tag addresses, or live register values.

## Siemens TIA PLC (`siemens-tia-plc`)
- Convert spoken/written control requirements into verifiable criteria (inputs, active polarity, outputs, start/stop rules, interlocks, reversal conditions, fault handling, reset, power-recovery) and separate confirmed facts from assumptions.
- Enforce a single writer per output and deterministic PLC scan order; never guess physical output addresses or safety circuits.
- For global-Bool ladder logic, write editable `design.json` and validate with `plc_check_lad_design` before calling `plc_build_lad_design` into a fresh offline directory. For complex FB/DB/technology objects, use `plc_build_logic_plan`.
- For existing project maintenance, inspect via `plc_health` and `plc_software_summary`, export blocks to a fresh local directory for diffing before import, and always compile + inspect native readback.

## Siemens TIA HMI (`siemens-tia-hmi`)
- Call `hmi_bridge_health` first, then `Hmi_List` to verify exact project paths and targets; always use `targets[].name` (the WinCC software name) as `hmiName` rather than guessing the device name.
- Export target screens/templates and keep the original SimaticML XML as a reference baseline.
- Verify layout changes visually before importing. Ensure Classic WinCC test projects have a start screen configured, and only run `Hmi_ImportScreen` / `Hmi_SaveProject` on explicitly authorized closed test AP21 copies without overwriting prior copies.

## Upper Computer / Visual Studio (`siemens-upper-computer`)
- Call `upper_health` (and `upper_environment` for greenfield WinForms projects) first; if the profile/config is invalid, fix config only without connecting to field devices.
- Keep Modbus TCP registers (`offset` is 0-based PDU) strictly separate from direct S7 I-area input bit decoding.
- Verify UI control bindings via `upper_check_bindings` before modifying screens, validate contracts via `upper_contract` + `upper_read_snapshot`, and preview write sequences via `upper_plan_writes` before any authorized live writes.
- Build and verify WinForms starters (`upper_new_winforms_starter`) in isolated output directories and validate normal, idle, fault, and disconnected/stale states.
