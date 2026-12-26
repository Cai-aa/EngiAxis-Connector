# -*- coding: utf-8 -*-
"""2.5D & 3-axis full-spectrum milling operations + verified NX 2412 Non-Cutting Moves (NCM)."""

from __future__ import print_function

from nx_cam._helpers import (
    get_uf_session,
    non_negative_number,
    normalize_token,
    positive_number,
    resolve_template,
    safe_destroy,
    safe_nx_name,
    set_enum,
    set_scalar_checked,
)
from nx_cam.material_db import recommend_cutting_parameters


# Verified NX 2412 template mappings (from live API probe!)
_OP_TEMPLATES_3AXIS = {
    "face_milling": [("mill_planar", "FLOOR_FACING"), ("mill_planar", "FACE_MILL_ZIGZAG"), ("mill_planar", "FACE_MILL_MIDPASS")],
    "floor_wall": [("mill_planar", "FLOOR_WALL"), ("mill_planar", "WALL_FLOOR_PROFILING")],
    "pocketing": [("mill_planar", "POCKETING"), ("mill_planar", "FLOOR_WALL")],
    "wall_profiling": [("mill_planar", "WALL_PROFILING"), ("mill_planar", "PLANAR_PROFILING")],
    "planar_mill": [("mill_planar", "PLANAR_MILL"), ("mill_planar", "FLOOR_WALL")],
    "planar_profile": [("mill_planar", "PLANAR_PROFILING"), ("mill_planar", "WALL_PROFILING")],
    "groove_milling": [("mill_planar", "GROOVE_MILLING")],
    "slot_mill": [("mill_planar", "GROOVE_MILLING"), ("mill_planar", "PLANAR_MILL")],
    "planar_deburring": [("mill_planar", "PLANAR_DEBURRING")],
    "chamfer_mill": [("mill_planar", "PLANAR_DEBURRING"), ("hole_making", "HOLE_CHAMFER_MILLING")],
    "cavity_mill": [("mill_contour", "CAVITY_MILL")],
    "adaptive_roughing": [("mill_contour", "3D_ADAPTIVE_ROUGHING"), ("mill_contour", "CAVITY_MILL")],
    "plunge_milling": [("mill_contour", "PLUNGE_MILLING")],
    "rest_milling": [("mill_contour", "REST_MILLING"), ("mill_contour", "CAVITY_MILL")],
    "zlevel_profile": [("mill_contour", "ZLEVEL_PROFILE_STEEP")],
    "zlevel_undercut": [("mill_contour", "ZLEVEL_UNDERCUT"), ("mill_contour", "ZLEVEL_PROFILE_STEEP")],
    "area_mill": [("mill_contour", "AREA_MILL"), ("mill_contour", "CONTOUR_SURFACE_AREA")],
    "fixed_contour": [("mill_contour", "AREA_MILL"), ("mill_contour", "CONTOUR_SURFACE_AREA"), ("mill_contour", "ZLEVEL_PROFILE_STEEP")],
    "contour_surface_area": [("mill_contour", "CONTOUR_SURFACE_AREA")],
    "streamline": [("mill_contour", "STREAMLINE"), ("mill_contour", "CONTOUR_SURFACE_AREA")],
    "curve_drive": [("mill_contour", "CURVE_DRIVE")],
    "flow_mill_single": [("mill_contour", "FLOW_MILL_SINGLE")],
    "flow_mill_multiple": [("mill_contour", "FLOW_MILL_MULTIPLE")],
    "flow_mill_ref_tool": [("mill_contour", "FLOW_MILL_REF_TOOL")],
    "deburring_3axis": [("mill_contour", "3_AXIS_DEBURRING"), ("mill_planar", "PLANAR_DEBURRING")],
}

