# -*- coding: utf-8 -*-
"""2/4-axis Turning and Mill-Turn (C/Y/B live-tool + multi-channel sync) workflows."""

from __future__ import print_function

from nx_cam._helpers import (
    ensure_cam_session,
    find_or_create_group,
    non_negative_number,
    normalize_token,
    positive_number,
    resolve_template,
    safe_destroy,
    safe_int,
    safe_mark_non_template,
    safe_nx_name,
    set_scalar_checked,
)
from nx_cam.material_db import recommend_cutting_parameters


_TURNING_TEMPLATES = {
    "facing": [("turning", "FACE_TURN")],
    "rough_turn_od": [("turning", "ROUGH_TURN")],
    "rough_turn_smooth": [("turning", "ROUGH_TURN_SMOOTH"), ("turning", "ROUGH_TURN")],
    "rough_back_turn": [("turning", "ROUGH_BACK_TURN"), ("turning", "ROUGH_TURN")],
    "finish_turn_od": [("turning", "FINISH_TURN")],
    "rough_bore_id": [("turning", "ROUGH_TURN")],
    "finish_bore_id": [("turning", "FINISH_TURN")],
    "groove_od": [("turning", "GROOVE")],
    "groove_id": [("turning", "GROOVE")],
    "groove_face": [("turning", "GROOVE_FACE"), ("turning", "GROOVE")],
    "thread_od": [("turning", "THREAD_TURN")],
    "thread_id": [("turning", "THREAD_TURN")],
    "part_off": [("turning", "PART_OFF")],
    "centerline_drill": [("centerline", "CENTERLINE_DRILLING"), ("hole_making", "DRILLING")],
    "rough_turn_multi_channel": [("turning", "ROUGH_TURN_MULTI_CHANNEL"), ("turning", "ROUGH_TURN")],
}


def op_create_cam_turning_context(ops, params):
    """Initialize a Turning setup with MCS_SPINDLE + WORKPIECE + spinning part/blank."""
    cam = ops._cam_module()
    session, work, setup, setup_created = ensure_cam_session(
        ops, template_name="turning",
        switch_to_manufacturing=bool(params.get("switch_to_manufacturing", False)),
    )
    prog_name = safe_nx_name(ops, "program_name", params.get("program_name", "TURN_PROGRAM"))
    meth_name = safe_nx_name(ops, "method_name", params.get("method_name", "TURN_METHOD"))
    mcs_name = safe_nx_name(ops, "mcs_name", params.get("mcs_name", "TURN_MCS_SPINDLE"))
    wp_name = safe_nx_name(ops, "geometry_name", params.get("geometry_name", "TURN_WORKPIECE"))
    fixture_offset = safe_int("fixture_offset", params.get("fixture_offset", 1), 1, 99)

    gc = setup.CAMGroupCollection
    prog, _ = find_or_create_group(setup, "CreateProgram", cam.CAMSetup.View.ProgramOrder, cam, prog_name, "turning", "PROGRAM")
    tt_m, st_m = resolve_template(session, cam, "Method", [("turning", "LATHE_ROUGH"), ("turning", "TURNING_METHOD"), ("turning", "METHOD")], require_present=False)
    meth, _ = find_or_create_group(setup, "CreateMethod", cam.CAMSetup.View.MachineMethod, cam, meth_name, tt_m, st_m)

    tt_g, st_mcs = resolve_template(session, cam, "Geometry", [("turning", "MCS_SPINDLE"), ("turning", "MCS")], require_present=False)
    try:
        mcs = gc.FindObject(mcs_name)
    except Exception:
        mcs = gc.CreateGeometry(setup.GetRoot(cam.CAMSetup.View.Geometry), tt_g, st_mcs, cam.NCGroupCollection.UseDefaultName.FalseValue, mcs_name)
    if hasattr(gc, "CreateTurnOrientGeomBuilder"):
        try:
            mb = gc.CreateTurnOrientGeomBuilder(mcs)
            try:
                if hasattr(mb, "FixtureOffsetBuilder") and hasattr(mb.FixtureOffsetBuilder, "Value"):
                    mb.FixtureOffsetBuilder.Value = fixture_offset
                mb.Commit()
            finally:
                safe_destroy(mb)
        except Exception:
            pass

    tt_w, st_w = resolve_template(session, cam, "Geometry", [("turning", "WORKPIECE"), ("turning", "TURN_WORKPIECE")], require_present=False)
    try:
        wp = gc.FindObject(wp_name)
    except Exception:
        wp = gc.CreateGeometry(mcs, tt_w, st_w, cam.NCGroupCollection.UseDefaultName.FalseValue, wp_name)

    warnings = []
    bodies = list(work.Bodies)
    part_indices = params.get("part_body_indices", [0] if bodies else [])
    if bodies and hasattr(gc, "CreateMillGeomBuilder"):
        try:
            wb = gc.CreateMillGeomBuilder(wp)
            try:
                if part_indices and hasattr(wb, "PartGeometry"):
                    ops._cam_append_geometry(wb, "PartGeometry", [bodies[int(i)] for i in part_indices])
                wb.Commit()
            finally:
                safe_destroy(wb)
        except Exception as exc:
            warnings.append("turn_workpiece_assign: %s" % exc)

    safe_mark_non_template(setup, [prog, meth, mcs, wp])
    return {
        "ok": True,
        "setup_created": setup_created,
        "program_name": prog_name,
        "method_name": meth_name,
        "mcs_name": mcs_name,
        "geometry_name": wp_name,
        "fixture_offset": fixture_offset,
        "warnings": warnings,
    }


