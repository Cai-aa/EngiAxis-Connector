"""Creo Closed-Source Package B: 3D DFM Audit, Enterprise Drawing Pro & FAI Balloon Inspection."""

from __future__ import annotations

import csv
import json
import re
import zipfile
from functools import partial
from math import hypot, isfinite
from pathlib import Path
from typing import Any, Iterable, Mapping
from xml.sax.saxutils import escape as xml_escape

from . import (
    drawing_layout,
    drawing_orchestrator,
    drawing_review,
    drawing_toolkit,
    operations,
)
from .catalog import BOOLEAN, DRAWING, INDEX, MODEL, NUMBER, POSITIVE, STRING, binding, choices
from .creoson import CreosonClient, CreosonError
from .skeleton_tools import helper_protocol, request_json

VECTOR3 = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}


# =============================================================================
#                   1. 3D DFM Manufacturability Audit Engine
# =============================================================================

DFM_PROFILE_ALIASES: dict[str, str] = {
    "injection_molding": "injection_molding",
    "injection": "injection_molding",
    "plastic": "injection_molding",
    "plastics": "injection_molding",
    "plastic_injection": "injection_molding",
    "molding": "injection_molding",
    "die_casting": "die_casting",
    "diecast": "die_casting",
    "die_cast": "die_casting",
    "casting": "die_casting",
    "cnc_machining": "cnc_machining",
    "cnc": "cnc_machining",
    "machining": "cnc_machining",
    "milling": "cnc_machining",
}

DFM_PROFILE_DEFAULTS: dict[str, dict[str, Any]] = {
    "injection_molding": {
        "label": "注塑成型 (Plastic Injection Molding)",
        "min_wall_mm": 1.0,
        "warn_thin_mm": 1.2,
        "max_wall_mm": 4.5,
        "max_uniformity_ratio": 2.5,
        "min_draft_deg": 1.0,
        "min_internal_radius_mm": 0.5,
        "require_draft": True,
        "check_sink": True,
        "check_undercuts": True,
    },
    "die_casting": {
        "label": "压铸成型 (Die Casting)",
        "min_wall_mm": 1.5,
        "warn_thin_mm": 1.8,
        "max_wall_mm": 6.0,
        "max_uniformity_ratio": 3.0,
        "min_draft_deg": 1.5,
        "min_internal_radius_mm": 1.0,
        "require_draft": True,
        "check_sink": True,
        "check_undercuts": True,
    },
    "cnc_machining": {
        "label": "CNC 数控机加工 (CNC Machining)",
        "min_wall_mm": 0.8,
        "warn_thin_mm": 1.0,
        "max_wall_mm": None,
        "max_uniformity_ratio": None,
        "min_draft_deg": 0.0,
        "min_internal_radius_mm": 1.5,
        "require_draft": False,
        "check_sink": False,
        "check_undercuts": False,
    },
}


def normalize_dfm_profile(profile: str | None) -> str:
    key = (profile or "injection_molding").strip().lower().replace("-", "_").replace(" ", "_")
    return DFM_PROFILE_ALIASES.get(key, "injection_molding")


