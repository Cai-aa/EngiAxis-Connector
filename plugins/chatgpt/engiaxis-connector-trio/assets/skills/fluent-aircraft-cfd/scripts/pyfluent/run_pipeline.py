"""End-to-end orchestrator. / 端到端流水线编排

    python run_pipeline.py config.yaml

Stage 01 (meshing mode) writes the .msh; then ONE solver session is reused for
setup -> solve -> post (faster than relaunching per stage). The numbered stage
files have leading digits (not import-safe), so they're loaded by path.
"""
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402


def _load_stage(filename):
    spec = importlib.util.spec_from_file_location(filename.replace(".py", ""), HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(config_path):
    cfg = common.load_config(config_path)

    mesh = _load_stage("01_mesh_watertight.py")
    setup = _load_stage("02_solver_setup.py")
    solve = _load_stage("03_solve.py")
    post = _load_stage("04_post.py")

    # Stage 2: mesh (meshing session) -> .msh, then close meshing.
    meshing_session = mesh.run(cfg)
    try:
        solver = meshing_session.switch_to_solver()
    except Exception:
        # fallback: relaunch solver and read the written mesh
        meshing_session.exit()
        solver = common.launch(cfg, mode="solver")
        solver.settings.file.read_mesh(file_name=common.out_path(cfg, "mesh_file"))

    # Stages 3-5 reuse the one solver session.
    setup.run(cfg, solver=solver)
    solve.run(cfg, solver=solver)
    post.run(cfg, solver=solver)

    solver.settings.file.write(file_name=common.out_path(cfg, "case_file"), file_type="case")
    print("[run_pipeline] complete. Verify Cl/Cd plateau and Cp vs experiment.")
    # solver.exit()


if __name__ == "__main__":
    main(common.config_path_from_argv())
