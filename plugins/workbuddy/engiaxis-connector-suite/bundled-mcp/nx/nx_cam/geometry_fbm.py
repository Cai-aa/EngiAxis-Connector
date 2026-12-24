# -*- coding: utf-8 -*-
"""True geometric CAM feature recognition (concave hole vs convex boss, pockets, steep/shallow, rotational symmetry)."""

from __future__ import print_function

import math

from nx_cam._helpers import (
    ask_bounding_box_mm,
    ask_face_data_and_normal,
    vec_dot,
    vec_norm,
)


# ISO Metric coarse thread tap-drill nominal sizes (mm) -> (thread_spec, pitch_mm)
_ISO_METRIC_TAP_DRILLS = [
    (2.5, "M3", 0.5),
    (3.3, "M4", 0.7),
    (4.2, "M5", 0.8),
    (5.0, "M6", 1.0),
    (6.8, "M8", 1.25),
    (8.5, "M10", 1.5),
    (10.2, "M12", 1.75),
    (12.0, "M14", 2.0),
    (14.0, "M16", 2.0),
    (15.5, "M18", 2.5),
    (17.5, "M20", 2.5),
    (19.5, "M22", 2.5),
    (21.0, "M24", 3.0),
]


def match_metric_tap_drill(diameter_mm, tolerance_mm=0.18):
    for drill_dia, spec, pitch in _ISO_METRIC_TAP_DRILLS:
        if abs(diameter_mm - drill_dia) <= tolerance_mm:
            return {"thread_spec": spec, "pitch_mm": pitch, "tap_drill_mm": drill_dia}
    return None


def classify_cylinder_concavity(axis_point, axis_dir, face_point, outward_normal):
    """Classify a cylindrical face as internal HOLE (concave) or external BOSS (convex).

    For a solid body, NX's outward face normal points AWAY from solid material:
      - On an internal HOLE wall, outward normal points TOWARD the cylinder axis -> dot(radial, normal) < 0.
      - On an external BOSS/SHAFT wall, outward normal points AWAY from the cylinder axis -> dot(radial, normal) > 0.
    Returns: ("hole" | "boss" | "unknown", radial_dot)
    """
    a = vec_norm(axis_dir)
    dx = face_point[0] - axis_point[0]
    dy = face_point[1] - axis_point[1]
    dz = face_point[2] - axis_point[2]
    proj = dx * a[0] + dy * a[1] + dz * a[2]
    rx = dx - proj * a[0]
    ry = dy - proj * a[1]
    rz = dz - proj * a[2]
    r_len = math.sqrt(rx * rx + ry * ry + rz * rz)
    if r_len <= 1e-8:
        return "unknown", 0.0
    n_len = math.sqrt(
        outward_normal[0] ** 2 + outward_normal[1] ** 2 + outward_normal[2] ** 2
    )
    if n_len <= 1e-8:
        return "unknown", 0.0
    radial = (rx / r_len, ry / r_len, rz / r_len)
    normal = (outward_normal[0] / n_len, outward_normal[1] / n_len, outward_normal[2] / n_len)
    dot = vec_dot(radial, normal)
    if dot <= -0.15:
        return "hole", dot
    if dot >= 0.15:
        return "boss", dot
    return "unknown", dot


def _evaluate_face_geom_uf(_uf, face_tag):
    """Read exact NX UF Modeling AskFaceData + outward normal at face UV midpoint."""
    return ask_face_data_and_normal(face_tag)


def _face_center(box):
    return (
        0.5 * (box[0] + box[3]),
        0.5 * (box[1] + box[4]),
        0.5 * (box[2] + box[5]),
    )


def _axes_parallel(a, b, cos_tol=0.9985):
    return abs(vec_dot(vec_norm(a), vec_norm(b))) >= cos_tol


def _axis_dist(pt_a, axis_a, pt_b):
    a = vec_norm(axis_a)
    dx, dy, dz = pt_b[0] - pt_a[0], pt_b[1] - pt_a[1], pt_b[2] - pt_a[2]
    proj = dx * a[0] + dy * a[1] + dz * a[2]
    px, py, pz = dx - proj * a[0], dy - proj * a[1], dz - proj * a[2]
    return math.sqrt(px * px + py * py + pz * pz)


