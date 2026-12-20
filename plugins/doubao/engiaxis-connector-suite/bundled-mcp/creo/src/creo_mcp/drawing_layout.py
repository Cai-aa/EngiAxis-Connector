"""Standard GB/T, ISO, and ANSI drawing sheet sizing, scaling, and collision-free layout solver."""

from __future__ import annotations

from dataclasses import dataclass
from math import isclose, isfinite
from typing import Iterable, Mapping, Sequence

# GB/T 14689 & ISO 216 landscape sheet sizes (width x height in mm) + ANSI sizes (in mm)
SHEET_SPECS_MM: dict[str, dict[str, float]] = {
    "A4": {"width": 297.0, "height": 210.0, "left": 25.0, "right": 5.0, "top": 5.0, "bottom": 5.0, "tb_w": 180.0, "tb_h": 40.0},
    "A3": {"width": 420.0, "height": 297.0, "left": 25.0, "right": 5.0, "top": 5.0, "bottom": 5.0, "tb_w": 180.0, "tb_h": 56.0},
    "A2": {"width": 594.0, "height": 420.0, "left": 25.0, "right": 10.0, "top": 10.0, "bottom": 10.0, "tb_w": 180.0, "tb_h": 56.0},
    "A1": {"width": 841.0, "height": 594.0, "left": 25.0, "right": 10.0, "top": 10.0, "bottom": 10.0, "tb_w": 180.0, "tb_h": 56.0},
    "A0": {"width": 1189.0, "height": 841.0, "left": 25.0, "right": 10.0, "top": 10.0, "bottom": 10.0, "tb_w": 180.0, "tb_h": 56.0},
    "ANSI_A": {"width": 279.4, "height": 215.9, "left": 15.0, "right": 10.0, "top": 10.0, "bottom": 10.0, "tb_w": 140.0, "tb_h": 38.0},
    "ANSI_B": {"width": 431.8, "height": 279.4, "left": 15.0, "right": 10.0, "top": 10.0, "bottom": 10.0, "tb_w": 160.0, "tb_h": 45.0},
    "ANSI_C": {"width": 558.8, "height": 431.8, "left": 15.0, "right": 12.0, "top": 12.0, "bottom": 12.0, "tb_w": 180.0, "tb_h": 52.0},
    "ANSI_D": {"width": 863.6, "height": 558.8, "left": 15.0, "right": 12.0, "top": 12.0, "bottom": 12.0, "tb_w": 180.0, "tb_h": 56.0},
}

# GB/T 14690 / ISO 5455 standard drawing scales (sorted largest -> smallest)
GB_STANDARD_SCALES: tuple[float, ...] = (
    5.0,
    2.0,
    1.0,
    1.0 / 1.5,
    0.5,
    1.0 / 2.5,
    0.2,
    0.1,
    0.05,
    0.02,
    0.01,
)

SHEET_ORDER_METRIC: tuple[str, ...] = ("A4", "A3", "A2", "A1", "A0")
SHEET_ORDER_ANSI: tuple[str, ...] = ("ANSI_A", "ANSI_B", "ANSI_C", "ANSI_D")

STANDARD_PROJECTION_DEFAULT: dict[str, str] = {
    "GB": "first_angle",
    "ISO": "first_angle",
    "ANSI": "third_angle",
}


@dataclass(frozen=True)
class Rect:
    xmin: float
    ymin: float
    xmax: float
    ymax: float

    @property
    def width(self) -> float:
        return max(0.0, self.xmax - self.xmin)

    @property
    def height(self) -> float:
        return max(0.0, self.ymax - self.ymin)

    @property
    def cx(self) -> float:
        return 0.5 * (self.xmin + self.xmax)

    @property
    def cy(self) -> float:
        return 0.5 * (self.ymin + self.ymax)

    def inflated(self, margin: float) -> "Rect":
        return Rect(self.xmin - margin, self.ymin - margin, self.xmax + margin, self.ymax + margin)

    def intersects(self, other: "Rect") -> bool:
        return (
            self.xmin < other.xmax
            and self.xmax > other.xmin
            and self.ymin < other.ymax
            and self.ymax > other.ymin
        )

    def overlap_area(self, other: "Rect") -> float:
        dx = min(self.xmax, other.xmax) - max(self.xmin, other.xmin)
        dy = min(self.ymax, other.ymax) - max(self.ymin, other.ymin)
        return max(0.0, dx) * max(0.0, dy)

    def to_dict(self) -> dict[str, float]:
        return {
            "xmin": round(self.xmin, 3),
            "ymin": round(self.ymin, 3),
            "xmax": round(self.xmax, 3),
            "ymax": round(self.ymax, 3),
        }


