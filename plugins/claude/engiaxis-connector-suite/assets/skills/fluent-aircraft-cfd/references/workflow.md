# 5-Stage Workflow + Pitfalls / 五阶段工作流与易错点

Aircraft external-flow CFD in ANSYS Fluent. Each stage lists the steps, then the
mistakes that most often ruin results. Parameter values live in
`parameters.md`; fixes for failures live in `troubleshooting.md`.

---

## Stage 1 — Geometry & Computational Domain / 几何与计算域

Done **upstream** (SpaceClaim / DesignModeler), before meshing. The geometry file
handed to the pipeline must already satisfy these.

**Steps:**
1. **Import & repair** the aircraft solid (STEP/IGES). Patch broken faces.
2. **Symmetry half-model**: for a symmetric aircraft, cut on the symmetry plane
   and keep one half — halves the cell count.
3. **Create the enclosure** (half-sphere / cylinder / box) around the aircraft,
   then **Boolean subtract** the aircraft solid from it to leave the fluid cavity.
4. **BOI (Body of Influence)**: add refinement bodies around the aircraft and
   wake/tail to capture wakes and shocks.
5. **Named selections**: name boundaries now — `symmetry`, `farfield`,
   `aircraft`/`wall`. Meshing and BCs depend on these names.

**Sizing rule:** enclosure radius/length ≥ **10× characteristic length** (span or
chord) so the far boundary doesn't interfere. See `parameters.md`.

**Pitfalls / 易错点:**
- ❌ Enclosure left as **solid** — must be **fluid**.
- ❌ Sharp **trailing edge** / wing tip not simplified or split → meshing fails or
  quality collapses there.
- ❌ Forgetting named selections → boundaries are unnamed in Fluent, BC setup is
  guesswork.

---

## Stage 2 — Meshing (Fluent Meshing Watertight) / 网格划分

Use the **Watertight Geometry workflow** — the efficient path for clean external
aero geometry. PyFluent object: `meshing_session.watertight()`.

**Task sequence:**
1. **Import Geometry** — file + length unit.
2. **Add Local Sizing** — face/edge sizing on leading edge, trailing edge,
   high-curvature fuselage. **Set size control to "hard"** so it is enforced.
3. **Generate the Surface Mesh** — set max/min size (`cfd_surface_mesh_controls`).
4. **Describe Geometry** — fluid region (enclosure), capture symmetry.
5. **Update Boundaries** — assign boundary types (wall / symmetry / pressure-far-field).
6. **Create Regions**.
7. **Add Boundary Layers** (inflation/prism) — capture the boundary layer:
   **5–15+ layers**, **growth rate 1.1–1.2**, first-layer height from target y+.
8. **Generate the Volume Mesh** — `poly-hexcore` is a good default for external aero.

**Mesh quality targets:** max **skewness < 0.85** (lower is better),
**orthogonal/cell quality > 0.11**. See `parameters.md`.

**Pitfalls / 易错点:**
- ❌ Local sizing not set to **"hard"** → mesher ignores the size constraint at
  the edges that matter most (LE/TE).
- ❌ **First-layer height** wrong for the target y+ → wall friction (hence drag)
  is captured incorrectly. Use the y+ estimator in `parameters.md`.
- ❌ Skewness ≥ 0.85 anywhere → divergence or inaccurate solution.

---

## Stage 3 — Solver Setup / 求解器设置

Choose physics from the Mach number and accuracy goal (see SKILL.md decision tree).

**Steps & values:**
1. **General/solver** by Mach:
   - Ma<0.3: pressure-based, constant-density air (incompressible).
   - Ma≥0.3: enable **energy**, density = **ideal-gas**, viscosity = **Sutherland**.
   - Transonic/supersonic (Ma≈0.8+): **Coupled** (pressure-based) or
     **density-based** solver.
2. **Turbulence model**: **Spalart-Allmaras** (cheap, robust for attached aero) or
   **SST k-ω** (better for separation/adverse gradients).
3. **Operating conditions**: high-altitude/high-speed → **operating pressure 0 Pa**
   and enter absolute static pressure in the BC (reduces round-off). Low-speed → 1 atm.
4. **Boundary conditions**: outer boundary = **Pressure Far-Field** with Mach
   number, static pressure, static temperature, and **flow-direction components
   from AoA** (e.g. X = cos(AoA), Z = sin(AoA)). Turbulent intensity ~5%,
   viscosity ratio ~10.
5. **Reference values**: set **Compute from → far-field**, then **manually verify
   reference Area and Length** (planform area & MAC). This is what converts forces
   into Cl/Cd.

**Pitfalls / 易错点:**
- ❌ **Reference values wrong/omitted** → Cl and Cd come out completely wrong even
  if the flow field is correct. Always verify area & length.
- ❌ Flow direction left axis-aligned, ignoring AoA → effective AoA = 0.

---

## Stage 4 — Solve / 求解

**Steps & values:**
1. **Methods**: spatial discretization = **Second Order Upwind** (accuracy).
   Pressure-based → SIMPLE or Coupled.
2. **Report definitions** — create **lift and drag** force reports on the aircraft
   wall. **CRITICAL: set the force vectors with AoA correction**, not raw axes:
   - drag direction = `[cos(AoA), 0, sin(AoA)]`
   - lift direction = `[-sin(AoA), 0, cos(AoA)]`
   Attach them to report plots/monitors so you can watch Cl/Cd live.
3. **Initialize**: Standard Initialization, compute **from far-field**.
4. **Iterate**: residual target **1e-3 … 1e-6**; hundreds–thousands of iterations.

**Convergence — judge by BOTH:**
- Residuals below target, **AND**
- Cl and Cd curves **flat/stable** (no drift). Residuals alone are not enough.

**Pitfalls / 易错点:**
- ❌ Stopping when residuals hit target but **Cl/Cd still drifting** → not converged.
- ❌ Force vectors on absolute X/Y axes without AoA → you're monitoring
  axial/normal force, not lift/drag.

---

## Stage 5 — Post-Processing / 后处理

**Before solving** (so the data is in the file):
- Set file format to **Legacy** if using CFD-Post.
- In **Run Calculation → Data File Quantities**, enable **Pressure Coefficient
  (Cp)** and **Mach Number** (and anything else you'll plot).

**After convergence:**
1. **Contours**: Mach and pressure on the symmetry plane and spanwise section
   planes — look for the **λ-shock** in transonic cases.
2. **Streamlines**: visualize surface vortices and separation points.
3. **Final forces**: Report → Forces → **Compute** for the final Cl, Cd.
4. **Cp distribution**: plot Cp vs chord at key spanwise stations (e.g. 20%, 65%
   span) and compare to **wind-tunnel data** for validation. **Invert the Cp axis**
   (aerospace convention).

**Pitfalls / 易错点:**
- ❌ Forgot to enable Cp in Data File Quantities → variable missing in CFD-Post,
  must re-run.
- ❌ Cp axis not inverted → plot doesn't match papers/reports.