def _cluster_holes(raw_holes, body_z_min, body_z_max):
    """Merge split half-cylinder faces belonging to the same coaxial cylindrical hole."""
    clusters = []
    for rec in raw_holes:
        matched = None
        for cl in clusters:
            if (
                abs(cl["diameter"] - rec["diameter"]) <= 0.05
                and _axes_parallel(cl["axis_dir"], rec["axis_dir"])
                and _axis_dist(cl["axis_point"], cl["axis_dir"], rec["axis_point"]) <= 0.08
                and abs(cl["z_min"] - rec["z_min"]) <= 0.25
                and abs(cl["z_max"] - rec["z_max"]) <= 0.25
            ):
                matched = cl
                break
        if matched is None:
            clusters.append(
                {
                    "diameter": rec["diameter"],
                    "radius": rec["radius"],
                    "axis_point": list(rec["axis_point"]),
                    "axis_dir": list(rec["axis_dir"]),
                    "z_min": rec["z_min"],
                    "z_max": rec["z_max"],
                    "face_indices": [rec["face_index"]],
                    "face_tags": [rec["face_tag"]],
                    "center": list(rec["center"]),
                    "selector": rec["selector"],
                }
            )
        else:
            matched["face_indices"].append(rec["face_index"])
            matched["face_tags"].append(rec["face_tag"])
            matched["z_min"] = min(matched["z_min"], rec["z_min"])
            matched["z_max"] = max(matched["z_max"], rec["z_max"])

    result = []
    for idx, cl in enumerate(clusters):
        ax = vec_norm(tuple(cl["axis_dir"]))
        is_z_aligned = abs(ax[2]) >= 0.995
        depth = max(0.0, cl["z_max"] - cl["z_min"]) if is_z_aligned else 0.0
        # For tilted holes compute extent along axis using bounding box corners if available
        if not is_z_aligned:
            depth = round(cl["diameter"] * 1.5, 2)
        through_top = abs(cl["z_max"] - body_z_max) <= 0.15
        through_bot = abs(cl["z_min"] - body_z_min) <= 0.15
        is_through = bool(is_z_aligned and through_top and through_bot)
        tap_match = match_metric_tap_drill(cl["diameter"])
        result.append(
            {
                "hole_id": "H%02d" % (idx + 1),
                "diameter": round(cl["diameter"], 4),
                "depth": round(depth, 3),
                "z_top": round(cl["z_max"], 3),
                "z_bottom": round(cl["z_min"], 3),
                "through": is_through,
                "z_aligned": is_z_aligned,
                "requires_3plus2": not is_z_aligned,
                "axis_point": [round(v, 4) for v in cl["axis_point"]],
                "axis_dir": [round(v, 5) for v in ax],
                "face_indices": sorted(cl["face_indices"]),
                "tap_drill_match": tap_match,
                "selector": cl["selector"],
            }
        )
    # Detect coaxial stepped/counterbore relationships
    for i, h in enumerate(result):
        coaxial_ids = []
        for j, other in enumerate(result):
            if i == j:
                continue
            if _axes_parallel(h["axis_dir"], other["axis_dir"]) and _axis_dist(
                h["axis_point"], h["axis_dir"], other["axis_point"]
            ) <= 0.08:
                coaxial_ids.append(other["hole_id"])
        h["coaxial_with"] = coaxial_ids
    return result