_OP_ALIASES = {
    "face_mill": "face_milling",
    "floor_facing": "face_milling",
    "pocket": "pocketing",
    "planar_milling": "planar_mill",
    "cavity_milling": "cavity_mill",
    "3d_adaptive_roughing": "adaptive_roughing",
    "adaptive": "adaptive_roughing",
    "z_level_profile": "zlevel_profile",
    "zlevel_steep": "zlevel_profile",
    "contour_area": "area_mill",
    "surface_contour": "fixed_contour",
    "flowcut": "flow_mill_single",
    "flowcut_single": "flow_mill_single",
    "flowcut_multiple": "flow_mill_multiple",
    "flowcut_ref_tool": "flow_mill_ref_tool",
    "deburring": "planar_deburring",
    "t_slot": "groove_milling",
}


def normalize_3axis_op_type(raw):
    tok = normalize_token(raw)
    tok = _OP_ALIASES.get(tok, tok)
    if tok not in _OP_TEMPLATES_3AXIS:
        raise ValueError(
            "Unsupported 3-axis operation_type %r. Valid types: %s"
            % (raw, ", ".join(sorted(_OP_TEMPLATES_3AXIS.keys())))
        )
    return tok


def apply_ncm_settings(cam, builder, ncm_cfg):
    """Apply verified NX 2412 NonCuttingBuilder (NcmPlanarBuilder / NcmScBuilder) parameters."""
    if not isinstance(ncm_cfg, dict) or not ncm_cfg:
        return {}, []
    ncm = getattr(builder, "NonCuttingBuilder", None)
    if ncm is None:
        return {}, ["builder has no NonCuttingBuilder"]

    applied = {}
    warnings = []

    # Closed-area engage (helical / ramp / plunge)
    closed_type = ncm_cfg.get("closed_engage_type")
    eng_c = getattr(ncm, "EngageClosedAreaBuilder", None)
    if closed_type and eng_c is not None:
        tok = normalize_token(closed_type)
        enum_cls = getattr(eng_c, "EngRetTypes", None) or getattr(getattr(cam, "NcmEngageRetractBuilder", None), "EngRetTypes", None)
        mapping = {
            "helical": ("Helical", "Ramp"),
            "helix": ("Helical", "Ramp"),
            "ramp": ("RampOnShape", "Ramp"),
            "plunge": ("Plunge",),
            "arc": ("Arc",),
            "linear": ("Linear",),
            "none": ("None",),
        }
        if tok in mapping:
            res, warn = set_enum(eng_c, "EngRetType", enum_cls, mapping[tok])
            if res:
                applied["closed_engage_type"] = res
            elif warn:
                warnings.append("closed_engage_type: %s" % warn)
        if ncm_cfg.get("ramp_angle_deg") is not None:
            m, w = set_scalar_checked(eng_c, ("RampAngleBuilder", "Angle"), positive_number("ramp_angle_deg", ncm_cfg["ramp_angle_deg"]))
            if m:
                applied["ramp_angle_deg"] = float(ncm_cfg["ramp_angle_deg"])
            elif w:
                warnings.append(w)
        if ncm_cfg.get("helix_diameter_pct") is not None:
            m, w = set_scalar_checked(eng_c, ("HelicalDiameterBuilder", "Diameter"), positive_number("helix_diameter_pct", ncm_cfg["helix_diameter_pct"]))
            if m:
                applied["helix_diameter_pct"] = float(ncm_cfg["helix_diameter_pct"])
            elif w:
                warnings.append(w)
        if ncm_cfg.get("engage_height_mm") is not None:
            m, w = set_scalar_checked(eng_c, ("HeightBuilder", "Height"), non_negative_number("engage_height_mm", ncm_cfg["engage_height_mm"]))
            if m:
                applied["engage_height_mm"] = float(ncm_cfg["engage_height_mm"])

    # Open-area engage (arc / linear / plunge)
    open_type = ncm_cfg.get("open_engage_type")
    eng_o = getattr(ncm, "EngageOpenAreaBuilder", None)
    if open_type and eng_o is not None:
        tok = normalize_token(open_type)
        enum_cls = getattr(eng_o, "EngRetTypes", None) or getattr(getattr(cam, "NcmEngageRetractBuilder", None), "EngRetTypes", None)
        mapping = {"arc": ("Arc",), "linear": ("Linear",), "plunge": ("Plunge",), "same_as_closed": ("SameAsClosed",), "none": ("None",)}
        if tok in mapping:
            res, warn = set_enum(eng_o, "EngRetType", enum_cls, mapping[tok])
            if res:
                applied["open_engage_type"] = res
            elif warn:
                warnings.append("open_engage_type: %s" % warn)

    # Retract
    retract_type = ncm_cfg.get("retract_type")
    ret_b = getattr(ncm, "RetractAreaBuilder", None)
    if retract_type and ret_b is not None:
        tok = normalize_token(retract_type)
        enum_cls = getattr(ret_b, "EngRetTypes", None) or getattr(getattr(cam, "NcmEngageRetractBuilder", None), "EngRetTypes", None)
        mapping = {"arc": ("Arc",), "linear": ("Linear",), "lift": ("Lift",), "same_as_engage": ("SameAsEngage",), "none": ("None",)}
        if tok in mapping:
            res, warn = set_enum(ret_b, "EngRetType", enum_cls, mapping[tok])
            if res:
                applied["retract_type"] = res

    # Transfer safe clearance distance
    safe_dist = ncm_cfg.get("safe_clearance_mm")
    if safe_dist is not None:
        sd = non_negative_number("safe_clearance_mm", safe_dist)
        for sub_name in ("TransferBetweenRegionsSafeDistanceBuilder", "TransferBetweenLevelsSafeDistanceBuilder", "InitialSafeDistanceBuilder"):
            sub = getattr(ncm, sub_name, None)
            if sub is not None:
                m, _w = set_scalar_checked(sub, ("Value", "DistanceBuilder"), sd)
                if m:
                    applied.setdefault("safe_clearance_mm", sd)

    # Transfer between regions type
    transfer_type = ncm_cfg.get("transfer_type")
    if transfer_type and hasattr(ncm, "TransferBetweenRegionsType"):
        tok = normalize_token(transfer_type)
        enum_cls = getattr(ncm, "TransferBetweenRegionsTypes", None)
        tmap = {
            "clearance_plane": ("ClearancePlane",),
            "previous_plane": ("PreviousPlane",),
            "direct": ("Direct",),
            "lowest_safe_z": ("LowestSafeZ",),
        }
        if tok in tmap:
            res, warn = set_enum(ncm, "TransferBetweenRegionsType", enum_cls, tmap[tok])
            if res:
                applied["transfer_type"] = res
            elif warn:
                warnings.append(warn)

    # Cutter compensation (G41/G42)
    cutcom = ncm_cfg.get("cutter_compensation")
    if cutcom is not None and hasattr(ncm, "CutcomType"):
        tok = normalize_token(cutcom)
        enum_cls = getattr(ncm, "CutcomTypes", None)
        cmap = {"none": ("None",), "all_finish": ("AllFinishPasses",), "final_finish": ("FinalFinishPass",), "on": ("AllFinishPasses",), "off": ("None",)}
        if tok in cmap:
            res, warn = set_enum(ncm, "CutcomType", enum_cls, cmap[tok])
            if res:
                applied["cutter_compensation"] = res

    return applied, warnings