def normalize_standard(standard: str | None) -> str:
    text = (standard or "GB").strip().upper()
    if text in ("GB", "GB/T", "GBT", "CN"):
        return "GB"
    if text in ("ISO", "DIN", "METRIC"):
        return "ISO"
    if text in ("ANSI", "ASME", "US"):
        return "ANSI"
    return "GB"


def default_projection(standard: str | None, override: str | None = None) -> str:
    if override and override.strip().lower() in ("first_angle", "third_angle"):
        return override.strip().lower()
    return STANDARD_PROJECTION_DEFAULT[normalize_standard(standard)]


def format_scale_label(scale: float) -> str:
    if not isfinite(scale) or scale <= 0:
        return "1:1"
    if isclose(scale, 1.0, rel_tol=1e-3):
        return "1:1"
    if scale > 1.0:
        rounded = round(scale, 2)
        return f"{int(rounded) if isclose(rounded, int(rounded)) else rounded}:1"
    inv = 1.0 / scale
    rounded = round(inv, 2)
    return f"1:{int(rounded) if isclose(rounded, int(rounded)) else rounded}"


def is_standard_scale(scale: float, *, rel_tol: float = 0.02) -> bool:
    if not isfinite(scale) or scale <= 0:
        return False
    return any(isclose(scale, std, rel_tol=rel_tol) for std in GB_STANDARD_SCALES)


def nearest_standard_scale(scale: float) -> float:
    if not isfinite(scale) or scale <= 0:
        return 1.0
    for std in GB_STANDARD_SCALES:
        if std <= scale * 1.01:
            return std
    return GB_STANDARD_SCALES[-1]


def parse_sheet_name(size_value: str | Mapping[str, object] | None, width_mm: float | None = None) -> str:
    if isinstance(size_value, str):
        token = size_value.strip().upper().replace("-", "_").replace(" ", "_")
        for key in SHEET_SPECS_MM:
            if token == key or token.startswith(f"{key}_") or token == key.replace("ANSI_", ""):
                return key
    if width_mm and isfinite(width_mm) and width_mm > 10:
        # Handle inch-based drawing sheets transparently
        w_mm = width_mm * 25.4 if width_mm < 60.0 else width_mm
        best = min(SHEET_SPECS_MM.items(), key=lambda item: abs(item[1]["width"] - w_mm))
        return best[0]
    return "A3"


def drawable_region(
    sheet_size: str,
    *,
    is_assembly: bool = False,
    has_notes: bool = True,
    sheet_width: float | None = None,
    sheet_height: float | None = None,
) -> dict[str, Rect]:
    spec = SHEET_SPECS_MM.get(sheet_size, SHEET_SPECS_MM["A3"])
    w = float(sheet_width) if sheet_width and sheet_width > 50 else spec["width"]
    h = float(sheet_height) if sheet_height and sheet_height > 50 else spec["height"]
    left = spec["left"]
    right = spec["right"]
    top = spec["top"]
    bottom = spec["bottom"]
    tb_w = min(spec["tb_w"], w * 0.55)
    tb_h = min(spec["tb_h"], h * 0.25)

    sheet_rect = Rect(0.0, 0.0, w, h)
    border_rect = Rect(left, bottom, w - right, h - top)
    title_block = Rect(border_rect.xmax - tb_w, border_rect.ymin, border_rect.xmax, border_rect.ymin + tb_h)

    bom_h = min(90.0, max(45.0, border_rect.height * 0.28)) if is_assembly else 0.0
    bom_rect = Rect(
        title_block.xmin,
        title_block.ymax + 2.0,
        title_block.xmax,
        title_block.ymax + 2.0 + bom_h,
    ) if is_assembly else Rect(title_block.xmin, title_block.ymax, title_block.xmax, title_block.ymax)

    notes_h = 44.0 if has_notes else 0.0
    notes_rect = Rect(
        border_rect.xmin + 6.0,
        border_rect.ymin + 6.0,
        max(border_rect.xmin + 100.0, title_block.xmin - 12.0),
        border_rect.ymin + 6.0 + notes_h,
    )

    # Primary view canvas avoids title block / BOM on the lower-right and notes strip on the lower-left
    safe_views = Rect(
        border_rect.xmin + 12.0,
        max(title_block.ymax, notes_rect.ymax) + 12.0,
        border_rect.xmax - 12.0,
        border_rect.ymax - 12.0,
    )
    return {
        "sheet": sheet_rect,
        "border": border_rect,
        "title_block": title_block,
        "bom": bom_rect,
        "notes": notes_rect,
        "views_canvas": safe_views,
    }


