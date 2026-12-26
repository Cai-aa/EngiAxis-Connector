"""Stage 5 — Post-processing. / 后处理

case+data -> Mach/pressure/Cp contours, final Cl/Cd -> images

Run standalone:   python 04_post.py config.yaml
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def run(cfg, solver=None):
    z = cfg["zones"]
    res = cfg["output"]["picture_resolution"]

    if solver is None:
        solver = common.launch(cfg, mode="solver")
        solver.settings.file.read_case(file_name=common.out_path(cfg, "case_file"))
        solver.settings.file.read_data(file_name=common.out_path(cfg, "data_file"))

    results = solver.settings.results

    # --- Final force coefficients ---
    rd = solver.settings.solution.report_definitions
    rd.compute(report_defs=["cd", "cl"])

    # --- Contours: Mach number and pressure coefficient on symmetry plane ---
    # VERIFY: contour object API differs slightly across versions.
    graphics = results.graphics
    for field, name in (("mach-number", "mach"), ("pressure-coefficient", "cp")):
        try:
            graphics.contour[name] = {}
            c = graphics.contour[name]
            c.field = field
            c.surfaces_list = [z["symmetry"], z["wall"]]  # VERIFY attr name
            c.display()
            graphics.picture.x_resolution = res[0]
            graphics.picture.y_resolution = res[1]
            graphics.picture.save_picture(
                file_name=str(Path(cfg["output"]["dir"]) / f"contour_{name}.png")
            )
        except Exception as e:
            print(f"[04_post] contour {name} skipped: {e}  # VERIFY contour API")

    # --- Cp distribution vs chord: do at spanwise stations, INVERT the Cp axis ---
    # VERIFY: create section planes (e.g. 20%, 65% span) then an XY plot of Cp;
    # plot API is version-sensitive. Compare against wind-tunnel data.

    print("[04_post] done. Remember: invert Cp axis; validate Cp vs experiment.")
    return solver


if __name__ == "__main__":
    cfg = common.load_config(common.config_path_from_argv())
    session = run(cfg)
    # session.exit()