def op_configure_cam_non_cutting_moves(ops, params):
    cam = ops._cam_module()
    setup = ops._cam_setup()
    op_name = safe_nx_name(ops, "operation_name", params.get("operation_name"))
    op = ops._cam_find_operation(setup, op_name)
    builder = setup.CAMOperationCollection.CreateBuilder(op)
    if builder is None:
        raise RuntimeError("NX did not return a builder for operation %s" % op_name)
    try:
        applied, warnings = apply_ncm_settings(cam, builder, params)
        valid = bool(builder.Validate())
        builder.Commit()
    finally:
        safe_destroy(builder)
    return {
        "ok": valid,
        "operation_name": op_name,
        "applied_ncm": applied,
        "warnings": warnings,
        "validation_passed": valid,
    }


def _apply_cut_params(ops, cam, builder, params, warnings):
    applied = {}
    # Depth per cut
    dpc = params.get("depth_per_cut")
    if dpc is not None:
        dpc_v = positive_number("depth_per_cut", dpc)
        dpc_set = False
        if hasattr(builder, "CutLevel") and hasattr(builder.CutLevel, "GlobalDepthPerCut"):
            cl = builder.CutLevel
            gdc = getattr(cl, "GlobalDepthPerCut", None)
            if gdc is not None:
                if hasattr(gdc, "StepoverType"):
                    set_enum(gdc, "StepoverType", getattr(gdc, "StepoverTypes", None), ("Constant",))
                dist_b = getattr(gdc, "DistanceBuilder", None)
                if dist_b is not None:
                    if hasattr(dist_b, "Intent") and hasattr(cam, "ParamValueIntent") and hasattr(cam.ParamValueIntent, "PartUnits"):
                        try:
                            dist_b.Intent = cam.ParamValueIntent.PartUnits
                        except Exception:
                            pass
                    if hasattr(dist_b, "InheritanceStatus"):
                        try:
                            dist_b.InheritanceStatus = False
                        except Exception:
                            pass
                m, _w = set_scalar_checked(gdc, ("DistanceBuilder", "Distance", "Value"), dpc_v)
                if m:
                    if callable(getattr(cl, "ApplyGlobalDepthPerCut", None)):
                        try:
                            cl.ApplyGlobalDepthPerCut()
                        except Exception:
                            pass
                    applied["depth_per_cut"] = dpc_v
                    dpc_set = True
        if not dpc_set:
            m, w = set_scalar_checked(builder, ("DepthPerCut", "MaxCutDepth", "AxialDepth"), dpc_v)
            if m:
                applied["depth_per_cut"] = dpc_v
            elif hasattr(builder, "CutParameters"):
                m2, w2 = set_scalar_checked(builder.CutParameters, ("MaxCutDepth", "DepthPerCut"), dpc_v)
                if m2:
                    applied["depth_per_cut"] = dpc_v
                elif w2:
                    warnings.append(w2)
            elif w:
                warnings.append(w)

    # Stepover
    so_mm = params.get("stepover_mm")
    so_pct = params.get("stepover_percent")
    if so_mm is not None and so_pct is not None:
        raise ValueError("specify either stepover_mm or stepover_percent, not both")
    so_owners = [
        getattr(builder, "BndStepover", None),
        getattr(getattr(builder, "DmareaMillingBuilder", None), "AmStepoverBuilder", None),
        getattr(getattr(builder, "CutParameters", None), "Stepover", None),
    ]
    so_b = next((x for x in so_owners if x is not None), None)
    if so_b is not None:
        st_types = getattr(getattr(cam, "StepoverBuilder", None), "StepoverTypes", None)
        if so_mm is not None:
            v = positive_number("stepover_mm", so_mm)
            set_enum(so_b, "StepoverType", st_types, ("Constant",))
            m, w = set_scalar_checked(so_b, ("DistanceBuilder", "Distance", "Value"), v)
            if m:
                applied["stepover_mm"] = v
            elif w:
                warnings.append(w)
        elif so_pct is not None:
            v = positive_number("stepover_percent", so_pct)
            if v > 100.0:
                raise ValueError("stepover_percent must be <= 100")
            set_enum(so_b, "StepoverType", st_types, ("PercentToolFlat", "PercentToolDiameter", "Percent"))
            m, w = set_scalar_checked(so_b, ("PercentToolFlatBuilder", "PercentBuilder", "Percent"), v)
            if m:
                applied["stepover_percent"] = v
            elif w:
                warnings.append(w)

    # Cut pattern
    cp = params.get("cut_pattern")
    if cp is not None:
        tok = normalize_token(cp)
        pmap = {
            "follow_part": ("FollowPart",),
            "follow_periphery": ("FollowPeriphery",),
            "zig": ("Zig",),
            "zig_zag": ("ZigZag",),
            "profile": ("Profile",),
            "concentric": ("Concentric", "FollowPeriphery"),
            "trochoidal": ("Trochoidal", "FollowPart"),
            "adaptive": ("AdaptiveMilling", "FollowPart"),
        }
        if tok in pmap:
            p_enum = getattr(getattr(cam, "CutPatternBuilder", None), "Types", None)
            for p_owner in (
                getattr(builder, "CutPatternBuilder", None),
                getattr(getattr(builder, "DmareaMillingBuilder", None), "AmCutPatternBuilder", None),
            ):
                if p_owner is not None:
                    r, _w = set_enum(p_owner, "CutPattern", p_enum, pmap[tok])
                    if r:
                        applied["cut_pattern"] = tok
                        break

    # Stock allowance
    cut_p = getattr(builder, "CutParameters", None)
    if cut_p is not None:
        if params.get("part_stock") is not None:
            v = non_negative_number("part_stock", params["part_stock"])
            m, w = set_scalar_checked(cut_p, ("PartStock",), v)
            if m:
                applied["part_stock"] = v
            elif w:
                warnings.append(w)
        if params.get("floor_stock") is not None:
            v = non_negative_number("floor_stock", params["floor_stock"])
            if hasattr(cut_p, "FloorSameAsPartStock"):
                try:
                    cut_p.FloorSameAsPartStock = False
                except Exception:
                    pass
            m, w = set_scalar_checked(cut_p, ("FloorStock", "PartFloorStock"), v)
            if m:
                applied["floor_stock"] = v
            elif w:
                warnings.append(w)
        # Reference tool for rest milling / flowcut ref tool
        ref_tool_name = params.get("reference_tool_name")
        if ref_tool_name and hasattr(cut_p, "ReferenceTool"):
            try:
                ref_t = ops._cam_setup().CAMGroupCollection.FindObject(str(ref_tool_name))
                cut_p.ReferenceTool = ref_t
                applied["reference_tool_name"] = str(ref_tool_name)
            except Exception as exc:
                warnings.append("reference_tool: %s" % exc)

    # IPW usage (3D rest milling)
    if params.get("use_ipw") and cut_p is not None and hasattr(cut_p, "IpwType"):
        ipw_enum = getattr(cut_p, "IpwTypes", None)
        res, _w = set_enum(cut_p, "IpwType", ipw_enum, ("ThreeDimensional", "Use3d", "LevelBased"))
        if res:
            applied["use_ipw"] = res

    return applied


