---
name: fluent-aircraft-cfd
description: |
  Use when running ANSYS Fluent aircraft/aerofoil external-flow aerodynamic
  CFD — generating PyFluent or journal/TUI scripts to mesh, solve, and
  post-process external aerodynamics (lift/drag, Cl/Cd, Cp), automate a
  geometry→mesh→solve→post pipeline, or debug convergence and wrong force
  coefficients.
  触发：飞行器/飞机/战斗机/无人机/机翼 气动仿真、外流场仿真、Fluent/PyFluent CFD、
  升阻力/Cl/Cd 计算、网格/求解/后处理自动化、/fluent-aircraft-cfd
---

# Fluent Aircraft External-Flow CFD / 飞行器外流场气动仿真

## Overview / 概述

Automate **ANSYS Fluent external aerodynamics** for aircraft, fighter jets,
UAVs, wings, and airfoils by generating **PyFluent** (primary) or
**journal/.jou TUI** (secondary) scripts that drive a single pipeline:

为飞行器外流场气动仿真生成 **PyFluent**（主）或 **journal/.jou TUI**（备）脚本，
驱动一条流水线：

```
geometry file → Fluent Meshing (watertight) → solver setup → solve → post
几何文件      →  Fluent Meshing 水密工作流   →  求解器设置  → 求解 → 后处理
```

**Config-driven / 配置驱动**: collect case parameters into `config_template.yaml`,
then the scripts/templates consume it — so one toolset serves many cases
(different Mach, AoA, geometry). 把工况参数收进 `config_template.yaml`，脚本读取它，
一套工具复用到不同 Ma / AoA / 几何。

Targets Fluent **2024 R1 → 2026 R1** via the PyFluent modern settings API.
API 写法基于 PyFluent 现代 settings API，覆盖 2024 R1 到 2026 R1。

## When to Use / 何时使用

- Setting up or scripting any aircraft/wing/airfoil external-flow Fluent case
- Automating meshing (Fluent Meshing watertight) + solve + post for aero CFD
- Computing/monitoring lift & drag (Cl, Cd) or plotting Cp, Mach contours
- Choosing solver / turbulence model / y+ strategy for a flight regime
- Debugging: divergence, wrong Cl/Cd, missing post variables, bad mesh quality

**Not for:** internal flows, CAD/geometry creation (do that in SpaceClaim first),
structural/thermal/multiphase, non-Fluent solvers.

## Prerequisites / 前置条件

```bash
pip install ansys-fluent-core pyyaml   # PyFluent + config parsing
```
- ANSYS Fluent 2024 R1+ installed & licensed (env detected via `AWP_ROOT*` /
  `ansys-fluent-core`); for journal/batch you also need the `fluent` launcher.
- A **prepared geometry file** (`.scdoc`, `.pmdb`, `.step`, `.iges`, `.cad`).
  Geometry/domain creation is assumed done — see `references/workflow.md` §1 for
  the rules an upstream CAD step must satisfy (symmetry half-model, enclosure
  ≥10× characteristic length, named selections).

## Decision Tree / 决策树 (do this BEFORE writing the script)

These are the engineering choices that change the whole setup. Get them from the
case's Mach number and accuracy goal. 这几个判断决定整套设置，先定。

```dot
digraph decide {
  rankdir=TB; node [shape=box];
  ma [shape=diamond label="Mach number?"];
  inc [label="Incompressible:\npressure-based, constant density"];
  ig  [label="Compressible:\nideal-gas + Sutherland viscosity"];
  solv [shape=diamond label="Transonic/supersonic\nshocks?"];
  coupled [label="Coupled (pressure-based)\nor density-based solver"];
  pbase [label="Pressure-based\n(SIMPLE/Coupled)"];
  ma -> inc [label="Ma < 0.3"];
  ma -> ig  [label="Ma >= 0.3"];
  ig -> solv;
  solv -> coupled [label="yes (Ma~0.8+)"];
  solv -> pbase [label="no"];
}
```

