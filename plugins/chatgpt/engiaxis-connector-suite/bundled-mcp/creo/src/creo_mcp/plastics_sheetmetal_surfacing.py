"""Creo Closed-Source Package D: Organic NURBS Surfacing, Plastic Enclosures, FMX STEP Edit & Sheetmetal Batch DXF."""

from __future__ import annotations

import csv
import datetime
import json
import math
import re
from functools import partial
from pathlib import Path
from typing import Any

from . import assembly_workflows, modeling_toolkit
from .catalog import BOOLEAN, DESTINATION, DIRECTORY, NUMBER, POSITIVE, STRING, binding, choices, schema
from .creoson import CreosonError
from .native_schema import ENTITY_ID
from .skeleton_tools import ASSEMBLY, NAME, TEMPLATE, helper_protocol, request_json

POINT2 = modeling_toolkit.POINT2
POINT3 = modeling_toolkit.POINT3
PLANAR_REF = modeling_toolkit.PLANAR_REF
FLEX_PLANAR_REF = {"oneOf": [modeling_toolkit.DATUM_NAME, PLANAR_REF]}


def _norm_plane(ref):
    if isinstance(ref, str):
        return {"datum_name": ref}
    if isinstance(ref, dict):
        return ref
    raise CreosonError("Plane reference is required (datum name string or planar reference dict).")
ORIENT_REF = modeling_toolkit.ORIENT_REF
SECTION = modeling_toolkit.SECTION
MODEL_PART = TEMPLATE
SURFACE_ID_LIST = {"type": "array", "items": ENTITY_ID, "minItems": 1, "maxItems": 2048, "uniqueItems": True}
SIMPLE_SECTION = {
    "type": "object",
    "properties": {
        "kind": choices("rectangle", "circle", "polygon", "polyline"),
        "center_mm": POINT2,
        "corner_a_mm": POINT2,
        "corner_b_mm": POINT2,
        "width_mm": POSITIVE,
        "height_mm": POSITIVE,
        "radius_mm": POSITIVE,
        "diameter_mm": POSITIVE,
        "points_mm": {"type": "array", "items": POINT2, "minItems": 3, "maxItems": 1024},
    },
    "required": ["kind"],
    "additionalProperties": False,
}

# Control point grid: list of U rows, each row is a list of V 3D points [x, y, z]
CONTROL_ROW = {"type": "array", "items": POINT3, "minItems": 2, "maxItems": 256}
CONTROL_GRID = {"type": "array", "items": CONTROL_ROW, "minItems": 2, "maxItems": 256}

PROFILE_STATION = schema(
    {
        "z_mm": NUMBER,
        "rx_mm": POSITIVE,
        "ry_mm": POSITIVE,
        "offset_x_mm": NUMBER,
        "offset_y_mm": NUMBER,
        "superellipse_n": {"type": "number", "minimum": 0.5, "maximum": 12.0},
        "twist_deg": NUMBER,
    },
    ("z_mm", "rx_mm"),
)

BATCH_PART_ITEM = {
    "oneOf": [
        TEMPLATE,
        schema(
            {
                "model": TEMPLATE,
                "quantity": {"type": "integer", "minimum": 1, "maximum": 100000},
                "material": STRING,
                "fixed_surface_id": ENTITY_ID,
            },
            ("model",),
        ),
    ]
}

# Standard thermoplastics mechanical data for cantilever snap-fit DFM (BASF/Bayer guidelines)
PLASTIC_MATERIALS: dict[str, dict[str, float]] = {
    "ABS": {"allowable_strain": 0.020, "youngs_modulus_mpa": 2200.0, "friction_coeff": 0.35},
    "PC": {"allowable_strain": 0.025, "youngs_modulus_mpa": 2350.0, "friction_coeff": 0.38},
    "PC_ABS": {"allowable_strain": 0.022, "youngs_modulus_mpa": 2300.0, "friction_coeff": 0.36},
    "PA66": {"allowable_strain": 0.030, "youngs_modulus_mpa": 2800.0, "friction_coeff": 0.25},
    "POM": {"allowable_strain": 0.040, "youngs_modulus_mpa": 2900.0, "friction_coeff": 0.20},
    "PP": {"allowable_strain": 0.045, "youngs_modulus_mpa": 1400.0, "friction_coeff": 0.30},
    "PBT": {"allowable_strain": 0.020, "youngs_modulus_mpa": 2600.0, "friction_coeff": 0.28},
}


def _check_finite(value: Any) -> None:
    if type(value) in (int, float):
        if not math.isfinite(value):
            raise CreosonError("All numeric inputs must be finite.")
    elif isinstance(value, dict):
        for v in value.values():
            _check_finite(v)
    elif isinstance(value, list):
        for v in value:
            _check_finite(v)


def _ensure_v5(runner: Path | None) -> Path:
    if runner is None or helper_protocol(runner) < 5:
        raise CreosonError(
            "This Creo Package D native tool requires the compiled Pro/TOOLKIT helper (protocol >= 5). "
            "Build native/creo_skeleton.exe with build-toolkit.ps1."
        )
    return runner


def _verify_write_receipt(data: dict) -> dict:
    return modeling_toolkit._verify_write_receipt(data)


# =========================================================================
#     Pure-Python Catmull-Clark & Bicubic B-Spline ISO-10303-21 Writer
# =========================================================================


