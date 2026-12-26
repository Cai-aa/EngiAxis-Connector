"""Creo P1/P2 Advanced Surfacing Toolkit: Quilt Trim, Offset/Copy, Extend, Round, Curve Project & G0/G1/G2 Quality Audit."""

from __future__ import annotations

import math
from functools import partial
from pathlib import Path
from typing import Any

from . import modeling_toolkit
from .catalog import BOOLEAN, NUMBER, POSITIVE, STRING, binding, choices
from .creoson import CreosonError
from .native_schema import ENTITY_ID
from .skeleton_tools import NAME, TEMPLATE, helper_protocol, request_json

MODEL_PART = TEMPLATE
ID_LIST = {"type": "array", "items": ENTITY_ID, "minItems": 1, "maxItems": 2048, "uniqueItems": True}
VEC3 = {"type": "array", "items": NUMBER, "minItems": 3, "maxItems": 3}


def _check_finite(value: Any) -> None:
    if type(value) in (int, float):
        if not math.isfinite(value):
            raise CreosonError("All numeric inputs must be finite.")
    elif isinstance(value, dict):
        for v in value.values():
            _check_finite(v)
    elif isinstance(value, list):
        for v in value:
            _check_finite(v)


def _ensure_v5(runner: Path | None) -> Path:
    if runner is None or helper_protocol(runner) < 5:
        raise CreosonError(
            "This Creo P1/P2 surfacing tool requires the compiled Pro/TOOLKIT helper (protocol >= 5). "
            "Build native/creo_skeleton.exe with build-toolkit.ps1."
        )
    return runner


def _verify_write_receipt(data: dict) -> dict:
    return modeling_toolkit._verify_write_receipt(data)


# =========================================================================
#              P1: Industrial B-Surface Editing & Curve Projection
# =========================================================================


def quilt_trim(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)

    if "target_quilt_id" not in args and "target_surface_id" not in args:
        raise CreosonError("Specify target_quilt_id (or target_surface_id) to trim.")

    has_curve = ("trimmer_curve_id" in args) or ("trimmer_feature_id" in args)
    has_qlt_or_pln = (
        ("trimmer_quilt_id" in args)
        or ("trimmer_plane_id" in args)
        or bool(args.get("datum_name"))
    )
    if has_curve == has_qlt_or_pln:
        raise CreosonError(
            "Specify exactly one trimming tool: trimmer_quilt_id, trimmer_plane_id/datum_name, "
            "or trimmer_curve_id/trimmer_feature_id."
        )

    payload: dict[str, Any] = {"op": "quilt_trim", "keep_side": args.get("keep_side", "side_one")}
    for key in (
        "model",
        "target_quilt_id",
        "target_surface_id",
        "trimmer_quilt_id",
        "trimmer_plane_id",
        "datum_name",
        "trimmer_curve_id",
        "trimmer_feature_id",
        "keep_trimming_surface",
        "name",
    ):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    res: dict[str, Any] = {
        **receipt,
        "trim_mode": data.get("trim_mode"),
        "keep_side": data.get("keep_side", payload["keep_side"]),
        "target_quilt_id": data.get("target_quilt_id"),
        "quilt_id": data.get("quilt_id"),
    }
    if "quilt_ids" in data:
        res["quilt_ids"] = data["quilt_ids"]
    return res


def surface_offset_copy(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)

    mode = args.get("mode", "copy")
    offset_mm = float(args.get("offset_mm", 0.0))
    if "quilt_id" not in args and "surface_ids" not in args:
        raise CreosonError("surface_offset_copy requires quilt_id or surface_ids.")
    if mode == "offset" and abs(offset_mm) < 1e-6:
        raise CreosonError("mode='offset' requires nonzero offset_mm.")
    if mode == "copy" and abs(offset_mm) > 1e-6:
        raise CreosonError("mode='copy' requires offset_mm == 0 (use mode='offset' for nonzero offset).")

    payload: dict[str, Any] = {
        "op": "surface_offset_copy",
        "mode": mode,
        "offset_mm": offset_mm,
    }
    for key in ("model", "quilt_id", "surface_ids", "flip_direction", "offset_method", "name"):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "mode": data.get("mode", mode),
        "offset_mm": offset_mm,
        "source_surface_count": data.get("source_surface_count"),
        "quilt_id": data.get("quilt_id"),
        "creation_method": data.get("creation_method"),
    }


def surface_extend(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)

    if "quilt_id" not in args and "edge_ids" not in args:
        raise CreosonError("surface_extend requires edge_ids or quilt_id.")
    has_ref_plane = ("to_plane_id" in args) or bool(args.get("to_datum_name"))
    if not has_ref_plane and ("distance_mm" not in args or float(args["distance_mm"]) <= 1e-6):
        raise CreosonError("surface_extend requires positive distance_mm or to_plane_id/to_datum_name.")

    payload: dict[str, Any] = {
        "op": "surface_extend",
        "extend_mode": args.get("extend_mode", "same"),
    }
    for key in (
        "model",
        "quilt_id",
        "edge_ids",
        "distance_mm",
        "to_plane_id",
        "to_datum_name",
        "flip_direction",
        "name",
    ):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    res: dict[str, Any] = {
        **receipt,
        "quilt_id": data.get("quilt_id"),
        "extend_mode": data.get("extend_mode", payload["extend_mode"]),
        "edge_count": data.get("edge_count"),
    }
    if "distance_mm" in data:
        res["distance_mm"] = data["distance_mm"]
    return res


