# -*- coding: utf-8 -*-
"""Verified NX 2412 Hole Making operations (spot, drill, peck, tap, bore, ream, chamfer, thread mill, hole mill)."""

from __future__ import print_function

from nx_cam._helpers import (
    get_uf_session,
    non_negative_number,
    normalize_token,
    positive_number,
    resolve_template,
    safe_destroy,
    safe_nx_name,
    set_scalar_checked,
)
from nx_cam.geometry_fbm import filter_true_hole_faces
from nx_cam.material_db import recommend_cutting_parameters


_HOLE_OP_TEMPLATES = {
    "spot_drilling": [("hole_making", "SPOT_DRILLING")],
    "drilling": [("hole_making", "DRILLING")],
    "peck_drilling": [("hole_making", "DEEP_HOLE_DRILLING"), ("hole_making", "DRILLING")],
    "sequential_drilling": [("hole_making", "SEQUENTIAL_DRILLING"), ("hole_making", "DEEP_HOLE_DRILLING")],
    "spot_facing": [("hole_making", "SPOT_FACING")],
    "hole_milling": [("hole_making", "HOLE_MILLING")],
    "boss_milling": [("hole_making", "BOSS_MILLING")],
    "countersinking": [("hole_making", "COUNTERSINKING")],
    "counterboring": [("hole_making", "COUNTERBORING")],
    "back_countersinking": [("hole_making", "BACK_COUNTER_SINKING")],
    "chamfer_hole": [("hole_making", "HOLE_CHAMFER_MILLING")],
    "radial_groove_milling": [("hole_making", "RADIAL_GROOVE_MILLING")],
    "boring_reaming": [("hole_making", "BORING_REAMING")],
    "boring": [("hole_making", "BORING_REAMING")],
    "reaming": [("hole_making", "BORING_REAMING")],
    "tapping": [("hole_making", "TAPPING")],
    "thread_milling": [("hole_making", "THREAD_MILLING")],
    "boss_thread_milling": [("hole_making", "BOSS_THREAD_MILLING")],
}

_HOLE_ALIASES = {
    "spot_drill": "spot_drilling",
    "drill": "drilling",
    "deep_hole_drilling": "peck_drilling",
    "peck_drill": "peck_drilling",
    "tap": "tapping",
    "rigid_tap": "tapping",
    "hole_chamfer_milling": "chamfer_hole",
    "thread_mill": "thread_milling",
    "hole_mill": "hole_milling",
}


def normalize_hole_op_type(raw):
    tok = normalize_token(raw, "drilling")
    tok = _HOLE_ALIASES.get(tok, tok)
    if tok not in _HOLE_OP_TEMPLATES:
        raise ValueError(
            "Unsupported hole operation_type %r. Valid types: %s"
            % (raw, ", ".join(sorted(_HOLE_OP_TEMPLATES.keys())))
        )
    return tok


def _assign_hole_features(ops, builder, hole_faces):
    """Bind concave internal cylindrical hole faces via NX 2412 HoleDrillingBuilder.GetFeatureGeometry()."""
    if not hole_faces:
        return {"target": "none", "objects_added": 0}
    if hasattr(builder, "GetFeatureGeometry"):
        try:
            fg = builder.GetFeatureGeometry()
            if fg is not None:
                if hasattr(fg, "AddFeatures"):
                    fg.AddFeatures(hole_faces)
                    return {"target": "FeatureGeometry.AddFeatures", "objects_added": len(hole_faces)}
                if hasattr(fg, "CreateGeometrySet") and hasattr(fg, "GeometryList"):
                    gset = fg.CreateGeometrySet()
                    if hasattr(gset, "Selection"):
                        gset.Selection.Add(hole_faces)
                    fg.GeometryList.Append(gset)
                    return {"target": "FeatureGeometry.GeometryList", "objects_added": len(hole_faces)}
        except Exception as exc:
            # Try fallback below, keep error detail if nothing succeeds
            err_detail = str(exc)
        else:
            err_detail = None
    else:
        err_detail = None

    for prop in ("HoleGeometry", "CutAreaGeometry", "PartGeometry"):
        if hasattr(builder, prop):
            try:
                res = ops._cam_append_geometry(builder, prop, hole_faces)
                if res is not None:
                    res["target"] = prop
                    return res
            except Exception as exc:
                err_detail = str(exc)
    return {"target": "unassigned", "objects_added": 0, "warning": err_detail}