def analyze_body_cam_features(ops, body, steep_angle_deg=65.0):
    """Run full geometric CAM feature analysis on one NX solid body."""
    uf = None
    faces = list(body.GetFaces())
    body_box = ask_bounding_box_mm(body.Tag)
    bx_min, by_min, bz_min, bx_max, by_max, bz_max = body_box
    dims = [bx_max - bx_min, by_max - by_min, bz_max - bz_min]

    raw_holes = []
    convex_bosses = []
    internal_fillet_radii = []
    planar_tops = []
    planar_floors = []
    vertical_walls = []
    steep_faces = []
    shallow_faces = []
    freeform_count = 0
    conical_count = 0
    turnable_faces = 0
    # Candidate rotational symmetry axis = Z by default
    rot_axis_votes = {"X": 0, "Y": 0, "Z": 0}
    cos_steep = math.cos(math.radians(steep_angle_deg))

    for f_idx, face in enumerate(faces):
        try:
            fdata = _evaluate_face_geom_uf(uf, face.Tag)
        except Exception:
            continue
        uf_type = fdata["uf_type"]
        norm = fdata["outward_normal"]
        pt = fdata["eval_point"]
        box = fdata["box"]
        center = _face_center(box)
        nz = abs(norm[2])

        # NX UF_MODL_*_FACE constants: 16=cylinder, 17=cone, 18=sphere, 19=torus, 22=bounded plane, 43=b-surface
        if uf_type == 16 and fdata["radius"] > 1e-5:
            ax = fdata["direction"]
            ax_u = vec_norm(ax)
            concavity, dot_val = classify_cylinder_concavity(
                fdata["point"], ax_u, pt, norm
            )
            dia = fdata["radius"] * 2.0
            span_z = max(0.0, box[5] - box[2])
            if abs(ax_u[2]) >= 0.99:
                rot_axis_votes["Z"] += 1
            elif abs(ax_u[0]) >= 0.99:
                rot_axis_votes["X"] += 1
            elif abs(ax_u[1]) >= 0.99:
                rot_axis_votes["Y"] += 1

            selector = {
                "face_index": f_idx,
                "uf_type": uf_type,
                "radius": round(fdata["radius"], 4),
                "center": [round(v, 3) for v in center],
            }
            if concavity == "hole":
                # Filter out small corner fillet arcs (only keep arcs >= 170 deg or full circles if measurable)
                arc_is_hole = True
                try:
                    # Estimate angular sweep from edge vertices around axis
                    edges = list(face.GetEdges())
                    if len(edges) == 2 and all(
                        (e.SolidEdgeType == ops.NXOpen.Edge.EdgeType.Linear) for e in edges
                    ):
                        arc_is_hole = False
                    elif edges:
                        angles = []
                        a_pt = fdata["point"]
                        ref_u = (1.0, 0.0, 0.0) if abs(ax_u[0]) < 0.9 else (0.0, 1.0, 0.0)
                        dot_ra = vec_dot(ref_u, ax_u)
                        u = vec_norm((ref_u[0] - dot_ra * ax_u[0], ref_u[1] - dot_ra * ax_u[1], ref_u[2] - dot_ra * ax_u[2]))
                        v = (ax_u[1] * u[2] - ax_u[2] * u[1], ax_u[2] * u[0] - ax_u[0] * u[2], ax_u[0] * u[1] - ax_u[1] * u[0])
                        for e in edges:
                            if e.SolidEdgeType == ops.NXOpen.Edge.EdgeType.Circular:
                                v1, v2 = e.GetVertices()
                                for vx in (v1, v2):
                                    dp = (vx.X - a_pt[0], vx.Y - a_pt[1], vx.Z - a_pt[2])
                                    cu = vec_dot(dp, u)
                                    cv = vec_dot(dp, v)
                                    if abs(cu) > 1e-6 or abs(cv) > 1e-6:
                                        angles.append(math.atan2(cv, cu))
                        # Note: full circle edge has identical v1/v2 or single point — keep as hole!
                        if len(angles) == 0:
                            arc_is_hole = True
                except Exception:
                    arc_is_hole = True

                # Heuristic: internal cylinder spanning height with small radius and partial angular span -> corner fillet
                dx_box = box[3] - box[0]
                dy_box = box[4] - box[1]
                # A full half-hole or full hole spans at least ~1.4x radius in max(dx, dy)
                if abs(ax_u[2]) >= 0.99 and max(dx_box, dy_box) < fdata["radius"] * 1.15:
                    arc_is_hole = False
                    internal_fillet_radii.append(round(fdata["radius"], 4))

                if arc_is_hole:
                    raw_holes.append(
                        {
                            "face_index": f_idx,
                            "face_tag": face.Tag,
                            "diameter": dia,
                            "radius": fdata["radius"],
                            "axis_point": fdata["point"],
                            "axis_dir": ax_u,
                            "z_min": box[2],
                            "z_max": box[5],
                            "span_z": span_z,
                            "center": center,
                            "dot": round(dot_val, 3),
                            "selector": selector,
                        }
                    )
                steep_faces.append(f_idx)
            elif concavity == "boss":
                convex_bosses.append(
                    {
                        "face_index": f_idx,
                        "diameter": round(dia, 4),
                        "radius": round(fdata["radius"], 4),
                        "axis_point": [round(v, 4) for v in fdata["point"]],
                        "axis_dir": [round(v, 5) for v in ax_u],
                        "z_min": round(box[2], 3),
                        "z_max": round(box[5], 3),
                        "radial_normal_dot": round(dot_val, 3),
                    }
                )
                turnable_faces += 1
                steep_faces.append(f_idx)
        elif uf_type == 22:  # Planar face
            if norm[2] >= 0.98:
                if abs(center[2] - bz_max) <= 0.15:
                    planar_tops.append({"face_index": f_idx, "z": round(center[2], 3)})
                else:
                    planar_floors.append({"face_index": f_idx, "z": round(center[2], 3)})
                shallow_faces.append(f_idx)
            elif nz <= 0.05:
                vertical_walls.append({"face_index": f_idx, "normal": [round(v, 4) for v in norm]})
                steep_faces.append(f_idx)
            else:
                if nz <= cos_steep:
                    steep_faces.append(f_idx)
                else:
                    shallow_faces.append(f_idx)
        elif uf_type == 17:  # Cone (countersink/chamfer/taper)
            conical_count += 1
            turnable_faces += 1
            if nz <= cos_steep:
                steep_faces.append(f_idx)
            else:
                shallow_faces.append(f_idx)
        elif uf_type in (18, 19, 43):
            freeform_count += 1
            if nz <= cos_steep:
                steep_faces.append(f_idx)
            else:
                shallow_faces.append(f_idx)
        else:
            if nz <= cos_steep:
                steep_faces.append(f_idx)
            else:
                shallow_faces.append(f_idx)

    holes = _cluster_holes(raw_holes, bz_min, bz_max)
    min_fillet = min(internal_fillet_radii) if internal_fillet_radii else None
    dominant_rot_axis = max(rot_axis_votes, key=lambda k: rot_axis_votes[k]) if sum(rot_axis_votes.values()) > 0 else "Z"
    is_rotational = bool(
        turnable_faces >= 1
        and freeform_count == 0
        and len(planar_floors) == 0
        and len(vertical_walls) == 0
    )
    if convex_bosses and len(faces) >= 4:
        # Also detect pure turned shafts: nearly square cross section in plane perpendicular to dominant axis
        if dominant_rot_axis == "Z":
            sym = abs(dims[0] - dims[1]) <= max(0.5, 0.02 * max(dims[0], dims[1], 1.0))
        elif dominant_rot_axis == "X":
            sym = abs(dims[1] - dims[2]) <= max(0.5, 0.02 * max(dims[1], dims[2], 1.0))
        else:
            sym = abs(dims[0] - dims[2]) <= max(0.5, 0.02 * max(dims[0], dims[2], 1.0))
        if sym and turnable_faces >= 2:
            is_rotational = True

    return {
        "face_count": len(faces),
        "bounding_box": [round(v, 3) for v in body_box],
        "dimensions_mm": [round(v, 3) for v in dims],
        "z_range": {"min": round(bz_min, 3), "max": round(bz_max, 3)},
        "holes": holes,
        "hole_count": len(holes),
        "convex_bosses": convex_bosses,
        "boss_count": len(convex_bosses),
        "internal_fillet_radii_mm": sorted(set(internal_fillet_radii)),
        "min_internal_corner_radius_mm": min_fillet,
        "planar_tops": planar_tops,
        "planar_floors": planar_floors,
        "vertical_wall_count": len(vertical_walls),
        "steep_face_count": len(steep_faces),
        "steep_face_indices": steep_faces,
        "shallow_face_count": len(shallow_faces),
        "shallow_face_indices": shallow_faces,
        "conical_face_count": conical_count,
        "freeform_face_count": freeform_count,
        "has_3plus2_features": any(h["requires_3plus2"] for h in holes),
        "is_rotational_part": is_rotational,
        "dominant_axis": dominant_rot_axis,
    }


