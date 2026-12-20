"""Native Creo engineering drawing primitives via the local Pro/TOOLKIT helper (protocol >= 5)."""

from __future__ import annotations

from functools import partial
from math import isfinite
from pathlib import Path

from .catalog import BOOLEAN, DRAWING, INDEX, NUMBER, POSITIVE, STRING, binding, choices, schema
from .creoson import CreosonError
from .skeleton_tools import helper_protocol, request_json

POINT2 = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
GTOL_TYPES = (
    "straightness",
    "flatness",
    "circularity",
    "cylindricity",
    "profile_of_line",
    "profile_of_surface",
    "angularity",
    "perpendicularity",
    "parallelism",
    "position",
    "concentricity",
    "symmetry",
    "circular_runout",
    "total_runout",
)


def _check_finite(value) -> None:
    if type(value) in (int, float):
        if not isfinite(value):
            raise CreosonError("All numeric drawing inputs must be finite.")
    elif isinstance(value, dict):
        for item in value.values():
            _check_finite(item)
    elif isinstance(value, list):
        for item in value:
            _check_finite(item)


def _ensure_v5(runner: Path | None) -> Path:
    if runner is None or helper_protocol(runner) < 5:
        raise CreosonError(
            "Native Creo drawing tools require the compiled Pro/TOOLKIT helper (protocol >= 5). "
            "Rebuild native/creo_skeleton.exe with Creo Parametric TOOLKIT SDK + MSVC."
        )
    return runner


def create_drawing_silent(client, args: dict, *, runner: Path) -> dict:
    payload: dict = {
        "op": "drawing_create_silent",
        "drawing": args["drawing"],
        "model": args["model"],
        "template": args["template"],
    }
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=60)


def draw_gb_frame(client, args: dict, *, runner: Path) -> dict:
    payload: dict = {"op": "drawing_draw_gb_frame"}
    for key in (
        "drawing", "sheet", "part_name", "drawing_no", "material",
        "scale_label", "mass_str", "designer", "reviewer", "company",
        "projection_label", "sheet_label",
    ):
        if key in args and args[key] is not None:
            payload[key] = args[key]
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=45)


def inspect_native(client, args: dict, *, runner: Path) -> dict:
    payload: dict = {"op": "drawing_inspect_full"}
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    if "max_dimensions" in args:
        payload["max_dimensions"] = args["max_dimensions"]
    return request_json(client, _ensure_v5(runner), payload, writes=False, timeout=60)


def set_options(client, args: dict, *, runner: Path) -> dict:
    options = args["options"]
    if not isinstance(options, dict) or not options:
        raise CreosonError("Provide a non-empty options dictionary.")
    payload: dict = {
        "op": "drawing_set_options",
        "options": {str(k): str(v) for k, v in options.items()},
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=30)


