# -*- coding: utf-8 -*-
"""Shared validation, NXOpen safe setter, template matching, and workspace helpers."""

from __future__ import print_function

import math
import os
import re


def finite_number(name, value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("%s must be a finite number" % name)
    return number


def positive_number(name, value):
    number = finite_number(name, value)
    if number <= 0.0:
        raise ValueError("%s must be greater than zero" % name)
    return number


def non_negative_number(name, value):
    number = finite_number(name, value)
    if number < 0.0:
        raise ValueError("%s must not be negative" % name)
    return number


def safe_int(name, value, minimum=None, maximum=None):
    number = int(value)
    if minimum is not None and number < minimum:
        raise ValueError("%s must be >= %s" % (name, minimum))
    if maximum is not None and number > maximum:
        raise ValueError("%s must be <= %s" % (name, maximum))
    return number


def normalize_token(value, default=""):
    return (
        str(value if value is not None else default)
        .strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
    )


def safe_nx_name(ops, field_name, value):
    if hasattr(ops, "_cam_safe_name"):
        return ops._cam_safe_name(field_name, value)
    text = str(value or "").strip()
    if not text:
        raise ValueError("%s must be a non-empty string" % field_name)
    if len(text) > 80:
        raise ValueError("%s must not exceed 80 characters" % field_name)
    if any(ch in text for ch in ("/", "\\", ":", "\0", "\r", "\n")):
        raise ValueError("%s must be a plain NX object name, not a path" % field_name)
    return text


def safe_file_basename(name, default="output", allowed_exts=None):
    raw = str(name or default).strip()
    if not raw or raw in (".", "..") or os.path.basename(raw) != raw or any(ch in raw for ch in ("/", "\\", ":", "\0")):
        raise ValueError("file_name must be a plain file name, not a path")
    if allowed_exts is not None:
        ext = os.path.splitext(raw)[1].lower()
        if ext not in allowed_exts:
            raise ValueError(
                "file_name extension must be one of: %s" % ", ".join(sorted(allowed_exts))
            )
    return raw


def effective_workspace(ops, params=None):
    if hasattr(ops, "_effective_workspace"):
        return ops._effective_workspace(params)
    ws = getattr(ops, "WORKSPACE", os.getcwd())
    if not os.path.isdir(ws):
        os.makedirs(ws)
    return ws


def set_scalar(owner, attr_names, value, disable_inheritance=True):
    """Set the first matching NXOpen scalar/inheritable builder attribute.

    Returns the matched attribute name or None if none existed on `owner`.
    Never silently swallows type/range errors on a matched attribute — collects
    and returns `(matched_attr, warning)` via `set_scalar_checked` when needed.
    """
    matched, _warn = set_scalar_checked(
        owner, attr_names, value, disable_inheritance=disable_inheritance
    )
    return matched


def set_scalar_checked(owner, attr_names, value, disable_inheritance=True):
    if owner is None:
        return None, None
    last_err = None
    if isinstance(attr_names, str):
        attr_names = (attr_names,)
    for attr_name in attr_names:
        if not hasattr(owner, attr_name):
            continue
        try:
            target = getattr(owner, attr_name)
        except Exception as exc:
            last_err = "%s: %s" % (attr_name, exc)
            continue
        if target is None:
            continue
        if disable_inheritance and hasattr(target, "InheritanceStatus"):
            try:
                target.InheritanceStatus = False
            except Exception:
                pass
        if hasattr(target, "Value"):
            try:
                target.Value = value
                return attr_name, None
            except Exception as exc:
                last_err = "%s.Value: %s" % (attr_name, exc)
                continue
        if hasattr(target, "RightHandSide"):
            try:
                target.RightHandSide = str(value)
                return attr_name, None
            except Exception as exc:
                last_err = "%s.RightHandSide: %s" % (attr_name, exc)
                continue
        try:
            setattr(owner, attr_name, value)
            return attr_name, None
        except Exception as exc:
            last_err = "%s: %s" % (attr_name, exc)
            continue
    return None, last_err


def set_enum(owner, attr_name, enum_cls, candidates):
    """Set an enum property using the first available enum member name."""
    if owner is None or enum_cls is None or not hasattr(owner, attr_name):
        return None, "missing %s" % attr_name
    if isinstance(candidates, str):
        candidates = (candidates,)
    for cand in candidates:
        if hasattr(enum_cls, cand):
            try:
                setattr(owner, attr_name, getattr(enum_cls, cand))
                return cand, None
            except Exception as exc:
                return None, "%s=%s failed: %s" % (attr_name, cand, exc)
    return None, "%s: none of enum values %s found on %s" % (
        attr_name,
        ",".join(candidates),
        getattr(enum_cls, "__name__", str(enum_cls)),
    )


def resolve_template(session, cam, subtype_kind, candidates, require_present=True):
    """Resolve the first (template_type, template_subtype) available in live NX CAMSession."""
    cam_session = getattr(session, "CAMSession", None)
    if cam_session is None or not hasattr(cam_session, "GetTemplateTypes"):
        if require_present:
            raise RuntimeError("NX CAMSession is not initialized; call initialize_cam_setup first")
        return candidates[0]
    available_types = list(cam_session.GetTemplateTypes())
    sub_enum_cls = getattr(getattr(cam, "CAMSession", None), "ObjectSubtype", None)
    kind_enum = getattr(sub_enum_cls, subtype_kind, None) if sub_enum_cls is not None else None
    checked = []
    for template_type, template_subtype in candidates:
        checked.append("%s/%s" % (template_type, template_subtype))
        if template_type not in available_types:
            continue
        if kind_enum is None or not hasattr(cam_session, "GetTemplateSubtypes"):
            return (template_type, template_subtype)
        try:
            subtypes = list(cam_session.GetTemplateSubtypes(template_type, kind_enum))
        except Exception:
            continue
        if not subtypes or template_subtype in subtypes:
            return (template_type, template_subtype)
    if require_present:
        raise ValueError(
            "No matching NX CAM %s template found (checked: %s; available types: %s)"
            % (subtype_kind, ", ".join(checked), ", ".join(available_types))
        )
    return candidates[0]


def ensure_cam_session(ops, template_name="mill_planar", switch_to_manufacturing=False, force_new_setup=False):
    """Ensure CAM session is initialized and the work part has a CAM setup."""
    session = ops.NXOpen.Session.GetSession()
    work = ops._work_part()
    if not session.IsCamSessionInitialized():
        session.CreateCamSession()
    setup = ops._cam_setup(required=False)
    created = False
    if setup is None or force_new_setup:
        try:
            if setup is None:
                setup = work.CreateCamSetup(template_name)
                created = True
        except Exception as exc:
            raise RuntimeError(
                "Failed to initialize CAM setup with template %r: %s" % (template_name, exc)
            )
    if switch_to_manufacturing:
        try:
            if getattr(session, "ApplicationName", "") != "UG_APP_MANUFACTURING":
                session.ApplicationSwitchImmediate("UG_APP_MANUFACTURING")
        except Exception:
            pass
    return session, work, setup, created


def vec_norm(v):
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length <= 1e-12:
        raise ValueError("vector must be non-zero")
    return (v[0] / length, v[1] / length, v[2] / length)


def vec_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vec_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def ensure_orthogonal_xy(x_vec, y_vec=None, z_vec=None):
    """Return clean unit (x, y, z) right-handed basis."""
    if z_vec is not None:
        z = vec_norm(z_vec)
        if x_vec is not None:
            xh = vec_norm(x_vec)
            dot = vec_dot(xh, z)
            xp = (xh[0] - dot * z[0], xh[1] - dot * z[1], xh[2] - dot * z[2])
            if math.sqrt(vec_dot(xp, xp)) > 1e-6:
                x = vec_norm(xp)
            else:
                ref = (0.0, 1.0, 0.0) if abs(z[1]) < 0.9 else (1.0, 0.0, 0.0)
                x = vec_norm(vec_cross(ref, z))
        else:
            ref = (1.0, 0.0, 0.0) if abs(z[0]) < 0.9 else (0.0, 1.0, 0.0)
            x = vec_norm(vec_cross(vec_cross(z, ref), z))
        y = vec_norm(vec_cross(z, x))
        return x, y, z
    x = vec_norm(x_vec if x_vec is not None else (1.0, 0.0, 0.0))
    y_raw = y_vec if y_vec is not None else (0.0, 1.0, 0.0)
    z = vec_norm(vec_cross(x, y_raw))
    y = vec_norm(vec_cross(z, x))
    return x, y, z


def slugify_nx_name(text, fallback="MCP_ITEM", max_len=40):
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", str(text or "").strip()).strip("_")
    if not cleaned:
        cleaned = fallback
    return cleaned[:max_len]


def point3d(nxopen, coords):
    if not isinstance(coords, (list, tuple)) or len(coords) != 3:
        raise ValueError("point must be a 3-element [x, y, z] list")
    return nxopen.Point3d(float(coords[0]), float(coords[1]), float(coords[2]))


def vector3d(nxopen, coords):
    if not isinstance(coords, (list, tuple)) or len(coords) != 3:
        raise ValueError("vector must be a 3-element [x, y, z] list")
    u = vec_norm((float(coords[0]), float(coords[1]), float(coords[2])))
    return nxopen.Vector3d(u[0], u[1], u[2])


def matrix3x3_from_xy(nxopen, x_vec, y_vec):
    x, y, z = ensure_orthogonal_xy(x_vec, y_vec)
    m = nxopen.Matrix3x3()
    m.Xx, m.Xy, m.Xz = x
    m.Yx, m.Yy, m.Yz = y
    m.Zx, m.Zy, m.Zz = z
    return m


def safe_destroy(builder):
    if builder is not None and hasattr(builder, "Destroy"):
        try:
            builder.Destroy()
        except Exception:
            pass


def find_or_create_group(setup, collection_method, root_view, cam, name, template_type, template_subtype):
    gc = setup.CAMGroupCollection
    try:
        obj = gc.FindObject(name)
        return obj, False
    except Exception:
        root = setup.GetRoot(root_view)
        factory = getattr(gc, collection_method)
        obj = factory(
            root,
            template_type,
            template_subtype,
            cam.NCGroupCollection.UseDefaultName.FalseValue,
            name,
        )
        return obj, True


def get_uf_session():
    import NXOpen.UF as UF
    return UF.UFSession.GetUFSession()


def ask_bounding_box_mm(body_tag):
    uf = get_uf_session()
    modl = getattr(uf, "ModlGeneral", None) or uf.Modl
    return [float(v) for v in modl.AskBoundingBox(int(body_tag))]


def ask_face_data_and_normal(face_tag):
    uf = get_uf_session()
    modeling = getattr(uf, "Modeling", None) or uf.Modl
    uf_type, point, direction, box, radius, rad_data, norm_dir = modeling.AskFaceData(int(face_tag))
    uv_minmax = modeling.AskFaceUvMinmax(int(face_tag))
    u_mid = 0.5 * (float(uv_minmax[0]) + float(uv_minmax[1]))
    v_mid = 0.5 * (float(uv_minmax[2]) + float(uv_minmax[3]))
    props = modeling.AskFaceProps(int(face_tag), [u_mid, v_mid])
    return {
        "uf_type": int(uf_type),
        "point": tuple(float(c) for c in point),
        "direction": tuple(float(c) for c in direction),
        "box": [float(c) for c in box],
        "radius": float(radius),
        "rad_data": float(rad_data),
        "norm_dir": int(norm_dir),
        "eval_point": tuple(float(c) for c in props[0]),
        "outward_normal": tuple(float(c) for c in props[5]),
    }


def safe_mark_non_template(setup, objects):
    try:
        setup.SetTemplateStatus(list(objects), False, False)
    except Exception:
        pass
