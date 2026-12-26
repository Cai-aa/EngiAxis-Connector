"""Declarative batch feature graph, semantic topology selectors, and world-to-sketch 3D projection for Creo."""

from __future__ import annotations

import copy
import math
import time
from functools import partial
from pathlib import Path
from typing import Any

from . import features_ext_toolkit, modeling_toolkit
from .catalog import BOOLEAN, NUMBER, STRING, binding, choices, schema
from .creoson import CreosonClient, CreosonError
from .skeleton_tools import helper_protocol, request_json

POINT3 = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}

_CARDINAL_FACES: dict[str, tuple[tuple[float, float, float], str]] = {
    "top_face": ((0.0, 0.0, 1.0), "max_z"),
    "bottom_face": ((0.0, 0.0, -1.0), "min_z"),
    "right_face": ((1.0, 0.0, 0.0), "max_x"),
    "left_face": ((-1.0, 0.0, 0.0), "min_x"),
    "back_face": ((0.0, 1.0, 0.0), "max_y"),
    "front_face": ((0.0, -1.0, 0.0), "min_y"),
}

_STEP_OPS = (
    "part_create",
    "datum_plane",
    "sketch",
    "extrude",
    "revolve",
    "hole",
    "tapped_hole",
    "pattern",
    "edge_round",
    "edge_chamfer",
    "shell",
    "draft",
    "rib",
    "mirror",
    "sweep",
    "blend",
    "material_assign",
    "part_save",
    "inspect_summary",
)

_NATIVE_OP_MAP: dict[str, str] = {
    "part_create": "part_create",
    "datum_plane": "datum_plane_offset",
    "sketch": "sketch_create",
    "extrude": "extrude_feature",
    "revolve": "revolve_feature",
    "hole": "hole_feature",
    "tapped_hole": "tapped_hole_feature",
    "pattern": "pattern_feature",
    "edge_round": "edge_round",
    "edge_chamfer": "edge_chamfer",
    "shell": "shell_feature",
    "draft": "draft_feature",
    "rib": "rib_feature",
    "mirror": "mirror_feature",
    "sweep": "sweep_feature",
    "blend": "blend_feature",
    "part_save": "part_save",
}

_MUTATING_OPS = frozenset({
    "part_create", "datum_plane", "sketch", "extrude", "revolve", "hole", "tapped_hole",
    "pattern", "edge_round", "edge_chamfer", "shell", "draft", "rib", "mirror", "sweep", "blend",
})

_SKETCH_OPS = frozenset({"extrude", "revolve", "sketch", "rib", "blend"})


# =========================================================================
#                      3D Vector & Projection Math
# =========================================================================


def _dot3(a: tuple[float, float, float] | list[float], b: tuple[float, float, float] | list[float]) -> float:
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1]) + float(a[2]) * float(b[2])


def _sub3(a: list[float] | tuple[float, float, float], b: list[float] | tuple[float, float, float]) -> tuple[float, float, float]:
    return (float(a[0]) - float(b[0]), float(a[1]) - float(b[1]), float(a[2]) - float(b[2]))