| Choice | Rule |
|---|---|
| **Compressibility** | Ma<0.3 → incompressible (constant density). Ma≥0.3 → **ideal-gas** density + **Sutherland** viscosity. |
| **Solver** | Low/moderate → pressure-based. Transonic/supersonic (Ma≈0.8+, shocks) → **Coupled** or **density-based**. |
| **Turbulence** | Aerospace external flow → **Spalart-Allmaras (S-A)** or **SST k-ω**. |
| **y+ strategy** | Wall functions → y+ 30–300. Resolve viscous sublayer (accurate drag) → **y+ ≤ 1**. Drives first-layer height. |
| **Operating pressure** | High-altitude/high-speed → set **0 Pa**, enter absolute pressure in BC. Low-speed → 1 atm. |

Full rationale and values: **`references/parameters.md`**.

## Pipeline (5 stages) / 流水线

Read **`references/workflow.md`** for the detailed steps and per-stage pitfalls.
Brief map:

1. **Geometry & domain** (upstream/CAD): half-model on symmetry plane, enclosure
   ≥10× char. length, BOI refinement, named selections, fluid (not solid).
2. **Mesh** — Fluent Meshing watertight: surface mesh → describe geometry →
   boundary layers (5–15, growth 1.1–1.2) → volume mesh. Skewness <0.85.
3. **Solver setup** — models, ideal-gas+Sutherland, operating conditions,
   pressure-far-field with **AoA flow direction**, **reference values**.
4. **Solve** — 2nd-order upwind, **lift/drag report definitions with
   AoA-corrected force vectors**, init from far-field, watch Cl/Cd plateau.
5. **Post** — pre-check Data File Quantities (Cp, Mach), contours/streamlines,
   Cp distribution vs experiment, final force compute.

## How to Use the Scripts / 怎么用脚本

1. **Fill the config.** Copy `config_template.yaml`, set geometry path, Mach, AoA,
   altitude/freestream P&T, reference area & length, y+ target, turbulence model,
   solver, output paths.
2. **Pick the toolset:**
   - **PyFluent** (default, best for AI agents): edit/run `scripts/pyfluent/*`.
     `run_pipeline.py` orchestrates all stages from the config.
   - **journal/TUI** (batch, version-stable, no Python): `scripts/journal/*.jou`,
     run with `fluent 3ddp -g -i solve.jou`.
3. **Customize from the config**, not by hardcoding. The scripts are
   **parameterized templates**.
4. **Verify locally.** This skill cannot run Fluent. Do a dry-run; lines that may
   differ across Fluent versions are marked `# VERIFY: ...`.

PyFluent vs journal: prefer **PyFluent** when you can reason about/inspect state
programmatically; use **journal** for headless batch on machines without the
Python package or for maximum version stability.

## Files / 文件

| Path | Purpose |
|---|---|
| `config_template.yaml` | Case parameters (the single source of truth) |
| `references/workflow.md` | 5-stage detailed workflow + pitfalls |
| `references/parameters.md` | Lookup tables: y+, mesh quality, turbulence, compressibility, **AoA force vectors**, reference values |
| `references/troubleshooting.md` | Divergence, wrong Cl/Cd, missing post vars, mesh/launch failures |
| `scripts/pyfluent/` | `common.py` (helpers) + `01_mesh_watertight` → `02_solver_setup` → `03_solve` → `04_post`, orchestrated by `run_pipeline.py` |
| `scripts/journal/` | `mesh.jou` / `solve.jou` / `post.jou` (TUI batch) |

## Common Mistakes / 常见易错点 (see troubleshooting.md)

- **Wrong Cl/Cd**: reference values not set/computed, or force vectors not
  AoA-corrected → you measured axial/normal force, not lift/drag.
- **Stopping too early**: residuals low but Cl/Cd still drifting → not converged.
- **Missing Cp in post**: forgot to enable Data File Quantities (Cp, Mach) before
  solving.
- **Bad mesh**: skewness ≥0.85, or local sizing not set to "hard", or first-layer
  height wrong for the target y+.
- **Solid domain**: enclosure left as solid instead of fluid.
