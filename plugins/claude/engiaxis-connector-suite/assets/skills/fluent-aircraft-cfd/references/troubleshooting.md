# Troubleshooting / 排错

Symptom → likely cause → fix. For aircraft external-flow Fluent CFD.

---

## Wrong lift/drag coefficients / Cl、Cd 算错

The flow field looks fine but Cl/Cd are nonsensical.

- **Reference values not set / wrong** → forces aren't normalized correctly.
  Fix: `Compute from → far-field`, then **manually verify reference Area
  (planform) and Length (MAC)**.
- **Force vectors not AoA-corrected** → you measured axial/normal force.
  Fix: drag = `[cos(α),0,sin(α)]`, lift = `[-sin(α),0,cos(α)]` (see
  `parameters.md`; verify axis convention X–Z vs X–Y).
- **`scaled` not enabled** on the report → you get force [N], not the coefficient.

---

## Solution diverges / 发散 (residuals blow up, "floating point exception")

- **Mesh quality**: skewness ≥ 0.85 somewhere. Fix: re-mesh, enforce local sizing
  as "hard", improve LE/TE.
- **Too aggressive start**: second-order + Coupled from a cold start.
  Fix: start first-order upwind for a few hundred iterations, then switch to
  second-order; lower Courant number / under-relaxation; ramp up.
- **Bad initialization**: initialize **from far-field** (Standard), or use FMG/
  hybrid init.
- **Compressibility mismatch**: running constant density at Ma≥0.3.
  Fix: ideal-gas + energy equation.

---

## Won't converge / Cl-Cd keeps drifting / 不收敛

- Residuals at target but **Cl/Cd still oscillating/drifting** → **not converged**.
  Keep iterating until force curves are flat. Don't trust residuals alone.
- Persistent oscillation may be **physical unsteadiness** (separation, buffet) →
  consider a transient (URANS) run rather than forcing steady convergence.

---

## y+ off target / wall friction wrong / 壁面 y+ 不对

- After the first run, plot the **y+ field** on the aircraft wall.
- If y+ ≫ target (wall-function range when you wanted ≤1, or vice versa):
  recompute first-layer height (`parameters.md` estimator) and **re-mesh** the
  boundary layers. y+ depends on the converged flow, so one re-mesh iteration is
  normal.

---

## Post variable missing in CFD-Post / 后处理找不到变量

- **Cp / Mach not available** → Data File Quantities weren't enabled before
  solving. Fix: enable them and re-run (or, if the case is converged, run a few
  more iterations with the quantities enabled, then re-write data).
- Using CFD-Post but file unreadable → set file format to **Legacy** before
  solving.

---

## Meshing fails / poor quality at edges / 网格生成失败

- Local sizing ignored at LE/TE → set the size control to **"hard"**.
- Sharp trailing edge / wing tip → simplify or split the geometry upstream
  (SpaceClaim) before meshing.
- Watertight workflow errors on "Describe Geometry" → check the enclosure is a
  single closed fluid region and the aircraft was Boolean-subtracted.

---

## PyFluent launch / environment / 启动与环境

- `pyfluent.launch_fluent` can't find Fluent → ensure ANSYS is installed and the
  version env var is set (e.g. `AWP_ROOT261` for 2026 R1). Pass
  `product_version=` explicitly if multiple versions are installed.
- Headless/batch: launch with `mode="solver"` (or `"meshing"`) and no UI; for
  journal use `fluent 3ddp -g -i solve.jou`.
- API attribute errors across versions → the settings-API path changed. Inspect
  the live object (e.g. `dir(solver.settings.setup.models)`) and adjust. Lines
  most likely to drift are marked `# VERIFY:` in the scripts.

---

## Symmetry / half-model sanity / 对称模型校验

- Using a half-model? **Halve the reference area** (or double the reported force)
  consistently. Decide once and document it in the config.
