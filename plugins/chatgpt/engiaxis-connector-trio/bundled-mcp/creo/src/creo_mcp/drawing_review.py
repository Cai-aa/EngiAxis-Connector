"""Three-layer Creo drawing query, vector/PDF inspection, rules-based audit, and safe auto-fix engine."""

from __future__ import annotations

import re
from functools import partial
from math import isclose, isfinite
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import drawing_layout, drawing_orchestrator, drawing_toolkit, drawing_workflows, operations
from .catalog import BOOLEAN, DRAWING, NUMBER, POSITIVE, STRING, binding, choices
from .creoson import CreosonClient, CreosonError
from .skeleton_tools import helper_protocol

# GD&T types that require at least one datum reference per GB/T 1182 / ISO 1101 / ASME Y14.5
GDT_TYPES_REQUIRING_DATUM = {
    "angularity",
    "perpendicularity",
    "parallelism",
    "position",
    "concentricity",
    "symmetry",
    "circular_runout",
    "total_runout",
}

TITLE_BLOCK_REQUIRED_KEYS: tuple[tuple[str, str], ...] = (
    ("DRAWING_NO", "图号 / Drawing No."),
    ("PART_NAME", "名称 / Part Name"),
    ("MATERIAL", "材料 / Material"),
    ("SCALE", "比例 / Scale"),
    ("MASS", "质量 / Mass"),
)

FIT_REGEX = re.compile(r"\b([A-Za-z]{1,2}\d{1,2}(?:/[A-Za-z]{1,2}\d{1,2})?)\b")
ROUGHNESS_REGEX = re.compile(r"\bR[az]\s*([0-9]+(?:\.[0-9]+)?)\b", re.IGNORECASE)
PLUS_MINUS_REGEX = re.compile(r"(?:±|\+/-)\s*([0-9]+(?:\.[0-9]+)?)")
DIM_VALUE_REGEX = re.compile(r"(?:[ØΦRMC]|SR)?\s*([0-9]+(?:\.[0-9]+)?)")


# =============================================================================
#                   Built-in Pure-Python DXF Vector Parser
# =============================================================================

def _clean_dxf_text(raw: str) -> str:
    text = raw.replace("\\P", "\n").replace("\\~", " ")
    text = re.sub(r"%%[cC]", "Ø", text)
    text = re.sub(r"%%[pP]", "±", text)
    text = re.sub(r"%%[dD]", "°", text)
    text = re.sub(r"\\[A-Za-z][^;]*;", "", text)
    text = text.replace("{", "").replace("}", "")
    return text.strip()


def parse_dxf_file(path: Path) -> dict[str, Any]:
    """Parse ASCII DXF ENTITIES section with zero third-party dependencies."""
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

    texts: list[dict[str, Any]] = []
    dimensions: list[dict[str, Any]] = []
    segments: list[tuple[float, float, float, float, str]] = []
    layers: set[str] = set()

    in_entities = False
    i = 0
    n = len(pairs)
    while i < n:
        code, val = pairs[i]
        if code == 0 and val == "SECTION" and i + 1 < n and pairs[i + 1] == (2, "ENTITIES"):
            in_entities = True
            i += 2
            continue
        if in_entities and code == 0 and val == "ENDSEC":
            break
        if not in_entities:
            i += 1
            continue

        if code == 0:
            etype = val.upper()
            i += 1
            props: dict[int, list[str]] = {}
            while i < n and pairs[i][0] != 0:
                c, v = pairs[i]
                props.setdefault(c, []).append(v)
                i += 1

            layer = (props.get(8) or ["0"])[0]
            layers.add(layer)

            def _f(group: int, default: float = 0.0) -> float:
                vals = props.get(group)
                if not vals:
                    return default
                try:
                    return float(vals[0])
                except ValueError:
                    return default

            if etype in ("TEXT", "MTEXT"):
                parts = props.get(3, []) + props.get(1, [])
                cleaned = _clean_dxf_text("".join(parts))
                if cleaned:
                    x, y = _f(10), _f(20)
                    height = max(0.5, _f(40, 3.5))
                    width = max(height * 0.7 * len(cleaned.splitlines()[0]), height)
                    line_count = max(1, len(cleaned.splitlines()))
                    texts.append({
                        "entity": etype,
                        "layer": layer,
                        "text": cleaned,
                        "height": round(height, 3),
                        "location": [round(x, 3), round(y, 3)],
                        "bbox": {
                            "xmin": round(x, 3),
                            "ymin": round(y, 3),
                            "xmax": round(x + width, 3),
                            "ymax": round(y + height * 1.25 * line_count, 3),
                        },
                    })
            elif etype == "DIMENSION":
                val_num = _f(42, float("nan"))
                override = _clean_dxf_text("".join(props.get(1, [])))
                x, y = _f(11, _f(10)), _f(21, _f(20))
                entry: dict[str, Any] = {
                    "layer": layer,
                    "text": override,
                    "location": [round(x, 3), round(y, 3)],
                }
                if isfinite(val_num):
                    entry["value"] = round(val_num, 4)
                dimensions.append(entry)
                if override:
                    texts.append({
                        "entity": "DIMENSION",
                        "layer": layer,
                        "text": override,
                        "height": 3.5,
                        "location": [round(x, 3), round(y, 3)],
                        "bbox": {"xmin": round(x - 6, 3), "ymin": round(y - 2, 3), "xmax": round(x + 6, 3), "ymax": round(y + 2, 3)},
                    })
            elif etype == "LINE":
                segments.append((_f(10), _f(20), _f(11), _f(21), layer))
            elif etype == "LWPOLYLINE":
                xs = [float(v) for v in props.get(10, []) if _is_float(v)]
                ys = [float(v) for v in props.get(20, []) if _is_float(v)]
                for k in range(min(len(xs), len(ys)) - 1):
                    segments.append((xs[k], ys[k], xs[k + 1], ys[k + 1], layer))
            continue
        i += 1

    return {
        "source": str(path),
        "format": "DXF",
        "layers": sorted(layers),
        "texts": texts,
        "dimensions": dimensions,
        "segment_count": len(segments),
        "segments": segments,
    }


def _is_float(raw: str) -> bool:
    try:
        float(raw)
        return True
    except ValueError:
        return False


# =============================================================================
#                   Optional PyMuPDF PDF Vector Parser & Renderer
# =============================================================================

