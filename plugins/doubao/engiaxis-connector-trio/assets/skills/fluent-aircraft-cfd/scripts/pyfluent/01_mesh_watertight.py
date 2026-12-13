"""Stage 2 — Fluent Meshing watertight workflow. / 网格划分（水密工作流）

geometry file -> surface mesh -> boundary layers -> volume mesh -> .msh.h5

Run standalone:   python 01_mesh_watertight.py config.yaml
Or via:           run_pipeline.py

API confirmed against PyFluent watertight user-guide. `# VERIFY:` = check for
your Fluent version.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def run(cfg):
    g = cfg["geometry"]
    m = cfg["mesh"]
    meshing = common.launch(cfg, mode="meshing")

    # --- Initialize watertight workflow ---
    watertight = meshing.watertight()

    # --- Import Geometry ---
    imp = watertight.import_geometry
    imp.file_name.set_state(g["file"])
    imp.length_unit.set_state(g["length_unit"])
    imp()

    # --- Add Local Sizing (LE/TE/curvature). Set sizes to "hard" in real cases. ---
    als = watertight.add_local_sizing_wtm
    als.add_child_to_task()
    als()  # VERIFY: add face/edge size controls + size_control_type="hard" as needed

    # --- Generate the Surface Mesh ---
    sm = watertight.create_surface_mesh
    sm.cfd_surface_mesh_controls.max_size = m["surface_max_size"]
    sm.cfd_surface_mesh_controls.min_size = m["surface_min_size"]  # VERIFY attr name
    sm()

    # --- Describe Geometry (fluid region) ---
    dg = watertight.describe_geometry
    dg.update_child_tasks(setup_type_changed=False)
    dg.setup_type = "fluid"  # enclosure is fluid, not solid
    dg.update_child_tasks(setup_type_changed=True)
    dg()

    # --- Update Boundaries (wall / far-field / symmetry from named selections) ---
    watertight.update_boundaries()  # VERIFY: set boundary_label_type_list per zone

    # --- Create Regions ---
    watertight.create_regions()  # VERIFY: task name; some versions: update_regions()

    # --- Add Boundary Layers (inflation) ---
    bl = watertight.add_boundary_layers
    bl.add_child_to_task()
    bl.control_name.set_state("aero-prism")
    # VERIFY: set number_of_layers / growth rate / first-height on the child task:
    # bl.number_of_layers.set_state(cfg["mesh"]["bl_layers"])
    # bl.first_aspect_ratio / first_height ... (attr names vary by version)
    bl.insert_compound_child_task()
    watertight.add_boundary_layers_child_1()

    # --- Generate the Volume Mesh ---
    vm = watertight.create_volume_mesh_wtm
    vm.volume_fill.set_state(m["volume_fill"])
    vm.volume_fill_controls.hex_max_cell_length.set_state(m["surface_max_size"])
    vm()

    # --- Save mesh ---
    mesh_file = common.out_path(cfg, "mesh_file")
    meshing.meshing.File.WriteMesh(FileName=mesh_file)
    print(f"[01_mesh] wrote {mesh_file}")
    return meshing


if __name__ == "__main__":
    cfg = common.load_config(common.config_path_from_argv())
    session = run(cfg)
    # session.exit()  # uncomment to close Fluent when running standalone