def _add3(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale3(a: tuple[float, float, float], s: float) -> tuple[float, float, float]:
    return (a[0] * s, a[1] * s, a[2] * s)


def _cross3(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm3(v: list[float] | tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    length = math.sqrt(x * x + y * y + z * z)
    if length < 1e-12 or not math.isfinite(length):
        raise CreosonError("3D vector must be finite and non-zero.")
    return (x / length, y / length, z / length)


def _dist3(a: list[float] | tuple[float, float, float], b: list[float] | tuple[float, float, float]) -> float:
    d = _sub3(a, b)
    return math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])


def _project_vec_onto_plane(v: tuple[float, float, float], n: tuple[float, float, float]) -> tuple[float, float, float]:
    d = _dot3(v, n)
    return _norm3((v[0] - d * n[0], v[1] - d * n[1], v[2] - d * n[2]))


def _resolve_world_basis(
    sketch_normal: tuple[float, float, float],
    world_axes: dict[str, Any] | None = None,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Determine orthonormal world 2D axes (w_u, w_v) lying on the sketch plane."""
    if isinstance(world_axes, dict):
        raw_u = world_axes.get("u_axis") or world_axes.get("x_axis")
        raw_v = world_axes.get("v_axis") or world_axes.get("y_axis")
        if raw_u is not None and raw_v is not None:
            wu = _project_vec_onto_plane(_norm3(raw_u), sketch_normal)
            rv = _norm3(raw_v)
            # Orthogonalize rv against sketch_normal and wu
            rv_p = (
                rv[0] - _dot3(rv, sketch_normal) * sketch_normal[0] - _dot3(rv, wu) * wu[0],
                rv[1] - _dot3(rv, sketch_normal) * sketch_normal[1] - _dot3(rv, wu) * wu[1],
                rv[2] - _dot3(rv, sketch_normal) * sketch_normal[2] - _dot3(rv, wu) * wu[2],
            )
            wv = _norm3(rv_p)
            return wu, wv

    ax, ay, az = abs(sketch_normal[0]), abs(sketch_normal[1]), abs(sketch_normal[2])
    if az >= ax and az >= ay:
        # Z-normal plane -> world (X, Y)
        ref_u, ref_v = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    elif ay >= ax and ay >= az:
        # Y-normal plane -> world (X, Z)
        ref_u, ref_v = (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    else:
        # X-normal plane -> world (Y, Z)
        ref_u, ref_v = (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)

    wu = _project_vec_onto_plane(ref_u, sketch_normal)
    rv_p = (
        ref_v[0] - _dot3(ref_v, sketch_normal) * sketch_normal[0] - _dot3(ref_v, wu) * wu[0],
        ref_v[1] - _dot3(ref_v, sketch_normal) * sketch_normal[1] - _dot3(ref_v, wu) * wu[1],
        ref_v[2] - _dot3(ref_v, sketch_normal) * sketch_normal[2] - _dot3(ref_v, wu) * wu[2],
    )
    wv = _norm3(rv_p)
    return wu, wv


class WorldToSketchProjector:
    """Exact affine 3D-plane -> Creo 2D sketch coordinate projector.

    Invariant to PRO_SURF_ORIENT_IN, view_dir, orient_dir, and arbitrary sketch_origin_mm:
    For every projected (u, v) = project_2d(xw, yw),
        sketch_origin + u * sketch_x + v * sketch_y == P_plane_origin + xw * w_u + yw * w_v.
    """

    def __init__(
        self,
        frame: dict[str, Any],
        *,
        world_axes: dict[str, Any] | None = None,
        world_origin_mm: list[float] | tuple[float, float, float] | None = None,
    ) -> None:
        self.origin = tuple(float(c) for c in frame["sketch_origin_mm"])
        self.sx = _norm3(frame["sketch_x_axis"])
        self.sy = _norm3(frame["sketch_y_axis"])
        self.sn = _norm3(frame["sketch_normal"])
        self.wu, self.wv = _resolve_world_basis(self.sn, world_axes)

        w0 = tuple(float(c) for c in world_origin_mm) if world_origin_mm is not None else (0.0, 0.0, 0.0)
        # Project world origin orthogonally onto the sketch plane along sn (sign-invariant in sn)
        offset_n = _dot3(_sub3(self.origin, w0), self.sn)
        self.plane_origin = _add3(w0, _scale3(self.sn, offset_n))

        # 2x2 Jacobian J mapping world 2D deltas (dxw, dyw) -> sketch 2D deltas (du, dv)
        self.j00 = _dot3(self.wu, self.sx)
        self.j01 = _dot3(self.wv, self.sx)
        self.j10 = _dot3(self.wu, self.sy)
        self.j11 = _dot3(self.wv, self.sy)
        self.det = self.j00 * self.j11 - self.j01 * self.j10

    def project_point3(self, p3: list[float] | tuple[float, float, float]) -> list[float]:
        rel = _sub3(p3, self.origin)
        return [round(_dot3(rel, self.sx), 6), round(_dot3(rel, self.sy), 6)]

    def project_2d(self, pt: list[float] | tuple[float, float]) -> list[float]:
        xw, yw = float(pt[0]), float(pt[1])
        p3 = _add3(_add3(self.plane_origin, _scale3(self.wu, xw)), _scale3(self.wv, yw))
        return self.project_point3(p3)

    def project_angle_deg(self, angle_deg: float) -> float:
        rad = math.radians(float(angle_deg))
        dxw, dyw = math.cos(rad), math.sin(rad)
        du = self.j00 * dxw + self.j01 * dyw
        dv = self.j10 * dxw + self.j11 * dyw
        return round(math.degrees(math.atan2(dv, du)), 6)

    def is_axis_aligned(self) -> bool:
        return (
            (abs(self.j00) < 1e-6 and abs(self.j11) < 1e-6)
            or (abs(self.j01) < 1e-6 and abs(self.j10) < 1e-6)
        )

    def transform_section(self, section: dict[str, Any]) -> dict[str, Any]:
        """Transform any Creo 2D section (including multi_loop) from world 2D coords to Creo sketch 2D coords."""
        sec = copy.deepcopy(section)
        kind = sec.get("kind")

        if kind == "multi_loop":
            sec["outer_loop"] = self.transform_section(sec["outer_loop"])
            sec["inner_loops"] = [self.transform_section(loop) for loop in sec["inner_loops"]]
            return sec

        if kind == "rectangle":
            if "corner_a_mm" in sec and "corner_b_mm" in sec:
                x0, y0 = float(sec["corner_a_mm"][0]), float(sec["corner_a_mm"][1])
                x1, y1 = float(sec["corner_b_mm"][0]), float(sec["corner_b_mm"][1])
            else:
                cx, cy = (float(sec["center_mm"][0]), float(sec["center_mm"][1])) if "center_mm" in sec else (0.0, 0.0)
                hw = 0.5 * float(sec["width_mm"])
                hh = 0.5 * float(sec["height_mm"])
                x0, x1 = cx - hw, cx + hw
                y0, y1 = cy - hh, cy + hh
            corners_sk = [
                self.project_2d((x0, y0)),
                self.project_2d((x1, y0)),
                self.project_2d((x1, y1)),
                self.project_2d((x0, y1)),
            ]
            if self.is_axis_aligned():
                us = [p[0] for p in corners_sk]
                vs = [p[1] for p in corners_sk]
                return {
                    "kind": "rectangle",
                    "corner_a_mm": [min(us), min(vs)],
                    "corner_b_mm": [max(us), max(vs)],
                }
            return {"kind": "polygon", "points_mm": corners_sk}

        if kind == "circle":
            center = sec.get("center_mm", [0.0, 0.0])
            sec["center_mm"] = self.project_2d(center)
            return sec

        if kind in ("polygon", "polyline", "spline"):
            sec["points_mm"] = [self.project_2d(p) for p in sec["points_mm"]]
            if kind == "spline":
                if "start_tangent_deg" in sec:
                    sec["start_tangent_deg"] = self.project_angle_deg(sec["start_tangent_deg"])
                if "end_tangent_deg" in sec:
                    sec["end_tangent_deg"] = self.project_angle_deg(sec["end_tangent_deg"])
            return sec

        if kind == "slot":
            if "center_a_mm" in sec and "center_b_mm" in sec:
                sec["center_a_mm"] = self.project_2d(sec["center_a_mm"])
                sec["center_b_mm"] = self.project_2d(sec["center_b_mm"])
                return sec
            center = sec.get("center_mm", [0.0, 0.0])
            angle = float(sec.get("angle_deg", 0.0))
            sec["center_mm"] = self.project_2d(center)
            sec["angle_deg"] = self.project_angle_deg(angle)
            return sec

        if kind == "ellipse":
            center = sec.get("center_mm", [0.0, 0.0])
            sec["center_mm"] = self.project_2d(center)
            angle = float(sec.get("angle_deg", 0.0))
            if "x_radius_mm" in sec and "y_radius_mm" in sec:
                # Convert to major/minor or axis-swapped x/y cleanly
                xr, yr = float(sec["x_radius_mm"]), float(sec["y_radius_mm"])
                sec.pop("x_radius_mm", None)
                sec.pop("y_radius_mm", None)
                sec["major_radius_mm"] = xr
                sec["minor_radius_mm"] = yr
            sec["angle_deg"] = self.project_angle_deg(angle)
            return sec

        if kind == "arc_polyline":
            sec["start_mm"] = self.project_2d(sec["start_mm"])
            new_segs = []
            reflected = self.det < 0.0
            for seg in sec["segments"]:
                s = copy.deepcopy(seg)
                s["end_mm"] = self.project_2d(s["end_mm"])
                if "mid_mm" in s:
                    s["mid_mm"] = self.project_2d(s["mid_mm"])
                if "center_mm" in s:
                    s["center_mm"] = self.project_2d(s["center_mm"])
                if s.get("type") == "arc_center" and reflected:
                    s["clockwise"] = not bool(s.get("clockwise", False))
                if s.get("type") == "arc_tangent" and "tangent_deg" in s:
                    s["tangent_deg"] = self.project_angle_deg(s["tangent_deg"])
                new_segs.append(s)
            sec["segments"] = new_segs
            return sec

        raise CreosonError(f"Unsupported section kind for world projection: {kind}")


def compute_reverse_direction(
    direction_world: list[float] | tuple[float, float, float],
    sketch_normal: list[float] | tuple[float, float, float],
    mode: str,
) -> bool:
    """Resolve extrude reverse_direction from a desired world 3D direction vector and sketch_normal.

    In Creo native modeling:
      - protrusion defaults to +sketch_normal (reverse_direction=False)
      - cut defaults to -sketch_normal (reverse_direction=False)
    """
    dw = _norm3(direction_world)
    sn = _norm3(sketch_normal)
    dot = _dot3(dw, sn)
    if abs(dot) < 1e-3:
        raise CreosonError(
            f"direction_world {list(direction_world)} is nearly perpendicular to sketch_normal {list(sketch_normal)}; "
            "cannot determine extrude direction."
        )
    desired_sign = 1 if dot > 0.0 else -1
    default_sign = 1 if mode == "protrusion" else -1
    return desired_sign != default_sign


# =========================================================================
#                     Semantic Face & Edge Selectors
# =========================================================================


def _is_native_ref_dict(ref: Any) -> bool:
    return isinstance(ref, dict) and "select" not in ref and any(
        k in ref for k in ("datum_name", "surface_id", "feature_id", "edge_id", "axis_id", "axis_name")
    )


def _datum_names_from_snapshot(snapshot: dict[str, Any] | None) -> dict[str, str]:
    if not snapshot:
        return {}
    out: dict[str, str] = {}
    for dp in snapshot.get("datum_planes", []):
        name = dp.get("name")
        if isinstance(name, str) and name:
            out[name.upper()] = name
    return out


def resolve_face_selector(
    selector: Any,
    snapshot: dict[str, Any] | None,
    step_feature_ids: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Resolve a face selector (alias, shorthand, or semantic dict) to a native PLANAR_REF dict."""
    if _is_native_ref_dict(selector):
        return dict(selector)

    step_ids = step_feature_ids or {}
    if isinstance(selector, str):
        key = selector.strip()
        low = key.lower()
        if low in _CARDINAL_FACES:
            normal, rank = _CARDINAL_FACES[low]
            return resolve_face_selector(
                {"select": "face", "surface_type": "plane", "normal": list(normal), "rank": rank},
                snapshot,
                step_ids,
            )
        if key.upper() in ("TOP", "FRONT", "RIGHT"):
            return {"datum_name": key.upper()}
        datum_map = _datum_names_from_snapshot(snapshot)
        if key.upper() in datum_map:
            return {"datum_name": datum_map[key.upper()]}
        # Also allow referencing a step that created a datum_plane by step id
        if key in step_ids:
            return {"feature_id": step_ids[key]}
        return {"datum_name": key}

    if not isinstance(selector, dict):
        raise CreosonError(f"Invalid face selector: {selector!r}")

    if snapshot is None:
        raise CreosonError("Topology snapshot is required to resolve semantic face selector.")

    if "datum_name" in selector:
        return {"datum_name": str(selector["datum_name"])}

    surf_type = str(selector.get("surface_type", "plane")).lower()
    if surf_type == "cylinder":
        candidates = list(snapshot.get("cylindrical_surfaces", []))
    elif surf_type == "all":
        candidates = list(snapshot.get("planar_surfaces", [])) + list(snapshot.get("cylindrical_surfaces", []))
    else:
        candidates = list(snapshot.get("planar_surfaces", []))

    owner_fid = selector.get("owner_feature_id")
    if "from_step" in selector:
        sname = selector["from_step"]
        if sname not in step_ids:
            raise CreosonError(f"Face selector references unknown step '{sname}'.")
        owner_fid = step_ids[sname]
    if owner_fid is not None:
        candidates = [c for c in candidates if c.get("owner_feature_id") == int(owner_fid)]

    if "normal" in selector and selector["normal"] is not None:
        want_n = _norm3(selector["normal"])
        tol = float(selector.get("normal_tol", 0.05))
        filtered = []
        for c in candidates:
            vec = c.get("normal") or c.get("axis")
            if not vec:
                continue
            un = _norm3(vec)
            dot = abs(_dot3(un, want_n)) if c.get("surface_type") == "cylinder" else _dot3(un, want_n)
            if dot >= 1.0 - tol:
                filtered.append(c)
        candidates = filtered

    if "z_min_mm" in selector:
        zmin = float(selector["z_min_mm"])
        candidates = [c for c in candidates if float(c["center_mm"][2]) >= zmin - 1e-4]
    if "z_max_mm" in selector:
        zmax = float(selector["z_max_mm"])
        candidates = [c for c in candidates if float(c["center_mm"][2]) <= zmax + 1e-4]

    if "radius_mm" in selector:
        target_r = float(selector["radius_mm"])
        rtol = float(selector.get("radius_tol_mm", 0.2))
        candidates = [c for c in candidates if "radius_mm" in c and abs(float(c["radius_mm"]) - target_r) <= rtol]

    if not candidates:
        raise CreosonError(f"No model face matched semantic selector {selector!r}.")

    rank = selector.get("rank")
    pt_near = selector.get("point_near_mm")
    if pt_near is not None and (rank is None or rank == "nearest"):
        candidates.sort(key=lambda c: (_dist3(c["center_mm"], pt_near), -float(c.get("area_mm2", 0.0)), int(c["surface_id"])))
    elif rank == "max_z":
        candidates.sort(key=lambda c: (-float(c["center_mm"][2]), -float(c.get("area_mm2", 0.0)), int(c["surface_id"])))
    elif rank == "min_z":
        candidates.sort(key=lambda c: (float(c["center_mm"][2]), -float(c.get("area_mm2", 0.0)), int(c["surface_id"])))
    elif rank == "max_x":
        candidates.sort(key=lambda c: (-float(c["center_mm"][0]), -float(c.get("area_mm2", 0.0)), int(c["surface_id"])))
    elif rank == "min_x":
        candidates.sort(key=lambda c: (float(c["center_mm"][0]), -float(c.get("area_mm2", 0.0)), int(c["surface_id"])))
    elif rank == "max_y":
        candidates.sort(key=lambda c: (-float(c["center_mm"][1]), -float(c.get("area_mm2", 0.0)), int(c["surface_id"])))
    elif rank == "min_y":
        candidates.sort(key=lambda c: (float(c["center_mm"][1]), -float(c.get("area_mm2", 0.0)), int(c["surface_id"])))
    elif rank == "largest_area":
        candidates.sort(key=lambda c: (-float(c.get("area_mm2", 0.0)), int(c["surface_id"])))
    elif rank == "smallest_area":
        candidates.sort(key=lambda c: (float(c.get("area_mm2", 0.0)), int(c["surface_id"])))
    else:
        candidates.sort(key=lambda c: (-float(c.get("area_mm2", 0.0)), int(c["surface_id"])))

    return {"surface_id": int(candidates[0]["surface_id"])}


def _edge_midpoint(edge: dict[str, Any]) -> list[float]:
    if "midpoint_mm" in edge and edge["midpoint_mm"] is not None:
        return [float(c) for c in edge["midpoint_mm"]]
    s = edge["start_mm"]
    e = edge["end_mm"]
    return [0.5 * (float(s[i]) + float(e[i])) for i in range(3)]


def _estimate_edge_radius(edge: dict[str, Any]) -> float | None:
    etype = str(edge.get("edge_type", "")).lower()
    if etype == "circle":
        length = float(edge.get("length_mm", 0.0))
        return length / (2.0 * math.pi) if length > 1e-9 else None
    if etype == "arc" and "midpoint_mm" in edge:
        a = tuple(float(c) for c in edge["start_mm"])
        b = tuple(float(c) for c in edge["midpoint_mm"])
        c = tuple(float(c) for c in edge["end_mm"])
        ab = _sub3(b, a)
        ac = _sub3(c, a)
        bc = _sub3(c, b)
        cross = _cross3(ab, ac)
        area2 = math.sqrt(_dot3(cross, cross))
        if area2 < 1e-9:
            return None
        la = math.sqrt(_dot3(bc, bc))
        lb = math.sqrt(_dot3(ac, ac))
        lc = math.sqrt(_dot3(ab, ab))
        return (la * lb * lc) / (2.0 * area2)
    return None


def _snapshot_bbox(snapshot: dict[str, Any]) -> tuple[list[float], list[float]] | None:
    bmin = [float("inf"), float("inf"), float("inf")]
    bmax = [float("-inf"), float("-inf"), float("-inf")]
    found = False
    for coll in ("planar_surfaces", "cylindrical_surfaces"):
        for s in snapshot.get(coll, []):
            if "bbox_min_mm" in s and "bbox_max_mm" in s:
                for i in range(3):
                    bmin[i] = min(bmin[i], float(s["bbox_min_mm"][i]))
                    bmax[i] = max(bmax[i], float(s["bbox_max_mm"][i]))
                found = True
    if not found:
        for e in snapshot.get("edges", []):
            for key in ("start_mm", "end_mm"):
                if key in e:
                    for i in range(3):
                        bmin[i] = min(bmin[i], float(e[key][i]))
                        bmax[i] = max(bmax[i], float(e[key][i]))
                    found = True
    return (bmin, bmax) if found else None


def resolve_edge_selector(
    selector: Any,
    snapshot: dict[str, Any] | None,
    step_feature_ids: dict[str, int] | None = None,
) -> list[int]:
    """Resolve an edge selector (explicit int list or semantic dict) to a sorted list of edge IDs."""
    if isinstance(selector, list):
        return [int(eid) for eid in selector]
    if not isinstance(selector, dict):
        raise CreosonError(f"Invalid edge selector: {selector!r}")
    if snapshot is None:
        raise CreosonError("Topology snapshot is required to resolve semantic edge selector.")

    step_ids = step_feature_ids or {}
    surf_owner: dict[int, int] = {}
    for coll in ("planar_surfaces", "cylindrical_surfaces"):
        for s in snapshot.get(coll, []):
            surf_owner[int(s["surface_id"])] = int(s.get("owner_feature_id", -1))

    candidates = list(snapshot.get("edges", []))

    from_fid: int | None = selector.get("owner_feature_id")
    if "from_step" in selector:
        sname = selector["from_step"]
        if sname not in step_ids:
            raise CreosonError(f"Edge selector references unknown step '{sname}'.")
        from_fid = step_ids[sname]

    adj_fid: int | None = None
    if "adjacent_to_step" in selector:
        aname = selector["adjacent_to_step"]
        if aname not in step_ids:
            raise CreosonError(f"Edge selector references unknown adjacent_to_step '{aname}'.")
        adj_fid = step_ids[aname]

    if from_fid is not None or adj_fid is not None:
        filtered = []
        for e in candidates:
            owners = {surf_owner.get(int(sid), -1) for sid in e.get("adjacent_surface_ids", [])}
            if from_fid is not None and adj_fid is not None:
                if int(from_fid) in owners and int(adj_fid) in owners:
                    filtered.append(e)
            elif from_fid is not None:
                if int(from_fid) in owners:
                    filtered.append(e)
            elif adj_fid is not None:
                if int(adj_fid) in owners:
                    filtered.append(e)
        candidates = filtered

    if "edge_type" in selector and selector["edge_type"]:
        want_type = str(selector["edge_type"]).lower()
        candidates = [e for e in candidates if str(e.get("edge_type", "")).lower() == want_type]

    if "parallel_to" in selector and selector["parallel_to"] is not None:
        want_dir = _norm3(selector["parallel_to"])
        ptol = float(selector.get("parallel_tol", 0.05))
        filtered = []
        for e in candidates:
            d = _sub3(e["end_mm"], e["start_mm"])
            dlen = math.sqrt(_dot3(d, d))
            if dlen < 1e-6:
                continue
            ud = (d[0] / dlen, d[1] / dlen, d[2] / dlen)
            if abs(_dot3(ud, want_dir)) >= 1.0 - ptol:
                filtered.append(e)
        candidates = filtered

    ztol = float(selector.get("z_tol_mm", 0.2))
    if "at_z_mm" in selector:
        tz = float(selector["at_z_mm"])
        candidates = [
            e for e in candidates
            if abs(float(e["start_mm"][2]) - tz) <= ztol
            and abs(float(e["end_mm"][2]) - tz) <= ztol
            and abs(_edge_midpoint(e)[2] - tz) <= ztol
        ]
    if "z_range_mm" in selector:
        z0, z1 = float(selector["z_range_mm"][0]), float(selector["z_range_mm"][1])
        lo, hi = min(z0, z1), max(z0, z1)
        candidates = [
            e for e in candidates
            if (lo - ztol) <= min(float(e["start_mm"][2]), float(e["end_mm"][2]), _edge_midpoint(e)[2])
            and max(float(e["start_mm"][2]), float(e["end_mm"][2]), _edge_midpoint(e)[2]) <= (hi + ztol)
        ]

    if "radius_mm" in selector:
        target_r = float(selector["radius_mm"])
        rtol = float(selector.get("radius_tol_mm", 0.25))
        filtered = []
        for e in candidates:
            r = _estimate_edge_radius(e)
            if r is not None and abs(r - target_r) <= rtol:
                filtered.append(e)
        candidates = filtered

    if "length_min_mm" in selector:
        lmin = float(selector["length_min_mm"])
        candidates = [e for e in candidates if float(e.get("length_mm", 0.0)) >= lmin - 1e-4]
    if "length_max_mm" in selector:
        lmax = float(selector["length_max_mm"])
        candidates = [e for e in candidates if float(e.get("length_mm", 0.0)) <= lmax + 1e-4]

    bbox_role = selector.get("bbox_role")
    if bbox_role and bbox_role != "all_matching":
        bbox = _snapshot_bbox(snapshot)
        if bbox is not None:
            bmin, bmax = bbox
            btol = float(selector.get("bbox_tol_mm", 0.5))
            if bbox_role == "outer_vertical_corners":
                filtered = []
                for e in candidates:
                    d = _sub3(e["end_mm"], e["start_mm"])
                    dlen = math.sqrt(_dot3(d, d))
                    if dlen < 1e-6 or abs(d[2] / dlen) < 0.95:
                        continue
                    mid = _edge_midpoint(e)
                    on_x = abs(mid[0] - bmin[0]) <= btol or abs(mid[0] - bmax[0]) <= btol
                    on_y = abs(mid[1] - bmin[1]) <= btol or abs(mid[1] - bmax[1]) <= btol
                    if on_x and on_y:
                        filtered.append(e)
                candidates = filtered
            elif bbox_role == "top_perimeter":
                candidates = [
                    e for e in candidates
                    if abs(float(e["start_mm"][2]) - bmax[2]) <= btol
                    and abs(float(e["end_mm"][2]) - bmax[2]) <= btol
                    and (
                        abs(_edge_midpoint(e)[0] - bmin[0]) <= btol
                        or abs(_edge_midpoint(e)[0] - bmax[0]) <= btol
                        or abs(_edge_midpoint(e)[1] - bmin[1]) <= btol
                        or abs(_edge_midpoint(e)[1] - bmax[1]) <= btol
                    )
                ]
            elif bbox_role == "bottom_perimeter":
                candidates = [
                    e for e in candidates
                    if abs(float(e["start_mm"][2]) - bmin[2]) <= btol
                    and abs(float(e["end_mm"][2]) - bmin[2]) <= btol
                    and (
                        abs(_edge_midpoint(e)[0] - bmin[0]) <= btol
                        or abs(_edge_midpoint(e)[0] - bmax[0]) <= btol
                        or abs(_edge_midpoint(e)[1] - bmin[1]) <= btol
                        or abs(_edge_midpoint(e)[1] - bmax[1]) <= btol
                    )
                ]

    if "point_near_mm" in selector and selector["point_near_mm"] is not None:
        pt = selector["point_near_mm"]
        candidates.sort(key=lambda e: (_dist3(_edge_midpoint(e), pt), int(e["edge_id"])))
    else:
        candidates.sort(key=lambda e: int(e["edge_id"]))

    if "limit" in selector and selector["limit"] is not None:
        candidates = candidates[: int(selector["limit"])]

    seen: set[int] = set()
    ids: list[int] = []
    for e in candidates:
        eid = int(e["edge_id"])
        if eid not in seen:
            seen.add(eid)
            ids.append(eid)

    if not ids:
        raise CreosonError(f"No model edges matched semantic selector {selector!r}.")
    return ids


# =========================================================================
#                     Public Tool Implementations
# =========================================================================


def _preview_frame_fallback_from_snapshot(
    client: CreosonClient,
    runner: Path,
    model: str | None,
    sketch_plane: dict[str, Any],
    orient_dir: str,
    view_dir: str,
) -> dict[str, Any]:
    """Protocol v5 fallback when C native preview_sketch_frame (v6) is unavailable."""
    payload: dict[str, Any] = {"op": "inspect_references", "include_edges": False}
    if model:
        payload["model"] = model
    snap = request_json(client, runner, payload, writes=False)
    target = None
    if "datum_name" in sketch_plane:
        want = sketch_plane["datum_name"].upper()
        for dp in snap.get("datum_planes", []):
            if str(dp.get("name", "")).upper() == want:
                target = dp
                break
    elif "surface_id" in sketch_plane:
        sid = int(sketch_plane["surface_id"])
        for coll in ("planar_surfaces", "datum_planes"):
            for item in snap.get(coll, []):
                if int(item.get("surface_id", -1)) == sid:
                    target = item
                    break
            if target:
                break
    if target is None:
        raise CreosonError(f"Could not resolve sketch_plane {sketch_plane!r} for frame preview.")

    sn = _norm3(target["normal"])
    if view_dir == "side_two":
        sn = (-sn[0], -sn[1], -sn[2])
    sx = _norm3(target["e1"]) if "e1" in target else _resolve_world_basis(sn)[0]
    sy = _cross3(sn, sx)
    return {
        "model": snap.get("model", model),
        "sketch_plane_id": int(target.get("surface_id", -1)),
        "sketch_origin_mm": list(target.get("origin_mm", target.get("center_mm", [0.0, 0.0, 0.0]))),
        "sketch_x_axis": list(sx),
        "sketch_y_axis": list(sy),
        "sketch_normal": list(sn),
        "orient_plane_id": -1,
        "orient_dir": orient_dir,
        "view_dir": view_dir,
    }


def preview_sketch_frame(client: CreosonClient, args: dict[str, Any], *, runner: Path) -> dict[str, Any]:
    modeling_toolkit._check_finite(args)
    sp = args["sketch_plane"]
    if isinstance(sp, str):
        sp_ref: dict[str, Any] = {"datum_name": sp}
    elif isinstance(sp, dict):
        sp_ref = dict(sp)
    else:
        raise CreosonError("sketch_plane must be a datum name string or planar reference dict.")

    orient_dir = str(args.get("orient_dir", "right"))
    view_dir = str(args.get("view_dir", "side_one"))
    if helper_protocol(runner) < 6:
        return _preview_frame_fallback_from_snapshot(
            client, runner, args.get("model"), sp_ref, orient_dir, view_dir
        )

    payload: dict[str, Any] = {
        "op": "preview_sketch_frame",
        "sketch_plane": sp_ref,
        "orient_dir": orient_dir,
        "view_dir": view_dir,
    }
    if "model" in args and args["model"]:
        payload["model"] = args["model"]
    if "orient_ref" in args and args["orient_ref"] is not None:
        payload["orient_ref"] = args["orient_ref"]

    data = request_json(client, runner, payload, writes=False)
    return {
        "model": data.get("model", args.get("model")),
        "sketch_plane_id": data.get("sketch_plane_id"),
        "sketch_origin_mm": data["sketch_origin_mm"],
        "sketch_x_axis": data["sketch_x_axis"],
        "sketch_y_axis": data["sketch_y_axis"],
        "sketch_normal": data["sketch_normal"],
        "orient_plane_id": data.get("orient_plane_id"),
        "orient_dir": data.get("orient_dir", orient_dir),
        "view_dir": data.get("view_dir", view_dir),
    }


def resolve_references(client: CreosonClient, args: dict[str, Any], *, runner: Path) -> dict[str, Any]:
    modeling_toolkit._check_finite(args)
    faces_req = args.get("faces") or {}
    edges_req = args.get("edges") or {}
    step_ids = {str(k): int(v) for k, v in (args.get("step_feature_ids") or {}).items()}
    need_cyl = any(
        isinstance(sel, dict) and str(sel.get("surface_type", "")).lower() in ("cylinder", "all")
        for sel in faces_req.values()
    )
    need_edges = bool(edges_req)

    inspect_payload: dict[str, Any] = {
        "op": "inspect_references",
        "include_edges": need_edges,
        "compact": True,
    }
    if args.get("model"):
        inspect_payload["model"] = args["model"]
    if need_cyl:
        inspect_payload["surface_type"] = "all"

    snap = request_json(client, runner, inspect_payload, writes=False)

    resolved_faces: dict[str, dict[str, Any]] = {}
    for alias, sel in faces_req.items():
        resolved_faces[alias] = resolve_face_selector(sel, snap, step_ids)

    resolved_edges: dict[str, list[int]] = {}
    for alias, sel in edges_req.items():
        resolved_edges[alias] = resolve_edge_selector(sel, snap, step_ids)

    result: dict[str, Any] = {
        "model": snap.get("model", args.get("model")),
        "faces": resolved_faces,
        "edges": resolved_edges,
    }
    if args.get("include_summary", True):
        bbox = _snapshot_bbox(snap)
        summary: dict[str, Any] = {
            "volume_mm3": snap.get("volume_mm3"),
            "surface_area_mm2": snap.get("surface_area_mm2"),
            "feature_count": snap.get("feature_count"),
        }
        if bbox is not None:
            bmin, bmax = bbox
            summary["bbox_min_mm"] = [round(v, 4) for v in bmin]
            summary["bbox_max_mm"] = [round(v, 4) for v in bmax]
            summary["bbox_size_mm"] = [round(bmax[i] - bmin[i], 4) for i in range(3)]
        result["summary"] = summary
    return result


# =========================================================================
#                 Feature Graph Orchestration Engine
# =========================================================================


def _step_needs_snapshot(step: dict[str, Any]) -> tuple[bool, bool, bool]:
    """Return (needs_snapshot, needs_edges, needs_cylinders) for a single graph step."""
    needs_snap = False
    needs_edges = False
    needs_cyl = False

    def _check_face(val: Any) -> None:
        nonlocal needs_snap, needs_cyl
        if isinstance(val, dict) and "select" in val:
            needs_snap = True
            if str(val.get("surface_type", "")).lower() in ("cylinder", "all"):
                needs_cyl = True
        elif isinstance(val, str) and val.strip().lower() in _CARDINAL_FACES:
            needs_snap = True

    for key in (
        "sketch_plane", "reference", "placement_surface", "neutral_plane",
        "mirror_plane", "trajectory_plane", "orient_ref", "dim_ref1", "dim_ref2",
    ):
        if key in step:
            _check_face(step[key])

    for key in ("remove_surface_ids", "exclude_surface_ids", "surface_ids"):
        val = step.get(key)
        if isinstance(val, dict) and "select" in val:
            needs_snap = True
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, (str, dict)):
                    needs_snap = True
                    if isinstance(item, dict) and str(item.get("surface_type", "")).lower() in ("cylinder", "all"):
                        needs_cyl = True

    for key in ("edge_ids", "edges"):
        val = step.get(key)
        if isinstance(val, dict) and "select" in val:
            needs_snap = True
            needs_edges = True

    return needs_snap, needs_edges, needs_cyl


def _step_needs_frame_preview(step: dict[str, Any]) -> bool:
    op = str(step.get("op") or step.get("kind") or "")
    if op not in _SKETCH_OPS:
        return False
    return str(step.get("section_frame", "sketch")).lower() == "world" or ("direction_world" in step and step["direction_world"] is not None)


def _normalize_step_op(step: dict[str, Any], index: int) -> str:
    raw = step.get("op") or step.get("kind")
    if not isinstance(raw, str) or raw not in _STEP_OPS:
        raise CreosonError(
            f"Step {index} has invalid op '{raw}'. Supported ops: {', '.join(_STEP_OPS)}."
        )
    return raw


def _prepare_native_step_payload(
    step: dict[str, Any],
    op: str,
    *,
    current_model: str | None,
    snapshot: dict[str, Any] | None,
    step_feature_ids: dict[str, int],
    client: CreosonClient,
    runner: Path,
) -> dict[str, Any]:
    """Resolve semantic references, world->sketch projections, and direction_world into a native C payload."""
    args = {k: v for k, v in step.items() if k not in ("op", "kind", "id", "section_frame", "direction_world", "world_axes", "world_origin_mm", "target_step", "target_steps")}

    if op == "part_create":
        return {"op": "part_create", **args}

    if not current_model:
        raise CreosonError(f"Step '{step.get('id', op)}' requires an active model (set top-level 'model' or include a 'part_create' step first).")
    args.setdefault("model", current_model)

    # Resolve step-id references (e.g. target_step for pattern/mirror)
    if "target_step" in step and "feature_id" not in args and op == "pattern":
        tname = step["target_step"]
        if tname not in step_feature_ids:
            raise CreosonError(f"Pattern step references unknown target_step '{tname}'.")
        args["feature_id"] = step_feature_ids[tname]
    if "target_steps" in step and "feature_ids" not in args and op == "mirror":
        fids = []
        for tname in step["target_steps"]:
            if tname not in step_feature_ids:
                raise CreosonError(f"Mirror step references unknown target_step '{tname}'.")
            fids.append(step_feature_ids[tname])
        args["feature_ids"] = fids

    # Resolve planar/face references
    for ref_key in (
        "sketch_plane", "reference", "placement_surface", "neutral_plane",
        "mirror_plane", "trajectory_plane", "orient_ref", "dim_ref1", "dim_ref2",
    ):
        if ref_key in args and args[ref_key] is not None:
            args[ref_key] = resolve_face_selector(args[ref_key], snapshot, step_feature_ids)

    # Resolve surface ID lists (shell / draft)
    for s_key in ("remove_surface_ids", "exclude_surface_ids", "surface_ids"):
        if s_key in args and args[s_key] is not None:
            raw_val = args[s_key]
            if isinstance(raw_val, dict):
                resolved = resolve_face_selector(raw_val, snapshot, step_feature_ids)
                args[s_key] = [int(resolved["surface_id"])]
            elif isinstance(raw_val, list):
                out_ids = []
                for item in raw_val:
                    if isinstance(item, int):
                        out_ids.append(item)
                    else:
                        resolved = resolve_face_selector(item, snapshot, step_feature_ids)
                        out_ids.append(int(resolved["surface_id"]))
                args[s_key] = out_ids

    # Resolve edge selectors (edge_round / edge_chamfer)
    if "edges" in args and "edge_ids" not in args:
        args["edge_ids"] = args.pop("edges")
    if "edge_ids" in args and args["edge_ids"] is not None:
        args["edge_ids"] = resolve_edge_selector(args["edge_ids"], snapshot, step_feature_ids)

    # Normalize tapped_hole thread_size to Creo ISO.hol FASTENER_ID
    if op == "tapped_hole" and "thread_size" in args:
        hol_id, _, _, _ = features_ext_toolkit.normalize_metric_thread_size(str(args["thread_size"]))
        args["thread_size"] = hol_id

    # World-coordinate 3D->2D sketch projection and direction_world alignment
    section_frame = str(step.get("section_frame", "sketch")).lower()
    direction_world = step.get("direction_world")
    if section_frame == "world" or direction_world is not None:
        if "sketch_plane" not in args:
            raise CreosonError(f"Step '{step.get('id', op)}' uses section_frame='world' or direction_world without sketch_plane.")
        frame_req: dict[str, Any] = {
            "model": args["model"],
            "sketch_plane": args["sketch_plane"],
            "orient_dir": args.get("orient_dir", "right"),
            "view_dir": args.get("view_dir", "side_one"),
        }
        if "orient_ref" in args:
            frame_req["orient_ref"] = args["orient_ref"]
        frame = preview_sketch_frame(client, frame_req, runner=runner)

        if section_frame == "world":
            projector = WorldToSketchProjector(
                frame,
                world_axes=step.get("world_axes"),
                world_origin_mm=step.get("world_origin_mm"),
            )
            if "section" in args and isinstance(args["section"], dict):
                args["section"] = projector.transform_section(args["section"])
            if "sections" in args and isinstance(args["sections"], list):
                transformed_sections = []
                for entry in args["sections"]:
                    e_copy = dict(entry)
                    e_copy["section"] = projector.transform_section(entry["section"])
                    transformed_sections.append(e_copy)
                args["sections"] = transformed_sections
            if "axis_2d" in args and isinstance(args["axis_2d"], dict):
                args["axis_2d"] = {
                    "start_mm": projector.project_2d(args["axis_2d"]["start_mm"]),
                    "end_mm": projector.project_2d(args["axis_2d"]["end_mm"]),
                }

        if direction_world is not None and op == "extrude":
            mode = str(args.get("mode", "protrusion"))
            args["reverse_direction"] = compute_reverse_direction(
                direction_world, frame["sketch_normal"], mode
            )

    # Pre-validate sections before sending to C
    if "section" in args and isinstance(args["section"], dict):
        allow_open = op in ("rib", "sketch")
        features_ext_toolkit.validate_section(args["section"], allow_open=allow_open)

    native_op = _NATIVE_OP_MAP[op]
    return {"op": native_op, **args}


def _execute_material_assign(client: CreosonClient, step: dict[str, Any], current_model: str) -> dict[str, Any]:
    material = step.get("material")
    if not isinstance(material, str) or not material.strip():
        raise CreosonError("material_assign step requires a non-empty 'material' string.")
    mat_dir = step.get("material_dir")
    if mat_dir:
        client.call("file", "load_material_file", {"file": current_model, "material": material, "dirname": mat_dir}, write=True)
    client.call("file", "set_cur_material", {"file": current_model, "material": material}, write=True)
    return {"model": current_model, "material": material, "assigned": True}


def _collect_summary(client: CreosonClient, runner: Path, model: str) -> dict[str, Any]:
    snap = request_json(
        client,
        runner,
        {"op": "inspect_references", "model": model, "include_edges": False, "compact": True},
        writes=False,
    )
    summary: dict[str, Any] = {
        "model": snap.get("model", model),
        "has_solid": snap.get("has_solid"),
        "volume_mm3": snap.get("volume_mm3"),
        "surface_area_mm2": snap.get("surface_area_mm2"),
        "feature_count": snap.get("feature_count"),
        "total_solid_surfaces": snap.get("total_solid_surfaces"),
    }
    bbox = _snapshot_bbox(snap)
    if bbox is not None:
        bmin, bmax = bbox
        summary["bbox_min_mm"] = [round(v, 4) for v in bmin]
        summary["bbox_max_mm"] = [round(v, 4) for v in bmax]
        summary["bbox_size_mm"] = [round(bmax[i] - bmin[i], 4) for i in range(3)]
    return summary


def execute_feature_graph(client: CreosonClient, args: dict[str, Any], *, runner: Path) -> dict[str, Any]:
    """Execute an ordered parametric Creo feature graph in a single MCP tool call."""
    modeling_toolkit._check_finite(args)
    steps = args["steps"]
    if not isinstance(steps, list) or not steps:
        raise CreosonError("creo_execute_feature_graph requires a non-empty 'steps' array.")

    t0 = time.perf_counter()
    protocol = helper_protocol(runner)
    final_repaint = bool(args.get("final_repaint", True))
    final_summary = bool(args.get("final_summary", True))
    use_batch = bool(args.get("use_batch", True)) and protocol >= 6

    current_model: str | None = args.get("model")
    step_feature_ids: dict[str, int] = {}
    step_results: list[dict[str, Any]] = []
    datums: dict[str, int] | None = None
    snapshot: dict[str, Any] | None = None
    snapshot_has_edges = False
    snapshot_has_cyl = False

    def _ensure_snapshot(need_edges: bool, need_cyl: bool) -> dict[str, Any]:
        nonlocal snapshot, snapshot_has_edges, snapshot_has_cyl
        if (
            snapshot is not None
            and (not need_edges or snapshot_has_edges)
            and (not need_cyl or snapshot_has_cyl)
        ):
            return snapshot
        if not current_model:
            raise CreosonError("Cannot resolve semantic topology before a model is created or specified.")
        req_payload: dict[str, Any] = {
            "op": "inspect_references",
            "model": current_model,
            "include_edges": need_edges,
            "compact": True,
            "skip_massprops": True,
        }
        if need_cyl:
            req_payload["surface_type"] = "all"
        snapshot = request_json(client, runner, req_payload, writes=False)
        snapshot_has_edges = need_edges
        snapshot_has_cyl = need_cyl
        return snapshot

    def _can_batch_step(st_obj: dict[str, Any], st_op: str, run_has_mutated: bool) -> bool:
        if st_op not in _NATIVE_OP_MAP:
            return False
        if st_op == "part_create":
            # part_create defines current_model for subsequent steps
            return False
        if "target_step" in st_obj or "target_steps" in st_obj:
            t_refs = ([st_obj["target_step"]] if "target_step" in st_obj else []) + list(st_obj.get("target_steps", []))
            if any(t not in step_feature_ids for t in t_refs):
                return False
        needs_snap, _, _ = _step_needs_snapshot(st_obj)
        if run_has_mutated and (needs_snap or _step_needs_frame_preview(st_obj)):
            return False
        return True

    idx = 0
    total_steps = len(steps)
    while idx < total_steps:
        step = steps[idx]
        if not isinstance(step, dict):
            raise CreosonError(f"Step {idx} must be an object.")
        op = _normalize_step_op(step, idx)
        step_id = str(step.get("id") or f"step_{idx}")
        step_t0 = time.perf_counter()

        try:
            # Handle non-native steps
            if op == "material_assign":
                if not current_model:
                    raise CreosonError("material_assign requires an active model.")
                res = _execute_material_assign(client, step, current_model)
                step_results.append({
                    "index": idx, "id": step_id, "op": op,
                    "elapsed_ms": round((time.perf_counter() - step_t0) * 1000.0, 2),
                    **res,
                })
                idx += 1
                continue

            if op == "inspect_summary":
                if not current_model:
                    raise CreosonError("inspect_summary requires an active model.")
                summary_data = _collect_summary(client, runner, current_model)
                step_results.append({
                    "index": idx, "id": step_id, "op": op,
                    "elapsed_ms": round((time.perf_counter() - step_t0) * 1000.0, 2),
                    **summary_data,
                })
                idx += 1
                continue

            # Try batching contiguous independent native steps when protocol >= 6
            if use_batch and _can_batch_step(step, op, False):
                batch_indices: list[int] = []
                batch_ops: list[tuple[int, str, str, dict[str, Any]]] = []
                run_mutated = False
                j = idx
                while j < total_steps:
                    cand = steps[j]
                    if not isinstance(cand, dict):
                        break
                    cand_op = _normalize_step_op(cand, j)
                    if not _can_batch_step(cand, cand_op, run_mutated):
                        break
                    needs_snap, needs_edges, needs_cyl = _step_needs_snapshot(cand)
                    snap = _ensure_snapshot(needs_edges, needs_cyl) if needs_snap else None
                    payload = _prepare_native_step_payload(
                        cand,
                        cand_op,
                        current_model=current_model,
                        snapshot=snap,
                        step_feature_ids=step_feature_ids,
                        client=client,
                        runner=runner,
                    )
                    batch_indices.append(j)
                    batch_ops.append((j, str(cand.get("id") or f"step_{j}"), cand_op, payload))
                    if cand_op in _MUTATING_OPS:
                        run_mutated = True
                    j += 1

                if len(batch_ops) >= 2:
                    is_final_batch = (j == total_steps)
                    batch_payload: dict[str, Any] = {
                        "op": "execute_batch",
                        "ops": [p for _, _, _, p in batch_ops],
                        "final_repaint": is_final_batch and final_repaint,
                        "final_massprops": is_final_batch and final_summary,
                    }
                    if current_model:
                        batch_payload["model"] = current_model
                    try:
                        batch_reply = request_json(client, runner, batch_payload, writes=True, timeout=180)
                    except CreosonError as batch_err:
                        rel_idx = batch_err.details.get("failed_step_index")
                        if isinstance(rel_idx, int) and 0 <= rel_idx < len(batch_ops):
                            b_idx, b_id, b_op, _ = batch_ops[rel_idx]
                            sub_done = batch_err.details.get("completed_steps") or []
                            for k in range(min(rel_idx, len(sub_done))):
                                s_idx, s_id, s_op, _ = batch_ops[k]
                                sub_r = sub_done[k] if isinstance(sub_done[k], dict) else {}
                                e: dict[str, Any] = {"index": s_idx, "id": s_id, "op": s_op}
                                if "feature_id" in sub_r:
                                    fid = int(sub_r["feature_id"])
                                    e["feature_id"] = fid
                                    step_feature_ids[s_id] = fid
                                step_results.append(e)
                            details = dict(batch_err.details)
                            details["failed_step_index"] = b_idx
                            details["failed_step_id"] = b_id
                            details["failed_op"] = b_op
                            details["completed_steps"] = step_results
                            details["feature_ids"] = step_feature_ids
                            raise CreosonError(
                                f"Feature graph failed at step {b_idx} ('{b_id}', op='{b_op}'): {batch_err}",
                                **details,
                            ) from batch_err
                        raise
                    raw_results = batch_reply.get("results", [])
                    batch_elapsed_ms = round((time.perf_counter() - step_t0) * 1000.0, 2)
                    for k, (b_idx, b_id, b_op, _) in enumerate(batch_ops):
                        sub_res = raw_results[k] if k < len(raw_results) and isinstance(raw_results[k], dict) else {}
                        entry: dict[str, Any] = {
                            "index": b_idx, "id": b_id, "op": b_op,
                            "batched": True, "batch_elapsed_ms": batch_elapsed_ms,
                        }
                        if "feature_id" in sub_res:
                            fid = int(sub_res["feature_id"])
                            entry["feature_id"] = fid
                            step_feature_ids[b_id] = fid
                        for extra_k in ("surface_id", "feature_status", "saved", "member_count"):
                            if extra_k in sub_res:
                                entry[extra_k] = sub_res[extra_k]
                        step_results.append(entry)
                    if run_mutated:
                        snapshot = None
                        snapshot_has_edges = False
                        snapshot_has_cyl = False
                    idx = j
                    continue

            # Single-step execution over persistent serve daemon
            needs_snap, needs_edges, needs_cyl = _step_needs_snapshot(step)
            snap = _ensure_snapshot(needs_edges, needs_cyl) if needs_snap else None
            payload = _prepare_native_step_payload(
                step,
                op,
                current_model=current_model,
                snapshot=snap,
                step_feature_ids=step_feature_ids,
                client=client,
                runner=runner,
            )

            is_last = (idx == total_steps - 1)
            if protocol >= 6 and op != "part_create" and op != "part_save":
                payload.setdefault("defer_repaint", not (is_last and final_repaint))
                payload.setdefault("skip_massprops", not (is_last and final_summary))

            reply = request_json(client, runner, payload, writes=True, timeout=120)

            entry = {
                "index": idx,
                "id": step_id,
                "op": op,
                "elapsed_ms": round((time.perf_counter() - step_t0) * 1000.0, 2),
            }
            if op == "part_create":
                current_model = str(reply["model"])
                entry["model"] = current_model
                if isinstance(reply.get("datums"), dict):
                    datums = dict(reply["datums"])
                    entry["datums"] = datums
            if "feature_id" in reply:
                fid = int(reply["feature_id"])
                entry["feature_id"] = fid
                step_feature_ids[step_id] = fid
            for extra_k in ("surface_id", "feature_status", "saved", "member_count"):
                if extra_k in reply:
                    entry[extra_k] = reply[extra_k]
            step_results.append(entry)

            if op in _MUTATING_OPS:
                snapshot = None
                snapshot_has_edges = False
                snapshot_has_cyl = False
            idx += 1

        except CreosonError as error:
            failed_details = dict(error.details)
            failed_details.setdefault("failed_step_index", idx)
            failed_details["failed_step_id"] = step_id
            failed_details["failed_op"] = op
            failed_details["completed_steps"] = step_results
            failed_details["feature_ids"] = step_feature_ids
            raise CreosonError(
                f"Feature graph failed at step {idx} ('{step_id}', op='{op}'): {error}",
                **failed_details,
            ) from error

    result: dict[str, Any] = {
        "ok": True,
        "model": current_model,
        "step_count": len(step_results),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "feature_ids": step_feature_ids,
        "steps": step_results,
        "verified": True,
    }
    if datums is not None:
        result["datums"] = datums
    if final_summary and current_model:
        result["summary"] = _collect_summary(client, runner, current_model)
    return result


# =========================================================================
#                         Tool Registration
# =========================================================================


def tools(runner: Path | None) -> dict:
    if helper_protocol(runner) < 5:
        return {}

    flex_plane = {"type": ["string", "object"]}
    step_schema = {
        "type": "object",
        "properties": {
            "id": STRING,
            "op": choices(*_STEP_OPS),
            "kind": choices(*_STEP_OPS),
            "section_frame": choices("sketch", "world"),
            "direction_world": {"type": "array", "items": {"type": "number"}},
        },
    }

    entries = (
        binding(
            "execute_feature_graph",
            "Execute a multi-feature Creo graph in one call (semantic selectors, world projection, direction_world, batch).",
            partial(execute_feature_graph, runner=runner),
            {
                "model": STRING,
                "steps": {"type": "array", "items": step_schema},
                "final_repaint": BOOLEAN,
                "final_summary": BOOLEAN,
                "use_batch": BOOLEAN,
            },
            required=("steps",),
            writes=True,
        ),
        binding(
            "preview_sketch_frame",
            "Evaluate a planar reference's exact Creo 2D sketch frame.",
            partial(preview_sketch_frame, runner=runner),
            {
                "model": STRING,
                "sketch_plane": flex_plane,
                "orient_ref": flex_plane,
                "orient_dir": choices("right", "left", "up", "down"),
                "view_dir": choices("side_one", "side_two"),
            },
            required=("sketch_plane",),
            writes=False,
        ),
        binding(
            "resolve_references",
            "Resolve semantic face/edge selectors to integer surface_id/edge_ids.",
            partial(resolve_references, runner=runner),
            {
                "model": STRING,
                "faces": {"type": "object"},
                "edges": {"type": "object"},
                "step_feature_ids": {"type": "object", "additionalProperties": {"type": "integer"}},
                "include_summary": BOOLEAN,
            },
            required=(),
            writes=False,
        ),
    )
    return {entry.tool.name: entry for entry in entries}
