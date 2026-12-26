"""Native Creo feature-tree modeling primitives via the local Pro/TOOLKIT helper (protocol >= 3)."""

from __future__ import annotations

from functools import partial
from math import hypot, isfinite
from pathlib import Path

from .catalog import BOOLEAN, DIRECTORY, NUMBER, POSITIVE, binding, choices, schema
from .creoson import CreosonError
from .features_ext_toolkit import SECTION, SINGLE_LOOP_SECTION, validate_section as _validate_ext_section
from .native_schema import ENTITY_ID
from .skeleton_tools import ASSEMBLY, NAME, TEMPLATE, helper_protocol, request_json

POINT2 = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
POINT3 = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
POINTS2 = {"type": "array", "items": POINT2, "minItems": 3, "maxItems": 1024}
EDGE_ID_LIST = {"type": "array", "items": ENTITY_ID, "minItems": 1, "maxItems": 512, "uniqueItems": True}
DATUM_NAME = {"type": "string", "pattern": r"^[A-Za-z0-9_-]{1,31}$"}
MODEL_PART = TEMPLATE
MODEL_SOLID = {"oneOf": [TEMPLATE, ASSEMBLY]}

def _one_key_ref(fields: dict) -> dict:
    return {
        "type": "object",
        "properties": fields,
        "minProperties": 1,
        "maxProperties": 1,
        "additionalProperties": False,
    }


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
REVOLVE_AXIS_REF = _one_key_ref({
    "axis_id": ENTITY_ID,
    "axis_name": DATUM_NAME,
    "feature_id": ENTITY_ID,
    "edge_id": ENTITY_ID,
})
AXIS_2D = schema({
    "start_mm": POINT2,
    "end_mm": POINT2,
}, ("start_mm", "end_mm"))
COUNTERBORE = schema({
    "diameter_mm": POSITIVE,
    "depth_mm": POSITIVE,
}, ("diameter_mm", "depth_mm"))
COUNTERSINK = schema({
    "diameter_mm": POSITIVE,
    "angle_deg": {"type": "number", "exclusiveMinimum": 1, "exclusiveMaximum": 179},
}, ("diameter_mm",))
COMPONENT_ID_LIST = {"type": "array", "items": ENTITY_ID, "minItems": 1, "maxItems": 512, "uniqueItems": True}
COMPONENT_PATH = {"type": "array", "items": ENTITY_ID, "minItems": 1, "maxItems": 32}
COMPONENT_PATH_LIST = {"type": "array", "items": COMPONENT_PATH, "minItems": 1, "maxItems": 512}
PATTERN_DIRECTION = schema({
    "reference": DIRECTION_REF,
    "spacing_mm": POSITIVE,
    "count": {"type": "integer", "minimum": 2, "maximum": 1000},
    "flip": BOOLEAN,
}, ("reference", "spacing_mm", "count"))
PATTERN_RADIAL = schema({
    "spacing_mm": POSITIVE,
    "count": {"type": "integer", "minimum": 2, "maximum": 1000},
    "flip": BOOLEAN,
}, ("spacing_mm", "count"))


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


def _validate_section(section: dict) -> None:
    _validate_ext_section(section, allow_open=False)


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


