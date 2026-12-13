"""Shared helpers for the Fluent aircraft external-flow pipeline.

Loads the YAML config and provides launch + AoA-geometry helpers used by every
stage. Import-safe module name (no leading digit) so stages can `import common`.

CFD methodology: references/*.md.  PyFluent API confirmed against the official
"Modeling External Compressible Flow" (wing) and "Ahmed Body" examples; lines
that may differ across Fluent versions are marked `# VERIFY:`.
"""
import math
import os
import sys
from pathlib import Path

import yaml

import ansys.fluent.core as pyfluent


def load_config(path):
    """Read the case YAML into a dict."""
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def out_path(cfg, key):
    """Resolve an output file path (output.dir + the named file)."""
    out_dir = Path(cfg["output"]["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    return str(out_dir / cfg["output"][key])


def _axis_index(name):
    return {"x": 0, "y": 1, "z": 2}[name.lower()]


def aoa_vectors(cfg):
    """Lift & drag direction vectors, rotated by AoA in the streamwise-lift plane.

    drag is ALONG the freestream, lift is PERPENDICULAR to it. Getting this wrong
    means you measure axial/normal force, not lift/drag (references/parameters.md).
    """
    alpha = math.radians(cfg["flow"]["aoa_deg"])
    si = _axis_index(cfg["axes"]["streamwise"])
    li = _axis_index(cfg["axes"]["lift"])
    drag = [0.0, 0.0, 0.0]
    lift = [0.0, 0.0, 0.0]
    drag[si] = math.cos(alpha)
    drag[li] = math.sin(alpha)
    lift[si] = -math.sin(alpha)
    lift[li] = math.cos(alpha)
    return drag, lift


def flow_direction(cfg):
    """Freestream flow-direction components for the pressure-far-field BC."""
    drag, _ = aoa_vectors(cfg)  # flow direction == drag (streamwise) direction
    return drag


def launch(cfg, mode, processor_count=4):
    """Launch Fluent in 'meshing' or 'solver' mode.

    VERIFY: if multiple ANSYS versions are installed, pass product_version=
    explicitly, e.g. product_version="26.1.0" for 2026 R1.
    """
    return pyfluent.launch_fluent(
        precision="double",
        processor_count=processor_count,
        mode=mode,
        # product_version="26.1.0",  # VERIFY: uncomment/adjust for your install
    )


def config_path_from_argv(default="config.yaml"):
    return sys.argv[1] if len(sys.argv) > 1 else default