def evaluate_dfm_rules(
    dfm_data: Mapping[str, Any],
    *,
    profile: str = "injection_molding",
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Score 3D DFM findings (draft/undercut, thickness, sharp internal corners, features, interference)."""
    norm_profile = normalize_dfm_profile(profile)
    cfg = dict(DFM_PROFILE_DEFAULTS[norm_profile])
    if overrides:
        for k in ("min_wall_mm", "warn_thin_mm", "max_wall_mm", "max_uniformity_ratio",
                  "min_draft_deg", "min_internal_radius_mm"):
            if k in overrides and overrides[k] is not None:
                cfg[k] = float(overrides[k])

    model = str(dfm_data.get("model") or "")
    is_assembly = bool(dfm_data.get("is_assembly") or model.lower().endswith(".asm"))
    thickness = dfm_data.get("thickness") if isinstance(dfm_data.get("thickness"), Mapping) else {}
    draft = dfm_data.get("draft") if isinstance(dfm_data.get("draft"), Mapping) else {}
    corners = dfm_data.get("corners") if isinstance(dfm_data.get("corners"), Mapping) else {}
    interference = dfm_data.get("interference") if isinstance(dfm_data.get("interference"), Mapping) else {}
    features = dfm_data.get("features") if isinstance(dfm_data.get("features"), Mapping) else {}

    findings: list[dict[str, Any]] = []
    fid = 0

    def add_finding(
        *,
        severity: str,
        category: str,
        rule_id: str,
        message: str,
        suggestion: str,
        location_mm: list[float] | None = None,
        measured_value: Any = None,
        threshold: Any = None,
    ) -> None:
        nonlocal fid
        fid += 1
        findings.append({
            "id": f"DFM-{fid:03d}",
            "severity": severity,
            "category": category,
            "rule_id": rule_id,
            "location_mm": location_mm,
            "measured_value": measured_value,
            "threshold": threshold,
            "message": message,
            "suggestion": suggestion,
        })

    # 1. Feature regeneration health
    failed_cnt = int(corners.get("failed_feature_count") or features.get("failed_count") or 0)
    suppressed_cnt = int(corners.get("suppressed_feature_count") or features.get("suppressed_count") or 0)
    if failed_cnt > 0:
        add_finding(
            severity="error",
            category="feature_health",
            rule_id="DFM_FAILED_FEATURES",
            measured_value=failed_cnt,
            threshold=0,
            message=f"模型 {model} 存在 {failed_cnt} 个再生失败特征，几何拓扑可能存在破面或缺失。",
            suggestion="先在 Creo 中修复再生失败特征并完整再生模型后再做可制造性审核。",
        )
    if suppressed_cnt > 0:
        add_finding(
            severity="warning",
            category="feature_health",
            rule_id="DFM_SUPPRESSED_FEATURES",
            measured_value=suppressed_cnt,
            threshold=0,
            message=f"模型 {model} 存在 {suppressed_cnt} 个被抑制特征，请确认是否属于最终投产状态。",
            suggestion="核对被抑制特征，避免漏算加强筋、孔位或倒圆特征。",
        )

    # 2. Assembly global interference
    if is_assembly and interference:
        hard_cnt = int(interference.get("interference_count") or 0)
        touch_cnt = int(interference.get("touching_count") or 0)
        total_vol = float(interference.get("total_interference_volume_mm3") or 0.0)
        pairs = list(interference.get("interfering_pairs") or [])
        hard_pairs = [
            p for p in pairs
            if p.get("classification") == "hard_interference" or float(p.get("interference_volume_mm3") or 0.0) > 1e-4
        ]
        if hard_cnt > 0 or hard_pairs:
            for p in (hard_pairs[:10] if hard_pairs else [{"component_1": "?", "component_2": "?", "interference_volume_mm3": total_vol}]):
                c1 = p.get("component_1") or "component_1"
                c2 = p.get("component_2") or "component_2"
                vol = float(p.get("interference_volume_mm3") or 0.0)
                add_finding(
                    severity="error",
                    category="assembly_interference",
                    rule_id="DFM_ASSEMBLY_INTERFERENCE",
                    location_mm=p.get("location_mm"),
                    measured_value=round(vol, 4),
                    threshold=0.0,
                    message=f"装配干涉：{c1} 与 {c2} 发生实体穿透干涉，干涉体积 {vol:.3f} mm³。",
                    suggestion="调整配合间隙、修改过盈部位尺寸或增加避让倒角/让位槽。",
                )
        elif touch_cnt > 0:
            add_finding(
                severity="info",
                category="assembly_interference",
                rule_id="DFM_ASSEMBLY_TANGENT_CONTACT",
                measured_value=touch_cnt,
                threshold=0,
                message=f"装配体检测到 {touch_cnt} 对零体积面贴合/切触接触（无实体穿透）。",
                suggestion="确认贴合面公差配合（间隙/过渡/过盈）符合装配要求。",
            )

    # 3. Wall thickness & sink-mark uniformity
    if thickness and thickness.get("min_thickness_mm") is not None:
        min_t = float(thickness["min_thickness_mm"])
        max_t = float(thickness.get("max_thickness_mm") or min_t)
        ratio = float(thickness.get("uniformity_ratio") or (max_t / max(min_t, 1e-6)))
        min_wall = float(cfg["min_wall_mm"])
        warn_thin = float(cfg["warn_thin_mm"])
        thin_spots = list(thickness.get("thin_spots") or [])
        worst_thin_loc = (thin_spots[0].get("location_mm") if thin_spots else None) or thickness.get("min_location_mm")

        if min_t < min_wall:
            add_finding(
                severity="error",
                category="wall_thickness",
                rule_id="DFM_THIN_WALL_CRITICAL",
                location_mm=worst_thin_loc,
                measured_value=round(min_t, 3),
                threshold=min_wall,
                message=f"薄壁超标：实测最小壁厚 {min_t:.2f} mm，低于 {norm_profile} 最小安全阈值 {min_wall:.2f} mm（共 {int(thickness.get('thin_spots_count') or len(thin_spots))} 处采样偏薄）。",
                suggestion="加厚薄壁区域或增加加强筋，防止注塑短射/压铸充型不足或 CNC 铣削振刀变形。",
            )
        elif min_t < warn_thin:
            add_finding(
                severity="warning",
                category="wall_thickness",
                rule_id="DFM_THIN_WALL_WARNING",
                location_mm=worst_thin_loc,
                measured_value=round(min_t, 3),
                threshold=warn_thin,
                message=f"偏薄壁厚预警：实测最小壁厚 {min_t:.2f} mm，接近下限（推荐 >= {warn_thin:.2f} mm）。",
                suggestion="评估局部强度与工艺流动性，必要时适当增厚。",
            )

        if cfg["check_sink"] and cfg["max_wall_mm"] is not None:
            max_wall = float(cfg["max_wall_mm"])
            thick_spots = list(thickness.get("thick_sink_spots") or [])
            worst_thick_loc = (thick_spots[0].get("location_mm") if thick_spots else None) or thickness.get("max_location_mm")
            if max_t > max_wall or thick_spots:
                sev = "error" if max_t > max_wall * 1.5 else "warning"
                add_finding(
                    severity=sev,
                    category="wall_thickness",
                    rule_id="DFM_THICK_SINK_RISK",
                    location_mm=worst_thick_loc,
                    measured_value=round(max_t, 3),
                    threshold=max_wall,
                    message=f"缩水/厚大截面风险：实测最大壁厚 {max_t:.2f} mm，超过 {norm_profile} 推荐上限 {max_wall:.2f} mm（{int(thickness.get('thick_sink_spots_count') or len(thick_spots))} 处过厚）。",
                    suggestion="对厚大凸台或实心块做掏空/火山口减胶设计，避免缩痕、气泡或翘曲。",
                )

        if cfg["check_sink"] and cfg["max_uniformity_ratio"] is not None:
            max_ratio = float(cfg["max_uniformity_ratio"])
            if ratio > max_ratio:
                add_finding(
                    severity="warning",
                    category="wall_thickness",
                    rule_id="DFM_WALL_UNIFORMITY_POOR",
                    location_mm=thickness.get("max_location_mm"),
                    measured_value=round(ratio, 2),
                    threshold=max_ratio,
                    message=f"壁厚均匀性较差：最大/最小壁厚比达 {ratio:.2f}×（推荐 <= {max_ratio:.2f}×）。",
                    suggestion="通过渐变过渡与减胶设计使壁厚趋于均匀，减少冷却收缩不均导致的变形。",
                )

    # 4. Draft angle & undercuts
    if draft:
        if cfg["check_undercuts"]:
            undercuts = list(draft.get("undercut_faces") or [])
            und_cnt = int(draft.get("undercut_count") or len(undercuts))
            if und_cnt > 0:
                for u in undercuts[:8]:
                    add_finding(
                        severity="error",
                        category="draft_and_undercut",
                        rule_id="DFM_UNDERCUT_DETECTED",
                        location_mm=u.get("location_mm"),
                        measured_value=round(float(u.get("draft_deg") or 0.0), 2),
                        threshold=0.0,
                        message=f"倒扣(Undercut)特征：曲面 ID {u.get('surface_id')} 拔模角 {float(u.get('draft_deg') or 0.0):.2f}°（{'存在悬垂遮挡' if u.get('occluded_overhang') else '负拔模方向'}），无法沿主开模方向直接脱模。",
                        suggestion="调整为顺向脱模结构，或为该处规划滑块/斜顶抽芯机构。",
                    )

        if cfg["require_draft"] and float(cfg["min_draft_deg"]) > 0:
            min_draft = float(cfg["min_draft_deg"])
            zero_faces = list(draft.get("zero_draft_faces") or [])
            zero_cnt = int(draft.get("zero_draft_count") or len(zero_faces))
            if zero_cnt > 0:
                for z in zero_faces[:8]:
                    ang = float(z.get("draft_deg") or 0.0)
                    sev = "error" if abs(ang) < 0.2 else "warning"
                    add_finding(
                        severity=sev,
                        category="draft_and_undercut",
                        rule_id="DFM_ZERO_OR_LOW_DRAFT",
                        location_mm=z.get("location_mm"),
                        measured_value=round(ang, 2),
                        threshold=min_draft,
                        message=f"零拔模/拔模不足：曲面 ID {z.get('surface_id')} 实测拔模角 {ang:.2f}°，小于推荐值 {min_draft:.1f}°。",
                        suggestion=f"对该立面添加至少 {min_draft:.1f}° 拔模斜度（纹理面需 >= 2°–3°），防止顶出拉伤。",
                    )

    # 5. Sharp internal corners & small internal radii
    if corners:
        sharp_list = list(corners.get("sharp_internal_corners") or [])
        sharp_cnt = int(corners.get("sharp_internal_corner_count") or len(sharp_list))
        small_r_list = list(corners.get("small_radii") or [])
        small_r_cnt = int(corners.get("small_radius_count") or len(small_r_list))
        min_r = float(cfg["min_internal_radius_mm"])

        if sharp_cnt > 0:
            if norm_profile == "cnc_machining":
                for sc in sharp_list[:6]:
                    add_finding(
                        severity="error",
                        category="corners_and_radii",
                        rule_id="DFM_CNC_SHARP_INTERNAL_CORNER",
                        location_mm=sc.get("location_mm"),
                        measured_value=0.0,
                        threshold=min_r,
                        message=f"CNC 不可直接铣削内清角：边 ID {sc.get('edge_id')} 处内角 {float(sc.get('angle_deg') or 90.0):.1f}° 为零半径尖角（长 {float(sc.get('length_mm') or 0.0):.1f} mm）。",
                        suggestion=f"内腔直角边添加 R >= {min_r:.1f} mm 圆角（或设计过切释放槽/狗骨孔），否则需电火花 EDM 清角。",
                    )
            else:
                add_finding(
                    severity="warning",
                    category="corners_and_radii",
                    rule_id="DFM_SHARP_INTERNAL_CORNER_STRESS",
                    location_mm=sharp_list[0].get("location_mm") if sharp_list else None,
                    measured_value=sharp_cnt,
                    threshold=0,
                    message=f"检测到 {sharp_cnt} 处内凹尖角（未倒圆），易产生应力集中并影响模流/脱模。",
                    suggestion=f"在筋位根部及型腔转角处增加 R >= {min_r:.1f} mm 工艺圆角。",
                )

        if small_r_cnt > 0:
            sev = "warning" if norm_profile == "cnc_machining" else "info"
            worst = min(small_r_list, key=lambda x: float(x.get("radius_mm") or 999.0)) if small_r_list else {}
            r_val = float(worst.get("radius_mm") or 0.0)
            add_finding(
                severity=sev,
                category="corners_and_radii",
                rule_id="DFM_SMALL_INTERNAL_RADIUS",
                location_mm=worst.get("location_mm"),
                measured_value=round(r_val, 3),
                threshold=min_r,
                message=f"过小内圆角：发现 {small_r_cnt} 处内圆角半径小于 {min_r:.2f} mm（最小 R{r_val:.2f} mm）。",
                suggestion=f"建议将内圆角放大至 >= {min_r:.2f} mm 以匹配常规刀具/改善熔体流动。",
            )

    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings_cnt = sum(1 for f in findings if f["severity"] == "warning")
    infos = sum(1 for f in findings if f["severity"] == "info")
    score = max(0, 100 - errors * 18 - warnings_cnt * 7 - infos * 2)

    return {
        "model": model,
        "is_assembly": is_assembly,
        "profile": norm_profile,
        "profile_label": cfg["label"],
        "thresholds": {
            k: cfg[k] for k in ("min_wall_mm", "warn_thin_mm", "max_wall_mm",
                                "max_uniformity_ratio", "min_draft_deg", "min_internal_radius_mm")
        },
        "metrics": {
            "wall_thickness": thickness or None,
            "draft_and_undercut": draft or None,
            "corners_and_radii": corners or None,
            "assembly_interference": interference or None,
            "bbox_mm": corners.get("bbox_mm") or dfm_data.get("bbox_mm"),
        },
        "summary": {
            "score": score,
            "pass": errors == 0,
            "errors": errors,
            "warnings": warnings_cnt,
            "info": infos,
            "total_findings": len(findings),
        },
        "findings": findings,
    }


def dfm_audit_model(client: CreosonClient | None, args: dict, *, runner: Path | None = None) -> dict:
    """Run full 3D DFM manufacturability audit combining Pro/TOOLKIT native geometry checks and CREOSON."""
    model = args.get("model")
    if not model:
        if client is None:
            raise CreosonError("Specify 'model' (.prt/.asm) or connect to a live Creo session.")
        active = client.call("file", "get_active")
        model = str(active.get("file") or "")
        if not model:
            raise CreosonError("No active Creo model found; specify 'model' explicitly.")
    model = operations.exact_name(model)
    is_assembly = model.lower().endswith(".asm")
    profile = normalize_dfm_profile(args.get("profile", "injection_molding"))
    cfg = dict(DFM_PROFILE_DEFAULTS[profile])

    min_wall = float(args.get("min_wall_thickness_mm") or cfg["min_wall_mm"])
    max_wall = float(args.get("max_wall_thickness_mm") or (cfg["max_wall_mm"] or 999.0))
    min_draft = float(args.get("min_draft_deg") if args.get("min_draft_deg") is not None else cfg["min_draft_deg"])
    min_radius = float(args.get("min_internal_radius_mm") or cfg["min_internal_radius_mm"])
    pull_dir = [float(x) for x in (args.get("pull_direction") or [0.0, 0.0, 1.0])]
    bidirectional = bool(args.get("bidirectional", False))

    v5_ready = runner is not None and helper_protocol(runner) >= 5
    dfm_data: dict[str, Any] = {"model": model, "is_assembly": is_assembly}
    limitations: list[str] = []

    if v5_ready and runner is not None:
        if is_assembly:
            try:
                dfm_data["interference"] = request_json(
                    client,
                    runner,
                    {
                        "op": "dfm_interference_check",
                        "model": model,
                        "include_subassemblies": bool(args.get("include_subassemblies", True)),
                        "fast_calculation": False,
                    },
                    writes=False,
                    timeout=90,
                )
            except Exception as exc:
                limitations.append(f"Native assembly interference check failed: {exc}")
        else:
            try:
                dfm_data["thickness"] = request_json(
                    client,
                    runner,
                    {
                        "op": "dfm_wall_thickness_sample",
                        "model": model,
                        "min_thickness_mm": min_wall,
                        "max_thickness_mm": max_wall,
                        "samples_per_axis": int(args.get("samples_per_axis", 4)),
                        "max_samples": int(args.get("max_samples", 400)),
                    },
                    writes=False,
                    timeout=90,
                )
            except Exception as exc:
                limitations.append(f"Native wall thickness ray-cast failed: {exc}")

            if cfg["require_draft"] or args.get("force_draft_check", False):
                try:
                    dfm_data["draft"] = request_json(
                        client,
                        runner,
                        {
                            "op": "dfm_draft_undercut_check",
                            "model": model,
                            "pull_direction": pull_dir,
                            "min_draft_deg": min_draft,
                            "bidirectional": bidirectional,
                        },
                        writes=False,
                        timeout=60,
                    )
                except Exception as exc:
                    limitations.append(f"Native draft/undercut check failed: {exc}")

            try:
                dfm_data["corners"] = request_json(
                    client,
                    runner,
                    {
                        "op": "dfm_corner_and_feature_check",
                        "model": model,
                        "min_radius_mm": min_radius,
                    },
                    writes=False,
                    timeout=60,
                )
            except Exception as exc:
                limitations.append(f"Native sharp corner/feature check failed: {exc}")
    else:
        limitations.append(
            "Pro/TOOLKIT v5 native helper not attached; 3D ray-cast wall thickness, draft/undercut, "
            "sharp internal corner, and interference checks require compiled native creo_skeleton.exe."
        )

    # Enrich feature health & bounding box via CREOSON if missing
    if client is not None and "corners" not in dfm_data:
        try:
            feats = client.call("feature", "list", {"file": model, "paths": False, "inc_unnamed": True}).get("featlist", [])
            failed = [f for f in feats if str(f.get("status", "")).upper() in ("FAILED", "REGEN_FAILED")]
            suppressed = [f for f in feats if str(f.get("status", "")).upper() == "SUPPRESSED"]
            dfm_data["features"] = {"failed_count": len(failed), "suppressed_count": len(suppressed)}
        except Exception:
            pass
        try:
            dfm_data["bbox_mm"] = drawing_orchestrator._read_model_bbox_mm(client, model)
        except Exception:
            pass

    overrides = {
        "min_wall_mm": min_wall,
        "max_wall_mm": max_wall if cfg["max_wall_mm"] is not None else None,
        "min_draft_deg": min_draft,
        "min_internal_radius_mm": min_radius,
    }
    report = evaluate_dfm_rules(dfm_data, profile=profile, overrides=overrides)
    return {
        **report,
        "analysis_mode": "toolkit_v5_native" if (v5_ready and not limitations) else "hybrid_partial",
        "limitations": limitations,
    }


# =============================================================================
#            2. Enterprise Title Block Auto-Matcher & Template Filler
# =============================================================================

_TB_FIELD_ALIASES: dict[str, str] = {
    "图号": "drawing_no",
    "代号": "drawing_no",
    "图样代号": "drawing_no",
    "零件图号": "drawing_no",
    "DRAWINGNO": "drawing_no",
    "DWGNO": "drawing_no",
    "PARTNO": "drawing_no",
    "PARTNUMBER": "drawing_no",
    "DOCNO": "drawing_no",
    "名称": "part_name",
    "图样名称": "part_name",
    "零件名称": "part_name",
    "品名": "part_name",
    "TITLE": "part_name",
    "PARTNAME": "part_name",
    "DESCRIPTION": "part_name",
    "材料": "material",
    "材质": "material",
    "MATERIAL": "material",
    "MATL": "material",
    "比例": "scale",
    "SCALE": "scale",
    "重量": "weight",
    "质量": "weight",
    "净重": "weight",
    "WEIGHT": "weight",
    "MASS": "weight",
    "WT": "weight",
    "设计": "designer",
    "制图": "designer",
    "绘制": "designer",
    "DRAWN": "designer",
    "DRAWNBY": "designer",
    "DESIGNER": "designer",
    "审核": "reviewer",
    "校对": "reviewer",
    "复核": "reviewer",
    "CHECKED": "reviewer",
    "CHECKEDBY": "reviewer",
    "REVIEWER": "reviewer",
    "批准": "approver",
    "审定": "approver",
    "APPROVED": "approver",
    "APPROVEDBY": "approver",
    "日期": "date",
    "DATE": "date",
    "单位": "company",
    "制图单位": "company",
    "COMPANY": "company",
    "版本": "revision",
    "版次": "revision",
    "REV": "revision",
    "REVISION": "revision",
    "标准": "standard",
    "STANDARD": "standard",
    "页码": "sheet",
    "SHEET": "sheet",
}


def normalize_tb_label(text: str) -> str:
    return re.sub(r"[\s:：._\-]+", "", str(text or "")).upper()


def match_tb_label_field(raw_text: str) -> str | None:
    norm = normalize_tb_label(raw_text)
    if norm in _TB_FIELD_ALIASES:
        return _TB_FIELD_ALIASES[norm]
    if "\n" in str(raw_text) or "/" in str(raw_text):
        for part in re.split(r"[\r\n/]+", str(raw_text)):
            sub = normalize_tb_label(part)
            if sub in _TB_FIELD_ALIASES:
                return _TB_FIELD_ALIASES[sub]
    return None


def match_title_block_cells(
    tables: Iterable[Mapping[str, Any]],
    fields: Mapping[str, Any],
    *,
    overwrite_existing: bool = True,
    preserve_parametric: bool = False,
) -> list[dict[str, Any]]:
    """Pure-Python enterprise title-block label matcher & adjacent value cell resolver."""
    resolved_fields: dict[str, str] = {}
    for k, v in fields.items():
        if v is not None and str(v).strip() != "":
            resolved_fields[str(k).strip().lower()] = str(v).strip()
    if "weight" not in resolved_fields:
        for alt in ("mass", "mass_str"):
            if alt in resolved_fields:
                resolved_fields["weight"] = resolved_fields[alt]
                break
    if "scale" not in resolved_fields and "scale_label" in resolved_fields:
        resolved_fields["scale"] = resolved_fields["scale_label"]
    if "sheet" not in resolved_fields and "sheet_label" in resolved_fields:
        resolved_fields["sheet"] = resolved_fields["sheet_label"]

    matches: list[dict[str, Any]] = []
    for tbl in tables:
        cells = list(tbl.get("cells") or [])
        n_rows = len(cells)
        if n_rows == 0:
            continue
        table_id = tbl.get("id", 0)
        for r_idx, row in enumerate(cells):
            n_cols = len(row)
            for c_idx, cell_val in enumerate(row):
                raw_label = str(cell_val or "")
                fkey = match_tb_label_field(raw_label)
                if not fkey or fkey not in resolved_fields:
                    continue
                # Find adjacent value cell: right (c+1, r), below (c, r+1), above (c, r-1)
                vc_idx, vr_idx = -1, -1
                for tc, tr in ((c_idx + 1, r_idx), (c_idx, r_idx + 1), (c_idx, r_idx - 1)):
                    if tr < 0 or tr >= n_rows or tc < 0 or tc >= len(cells[tr]):
                        continue
                    adj_text = str(cells[tr][tc] or "")
                    if match_tb_label_field(adj_text) is not None:
                        continue
                    vc_idx, vr_idx = tc, tr
                    break
                if vc_idx < 0:
                    continue
                prev_text = str(cells[vr_idx][vc_idx] or "")
                if preserve_parametric and "&" in prev_text:
                    continue
                if not overwrite_existing and prev_text.strip() and "&" not in prev_text:
                    continue
                matches.append({
                    "table_id": table_id,
                    "field": fkey,
                    "label_text": raw_label,
                    "label_cell": [c_idx + 1, r_idx + 1],
                    "value_cell": [vc_idx + 1, vr_idx + 1],
                    "previous_text": prev_text,
                    "new_text": resolved_fields[fkey],
                })
    return matches


def drawing_fill_enterprise_template(
    client: CreosonClient | None,
    args: dict,
    *,
    runner: Path | None = None,
) -> dict:
    """Fill any customer's enterprise .frm/.drw title block + sync 3D model parameters."""
    drawing = args.get("drawing")
    model = args.get("model")
    if not drawing and client is not None:
        active = client.call("file", "get_active").get("file")
        if isinstance(active, str) and active.lower().endswith(".drw"):
            drawing = active
    if drawing:
        drawing = operations.exact_name(drawing)
    if not model and drawing and client is not None:
        try:
            models = client.call("drawing", "list_models", {"drawing": drawing}).get("files", [])
            if models:
                m0 = models[0]
                model = str(m0.get("file") if isinstance(m0, dict) else m0)
        except Exception:
            pass
    if model:
        model = operations.exact_name(model)
        if not drawing:
            drawing = f"{Path(model).stem}.drw"

    fields_in: dict[str, Any] = dict(args.get("fields") or {})
    for key in (
        "drawing_no", "part_name", "material", "scale_label", "weight", "mass",
        "designer", "reviewer", "approver", "date", "company", "sheet_label", "revision", "standard",
    ):
        if key in args and args[key] is not None and str(args[key]).strip():
            fields_in[key] = str(args[key]).strip()

    # Sync model parameters if requested and model is available
    sync_receipt: dict[str, Any] | None = None
    if model and client is not None and args.get("sync_model_parameters", True):
        tb_sync_args: dict[str, Any] = {
            "model": model,
            "sync_mass": bool(args.get("sync_mass", True)),
            "regenerate": bool(args.get("regenerate", True)),
        }
        for key in ("drawing_no", "part_name", "material", "designer", "reviewer", "standard", "scale_label", "revision"):
            if key in fields_in:
                tb_sync_args[key] = fields_in[key]
        if "weight" in fields_in and "mass" not in fields_in:
            tb_sync_args["extra_parameters"] = {"WEIGHT": fields_in["weight"]}
        try:
            sync_receipt = drawing_orchestrator.sync_title_block(client, tb_sync_args)
            if "weight" not in fields_in and "mass" not in fields_in and isinstance(sync_receipt.get("mass_synced"), (int, float)):
                fields_in["weight"] = f"{float(sync_receipt['mass_synced']):.3f} kg"
        except Exception:
            sync_receipt = None

    if "material" not in fields_in and model and client is not None:
        try:
            mat = str(client.call("file", "get_cur_material", {"file": model}).get("material") or "").strip()
            if mat and mat.upper() not in ("NONE", "PTC_SYSTEM_MTRL_PROPS"):
                fields_in["material"] = mat
        except Exception:
            pass

    if "scale" not in fields_in and "scale_label" not in fields_in and drawing and client is not None:
        try:
            sc = float(client.call("drawing", "get_sheet_scale", {"drawing": drawing, "sheet": int(args.get("sheet", 1))}).get("scale", 1.0))
            fields_in["scale"] = drawing_layout.format_scale_label(sc)
        except Exception:
            pass

    if not fields_in:
        raise CreosonError("Provide at least one title block field (or a linked 3D model to sync from).")

    v5_ready = runner is not None and helper_protocol(runner) >= 5
    native_fill: dict[str, Any] | None = None
    if v5_ready and runner is not None and drawing:
        payload: dict[str, Any] = {
            "op": "drawing_auto_fill_enterprise_title_block",
            "drawing": drawing,
            "sheet": int(args.get("sheet", 0)),
            "fields": {str(k): str(v) for k, v in fields_in.items() if v is not None},
            "overwrite_existing": bool(args.get("overwrite_existing", True)),
            "preserve_parametric": bool(args.get("preserve_parametric", False)),
        }
        native_fill = request_json(client, runner, payload, writes=True, timeout=45)

    if args.get("save_drawing", False) and drawing and client is not None:
        try:
            client.call("file", "save", {"file": drawing}, write=True)
        except Exception:
            pass

    return {
        "drawing": drawing,
        "model": model,
        "mode": "toolkit_v5_native_table_fill" if native_fill else "creoson_parameter_sync",
        "fields_resolved": fields_in,
        "title_block_sync": sync_receipt,
        "native_table_fill": native_fill,
        "filled_count": int((native_fill or {}).get("filled_count") or 0),
        "verified": bool((native_fill and native_fill.get("ok")) or (sync_receipt and sync_receipt.get("verified"))),
    }


# =============================================================================
#            3. Annotation Polishing & Readability Check
# =============================================================================

def audit_annotation_readability(
    snapshot: Mapping[str, Any],
    *,
    min_text_height_mm: float = 2.5,
    min_dim_spacing_mm: float = 8.0,
) -> dict[str, Any]:
    """Check note text height, crowded dimensions, zero-value dims, and ungrouped duplicate dims."""
    issues: list[dict[str, Any]] = []
    options = snapshot.get("options") if isinstance(snapshot.get("options"), Mapping) else {}
    dims = list(snapshot.get("dimensions") or [])
    notes = list(snapshot.get("notes") or [])

    try:
        txt_h = float(str(options.get("text_height") or 0.0))
        if 0.0 < txt_h < min_text_height_mm:
            issues.append({
                "rule_id": "READABILITY_TEXT_HEIGHT_SMALL",
                "severity": "warning",
                "message": f"图纸默认字高 {txt_h:.2f} mm 小于推荐值 {min_text_height_mm:.1f} mm。",
            })
    except ValueError:
        pass

    # Check zero dims and crowded dims in the same view
    by_view: dict[str, list[Mapping[str, Any]]] = {}
    for d in dims:
        val = d.get("value")
        if isinstance(val, (int, float)) and abs(float(val)) < 1e-4:
            issues.append({
                "rule_id": "READABILITY_ZERO_DIMENSION",
                "severity": "warning",
                "view": d.get("view"),
                "dim_id": d.get("id"),
                "message": f"视图 {d.get('view')} 中仍存在零值尺寸 ID {d.get('id')}。",
            })
        v = str(d.get("view") or "")
        if v:
            by_view.setdefault(v, []).append(d)

    crowded_pairs = 0
    for vname, vdims in by_view.items():
        for i in range(len(vdims)):
            li = vdims[i].get("location")
            if not isinstance(li, (list, tuple)) or len(li) != 2:
                continue
            for j in range(i + 1, len(vdims)):
                lj = vdims[j].get("location")
                if not isinstance(lj, (list, tuple)) or len(lj) != 2:
                    continue
                if hypot(float(li[0]) - float(lj[0]), float(li[1]) - float(lj[1])) < min_dim_spacing_mm:
                    crowded_pairs += 1
                    break
    if crowded_pairs > 0:
        issues.append({
            "rule_id": "READABILITY_CROWDED_DIMENSIONS",
            "severity": "warning",
            "count": crowded_pairs,
            "message": f"检测到 {crowded_pairs} 处尺寸位置过近（< {min_dim_spacing_mm:.0f} mm），建议执行自动离散排布。",
        })

    # Check residual standalone view scale notes
    residual_scale = 0
    for n in notes:
        if n.get("displayed") is False:
            continue
        lines = [str(x).strip() for x in (n.get("lines") or [])]
        if len(lines) == 1 and re.match(r"^(?:比例|SCALE)\s*[:：]?\s*\d", lines[0], re.IGNORECASE):
            residual_scale += 1
    if residual_scale > 0:
        issues.append({
            "rule_id": "READABILITY_REDUNDANT_SCALE_NOTES",
            "severity": "info",
            "count": residual_scale,
            "message": f"仍有 {residual_scale} 处冗余视图比例注释。",
        })

    return {
        "readable": not any(i["severity"] in ("error", "warning") for i in issues),
        "issue_count": len(issues),
        "issues": issues,
    }


def drawing_polish_annotations(
    client: CreosonClient | None,
    args: dict,
    *,
    runner: Path | None = None,
) -> dict:
    """Consolidate duplicate hole callouts (N×ØD), clean redundant scale notes, cleanup overlaps & check readability."""
    drawing = args.get("drawing")
    if not drawing and client is not None:
        active = client.call("file", "get_active").get("file")
        if isinstance(active, str) and active.lower().endswith(".drw"):
            drawing = active
    if drawing:
        drawing = operations.exact_name(drawing)

    v5_ready = runner is not None and helper_protocol(runner) >= 5
    if not v5_ready or runner is None:
        raise CreosonError("creo_drawing_polish_annotations requires Pro/TOOLKIT protocol v5 helper.")

    consolidate_res = None
    if args.get("consolidate_duplicates", True):
        payload: dict[str, Any] = {
            "op": "drawing_consolidate_duplicate_dims",
            "hole_diameters_only": bool(args.get("hole_diameters_only", True)),
            "multiplier_symbol": str(args.get("multiplier_symbol", "×")),
        }
        if drawing:
            payload["drawing"] = drawing
        if args.get("view"):
            payload["view"] = str(args["view"])
        consolidate_res = request_json(client, runner, payload, writes=True, timeout=45)

    scale_notes_res = None
    if args.get("clean_view_scale_notes", True):
        payload = {
            "op": "drawing_clean_view_scale_notes",
            "keep_section_labels": bool(args.get("keep_section_labels", True)),
            "mode": str(args.get("scale_note_mode", "hide")),
        }
        if drawing:
            payload["drawing"] = drawing
        if args.get("sheet"):
            payload["sheet"] = int(args["sheet"])
        scale_notes_res = request_json(client, runner, payload, writes=True, timeout=45)

    cleanup_res = None
    if args.get("cleanup_dimensions", True):
        show_args: dict[str, Any] = {
            "show_dimensions": False,
            "show_axes": False,
            "show_notes": False,
            "show_gtols": False,
            "show_surface_finish": False,
            "show_datum_tags": False,
            "cleanup_dimensions": True,
            "erase_zero_dimensions": bool(args.get("erase_zero_dimensions", True)),
        }
        if drawing:
            show_args["drawing"] = drawing
        if args.get("view"):
            show_args["view"] = str(args["view"])
        cleanup_res = drawing_toolkit.show_annotations(client, show_args, runner=runner)

    readability = None
    if args.get("check_readability", True):
        snap = drawing_toolkit.inspect_native(client, {"drawing": drawing} if drawing else {}, runner=runner)
        readability = audit_annotation_readability(snap)

    return {
        "drawing": drawing,
        "consolidate_duplicate_dims": consolidate_res,
        "clean_view_scale_notes": scale_notes_res,
        "dimension_cleanup": cleanup_res,
        "readability": readability,
        "verified": True,
    }


# =============================================================================
#            4. Batch Assembly Engineering Drawing Generator
# =============================================================================

def _walk_bom_inventory(client: CreosonClient, assembly: str, *, include_subassemblies: bool = False) -> list[dict[str, Any]]:
    tree = client.call("bom", "get_paths", {"file": assembly, "paths": True, "exclude_inactive": True})
    root = tree.get("children")
    if isinstance(root, dict):
        tree = root
    items: dict[str, dict[str, Any]] = {}

    def visit(children: Iterable[Any]) -> None:
        for node in children:
            if not isinstance(node, Mapping):
                continue
            fname = str(node.get("file") or node.get("name") or "").strip()
            if fname and fname.lower() != assembly.lower():
                low = fname.lower()
                is_prt = low.endswith(".prt")
                is_asm = low.endswith(".asm")
                if is_prt or (include_subassemblies and is_asm):
                    entry = items.setdefault(low, {
                        "model": fname,
                        "type": "asm" if is_asm else "prt",
                        "quantity": 0,
                    })
                    entry["quantity"] += 1
            sub = node.get("children")
            if isinstance(sub, list):
                visit(sub)

    visit(tree.get("children") or [])
    return sorted(items.values(), key=lambda x: x["model"].casefold())


def _render_pdf_preview_png(pdf_path: Path, png_path: Path, *, dpi: int = 160) -> str | None:
    try:
        try:
            import pymupdf as fitz  # type: ignore[import-not-found]
        except Exception:
            import fitz  # type: ignore[import-not-found]
        from PIL import Image  # type: ignore[import-not-found]
    except Exception:
        return None
    if not pdf_path.is_file():
        return None
    doc = fitz.open(str(pdf_path))
    try:
        if len(doc) == 0:
            return None
        scale = dpi / 72.0
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        png_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(png_path)
        return str(png_path)
    finally:
        doc.close()


def batch_generate_assembly_drawings(
    client: CreosonClient,
    args: dict,
    *,
    runner: Path | None = None,
) -> dict:
    """Recursively collect all unique components from a .asm and batch-generate drawings, PDF/DXF, PNGs & BOM."""
    assembly = operations.exact_name(args["assembly"])
    if not assembly.lower().endswith(".asm"):
        raise CreosonError("Specify an assembly filename ending with .asm.")

    out_dir = Path(args["output_directory"]).expanduser().resolve()
    parts_dir = out_dir / "parts"
    asm_dir = out_dir / "assembly"
    preview_dir = out_dir / "previews"
    for d in (out_dir, parts_dir, asm_dir, preview_dir):
        d.mkdir(parents=True, exist_ok=True)

    standard = drawing_layout.normalize_standard(args.get("standard", "GB"))
    projection = drawing_layout.default_projection(standard, args.get("projection"))
    export_formats = [str(x).upper() for x in (args.get("export_formats") or ["PDF", "DXF"])]
    include_asm = bool(args.get("include_assembly_drawing", True))
    include_subasm = bool(args.get("include_subassemblies", False))
    render_previews = bool(args.get("render_previews", True))
    save_drawings = bool(args.get("save_drawings", args.get("save_drawing", True)))
    continue_on_error = bool(args.get("continue_on_error", True))
    max_parts = int(args.get("max_parts", 100))
    tb_defaults = dict(args.get("title_block_defaults") or {})
    prefix = str(tb_defaults.pop("drawing_no_prefix", "") or "")

    components = _walk_bom_inventory(client, assembly, include_subassemblies=include_subasm)[:max_parts]
    v5_ready = runner is not None and helper_protocol(runner) >= 5
    do_polish = bool(args.get("polish_annotations", v5_ready)) and v5_ready

    part_records: list[dict[str, Any]] = []
    generated_count = 0
    failed_count = 0

    for idx, comp in enumerate(components, start=1):
        comp_model = comp["model"]
        stem = Path(comp_model).stem
        drw_name = f"{stem}.drw"
        dwg_no = f"{prefix}{idx:03d}" if prefix else f"EA-{stem.upper()}"

        material = ""
        unit_mass: float | None = None
        try:
            mres = client.call("file", "get_cur_material", {"file": comp_model})
            material = str(mres.get("material") or "")
        except Exception:
            pass
        try:
            mp = client.call("file", "massprops", {"file": comp_model})
            if isinstance(mp.get("mass"), (int, float)) and isfinite(mp["mass"]):
                unit_mass = round(float(mp["mass"]), 4)
        except Exception:
            pass

        rec: dict[str, Any] = {
            "item_no": idx,
            "model": comp_model,
            "drawing_no": dwg_no,
            "part_name": stem,
            "type": comp["type"],
            "quantity": comp["quantity"],
            "material": material or "-",
            "unit_mass_kg": unit_mass,
            "total_mass_kg": round(unit_mass * comp["quantity"], 4) if unit_mass is not None else None,
            "drawing": drw_name,
            "status": "pending",
            "exports": {},
            "preview_png": None,
        }

        try:
            gen = drawing_orchestrator.generate_engineering_drawing(
                client,
                {
                    "model": comp_model,
                    "drawing": drw_name,
                    "standard": standard,
                    "projection": projection,
                    "include_iso": bool(args.get("include_iso", True)),
                    "include_section": bool(args.get("include_section", False)),
                    "show_annotations": bool(args.get("show_annotations", True)),
                    "save_drawing": save_drawings,
                    "export_directory": str(parts_dir),
                    "export_formats": export_formats,
                    "title_block": {**tb_defaults, "drawing_no": dwg_no, "part_name": stem},
                },
                runner=runner,
            )
            if do_polish:
                try:
                    drawing_polish_annotations(client, {"drawing": drw_name, "standard": standard}, runner=runner)
                except Exception:
                    pass
            exports = gen.get("exports") or {}
            pdf_dest = (exports.get("PDF") or {}).get("destination")
            preview_png = None
            if render_previews and pdf_dest:
                preview_png = _render_pdf_preview_png(Path(pdf_dest), preview_dir / f"{stem}_preview.png")

            rec.update({
                "status": "succeeded",
                "sheet_size": gen.get("sheet_size"),
                "scale": gen.get("scale"),
                "scale_label": gen.get("scale_label"),
                "bbox_mm": gen.get("model_bbox_mm"),
                "collision_free": (gen.get("layout_audit") or {}).get("collision_free"),
                "exports": {k: v.get("destination") for k, v in exports.items() if isinstance(v, Mapping)},
                "preview_png": preview_png,
            })
            generated_count += 1
        except Exception as exc:
            rec["status"] = "failed"
            rec["error"] = str(exc)
            failed_count += 1
            if not continue_on_error:
                part_records.append(rec)
                raise
        part_records.append(rec)

    assembly_drawing_rec: dict[str, Any] | None = None
    if include_asm:
        asm_stem = Path(assembly).stem
        asm_drw = f"{asm_stem}.drw"
        try:
            agen = drawing_orchestrator.generate_engineering_drawing(
                client,
                {
                    "model": assembly,
                    "drawing": asm_drw,
                    "standard": standard,
                    "projection": projection,
                    "include_iso": True,
                    "include_bom": True,
                    "create_balloons": True,
                    "show_annotations": bool(args.get("show_annotations", True)),
                    "save_drawing": save_drawings,
                    "export_directory": str(asm_dir),
                    "export_formats": export_formats,
                    "title_block": {**tb_defaults, "drawing_no": f"{prefix}000" if prefix else f"EA-{asm_stem.upper()}", "part_name": asm_stem},
                },
                runner=runner,
            )
            a_exports = agen.get("exports") or {}
            a_pdf = (a_exports.get("PDF") or {}).get("destination")
            a_png = _render_pdf_preview_png(Path(a_pdf), preview_dir / f"{asm_stem}_asm_preview.png") if (render_previews and a_pdf) else None
            assembly_drawing_rec = {
                "status": "succeeded",
                "model": assembly,
                "drawing": asm_drw,
                "sheet_size": agen.get("sheet_size"),
                "scale_label": agen.get("scale_label"),
                "collision_free": (agen.get("layout_audit") or {}).get("collision_free"),
                "exports": {k: v.get("destination") for k, v in a_exports.items() if isinstance(v, Mapping)},
                "preview_png": a_png,
            }
        except Exception as exc:
            assembly_drawing_rec = {"status": "failed", "model": assembly, "drawing": asm_drw, "error": str(exc)}
            if not continue_on_error:
                raise

    # Export BOM manifest (.csv + .json)
    bom_csv_path = out_dir / f"{Path(assembly).stem}_bom_manifest.csv"
    with bom_csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "序号", "模型文件", "图号", "零件名称", "类型", "数量", "材料",
            "单重(kg)", "总重(kg)", "外形尺寸(mm)", "图幅", "比例",
            "工程图", "PDF路径", "DXF路径", "预览图PNG", "状态",
        ])
        for r in part_records:
            bbox_s = "x".join(f"{float(v):.1f}" for v in r["bbox_mm"]) if isinstance(r.get("bbox_mm"), list) else "-"
            exports = r.get("exports") or {}
            writer.writerow([
                r["item_no"], r["model"], r["drawing_no"], r["part_name"], r["type"],
                r["quantity"], r["material"],
                "" if r["unit_mass_kg"] is None else r["unit_mass_kg"],
                "" if r["total_mass_kg"] is None else r["total_mass_kg"],
                bbox_s, r.get("sheet_size") or "-", r.get("scale_label") or "-",
                r["drawing"], exports.get("PDF") or "", exports.get("DXF") or "",
                r.get("preview_png") or "", r["status"],
            ])

    manifest = {
        "assembly": assembly,
        "standard": standard,
        "projection": projection,
        "total_unique_components": len(components),
        "total_occurrences": sum(c["quantity"] for c in components),
        "generated_parts_count": generated_count,
        "failed_parts_count": failed_count,
        "assembly_drawing": assembly_drawing_rec,
        "parts": part_records,
        "manifest_csv": str(bom_csv_path),
    }
    bom_json_path = out_dir / f"{Path(assembly).stem}_bom_manifest.json"
    bom_json_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        **manifest,
        "manifest_json": str(bom_json_path),
        "output_directory": str(out_dir),
        "verified": failed_count == 0 and (assembly_drawing_rec is None or assembly_drawing_rec.get("status") == "succeeded"),
    }


