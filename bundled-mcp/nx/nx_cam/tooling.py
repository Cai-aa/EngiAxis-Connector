# -*- coding: utf-8 -*-
"""Full-spectrum Siemens NX CAM cutting tool engine (mill, barrel, T-slot, hole-making, turning, probe, wire, deposition)."""

from __future__ import print_function

from nx_cam._helpers import (
    get_uf_session,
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


# Canonical tool type -> ([(template_type, template_subtype), ...], [group_collection_factory_names])
_TOOL_SPECS = {
    # Milling
    "end_mill": ([("mill_planar", "MILL"), ("mill_contour", "MILL")], ("CreateMillToolBuilder",)),
    "ball_mill": ([("mill_planar", "BALL_MILL"), ("mill_contour", "BALL_MILL"), ("mill_planar", "MILL")], ("CreateMillToolBuilder",)),
    "bull_nose": ([("mill_planar", "MILL"), ("mill_contour", "MILL")], ("CreateMillToolBuilder",)),
    "face_mill": ([("mill_planar", "MILL"), ("mill_planar", "MILL_7_PARAMETER")], ("CreateMillToolBuilder",)),
    "chamfer_mill": ([("mill_planar", "CHAMFER_MILL"), ("mill_planar", "MILL")], ("CreateMillToolBuilder",)),
    "t_slot_mill": ([("mill_planar", "T_CUTTER"), ("mill_contour", "T_CUTTER")], ("CreateTToolBuilder", "CreateMillToolBuilder")),
    "dovetail_mill": ([("mill_planar", "DOVETAIL_MILL"), ("mill_planar", "MILL_10_PARAMETER"), ("mill_planar", "MILL")], ("CreateMillToolBuilder",)),
    "barrel_mill": ([("mill_planar", "BARREL"), ("mill_multi-axis", "BARREL"), ("mill_planar", "TANGENT_BARREL")], ("CreateBarrelToolBuilder", "CreateMillToolBuilder")),
    "lollipop_mill": ([("mill_planar", "SPHERICAL_MILL"), ("mill_contour", "SPHERICAL_MILL")], ("CreateMillToolBuilder",)),
    "thread_mill": ([("hole_making", "THREAD_MILL")], ("CreateDrillThreadMillToolBuilder", "CreateMillToolBuilder")),
    # Hole Making
    "spot_drill": ([("hole_making", "SPOT_DRILL"), ("hole_making", "STD_DRILL")], ("CreateDrillSpotdrillToolBuilder", "CreateDrillStdToolBuilder")),
    "center_drill": ([("hole_making", "CENTERDRILL"), ("hole_making", "SPOT_DRILL")], ("CreateDrillCenterBellToolBuilder", "CreateDrillSpotdrillToolBuilder")),
    "drill": ([("hole_making", "STD_DRILL"), ("hole_making", "CORE_DRILL")], ("CreateDrillStdToolBuilder",)),
    "step_drill": ([("hole_making", "STEP_DRILL"), ("hole_making", "STD_DRILL")], ("CreateDrillStepToolBuilder", "CreateDrillStdToolBuilder")),
    "counterbore": ([("hole_making", "COUNTER_BORE"), ("hole_making", "STD_DRILL")], ("CreateDrillCounterboreToolBuilder", "CreateDrillStdToolBuilder")),
    "countersink": ([("hole_making", "COUNTER_SINK"), ("hole_making", "SPOT_DRILL")], ("CreateDrillCtskToolBuilder", "CreateDrillSpotdrillToolBuilder")),
    "reamer": ([("hole_making", "REAMER"), ("hole_making", "STD_DRILL")], ("CreateDrillReamerToolBuilder", "CreateDrillStdToolBuilder")),
    "boring_bar": ([("hole_making", "BORING_BAR_STD"), ("hole_making", "STD_DRILL")], ("CreateDrillBoreToolBuilder", "CreateDrillStdToolBuilder")),
    "tap": ([("hole_making", "TAP"), ("hole_making", "STD_DRILL")], ("CreateDrillTapToolBuilder", "CreateDrillStdToolBuilder")),
    # Turning
    "od_turning": ([("turning", "OD_80_L"), ("turning", "OD_55_L")], ("CreateTurnToolBuilder",)),
    "od_turning_r": ([("turning", "OD_80_R"), ("turning", "OD_55_R")], ("CreateTurnToolBuilder",)),
    "id_boring": ([("turning", "ID_80_L"), ("turning", "ID_55_L")], ("CreateTurnToolBuilder",)),
    "grooving": ([("turning", "OD_GROOVE_L"), ("turning", "FACE_GROOVE_L")], ("CreateGrooveToolBuilder", "CreateTurnToolBuilder")),
    "parting": ([("turning", "OD_GROOVE_L")], ("CreateGrooveToolBuilder", "CreateTurnToolBuilder")),
    "id_grooving": ([("turning", "ID_GROOVE_L"), ("turning", "OD_GROOVE_L")], ("CreateGrooveToolBuilder", "CreateTurnToolBuilder")),
    "od_threading": ([("turning", "OD_THREAD_TRIANGULAR")], ("CreateThreadToolBuilder", "CreateTurnToolBuilder")),
    "id_threading": ([("turning", "ID_THREAD_TRIANGULAR")], ("CreateThreadToolBuilder", "CreateTurnToolBuilder")),
    # Specialty
    "touch_probe": ([("probing", "PROBE")], ("CreateProbeToolBuilder", "CreateGenericToolBuilder")),
    "wire_electrode": ([("wire_edm", "WIRE")], ("CreateTurnToolBuilder", "CreateGenericToolBuilder")),
    "deposition_head": ([("multi_axis_deposition", "DEPOSITION_LASER"), ("fixed_axis_deposition", "DEPOSITION_LASER")], ("CreateGenericToolBuilder", "CreateMillToolBuilder")),
}

_ALIASES = {
    "flat_end_mill": "end_mill",
    "mill": "end_mill",
    "ball_end_mill": "ball_mill",
    "corner_radius_mill": "bull_nose",
    "t_cutter": "t_slot_mill",
    "twist_drill": "drill",
    "std_drill": "drill",
    "probe": "touch_probe",
    "wire": "wire_electrode",
    "laser": "deposition_head",
    "od_turn": "od_turning",
    "turn_od": "od_turning",
    "groove": "grooving",
    "thread_od": "od_threading",
    "thread_id": "id_threading",
    "part_off": "parting",
}


def normalize_tool_type_pro(raw_type):
    tok = normalize_token(raw_type, "end_mill")
    tok = _ALIASES.get(tok, tok)
    if tok not in _TOOL_SPECS:
        raise ValueError(
            "Unsupported tool_type %r. Valid types: %s" % (raw_type, ", ".join(sorted(_TOOL_SPECS.keys())))
        )
    return tok


def _create_builder(setup, tool, factory_names):
    gc = setup.CAMGroupCollection
    last_exc = None
    for fn_name in factory_names:
        fn = getattr(gc, fn_name, None)
        if not callable(fn):
            continue
        try:
            b = fn(tool)
            if b is not None:
                return b, fn_name
        except Exception as exc:
            last_exc = exc
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("No compatible tool builder found (tried: %s)" % ", ".join(factory_names))


def op_create_cam_tool_pro(ops, params):
    """Unified full-spectrum tool creator/updater across milling, hole-making, turning, probe, wire EDM & additive."""
    cam = ops._cam_module()
    session = ops.NXOpen.Session.GetSession()
    setup = ops._cam_setup()

    ttype = normalize_tool_type_pro(params.get("tool_type", "end_mill"))
    tmpl_candidates, factory_names = _TOOL_SPECS[ttype]
    default_name = "T%02d_%s" % (int(params.get("tool_number", 1)), ttype.upper()[:16])
    name = safe_nx_name(ops, "name", params.get("name", default_name))
    tool_number = safe_int("tool_number", params.get("tool_number", 1), 1, 9999)
    adjust_reg = safe_int("length_offset_register", params.get("length_offset_register", tool_number), 0, 9999)
    cutcom_reg = safe_int("cutcom_register", params.get("cutcom_register", tool_number), 0, 9999)

    diameter = positive_number("diameter", params.get("diameter", 10.0 if ttype != "wire_electrode" else 0.25))
    flute_length = positive_number("flute_length", params.get("flute_length", diameter * 3.0))
    overall_length = positive_number("overall_length", params.get("overall_length", max(60.0, flute_length * 2.0)))
    if ttype not in ("od_turning", "od_turning_r", "id_boring", "grooving", "parting", "id_grooving", "od_threading", "id_threading", "wire_electrode"):
        if flute_length > overall_length:
            raise ValueError("flute_length must not exceed overall_length")

    default_flutes = 2 if ttype in ("drill", "spot_drill", "center_drill", "ball_mill", "lollipop_mill", "step_drill") else 4
    flute_count = safe_int("flute_count", params.get("flute_count", default_flutes), 1, 24)

    corner_radius = params.get("corner_radius")
    if ttype in ("ball_mill", "lollipop_mill"):
        corner_radius = diameter * 0.5
    elif ttype == "bull_nose":
        corner_radius = positive_number("corner_radius", corner_radius if corner_radius is not None else min(1.0, diameter * 0.1))
        if corner_radius >= diameter * 0.5:
            raise ValueError("bull_nose corner_radius must be < diameter / 2")
    elif corner_radius is not None:
        corner_radius = non_negative_number("corner_radius", corner_radius)

    tip_angle_deg = params.get("tip_angle_deg")
    if tip_angle_deg is None:
        if ttype in ("spot_drill", "chamfer_mill", "countersink"):
            tip_angle_deg = 90.0
        elif ttype in ("drill", "step_drill", "center_drill"):
            tip_angle_deg = 118.0

    pitch_mm = params.get("pitch_mm")
    if pitch_mm is not None:
        pitch_mm = positive_number("pitch_mm", pitch_mm)
    elif ttype in ("tap", "thread_mill", "od_threading", "id_threading"):
        pitch_mm = 1.0

    template_type, template_subtype = resolve_template(session, cam, "Tool", tmpl_candidates, require_present=False)
    gc = setup.CAMGroupCollection
    try:
        tool = gc.FindObject(name)
        created = False
    except Exception:
        root = setup.GetRoot(cam.CAMSetup.View.MachineTool)
        tool = gc.CreateTool(
            root,
            template_type,
            template_subtype,
            cam.NCGroupCollection.UseDefaultName.FalseValue,
            name,
        )
        created = True

    builder, used_factory = _create_builder(setup, tool, factory_names)
    applied = {}
    warnings = []
    try:
        field_specs = [
            ("overall_length", ("TlHeightBuilder",), overall_length),
            ("flute_length", ("TlFluteLnBuilder",), flute_length),
            ("diameter", ("TlDiameterBuilder", "WireDiameterBuilder", "ProbeBallDiameterBuilder"), diameter),
            ("flute_count", ("TlNumFlutesBuilder",), flute_count),
            ("tool_number", ("TlNumberBuilder",), tool_number),
            ("length_offset_register", ("TlAdjRegBuilder",), adjust_reg),
            ("cutcom_register", ("TlCutcomRegBuilder",), cutcom_reg),
        ]
        if ttype == "barrel_mill":
            # Barrel mill profile requires consistent arc/neck/flute/diameter; preserve template defaults unless explicitly passed
            explicit = set()
            for key in ("overall_length", "flute_length", "diameter"):
                if params.get(key) is not None:
                    explicit.add(key)
            field_specs = [s for s in field_specs if s[0] not in ("overall_length", "flute_length", "diameter") or s[0] in explicit]
        if corner_radius is not None and corner_radius > 0.0:
            field_specs.append(("corner_radius", ("TlCor1RadBuilder", "TlCornerRadiusBuilder", "NoseRadiusBuilder"), corner_radius))
        if tip_angle_deg is not None:
            field_specs.append(("tip_angle_deg", ("TlPointAngBuilder", "TlTipAngBuilder", "TlIncludedAngBuilder"), float(tip_angle_deg)))
        if pitch_mm is not None:
            field_specs.append(("pitch_mm", ("TlPitchBuilder", "PitchBuilder"), pitch_mm))
        if params.get("shank_diameter") is not None:
            field_specs.append(("shank_diameter", ("TlShankDiaBuilder",), positive_number("shank_diameter", params["shank_diameter"])))
        if params.get("insert_width") is not None:
            field_specs.append(("insert_width", ("InsertWidthBuilder", "WidthBuilder"), positive_number("insert_width", params["insert_width"])))
        if params.get("nose_radius") is not None:
            field_specs.append(("nose_radius", ("NoseRadiusBuilder", "TlCor1RadBuilder"), non_negative_number("nose_radius", params["nose_radius"])))
        if params.get("neck_length") is not None:
            field_specs.append(("neck_length", ("TlNeckLnBuilder",), positive_number("neck_length", params["neck_length"])))
        if params.get("neck_diameter") is not None:
            field_specs.append(("neck_diameter", ("TlNeckDiaBuilder",), positive_number("neck_diameter", params["neck_diameter"])))

        for logical_key, attr_tuple, val in field_specs:
            matched, warn = set_scalar_checked(builder, attr_tuple, val)
            if matched:
                applied[logical_key] = matched
            elif warn:
                warnings.append("%s: %s" % (logical_key, warn))

        # Optional holder & shank sections
        holder_sections = params.get("holder_sections")
        if holder_sections is not None and hasattr(builder, "HolderSectionBuilder") and hasattr(ops, "_replace_cam_tool_sections"):
            try:
                norm_h = ops._normalize_cam_tool_sections("holder_sections", holder_sections)
                ops._replace_cam_tool_sections(builder.HolderSectionBuilder, norm_h)
                applied["holder_sections"] = len(norm_h)
            except Exception as exc:
                warnings.append("holder_sections: %s" % exc)
        shank_sections = params.get("shank_sections")
        if shank_sections is not None and hasattr(builder, "ShankSectionBuilder") and hasattr(ops, "_replace_cam_tool_sections"):
            try:
                norm_s = ops._normalize_cam_tool_sections("shank_sections", shank_sections)
                ops._replace_cam_tool_sections(builder.ShankSectionBuilder, norm_s)
                applied["shank_sections"] = len(norm_s)
            except Exception as exc:
                warnings.append("shank_sections: %s" % exc)

        builder.Commit()
    finally:
        safe_destroy(builder)
    safe_mark_non_template(setup, [tool])

    return {
        "ok": True,
        "created": created,
        "name": name,
        "tool_type": ttype,
        "template_type": template_type,
        "template_subtype": template_subtype,
        "builder_factory": used_factory,
        "tool_number": tool_number,
        "length_offset_register": adjust_reg,
        "cutcom_register": cutcom_reg,
        "diameter": diameter,
        "flute_length": flute_length,
        "overall_length": overall_length,
        "corner_radius": corner_radius,
        "tip_angle_deg": tip_angle_deg,
        "pitch_mm": pitch_mm,
        "applied_fields": applied,
        "warnings": warnings,
    }


def _read_tool_fields_via_builders(setup, tool_obj):
    out = {}
    gc = setup.CAMGroupCollection
    for fn_name in (
        "CreateDrillStdToolBuilder",
        "CreateDrillSpotdrillToolBuilder",
        "CreateDrillTapToolBuilder",
        "CreateDrillBoreToolBuilder",
        "CreateDrillReamerToolBuilder",
        "CreateDrillThreadMillToolBuilder",
        "CreateBarrelToolBuilder",
        "CreateTToolBuilder",
        "CreateTurnToolBuilder",
        "CreateGrooveToolBuilder",
        "CreateThreadToolBuilder",
        "CreateProbeToolBuilder",
    ):
        fn = getattr(gc, fn_name, None)
        if not callable(fn):
            continue
        b = None
        try:
            b = fn(tool_obj)
            if b is None:
                continue
            for key, attrs, is_int in (
                ("tool_number", ("TlNumberBuilder",), True),
                ("length_offset_register", ("TlAdjRegBuilder",), True),
                ("cutcom_register", ("TlCutcomRegBuilder",), True),
                ("diameter", ("TlDiameterBuilder", "WireDiameterBuilder", "ProbeBallDiameterBuilder"), False),
                ("flute_length", ("TlFluteLnBuilder",), False),
                ("overall_length", ("TlHeightBuilder",), False),
                ("corner_radius", ("TlCor1RadBuilder", "TlCornerRadiusBuilder", "NoseRadiusBuilder"), False),
                ("flute_count", ("TlNumFlutesBuilder",), True),
            ):
                if out.get(key) is not None:
                    continue
                for attr in attrs:
                    sub = getattr(b, attr, None)
                    if sub is None:
                        continue
                    try:
                        raw = sub.Value if hasattr(sub, "Value") else sub
                        if raw is not None:
                            out[key] = int(raw) if is_int else round(float(raw), 4)
                            break
                    except Exception:
                        continue
            if out.get("diameter") is not None or out.get("tool_number") is not None:
                break
        except Exception:
            continue
        finally:
            safe_destroy(b)
    return out


def op_inspect_cam_tools(ops, _params):
    """Read back every tool in MachineTool view with registers, diameters, lengths, and duplicate T-number detection."""
    cam = ops._cam_module()
    setup = ops._cam_setup()
    root = setup.GetRoot(cam.CAMSetup.View.MachineTool)
    tools = []
    seen_tags = set()
    seen_t = {}
    tool_cls = getattr(cam, "Tool", None)

    def walk(node, depth=0):
        if depth > 8:
            return
        try:
            members = list(node.GetMembers())
        except Exception:
            return
        for m in members:
            m_name = str(getattr(m, "Name", "") or "")
            is_tool = (m_name not in ("", "NONE", "GENERIC_MACHINE")) and (
                (tool_cls is not None and isinstance(m, tool_cls))
                or ("Tool" in type(m).__name__)
            )
            if is_tool:
                tag = int(getattr(m, "Tag", id(m)))
                if tag not in seen_tags:
                    seen_tags.add(tag)
                    rec = {"name": m_name, "type": type(m).__name__, "tag": tag}
                    try:
                        if hasattr(ops, "_cam_tool_profile_record"):
                            prof = ops._cam_tool_profile_record(setup, m)
                            if isinstance(prof, dict):
                                rec.update(prof)
                    except Exception:
                        pass
                    if not rec.get("readable"):
                        try:
                            rec.update(_read_tool_fields_via_builders(setup, m))
                        except Exception:
                            pass
                    # Fill any still-missing fields via UF.Param
                    try:
                        uf = get_uf_session()
                        for k, pid in (("tool_number", 1004), ("diameter", 1000), ("flute_length", 1002), ("overall_length", 1003)):
                            if rec.get(k) is None:
                                try:
                                    if k == "tool_number":
                                        rec[k] = int(uf.Param.AskIntValue(tag, pid))
                                    else:
                                        rec[k] = round(float(uf.Param.AskDoubleValue(tag, pid)), 4)
                                except Exception:
                                    pass
                    except Exception:
                        pass
                    if rec.get("tool_number") is not None:
                        rec.setdefault("length_offset_register", rec["tool_number"])
                        rec.setdefault("cutcom_register", rec["tool_number"])
                        seen_t.setdefault(int(rec["tool_number"]), []).append(m_name)
                    tools.append(rec)
            # Always recurse (even into NONE / GENERIC_MACHINE carriers & pockets)
            walk(m, depth + 1)

    walk(root)
    duplicates = {str(k): v for k, v in seen_t.items() if len(v) > 1}
    return {
        "ok": True,
        "count": len(tools),
        "tools": tools,
        "duplicate_tool_numbers": duplicates,
    }