def surface_round(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)

    radius_mm = float(args["radius_mm"])
    if radius_mm <= 1e-6:
        raise CreosonError("surface_round requires radius_mm > 0.")
    if "edge_ids" not in args and "quilt_id" not in args:
        raise CreosonError("surface_round requires edge_ids or quilt_id.")

    payload: dict[str, Any] = {
        "op": "surface_round",
        "radius_mm": radius_mm,
    }
    for key in (
        "model",
        "quilt_id",
        "edge_ids",
        "attach_to_quilt",
        "curvature_continuous",
        "tangent_threshold_deg",
        "name",
    ):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "quilt_id": data.get("quilt_id"),
        "radius_mm": radius_mm,
        "edge_count": data.get("edge_count"),
        "edge_ids": data.get("edge_ids", []),
    }


def curve_project(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)

    has_source = any(k in args for k in ("sketch_feature_id", "curve_id", "curve_ids"))
    if not has_source:
        raise CreosonError("curve_project requires sketch_feature_id, curve_id, or curve_ids.")
    if "quilt_id" not in args and "surface_ids" not in args:
        raise CreosonError("curve_project requires target quilt_id or surface_ids.")

    if "direction_vector" in args:
        vec = args["direction_vector"]
        if math.sqrt(vec[0] ** 2 + vec[1] ** 2 + vec[2] ** 2) < 1e-12:
            raise CreosonError("direction_vector must be a nonzero [dx, dy, dz] vector.")

    payload: dict[str, Any] = {
        "op": "curve_project",
        "direction_mode": args.get("direction_mode", "along_direction"),
    }
    for key in (
        "model",
        "sketch_feature_id",
        "curve_id",
        "curve_ids",
        "quilt_id",
        "surface_ids",
        "direction_plane_id",
        "direction_datum_name",
        "direction_vector",
        "flip_direction",
        "follow_surface",
        "name",
    ):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "direction_mode": data.get("direction_mode", payload["direction_mode"]),
        "source_curve_count": data.get("source_curve_count"),
        "target_surface_count": data.get("target_surface_count"),
        "curve_ids": data.get("curve_ids", []),
        "curve_count": data.get("curve_count", 0),
    }


# =========================================================================
#        P2: Native Surface Quality & G0 / G1 / G2 Continuity Audit
# =========================================================================


def surface_quality_audit(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)

    edge_samples = int(args.get("edge_samples", 9))
    if edge_samples < 3 or edge_samples > 31:
        raise CreosonError("edge_samples must be between 3 and 31.")
    uv_samples = int(args.get("uv_samples", 7))
    if uv_samples < 3 or uv_samples > 25:
        raise CreosonError("uv_samples must be between 3 and 25.")

    payload: dict[str, Any] = {
        "op": "surface_quality_audit",
        "edge_samples": edge_samples,
        "uv_samples": uv_samples,
        "g0_tolerance_mm": float(args.get("g0_tolerance_mm", 0.01)),
        "g1_tolerance_deg": float(args.get("g1_tolerance_deg", 0.5)),
        "g2_tolerance": float(args.get("g2_tolerance", 0.05)),
    }
    for key in ("model", "quilt_id", "surface_ids"):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=False, timeout=90)
    return {
        "model": data.get("model"),
        "scope": data.get("scope"),
        "quilt_id": data.get("quilt_id"),
        "quilt_count": data.get("quilt_count", 0),
        "surface_count": data.get("surface_count", 0),
        "shared_edge_count": data.get("shared_edge_count", 0),
        "edge_samples_per_edge": data.get("edge_samples_per_edge", edge_samples),
        "edge_samples_evaluated": data.get("edge_samples_evaluated", 0),
        "open_edge_count": data.get("open_edge_count", 0),
        "open_edge_ids": data.get("open_edge_ids", []),
        "is_watertight_closed": bool(data.get("is_watertight_closed", False)),
        "g0_tolerance_mm": data.get("g0_tolerance_mm", payload["g0_tolerance_mm"]),
        "max_g0_gap_mm": data.get("max_g0_gap_mm", 0.0),
        "g0_pass": bool(data.get("g0_pass", False)),
        "g1_tolerance_deg": data.get("g1_tolerance_deg", payload["g1_tolerance_deg"]),
        "max_g1_angle_deg": data.get("max_g1_angle_deg", 0.0),
        "g1_pass": bool(data.get("g1_pass", False)),
        "g1_fail_edge_count": data.get("g1_fail_edge_count", 0),
        "g2_tolerance": data.get("g2_tolerance", payload["g2_tolerance"]),
        "max_g2_curvature_jump": data.get("max_g2_curvature_jump", 0.0),
        "g2_pass": bool(data.get("g2_pass", False)),
        "g2_fail_edge_count": data.get("g2_fail_edge_count", 0),
        "worst_edges": data.get("worst_edges", []),
        "uv_samples_evaluated": data.get("uv_samples_evaluated", 0),
        "min_gaussian_curvature": data.get("min_gaussian_curvature", 0.0),
        "max_gaussian_curvature": data.get("max_gaussian_curvature", 0.0),
        "min_mean_curvature": data.get("min_mean_curvature", 0.0),
        "max_mean_curvature": data.get("max_mean_curvature", 0.0),
        "min_curvature_radius_mm": data.get("min_curvature_radius_mm"),
        "critical_surface_id": data.get("critical_surface_id"),
        "critical_point_mm": data.get("critical_point_mm"),
        "solidify_ready": bool(data.get("solidify_ready", False)),
        "thicken_recommended_max_mm": data.get("thicken_recommended_max_mm"),
        "verified": True,
    }