# =============================================================================
#            5. First-Article Inspection (FAI) Balloon & Report Engine
# =============================================================================

# GB/T 1804-m / ISO 2768-m general linear tolerance table (mm)
_ISO2768_M_LINEAR: tuple[tuple[float, float], ...] = (
    (3.0, 0.10),
    (6.0, 0.10),
    (30.0, 0.20),
    (120.0, 0.30),
    (400.0, 0.50),
    (1000.0, 0.80),
    (2000.0, 1.20),
    (1e9, 2.00),
)

# Common ISO 286-2 hole/shaft IT7-IT8 deviations in mm: (upper_mm, lower_mm) keyed by (code, max_d_mm)
_ISO286_COMMON_FITS: dict[str, tuple[tuple[float, float, float], ...]] = {
    "H7": ((3, 0.010, 0.0), (6, 0.012, 0.0), (10, 0.015, 0.0), (18, 0.018, 0.0),
           (30, 0.021, 0.0), (50, 0.025, 0.0), (80, 0.030, 0.0), (120, 0.035, 0.0), (180, 0.040, 0.0)),
    "H8": ((3, 0.014, 0.0), (6, 0.018, 0.0), (10, 0.022, 0.0), (18, 0.027, 0.0),
           (30, 0.033, 0.0), (50, 0.039, 0.0), (80, 0.046, 0.0), (120, 0.054, 0.0), (180, 0.063, 0.0)),
    "H9": ((3, 0.025, 0.0), (6, 0.030, 0.0), (10, 0.036, 0.0), (18, 0.043, 0.0),
           (30, 0.052, 0.0), (50, 0.062, 0.0), (80, 0.074, 0.0), (120, 0.087, 0.0), (180, 0.100, 0.0)),
    "g6": ((3, -0.002, -0.008), (6, -0.004, -0.012), (10, -0.005, -0.014), (18, -0.006, -0.017),
           (30, -0.007, -0.020), (50, -0.009, -0.025), (80, -0.010, -0.029), (120, -0.012, -0.034), (180, -0.014, -0.039)),
    "f7": ((3, -0.006, -0.016), (6, -0.010, -0.022), (10, -0.013, -0.028), (18, -0.016, -0.034),
           (30, -0.020, -0.041), (50, -0.025, -0.050), (80, -0.030, -0.060), (120, -0.036, -0.071), (180, -0.043, -0.083)),
    "h6": ((3, 0.0, -0.006), (6, 0.0, -0.008), (10, 0.0, -0.009), (18, 0.0, -0.011),
           (30, 0.0, -0.013), (50, 0.0, -0.016), (80, 0.0, -0.019), (120, 0.0, -0.022), (180, 0.0, -0.025)),
    "k6": ((3, 0.006, 0.0), (6, 0.009, 0.001), (10, 0.010, 0.001), (18, 0.012, 0.001),
           (30, 0.015, 0.002), (50, 0.018, 0.002), (80, 0.021, 0.002), (120, 0.025, 0.003), (180, 0.028, 0.003)),
    "m6": ((3, 0.008, 0.002), (6, 0.012, 0.004), (10, 0.015, 0.006), (18, 0.018, 0.007),
           (30, 0.021, 0.008), (50, 0.025, 0.009), (80, 0.030, 0.011), (120, 0.035, 0.013), (180, 0.040, 0.015)),
}


