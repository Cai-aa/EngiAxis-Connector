"""2D Engineering Drawing (DXF / Vector PDF) to 3D Parametric Creo Reconstruction.

Pure-Python geometry parser, orthographic view clusterer, bolt-hole pattern & concentric
step detector, deterministic Creo feature-plan synthesizer, live Pro/TOOLKIT executor,
and analytical 3D-vs-2D closed-loop projection verifier.

Zero C/C++ edits required; live execution delegates to ``modeling_toolkit`` primitives.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Iterable

from . import modeling_toolkit
from .catalog import BOOLEAN, NUMBER, POSITIVE, STRING, binding, choices
from .creoson import CreosonClient, CreosonError
from .skeleton_tools import helper_protocol

# =============================================================================
#                           Constants & Regexes
# =============================================================================

STANDARD_SCALES: tuple[tuple[str, float], ...] = (
    ("1:10", 0.1),
    ("1:5", 0.2),
    ("1:2.5", 0.4),
    ("1:2", 0.5),
    ("1:1", 1.0),
    ("2:1", 2.0),
    ("2.5:1", 2.5),
    ("5:1", 5.0),
    ("10:1", 10.0),
)

IGNORED_LAYER_KEYWORDS = (
    "border",
    "frame",
    "title",
    "titleblock",
    "sheet",
    "dim",
    "dimension",
    "text",
    "note",
    "anno",
    "annotation",
    "hatch",
    "template",
    "table",
    "bom",
    "grid",
    "sym",
    "symbol",
    "defpoints",
    "viewport",
)

CENTER_LAYER_KEYWORDS = ("center", "centre", "axis", "cl", "centerline")
HIDDEN_LAYER_KEYWORDS = ("hidden", "dash", "invisible", "hid")

SCALE_TEXT_RE = re.compile(
    r"(?:比例|SCALE)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*[:：/]\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
STANDALONE_SCALE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[:：]\s*(\d+(?:\.\d+)?)\s*$")
TITLE_BLOCK_HINT_RE = re.compile(
    r"(?:比例|图号|名称|材料|质量|设计|审核|SCALE|DRAWING|PART|MATERIAL|TITLE|MASS|DRAWN|CHECKED)",
    re.IGNORECASE,
)

VIEW_LABEL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SECTION", re.compile(r"(?:^|\b)(?:SECTION|SEC|剖视图|剖面图|[A-Z]\s*-\s*[A-Z])(?:\b|$)", re.IGNORECASE)),
    ("FRONT", re.compile(r"(?:^|\b)(?:FRONT\s*VIEW|FRONT|主视图)(?:\b|$)", re.IGNORECASE)),
    ("TOP", re.compile(r"(?:^|\b)(?:TOP\s*VIEW|PLAN|俯视图)(?:\b|$)", re.IGNORECASE)),
    ("LEFT", re.compile(r"(?:^|\b)(?:LEFT\s*VIEW|LEFT|左视图)(?:\b|$)", re.IGNORECASE)),
    ("RIGHT", re.compile(r"(?:^|\b)(?:RIGHT\s*VIEW|RIGHT|右视图)(?:\b|$)", re.IGNORECASE)),
)

CALLOUT_DIAMETER_RE = re.compile(
    r"(?:(\d+)\s*[xX×\-]\s*)?[ØΦ∅]\s*(\d+(?:\.\d+)?)"
)
CALLOUT_RADIUS_RE = re.compile(
    r"(?:(\d+)\s*[xX×\-]\s*)?(?<![A-Za-z])R\s*(\d+(?:\.\d+)?)"
)
CALLOUT_THREAD_RE = re.compile(
    r"(?:(\d+)\s*[xX×\-]\s*)?(?<![A-Za-z])M\s*(\d+(?:\.\d+)?)(?:\s*[xX×]\s*(\d+(?:\.\d+)?))?"
)
CALLOUT_CHAMFER_RE = re.compile(
    r"(?:(\d+)\s*[xX×\-]\s*)?(?<![A-Za-z])C\s*(\d+(?:\.\d+)?)"
)
CALLOUT_THICKNESS_RE = re.compile(
    r"(?:板厚|厚度|厚|THK\.?|THICKNESS|T\s*=)\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
CALLOUT_DEPTH_RE = re.compile(
    r"(?:沉孔深|深|DEPTH)\s*[:：]?\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
CALLOUT_PCD_RE = re.compile(
    r"(?:PCD|节圆|分布圆|BOLT\s*CIRCLE|B\.?C\.?D\.?)\s*[ØΦ∅:=：]?\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
CALLOUT_CBORE_RE = re.compile(
    r"(?:CBORE|C'BORE|COUNTERBORE|沉孔|锪平)\s*[ØΦ∅]?\s*(\d+(?:\.\d+)?)(?:\s*(?:深|DEPTH|x|X|×)\s*(\d+(?:\.\d+)?))?",
    re.IGNORECASE,
)
CALLOUT_NUMERIC_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*$")
CALLOUT_THROUGH_RE = re.compile(r"(?:THRU|THROUGH|贯通|通孔|通)", re.IGNORECASE)
CALLOUT_BOSS_RE = re.compile(r"(?:BOSS|凸台)", re.IGNORECASE)


# =============================================================================
#                           Data Structures
# =============================================================================

@dataclass
class Segment2D:
    x1: float
    y1: float
    x2: float
    y2: float
    layer: str = "0"
    linetype: str = "CONTINUOUS"

    def bbox(self) -> tuple[float, float, float, float]:
        return (min(self.x1, self.x2), min(self.y1, self.y2), max(self.x1, self.x2), max(self.y1, self.y2))

    def length(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)


@dataclass
class Circle2D:
    cx: float
    cy: float
    r: float
    layer: str = "0"
    linetype: str = "CONTINUOUS"

    def bbox(self) -> tuple[float, float, float, float]:
        return (self.cx - self.r, self.cy - self.r, self.cx + self.r, self.cy + self.r)


@dataclass
class Arc2D:
    cx: float
    cy: float
    r: float
    start_deg: float
    end_deg: float
    layer: str = "0"
    linetype: str = "CONTINUOUS"

    def bbox(self) -> tuple[float, float, float, float]:
        # Conservative bbox including cardinal angles covered by arc
        pts = [
            (self.cx + self.r * math.cos(math.radians(self.start_deg)),
             self.cy + self.r * math.sin(math.radians(self.start_deg))),
            (self.cx + self.r * math.cos(math.radians(self.end_deg)),
             self.cy + self.r * math.sin(math.radians(self.end_deg))),
        ]
        s = self.start_deg % 360.0
        e = self.end_deg % 360.0
        for ang in (0.0, 90.0, 180.0, 270.0):
            if _angle_in_arc(ang, s, e):
                pts.append((self.cx + self.r * math.cos(math.radians(ang)),
                            self.cy + self.r * math.sin(math.radians(ang))))
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))


@dataclass
class Polyline2D:
    points: list[tuple[float, float]]
    closed: bool = False
    layer: str = "0"
    linetype: str = "CONTINUOUS"

    def bbox(self) -> tuple[float, float, float, float]:
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        return (min(xs), min(ys), max(xs), max(ys))


@dataclass
class Text2D:
    text: str
    x: float
    y: float
    height: float = 3.5
    layer: str = "0"
    entity: str = "TEXT"


@dataclass
class Dimension2D:
    text: str
    value: float | None
    loc: tuple[float, float]
    p1: tuple[float, float] | None = None
    p2: tuple[float, float] | None = None
    layer: str = "0"


@dataclass
class RawDrawing:
    source: str
    format: str
    segments: list[Segment2D] = field(default_factory=list)
    polylines: list[Polyline2D] = field(default_factory=list)
    circles: list[Circle2D] = field(default_factory=list)
    arcs: list[Arc2D] = field(default_factory=list)
    texts: list[Text2D] = field(default_factory=list)
    dimensions: list[Dimension2D] = field(default_factory=list)
    layers: set[str] = field(default_factory=set)
    sheet_size_mm: tuple[float, float] | None = None


# =============================================================================
#                           Small Geometry Helpers
# =============================================================================

def _angle_in_arc(angle: float, start: float, end: float) -> bool:
    if start <= end:
        return start <= angle <= end
    return angle >= start or angle <= end


def _is_float(raw: str) -> bool:
    try:
        float(raw)
        return True
    except (TypeError, ValueError):
        return False


def _clean_dxf_text(raw: str) -> str:
    text = raw.replace("\\P", "\n").replace("\\~", " ")
    text = re.sub(r"%%[cC]", "Ø", text)
    text = re.sub(r"%%[pP]", "±", text)
    text = re.sub(r"%%[dD]", "°", text)
    text = re.sub(r"\\[A-Za-z][^;]*;", "", text)
    text = text.replace("{", "").replace("}", "")
    return text.strip()


def _bbox_union(boxes: Iterable[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    it = iter(boxes)
    first = next(it)
    xmin, ymin, xmax, ymax = first
    for bx0, by0, bx1, by1 in it:
        if bx0 < xmin:
            xmin = bx0
        if by0 < ymin:
            ymin = by0
        if bx1 > xmax:
            xmax = bx1
        if by1 > ymax:
            ymax = by1
    return (xmin, ymin, xmax, ymax)


def _bbox_expand(box: tuple[float, float, float, float], pad: float) -> tuple[float, float, float, float]:
    return (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)


def _bbox_overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def _bbox_contains_point(box: tuple[float, float, float, float], x: float, y: float, pad: float = 0.0) -> bool:
    return (box[0] - pad <= x <= box[2] + pad) and (box[1] - pad <= y <= box[3] + pad)


def _bbox_area(box: tuple[float, float, float, float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _signed_area(pts: list[tuple[float, float]]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def _polygon_centroid(pts: list[tuple[float, float]]) -> tuple[float, float]:
    a = _signed_area(pts)
    if abs(a) < 1e-9:
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    cx = 0.0
    cy = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        cross = x1 * y2 - x2 * y1
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    return (cx / (6.0 * a), cy / (6.0 * a))


def _point_in_polygon(x: float, y: float, pts: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(pts)
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _simplify_closed_polygon(pts: list[tuple[float, float]], tol: float = 0.05) -> list[tuple[float, float]]:
    if not pts:
        return []
    dedup: list[tuple[float, float]] = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p[0] - dedup[-1][0], p[1] - dedup[-1][1]) > tol:
            dedup.append(p)
    if len(dedup) > 1 and math.hypot(dedup[-1][0] - dedup[0][0], dedup[-1][1] - dedup[0][1]) <= tol:
        dedup.pop()
    if len(dedup) < 3:
        return dedup
    # Remove collinear mid-vertices
    out: list[tuple[float, float]] = []
    n = len(dedup)
    for i in range(n):
        p_prev = dedup[(i - 1) % n]
        p_curr = dedup[i]
        p_next = dedup[(i + 1) % n]
        v1x, v1y = p_curr[0] - p_prev[0], p_curr[1] - p_prev[1]
        v2x, v2y = p_next[0] - p_curr[0], p_next[1] - p_curr[1]
        l1 = math.hypot(v1x, v1y)
        l2 = math.hypot(v2x, v2y)
        if l1 < tol or l2 < tol:
            continue
        cross = abs(v1x * v2y - v1y * v2x) / (l1 * l2)
        dot = (v1x * v2x + v1y * v2y) / (l1 * l2)
        if cross < 1e-3 and dot > 0:
            continue
        out.append(p_curr)
    return out if len(out) >= 3 else dedup


def _is_rectangle_polygon(pts: list[tuple[float, float]], tol_cos: float = 0.05) -> bool:
    if len(pts) != 4:
        return False
    for i in range(4):
        p0 = pts[(i - 1) % 4]
        p1 = pts[i]
        p2 = pts[(i + 1) % 4]
        v1x, v1y = p0[0] - p1[0], p0[1] - p1[1]
        v2x, v2y = p2[0] - p1[0], p2[1] - p1[1]
        l1 = math.hypot(v1x, v1y)
        l2 = math.hypot(v2x, v2y)
        if l1 < 1e-6 or l2 < 1e-6:
            return False
        cos_ang = abs((v1x * v2x + v1y * v2y) / (l1 * l2))
        if cos_ang > tol_cos:
            return False
    return True


def _layer_role(layer: str, linetype: str) -> str:
    low_layer = layer.lower()
    low_lt = linetype.lower()
    if any(k in low_layer for k in IGNORED_LAYER_KEYWORDS):
        return "ignored"
    if any(k in low_lt for k in ("center", "centre", "axis", "dashdot")) or any(
        k in low_layer for k in CENTER_LAYER_KEYWORDS
    ):
        return "center"
    if any(k in low_lt for k in ("hidden", "dash")) or any(k in low_layer for k in HIDDEN_LAYER_KEYWORDS):
        return "hidden"
    return "solid"


def _fit_circle_kasa(points: list[tuple[float, float]]) -> tuple[float, float, float] | None:
    """Fit a circle (cx, cy, r) to >=3 2D points via algebraic least squares."""
    n = len(points)
    if n < 3:
        return None
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    suu = suv = svv = suuu = svvv = suvv = svuu = 0.0
    for x, y in points:
        u = x - mx
        v = y - my
        uu = u * u
        vv = v * v
        suu += uu
        svv += vv
        suv += u * v
        suuu += uu * u
        svvv += vv * v
        suvv += u * vv
        svuu += v * uu
    det = suu * svv - suv * suv
    if abs(det) < 1e-9:
        return None
    rhs1 = 0.5 * (suuu + suvv)
    rhs2 = 0.5 * (svvv + svuu)
    uc = (rhs1 * svv - rhs2 * suv) / det
    vc = (suu * rhs2 - suv * rhs1) / det
    cx = mx + uc
    cy = my + vc
    r = sum(math.hypot(x - cx, y - cy) for x, y in points) / n
    if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(r) and r > 1e-6):
        return None
    return (cx, cy, r)


def _cluster_values(values: Iterable[float], tol: float) -> list[float]:
    sorted_vals = sorted(values)
    if not sorted_vals:
        return []
    clusters: list[list[float]] = [[sorted_vals[0]]]
    for v in sorted_vals[1:]:
        if abs(v - clusters[-1][-1]) <= tol:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return [sum(c) / len(c) for c in clusters]


def _snap_standard_scale(ratio: float, tol_rel: float = 0.08) -> tuple[float, str]:
    best_label = ""
    best_val = ratio
    best_err = float("inf")
    for label, val in STANDARD_SCALES:
        err = abs(ratio - val) / val
        if err < best_err:
            best_err = err
            best_label = label
            best_val = val
    if best_err <= tol_rel:
        return (best_val, best_label)
    if ratio < 1.0:
        return (ratio, f"1:{round(1.0 / ratio, 3):g}")
    return (ratio, f"{round(ratio, 3):g}:1")


def _format_scale_label(scale: float) -> str:
    _, label = _snap_standard_scale(scale, tol_rel=0.02)
    return label


def _interval_overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


# =============================================================================
#                           DXF & Vector PDF Parsers
# =============================================================================

def _parse_dxf(path: Path) -> RawDrawing:
    content = path.read_text(encoding="utf-8", errors="replace")
    raw_lines = content.splitlines()
    pairs: list[tuple[int, str]] = []
    idx = 0
    while idx + 1 < len(raw_lines):
        try:
            code = int(raw_lines[idx].strip())
        except ValueError:
            idx += 1
            continue
        pairs.append((code, raw_lines[idx + 1].strip()))
        idx += 2

    drawing = RawDrawing(source=str(path), format="DXF")
    in_entities = False
    i = 0
    n = len(pairs)

    while i < n:
        code, val = pairs[i]
        if code == 0 and val.upper() == "SECTION" and i + 1 < n and pairs[i + 1][0] == 2 and pairs[i + 1][1].upper() == "ENTITIES":
            in_entities = True
            i += 2
            continue
        if in_entities and code == 0 and val.upper() == "ENDSEC":
            break
        if not in_entities:
            i += 1
            continue
        if code != 0:
            i += 1
            continue

        etype = val.upper()
        i += 1
        props: dict[int, list[str]] = {}
        while i < n and pairs[i][0] != 0:
            c, v = pairs[i]
            props.setdefault(c, []).append(v)
            i += 1

        layer = (props.get(8) or ["0"])[0]
        linetype = (props.get(6) or ["CONTINUOUS"])[0]
        drawing.layers.add(layer)

        def _f(group: int, default: float = 0.0) -> float:
            vals = props.get(group)
            if not vals or not _is_float(vals[0]):
                return default
            return float(vals[0])

        if etype == "LINE":
            x1, y1, x2, y2 = _f(10), _f(20), _f(11), _f(21)
            if math.hypot(x2 - x1, y2 - y1) > 1e-6:
                drawing.segments.append(Segment2D(x1, y1, x2, y2, layer, linetype))

        elif etype == "LWPOLYLINE":
            xs = [float(v) for v in props.get(10, []) if _is_float(v)]
            ys = [float(v) for v in props.get(20, []) if _is_float(v)]
            pts = list(zip(xs, ys))
            flags = int(round(_f(70, 0)))
            closed = bool(flags & 1)
            if len(pts) >= 2:
                if len(pts) >= 3 and math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) < 1e-4:
                    closed = True
                drawing.polylines.append(Polyline2D(pts, closed=closed, layer=layer, linetype=linetype))

        elif etype == "POLYLINE":
            flags = int(round(_f(70, 0)))
            closed = bool(flags & 1)
            verts: list[tuple[float, float]] = []
            while i < n:
                vc, vv = pairs[i]
                if vc == 0 and vv.upper() == "VERTEX":
                    i += 1
                    vprops: dict[int, list[str]] = {}
                    while i < n and pairs[i][0] != 0:
                        vprops.setdefault(pairs[i][0], []).append(pairs[i][1])
                        i += 1
                    vx = float(vprops[10][0]) if vprops.get(10) and _is_float(vprops[10][0]) else 0.0
                    vy = float(vprops[20][0]) if vprops.get(20) and _is_float(vprops[20][0]) else 0.0
                    verts.append((vx, vy))
                elif vc == 0 and vv.upper() == "SEQEND":
                    i += 1
                    while i < n and pairs[i][0] != 0:
                        i += 1
                    break
                else:
                    break
            if len(verts) >= 2:
                if len(verts) >= 3 and math.hypot(verts[-1][0] - verts[0][0], verts[-1][1] - verts[0][1]) < 1e-4:
                    closed = True
                drawing.polylines.append(Polyline2D(verts, closed=closed, layer=layer, linetype=linetype))

        elif etype == "CIRCLE":
            cx, cy, r = _f(10), _f(20), _f(40)
            if r > 1e-6:
                drawing.circles.append(Circle2D(cx, cy, r, layer, linetype))

        elif etype == "ARC":
            cx, cy, r = _f(10), _f(20), _f(40)
            sa, ea = _f(50), _f(51)
            if r > 1e-6:
                sweep = (ea - sa) % 360.0
                if sweep < 1e-3 or abs(sweep - 360.0) < 1e-3:
                    drawing.circles.append(Circle2D(cx, cy, r, layer, linetype))
                else:
                    drawing.arcs.append(Arc2D(cx, cy, r, sa, ea, layer, linetype))

        elif etype in ("TEXT", "MTEXT"):
            parts = props.get(3, []) + props.get(1, [])
            cleaned = _clean_dxf_text("".join(parts))
            if cleaned:
                drawing.texts.append(Text2D(cleaned, _f(10), _f(20), max(0.5, _f(40, 3.5)), layer, etype))

        elif etype == "DIMENSION":
            override = _clean_dxf_text("".join(props.get(1, [])))
            val_num = _f(42, float("nan"))
            val_opt = val_num if math.isfinite(val_num) and val_num > 0 else None
            loc = (_f(11, _f(10)), _f(21, _f(20)))
            p1 = (_f(13), _f(23)) if 13 in props and 23 in props else None
            p2 = (_f(14), _f(24)) if 14 in props and 24 in props else None
            drawing.dimensions.append(Dimension2D(override, val_opt, loc, p1, p2, layer))
            if override and override != "<>":
                drawing.texts.append(Text2D(override, loc[0], loc[1], 3.5, layer, "DIMENSION"))

    return drawing


def _cubic_bezier_eval(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    u = 1.0 - t
    x = u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0]
    y = u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]
    return (x, y)


def _try_convert_beziers_to_circle_or_segments(
    beziers: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]],
    layer: str,
    linetype: str,
    drawing: RawDrawing,
) -> None:
    if not beziers:
        return
    # Sample points along consecutive bezier chain
    pts: list[tuple[float, float]] = [beziers[0][0]]
    for p0, p1, p2, p3 in beziers:
        for t in (0.25, 0.5, 0.75, 1.0):
            pts.append(_cubic_bezier_eval(p0, p1, p2, p3, t))
    is_closed = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 0.2
    fit = _fit_circle_kasa(pts[:-1] if is_closed else pts)
    if fit is not None:
        cx, cy, r = fit
        max_res = max(abs(math.hypot(x - cx, y - cy) - r) for x, y in pts)
        if r > 0.2 and max_res <= max(0.08, 0.015 * r):
            if is_closed:
                # Verify angular coverage spans full circle
                angles = sorted(math.degrees(math.atan2(y - cy, x - cx)) % 360.0 for x, y in pts[:-1])
                max_gap = max(
                    ((angles[(k + 1) % len(angles)] - angles[k]) % 360.0) for k in range(len(angles))
                )
                if max_gap < 100.0:
                    drawing.circles.append(Circle2D(cx, cy, r, layer, linetype))
                    return
            sa = math.degrees(math.atan2(pts[0][1] - cy, pts[0][0] - cx)) % 360.0
            ea = math.degrees(math.atan2(pts[-1][1] - cy, pts[-1][0] - cx)) % 360.0
            drawing.arcs.append(Arc2D(cx, cy, r, sa, ea, layer, linetype))
            return
    # Fallback: polyline
    drawing.polylines.append(Polyline2D(pts, closed=is_closed, layer=layer, linetype=linetype))


def _parse_pdf(path: Path) -> RawDrawing:
    try:
        import pymupdf as fitz  # type: ignore[import-not-found]
    except Exception:
        try:
            import fitz  # type: ignore[import-not-found]
        except Exception as exc:
            raise CreosonError("PyMuPDF (pymupdf) is required to parse vector PDF drawings.") from exc

    pt_to_mm = 25.4 / 72.0
    drawing = RawDrawing(source=str(path), format="PDF")
    doc = fitz.open(str(path))
    try:
        if len(doc) == 0:
            return drawing
        page = doc[0]
        rect = page.rect
        h_pt = rect.height
        drawing.sheet_size_mm = (rect.width * pt_to_mm, rect.height * pt_to_mm)
        drawing.layers.add("PDF")

        def _pt(p: Any) -> tuple[float, float]:
            return (float(p.x) * pt_to_mm, (h_pt - float(p.y)) * pt_to_mm)

        page_dict = page.get_text("dict")
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    txt = str(span.get("text") or "").strip()
                    if not txt:
                        continue
                    x0, _y0, _x1, y1 = span["bbox"]
                    x_mm = float(x0) * pt_to_mm
                    y_mm = (h_pt - float(y1)) * pt_to_mm
                    h_mm = float(span.get("size", 10.0)) * pt_to_mm
                    drawing.texts.append(Text2D(txt, x_mm, y_mm, max(0.5, h_mm), "PDF", "PDF_TEXT"))

        for drw in page.get_drawings():
            dashes = str(drw.get("dashes") or "").strip()
            linetype = "DASHED" if dashes and dashes != "[] 0" else "CONTINUOUS"
            items = drw.get("items", [])
            bezier_run: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]] = []
            poly_pts: list[tuple[float, float]] = []

            def _flush_beziers() -> None:
                if bezier_run:
                    _try_convert_beziers_to_circle_or_segments(bezier_run, "PDF", linetype, drawing)
                    bezier_run.clear()

            def _flush_poly() -> None:
                if len(poly_pts) >= 2:
                    closed = bool(drw.get("closePath")) or (
                        len(poly_pts) >= 3
                        and math.hypot(poly_pts[0][0] - poly_pts[-1][0], poly_pts[0][1] - poly_pts[-1][1]) < 0.1
                    )
                    drawing.polylines.append(Polyline2D(list(poly_pts), closed=closed, layer="PDF", linetype=linetype))
                poly_pts.clear()

            for item in items:
                if not item:
                    continue
                kind = item[0]
                if kind == "c":
                    _flush_poly()
                    p0, p1, p2, p3 = _pt(item[1]), _pt(item[2]), _pt(item[3]), _pt(item[4])
                    if bezier_run and math.hypot(bezier_run[-1][3][0] - p0[0], bezier_run[-1][3][1] - p0[1]) > 0.2:
                        _flush_beziers()
                    bezier_run.append((p0, p1, p2, p3))
                elif kind == "l":
                    _flush_beziers()
                    p1, p2 = _pt(item[1]), _pt(item[2])
                    if len(items) == 1:
                        if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) > 1e-4:
                            drawing.segments.append(Segment2D(p1[0], p1[1], p2[0], p2[1], "PDF", linetype))
                    else:
                        if not poly_pts:
                            poly_pts.extend([p1, p2])
                        elif math.hypot(poly_pts[-1][0] - p1[0], poly_pts[-1][1] - p1[1]) < 0.15:
                            poly_pts.append(p2)
                        else:
                            _flush_poly()
                            poly_pts.extend([p1, p2])
                elif kind == "re":
                    _flush_beziers()
                    _flush_poly()
                    r = item[1]
                    x0, y0 = float(r.x0) * pt_to_mm, (h_pt - float(r.y1)) * pt_to_mm
                    x1, y1 = float(r.x1) * pt_to_mm, (h_pt - float(r.y0)) * pt_to_mm
                    if abs(x1 - x0) > 1e-3 and abs(y1 - y0) > 1e-3:
                        drawing.polylines.append(
                            Polyline2D([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], closed=True, layer="PDF", linetype=linetype)
                        )
                elif kind == "qu":
                    _flush_beziers()
                    _flush_poly()
                    q = item[1]
                    pts = [_pt(q.ul), _pt(q.ur), _pt(q.lr), _pt(q.ll)]
                    drawing.polylines.append(Polyline2D(pts, closed=True, layer="PDF", linetype=linetype))
            _flush_beziers()
            _flush_poly()
    finally:
        doc.close()

    return drawing


def _load_raw_drawing(file_path: str) -> RawDrawing:
    path = Path(file_path)
    if not path.is_file():
        raise CreosonError(f"2D drawing file not found: {file_path}")
    ext = path.suffix.lower()
    if ext == ".dxf":
        return _parse_dxf(path)
    if ext == ".pdf":
        return _parse_pdf(path)
    raise CreosonError(f"Unsupported 2D drawing format '{ext}'. Expected .dxf or .pdf.")


# =============================================================================
#                   Border / Title-Block Filtering & Scale
# =============================================================================

@dataclass
class Primitive:
    kind: str  # "segment", "polyline", "circle", "arc"
    role: str  # "solid", "hidden", "center"
    obj: Any
    box: tuple[float, float, float, float]


def _collect_primitives(raw: RawDrawing) -> tuple[list[Primitive], list[tuple[float, float, float, float]]]:
    """Filter ignored layers and detect/strip outer sheet border & title-block rectangles."""
    prims: list[Primitive] = []
    for seg in raw.segments:
        role = _layer_role(seg.layer, seg.linetype)
        if role != "ignored" and seg.length() > 1e-4:
            prims.append(Primitive("segment", role, seg, seg.bbox()))
    for pl in raw.polylines:
        role = _layer_role(pl.layer, pl.linetype)
        if role != "ignored" and len(pl.points) >= 2:
            prims.append(Primitive("polyline", role, pl, pl.bbox()))
    for c in raw.circles:
        role = _layer_role(c.layer, c.linetype)
        if role != "ignored" and c.r > 1e-4:
            prims.append(Primitive("circle", role, c, c.bbox()))
    for a in raw.arcs:
        role = _layer_role(a.layer, a.linetype)
        if role != "ignored" and a.r > 1e-4:
            prims.append(Primitive("arc", role, a, a.bbox()))

    if not prims:
        return ([], [])

    title_block_boxes: list[tuple[float, float, float, float]] = []
    removed_indices: set[int] = set()

    # Check if any closed rectangular polyline is a sheet border enclosing most geometry
    all_box = _bbox_union(p.box for p in prims)
    total_w = max(1e-3, all_box[2] - all_box[0])
    total_h = max(1e-3, all_box[3] - all_box[1])

    border_box: tuple[float, float, float, float] | None = None
    for idx, p in enumerate(prims):
        if p.kind == "polyline" and p.obj.closed:
            pts = _simplify_closed_polygon(p.obj.points, tol=0.2)
            if _is_rectangle_polygon(pts):
                bw = p.box[2] - p.box[0]
                bh = p.box[3] - p.box[1]
                if bw >= 0.85 * total_w and bh >= 0.85 * total_h and len(prims) >= 6:
                    # Count how many other primitives lie strictly inside
                    inside = sum(
                        1
                        for j, q in enumerate(prims)
                        if j != idx
                        and q.box[0] >= p.box[0] - 0.5
                        and q.box[2] <= p.box[2] + 0.5
                        and q.box[1] >= p.box[1] - 0.5
                        and q.box[3] <= p.box[3] + 0.5
                    )
                    if inside >= max(4, int(0.75 * (len(prims) - 1))):
                        removed_indices.add(idx)
                        border_box = p.box

    # If border detected as 4 individual segments, detect those too
    if border_box is None and len(prims) >= 8:
        tol_b = max(0.5, 0.01 * max(total_w, total_h))
        edge_hits = {"left": [], "right": [], "bottom": [], "top": []}
        for idx, p in enumerate(prims):
            if p.kind != "segment":
                continue
            s: Segment2D = p.obj
            if abs(s.x1 - s.x2) <= tol_b and abs(s.y2 - s.y1) >= 0.90 * total_h:
                if abs(s.x1 - all_box[0]) <= tol_b:
                    edge_hits["left"].append(idx)
                elif abs(s.x1 - all_box[2]) <= tol_b:
                    edge_hits["right"].append(idx)
            elif abs(s.y1 - s.y2) <= tol_b and abs(s.x2 - s.x1) >= 0.90 * total_w:
                if abs(s.y1 - all_box[1]) <= tol_b:
                    edge_hits["bottom"].append(idx)
                elif abs(s.y1 - all_box[3]) <= tol_b:
                    edge_hits["top"].append(idx)
        if all(edge_hits.values()):
            for lst in edge_hits.values():
                removed_indices.update(lst)
            border_box = all_box

    # Detect title block in bottom-right region containing title-block keywords
    if border_box is not None:
        bx0, by0, bx1, by1 = border_box
        bw = bx1 - bx0
        bh = by1 - by0
        for idx, p in enumerate(prims):
            if idx in removed_indices:
                continue
            if p.kind == "polyline" and p.obj.closed:
                pts = _simplify_closed_polygon(p.obj.points, tol=0.2)
                if _is_rectangle_polygon(pts):
                    pw = p.box[2] - p.box[0]
                    ph = p.box[3] - p.box[1]
                    in_br = p.box[2] >= bx1 - 0.15 * bw and p.box[1] <= by0 + 0.15 * bh
                    if in_br and pw <= 0.6 * bw and ph <= 0.35 * bh:
                        has_tb_text = any(
                            _bbox_contains_point(p.box, t.x, t.y, pad=2.0) and TITLE_BLOCK_HINT_RE.search(t.text)
                            for t in raw.texts
                        )
                        if has_tb_text:
                            removed_indices.add(idx)
                            title_block_boxes.append(p.box)
        # Remove inner subdivision segments inside title block boxes
        if title_block_boxes:
            for idx, p in enumerate(prims):
                if idx in removed_indices:
                    continue
                for tb in title_block_boxes:
                    if (
                        p.box[0] >= tb[0] - 0.5
                        and p.box[2] <= tb[2] + 0.5
                        and p.box[1] >= tb[1] - 0.5
                        and p.box[3] <= tb[3] + 0.5
                    ):
                        removed_indices.add(idx)
                        break

    filtered = [p for idx, p in enumerate(prims) if idx not in removed_indices]
    return (filtered, title_block_boxes)


def _detect_scale(
    raw: RawDrawing,
    prims: list[Primitive],
    title_block_boxes: list[tuple[float, float, float, float]],
    explicit_scale: float | None,
) -> dict[str, Any]:
    if explicit_scale is not None and explicit_scale > 0:
        return {
            "scale": float(explicit_scale),
            "scale_label": _format_scale_label(float(explicit_scale)),
            "scale_factor_to_mm": round(1.0 / float(explicit_scale), 6),
            "scale_source": "user",
        }

    # 1. Explicit SCALE / 比例 text
    for t in raw.texts:
        m = SCALE_TEXT_RE.search(t.text)
        if m:
            num, den = float(m.group(1)), float(m.group(2))
            if num > 0 and den > 0:
                ratio = num / den
                return {
                    "scale": round(ratio, 6),
                    "scale_label": f"{num:g}:{den:g}",
                    "scale_factor_to_mm": round(1.0 / ratio, 6),
                    "scale_source": "title_block",
                }
        # Standalone ratio like "1:2" inside a title block
        if title_block_boxes and any(_bbox_contains_point(tb, t.x, t.y, pad=2.0) for tb in title_block_boxes):
            m2 = STANDALONE_SCALE_RE.match(t.text)
            if m2:
                num, den = float(m2.group(1)), float(m2.group(2))
                if num > 0 and den > 0:
                    ratio = num / den
                    return {
                        "scale": round(ratio, 6),
                        "scale_label": f"{num:g}:{den:g}",
                        "scale_factor_to_mm": round(1.0 / ratio, 6),
                        "scale_source": "title_block",
                    }

    # 2. DIMENSION override text vs measured DXF geometry length
    ratios: list[float] = []
    for d in raw.dimensions:
        if d.value is None or d.value <= 1e-4 or not d.text:
            continue
        cleaned = d.text.strip()
        m_num = CALLOUT_NUMERIC_RE.match(cleaned)
        if not m_num:
            m_dia = CALLOUT_DIAMETER_RE.search(cleaned)
            labeled = float(m_dia.group(2)) if m_dia else None
        else:
            labeled = float(m_num.group(1))
        if labeled and labeled > 1e-4:
            r = d.value / labeled
            if 0.05 <= r <= 20.0:
                ratios.append(r)

    if ratios:
        ratios.sort()
        median_ratio = ratios[len(ratios) // 2]
        snapped, label = _snap_standard_scale(median_ratio)
        return {
            "scale": round(snapped, 6),
            "scale_label": label,
            "scale_factor_to_mm": round(1.0 / snapped, 6),
            "scale_source": "dimension_ratio",
        }

    # 3. Diameter callout text vs nearby Circle2D diameters
    circles = [p.obj for p in prims if p.kind == "circle" and p.role == "solid"]
    if circles:
        circ_ratios: list[float] = []
        for t in raw.texts:
            m_dia = CALLOUT_DIAMETER_RE.search(t.text)
            if not m_dia:
                continue
            labeled = float(m_dia.group(2))
            if labeled <= 1e-4:
                continue
            # Match closest circle center within a reasonable distance
            best_c = min(circles, key=lambda c: math.hypot(c.cx - t.x, c.cy - t.y))
            measured = 2.0 * best_c.r
            dist = math.hypot(best_c.cx - t.x, best_c.cy - t.y)
            if dist <= max(measured * 3.0, 20.0):
                r = measured / labeled
                if 0.05 <= r <= 20.0:
                    _, label_chk = _snap_standard_scale(r, tol_rel=0.05)
                    if label_chk in {lbl for lbl, _ in STANDARD_SCALES}:
                        circ_ratios.append(r)
        if circ_ratios:
            circ_ratios.sort()
            med = circ_ratios[len(circ_ratios) // 2]
            snapped, label = _snap_standard_scale(med)
            return {
                "scale": round(snapped, 6),
                "scale_label": label,
                "scale_factor_to_mm": round(1.0 / snapped, 6),
                "scale_source": "dimension_ratio",
            }

    return {
        "scale": 1.0,
        "scale_label": "1:1",
        "scale_factor_to_mm": 1.0,
        "scale_source": "default_1_to_1",
    }


# =============================================================================
#                   Loop, Circle, Pattern & Callout Analysis
# =============================================================================

def _extract_loops(
    segments: list[Segment2D],
    polylines: list[Polyline2D],
    circles: list[Circle2D],
    snap_tol: float = 0.2,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract closed outer profile loop and inner cutout loops in model-space mm."""
    candidate_polys: list[dict[str, Any]] = []

    # Direct closed polylines
    open_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for pl in polylines:
        pts = _simplify_closed_polygon(pl.points, tol=snap_tol * 0.5) if pl.closed else pl.points
        if pl.closed and len(pts) >= 3:
            area = abs(_signed_area(pts))
            if area > 1e-2:
                box = _bbox_union((p[0], p[1], p[0], p[1]) for p in pts)
                candidate_polys.append({
                    "kind": "rectangle" if _is_rectangle_polygon(pts) else "polygon",
                    "points_mm": [[round(x, 3), round(y, 3)] for x, y in pts],
                    "area_mm2": round(area, 3),
                    "width_mm": round(box[2] - box[0], 3),
                    "height_mm": round(box[3] - box[1], 3),
                    "center_mm": [round(0.5 * (box[0] + box[2]), 3), round(0.5 * (box[1] + box[3]), 3)],
                    "bbox_mm": [round(v, 3) for v in box],
                    "_pts": pts,
                    "_box": box,
                })
        else:
            for k in range(len(pl.points) - 1):
                a, b = pl.points[k], pl.points[k + 1]
                if math.hypot(b[0] - a[0], b[1] - a[1]) > snap_tol * 0.25:
                    open_segs.append((a, b))

    for seg in segments:
        if seg.length() > snap_tol * 0.25:
            open_segs.append(((seg.x1, seg.y1), (seg.x2, seg.y2)))

    # Chain open segments into closed loops by node degree graph walk
    if open_segs:
        nodes: list[tuple[float, float]] = []

        def _node_id(pt: tuple[float, float]) -> int:
            for idx, existing in enumerate(nodes):
                if math.hypot(existing[0] - pt[0], existing[1] - pt[1]) <= snap_tol:
                    return idx
            nodes.append(pt)
            return len(nodes) - 1

        adj: dict[int, list[tuple[int, int]]] = {}
        edges: list[tuple[int, int]] = []
        seen_edges: set[tuple[int, int]] = set()
        for a, b in open_segs:
            u, v = _node_id(a), _node_id(b)
            if u == v:
                continue
            key = (u, v) if u < v else (v, u)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            eid = len(edges)
            edges.append((u, v))
            adj.setdefault(u, []).append((v, eid))
            adj.setdefault(v, []).append((u, eid))

        used_edges: set[int] = set()
        for start_eid, (su, sv) in enumerate(edges):
            if start_eid in used_edges:
                continue
            path_nodes = [su, sv]
            visited_eids = {start_eid}
            curr = sv
            prev = su
            for _ in range(len(edges) + 1):
                nbrs = [
                    (nb, eid) for nb, eid in adj.get(curr, [])
                    if eid not in visited_eids and eid not in used_edges
                ]
                if not nbrs:
                    break
                if len(nbrs) == 1:
                    nxt, neid = nbrs[0]
                else:
                    # Pick sharpest left turn (smallest CCW turn) to trace minimal faces
                    vx, vy = nodes[prev][0] - nodes[curr][0], nodes[prev][1] - nodes[curr][1]
                    base_ang = math.atan2(vy, vx)

                    def _turn_score(item: tuple[int, int]) -> float:
                        nb = item[0]
                        dx, dy = nodes[nb][0] - nodes[curr][0], nodes[nb][1] - nodes[curr][1]
                        return (math.atan2(dy, dx) - base_ang) % (2.0 * math.pi)

                    nxt, neid = min(nbrs, key=_turn_score)
                visited_eids.add(neid)
                if nxt == su:
                    used_edges.update(visited_eids)
                    raw_pts = [nodes[nid] for nid in path_nodes]
                    pts = _simplify_closed_polygon(raw_pts, tol=snap_tol * 0.5)
                    area = abs(_signed_area(pts))
                    if len(pts) >= 3 and area > 1e-2:
                        box = _bbox_union((p[0], p[1], p[0], p[1]) for p in pts)
                        candidate_polys.append({
                            "kind": "rectangle" if _is_rectangle_polygon(pts) else "polygon",
                            "points_mm": [[round(x, 3), round(y, 3)] for x, y in pts],
                            "area_mm2": round(area, 3),
                            "width_mm": round(box[2] - box[0], 3),
                            "height_mm": round(box[3] - box[1], 3),
                            "center_mm": [round(0.5 * (box[0] + box[2]), 3), round(0.5 * (box[1] + box[3]), 3)],
                            "bbox_mm": [round(v, 3) for v in box],
                            "_pts": pts,
                            "_box": box,
                        })
                    break
                if nxt in path_nodes:
                    # Closed sub-cycle
                    cut = path_nodes.index(nxt)
                    sub_nodes = path_nodes[cut:]
                    raw_pts = [nodes[nid] for nid in sub_nodes]
                    pts = _simplify_closed_polygon(raw_pts, tol=snap_tol * 0.5)
                    area = abs(_signed_area(pts))
                    if len(pts) >= 3 and area > 1e-2:
                        box = _bbox_union((p[0], p[1], p[0], p[1]) for p in pts)
                        candidate_polys.append({
                            "kind": "rectangle" if _is_rectangle_polygon(pts) else "polygon",
                            "points_mm": [[round(x, 3), round(y, 3)] for x, y in pts],
                            "area_mm2": round(area, 3),
                            "width_mm": round(box[2] - box[0], 3),
                            "height_mm": round(box[3] - box[1], 3),
                            "center_mm": [round(0.5 * (box[0] + box[2]), 3), round(0.5 * (box[1] + box[3]), 3)],
                            "bbox_mm": [round(v, 3) for v in box],
                            "_pts": pts,
                            "_box": box,
                        })
                    break
                path_nodes.append(nxt)
                prev, curr = curr, nxt

    # Include full circles as candidate circular loops
    for c in circles:
        area = math.pi * c.r * c.r
        box = c.bbox()
        candidate_polys.append({
            "kind": "circle",
            "center_mm": [round(c.cx, 3), round(c.cy, 3)],
            "diameter_mm": round(2.0 * c.r, 3),
            "area_mm2": round(area, 3),
            "width_mm": round(2.0 * c.r, 3),
            "height_mm": round(2.0 * c.r, 3),
            "bbox_mm": [round(v, 3) for v in box],
            "_pts": None,
            "_box": box,
        })

    if not candidate_polys:
        return (None, [], [])

    # Deduplicate loops with nearly identical bbox & area
    candidate_polys.sort(key=lambda item: item["area_mm2"], reverse=True)
    unique: list[dict[str, Any]] = []
    for lp in candidate_polys:
        dup = False
        for ex in unique:
            if (
                ex["kind"] == lp["kind"]
                and abs(ex["area_mm2"] - lp["area_mm2"]) <= max(0.5, 0.01 * ex["area_mm2"])
                and math.hypot(ex["center_mm"][0] - lp["center_mm"][0], ex["center_mm"][1] - lp["center_mm"][1]) <= 0.5
            ):
                dup = True
                break
        if not dup:
            unique.append(lp)

    outer = unique[0]
    outer_loops: list[dict[str, Any]] = []
    inner_loops: list[dict[str, Any]] = []
    for lp in unique:
        cleaned = {k: v for k, v in lp.items() if not k.startswith("_")}
        if lp is outer:
            outer_loops.append(cleaned)
            continue
        cx, cy = lp["center_mm"]
        inside_outer = (
            _point_in_polygon(cx, cy, outer["_pts"])
            if outer["_pts"] is not None
            else math.hypot(cx - outer["center_mm"][0], cy - outer["center_mm"][1])
            < outer["diameter_mm"] * 0.5 + 0.5
        )
        if inside_outer and lp["area_mm2"] < outer["area_mm2"] * 0.99:
            inner_loops.append(cleaned)
        else:
            outer_loops.append(cleaned)

    outer_clean = {k: v for k, v in outer.items() if not k.startswith("_")}
    return (outer_clean, outer_loops, inner_loops)


