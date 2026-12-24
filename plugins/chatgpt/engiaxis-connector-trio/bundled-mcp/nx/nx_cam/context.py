# -*- coding: utf-8 -*-
"""Multi-setup / Multi-MCS (G54-G59, tilted local MCS), Workpiece, Method & operation lifecycle."""

from __future__ import print_function

import math

from nx_cam._helpers import (
    ask_bounding_box_mm,
    ensure_cam_session,
    ensure_orthogonal_xy,
    find_or_create_group,
    non_negative_number,
    normalize_token,
    point3d,
    positive_number,
    resolve_template,
    safe_destroy,
    safe_int,
    safe_mark_non_template,
    safe_nx_name,
    set_enum,
    set_scalar_checked,
)


def _create_csys(nxopen, work, origin, x_axis, y_axis):
    x_u, y_u, _z_u = ensure_orthogonal_xy(x_axis, y_axis)
    return work.CoordinateSystems.CreateCoordinateSystem(
        point3d(nxopen, origin),
        nxopen.Vector3d(x_u[0], x_u[1], x_u[2]),
        nxopen.Vector3d(y_u[0], y_u[1], y_u[2]),
    )


def _euler_zyx_to_xy(a_deg=0.0, b_deg=0.0, c_deg=0.0):
    """Build rotated X and Y basis vectors from intrinsic Z-Y-X / A-B-C angles (degrees)."""
    ax, by, cz = math.radians(float(a_deg)), math.radians(float(b_deg)), math.radians(float(c_deg))
    ca, sa = math.cos(ax), math.sin(ax)
    cb, sb = math.cos(by), math.sin(by)
    cc, sc = math.cos(cz), math.sin(cz)
    # R = Rz(c) * Ry(b) * Rx(a)
    x_vec = (cc * cb, sc * cb, -sb)
    y_vec = (cc * sb * sa - sc * ca, sc * sb * sa + cc * ca, cb * sa)
    return x_vec, y_vec


def configure_orient_mcs(ops, setup, mcs_group, origin, x_axis, y_axis, fixture_offset=1, clearance_z=None):
    nxopen = ops.NXOpen
    work = ops._work_part()
    gc = setup.CAMGroupCollection
    factory = getattr(gc, "CreateMillOrientGeomBuilder", None) or getattr(gc, "CreateOrientGeometryBuilder", None)
    if factory is None:
        raise RuntimeError("NX CAMGroupCollection has no orient geometry builder")
    builder = factory(mcs_group)
    warnings = []
    try:
        csys = _create_csys(nxopen, work, origin, x_axis, y_axis)
        if hasattr(builder, "Mcs"):
            builder.Mcs = csys
        if hasattr(builder, "FixtureOffsetBuilder"):
            fo = builder.FixtureOffsetBuilder
            if hasattr(fo, "Value"):
                fo.Value = int(fixture_offset)
        if clearance_z is not None and hasattr(builder, "TransferClearanceBuilder"):
            cb = builder.TransferClearanceBuilder
            # Set clearance plane at Z = clearance_z in MCS coordinates
            try:
                cb.ClearanceType = cb.ClearanceTypes.Plane
                x_u, y_u, z_u = ensure_orthogonal_xy(x_axis, y_axis)
                p0 = (
                    float(origin[0]) + z_u[0] * float(clearance_z),
                    float(origin[1]) + z_u[1] * float(clearance_z),
                    float(origin[2]) + z_u[2] * float(clearance_z),
                )
                n_vec = nxopen.Vector3d(z_u[0], z_u[1], z_u[2])
                plane = work.Planes.CreatePlane(
                    point3d(nxopen, p0), n_vec, nxopen.SmartObject.UpdateOption.WithinModeling
                )
                cb.PlaneXform = plane
            except Exception as exc:
                warnings.append("clearance_plane: %s" % exc)
        builder.Commit()
    finally:
        safe_destroy(builder)
    safe_mark_non_template(setup, [mcs_group])
    return warnings


