"""Native Creo Package A extended 2D sketcher, 3D core features & datum helpers (protocol >= 5)."""

from __future__ import annotations

from functools import partial
from math import hypot, isfinite
from pathlib import Path
import re

from jsonschema import ValidationError, validate as _js_validate

from .catalog import BOOLEAN, NUMBER, POSITIVE, STRING, binding, choices, schema
from .creoson import CreosonError
from .native_schema import ENTITY_ID
from .skeleton_tools import NAME, TEMPLATE, helper_protocol, request_json

POINT2 = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
POINT3 = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
_P2 = {"type": "array", "items": {"type": "number"}}
_P3 = {"type": "array", "items": {"type": "number"}}
POINTS2_OPEN = {"type": "array", "items": POINT2}
POINTS2 = {"type": "array", "items": POINT2}
POINTS3 = {"type": "array", "items": _P3}
POINTS3_ONE = {"type": "array", "items": _P3}
NON_NEGATIVE = {"type": "number", "minimum": 0}
ID_LIST = {"type": "array", "items": ENTITY_ID}
DATUM_NAME = {"type": "string"}
MODEL_PART = TEMPLATE


def _one_key_ref(fields: dict) -> dict:
    return {"type": "object", "properties": fields, "additionalProperties": False}


PLANAR_REF = _one_key_ref({"datum_name": DATUM_NAME, "surface_id": ENTITY_ID, "feature_id": ENTITY_ID})
ORIENT_REF = _one_key_ref({
    "datum_name": DATUM_NAME,
    "surface_id": ENTITY_ID,
    "feature_id": ENTITY_ID,
    "edge_id": ENTITY_ID,
})
DIRECTION_REF = _one_key_ref({
    "datum_name": DATUM_NAME,
    "surface_id": ENTITY_ID,
    "axis_id": ENTITY_ID,
    "axis_name": DATUM_NAME,
    "edge_id": ENTITY_ID,
    "feature_id": ENTITY_ID,
})
AXIS_REF = _one_key_ref({"axis_id": ENTITY_ID, "axis_name": DATUM_NAME, "feature_id": ENTITY_ID})
CURVE_CHAIN_REF = _one_key_ref({
    "curve_id": ENTITY_ID,
    "edge_id": ENTITY_ID,
    "edge_ids": ID_LIST,
    "feature_id": ENTITY_ID,
})
BBL_BOUNDARY_COND = schema({
    "boundary": choices("dir1_start", "dir1_end", "dir2_start", "dir2_end"),
    "condition": choices("free", "tangent", "normal", "curvature"),
    "reference_surface_id": ENTITY_ID,
    "reference_plane": PLANAR_REF,
    "stretch": NUMBER,
}, ("boundary", "condition"))
COUNTERBORE = schema({"diameter_mm": NUMBER, "depth_mm": NUMBER}, ("diameter_mm", "depth_mm"))
COUNTERSINK = schema({"diameter_mm": NUMBER, "angle_deg": NUMBER}, ("diameter_mm",))

ARC_SEGMENT = schema({
    "type": choices("line", "arc_3pt", "arc_center", "arc_tangent"),
    "end_mm": _P2,
    "mid_mm": _P2,
    "center_mm": _P2,
    "clockwise": BOOLEAN,
    "tangent_deg": NUMBER,
    "fillet_radius_mm": NUMBER,
}, ("type", "end_mm"))

_SINGLE_LOOP_KIND = choices("rectangle", "circle", "polygon", "polyline", "slot", "ellipse", "spline", "arc_polyline")

SINGLE_LOOP_FIELDS = {
    "kind": _SINGLE_LOOP_KIND,
    "corner_a_mm": _P2,
    "corner_b_mm": _P2,
    "width_mm": NUMBER,
    "height_mm": NUMBER,
    "center_mm": _P2,
    "radius_mm": NUMBER,
    "diameter_mm": NUMBER,
    "points_mm": POINTS2_OPEN,
    "closed": BOOLEAN,
    "center_a_mm": _P2,
    "center_b_mm": _P2,
    "length_mm": NUMBER,
    "length_mode": choices("overall", "center_to_center"),
    "angle_deg": NUMBER,
    "x_radius_mm": NUMBER,
    "y_radius_mm": NUMBER,
    "major_radius_mm": NUMBER,
    "minor_radius_mm": NUMBER,
    "start_tangent_deg": NUMBER,
    "end_tangent_deg": NUMBER,
    "start_mm": _P2,
    "segments": {"type": "array", "items": ARC_SEGMENT},
    "default_fillet_radius_mm": NUMBER,
    "default_fillet_mm": NUMBER,
}

# Strict runtime validator schema (enforces exact 2D lengths & positivity inside Python before C IPC).
_STRICT_ARC_SEGMENT = {
    "type": "object",
    "properties": {
        "type": choices("line", "arc_3pt", "arc_center", "arc_tangent"),
        "end_mm": POINT2,
        "mid_mm": POINT2,
        "center_mm": POINT2,
        "clockwise": BOOLEAN,
        "tangent_deg": NUMBER,
        "fillet_radius_mm": NON_NEGATIVE,
    },
    "required": ["type", "end_mm"],
    "additionalProperties": False,
}
_STRICT_SINGLE_LOOP_SECTION = {
    "type": "object",
    "properties": {
        "kind": _SINGLE_LOOP_KIND,
        "corner_a_mm": POINT2,
        "corner_b_mm": POINT2,
        "width_mm": POSITIVE,
        "height_mm": POSITIVE,
        "center_mm": POINT2,
        "radius_mm": POSITIVE,
        "diameter_mm": POSITIVE,
        "points_mm": {"type": "array", "items": POINT2, "minItems": 2, "maxItems": 1024},
        "closed": BOOLEAN,
        "center_a_mm": POINT2,
        "center_b_mm": POINT2,
        "length_mm": POSITIVE,
        "length_mode": choices("overall", "center_to_center"),
        "angle_deg": NUMBER,
        "x_radius_mm": POSITIVE,
        "y_radius_mm": POSITIVE,
        "major_radius_mm": POSITIVE,
        "minor_radius_mm": POSITIVE,
        "start_tangent_deg": NUMBER,
        "end_tangent_deg": NUMBER,
        "start_mm": POINT2,
        "segments": {"type": "array", "items": _STRICT_ARC_SEGMENT, "minItems": 1, "maxItems": 256},
        "default_fillet_radius_mm": NON_NEGATIVE,
        "default_fillet_mm": NON_NEGATIVE,
    },
    "required": ["kind"],
    "additionalProperties": False,
}

_LOOP_REF_SCHEMA = {"type": "object", "required": ["kind"]}

_MULTI_LOOP_KIND = choices("rectangle", "circle", "polygon", "polyline", "slot", "ellipse", "spline", "arc_polyline", "multi_loop")

SINGLE_LOOP_SECTION = schema(SINGLE_LOOP_FIELDS, ("kind",))
_SINGLE_LOOP_INNER = schema(
    {**SINGLE_LOOP_FIELDS, "segments": {"type": "array", "items": {"type": "object"}}},
    ("kind",),
)
SECTION = schema({
    **SINGLE_LOOP_FIELDS,
    "kind": _MULTI_LOOP_KIND,
    "outer_loop": {"type": "object"},
    "inner_loops": {"type": "array", "items": _SINGLE_LOOP_INNER},
}, ("kind",))
SECTION_REF = {"type": "object", "required": ["kind"]}