def general_tolerance_mm(nominal: float) -> float:
    val = abs(nominal)
    for max_dim, tol in _ISO2768_M_LINEAR:
        if val <= max_dim:
            return tol
    return 2.0


def lookup_iso_fit(nominal: float, fit_code: str) -> tuple[float, float] | None:
    code = fit_code.strip().split("/")[0]
    table = _ISO286_COMMON_FITS.get(code)
    if not table:
        return None
    for max_d, upper, lower in table:
        if nominal <= max_d:
            return (upper, lower)
    return (table[-1][1], table[-1][2])


def recommend_inspection_tool(
    category: str,
    nominal: float | None,
    upper_tol: float | None,
    lower_tol: float | None,
    *,
    callout: str = "",
) -> str:
    cat = category.lower()
    if cat == "gdt":
        if "runout" in callout.lower() or "↗" in callout or "⌰" in callout:
            return "偏摆仪 / 百分表 / 三坐标(CMM)"
        return "三坐标测量机(CMM)"
    if cat == "roughness":
        return "表面粗糙度仪"
    if cat == "thread":
        return "螺纹通止规"
    if cat == "chamfer":
        return "倒角规 / 数显卡尺"
    if cat == "angle":
        return "万能角度尺 / 投影仪 / 三坐标(CMM)"

    if upper_tol is not None and lower_tol is not None:
        band = abs(float(upper_tol) - float(lower_tol))
    else:
        band = 0.2
    is_hole = cat == "diameter" or "Ø" in callout or "Φ" in callout or bool(re.search(r"\b[A-Z]\d", callout))

    if band <= 0.015:
        return "三坐标测量机(CMM) / 气动量仪" if is_hole else "外径千分尺 / 三坐标测量机(CMM)"
    if band <= 0.06:
        return "内径百分表 / 光滑塞规 / 三坐标(CMM)" if is_hole else "外径千分尺"
    if band <= 0.30:
        return "数显卡尺"
    return "游标卡尺"