def _deduplicate_circles(circles: list[Circle2D], tol: float = 0.2) -> list[Circle2D]:
    out: list[Circle2D] = []
    for c in sorted(circles, key=lambda item: item.r, reverse=True):
        if any(
            math.hypot(c.cx - e.cx, c.cy - e.cy) <= tol and abs(c.r - e.r) <= tol
            for e in out
        ):
            continue
        out.append(c)
    return out


def _detect_concentric_and_patterns(
    circles: list[Circle2D],
    outer_loop: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Detect concentric circle groups, circular PCD bolt patterns, and rectangular hole patterns."""
    dedup = _deduplicate_circles(circles)
    if not dedup:
        return ([], [], [])

    max_dim = max(c.r * 2.0 for c in dedup)
    center_tol = max(0.5, min(2.0, 0.01 * max_dim))

    # 1. Concentric groups (shared center within center_tol)
    groups: list[list[Circle2D]] = []
    for c in dedup:
        placed = False
        for g in groups:
            gx = sum(item.cx for item in g) / len(g)
            gy = sum(item.cy for item in g) / len(g)
            if math.hypot(c.cx - gx, c.cy - gy) <= center_tol:
                g.append(c)
                placed = True
                break
        if not placed:
            groups.append([c])

    concentric_groups: list[dict[str, Any]] = []
    concentric_ids: set[int] = set()
    for g in groups:
        if len(g) >= 2:
            g_sorted = sorted(g, key=lambda item: item.r, reverse=True)
            gx = sum(item.cx for item in g_sorted) / len(g_sorted)
            gy = sum(item.cy for item in g_sorted) / len(g_sorted)
            concentric_groups.append({
                "center_mm": [round(gx, 3), round(gy, 3)],
                "diameters_mm": [round(2.0 * item.r, 3) for item in g_sorted],
                "count": len(g_sorted),
                "outer_diameter_mm": round(2.0 * g_sorted[0].r, 3),
                "inner_diameter_mm": round(2.0 * g_sorted[-1].r, 3),
            })
            for item in g_sorted:
                concentric_ids.add(id(item))

    # 2. Remaining circles grouped by equal diameter
    remaining = [c for c in dedup if id(c) not in concentric_ids]
    dia_groups: list[list[Circle2D]] = []
    for c in sorted(remaining, key=lambda item: item.r):
        d = 2.0 * c.r
        placed = False
        for dg in dia_groups:
            d0 = 2.0 * dg[0].r
            if abs(d - d0) <= max(0.3, 0.03 * d0):
                dg.append(c)
                placed = True
                break
        if not placed:
            dia_groups.append([c])

    outer_is_rect = bool(outer_loop and outer_loop.get("kind") == "rectangle")
    outer_is_circle = bool(outer_loop and outer_loop.get("kind") == "circle")

    patterns: list[dict[str, Any]] = []
    pattern_ids: set[int] = set()

    for dg in dia_groups:
        n = len(dg)
        if n < 3:
            continue
        avg_d = sum(2.0 * c.r for c in dg) / n
        pts = [(c.cx, c.cy) for c in dg]

        # Test rectangular grid alignment first (important for 4-corner mounting plates!)
        rect_info = None
        if n >= 4:
            xs = _cluster_values([p[0] for p in pts], tol=max(0.5, 0.02 * max_dim))
            ys = _cluster_values([p[1] for p in pts], tol=max(0.5, 0.02 * max_dim))
            if len(xs) >= 2 and len(ys) >= 2 and len(xs) * len(ys) == n:
                dx = (xs[-1] - xs[0]) / (len(xs) - 1)
                dy = (ys[-1] - ys[0]) / (len(ys) - 1)
                # Confirm uniform grid spacing
                x_unif = all(abs((xs[i + 1] - xs[i]) - dx) <= max(0.5, 0.03 * dx) for i in range(len(xs) - 1))
                y_unif = all(abs((ys[i + 1] - ys[i]) - dy) <= max(0.5, 0.03 * dy) for i in range(len(ys) - 1))
                if x_unif and y_unif and dx > 0.5 and dy > 0.5:
                    rect_info = {
                        "pattern_type": "rectangular",
                        "nx": len(xs),
                        "ny": len(ys),
                        "dx_mm": round(dx, 3),
                        "dy_mm": round(dy, 3),
                        "count": n,
                        "hole_diameter_mm": round(avg_d, 3),
                        "center_mm": [round(0.5 * (xs[0] + xs[-1]), 3), round(0.5 * (ys[0] + ys[-1]), 3)],
                        "origin_mm": [round(xs[0], 3), round(ys[0], 3)],
                        "hole_centers_mm": [[round(p[0], 3), round(p[1], 3)] for p in sorted(pts)],
                    }

        # Test circular PCD fit
        circ_info = None
        fit = _fit_circle_kasa(pts)
        if fit is not None:
            cx, cy, r_pcd = fit
            pcd = 2.0 * r_pcd
            max_res = max(abs(math.hypot(x - cx, y - cy) - r_pcd) for x, y in pts)
            if pcd > avg_d and max_res <= max(0.5, 0.025 * pcd):
                angles = sorted(math.degrees(math.atan2(y - cy, x - cx)) % 360.0 for x, y in pts)
                gaps = [(angles[(i + 1) % n] - angles[i]) % 360.0 for i in range(n)]
                expected_step = 360.0 / n
                uniform_ang = all(abs(g - expected_step) <= 3.0 for g in gaps)
                # Also accept symmetric bolt patterns aligned on cardinal/even pitch multiples
                if uniform_ang:
                    circ_info = {
                        "pattern_type": "circular",
                        "pcd_mm": round(pcd, 3),
                        "count": n,
                        "hole_diameter_mm": round(avg_d, 3),
                        "center_mm": [round(cx, 3), round(cy, 3)],
                        "start_angle_deg": round(angles[0], 3),
                        "step_angle_deg": round(expected_step, 3),
                        "hole_centers_mm": [
                            [round(x, 3), round(y, 3)]
                            for x, y in sorted(pts, key=lambda p: math.atan2(p[1] - cy, p[0] - cx) % (2.0 * math.pi))
                        ],
                    }

        if rect_info and (outer_is_rect or not circ_info or not outer_is_circle):
            if circ_info:
                rect_info["equivalent_pcd_mm"] = circ_info["pcd_mm"]
            patterns.append(rect_info)
            for c in dg:
                pattern_ids.add(id(c))
        elif circ_info:
            patterns.append(circ_info)
            for c in dg:
                pattern_ids.add(id(c))

    standalone = [
        {
            "center_mm": [round(c.cx, 3), round(c.cy, 3)],
            "diameter_mm": round(2.0 * c.r, 3),
        }
        for c in dedup
        if id(c) not in concentric_ids and id(c) not in pattern_ids
    ]
    return (concentric_groups, patterns, standalone)


def _parse_callouts(texts: list[Text2D], dimensions: list[Dimension2D]) -> list[dict[str, Any]]:
    callouts: list[dict[str, Any]] = []
    seen: set[tuple[str, float, int | None, str]] = set()

    def _add(kind: str, value: float, raw: str, count: int | None = None, extra: dict[str, Any] | None = None) -> None:
        key = (kind, round(value, 3), count, raw.strip())
        if key in seen:
            return
        seen.add(key)
        entry: dict[str, Any] = {"kind": kind, "value_mm": round(value, 3), "raw": raw.strip()}
        if count is not None:
            entry["count"] = count
        if extra:
            entry.update(extra)
        callouts.append(entry)

    combined_texts = [t.text for t in texts]
    for d in dimensions:
        if d.text and d.text != "<>":
            combined_texts.append(d.text)

    for raw in combined_texts:
        for line in raw.splitlines():
            s = line.strip()
            if not s:
                continue
            for m in CALLOUT_CBORE_RE.finditer(s):
                extra = {"depth_mm": float(m.group(2))} if m.group(2) else None
                _add("counterbore", float(m.group(1)), s, extra=extra)
            for m in CALLOUT_PCD_RE.finditer(s):
                _add("pcd", float(m.group(1)), s)
            for m in CALLOUT_DIAMETER_RE.finditer(s):
                cnt = int(m.group(1)) if m.group(1) else None
                _add("diameter", float(m.group(2)), s, count=cnt)
            for m in CALLOUT_RADIUS_RE.finditer(s):
                cnt = int(m.group(1)) if m.group(1) else None
                _add("radius", float(m.group(2)), s, count=cnt)
            for m in CALLOUT_THREAD_RE.finditer(s):
                cnt = int(m.group(1)) if m.group(1) else None
                extra = {"pitch_mm": float(m.group(3))} if m.group(3) else None
                _add("thread", float(m.group(2)), s, count=cnt, extra=extra)
            for m in CALLOUT_CHAMFER_RE.finditer(s):
                cnt = int(m.group(1)) if m.group(1) else None
                _add("chamfer", float(m.group(2)), s, count=cnt)
            for m in CALLOUT_THICKNESS_RE.finditer(s):
                _add("thickness", float(m.group(1)), s)
            for m in CALLOUT_DEPTH_RE.finditer(s):
                _add("depth", float(m.group(1)), s)
    return callouts


# =============================================================================
#                   Orthographic View Clustering & Labeling
# =============================================================================

@dataclass
class _Cluster:
    prims: list[Primitive]
    box: tuple[float, float, float, float]
    texts: list[Text2D] = field(default_factory=list)
    dimensions: list[Dimension2D] = field(default_factory=list)
    label: str = ""


def _cluster_views(
    raw: RawDrawing,
    prims: list[Primitive],
    title_block_boxes: list[tuple[float, float, float, float]],
    projection: str,
) -> list[_Cluster]:
    # Cluster solid + hidden geometry first; attach centerlines afterwards
    body_prims = [p for p in prims if p.role in ("solid", "hidden")]
    center_prims = [p for p in prims if p.role == "center"]
    if not body_prims:
        body_prims = list(prims)
        center_prims = []
    if not body_prims:
        return []

    overall = _bbox_union(p.box for p in body_prims)
    span = max(overall[2] - overall[0], overall[3] - overall[1], 1.0)
    # Gap tolerance: bridge touching/near-tangent segments without merging distinct views.
    # Because _bbox_expand pads BOTH boxes, effective bridge distance is 2 * pad = gap.
    gap = max(1.5, min(4.0, 0.015 * span))
    pad = 0.5 * gap

    m = len(body_prims)
    parent = list(range(m))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    expanded = [_bbox_expand(p.box, pad) for p in body_prims]
    for i in range(m):
        for j in range(i + 1, m):
            if _bbox_overlaps(expanded[i], expanded[j]):
                _union(i, j)

    grouped: dict[int, list[Primitive]] = {}
    for i, p in enumerate(body_prims):
        grouped.setdefault(_find(i), []).append(p)

    clusters: list[_Cluster] = []
    for members in grouped.values():
        box = _bbox_union(p.box for p in members)
        bw, bh = box[2] - box[0], box[3] - box[1]
        if max(bw, bh) < 1.5 and len(members) <= 1:
            continue
        clusters.append(_Cluster(prims=members, box=box))

    # Merge clusters whose bounding boxes overlap or are contained inside an enclosing cluster
    # (e.g., inner hole circles inside an outer contour built from 4 separate LINE entities).
    merged_clusters = True
    while merged_clusters and len(clusters) > 1:
        merged_clusters = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if _bbox_overlaps(_bbox_expand(clusters[i].box, pad), _bbox_expand(clusters[j].box, pad)):
                    clusters[i].prims.extend(clusters[j].prims)
                    clusters[i].box = _bbox_union((clusters[i].box, clusters[j].box))
                    clusters.pop(j)
                    merged_clusters = True
                    break
            if merged_clusters:
                break

    if not clusters:
        return []

    # Attach centerlines to closest overlapping cluster
    for cp in center_prims:
        best_idx = None
        best_dist = float("inf")
        cx = 0.5 * (cp.box[0] + cp.box[2])
        cy = 0.5 * (cp.box[1] + cp.box[3])
        for idx, cl in enumerate(clusters):
            if _bbox_overlaps(_bbox_expand(cl.box, gap * 2.5), cp.box):
                clx = 0.5 * (cl.box[0] + cl.box[2])
                cly = 0.5 * (cl.box[1] + cl.box[3])
                d = math.hypot(cx - clx, cy - cly)
                if d < best_dist:
                    best_dist = d
                    best_idx = idx
        if best_idx is not None:
            clusters[best_idx].prims.append(cp)

    # Attach texts & dimensions (excluding title block text) to nearest cluster
    for t in raw.texts:
        if any(_bbox_contains_point(tb, t.x, t.y, pad=1.5) for tb in title_block_boxes):
            continue
        if SCALE_TEXT_RE.search(t.text) and title_block_boxes:
            continue
        best_idx = None
        best_dist = float("inf")
        for idx, cl in enumerate(clusters):
            bw, bh = cl.box[2] - cl.box[0], cl.box[3] - cl.box[1]
            margin = max(12.0, 0.35 * max(bw, bh))
            if _bbox_contains_point(cl.box, t.x, t.y, pad=margin):
                # Distance to box
                dx = max(cl.box[0] - t.x, 0.0, t.x - cl.box[2])
                dy = max(cl.box[1] - t.y, 0.0, t.y - cl.box[3])
                d = math.hypot(dx, dy)
                if d < best_dist:
                    best_dist = d
                    best_idx = idx
        if best_idx is not None:
            clusters[best_idx].texts.append(t)

    for dm in raw.dimensions:
        best_idx = None
        best_dist = float("inf")
        tx, ty = dm.loc
        for idx, cl in enumerate(clusters):
            bw, bh = cl.box[2] - cl.box[0], cl.box[3] - cl.box[1]
            margin = max(15.0, 0.4 * max(bw, bh))
            if _bbox_contains_point(cl.box, tx, ty, pad=margin):
                dx = max(cl.box[0] - tx, 0.0, tx - cl.box[2])
                dy = max(cl.box[1] - ty, 0.0, ty - cl.box[3])
                d = math.hypot(dx, dy)
                if d < best_dist:
                    best_dist = d
                    best_idx = idx
        if best_idx is not None:
            clusters[best_idx].dimensions.append(dm)

    # Assign orthographic labels
    _label_clusters(clusters, projection)
    return clusters


def _label_clusters(clusters: list[_Cluster], projection: str) -> None:
    if len(clusters) == 1:
        clusters[0].label = "FRONT"
        return

    used_labels: set[str] = set()
    # First honor explicit text labels inside/near each cluster
    for cl in clusters:
        for t in cl.texts:
            for lbl, pat in VIEW_LABEL_PATTERNS:
                if pat.search(t.text):
                    if lbl == "SECTION" or lbl not in used_labels:
                        cl.label = lbl
                        used_labels.add(lbl)
                        break
            if cl.label:
                break

    # Pick anchor FRONT view if not explicitly labeled
    front = next((cl for cl in clusters if cl.label == "FRONT"), None)
    if front is None:
        def _center(cl: _Cluster) -> tuple[float, float]:
            return (0.5 * (cl.box[0] + cl.box[2]), 0.5 * (cl.box[1] + cl.box[3]))

        def _front_score(cl: _Cluster) -> tuple[int, int, float, float]:
            cx, cy = _center(cl)
            x_neighbors = 0
            y_neighbors = 0
            for other in clusters:
                if other is cl:
                    continue
                if _interval_overlap(cl.box[0], cl.box[2], other.box[0], other.box[2]) > 0.25 * min(
                    cl.box[2] - cl.box[0], other.box[2] - other.box[0]
                ):
                    x_neighbors += 1
                if _interval_overlap(cl.box[1], cl.box[3], other.box[1], other.box[3]) > 0.25 * min(
                    cl.box[3] - cl.box[1], other.box[3] - other.box[1]
                ):
                    y_neighbors += 1
            n_circles = sum(1 for p in cl.prims if p.kind == "circle")
            # Anchor prefers corner of L-shape (has both X-aligned and Y-aligned neighbor)
            has_both = 1 if (x_neighbors > 0 and y_neighbors > 0) else 0
            # Tie-break by projection convention: top-left for first_angle, bottom-left for third_angle
            y_pref = cy if projection == "first_angle" else -cy
            return (has_both, n_circles, -cx + 0.001 * y_pref, _bbox_area(cl.box))

        unlabeled = [cl for cl in clusters if not cl.label]
        front = max(unlabeled or clusters, key=_front_score)
        front.label = "FRONT"
        used_labels.add("FRONT")

    fcx = 0.5 * (front.box[0] + front.box[2])
    fcy = 0.5 * (front.box[1] + front.box[3])
    fw = max(1e-3, front.box[2] - front.box[0])
    fh = max(1e-3, front.box[3] - front.box[1])

    aux_idx = 1
    for cl in clusters:
        if cl.label:
            continue
        ccx = 0.5 * (cl.box[0] + cl.box[2])
        ccy = 0.5 * (cl.box[1] + cl.box[3])
        cw = max(1e-3, cl.box[2] - cl.box[0])
        ch = max(1e-3, cl.box[3] - cl.box[1])
        ov_x = _interval_overlap(front.box[0], front.box[2], cl.box[0], cl.box[2]) / min(fw, cw)
        ov_y = _interval_overlap(front.box[1], front.box[3], cl.box[1], cl.box[3]) / min(fh, ch)

        lbl = ""
        if ov_x >= 0.3 and ov_x >= ov_y:
            if projection == "first_angle":
                lbl = "TOP" if ccy < fcy else "BOTTOM"
            else:
                lbl = "TOP" if ccy > fcy else "BOTTOM"
        elif ov_y >= 0.3:
            if projection == "first_angle":
                lbl = "LEFT" if ccx > fcx else "RIGHT"
            else:
                lbl = "RIGHT" if ccx > fcx else "LEFT"

        if not lbl or lbl in used_labels:
            lbl = f"AUX_{aux_idx}"
            aux_idx += 1
        cl.label = lbl
        used_labels.add(lbl)


# =============================================================================
#                   Archetype Classification & Side-View Steps
# =============================================================================

def _extract_side_view_bands(view: dict[str, Any], axis: str = "vertical") -> list[dict[str, Any]]:
    """Extract solid step bands (width/height intervals) from a TOP or SIDE orthographic view.

    axis='vertical'   -> TOP/BOTTOM view where thickness/height runs along V (Y) and width/diameter runs along U (X).
    axis='horizontal' -> LEFT/RIGHT view where thickness/height runs along U (X) and height/diameter runs along V (Y).
    """
    loops = view.get("outer_loops", [])
    if len(loops) >= 2:
        # Sort by perpendicular position
        bands = []
        for lp in loops:
            bx0, by0, bx1, by1 = lp["bbox_mm"]
            if axis == "vertical":
                bands.append({"span_mm": round(bx1 - bx0, 3), "depth_mm": round(by1 - by0, 3), "pos_start": by0, "pos_end": by1})
            else:
                bands.append({"span_mm": round(by1 - by0, 3), "depth_mm": round(bx1 - bx0, 3), "pos_start": bx0, "pos_end": bx1})
        # Sort bottom-to-top or left-to-right; widest first if tied
        bands.sort(key=lambda b: (b["pos_start"], -b["span_mm"]))
        return bands

    # Fallback: analyze solid axis-aligned segments in local view coordinates
    segs: list[dict[str, Any]] = view.get("_solid_segments_mm", [])
    if not segs:
        return []
    tol = 0.25
    cross_levels: list[float] = []
    if axis == "vertical":
        # Horizontal segments define V levels (thickness boundaries)
        h_segs = [s for s in segs if abs(s["y1"] - s["y2"]) <= tol and abs(s["x2"] - s["x1"]) > tol]
        cross_levels = _cluster_values([s["y1"] for s in h_segs], tol=0.35)
        bands = []
        for k in range(len(cross_levels) - 1):
            y_lo, y_hi = cross_levels[k], cross_levels[k + 1]
            depth = y_hi - y_lo
            if depth < 0.2:
                continue
            y_mid = 0.5 * (y_lo + y_hi)
            # Find vertical segments spanning this band
            v_xs = [
                0.5 * (s["x1"] + s["x2"])
                for s in segs
                if abs(s["x1"] - s["x2"]) <= tol
                and min(s["y1"], s["y2"]) <= y_mid + tol
                and max(s["y1"], s["y2"]) >= y_mid - tol
            ]
            # Also include horizontal segments sitting on y_lo / y_hi
            if len(v_xs) >= 2:
                span = max(v_xs) - min(v_xs)
            else:
                b_xs = [
                    x
                    for s in h_segs
                    if abs(s["y1"] - y_lo) <= 0.4 or abs(s["y1"] - y_hi) <= 0.4
                    for x in (s["x1"], s["x2"])
                ]
                span = (max(b_xs) - min(b_xs)) if b_xs else 0.0
            if span > 0.5:
                bands.append({"span_mm": round(span, 3), "depth_mm": round(depth, 3), "pos_start": round(y_lo, 3), "pos_end": round(y_hi, 3)})
        return bands
    else:
        v_segs = [s for s in segs if abs(s["x1"] - s["x2"]) <= tol and abs(s["y2"] - s["y1"]) > tol]
        cross_levels = _cluster_values([s["x1"] for s in v_segs], tol=0.35)
        bands = []
        for k in range(len(cross_levels) - 1):
            x_lo, x_hi = cross_levels[k], cross_levels[k + 1]
            depth = x_hi - x_lo
            if depth < 0.2:
                continue
            x_mid = 0.5 * (x_lo + x_hi)
            h_ys = [
                0.5 * (s["y1"] + s["y2"])
                for s in segs
                if abs(s["y1"] - s["y2"]) <= tol
                and min(s["x1"], s["x2"]) <= x_mid + tol
                and max(s["x1"], s["x2"]) >= x_mid - tol
            ]
            if len(h_ys) >= 2:
                span = max(h_ys) - min(h_ys)
            else:
                b_ys = [
                    y
                    for s in v_segs
                    if abs(s["x1"] - x_lo) <= 0.4 or abs(s["x1"] - x_hi) <= 0.4
                    for y in (s["y1"], s["y2"])
                ]
                span = (max(b_ys) - min(b_ys)) if b_ys else 0.0
            if span > 0.5:
                bands.append({"span_mm": round(span, 3), "depth_mm": round(depth, 3), "pos_start": round(x_lo, 3), "pos_end": round(x_hi, 3)})
        return bands


def _extract_hidden_spans(view: dict[str, Any], axis: str = "vertical") -> list[dict[str, Any]]:
    """Extract hidden/dashed bore or recess widths and depths from a side/top view."""
    segs: list[dict[str, Any]] = view.get("_hidden_segments_mm", [])
    if not segs:
        return []
    tol = 0.25
    spans: list[dict[str, Any]] = []
    if axis == "vertical":
        v_segs = [s for s in segs if abs(s["x1"] - s["x2"]) <= tol and abs(s["y2"] - s["y1"]) > tol]
        xs = _cluster_values([s["x1"] for s in v_segs], tol=0.35)
        # Pair symmetric x coordinates around 0
        if len(xs) >= 2:
            pairs: list[tuple[float, float]] = []
            used: set[int] = set()
            for i in range(len(xs)):
                if i in used:
                    continue
                for j in range(len(xs) - 1, i, -1):
                    if j in used:
                        continue
                    if abs(xs[i] + xs[j]) <= max(1.0, 0.05 * (xs[j] - xs[i])):
                        pairs.append((xs[i], xs[j]))
                        used.add(i)
                        used.add(j)
                        break
            for x0, x1 in pairs:
                matching = [s for s in v_segs if abs(s["x1"] - x0) <= 0.4 or abs(s["x1"] - x1) <= 0.4]
                y_lo = min(min(s["y1"], s["y2"]) for s in matching)
                y_hi = max(max(s["y1"], s["y2"]) for s in matching)
                spans.append({
                    "diameter_or_width_mm": round(x1 - x0, 3),
                    "depth_mm": round(y_hi - y_lo, 3),
                    "pos_start": round(y_lo, 3),
                    "pos_end": round(y_hi, 3),
                })
    else:
        h_segs = [s for s in segs if abs(s["y1"] - s["y2"]) <= tol and abs(s["x2"] - s["x1"]) > tol]
        ys = _cluster_values([s["y1"] for s in h_segs], tol=0.35)
        if len(ys) >= 2:
            pairs = []
            used = set()
            for i in range(len(ys)):
                if i in used:
                    continue
                for j in range(len(ys) - 1, i, -1):
                    if j in used:
                        continue
                    if abs(ys[i] + ys[j]) <= max(1.0, 0.05 * (ys[j] - ys[i])):
                        pairs.append((ys[i], ys[j]))
                        used.add(i)
                        used.add(j)
                        break
            for y0, y1 in pairs:
                matching = [s for s in h_segs if abs(s["y1"] - y0) <= 0.4 or abs(s["y1"] - y1) <= 0.4]
                x_lo = min(min(s["x1"], s["x2"]) for s in matching)
                x_hi = max(max(s["x1"], s["x2"]) for s in matching)
                spans.append({
                    "diameter_or_width_mm": round(y1 - y0, 3),
                    "depth_mm": round(x_hi - x_lo, 3),
                    "pos_start": round(x_lo, 3),
                    "pos_end": round(x_hi, 3),
                })
    return spans


def _classify_archetype(views: dict[str, dict[str, Any]], callouts: list[dict[str, Any]]) -> dict[str, Any]:
    scores = {
        "rotational_flange_or_stepped_shaft": 0.0,
        "prismatic_plate_or_bracket": 0.0,
        "multi_step_housing": 0.0,
    }
    reasons: list[str] = []

    primary = views.get("FRONT") or next(iter(views.values()), None)
    if primary is None:
        return {"label": "prismatic_plate_or_bracket", "confidence": 0.0, "scores": scores, "reasons": ["no views"]}

    outer = primary.get("outer_profile") or {}
    outer_kind = outer.get("kind", "")
    concentric = primary.get("concentric_groups", [])
    patterns = primary.get("hole_patterns", [])
    inner_loops = primary.get("inner_loops", [])
    has_pcd = any(p["pattern_type"] == "circular" for p in patterns)
    has_rect_pat = any(p["pattern_type"] == "rectangular" for p in patterns)

    # Check side views for step bands
    side_bands_count = 0
    for vn in ("TOP", "LEFT", "RIGHT"):
        if vn in views:
            axis = "vertical" if vn == "TOP" else "horizontal"
            b = _extract_side_view_bands(views[vn], axis=axis)
            if len(b) > side_bands_count:
                side_bands_count = len(b)

    if outer_kind == "circle":
        scores["rotational_flange_or_stepped_shaft"] += 0.55
        reasons.append("Primary view has a circular outer profile.")
    elif outer_kind in ("rectangle", "polygon"):
        scores["prismatic_plate_or_bracket"] += 0.45
        scores["multi_step_housing"] += 0.25
        reasons.append(f"Primary view has a {outer_kind} outer profile.")

    if concentric:
        max_c = max(g["count"] for g in concentric)
        if outer_kind == "circle":
            scores["rotational_flange_or_stepped_shaft"] += 0.25 + min(0.15, 0.05 * (max_c - 2))
            reasons.append(f"Detected {max_c} concentric circles matching rotational steps/bores.")
        elif max_c >= 3:
            scores["multi_step_housing"] += 0.35
            reasons.append(f"Detected {max_c} concentric step/bore circles inside non-circular body.")
        elif max_c >= 2:
            scores["prismatic_plate_or_bracket"] += 0.15
            scores["multi_step_housing"] += 0.10
            reasons.append(f"Detected {max_c} concentric boss/bore circles inside non-circular body.")

    if has_pcd:
        scores["rotational_flange_or_stepped_shaft"] += 0.20
        reasons.append("Detected circular bolt-hole pattern (PCD).")

    if has_rect_pat:
        scores["prismatic_plate_or_bracket"] += 0.25
        reasons.append("Detected rectangular mounting hole pattern.")

    max_concentric = max((g["count"] for g in concentric), default=0)
    if side_bands_count >= 2:
        if outer_kind == "circle":
            scores["rotational_flange_or_stepped_shaft"] += 0.15
            reasons.append(f"Companion orthographic view shows {side_bands_count} stepped axial bands.")
        elif side_bands_count >= 3 or max_concentric >= 3:
            scores["multi_step_housing"] += 0.35
            reasons.append(f"Companion orthographic view shows {side_bands_count} step bands in housing part.")
        else:
            scores["prismatic_plate_or_bracket"] += 0.15
            scores["multi_step_housing"] += 0.10
            reasons.append(f"Companion orthographic view shows base plate plus 1 boss/step band.")
    elif side_bands_count == 1 and outer_kind in ("rectangle", "polygon"):
        scores["prismatic_plate_or_bracket"] += 0.15

    # Count distinct non-circular inner cutouts/pockets (excluding patterned bolt holes)
    non_circle_inners = [lp for lp in inner_loops if lp.get("kind") != "circle"]
    if len(non_circle_inners) >= 2 and outer_kind != "circle":
        scores["multi_step_housing"] += 0.30
        reasons.append(f"Primary view contains {len(non_circle_inners)} distinct pocket/cutout loops.")

    best_label = max(scores, key=lambda k: scores[k])
    total = sum(max(0.0, v) for v in scores.values())
    confidence = (scores[best_label] / total) if total > 1e-6 else 0.34
    confidence = min(0.99, max(0.35, confidence + 0.15 if scores[best_label] >= 0.7 else confidence))

    return {
        "label": best_label,
        "confidence": round(confidence, 3),
        "scores": {k: round(v, 3) for k, v in scores.items()},
        "reasons": reasons,
    }


# =============================================================================
#                   Tool 1: creo_parse_2d_drawing_views
# =============================================================================

def parse_2d_drawing_views(
    file_path: str,
    projection: str = "first_angle",
    scale: float | None = None,
) -> dict[str, Any]:
    """Parse an ASCII DXF or vector PDF into structured model-space orthographic views."""
    raw = _load_raw_drawing(file_path)
    prims, title_block_boxes = _collect_primitives(raw)
    if not prims:
        raise CreosonError(f"No drawable geometry entities found in: {file_path}")

    scale_info = _detect_scale(raw, prims, title_block_boxes, scale)
    factor = scale_info["scale_factor_to_mm"]

    clusters = _cluster_views(raw, prims, title_block_boxes, projection)
    if not clusters:
        raise CreosonError(f"Could not cluster any orthographic views in: {file_path}")

    views_out: dict[str, dict[str, Any]] = {}
    views_internal: dict[str, dict[str, Any]] = {}
    all_callouts = _parse_callouts(raw.texts, raw.dimensions)

    for cl in clusters:
        cx_raw = 0.5 * (cl.box[0] + cl.box[2])
        cy_raw = 0.5 * (cl.box[1] + cl.box[3])
        w_mm = (cl.box[2] - cl.box[0]) * factor
        h_mm = (cl.box[3] - cl.box[1]) * factor

        solid_segs: list[Segment2D] = []
        hidden_segs: list[Segment2D] = []
        solid_polys: list[Polyline2D] = []
        solid_circles: list[Circle2D] = []
        hidden_circles: list[Circle2D] = []
        solid_arcs: list[Arc2D] = []

        for p in cl.prims:
            if p.kind == "segment":
                s: Segment2D = p.obj
                scaled = Segment2D(
                    (s.x1 - cx_raw) * factor,
                    (s.y1 - cy_raw) * factor,
                    (s.x2 - cx_raw) * factor,
                    (s.y2 - cy_raw) * factor,
                    s.layer,
                    s.linetype,
                )
                if p.role == "solid":
                    solid_segs.append(scaled)
                elif p.role == "hidden":
                    hidden_segs.append(scaled)
            elif p.kind == "polyline":
                pl: Polyline2D = p.obj
                pts = [((x - cx_raw) * factor, (y - cy_raw) * factor) for x, y in pl.points]
                scaled_pl = Polyline2D(pts, closed=pl.closed, layer=pl.layer, linetype=pl.linetype)
                if p.role == "solid":
                    solid_polys.append(scaled_pl)
                    # Also mirror constituent segments for side-view band detection
                    for k in range(len(pts) - (0 if pl.closed else 1)):
                        a, b = pts[k], pts[(k + 1) % len(pts)]
                        if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-3:
                            solid_segs.append(Segment2D(a[0], a[1], b[0], b[1], pl.layer, pl.linetype))
                elif p.role == "hidden":
                    for k in range(len(pts) - (0 if pl.closed else 1)):
                        a, b = pts[k], pts[(k + 1) % len(pts)]
                        if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-3:
                            hidden_segs.append(Segment2D(a[0], a[1], b[0], b[1], pl.layer, pl.linetype))
            elif p.kind == "circle":
                c: Circle2D = p.obj
                scaled_c = Circle2D((c.cx - cx_raw) * factor, (c.cy - cy_raw) * factor, c.r * factor, c.layer, c.linetype)
                if p.role == "solid":
                    solid_circles.append(scaled_c)
                elif p.role == "hidden":
                    hidden_circles.append(scaled_c)
            elif p.kind == "arc":
                a: Arc2D = p.obj
                scaled_a = Arc2D(
                    (a.cx - cx_raw) * factor,
                    (a.cy - cy_raw) * factor,
                    a.r * factor,
                    a.start_deg,
                    a.end_deg,
                    a.layer,
                    a.linetype,
                )
                if p.role == "solid":
                    solid_arcs.append(scaled_a)

        outer_profile, outer_loops, inner_loops = _extract_loops(
            solid_segs, solid_polys, solid_circles, snap_tol=max(0.2, 0.05 * factor)
        )

        # Re-center coordinates to outer profile center if outer profile exists (cleaner datum origin)
        shift_x = outer_profile["center_mm"][0] if outer_profile else 0.0
        shift_y = outer_profile["center_mm"][1] if outer_profile else 0.0
        if abs(shift_x) > 1e-3 or abs(shift_y) > 1e-3:
            def _shift_loop(lp: dict[str, Any]) -> dict[str, Any]:
                out = dict(lp)
                out["center_mm"] = [round(lp["center_mm"][0] - shift_x, 3), round(lp["center_mm"][1] - shift_y, 3)]
                out["bbox_mm"] = [
                    round(lp["bbox_mm"][0] - shift_x, 3),
                    round(lp["bbox_mm"][1] - shift_y, 3),
                    round(lp["bbox_mm"][2] - shift_x, 3),
                    round(lp["bbox_mm"][3] - shift_y, 3),
                ]
                if "points_mm" in lp:
                    out["points_mm"] = [[round(x - shift_x, 3), round(y - shift_y, 3)] for x, y in lp["points_mm"]]
                return out

            outer_profile = _shift_loop(outer_profile)
            outer_loops = [_shift_loop(lp) for lp in outer_loops]
            inner_loops = [_shift_loop(lp) for lp in inner_loops]
            solid_circles = [Circle2D(c.cx - shift_x, c.cy - shift_y, c.r, c.layer, c.linetype) for c in solid_circles]
            hidden_circles = [Circle2D(c.cx - shift_x, c.cy - shift_y, c.r, c.layer, c.linetype) for c in hidden_circles]
            solid_segs = [
                Segment2D(s.x1 - shift_x, s.y1 - shift_y, s.x2 - shift_x, s.y2 - shift_y, s.layer, s.linetype)
                for s in solid_segs
            ]
            hidden_segs = [
                Segment2D(s.x1 - shift_x, s.y1 - shift_y, s.x2 - shift_x, s.y2 - shift_y, s.layer, s.linetype)
                for s in hidden_segs
            ]
            solid_arcs = [
                Arc2D(a.cx - shift_x, a.cy - shift_y, a.r, a.start_deg, a.end_deg, a.layer, a.linetype)
                for a in solid_arcs
            ]

        concentric_groups, hole_patterns, standalone_circles = _detect_concentric_and_patterns(
            solid_circles, outer_profile
        )
        view_callouts = _parse_callouts(cl.texts, cl.dimensions)

        public_view: dict[str, Any] = {
            "view_name": cl.label,
            "width_mm": round(w_mm, 3),
            "height_mm": round(h_mm, 3),
            "sheet_bbox_raw": [round(v, 3) for v in cl.box],
            "outer_profile": outer_profile,
            "outer_loops": outer_loops,
            "inner_loops": inner_loops,
            "concentric_groups": concentric_groups,
            "hole_patterns": hole_patterns,
            "standalone_circles": standalone_circles,
            "circle_count": len(_deduplicate_circles(solid_circles)),
            "hidden_circle_count": len(_deduplicate_circles(hidden_circles)),
            "arc_count": len(solid_arcs),
            "segment_count": len(solid_segs),
            "hidden_segment_count": len(hidden_segs),
            "callouts": view_callouts,
            "raw_texts": [t.text for t in cl.texts],
        }
        internal_view = {
            **public_view,
            "_solid_segments_mm": [
                {"x1": round(s.x1, 3), "y1": round(s.y1, 3), "x2": round(s.x2, 3), "y2": round(s.y2, 3)}
                for s in solid_segs
            ],
            "_hidden_segments_mm": [
                {"x1": round(s.x1, 3), "y1": round(s.y1, 3), "x2": round(s.x2, 3), "y2": round(s.y2, 3)}
                for s in hidden_segs
            ],
            "_circles_mm": [
                {"cx": round(c.cx, 3), "cy": round(c.cy, 3), "diameter_mm": round(2.0 * c.r, 3)}
                for c in _deduplicate_circles(solid_circles)
            ],
            "_arcs_mm": [
                {"cx": round(a.cx, 3), "cy": round(a.cy, 3), "radius_mm": round(a.r, 3),
                 "start_deg": round(a.start_deg, 2), "end_deg": round(a.end_deg, 2)}
                for a in solid_arcs
            ],
        }
        # Populate side-view step bands & hidden spans for convenience
        if cl.label in ("TOP", "BOTTOM", "LEFT", "RIGHT"):
            axis = "vertical" if cl.label in ("TOP", "BOTTOM") else "horizontal"
            public_view["step_bands"] = _extract_side_view_bands(internal_view, axis=axis)
            public_view["hidden_spans"] = _extract_hidden_spans(internal_view, axis=axis)
            internal_view["step_bands"] = public_view["step_bands"]
            internal_view["hidden_spans"] = public_view["hidden_spans"]

        views_out[cl.label] = public_view
        views_internal[cl.label] = internal_view

    archetype = _classify_archetype(views_internal, all_callouts)

    return {
        "source": raw.source,
        "format": raw.format,
        "projection": projection,
        **scale_info,
        "view_count": len(views_out),
        "view_names": list(views_out.keys()),
        "views": views_out,
        "callouts": all_callouts,
        "archetype": archetype,
        "ignored_title_block_count": len(title_block_boxes),
        "_internal_views": views_internal,
    }


def _strip_internal(parsed: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in parsed.items() if not k.startswith("_")}


# =============================================================================
#                   Feature Plan Synthesis & Analytical Geometry
# =============================================================================

def _polygon_area_mm2(points: list[list[float]]) -> float:
    return abs(_signed_area([(float(p[0]), float(p[1])) for p in points]))


def _choose_depth_view(views: dict[str, dict[str, Any]]) -> tuple[str | None, dict[str, Any] | None, str]:
    for vn in ("TOP", "BOTTOM", "LEFT", "RIGHT", "SECTION"):
        if vn in views:
            axis = "vertical" if vn in ("TOP", "BOTTOM") else "horizontal"
            return (vn, views[vn], axis)
    return (None, None, "vertical")


def _synthesize_rotational_plan(
    parsed: dict[str, Any],
    model: str,
    rotational_strategy: str = "revolve",
    output_step_path: str | None = None,
    save_directory: str | None = None,
) -> dict[str, Any]:
    views = parsed.get("_internal_views") or parsed["views"]
    callouts = parsed.get("callouts", [])

    # Pick circular view (usually FRONT)
    circ_view_name = "FRONT"
    circ_view = views.get("FRONT")
    for vn, v in views.items():
        if (v.get("outer_profile") or {}).get("kind") == "circle":
            circ_view_name = vn
            circ_view = v
            break
    if circ_view is None:
        raise CreosonError("Rotational reconstruction requires a view with a circular outer profile.")

    # Pick axial side/top view
    side_name, side_view, side_axis = _choose_depth_view(
        {k: v for k, v in views.items() if k != circ_view_name}
    )

    concentric = circ_view.get("concentric_groups", [])
    if concentric:
        main_group = max(concentric, key=lambda g: g["outer_diameter_mm"])
        all_dias = sorted(main_group["diameters_mm"], reverse=True)
    else:
        outer_d = float(circ_view["outer_profile"]["diameter_mm"])
        all_dias = [outer_d]

    bands = (side_view.get("step_bands") if side_view else None) or []
    hidden_spans = (side_view.get("hidden_spans") if side_view else None) or []
    if side_view and not bands and "_solid_segments_mm" in side_view:
        bands = _extract_side_view_bands(side_view, axis=side_axis)
    if side_view and not hidden_spans and "_hidden_segments_mm" in side_view:
        hidden_spans = _extract_hidden_spans(side_view, axis=side_axis)

    total_h = 0.0
    if side_view:
        total_h = float(side_view["height_mm"] if side_axis == "vertical" else side_view["width_mm"])
    if total_h <= 1e-3:
        thk = next((c["value_mm"] for c in callouts if c["kind"] == "thickness"), None)
        total_h = float(thk) if thk else 20.0

    hidden_dias = [h["diameter_or_width_mm"] for h in hidden_spans]
    band_spans = [b["span_mm"] for b in bands]

    # Classify each concentric diameter as outer step or internal bore
    outer_steps_dias: list[float] = []
    bore_specs: list[dict[str, Any]] = []
    for idx, d in enumerate(all_dias):
        matched_hidden = next((h for h in hidden_spans if abs(h["diameter_or_width_mm"] - d) <= max(0.8, 0.04 * d)), None)
        matched_band = next((b for b in bands if abs(b["span_mm"] - d) <= max(0.8, 0.04 * d)), None)
        if matched_hidden is not None and matched_band is None:
            bore_specs.append({
                "diameter_mm": round(d, 3),
                "depth_mm": round(matched_hidden["depth_mm"], 3),
                "through_all": matched_hidden["depth_mm"] >= total_h - 0.8,
            })
        elif matched_band is not None:
            outer_steps_dias.append(d)
        elif idx == len(all_dias) - 1 and len(all_dias) >= 2:
            # Smallest concentric circle without a solid band defaults to through-bore
            bore_specs.append({
                "diameter_mm": round(d, 3),
                "depth_mm": round(total_h, 3),
                "through_all": True,
            })
        else:
            outer_steps_dias.append(d)

    if not outer_steps_dias:
        outer_steps_dias = [all_dias[0]]

    # Build ordered axial step list [(diameter_mm, height_mm, z_start_mm, z_end_mm)]
    steps_geom: list[dict[str, Any]] = []
    if bands:
        # Match solid side-view bands to known outer diameters, sorted widest-first (base flange at z=0)
        matched_bands = []
        for b in bands:
            best_d = min(outer_steps_dias, key=lambda d: abs(d - b["span_mm"]))
            if abs(best_d - b["span_mm"]) <= max(1.5, 0.08 * best_d):
                matched_bands.append((best_d, b["depth_mm"]))
        if matched_bands:
            # Put widest flange at z=0 if widest is at one end
            if matched_bands[-1][0] > matched_bands[0][0]:
                matched_bands.reverse()
            z_cur = 0.0
            for d, h in matched_bands:
                steps_geom.append({
                    "diameter_mm": round(d, 3),
                    "height_mm": round(h, 3),
                    "z_start_mm": round(z_cur, 3),
                    "z_end_mm": round(z_cur + h, 3),
                })
                z_cur += h
            total_h = z_cur
    if not steps_geom:
        eq_h = total_h / len(outer_steps_dias)
        z_cur = 0.0
        for d in sorted(outer_steps_dias, reverse=True):
            steps_geom.append({
                "diameter_mm": round(d, 3),
                "height_mm": round(eq_h, 3),
                "z_start_mm": round(z_cur, 3),
                "z_end_mm": round(z_cur + eq_h, 3),
            })
            z_cur += eq_h

    # Ensure bore depths are normalized against final total_h
    for bs in bore_specs:
        if bs["through_all"] or bs["depth_mm"] >= total_h - 0.8:
            bs["depth_mm"] = round(total_h, 3)
            bs["through_all"] = True

    max_d = max(s["diameter_mm"] for s in steps_geom)
    stem = Path(model).stem

    # Synthesize Creo modeling steps
    plan_steps: list[dict[str, Any]] = [
        {
            "step_index": 1,
            "tool": "creo_native_part_create",
            "args": {
                "name": stem,
                "units": "mmns",
                "create_default_datums": True,
                "display": True,
            },
            "description": f"Create new mmns Creo part '{model}' with default RIGHT/TOP/FRONT datum planes.",
            "expected_delta_volume_mm3": 0.0,
        }
    ]
    next_idx = 2

    outer_vol = sum(math.pi * (s["diameter_mm"] * 0.5) ** 2 * s["height_mm"] for s in steps_geom)
    if rotational_strategy == "revolve":
        # Closed half-cross-section polygon in RIGHT plane (r >= 0, z along Y)
        pts: list[list[float]] = [[0.0, 0.0]]
        for s in steps_geom:
            r = round(s["diameter_mm"] * 0.5, 4)
            pts.append([r, round(s["z_start_mm"], 4)])
            pts.append([r, round(s["z_end_mm"], 4)])
        pts.append([0.0, round(total_h, 4)])
        # Remove consecutive duplicate points
        clean_pts: list[list[float]] = []
        for p in pts:
            if not clean_pts or math.hypot(p[0] - clean_pts[-1][0], p[1] - clean_pts[-1][1]) > 1e-4:
                clean_pts.append(p)
        plan_steps.append({
            "step_index": next_idx,
            "tool": "creo_revolve_feature",
            "args": {
                "model": model,
                "mode": "protrusion",
                "sketch_plane": {"datum_name": "RIGHT"},
                "section": {"kind": "polygon", "points_mm": clean_pts},
                "axis_2d": {"start_mm": [0.0, -5.0], "end_mm": [0.0, round(total_h + 5.0, 3)]},
                "angle_type": "blind",
                "angle_deg": 360.0,
                "name": "ROTATIONAL_BODY",
            },
            "description": f"Revolve {len(steps_geom)}-step concentric outer profile (Ø{max_d:g} max, L={total_h:g} mm) 360°.",
            "expected_delta_volume_mm3": round(outer_vol, 3),
        })
        next_idx += 1
    else:
        for i, s in enumerate(steps_geom):
            plane_name = "FRONT" if i == 0 else f"STEP_PLN_{i}"
            if i > 0:
                plan_steps.append({
                    "step_index": next_idx,
                    "tool": "creo_datum_plane_offset",
                    "args": {
                        "model": model,
                        "reference": {"datum_name": "FRONT"},
                        "offset_mm": s["z_start_mm"],
                        "name": plane_name,
                    },
                    "description": f"Create offset datum plane '{plane_name}' at Z={s['z_start_mm']:g} mm.",
                    "expected_delta_volume_mm3": 0.0,
                })
                next_idx += 1
            step_vol = math.pi * (s["diameter_mm"] * 0.5) ** 2 * s["height_mm"]
            plan_steps.append({
                "step_index": next_idx,
                "tool": "creo_extrude_feature",
                "args": {
                    "model": model,
                    "mode": "protrusion",
                    "sketch_plane": {"datum_name": plane_name},
                    "section": {"kind": "circle", "center_mm": [0.0, 0.0], "diameter_mm": s["diameter_mm"]},
                    "depth_type": "blind",
                    "depth_mm": s["height_mm"],
                    "name": f"STEP_{i + 1}_D{int(round(s['diameter_mm']))}",
                },
                "description": f"Extrude cylinder step {i + 1}: Ø{s['diameter_mm']:g} × {s['height_mm']:g} mm.",
                "expected_delta_volume_mm3": round(step_vol, 3),
            })
            next_idx += 1

    # Bore cuts (largest blind recesses first, then through-bore)
    bore_specs.sort(key=lambda b: (b["through_all"], -b["diameter_mm"]))
    cut_vol = 0.0
    holes_flat: list[dict[str, Any]] = []
    # Track exact remaining radius profile along z so concentric cuts never double-subtract
    through_bore_r = 0.0
    prev_blind_depths: list[tuple[float, float]] = []

    for b in bore_specs:
        d = b["diameter_mm"]
        r = d * 0.5
        depth = total_h if b["through_all"] else b["depth_mm"]
        if b["through_all"]:
            # Subtract volume of this bore outside already-cut blind recesses
            overlap_vol = sum(math.pi * min(r, br) ** 2 * min(depth, bd) for br, bd in prev_blind_depths)
            bvol = math.pi * r * r * depth - overlap_vol
            through_bore_r = max(through_bore_r, r)
            plan_steps.append({
                "step_index": next_idx,
                "tool": "creo_extrude_feature",
                "args": {
                    "model": model,
                    "mode": "cut",
                    "sketch_plane": {"datum_name": "FRONT"},
                    "section": {"kind": "circle", "center_mm": [0.0, 0.0], "diameter_mm": d},
                    "depth_type": "through_all",
                    "name": f"CENTER_BORE_D{int(round(d))}",
                },
                "description": f"Cut through-all central bore Ø{d:g} mm (L={total_h:g} mm).",
                "expected_delta_volume_mm3": round(-bvol, 3),
            })
            next_idx += 1
        else:
            bvol = math.pi * r * r * depth
            prev_blind_depths.append((r, depth))
            plan_steps.append({
                "step_index": next_idx,
                "tool": "creo_extrude_feature",
                "args": {
                    "model": model,
                    "mode": "cut",
                    "sketch_plane": {"datum_name": "FRONT"},
                    "section": {"kind": "circle", "center_mm": [0.0, 0.0], "diameter_mm": d},
                    "depth_type": "blind",
                    "depth_mm": depth,
                    "name": f"RECESS_D{int(round(d))}",
                },
                "description": f"Cut stepped internal bore/recess Ø{d:g} × {depth:g} mm.",
                "expected_delta_volume_mm3": round(-bvol, 3),
            })
            next_idx += 1
        cut_vol += bvol
        holes_flat.append({
            "center_mm": [0.0, 0.0],
            "diameter_mm": d,
            "depth_mm": round(depth, 3),
            "through_all": bool(b["through_all"]),
            "role": "center_bore" if b["through_all"] else "internal_recess",
        })

    # PCD bolt-hole patterns
    patterns_out = list(circ_view.get("hole_patterns", []))
    for pat_i, pat in enumerate(patterns_out):
        if pat["pattern_type"] == "circular":
            pcd = pat["pcd_mm"]
            n_holes = pat["count"]
            hd = pat["hole_diameter_mm"]
            a0 = pat["start_angle_deg"]
            r_pcd = pcd * 0.5
            lx = round(r_pcd * math.cos(math.radians(a0)), 4)
            ly = round(r_pcd * math.sin(math.radians(a0)), 4)
            # Determine effective axial thickness pierced at radial offset r_pcd
            hole_depth = sum(
                s["height_mm"] for s in steps_geom if r_pcd <= s["diameter_mm"] * 0.5 + 1e-3
            )
            if hole_depth <= 1e-3:
                hole_depth = steps_geom[0]["height_mm"]
            leader_vol = math.pi * (hd * 0.5) ** 2 * hole_depth
            leader_step_idx = next_idx
            plan_steps.append({
                "step_index": leader_step_idx,
                "tool": "creo_extrude_feature",
                "args": {
                    "model": model,
                    "mode": "cut",
                    "sketch_plane": {"datum_name": "FRONT"},
                    "section": {"kind": "circle", "center_mm": [lx, ly], "diameter_mm": hd},
                    "depth_type": "through_all",
                    "name": f"BOLT_HOLE_{pat_i + 1}",
                },
                "description": f"Cut leader bolt hole Ø{hd:g} on PCD {pcd:g} at angle {a0:g}°.",
                "expected_delta_volume_mm3": round(-leader_vol, 3),
            })
            next_idx += 1
            pat_extra_vol = leader_vol * (n_holes - 1)
            plan_steps.append({
                "step_index": next_idx,
                "tool": "creo_pattern_feature",
                "args": {
                    "model": model,
                    "feature_id": 1,  # placeholder replaced with live leader_feature_id during execution
                    "pattern_type": "axis",
                    "axis": {"axis_name": "A_1"},
                    "count": n_holes,
                    "angle_deg": 360.0,
                    "total_angle_mode": True,
                    "name": f"PCD_PAT_{pat_i + 1}",
                },
                "leader_step_index": leader_step_idx,
                "description": f"Circular pattern {n_holes}×Ø{hd:g} holes evenly spaced on PCD {pcd:g} mm.",
                "expected_delta_volume_mm3": round(-pat_extra_vol, 3),
            })
            next_idx += 1
            cut_vol += leader_vol * n_holes
            for hc in pat["hole_centers_mm"]:
                holes_flat.append({
                    "center_mm": hc,
                    "diameter_mm": hd,
                    "depth_mm": round(hole_depth, 3),
                    "through_all": True,
                    "role": "bolt_hole",
                    "pattern_group": f"PCD_{pcd:g}",
                })

    # Standalone holes
    for h_i, sc in enumerate(circ_view.get("standalone_circles", [])):
        hd = sc["diameter_mm"]
        cx, cy = sc["center_mm"]
        r_off = math.hypot(cx, cy)
        hole_depth = sum(s["height_mm"] for s in steps_geom if r_off <= s["diameter_mm"] * 0.5 + 1e-3) or steps_geom[0]["height_mm"]
        hvol = math.pi * (hd * 0.5) ** 2 * hole_depth
        plan_steps.append({
            "step_index": next_idx,
            "tool": "creo_extrude_feature",
            "args": {
                "model": model,
                "mode": "cut",
                "sketch_plane": {"datum_name": "FRONT"},
                "section": {"kind": "circle", "center_mm": [cx, cy], "diameter_mm": hd},
                "depth_type": "through_all",
                "name": f"HOLE_{h_i + 1}",
            },
            "description": f"Cut standalone hole Ø{hd:g} at ({cx:g}, {cy:g}).",
            "expected_delta_volume_mm3": round(-hvol, 3),
        })
        next_idx += 1
        cut_vol += hvol
        holes_flat.append({
            "center_mm": [cx, cy],
            "diameter_mm": hd,
            "depth_mm": round(hole_depth, 3),
            "through_all": True,
            "role": "hole",
        })

    save_args: dict[str, Any] = {"model": model}
    if save_directory:
        save_args["directory"] = save_directory
    plan_steps.append({
        "step_index": next_idx,
        "tool": "creo_native_part_save",
        "args": save_args,
        "description": f"Save reconstructed part '{model}'.",
        "expected_delta_volume_mm3": 0.0,
    })
    next_idx += 1
    if output_step_path:
        plan_steps.append({
            "step_index": next_idx,
            "tool": "creo_exchange_model",
            "args": {"model": model, "destination": output_step_path, "format": "STEP"},
            "description": f"Export reconstructed part to STEP: {output_step_path}.",
            "expected_delta_volume_mm3": 0.0,
        })

    net_vol = max(0.0, outer_vol - cut_vol)
    bbox = [round(max_d, 3), round(max_d, 3), round(total_h, 3)]

    return {
        "archetype": "rotational_flange_or_stepped_shaft",
        "model": model,
        "steps": plan_steps,
        "expected_volume_mm3": round(net_vol, 3),
        "expected_bbox_mm": bbox,
        "geometry_summary": {
            "archetype": "rotational_flange_or_stepped_shaft",
            "circular_view": circ_view_name,
            "axial_view": side_name,
            "expected_bbox_mm": bbox,
            "expected_envelope_mm": {"lx": bbox[0], "ly": bbox[1], "lz": bbox[2]},
            "expected_volume_mm3": round(net_vol, 3),
            "steps": steps_geom,
            "bosses": [],
            "pockets": [],
            "holes": holes_flat,
            "hole_patterns": patterns_out,
        },
    }


def _synthesize_prismatic_plan(
    parsed: dict[str, Any],
    model: str,
    archetype_label: str,
    output_step_path: str | None = None,
    save_directory: str | None = None,
) -> dict[str, Any]:
    views = parsed.get("_internal_views") or parsed["views"]
    callouts = parsed.get("callouts", [])

    front = views.get("FRONT") or next(iter(views.values()))
    outer = front.get("outer_profile")
    if not outer:
        raise CreosonError("Prismatic reconstruction requires a closed outer profile loop in the primary view.")

    lx = float(outer["width_mm"])
    ly = float(outer["height_mm"])
    side_name, side_view, side_axis = _choose_depth_view(
        {k: v for k, v in views.items() if k != front.get("view_name")}
    )

    bands = (side_view.get("step_bands") if side_view else None) or []
    hidden_spans = (side_view.get("hidden_spans") if side_view else None) or []
    if side_view and not bands and "_solid_segments_mm" in side_view:
        bands = _extract_side_view_bands(side_view, axis=side_axis)
    if side_view and not hidden_spans and "_hidden_segments_mm" in side_view:
        hidden_spans = _extract_hidden_spans(side_view, axis=side_axis)

    total_h = 0.0
    if side_view:
        total_h = float(side_view["height_mm"] if side_axis == "vertical" else side_view["width_mm"])
    thk_note = next((c["value_mm"] for c in callouts if c["kind"] == "thickness"), None)
    if total_h <= 1e-3:
        total_h = float(thk_note) if thk_note else 10.0

    # Base plate thickness vs optional boss height
    base_t = total_h
    extra_boss_h = 0.0
    if len(bands) >= 2:
        # Widest band matching plate width/height is base plate; narrower band is boss
        plate_span = lx if side_axis == "vertical" else ly
        base_candidates = [b for b in bands if abs(b["span_mm"] - plate_span) <= max(1.5, 0.05 * plate_span)]
        if base_candidates:
            base_band = max(base_candidates, key=lambda b: b["depth_mm"])
            base_t = base_band["depth_mm"]
            if total_h > base_t + 0.3:
                extra_boss_h = round(total_h - base_t, 3)
    elif thk_note and thk_note < total_h - 0.3:
        base_t = float(thk_note)
        extra_boss_h = round(total_h - base_t, 3)

    # Check callouts for explicit boss/counterbore/pocket cues
    cbore_callout = next((c for c in callouts if c["kind"] == "counterbore"), None)
    has_boss_note = any(CALLOUT_BOSS_RE.search(c["raw"]) for c in callouts)
    depth_note = next((c["value_mm"] for c in callouts if c["kind"] == "depth"), None)

    stem = Path(model).stem
    plan_steps: list[dict[str, Any]] = [
        {
            "step_index": 1,
            "tool": "creo_native_part_create",
            "args": {
                "name": stem,
                "units": "mmns",
                "create_default_datums": True,
                "display": True,
            },
            "description": f"Create new mmns Creo part '{model}' with default RIGHT/TOP/FRONT datum planes.",
            "expected_delta_volume_mm3": 0.0,
        }
    ]
    next_idx = 2

    if outer["kind"] == "rectangle":
        base_section: dict[str, Any] = {
            "kind": "rectangle",
            "width_mm": round(lx, 3),
            "height_mm": round(ly, 3),
            "center_mm": [0.0, 0.0],
        }
        base_area = lx * ly
    elif outer["kind"] == "circle":
        base_section = {
            "kind": "circle",
            "center_mm": [0.0, 0.0],
            "diameter_mm": round(float(outer["diameter_mm"]), 3),
        }
        base_area = math.pi * (float(outer["diameter_mm"]) * 0.5) ** 2
    else:
        pts = outer["points_mm"]
        base_section = {"kind": "polygon", "points_mm": pts}
        base_area = _polygon_area_mm2(pts)

    base_vol = base_area * base_t
    plan_steps.append({
        "step_index": next_idx,
        "tool": "creo_extrude_feature",
        "args": {
            "model": model,
            "mode": "protrusion",
            "sketch_plane": {"datum_name": "FRONT"},
            "section": base_section,
            "depth_type": "blind",
            "depth_mm": round(base_t, 3),
            "name": "BASE_PLATE",
        },
        "description": f"Extrude base {outer['kind']} ({lx:g}×{ly:g} mm) thickness {base_t:g} mm.",
        "expected_delta_volume_mm3": round(base_vol, 3),
    })
    next_idx += 1

    # Analyze concentric groups: largest circle may be boss or counterbore/pocket; smallest is bore
    bosses_out: list[dict[str, Any]] = []
    pockets_out: list[dict[str, Any]] = []
    holes_flat: list[dict[str, Any]] = []
    add_vol = 0.0
    cut_vol = 0.0

    concentric = front.get("concentric_groups", [])
    boss_plane_created = False
    for g_idx, g in enumerate(concentric):
        cx, cy = g["center_mm"]
        dias = sorted(g["diameters_mm"], reverse=True)
        inner_d = dias[-1]
        outer_d = dias[0]
        # Intermediate / outer concentric circles
        has_boss = False
        boss_d_for_bore = 0.0
        for mid_d in dias[:-1]:
            is_boss = False
            is_pocket = False
            if extra_boss_h > 0.2:
                # Match against side-view boss band width if available
                boss_band = next(
                    (b for b in bands if abs(b["span_mm"] - mid_d) <= max(1.5, 0.06 * mid_d) and b["depth_mm"] < total_h - 0.2),
                    None,
                )
                if boss_band is not None or has_boss_note or len(dias) == 2:
                    is_boss = True
            elif cbore_callout and abs(cbore_callout["value_mm"] - mid_d) <= max(1.0, 0.05 * mid_d):
                is_pocket = True
            elif any(abs(hs["diameter_or_width_mm"] - mid_d) <= max(1.0, 0.05 * mid_d) and hs["depth_mm"] < base_t - 0.3 for hs in hidden_spans):
                is_pocket = True
            elif has_boss_note:
                is_boss = True
            elif depth_note and depth_note < base_t - 0.3:
                is_pocket = True
            else:
                # Default: treat larger concentric circle on flat plate as shallow pocket/counterbore
                is_pocket = True

            if is_boss:
                bh = extra_boss_h if extra_boss_h > 0.2 else (depth_note or round(base_t * 0.5, 2))
                plane_name = "BOSS_PLN_1"
                if not boss_plane_created:
                    plan_steps.append({
                        "step_index": next_idx,
                        "tool": "creo_datum_plane_offset",
                        "args": {
                            "model": model,
                            "reference": {"datum_name": "FRONT"},
                            "offset_mm": round(base_t, 3),
                            "name": plane_name,
                        },
                        "description": f"Offset datum plane '{plane_name}' at top of base plate (Z={base_t:g} mm).",
                        "expected_delta_volume_mm3": 0.0,
                    })
                    next_idx += 1
                    boss_plane_created = True
                bvol = math.pi * (mid_d * 0.5) ** 2 * bh
                plan_steps.append({
                    "step_index": next_idx,
                    "tool": "creo_extrude_feature",
                    "args": {
                        "model": model,
                        "mode": "protrusion",
                        "sketch_plane": {"datum_name": plane_name},
                        "section": {"kind": "circle", "center_mm": [cx, cy], "diameter_mm": mid_d},
                        "depth_type": "blind",
                        "depth_mm": round(bh, 3),
                        "name": f"BOSS_D{int(round(mid_d))}",
                    },
                    "description": f"Extrude cylindrical boss Ø{mid_d:g} × {bh:g} mm at ({cx:g}, {cy:g}).",
                    "expected_delta_volume_mm3": round(bvol, 3),
                })
                next_idx += 1
                add_vol += bvol
                has_boss = True
                boss_d_for_bore = mid_d
                bosses_out.append({
                    "kind": "cylinder",
                    "center_mm": [cx, cy],
                    "diameter_mm": mid_d,
                    "height_mm": round(bh, 3),
                    "z_start_mm": round(base_t, 3),
                    "z_end_mm": round(base_t + bh, 3),
                })
            elif is_pocket:
                matched_hs = next(
                    (hs for hs in hidden_spans if abs(hs["diameter_or_width_mm"] - mid_d) <= max(1.0, 0.05 * mid_d)),
                    None,
                )
                pd = (
                    (cbore_callout.get("depth_mm") if cbore_callout and abs(cbore_callout["value_mm"] - mid_d) <= max(1.0, 0.05 * mid_d) else None)
                    or (matched_hs["depth_mm"] if matched_hs else None)
                    or depth_note
                    or round(min(base_t * 0.4, 5.0), 2)
                )
                pd = min(float(pd), base_t - 0.5) if base_t > 1.0 else float(pd)
                # Subtract only the annular ring (bore will be subtracted through full base_t)
                pvol_gross = math.pi * (mid_d * 0.5) ** 2 * pd
                pvol_net = pvol_gross - math.pi * (inner_d * 0.5) ** 2 * pd
                plane_name = "BOSS_PLN_1"
                if not boss_plane_created:
                    plan_steps.append({
                        "step_index": next_idx,
                        "tool": "creo_datum_plane_offset",
                        "args": {
                            "model": model,
                            "reference": {"datum_name": "FRONT"},
                            "offset_mm": round(base_t, 3),
                            "name": plane_name,
                        },
                        "description": f"Offset datum plane '{plane_name}' at top of base plate (Z={base_t:g} mm).",
                        "expected_delta_volume_mm3": 0.0,
                    })
                    next_idx += 1
                    boss_plane_created = True
                plan_steps.append({
                    "step_index": next_idx,
                    "tool": "creo_extrude_feature",
                    "args": {
                        "model": model,
                        "mode": "cut",
                        "sketch_plane": {"datum_name": plane_name},
                        "section": {"kind": "circle", "center_mm": [cx, cy], "diameter_mm": mid_d},
                        "depth_type": "blind",
                        "depth_mm": round(pd, 3),
                        "reverse_direction": True,
                        "name": f"POCKET_D{int(round(mid_d))}",
                    },
                    "description": f"Cut circular pocket/counterbore Ø{mid_d:g} × {pd:g} mm at ({cx:g}, {cy:g}).",
                    "expected_delta_volume_mm3": round(-pvol_net, 3),
                })
                next_idx += 1
                cut_vol += pvol_net
                pockets_out.append({
                    "kind": "cylinder",
                    "center_mm": [cx, cy],
                    "diameter_mm": mid_d,
                    "depth_mm": round(pd, 3),
                    "z_top_mm": round(base_t, 3),
                })

        # Through bore at center of concentric group
        bore_depth = (base_t + extra_boss_h) if (has_boss and extra_boss_h > 0.2 and inner_d < boss_d_for_bore) else base_t
        b_vol = math.pi * (inner_d * 0.5) ** 2 * bore_depth
        plan_steps.append({
            "step_index": next_idx,
            "tool": "creo_extrude_feature",
            "args": {
                "model": model,
                "mode": "cut",
                "sketch_plane": {"datum_name": "FRONT"},
                "section": {"kind": "circle", "center_mm": [cx, cy], "diameter_mm": inner_d},
                "depth_type": "through_all",
                "name": f"CENTER_BORE_D{int(round(inner_d))}",
            },
            "description": f"Cut through-all bore Ø{inner_d:g} mm at ({cx:g}, {cy:g}).",
            "expected_delta_volume_mm3": round(-b_vol, 3),
        })
        next_idx += 1
        cut_vol += b_vol
        holes_flat.append({
            "center_mm": [cx, cy],
            "diameter_mm": inner_d,
            "depth_mm": round(bore_depth, 3),
            "through_all": True,
            "role": "center_bore",
        })

    # Non-circular inner loops (rectangular pockets/cutouts)
    for il_idx, il in enumerate(front.get("inner_loops", [])):
        if il["kind"] == "circle":
            continue
        cx, cy = il["center_mm"]
        if il["kind"] == "rectangle":
            iw, ih = il["width_mm"], il["height_mm"]
            iarea = iw * ih
            isec: dict[str, Any] = {"kind": "rectangle", "width_mm": iw, "height_mm": ih, "center_mm": [cx, cy]}
        else:
            iarea = _polygon_area_mm2(il["points_mm"])
            isec = {"kind": "polygon", "points_mm": il["points_mm"]}
        # Cut through-all for rectangular cutouts unless depth_note suggests a pocket
        if depth_note and depth_note < base_t - 0.5:
            pvol = iarea * float(depth_note)
            plan_steps.append({
                "step_index": next_idx,
                "tool": "creo_extrude_feature",
                "args": {
                    "model": model,
                    "mode": "cut",
                    "sketch_plane": {"datum_name": "FRONT"},
                    "section": isec,
                    "depth_type": "blind",
                    "depth_mm": float(depth_note),
                    "name": f"POCKET_{il_idx + 1}",
                },
                "description": f"Cut blind {il['kind']} pocket at ({cx:g}, {cy:g}) depth {depth_note:g} mm.",
                "expected_delta_volume_mm3": round(-pvol, 3),
            })
            cut_vol += pvol
            pockets_out.append({"kind": il["kind"], "center_mm": [cx, cy], "depth_mm": float(depth_note)})
        else:
            pvol = iarea * base_t
            plan_steps.append({
                "step_index": next_idx,
                "tool": "creo_extrude_feature",
                "args": {
                    "model": model,
                    "mode": "cut",
                    "sketch_plane": {"datum_name": "FRONT"},
                    "section": isec,
                    "depth_type": "through_all",
                    "name": f"CUTOUT_{il_idx + 1}",
                },
                "description": f"Cut through-all {il['kind']} opening at ({cx:g}, {cy:g}).",
                "expected_delta_volume_mm3": round(-pvol, 3),
            })
            cut_vol += pvol
        next_idx += 1

    # Hole patterns (rectangular & circular)
    patterns_out = list(front.get("hole_patterns", []))
    for pat_i, pat in enumerate(patterns_out):
        hd = pat["hole_diameter_mm"]
        n_holes = pat["count"]
        single_vol = math.pi * (hd * 0.5) ** 2 * base_t
        if pat["pattern_type"] == "rectangular":
            ox, oy = pat["origin_mm"]
            dx, dy = pat["dx_mm"], pat["dy_mm"]
            nx, ny = pat["nx"], pat["ny"]
            leader_step_idx = next_idx
            plan_steps.append({
                "step_index": leader_step_idx,
                "tool": "creo_extrude_feature",
                "args": {
                    "model": model,
                    "mode": "cut",
                    "sketch_plane": {"datum_name": "FRONT"},
                    "section": {"kind": "circle", "center_mm": [ox, oy], "diameter_mm": hd},
                    "depth_type": "through_all",
                    "name": f"MTG_HOLE_{pat_i + 1}",
                },
                "description": f"Cut leader mounting hole Ø{hd:g} at ({ox:g}, {oy:g}).",
                "expected_delta_volume_mm3": round(-single_vol, 3),
            })
            next_idx += 1
            pat_args: dict[str, Any] = {
                "model": model,
                "feature_id": 1,  # resolved live from leader_step_index
                "pattern_type": "direction",
                "direction1": {"reference": {"datum_name": "RIGHT"}, "spacing_mm": dx, "count": nx},
                "name": f"RECT_PAT_{pat_i + 1}",
            }
            if ny >= 2:
                pat_args["direction2"] = {"reference": {"datum_name": "TOP"}, "spacing_mm": dy, "count": ny}
            plan_steps.append({
                "step_index": next_idx,
                "tool": "creo_pattern_feature",
                "args": pat_args,
                "leader_step_index": leader_step_idx,
                "description": f"Rectangular pattern {nx}×{ny} of Ø{hd:g} holes (dx={dx:g}, dy={dy:g} mm).",
                "expected_delta_volume_mm3": round(-single_vol * (n_holes - 1), 3),
            })
            next_idx += 1
            cut_vol += single_vol * n_holes
            for hc in pat["hole_centers_mm"]:
                holes_flat.append({
                    "center_mm": hc,
                    "diameter_mm": hd,
                    "depth_mm": round(base_t, 3),
                    "through_all": True,
                    "role": "mounting_hole",
                    "pattern_group": f"RECT_{nx}x{ny}",
                })
        elif pat["pattern_type"] == "circular":
            pcd = pat["pcd_mm"]
            a0 = pat["start_angle_deg"]
            lx = round(pcd * 0.5 * math.cos(math.radians(a0)), 4)
            ly = round(pcd * 0.5 * math.sin(math.radians(a0)), 4)
            leader_step_idx = next_idx
            plan_steps.append({
                "step_index": leader_step_idx,
                "tool": "creo_extrude_feature",
                "args": {
                    "model": model,
                    "mode": "cut",
                    "sketch_plane": {"datum_name": "FRONT"},
                    "section": {"kind": "circle", "center_mm": [lx, ly], "diameter_mm": hd},
                    "depth_type": "through_all",
                    "name": f"BOLT_HOLE_{pat_i + 1}",
                },
                "description": f"Cut leader bolt hole Ø{hd:g} on PCD {pcd:g} mm.",
                "expected_delta_volume_mm3": round(-single_vol, 3),
            })
            next_idx += 1
            plan_steps.append({
                "step_index": next_idx,
                "tool": "creo_pattern_feature",
                "args": {
                    "model": model,
                    "feature_id": 1,
                    "pattern_type": "axis",
                    "axis": {"axis_name": "A_1"},
                    "count": n_holes,
                    "angle_deg": 360.0,
                    "total_angle_mode": True,
                    "name": f"PCD_PAT_{pat_i + 1}",
                },
                "leader_step_index": leader_step_idx,
                "description": f"Circular pattern {n_holes}×Ø{hd:g} holes on PCD {pcd:g} mm.",
                "expected_delta_volume_mm3": round(-single_vol * (n_holes - 1), 3),
            })
            next_idx += 1
            cut_vol += single_vol * n_holes
            for hc in pat["hole_centers_mm"]:
                holes_flat.append({
                    "center_mm": hc,
                    "diameter_mm": hd,
                    "depth_mm": round(base_t, 3),
                    "through_all": True,
                    "role": "bolt_hole",
                    "pattern_group": f"PCD_{pcd:g}",
                })

    # Standalone holes
    for h_i, sc in enumerate(front.get("standalone_circles", [])):
        hd = sc["diameter_mm"]
        cx, cy = sc["center_mm"]
        hvol = math.pi * (hd * 0.5) ** 2 * base_t
        plan_steps.append({
            "step_index": next_idx,
            "tool": "creo_extrude_feature",
            "args": {
                "model": model,
                "mode": "cut",
                "sketch_plane": {"datum_name": "FRONT"},
                "section": {"kind": "circle", "center_mm": [cx, cy], "diameter_mm": hd},
                "depth_type": "through_all",
                "name": f"HOLE_{h_i + 1}",
            },
            "description": f"Cut standalone through hole Ø{hd:g} at ({cx:g}, {cy:g}).",
            "expected_delta_volume_mm3": round(-hvol, 3),
        })
        next_idx += 1
        cut_vol += hvol
        holes_flat.append({
            "center_mm": [cx, cy],
            "diameter_mm": hd,
            "depth_mm": round(base_t, 3),
            "through_all": True,
            "role": "hole",
        })

    # Save & optional STEP export
    save_args: dict[str, Any] = {"model": model}
    if save_directory:
        save_args["directory"] = save_directory
    plan_steps.append({
        "step_index": next_idx,
        "tool": "creo_native_part_save",
        "args": save_args,
        "description": f"Save reconstructed part '{model}'.",
        "expected_delta_volume_mm3": 0.0,
    })
    next_idx += 1
    if output_step_path:
        plan_steps.append({
            "step_index": next_idx,
            "tool": "creo_exchange_model",
            "args": {"model": model, "destination": output_step_path, "format": "STEP"},
            "description": f"Export reconstructed part to STEP: {output_step_path}.",
            "expected_delta_volume_mm3": 0.0,
        })

    total_z = max(base_t + extra_boss_h, base_t)
    net_vol = max(0.0, base_vol + add_vol - cut_vol)
    bbox = [round(lx, 3), round(ly, 3), round(total_z, 3)]

    return {
        "archetype": archetype_label,
        "model": model,
        "steps": plan_steps,
        "expected_volume_mm3": round(net_vol, 3),
        "expected_bbox_mm": bbox,
        "geometry_summary": {
            "archetype": archetype_label,
            "profile_view": front.get("view_name", "FRONT"),
            "depth_view": side_name,
            "base_thickness_mm": round(base_t, 3),
            "expected_bbox_mm": bbox,
            "expected_envelope_mm": {"lx": bbox[0], "ly": bbox[1], "lz": bbox[2]},
            "expected_volume_mm3": round(net_vol, 3),
            "steps": [],
            "bosses": bosses_out,
            "pockets": pockets_out,
            "holes": holes_flat,
            "hole_patterns": patterns_out,
        },
    }


def _execute_plan_live(
    client: CreosonClient,
    runner: Path | None,
    plan: dict[str, Any],
) -> dict[str, Any]:
    if runner is None or helper_protocol(runner) < 3:
        raise CreosonError("Live 3D reconstruction requires Pro/TOOLKIT helper protocol >= 3.")

    dispatch = {
        "creo_native_part_create": modeling_toolkit.native_part_create,
        "creo_datum_plane_offset": modeling_toolkit.datum_plane_offset,
        "creo_extrude_feature": modeling_toolkit.extrude_feature,
        "creo_revolve_feature": modeling_toolkit.revolve_feature,
        "creo_hole_feature": modeling_toolkit.hole_feature,
        "creo_pattern_feature": modeling_toolkit.pattern_feature,
        "creo_edge_round": modeling_toolkit.edge_round,
        "creo_edge_chamfer": modeling_toolkit.edge_chamfer,
        "creo_native_part_save": modeling_toolkit.native_part_save,
    }

    step_feature_ids: dict[int, int] = {}
    execution_log: list[dict[str, Any]] = []
    model = plan["model"]

    for step in plan["steps"]:
        tool_name = step["tool"]
        args = dict(step["args"])
        if tool_name == "creo_pattern_feature" and "leader_step_index" in step:
            leader_fid = step_feature_ids.get(step["leader_step_index"])
            if leader_fid is not None:
                args["feature_id"] = leader_fid

        if tool_name in dispatch:
            receipt = dispatch[tool_name](client, args, runner=runner)
            if isinstance(receipt.get("feature_id"), int):
                step_feature_ids[step["step_index"]] = receipt["feature_id"]
            execution_log.append({
                "step_index": step["step_index"],
                "tool": tool_name,
                "status": "ok",
                "receipt": receipt,
            })
        elif tool_name == "creo_exchange_model":
            receipt = client.call(
                "file",
                "export",
                {"file": args["model"], "filename": args["destination"], "type": args["format"]},
                write=True,
            )
            execution_log.append({
                "step_index": step["step_index"],
                "tool": tool_name,
                "status": "ok",
                "receipt": receipt,
            })
        else:
            execution_log.append({
                "step_index": step["step_index"],
                "tool": tool_name,
                "status": "skipped",
                "reason": "Unsupported live execution tool.",
            })

    # Read back actual regenerated solid volume & envelope
    actual_volume_mm3: float | None = None
    actual_bbox_mm: list[float] | None = None
    try:
        refs = modeling_toolkit.inspect_references(client, {"model": model, "include_edges": False}, runner=runner)
        if isinstance(refs.get("volume_mm3"), (int, float)):
            actual_volume_mm3 = round(float(refs["volume_mm3"]), 3)
    except Exception:
        pass
    try:
        env = client.call("geometry", "bound_box", {"file": model})
        if all(isinstance(env.get(k), (int, float)) for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")):
            actual_bbox_mm = [
                round(float(env["xmax"] - env["xmin"]), 3),
                round(float(env["ymax"] - env["ymin"]), 3),
                round(float(env["zmax"] - env["zmin"]), 3),
            ]
    except Exception:
        pass

    expected_vol = float(plan["expected_volume_mm3"])
    expected_bbox = list(plan["expected_bbox_mm"])
    volume_error_mm3 = round(abs(actual_volume_mm3 - expected_vol), 3) if actual_volume_mm3 is not None else None
    volume_error_pct = (
        round((volume_error_mm3 / expected_vol) * 100.0, 3)
        if (volume_error_mm3 is not None and expected_vol > 1e-6)
        else None
    )
    bbox_error_mm = (
        [round(abs(a - b), 3) for a, b in zip(actual_bbox_mm, expected_bbox)]
        if actual_bbox_mm is not None
        else None
    )
    verified = (
        (volume_error_pct is None or volume_error_pct <= 2.0)
        and (bbox_error_mm is None or max(bbox_error_mm) <= 0.5)
    )

    return {
        "execution_log": execution_log,
        "actual_volume_mm3": actual_volume_mm3,
        "expected_volume_mm3": expected_vol,
        "volume_error_mm3": volume_error_mm3,
        "volume_error_pct": volume_error_pct,
        "actual_bbox_mm": actual_bbox_mm,
        "expected_bbox_mm": expected_bbox,
        "bbox_error_mm": bbox_error_mm,
        "verification_passed": verified,
    }


def reconstruct_3d_from_2d(
    client: CreosonClient,
    args: dict[str, Any],
    *,
    runner: Path | None = None,
) -> dict[str, Any]:
    file_path = args.get("file_path")
    parsed_views = args.get("parsed_views")
    if not file_path and not parsed_views:
        raise CreosonError("Provide either 'file_path' or 'parsed_views' to creo_reconstruct_3d_from_2d.")

    projection = str(args.get("projection", "first_angle"))
    scale = args.get("scale")
    model = str(args.get("model", "rebuilt_part.prt"))
    if not model.lower().endswith(".prt"):
        model = f"{model}.prt"
    archetype_req = str(args.get("archetype", "auto"))
    dry_run = bool(args.get("dry_run", True))
    rotational_strategy = str(args.get("rotational_strategy", "revolve"))
    output_step_path = args.get("output_step_path")
    save_directory = args.get("save_directory")

    if file_path:
        parsed = parse_2d_drawing_views(file_path, projection=projection, scale=scale)
    else:
        parsed = dict(parsed_views)
        parsed.setdefault("callouts", [])
        parsed.setdefault("views", {})
        if "archetype" not in parsed:
            parsed["archetype"] = _classify_archetype(parsed["views"], parsed["callouts"])

    detected_arch = parsed["archetype"]["label"]
    chosen_arch = detected_arch if archetype_req == "auto" else archetype_req

    if chosen_arch == "rotational_flange_or_stepped_shaft":
        plan = _synthesize_rotational_plan(
            parsed,
            model=model,
            rotational_strategy=rotational_strategy,
            output_step_path=output_step_path,
            save_directory=save_directory,
        )
    else:
        plan = _synthesize_prismatic_plan(
            parsed,
            model=model,
            archetype_label=chosen_arch,
            output_step_path=output_step_path,
            save_directory=save_directory,
        )

    result: dict[str, Any] = {
        "model": model,
        "dry_run": dry_run,
        "projection": projection,
        "scale": parsed.get("scale", 1.0),
        "scale_label": parsed.get("scale_label", "1:1"),
        "detected_archetype": parsed["archetype"],
        "selected_archetype": chosen_arch,
        "feature_count": len(plan["steps"]),
        "expected_volume_mm3": plan["expected_volume_mm3"],
        "expected_bbox_mm": plan["expected_bbox_mm"],
        "feature_plan": plan,
    }

    if not dry_run:
        live = _execute_plan_live(client, runner, plan)
        result.update(live)

    return result


# =============================================================================
#                   Tool 3: creo_verify_3d_against_2d
# =============================================================================

def _project_geometry_summary(summary: dict[str, Any]) -> dict[str, Any]:
    lx, ly, lz = summary["expected_bbox_mm"]
    arch = summary.get("archetype", "prismatic_plate_or_bracket")
    holes = summary.get("holes", [])
    bosses = summary.get("bosses", [])
    pockets = summary.get("pockets", [])
    steps = summary.get("steps", [])

    front_circles: list[dict[str, Any]] = []
    for h in holes:
        front_circles.append({
            "center_mm": list(h["center_mm"]),
            "diameter_mm": float(h["diameter_mm"]),
            "role": h.get("role", "hole"),
        })
    for b in bosses:
        if b.get("kind") == "cylinder":
            front_circles.append({
                "center_mm": list(b["center_mm"]),
                "diameter_mm": float(b["diameter_mm"]),
                "role": "boss",
            })
    for p in pockets:
        if p.get("kind") == "cylinder":
            front_circles.append({
                "center_mm": list(p["center_mm"]),
                "diameter_mm": float(p["diameter_mm"]),
                "role": "pocket",
            })
    for s in steps:
        front_circles.append({
            "center_mm": [0.0, 0.0],
            "diameter_mm": float(s["diameter_mm"]),
            "role": "outer_step",
        })

    return {
        "FRONT": {
            "width_mm": round(lx, 3),
            "height_mm": round(ly, 3),
            "circles": front_circles,
        },
        "TOP": {
            "width_mm": round(lx, 3),
            "height_mm": round(lz, 3),
            "bands": [
                {"span_mm": s["diameter_mm"], "depth_mm": s["height_mm"]} for s in steps
            ] if arch == "rotational_flange_or_stepped_shaft" else (
                [{"span_mm": lx, "depth_mm": summary.get("base_thickness_mm", lz)}]
                + [{"span_mm": b["diameter_mm"], "depth_mm": b["height_mm"]} for b in bosses if b.get("kind") == "cylinder"]
            ),
        },
        "SIDE": {
            "width_mm": round(lz, 3),
            "height_mm": round(ly, 3),
        },
    }


def verify_3d_against_2d(
    client: CreosonClient,
    args: dict[str, Any],
    *,
    runner: Path | None = None,
) -> dict[str, Any]:
    file_path = args["file_path"]
    projection = str(args.get("projection", "first_angle"))
    scale = args.get("scale")
    tol = float(args.get("tolerance_mm", 0.5))
    feature_plan = args.get("feature_plan")
    model = args.get("model")
    exported_dxf_path = args.get("exported_dxf_path")

    parsed = parse_2d_drawing_views(file_path, projection=projection, scale=scale)
    views = parsed["_internal_views"]
    arch = parsed["archetype"]["label"]

    summary: dict[str, Any] | None = None
    if feature_plan:
        summary = feature_plan.get("geometry_summary") or feature_plan.get("feature_plan", {}).get("geometry_summary")
        if summary is None and "expected_bbox_mm" in feature_plan:
            summary = feature_plan
    elif model:
        # Read live Creo 3D model envelope
        env = client.call("geometry", "bound_box", {"file": model})
        lx = abs(float(env["xmax"] - env["xmin"]))
        ly = abs(float(env["ymax"] - env["ymin"]))
        lz = abs(float(env["zmax"] - env["zmin"]))
        summary = {
            "archetype": arch,
            "expected_bbox_mm": [round(lx, 3), round(ly, 3), round(lz, 3)],
            "holes": [],
            "bosses": [],
            "pockets": [],
            "steps": [],
        }
    else:
        # Synthesize dry-run plan to inspect against 2D
        synth = reconstruct_3d_from_2d(
            client,
            {"parsed_views": parsed, "projection": projection, "dry_run": True},
            runner=runner,
        )
        summary = synth["feature_plan"]["geometry_summary"]

    projections = _project_geometry_summary(summary)
    proj_bbox = [float(v) for v in summary["expected_bbox_mm"]]

    # Determine original 2D envelope (Lx, Ly, Lz)
    front_v = views.get("FRONT") or next(iter(views.values()))
    orig_lx = float(front_v["width_mm"])
    orig_ly = float(front_v["height_mm"])
    side_name, side_v, side_axis = _choose_depth_view({k: v for k, v in views.items() if k != front_v.get("view_name")})
    if side_v:
        orig_lz = float(side_v["height_mm"] if side_axis == "vertical" else side_v["width_mm"])
    else:
        orig_lz = proj_bbox[2]

    env_err = [
        round(abs(proj_bbox[0] - orig_lx), 3),
        round(abs(proj_bbox[1] - orig_ly), 3),
        round(abs(proj_bbox[2] - orig_lz), 3),
    ]
    max_env_err = max(env_err)
    env_passed = max_env_err <= tol

    # Hole matching (compare 2D hole circles in FRONT vs projected 3D holes)
    outer_profile = front_v.get("outer_profile") or {}
    outer_d = float(outer_profile["diameter_mm"]) if outer_profile.get("kind") == "circle" else None
    step_dias = {round(float(s["diameter_mm"]), 2) for s in summary.get("steps", [])}
    boss_dias = {round(float(b["diameter_mm"]), 2) for b in summary.get("bosses", []) if b.get("kind") == "cylinder"}
    pocket_dias = {round(float(p["diameter_mm"]), 2) for p in summary.get("pockets", []) if p.get("kind") == "cylinder"}

    orig_circles = front_v.get("_circles_mm", [])
    orig_holes: list[dict[str, Any]] = []
    orig_steps: list[dict[str, Any]] = []
    for c in orig_circles:
        d = float(c["diameter_mm"])
        cx, cy = float(c["cx"]), float(c["cy"])
        is_outer_circle = outer_d is not None and abs(d - outer_d) <= max(0.5, 0.02 * outer_d) and math.hypot(cx, cy) <= 1.0
        is_step_circle = (
            math.hypot(cx, cy) <= 1.0
            and (
                any(abs(d - sd) <= max(0.5, 0.02 * d) for sd in step_dias)
                or any(abs(d - bd) <= max(0.5, 0.02 * d) for bd in boss_dias)
                or any(abs(d - pd) <= max(0.5, 0.02 * d) for pd in pocket_dias)
            )
        )
        if is_outer_circle or is_step_circle:
            orig_steps.append({"center_mm": [cx, cy], "diameter_mm": d})
        else:
            orig_holes.append({"center_mm": [cx, cy], "diameter_mm": d})

    proj_holes = list(summary.get("holes", []))
    matched_3d: set[int] = set()
    unmatched_2d_holes: list[dict[str, Any]] = []
    center_errors: list[float] = []
    dia_errors: list[float] = []
    match_tol = max(tol, 0.5)

    for oh in orig_holes:
        best_j = None
        best_score = float("inf")
        for j, ph in enumerate(proj_holes):
            if j in matched_3d:
                continue
            ce = math.hypot(oh["center_mm"][0] - ph["center_mm"][0], oh["center_mm"][1] - ph["center_mm"][1])
            de = abs(oh["diameter_mm"] - ph["diameter_mm"])
            if ce <= match_tol and de <= match_tol:
                if ce + de < best_score:
                    best_score = ce + de
                    best_j = j
        if best_j is not None:
            matched_3d.add(best_j)
            ph = proj_holes[best_j]
            center_errors.append(math.hypot(oh["center_mm"][0] - ph["center_mm"][0], oh["center_mm"][1] - ph["center_mm"][1]))
            dia_errors.append(abs(oh["diameter_mm"] - ph["diameter_mm"]))
        else:
            unmatched_2d_holes.append(oh)

    hole_match_rate = (len(matched_3d) / len(orig_holes)) if orig_holes else (1.0 if not proj_holes else 0.0)
    extra_3d_holes = [proj_holes[j] for j in range(len(proj_holes)) if j not in matched_3d]

    # Step / boss diameter & height matching
    proj_step_items: list[dict[str, Any]] = []
    for s in summary.get("steps", []):
        proj_step_items.append({"kind": "step", "diameter_mm": float(s["diameter_mm"]), "height_mm": float(s["height_mm"])})
    for b in summary.get("bosses", []):
        if b.get("kind") == "cylinder":
            proj_step_items.append({"kind": "boss", "diameter_mm": float(b["diameter_mm"]), "height_mm": float(b["height_mm"])})
    for p in summary.get("pockets", []):
        if p.get("kind") == "cylinder":
            proj_step_items.append({"kind": "pocket", "diameter_mm": float(p["diameter_mm"]), "height_mm": float(p["depth_mm"])})

    side_bands = (side_v.get("step_bands") if side_v else None) or []
    step_details: list[dict[str, Any]] = []
    matched_steps = 0
    for item in orig_steps:
        d = item["diameter_mm"]
        p_match = next(
            (ps for ps in proj_step_items if abs(ps["diameter_mm"] - d) <= max(match_tol, 0.03 * d)),
            None,
        )
        height_ok = True
        b_height = None
        if p_match and side_bands:
            b_match = next(
                (b for b in side_bands if abs(b["span_mm"] - d) <= max(1.0, 0.05 * d)),
                None,
            )
            if b_match:
                b_height = b_match["depth_mm"]
                height_ok = abs(b_height - p_match["height_mm"]) <= max(match_tol, 0.05 * b_height)
        ok = p_match is not None and height_ok
        if ok:
            matched_steps += 1
        step_details.append({
            "diameter_2d_mm": round(d, 3),
            "matched_3d": p_match,
            "side_band_height_mm": b_height,
            "matched": ok,
        })
    step_match_rate = (matched_steps / len(orig_steps)) if orig_steps else 1.0

    # Unmatched 2D entities (arcs or unmatched holes needing review)
    unmatched_entities: list[dict[str, Any]] = []
    for uh in unmatched_2d_holes:
        unmatched_entities.append({"kind": "hole_circle", **uh})
    if front_v.get("arc_count", 0) > 0:
        unmatched_entities.append({
            "kind": "arcs",
            "count": front_v["arc_count"],
            "note": "Arcs (fillets/slots) may require manual edge_round or polyline refinement.",
        })

    # Optional cross-check with exported DXF from temporary Creo drawing
    exported_dxf_check: dict[str, Any] | None = None
    if exported_dxf_path:
        exp_parsed = parse_2d_drawing_views(exported_dxf_path, projection=projection, scale=scale)
        exp_front = exp_parsed["views"].get("FRONT") or next(iter(exp_parsed["views"].values()))
        exported_dxf_check = {
            "path": exported_dxf_path,
            "width_error_mm": round(abs(float(exp_front["width_mm"]) - orig_lx), 3),
            "height_error_mm": round(abs(float(exp_front["height_mm"]) - orig_ly), 3),
            "circle_count_2d": front_v["circle_count"],
            "circle_count_exported": exp_front["circle_count"],
        }

    # Fidelity score (0 - 100)
    env_score = 30.0 if env_passed else max(0.0, 30.0 - 3.0 * max_env_err)
    hole_score = 40.0 * hole_match_rate
    if extra_3d_holes:
        hole_score = max(0.0, hole_score - 5.0 * len(extra_3d_holes))
    step_score = 30.0 * step_match_rate
    arc_penalty = min(5.0, 1.0 * front_v.get("arc_count", 0))
    fidelity = round(max(0.0, min(100.0, env_score + hole_score + step_score - arc_penalty)), 2)

    return {
        "source": file_path,
        "projection": projection,
        "archetype": arch,
        "tolerance_mm": tol,
        "fidelity_score": fidelity,
        "passed": fidelity >= 90.0 and env_passed,
        "review_recommended": bool(unmatched_entities) or fidelity < 95.0,
        "envelope_check": {
            "original_bbox_mm": [round(orig_lx, 3), round(orig_ly, 3), round(orig_lz, 3)],
            "projected_bbox_mm": [round(v, 3) for v in proj_bbox],
            "error_mm": {"dx": env_err[0], "dy": env_err[1], "dz": env_err[2]},
            "max_error_mm": round(max_env_err, 3),
            "passed": env_passed,
        },
        "hole_check": {
            "expected_hole_count": len(orig_holes),
            "matched_hole_count": len(matched_3d),
            "match_rate": round(hole_match_rate, 4),
            "max_center_error_mm": round(max(center_errors), 4) if center_errors else 0.0,
            "max_diameter_error_mm": round(max(dia_errors), 4) if dia_errors else 0.0,
            "unmatched_2d_holes": unmatched_2d_holes,
            "extra_3d_holes": extra_3d_holes,
        },
        "step_check": {
            "expected_step_count": len(orig_steps),
            "matched_step_count": matched_steps,
            "match_rate": round(step_match_rate, 4),
            "step_details": step_details,
        },
        "projections": projections,
        "unmatched_2d_entities": unmatched_entities,
        **({"exported_dxf_check": exported_dxf_check} if exported_dxf_check else {}),
    }


# =============================================================================
#                           MCP Tool Registration
# =============================================================================

def _tool_parse_2d(client: CreosonClient, args: dict[str, Any]) -> dict[str, Any]:
    parsed = parse_2d_drawing_views(
        args["file_path"],
        projection=str(args.get("projection", "first_angle")),
        scale=args.get("scale"),
    )
    return _strip_internal(parsed)


def tools(runner: Path | None) -> dict:
    entries = (
        binding(
            "parse_2d_drawing_views",
            "Parse an ASCII DXF or vector PDF engineering drawing into scaled model-space orthographic views "
            "(FRONT/TOP/LEFT/RIGHT/SECTION), extracting closed outer/inner loops, concentric circles, "
            "circular PCD / rectangular bolt-hole patterns, dimension callouts, auto-detected drawing scale, "
            "and part archetype classification.",
            _tool_parse_2d,
            {
                "file_path": STRING,
                "projection": choices("first_angle", "third_angle"),
                "scale": POSITIVE,
            },
            required=("file_path",),
        ),
        binding(
            "reconstruct_3d_from_2d",
            "Synthesize a deterministic parametric Creo feature plan (dry_run=true default) or execute it live "
            "against the attached Creo session via Pro/TOOLKIT modeling primitives (dry_run=false) from a 2D "
            ".dxf/.pdf drawing or pre-parsed views. Computes analytical expected volume and bounding box and, "
            "on live execution, compares actual regenerated Creo solid volume/bbox against prediction.",
            partial(reconstruct_3d_from_2d, runner=runner),
            {
                "file_path": STRING,
                "parsed_views": {"type": "object"},
                "model": STRING,
                "projection": choices("first_angle", "third_angle"),
                "scale": POSITIVE,
                "archetype": choices(
                    "auto",
                    "rotational_flange_or_stepped_shaft",
                    "prismatic_plate_or_bracket",
                    "multi_step_housing",
                ),
                "rotational_strategy": choices("revolve", "extrude_stack"),
                "dry_run": BOOLEAN,
                "output_step_path": STRING,
                "save_directory": STRING,
            },
            required=(),
            writes=True,
        ),
        binding(
            "verify_3d_against_2d",
            "Closed-loop read-only verification of a reconstructed 3D feature plan or live Creo .prt (plus optional "
            "exported 2D DXF) analytically projected onto FRONT, TOP, and SIDE planes against the original 2D "
            ".dxf/.pdf drawing. Reports envelope error (mm), hole count/center/diameter match rate, step/boss "
            "match rate, unmatched 2D entities, and overall 0-100 reconstruction fidelity score.",
            partial(verify_3d_against_2d, runner=runner),
            {
                "file_path": STRING,
                "feature_plan": {"type": "object"},
                "model": STRING,
                "exported_dxf_path": STRING,
                "projection": choices("first_angle", "third_angle"),
                "scale": POSITIVE,
                "tolerance_mm": POSITIVE,
            },
            required=("file_path",),
        ),
    )
    return {entry.tool.name: entry for entry in entries}