def parse_pdf_file(path: Path) -> dict[str, Any] | None:
    """Extract PDF text blocks with exact mm coordinates when PyMuPDF is installed."""
    try:
        import pymupdf as fitz  # type: ignore[import-not-found]
    except Exception:
        try:
            import fitz  # type: ignore[import-not-found]
        except Exception:
            return None

    pt_to_mm = 25.4 / 72.0
    doc = fitz.open(str(path))
    texts: list[dict[str, Any]] = []
    segments: list[tuple[float, float, float, float, str]] = []
    pages: list[dict[str, Any]] = []
    try:
        for pno, page in enumerate(doc, start=1):
            rect = page.rect
            w_mm = round(rect.width * pt_to_mm, 2)
            h_mm = round(rect.height * pt_to_mm, 2)
            pages.append({"page": pno, "width_mm": w_mm, "height_mm": h_mm})
            page_dict = page.get_text("dict")
            for block in page_dict.get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        txt = str(span.get("text") or "").strip()
                        if not txt:
                            continue
                        x0, y0, x1, y1 = span["bbox"]
                        # Convert PDF top-left origin to bottom-left mm coordinates
                        xmin = round(x0 * pt_to_mm, 3)
                        xmax = round(x1 * pt_to_mm, 3)
                        ymin = round((rect.height - y1) * pt_to_mm, 3)
                        ymax = round((rect.height - y0) * pt_to_mm, 3)
                        texts.append({
                            "entity": "PDF_TEXT",
                            "page": pno,
                            "text": txt,
                            "height": round(float(span.get("size", 10.0)) * pt_to_mm, 3),
                            "location": [xmin, ymin],
                            "bbox": {"xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax},
                        })
            for drw in page.get_drawings():
                for item in drw.get("items", []):
                    if item and item[0] == "l":
                        p1, p2 = item[1], item[2]
                        segments.append((
                            p1.x * pt_to_mm,
                            (rect.height - p1.y) * pt_to_mm,
                            p2.x * pt_to_mm,
                            (rect.height - p2.y) * pt_to_mm,
                            "PDF_VECTOR",
                        ))
    finally:
        doc.close()

    return {
        "source": str(path),
        "format": "PDF",
        "pages": pages,
        "texts": texts,
        "dimensions": [],
        "segment_count": len(segments),
        "segments": segments,
    }


def render_annotated_review_png(
    pdf_path: Path,
    findings: list[dict[str, Any]],
    output_dir: Path,
    *,
    views: list[dict[str, Any]] | None = None,
    dpi: int = 200,
) -> dict[str, Any]:
    """Render overview PNG with red/amber review boxes plus per-view ROI crops when fitz+PIL exist."""
    try:
        try:
            import pymupdf as fitz  # type: ignore[import-not-found]
        except Exception:
            import fitz  # type: ignore[import-not-found]
        from PIL import Image, ImageDraw  # type: ignore[import-not-found]
    except Exception:
        return {}

    output_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf_path))
    artifacts: dict[str, Any] = {"roi_crops": []}
    try:
        if len(doc) == 0:
            return {}
        page = doc[0]
        scale = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        w_mm = page.rect.width * (25.4 / 72.0)
        h_mm = page.rect.height * (25.4 / 72.0)
        px_per_mm_x = pix.width / max(w_mm, 1.0)
        px_per_mm_y = pix.height / max(h_mm, 1.0)

        annotated = img.copy()
        draw = ImageDraw.Draw(annotated)
        for item in findings:
            bbox = item.get("bbox_mm")
            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                continue
            xmin, ymin, xmax, ymax = [float(v) for v in bbox]
            x0 = max(0, int(xmin * px_per_mm_x))
            x1 = min(pix.width - 1, int(xmax * px_per_mm_x))
            y0 = max(0, int((h_mm - ymax) * px_per_mm_y))
            y1 = min(pix.height - 1, int((h_mm - ymin) * px_per_mm_y))
            color = (220, 38, 38) if item.get("severity") == "error" else (217, 119, 6)
            draw.rectangle([x0, y0, x1, y1], outline=color, width=4)
            draw.text((x0 + 4, max(0, y0 - 16)), str(item.get("id", "")), fill=color)

        annotated_path = output_dir / f"{pdf_path.stem}_review_annotated.png"
        annotated.save(annotated_path)
        artifacts["annotated_preview_png"] = str(annotated_path)

        # Render per-view ROI crops for VLM visual review
        for view in views or []:
            bounds = view.get("bounds")
            vname = str(view.get("name") or "")
            if not vname or not isinstance(bounds, Mapping):
                continue
            try:
                vx0 = max(0, int((float(bounds["xmin"]) - 8.0) * px_per_mm_x))
                vx1 = min(pix.width, int((float(bounds["xmax"]) + 8.0) * px_per_mm_x))
                vy0 = max(0, int((h_mm - float(bounds["ymax"]) - 8.0) * px_per_mm_y))
                vy1 = min(pix.height, int((h_mm - float(bounds["ymin"]) + 8.0) * px_per_mm_y))
                if vx1 - vx0 > 24 and vy1 - vy0 > 24:
                    crop_path = output_dir / f"{pdf_path.stem}_roi_{vname}.png"
                    img.crop((vx0, vy0, vx1, vy1)).save(crop_path)
                    artifacts["roi_crops"].append({"view": vname, "path": str(crop_path)})
            except Exception:
                continue
    finally:
        doc.close()
    return artifacts


# =============================================================================
#                   Geometry & Collision Helpers for Review
# =============================================================================

def _segment_intersects_rect(x1: float, y1: float, x2: float, y2: float, rect: drawing_layout.Rect) -> bool:
    if max(x1, x2) < rect.xmin or min(x1, x2) > rect.xmax:
        return False
    if max(y1, y2) < rect.ymin or min(y1, y2) > rect.ymax:
        return False
    # Ignore very short tick lines or box outlines that are just enclosing the text itself
    seg_len = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    if seg_len < 1.5:
        return False
    # Liang-Barsky clipped interior check (shrunk 15% to avoid border-touch false positives)
    inner = drawing_layout.Rect(
        rect.xmin + rect.width * 0.15,
        rect.ymin + rect.height * 0.15,
        rect.xmax - rect.width * 0.15,
        rect.ymax - rect.height * 0.15,
    )
    if inner.width <= 0 or inner.height <= 0:
        return False
    dx = x2 - x1
    dy = y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x1 - inner.xmin),
        (dx, inner.xmax - x1),
        (-dy, y1 - inner.ymin),
        (dy, inner.ymax - y1),
    ):
        if abs(p) < 1e-9:
            if q < 0:
                return False
        else:
            t = q / p
            if p < 0:
                if t > t1:
                    return False
                if t > t0:
                    t0 = t
            else:
                if t < t0:
                    return False
                if t < t1:
                    t1 = t
    return t0 <= t1