def add_general_view(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    payload: dict = {
        "op": "drawing_create_general_view",
        "view_name": args["view_name"],
        "orientation": args.get("orientation", "FRONT"),
        "position": [float(args["position"][0]), float(args["position"][1])],
        "sheet": int(args.get("sheet", 1)),
        "exploded": bool(args.get("exploded", False)),
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    if "model" in args:
        payload["model"] = args["model"]
    if "scale" in args:
        payload["scale"] = float(args["scale"])
    if "display_style" in args:
        payload["display_style"] = args["display_style"]
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=45)


def add_projected_view(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    payload: dict = {
        "op": "drawing_create_projected_view",
        "parent_view": args["parent_view"],
        "view_name": args["view_name"],
        "position": [float(args["position"][0]), float(args["position"][1])],
        "exploded": bool(args.get("exploded", False)),
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=45)


def move_view_native(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    payload: dict = {
        "op": "drawing_move_view",
        "view": args["view"],
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    if "delta" in args:
        payload["delta"] = [float(args["delta"][0]), float(args["delta"][1])]
    if "target_center" in args:
        payload["target_center"] = [float(args["target_center"][0]), float(args["target_center"][1])]
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=30)


def add_section_view(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    payload: dict = {
        "op": "drawing_create_section_view",
        "parent_view": args["parent_view"],
        "view_name": args["view_name"],
        "section_name": args["section_name"],
        "position": [float(args["position"][0]), float(args["position"][1])],
        "section_area": args.get("section_area", "full"),
        "show_arrows": bool(args.get("show_arrows", True)),
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    if "datum_plane" in args:
        payload["datum_plane"] = args["datum_plane"]
    if "scale" in args:
        payload["scale"] = float(args["scale"])
    if "display_style" in args:
        payload["display_style"] = args["display_style"]
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=45)


def add_detail_view(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    payload: dict = {
        "op": "drawing_create_detail_view",
        "parent_view": args["parent_view"],
        "view_name": args["view_name"],
        "center": [float(args["center"][0]), float(args["center"][1])],
        "radius": float(args["radius"]),
        "position": [float(args["position"][0]), float(args["position"][1])],
        "scale": float(args.get("scale", 2.0)),
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=45)


def show_annotations(client, args: dict, *, runner: Path) -> dict:
    payload: dict = {
        "op": "drawing_show_annotations",
        "show_dimensions": bool(args.get("show_dimensions", True)),
        "show_axes": bool(args.get("show_axes", True)),
        "show_notes": bool(args.get("show_notes", False)),
        "show_gtols": bool(args.get("show_gtols", True)),
        "show_surface_finish": bool(args.get("show_surface_finish", True)),
        "show_datum_tags": bool(args.get("show_datum_tags", True)),
        "cleanup_dimensions": bool(args.get("cleanup_dimensions", True)),
        "erase_zero_dimensions": bool(args.get("erase_zero_dimensions", True)),
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    if "view" in args:
        payload["view"] = args["view"]
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=60)


def add_note(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    lines = [str(line) for line in args["lines"]]
    if not lines:
        raise CreosonError("Provide at least one note line.")
    payload: dict = {
        "op": "drawing_add_note",
        "lines": lines,
        "position": [float(args["position"][0]), float(args["position"][1])],
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    if "sheet" in args:
        payload["sheet"] = int(args["sheet"])
    if "font" in args:
        payload["font"] = str(args["font"])
    if "text_height_mm" in args:
        payload["text_height_mm"] = float(args["text_height_mm"])
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=30)


def add_gdt(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    payload: dict = {
        "op": "drawing_add_gdt",
        "gtol_type": args["gtol_type"],
        "tolerance_value": str(args["tolerance_value"]),
        "position": [float(args["position"][0]), float(args["position"][1])],
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    if "sheet" in args:
        payload["sheet"] = int(args["sheet"])
    for key in ("primary_datum", "secondary_datum", "tertiary_datum", "prefix", "suffix"):
        if key in args and args[key]:
            payload[key] = str(args[key])
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=30)


def add_bom_and_balloons(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    payload: dict = {
        "op": "drawing_add_bom_table",
        "position": [float(args["position"][0]), float(args["position"][1])],
        "create_balloons": bool(args.get("create_balloons", False)),
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    if "sheet" in args:
        payload["sheet"] = int(args["sheet"])
    if "table_template" in args:
        payload["table_template"] = str(Path(args["table_template"]).resolve())
    if "balloon_view" in args:
        payload["balloon_view"] = args["balloon_view"]
    if "rows" in args:
        payload["rows"] = [[str(cell) for cell in row] for row in args["rows"]]
    if "column_widths" in args:
        payload["column_widths"] = [float(w) for w in args["column_widths"]]
    if "row_height" in args:
        payload["row_height"] = float(args["row_height"])
    return request_json(client, _ensure_v5(runner), payload, writes=True, timeout=45)


def export_native(client, args: dict, *, runner: Path) -> dict:
    dest = Path(args["destination"]).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    fmt = args["format"].upper()
    payload: dict = {
        "op": "drawing_export_2d",
        "format": fmt,
        "destination": str(dest),
    }
    if "drawing" in args:
        payload["drawing"] = args["drawing"]
    if "dpi" in args:
        payload["dpi"] = int(args["dpi"])
    if "searchable_text" in args:
        payload["searchable_text"] = bool(args["searchable_text"])
    reply = request_json(client, _ensure_v5(runner), payload, writes=True, timeout=90)
    if not dest.is_file() or dest.stat().st_size == 0:
        raise CreosonError(f"Creo reported {fmt} export success, but output file was not found: {dest}")
    return {**reply, "destination": str(dest), "size_bytes": dest.stat().st_size, "verified": True}


def tools(runner: Path | None) -> dict:
    if runner is None or helper_protocol(runner) < 5:
        return {}
    entries = (
        binding(
            "drawing_inspect_native",
            "Read complete native Creo drawing data (sheets, .dtl options, views with bounding boxes, displayed dimensions & tolerances, detail notes, GD&T frames, tables/BOM, and symbols) via Pro/TOOLKIT v5.",
            partial(inspect_native, runner=runner),
            {**DRAWING, "max_dimensions": {"type": "integer", "minimum": 1, "maximum": 5000}},
        ),
        binding(
            "drawing_set_options",
            "Update Creo drawing setup (.dtl) options such as projection_type (first_angle/third_angle), text_height, or tol_display via Pro/TOOLKIT v5.",
            partial(set_options, runner=runner),
            {**DRAWING, "options": {"type": "object", "minProperties": 1, "additionalProperties": STRING}},
            required=("options",),
            writes=True,
        ),
        binding(
            "drawing_add_general_view",
            "Create a native Creo general drawing view (FRONT/TOP/LEFT/RIGHT/BACK/BOTTOM/ISOMETRIC, optional exploded assembly) by exact orientation matrix without requiring pre-saved named model views.",
            partial(add_general_view, runner=runner),
            {
                **DRAWING,
                "model": STRING,
                "view_name": STRING,
                "orientation": choices("FRONT", "BACK", "TOP", "BOTTOM", "LEFT", "RIGHT", "ISOMETRIC"),
                "position": POINT2,
                "sheet": INDEX,
                "scale": POSITIVE,
                "exploded": BOOLEAN,
            },
            required=("view_name", "position"),
            writes=True,
        ),
        binding(
            "drawing_add_section_view",
            "Create a native Creo planar cross-section view (full or half section) projected from a parent view with section arrows via Pro/TOOLKIT v5.",
            partial(add_section_view, runner=runner),
            {
                **DRAWING,
                "parent_view": STRING,
                "view_name": STRING,
                "section_name": STRING,
                "datum_plane": STRING,
                "position": POINT2,
                "section_area": choices("full", "half"),
                "show_arrows": BOOLEAN,
                "scale": POSITIVE,
            },
            required=("parent_view", "view_name", "section_name", "position"),
            writes=True,
        ),
        binding(
            "drawing_add_detail_view",
            "Create a native Creo circular detail (magnified) view from a parent view at the requested sheet position and scale via Pro/TOOLKIT v5.",
            partial(add_detail_view, runner=runner),
            {
                **DRAWING,
                "parent_view": STRING,
                "view_name": STRING,
                "center": POINT2,
                "radius": POSITIVE,
                "position": POINT2,
                "scale": POSITIVE,
            },
            required=("parent_view", "view_name", "center", "radius", "position"),
            writes=True,
        ),
        binding(
            "drawing_show_annotations",
            "Show native 3D model dimensions, centerlines (axes), datum tags, GD&T, and surface finish on drawing views and run ProDrawingDimensionsCleanup to resolve overlaps.",
            partial(show_annotations, runner=runner),
            {
                **DRAWING,
                "view": STRING,
                "show_dimensions": BOOLEAN,
                "show_axes": BOOLEAN,
                "show_notes": BOOLEAN,
                "show_gtols": BOOLEAN,
                "show_surface_finish": BOOLEAN,
                "show_datum_tags": BOOLEAN,
                "cleanup_dimensions": BOOLEAN,
            },
            writes=True,
        ),
        binding(
            "drawing_add_note",
            "Place a multi-line native Creo drawing note (e.g. GB/T technical requirements or view title) at exact sheet coordinates.",
            partial(add_note, runner=runner),
            {
                **DRAWING,
                "sheet": INDEX,
                "lines": {"type": "array", "items": STRING, "minItems": 1, "maxItems": 64},
                "position": POINT2,
            },
            required=("lines", "position"),
            writes=True,
        ),
        binding(
            "drawing_add_gdt",
            "Create a native Creo GD&T feature control frame (flatness, perpendicularity, concentricity, position, runout, etc.) with optional datum references A/B/C.",
            partial(add_gdt, runner=runner),
            {
                **DRAWING,
                "sheet": INDEX,
                "gtol_type": choices(*GTOL_TYPES),
                "tolerance_value": STRING,
                "position": POINT2,
                "primary_datum": STRING,
                "secondary_datum": STRING,
                "tertiary_datum": STRING,
                "prefix": STRING,
                "suffix": STRING,
            },
            required=("gtol_type", "tolerance_value", "position"),
            writes=True,
        ),
        binding(
            "drawing_add_bom_and_balloons",
            "Insert a native Creo BOM table (from a repeat-region .tbl template with optional auto-balloons + cleanup, or from explicit rows/columns) at the requested sheet position.",
            partial(add_bom_and_balloons, runner=runner),
            {
                **DRAWING,
                "sheet": INDEX,
                "position": POINT2,
                "table_template": STRING,
                "balloon_view": STRING,
                "create_balloons": BOOLEAN,
                "rows": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 200,
                    "items": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 50},
                },
                "column_widths": {"type": "array", "items": POSITIVE, "minItems": 1, "maxItems": 50},
                "row_height": POSITIVE,
            },
            required=("position",),
            writes=True,
        ),
        binding(
            "drawing_export_native",
            "Export a Creo drawing to searchable TrueType PDF, DXF, or DWG via Pro/TOOLKIT v5 without popping up external viewers.",
            partial(export_native, runner=runner),
            {
                **DRAWING,
                "format": choices("PDF", "DXF", "DWG"),
                "destination": STRING,
                "dpi": {"type": "integer", "minimum": 100, "maximum": 600},
                "searchable_text": BOOLEAN,
            },
            required=("format", "destination"),
            writes=True,
        ),
    )
    return {entry.tool.name: entry for entry in entries}