def inspect_references(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    payload = {"op": "inspect_references", **args}
    data = request_json(client, runner, payload, writes=False)
    for key in ("datum_planes", "datum_axes", "csys", "planar_surfaces", "edges", "features"):
        if not isinstance(data.get(key), list):
            raise CreosonError(f"Creo Toolkit helper returned invalid {key} list.")
    result = {
        "model": data.get("model"),
        "model_type": data.get("model_type"),
        "length_unit": data.get("length_unit"),
        "length_to_mm_scale": data.get("length_to_mm_scale"),
        "has_solid": data.get("has_solid"),
        "volume_mm3": data.get("volume_mm3"),
        "surface_area_mm2": data.get("surface_area_mm2"),
        "feature_count": data.get("feature_count"),
        "total_solid_surfaces": data.get("total_solid_surfaces"),
        "datum_planes": data["datum_planes"],
        "datum_axes": data["datum_axes"],
        "csys": data["csys"],
        "planar_surfaces": data["planar_surfaces"],
        "surfaces": data["surfaces"] if isinstance(data.get("surfaces"), list) else [],
        "quilts": data["quilts"] if isinstance(data.get("quilts"), list) else [],
        "edges": data["edges"],
        "features": data["features"],
    }
    if isinstance(data.get("components"), list):
        result["components"] = data["components"]
    return result


def datum_plane_offset(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    data = request_json(client, runner, {"op": "datum_plane_offset", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    surface_id = data.get("surface_id")
    if type(surface_id) is not int or surface_id < 0:
        raise CreosonError("Creo Toolkit did not return the created datum plane surface_id.", write_accepted=True)
    return {**receipt, "surface_id": surface_id, "offset_mm": float(args["offset_mm"])}


def extrude_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    geom_type = args.get("geometry_type", "solid")
    cap_ends = bool(args.get("cap_ends", False))
    is_surface = geom_type == "surface"
    if is_surface:
        if args["mode"] != "protrusion":
            raise CreosonError("extrude_feature with geometry_type='surface' requires mode='protrusion'.")
        if args.get("new_body") or "body_id" in args:
            raise CreosonError("body_id and new_body are only valid when geometry_type='solid'.")
        _validate_ext_section(args["section"], allow_open=not cap_ends)
    else:
        if "cap_ends" in args:
            raise CreosonError("cap_ends is only supported when geometry_type='surface'.")
        _validate_section(args["section"])
    depth_type = args.get("depth_type", "blind")
    if depth_type == "through_all":
        if args["mode"] != "cut":
            raise CreosonError("through_all depth_type is only supported in cut mode.")
        if "depth_mm" in args:
            raise CreosonError("Omit depth_mm when depth_type is through_all.")
    elif "depth_mm" not in args:
        raise CreosonError("depth_mm is required when depth_type is blind or symmetric.")

    data = request_json(client, runner, {"op": "extrude_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    result = {**receipt, "mode": args["mode"], "depth_type": depth_type}
    if "geometry_type" in args or "geometry_type" in data:
        result["geometry_type"] = data.get("geometry_type", geom_type)
    if "depth_mm" in args:
        result["depth_mm"] = float(args["depth_mm"])
    if is_surface:
        quilt_id = data.get("quilt_id")
        if type(quilt_id) is not int or quilt_id < 0:
            raise CreosonError(
                "Creo Toolkit did not return a valid quilt_id for surface extrude.",
                write_accepted=True,
                feature_id=receipt["feature_id"],
            )
        result["quilt_id"] = quilt_id
        result["cap_ends"] = bool(data.get("cap_ends", cap_ends))
        if isinstance(data.get("surface_ids"), list):
            result["surface_ids"] = data["surface_ids"]
    for key in ("sketch_origin_mm", "sketch_x_axis", "sketch_y_axis", "sketch_normal"):
        if isinstance(data.get(key), list):
            result[key] = data[key]
    return result


def pattern_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    pattern_type = args["pattern_type"]
    if pattern_type == "direction":
        if "direction1" not in args:
            raise CreosonError("direction pattern requires direction1.")
        if any(k in args for k in ("axis", "count", "angle_deg", "total_angle_mode", "radial")):
            raise CreosonError("Do not mix axis-pattern fields with pattern_type='direction'.")
    else:
        if "axis" not in args or "count" not in args or "angle_deg" not in args:
            raise CreosonError("axis pattern requires axis, count, and angle_deg.")
        if abs(args["angle_deg"]) < 1e-6 or abs(args["angle_deg"]) > 360.0:
            raise CreosonError("angle_deg must be nonzero and within [-360, 360].")
        if any(k in args for k in ("direction1", "direction2")):
            raise CreosonError("Do not mix direction-pattern fields with pattern_type='axis'.")

    data = request_json(client, runner, {"op": "pattern_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    member_ids = data.get("member_feature_ids")
    member_count = data.get("member_count")
    if not isinstance(member_ids, list) or type(member_count) is not int or member_count != len(member_ids):
        raise CreosonError("Creo Toolkit did not return verified pattern member readback.", write_accepted=True)
    return {
        **receipt,
        "pattern_type": pattern_type,
        "leader_feature_id": data.get("leader_feature_id", args["feature_id"]),
        "member_count": member_count,
        "member_feature_ids": member_ids,
    }


def edge_round(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    data = request_json(client, runner, {"op": "edge_round", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    return {**receipt, "radius_mm": float(args["radius_mm"]), "edge_count": len(args["edge_ids"])}


def edge_chamfer(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    data = request_json(client, runner, {"op": "edge_chamfer", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "distance_mm": float(args["distance_mm"]),
        "schema": args.get("schema", "d_x_d"),
        "edge_count": len(args["edge_ids"]),
    }


def revolve_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    geom_type = args.get("geometry_type", "solid")
    cap_ends = bool(args.get("cap_ends", False))
    is_surface = geom_type == "surface"
    if is_surface:
        if args["mode"] != "protrusion":
            raise CreosonError("revolve_feature with geometry_type='surface' requires mode='protrusion'.")
        if args.get("new_body") or "body_id" in args:
            raise CreosonError("body_id and new_body are only valid when geometry_type='solid'.")
        _validate_ext_section(args["section"], allow_open=not cap_ends)
    else:
        if "cap_ends" in args:
            raise CreosonError("cap_ends is only supported when geometry_type='surface'.")
        _validate_section(args["section"])
    has_2d = "axis_2d" in args
    has_ref = "axis_ref" in args
    if has_2d == has_ref:
        raise CreosonError("revolve_feature requires exactly one of axis_2d or axis_ref.")
    if has_2d:
        a, b = args["axis_2d"]["start_mm"], args["axis_2d"]["end_mm"]
        if hypot(b[0] - a[0], b[1] - a[1]) < 1e-6:
            raise CreosonError("axis_2d start_mm and end_mm must be distinct.")
    angle_deg = float(args.get("angle_deg", 360.0))
    if angle_deg <= 1e-4 or angle_deg > 360.0:
        raise CreosonError("angle_deg must be in (0, 360].")

    data = request_json(client, runner, {"op": "revolve_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    result = {
        **receipt,
        "mode": args["mode"],
        "angle_type": args.get("angle_type", "blind"),
        "angle_deg": angle_deg,
        "axis_mode": data.get("axis_mode", "external" if has_ref else "internal_2d"),
    }
    if "geometry_type" in args or "geometry_type" in data:
        result["geometry_type"] = data.get("geometry_type", geom_type)
    if is_surface:
        quilt_id = data.get("quilt_id")
        if type(quilt_id) is not int or quilt_id < 0:
            raise CreosonError(
                "Creo Toolkit did not return a valid quilt_id for surface revolve.",
                write_accepted=True,
                feature_id=receipt["feature_id"],
            )
        result["quilt_id"] = quilt_id
        result["cap_ends"] = bool(data.get("cap_ends", cap_ends))
        if isinstance(data.get("surface_ids"), list):
            result["surface_ids"] = data["surface_ids"]
    for key in ("sketch_origin_mm", "sketch_x_axis", "sketch_y_axis", "sketch_normal"):
        if isinstance(data.get(key), list):
            result[key] = data[key]
    return result


def hole_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    placement = args["placement_type"]
    if placement == "linear":
        if not all(k in args for k in ("dim_ref1", "dist1_mm", "dim_ref2", "dist2_mm")):
            raise CreosonError("Linear hole placement requires dim_ref1, dist1_mm, dim_ref2, and dist2_mm.")
        if "axis" in args:
            raise CreosonError("Do not supply axis with placement_type='linear'.")
    else:
        if "axis" not in args:
            raise CreosonError("Coaxial hole placement requires axis.")
        if any(k in args for k in ("dim_ref1", "dist1_mm", "dim_ref2", "dist2_mm")):
            raise CreosonError("Do not mix linear placement fields with placement_type='coaxial'.")

    depth_type = args.get("depth_type", "through_all")
    has_cbore = "counterbore" in args
    has_csink = "countersink" in args
    if depth_type in ("blind", "symmetric") and "depth_mm" not in args:
        raise CreosonError("depth_mm is required when depth_type is blind or symmetric.")
    if depth_type in ("through_all", "through_next") and "depth_mm" in args:
        raise CreosonError("Omit depth_mm when depth_type is through_all or through_next.")
    if (has_cbore or has_csink) and depth_type == "symmetric":
        raise CreosonError("symmetric depth_type is only supported for straight holes (without counterbore/countersink).")
    if has_cbore and args["counterbore"]["diameter_mm"] <= args["diameter_mm"]:
        raise CreosonError("counterbore.diameter_mm must be greater than diameter_mm.")
    if has_csink and args["countersink"]["diameter_mm"] <= args["diameter_mm"]:
        raise CreosonError("countersink.diameter_mm must be greater than diameter_mm.")

    data = request_json(client, runner, {"op": "hole_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    result = {
        **receipt,
        "placement_type": placement,
        "diameter_mm": float(args["diameter_mm"]),
        "depth_type": depth_type,
    }
    if "depth_mm" in args:
        result["depth_mm"] = float(args["depth_mm"])
    for key in ("cbore_diameter_mm", "cbore_depth_mm", "csink_diameter_mm", "csink_angle_deg"):
        if key in data:
            result[key] = data[key]
    return result


def assembly_cutout(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    _validate_section(args["section"])
    depth_type = args.get("depth_type", "through_all")
    if depth_type == "through_all":
        if "depth_mm" in args:
            raise CreosonError("Omit depth_mm when depth_type is through_all.")
    elif "depth_mm" not in args:
        raise CreosonError("depth_mm is required when depth_type is blind or symmetric.")

    data = request_json(client, runner, {"op": "assembly_cutout", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    result = {
        **receipt,
        "depth_type": depth_type,
        "visible_in_parts": bool(args.get("visible_in_parts", False)),
        "intersection_mode": data.get("intersection_mode", "auto"),
    }
    if "depth_mm" in args:
        result["depth_mm"] = float(args["depth_mm"])
    if "explicit_component_count" in data:
        result["explicit_component_count"] = data["explicit_component_count"]
    return result


def helical_sweep_feature(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    _validate_section(args["section"])
    if "axis_ref" in args and "axis_direction" in args:
        raise CreosonError("Specify either axis_ref or axis_direction for helical_sweep_feature, not both.")
    if "csys_id" in args and "csys_name" in args:
        raise CreosonError("Specify either csys_id or csys_name for helical_sweep_feature, not both.")
    if "axis_direction" in args:
        dx, dy, dz = args["axis_direction"]
        if hypot(hypot(dx, dy), dz) < 1e-9:
            raise CreosonError("axis_direction must be a nonzero 3D vector.")
    if args["mode"] == "cut" and args.get("new_body"):
        raise CreosonError("new_body is only valid for protrusion helical sweeps, not cuts.")

    data = request_json(client, runner, {"op": "helical_sweep_feature", **args}, writes=True)
    receipt = _verify_write_receipt(data)
    result = {
        **receipt,
        "mode": args["mode"],
        "trajectory_feature_id": data.get("trajectory_feature_id"),
        "trajectory_curve_id": data.get("trajectory_curve_id"),
        "radius_mm": data.get("radius_mm", float(args["radius_mm"])),
        "end_radius_mm": data.get("end_radius_mm", float(args.get("end_radius_mm", args["radius_mm"]))),
        "pitch_mm": data.get("pitch_mm", float(args["pitch_mm"])),
        "length_mm": data.get("length_mm", float(args["length_mm"])),
        "turns": data.get("turns", float(args["length_mm"]) / float(args["pitch_mm"])),
        "right_handed": bool(data.get("right_handed", args.get("right_handed", True))),
        "section_orientation": data.get("section_orientation", args.get("section_orientation", "constant_axial")),
        "parametric": bool(data.get("parametric", args.get("parametric", True))),
    }
    for key in ("axis_origin_mm", "axis_direction", "parameters", "section_frame"):
        if key in data:
            result[key] = data[key]
    return result


def native_part_create(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    data = request_json(client, runner, {"op": "part_create", **args}, writes=True)
    if data.get("created") is not True or not isinstance(data.get("model"), str):
        raise CreosonError("Creo Toolkit did not confirm new part creation.", write_outcome="unknown")
    result = {
        "model": data["model"],
        "length_unit": data.get("length_unit"),
        "length_to_mm_scale": data.get("length_to_mm_scale"),
        "opened_in_new_window": bool(data.get("opened_in_new_window", False)),
        "created": True,
        "verified": True,
    }
    if data.get("previous_active_model"):
        result["previous_active_model"] = data["previous_active_model"]
    return result


def native_part_save(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    data = request_json(client, runner, {"op": "part_save", **args}, writes=True)
    if data.get("saved") is not True:
        raise CreosonError("Creo Toolkit did not confirm model save.", write_outcome="unknown")
    result = {"model": data.get("model"), "saved": True, "verified": True}
    if "directory" in data:
        result["directory"] = data["directory"]
    return result


def tools(runner: Path | None) -> dict:
    protocol = helper_protocol(runner)
    if protocol < 3:
        return {}
    entries = [
        binding(
            "inspect_references",
            "List datum planes, axes, CSYS, planar surfaces, all solid/quilt surfaces (surfaces), user quilts (quilts), "
            "edges, and features of a loaded Creo model with exact IDs and mm coordinates.",
            partial(inspect_references, runner=runner),
            {
                "model": MODEL_SOLID,
                "include_edges": BOOLEAN,
                "max_surfaces": {"type": "integer", "minimum": 1, "maximum": 2000},
                "max_edges": {"type": "integer", "minimum": 0, "maximum": 5000},
            },
            required=(),
        ),
        binding(
            "datum_plane_offset",
            "Create an offset datum plane at offset_mm from an existing planar reference.",
            partial(datum_plane_offset, runner=runner),
            {
                "model": MODEL_PART,
                "reference": PLANAR_REF,
                "offset_mm": NUMBER,
                "flip": BOOLEAN,
                "name": NAME,
            },
            required=("model", "reference", "offset_mm"),
            writes=True,
        ),
        binding(
            "extrude_feature",
            "Create a solid or surface extrude (geometry_type='solid'|'surface'; open sections allowed for surface).",
            partial(extrude_feature, runner=runner),
            {
                "model": MODEL_PART,
                "mode": choices("protrusion", "cut"),
                "geometry_type": choices("solid", "surface"),
                "cap_ends": BOOLEAN,
                "sketch_plane": PLANAR_REF,
                "orient_ref": ORIENT_REF,
                "orient_dir": choices("right", "left", "up", "down"),
                "view_dir": choices("side_one", "side_two"),
                "section": SECTION,
                "depth_type": choices("blind", "symmetric", "through_all"),
                "depth_mm": POSITIVE,
                "reverse_direction": BOOLEAN,
                "body_id": ENTITY_ID,
                "new_body": BOOLEAN,
                "name": NAME,
            },
            required=("model", "mode", "sketch_plane", "section"),
            writes=True,
        ),
        binding(
            "pattern_feature",
            "Create a 1D/2D directional or axial circular pattern of an existing feature.",
            partial(pattern_feature, runner=runner),
            {
                "model": MODEL_PART,
                "feature_id": ENTITY_ID,
                "pattern_type": choices("direction", "axis"),
                "direction1": PATTERN_DIRECTION,
                "direction2": PATTERN_DIRECTION,
                "axis": AXIS_REF,
                "count": {"type": "integer", "minimum": 2, "maximum": 1000},
                "angle_deg": {"type": "number", "minimum": -360, "maximum": 360},
                "total_angle_mode": BOOLEAN,
                "flip": BOOLEAN,
                "radial": PATTERN_RADIAL,
                "regen_method": choices("general", "identical", "varying"),
                "name": NAME,
            },
            required=("model", "feature_id", "pattern_type"),
            writes=True,
        ),
        binding(
            "edge_round",
            "Create a constant-radius round on one or more solid edges by edge_ids.",
            partial(edge_round, runner=runner),
            {
                "model": MODEL_PART,
                "edge_ids": EDGE_ID_LIST,
                "radius_mm": POSITIVE,
                "name": NAME,
            },
            required=("model", "edge_ids", "radius_mm"),
            writes=True,
        ),
        binding(
            "edge_chamfer",
            "Create a chamfer (d_x_d or 45_x_d) on one or more solid edges by edge_ids.",
            partial(edge_chamfer, runner=runner),
            {
                "model": MODEL_PART,
                "edge_ids": EDGE_ID_LIST,
                "distance_mm": POSITIVE,
                "schema": choices("d_x_d", "45_x_d"),
                "name": NAME,
            },
            required=("model", "edge_ids", "distance_mm"),
            writes=True,
        ),
        binding(
            "revolve_feature",
            "Create a solid or surface revolve around axis_2d or axis_ref (open sections allowed for surface).",
            partial(revolve_feature, runner=runner),
            {
                "model": MODEL_PART,
                "mode": choices("protrusion", "cut"),
                "geometry_type": choices("solid", "surface"),
                "cap_ends": BOOLEAN,
                "sketch_plane": PLANAR_REF,
                "orient_ref": ORIENT_REF,
                "orient_dir": choices("right", "left", "up", "down"),
                "view_dir": choices("side_one", "side_two"),
                "section": SECTION,
                "axis_2d": AXIS_2D,
                "axis_ref": REVOLVE_AXIS_REF,
                "angle_type": choices("blind", "symmetric"),
                "angle_deg": {"type": "number", "exclusiveMinimum": 0, "maximum": 360},
                "reverse_direction": BOOLEAN,
                "body_id": ENTITY_ID,
                "new_body": BOOLEAN,
                "name": NAME,
            },
            required=("model", "mode", "sketch_plane", "section"),
            writes=True,
        ),
        binding(
            "hole_feature",
            "Create a straight, counterbored, or countersunk hole using linear or coaxial placement.",
            partial(hole_feature, runner=runner),
            {
                "model": MODEL_PART,
                "placement_type": choices("linear", "coaxial"),
                "placement_surface": PLANAR_REF,
                "dim_ref1": DIRECTION_REF,
                "dist1_mm": NUMBER,
                "dim_ref2": DIRECTION_REF,
                "dist2_mm": NUMBER,
                "axis": AXIS_REF,
                "diameter_mm": POSITIVE,
                "depth_type": choices("blind", "through_all", "through_next", "symmetric"),
                "depth_mm": POSITIVE,
                "reverse_direction": BOOLEAN,
                "counterbore": COUNTERBORE,
                "countersink": COUNTERSINK,
                "drill_tip_angle_deg": {"type": "number", "exclusiveMinimum": 1, "exclusiveMaximum": 179},
                "body_id": ENTITY_ID,
                "name": NAME,
            },
            required=("model", "placement_type", "placement_surface", "diameter_mm"),
            writes=True,
        ),
        binding(
            "assembly_cutout",
            "Create an assembly-level extruded cutout across components (auto-intersect or explicit component_ids/paths).",
            partial(assembly_cutout, runner=runner),
            {
                "model": ASSEMBLY,
                "sketch_plane": PLANAR_REF,
                "orient_ref": ORIENT_REF,
                "orient_dir": choices("right", "left", "up", "down"),
                "view_dir": choices("side_one", "side_two"),
                "section": SECTION,
                "depth_type": choices("blind", "symmetric", "through_all"),
                "depth_mm": POSITIVE,
                "reverse_direction": BOOLEAN,
                "component_ids": COMPONENT_ID_LIST,
                "component_paths": COMPONENT_PATH_LIST,
                "visible_in_parts": BOOLEAN,
                "name": NAME,
            },
            required=("model", "sketch_plane", "section"),
            writes=True,
        ),
        binding(
            "native_part_create",
            "Create a new solid part in Creo (mmns/default units, default datums, auto new window when needed).",
            partial(native_part_create, runner=runner),
            {
                "name": NAME,
                "units": choices("mmns", "default"),
                "create_default_datums": BOOLEAN,
                "display": BOOLEAN,
                "new_window": BOOLEAN,
            },
            required=("name",),
            writes=True,
        ),
        binding(
            "native_part_save",
            "Save or back up a loaded Creo model via Pro/TOOLKIT.",
            partial(native_part_save, runner=runner),
            {
                "model": MODEL_SOLID,
                "directory": DIRECTORY,
            },
            required=("model",),
            writes=True,
        ),
    ]
    if protocol >= 4:
        entries.append(
            binding(
                "helical_sweep_feature",
                "Create a parametric helical sweep protrusion or cut (editable pitch/length/radius parameters, helical "
                "curve, and constant-section sweep). Use mode='cut' + section_orientation='constant_axial' for threads "
                "or mode='protrusion' + 'normal_to_trajectory' for coil springs.",
                partial(helical_sweep_feature, runner=runner),
                {
                    "model": MODEL_PART,
                    "mode": choices("protrusion", "cut"),
                    "radius_mm": POSITIVE,
                    "end_radius_mm": POSITIVE,
                    "pitch_mm": POSITIVE,
                    "length_mm": POSITIVE,
                    "z_start_mm": NUMBER,
                    "start_angle_deg": NUMBER,
                    "right_handed": BOOLEAN,
                    "section": SECTION,
                    "section_orientation": choices("constant_axial", "normal_to_trajectory"),
                    "axis_ref": AXIS_REF,
                    "axis_origin_mm": POINT3,
                    "axis_direction": POINT3,
                    "reverse_axis": BOOLEAN,
                    "pivot_ref": DIRECTION_REF,
                    "csys_name": DATUM_NAME,
                    "csys_id": ENTITY_ID,
                    "parametric": BOOLEAN,
                    "pitch_param": DATUM_NAME,
                    "body_id": ENTITY_ID,
                    "new_body": BOOLEAN,
                    "curve_name": NAME,
                    "name": NAME,
                },
                required=("model", "mode", "radius_mm", "pitch_mm", "length_mm", "section"),
                writes=True,
            )
        )
    return {entry.tool.name: entry for entry in entries}