def configure_workpiece(ops, setup, wp_group, part_body_indices=None, blank_body_indices=None, check_body_indices=None, blank_mode="auto_block", blank_offset=2.0, blank_offsets=None):
    cam = ops._cam_module()
    work = ops._work_part()
    gc = setup.CAMGroupCollection
    bodies = list(work.Bodies)
    warnings = []
    if not hasattr(gc, "CreateMillGeomBuilder"):
        raise RuntimeError("NX CAMGroupCollection has no CreateMillGeomBuilder")
    builder = gc.CreateMillGeomBuilder(wp_group)
    try:
        if part_body_indices:
            p_objs = []
            for i in part_body_indices:
                idx = safe_int("part_body_index", i, 0, len(bodies) - 1)
                p_objs.append(bodies[idx])
            if hasattr(builder, "PartGeometry"):
                ops._cam_append_geometry(builder, "PartGeometry", p_objs)
        if check_body_indices:
            c_objs = []
            for i in check_body_indices:
                idx = safe_int("check_body_index", i, 0, len(bodies) - 1)
                c_objs.append(bodies[idx])
            if hasattr(builder, "CheckGeometry"):
                ops._cam_append_geometry(builder, "CheckGeometry", c_objs)
        blank = getattr(builder, "BlankGeometry", None)
        types_cls = getattr(getattr(cam, "GeometryGroup", None), "BlankDefinitionTypes", None)
        if blank_body_indices:
            b_objs = []
            for i in blank_body_indices:
                idx = safe_int("blank_body_index", i, 0, len(bodies) - 1)
                b_objs.append(bodies[idx])
            if blank is not None:
                if hasattr(blank, "BlankDefinitionType") and types_cls is not None and hasattr(types_cls, "FromGeometry"):
                    blank.BlankDefinitionType = types_cls.FromGeometry
                ops._cam_append_geometry(builder, "BlankGeometry", b_objs)
        elif blank is not None and hasattr(blank, "BlankDefinitionType"):
            mode = normalize_token(blank_mode, "auto_block")
            if mode == "offset_from_part":
                set_enum(blank, "BlankDefinitionType", types_cls, ("OffsetFromPart",))
                set_scalar_checked(blank, ("PartOffset", "BlankPartOffset"), non_negative_number("blank_offset", blank_offset))
            elif mode == "bounding_cylinder":
                set_enum(blank, "BlankDefinitionType", types_cls, ("BoundingCylinder",))
                set_scalar_checked(blank, ("BlankPartOffset", "RadialOffset", "PartOffset"), non_negative_number("blank_offset", blank_offset))
            else:
                set_enum(blank, "BlankDefinitionType", types_cls, ("AutoBlock",))
                if isinstance(blank_offsets, dict):
                    off_default = non_negative_number("blank_offset", blank_offset)
                    key_map = (
                        (("xp", "positive_x"), "AutoBlockOffsetPositiveX"),
                        (("xm", "negative_x"), "AutoBlockOffsetNegativeX"),
                        (("yp", "positive_y"), "AutoBlockOffsetPositiveY"),
                        (("ym", "negative_y"), "AutoBlockOffsetNegativeY"),
                        (("zp", "positive_z"), "AutoBlockOffsetPositiveZ"),
                        (("zm", "negative_z"), "AutoBlockOffsetNegativeZ"),
                    )
                    for keys, attr in key_map:
                        val = None
                        for k in keys:
                            if k in blank_offsets:
                                val = non_negative_number(k, blank_offsets[k])
                                break
                        set_scalar_checked(blank, (attr,), off_default if val is None else val)
                else:
                    off = non_negative_number("blank_offset", blank_offset)
                    for attr in (
                        "AutoBlockOffsetPositiveX", "AutoBlockOffsetNegativeX",
                        "AutoBlockOffsetPositiveY", "AutoBlockOffsetNegativeY",
                        "AutoBlockOffsetPositiveZ", "AutoBlockOffsetNegativeZ",
                    ):
                        set_scalar_checked(blank, (attr,), off)
        builder.Commit()
    except Exception as exc:
        warnings.append("workpiece: %s" % exc)
        raise
    finally:
        safe_destroy(builder)
    safe_mark_non_template(setup, [wp_group])
    return warnings