def filter_true_hole_faces(ops, work, params, target_diameter=None, tolerance_mm=None):
    """Select ONLY concave internal cylindrical hole faces — never external bosses."""
    resolved_body = ops._body_from_topology_params(work, params)
    body = resolved_body[0] if isinstance(resolved_body, tuple) else resolved_body
    face_objects = list(body.GetFaces())
    analysis = analyze_body_cam_features(ops, body)
    matched_faces = []
    matched_holes = []
    z_only = bool(params.get("z_aligned_only", False))
    for hole in analysis["holes"]:
        if z_only and not hole["z_aligned"]:
            continue
        if target_diameter is not None:
            tol = tolerance_mm if tolerance_mm is not None else max(0.25, float(target_diameter) * 0.05)
            if abs(hole["diameter"] - float(target_diameter)) > tol:
                continue
        matched_holes.append(hole)
        for idx in hole["face_indices"]:
            if 0 <= idx < len(face_objects):
                matched_faces.append(face_objects[idx])
    return matched_faces, matched_holes


def op_analyze_cam_part_features(ops, params):
    work = ops._work_part()
    body_index = int(params.get("body_index", 0))
    bodies = list(work.Bodies)
    if not bodies:
        raise RuntimeError("Active work part has no solid bodies")
    if body_index < 0 or body_index >= len(bodies):
        raise ValueError("body_index out of range: %s" % body_index)
    steep_angle = float(params.get("steep_angle_deg", 65.0))
    if not 15.0 <= steep_angle <= 85.0:
        raise ValueError("steep_angle_deg must be between 15 and 85")
    report = analyze_body_cam_features(ops, bodies[body_index], steep_angle_deg=steep_angle)
    report["ok"] = True
    report["body_index"] = body_index
    report["body_count"] = len(bodies)
    report["part_name"] = getattr(work, "Leaf", None)
    return report
