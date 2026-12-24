# -*- coding: utf-8 -*-
"""Wire EDM (2/4-axis taper), On-Machine Probing, Generic Motion, and Additive Deposition."""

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


_WEDM_TEMPLATES = {
    "internal_trim": [("wire_edm", "INTERNAL_TRIM")],
    "external_trim": [("wire_edm", "EXTERNAL_TRIM")],
    "nocore": [("wire_edm", "NOCORE")],
    "no_core": [("wire_edm", "NOCORE")],
    "open_profile": [("wire_edm", "OPEN_PROFILE")],
}

_ADDITIVE_TEMPLATES = {
    "planar_zigzag": [("multi_axis_deposition", "PLANAR_ADDITIVE_PROFILE_ZIGZAG_INFILL"), ("fixed_axis_deposition", "PLANAR_ADDITIVE_FIXED_AXIS_PROFILE_ZIGZAG_INFILL")],
    "planar_spiral": [("multi_axis_deposition", "PLANAR_ADDITIVE_SPIRAL"), ("fixed_axis_deposition", "PLANAR_ADDITIVE_FIXED_AXIS_SPIRAL")],
    "planar_thinwall": [("multi_axis_deposition", "PLANAR_ADDITIVE_THINWALL"), ("fixed_axis_deposition", "PLANAR_ADDITIVE_FIXED_AXIS_THINWALL")],
    "rotary_spiral": [("multi_axis_deposition", "ROTARY_ADDITIVE_SPIRAL")],
    "freeform_buildup": [("multi_axis_deposition", "FREEFORM_ADDITIVE_BUILDUP"), ("fixed_axis_deposition", "FREEFORM_ADDITIVE_FIXED_AXIS_BUILDUP")],
    "freeform_coating": [("multi_axis_deposition", "FREEFORM_ADDITIVE_COATING"), ("fixed_axis_deposition", "FREEFORM_ADDITIVE_FIXED_AXIS_COATING")],
}


def op_create_cam_wedm_context(ops, params):
    """Initialize a Wire EDM setup (`wire_edm`) with MCS_WEDM, WORKPIECE, and wire tool."""
    cam = ops._cam_module()
    session, work, setup, setup_created = ensure_cam_session(ops, template_name="wire_edm")
    prog_name = safe_nx_name(ops, "program_name", params.get("program_name", "WEDM_PROGRAM"))
    meth_name = safe_nx_name(ops, "method_name", params.get("method_name", "WEDM_METHOD"))
    mcs_name = safe_nx_name(ops, "mcs_name", params.get("mcs_name", "MCS_WEDM"))
    wp_name = safe_nx_name(ops, "geometry_name", params.get("geometry_name", "WEDM_WORKPIECE"))

    gc = setup.CAMGroupCollection
    prog, _ = find_or_create_group(setup, "CreateProgram", cam.CAMSetup.View.ProgramOrder, cam, prog_name, "wire_edm", "PROGRAM")
    meth, _ = find_or_create_group(setup, "CreateMethod", cam.CAMSetup.View.MachineMethod, cam, meth_name, "wire_edm", "WEDM_METHOD")
    try:
        mcs = gc.FindObject(mcs_name)
    except Exception:
        mcs = gc.CreateGeometry(setup.GetRoot(cam.CAMSetup.View.Geometry), "wire_edm", "MCS_WEDM", cam.NCGroupCollection.UseDefaultName.FalseValue, mcs_name)
    try:
        wp = gc.FindObject(wp_name)
    except Exception:
        wp = gc.CreateGeometry(mcs, "wire_edm", "WORKPIECE", cam.NCGroupCollection.UseDefaultName.FalseValue, wp_name)
    safe_mark_non_template(setup, [prog, meth, mcs, wp])
    return {
        "ok": True,
        "setup_created": setup_created,
        "program_name": prog_name,
        "method_name": meth_name,
        "mcs_name": mcs_name,
        "geometry_name": wp_name,
    }