def _normalize_param_map(raw_params: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in raw_params:
        name = str(item.get("name") or "").strip().upper()
        if name:
            out[name] = item.get("value")
    return out


# =============================================================================
#                   Core Deterministic Audit Engine (Pure Data)
# =============================================================================

def evaluate_drawing_rules(
    snapshot: Mapping[str, Any],
    *,
    standard: str = "GB",
    vector_data: Mapping[str, Any] | None = None,
    mass_tolerance_pct: float = 2.0,
    envelope_tolerance_mm: float = 0.8,
) -> dict[str, Any]:
    """Run all 7 mechanical engineering drawing audit rule groups on a collected drawing snapshot."""
    std = drawing_layout.normalize_standard(standard)
    expected_proj = drawing_layout.default_projection(std)
    findings: list[dict[str, Any]] = []
    fid = 0

    def add_finding(
        *,
        severity: str,
        category: str,
        rule_id: str,
        message: str,
        suggestion: str,
        sheet: int | None = 1,
        view: str | None = None,
        bbox_mm: list[float] | None = None,
        auto_fixable: bool = False,
        fix_action: dict[str, Any] | None = None,
    ) -> None:
        nonlocal fid
        fid += 1
        findings.append({
            "id": f"REV-{fid:03d}",
            "severity": severity,
            "category": category,
            "rule_id": rule_id,
            "sheet": sheet,
            "view": view,
            "bbox_mm": bbox_mm,
            "message": message,
            "suggestion": suggestion,
            "auto_fixable": auto_fixable,
            "fix_action": fix_action,
        })

    drawing_name = str(snapshot.get("drawing") or "")
    linked_model = str(snapshot.get("linked_model") or "")
    is_assembly = bool(snapshot.get("is_assembly") or linked_model.lower().endswith(".asm"))
    sheets = list(snapshot.get("sheets") or [])
    sheet_size = str(snapshot.get("sheet_size") or "A3")
    sheet_w = float(sheets[0]["width"]) if sheets and sheets[0].get("width") else None
    sheet_h = float(sheets[0]["height"]) if sheets and sheets[0].get("height") else None
    sheet_scale = float(snapshot.get("scale") or (sheets[0].get("scale") if sheets else 1.0) or 1.0)
    options = snapshot.get("options") if isinstance(snapshot.get("options"), Mapping) else {}
    views = list(snapshot.get("views") or [])
    dimensions = list(snapshot.get("dimensions") or [])
    notes = list(snapshot.get("notes") or [])
    gtols = list(snapshot.get("gtols") or [])
    tables = list(snapshot.get("tables") or [])
    symbols = list(snapshot.get("symbols") or [])
    model_info = snapshot.get("model_info") if isinstance(snapshot.get("model_info"), Mapping) else {}
    params = _normalize_param_map(model_info.get("parameters") or [])

    # -------------------------------------------------------------------------
    # Group 1: Model-Drawing Consistency (图模一致性)
    # -------------------------------------------------------------------------
    failed_feats = list(model_info.get("failed_features") or [])
    suppressed_feats = list(model_info.get("suppressed_features") or [])
    if failed_feats:
        add_finding(
            severity="error",
            category="model_sync",
            rule_id="MODEL_FEATURE_FAILED",
            message=f"关联 3D 模型 {linked_model} 存在 {len(failed_feats)} 个再生失败特征，图纸几何可能失真。",
            suggestion="先在 Creo 3D 模型中修复失败特征并再生，再更新工程图。",
            sheet=None,
        )
    if suppressed_feats:
        add_finding(
            severity="warning",
            category="model_sync",
            rule_id="MODEL_FEATURE_SUPPRESSED",
            message=f"关联 3D 模型 {linked_model} 存在 {len(suppressed_feats)} 个被抑制特征，请确认是否为刻意设计状态。",
            suggestion="核实抑制特征是否应恢复，避免工程图漏表达细节。",
            sheet=None,
        )

    actual_mass = model_info.get("mass")
    param_mass = params.get("MASS") or params.get("WEIGHT") or params.get("PRO_MP_MASS")
    if isinstance(actual_mass, (int, float)) and isfinite(actual_mass) and actual_mass > 0:
        if param_mass is not None:
            try:
                pm = float(str(param_mass).replace("kg", "").replace("g", "").strip())
                diff_pct = abs(pm - float(actual_mass)) / float(actual_mass) * 100.0
                if diff_pct > mass_tolerance_pct:
                    add_finding(
                        severity="error",
                        category="model_sync",
                        rule_id="TITLE_BLOCK_MASS_MISMATCH",
                        message=f"标题栏质量参数为 {pm:.4g}，但 3D 模型实测质量为 {float(actual_mass):.4g}（偏差 {diff_pct:.1f}%）。",
                        suggestion="调用 creo_drawing_sync_title_block 同步 3D 实测 MASS 参数并再生图纸。",
                        auto_fixable=True,
                        fix_action={"kind": "sync_title_block", "model": linked_model, "sync_mass": True},
                    )
            except ValueError:
                pass

    actual_mat = str(model_info.get("material") or "").strip()
    param_mat = str(params.get("MATERIAL") or params.get("PTC_MATERIAL_NAME") or "").strip()
    unassigned_mat = actual_mat.upper() in ("", "PTC_SYSTEM_MTRL_PROPS", "NONE", "UNASSIGNED")
    if not unassigned_mat and param_mat and actual_mat.casefold() != param_mat.casefold():
        add_finding(
            severity="warning",
            category="model_sync",
            rule_id="TITLE_BLOCK_MATERIAL_MISMATCH",
            message=f"标题栏材料参数（{param_mat}）与 3D 零件指派材料（{actual_mat}）不一致。",
            suggestion="统一 3D 材料属性与标题栏 MATERIAL 参数。",
            auto_fixable=True,
            fix_action={"kind": "sync_title_block", "model": linked_model, "material": actual_mat},
        )
    elif unassigned_mat and param_mat:
        add_finding(
            severity="info",
            category="model_sync",
            rule_id="MODEL_MATERIAL_UNASSIGNED",
            message=f"标题栏填写了材料「{param_mat}」，但 3D 模型尚未指派实体材料（当前为默认 {actual_mat or '未指派'}），可能影响质量计算。",
            suggestion="在 Creo 3D 零件中指派实际材料（含密度）后重新计算质量并同步标题栏。",
        )

    # -------------------------------------------------------------------------
    # Group 2: Sheet Scale, Projection & View Layout Collisions (视图与布局)
    # -------------------------------------------------------------------------
    if not drawing_layout.is_standard_scale(sheet_scale):
        rec = drawing_layout.nearest_standard_scale(sheet_scale)
        add_finding(
            severity="warning",
            category="layout",
            rule_id="NON_STANDARD_SCALE",
            message=f"图面比例 {drawing_layout.format_scale_label(sheet_scale)} ({sheet_scale:.4g}) 不符合 GB/T 14690 标准比例序列。",
            suggestion=f"建议调整为标准比例 {drawing_layout.format_scale_label(rec)} ({rec:g})。",
            auto_fixable=True,
            fix_action={"kind": "update_sheet_scale", "drawing": drawing_name, "sheet": 1, "scale": rec},
        )

    actual_proj = str(options.get("projection_type") or "").strip().lower()
    if actual_proj and actual_proj != expected_proj:
        add_finding(
            severity="warning",
            category="layout",
            rule_id="PROJECTION_STANDARD_MISMATCH",
            message=f"图纸视角设置为 {actual_proj}，与目标标准 {std} 默认视角（{expected_proj}）不符。",
            suggestion=f"将图纸 .dtl 选项 projection_type 改为 {expected_proj}。",
            auto_fixable=True,
            fix_action={"kind": "set_options", "drawing": drawing_name, "options": {"projection_type": expected_proj}},
        )

    layout_audit = drawing_layout.audit_view_layout(
        views,
        sheet_size=sheet_size,
        sheet_width=sheet_w,
        sheet_height=sheet_h,
        is_assembly=is_assembly,
    )
    for ov in layout_audit["overlaps"]:
        add_finding(
            severity="error",
            category="layout",
            rule_id="VIEW_OVERLAP",
            message=f"视图 {ov['view_a']} 与 {ov['view_b']} 包围盒重叠（面积约 {ov['overlap_area_mm2']} mm²）。",
            suggestion="移动重叠视图或适当缩小图面比例。",
            sheet=ov.get("sheet", 1),
            view=str(ov["view_a"]),
            auto_fixable=True,
            fix_action={"kind": "resolve_view_collisions", "drawing": drawing_name, "sheet_size": sheet_size},
        )
    for oob in layout_audit["out_of_bounds_views"]:
        b = oob["bounds"]
        add_finding(
            severity="error",
            category="layout",
            rule_id="VIEW_OUT_OF_BOUNDS",
            message=f"视图 {oob['view']} 超出 {sheet_size} 图框有效绘图边界。",
            suggestion="将视图移回图框内或选用更大图幅/更小标准比例。",
            sheet=oob.get("sheet", 1),
            view=str(oob["view"]),
            bbox_mm=[b["xmin"], b["ymin"], b["xmax"], b["ymax"]],
            auto_fixable=True,
            fix_action={"kind": "resolve_view_collisions", "drawing": drawing_name, "sheet_size": sheet_size},
        )
    for hit in layout_audit["title_block_collisions"]:
        add_finding(
            severity="error",
            category="layout",
            rule_id="VIEW_TITLE_BLOCK_COLLISION",
            message=f"视图 {hit['view']} 与右下角标题栏区域重叠（约 {hit['overlap_area_mm2']} mm²）。",
            suggestion="将该视图上移或左移以避开标题栏。",
            sheet=hit.get("sheet", 1),
            view=str(hit["view"]),
            auto_fixable=True,
            fix_action={"kind": "resolve_view_collisions", "drawing": drawing_name, "sheet_size": sheet_size},
        )
    for tight in layout_audit["tight_clearance_pairs"]:
        add_finding(
            severity="warning",
            category="layout",
            rule_id="VIEW_TIGHT_CLEARANCE",
            message=f"视图 {tight['view_a']} 与 {tight['view_b']} 间距不足 {tight['min_clearance_mm']}mm，易导致标注拥挤。",
            suggestion="拉开两视图间距至少 20–30mm 以留出尺寸标注空间。",
            sheet=tight.get("sheet", 1),
            view=str(tight["view_a"]),
        )

    # -------------------------------------------------------------------------
    # Group 3: Text & Annotation Collisions (文字/标注碰撞，基于 DXF/PDF 矢量或原生坐标)
    # -------------------------------------------------------------------------
    vector_texts = list((vector_data or {}).get("texts") or [])
    vector_segments = list((vector_data or {}).get("segments") or [])
    text_rects: list[tuple[dict[str, Any], drawing_layout.Rect]] = []
    small_text_count = 0
    for item in vector_texts:
        b = item.get("bbox")
        if isinstance(b, Mapping):
            try:
                rect = drawing_layout.Rect(float(b["xmin"]), float(b["ymin"]), float(b["xmax"]), float(b["ymax"]))
                text_rects.append((item, rect))
            except (KeyError, TypeError, ValueError):
                pass
        h = item.get("height")
        if isinstance(h, (int, float)) and 0 < float(h) < 2.2:
            small_text_count += 1

    if small_text_count > 0:
        add_finding(
            severity="info",
            category="annotation_collision",
            rule_id="TEXT_TOO_SMALL",
            message=f"检测到 {small_text_count} 处图面文字字高小于 2.2mm（国标推荐最小字高 2.5mm/3.5mm）。",
            suggestion="调大 .dtl 的 text_height 至 3.5mm，确保出图打印清晰。",
        )

    text_overlap_hits = 0
    for i in range(len(text_rects)):
        if text_overlap_hits >= 8:
            break
        ta, ra = text_rects[i]
        for j in range(i + 1, len(text_rects)):
            tb, rb = text_rects[j]
            if ta.get("page", 1) != tb.get("page", 1):
                continue
            if ra.intersects(rb) and ra.overlap_area(rb) > 1.5:
                text_overlap_hits += 1
                add_finding(
                    severity="warning",
                    category="annotation_collision",
                    rule_id="TEXT_TEXT_OVERLAP",
                    message=f"文字「{ta['text'][:24]}」与「{tb['text'][:24]}」存在重叠压盖。",
                    suggestion="拖动或清理重叠的尺寸/注释，避免打印粘连。",
                    sheet=int(ta.get("page", 1)),
                    bbox_mm=[min(ra.xmin, rb.xmin), min(ra.ymin, rb.ymin), max(ra.xmax, rb.xmax), max(ra.ymax, rb.ymax)],
                )
                break

    geom_overlap_hits = 0
    if vector_segments and text_rects:
        sample_segs = vector_segments[:4000]
        for ta, ra in text_rects:
            if geom_overlap_hits >= 8:
                break
            if len(str(ta.get("text", ""))) > 40:
                continue
            for x1, y1, x2, y2, _layer in sample_segs:
                if _segment_intersects_rect(x1, y1, x2, y2, ra):
                    geom_overlap_hits += 1
                    add_finding(
                        severity="warning",
                        category="annotation_collision",
                        rule_id="TEXT_GEOMETRY_OVERLAP",
                        message=f"标注/文字「{ta['text'][:24]}」与图面轮廓线或尺寸线交叉压盖。",
                        suggestion="将文字拖移至视图外空白区或打断交叉尺寸界线。",
                        sheet=int(ta.get("page", 1)),
                        bbox_mm=[ra.xmin, ra.ymin, ra.xmax, ra.ymax],
                    )
                    break

    # -------------------------------------------------------------------------
    # Group 4: Overall Envelope Dimensions & Duplicate Dimensions (总尺寸与重复尺寸)
    # -------------------------------------------------------------------------
    observed_dim_values: list[tuple[float, str]] = []
    for d in dimensions:
        val = d.get("value")
        if isinstance(val, (int, float)) and isfinite(val) and val > 0:
            observed_dim_values.append((float(val), str(d.get("view") or "")))
    for d in (vector_data or {}).get("dimensions") or []:
        val = d.get("value")
        if isinstance(val, (int, float)) and isfinite(val) and val > 0:
            observed_dim_values.append((float(val), "DXF"))
    for t in vector_texts:
        for m in DIM_VALUE_REGEX.finditer(str(t.get("text") or "")):
            try:
                v = float(m.group(1))
                if v > 0:
                    observed_dim_values.append((v, "TEXT"))
            except ValueError:
                pass

    bbox_mm = model_info.get("bbox_mm")
    if isinstance(bbox_mm, (list, tuple)) and len(bbox_mm) == 3 and observed_dim_values:
        axis_labels = ("总长(X)", "总宽(Y)", "总高(Z)")
        for axis_label, target in zip(axis_labels, bbox_mm):
            if not isinstance(target, (int, float)) or target <= 0:
                continue
            matched = any(abs(v - float(target)) <= envelope_tolerance_mm for v, _ in observed_dim_values)
            if not matched:
                add_finding(
                    severity="warning",
                    category="dimensions",
                    rule_id="MISSING_OVERALL_DIMENSION",
                    message=f"图面未检出与 3D 外形{axis_label}（{float(target):.2f} mm）匹配的总尺寸标注。",
                    suggestion=f"补充标注外形{axis_label}（{float(target):.2f} mm），确保毛坯与装配外形尺寸完整。",
                )

    # Duplicate dimension suspect within the same view (native dimensions only for high precision)
    seen_by_view: dict[tuple[str, float], int] = {}
    for d in dimensions:
        vname = str(d.get("view") or "")
        val = d.get("value")
        if vname and isinstance(val, (int, float)) and isfinite(val) and val > 0:
            key = (vname, round(float(val), 2))
            seen_by_view[key] = seen_by_view.get(key, 0) + 1
    for (vname, val_r), cnt in seen_by_view.items():
        if cnt >= 2:
            add_finding(
                severity="info",
                category="dimensions",
                rule_id="DUPLICATE_DIMENSION_SUSPECT",
                message=f"视图 {vname} 中出现 {cnt} 次相同尺寸值 {val_r:g} mm，请核实是否为重复标注或过约束。",
                suggestion="合并为“2×”标注或删除冗余尺寸，避免封闭尺寸链。",
                view=vname,
            )

    # -------------------------------------------------------------------------
    # Group 5: Title Block Required Fields (标题栏必填项)
    # -------------------------------------------------------------------------
    all_table_text = "\n".join(
        " ".join(str(cell) for cell in row)
        for tbl in tables
        for row in (tbl.get("cells") or [])
    )
    all_sheet_text = "\n".join([
        all_table_text,
        "\n".join(" ".join(str(l) for l in (n.get("lines") or [])) for n in notes),
        "\n".join(str(t.get("text") or "") for t in vector_texts),
    ])

    missing_tb: list[str] = []
    for pkey, label in TITLE_BLOCK_REQUIRED_KEYS:
        val = params.get(pkey)
        if pkey == "MATERIAL" and not val:
            val = model_info.get("material") or params.get("PTC_MATERIAL_NAME")
        if pkey == "MASS" and not val:
            val = params.get("WEIGHT") or params.get("PRO_MP_MASS")
        if pkey == "PART_NAME" and not val:
            val = params.get("DESCRIPTION") or params.get("TITLE") or params.get("NAME")
        if pkey == "SCALE" and not val and sheet_scale > 0:
            val = drawing_layout.format_scale_label(sheet_scale)
        if val is None or str(val).strip() == "":
            missing_tb.append(f"{pkey}({label})")
    if missing_tb:
        add_finding(
            severity="warning",
            category="title_block",
            rule_id="TITLE_BLOCK_FIELD_MISSING",
            message=f"标题栏缺少以下必填参数：{', '.join(missing_tb)}。",
            suggestion="通过 creo_drawing_sync_title_block 补齐模型参数并再生图纸以刷新标题栏。",
            auto_fixable=bool(linked_model),
            fix_action={"kind": "sync_title_block", "model": linked_model, "sync_mass": True},
        )

    # -------------------------------------------------------------------------
    # Group 6: Assembly BOM Audit (装配 BOM 核查)
    # -------------------------------------------------------------------------
    if is_assembly:
        expected_bom: dict[str, int] = dict(model_info.get("bom_counts") or {})
        bom_tables = [t for t in tables if not t.get("from_format") and int(t.get("rows") or 0) >= 2]
        if expected_bom and not bom_tables and "序号" not in all_sheet_text and "ITEM" not in all_sheet_text.upper():
            add_finding(
                severity="error",
                category="bom",
                rule_id="BOM_TABLE_MISSING",
                message=f"装配体工程图包含 {len(expected_bom)} 种 3D 元件，但图面上未检出 BOM 明细表。",
                suggestion="在标题栏上方插入国标 BOM 明细表并生成防碰撞球标。",
            )
        elif expected_bom and bom_tables:
            bom_corpus = "\n".join(
                " ".join(str(cell) for cell in row)
                for tbl in bom_tables
                for row in (tbl.get("cells") or [])
            ).lower()
            for comp_name, qty in expected_bom.items():
                stem = Path(comp_name).stem.lower()
                if comp_name.lower() not in bom_corpus and stem not in bom_corpus:
                    add_finding(
                        severity="error",
                        category="bom",
                        rule_id="BOM_COMPONENT_MISSING",
                        message=f"3D 装配体元件 {comp_name}（数量 {qty}）未出现在图纸 BOM 明细表中。",
                        suggestion="更新 BOM 重复区域或重新生成明细表以确保图模一致。",
                    )
                else:
                    # Try matching quantity on the same BOM row
                    for tbl in bom_tables:
                        for row in (tbl.get("cells") or []):
                            joined = " ".join(str(c) for c in row).lower()
                            if comp_name.lower() in joined or stem in joined:
                                nums = [int(x) for x in re.findall(r"\b\d+\b", joined)]
                                if qty not in nums:
                                    add_finding(
                                        severity="error",
                                        category="bom",
                                        rule_id="BOM_QUANTITY_MISMATCH",
                                        message=f"BOM 明细表中元件 {comp_name} 的数量与 3D 装配体实测数量（{qty}）不一致。",
                                        suggestion="刷新图纸 BOM 明细表与球标。",
                                    )
                                break

    # -------------------------------------------------------------------------
    # Group 7: GD&T Datum Integrity & Technical Notes Completeness (GD&T 与技术要求)
    # -------------------------------------------------------------------------
    datum_corpus_upper = all_sheet_text.upper() + " " + " ".join(str(s.get("name") or "").upper() for s in symbols)
    for g in gtols:
        gtype = str(g.get("type") or "").lower()
        pri = str(g.get("primary_datum") or "").strip().upper()
        sec = str(g.get("secondary_datum") or "").strip().upper()
        ter = str(g.get("tertiary_datum") or "").strip().upper()
        if gtype in GDT_TYPES_REQUIRING_DATUM and not pri:
            add_finding(
                severity="error",
                category="gdt_and_notes",
                rule_id="GDT_MISSING_DATUM_REFERENCE",
                message=f"形位公差 {gtype}（公差值 {g.get('value', '?')}）属于方向/位置/跳动公差，但未填写基准代号。",
                suggestion="按 GB/T 1182 / ISO 1101 补充主基准（如 A）及必要的第二/第三基准。",
            )
        for datum_ref in (pri, sec, ter):
            if not datum_ref:
                continue
            letter = re.sub(r"[^A-Z]", "", datum_ref)[:1]
            if letter and not re.search(rf"(?<![A-Z]){letter}(?![A-Z])", datum_corpus_upper):
                add_finding(
                    severity="warning",
                    category="gdt_and_notes",
                    rule_id="GDT_DATUM_NOT_FOUND_ON_SHEET",
                    message=f"形位公差 {gtype} 引用了基准「{letter}」，但在图面基准符号或注释中未检出该基准定义。",
                    suggestion=f"请确认图面上已清晰标出基准符号「{letter}」。",
                )

    notes_corpus = "\n".join([
        "\n".join(" ".join(str(l) for l in (n.get("lines") or [])) for n in notes),
        "\n".join(str(t.get("text") or "") for t in vector_texts),
    ])
    has_notes_block = bool(
        re.search(r"技术要求|一般要求|GENERAL\s+NOTES|NOTES\s*[:：]|未注公差|ISO\s*2768|GB/T\s*1804", notes_corpus, re.IGNORECASE)
    )
    if not has_notes_block:
        add_finding(
            severity="warning",
            category="gdt_and_notes",
            rule_id="TECH_NOTES_MISSING",
            message="图面上未检测到「技术要求 / GENERAL NOTES」注释块。",
            suggestion="补充标准技术要求（未注公差、未注倒角/圆角、去毛刺、表面/热处理等）。",
            auto_fixable=True,
            fix_action={"kind": "add_default_notes", "drawing": drawing_name, "standard": std, "sheet_size": sheet_size},
        )
    else:
        missing_clauses: list[str] = []
        if not re.search(r"GB/T\s*1804|ISO\s*2768|ASME\s*Y14\.5|未注.*公差|GENERAL\s+TOLERANCE", notes_corpus, re.IGNORECASE):
            missing_clauses.append("未注公差标准（如 GB/T 1804-m / ISO 2768-mK）")
        if not re.search(r"毛刺|倒角|锐边|BURR|SHARP\s+EDGE", notes_corpus, re.IGNORECASE):
            missing_clauses.append("去毛刺/未注倒角说明")
        if missing_clauses:
            add_finding(
                severity="info",
                category="gdt_and_notes",
                rule_id="TECH_NOTES_INCOMPLETE",
                message=f"技术要求中建议补充：{'、'.join(missing_clauses)}。",
                suggestion="完善技术要求条款，避免加工与检验歧义。",
            )

    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings_cnt = sum(1 for f in findings if f["severity"] == "warning")
    infos = sum(1 for f in findings if f["severity"] == "info")
    auto_fixable = sum(1 for f in findings if f["auto_fixable"])
    score = max(0, 100 - errors * 15 - warnings_cnt * 6 - infos * 2)

    return {
        "drawing": drawing_name,
        "linked_model": linked_model,
        "standard": std,
        "sheet_size": sheet_size,
        "scale": sheet_scale,
        "scale_label": drawing_layout.format_scale_label(sheet_scale),
        "layout_audit": layout_audit,
        "summary": {
            "score": score,
            "pass": errors == 0,
            "errors": errors,
            "warnings": warnings_cnt,
            "info": infos,
            "total_findings": len(findings),
            "auto_fixable": auto_fixable,
        },
        "findings": findings,
    }


# =============================================================================
#                    Live Snapshot Collector (CREOSON + v5)
# =============================================================================

def _collect_live_snapshot(
    client: CreosonClient,
    drawing_arg: str | None,
    *,
    runner: Path | None = None,
) -> dict[str, Any]:
    drawing = drawing_arg
    if not drawing:
        active = client.call("file", "get_active")
        drawing = str(active.get("file") or "")
        if not drawing.lower().endswith(".drw"):
            raise CreosonError("The active Creo document is not a .drw drawing. Specify 'drawing' explicitly.")
    drawing = operations.exact_name(drawing)

    v5_ready = runner is not None and helper_protocol(runner) >= 5
    native_data: dict[str, Any] = {}
    if v5_ready and runner is not None:
        try:
            native_data = drawing_toolkit.inspect_native(client, {"drawing": drawing}, runner=runner)
        except Exception:
            native_data = {}

    if native_data.get("ok"):
        sheets = list(native_data.get("sheets") or [])
        views = list(native_data.get("views") or [])
        models = list(native_data.get("models") or [])
        dimensions = list(native_data.get("dimensions") or [])
        notes = list(native_data.get("notes") or [])
        gtols = list(native_data.get("gtols") or [])
        tables = list(native_data.get("tables") or [])
        symbols = list(native_data.get("symbols") or [])
        options = dict(native_data.get("options") or {})
        linked_model = ""
        if models:
            m0 = models[0]
            linked_model = f"{m0['name']}.{m0.get('type', 'prt')}"
        sheet_w = sheets[0].get("width") if sheets else None
        sheet_size = drawing_layout.parse_sheet_name(None, float(sheet_w) if sheet_w else None)
        scale = float(sheets[0].get("scale", 1.0)) if sheets else 1.0
    else:
        sheet_info = drawing_workflows.inspect_sheet(client, {"drawing": drawing, "sheet": 1})
        sheet_size = drawing_layout.parse_sheet_name(sheet_info.get("size"))
        scale = float(sheet_info.get("scale", 1.0))
        sheets = [{"sheet": 1, "active": True, "scale": scale}]
        views = drawing_orchestrator._read_views_with_bounds(client, drawing)
        models_raw = client.call("drawing", "list_models", {"drawing": drawing}).get("files", [])
        linked_model = ""
        if models_raw:
            first = models_raw[0]
            linked_model = str(first.get("file") if isinstance(first, dict) else first)
        dimensions = []
        notes = []
        gtols = []
        tables = []
        symbols = drawing_workflows.symbols_on_sheet(client, {"drawing": drawing, "sheet": 1}).get("symbols", [])
        options = {}

    # Enrich linked 3D model info via CREOSON
    model_info: dict[str, Any] = {}
    is_assembly = linked_model.lower().endswith(".asm")
    if linked_model:
        try:
            params = client.call("parameter", "list", {"file": linked_model}).get("paramlist", [])
            model_info["parameters"] = params
        except Exception:
            model_info["parameters"] = []
        try:
            mp = client.call("file", "massprops", {"file": linked_model})
            model_info["mass"] = mp.get("mass")
            model_info["volume"] = mp.get("volume")
        except Exception:
            pass
        try:
            mat = client.call("file", "get_cur_material", {"file": linked_model})
            model_info["material"] = mat.get("material")
        except Exception:
            pass
        try:
            model_info["bbox_mm"] = drawing_orchestrator._read_model_bbox_mm(client, linked_model)
        except Exception:
            pass
        try:
            feats = client.call("feature", "list", {"file": linked_model, "paths": False, "inc_unnamed": True}).get("featlist", [])
            model_info["failed_features"] = [f for f in feats if str(f.get("status", "")).upper() in ("FAILED", "REGEN_FAILED")]
            model_info["suppressed_features"] = [f for f in feats if str(f.get("status", "")).upper() == "SUPPRESSED"]
        except Exception:
            pass
        if is_assembly:
            bom_rows = drawing_orchestrator._collect_assembly_bom_rows(client, linked_model)
            bom_counts: dict[str, int] = {}
            for row in bom_rows[1:]:
                try:
                    bom_counts[row[1]] = int(row[3])
                except (IndexError, ValueError):
                    pass
            model_info["bom_counts"] = bom_counts

    return {
        "drawing": drawing,
        "linked_model": linked_model,
        "is_assembly": is_assembly,
        "source_mode": "toolkit_v5_native" if native_data.get("ok") else "creoson",
        "sheet_size": sheet_size,
        "scale": scale,
        "options": options,
        "sheets": sheets,
        "views": views,
        "dimensions": dimensions,
        "notes": notes,
        "gtols": gtols,
        "tables": tables,
        "symbols": symbols,
        "model_info": model_info,
    }


# =============================================================================
#                           MCP Tool Entrypoints
# =============================================================================

def inspect_drawing(client: CreosonClient, args: dict, *, runner: Path | None = None) -> dict:
    snapshot = _collect_live_snapshot(client, args.get("drawing"), runner=runner)
    layout_audit = drawing_layout.audit_view_layout(
        snapshot["views"],
        sheet_size=snapshot["sheet_size"],
        is_assembly=snapshot["is_assembly"],
    )
    return {
        **snapshot,
        "layout_audit": layout_audit,
        "counts": {
            "sheets": len(snapshot["sheets"]),
            "views": len(snapshot["views"]),
            "dimensions": len(snapshot["dimensions"]),
            "notes": len(snapshot["notes"]),
            "gtols": len(snapshot["gtols"]),
            "tables": len(snapshot["tables"]),
            "symbols": len(snapshot["symbols"]),
        },
    }


def query_drawing_items(client: CreosonClient | None, args: dict, *, runner: Path | None = None) -> dict:
    """Query dimensions, tight tolerances, fits (e.g. H7), roughness (Ra), GD&T, notes, or BOM items."""
    keyword = str(args.get("keyword") or "").strip().lower()
    view_filter = str(args.get("view") or "").strip().lower()
    max_tol = args.get("max_tolerance_mm")
    gtol_filter = str(args.get("gtol_type") or "").strip().lower()
    only_fits = bool(args.get("only_fits", False))
    only_roughness = bool(args.get("only_roughness", False))

    snapshot: dict[str, Any] = {}
    vector_data: dict[str, Any] | None = None
    if args.get("file_path"):
        p = Path(args["file_path"]).expanduser().resolve()
        if not p.is_file():
            raise CreosonError(f"Drawing file not found: {p}")
        if p.suffix.lower() == ".dxf":
            vector_data = parse_dxf_file(p)
        elif p.suffix.lower() == ".pdf":
            vector_data = parse_pdf_file(p)
            if vector_data is None:
                raise CreosonError("PDF querying requires PyMuPDF (fitz); export DXF or inspect the live .drw instead.")
        else:
            raise CreosonError("Offline file_path query supports .dxf or .pdf files.")
    else:
        if client is None:
            raise CreosonError("Provide either a live Creo session or an offline file_path (.dxf/.pdf).")
        snapshot = _collect_live_snapshot(client, args.get("drawing"), runner=runner)

    matched_dims: list[dict] = []
    for d in snapshot.get("dimensions", []):
        if view_filter and str(d.get("view", "")).lower() != view_filter:
            continue
        if max_tol is not None:
            span = max(abs(float(d.get("upper_tol", 0.0))), abs(float(d.get("lower_tol", 0.0))))
            if span <= 0.0 or span > float(max_tol):
                continue
        if keyword and keyword not in str(d.get("symbol", "")).lower() and keyword not in str(d.get("value", "")):
            continue
        matched_dims.append(d)

    matched_gtols: list[dict] = []
    for g in snapshot.get("gtols", []):
        if gtol_filter and str(g.get("type", "")).lower() != gtol_filter:
            continue
        if keyword and keyword not in str(g).lower():
            continue
        matched_gtols.append(g)

    matched_texts: list[dict] = []
    sources: list[dict[str, Any]] = []
    for n in snapshot.get("notes", []):
        txt = "\n".join(str(line) for line in (n.get("lines") or []))
        sources.append({"source": "native_note", "sheet": n.get("sheet", 1), "text": txt, "location": n.get("location")})
    for t in (vector_data or {}).get("texts", []):
        sources.append({"source": t.get("entity", "VECTOR"), "sheet": t.get("page", 1), "text": t.get("text", ""), "location": t.get("location")})

    for item in sources:
        txt = str(item.get("text") or "")
        fits = FIT_REGEX.findall(txt)
        rough = ROUGHNESS_REGEX.findall(txt)
        pms = [float(x) for x in PLUS_MINUS_REGEX.findall(txt)]
        if only_fits and not fits:
            continue
        if only_roughness and not rough:
            continue
        if max_tol is not None and not any(v <= float(max_tol) for v in pms):
            continue
        if keyword and keyword not in txt.lower():
            continue
        matched_texts.append({**item, "fits": fits, "roughness": rough, "tolerances": pms})

    return {
        "drawing": snapshot.get("drawing") or args.get("file_path"),
        "matched_dimensions": matched_dims,
        "matched_gtols": matched_gtols,
        "matched_texts": matched_texts,
        "total_matches": len(matched_dims) + len(matched_gtols) + len(matched_texts),
    }


def review_drawing(client: CreosonClient | None, args: dict, *, runner: Path | None = None) -> dict:
    """Run the 3-layer Creo engineering drawing audit and emit a scored, actionable report."""
    standard = drawing_layout.normalize_standard(args.get("standard", "GB"))
    output_dir = Path(args["output_directory"]).expanduser().resolve() if args.get("output_directory") else None

    snapshot: dict[str, Any]
    vector_data: dict[str, Any] | None = None
    pdf_path: Path | None = None
    dxf_path: Path | None = None
    export_warnings: list[str] = []

    if args.get("file_path"):
        fp = Path(args["file_path"]).expanduser().resolve()
        if not fp.is_file():
            raise CreosonError(f"Offline drawing file not found: {fp}")
        if fp.suffix.lower() == ".dxf":
            dxf_path = fp
            vector_data = parse_dxf_file(fp)
        elif fp.suffix.lower() == ".pdf":
            pdf_path = fp
            vector_data = parse_pdf_file(fp)
        else:
            raise CreosonError("Offline review supports .dxf or .pdf files.")
        snapshot = {
            "drawing": fp.name,
            "linked_model": "",
            "is_assembly": bool(args.get("is_assembly", False)),
            "sheet_size": args.get("sheet_size") or "A3",
            "scale": float(args.get("scale") or 1.0),
            "sheets": [{"sheet": 1, "active": True, "scale": float(args.get("scale") or 1.0)}],
            "views": [],
            "dimensions": [],
            "notes": [],
            "gtols": [],
            "tables": [],
            "symbols": [],
            "options": {},
            "model_info": {},
        }
    else:
        if client is None:
            raise CreosonError("Live drawing review requires a connected Creo session or an offline file_path.")
        snapshot = _collect_live_snapshot(client, args.get("drawing"), runner=runner)
        drawing = snapshot["drawing"]
        v5_ready = runner is not None and helper_protocol(runner) >= 5

        if args.get("export_for_vector_audit", True) and output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)
            stem = Path(drawing).stem
            cand_dxf = output_dir / f"{stem}_audit.dxf"
            cand_pdf = output_dir / f"{stem}_audit.pdf"
            try:
                if v5_ready and runner is not None:
                    drawing_toolkit.export_native(client, {"drawing": drawing, "format": "DXF", "destination": str(cand_dxf)}, runner=runner)
                else:
                    client.call("interface", "export_file", {"file": drawing, "type": "DXF", "filename": cand_dxf.name, "dirname": str(output_dir)}, write=True)
                if cand_dxf.is_file():
                    dxf_path = cand_dxf
                    vector_data = parse_dxf_file(cand_dxf)
            except Exception as exc:
                export_warnings.append(f"DXF vector audit export skipped: {exc}")

            try:
                if v5_ready and runner is not None:
                    drawing_toolkit.export_native(client, {"drawing": drawing, "format": "PDF", "destination": str(cand_pdf), "searchable_text": True}, runner=runner)
                else:
                    client.call("interface", "export_pdf", {"file": drawing, "filename": cand_pdf.name, "dirname": str(output_dir)}, write=True)
                if cand_pdf.is_file():
                    pdf_path = cand_pdf
                    if vector_data is None:
                        vector_data = parse_pdf_file(cand_pdf)
            except Exception as exc:
                export_warnings.append(f"PDF export for visual review skipped: {exc}")

    report = evaluate_drawing_rules(
        snapshot,
        standard=standard,
        vector_data=vector_data,
        mass_tolerance_pct=float(args.get("mass_tolerance_pct", 2.0)),
        envelope_tolerance_mm=float(args.get("envelope_tolerance_mm", 0.8)),
    )

    artifacts: dict[str, Any] = {}
    if pdf_path:
        artifacts["pdf"] = str(pdf_path)
    if dxf_path:
        artifacts["dxf"] = str(dxf_path)
    if pdf_path and output_dir is not None and args.get("render_preview", True):
        artifacts.update(
            render_annotated_review_png(pdf_path, report["findings"], output_dir, views=snapshot.get("views"))
        )

    return {
        **report,
        "layers_executed": {
            "layer1_cad_native": not bool(args.get("file_path")),
            "layer2_vector_rules": vector_data is not None,
            "layer3_visual_crops_ready": bool(artifacts.get("annotated_preview_png")),
        },
        "artifacts": artifacts,
        "export_warnings": export_warnings,
    }