def op_create_cam_hole_operation(ops, params):
    """Create & configure an NX 2412 Hole Making operation using true concave-hole filtering."""
    cam = ops._cam_module()
    session = ops.NXOpen.Session.GetSession()
    setup = ops._cam_setup()
    work = ops._work_part()

    op_type = normalize_hole_op_type(params.get("operation_type", "drilling"))
    if op_type == "drilling" and params.get("peck_depth") is not None:
        op_type = "peck_drilling"
    name = safe_nx_name(ops, "name", params.get("name", "MCP_%s" % op_type.upper()))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T04_DRILL"))

    eff_params = dict(params)
    mat_rec = None
    if params.get("material"):
        t_dia = 8.0
        try:
            t_obj = setup.CAMGroupCollection.FindObject(tool_name)
            t_dia = float(get_uf_session().Param.AskDoubleValue(t_obj.Tag, 1000))
        except Exception:
            if params.get("hole_diameter") is not None:
                t_dia = float(params["hole_diameter"])
        mat_rec = recommend_cutting_parameters(
            material=params["material"],
            operation_category=op_type,
            tool_diameter=t_dia,
            flute_count=int(params.get("flute_count", 2)),
            tool_material=params.get("tool_material", "coated_carbide"),
            max_spindle_rpm=params.get("max_spindle_rpm", 12000.0),
            pitch_mm=params.get("pitch_mm"),
        )
        for key in ("spindle_rpm", "cut_feed", "peck_depth"):
            if eff_params.get(key) is None and mat_rec.get(key) is not None:
                eff_params[key] = mat_rec[key]

    template_type, template_subtype = resolve_template(
        session, cam, "Operation", _HOLE_OP_TEMPLATES[op_type]
    )
    created_res = ops._op_create_cam_operation(
        {
            "name": name,
            "template_type": template_type,
            "template_subtype": template_subtype,
            "program_name": eff_params.get("program_name", "MCP_PROGRAM"),
            "method_name": eff_params.get("method_name", "MCP_METHOD"),
            "tool_name": tool_name,
            "geometry_name": eff_params.get("geometry_name", "MCP_WORKPIECE"),
            "allow_template_parents": bool(eff_params.get("allow_template_parents", False)),
        }
    )

    op = ops._cam_find_operation(setup, name)
    builder = setup.CAMOperationCollection.CreateBuilder(op)
    warnings = []
    applied = {}
    assignments = {}
    matched_holes = []
    validation = True
    feeds = {}

    if builder is not None:
        try:
            hole_faces = []
            if eff_params.get("hole_face_selectors"):
                hole_faces = ops._cam_face_objects(work, eff_params, eff_params["hole_face_selectors"])
            elif bool(eff_params.get("auto_detect_holes", True)):
                target_dia = eff_params.get("hole_diameter")
                if target_dia is not None:
                    target_dia = positive_number("hole_diameter", target_dia)
                hole_faces, matched_holes = filter_true_hole_faces(
                    ops, work, eff_params, target_diameter=target_dia
                )
            if hole_faces:
                assignments["holes"] = _assign_hole_features(ops, builder, hole_faces)
            else:
                warnings.append("No matching internal concave hole faces found (convex bosses are intentionally excluded)")

            # Verified NX 2412 HoleDrillingBuilder.CycleTable parameters
            cycle = getattr(builder, "CycleTable", None)
            if cycle is not None:
                if eff_params.get("peck_depth") is not None:
                    pv = positive_number("peck_depth", eff_params["peck_depth"])
                    m, w = set_scalar_checked(cycle, ("AxialStepover",), pv)
                    if m:
                        applied["peck_depth"] = pv
                    elif w:
                        warnings.append(w)
                if eff_params.get("dwell_seconds") is not None:
                    dv = non_negative_number("dwell_seconds", eff_params["dwell_seconds"])
                    m, w = set_scalar_checked(cycle, ("DwellValue", "DwellFinalValue"), dv)
                    if m:
                        applied["dwell_seconds"] = dv
                if eff_params.get("step_clearance_mm") is not None:
                    sc = non_negative_number("step_clearance_mm", eff_params["step_clearance_mm"])
                    m, _w = set_scalar_checked(cycle, ("StepClearance",), sc)
                    if m:
                        applied["step_clearance_mm"] = sc

            # Depth / clearance
            if eff_params.get("total_depth") is not None:
                td = positive_number("total_depth", eff_params["total_depth"])
                m, w = set_scalar_checked(builder, ("HoleDepth", "PredefinedDepth"), td)
                if m:
                    applied["total_depth"] = td
                elif w:
                    warnings.append(w)
            if eff_params.get("safe_clearance") is not None:
                sc_v = non_negative_number("safe_clearance", eff_params["safe_clearance"])
                m, _w = set_scalar_checked(builder, ("SafeClearance", "RetractDistance"), sc_v)
                if m:
                    applied["safe_clearance"] = sc_v

            # Rigid tap: enforce feed == spindle_rpm * pitch_mm when pitch provided
            if op_type == "tapping" and eff_params.get("pitch_mm") is not None and eff_params.get("spindle_rpm") is not None:
                pitch = positive_number("pitch_mm", eff_params["pitch_mm"])
                eff_params["cut_feed"] = round(float(eff_params["spindle_rpm"]) * pitch, 2)
                applied["pitch_mm"] = pitch

            feeds = ops._cam_configure_feeds(cam, builder, eff_params)
            validation = bool(builder.Validate())
            builder.Commit()
        finally:
            safe_destroy(builder)
    else:
        warnings.append("CreateBuilder returned None for %s/%s" % (template_type, template_subtype))

    gen_report = None
    if bool(eff_params.get("generate_toolpath", False)):
        gen_report = ops._op_generate_cam_toolpath(
            {"operation_names": [name], "backend": str(eff_params.get("backend", "auto"))}
        )

    op_rec = ops._cam_object_record(setup, op)
    return {
        "ok": validation and (gen_report is None or bool(gen_report.get("ok"))),
        "name": name,
        "operation_type": op_type,
        "resolved_template_type": template_type,
        "resolved_template_subtype": template_subtype,
        "parents": created_res["parents"],
        "detected_hole_count": len(matched_holes),
        "detected_holes": matched_holes,
        "assignments": assignments,
        "parameters": applied,
        "feeds": feeds,
        "material_recommendation": mat_rec,
        "warnings": warnings,
        "validation_passed": validation,
        "toolpath_generated": bool(op_rec.get("path_exists")),
        "generation_report": gen_report,
        "operation": op_rec,
    }