def _vec_add(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _vec_sub(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vec_scale(a: tuple[float, float, float], s: float) -> tuple[float, float, float]:
    return (a[0] * s, a[1] * s, a[2] * s)


def _vec_cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _vec_dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vec_norm(a: tuple[float, float, float]) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _superellipse_point(rx: float, ry: float, theta: float, n: float) -> tuple[float, float]:
    ct = math.cos(theta)
    st = math.sin(theta)
    exp = 2.0 / n
    x = math.copysign(rx * (abs(ct) ** exp), ct)
    y = math.copysign(ry * (abs(st) ** exp), st)
    return (x, y)


def _build_loft_grid_from_profiles(
    profiles: list[dict[str, Any]],
    v_samples: int = 16,
) -> list[list[tuple[float, float, float]]]:
    if len(profiles) < 2:
        raise CreosonError("At least 2 profile stations are required to loft a freeform NURBS surface.")
    if v_samples < 6 or v_samples > 128:
        raise CreosonError("v_samples must be between 6 and 128.")
    grid: list[list[tuple[float, float, float]]] = []
    for st in profiles:
        z = float(st["z_mm"])
        rx = float(st["rx_mm"])
        ry = float(st.get("ry_mm", rx))
        ox = float(st.get("offset_x_mm", 0.0))
        oy = float(st.get("offset_y_mm", 0.0))
        n = float(st.get("superellipse_n", 2.0))
        twist = math.radians(float(st.get("twist_deg", 0.0)))
        ct_tw, st_tw = math.cos(twist), math.sin(twist)
        row: list[tuple[float, float, float]] = []
        for j in range(v_samples):
            theta = (2.0 * math.pi * j) / v_samples
            px, py = _superellipse_point(rx, ry, theta, n)
            rx_p = px * ct_tw - py * st_tw + ox
            ry_p = px * st_tw + py * ct_tw + oy
            row.append((rx_p, ry_p, z))
        # Close loop identically at seam (j = v_samples)
        row.append(row[0])
        grid.append(row)
    return grid


def _preset_profiles(
    preset: str,
    length_mm: float,
    width_mm: float,
    height_mm: float,
) -> list[dict[str, Any]]:
    rx = 0.5 * length_mm
    ry = 0.5 * width_mm
    if preset == "dome":
        # Smooth organic appliance dome with non-degenerate crown ring
        stations = []
        n_u = 7
        for i in range(n_u):
            t = i / (n_u - 1)
            # Cosine hemisphere profile with minimum crown radius >= 6% so end-cap is non-degenerate
            phi = t * (0.46 * math.pi)
            r_scale = max(0.08, math.cos(phi))
            z = height_mm * math.sin(phi) / math.sin(0.46 * math.pi)
            stations.append({"z_mm": z, "rx_mm": rx * r_scale, "ry_mm": ry * r_scale, "superellipse_n": 2.4 - 0.4 * t})
        return stations
    if preset == "figurine":
        # Stylized toy/character torso-head organic silhouette (base -> waist -> chest -> neck -> head -> crown)
        specs = [
            (0.00, 0.72, 0.68, 0.0, 2.2),
            (0.15, 0.88, 0.82, 0.0, 2.1),
            (0.35, 0.62, 0.58, 0.0, 2.0),
            (0.55, 0.92, 0.84, 0.04, 2.2),
            (0.68, 0.42, 0.40, 0.02, 2.0),
            (0.84, 0.86, 0.82, 0.06, 2.0),
            (0.95, 0.56, 0.54, 0.04, 2.0),
            (1.00, 0.16, 0.16, 0.02, 2.0),
        ]
        return [
            {
                "z_mm": frac_z * height_mm,
                "rx_mm": max(1.0, rx * srx),
                "ry_mm": max(1.0, ry * sry),
                "offset_x_mm": ox * rx,
                "superellipse_n": sn,
            }
            for frac_z, srx, sry, ox, sn in specs
        ]
    if preset == "ergonomic_grip":
        # Palm-contoured appliance/tool ergonomic handle with slight S-curve spine & swell
        specs = [
            (0.00, 0.78, 0.62, 0.00, 2.6),
            (0.18, 0.92, 0.76, 0.10, 2.4),
            (0.42, 1.00, 0.86, 0.18, 2.2),
            (0.66, 0.86, 0.74, 0.08, 2.3),
            (0.85, 0.74, 0.64, -0.06, 2.6),
            (1.00, 0.82, 0.70, -0.10, 2.8),
        ]
        return [
            {
                "z_mm": frac_z * height_mm,
                "rx_mm": max(1.0, rx * srx),
                "ry_mm": max(1.0, ry * sry),
                "offset_x_mm": ox * rx,
                "superellipse_n": sn,
            }
            for frac_z, srx, sry, ox, sn in specs
        ]
    if preset == "appliance_shell":
        # Rounded squircle consumer electronics housing shell
        specs = [
            (0.00, 1.00, 1.00, 4.0),
            (0.25, 0.99, 0.99, 3.8),
            (0.60, 0.95, 0.95, 3.4),
            (0.85, 0.84, 0.84, 2.8),
            (0.96, 0.58, 0.58, 2.4),
            (1.00, 0.25, 0.25, 2.2),
        ]
        return [
            {
                "z_mm": frac_z * height_mm,
                "rx_mm": max(1.0, rx * srx),
                "ry_mm": max(1.0, ry * sry),
                "superellipse_n": sn,
            }
            for frac_z, srx, sry, sn in specs
        ]
    raise CreosonError(f"Unknown NURBS preset: {preset}")


def _catmull_clark_subdivide_grid(
    grid: list[list[tuple[float, float, float]]],
    *,
    closed_v: bool,
) -> list[list[tuple[float, float, float]]]:
    """Perform one iteration of Catmull-Clark subdivision on a structured U x V quad grid."""
    nu = len(grid)
    nv = len(grid[0])
    # For closed_v, column nv-1 duplicates column 0, so there are m = nv - 1 unique columns
    m = (nv - 1) if closed_v else nv
    if nu < 2 or m < (3 if closed_v else 2):
        return grid

    def pt(i: int, j: int) -> tuple[float, float, float]:
        return grid[i][j % m] if closed_v else grid[i][j]

    n_fq_v = m if closed_v else (m - 1)
    # 1. Face points
    face_pts: list[list[tuple[float, float, float]]] = []
    for i in range(nu - 1):
        frow: list[tuple[float, float, float]] = []
        for j in range(n_fq_v):
            p00, p01, p11, p10 = pt(i, j), pt(i, j + 1), pt(i + 1, j + 1), pt(i + 1, j)
            frow.append(
                (
                    0.25 * (p00[0] + p01[0] + p11[0] + p10[0]),
                    0.25 * (p00[1] + p01[1] + p11[1] + p10[1]),
                    0.25 * (p00[2] + p01[2] + p11[2] + p10[2]),
                )
            )
        face_pts.append(frow)

    # 2. Horizontal edge points (along V, between (i,j) and (i,j+1))
    h_edge: list[list[tuple[float, float, float]]] = []
    for i in range(nu):
        erow: list[tuple[float, float, float]] = []
        for j in range(n_fq_v):
            p0, p1 = pt(i, j), pt(i, j + 1)
            if i == 0 or i == nu - 1:
                erow.append(_vec_scale(_vec_add(p0, p1), 0.5))
            else:
                f0, f1 = face_pts[i - 1][j], face_pts[i][j]
                erow.append(_vec_scale(_vec_add(_vec_add(p0, p1), _vec_add(f0, f1)), 0.25))
        h_edge.append(erow)

    # 3. Vertical edge points (along U, between (i,j) and (i+1,j))
    v_edge: list[list[tuple[float, float, float]]] = []
    for i in range(nu - 1):
        erow = []
        for j in range(m):
            p0, p1 = pt(i, j), pt(i + 1, j)
            if not closed_v and (j == 0 or j == m - 1):
                erow.append(_vec_scale(_vec_add(p0, p1), 0.5))
            else:
                f_left = face_pts[i][(j - 1) % n_fq_v]
                f_right = face_pts[i][j % n_fq_v]
                erow.append(_vec_scale(_vec_add(_vec_add(p0, p1), _vec_add(f_left, f_right)), 0.25))
        v_edge.append(erow)

    # 4. Updated original vertices
    new_v: list[list[tuple[float, float, float]]] = []
    for i in range(nu):
        vrow: list[tuple[float, float, float]] = []
        for j in range(m):
            p = pt(i, j)
            is_u_bnd = i == 0 or i == nu - 1
            is_v_bnd = (not closed_v) and (j == 0 or j == m - 1)
            if is_u_bnd and is_v_bnd:
                vrow.append(p)
            elif is_u_bnd:
                p_prev = pt(i, j - 1)
                p_next = pt(i, j + 1)
                vrow.append(_vec_scale(_vec_add(_vec_add(p_prev, p_next), _vec_scale(p, 6.0)), 0.125))
            elif is_v_bnd:
                p_prev = pt(i - 1, j)
                p_next = pt(i + 1, j)
                vrow.append(_vec_scale(_vec_add(_vec_add(p_prev, p_next), _vec_scale(p, 6.0)), 0.125))
            else:
                # Interior regular vertex of valence 4: (F_avg + 2*R_avg + P) / 4
                jm = (j - 1) % n_fq_v
                jp = j % n_fq_v
                f_avg = _vec_scale(
                    _vec_add(
                        _vec_add(face_pts[i - 1][jm], face_pts[i - 1][jp]),
                        _vec_add(face_pts[i][jm], face_pts[i][jp]),
                    ),
                    0.25,
                )
                r0 = _vec_scale(_vec_add(p, pt(i, j - 1)), 0.5)
                r1 = _vec_scale(_vec_add(p, pt(i, j + 1)), 0.5)
                r2 = _vec_scale(_vec_add(p, pt(i - 1, j)), 0.5)
                r3 = _vec_scale(_vec_add(p, pt(i + 1, j)), 0.5)
                r_avg = _vec_scale(_vec_add(_vec_add(r0, r1), _vec_add(r2, r3)), 0.25)
                vrow.append(_vec_scale(_vec_add(_vec_add(f_avg, _vec_scale(r_avg, 2.0)), p), 0.25))
        new_v.append(vrow)

    # 5. Assemble subdivided grid
    out: list[list[tuple[float, float, float]]] = []
    for i in range(nu):
        row_v: list[tuple[float, float, float]] = []
        for j in range(m):
            row_v.append(new_v[i][j])
            if j < n_fq_v:
                row_v.append(h_edge[i][j])
        if closed_v:
            row_v.append(row_v[0])
        out.append(row_v)
        if i < nu - 1:
            row_mid: list[tuple[float, float, float]] = []
            for j in range(m):
                row_mid.append(v_edge[i][j])
                if j < n_fq_v:
                    row_mid.append(face_pts[i][j])
            if closed_v:
                row_mid.append(row_mid[0])
            out.append(row_mid)
    return out


def _clamped_uniform_knots(n_ctrl: int, degree: int) -> tuple[list[int], list[float], list[float]]:
    """Return (multiplicities, distinct_knots, expanded_knot_vector) for clamped uniform B-spline."""
    if n_ctrl < 2:
        raise CreosonError("B-Spline requires at least 2 control points per direction.")
    d = min(degree, n_ctrl - 1)
    n_spans = n_ctrl - d
    knots = [i / n_spans for i in range(n_spans + 1)]
    mults = [d + 1] + [1] * (n_spans - 1) + [d + 1]
    expanded: list[float] = []
    for k, m in zip(knots, mults):
        expanded.extend([k] * m)
    return mults, knots, expanded


def _periodic_uniform_knots(n_unique: int, degree: int) -> tuple[list[int], list[float], list[float]]:
    """Return unclamped periodic uniform (multiplicities, distinct_knots, expanded_knot_vector).

    For m unique cyclic control points wrapped by `d` points (total m + d control points),
    knots are U_k = (k - d) / m for k = 0 .. m + 2d, giving active parameter domain [0.0, 1.0]
    with exact C^(d-1) continuity across the v=0 / v=1 seam (C2 for cubic B-splines).
    """
    if n_unique < 3:
        raise CreosonError("Periodic closed_v B-Spline requires at least 3 unique control points around V.")
    d = min(degree, n_unique)
    total_knots = n_unique + 2 * d + 1
    knots = [(k - d) / float(n_unique) for k in range(total_knots)]
    mults = [1] * total_knots
    return mults, knots, list(knots)


def _strip_closing_v_duplicate(row: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    if len(row) >= 2 and _vec_norm(_vec_sub(row[0], row[-1])) <= 1e-6:
        return list(row[:-1])
    return list(row)


def _prepare_v_control_grid(
    grid: list[list[tuple[float, float, float]]],
    degree_v: int,
    closed_v: bool,
) -> tuple[list[list[tuple[float, float, float]]], int, list[int], list[float], list[float], int]:
    """Build evaluation control grid and V-knot vectors (periodic unclamped when closed_v=True)."""
    if not closed_v:
        nv = len(grid[0])
        deg_v = min(degree_v, nv - 1)
        v_mults, v_knots, v_exp = _clamped_uniform_knots(nv, deg_v)
        return [list(r) for r in grid], deg_v, v_mults, v_knots, v_exp, nv

    unique_rows = [_strip_closing_v_duplicate(row) for row in grid]
    m = len(unique_rows[0])
    for row in unique_rows:
        if len(row) != m:
            raise CreosonError("All rows in closed_v control_points grid must have identical unique V count.")
    if m < 3:
        raise CreosonError("closed_v NURBS surface requires at least 3 distinct V control points per row.")
    deg_v = min(degree_v, m)
    v_mults, v_knots, v_exp = _periodic_uniform_knots(m, deg_v)
    wrapped = [row + row[:deg_v] for row in unique_rows]
    return wrapped, deg_v, v_mults, v_knots, v_exp, m


def _eval_bspline_curve_point(
    ctrl_pts: list[tuple[float, float, float]],
    degree: int,
    knots_exp: list[float],
    t: float,
) -> tuple[float, float, float]:
    n_ctrl = len(ctrl_pts)
    N0, _, _ = _bspline_basis_ders(t, n_ctrl, degree, knots_exp)
    x = y = z = 0.0
    for w, p in zip(N0, ctrl_pts):
        if w != 0.0:
            x += w * p[0]
            y += w * p[1]
            z += w * p[2]
    return (x, y, z)


def _eval_bspline_surface_derivatives(
    grid: list[list[tuple[float, float, float]]],
    deg_u: int,
    deg_v: int,
    U: list[float],
    V: list[float],
    u: float,
    v: float,
) -> dict[str, tuple[float, float, float]]:
    """Evaluate S, Su, Sv, Suu, Suv, Svv and unit normal at (u, v) on a B-spline surface."""
    nu = len(grid)
    nv = len(grid[0])
    Nu, dNu, d2Nu = _bspline_basis_ders(u, nu, deg_u, U)
    Nv, dNv, d2Nv = _bspline_basis_ders(v, nv, deg_v, V)
    S = [0.0, 0.0, 0.0]
    Su = [0.0, 0.0, 0.0]
    Sv = [0.0, 0.0, 0.0]
    Suu = [0.0, 0.0, 0.0]
    Suv = [0.0, 0.0, 0.0]
    Svv = [0.0, 0.0, 0.0]
    for i in range(nu):
        nu0, nu1, nu2 = Nu[i], dNu[i], d2Nu[i]
        if nu0 == 0.0 and nu1 == 0.0 and nu2 == 0.0:
            continue
        row = grid[i]
        for j in range(nv):
            nv0, nv1, nv2 = Nv[j], dNv[j], d2Nv[j]
            if nv0 == 0.0 and nv1 == 0.0 and nv2 == 0.0:
                continue
            px, py, pz = row[j]
            w00 = nu0 * nv0
            w10 = nu1 * nv0
            w01 = nu0 * nv1
            w20 = nu2 * nv0
            w11 = nu1 * nv1
            w02 = nu0 * nv2
            S[0] += w00 * px; S[1] += w00 * py; S[2] += w00 * pz
            Su[0] += w10 * px; Su[1] += w10 * py; Su[2] += w10 * pz
            Sv[0] += w01 * px; Sv[1] += w01 * py; Sv[2] += w01 * pz
            Suu[0] += w20 * px; Suu[1] += w20 * py; Suu[2] += w20 * pz
            Suv[0] += w11 * px; Suv[1] += w11 * py; Suv[2] += w11 * pz
            Svv[0] += w02 * px; Svv[1] += w02 * py; Svv[2] += w02 * pz

    su_t = (Su[0], Su[1], Su[2])
    sv_t = (Sv[0], Sv[1], Sv[2])
    cross = _vec_cross(su_t, sv_t)
    nlen = _vec_norm(cross)
    nrm = _vec_scale(cross, 1.0 / nlen) if nlen > 1e-12 else (0.0, 0.0, 0.0)
    return {
        "S": (S[0], S[1], S[2]),
        "Su": su_t,
        "Sv": sv_t,
        "Suu": (Suu[0], Suu[1], Suu[2]),
        "Suv": (Suv[0], Suv[1], Suv[2]),
        "Svv": (Svv[0], Svv[1], Svv[2]),
        "normal": nrm,
    }


def _jacobi_eig_3x3(mat: list[list[float]]) -> tuple[list[float], list[tuple[float, float, float]]]:
    """Exact symmetric 3x3 eigendecomposition via Jacobi rotations (sorted ascending by eigenvalue)."""
    a = [list(row) for row in mat]
    v = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    for _ in range(50):
        # Find largest off-diagonal element
        p, q = 0, 1
        max_off = abs(a[0][1])
        for i, j in ((0, 2), (1, 2)):
            if abs(a[i][j]) > max_off:
                max_off = abs(a[i][j])
                p, q = i, j
        if max_off < 1e-15:
            break
        diff = a[q][q] - a[p][p]
        if abs(a[p][q]) < 1e-30 * abs(diff):
            t = a[p][q] / diff
        else:
            phi = diff / (2.0 * a[p][q])
            t = 1.0 / (abs(phi) + math.sqrt(phi * phi + 1.0))
            if phi < 0.0:
                t = -t
        c = 1.0 / math.sqrt(1.0 + t * t)
        s = t * c
        tau = s / (1.0 + c)
        apq = a[p][q]
        a[p][q] = 0.0
        a[q][p] = 0.0
        a[p][p] -= t * apq
        a[q][q] += t * apq
        for r in range(3):
            if r != p and r != q:
                arp, arq = a[r][p], a[r][q]
                a[r][p] = a[p][r] = arp - s * (arq + tau * arp)
                a[r][q] = a[q][r] = arq + s * (arp - tau * arq)
        for r in range(3):
            vrp, vrq = v[r][p], v[r][q]
            v[r][p] = vrp - s * (vrq + tau * vrp)
            v[r][q] = vrq + s * (vrp - tau * vrq)
    pairs = sorted(
        [(a[i][i], (v[0][i], v[1][i], v[2][i])) for i in range(3)],
        key=lambda item: item[0],
    )
    return [p[0] for p in pairs], [p[1] for p in pairs]


def _orthonormal_ref_x(normal: tuple[float, float, float]) -> tuple[float, float, float]:
    nlen = _vec_norm(normal)
    n = _vec_scale(normal, 1.0 / nlen) if nlen > 1e-12 else (0.0, 0.0, 1.0)
    seed = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    proj = _vec_sub(seed, _vec_scale(n, _vec_dot(seed, n)))
    plen = _vec_norm(proj)
    return _vec_scale(proj, 1.0 / plen) if plen > 1e-12 else (1.0, 0.0, 0.0)


def _fit_loop_plane(pts: list[tuple[float, float, float]]) -> dict[str, Any]:
    """Fit best-fit plane to a cyclic 3D boundary ring and measure max coplanarity deviation (mm)."""
    m = len(pts)
    if m < 3:
        return {
            "centroid": pts[0] if pts else (0.0, 0.0, 0.0),
            "normal": (0.0, 0.0, 1.0),
            "newell_normal": (0.0, 0.0, 0.0),
            "ref_x": (1.0, 0.0, 0.0),
            "max_deviation_mm": float("inf"),
            "degenerate": True,
        }
    cx = sum(p[0] for p in pts) / m
    cy = sum(p[1] for p in pts) / m
    cz = sum(p[2] for p in pts) / m
    centroid = (cx, cy, cz)

    # Newell's method normal (gives loop winding direction)
    nx = ny = nz = 0.0
    for i in range(m):
        p = pts[i]
        q = pts[(i + 1) % m]
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    newell = (nx, ny, nz)
    newell_len = _vec_norm(newell)

    # 3x3 covariance matrix for exact least-squares plane normal
    cov = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
    for p in pts:
        d = (p[0] - cx, p[1] - cy, p[2] - cz)
        for r in range(3):
            for c in range(3):
                cov[r][c] += d[r] * d[c]

    eigvals, eigvecs = _jacobi_eig_3x3(cov)
    # Degenerate if loop points are nearly collinear/coincident (2nd eigenvalue ~ 0)
    degenerate = eigvals[1] < 1e-8 or newell_len < 1e-8
    normal = eigvecs[0]
    nlen = _vec_norm(normal)
    if nlen > 1e-12:
        normal = _vec_scale(normal, 1.0 / nlen)
    elif newell_len > 1e-12:
        normal = _vec_scale(newell, 1.0 / newell_len)
    else:
        normal = (0.0, 0.0, 1.0)

    if newell_len > 1e-12 and _vec_dot(normal, newell) < 0.0:
        normal = _vec_scale(normal, -1.0)

    max_dev = max(abs(_vec_dot(_vec_sub(p, centroid), normal)) for p in pts)
    return {
        "centroid": centroid,
        "normal": normal,
        "newell_normal": newell,
        "ref_x": _orthonormal_ref_x(normal),
        "max_deviation_mm": max_dev,
        "degenerate": degenerate,
    }


def _bspline_basis_ders(u: float, n_ctrl: int, degree: int, U: list[float]) -> tuple[list[float], list[float], list[float]]:
    """Evaluate B-Spline basis N, first derivative dN, and second derivative d2N at parameter u in [0, 1]."""
    u = max(U[degree], min(U[n_ctrl], u))
    # Find knot span
    if u >= U[n_ctrl]:
        span = n_ctrl - 1
    else:
        lo, hi = degree, n_ctrl
        span = (lo + hi) // 2
        while u < U[span] or u >= U[span + 1]:
            if u < U[span]:
                hi = span
            else:
                lo = span
            span = (lo + hi) // 2

    # Piegl & Tiller Algorithm A2.3 (DersBasisFuns) up to order 2
    max_k = min(2, degree)
    ndu = [[0.0] * (degree + 1) for _ in range(degree + 1)]
    ndu[0][0] = 1.0
    left = [0.0] * (degree + 1)
    right = [0.0] * (degree + 1)
    for j in range(1, degree + 1):
        left[j] = u - U[span + 1 - j]
        right[j] = U[span + j] - u
        saved = 0.0
        for r in range(j):
            ndu[j][r] = right[r + 1] + left[j - r]
            temp = ndu[r][j - 1] / ndu[j][r] if abs(ndu[j][r]) > 1e-15 else 0.0
            ndu[r][j] = saved + right[r + 1] * temp
            saved = left[j - r] * temp
        ndu[j][j] = saved

    ders = [[0.0] * (degree + 1) for _ in range(3)]
    for j in range(degree + 1):
        ders[0][j] = ndu[j][degree]

    a = [[0.0] * (degree + 1) for _ in range(2)]
    for r in range(degree + 1):
        s1, s2 = 0, 1
        a[0][0] = 1.0
        for k in range(1, max_k + 1):
            d_val = 0.0
            rk = r - k
            pk = degree - k
            if r >= k:
                a[s2][0] = a[s1][0] / ndu[pk + 1][rk] if abs(ndu[pk + 1][rk]) > 1e-15 else 0.0
                d_val = a[s2][0] * ndu[rk][pk]
            j1 = 1 if rk >= -1 else -rk
            j2 = (k - 1) if (r - 1 <= pk) else (degree - r)
            for j in range(j1, j2 + 1):
                denom = ndu[pk + 1][rk + j]
                a[s2][j] = (a[s1][j] - a[s1][j - 1]) / denom if abs(denom) > 1e-15 else 0.0
                d_val += a[s2][j] * ndu[rk + j][pk]
            if r <= pk:
                denom = ndu[pk + 1][r]
                a[s2][k] = -a[s1][k - 1] / denom if abs(denom) > 1e-15 else 0.0
                d_val += a[s2][k] * ndu[r][pk]
            ders[k][r] = d_val
            s1, s2 = s2, s1

    fac = float(degree)
    for k in range(1, max_k + 1):
        for j in range(degree + 1):
            ders[k][j] *= fac
        fac *= float(degree - k)

    N0 = [0.0] * n_ctrl
    N1 = [0.0] * n_ctrl
    N2 = [0.0] * n_ctrl
    for j in range(degree + 1):
        idx = span - degree + j
        if 0 <= idx < n_ctrl:
            N0[idx] = ders[0][j]
            N1[idx] = ders[1][j]
            N2[idx] = ders[2][j]
    return N0, N1, N2


def _evaluate_nurbs_curvature(
    grid: list[list[tuple[float, float, float]]],
    deg_u: int,
    deg_v: int,
    U: list[float],
    V: list[float],
    target_thickness_mm: float | None = None,
    uv_samples: int = 9,
) -> dict[str, Any]:
    """Offline differential-geometry evaluation of principal curvature radii and bounding box."""
    nu = len(grid)
    nv = len(grid[0])
    min_r = 1e12
    min_concave_r = 1e12
    critical_pt = [0.0, 0.0, 0.0]
    bmin = [1e12, 1e12, 1e12]
    bmax = [-1e12, -1e12, -1e12]

    for row in grid:
        for p in row:
            for c in range(3):
                bmin[c] = min(bmin[c], p[c])
                bmax[c] = max(bmax[c], p[c])

    eval_pts = 0
    for iu in range(uv_samples):
        u = 0.05 + 0.90 * (iu / max(1, uv_samples - 1))
        Nu, dNu, d2Nu = _bspline_basis_ders(u, nu, deg_u, U)
        for iv in range(uv_samples):
            v = 0.05 + 0.90 * (iv / max(1, uv_samples - 1))
            Nv, dNv, d2Nv = _bspline_basis_ders(v, nv, deg_v, V)
            S = [0.0, 0.0, 0.0]
            Su = [0.0, 0.0, 0.0]
            Sv = [0.0, 0.0, 0.0]
            Suu = [0.0, 0.0, 0.0]
            Suv = [0.0, 0.0, 0.0]
            Svv = [0.0, 0.0, 0.0]
            for i in range(nu):
                nu0, nu1, nu2 = Nu[i], dNu[i], d2Nu[i]
                if nu0 == 0.0 and nu1 == 0.0 and nu2 == 0.0:
                    continue
                row = grid[i]
                for j in range(nv):
                    nv0, nv1, nv2 = Nv[j], dNv[j], d2Nv[j]
                    if nv0 == 0.0 and nv1 == 0.0 and nv2 == 0.0:
                        continue
                    px, py, pz = row[j]
                    w00 = nu0 * nv0
                    w10 = nu1 * nv0
                    w01 = nu0 * nv1
                    w20 = nu2 * nv0
                    w11 = nu1 * nv1
                    w02 = nu0 * nv2
                    S[0] += w00 * px; S[1] += w00 * py; S[2] += w00 * pz
                    Su[0] += w10 * px; Su[1] += w10 * py; Su[2] += w10 * pz
                    Sv[0] += w01 * px; Sv[1] += w01 * py; Sv[2] += w01 * pz
                    Suu[0] += w20 * px; Suu[1] += w20 * py; Suu[2] += w20 * pz
                    Suv[0] += w11 * px; Suv[1] += w11 * py; Suv[2] += w11 * pz
                    Svv[0] += w02 * px; Svv[1] += w02 * py; Svv[2] += w02 * pz

            su_t = (Su[0], Su[1], Su[2])
            sv_t = (Sv[0], Sv[1], Sv[2])
            cross = _vec_cross(su_t, sv_t)
            nlen = _vec_norm(cross)
            if nlen < 1e-10:
                continue
            eval_pts += 1
            nrm = _vec_scale(cross, 1.0 / nlen)
            E = _vec_dot(su_t, su_t)
            F = _vec_dot(su_t, sv_t)
            G = _vec_dot(sv_t, sv_t)
            denom = E * G - F * F
            if denom < 1e-14:
                continue
            L = _vec_dot((Suu[0], Suu[1], Suu[2]), nrm)
            M = _vec_dot((Suv[0], Suv[1], Suv[2]), nrm)
            N = _vec_dot((Svv[0], Svv[1], Svv[2]), nrm)
            two_H = (E * N - 2.0 * F * M + G * L) / denom
            K = (L * N - M * M) / denom
            disc = max(0.0, two_H * two_H - 4.0 * K)
            sdisc = math.sqrt(disc)
            k1 = 0.5 * (two_H + sdisc)
            k2 = 0.5 * (two_H - sdisc)
            for k in (k1, k2):
                ak = abs(k)
                if ak < 1e-8:
                    continue
                r = 1.0 / ak
                if r < min_r:
                    min_r = r
                    critical_pt = [round(S[0], 4), round(S[1], 4), round(S[2], 4)]
                if r < min_concave_r:
                    min_concave_r = r

    has_curv = min_r < 1e11
    res: dict[str, Any] = {
        "uv_samples_evaluated": eval_pts,
        "bbox_min_mm": [round(x, 4) for x in bmin],
        "bbox_max_mm": [round(x, 4) for x in bmax],
        "bbox_size_mm": [round(bmax[c] - bmin[c], 4) for c in range(3)],
        "min_curvature_radius_mm": round(min_r, 4) if has_curv else None,
        "critical_point_mm": critical_pt if has_curv else None,
    }
    if target_thickness_mm is not None:
        shellable = (not has_curv) or (min_concave_r > target_thickness_mm + 1e-6)
        res["target_thickness_mm"] = float(target_thickness_mm)
        res["shellable"] = shellable
        res["max_safe_thickness_mm"] = round(0.95 * min_concave_r, 4) if has_curv else None
    return res


class _StepBuilder:
    def __init__(self) -> None:
        self._lines: list[str] = []
        self._next_id = 1

    def add(self, expr: str) -> int:
        eid = self._next_id
        self._next_id += 1
        self._lines.append(f"#{eid}={expr};")
        return eid

    def fmt_pt(self, p: tuple[float, float, float]) -> str:
        return f"({p[0]:.6f},{p[1]:.6f},{p[2]:.6f})"

    def add_point(self, p: tuple[float, float, float], label: str = "") -> int:
        return self.add(f"CARTESIAN_POINT('{label}',{self.fmt_pt(p)})")

    def add_direction(self, d: tuple[float, float, float], label: str = "") -> int:
        n = _vec_norm(d)
        dn = _vec_scale(d, 1.0 / n) if n > 1e-12 else (0.0, 0.0, 1.0)
        return self.add(f"DIRECTION('{label}',{self.fmt_pt(dn)})")

    def add_bspline_curve(
        self,
        pt_ids: list[int],
        degree: int,
        mults: list[int],
        knots: list[float],
        closed: bool,
        label: str = "",
    ) -> int:
        pts_s = ",".join(f"#{i}" for i in pt_ids)
        m_s = ",".join(str(m) for m in mults)
        k_s = ",".join(f"{k:.8f}" for k in knots)
        cl = ".T." if closed else ".F."
        return self.add(
            f"B_SPLINE_CURVE_WITH_KNOTS('{label}',{degree},({pts_s}),.UNSPECIFIED.,{cl},.F.,({m_s}),({k_s}),.UNSPECIFIED.)"
        )

    def render(self, model_name: str) -> tuple[str, int]:
        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", model_name)
        header = "\n".join(
            [
                "ISO-10303-21;",
                "HEADER;",
                "FILE_DESCRIPTION(('Creo Package D Freeform NURBS B-Spline Model'),'2;1');",
                f"FILE_NAME('{safe_name}.stp','{ts}',('EngiAxis Creo MCP'),('EngiAxis'),'Creo Package D NURBS Writer','EngiAxis','');",
                "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));",
                "ENDSEC;",
                "DATA;",
            ]
        )
        body = "\n".join(self._lines)
        footer = "\nENDSEC;\nEND-ISO-10303-21;\n"
        return f"{header}\n{body}{footer}", self._next_id - 1


def write_nurbs_step_file(
    destination: Path,
    grid: list[list[tuple[float, float, float]]],
    *,
    model_name: str = "FREEFORM_NURBS",
    degree_u: int = 3,
    degree_v: int = 3,
    closed_v: bool = True,
    close_caps: bool = True,
    cap_planarity_tol_mm: float = 1e-2,
    nonplanar_cap_policy: str = "error",
) -> dict[str, Any]:
    """Write a complete ISO-10303-21 STEP file containing a B_SPLINE_SURFACE_WITH_KNOTS solid or open quilt.

    When closed_v=True, uses unclamped uniform periodic knots with degree-wrapped cyclic control points
    so the V seam is C^(deg_v-1) continuous (G1/G2 smooth with zero kink).
    When close_caps=True, fits exact 3D cap planes to the start/end boundary loops and validates coplanarity
    against cap_planarity_tol_mm before emitting MANIFOLD_SOLID_BREP.
    """
    if nonplanar_cap_policy not in ("error", "open_shell"):
        raise CreosonError("nonplanar_cap_policy must be 'error' or 'open_shell'.")
    if not math.isfinite(cap_planarity_tol_mm) or cap_planarity_tol_mm <= 0.0:
        raise CreosonError("cap_planarity_tol_mm must be > 0.")

    nu = len(grid)
    nv = len(grid[0])
    if nu < 2 or nv < 2:
        raise CreosonError("NURBS control grid must be at least 2x2.")
    for row in grid:
        if len(row) != nv:
            raise CreosonError("All rows in control_points grid must have identical V length.")

    deg_u = min(degree_u, nu - 1)
    u_mults, u_knots, u_exp = _clamped_uniform_knots(nu, deg_u)
    eval_grid, deg_v, v_mults, v_knots, v_exp, n_unique_v = _prepare_v_control_grid(grid, degree_v, closed_v)

    warnings: list[str] = []
    cap_planes_info: dict[str, Any] = {}
    emit_closed_solid = False
    bot_fit: dict[str, Any] | None = None
    top_fit: dict[str, Any] | None = None

    if closed_v and close_caps:
        bot_ring = eval_grid[0][:n_unique_v]
        top_ring = eval_grid[-1][:n_unique_v]
        bot_fit = _fit_loop_plane(bot_ring)
        top_fit = _fit_loop_plane(top_ring)

        cap_issues: list[str] = []
        for label, fit in (("bottom", bot_fit), ("top", top_fit)):
            if fit["degenerate"]:
                cap_issues.append(f"{label} boundary ring is degenerate/collinear")
            elif fit["max_deviation_mm"] > cap_planarity_tol_mm:
                cap_issues.append(
                    f"{label} boundary ring deviates {fit['max_deviation_mm']:.4f} mm from best-fit plane "
                    f"(tolerance {cap_planarity_tol_mm:.4f} mm)"
                )

        if cap_issues:
            detail = "; ".join(cap_issues)
            if nonplanar_cap_policy == "error":
                raise CreosonError(
                    f"Cannot close planar caps for MANIFOLD_SOLID_BREP: {detail}. "
                    "Set close_caps=False or nonplanar_cap_policy='open_shell' to write an open shell."
                )
            warnings.append(
                f"Non-coplanar cap boundary detected ({detail}); safely fell back to open SHELL_BASED_SURFACE_MODEL "
                "instead of emitting an invalid MANIFOLD_SOLID_BREP."
            )
            emit_closed_solid = False
        else:
            emit_closed_solid = True

    sb = _StepBuilder()
    app_ctx = sb.add("APPLICATION_CONTEXT('automotive design')")
    sb.add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app_ctx})")
    prod_ctx = sb.add(f"PRODUCT_CONTEXT('',#{app_ctx},'mechanical')")
    safe_name = re.sub(r"[^A-Za-z0-9_-]", "_", model_name) or "FREEFORM_NURBS"
    prod = sb.add(f"PRODUCT('{safe_name}','{safe_name}','',(#{prod_ctx}))")
    pdf = sb.add(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    pdc = sb.add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app_ctx},'design')")
    pd = sb.add(f"PRODUCT_DEFINITION('design','',#{pdf},#{pdc})")
    pds = sb.add(f"PRODUCT_DEFINITION_SHAPE('','',#{pd})")

    len_unit = sb.add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    ang_unit = sb.add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    sol_unit = sb.add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    unc = sb.add(
        f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-05),#{len_unit},'distance_accuracy_value','confusion accuracy')"
    )
    geom_ctx = sb.add(
        f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))"
        f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{len_unit},#{ang_unit},#{sol_unit}))"
        f"REPRESENTATION_CONTEXT('{safe_name}','top_level'))"
    )

    origin_id = sb.add_point((0.0, 0.0, 0.0), "Origin")
    z_dir_id = sb.add_direction((0.0, 0.0, 1.0), "Z")
    x_dir_id = sb.add_direction((1.0, 0.0, 0.0), "X")
    world_axis = sb.add(f"AXIS2_PLACEMENT_3D('',#{origin_id},#{z_dir_id},#{x_dir_id})")

    # Create CARTESIAN_POINT entities (cyclically reusing the first deg_v IDs when closed_v=True)
    cp_ids: list[list[int]] = []
    for i in range(nu):
        if closed_v:
            base_ids = [sb.add_point(eval_grid[i][j]) for j in range(n_unique_v)]
            row_ids = base_ids + base_ids[:deg_v]
        else:
            row_ids = [sb.add_point(eval_grid[i][j]) for j in range(len(eval_grid[i]))]
        cp_ids.append(row_ids)

    rows_str = ",".join("(" + ",".join(f"#{cid}" for cid in row) + ")" for row in cp_ids)
    um_s = ",".join(str(m) for m in u_mults)
    vm_s = ",".join(str(m) for m in v_mults)
    uk_s = ",".join(f"{k:.8f}" for k in u_knots)
    vk_s = ",".join(f"{k:.8f}" for k in v_knots)
    v_cl_flag = ".T." if closed_v else ".F."

    surf_id = sb.add(
        f"B_SPLINE_SURFACE_WITH_KNOTS('NURBS_SURF',{deg_u},{deg_v},({rows_str}),"
        f".UNSPECIFIED.,.F.,{v_cl_flag},.F.,({um_s}),({vm_s}),({uk_s}),({vk_s}),.UNSPECIFIED.)"
    )

    representation_kind: str
    if closed_v:
        # Seam vertices must lie exactly on the periodic B-spline boundary curves at v=0 (== v=1)
        seam_bot_pt = _eval_bspline_curve_point(eval_grid[0], deg_v, v_exp, 0.0)
        seam_top_pt = _eval_bspline_curve_point(eval_grid[-1], deg_v, v_exp, 0.0)
        p_seam_bot = sb.add_point(seam_bot_pt, "SeamBot")
        p_seam_top = sb.add_point(seam_top_pt, "SeamTop")
        v_bot = sb.add(f"VERTEX_POINT('V_BOT',#{p_seam_bot})")
        v_top = sb.add(f"VERTEX_POINT('V_TOP',#{p_seam_top})")

        c_bot = sb.add_bspline_curve(cp_ids[0], deg_v, v_mults, v_knots, True, "C_BOT")
        c_top = sb.add_bspline_curve(cp_ids[-1], deg_v, v_mults, v_knots, True, "C_TOP")

        e_bot = sb.add(f"EDGE_CURVE('E_BOT',#{v_bot},#{v_bot},#{c_bot},.T.)")
        e_top = sb.add(f"EDGE_CURVE('E_TOP',#{v_top},#{v_top},#{c_top},.T.)")

        oe_bot_lat = sb.add(f"ORIENTED_EDGE('',*,*,#{e_bot},.T.)")
        oe_top_lat = sb.add(f"ORIENTED_EDGE('',*,*,#{e_top},.F.)")
        loop_bot_lat = sb.add(f"EDGE_LOOP('L_BOT_LAT',(#{oe_bot_lat}))")
        loop_top_lat = sb.add(f"EDGE_LOOP('L_TOP_LAT',(#{oe_top_lat}))")
        fb_bot_lat = sb.add(f"FACE_OUTER_BOUND('FB_BOT',#{loop_bot_lat},.T.)")
        fb_top_lat = sb.add(f"FACE_BOUND('FB_TOP',#{loop_top_lat},.T.)")
        lat_face = sb.add(f"ADVANCED_FACE('NURBS_LATERAL',(#{fb_bot_lat},#{fb_top_lat}),#{surf_id},.T.)")

        if emit_closed_solid and bot_fit is not None and top_fit is not None:
            inner_bot_ring = eval_grid[1][:n_unique_v]
            inner_top_ring = eval_grid[-2][:n_unique_v]
            c_inner_bot = (
                sum(p[0] for p in inner_bot_ring) / n_unique_v,
                sum(p[1] for p in inner_bot_ring) / n_unique_v,
                sum(p[2] for p in inner_bot_ring) / n_unique_v,
            )
            c_inner_top = (
                sum(p[0] for p in inner_top_ring) / n_unique_v,
                sum(p[1] for p in inner_top_ring) / n_unique_v,
                sum(p[2] for p in inner_top_ring) / n_unique_v,
            )

            # Bottom planar cap oriented outward away from interior
            n_bot = bot_fit["normal"]
            out_hint_bot = _vec_sub(bot_fit["centroid"], c_inner_bot)
            if _vec_norm(out_hint_bot) < 1e-9:
                out_hint_bot = _vec_sub(bot_fit["centroid"], top_fit["centroid"])
            if _vec_dot(n_bot, out_hint_bot) < 0.0:
                n_bot = _vec_scale(n_bot, -1.0)
            rx_bot = _orthonormal_ref_x(n_bot)
            bot_edge_sense = ".T." if _vec_dot(bot_fit["newell_normal"], n_bot) >= 0.0 else ".F."

            p_bot_c = sb.add_point(bot_fit["centroid"], "BotCenter")
            d_bot_n = sb.add_direction(n_bot, "BotNormal")
            d_bot_x = sb.add_direction(rx_bot, "BotX")
            ax_bot = sb.add(f"AXIS2_PLACEMENT_3D('',#{p_bot_c},#{d_bot_n},#{d_bot_x})")
            pln_bot = sb.add(f"PLANE('BOT_CAP_PLN',#{ax_bot})")
            oe_bot_cap = sb.add(f"ORIENTED_EDGE('',*,*,#{e_bot},{bot_edge_sense})")
            loop_bot_cap = sb.add(f"EDGE_LOOP('L_BOT_CAP',(#{oe_bot_cap}))")
            fb_bot_cap = sb.add(f"FACE_OUTER_BOUND('',#{loop_bot_cap},.T.)")
            bot_face = sb.add(f"ADVANCED_FACE('BOT_CAP',(#{fb_bot_cap}),#{pln_bot},.T.)")

            # Top planar cap oriented outward away from interior
            n_top = top_fit["normal"]
            out_hint_top = _vec_sub(top_fit["centroid"], c_inner_top)
            if _vec_norm(out_hint_top) < 1e-9:
                out_hint_top = _vec_sub(top_fit["centroid"], bot_fit["centroid"])
            if _vec_dot(n_top, out_hint_top) < 0.0:
                n_top = _vec_scale(n_top, -1.0)
            rx_top = _orthonormal_ref_x(n_top)
            top_edge_sense = ".T." if _vec_dot(top_fit["newell_normal"], n_top) >= 0.0 else ".F."

            p_top_c = sb.add_point(top_fit["centroid"], "TopCenter")
            d_top_n = sb.add_direction(n_top, "TopNormal")
            d_top_x = sb.add_direction(rx_top, "TopX")
            ax_top = sb.add(f"AXIS2_PLACEMENT_3D('',#{p_top_c},#{d_top_n},#{d_top_x})")
            pln_top = sb.add(f"PLANE('TOP_CAP_PLN',#{ax_top})")
            oe_top_cap = sb.add(f"ORIENTED_EDGE('',*,*,#{e_top},{top_edge_sense})")
            loop_top_cap = sb.add(f"EDGE_LOOP('L_TOP_CAP',(#{oe_top_cap}))")
            fb_top_cap = sb.add(f"FACE_OUTER_BOUND('',#{loop_top_cap},.T.)")
            top_face = sb.add(f"ADVANCED_FACE('TOP_CAP',(#{fb_top_cap}),#{pln_top},.T.)")

            cap_planes_info = {
                "bottom": {
                    "centroid_mm": [round(x, 6) for x in bot_fit["centroid"]],
                    "normal": [round(x, 6) for x in n_bot],
                    "max_deviation_mm": round(bot_fit["max_deviation_mm"], 6),
                },
                "top": {
                    "centroid_mm": [round(x, 6) for x in top_fit["centroid"]],
                    "normal": [round(x, 6) for x in n_top],
                    "max_deviation_mm": round(top_fit["max_deviation_mm"], 6),
                },
            }

            shell = sb.add(f"CLOSED_SHELL('NURBS_SOLID_SHELL',(#{lat_face},#{bot_face},#{top_face}))")
            brep = sb.add(f"MANIFOLD_SOLID_BREP('{safe_name}',#{shell})")
            shape_rep = sb.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('{safe_name}',(#{world_axis},#{brep}),#{geom_ctx})")
            representation_kind = "MANIFOLD_SOLID_BREP"
        else:
            shell = sb.add(f"OPEN_SHELL('NURBS_OPEN_SHELL',(#{lat_face}))")
            sbsm = sb.add(f"SHELL_BASED_SURFACE_MODEL('{safe_name}',(#{shell}))")
            shape_rep = sb.add(
                f"MANIFOLD_SURFACE_SHAPE_REPRESENTATION('{safe_name}',(#{world_axis},#{sbsm}),#{geom_ctx})"
            )
            representation_kind = "SHELL_BASED_SURFACE_MODEL"
    else:
        # Open 4-sided surface patch
        v00 = sb.add(f"VERTEX_POINT('V00',#{cp_ids[0][0]})")
        v01 = sb.add(f"VERTEX_POINT('V01',#{cp_ids[0][-1]})")
        v11 = sb.add(f"VERTEX_POINT('V11',#{cp_ids[-1][-1]})")
        v10 = sb.add(f"VERTEX_POINT('V10',#{cp_ids[-1][0]})")

        c0 = sb.add_bspline_curve(cp_ids[0], deg_v, v_mults, v_knots, False, "C_U0")
        c1 = sb.add_bspline_curve([cp_ids[i][-1] for i in range(nu)], deg_u, u_mults, u_knots, False, "C_V1")
        c2 = sb.add_bspline_curve(cp_ids[-1], deg_v, v_mults, v_knots, False, "C_U1")
        c3 = sb.add_bspline_curve([cp_ids[i][0] for i in range(nu)], deg_u, u_mults, u_knots, False, "C_V0")

        e0 = sb.add(f"EDGE_CURVE('E0',#{v00},#{v01},#{c0},.T.)")
        e1 = sb.add(f"EDGE_CURVE('E1',#{v01},#{v11},#{c1},.T.)")
        e2 = sb.add(f"EDGE_CURVE('E2',#{v10},#{v11},#{c2},.T.)")
        e3 = sb.add(f"EDGE_CURVE('E3',#{v00},#{v10},#{c3},.T.)")

        oe0 = sb.add(f"ORIENTED_EDGE('',*,*,#{e0},.T.)")
        oe1 = sb.add(f"ORIENTED_EDGE('',*,*,#{e1},.T.)")
        oe2 = sb.add(f"ORIENTED_EDGE('',*,*,#{e2},.F.)")
        oe3 = sb.add(f"ORIENTED_EDGE('',*,*,#{e3},.F.)")

        loop = sb.add(f"EDGE_LOOP('L_PATCH',(#{oe0},#{oe1},#{oe2},#{oe3}))")
        fb = sb.add(f"FACE_OUTER_BOUND('FB_PATCH',#{loop},.T.)")
        face = sb.add(f"ADVANCED_FACE('NURBS_PATCH',(#{fb}),#{surf_id},.T.)")
        shell = sb.add(f"OPEN_SHELL('NURBS_OPEN_SHELL',(#{face}))")
        sbsm = sb.add(f"SHELL_BASED_SURFACE_MODEL('{safe_name}',(#{shell}))")
        shape_rep = sb.add(
            f"MANIFOLD_SURFACE_SHAPE_REPRESENTATION('{safe_name}',(#{world_axis},#{sbsm}),#{geom_ctx})"
        )
        representation_kind = "SHELL_BASED_SURFACE_MODEL"

    sb.add(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{shape_rep})")

    text, entity_count = sb.render(safe_name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8")

    return {
        "step_path": str(destination),
        "entity_count": entity_count,
        "representation": representation_kind,
        "grid_shape": [nu, nv],
        "evaluated_grid_shape": [nu, len(eval_grid[0])],
        "degree_u": deg_u,
        "degree_v": deg_v,
        "u_knots": u_exp,
        "v_knots": v_exp,
        "periodic_v": bool(closed_v),
        "closed_v": closed_v,
        "closed_solid": bool(emit_closed_solid),
        "cap_planes": cap_planes_info,
        "warnings": warnings,
        "bytes_written": destination.stat().st_size,
    }


def generate_freeform_nurbs_step(client, args: dict, *, runner: Path | None) -> dict:
    _check_finite(args)
    dest = Path(args["destination"]).expanduser().resolve()
    if dest.suffix.lower() not in (".stp", ".step"):
        dest = dest.with_suffix(".stp")

    has_grid = "control_points" in args
    has_profiles = "profiles" in args
    has_preset = "preset" in args
    if sum(bool(x) for x in (has_grid, has_profiles, has_preset)) != 1:
        raise CreosonError("Specify exactly one of 'preset', 'profiles', or 'control_points'.")

    closed_v = bool(args.get("closed_v", not has_grid))
    close_caps = bool(args.get("close_caps", closed_v))

    if has_grid:
        raw_grid = args["control_points"]
        grid = [[(float(p[0]), float(p[1]), float(p[2])) for p in row] for row in raw_grid]
        if closed_v:
            # Ensure V loop closes cleanly
            for i, row in enumerate(grid):
                if _vec_norm(_vec_sub(row[0], row[-1])) > 1e-6:
                    grid[i] = [*row, row[0]]
    elif has_profiles:
        v_samples = int(args.get("v_samples", 16))
        grid = _build_loft_grid_from_profiles(args["profiles"], v_samples=v_samples)
        closed_v = True
    else:
        preset = args["preset"]
        length_mm = float(args.get("length_mm", 80.0))
        width_mm = float(args.get("width_mm", 60.0))
        height_mm = float(args.get("height_mm", 100.0))
        v_samples = int(args.get("v_samples", 16))
        profiles = _preset_profiles(preset, length_mm, width_mm, height_mm)
        grid = _build_loft_grid_from_profiles(profiles, v_samples=v_samples)
        closed_v = True

    subdiv_levels = int(args.get("subdivision_levels", 0))
    for _ in range(subdiv_levels):
        grid = _catmull_clark_subdivide_grid(grid, closed_v=closed_v)

    model_name = str(args.get("model_name") or dest.stem)
    deg_u = int(args.get("degree_u", 3))
    deg_v = int(args.get("degree_v", 3))

    written = write_nurbs_step_file(
        dest,
        grid,
        model_name=model_name,
        degree_u=deg_u,
        degree_v=deg_v,
        closed_v=closed_v,
        close_caps=close_caps,
        cap_planarity_tol_mm=float(args.get("cap_planarity_tol_mm", 1e-2)),
        nonplanar_cap_policy=str(args.get("nonplanar_cap_policy", "error")),
    )

    eval_grid, _, _, _, _, _ = _prepare_v_control_grid(grid, deg_v, closed_v)
    check_thick = args.get("check_shellability_thickness_mm")
    curv_report = _evaluate_nurbs_curvature(
        eval_grid,
        written["degree_u"],
        written["degree_v"],
        written["u_knots"],
        written["v_knots"],
        target_thickness_mm=float(check_thick) if check_thick is not None else None,
    )

    result: dict[str, Any] = {
        "step_path": written["step_path"],
        "representation": written["representation"],
        "entity_count": written["entity_count"],
        "bytes_written": written["bytes_written"],
        "grid_shape": written["grid_shape"],
        "degree_u": written["degree_u"],
        "degree_v": written["degree_v"],
        "subdivision_levels": subdiv_levels,
        "periodic_v": written["periodic_v"],
        "closed_v": written["closed_v"],
        "closed_solid": written["closed_solid"],
        "cap_planes": written["cap_planes"],
        "warnings": written["warnings"],
        "offline_geometry_audit": curv_report,
        "verified": True,
    }

    if args.get("import_to_creo"):
        v5_runner = _ensure_v5(runner)
        part_name = str(args.get("part_name") or re.sub(r"[^A-Za-z0-9_-]", "_", model_name)[:31] or "NURBS_PART")
        imp = request_json(
            client,
            v5_runner,
            {
                "op": "import_step_model",
                "step_path": written["step_path"],
                "name": part_name,
                "display": bool(args.get("display", True)),
            },
            writes=True,
            timeout=90,
        )
        result["creo_import"] = imp
        if check_thick is not None and isinstance(imp.get("model"), str):
            live_shell = check_shellability(
                client,
                {
                    "model": imp["model"],
                    "target_thickness_mm": float(check_thick),
                    "shell_direction": args.get("shell_direction", "inward"),
                },
                runner=v5_runner,
            )
            result["live_shellability"] = live_shell

    return result


# =========================================================================
#        Surfacing Shellability & Quilt Thicken / Solidify Wrappers
# =========================================================================


def check_shellability(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    target_t = float(args["target_thickness_mm"])
    if target_t <= 0.0:
        raise CreosonError("target_thickness_mm must be > 0.")

    payload: dict[str, Any] = {
        "op": "surface_check_shellability",
        "target_thickness_mm": target_t,
        "shell_direction": args.get("shell_direction", "inward"),
        "uv_samples": int(args.get("uv_samples", 9)),
    }
    for key in ("model", "surface_ids", "quilt_id"):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=False, timeout=90)
    shellable = bool(data.get("shellable", False))
    min_r = data.get("min_concave_radius_mm")
    max_safe = data.get("max_safe_thickness_mm")
    recommendation = (
        "Shell/thicken offset is curvature-safe across all sampled surfaces."
        if shellable
        else (
            f"Self-intersection risk detected: min concave radius ({min_r:.3f} mm) <= target thickness ({target_t:.3f} mm). "
            f"Reduce thickness to <= {max_safe:.3f} mm or relax fillets on surface_id {data.get('critical_surface_id')}."
            if isinstance(min_r, (int, float)) and isinstance(max_safe, (int, float))
            else "Self-intersection risk detected; reduce thickness or relax sharp concave curvature."
        )
    )
    return {
        "model": data.get("model"),
        "shellable": shellable,
        "target_thickness_mm": target_t,
        "shell_direction": data.get("shell_direction", payload["shell_direction"]),
        "surfaces_evaluated": data.get("surfaces_evaluated", 0),
        "uv_samples_evaluated": data.get("uv_samples_evaluated", 0),
        "all_planar": bool(data.get("all_planar", False)),
        "min_concave_radius_mm": min_r,
        "max_safe_thickness_mm": max_safe,
        "critical_surface_id": data.get("critical_surface_id"),
        "critical_point_mm": data.get("critical_point_mm"),
        "min_convex_radius_mm": data.get("min_convex_radius_mm"),
        "min_overall_radius_mm": data.get("min_overall_radius_mm"),
        "risky_surfaces": data.get("risky_surfaces", []),
        "recommendation": recommendation,
        "verified": True,
    }


def quilt_thicken_solidify(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    operation = args.get("operation", "thicken")
    mode = args.get("mode", "protrusion")
    if operation == "thicken":
        if "thickness_mm" not in args or float(args["thickness_mm"]) <= 0.0:
            raise CreosonError("thickness_mm > 0 is required when operation='thicken'.")
        if mode == "patch":
            raise CreosonError("mode='patch' is only valid for operation='solidify'.")

    precheck = None
    if operation == "thicken" and args.get("precheck_shellability", False):
        side = args.get("side", "side_one")
        sdir = "both" if side == "both_sides" else ("outward" if side == "side_two" else "inward")
        check_args: dict[str, Any] = {
            "target_thickness_mm": float(args["thickness_mm"]),
            "shell_direction": sdir,
        }
        if "model" in args:
            check_args["model"] = args["model"]
        if "quilt_id" in args:
            check_args["quilt_id"] = args["quilt_id"]
        precheck = check_shellability(client, check_args, runner=v5_runner)
        if not precheck["shellable"] and not args.get("force", False):
            raise CreosonError(
                f"Aborted quilt thicken due to shellability failure: {precheck['recommendation']}",
                shellability=precheck,
            )

    payload: dict[str, Any] = {"op": "quilt_thicken_or_solidify", "operation": operation, "mode": mode}
    for key in ("model", "thickness_mm", "quilt_id", "feature_id", "side", "offset_method", "name"):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    res: dict[str, Any] = {
        **receipt,
        "operation": operation,
        "mode": mode,
        "quilt_id": data.get("quilt_id"),
    }
    if operation == "thicken":
        res["thickness_mm"] = float(args["thickness_mm"])
    if precheck is not None:
        res["shellability_precheck"] = precheck
    return res


# =========================================================================
#          Plastic Enclosure Structural Feature Generators (DFM)
# =========================================================================


def _inset_polygon_2d(pts: list[list[float]], inset_mm: float) -> list[list[float]]:
    """Compute inward parallel offset of a simple closed 2D polygon (handles CW or CCW winding)."""
    clean = [list(map(float, p)) for p in pts]
    if len(clean) >= 2 and math.hypot(clean[-1][0] - clean[0][0], clean[-1][1] - clean[0][1]) < 1e-6:
        clean = clean[:-1]
    n = len(clean)
    if n < 3:
        raise CreosonError("Polygon requires at least 3 distinct vertices.")
    # Signed area (>0 means CCW)
    area2 = sum(
        clean[i][0] * clean[(i + 1) % n][1] - clean[(i + 1) % n][0] * clean[i][1]
        for i in range(n)
    )
    if abs(area2) < 1e-9:
        raise CreosonError("Degenerate zero-area polygon.")
    ccw = area2 > 0.0

    # Shifted edge lines: p + t * d
    lines: list[tuple[float, float, float, float]] = []
    for i in range(n):
        x0, y0 = clean[i]
        x1, y1 = clean[(i + 1) % n]
        dx, dy = x1 - x0, y1 - y0
        elen = math.hypot(dx, dy)
        if elen < 1e-6:
            raise CreosonError("Polygon contains zero-length edge.")
        # Inward unit normal: (-dy, dx)/L for CCW; (dy, -dx)/L for CW
        nx, ny = (-dy / elen, dx / elen) if ccw else (dy / elen, -dx / elen)
        lines.append((x0 + nx * inset_mm, y0 + ny * inset_mm, dx / elen, dy / elen))

    out: list[list[float]] = []
    for i in range(n):
        px1, py1, dx1, dy1 = lines[(i - 1) % n]
        px2, py2, dx2, dy2 = lines[i]
        det = dx1 * dy2 - dy1 * dx2
        if abs(det) < 1e-9:
            out.append([round(px2, 6), round(py2, 6)])
        else:
            t = ((px2 - px1) * dy2 - (py2 - py1) * dx2) / det
            out.append([round(px1 + t * dx1, 6), round(py1 + t * dy1, 6)])

    # Verify inset did not invert orientation
    out_area2 = sum(
        out[i][0] * out[(i + 1) % n][1] - out[(i + 1) % n][0] * out[i][1]
        for i in range(n)
    )
    if (out_area2 > 0.0) != ccw or abs(out_area2) < 1e-6:
        raise CreosonError(
            f"Inward offset {inset_mm:.3f} mm collapses or self-intersects the outer boundary polygon."
        )
    return out


def _inset_section(section: dict[str, Any], inset_mm: float) -> dict[str, Any]:
    """Return a valid SECTION dict inset inward by `inset_mm`."""
    modeling_toolkit._validate_section(section)
    kind = section["kind"]
    if kind == "rectangle":
        if "corner_a_mm" in section:
            a, b = section["corner_a_mm"], section["corner_b_mm"]
            x0, x1 = min(a[0], b[0]) + inset_mm, max(a[0], b[0]) - inset_mm
            y0, y1 = min(a[1], b[1]) + inset_mm, max(a[1], b[1]) - inset_mm
            if x1 - x0 <= 1e-4 or y1 - y0 <= 1e-4:
                raise CreosonError(f"Inset {inset_mm:.3f} mm exceeds rectangle dimensions.")
            return {"kind": "rectangle", "corner_a_mm": [x0, y0], "corner_b_mm": [x1, y1]}
        w = float(section["width_mm"]) - 2.0 * inset_mm
        h = float(section["height_mm"]) - 2.0 * inset_mm
        if w <= 1e-4 or h <= 1e-4:
            raise CreosonError(f"Inset {inset_mm:.3f} mm exceeds rectangle dimensions.")
        out = {"kind": "rectangle", "width_mm": w, "height_mm": h}
        if "center_mm" in section:
            out["center_mm"] = list(section["center_mm"])
        return out
    if kind == "circle":
        r = float(section["radius_mm"]) if "radius_mm" in section else 0.5 * float(section["diameter_mm"])
        new_r = r - inset_mm
        if new_r <= 1e-4:
            raise CreosonError(f"Inset {inset_mm:.3f} mm exceeds circle radius.")
        out = {"kind": "circle", "radius_mm": new_r}
        if "center_mm" in section:
            out["center_mm"] = list(section["center_mm"])
        return out
    if kind in ("polygon", "polyline"):
        pts = _inset_polygon_2d(section["points_mm"], inset_mm)
        return {"kind": "polygon", "points_mm": pts}
    raise CreosonError(f"Unsupported boundary section kind: {kind}")


def evaluate_screw_boss_dfm(args: dict[str, Any]) -> dict[str, Any]:
    """Validate and analyze injection-molding DFM rules for a plastic screw boss + cross ribs."""
    raw_od = args.get("outer_diameter_mm", args.get("outer_dia"))
    raw_id = args.get("inner_diameter_mm", args.get("inner_hole_dia"))
    if raw_od is None or raw_id is None or "height_mm" not in args:
        raise CreosonError("outer_diameter_mm (or outer_dia), inner_diameter_mm (or inner_hole_dia), and height_mm are required.")
    od = float(raw_od)
    id_ = float(raw_id)
    h = float(args["height_mm"])
    draft_deg = float(args.get("draft_deg", 0.0))
    if draft_deg < 0.0 or draft_deg > 15.0:
        raise CreosonError("draft_deg must be within [0.0, 15.0] degrees.")
    if od <= 0.0 or id_ <= 0.0 or h <= 0.0:
        raise CreosonError("outer_dia, inner_hole_dia, and height_mm must all be > 0.")
    if id_ >= od:
        raise CreosonError("inner_diameter_mm must be strictly smaller than outer_diameter_mm.")
    boss_wall = 0.5 * (od - id_)
    if boss_wall < 0.25:
        raise CreosonError(f"Boss wall thickness ({boss_wall:.3f} mm) is below physical minimum 0.25 mm.")

    if "rib_count" in args:
        rib_count = int(args["rib_count"])
        if rib_count not in (0, 2, 4):
            raise CreosonError("rib_count must be 0, 2, or 4.")
        add_ribs = rib_count > 0
    else:
        add_ribs = bool(args.get("add_cross_ribs", True))
        rib_count = 4 if add_ribs else 0

    nom_wall = float(args.get("nominal_wall_thickness_mm", boss_wall / 0.6))
    rib_t = float(args.get("rib_thickness_mm", round(min(0.6 * nom_wall, 0.8 * boss_wall), 3)))
    rib_h = float(args.get("rib_height_mm", round(0.75 * h, 3)))
    rib_span = float(args.get("rib_span_mm", round(2.2 * od, 3)))
    hole_depth = float(args.get("hole_depth_mm", h))

    if add_ribs:
        if rib_t <= 0.0 or rib_t >= od:
            raise CreosonError("rib_thickness_mm must be > 0 and < outer_diameter_mm.")
        if rib_h <= 0.0 or rib_h > h + 1e-6:
            raise CreosonError("rib_height_mm must be > 0 and <= boss height_mm.")
        if rib_span <= od:
            raise CreosonError("rib_span_mm must be strictly greater than outer_diameter_mm so ribs protrude outside the boss.")
    if hole_depth <= 0.0 or hole_depth > h + nom_wall + 1e-6:
        raise CreosonError("hole_depth_mm must be > 0 and <= height_mm + nominal_wall_thickness_mm.")

    warnings: list[str] = []
    wall_ratio = boss_wall / nom_wall
    if wall_ratio > 0.75:
        warnings.append(
            f"Sink-mark risk: boss wall ({boss_wall:.2f} mm) is {wall_ratio:.0%} of nominal wall ({nom_wall:.2f} mm); "
            "recommended <= 60%-75%."
        )
    if boss_wall < 0.8:
        warnings.append(f"Short-shot risk: boss wall ({boss_wall:.2f} mm) < 0.8 mm.")
    if h / od > 3.0:
        warnings.append(f"Tall boss buckling/core-pin deflection risk: H/OD = {h / od:.2f} > 3.0; keep gusset ribs >= 75% height.")
    if add_ribs and rib_t / nom_wall > 0.65:
        warnings.append(
            f"Rib sink-mark risk: rib thickness ({rib_t:.2f} mm) is {rib_t / nom_wall:.0%} of nominal wall; recommended 50%-60%."
        )

    return {
        "outer_diameter_mm": od,
        "inner_diameter_mm": id_,
        "boss_wall_thickness_mm": round(boss_wall, 4),
        "height_mm": h,
        "height_to_od_ratio": round(h / od, 4),
        "nominal_wall_thickness_mm": nom_wall,
        "boss_to_wall_ratio": round(wall_ratio, 4),
        "add_cross_ribs": add_ribs,
        "rib_count": rib_count,
        "draft_deg": draft_deg,
        "base_outer_diameter_mm": round(od + 2.0 * h * math.tan(math.radians(draft_deg)), 4),
        "rib_thickness_mm": rib_t,
        "rib_height_mm": rib_h,
        "rib_span_mm": rib_span,
        "hole_depth_mm": hole_depth,
        "dfm_pass": len(warnings) == 0,
        "dfm_warnings": warnings,
    }


def plastic_screw_boss(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    dfm = evaluate_screw_boss_dfm(args)

    model = args["model"]
    raw_plane = args.get("sketch_plane", args.get("base_plane"))
    if raw_plane is None:
        raise CreosonError("sketch_plane (or base_plane) is required.")
    plane = _norm_plane(raw_plane)
    raw_center = args.get("center_mm", args.get("position", [0.0, 0.0]))
    cx, cy = float(raw_center[0]), float(raw_center[1])
    rev = bool(args.get("reverse_direction", False))
    base_name = str(args.get("name") or "SCREW_BOSS")
    orient_extra = {"orient_ref": args["orient_ref"]} if "orient_ref" in args else {}

    features: list[dict[str, Any]] = []

    # 1. Outer boss cylinder protrusion
    boss_res = modeling_toolkit.extrude_feature(
        client,
        {
            "model": model,
            "mode": "protrusion",
            "sketch_plane": plane,
            "section": {"kind": "circle", "center_mm": [cx, cy], "diameter_mm": dfm["outer_diameter_mm"]},
            "depth_type": "blind",
            "depth_mm": dfm["height_mm"],
            "reverse_direction": rev,
            "name": base_name[:31],
            **orient_extra,
        },
        runner=v5_runner,
    )
    features.append({"role": "boss_cylinder", **boss_res})

    # 2. Optional 4-wing cruciform gusset ribs (2 perpendicular bars)
    if dfm["add_cross_ribs"]:
        half_span = 0.5 * dfm["rib_span_mm"]
        half_t = 0.5 * dfm["rib_thickness_mm"]
        rib_x_res = modeling_toolkit.extrude_feature(
            client,
            {
                "model": model,
                "mode": "protrusion",
                "sketch_plane": plane,
                "section": {
                    "kind": "rectangle",
                    "corner_a_mm": [cx - half_span, cy - half_t],
                    "corner_b_mm": [cx + half_span, cy + half_t],
                },
                "depth_type": "blind",
                "depth_mm": dfm["rib_height_mm"],
                "reverse_direction": rev,
                "name": f"{base_name[:26]}_RIBX",
                **orient_extra,
            },
            runner=v5_runner,
        )
        features.append({"role": "cross_rib_x", **rib_x_res})

        if dfm["rib_count"] == 4:
            rib_y_res = modeling_toolkit.extrude_feature(
                client,
                {
                    "model": model,
                    "mode": "protrusion",
                    "sketch_plane": plane,
                    "section": {
                        "kind": "rectangle",
                        "corner_a_mm": [cx - half_t, cy - half_span],
                        "corner_b_mm": [cx + half_t, cy + half_span],
                    },
                    "depth_type": "blind",
                    "depth_mm": dfm["rib_height_mm"],
                    "reverse_direction": rev,
                    "name": f"{base_name[:26]}_RIBY",
                    **orient_extra,
                },
                runner=v5_runner,
            )
            features.append({"role": "cross_rib_y", **rib_y_res})

    # 3. Coaxial screw pilot bore cut (from top of boss downward if blind < height, else from base plane)
    cut_plane = plane
    cut_rev = rev
    if dfm["hole_depth_mm"] < dfm["height_mm"] - 1e-4:
        off_dist = dfm["height_mm"] - dfm["hole_depth_mm"]
        dtm_res = modeling_toolkit.datum_plane_offset(
            client,
            {
                "model": model,
                "reference": plane,
                "offset_mm": off_dist,
                "flip": rev,
                "name": f"{base_name[:26]}_BORE",
            },
            runner=v5_runner,
        )
        features.append({"role": "bore_start_datum", **dtm_res})
        cut_plane = {"surface_id": dtm_res["surface_id"]}

    bore_res = modeling_toolkit.extrude_feature(
        client,
        {
            "model": model,
            "mode": "cut",
            "sketch_plane": cut_plane,
            "section": {"kind": "circle", "center_mm": [cx, cy], "diameter_mm": dfm["inner_diameter_mm"]},
            "depth_type": "blind",
            "depth_mm": dfm["hole_depth_mm"],
            "reverse_direction": cut_rev,
            "name": f"{base_name[:26]}_HOLE",
            **orient_extra,
        },
        runner=v5_runner,
    )
    features.append({"role": "pilot_bore", **bore_res})

    return {
        "model": model,
        "center_mm": [cx, cy],
        "features": features,
        "feature_ids": [f["feature_id"] for f in features],
        "dfm_report": dfm,
        "verified": True,
    }


def evaluate_lip_groove_dfm(args: dict[str, Any]) -> dict[str, Any]:
    """Validate mating tolerances and compute exact inset sections for male lip / female groove."""
    raw_wt = args.get("wall_thickness_mm", args.get("wall_thickness"))
    raw_sh = args.get("step_height_mm", args.get("lip_height"))
    if raw_wt is None or raw_sh is None:
        raise CreosonError("wall_thickness_mm (or wall_thickness) and step_height_mm (or lip_height) are required.")
    wall_t = float(raw_wt)
    raw_sw = args.get("step_width_mm", args.get("lip_width"))
    step_w = float(raw_sw) if raw_sw is not None else 0.5 * wall_t
    step_h = float(raw_sh)
    xy_clearance = float(args["xy_clearance_mm"]) if "xy_clearance_mm" in args else float(args.get("clearance_mm", 0.08))
    z_clearance = float(args["z_clearance_mm"]) if "z_clearance_mm" in args else float(args.get("clearance_mm", 0.15))
    profile_kind = args.get("profile_kind", "male_lip")

    if wall_t <= 0.0 or step_h <= 0.0:
        raise CreosonError("wall_thickness and lip_height must be > 0.")
    if step_w <= 0.0 or step_w >= wall_t:
        raise CreosonError("step_width_mm (or lip_width) must satisfy 0 < lip_width < wall_thickness.")
    if xy_clearance < 0.0 or z_clearance < 0.0:
        raise CreosonError("xy_clearance_mm and z_clearance_mm must be >= 0 (negative clearances are unphysical).")
    if xy_clearance >= min(step_w, wall_t - step_w):
        raise CreosonError("xy_clearance_mm must be smaller than both lip and skirt half-widths.")

    clearance = xy_clearance
    female_skirt_t = step_w - 0.5 * xy_clearance
    male_lip_t = (wall_t - step_w) - 0.5 * xy_clearance
    if female_skirt_t <= 0.25 or male_lip_t <= 0.25:
        raise CreosonError(
            f"Remaining lip ({male_lip_t:.3f} mm) or skirt ({female_skirt_t:.3f} mm) thickness is below 0.25 mm."
        )

    outer = args.get("outer_boundary", args.get("rim_profile"))
    if outer is None:
        raise CreosonError("outer_boundary (or rim_profile) is required.")
    if profile_kind == "male_lip":
        lip_outer_sec = _inset_section(outer, step_w + 0.5 * xy_clearance)
        lip_inner_sec = _inset_section(outer, wall_t)
        sections = {"lip_outer_section": lip_outer_sec, "lip_inner_cavity_section": lip_inner_sec}
    else:
        groove_sec = _inset_section(outer, female_skirt_t)
        sections = {"groove_cut_section": groove_sec}

    warnings: list[str] = []
    if female_skirt_t < 0.7 or male_lip_t < 0.7:
        warnings.append(
            f"Thin mating wall warning: male_lip={male_lip_t:.2f} mm, female_skirt={female_skirt_t:.2f} mm (recommended >= 0.7 mm)."
        )
    if step_h > 2.5 * min(male_lip_t, female_skirt_t):
        warnings.append(
            f"Deep step aspect ratio warning: step_height ({step_h:.2f} mm) > 2.5x wall step; check ejector draft."
        )
    if clearance < 0.05:
        warnings.append("Tight mating clearance (< 0.05 mm) may cause assembly interference after molding shrinkage.")

    return {
        "profile_kind": profile_kind,
        "wall_thickness_mm": wall_t,
        "step_width_mm": step_w,
        "step_height_mm": step_h,
        "radial_clearance_mm": xy_clearance,
        "axial_clearance_mm": z_clearance,
        "xy_clearance_mm": xy_clearance,
        "z_clearance_mm": z_clearance,
        "male_lip_thickness_mm": round(male_lip_t, 4),
        "female_skirt_thickness_mm": round(female_skirt_t, 4),
        "sections": sections,
        "dfm_pass": len(warnings) == 0,
        "dfm_warnings": warnings,
    }


def plastic_lip_groove(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    plan = evaluate_lip_groove_dfm(args)

    model = args["model"]
    raw_plane = args.get("sketch_plane", args.get("rim_plane"))
    if raw_plane is None:
        raise CreosonError("sketch_plane (or rim_plane) is required.")
    plane = _norm_plane(raw_plane)
    rev = bool(args.get("reverse_direction", False))
    base_name = str(args.get("name") or ("MALE_LIP" if plan["profile_kind"] == "male_lip" else "FEMALE_GROOVE"))
    orient_extra = {"orient_ref": args["orient_ref"]} if "orient_ref" in args else {}

    features: list[dict[str, Any]] = []
    if plan["profile_kind"] == "male_lip":
        f_outer = modeling_toolkit.extrude_feature(
            client,
            {
                "model": model,
                "mode": "protrusion",
                "sketch_plane": plane,
                "section": plan["sections"]["lip_outer_section"],
                "depth_type": "blind",
                "depth_mm": plan["step_height_mm"],
                "reverse_direction": rev,
                "name": f"{base_name[:26]}_OUT",
                **orient_extra,
            },
            runner=v5_runner,
        )
        features.append({"role": "male_lip_protrusion", **f_outer})

        f_inner = modeling_toolkit.extrude_feature(
            client,
            {
                "model": model,
                "mode": "cut",
                "sketch_plane": plane,
                "section": plan["sections"]["lip_inner_cavity_section"],
                "depth_type": "blind",
                "depth_mm": plan["step_height_mm"],
                "reverse_direction": rev,
                "name": f"{base_name[:26]}_INN",
                **orient_extra,
            },
            runner=v5_runner,
        )
        features.append({"role": "male_lip_inner_clear", **f_inner})
    else:
        cut_depth = plan["step_height_mm"] + plan["axial_clearance_mm"]
        f_grv = modeling_toolkit.extrude_feature(
            client,
            {
                "model": model,
                "mode": "cut",
                "sketch_plane": plane,
                "section": plan["sections"]["groove_cut_section"],
                "depth_type": "blind",
                "depth_mm": cut_depth,
                "reverse_direction": rev,
                "name": base_name[:31],
                **orient_extra,
            },
            runner=v5_runner,
        )
        features.append({"role": "female_groove_cut", **f_grv})

    return {
        "model": model,
        "profile_kind": plan["profile_kind"],
        "features": features,
        "feature_ids": [f["feature_id"] for f in features],
        "mating_dimensions": {
            "male_lip_thickness_mm": plan["male_lip_thickness_mm"],
            "female_skirt_thickness_mm": plan["female_skirt_thickness_mm"],
            "radial_clearance_mm": plan["radial_clearance_mm"],
            "axial_clearance_mm": plan["axial_clearance_mm"],
            "step_height_mm": plan["step_height_mm"],
        },
        "dfm_warnings": plan["dfm_warnings"],
        "verified": True,
    }


def evaluate_snap_fit_mechanics(args: dict[str, Any]) -> dict[str, Any]:
    """Exact Euler-Bernoulli tapered cantilever snap-fit strain, force, and 2D profile computation."""
    raw_L = args.get("beam_length_mm", args.get("beam_length"))
    raw_t0 = args.get("root_thickness_mm", args.get("beam_thickness"))
    raw_b = args.get("beam_width_mm", args.get("beam_width"))
    raw_y = args.get("undercut_mm", args.get("hook_undercut_mm"))
    if raw_L is None or raw_t0 is None or raw_b is None or raw_y is None:
        raise CreosonError("beam_length, beam_thickness, beam_width, and hook_undercut_mm are required.")
    L = float(raw_L)
    t0 = float(raw_t0)
    t1 = float(args.get("tip_thickness_mm", 0.5 * t0))
    b = float(raw_b)
    y = float(raw_y)
    if L <= 0.0 or t0 <= 0.0 or b <= 0.0 or y <= 0.0:
        raise CreosonError("Snap-fit dimensions (beam_length, beam_thickness, beam_width, hook_undercut_mm) must be > 0.")
    lead_deg = float(args.get("lead_in_angle_deg", 30.0))
    ret_deg = float(args.get("return_angle_deg", 85.0))
    mat_key = str(args.get("material", "ABS")).upper()

    if t1 <= 0.0 or t1 > t0 + 1e-9:
        raise CreosonError("tip_thickness_mm must satisfy 0 < tip_thickness_mm <= root_thickness_mm.")
    if L <= t0:
        raise CreosonError("beam_length_mm must be strictly greater than root_thickness_mm.")
    if lead_deg < 10.0 or lead_deg > 60.0:
        raise CreosonError("lead_in_angle_deg must be within [10, 60] degrees.")
    if ret_deg < 30.0 or ret_deg > 90.0:
        raise CreosonError("return_angle_deg must be within [30, 90] degrees.")

    if mat_key == "CUSTOM":
        if "allowable_strain" not in args or "youngs_modulus_mpa" not in args:
            raise CreosonError("material='CUSTOM' requires allowable_strain and youngs_modulus_mpa.")
        eps_allow = float(args["allowable_strain"])
        E_mpa = float(args["youngs_modulus_mpa"])
        mu = float(args.get("friction_coeff", 0.35))
    else:
        if mat_key not in PLASTIC_MATERIALS:
            raise CreosonError(f"Unknown plastic material: {mat_key}")
        props = PLASTIC_MATERIALS[mat_key]
        eps_allow = float(args.get("allowable_strain", props["allowable_strain"]))
        E_mpa = float(args.get("youngs_modulus_mpa", props["youngs_modulus_mpa"]))
        mu = float(args.get("friction_coeff", props["friction_coeff"]))

    # Numerical Simpson integration of Euler-Bernoulli flexibility integral I_flex = int_0^L (L-x)^2 / h(x)^3 dx
    # Units: mm and MPa (N/mm^2) -> Force F in Newtons
    n_seg = 200
    dx = L / n_seg
    flex_int = 0.0
    max_strain_per_unit_force = 0.0
    for i in range(n_seg + 1):
        x = i * dx
        hx = t0 + (t1 - t0) * (x / L)
        integrand = ((L - x) ** 2) / (hx ** 3)
        weight = 1.0 if (i == 0 or i == n_seg) else (4.0 if i % 2 == 1 else 2.0)
        flex_int += weight * integrand
        # Surface bending strain per unit load F: (6 / (E * b)) * (L - x) / h(x)^2
        s_fac = (6.0 / (E_mpa * b)) * ((L - x) / (hx ** 2))
        if s_fac > max_strain_per_unit_force:
            max_strain_per_unit_force = s_fac
    flex_int *= dx / 3.0

    # Tip deflection y = (12 * F / (E * b)) * flex_int  =>  F = y * E * b / (12 * flex_int)
    deflection_force_n = (y * E_mpa * b) / (12.0 * flex_int)
    max_strain = deflection_force_n * max_strain_per_unit_force
    safety_factor = eps_allow / max(max_strain, 1e-12)
    max_allowable_undercut = y * safety_factor

    tan_a = math.tan(math.radians(lead_deg))
    denom_ins = 1.0 - mu * tan_a
    insertion_force_n = (
        deflection_force_n * (mu + tan_a) / denom_ins if denom_ins > 0.05 else float("inf")
    )

    warnings: list[str] = []
    if safety_factor < 1.0:
        warnings.append(
            f"OVERSTRAIN FAILURE: peak strain {max_strain:.4f} exceeds {mat_key} limit {eps_allow:.4f} "
            f"(SF={safety_factor:.2f}). Reduce undercut_mm <= {max_allowable_undercut:.2f} mm or increase beam_length_mm."
        )
    elif safety_factor < 1.25:
        warnings.append(f"Low fatigue margin: strain safety factor is {safety_factor:.2f} (< 1.25).")
    if L / t0 < 5.0:
        warnings.append(f"Short cantilever (L/t0 = {L / t0:.2f} < 5.0); shear deformation increases root stress.")

    # Build exact 2D closed snap-fit beam + hook polygon in local frame, then rotate/translate
    lead_len = y / tan_a
    ret_len = 0.0 if ret_deg >= 89.5 else y / math.tan(math.radians(ret_deg))
    hook_flat = max(0.5 * t1, 0.5)
    # Local beam runs along +X from 0 to L + hook, hook protrudes toward +Y
    x_hook_tip = L + hook_flat + lead_len
    x_hook_crest_end = L + hook_flat
    x_hook_back = max(0.25 * L, L - ret_len)

    local_poly = [
        (0.0, 0.0),
        (x_hook_tip, 0.0),
        (x_hook_tip, t1),
        (x_hook_crest_end, t1 + y),
        (L, t1 + y),
        (x_hook_back, t0 + (t1 - t0) * (x_hook_back / L)),
        (0.0, t0),
    ]
    raw_orig = args.get("origin_mm", args.get("position", [0.0, 0.0]))
    ox, oy = float(raw_orig[0]), float(raw_orig[1])
    ang = math.radians(float(args.get("direction_angle_deg", 0.0)))
    ca, sa = math.cos(ang), math.sin(ang)
    world_poly = [
        [round(ox + px * ca - py * sa, 4), round(oy + px * sa + py * ca, 4)]
        for px, py in local_poly
    ]

    return {
        "material": mat_key,
        "beam_length_mm": L,
        "root_thickness_mm": t0,
        "tip_thickness_mm": t1,
        "taper_ratio": round(t1 / t0, 4),
        "beam_width_mm": b,
        "undercut_mm": y,
        "lead_in_angle_deg": lead_deg,
        "return_angle_deg": ret_deg,
        "max_strain": round(max_strain, 6),
        "allowable_strain": eps_allow,
        "strain_safety_factor": round(safety_factor, 4),
        "max_allowable_undercut_mm": round(max_allowable_undercut, 4),
        "deflection_force_n": round(deflection_force_n, 3),
        "insertion_force_n": round(insertion_force_n, 3) if math.isfinite(insertion_force_n) else None,
        "profile_points_mm": world_poly,
        "dfm_pass": safety_factor >= 1.0,
        "dfm_warnings": warnings,
    }


def plastic_snap_fit(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    mech = evaluate_snap_fit_mechanics(args)

    if args.get("enforce_strain_limit", True) and not mech["dfm_pass"]:
        raise CreosonError(
            f"Snap-fit rejected by beam strain limit: {mech['dfm_warnings'][0]}",
            mechanics=mech,
        )

    extrude_args: dict[str, Any] = {
        "model": args["model"],
        "mode": "protrusion",
        "sketch_plane": _norm_plane(args["sketch_plane"]),
        "section": {"kind": "polygon", "points_mm": mech["profile_points_mm"]},
        "depth_type": args.get("depth_type", "symmetric"),
        "depth_mm": mech["beam_width_mm"],
        "reverse_direction": bool(args.get("reverse_direction", False)),
        "name": str(args.get("name") or "SNAP_FIT")[:31],
    }
    if "orient_ref" in args:
        extrude_args["orient_ref"] = args["orient_ref"]

    feat_res = modeling_toolkit.extrude_feature(client, extrude_args, runner=v5_runner)
    return {
        **feat_res,
        "mechanics": {k: v for k, v in mech.items() if k != "profile_points_mm"},
        "profile_points_mm": mech["profile_points_mm"],
    }


# =========================================================================
#        Flexible Modeling (FMX) History-Free STEP Edit Tools
# =========================================================================


def fmx_offset_surfaces(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    offset_mm = float(args["offset_mm"])
    if abs(offset_mm) < 1e-6:
        raise CreosonError("offset_mm must be nonzero.")

    payload: dict[str, Any] = {
        "op": "fmx_offset_surfaces",
        "surface_ids": args["surface_ids"],
        "offset_mm": offset_mm,
        "attach_geometry": bool(args.get("attach_geometry", True)),
        "recreate_rounds": bool(args.get("recreate_rounds", True)),
        "propagate_tangency": bool(args.get("propagate_tangency", True)),
        "flip_direction": bool(args.get("flip_direction", False)),
    }
    for key in ("model", "name"):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "offset_mm": offset_mm,
        "surface_count": len(args["surface_ids"]),
        "propagate_tangency": payload["propagate_tangency"],
        "recreate_rounds": payload["recreate_rounds"],
    }


def fmx_move_surfaces(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    tr = args.get("translation_mm", [0.0, 0.0, 0.0])
    rot = args.get("rotation_deg", [0.0, 0.0, 0.0])
    if all(abs(float(x)) < 1e-7 for x in tr) and all(abs(float(x)) < 1e-7 for x in rot):
        raise CreosonError("Provide a nonzero translation_mm [dx, dy, dz] or rotation_deg [rx, ry, rz].")

    payload: dict[str, Any] = {
        "op": "fmx_move_surfaces",
        "surface_ids": args["surface_ids"],
        "translation_mm": [float(x) for x in tr],
        "rotation_deg": [float(x) for x in rot],
        "attach_geometry": bool(args.get("attach_geometry", True)),
        "recreate_rounds": bool(args.get("recreate_rounds", True)),
        "propagate_tangency": bool(args.get("propagate_tangency", True)),
        "keep_original": bool(args.get("keep_original", False)),
    }
    for key in ("model", "exclude_surface_ids", "name"):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "translation_mm": payload["translation_mm"],
        "rotation_deg": payload["rotation_deg"],
        "surface_count": len(args["surface_ids"]),
    }


# =========================================================================
#        Native Sheetmetal & Batch Laser-Cutting DXF Tools
# =========================================================================


def sheetmetal_create_flat_wall(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    modeling_toolkit._validate_section(args["section"])
    if "model" not in args and "name" not in args:
        raise CreosonError("Provide 'model' (e.g. 'bracket.prt') or 'name' (e.g. 'bracket').")

    payload: dict[str, Any] = {
        "op": "smt_part_create_and_flat_wall",
        "thickness_mm": float(args["thickness_mm"]),
        "section": args["section"],
        "sketch_plane": args.get("sketch_plane", "TOP"),
        "create_part": bool(args.get("create_part", True)),
        "display": bool(args.get("display", True)),
    }
    for key in ("model", "name", "feature_name"):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "created_new_part": bool(data.get("created_new_part", False)),
        "thickness_mm": float(data.get("thickness_mm", args["thickness_mm"])),
        "is_sheetmetal": bool(data.get("is_sheetmetal", True)),
    }


def sheetmetal_add_flange(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    angle = float(args.get("angle_deg", 90.0))
    if abs(angle) <= 0.1 or abs(angle) >= 179.9:
        raise CreosonError("angle_deg must satisfy 0.1 < |angle_deg| < 179.9.")

    payload: dict[str, Any] = {
        "op": "smt_flange_wall",
        "model": args["model"],
        "edge_id": int(args["edge_id"]),
        "length_mm": float(args["length_mm"]),
        "angle_deg": angle,
    }
    for key in ("bend_radius_mm", "flip_direction", "name"):
        if key in args:
            payload[key] = args[key]

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    receipt = _verify_write_receipt(data)
    return {
        **receipt,
        "wall_type": data.get("wall_type", "flange"),
        "edge_id": int(args["edge_id"]),
        "angle_deg": angle,
        "length_mm": float(args["length_mm"]),
        "bend_radius_mm": float(data.get("bend_radius_mm", args.get("bend_radius_mm", 0.0))),
    }


def sheetmetal_export_flat_dxf(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    dest = Path(args["destination"]).expanduser().resolve()
    if dest.suffix.lower() != ".dxf":
        dest = dest.with_suffix(".dxf")
    dest.parent.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {
        "op": "smt_create_flat_pattern_and_dxf",
        "model": args["model"],
        "destination": str(dest),
        "restore_bent_state": bool(args.get("restore_bent_state", False)),
    }
    if "fixed_surface_id" in args:
        payload["fixed_surface_id"] = int(args["fixed_surface_id"])

    data = request_json(client, v5_runner, payload, writes=True, timeout=90)
    flat_l = float(data.get("flat_length_mm", 0.0))
    flat_w = float(data.get("flat_width_mm", 0.0))
    thick = float(data.get("thickness_mm", 0.0))
    return {
        "model": data.get("model", args["model"]),
        "destination": data.get("destination", str(dest)),
        "export_method": data.get("export_method", "pro2d_dxf"),
        "thickness_mm": round(thick, 4),
        "flat_length_mm": round(flat_l, 4),
        "flat_width_mm": round(flat_w, 4),
        "blank_area_mm2": round(flat_l * flat_w, 2),
        "bend_count": int(data.get("bend_count", 0)),
        "flat_pattern_feature_id": data.get("flat_pattern_feature_id", -1),
        "restored_bent_state": bool(data.get("restored_bent_state", False)),
        "verified": bool(data.get("created", True)),
    }


def sheetmetal_batch_export_dxf(client, args: dict, *, runner: Path) -> dict:
    _check_finite(args)
    v5_runner = _ensure_v5(runner)
    has_asm = "assembly" in args
    has_parts = "parts" in args
    if has_asm == has_parts:
        raise CreosonError("Provide exactly one of 'assembly' or 'parts' for batch sheetmetal DXF export.")

    out_dir = Path(args["output_directory"]).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    restore_bent = bool(args.get("restore_bent_state", True))
    include_meta = bool(args.get("include_meta_in_filename", True))
    default_mat = str(args.get("default_material", "UNSPECIFIED"))

    targets: list[dict[str, Any]] = []
    if has_asm:
        inv = assembly_workflows.inventory(client, {"assembly": args["assembly"], "include_skeletons": False})
        for row in inv["models"]:
            mname = row["model"]
            if mname.lower().endswith(".prt"):
                targets.append({"model": mname, "quantity": int(row["quantity"]), "material": default_mat})
    else:
        for item in args["parts"]:
            if isinstance(item, str):
                targets.append({"model": item, "quantity": 1, "material": default_mat})
            else:
                targets.append(
                    {
                        "model": item["model"],
                        "quantity": int(item.get("quantity", 1)),
                        "material": str(item.get("material", default_mat)),
                        **({"fixed_surface_id": item["fixed_surface_id"]} if "fixed_surface_id" in item else {}),
                    }
                )

    exported_items: list[dict[str, Any]] = []
    skipped_non_smt: list[str] = []
    errors: list[dict[str, Any]] = []
    by_thickness: dict[str, dict[str, Any]] = {}

    for tgt in targets:
        mname = tgt["model"]
        qty = tgt["quantity"]
        mat = tgt["material"]
        stem = Path(mname).stem
        provisional = out_dir / f"{stem}_flat.dxf"
        export_args: dict[str, Any] = {
            "model": mname,
            "destination": str(provisional),
            "restore_bent_state": restore_bent,
        }
        if "fixed_surface_id" in tgt:
            export_args["fixed_surface_id"] = tgt["fixed_surface_id"]

        try:
            exp = sheetmetal_export_flat_dxf(client, export_args, runner=v5_runner)
        except CreosonError as err:
            if err.details.get("stage") == "not_sheetmetal":
                skipped_non_smt.append(mname)
                continue
            errors.append({"model": mname, "error": str(err), "stage": err.details.get("stage")})
            continue

        final_dest = Path(exp["destination"])
        if include_meta and final_dest.is_file():
            t_tag = f"{exp['thickness_mm']:.2f}".rstrip("0").rstrip(".")
            renamed = out_dir / f"{stem}_t{t_tag}mm_x{qty}.dxf"
            if renamed != final_dest:
                if renamed.exists():
                    renamed.unlink()
                final_dest.rename(renamed)
                final_dest = renamed
                exp["destination"] = str(final_dest)

        blank_area = float(exp["blank_area_mm2"])
        total_area = round(blank_area * qty, 2)
        row = {
            "part_name": mname,
            "quantity": qty,
            "material": mat,
            "thickness_mm": exp["thickness_mm"],
            "flat_length_mm": exp["flat_length_mm"],
            "flat_width_mm": exp["flat_width_mm"],
            "bend_count": exp["bend_count"],
            "blank_area_mm2": blank_area,
            "total_area_mm2": total_area,
            "dxf_file": str(final_dest),
            "export_method": exp["export_method"],
        }
        exported_items.append(row)

        t_key = f"{exp['thickness_mm']:.2f}"
        grp = by_thickness.setdefault(
            t_key, {"thickness_mm": exp["thickness_mm"], "part_types": 0, "total_pieces": 0, "total_area_mm2": 0.0}
        )
        grp["part_types"] += 1
        grp["total_pieces"] += qty
        grp["total_area_mm2"] = round(grp["total_area_mm2"] + total_area, 2)

    csv_path = out_dir / "laser_cut_list.csv"
    fieldnames = [
        "part_name",
        "quantity",
        "material",
        "thickness_mm",
        "flat_length_mm",
        "flat_width_mm",
        "bend_count",
        "blank_area_mm2",
        "total_area_mm2",
        "dxf_file",
        "export_method",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(exported_items)

    total_area_mm2 = sum(item["total_area_mm2"] for item in exported_items)
    summary = {
        "source": args["assembly"] if has_asm else "explicit_part_list",
        "output_directory": str(out_dir),
        "bom_csv_path": str(csv_path),
        "bom_json_path": str(out_dir / "laser_cut_list.json"),
        "total_sheetmetal_parts": len(exported_items),
        "total_cut_pieces": sum(item["quantity"] for item in exported_items),
        "total_blank_area_mm2": round(total_area_mm2, 2),
        "total_blank_area_m2": round(total_area_mm2 / 1_000_000.0, 6),
        "grouped_by_thickness_mm": list(by_thickness.values()),
        "items": exported_items,
        "skipped_non_sheetmetal": skipped_non_smt,
        "errors": errors,
        "verified": True,
    }
    (out_dir / "laser_cut_list.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary


# =========================================================================
#                           MCP Tool Registration
# =========================================================================


def tools(runner: Path | None) -> dict:
    entries = [
        binding(
            "generate_freeform_nurbs_step",
            "Generate a procedural ISO-10303-21 STEP file with bicubic NURBS (B_SPLINE_SURFACE_WITH_KNOTS) "
            "and optional Catmull-Clark subdivision smoothing from organic presets (dome, figurine, ergonomic_grip, "
            "appliance_shell), multi-station loft profiles, or an explicit U x V x 3 control-point grid. "
            "Computes offline differential-geometry curvature & shellability metrics, and optionally imports into Creo.",
            partial(generate_freeform_nurbs_step, runner=runner),
            {
                "destination": DESTINATION,
                "model_name": NAME,
                "preset": choices("dome", "figurine", "ergonomic_grip", "appliance_shell"),
                "length_mm": POSITIVE,
                "width_mm": POSITIVE,
                "height_mm": POSITIVE,
                "v_samples": {"type": "integer", "minimum": 6, "maximum": 128},
                "profiles": {"type": "array", "items": PROFILE_STATION, "minItems": 2, "maxItems": 128},
                "control_points": CONTROL_GRID,
                "degree_u": {"type": "integer", "minimum": 1, "maximum": 5},
                "degree_v": {"type": "integer", "minimum": 1, "maximum": 5},
                "subdivision_levels": {"type": "integer", "minimum": 0, "maximum": 3},
                "closed_v": BOOLEAN,
                "close_caps": BOOLEAN,
                "cap_planarity_tol_mm": POSITIVE,
                "nonplanar_cap_policy": choices("error", "open_shell"),
                "check_shellability_thickness_mm": POSITIVE,
                "shell_direction": choices("inward", "outward", "both"),
                "import_to_creo": BOOLEAN,
                "part_name": NAME,
                "display": BOOLEAN,
            },
            required=("destination",),
            writes=True,
        ),
    ]

    if helper_protocol(runner) >= 5 and runner is not None:
        entries.extend(
            [
                binding(
                    "check_shellability",
                    "Audit principal curvature radii across solid or quilt surfaces in Creo to predict whether shelling "
                    "or thickening by target_thickness_mm will succeed or self-intersect (R_concave <= thickness).",
                    partial(check_shellability, runner=runner),
                    {
                        "model": MODEL_PART,
                        "target_thickness_mm": POSITIVE,
                        "shell_direction": choices("inward", "outward", "both"),
                        "uv_samples": {"type": "integer", "minimum": 3, "maximum": 31},
                        "surface_ids": SURFACE_ID_LIST,
                        "quilt_id": ENTITY_ID,
                    },
                    required=("target_thickness_mm",),
                ),
                binding(
                    "quilt_thicken_solidify",
                    "Thicken an open surface quilt into a solid wall (ProThicken) or solidify a closed quilt volume "
                    "(ProSolidify) in Creo, with optional automatic curvature shellability pre-check.",
                    partial(quilt_thicken_solidify, runner=runner),
                    {
                        "model": MODEL_PART,
                        "operation": choices("thicken", "solidify"),
                        "mode": choices("protrusion", "cut", "patch"),
                        "thickness_mm": POSITIVE,
                        "quilt_id": ENTITY_ID,
                        "feature_id": ENTITY_ID,
                        "side": choices("side_one", "side_two", "both_sides"),
                        "offset_method": choices("normal_to_surface", "auto_scale"),
                        "precheck_shellability": BOOLEAN,
                        "force": BOOLEAN,
                        "name": NAME,
                    },
                    required=(),
                    writes=True,
                ),
                binding(
                    "plastic_screw_boss",
                    "Create an injection-molded plastic screw boss (BOSS) with configurable draft_deg, 0/2/4 cruciform "
                    "gusset ribs, and coaxial pilot bore, enforcing plastic DFM wall-thickness sink-mark checks.",
                    partial(plastic_screw_boss, runner=runner),
                    {
                        "model": MODEL_PART,
                        "sketch_plane": FLEX_PLANAR_REF,
                        "base_plane": FLEX_PLANAR_REF,
                        "orient_ref": ORIENT_REF,
                        "center_mm": POINT2,
                        "position": POINT2,
                        "outer_diameter_mm": POSITIVE,
                        "outer_dia": POSITIVE,
                        "inner_diameter_mm": POSITIVE,
                        "inner_hole_dia": POSITIVE,
                        "height_mm": POSITIVE,
                        "draft_deg": {"type": "number", "minimum": 0.0, "maximum": 15.0},
                        "rib_count": {"type": "integer", "enum": [0, 2, 4]},
                        "nominal_wall_thickness_mm": POSITIVE,
                        "add_cross_ribs": BOOLEAN,
                        "rib_thickness_mm": POSITIVE,
                        "rib_height_mm": POSITIVE,
                        "rib_span_mm": POSITIVE,
                        "hole_depth_mm": POSITIVE,
                        "reverse_direction": BOOLEAN,
                        "name": NAME,
                    },
                    required=("model", "height_mm"),
                    writes=True,
                ),
                binding(
                    "plastic_lip_groove",
                    "Create a mating male lip or female groove enclosure parting step (公母配合止口) along a rectangular, "
                    "polygonal, or circular shell rim with configurable xy_clearance_mm (default 0.08) and z_clearance_mm (default 0.15).",
                    partial(plastic_lip_groove, runner=runner),
                    {
                        "model": MODEL_PART,
                        "sketch_plane": FLEX_PLANAR_REF,
                        "rim_plane": FLEX_PLANAR_REF,
                        "orient_ref": ORIENT_REF,
                        "profile_kind": choices("male_lip", "female_groove"),
                        "outer_boundary": SIMPLE_SECTION,
                        "rim_profile": SIMPLE_SECTION,
                        "wall_thickness_mm": POSITIVE,
                        "wall_thickness": POSITIVE,
                        "step_width_mm": POSITIVE,
                        "lip_width": POSITIVE,
                        "step_height_mm": POSITIVE,
                        "lip_height": POSITIVE,
                        "clearance_mm": {"type": "number", "minimum": 0.0, "maximum": 2.0},
                        "xy_clearance_mm": {"type": "number", "minimum": 0.0, "maximum": 2.0},
                        "z_clearance_mm": {"type": "number", "minimum": 0.0, "maximum": 5.0},
                        "reverse_direction": BOOLEAN,
                        "name": NAME,
                    },
                    required=("model",),
                    writes=True,
                ),
                binding(
                    "plastic_snap_fit",
                    "Create a tapered cantilever plastic snap-fit hook (悬臂卡扣) with Euler-Bernoulli peak bending "
                    "strain verification against thermoplastic material strain limits and insertion force calculation.",
                    partial(plastic_snap_fit, runner=runner),
                    {
                        "model": MODEL_PART,
                        "sketch_plane": FLEX_PLANAR_REF,
                        "orient_ref": ORIENT_REF,
                        "origin_mm": POINT2,
                        "position": POINT2,
                        "beam_length_mm": POSITIVE,
                        "beam_length": POSITIVE,
                        "root_thickness_mm": POSITIVE,
                        "beam_thickness": POSITIVE,
                        "tip_thickness_mm": POSITIVE,
                        "beam_width_mm": POSITIVE,
                        "beam_width": POSITIVE,
                        "undercut_mm": POSITIVE,
                        "hook_undercut_mm": POSITIVE,
                        "lead_in_angle_deg": {"type": "number", "minimum": 10.0, "maximum": 60.0},
                        "return_angle_deg": {"type": "number", "minimum": 30.0, "maximum": 90.0},
                        "material": choices("ABS", "PC", "PC_ABS", "PA66", "POM", "PP", "PBT", "CUSTOM"),
                        "allowable_strain": POSITIVE,
                        "youngs_modulus_mpa": POSITIVE,
                        "friction_coeff": {"type": "number", "minimum": 0.01, "maximum": 1.0},
                        "direction_angle_deg": NUMBER,
                        "depth_type": choices("symmetric", "blind"),
                        "enforce_strain_limit": BOOLEAN,
                        "reverse_direction": BOOLEAN,
                        "name": NAME,
                    },
                    required=("model", "sketch_plane"),
                    writes=True,
                ),
                binding(
                    "fmx_offset_surfaces",
                    "History-free Flexible Modeling (FMX) surface offset (PRO_FEAT_FLX_OGF) on imported STEP or native "
                    "parts: resize holes, bosses, or walls by offset_mm while auto-reattaching rounds and tangency.",
                    partial(fmx_offset_surfaces, runner=runner),
                    {
                        "model": MODEL_PART,
                        "surface_ids": SURFACE_ID_LIST,
                        "offset_mm": NUMBER,
                        "attach_geometry": BOOLEAN,
                        "recreate_rounds": BOOLEAN,
                        "propagate_tangency": BOOLEAN,
                        "flip_direction": BOOLEAN,
                        "name": NAME,
                    },
                    required=("surface_ids", "offset_mm"),
                    writes=True,
                ),
                binding(
                    "fmx_move_surfaces",
                    "History-free Flexible Modeling (FMX) 3D surface move/rotate (PRO_FEAT_FLEXMOVE) on imported STEP "
                    "or native parts: translate by [dx, dy, dz] mm and/or rotate by [rx, ry, rz] deg.",
                    partial(fmx_move_surfaces, runner=runner),
                    {
                        "model": MODEL_PART,
                        "surface_ids": SURFACE_ID_LIST,
                        "exclude_surface_ids": SURFACE_ID_LIST,
                        "translation_mm": POINT3,
                        "rotation_deg": POINT3,
                        "attach_geometry": BOOLEAN,
                        "recreate_rounds": BOOLEAN,
                        "propagate_tangency": BOOLEAN,
                        "keep_original": BOOLEAN,
                        "name": NAME,
                    },
                    required=("surface_ids",),
                    writes=True,
                ),
                binding(
                    "sheetmetal_create_flat_wall",
                    "Create a native Creo sheetmetal part (or initialize sheetmetal subtype) and add a base flat wall "
                    "with exact thickness_mm and closed 2D profile.",
                    partial(sheetmetal_create_flat_wall, runner=runner),
                    {
                        "model": MODEL_PART,
                        "name": NAME,
                        "thickness_mm": POSITIVE,
                        "section": SIMPLE_SECTION,
                        "sketch_plane": {"type": "string", "pattern": r"^[A-Za-z0-9_-]{1,31}$"},
                        "create_part": BOOLEAN,
                        "display": BOOLEAN,
                        "feature_name": NAME,
                    },
                    required=("thickness_mm", "section"),
                    writes=True,
                ),
                binding(
                    "sheetmetal_add_flange",
                    "Attach a bent sheetmetal flange wall along a straight sheetmetal edge with angle_deg, length_mm, "
                    "and bend_radius_mm.",
                    partial(sheetmetal_add_flange, runner=runner),
                    {
                        "model": MODEL_PART,
                        "edge_id": ENTITY_ID,
                        "length_mm": POSITIVE,
                        "angle_deg": {"type": "number", "exclusiveMinimum": -179.9, "exclusiveMaximum": 179.9},
                        "bend_radius_mm": {"type": "number", "minimum": 0.0},
                        "flip_direction": BOOLEAN,
                        "name": NAME,
                    },
                    required=("model", "edge_id", "length_mm"),
                    writes=True,
                ),
                binding(
                    "sheetmetal_export_flat_dxf",
                    "Unbend/create a sheetmetal flat pattern in Creo, measure 2D blank flat_length_mm x flat_width_mm "
                    "and bend_count, and export a 1:1 laser-cutting DXF.",
                    partial(sheetmetal_export_flat_dxf, runner=runner),
                    {
                        "model": MODEL_PART,
                        "destination": DESTINATION,
                        "fixed_surface_id": ENTITY_ID,
                        "restore_bent_state": BOOLEAN,
                    },
                    required=("model", "destination"),
                    writes=True,
                ),
                binding(
                    "sheetmetal_batch_export_dxf",
                    "Batch-flatten every sheetmetal part in an assembly or explicit part list to 1:1 laser-cutting DXF "
                    "files and generate laser_cut_list.csv + laser_cut_list.json BOM with blank areas grouped by thickness.",
                    partial(sheetmetal_batch_export_dxf, runner=runner),
                    {
                        "assembly": ASSEMBLY,
                        "parts": {"type": "array", "items": BATCH_PART_ITEM, "minItems": 1, "maxItems": 500},
                        "output_directory": DIRECTORY,
                        "default_material": STRING,
                        "restore_bent_state": BOOLEAN,
                        "include_meta_in_filename": BOOLEAN,
                    },
                    required=("output_directory",),
                    writes=True,
                ),
            ]
        )

    return {entry.tool.name: entry for entry in entries}