def apply_drawing_fixes(client: CreosonClient, args: dict, *, runner: Path | None = None) -> dict:
    """Preview (default dry_run=True) or apply auto-fixable findings from creo_review_drawing and re-audit."""
    dry_run = bool(args.get("dry_run", True))
    confirm = bool(args.get("confirm", False))
    if not dry_run and not confirm:
        raise CreosonError("Pass confirm=true together with dry_run=false to apply automatic drawing fixes.")

    standard = drawing_layout.normalize_standard(args.get("standard", "GB"))
    before = review_drawing(
        client,
        {"drawing": args.get("drawing"), "standard": standard, "export_for_vector_audit": False},
        runner=runner,
    )
    selected_ids = set(args.get("finding_ids") or [])
    candidates = [
        f for f in before["findings"]
        if f.get("auto_fixable") and f.get("fix_action") and (not selected_ids or f["id"] in selected_ids)
    ]

    if dry_run:
        return {
            "drawing": before["drawing"],
            "dry_run": True,
            "planned_fixes": [{"id": f["id"], "rule_id": f["rule_id"], "fix_action": f["fix_action"]} for f in candidates],
            "before_summary": before["summary"],
        }

    v5_ready = runner is not None and helper_protocol(runner) >= 5
    applied: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen_kinds: set[str] = set()

    for f in candidates:
        action = f["fix_action"]
        kind = str(action.get("kind") or "")
        if kind in seen_kinds and kind in ("resolve_view_collisions", "sync_title_block", "add_default_notes"):
            continue
        seen_kinds.add(kind)
        try:
            if kind == "sync_title_block" and action.get("model"):
                res = drawing_orchestrator.sync_title_block(
                    client,
                    {k: v for k, v in action.items() if k != "kind"},
                )
                applied.append({"finding_id": f["id"], "kind": kind, "result": res})
            elif kind == "update_sheet_scale":
                res = drawing_workflows.update_sheet_scale(
                    client,
                    {"drawing": action["drawing"], "sheet": action.get("sheet", 1), "scale": action["scale"]},
                )
                applied.append({"finding_id": f["id"], "kind": kind, "result": res})
            elif kind == "set_options" and v5_ready and runner is not None:
                res = drawing_toolkit.set_options(
                    client,
                    {"drawing": action["drawing"], "options": action["options"]},
                    runner=runner,
                )
                applied.append({"finding_id": f["id"], "kind": kind, "result": res})
            elif kind == "resolve_view_collisions":
                if v5_ready and runner is not None:
                    snap = drawing_toolkit.inspect_native(client, {"drawing": action["drawing"], "max_dimensions": 1}, runner=runner)
                    live_views = list(snap.get("views") or [])
                else:
                    live_views = drawing_orchestrator._read_views_with_bounds(client, action["drawing"])
                moves = drawing_layout.compute_collision_fixes(live_views, sheet_size=action.get("sheet_size", "A3"))
                for mv in moves:
                    tx, ty = mv["target_center"]
                    if v5_ready and runner is not None:
                        drawing_toolkit.move_view_native(
                            client,
                            {"drawing": action["drawing"], "view": mv["view"], "target_center": [tx, ty]},
                            runner=runner,
                        )
                    else:
                        client.call(
                            "drawing",
                            "set_view_loc",
                            {"drawing": action["drawing"], "view": mv["view"], "point": {"x": tx, "y": ty}, "relative": False},
                            write=True,
                        )
                applied.append({"finding_id": f["id"], "kind": kind, "moves": moves})
            elif kind == "add_default_notes" and v5_ready and runner is not None:
                regions = drawing_layout.drawable_region(action.get("sheet_size", "A3"))
                notes_rect = regions["notes"]
                res = drawing_toolkit.add_note(
                    client,
                    {
                        "drawing": action["drawing"],
                        "sheet": 1,
                        "lines": drawing_orchestrator._default_notes_for_standard(action.get("standard", "GB")),
                        "position": [round(notes_rect.xmin + 2.0, 2), round(notes_rect.ymax - 4.0, 2)],
                    },
                    runner=runner,
                )
                applied.append({"finding_id": f["id"], "kind": kind, "result": res})
            else:
                skipped.append({"finding_id": f["id"], "kind": kind, "reason": "Requires Pro/TOOLKIT v5 helper or unsupported action."})
        except Exception as exc:
            skipped.append({"finding_id": f["id"], "kind": kind, "reason": str(exc)})

    after = review_drawing(
        client,
        {"drawing": before["drawing"], "standard": standard, "export_for_vector_audit": False},
        runner=runner,
    )
    return {
        "drawing": before["drawing"],
        "dry_run": False,
        "applied": applied,
        "skipped": skipped,
        "before_summary": before["summary"],
        "after_summary": after["summary"],
        "remaining_findings": after["findings"],
    }