def _read_tool_diameter(ops, setup, tool_name):
    try:
        t = setup.CAMGroupCollection.FindObject(tool_name)
        uf = get_uf_session()
        return float(uf.Param.AskDoubleValue(t.Tag, 1000))
    except Exception:
        return 10.0


def op_create_cam_3axis_operation(ops, params):
    """Create & configure any 2.5D/3-axis milling operation with optional material DB lookup + NCM."""
    cam = ops._cam_module()
    session = ops.NXOpen.Session.GetSession()
    setup = ops._cam_setup()
    work = ops._work_part()

    op_type = normalize_3axis_op_type(params.get("operation_type"))
    name = safe_nx_name(ops, "name", params.get("name", "MCP_%s" % op_type.upper()))
    tool_name = safe_nx_name(ops, "tool_name", params.get("tool_name", "T01_END_MILL"))

    # Auto-fill cutting parameters from material DB when `material` given and RPM/feed omitted
    eff_params = dict(params)
    mat_rec = None
    if params.get("material"):
        t_dia = _read_tool_diameter(ops, setup, tool_name)
        flutes = int(params.get("flute_count", 4))
        mat_rec = recommend_cutting_parameters(
            material=params["material"],
            operation_category=op_type,
            tool_diameter=t_dia,
            flute_count=flutes,
            tool_material=params.get("tool_material", "coated_carbide"),
            max_spindle_rpm=params.get("max_spindle_rpm", 12000.0),
        )
        for key in ("spindle_rpm", "cut_feed", "engage_feed", "depth_per_cut", "stepover_percent", "part_stock", "floor_stock"):
            if eff_params.get(key) is None and mat_rec.get(key) is not None:
                if key == "stepover_percent" and eff_params.get("stepover_mm") is not None:
                    continue
                eff_params[key] = mat_rec[key]

    template_type, template_subtype = resolve_template(
        session, cam, "Operation", _OP_TEMPLATES_3AXIS[op_type]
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
    assignments = {}
    applied_params = {}
    applied_ncm = {}
    feeds = {}
    validation = True

    if builder is not None:
        try:
            body_indices = eff_params.get("part_body_indices")
            if body_indices:
                bodies = list(work.Bodies)
                p_objs = [bodies[int(i)] for i in body_indices]
                if hasattr(builder, "PartGeometry"):
                    assignments["part_geometry"] = ops._cam_append_geometry(builder, "PartGeometry", p_objs)

            for rname, prop, pkey in (
                ("cut_area", "CutAreaGeometry", "cut_area_face_selectors"),
                ("wall", "WallGeometry", "wall_face_selectors"),
                ("check", "CheckGeometry", "check_face_selectors"),
            ):
                sels = eff_params.get(pkey)
                if sels:
                    faces = ops._cam_face_objects(work, eff_params, sels)
                    if faces and hasattr(builder, prop):
                        assignments[rname] = ops._cam_append_geometry(builder, prop, faces)

            applied_params = _apply_cut_params(ops, cam, builder, eff_params, warnings)
            if eff_params.get("engage_feed") is not None and hasattr(builder, "FeedsBuilder"):
                feed_unit = getattr(getattr(cam, "FeedRateUnit", None), "PerMinute", None)
                if hasattr(builder.FeedsBuilder, "FeedEngageBuilder"):
                    ops._cam_set_inheritable_value(
                        builder.FeedsBuilder, "FeedEngageBuilder",
                        positive_number("engage_feed", eff_params["engage_feed"]), feed_unit,
                    )
                    applied_params["engage_feed"] = float(eff_params["engage_feed"])
            feeds = ops._cam_configure_feeds(cam, builder, eff_params)

            ncm_cfg = eff_params.get("ncm")
            if isinstance(ncm_cfg, dict):
                applied_ncm, ncm_w = apply_ncm_settings(cam, builder, ncm_cfg)
                warnings.extend(ncm_w)

            validation = bool(builder.Validate())
            builder.Commit()
        finally:
            safe_destroy(builder)
    else:
        # Fallback for NX 2412 ops where CreateBuilder returns None (e.g. AREA_MILL / FLOW_MILL_*)
        warnings.append("CreateBuilder returned None for %s/%s; using template defaults + UF feed setup" % (template_type, template_subtype))
        try:
            uf = get_uf_session()
            if eff_params.get("spindle_rpm") is not None:
                uf.Param.SetDoubleValue(op.Tag, 1009, float(eff_params["spindle_rpm"]))
                feeds["spindle_rpm"] = float(eff_params["spindle_rpm"])
        except Exception as exc:
            warnings.append("uf_param_fallback: %s" % exc)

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
        "validation_passed": validation,
        "material_recommendation": mat_rec,
        "assignments": assignments,
        "parameters": applied_params,
        "ncm": applied_ncm,
        "feeds": feeds,
        "warnings": warnings,
        "toolpath_generated": bool(op_rec.get("path_exists")),
        "generation_report": gen_report,
        "operation": op_rec,
    }
