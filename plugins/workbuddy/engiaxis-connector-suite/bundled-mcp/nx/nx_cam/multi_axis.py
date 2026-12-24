# -*- coding: utf-8 -*-
"""3+2 indexed multi-sided MCS, 4-axis rotary, 5-axis simultaneous, and multi-blade (impeller/blisk)."""

from __future__ import print_function

from nx_cam._helpers import (
    ask_face_data_and_normal,
    ensure_cam_session,
    ensure_orthogonal_xy,
    non_negative_number,
    normalize_token,
    positive_number,
    resolve_template,
    safe_destroy,
    safe_nx_name,
    set_enum,
    set_scalar_checked,
    vec_norm,
)
from nx_cam.context import _euler_zyx_to_xy, configure_orient_mcs
from nx_cam.material_db import recommend_cutting_parameters


_ROTARY_TEMPLATES = {
    "rotary_roughing": [("mill_rotary", "ROTARY_ROUGHING")],
    "rotary_floor": [("mill_rotary", "ROTARY_FLOOR")],
    "rotary_deburring": [("mill_rotary", "ROTARY_DEBURRING")],
    "turn_milling": [("mill_rotary", "TURN_MILLING")],
}

_FIVE_AXIS_TEMPLATES = {
    "variable_contour": [("mill_multi-axis", "VARIABLE_CONTOUR")],
    "variable_guiding_curves": [("mill_multi-axis", "VARIABLE_AXIS_GUIDING_CURVES")],
    "variable_streamline": [("mill_multi-axis", "VARIABLE_STREAMLINE")],
    "swarf_drive": [("mill_multi-axis", "WALL_FINISH-BARREL_SWARF"), ("mill_multi-axis", "CONTOUR_PROFILE")],
    "contour_profile": [("mill_multi-axis", "CONTOUR_PROFILE")],
    "zlevel_5axis": [("mill_multi-axis", "ZLEVEL_5AXIS")],
    "multi_axis_roughing": [("mill_multi-axis", "MULTI_AXIS_ROUGHING")],
    "multi_axis_deburring": [("mill_multi-axis", "MULTI_AXIS_DEBURRING")],
    "tube_rough": [("mill_multi-axis", "TUBE_ROUGH")],
    "tube_finish": [("mill_multi-axis", "TUBE_FINISH")],
}

_MULTIBLADE_TEMPLATES = {
    "impeller_rough": [("mill_multi_blade", "IMPELLER_ROUGH")],
    "impeller_hub_finish": [("mill_multi_blade", "IMPELLER_HUB_FINISH")],
    "impeller_blade_finish": [("mill_multi_blade", "IMPELLER_BLADE_FINISH")],
    "impeller_blend_finish": [("mill_multi_blade", "IMPELLER_BLEND_FINISH")],
    "impeller_blade_swarf": [("mill_multi_blade", "IMPELLER_BLADE_SWARF")],
    "blisk_rough": [("mill_multi_blade", "BLISK_ROUGH")],
    "blisk_hub_finish": [("mill_multi_blade", "BLISK_HUB_FINISH")],
    "blisk_blade_finish": [("mill_multi_blade", "BLISK_BLADE_FINISH")],
    "blisk_blend_finish": [("mill_multi_blade", "BLISK_BLEND_FINISH")],
}

_TOOL_AXIS_MODE_MAP = {
    "normal_to_part": ("NormalToPart",),
    "normal_to_drive": ("NormalToDrive",),
    "relative_to_part": ("RelativeToPart",),
    "relative_to_drive": ("RelativeToDrive",),
    "away_from_point": ("AwayFromPoint",),
    "toward_point": ("TowardPoint",),
    "away_from_line": ("AwayFromLine",),
    "toward_line": ("TowardLine",),
    "interpolated_vector": ("InterpolatedVector",),
    "swarf_ruled": ("SwarfDrive", "NormalToDrive", "RelativeToPart"),
    "zm_axis": ("ZmAxis", "NormalToPart"),
}