def tools(runner: Path | None) -> dict:
    entries = (
        binding(
            "inspect_drawing",
            "Inspect a live Creo engineering drawing in full: sheets, scale, views with bounding boxes, layout collision audit, linked 3D model health/mass/parameters/BOM, and (with Pro/TOOLKIT v5) all displayed dimensions, notes, GD&T frames, and tables.",
            partial(inspect_drawing, runner=runner),
            {**DRAWING},
        ),
        binding(
            "query_drawing_items",
            "Search and filter items across a live Creo .drw or offline .dxf/.pdf drawing by keyword, tight tolerance threshold (max_tolerance_mm), ISO fits (e.g. H7), surface roughness (Ra), GD&T type, or view name.",
            partial(query_drawing_items, runner=runner),
            {
                **DRAWING,
                "file_path": STRING,
                "keyword": STRING,
                "view": STRING,
                "max_tolerance_mm": POSITIVE,
                "gtol_type": STRING,
                "only_fits": BOOLEAN,
                "only_roughness": BOOLEAN,
            },
        ),
        binding(
            "review_drawing",
            "Run the 3-layer mechanical engineering drawing audit (model-drawing sync, view/text collision, overall envelope dimensions, title block completeness, assembly BOM reconciliation, GD&T datum integrity, and technical notes completeness) on a live Creo .drw or offline .dxf/.pdf, returning a scored report with auto-fixable actions and optional annotated preview PNGs.",
            partial(review_drawing, runner=runner),
            {
                **DRAWING,
                "file_path": STRING,
                "standard": choices("GB", "ISO", "ANSI"),
                "sheet_size": choices("A4", "A3", "A2", "A1", "A0", "ANSI_A", "ANSI_B", "ANSI_C", "ANSI_D"),
                "scale": POSITIVE,
                "is_assembly": BOOLEAN,
                "output_directory": STRING,
                "export_for_vector_audit": BOOLEAN,
                "render_preview": BOOLEAN,
                "mass_tolerance_pct": POSITIVE,
                "envelope_tolerance_mm": POSITIVE,
            },
        ),
        binding(
            "apply_drawing_fixes",
            "Preview (dry_run=true default) or execute safe automatic fixes for auto-fixable findings from creo_review_drawing (title block sync, view collision rebalance, standard scale correction, projection_type option, default GB/ISO notes) and immediately re-audit.",
            partial(apply_drawing_fixes, runner=runner),
            {
                **DRAWING,
                "standard": choices("GB", "ISO", "ANSI"),
                "finding_ids": {"type": "array", "items": STRING},
                "dry_run": BOOLEAN,
                "confirm": BOOLEAN,
            },
            writes=True,
        ),
    )
    return {entry.tool.name: entry for entry in entries}