# =========================================================================
#                           MCP Tool Registration
# =========================================================================


def tools(runner: Path | None) -> dict:
    if helper_protocol(runner) < 5 or runner is None:
        return {}

    entries = [
        binding(
            "quilt_trim",
            "Trim a quilt with another quilt, datum plane, or curve (ProTrim).",
            partial(quilt_trim, runner=runner),
            {
                "model": MODEL_PART,
                "target_quilt_id": ENTITY_ID,
                "target_surface_id": ENTITY_ID,
                "trimmer_quilt_id": ENTITY_ID,
                "trimmer_plane_id": ENTITY_ID,
                "datum_name": STRING,
                "trimmer_curve_id": ENTITY_ID,
                "trimmer_feature_id": ENTITY_ID,
                "keep_side": choices("side_one", "side_two", "both"),
                "keep_trimming_surface": BOOLEAN,
                "name": NAME,
            },
            required=(),
            writes=True,
        ),
        binding(
            "surface_offset_copy",
            "Copy (offset_mm=0) or offset surfaces/quilt into a new independent quilt.",
            partial(surface_offset_copy, runner=runner),
            {
                "model": MODEL_PART,
                "mode": choices("copy", "offset"),
                "quilt_id": ENTITY_ID,
                "surface_ids": ID_LIST,
                "offset_mm": NUMBER,
                "flip_direction": BOOLEAN,
                "offset_method": choices("normal_to_surface", "auto_scale"),
                "name": NAME,
            },
            required=("mode",),
            writes=True,
        ),
        binding(
            "surface_extend",
            "Extend open quilt boundary edges by distance_mm or to a reference plane.",
            partial(surface_extend, runner=runner),
            {
                "model": MODEL_PART,
                "quilt_id": ENTITY_ID,
                "edge_ids": ID_LIST,
                "distance_mm": POSITIVE,
                "extend_mode": choices("same", "natural", "tangent", "approx"),
                "to_plane_id": ENTITY_ID,
                "to_datum_name": STRING,
                "flip_direction": BOOLEAN,
                "name": NAME,
            },
            required=(),
            writes=True,
        ),
        binding(
            "surface_round",
            "Round internal non-tangent edges of a quilt with constant radius_mm (ProRound).",
            partial(surface_round, runner=runner),
            {
                "model": MODEL_PART,
                "quilt_id": ENTITY_ID,
                "edge_ids": ID_LIST,
                "radius_mm": POSITIVE,
                "attach_to_quilt": BOOLEAN,
                "curvature_continuous": BOOLEAN,
                "tangent_threshold_deg": {"type": "number", "minimum": 0.0, "maximum": 90.0},
                "name": NAME,
            },
            required=("radius_mm",),
            writes=True,
        ),
        binding(
            "curve_project",
            "Project sketch or datum curve(s) onto a quilt or surfaces.",
            partial(curve_project, runner=runner),
            {
                "model": MODEL_PART,
                "sketch_feature_id": ENTITY_ID,
                "curve_id": ENTITY_ID,
                "curve_ids": ID_LIST,
                "quilt_id": ENTITY_ID,
                "surface_ids": ID_LIST,
                "direction_mode": choices("along_direction", "normal_to_surface"),
                "direction_plane_id": ENTITY_ID,
                "direction_datum_name": STRING,
                "direction_vector": VEC3,
                "flip_direction": BOOLEAN,
                "follow_surface": BOOLEAN,
                "name": NAME,
            },
            required=(),
            writes=True,
        ),
        binding(
            "surface_quality_audit",
            "Audit quilt/surface watertightness, G0/G1/G2 continuity, curvature extrema, and solidify/thicken readiness.",
            partial(surface_quality_audit, runner=runner),
            {
                "model": MODEL_PART,
                "quilt_id": ENTITY_ID,
                "surface_ids": ID_LIST,
                "edge_samples": {"type": "integer", "minimum": 3, "maximum": 31},
                "uv_samples": {"type": "integer", "minimum": 3, "maximum": 25},
                "g0_tolerance_mm": POSITIVE,
                "g1_tolerance_deg": POSITIVE,
                "g2_tolerance": POSITIVE,
            },
            required=(),
            writes=False,
        ),
    ]
    return {entry.tool.name: entry for entry in entries}