def op_create_cam_mcs_setup(ops, params):
    """Create/update a non-template Program + Method + MCS (G54-G59 / tilted) + Workpiece context."""
    cam = ops._cam_module()
    template_type = str(params.get("template_name") or "mill_planar").strip()
    session, work, setup, setup_created = ensure_cam_session(
        ops,
        template_name=template_type,
        switch_to_manufacturing=bool(params.get("switch_to_manufacturing", False)),
    )
    prog_name = safe_nx_name(ops, "program_name", params.get("program_name", "MCP_PROGRAM"))
    method_name = safe_nx_name(ops, "method_name", params.get("method_name", "MCP_METHOD"))
    mcs_name = safe_nx_name(ops, "mcs_name", params.get("mcs_name", "MCP_MCS_G54"))
    wp_name = safe_nx_name(ops, "geometry_name", params.get("geometry_name", "MCP_WORKPIECE"))
    fixture_offset = safe_int("fixture_offset", params.get("fixture_offset", 1), 1, 99)

    origin = params.get("origin")
    if origin is None:
        # Auto-place at top-center of part body 0
        bodies = list(work.Bodies)
        if bodies:
            bb = ask_bounding_box_mm(bodies[0].Tag)
            origin = [0.5 * (bb[0] + bb[3]), 0.5 * (bb[1] + bb[4]), bb[5]]
        else:
            origin = [0.0, 0.0, 0.0]

    if params.get("x_axis") or params.get("y_axis"):
        x_axis = params.get("x_axis", [1.0, 0.0, 0.0])
        y_axis = params.get("y_axis", [0.0, 1.0, 0.0])
    elif any(params.get(k) is not None for k in ("tilt_a_deg", "tilt_b_deg", "tilt_c_deg")):
        x_axis, y_axis = _euler_zyx_to_xy(
            params.get("tilt_a_deg", 0.0),
            params.get("tilt_b_deg", 0.0),
            params.get("tilt_c_deg", 0.0),
        )
    else:
        x_axis, y_axis = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]

    tt_geom, st_mcs = resolve_template(
        session, cam, "Geometry",
        [("mill_planar", "MCS"), ("mill_contour", "MCS"), ("hole_making", "MCS")],
        require_present=False,
    )
    tt_wp, st_wp = resolve_template(
        session, cam, "Geometry",
        [("mill_planar", "WORKPIECE"), ("mill_contour", "WORKPIECE"), ("hole_making", "WORKPIECE")],
        require_present=False,
    )

    prog, prog_new = find_or_create_group(
        setup, "CreateProgram", cam.CAMSetup.View.ProgramOrder, cam, prog_name, tt_geom, "PROGRAM"
    )
    meth_sub = str(params.get("method_subtype") or "METHOD").strip().upper()
    tt_m, st_m = resolve_template(
        session, cam, "Method",
        [(tt_geom, meth_sub), ("mill_planar", "MILL_ROUGH"), ("mill_planar", "METHOD")],
        require_present=False,
    )
    meth, meth_new = find_or_create_group(
        setup, "CreateMethod", cam.CAMSetup.View.MachineMethod, cam, method_name, tt_m, st_m
    )

    parent_mcs_name = params.get("parent_mcs_name")
    gc = setup.CAMGroupCollection
    try:
        mcs = gc.FindObject(mcs_name)
        mcs_new = False
    except Exception:
        parent_geom = gc.FindObject(parent_mcs_name) if parent_mcs_name else setup.GetRoot(cam.CAMSetup.View.Geometry)
        mcs = gc.CreateGeometry(
            parent_geom, tt_geom, st_mcs,
            cam.NCGroupCollection.UseDefaultName.FalseValue, mcs_name,
        )
        mcs_new = True

    mcs_warnings = configure_orient_mcs(
        ops, setup, mcs, origin, x_axis, y_axis,
        fixture_offset=fixture_offset,
        clearance_z=params.get("clearance_z", 30.0),
    )

    try:
        wp = gc.FindObject(wp_name)
        wp_new = False
    except Exception:
        wp = gc.CreateGeometry(
            mcs, tt_wp, st_wp,
            cam.NCGroupCollection.UseDefaultName.FalseValue, wp_name,
        )
        wp_new = True

    wp_warnings = configure_workpiece(
        ops, setup, wp,
        part_body_indices=params.get("part_body_indices", [0] if list(work.Bodies) else None),
        blank_body_indices=params.get("blank_body_indices"),
        check_body_indices=params.get("check_body_indices"),
        blank_mode=params.get("blank_mode", "auto_block"),
        blank_offset=params.get("blank_offset", 2.0),
        blank_offsets=params.get("blank_offsets"),
    )
    safe_mark_non_template(setup, [prog, meth, mcs, wp])

    return {
        "ok": True,
        "setup_created": setup_created,
        "program_name": prog_name,
        "method_name": method_name,
        "mcs_name": mcs_name,
        "geometry_name": wp_name,
        "fixture_offset": fixture_offset,
        "wcs_code": "G%d" % (53 + fixture_offset) if 1 <= fixture_offset <= 6 else "G54.1 P%d" % fixture_offset,
        "origin": [round(float(v), 4) for v in origin],
        "x_axis": [round(float(v), 5) for v in x_axis],
        "y_axis": [round(float(v), 5) for v in y_axis],
        "clearance_z": params.get("clearance_z", 30.0),
        "created": {"program": prog_new, "method": meth_new, "mcs": mcs_new, "workpiece": wp_new},
        "warnings": mcs_warnings + wp_warnings,
    }