def op_create_cam_turning_operation(ops, params):
    """Create & configure a turning operation (facing, rough/finish OD/ID, groove, thread, part-off, centerline drill)."""
    cam = ops._cam_module()
    session, work, setup, _ = ensure_cam_session(ops, template_name="turning")
    op_type = normalize_token(params.get("operation_type", "rough_turn_od"))
    if op_type not in _TURNING_TEMPLATES:
        raise ValueError("operation_type must be one of: %s" % ", ".join(sorted(_TURNING_TEMPLATES.keys())))
    name = safe_nx_name(ops, "name", params.get("name", "TURN_%s" % op_type.upper()[:18]))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T01_OD_TURNING"))

    eff = dict(params)
    if eff.get("material"):
        rec = recommend_cutting_parameters(
            eff["material"], op_type, float(eff.get("part_diameter", 40.0)),
            pitch_mm=eff.get("pitch_mm"),
        )
        for k in ("depth_per_cut", "max_spindle_rpm"):
            if eff.get(k) is None and rec.get(k) is not None:
                eff[k] = rec[k]
        if eff.get("cut_feed") is None and rec.get("feed_per_rev_mm") is not None:
            eff["cut_feed"] = rec["feed_per_rev_mm"]
        if eff.get("spindle_rpm") is None:
            eff["spindle_rpm"] = min(float(eff.get("max_spindle_rpm", 2500.0)), 1200.0)

    tt, st = resolve_template(session, cam, "Operation", _TURNING_TEMPLATES[op_type])
    created_res = ops._op_create_cam_operation(
        {
            "name": name,
            "template_type": tt,
            "template_subtype": st,
            "program_name": eff.get("program_name", "TURN_PROGRAM"),
            "method_name": eff.get("method_name", "TURN_METHOD"),
            "tool_name": tool_name,
            "geometry_name": eff.get("geometry_name", "TURN_WORKPIECE"),
            "allow_template_parents": bool(eff.get("allow_template_parents", False)),
        }
    )
    op = ops._cam_find_operation(setup, name)
    builder = setup.CAMOperationCollection.CreateBuilder(op)
    warnings = []
    applied = {}
    feeds = {}
    validation = True
    if builder is not None:
        try:
            if eff.get("depth_per_cut") is not None:
                dv = positive_number("depth_per_cut", eff["depth_per_cut"])
                m, w = set_scalar_checked(builder, ("LevelDepth",), dv)
                if m:
                    applied["depth_per_cut"] = dv
                elif w:
                    warnings.append(w)
            if eff.get("flank_infeed_angle_deg") is not None:
                m, w = set_scalar_checked(builder, ("FlankInfeedAngle",), float(eff["flank_infeed_angle_deg"]))
                if m:
                    applied["flank_infeed_angle_deg"] = float(eff["flank_infeed_angle_deg"])
            if eff.get("pitch_mm") is not None and hasattr(builder, "CutParameters"):
                pv = positive_number("pitch_mm", eff["pitch_mm"])
                m, w = set_scalar_checked(builder.CutParameters, ("Lead", "Pitch", "ThreadPitch"), pv)
                if m:
                    applied["pitch_mm"] = pv
                elif w:
                    warnings.append(w)
            if eff.get("part_stock") is not None and hasattr(builder, "CutParameters"):
                sv = non_negative_number("part_stock", eff["part_stock"])
                m, _w = set_scalar_checked(builder.CutParameters, ("PartStock", "RadialStock", "AxialStock"), sv)
                if m:
                    applied["part_stock"] = sv
            # Set RPM/feed safely (PerRevolution for turning)
            if hasattr(builder, "FeedsBuilder"):
                fb = builder.FeedsBuilder
                if eff.get("spindle_rpm") is not None:
                    set_scalar_checked(fb, ("SpindleRpmBuilder",), positive_number("spindle_rpm", eff["spindle_rpm"]))
                    feeds["spindle_rpm"] = float(eff["spindle_rpm"])
                if eff.get("cut_feed") is not None:
                    unit = getattr(getattr(cam, "FeedRateUnit", None), "PerRevolution", None)
                    ops._cam_set_inheritable_value(fb, "FeedCutBuilder", positive_number("cut_feed", eff["cut_feed"]), unit)
                    feeds["cut_feed_mm_rev"] = float(eff["cut_feed"])
            validation = bool(builder.Validate())
            builder.Commit()
        finally:
            safe_destroy(builder)
    gen_report = None
    if bool(eff.get("generate_toolpath", False)):
        gen_report = ops._op_generate_cam_toolpath({"operation_names": [name], "backend": str(eff.get("backend", "auto"))})
    op_rec = ops._cam_object_record(setup, op)
    return {
        "ok": validation and (gen_report is None or bool(gen_report.get("ok"))),
        "name": name,
        "operation_type": op_type,
        "resolved_template_type": tt,
        "resolved_template_subtype": st,
        "parents": created_res["parents"],
        "parameters": applied,
        "feeds": feeds,
        "warnings": warnings,
        "validation_passed": validation,
        "toolpath_generated": bool(op_rec.get("path_exists")),
        "generation_report": gen_report,
        "operation": op_rec,
    }


def op_create_cam_millturn_context(ops, params):
    """Initialize a combined Mill-Turn setup (turning main channel + live-tool milling sub-program)."""
    res = op_create_cam_turning_context(
        ops,
        {
            "program_name": params.get("turning_program_name", "CH1_TURN"),
            "method_name": params.get("method_name", "MT_METHOD"),
            "mcs_name": params.get("mcs_name", "MT_MCS_SPINDLE"),
            "geometry_name": params.get("geometry_name", "MT_WORKPIECE"),
            "fixture_offset": params.get("fixture_offset", 1),
            "part_body_indices": params.get("part_body_indices", [0]),
        },
    )
    cam = ops._cam_module()
    setup = ops._cam_setup()
    mill_prog = safe_nx_name(ops, "milling_program_name", params.get("milling_program_name", "CH2_LIVE_MILL"))
    p_m, _ = find_or_create_group(
        setup, "CreateProgram", cam.CAMSetup.View.ProgramOrder, cam, mill_prog, "mill_planar", "PROGRAM"
    )
    safe_mark_non_template(setup, [p_m])
    res["milling_program_name"] = mill_prog
    res["turning_program_name"] = res["program_name"]
    return res