def op_create_cam_wedm_operation(ops, params):
    """Create a 2/4-axis Wire EDM operation (`WedmOperationBuilder`)."""
    cam = ops._cam_module()
    session, work, setup, _ = ensure_cam_session(ops, template_name="wire_edm")
    op_type = normalize_token(params.get("operation_type", "internal_trim"))
    if op_type not in _WEDM_TEMPLATES:
        raise ValueError("operation_type must be one of: internal_trim, external_trim, nocore, open_profile")
    name = safe_nx_name(ops, "name", params.get("name", "WEDM_%s" % op_type.upper()[:18]))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T01_WIRE"))
    tt, st = resolve_template(session, cam, "Operation", _WEDM_TEMPLATES[op_type])
    created_res = ops._op_create_cam_operation(
        {
            "name": name,
            "template_type": tt,
            "template_subtype": st,
            "program_name": params.get("program_name", "WEDM_PROGRAM"),
            "method_name": params.get("method_name", "WEDM_METHOD"),
            "tool_name": tool_name,
            "geometry_name": params.get("geometry_name", "WEDM_WORKPIECE"),
            "allow_template_parents": bool(params.get("allow_template_parents", False)),
        }
    )
    op = ops._cam_find_operation(setup, name)
    builder = setup.CAMOperationCollection.CreateBuilder(op)
    warnings = []
    applied = {}
    validation = True
    if builder is not None:
        try:
            if params.get("rough_passes") is not None:
                rp = safe_int("rough_passes", params["rough_passes"], 1, 10)
                m, w = set_scalar_checked(builder, ("RoughPassesBuilder",), rp)
                if m:
                    applied["rough_passes"] = rp
                elif w:
                    warnings.append(w)
            if params.get("skim_passes") is not None:
                sp = safe_int("skim_passes", params["skim_passes"], 0, 10)
                m, w = set_scalar_checked(builder, ("FinishPassesBuilder",), sp)
                if m:
                    applied["skim_passes"] = sp
                elif w:
                    warnings.append(w)
            if params.get("cutoff_distance_mm") is not None:
                cd = non_negative_number("cutoff_distance_mm", params["cutoff_distance_mm"])
                m, w = set_scalar_checked(builder, ("CutoffDistanceBuilder",), cd)
                if m:
                    applied["cutoff_distance_mm"] = cd
                elif w:
                    warnings.append(w)
            if params.get("cutoff_stock_mm") is not None:
                cs = non_negative_number("cutoff_stock_mm", params["cutoff_stock_mm"])
                m, _w = set_scalar_checked(builder, ("CutoffStockBuilder",), cs)
                if m:
                    applied["cutoff_stock_mm"] = cs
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
        "warnings": warnings,
        "validation_passed": validation,
        "toolpath_generated": bool(op_rec.get("path_exists")),
        "generation_report": gen_report,
        "operation": op_rec,
    }


def op_create_cam_probing_operation(ops, params):
    """Create an on-machine inspection / probing operation (`probing`)."""
    cam = ops._cam_module()
    session, work, setup, _ = ensure_cam_session(ops, template_name="probing")
    subtype = str(params.get("operation_subtype") or "ON_MACHINE_PROBING").strip().upper()
    name = safe_nx_name(ops, "name", params.get("name", "PROBE_%s" % subtype[:18]))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T99_PROBE"))
    tt, st = resolve_template(session, cam, "Operation", [("probing", subtype), ("probing", "ON_MACHINE_PROBING")])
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
    validation = True
    warnings = []
    if builder is not None:
        try:
            validation = bool(builder.Validate())
            builder.Commit()
        except Exception as exc:
            warnings.append("probe_commit: %s" % exc)
        finally:
            safe_destroy(builder)
    op_rec = ops._cam_object_record(setup, op)
    return {
        "ok": True,
        "name": name,
        "resolved_template_type": tt,
        "resolved_template_subtype": st,
        "parents": created_res["parents"],
        "validation_passed": validation,
        "warnings": warnings,
        "operation": op_rec,
    }


def op_create_cam_generic_motion(ops, params):
    """Create a generic point-to-point motion operation (`generic_motion`)."""
    cam = ops._cam_module()
    session, work, setup, _ = ensure_cam_session(ops, template_name="generic_motion")
    name = safe_nx_name(ops, "name", params.get("name", "MCP_GENERIC_MOTION"))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T01_END_MILL"))
    tt, st = resolve_template(session, cam, "Operation", [("generic_motion", "GENERIC_MOTION")])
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
    validation = True
    if builder is not None:
        try:
            validation = bool(builder.Validate())
            builder.Commit()
        finally:
            safe_destroy(builder)
    op_rec = ops._cam_object_record(setup, op)
    return {
        "ok": True,
        "name": name,
        "resolved_template_type": tt,
        "resolved_template_subtype": st,
        "parents": created_res["parents"],
        "validation_passed": validation,
        "operation": op_rec,
    }


def op_create_cam_additive_operation(ops, params):
    """Create a fixed-axis or multi-axis additive deposition operation (`multi_axis_deposition` / `fixed_axis_deposition`)."""
    cam = ops._cam_module()
    mode = normalize_token(params.get("operation_type", "planar_zigzag"))
    if mode not in _ADDITIVE_TEMPLATES:
        raise ValueError("operation_type must be one of: %s" % ", ".join(sorted(_ADDITIVE_TEMPLATES.keys())))
    session, work, setup, _ = ensure_cam_session(ops, template_name="multi_axis_deposition")
    name = safe_nx_name(ops, "name", params.get("name", "ADD_%s" % mode.upper()[:18]))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T01_DEPOSITION"))
    tt, st = resolve_template(session, cam, "Operation", _ADDITIVE_TEMPLATES[mode])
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
    validation = True
    if builder is not None:
        try:
            validation = bool(builder.Validate())
            builder.Commit()
        except Exception as exc:
            warnings.append("additive_commit: %s" % exc)
        finally:
            safe_destroy(builder)
    op_rec = ops._cam_object_record(setup, op)
    return {
        "ok": True,
        "name": name,
        "operation_type": mode,
        "resolved_template_type": tt,
        "resolved_template_subtype": st,
        "parents": created_res["parents"],
        "validation_passed": validation,
        "warnings": warnings,
        "operation": op_rec,
    }