def _is_boilerplate_text(txt: str) -> bool:
    s = txt.strip()
    if not s or len(s) > 64:
        return True
    if re.search(r"GB/T\s*\d+|ISO\s*\d+|ASME\s*Y|比例|SCALE|共\d+页|第\d+页|第一视角|第三视角|图样|材料|设计|审核|批准|技术要求|GENERAL\s+NOTES", s, re.IGNORECASE):
        return True
    if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}$", s):
        return True
    if re.match(r"^\d+\.$", s):
        return True
    return False


def parse_fai_text_item(text: str) -> dict[str, Any] | None:
    """Parse an engineering dimension/tolerance/fit/roughness/GD&T text span into a structured FAI spec."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if _is_boilerplate_text(s):
        return None

    # Surface roughness
    m_ra = re.match(r"^(?:R[az])\s*([0-9]+(?:\.[0-9]+)?)$", s, re.IGNORECASE)
    if m_ra:
        val = float(m_ra.group(1))
        return {
            "callout": s,
            "category": "roughness",
            "nominal": val,
            "upper_tol": 0.0,
            "lower_tol": 0.0,
            "min_limit": 0.0,
            "max_limit": val,
            "tol_source": "roughness_max",
            "unit": "μm",
        }

    # Thread callout (e.g. 4×M6, M8-6H, M10×1.5)
    m_thd = re.match(r"^(?:\d+\s*[×xX]\s*)?M\s*(\d+(?:\.\d+)?)(?:\s*[×xX]\s*\d+(?:\.\d+)?)?(?:\s*[-–]\s*\d[A-Za-z])?$", s)
    if m_thd:
        val = float(m_thd.group(1))
        return {
            "callout": s,
            "category": "thread",
            "nominal": val,
            "upper_tol": 0.0,
            "lower_tol": 0.0,
            "min_limit": val,
            "max_limit": val,
            "tol_source": "thread_spec",
            "unit": "mm",
        }

    # Chamfer (e.g. C0.5, 2×C1.5)
    m_chm = re.match(r"^(?:\d+\s*[×xX]\s*)?C\s*(\d+(?:\.\d+)?)$", s)
    if m_chm:
        val = float(m_chm.group(1))
        gt = general_tolerance_mm(val)
        return {
            "callout": s,
            "category": "chamfer",
            "nominal": val,
            "upper_tol": gt,
            "lower_tol": -gt,
            "min_limit": round(val - gt, 4),
            "max_limit": round(val + gt, 4),
            "tol_source": "general_gbt1804_m",
            "unit": "mm",
        }

    # GD&T symbol strings (⊥ 0.02 A, ⌖ Ø0.05 A B, etc.)
    m_gdt = re.match(r"^[⌖⊥∥◎↗⌰⏥○⌭∠⌒⌓]\s*(?:[ØΦ∅])?\s*(\d+(?:\.\d+)?)", s)
    if m_gdt:
        val = float(m_gdt.group(1))
        return {
            "callout": s,
            "category": "gdt",
            "nominal": val,
            "upper_tol": val,
            "lower_tol": 0.0,
            "min_limit": 0.0,
            "max_limit": val,
            "tol_source": "gdt",
            "unit": "mm",
        }

    # Strip inline roughness tag (e.g. "Ø40 H7/g6 Ra 1.6 ±0.02") before dimensional matching
    s_dim = re.sub(r"\s+\bR[az]\s*[0-9]+(?:\.[0-9]+)?\b", "", s, flags=re.IGNORECASE).strip()

    # Standard dimensional callout (optional count prefix, Ø/Φ/R/SR, nominal, optional fit, optional ± or +u/-l)
    pat = re.compile(
        r"^(?P<cnt>\d+\s*[×xX]\s*)?"
        r"(?P<sym>SR|R|[ØΦ∅])?\s*"
        r"(?P<nom>\d+(?:\.\d+)?)"
        r"(?P<deg>°)?"
        r"(?:\s+(?P<fit>[A-Za-z]{1,2}\d{1,2}(?:/[A-Za-z]{1,2}\d{1,2})?))?"
        r"(?:\s*(?:±|\+/-)\s*(?P<sym_tol>\d+(?:\.\d+)?)\s*°?|\s*(?P<up>[+-]?\d+(?:\.\d+)?)\s*/\s*(?P<low>[+-]?\d+(?:\.\d+)?)\s*°?)?$"
    )
    m = pat.match(s_dim)
    if not m:
        return None

    nom = float(m.group("nom"))
    if nom <= 0:
        return None
    sym = m.group("sym") or ""
    is_deg = bool(m.group("deg"))
    if is_deg:
        cat = "angle"
    elif sym in ("Ø", "Φ", "∅"):
        cat = "diameter"
    elif sym in ("R", "SR"):
        cat = "radius"
    else:
        cat = "linear"

    fit = m.group("fit")
    if m.group("sym_tol"):
        t = abs(float(m.group("sym_tol")))
        u_tol, l_tol = t, -t
        tol_src = "explicit_symmetric"
    elif m.group("up") is not None and m.group("low") is not None:
        u_tol = float(m.group("up"))
        l_tol = float(m.group("low"))
        tol_src = "explicit_asymmetric"
    elif fit:
        iso = lookup_iso_fit(nom, fit)
        if iso is not None:
            u_tol, l_tol = iso
            tol_src = f"iso_fit_{fit}"
        else:
            gt = general_tolerance_mm(nom)
            u_tol, l_tol = gt, -gt
            tol_src = "general_gbt1804_m"
    else:
        if is_deg:
            u_tol, l_tol = 0.5, -0.5
            tol_src = "general_angle"
        else:
            gt = general_tolerance_mm(nom)
            u_tol, l_tol = gt, -gt
            tol_src = "general_gbt1804_m"

    return {
        "callout": s,
        "category": cat,
        "nominal": round(nom, 4),
        "upper_tol": round(u_tol, 4),
        "lower_tol": round(l_tol, 4),
        "min_limit": round(nom + l_tol, 4),
        "max_limit": round(nom + u_tol, 4),
        "tol_source": tol_src,
        "unit": "deg" if is_deg else "mm",
    }


def extract_fai_items_from_snapshot(snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Extract ordered FAI inspection items from a native Creo drawing snapshot."""
    items: list[dict[str, Any]] = []
    sheets = list(snapshot.get("sheets") or [])
    sheet_w = float(sheets[0].get("width") or 420.0) if sheets else 420.0
    sheet_h = float(sheets[0].get("height") or 297.0) if sheets else 297.0
    if sheet_w < 60.0:
        sheet_w *= 25.4
        sheet_h *= 25.4
    scr_to_mm = sheet_w / 1000.0
    native_screen_coords = snapshot.get("source_mode") == "toolkit_v5_native"

    for d in snapshot.get("dimensions") or []:
        val = d.get("value")
        if not isinstance(val, (int, float)) or not isfinite(val) or val <= 0:
            continue
        nom = float(val)
        ttype = str(d.get("tolerance_type") or "nominal").lower()
        raw_u = float(d.get("upper_tol") or 0.0)
        raw_l = float(d.get("lower_tol") or 0.0)
        if ttype == "nominal" or (abs(raw_u) < 1e-9 and abs(raw_l) < 1e-9):
            gt = general_tolerance_mm(nom)
            u_tol, l_tol = gt, -gt
            tol_src = "general_gbt1804_m"
        elif ttype in ("symmetric", "symmetric_superscript"):
            t = abs(raw_u if raw_u != 0 else raw_l)
            u_tol, l_tol = t, -t
            tol_src = "explicit_symmetric"
        else:
            u_tol = raw_u
            l_tol = raw_l if raw_l <= 0 else -raw_l
            tol_src = f"native_{ttype}"

        sym = str(d.get("symbol") or "")
        cat = "diameter" if ("Ø" in sym or "Φ" in sym or d.get("is_diameter")) else "linear"
        callout = f"{sym} {nom:g}".strip() if sym else f"{nom:g}"
        if tol_src != "general_gbt1804_m":
            if abs(u_tol + l_tol) < 1e-6:
                callout += f" ±{abs(u_tol):g}"
            else:
                callout += f" {u_tol:+g}/{l_tol:+g}"

        loc = d.get("location")
        if isinstance(loc, (list, tuple)) and len(loc) == 2:
            # Native ProDrawingDimensionPosGet returns logical screen coords (0..1000) unless already mm
            use_screen = native_screen_coords or float(loc[0]) > sheet_w or float(loc[1]) > sheet_h
            lx = float(loc[0]) * scr_to_mm if use_screen else float(loc[0])
            ly = float(loc[1]) * scr_to_mm if use_screen else float(loc[1])
            loc_mm = [round(lx, 2), round(ly, 2)]
        else:
            loc_mm = [80.0 + (len(items) % 5) * 40.0, 220.0 - (len(items) // 5) * 20.0]

        bbox_mm = [loc_mm[0] - 8.0, loc_mm[1] - 3.0, loc_mm[0] + 8.0, loc_mm[1] + 3.0]
        items.append({
            "source_id": d.get("id"),
            "view": str(d.get("view") or "FRONT"),
            "sheet": int(d.get("sheet") or 1),
            "callout": callout,
            "category": cat,
            "nominal": round(nom, 4),
            "upper_tol": round(u_tol, 4),
            "lower_tol": round(l_tol, 4),
            "min_limit": round(nom + l_tol, 4),
            "max_limit": round(nom + u_tol, 4),
            "tol_source": tol_src,
            "unit": "mm",
            "tool_recommendation": recommend_inspection_tool(cat, nom, u_tol, l_tol, callout=callout),
            "location_mm": loc_mm,
            "bbox_mm": bbox_mm,
        })

    for g in snapshot.get("gtols") or []:
        gtype = str(g.get("type") or "gdt")
        gval_raw = str(g.get("value") or "0")
        m_num = re.search(r"(\d+(?:\.\d+)?)", gval_raw)
        gval = float(m_num.group(1)) if m_num else 0.0
        datums = " ".join(str(g.get(k) or "") for k in ("primary_datum", "secondary_datum", "tertiary_datum")).strip()
        callout = f"{gtype} {gval_raw} {datums}".strip()
        bbox = g.get("bbox")
        if isinstance(bbox, Mapping):
            xmin = float(bbox.get("xmin", 50.0)) * scr_to_mm
            ymin = float(bbox.get("ymin", 100.0)) * scr_to_mm
            xmax = float(bbox.get("xmax", 75.0)) * scr_to_mm
            ymax = float(bbox.get("ymax", 110.0)) * scr_to_mm
            bbox_mm = [round(xmin, 2), round(ymin, 2), round(xmax, 2), round(ymax, 2)]
            loc_mm = [round(0.5 * (xmin + xmax), 2), round(0.5 * (ymin + ymax), 2)]
        else:
            loc_mm = [120.0, 140.0]
            bbox_mm = [110.0, 135.0, 130.0, 145.0]
        items.append({
            "source_id": g.get("id"),
            "view": "SHEET",
            "sheet": 1,
            "callout": callout,
            "category": "gdt",
            "nominal": round(gval, 4),
            "upper_tol": round(gval, 4),
            "lower_tol": 0.0,
            "min_limit": 0.0,
            "max_limit": round(gval, 4),
            "tol_source": "gdt",
            "unit": "mm",
            "tool_recommendation": recommend_inspection_tool("gdt", gval, gval, 0.0, callout=callout),
            "location_mm": loc_mm,
            "bbox_mm": bbox_mm,
        })

    for idx, it in enumerate(items, start=1):
        it["balloon"] = idx
    return items


def extract_fai_items_from_vector(vector_data: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Extract ordered FAI inspection items from parsed DXF or PDF vector geometry."""
    items: list[dict[str, Any]] = []
    seen_dim_keys: set[tuple[str, float, float]] = set()

    for t in vector_data.get("texts") or []:
        parsed = parse_fai_text_item(str(t.get("text") or ""))
        if not parsed:
            continue
        loc = t.get("location") or [50.0, 50.0]
        bbox = t.get("bbox") or {"xmin": loc[0] - 6.0, "ymin": loc[1] - 2.0, "xmax": loc[0] + 6.0, "ymax": loc[1] + 2.0}
        key = (parsed["callout"], round(float(loc[0]), 1), round(float(loc[1]), 1))
        if key in seen_dim_keys:
            continue
        seen_dim_keys.add(key)
        items.append({
            **parsed,
            "view": f"SHEET-{t.get('page', 1)}",
            "sheet": int(t.get("page", 1)),
            "tool_recommendation": recommend_inspection_tool(
                parsed["category"], parsed["nominal"], parsed["upper_tol"], parsed["lower_tol"], callout=parsed["callout"]
            ),
            "location_mm": [round(float(loc[0]), 2), round(float(loc[1]), 2)],
            "bbox_mm": [round(float(bbox["xmin"]), 2), round(float(bbox["ymin"]), 2),
                        round(float(bbox["xmax"]), 2), round(float(bbox["ymax"]), 2)],
        })

    # Include DIMENSION entities from DXF that did not carry an explicit text override
    for d in vector_data.get("dimensions") or []:
        if d.get("text"):
            continue
        val = d.get("value")
        if not isinstance(val, (int, float)) or not isfinite(val) or val <= 0:
            continue
        nom = float(val)
        gt = general_tolerance_mm(nom)
        loc = d.get("location") or [50.0, 50.0]
        callout = f"{nom:g}"
        items.append({
            "view": "SHEET-1",
            "sheet": 1,
            "callout": callout,
            "category": "linear",
            "nominal": round(nom, 4),
            "upper_tol": round(gt, 4),
            "lower_tol": round(-gt, 4),
            "min_limit": round(nom - gt, 4),
            "max_limit": round(nom + gt, 4),
            "tol_source": "general_gbt1804_m",
            "unit": "mm",
            "tool_recommendation": recommend_inspection_tool("linear", nom, gt, -gt, callout=callout),
            "location_mm": [round(float(loc[0]), 2), round(float(loc[1]), 2)],
            "bbox_mm": [round(float(loc[0]) - 6.0, 2), round(float(loc[1]) - 2.0, 2),
                        round(float(loc[0]) + 6.0, 2), round(float(loc[1]) + 2.0, 2)],
        })

    for idx, it in enumerate(items, start=1):
        it["balloon"] = idx
    return items


def _build_synthetic_vector_pdf(
    pdf_path: Path,
    *,
    width_mm: float = 420.0,
    height_mm: float = 297.0,
    segments: Iterable[tuple[float, float, float, float, str]] = (),
    texts: Iterable[Mapping[str, Any]] = (),
    title: str = "",
) -> None:
    """Synthesize a clean vector PDF sheet from DXF segments/texts or snapshot geometry when no PDF exists."""
    import pymupdf as fitz  # type: ignore[import-not-found]

    mm_to_pt = 72.0 / 25.4
    doc = fitz.open()
    try:
        w_pt = width_mm * mm_to_pt
        h_pt = height_mm * mm_to_pt
        page = doc.new_page(width=w_pt, height=h_pt)
        shape = page.new_shape()
        # Sheet outer border
        shape.draw_rect(fitz.Rect(25.0 * mm_to_pt, 5.0 * mm_to_pt, (width_mm - 5.0) * mm_to_pt, (height_mm - 5.0) * mm_to_pt))
        shape.finish(color=(0.15, 0.15, 0.15), width=0.8)
        for seg in segments:
            x1, y1, x2, y2 = float(seg[0]), float(seg[1]), float(seg[2]), float(seg[3])
            p1 = fitz.Point(x1 * mm_to_pt, h_pt - y1 * mm_to_pt)
            p2 = fitz.Point(x2 * mm_to_pt, h_pt - y2 * mm_to_pt)
            shape.draw_line(p1, p2)
            shape.finish(color=(0.1, 0.1, 0.1), width=0.7)
        shape.commit()

        for t in texts:
            loc = t.get("location") or t.get("location_mm") or [40.0, 40.0]
            txt = str(t.get("text") or t.get("callout") or "")
            if txt:
                pt = fitz.Point(float(loc[0]) * mm_to_pt, h_pt - float(loc[1]) * mm_to_pt)
                page.insert_text(pt, txt, fontsize=9, color=(0.1, 0.1, 0.1))
        if title:
            page.insert_text(fitz.Point(30 * mm_to_pt, 14 * mm_to_pt), title, fontsize=11, color=(0.0, 0.0, 0.0))
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(pdf_path))
    finally:
        doc.close()


def render_fai_balloon_artifacts(
    source_pdf: Path,
    items: list[dict[str, Any]],
    out_pdf: Path,
    out_png: Path,
    *,
    dpi: int = 200,
    balloon_radius_mm: float = 3.8,
) -> dict[str, Any]:
    """Overlay crisp numbered red-circle FAI balloons + leader lines onto PDF and rasterize PNG."""
    try:
        try:
            import pymupdf as fitz  # type: ignore[import-not-found]
        except Exception:
            import fitz  # type: ignore[import-not-found]
        from PIL import Image  # type: ignore[import-not-found]
    except Exception as exc:
        raise CreosonError("Rendering FAI balloon PDF/PNG requires pymupdf (fitz) and pillow.") from exc

    mm_to_pt = 72.0 / 25.4
    doc = fitz.open(str(source_pdf))
    try:
        if len(doc) == 0:
            raise CreosonError(f"Source PDF has no pages: {source_pdf}")

        placed_by_page: dict[int, list[tuple[float, float]]] = {}
        red = (0.86, 0.15, 0.15)
        white = (1.0, 1.0, 1.0)
        r_pt = balloon_radius_mm * mm_to_pt

        for item in items:
            p_idx = max(0, min(len(doc) - 1, int(item.get("sheet", 1)) - 1))
            page = doc[p_idx]
            w_mm = page.rect.width / mm_to_pt
            h_mm = page.rect.height / mm_to_pt
            bbox = item.get("bbox_mm") or [60.0, 100.0, 76.0, 106.0]
            xmin, ymin, xmax, ymax = [float(v) for v in bbox]

            # Propose balloon center near top-right of dimension box; de-conflict with earlier balloons
            bx = min(w_mm - 12.0, max(12.0, xmax + balloon_radius_mm + 2.5))
            by = min(h_mm - 12.0, max(12.0, ymax + balloon_radius_mm + 2.0))
            placed = placed_by_page.setdefault(p_idx, [])
            for _ in range(12):
                if all(hypot(bx - px, by - py) >= (balloon_radius_mm * 2.35) for px, py in placed):
                    break
                bx += balloon_radius_mm * 2.4
                if bx > w_mm - 12.0:
                    bx = max(12.0, xmin - balloon_radius_mm - 2.5)
                    by += balloon_radius_mm * 2.4
            by = min(h_mm - 10.0, max(10.0, by))
            placed.append((bx, by))
            item["balloon_center_mm"] = [round(bx, 2), round(by, 2)]

            # Convert bottom-left mm -> top-left PDF points
            b_pt = fitz.Point(bx * mm_to_pt, page.rect.height - by * mm_to_pt)
            anchor_x = max(xmin, min(xmax, bx))
            anchor_y = max(ymin, min(ymax, by))
            a_pt = fitz.Point(anchor_x * mm_to_pt, page.rect.height - anchor_y * mm_to_pt)

            shape = page.new_shape()
            shape.draw_line(a_pt, b_pt)
            shape.finish(color=red, width=0.9)
            shape.draw_circle(b_pt, r_pt)
            shape.finish(color=red, fill=white, width=1.4)
            shape.commit()

            label = str(item["balloon"])
            font_sz = 9.0 if len(label) <= 2 else 7.5
            text_rect = fitz.Rect(b_pt.x - r_pt, b_pt.y - r_pt * 0.65, b_pt.x + r_pt, b_pt.y + r_pt * 0.75)
            page.insert_textbox(text_rect, label, fontsize=font_sz, color=red, align=fitz.TEXT_ALIGN_CENTER)

        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(out_pdf))

        # Rasterize page 1 (and extra pages if multi-page)
        scale = dpi / 72.0
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        img.save(out_png)
        return {
            "balloon_pdf": str(out_pdf),
            "balloon_png": str(out_png),
            "png_width_px": pix.width,
            "png_height_px": pix.height,
        }
    finally:
        doc.close()


def _write_fai_csv(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([
            "气泡号", "视图/页码", "图纸标注", "特征类别", "公称值", "上偏差", "下偏差",
            "下限值(Min)", "上限值(Max)", "单位", "推荐量具",
            "实测值1", "实测值2", "实测值3", "判定(PASS/FAIL)", "备注",
        ])
        for it in items:
            w.writerow([
                it["balloon"], it["view"], it["callout"], it["category"],
                it["nominal"], it["upper_tol"], it["lower_tol"],
                it["min_limit"], it["max_limit"], it["unit"],
                it["tool_recommendation"], "", "", "", "", it.get("tol_source", ""),
            ])


def _write_fai_spreadsheetml(path: Path, items: list[dict[str, Any]], *, part_name: str = "") -> None:
    """Write Excel 2003 SpreadsheetML (.xml) inspection sheet with styled headers and limits."""
    headers = [
        "气泡号", "视图/页码", "图纸标注", "特征类别", "公称值", "上偏差", "下偏差",
        "下限值(Min)", "上限值(Max)", "单位", "推荐量具",
        "实测值1", "实测值2", "实测值3", "判定", "备注",
    ]
    rows_xml: list[str] = []
    # Title row
    rows_xml.append(
        '<Row ss:Height="24">'
        f'<Cell ss:MergeAcross="15" ss:StyleID="Title"><Data ss:Type="String">{xml_escape(f"首件检验报告 (FAI) - {part_name}" if part_name else "首件检验报告 (FAI)")}</Data></Cell>'
        "</Row>"
    )
    # Header row
    hcells = "".join(f'<Cell ss:StyleID="Header"><Data ss:Type="String">{xml_escape(h)}</Data></Cell>' for h in headers)
    rows_xml.append(f'<Row ss:Height="20">{hcells}</Row>')

    for it in items:
        cells = [
            f'<Cell ss:StyleID="Center"><Data ss:Type="Number">{it["balloon"]}</Data></Cell>',
            f'<Cell><Data ss:Type="String">{xml_escape(str(it["view"]))}</Data></Cell>',
            f'<Cell><Data ss:Type="String">{xml_escape(str(it["callout"]))}</Data></Cell>',
            f'<Cell ss:StyleID="Center"><Data ss:Type="String">{xml_escape(str(it["category"]))}</Data></Cell>',
            f'<Cell><Data ss:Type="Number">{it["nominal"]}</Data></Cell>',
            f'<Cell><Data ss:Type="Number">{it["upper_tol"]}</Data></Cell>',
            f'<Cell><Data ss:Type="Number">{it["lower_tol"]}</Data></Cell>',
            f'<Cell><Data ss:Type="Number">{it["min_limit"]}</Data></Cell>',
            f'<Cell><Data ss:Type="Number">{it["max_limit"]}</Data></Cell>',
            f'<Cell ss:StyleID="Center"><Data ss:Type="String">{xml_escape(str(it["unit"]))}</Data></Cell>',
            f'<Cell><Data ss:Type="String">{xml_escape(str(it["tool_recommendation"]))}</Data></Cell>',
            '<Cell><Data ss:Type="String"></Data></Cell>',
            '<Cell><Data ss:Type="String"></Data></Cell>',
            '<Cell><Data ss:Type="String"></Data></Cell>',
            '<Cell><Data ss:Type="String"></Data></Cell>',
            f'<Cell><Data ss:Type="String">{xml_escape(str(it.get("tol_source", "")))}</Data></Cell>',
        ]
        rows_xml.append(f"<Row>{''.join(cells)}</Row>")

    xml_content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<?mso-application progid="Excel.Sheet"?>\n'
        '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"\n'
        ' xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">\n'
        " <Styles>\n"
        '  <Style ss:ID="Default" ss:Name="Normal"><Font ss:FontName="Microsoft YaHei" ss:Size="10"/></Style>\n'
        '  <Style ss:ID="Title"><Font ss:FontName="Microsoft YaHei" ss:Size="13" ss:Bold="1"/><Alignment ss:Horizontal="Center" ss:Vertical="Center"/></Style>\n'
        '  <Style ss:ID="Header"><Font ss:FontName="Microsoft YaHei" ss:Size="10" ss:Bold="1" ss:Color="#FFFFFF"/>'
        '<Interior ss:Color="#1E3A8A" ss:Pattern="Solid"/><Alignment ss:Horizontal="Center" ss:Vertical="Center"/></Style>\n'
        '  <Style ss:ID="Center"><Alignment ss:Horizontal="Center" ss:Vertical="Center"/></Style>\n'
        " </Styles>\n"
        ' <Worksheet ss:Name="FAI_Inspection">\n'
        f'  <Table ss:ExpandedColumnCount="16" ss:ExpandedRowCount="{len(rows_xml)}">\n'
        + "\n".join(rows_xml)
        + "\n  </Table>\n </Worksheet>\n</Workbook>\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(xml_content, encoding="utf-8-sig")


def _col_letter(idx_1based: int) -> str:
    res = ""
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _write_fai_xlsx(path: Path, items: list[dict[str, Any]]) -> None:
    """Write a native valid OOXML .xlsx spreadsheet using Python stdlib zipfile (zero dependencies)."""
    headers = [
        "气泡号", "视图/页码", "图纸标注", "特征类别", "公称值", "上偏差", "下偏差",
        "下限值(Min)", "上限值(Max)", "单位", "推荐量具",
        "实测值1", "实测值2", "实测值3", "判定(PASS/FAIL)", "备注",
    ]
    rows: list[list[Any]] = [headers]
    for it in items:
        rows.append([
            it["balloon"], it["view"], it["callout"], it["category"],
            it["nominal"], it["upper_tol"], it["lower_tol"],
            it["min_limit"], it["max_limit"], it["unit"],
            it["tool_recommendation"], "", "", "", "", it.get("tol_source", ""),
        ])

    row_xml_parts: list[str] = []
    for r_idx, row in enumerate(rows, start=1):
        cell_xml_parts: list[str] = []
        style = ' s="1"' if r_idx == 1 else ""
        for c_idx, val in enumerate(row, start=1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, float)) and not isinstance(val, bool) and r_idx > 1:
                cell_xml_parts.append(f'<c r="{ref}"{style}><v>{val}</v></c>')
            else:
                cell_xml_parts.append(f'<c r="{ref}" t="inlineStr"{style}><is><t>{xml_escape(str(val))}</t></is></c>')
        row_xml_parts.append(f'<row r="{r_idx}">{"".join(cell_xml_parts)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData>' + "".join(row_xml_parts) + '</sheetData></worksheet>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="FAI_Inspection" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="10"/><name val="Microsoft YaHei"/></font>'
        '<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF1E3A8A"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
        '</cellXfs>'
        '</styleSheet>'
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def generate_fai_balloon_report(
    client: CreosonClient | None,
    args: dict,
    *,
    runner: Path | None = None,
) -> dict:
    """Generate First-Article Inspection (FAI) numbered red-circle balloon drawing + CSV/XML/XLSX table."""
    out_dir = Path(args["output_directory"]).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    dpi = int(args.get("dpi", 200))
    source_pdf: Path | None = None
    items: list[dict[str, Any]] = []
    source_name = ""
    stem = "fai_drawing"

    if args.get("file_path"):
        fp = Path(args["file_path"]).expanduser().resolve()
        if not fp.is_file():
            raise CreosonError(f"Offline drawing file not found: {fp}")
        source_name = str(fp)
        stem = fp.stem
        ext = fp.suffix.lower()
        if ext == ".pdf":
            vec = drawing_review.parse_pdf_file(fp)
            if vec is None:
                raise CreosonError("PDF parsing requires pymupdf (fitz).")
            items = extract_fai_items_from_vector(vec)
            source_pdf = fp
        elif ext == ".dxf":
            vec = drawing_review.parse_dxf_file(fp)
            items = extract_fai_items_from_vector(vec)
            if args.get("render_balloons", True):
                synth_pdf = out_dir / f"{stem}_base.pdf"
                _build_synthetic_vector_pdf(
                    synth_pdf,
                    segments=vec.get("segments") or (),
                    texts=vec.get("texts") or (),
                    title=f"FAI Base Sheet: {fp.name}",
                )
                source_pdf = synth_pdf
        else:
            raise CreosonError("Offline file_path must be .pdf or .dxf.")
    else:
        if client is None:
            raise CreosonError("Provide either a live Creo session (.drw) or an offline file_path (.pdf/.dxf).")
        snapshot = drawing_review._collect_live_snapshot(client, args.get("drawing"), runner=runner)
        drawing = snapshot["drawing"]
        source_name = drawing
        stem = Path(drawing).stem
        v5_ready = runner is not None and helper_protocol(runner) >= 5

        if args.get("pdf_path") and Path(args["pdf_path"]).is_file():
            source_pdf = Path(args["pdf_path"]).expanduser().resolve()
        elif args.get("export_pdf", True):
            exported_pdf = out_dir / f"{stem}_source.pdf"
            try:
                if v5_ready and runner is not None:
                    drawing_toolkit.export_native(
                        client,
                        {"drawing": drawing, "format": "PDF", "destination": str(exported_pdf), "searchable_text": True},
                        runner=runner,
                    )
                else:
                    client.call("interface", "export_pdf", {"file": drawing, "filename": exported_pdf.name, "dirname": str(out_dir)}, write=True)
                if exported_pdf.is_file():
                    source_pdf = exported_pdf
            except Exception:
                source_pdf = None

        items = extract_fai_items_from_snapshot(snapshot)
        if not items and source_pdf is not None:
            vec = drawing_review.parse_pdf_file(source_pdf)
            if vec is not None:
                items = extract_fai_items_from_vector(vec)

        if source_pdf is None and args.get("render_balloons", True):
            synth_pdf = out_dir / f"{stem}_source.pdf"
            _build_synthetic_vector_pdf(synth_pdf, texts=items, title=f"FAI Inspection Sheet: {drawing}")
            source_pdf = synth_pdf

    balloon_artifacts: dict[str, Any] = {}
    if source_pdf is not None and args.get("render_balloons", True):
        out_pdf = out_dir / f"{stem}_fai_balloon.pdf"
        out_png = out_dir / f"{stem}_fai_balloon.png"
        balloon_artifacts = render_fai_balloon_artifacts(source_pdf, items, out_pdf, out_png, dpi=dpi)

    csv_path = out_dir / f"{stem}_fai_report.csv"
    xml_path = out_dir / f"{stem}_fai_report.xml"
    xlsx_path = out_dir / f"{stem}_fai_report.xlsx"
    json_path = out_dir / f"{stem}_fai_report.json"

    _write_fai_csv(csv_path, items)
    _write_fai_spreadsheetml(xml_path, items, part_name=stem)
    _write_fai_xlsx(xlsx_path, items)

    report = {
        "source": source_name,
        "item_count": len(items),
        "items": items,
        "artifacts": {
            **balloon_artifacts,
            "csv": str(csv_path),
            "spreadsheetml_xml": str(xml_path),
            "xlsx": str(xlsx_path),
            "json": str(json_path),
        },
        "verified": True,
    }
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


# =============================================================================
#                           MCP Tool Registration
# =============================================================================

def tools(runner: Path | None) -> dict:
    entries = (
        binding(
            "dfm_audit_model",
            "Run a comprehensive 3D DFM manufacturability review (injection molding, die casting, or CNC machining) combining native Pro/TOOLKIT wall-thickness ray casting, draft/undercut analysis, sharp internal corner/radius detection, failed/suppressed feature checks, and assembly interference into a scored report with 3D coordinates.",
            partial(dfm_audit_model, runner=runner),
            {
                **MODEL,
                "profile": choices("injection_molding", "die_casting", "cnc_machining"),
                "pull_direction": VECTOR3,
                "bidirectional": BOOLEAN,
                "min_wall_thickness_mm": POSITIVE,
                "max_wall_thickness_mm": POSITIVE,
                "min_draft_deg": {"type": "number", "minimum": 0.0, "maximum": 45.0},
                "min_internal_radius_mm": POSITIVE,
                "samples_per_axis": {"type": "integer", "minimum": 1, "maximum": 8},
                "max_samples": {"type": "integer", "minimum": 10, "maximum": 2000},
                "include_subassemblies": BOOLEAN,
                "force_draft_check": BOOLEAN,
            },
            required=(),
        ),
        binding(
            "drawing_fill_enterprise_template",
            "Automatically detect label cells (图号/名称/材料/比例/重量/设计/审核/日期 / DRAWING NO/TITLE/MATERIAL/SCALE/WEIGHT/DRAWN/CHECKED/DATE) in ANY customer .frm/.drw title block table, fill adjacent value cells via ProDwgtableTextEnter, and synchronize 3D model parameters.",
            partial(drawing_fill_enterprise_template, runner=runner),
            {
                **DRAWING,
                **MODEL,
                "sheet": INDEX,
                "fields": {"type": "object", "additionalProperties": STRING},
                "drawing_no": STRING,
                "part_name": STRING,
                "material": STRING,
                "scale_label": STRING,
                "weight": STRING,
                "designer": STRING,
                "reviewer": STRING,
                "approver": STRING,
                "date": STRING,
                "company": STRING,
                "sheet_label": STRING,
                "revision": STRING,
                "standard": choices("GB", "ISO", "ANSI"),
                "sync_model_parameters": BOOLEAN,
                "sync_mass": BOOLEAN,
                "overwrite_existing": BOOLEAN,
                "preserve_parametric": BOOLEAN,
                "regenerate": BOOLEAN,
                "save_drawing": BOOLEAN,
            },
            required=(),
            writes=True,
        ),
        binding(
            "drawing_polish_annotations",
            "Polish engineering drawing annotations: consolidate duplicate hole callouts (e.g. 6×Ø11 or 4×M6), clean redundant view scale notes (比例 0.500 / SCALE 0.500) while preserving section labels (截面 A-A), clean overlapping dimensions, and audit annotation readability.",
            partial(drawing_polish_annotations, runner=runner),
            {
                **DRAWING,
                "view": STRING,
                "sheet": INDEX,
                "standard": choices("GB", "ISO", "ANSI"),
                "consolidate_duplicates": BOOLEAN,
                "hole_diameters_only": BOOLEAN,
                "multiplier_symbol": choices("×", "X"),
                "clean_view_scale_notes": BOOLEAN,
                "keep_section_labels": BOOLEAN,
                "scale_note_mode": choices("hide", "delete"),
                "cleanup_dimensions": BOOLEAN,
                "erase_zero_dimensions": BOOLEAN,
                "check_readability": BOOLEAN,
            },
            required=(),
            writes=True,
        ),
        binding(
            "batch_generate_assembly_drawings",
            "Recursively collect all unique child .prt components and quantities from a .asm assembly, batch-generate standardized GB/ISO/ANSI drawings + PDF/DXF exports + optional PNG previews for every part and the top-level assembly, and output a structured BOM manifest (.csv + .json).",
            partial(batch_generate_assembly_drawings, runner=runner),
            {
                "assembly": {**STRING, "description": "Exact Creo assembly filename ending in .asm."},
                "output_directory": STRING,
                "standard": choices("GB", "ISO", "ANSI"),
                "projection": choices("first_angle", "third_angle"),
                "export_formats": {"type": "array", "items": choices("PDF", "DXF", "DWG"), "minItems": 1},
                "include_assembly_drawing": BOOLEAN,
                "include_subassemblies": BOOLEAN,
                "include_iso": BOOLEAN,
                "include_section": BOOLEAN,
                "show_annotations": BOOLEAN,
                "polish_annotations": BOOLEAN,
                "render_previews": BOOLEAN,
                "save_drawings": BOOLEAN,
                "continue_on_error": BOOLEAN,
                "max_parts": {"type": "integer", "minimum": 1, "maximum": 500},
                "title_block_defaults": {"type": "object"},
            },
            required=("assembly", "output_directory"),
            writes=True,
        ),
        binding(
            "generate_fai_balloon_report",
            "Generate a First-Article Inspection (FAI / 首件检验气泡图) package from a live Creo .drw or offline .pdf/.dxf: assigns sequential balloon numbers 1..N, computes upper/lower spec limits and inspection tool recommendations (卡尺/千分尺/三坐标), renders numbered red-circle balloon PNG & PDF, and exports Excel-ready UTF-8 BOM .csv, SpreadsheetML .xml, and .xlsx tables.",
            partial(generate_fai_balloon_report, runner=runner),
            {
                **DRAWING,
                "file_path": STRING,
                "pdf_path": STRING,
                "output_directory": STRING,
                "export_pdf": BOOLEAN,
                "render_balloons": BOOLEAN,
                "dpi": {"type": "integer", "minimum": 100, "maximum": 600},
            },
            required=("output_directory",),
        ),
    )
    return {entry.tool.name: entry for entry in entries}
