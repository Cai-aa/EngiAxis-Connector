"""Stage 3 — Solver setup. / 求解器设置

mesh (.msh.h5) -> models, ideal-gas+Sutherland, operating conditions,
pressure-far-field (AoA), reference values -> case (.cas.h5)

Run standalone:   python 02_solver_setup.py config.yaml
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def run(cfg, solver=None):
    f = cfg["flow"]
    p = cfg["physics"]
    z = cfg["zones"]

    if solver is None:
        solver = common.launch(cfg, mode="solver")
        # read the mesh produced by stage 01
        solver.settings.file.read_mesh(file_name=common.out_path(cfg, "mesh_file"))
        # VERIFY: some versions use file.read_case for .msh; or read(file_type="mesh")
    solver.settings.mesh.check()

    setup = solver.settings.setup

    # --- Solver type by regime ---
    # VERIFY: exact enum strings, e.g. "pressure-based" / "density-based-implicit"
    if p["solver"] == "density-based":
        setup.general.solver.type = "density-based-implicit"
    else:
        setup.general.solver.type = "pressure-based"

    # --- Models ---
    if p["compressible"]:
        setup.models.energy.enabled = True
    viscous = setup.models.viscous
    if p["turbulence"] == "sst-komega":
        viscous.model = "k-omega"
        viscous.k_omega_model = "sst"
    else:  # spalart-allmaras
        viscous.model = "spalart-allmaras"

    # --- Material: air as ideal gas + Sutherland viscosity ---
    air = setup.materials.fluid["air"]
    if p["compressible"]:
        air.density.option = "ideal-gas"
        air.viscosity.option = "sutherland"
        air.viscosity.sutherland.option = "three-coefficient-method"
        air.viscosity.sutherland.reference_viscosity = 1.716e-05
        air.viscosity.sutherland.reference_temperature = 273.11
        air.viscosity.sutherland.effective_temperature = 110.56

    # --- Operating conditions ---
    setup.general.operating_conditions.operating_pressure = p["operating_pressure"]

    # --- Boundary condition: pressure far-field with AoA flow direction ---
    fdir = common.flow_direction(cfg)
    pff = setup.boundary_conditions.pressure_far_field[z["farfield"]]
    pff.momentum.gauge_pressure = f["static_pressure"]  # absolute, since op.P=0
    pff.momentum.mach_number = f["mach"]
    pff.thermal.temperature = f["static_temperature"]
    pff.momentum.flow_direction[0] = fdir[0]
    pff.momentum.flow_direction[1] = fdir[1]
    pff.momentum.flow_direction[2] = fdir[2]
    pff.turbulence.turbulent_intensity = f["turbulent_intensity"]
    pff.turbulence.turbulent_viscosity_ratio = f["turbulent_viscosity_ratio"]

    # --- Reference values (turn forces into Cl/Cd) ---
    rv = setup.reference_values
    # VERIFY: compute_from accepts the far-field zone name in most versions
    try:
        rv.compute_from = z["farfield"]
    except Exception:
        pass
    rv.area = cfg["reference"]["area"]
    rv.length = cfg["reference"]["length"]
    # VERIFY area for half-model: HALVE the reference area if geometry.half_model

    case_file = common.out_path(cfg, "case_file")
    solver.settings.file.write(file_name=case_file, file_type="case")
    print(f"[02_setup] wrote {case_file}")
    return solver


if __name__ == "__main__":
    cfg = common.load_config(common.config_path_from_argv())
    session = run(cfg)
    # session.exit()