def _apply_tool_axis(builder, params, warnings):
    applied = {}
    tav = getattr(builder, "ToolAxisVariable", None)
    if tav is None:
        return applied
    raw_mode = params.get("tool_axis_mode")
    if raw_mode:
        tok = normalize_token(raw_mode)
        if tok not in _TOOL_AXIS_MODE_MAP:
            raise ValueError("Unsupported tool_axis_mode %r" % raw_mode)
        enum_cls = getattr(tav, "Types", None)
        res, warn = set_enum(tav, "ToolAxisType", enum_cls, _TOOL_AXIS_MODE_MAP[tok])
        if res:
            applied["tool_axis_mode"] = res
        elif warn:
            warnings.append("tool_axis_mode: %s" % warn)
    # Ensure NX 2412 ToolAxisVariable min/max bounds encompass requested lead/tilt angles
    if params.get("lead_angle_deg") is not None:
        lv = float(params["lead_angle_deg"])
        if params.get("min_lead_angle_deg") is None and hasattr(tav, "MinimumLeadAngle"):
            try:
                cur_lo = float(tav.MinimumLeadAngle)
                if lv < cur_lo:
                    tav.MinimumLeadAngle = lv
            except Exception:
                pass
        if params.get("max_lead_angle_deg") is None and hasattr(tav, "MaximumLeadAngle"):
            try:
                cur_hi = float(tav.MaximumLeadAngle)
                if lv > cur_hi:
                    tav.MaximumLeadAngle = lv
            except Exception:
                pass
    if params.get("tilt_angle_deg") is not None:
        tv = float(params["tilt_angle_deg"])
        if params.get("min_tilt_angle_deg") is None and hasattr(tav, "MinimumTiltAngle"):
            try:
                cur_lo = float(tav.MinimumTiltAngle)
                if tv < cur_lo:
                    tav.MinimumTiltAngle = tv
            except Exception:
                pass
        if params.get("max_tilt_angle_deg") is None and hasattr(tav, "MaximumTiltAngle"):
            try:
                cur_hi = float(tav.MaximumTiltAngle)
                if tv > cur_hi:
                    tav.MaximumTiltAngle = tv
            except Exception:
                pass
    for key, attr in (
        ("min_lead_angle_deg", ("MinimumLeadAngle",)),
        ("max_lead_angle_deg", ("MaximumLeadAngle",)),
        ("min_tilt_angle_deg", ("MinimumTiltAngle",)),
        ("max_tilt_angle_deg", ("MaximumTiltAngle",)),
        ("lead_angle_deg", ("LeadAngle", "NominalLeadAngle")),
        ("tilt_angle_deg", ("TiltAngle", "SwarfTiltAngle")),
        ("heel_clearance_mm", ("MinimumHeelClearanceDistance",)),
    ):
        if params.get(key) is not None:
            m, w = set_scalar_checked(tav, attr, float(params[key]))
            if m:
                applied[key] = float(params[key])
            elif w:
                warnings.append("%s: %s" % (key, w))
    return applied


def _face_normal_and_center(ops, work, face_selector):
    faces = ops._cam_face_objects(work, {}, [face_selector])
    if not faces:
        raise ValueError("No face matched face_selector")
    face = faces[0]
    info = ask_face_data_and_normal(face.Tag)
    return list(info["eval_point"]), vec_norm(info["outward_normal"])


def op_create_cam_3plus2_setup(ops, params):
    """Create a tilted local MCS child under main G54 MCS for 3+2 multi-sided indexed machining."""
    cam = ops._cam_module()
    session, work, setup, _ = ensure_cam_session(ops, template_name="mill_planar")
    parent_name = safe_nx_name(ops, "parent_mcs_name", params.get("parent_mcs_name", "MCP_MCS_G54"))
    local_mcs_name = safe_nx_name(ops, "mcs_name", params.get("mcs_name", "MCP_MCS_TILT"))
    wp_name = safe_nx_name(ops, "geometry_name", params.get("geometry_name", local_mcs_name + "_WP"))
    fixture_offset = int(params.get("fixture_offset", 1))

    gc = setup.CAMGroupCollection
    try:
        parent_mcs = gc.FindObject(parent_name)
    except Exception:
        parent_mcs = setup.GetRoot(cam.CAMSetup.View.Geometry)

    if params.get("face_selector"):
        origin, z_vec = _face_normal_and_center(ops, work, params["face_selector"])
        x_axis, y_axis, _ = ensure_orthogonal_xy(params.get("x_axis"), None, z_vec=z_vec)
    elif params.get("normal_vector"):
        z_vec = vec_norm(tuple(float(v) for v in params["normal_vector"]))
        origin = params.get("origin", [0.0, 0.0, 0.0])
        x_axis, y_axis, _ = ensure_orthogonal_xy(params.get("x_axis"), None, z_vec=z_vec)
    else:
        origin = params.get("origin", [0.0, 0.0, 0.0])
        x_axis, y_axis = _euler_zyx_to_xy(
            params.get("tilt_a_deg", 0.0),
            params.get("tilt_b_deg", 0.0),
            params.get("tilt_c_deg", 0.0),
        )

    tt_g, st_mcs = resolve_template(session, cam, "Geometry", [("hole_making", "MCS_LOCAL"), ("mill_planar", "MCS")], require_present=False)
    try:
        mcs = gc.FindObject(local_mcs_name)
        created = False
    except Exception:
        mcs = gc.CreateGeometry(parent_mcs, tt_g, st_mcs, cam.NCGroupCollection.UseDefaultName.FalseValue, local_mcs_name)
        created = True

    warnings = configure_orient_mcs(
        ops, setup, mcs, origin, x_axis, y_axis,
        fixture_offset=fixture_offset,
        clearance_z=params.get("clearance_z", 30.0),
    )

    # Child workpiece inherits/tracks IPW from parent setup
    wp_created = False
    try:
        wp = gc.FindObject(wp_name)
    except Exception:
        tt_w, st_w = resolve_template(session, cam, "Geometry", [("mill_planar", "WORKPIECE")], require_present=False)
        wp = gc.CreateGeometry(mcs, tt_w, st_w, cam.NCGroupCollection.UseDefaultName.FalseValue, wp_name)
        wp_created = True
    try:
        setup.SetTemplateStatus([mcs, wp], False, False)
    except Exception:
        pass

    return {
        "ok": True,
        "parent_mcs_name": parent_name,
        "mcs_name": local_mcs_name,
        "geometry_name": wp_name,
        "origin": [round(float(v), 4) for v in origin],
        "x_axis": [round(float(v), 5) for v in x_axis],
        "y_axis": [round(float(v), 5) for v in y_axis],
        "created": {"mcs": created, "workpiece": wp_created},
        "warnings": warnings,
    }