SHELL_OVERRIDE = schema({"surface_id": ENTITY_ID, "thickness_mm": NUMBER}, ("surface_id", "thickness_mm"))
BLEND_SECTION_ENTRY = schema({"offset_mm": NUMBER, "section": _SINGLE_LOOP_INNER}, ("section",))

# Canonical ISO/GB metric thread table (M2 - M30) matching Creo's ISO.hol FASTENER_IDs
ISO_METRIC_THREADS: dict[str, tuple[str, float, float, float]] = {
    "M2": ("M2x.4", 2.0, 0.4, 1.6),
    "M2.5": ("M2.5x.45", 2.5, 0.45, 2.05),
    "M3": ("M3x.5", 3.0, 0.5, 2.5),
    "M3.5": ("M3.5x.6", 3.5, 0.6, 2.9),
    "M4": ("M4x.7", 4.0, 0.7, 3.3),
    "M5": ("M5x.8", 5.0, 0.8, 4.2),
    "M6": ("M6x1", 6.0, 1.0, 5.0),
    "M7": ("M7x1", 7.0, 1.0, 6.0),
    "M8": ("M8x1.25", 8.0, 1.25, 6.8),
    "M10": ("M10x1.5", 10.0, 1.5, 8.5),
    "M12": ("M12x1.75", 12.0, 1.75, 10.2),
    "M14": ("M14x2", 14.0, 2.0, 12.0),
    "M16": ("M16x2", 16.0, 2.0, 14.0),
    "M18": ("M18x2.5", 18.0, 2.5, 15.5),
    "M20": ("M20x2.5", 20.0, 2.5, 17.5),
    "M22": ("M22x2.5", 22.0, 2.5, 19.5),
    "M24": ("M24x3", 24.0, 3.0, 21.0),
    "M27": ("M27x3", 27.0, 3.0, 24.0),
    "M30": ("M30x3.5", 30.0, 3.5, 26.5),
}

_ISO_ALL_PITCHES: tuple[tuple[str, float, float, float], ...] = (
    ("M2x.4", 2.0, 0.4, 1.6),
    ("M2.5x.45", 2.5, 0.45, 2.05),
    ("M3x.5", 3.0, 0.5, 2.5),
    ("M3.5x.6", 3.5, 0.6, 2.9),
    ("M4x.7", 4.0, 0.7, 3.3),
    ("M4x.5", 4.0, 0.5, 3.5),
    ("M4x.35", 4.0, 0.35, 3.6),
    ("M5x.8", 5.0, 0.8, 4.2),
    ("M5x.5", 5.0, 0.5, 4.5),
    ("M6x1", 6.0, 1.0, 5.0),
    ("M6x.75", 6.0, 0.75, 5.25),
    ("M6x.5", 6.0, 0.5, 5.5),
    ("M7x1", 7.0, 1.0, 6.0),
    ("M8x1.25", 8.0, 1.25, 6.8),
    ("M8x1", 8.0, 1.0, 7.0),
    ("M8x.75", 8.0, 0.75, 7.25),
    ("M10x1.5", 10.0, 1.5, 8.5),
    ("M10x1.25", 10.0, 1.25, 8.8),
    ("M10x1", 10.0, 1.0, 9.0),
    ("M12x1.75", 12.0, 1.75, 10.2),
    ("M12x1.5", 12.0, 1.5, 10.5),
    ("M12x1", 12.0, 1.0, 11.0),
    ("M14x2", 14.0, 2.0, 12.0),
    ("M14x1.5", 14.0, 1.5, 12.5),
    ("M14x1.25", 14.0, 1.25, 12.8),
    ("M16x2", 16.0, 2.0, 14.0),
    ("M16x1.5", 16.0, 1.5, 14.5),
    ("M16x1", 16.0, 1.0, 15.0),
    ("M18x2.5", 18.0, 2.5, 15.5),
    ("M18x2", 18.0, 2.0, 16.0),
    ("M18x1", 18.0, 1.0, 17.0),
    ("M20x2.5", 20.0, 2.5, 17.5),
    ("M20x2", 20.0, 2.0, 18.0),
    ("M20x1.5", 20.0, 1.5, 18.5),
    ("M22x2.5", 22.0, 2.5, 19.5),
    ("M22x2", 22.0, 2.0, 20.0),
    ("M22x1.5", 22.0, 1.5, 20.5),
    ("M24x3", 24.0, 3.0, 21.0),
    ("M24x2", 24.0, 2.0, 22.0),
    ("M24x1.5", 24.0, 1.5, 22.5),
    ("M27x3", 27.0, 3.0, 24.0),
    ("M27x2", 27.0, 2.0, 25.0),
    ("M27x1.5", 27.0, 1.5, 25.5),
    ("M30x3.5", 30.0, 3.5, 26.5),
    ("M30x2", 30.0, 2.0, 28.0),
    ("M30x1.5", 30.0, 1.5, 28.5),
)

_THREAD_RE = re.compile(r"^[Mm](\d+(?:\.\d+)?)(?:[xX]((?:\d+(?:\.\d+)?)|(?:\.\d+)))?$")


def normalize_metric_thread_size(raw: str) -> tuple[str, float, float, float]:
    """Resolve user thread designation (e.g. 'M6', 'M6x1.0', 'M3x0.5') to (hol_id, nom_d, pitch, tap_d)."""
    m = _THREAD_RE.match(raw.strip())
    if not m:
        raise CreosonError(f"Invalid metric thread_size '{raw}'. Expected format like 'M6', 'M6x1.0', or 'M10x1.5'.")
    nom_d = float(m.group(1))
    pitch_str = m.group(2)
    if pitch_str is None:
        for alias, row in ISO_METRIC_THREADS.items():
            if abs(row[1] - nom_d) < 1e-4:
                return row
        raise CreosonError(f"Unsupported metric coarse thread_size '{raw}'. Supported range is M2 to M30.")
    pitch = float(pitch_str)
    for row in _ISO_ALL_PITCHES:
        if abs(row[1] - nom_d) < 1e-4 and abs(row[2] - pitch) < 1e-4:
            return row
    raise CreosonError(f"Unsupported metric thread_size '{raw}'. Supported ISO/GB threads are M2 to M30.")


def _check_finite(value) -> None:
    if type(value) in (int, float):
        if not isfinite(value):
            raise CreosonError("All numeric modeling inputs must be finite.")
    elif isinstance(value, dict):
        for item in value.values():
            _check_finite(item)
    elif isinstance(value, list):
        for item in value:
            _check_finite(item)


