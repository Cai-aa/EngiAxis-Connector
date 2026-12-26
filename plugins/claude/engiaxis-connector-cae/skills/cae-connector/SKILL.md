---
name: cae-connector
description: Simulation setup, bridge checks, and deterministic verification rules for Abaqus, Ansys (Workbench / Fluent / ICEM CFD / AEDT), COMSOL, CST, ANSA, HyperWorks, Adams, CalculiX, and DIgSILENT PowerFactory.
---

# CAE Connector Workflow (Abaqus / Ansys / COMSOL / CST / ANSA / PowerFactory / CalculiX)

1. Enforce consistent engineering units (`mm - tonne - s - N - MPa` for structural FEA; `m - kg - s` for CFD; report stresses in `MPa` and modal frequencies in `Hz`).
2. Confirm in-application bridges or batch executables are live before executing session commands (Abaqus `127.0.0.1:48152`, Ansys Workbench `127.0.0.1:9885`, Ansys ICEM CFD `icemcfd -batch -script`).
3. Inspect geometry, material properties, mesh quality (determinant / skewness / orthogonal quality), boundary conditions, and solver convergence residuals before summarizing engineering findings.
4. For CST Studio Suite 2025/2026 VBA history commands (`cst_add_to_history_tool`, `cst_execute_vba_tool`):
   - **Never** emit `.Temperature "293.15"` (or any `.Temperature` call) inside `With Material ... End With`, `With Background ... End With`, `With Boundary ... End With`, `With MeshSettings ... End With`, or `With Units ... End With` — CST 2025/2026 ActiveX Automation rejects it with `(10091) ActiveX Automation: no such property or method`.
   - Inside `With Units ... End With`, always use `.TemperatureUnit "Kelvin"` (or `"Celsius"` / `"Fahrenheit"`) to set temperature units.
   - Only configure numeric ambient/boundary temperatures inside dedicated thermal solver VBA objects (`ThermalSolver`, `ThermalSurfaceProperties`, `ThermalSteadyStateSolver`, `ThermalTransientSolver`) when running thermal or coupled EM-thermal studies.
5. For **DIgSILENT PowerFactory (`powerfactory`, MCP v0.2.0 · 28 tools)**:
   - Always call `pf_health` first (environment/ABI check without consuming a vendor license), then `pf_connect` and `pf_context` to verify native version (`24.0.x` baseline; 2025/2026 unverified), active workspace, and available license modules.
   - Default sessions launch in native `/readonlymode` on local SQLite via an isolated Engine worker (never attaching to an existing GUI). Any write operation requires explicit user authorization, an isolated workspace initialized by `workspace-init`, `allow_write=true`, a `PFBRIDGE:<workspace_id>`-marked offline project/copy, and per-call `confirm=true`.
   - Always report exact native units and port sign conventions; treat `pf_native_report` (ElmRes/ComRes CSV cross-check) as same-solver extraction verification rather than an independent solver, and never automatically replay writes after `TIMEOUT` or `WORKER_EXITED` before reconnecting and reading back state.