def plan_drawing_layout(
    bbox_mm: Sequence[float],
    *,
    standard: str = "GB",
    projection: str | None = None,
    sheet_size: str | None = None,
    scale: float | None = None,
    is_assembly: bool = False,
    include_iso: bool = True,
    include_section: bool = False,
    include_detail: bool = False,
    has_notes: bool = True,
    view_gap_mm: float = 34.0,
) -> dict[str, object]:
    """Compute optimal sheet size, GB/ISO standard scale, and collision-free view coordinates."""
    if len(bbox_mm) != 3 or any(not isfinite(v) or v <= 0 for v in bbox_mm):
        lx, ly, lz = 100.0, 80.0, 50.0
    else:
        lx, ly, lz = float(bbox_mm[0]), float(bbox_mm[1]), float(bbox_mm[2])

    std = normalize_standard(standard)
    proj = default_projection(std, projection)

    # When include_section=True, the A-A full section replaces the right-side standard side view
    # (standard GB/T engineering practice: Front + Top below + A-A Section on right + ISO top-right)
    raw_w = (lx + lz + (lx * 0.42 if include_iso else 0.0)) * 1.12
    raw_h = (ly + lz) * 1.12

    candidates = (sheet_size.upper(),) if sheet_size and sheet_size.upper() in SHEET_SPECS_MM else (
        SHEET_ORDER_ANSI if std == "ANSI" else SHEET_ORDER_METRIC
    )
    # Prefer A3 for assembly drawings or larger parts unless explicitly forced to A4
    if not sheet_size and (is_assembly or include_section or max(lx, ly, lz) >= 100.0) and std != "ANSI":
        candidates = ("A3", "A2", "A1", "A0")

    chosen_sheet = candidates[0]
    chosen_scale = scale if (scale and isfinite(scale) and scale > 0) else 1.0
    best_score = -1.0

    for cand in candidates:
        regions = drawable_region(cand, is_assembly=is_assembly, has_notes=has_notes)
        canvas = regions["views_canvas"]
        avail_w = max(40.0, canvas.width - view_gap_mm * 1.4)
        avail_h = max(40.0, canvas.height - view_gap_mm * 1.1)
        max_fit_scale = min(avail_w / max(raw_w, 1e-3), avail_h / max(raw_h, 1e-3))

        cand_scale = scale if (scale and isfinite(scale) and scale > 0) else nearest_standard_scale(max_fit_scale * 0.92)
        occ_w = (raw_w * cand_scale) / max(avail_w, 1.0)
        occ_h = (raw_h * cand_scale) / max(avail_h, 1.0)
        occupancy = max(occ_w, occ_h)

        if occupancy <= 0.92:
            readability = 1.0 - min(0.8, abs(occupancy - 0.68))
            size_bonus = 0.08 if cand in ("A3", "A4", "ANSI_B") else 0.0
            score = readability + size_bonus
            if score > best_score:
                best_score = score
                chosen_sheet = cand
                chosen_scale = cand_scale
        elif best_score < 0:
            chosen_sheet = cand
            chosen_scale = nearest_standard_scale(max_fit_scale * 0.85)

    regions = drawable_region(chosen_sheet, is_assembly=is_assembly, has_notes=has_notes)
    canvas = regions["views_canvas"]
    border = regions["border"]
    title_block = regions["title_block"]
    bom_rect = regions["bom"]
    notes_rect = regions["notes"]

    fw, fh = lx * chosen_scale, ly * chosen_scale
    tw, th = lx * chosen_scale, lz * chosen_scale
    sw, sh = lz * chosen_scale, ly * chosen_scale

    # Spread Front, Side/Section, and ISO evenly across the full sheet width (centered golden layout)
    usable_left = canvas.xmin + 18.0
    usable_right = canvas.xmax - 12.0
    iso_scale = nearest_standard_scale(chosen_scale * 0.75) if include_iso else chosen_scale
    iso_w = max(lx, ly) * iso_scale if include_iso else 0.0
    iso_h = max(ly, lz) * iso_scale if include_iso else 0.0

    # Distribute horizontal gaps cleanly across FRONT, SIDE/SEC_AA, and optional ISO
    total_row_w = fw + sw + (iso_w if include_iso else 0.0)
    n_gaps = 2 if include_iso else 1
    free_x = max(32.0 * n_gaps, (usable_right - usable_left) - total_row_w)
    gap_x = min(62.0, max(36.0, free_x / (n_gaps + 0.6)))
    col0_x = usable_left + fw * 0.5 + min(14.0, free_x * 0.12)
    col1_x = col0_x + fw * 0.5 + gap_x + sw * 0.5

    if proj == "first_angle":
        front_y = canvas.ymax - fh * 0.5 - 12.0
        top_y = front_y - fh * 0.5 - max(view_gap_mm, 34.0) - th * 0.5
        if top_y - th * 0.5 < canvas.ymin + 4.0:
            shift = (canvas.ymin + 4.0) - (top_y - th * 0.5)
            top_y += shift
            front_y = min(canvas.ymax - fh * 0.5 - 4.0, front_y + shift * 0.6)
        side_name = "LEFT"
        side_model_view = "LEFT"
    else:
        top_y = canvas.ymax - th * 0.5 - 12.0
        front_y = top_y - th * 0.5 - max(view_gap_mm, 34.0) - fh * 0.5
        if front_y - fh * 0.5 < canvas.ymin + 4.0:
            shift = (canvas.ymin + 4.0) - (front_y - fh * 0.5)
            front_y += shift
            top_y = min(canvas.ymax - th * 0.5 - 4.0, top_y + shift * 0.6)
        side_name = "RIGHT"
        side_model_view = "RIGHT"

    views: dict[str, dict[str, object]] = {
        "FRONT": {
            "name": "FRONT",
            "kind": "general",
            "model_view": "FRONT",
            "position": [round(col0_x, 2), round(front_y, 2)],
            "estimated_size": [round(fw, 2), round(fh, 2)],
            "scale": chosen_scale,
        },
        "TOP": {
            "name": "TOP",
            "kind": "projected",
            "parent": "FRONT",
            "model_view": "TOP",
            "position": [round(col0_x, 2), round(top_y, 2)],
            "estimated_size": [round(tw, 2), round(th, 2)],
            "scale": chosen_scale,
        },
    }

    if include_section:
        views["SEC_AA"] = {
            "name": "SEC_AA",
            "kind": "section",
            "parent": "FRONT",
            "section_name": "A",
            "position": [round(col1_x, 2), round(front_y, 2)],
            "estimated_size": [round(sw, 2), round(sh, 2)],
            "scale": chosen_scale,
        }
    else:
        views[side_name] = {
            "name": side_name,
            "kind": "projected",
            "parent": "FRONT",
            "model_view": side_model_view,
            "position": [round(col1_x, 2), round(front_y, 2)],
            "estimated_size": [round(sw, 2), round(sh, 2)],
            "scale": chosen_scale,
        }

    if include_iso:
        iso_x = min(usable_right - iso_w * 0.5, col1_x + sw * 0.5 + gap_x + iso_w * 0.5)
        iso_y = canvas.ymax - iso_h * 0.5 - 14.0
        views["ISO"] = {
            "name": "ISO",
            "kind": "general",
            "model_view": "ISOMETRIC",
            "position": [round(iso_x, 2), round(iso_y, 2)],
            "estimated_size": [round(iso_w, 2), round(iso_h, 2)],
            "scale": iso_scale,
        }

    if include_detail:
        det_scale = nearest_standard_scale(chosen_scale * 2.0)
        det_x = min(canvas.xmax - 45.0, col1_x + 15.0)
        det_y = max(bom_rect.ymax + 34.0, top_y)
        views["DETAIL_B"] = {
            "name": "DETAIL_B",
            "kind": "detail",
            "parent": "SEC_AA" if include_section else "FRONT",
            "position": [round(det_x, 2), round(det_y, 2)],
            "scale": det_scale,
        }

    return {
        "standard": std,
        "projection": proj,
        "sheet_size": chosen_sheet,
        "sheet_dimensions_mm": [round(regions["sheet"].width, 2), round(regions["sheet"].height, 2)],
        "scale": chosen_scale,
        "scale_label": format_scale_label(chosen_scale),
        "views": views,
        "anchors": {
            "notes_origin": [round(notes_rect.xmin + 2.0, 2), round(notes_rect.ymax - 4.0, 2)],
            "bom_origin": [round(bom_rect.xmin, 2), round(bom_rect.ymax, 2)],
            "title_block": title_block.to_dict(),
            "border": border.to_dict(),
        },
    }