def op_create_cam_rotary_operation(ops, params):
    """Create a 4-axis rotary milling operation (`mill_rotary`)."""
    cam = ops._cam_module()
    session, work, setup, _ = ensure_cam_session(ops, template_name="mill_rotary")
    op_type = normalize_token(params.get("operation_type", "rotary_roughing"))
    if op_type not in _ROTARY_TEMPLATES:
        raise ValueError("operation_type must be one of: %s" % ", ".join(sorted(_ROTARY_TEMPLATES.keys())))
    name = safe_nx_name(ops, "name", params.get("name", "MCP_%s" % op_type.upper()))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T01_END_MILL"))
    eff = dict(params)
    if eff.get("material"):
        rec = recommend_cutting_parameters(eff["material"], op_type, float(eff.get("tool_diameter", 10.0)))
        for k in ("spindle_rpm", "cut_feed", "depth_per_cut", "stepover_percent"):
            if eff.get(k) is None and rec.get(k) is not None:
                eff[k] = rec[k]

    tt, st = resolve_template(session, cam, "Operation", _ROTARY_TEMPLATES[op_type])
    created_res = ops._op_create_cam_operation(
        {
            "name": name,
            "template_type": tt,
            "template_subtype": st,
            "program_name": eff.get("program_name", "MCP_PROGRAM"),
            "method_name": eff.get("method_name", "MCP_METHOD"),
            "tool_name": tool_name,
            "geometry_name": eff.get("geometry_name", "MCP_WORKPIECE"),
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
            if eff.get("cut_area_face_selectors"):
                faces = ops._cam_face_objects(work, eff, eff["cut_area_face_selectors"])
                if faces and hasattr(builder, "CutAreaGeometry"):
                    ops._cam_append_geometry(builder, "CutAreaGeometry", faces)
            if eff.get("part_stock") is not None and hasattr(builder, "CutParameters"):
                m, w = set_scalar_checked(builder.CutParameters, ("PartStock",), non_negative_number("part_stock", eff["part_stock"]))
                if m:
                    applied["part_stock"] = float(eff["part_stock"])
                elif w:
                    warnings.append(w)
            if eff.get("depth_per_cut") is not None:
                m, w = set_scalar_checked(builder, ("DepthPerCut", "MaxCutDepth"), positive_number("depth_per_cut", eff["depth_per_cut"]))
                if m:
                    applied["depth_per_cut"] = float(eff["depth_per_cut"])
                elif w:
                    warnings.append(w)
            applied.update(_apply_tool_axis(builder, eff, warnings))
            feeds = ops._cam_configure_feeds(cam, builder, eff)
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


def op_create_cam_5axis_operation(ops, params):
    """Create a 5-axis simultaneous milling operation (`mill_multi-axis`)."""
    cam = ops._cam_module()
    session, work, setup, _ = ensure_cam_session(ops, template_name="mill_multi-axis")
    op_type = normalize_token(params.get("operation_type", "variable_contour"))
    if op_type not in _FIVE_AXIS_TEMPLATES:
        raise ValueError("operation_type must be one of: %s" % ", ".join(sorted(_FIVE_AXIS_TEMPLATES.keys())))
    name = safe_nx_name(ops, "name", params.get("name", "MCP_5X_%s" % op_type.upper()[:18]))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T02_BALL_MILL"))
    eff = dict(params)
    if eff.get("material"):
        rec = recommend_cutting_parameters(eff["material"], "finish_mill", float(eff.get("tool_diameter", 6.0)))
        for k in ("spindle_rpm", "cut_feed", "stepover_percent"):
            if eff.get(k) is None and rec.get(k) is not None:
                eff[k] = rec[k]

    tt, st = resolve_template(session, cam, "Operation", _FIVE_AXIS_TEMPLATES[op_type])
    created_res = ops._op_create_cam_operation(
        {
            "name": name,
            "template_type": tt,
            "template_subtype": st,
            "program_name": eff.get("program_name", "MCP_PROGRAM"),
            "method_name": eff.get("method_name", "MCP_METHOD"),
            "tool_name": tool_name,
            "geometry_name": eff.get("geometry_name", "MCP_WORKPIECE"),
            "allow_template_parents": bool(eff.get("allow_template_parents", False)),
        }
    )
    op = ops._cam_find_operation(setup, name)
    builder = setup.CAMOperationCollection.CreateBuilder(op)
    warnings = []
    applied = {}
    assignments = {}
    feeds = {}
    validation = True
    if builder is not None:
        try:
            for rname, prop, pkey in (
                ("cut_area", "CutAreaGeometry", "cut_area_face_selectors"),
                ("wall", "WallGeometry", "wall_face_selectors"),
                ("check", "CheckGeometry", "check_face_selectors"),
            ):
                sels = eff.get(pkey)
                if sels:
                    faces = ops._cam_face_objects(work, eff, sels)
                    if faces and hasattr(builder, prop):
                        assignments[rname] = ops._cam_append_geometry(builder, prop, faces)
            applied.update(_apply_tool_axis(builder, eff, warnings))
            if eff.get("part_stock") is not None and hasattr(builder, "CutParameters"):
                m, w = set_scalar_checked(builder.CutParameters, ("PartStock",), non_negative_number("part_stock", eff["part_stock"]))
                if m:
                    applied["part_stock"] = float(eff["part_stock"])
                elif w:
                    warnings.append(w)
            if eff.get("stepover_mm") is not None and hasattr(builder, "DmareaMillingBuilder"):
                so_b = getattr(builder.DmareaMillingBuilder, "AmStepoverBuilder", None)
                if so_b is not None:
                    m, _w = set_scalar_checked(so_b, ("DistanceBuilder", "Distance", "Value"), positive_number("stepover_mm", eff["stepover_mm"]))
                    if m:
                        applied["stepover_mm"] = float(eff["stepover_mm"])
            feeds = ops._cam_configure_feeds(cam, builder, eff)
            validation = bool(builder.Validate())
            builder.Commit()
        finally:
            safe_destroy(builder)
    else:
        warnings.append("CreateBuilder returned None for %s/%s" % (tt, st))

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
        "assignments": assignments,
        "parameters": applied,
        "feeds": feeds,
        "warnings": warnings,
        "validation_passed": validation,
        "toolpath_generated": bool(op_rec.get("path_exists")),
        "generation_report": gen_report,
        "operation": op_rec,
    }


def op_create_cam_multiblade_operation(ops, params):
    """Create an impeller / blisk multi-blade operation (`mill_multi_blade`)."""
    cam = ops._cam_module()
    session, work, setup, _ = ensure_cam_session(ops, template_name="mill_multi_blade")
    op_type = normalize_token(params.get("operation_type", "impeller_rough"))
    if op_type not in _MULTIBLADE_TEMPLATES:
        raise ValueError("operation_type must be one of: %s" % ", ".join(sorted(_MULTIBLADE_TEMPLATES.keys())))
    name = safe_nx_name(ops, "name", params.get("name", "MCP_MB_%s" % op_type.upper()[:18]))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T02_BALL_MILL"))
    tt, st = resolve_template(session, cam, "Operation", _MULTIBLADE_TEMPLATES[op_type])
    created_res = ops._op_create_cam_operation(
        {
            "name": name,
            "template_type": tt,
            "template_subtype": st,
            "program_name": params.get("program_name", "MCP_PROGRAM"),
            "method_name": params.get("method_name", "MCP_METHOD"),
            "tool_name": tool_name,
            "geometry_name": params.get("geometry_name", "MCP_WORKPIECE"),
            "allow_template_parents": bool(params.get("allow_template_parents", False)),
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
            if params.get("blade_depth_step_mm") is not None:
                m, w = set_scalar_checked(builder, ("BladeDepthStepDistance",), positive_number("blade_depth_step_mm", params["blade_depth_step_mm"]))
                if m:
                    applied["blade_depth_step_mm"] = float(params["blade_depth_step_mm"])
                elif w:
                    warnings.append(w)
            applied.update(_apply_tool_axis(builder, params, warnings))
            feeds = ops._cam_configure_feeds(cam, builder, params)
            validation = bool(builder.Validate())
            builder.Commit()
        finally:
            safe_destroy(builder)
    gen_report = None
    if bool(params.get("generate_toolpath", False)):
        gen_report = ops._op_generate_cam_toolpath({"operation_names": [name], "backend": str(params.get("backend", "auto"))})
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