def op_list_cam_mcs_setups(ops, _params):
    cam = ops._cam_module()
    setup = ops._cam_setup()
    root = setup.GetRoot(cam.CAMSetup.View.Geometry)
    mcs_list = []

    def walk(node, depth=0):
        if depth > 8:
            return
        try:
            members = list(node.GetMembers())
        except Exception:
            return
        for m in members:
            cls_name = type(m).__name__
            if "OrientGeometry" in cls_name or "MCS" in str(getattr(m, "Name", "")).upper():
                fo = None
                orig = None
                try:
                    gb = setup.CAMGroupCollection.CreateMillOrientGeomBuilder(m)
                    try:
                        if hasattr(gb, "FixtureOffsetBuilder") and hasattr(gb.FixtureOffsetBuilder, "Value"):
                            fo = int(gb.FixtureOffsetBuilder.Value)
                        if hasattr(gb, "Mcs") and gb.Mcs is not None:
                            o = gb.Mcs.Origin
                            orig = [round(o.X, 3), round(o.Y, 3), round(o.Z, 3)]
                    finally:
                        safe_destroy(gb)
                except Exception:
                    pass
                mcs_list.append(
                    {
                        "name": m.Name,
                        "type": cls_name,
                        "fixture_offset": fo,
                        "origin": orig,
                        "children": [c.Name for c in getattr(m, "GetMembers", lambda: [])()],
                    }
                )
            walk(m, depth + 1)

    walk(root)
    return {"ok": True, "count": len(mcs_list), "mcs_setups": mcs_list}


def op_manage_cam_operation(ops, params):
    """Manage CAM operation lifecycle: suppress, unsuppress, rename, delete, copy, or move_to_program."""
    cam = ops._cam_module()
    setup = ops._cam_setup()
    op_name = safe_nx_name(ops, "operation_name", params.get("operation_name"))
    action = normalize_token(params.get("action"))
    op = ops._cam_find_operation(setup, op_name)
    valid_actions = ("suppress", "unsuppress", "rename", "delete", "copy", "move_to_program")
    if action not in valid_actions:
        raise ValueError("action must be one of: %s" % ", ".join(valid_actions))

    if action == "suppress":
        if hasattr(setup, "SuppressObjects"):
            setup.SuppressObjects([op])
        elif hasattr(op, "SetSuppressed"):
            op.SetSuppressed(True)
        else:
            uf = ops.NXOpen.UF.UFSession.GetUFSession()
            uf.Obj.SetBlankStatus(op.Tag, 1)
        return {"ok": True, "action": action, "operation_name": op_name}

    if action == "unsuppress":
        if hasattr(setup, "UnsuppressObjects"):
            setup.UnsuppressObjects([op])
        elif hasattr(op, "SetSuppressed"):
            op.SetSuppressed(False)
        return {"ok": True, "action": action, "operation_name": op_name}

    if action == "rename":
        new_name = safe_nx_name(ops, "new_name", params.get("new_name"))
        op.SetName(new_name)
        return {"ok": True, "action": action, "old_name": op_name, "new_name": new_name}

    if action == "delete":
        session = ops.NXOpen.Session.GetSession()
        mark = session.SetUndoMark(ops.NXOpen.Session.MarkVisibility.Visible, "MCP delete CAM op")
        session.UpdateManager.AddObjectsToDeleteList([op])
        session.UpdateManager.DoUpdate(mark)
        return {"ok": True, "action": action, "deleted": op_name}

    if action == "copy":
        target_prog_name = params.get("target_program_name")
        target_prog = (
            setup.CAMGroupCollection.FindObject(target_prog_name)
            if target_prog_name
            else op.GetParent(cam.CAMSetup.View.ProgramOrder)
        )
        copied = list(setup.CopyObjects(cam.CAMSetup.View.ProgramOrder, [op], target_prog, cam.CAMSetup.Paste.Inside))
        new_names = [c.Name for c in copied]
        if params.get("new_name") and copied:
            rn = safe_nx_name(ops, "new_name", params.get("new_name"))
            copied[0].SetName(rn)
            new_names = [rn]
        return {"ok": True, "action": action, "source": op_name, "copied_names": new_names}

    # move_to_program
    target_prog_name = safe_nx_name(ops, "target_program_name", params.get("target_program_name"))
    target_prog = setup.CAMGroupCollection.FindObject(target_prog_name)
    setup.MoveObjects(cam.CAMSetup.View.ProgramOrder, [op], target_prog, cam.CAMSetup.Paste.Inside)
    return {"ok": True, "action": action, "operation_name": op_name, "target_program_name": target_prog_name}
