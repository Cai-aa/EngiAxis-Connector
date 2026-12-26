# Parameter Lookup Tables / 参数速查表

Recommended values for aircraft external-flow CFD in Fluent. Use with
`workflow.md` (steps) and `config_template.yaml` (where to put them).

---

## Computational Domain / 计算域

| Item | Recommendation |
|---|---|
| Enclosure size | radius/length ≥ **10× characteristic length** (span or chord) |
| Symmetry | half-model on symmetry plane for symmetric aircraft |
| BOI refinement | around aircraft + wake/tail region |

---

## Mesh Quality / 网格质量

| Metric | Target |
|---|---|
| Max skewness | **< 0.85** (closer to 0 is better) |
| Orthogonal / cell quality | **> 0.11** |
| Boundary-layer (inflation) layers | **5–15+** |
| Growth / stretching ratio | **1.1–1.2** |
| Volume fill (external aero) | `poly-hexcore` default |

### y+ Strategy & First-Layer Height / y+ 策略与首层高度

| Wall treatment | Target y+ |
|---|---|
| Wall functions (high-Re) | **30–300** (often ~30) |
| Resolve viscous sublayer (accurate drag, low-Re) | **y+ ≤ 1** |

**First-layer height estimate** (standard flat-plate correlation — verify for your
case): for freestream density ρ, velocity U, viscosity μ, reference length L:

```
Re_L  = ρ·U·L / μ
Cf    ≈ 0.058 · Re_L^(-0.2)        # flat-plate skin friction (turbulent)
τ_w   = 0.5 · Cf · ρ · U²
u_τ   = sqrt(τ_w / ρ)              # friction velocity
y_1   = y⁺_target · μ / (ρ · u_τ)  # first-layer height
```
Total first-cell height for a centroid-based code ≈ 2·y_1. Validate by checking
the actual y+ field after the first run and re-meshing if off.

---

## Compressibility / Solver / Density by Mach / 按马赫数选求解器

| Regime | Mach | Solver | Density | Viscosity |
|---|---|---|---|---|
| Incompressible | < 0.3 | pressure-based | constant | constant or Sutherland |
| Subsonic compressible | 0.3–0.7 | pressure-based (Coupled) | **ideal-gas** | **Sutherland** |
| Transonic | ~0.7–1.2 | **Coupled** or **density-based** | **ideal-gas** | **Sutherland** |
| Supersonic | > 1.2 | **density-based** | **ideal-gas** | **Sutherland** |

Enable the **energy equation** whenever density = ideal-gas.

**Sutherland (3-coefficient) for air** (PyFluent-confirmed defaults):
```
reference_viscosity    = 1.716e-05   [kg/(m·s)]
reference_temperature  = 273.11      [K]
effective_temperature  = 110.56      [K]
```

---

## Turbulence Models / 湍流模型

| Model | Use when |
|---|---|
| **Spalart-Allmaras (S-A)** | attached external aero, cheap & robust; aerospace default |
| **SST k-ω** | separation, adverse pressure gradients, transonic shock/BL interaction |

Far-field turbulence: turbulent intensity ≈ **5%**, turbulent viscosity ratio ≈ **10**.

---

## Operating & Boundary Conditions / 操作条件与边界条件

| Item | Recommendation |
|---|---|
| Operating pressure | high-altitude/high-speed → **0 Pa** (enter absolute P in BC); low-speed → 1 atm |
| Outer boundary | **Pressure Far-Field**: Mach, static pressure, static temperature, flow direction |
| Flow direction | from AoA — X = cos(AoA), Z = sin(AoA) (2D-in-XZ convention; match your axes) |

---

## AoA Force Vectors (lift/drag) / 迎角力矢量 — CRITICAL

Lift and drag must be measured **along/perpendicular to the freestream**, i.e.
rotated by the angle of attack. For AoA = α (rotation in the X–Z plane):

| Report | Force/direction vector |
|---|---|
| **Drag** | `[cos(α), 0, sin(α)]` |
| **Lift** | `[-sin(α), 0, cos(α)]` |

Use these in the report definitions (Stage 4) **and** the reference of the
far-field flow direction (Stage 3). If you leave them on raw X/Y/Z axes you
measure axial/normal force, not lift/drag.

> Axis convention note: the notebook uses X–Z for streamwise–vertical. If your
> mesh uses X–Y, swap the third component into the second. **VERIFY against your
> geometry's axes.**

---

## Reference Values / 参考值

| Item | Set to |
|---|---|
| Compute from | **far-field** |
| Area | **planform/reference area** (verify manually!) |
| Length | **mean aerodynamic chord (MAC)** |
| Density, velocity, viscosity, temperature, pressure | from far-field |

Wrong reference Area or Length → wrong Cl/Cd. Always double-check after
"Compute from far-field".

---

## Solution Methods & Convergence / 求解方法与收敛

| Item | Recommendation |
|---|---|
| Spatial discretization | **Second Order Upwind** |
| Pressure-velocity coupling | SIMPLE (steady) or **Coupled** (faster/robust) |
| Initialization | **Standard**, compute from far-field |
| Residual target | **1e-3 … 1e-6** |
| True convergence | residuals low **AND** Cl/Cd curves flat |

---

## Data File Quantities (enable BEFORE solving) / 提前勾选导出量

- **Pressure Coefficient (Cp)**
- **Mach Number**
- (plus any field you intend to plot in post)