def _rect_from_bounds(bounds: Mapping[str, object] | None) -> Rect | None:
    if not isinstance(bounds, Mapping):
        return None
    try:
        xmin = float(bounds["xmin"])
        ymin = float(bounds["ymin"])
        xmax = float(bounds["xmax"])
        ymax = float(bounds["ymax"])
    except (KeyError, TypeError, ValueError):
        return None
    if not all(isfinite(v) for v in (xmin, ymin, xmax, ymax)):
        return None
    return Rect(min(xmin, xmax), min(ymin, ymax), max(xmin, xmax), max(ymin, ymax))


def audit_view_layout(
    views: Iterable[Mapping[str, object]],
    *,
    sheet_size: str = "A3",
    sheet_width: float | None = None,
    sheet_height: float | None = None,
    is_assembly: bool = False,
    min_clearance_mm: float = 8.0,
) -> dict[str, object]:
    """Check view-to-view overlaps, tight clearance, border overflow, and title-block collisions."""
    regions = drawable_region(
        sheet_size, is_assembly=is_assembly, sheet_width=sheet_width, sheet_height=sheet_height
    )
    border = regions["border"]
    title_block = regions["title_block"]

    parsed: list[tuple[str, int, Rect]] = []
    for entry in views:
        name = str(entry.get("name") or "")
        sheet = int(entry.get("sheet") or 1)
        rect = _rect_from_bounds(entry.get("bounds") if isinstance(entry.get("bounds"), Mapping) else entry)
        if name and rect is not None:
            parsed.append((name, sheet, rect))

    overlaps: list[dict[str, object]] = []
    tight_pairs: list[dict[str, object]] = []
    out_of_bounds: list[dict[str, object]] = []
    title_block_hits: list[dict[str, object]] = []

    for idx, (name_a, sheet_a, rect_a) in enumerate(parsed):
        if (
            rect_a.xmin < border.xmin - 1.0
            or rect_a.ymin < border.ymin - 1.0
            or rect_a.xmax > border.xmax + 1.0
            or rect_a.ymax > border.ymax + 1.0
        ):
            out_of_bounds.append({"view": name_a, "sheet": sheet_a, "bounds": rect_a.to_dict()})
        if rect_a.intersects(title_block):
            title_block_hits.append({
                "view": name_a,
                "sheet": sheet_a,
                "overlap_area_mm2": round(rect_a.overlap_area(title_block), 2),
            })
        for name_b, sheet_b, rect_b in parsed[idx + 1:]:
            if sheet_a != sheet_b:
                continue
            if rect_a.intersects(rect_b):
                overlaps.append({
                    "view_a": name_a,
                    "view_b": name_b,
                    "sheet": sheet_a,
                    "overlap_area_mm2": round(rect_a.overlap_area(rect_b), 2),
                })
            elif rect_a.inflated(min_clearance_mm * 0.5).intersects(rect_b.inflated(min_clearance_mm * 0.5)):
                tight_pairs.append({
                    "view_a": name_a,
                    "view_b": name_b,
                    "sheet": sheet_a,
                    "min_clearance_mm": min_clearance_mm,
                })

    collision_free = not overlaps and not out_of_bounds and not title_block_hits
    return {
        "collision_free": collision_free,
        "view_count": len(parsed),
        "overlap_count": len(overlaps),
        "overlaps": overlaps,
        "tight_clearance_pairs": tight_pairs,
        "out_of_bounds_views": out_of_bounds,
        "title_block_collisions": title_block_hits,
        "border": border.to_dict(),
        "title_block": title_block.to_dict(),
    }