def _validate_single_loop(section: dict, *, allow_open: bool = False) -> None:
    if not isinstance(section, dict) or "kind" not in section:
        raise CreosonError("Section must be an object with a valid 'kind'.")
    try:
        _js_validate(section, _STRICT_SINGLE_LOOP_SECTION)
    except ValidationError as error:
        raise CreosonError(f"Invalid section: {error.message}") from error
    kind = section["kind"]
    if kind == "rectangle":
        has_corners = "corner_a_mm" in section or "corner_b_mm" in section
        has_size = "width_mm" in section or "height_mm" in section
        if has_corners and has_size:
            raise CreosonError("Specify either corner_a_mm/corner_b_mm or width_mm/height_mm for a rectangle, not both.")
        if has_corners:
            if "corner_a_mm" not in section or "corner_b_mm" not in section:
                raise CreosonError("Rectangle corner mode requires both corner_a_mm and corner_b_mm.")
            a, b = section["corner_a_mm"], section["corner_b_mm"]
            if abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6:
                raise CreosonError("Rectangle must have nonzero width and height.")
        elif has_size:
            if "width_mm" not in section or "height_mm" not in section:
                raise CreosonError("Rectangle size mode requires both width_mm and height_mm.")
        else:
            raise CreosonError("Rectangle requires corner_a_mm/corner_b_mm or width_mm/height_mm.")
    elif kind == "circle":
        if ("radius_mm" in section) == ("diameter_mm" in section):
            raise CreosonError("Circle requires exactly one of radius_mm or diameter_mm.")
    elif kind in ("polygon", "polyline"):
        if "points_mm" not in section:
            raise CreosonError(f"{kind} requires points_mm.")
        points = section["points_mm"]
        closed = True if kind == "polygon" else section.get("closed", True)
        if not closed and not allow_open:
            raise CreosonError("Solid extrude requires a closed polyline loop.")
        pts = list(points)
        if closed:
            if hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) < 1e-6:
                pts = pts[:-1]
            if len(pts) < 3:
                raise CreosonError("A closed polygon or polyline needs at least 3 distinct vertices.")
            for i in range(len(pts)):
                j = (i + 1) % len(pts)
                if hypot(pts[j][0] - pts[i][0], pts[j][1] - pts[i][1]) < 1e-6:
                    raise CreosonError("Consecutive vertices in a polygon or polyline must be distinct.")
        else:
            if len(pts) < 2:
                raise CreosonError("An open polyline needs at least 2 points.")
            for i in range(len(pts) - 1):
                if hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) < 1e-6:
                    raise CreosonError("Consecutive vertices in an open polyline must be distinct.")
    elif kind == "slot":
        if ("width_mm" in section) == ("radius_mm" in section):
            raise CreosonError("Slot requires exactly one of width_mm or radius_mm.")
        width = float(section["width_mm"]) if "width_mm" in section else 2.0 * float(section["radius_mm"])
        has_ab = "center_a_mm" in section or "center_b_mm" in section
        has_len = "length_mm" in section or "center_mm" in section or "angle_deg" in section
        if has_ab and has_len:
            raise CreosonError("Specify either center_a_mm/center_b_mm or center_mm/length_mm/angle_deg for a slot, not both.")
        if has_ab:
            if "center_a_mm" not in section or "center_b_mm" not in section:
                raise CreosonError("Slot endpoint mode requires both center_a_mm and center_b_mm.")
            a, b = section["center_a_mm"], section["center_b_mm"]
            if hypot(b[0] - a[0], b[1] - a[1]) < 1e-6:
                raise CreosonError("Slot center_a_mm and center_b_mm must be distinct.")
        else:
            if "length_mm" not in section:
                raise CreosonError("Slot requires either center_a_mm/center_b_mm or length_mm.")
            length_mode = section.get("length_mode", "overall")
            if length_mode == "overall" and float(section["length_mm"]) <= width + 1e-6:
                raise CreosonError("Slot overall length_mm must be strictly greater than width_mm.")
            if length_mode == "center_to_center" and float(section["length_mm"]) <= 1e-6:
                raise CreosonError("Slot center_to_center length_mm must be positive.")
    elif kind == "ellipse":
        has_xy = "x_radius_mm" in section or "y_radius_mm" in section
        has_mm = "major_radius_mm" in section or "minor_radius_mm" in section
        if has_xy and has_mm:
            raise CreosonError("Specify either x_radius_mm/y_radius_mm or major_radius_mm/minor_radius_mm, not both.")
        if has_xy:
            if "x_radius_mm" not in section or "y_radius_mm" not in section:
                raise CreosonError("Ellipse requires both x_radius_mm and y_radius_mm.")
        elif has_mm:
            if "major_radius_mm" not in section or "minor_radius_mm" not in section:
                raise CreosonError("Ellipse requires both major_radius_mm and minor_radius_mm.")
        else:
            raise CreosonError("Ellipse requires x_radius_mm/y_radius_mm or major_radius_mm/minor_radius_mm.")
    elif kind == "spline":
        if "points_mm" not in section:
            raise CreosonError("Spline requires points_mm.")
        closed = section.get("closed", True)
        if not closed and not allow_open:
            raise CreosonError("Solid feature requires a closed spline (closed=true).")
        pts = list(section["points_mm"])
        if closed and hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) < 1e-6:
            pts = pts[:-1]
        min_pts = 3 if closed else 2
        if len(pts) < min_pts:
            raise CreosonError(f"Spline requires at least {min_pts} distinct points.")
        for i in range(len(pts) - 1):
            if hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) < 1e-6:
                raise CreosonError("Consecutive spline points must be distinct.")
    elif kind == "arc_polyline":
        if "start_mm" not in section or "segments" not in section:
            raise CreosonError("arc_polyline requires start_mm and segments.")
        closed = section.get("closed", True)
        if not closed and not allow_open:
            raise CreosonError("Solid feature requires a closed arc_polyline (closed=true).")
        cur = section["start_mm"]
        segs = section["segments"]
        if not segs:
            raise CreosonError("arc_polyline requires at least one segment.")
        for idx, seg in enumerate(segs):
            end = seg["end_mm"]
            if hypot(end[0] - cur[0], end[1] - cur[1]) < 1e-6:
                raise CreosonError(f"arc_polyline segment {idx} has zero length.")
            stype = seg["type"]
            if stype == "arc_tangent" and idx == 0 and "tangent_deg" not in seg:
                raise CreosonError("arc_tangent as first segment requires tangent_deg.")
            elif stype == "arc_3pt":
                if "mid_mm" not in seg:
                    raise CreosonError(f"arc_3pt segment {idx} requires mid_mm.")
                mid = seg["mid_mm"]
                area2 = abs(
                    (mid[0] - cur[0]) * (end[1] - cur[1]) - (mid[1] - cur[1]) * (end[0] - cur[0])
                )
                if area2 < 1e-6:
                    raise CreosonError(f"arc_3pt segment {idx} points are collinear.")
            elif stype == "arc_center":
                if "center_mm" not in seg:
                    raise CreosonError(f"arc_center segment {idx} requires center_mm.")
                c = seg["center_mm"]
                r0 = hypot(cur[0] - c[0], cur[1] - c[1])
                r1 = hypot(end[0] - c[0], end[1] - c[1])
                if r0 < 1e-6 or abs(r0 - r1) > 1e-3 * (1.0 + r0):
                    raise CreosonError(f"arc_center segment {idx} start and end are not equidistant from center_mm.")
            cur = end
    else:
        raise CreosonError(f"Unsupported section kind: {kind}")


def validate_section(section: dict, *, allow_open: bool = False) -> None:
    """Pre-validate upgraded 2D section (including slot, ellipse, spline, arc_polyline, multi_loop)."""
    kind = section["kind"]
    if kind == "multi_loop":
        if "outer_loop" not in section or "inner_loops" not in section:
            raise CreosonError("multi_loop requires outer_loop and inner_loops.")
        _validate_single_loop(section["outer_loop"], allow_open=False)
        inners = section["inner_loops"]
        if not isinstance(inners, list) or not inners:
            raise CreosonError("multi_loop requires at least one inner loop.")
        for loop in inners:
            _validate_single_loop(loop, allow_open=False)
        return
    if "outer_loop" in section or "inner_loops" in section:
        raise CreosonError("outer_loop and inner_loops are only valid when kind='multi_loop'.")
    _validate_single_loop(section, allow_open=allow_open)


