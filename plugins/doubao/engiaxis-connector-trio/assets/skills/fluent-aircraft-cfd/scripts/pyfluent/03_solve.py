"""Stage 4 — Solve. / 求解

case (.cas.h5) -> methods, lift/drag monitors (AoA-corrected), init, iterate
-> data (.dat.h5)

Run standalone:   python 03_solve.py config.yaml
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def run(cfg, solver=None):
    s = cfg["solve"]
    z = cfg["zones"]

    if solver is None:
        solver = common.launch(cfg, mode="solver")
        solver.settings.file.read_case(file_name=common.out_path(cfg, "case_file"))

    sol = solver.settings.solution

    # --- Spatial discretization: second order upwind ---
    # VERIFY: discretization_scheme keys/values vary by version. Common keys:
    # "mom" (momentum), "k", "omega"/"epsilon", "pressure", "density", "energy".
    try:
        sol.methods.discretization_scheme = {
            "mom": "second-order-upwind",
            "k": "second-order-upwind",
            "omega": "second-order-upwind",
            "pressure": "second-order",
        }
    except Exception:
        # TUI fallback (codes vary): solver.tui.solve.set.discretization_scheme(...)
        pass

    # --- Enable Cp + Mach in the data file BEFORE solving (for post) ---
    # VERIFY path; GUI = Run Calculation -> Data File Quantities.
    try:
        sol.run_calculation.data_file_quantities.cell_quantities = [
            "pressure-coefficient", "mach-number",
        ]
    except Exception:
        pass  # if unavailable, set it in 04_post via re-run, or in the GUI

    # --- Lift & drag report definitions with AoA-corrected force vectors ---
    drag_vec, lift_vec = common.aoa_vectors(cfg)
    rd = sol.report_definitions
    rd.drag["cd"] = {}
    rd.drag["cd"] = {"zones": [z["wall"]], "force_vector": drag_vec, "scaled": True}
    rd.lift["cl"] = {}
    rd.lift["cl"] = {"zones": [z["wall"]], "force_vector": lift_vec, "scaled": True}

    # --- Monitor plots so you can watch Cl/Cd plateau ---
    for name in ("cd", "cl"):
        sol.monitor.report_plots.create(name=name)
        sol.monitor.report_plots[name] = {"report_defs": [name]}

    # --- Residual target ---
    # VERIFY: residual monitor path varies; e.g.
    # sol.monitor.residual.equations["continuity"].absolute_criteria = target
    target = s["residual_target"]

    # --- Initialize from far-field (standard) ---
    init = sol.initialization
    init.initialization_type = "standard"
    init.standard_initialize()

    # --- Iterate ---
    sol.run_calculation.iterate(iter_count=s["iterations"])

    data_file = common.out_path(cfg, "data_file")
    solver.settings.file.write(file_name=data_file, file_type="data")
    print(f"[03_solve] wrote {data_file}")

    # Report converged values
    rd.compute(report_defs=["cd", "cl"])
    print("[03_solve] check that Cl/Cd plateaued (residuals alone are not enough)")
    return solver


if __name__ == "__main__":
    cfg = common.load_config(common.config_path_from_argv())
    session = run(cfg)
    # session.exit()