def compute_collision_fixes(
    views: Iterable[Mapping[str, object]],
    *,
    sheet_size: str = "A3",
    sheet_width: float | None = None,
    sheet_height: float | None = None,
    is_assembly: bool = False,
    padding_mm: float = 16.0,
) -> list[dict[str, object]]:
    """Compute target [x, y] moves to pull colliding or out-of-bounds views into safe zones."""
    regions = drawable_region(
        sheet_size, is_assembly=is_assembly, sheet_width=sheet_width, sheet_height=sheet_height
    )
    border = regions["border"]
    title_block = regions["title_block"]

    items: list[dict[str, object]] = []
    for entry in views:
        name = str(entry.get("name") or "")
        rect = _rect_from_bounds(entry.get("bounds") if isinstance(entry.get("bounds"), Mapping) else entry)
        if name and rect is not None:
            items.append({"name": name, "rect": rect, "dx": 0.0, "dy": 0.0})

    # Push views inside border and above title block first
    for item in items:
        r: Rect = item["rect"]  # type: ignore[assignment]
        dx = 0.0
        dy = 0.0
        if r.xmin < border.xmin + 6.0:
            dx += (border.xmin + 6.0) - r.xmin
        elif r.xmax > border.xmax - 6.0:
            dx -= r.xmax - (border.xmax - 6.0)
        if r.ymin < border.ymin + 6.0:
            dy += (border.ymin + 6.0) - r.ymin
        elif r.ymax > border.ymax - 6.0:
            dy -= r.ymax - (border.ymax - 6.0)
        shifted = Rect(r.xmin + dx, r.ymin + dy, r.xmax + dx, r.ymax + dy)
        if shifted.intersects(title_block):
            dy += (title_block.ymax + 10.0) - shifted.ymin
        item["dx"] = dx
        item["dy"] = dy
        item["rect"] = Rect(r.xmin + dx, r.ymin + dy, r.xmax + dx, r.ymax + dy)

    # Separate overlapping pairs along minimum translation axis
    for _ in range(4):
        changed = False
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                ra: Rect = items[i]["rect"]  # type: ignore[assignment]
                rb: Rect = items[j]["rect"]  # type: ignore[assignment]
                if not ra.inflated(padding_mm * 0.5).intersects(rb.inflated(padding_mm * 0.5)):
                    continue
                overlap_x = min(ra.xmax, rb.xmax) - max(ra.xmin, rb.xmin) + padding_mm
                overlap_y = min(ra.ymax, rb.ymax) - max(ra.ymin, rb.ymin) + padding_mm
                if overlap_x <= overlap_y:
                    step = overlap_x * 0.55
                    sign = 1.0 if rb.cx >= ra.cx else -1.0
                    items[j]["dx"] = float(items[j]["dx"]) + sign * step
                    items[j]["rect"] = Rect(rb.xmin + sign * step, rb.ymin, rb.xmax + sign * step, rb.ymax)
                else:
                    step = overlap_y * 0.55
                    sign = 1.0 if rb.cy >= ra.cy else -1.0
                    items[j]["dy"] = float(items[j]["dy"]) + sign * step
                    items[j]["rect"] = Rect(rb.xmin, rb.ymin + sign * step, rb.xmax, rb.ymax + sign * step)
                changed = True
        if not changed:
            break

    moves: list[dict[str, object]] = []
    for item in items:
        dx = float(item["dx"])
        dy = float(item["dy"])
        if abs(dx) > 0.5 or abs(dy) > 0.5:
            r = item["rect"]
            assert isinstance(r, Rect)
            moves.append({
                "view": item["name"],
                "target_center": [round(r.cx, 2), round(r.cy, 2)],
                "delta": [round(dx, 2), round(dy, 2)],
            })
    return moves