def _verify_write_receipt(data: dict) -> dict:
    feature_id = data.get("feature_id")
    feature_status = data.get("feature_status")
    vol_before = data.get("volume_before_mm3")
    vol_after = data.get("volume_after_mm3")
    delta_vol = data.get("delta_volume_mm3")
    if (
        type(feature_id) is not int or feature_id < 0
        or not isinstance(feature_status, str) or feature_status != "ACTIVE"
        or type(vol_before) not in (int, float) or not isfinite(vol_before)
        or type(vol_after) not in (int, float) or not isfinite(vol_after)
        or type(delta_vol) not in (int, float) or not isfinite(delta_vol)
    ):
        raise CreosonError(
            "Creo Toolkit helper returned incomplete or non-ACTIVE feature readback evidence.",
            write_accepted=True,
            feature_id=feature_id,
            feature_status=feature_status,
        )
    receipt = {
        "model": data.get("model"),
        "feature_id": feature_id,
        "feature_status": feature_status,
        "volume_before_mm3": float(vol_before),
        "volume_after_mm3": float(vol_after),
        "delta_volume_mm3": float(delta_vol),
        "verified": True,
    }
    if isinstance(data.get("feature_name"), str) and data["feature_name"]:
        receipt["feature_name"] = data["feature_name"]
    return receipt


def shell_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    removed = set(args.get("remove_surface_ids", []))
    excluded = set(args.get("exclude_surface_ids", []))
    if removed & excluded:
        raise CreosonError("exclude_surface_ids cannot overlap remove_surface_ids.")
    seen_ovr: set[int] = set()
    for ovr in args.get("thickness_overrides", []):
        sid = ovr["surface_id"]
        if sid in removed:
            raise CreosonError("thickness_overrides cannot reference a surface listed in remove_surface_ids.")
        if sid in excluded:
            raise CreosonError("thickness_overrides cannot reference a surface listed in exclude_surface_ids.")
        if sid in seen_ovr:
            raise CreosonError("Duplicate surface_id in thickness_overrides.")
        seen_ovr.add(sid)

    data = request_json(client, runner, {"op": "shell_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "thickness_mm": float(args["thickness_mm"]),
        "direction": data.get("direction", args.get("direction", "outside" if args.get("flip") else "inside")),
        "removed_surface_count": data.get("removed_surface_count", len(removed)),
        "override_count": data.get("override_count", len(seen_ovr)),
    }


def draft_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    angle = float(args["angle_deg"])
    if abs(angle) < 1e-4 or angle < -30.0 or angle > 30.0:
        raise CreosonError("draft_feature angle_deg must be nonzero and within [-30, 30].")
    split = bool(args.get("split_at_neutral", False))
    if "angle_side2_deg" in args:
        if not split:
            raise CreosonError("angle_side2_deg requires split_at_neutral=true.")
        a2 = float(args["angle_side2_deg"])
        if abs(a2) < 1e-4 or a2 < -30.0 or a2 > 30.0:
            raise CreosonError("draft_feature angle_side2_deg must be nonzero and within [-30, 30].")

    data = request_json(client, runner, {"op": "draft_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "angle_deg": angle,
        "surface_count": data.get("surface_count", len(args["surface_ids"])),
        "split_at_neutral": bool(data.get("split_at_neutral", split)),
        "include_tangent": bool(data.get("include_tangent", args.get("include_tangent", True))),
    }


def rib_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    validate_section(args["section"], allow_open=True)
    rib_type = args.get("rib_type", "profile")
    if rib_type == "profile" and ("draft_angle_deg" in args or "depth_mm" in args):
        raise CreosonError("depth_mm and draft_angle_deg are only supported when rib_type='trajectory'.")
    if "draft_angle_deg" in args:
        da = float(args["draft_angle_deg"])
        if abs(da) > 30.0:
            raise CreosonError("rib draft_angle_deg must be within [-30, 30].")

    data = request_json(client, runner, {"op": "rib_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "rib_type": rib_type,
        "thickness_mm": float(args["thickness_mm"]),
        "side": data.get("side_option", data.get("side", args.get("side", "symmetric"))),
    }


def mirror_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    if "keep_original" in args and "hide_original" in args:
        if bool(args["keep_original"]) == bool(args["hide_original"]):
            raise CreosonError("keep_original and hide_original conflict; specify only one.")
    mtype = args.get("mirror_type", "part")
    if mtype == "features":
        if not args.get("feature_ids"):
            raise CreosonError("mirror_type='features' requires non-empty feature_ids.")
        if any(k in args for k in ("surface_ids", "curve_ids", "quilt_ids")):
            raise CreosonError("Do not mix geometry IDs with mirror_type='features'.")
    elif mtype == "geometry":
        if not any(args.get(k) for k in ("surface_ids", "curve_ids", "quilt_ids")):
            raise CreosonError("mirror_type='geometry' requires surface_ids, curve_ids, or quilt_ids.")
        if "feature_ids" in args:
            raise CreosonError("Do not supply feature_ids with mirror_type='geometry'.")
    else:
        if any(k in args for k in ("feature_ids", "surface_ids", "curve_ids", "quilt_ids")):
            raise CreosonError("Do not supply feature_ids or geometry IDs with mirror_type='part'.")

    payload = {"op": "mirror_feature", "mirror_type": mtype, **args}
    data = request_json(client, runner, payload, writes=True)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "mirror_type": data.get("mirror_mode", mtype),
        "mirrored_item_count": data.get("mirrored_item_count", 1),
    }


def sweep_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    geom_type = args.get("geometry_type", "solid")
    cap_ends = bool(args.get("cap_ends", False))
    is_surface = geom_type == "surface"
    if is_surface:
        if args["mode"] != "protrusion":
            raise CreosonError("sweep_feature with geometry_type='surface' requires mode='protrusion'.")
        if args.get("new_body") or "body_id" in args:
            raise CreosonError("body_id and new_body are only valid when geometry_type='solid'.")
        validate_section(args["section"], allow_open=not cap_ends)
    else:
        if "cap_ends" in args:
            raise CreosonError("cap_ends is only supported when geometry_type='surface'.")
        validate_section(args["section"], allow_open=False)
    traj_sources = [
        key for key in (
            "trajectory_curve_id", "trajectory_feature_id", "trajectory_edge_ids",
            "trajectory_2d", "trajectory_3d_points_mm",
        )
        if key in args
    ]
    if len(traj_sources) != 1:
        raise CreosonError(
            "sweep_feature requires exactly one trajectory source: trajectory_curve_id, "
            "trajectory_feature_id, trajectory_edge_ids, trajectory_2d, or trajectory_3d_points_mm."
        )
    if "trajectory_2d" in args:
        if "trajectory_plane" not in args:
            raise CreosonError("trajectory_2d requires trajectory_plane.")
        validate_section(args["trajectory_2d"], allow_open=True)
    if "trajectory_3d_points_mm" in args:
        pts3 = args["trajectory_3d_points_mm"]
        if len(pts3) > 64:
            raise CreosonError("sweep_feature trajectory_3d_points_mm supports at most 64 points; use creo_datum_curve_3d_points for denser splines.")
        if args.get("trajectory_closed") and len(pts3) < 3:
            raise CreosonError("Closed 3D trajectory requires at least 3 points.")
        for i in range(len(pts3) - 1):
            dx = pts3[i + 1][0] - pts3[i][0]
            dy = pts3[i + 1][1] - pts3[i][1]
            dz = pts3[i + 1][2] - pts3[i][2]
            if hypot(hypot(dx, dy), dz) < 1e-6:
                raise CreosonError("Consecutive points in trajectory_3d_points_mm must be distinct.")
    orient = args.get("section_orientation", "normal_to_trajectory")
    if orient in ("pivot_direction", "constant_normal") and "direction_ref" not in args and "pivot_ref" not in args:
        raise CreosonError(f"section_orientation='{orient}' requires direction_ref (or pivot_ref).")
    if args["mode"] == "cut" and args.get("new_body"):
        raise CreosonError("new_body is only valid for protrusion sweeps, not cuts.")

    data = request_json(client, runner, {"op": "sweep_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    result = {
        **receipt,
        "mode": args["mode"],
        "section_orientation": data.get("section_orientation", orient),
    }
    if "geometry_type" in args or "geometry_type" in data:
        result["geometry_type"] = data.get("geometry_type", geom_type)
    if is_surface:
        quilt_id = data.get("quilt_id")
        if type(quilt_id) is not int or quilt_id < 0:
            raise CreosonError(
                "Creo Toolkit did not return a valid quilt_id for surface sweep.",
                write_accepted=True,
                feature_id=receipt["feature_id"],
            )
        result["quilt_id"] = quilt_id
        result["cap_ends"] = bool(data.get("cap_ends", cap_ends))
        if isinstance(data.get("surface_ids"), list):
            result["surface_ids"] = data["surface_ids"]
    for key in ("trajectory_feature_id", "trajectory_curve_id"):
        if key in data:
            result[key] = data[key]
    return result


def blend_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    geom_type = args.get("geometry_type", "solid")
    cap_ends = bool(args.get("cap_ends", False))
    is_surface = geom_type == "surface"
    if is_surface:
        if args["mode"] != "protrusion":
            raise CreosonError("blend_feature with geometry_type='surface' requires mode='protrusion'.")
    elif "cap_ends" in args:
        raise CreosonError("cap_ends is only supported when geometry_type='surface'.")
    sections = args["sections"]
    if len(sections) < 2:
        raise CreosonError("blend_feature requires at least 2 parallel sections.")
    if args["mode"] == "cut" and args.get("new_body"):
        raise CreosonError("new_body is only valid for protrusion blends, not cuts.")

    allow_open = is_surface and not cap_ends
    prev_offset = None
    for idx, entry in enumerate(sections):
        validate_section(entry["section"], allow_open=allow_open)
        if idx == 0:
            off = float(entry.get("offset_mm", 0.0))
        else:
            if "offset_mm" not in entry:
                raise CreosonError(f"blend sections[{idx}] requires offset_mm.")
            off = float(entry["offset_mm"])
            if off <= prev_offset + 1e-6:
                raise CreosonError("blend section offset_mm values must be strictly increasing.")
        prev_offset = off

    data = request_json(client, runner, {"op": "blend_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    result = {
        **receipt,
        "mode": args["mode"],
        "section_count": data.get("section_count", len(sections)),
        "total_height_mm": data.get("total_height_mm", prev_offset - float(sections[0].get("offset_mm", 0.0))),
    }
    if "geometry_type" in args or "geometry_type" in data:
        result["geometry_type"] = data.get("geometry_type", geom_type)
    if is_surface:
        quilt_id = data.get("quilt_id")
        if type(quilt_id) is not int or quilt_id < 0:
            raise CreosonError(
                "Creo Toolkit did not return a valid quilt_id for surface blend.",
                write_accepted=True,
                feature_id=receipt["feature_id"],
            )
        result["quilt_id"] = quilt_id
        result["cap_ends"] = bool(data.get("cap_ends", cap_ends))
        if isinstance(data.get("surface_ids"), list):
            result["surface_ids"] = data["surface_ids"]
    if "blend_surface_feature_id" in data:
        result["blend_surface_feature_id"] = data["blend_surface_feature_id"]
    if isinstance(data.get("section_curve_feature_ids"), list):
        result["section_curve_feature_ids"] = data["section_curve_feature_ids"]
    return result


def tapped_hole_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    hol_id, nom_d, pitch, default_tap_d = normalize_metric_thread_size(args["thread_size"])
    placement = args["placement_type"]
    if placement == "linear":
        if not all(k in args for k in ("dim_ref1", "dist1_mm", "dim_ref2", "dist2_mm")):
            raise CreosonError("Linear tapped hole placement requires dim_ref1, dist1_mm, dim_ref2, and dist2_mm.")
        if "axis" in args or "point_id" in args:
            raise CreosonError("Do not mix axis or point_id with placement_type='linear'.")
    elif placement == "coaxial":
        if "axis" not in args:
            raise CreosonError("Coaxial tapped hole placement requires axis.")
        if any(k in args for k in ("dim_ref1", "dist1_mm", "dim_ref2", "dist2_mm", "point_id")):
            raise CreosonError("Do not mix linear or on_point fields with placement_type='coaxial'.")
    else:
        if "point_id" not in args:
            raise CreosonError("on_point tapped hole placement requires point_id.")
        if any(k in args for k in ("dim_ref1", "dist1_mm", "dim_ref2", "dist2_mm", "axis")):
            raise CreosonError("Do not mix linear or coaxial fields with placement_type='on_point'.")

    depth_type = args.get("depth_type", "blind")
    if depth_type == "blind":
        if "drill_depth_mm" not in args:
            raise CreosonError("drill_depth_mm is required when depth_type='blind'.")
    elif "drill_depth_mm" in args:
        raise CreosonError("Omit drill_depth_mm when depth_type is through_all or through_next.")

    thread_depth_type = args.get("thread_depth_type", "variable" if depth_type == "blind" else "through")
    if thread_depth_type == "variable":
        if "thread_depth_mm" not in args:
            raise CreosonError("thread_depth_mm is required when thread_depth_type='variable'.")
        if depth_type == "blind" and float(args["thread_depth_mm"]) > float(args["drill_depth_mm"]) + 1e-6:
            raise CreosonError("thread_depth_mm cannot exceed drill_depth_mm.")
    elif "thread_depth_mm" in args:
        raise CreosonError("Omit thread_depth_mm when thread_depth_type='through'.")

    if "tap_drill_diameter_mm" in args and float(args["tap_drill_diameter_mm"]) >= nom_d:
        raise CreosonError("tap_drill_diameter_mm must be strictly less than nominal thread diameter.")
    if "counterbore" in args and float(args["counterbore"]["diameter_mm"]) <= nom_d:
        raise CreosonError("counterbore.diameter_mm must be greater than nominal thread diameter.")
    if "countersink" in args and float(args["countersink"]["diameter_mm"]) <= nom_d:
        raise CreosonError("countersink.diameter_mm must be greater than nominal thread diameter.")

    payload = {"op": "tapped_hole_feature", **args, "thread_size": hol_id}
    data = request_json(client, runner, payload, writes=True)
    receipt = _verify_write_receipt(data)
    result = {
        **receipt,
        "standard": data.get("standard", args.get("standard", "ISO")),
        "thread_size": data.get("thread_size", hol_id),
        "nominal_diameter_mm": data.get("nominal_diameter_mm", nom_d),
        "pitch_mm": data.get("pitch_mm", pitch),
        "tap_drill_diameter_mm": data.get("tap_drill_diameter_mm", args.get("tap_drill_diameter_mm", default_tap_d)),
        "depth_type": depth_type,
        "thread_depth_type": thread_depth_type,
    }
    for key in (
        "drill_depth_mm", "thread_depth_mm", "placement_type",
        "cbore_diameter_mm", "cbore_depth_mm", "csink_diameter_mm", "csink_angle_deg",
    ):
        if key in data:
            result[key] = data[key]
    return result


def datum_axis_create(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    method = args["method"]
    if method == "two_planes":
        if "plane1" not in args or "plane2" not in args:
            raise CreosonError("two_planes datum axis requires plane1 and plane2.")
    elif method == "normal_to_plane":
        if not all(k in args for k in ("plane", "dim_ref1", "dist1_mm", "dim_ref2", "dist2_mm")):
            raise CreosonError("normal_to_plane datum axis requires plane, dim_ref1, dist1_mm, dim_ref2, dist2_mm.")
    elif method == "through_cylinder":
        if "surface_id" not in args:
            raise CreosonError("through_cylinder datum axis requires surface_id.")
    elif method == "through_edge":
        if "edge_id" not in args:
            raise CreosonError("through_edge datum axis requires edge_id.")
    elif method == "two_points":
        if "point1_id" not in args or "point2_id" not in args or args["point1_id"] == args["point2_id"]:
            raise CreosonError("two_points datum axis requires two distinct point1_id and point2_id.")
    elif method == "point_normal_surface":
        if "point_id" not in args or "plane" not in args:
            raise CreosonError("point_normal_surface datum axis requires point_id and plane.")

    data = request_json(client, runner, {"op": "datum_axis_create", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    axis_id = data.get("axis_id")
    if type(axis_id) is not int or axis_id < 0:
        raise CreosonError("Creo Toolkit did not return the created datum axis_id.", write_accepted=True)
    result = {**receipt, "axis_id": axis_id, "method": method}
    for key in ("origin_mm", "direction"):
        if isinstance(data.get(key), list):
            result[key] = data[key]
    return result


def datum_point_create(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    method = args.get("method", "offset_csys")
    if method == "offset_csys":
        if ("point_mm" in args) == ("points_mm" in args):
            raise CreosonError("offset_csys datum_point_create requires exactly one of point_mm or points_mm.")
        if "csys_id" in args and "csys_name" in args:
            raise CreosonError("Specify either csys_id or csys_name, not both.")
    elif method == "three_planes":
        if not all(k in args for k in ("plane1", "plane2", "plane3")):
            raise CreosonError("three_planes datum_point_create requires plane1, plane2, and plane3.")
    elif method == "on_curve":
        if ("curve_id" in args) == ("edge_id" in args):
            raise CreosonError("on_curve datum_point_create requires exactly one of curve_id or edge_id.")
        if "ratio" in args and "length_mm" in args:
            raise CreosonError("Specify either ratio or length_mm for on_curve datum point, not both.")

    data = request_json(client, runner, {"op": "datum_point_create", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    point_ids = data.get("point_ids")
    if not isinstance(point_ids, list) or not point_ids:
        raise CreosonError("Creo Toolkit did not return created datum point_ids.", write_accepted=True)
    result = {
        **receipt,
        "method": method,
        "point_count": len(point_ids),
        "point_ids": point_ids,
    }
    if method == "offset_csys":
        result["coord_type"] = data.get("coord_type", args.get("coord_type", "cartesian"))
    if isinstance(data.get("points_mm"), list):
        result["points_mm"] = data["points_mm"]
    return result


def datum_csys_create(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    method = args.get("method", "offset_csys")
    if method == "three_planes":
        if "planes" not in args or len(args["planes"]) != 3:
            raise CreosonError("three_planes CSYS requires exactly 3 planar references in planes.")
    else:
        if "ref_csys_id" in args and "ref_csys_name" in args:
            raise CreosonError("Specify either ref_csys_id or ref_csys_name, not both.")
        if "planes" in args:
            raise CreosonError("Do not supply planes when method='offset_csys'.")

    data = request_json(client, runner, {"op": "datum_csys_create", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    csys_id = data.get("csys_id")
    if type(csys_id) is not int or csys_id < 0:
        raise CreosonError("Creo Toolkit did not return created datum csys_id.", write_accepted=True)
    result = {**receipt, "csys_id": csys_id, "method": method}
    for key in ("origin_mm", "x_axis", "y_axis", "z_axis"):
        if isinstance(data.get(key), list):
            result[key] = data[key]
    return result


def datum_curve_3d_points(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    pts = args["points_mm"]
    method = args.get("method", "thru_points")
    interp = args.get("interpolation", "spline")
    closed = bool(args.get("closed", False))
    if method == "equation" and len(pts) > 64:
        raise CreosonError("datum_curve_3d_points with method='equation' supports at most 64 points; use method='thru_points'.")
    if closed and len(pts) < 3:
        raise CreosonError("Closed 3D datum curve requires at least 3 points.")
    if "csys_id" in args and "csys_name" in args:
        raise CreosonError("Specify either csys_id or csys_name, not both.")
    for tkey in ("start_tangent", "end_tangent"):
        if tkey in args:
            tv = args[tkey]
            if hypot(hypot(tv[0], tv[1]), tv[2]) < 1e-9:
                raise CreosonError(f"{tkey} must be a nonzero 3D vector.")
            if closed:
                raise CreosonError(f"{tkey} cannot be combined with closed=true.")
            if method != "thru_points" or interp != "spline":
                raise CreosonError(f"{tkey} requires method='thru_points' and interpolation='spline'.")
    for i in range(len(pts) - 1):
        dx = pts[i + 1][0] - pts[i][0]
        dy = pts[i + 1][1] - pts[i][1]
        dz = pts[i + 1][2] - pts[i][2]
        if hypot(hypot(dx, dy), dz) < 1e-6:
            raise CreosonError("Consecutive 3D curve points must be distinct.")

    data = request_json(client, runner, {"op": "datum_curve_3d_points", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    curve_id = data.get("curve_id")
    if type(curve_id) is not int or curve_id < 0:
        raise CreosonError("Creo Toolkit did not return created datum curve_id.", write_accepted=True)
    return {
        **receipt,
        "curve_id": curve_id,
        "method": data.get("method", method),
        "point_count": data.get("point_count", len(pts)),
        "closed": bool(data.get("closed", closed)),
        "interpolation": data.get("interpolation", interp),
    }


def surface_boundary_blend(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    d1 = args["first_direction"]
    d2 = args.get("second_direction")
    if args.get("closed_first") and len(d1) < 3:
        raise CreosonError("closed_first=true requires at least 3 curves in first_direction.")
    if args.get("closed_second"):
        if not d2 or len(d2) < 3:
            raise CreosonError("closed_second=true requires at least 3 curves in second_direction.")
    seen_b: set[str] = set()
    for bc in args.get("boundary_conditions", []):
        b = bc["boundary"]
        if b in seen_b:
            raise CreosonError(f"Duplicate boundary_conditions entry for '{b}'.")
        seen_b.add(b)
        if b in ("dir2_start", "dir2_end") and not d2:
            raise CreosonError(f"Boundary condition '{b}' requires second_direction.")
        if "reference_surface_id" in bc and "reference_plane" in bc:
            raise CreosonError("Specify either reference_surface_id or reference_plane in a boundary condition, not both.")

    data = request_json(client, runner, {"op": "surface_boundary_blend", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    quilt_id = data.get("quilt_id")
    if type(quilt_id) is not int or quilt_id < 0:
        raise CreosonError(
            "Creo Toolkit did not return a valid quilt_id for surface_boundary_blend.",
            write_accepted=True,
            feature_id=receipt["feature_id"],
        )
    result = {
        **receipt,
        "quilt_id": quilt_id,
        "first_direction_count": data.get("first_direction_count", len(d1)),
        "second_direction_count": data.get("second_direction_count", len(d2) if d2 else 0),
    }
    if isinstance(data.get("surface_ids"), list):
        result["surface_ids"] = data["surface_ids"]
    if type(data.get("area_mm2")) in (int, float):
        result["area_mm2"] = float(data["area_mm2"])
    return result


def surface_fill(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    sources = [k for k in ("sketch_feature_id", "curve_id", "section") if k in args]
    if len(sources) != 1:
        raise CreosonError(
            "surface_fill requires exactly one boundary source: sketch_feature_id, curve_id, or section + sketch_plane."
        )
    if "section" in args:
        if "sketch_plane" not in args:
            raise CreosonError("surface_fill with inline section requires sketch_plane.")
        validate_section(args["section"], allow_open=False)
    elif any(k in args for k in ("sketch_plane", "orient_ref", "orient_dir", "view_dir")):
        raise CreosonError("sketch_plane/orient_ref/orient_dir/view_dir are only valid with inline section.")

    data = request_json(client, runner, {"op": "surface_fill", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    quilt_id = data.get("quilt_id")
    if type(quilt_id) is not int or quilt_id < 0:
        raise CreosonError(
            "Creo Toolkit did not return a valid quilt_id for surface_fill.",
            write_accepted=True,
            feature_id=receipt["feature_id"],
        )
    result = {**receipt, "quilt_id": quilt_id}
    if isinstance(data.get("surface_ids"), list):
        result["surface_ids"] = data["surface_ids"]
    if type(data.get("area_mm2")) in (int, float):
        result["area_mm2"] = float(data["area_mm2"])
    return result


def quilt_merge(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    if args["quilt_a_id"] == args["quilt_b_id"]:
        raise CreosonError("quilt_merge requires two distinct quilt_a_id and quilt_b_id.")
    data = request_json(client, runner, {"op": "quilt_merge", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    quilt_id = data.get("quilt_id")
    if type(quilt_id) is not int or quilt_id < 0:
        raise CreosonError(
            "Creo Toolkit did not return a valid merged quilt_id for quilt_merge.",
            write_accepted=True,
            feature_id=receipt["feature_id"],
        )
    result = {
        **receipt,
        "quilt_id": quilt_id,
        "merge_type": data.get("merge_type", args.get("merge_type", "join")),
        "side_a": data.get("side_a", args.get("side_a", "side_one")),
        "side_b": data.get("side_b", args.get("side_b", "side_one")),
    }
    if isinstance(data.get("surface_ids"), list):
        result["surface_ids"] = data["surface_ids"]
    return result


def sketch_create(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    require_closed = bool(args.get("require_closed", False))
    validate_section(args["section"], allow_open=not require_closed)
    data = request_json(client, runner, {"op": "sketch_create", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    curve_ids = data.get("curve_ids", [])
    return {
        **receipt,
        "curve_count": data.get("curve_count", len(curve_ids)),
        "curve_ids": curve_ids,
    }


def tools(runner: Path | None) -> dict:
    protocol = helper_protocol(runner)
    if protocol < 5:
        return {}
    entries = [
        binding(
            "shell_feature",
            "Create a thin-walled Shell feature removing selected surfaces with optional thickness overrides.",
            partial(shell_feature, runner=runner),
            {
                "model": MODEL_PART,
                "thickness_mm": NUMBER,
                "remove_surface_ids": ID_LIST,
                "exclude_surface_ids": ID_LIST,
                "thickness_overrides": {"type": "array", "items": SHELL_OVERRIDE},
                "direction": choices("inside", "outside"),
                "flip": BOOLEAN,
                "body_id": ENTITY_ID,
                "name": NAME,
            },
            required=("model", "thickness_mm"),
            writes=True,
        ),
        binding(
            "draft_feature",
            "Create a native Draft feature on solid surfaces relative to neutral_plane and pull_direction.",
            partial(draft_feature, runner=runner),
            {
                "model": MODEL_PART,
                "surface_ids": ID_LIST,
                "neutral_plane": PLANAR_REF,
                "pull_direction": DIRECTION_REF,
                "angle_deg": NUMBER,
                "split_at_neutral": BOOLEAN,
                "angle_side2_deg": NUMBER,
                "flip_pull": BOOLEAN,
                "include_tangent": BOOLEAN,
                "name": NAME,
            },
            required=("model", "surface_ids", "neutral_plane", "angle_deg"),
            writes=True,
        ),
        binding(
            "rib_feature",
            "Create a Profile or Trajectory Rib from an open/closed 2D section on sketch_plane.",
            partial(rib_feature, runner=runner),
            {
                "model": MODEL_PART,
                "rib_type": choices("profile", "trajectory"),
                "sketch_plane": PLANAR_REF,
                "orient_ref": ORIENT_REF,
                "orient_dir": choices("right", "left", "up", "down"),
                "view_dir": choices("side_one", "side_two"),
                "section": SECTION_REF,
                "thickness_mm": NUMBER,
                "side": choices("symmetric", "side_one", "side_two"),
                "flip_material_side": BOOLEAN,
                "depth_mm": NUMBER,
                "draft_angle_deg": NUMBER,
                "body_id": ENTITY_ID,
                "name": NAME,
            },
            required=("model", "sketch_plane", "section", "thickness_mm"),
            writes=True,
        ),
        binding(
            "mirror_feature",
            "Mirror a part solid, feature_ids, or geometry items across mirror_plane.",
            partial(mirror_feature, runner=runner),
            {
                "model": MODEL_PART,
                "mirror_plane": PLANAR_REF,
                "mirror_type": choices("part", "features", "geometry"),
                "feature_ids": ID_LIST,
                "surface_ids": ID_LIST,
                "curve_ids": ID_LIST,
                "quilt_ids": ID_LIST,
                "keep_original": BOOLEAN,
                "hide_original": BOOLEAN,
                "attach_geometry": BOOLEAN,
                "name": NAME,
            },
            required=("model", "mirror_plane"),
            writes=True,
        ),
        binding(
            "sweep_feature",
            "Create a solid or surface Sweep protrusion/cut along a 2D/3D trajectory curve or edge chain.",
            partial(sweep_feature, runner=runner),
            {
                "model": MODEL_PART,
                "mode": choices("protrusion", "cut"),
                "geometry_type": choices("solid", "surface"),
                "cap_ends": BOOLEAN,
                "section": SECTION_REF,
                "trajectory_curve_id": ENTITY_ID,
                "trajectory_feature_id": ENTITY_ID,
                "trajectory_edge_ids": ID_LIST,
                "trajectory_plane": PLANAR_REF,
                "trajectory_orient_ref": ORIENT_REF,
                "trajectory_2d": _LOOP_REF_SCHEMA,
                "trajectory_3d_points_mm": POINTS3,
                "trajectory_closed": BOOLEAN,
                "trajectory_interpolation": choices("spline", "polyline"),
                "csys_name": DATUM_NAME,
                "csys_id": ENTITY_ID,
                "section_orientation": choices("normal_to_trajectory", "pivot_direction", "constant_normal"),
                "direction_ref": DIRECTION_REF,
                "pivot_ref": DIRECTION_REF,
                "body_id": ENTITY_ID,
                "new_body": BOOLEAN,
                "name": NAME,
            },
            required=("model", "mode", "section"),
            writes=True,
        ),
        binding(
            "blend_feature",
            "Create a multi-section parallel Blend/Loft solid or surface across offset 2D sections.",
            partial(blend_feature, runner=runner),
            {
                "model": MODEL_PART,
                "mode": choices("protrusion", "cut"),
                "geometry_type": choices("solid", "surface"),
                "cap_ends": BOOLEAN,
                "sketch_plane": PLANAR_REF,
                "orient_ref": ORIENT_REF,
                "orient_dir": choices("right", "left", "up", "down"),
                "view_dir": choices("side_one", "side_two"),
                "sections": {"type": "array", "items": BLEND_SECTION_ENTRY},
                "name": NAME,
            },
            required=("model", "mode", "sketch_plane", "sections"),
            writes=True,
        ),
        binding(
            "tapped_hole_feature",
            "Create an ISO/GB metric threaded tapped hole (M2-M30) with linear, coaxial, or on_point placement.",
            partial(tapped_hole_feature, runner=runner),
            {
                "model": MODEL_PART,
                "thread_size": STRING,
                "standard": choices("ISO", "GB"),
                "placement_type": choices("linear", "coaxial", "on_point"),
                "placement_surface": PLANAR_REF,
                "dim_ref1": DIRECTION_REF,
                "dist1_mm": NUMBER,
                "dim_ref2": DIRECTION_REF,
                "dist2_mm": NUMBER,
                "axis": AXIS_REF,
                "point_id": ENTITY_ID,
                "depth_type": choices("blind", "through_all", "through_next"),
                "drill_depth_mm": NUMBER,
                "thread_depth_type": choices("variable", "through"),
                "thread_depth_mm": NUMBER,
                "tap_drill_diameter_mm": NUMBER,
                "drill_tip_angle_deg": NUMBER,
                "counterbore": COUNTERBORE,
                "countersink": COUNTERSINK,
                "add_note": BOOLEAN,
                "reverse_direction": BOOLEAN,
                "body_id": ENTITY_ID,
                "name": NAME,
            },
            required=("model", "thread_size", "placement_type", "placement_surface"),
            writes=True,
        ),
        binding(
            "datum_axis_create",
            "Create a native Datum Axis from planes, cylinder, edge, or points.",
            partial(datum_axis_create, runner=runner),
            {
                "model": MODEL_PART,
                "method": choices(
                    "two_planes", "normal_to_plane", "through_cylinder",
                    "through_edge", "two_points", "point_normal_surface",
                ),
                "plane1": PLANAR_REF,
                "plane2": PLANAR_REF,
                "plane": PLANAR_REF,
                "dim_ref1": DIRECTION_REF,
                "dist1_mm": NUMBER,
                "dim_ref2": DIRECTION_REF,
                "dist2_mm": NUMBER,
                "surface_id": ENTITY_ID,
                "edge_id": ENTITY_ID,
                "point1_id": ENTITY_ID,
                "point2_id": ENTITY_ID,
                "point_id": ENTITY_ID,
                "name": NAME,
            },
            required=("model", "method"),
            writes=True,
        ),
        binding(
            "datum_point_create",
            "Create native 3D Datum Point(s) via offset_csys, three_planes, or on_curve.",
            partial(datum_point_create, runner=runner),
            {
                "model": MODEL_PART,
                "method": choices("offset_csys", "three_planes", "on_curve"),
                "point_mm": _P3,
                "points_mm": POINTS3_ONE,
                "coord_type": choices("cartesian", "cylindrical", "spherical"),
                "csys_name": DATUM_NAME,
                "csys_id": ENTITY_ID,
                "plane1": PLANAR_REF,
                "plane2": PLANAR_REF,
                "plane3": PLANAR_REF,
                "curve_id": ENTITY_ID,
                "edge_id": ENTITY_ID,
                "ratio": NUMBER,
                "length_mm": NUMBER,
                "name": NAME,
            },
            required=("model",),
            writes=True,
        ),
        binding(
            "datum_csys_create",
            "Create a native Datum CSYS via offset_csys or three_planes.",
            partial(datum_csys_create, runner=runner),
            {
                "model": MODEL_PART,
                "method": choices("offset_csys", "three_planes"),
                "ref_csys_name": DATUM_NAME,
                "ref_csys_id": ENTITY_ID,
                "offset_mm": _P3,
                "rotation_deg": _P3,
                "planes": {"type": "array", "items": PLANAR_REF},
                "name": NAME,
            },
            required=("model",),
            writes=True,
        ),
        binding(
            "datum_curve_3d_points",
            "Create a 3D spline or polyline Datum Curve through 3D points (thru_points or equation).",
            partial(datum_curve_3d_points, runner=runner),
            {
                "model": MODEL_PART,
                "points_mm": POINTS3,
                "method": choices("thru_points", "equation"),
                "closed": BOOLEAN,
                "interpolation": choices("spline", "polyline"),
                "start_tangent": _P3,
                "end_tangent": _P3,
                "csys_name": DATUM_NAME,
                "csys_id": ENTITY_ID,
                "name": NAME,
            },
            required=("model", "points_mm"),
            writes=True,
        ),
        binding(
            "surface_boundary_blend",
            "Create a Boundary Blend quilt across first_direction and optional second_direction curves/edges with boundary_conditions.",
            partial(surface_boundary_blend, runner=runner),
            {
                "model": MODEL_PART,
                "first_direction": {"type": "array", "items": CURVE_CHAIN_REF, "minItems": 2},
                "second_direction": {"type": "array", "items": CURVE_CHAIN_REF, "minItems": 2},
                "closed_first": BOOLEAN,
                "closed_second": BOOLEAN,
                "boundary_conditions": {"type": "array", "items": BBL_BOUNDARY_COND},
                "name": NAME,
            },
            required=("model", "first_direction"),
            writes=True,
        ),
        binding(
            "surface_fill",
            "Create a planar Fill quilt from a closed sketch_feature_id / curve_id or inline 2D section + sketch_plane.",
            partial(surface_fill, runner=runner),
            {
                "model": MODEL_PART,
                "sketch_feature_id": ENTITY_ID,
                "curve_id": ENTITY_ID,
                "sketch_plane": PLANAR_REF,
                "orient_ref": ORIENT_REF,
                "orient_dir": choices("right", "left", "up", "down"),
                "view_dir": choices("side_one", "side_two"),
                "section": _LOOP_REF_SCHEMA,
                "name": NAME,
            },
            required=("model",),
            writes=True,
        ),
        binding(
            "quilt_merge",
            "Merge two quilts using merge_type='join'|'intersect' with side_a/side_b keep-side options.",
            partial(quilt_merge, runner=runner),
            {
                "model": MODEL_PART,
                "quilt_a_id": ENTITY_ID,
                "quilt_b_id": ENTITY_ID,
                "merge_type": choices("join", "intersect"),
                "side_a": choices("side_one", "side_two"),
                "side_b": choices("side_one", "side_two"),
                "name": NAME,
            },
            required=("model", "quilt_a_id", "quilt_b_id"),
            writes=True,
        ),
        binding(
            "sketch_create",
            "Create a standalone 2D Sketch Datum Curve feature on a planar reference.",
            partial(sketch_create, runner=runner),
            {
                "model": MODEL_PART,
                "sketch_plane": PLANAR_REF,
                "orient_ref": ORIENT_REF,
                "orient_dir": choices("right", "left", "up", "down"),
                "view_dir": choices("side_one", "side_two"),
                "section": SECTION_REF,
                "require_closed": BOOLEAN,
                "name": NAME,
            },
            required=("model", "sketch_plane", "section"),
            writes=True,
        ),
    ]
    return {entry.tool.name: entry for entry in entries}
