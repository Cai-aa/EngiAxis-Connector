# -*- coding: utf-8 -*-
"""Industrial machining material & cutting-parameter recommendation database."""

from __future__ import print_function

import math

from nx_cam._helpers import normalize_token, positive_number, safe_int


# Base surface speeds (Vc in m/min) for uncoated solid carbide, plus chip-load / depth factors.
_MATERIALS = {
    "AL6061": {
        "name": "6061-T6 Aluminum",
        "iso_group": "N",
        "hardness": "95 HB",
        "vc_mill_rough": 320.0,
        "vc_mill_finish": 450.0,
        "vc_drill": 110.0,
        "vc_tap": 25.0,
        "vc_turn_rough": 350.0,
        "vc_turn_finish": 500.0,
        "fz_factor": 1.15,
        "ap_rough_ratio": 0.65,
        "ae_rough_pct": 55.0,
        "ae_finish_pct": 14.0,
        "coolant": "flood_or_mist",
    },
    "AL7075": {
        "name": "7075-T6 Aluminum",
        "iso_group": "N",
        "hardness": "150 HB",
        "vc_mill_rough": 260.0,
        "vc_mill_finish": 380.0,
        "vc_drill": 90.0,
        "vc_tap": 20.0,
        "vc_turn_rough": 280.0,
        "vc_turn_finish": 420.0,
        "fz_factor": 1.05,
        "ap_rough_ratio": 0.55,
        "ae_rough_pct": 50.0,
        "ae_finish_pct": 12.0,
        "coolant": "flood_or_mist",
    },
    "STEEL_45": {
        "name": "45# / AISI 1045 Carbon Steel",
        "iso_group": "P",
        "hardness": "190 HB",
        "vc_mill_rough": 120.0,
        "vc_mill_finish": 165.0,
        "vc_drill": 55.0,
        "vc_tap": 12.0,
        "vc_turn_rough": 180.0,
        "vc_turn_finish": 240.0,
        "fz_factor": 0.85,
        "ap_rough_ratio": 0.35,
        "ae_rough_pct": 42.0,
        "ae_finish_pct": 12.0,
        "coolant": "flood",
    },
    "STEEL_P20": {
        "name": "P20 Pre-Hardened Mold Steel",
        "iso_group": "P",
        "hardness": "30 HRC",
        "vc_mill_rough": 95.0,
        "vc_mill_finish": 140.0,
        "vc_drill": 42.0,
        "vc_tap": 8.0,
        "vc_turn_rough": 140.0,
        "vc_turn_finish": 190.0,
        "fz_factor": 0.72,
        "ap_rough_ratio": 0.25,
        "ae_rough_pct": 38.0,
        "ae_finish_pct": 10.0,
        "coolant": "flood_or_air",
    },
    "STEEL_H13": {
        "name": "H13 Hot-Work Tool Steel",
        "iso_group": "H",
        "hardness": "45 HRC",
        "vc_mill_rough": 70.0,
        "vc_mill_finish": 110.0,
        "vc_drill": 28.0,
        "vc_tap": 5.0,
        "vc_turn_rough": 95.0,
        "vc_turn_finish": 130.0,
        "fz_factor": 0.55,
        "ap_rough_ratio": 0.18,
        "ae_rough_pct": 30.0,
        "ae_finish_pct": 8.0,
        "coolant": "air_blast",
    },
    "STEEL_S136": {
        "name": "S136 / 420 Stainless Mold Steel",
        "iso_group": "M",
        "hardness": "34 HRC",
        "vc_mill_rough": 80.0,
        "vc_mill_finish": 120.0,
        "vc_drill": 32.0,
        "vc_tap": 6.0,
        "vc_turn_rough": 115.0,
        "vc_turn_finish": 160.0,
        "fz_factor": 0.65,
        "ap_rough_ratio": 0.22,
        "ae_rough_pct": 35.0,
        "ae_finish_pct": 9.0,
        "coolant": "flood",
    },
    "SS304": {
        "name": "304 Stainless Steel",
        "iso_group": "M",
        "hardness": "180 HB",
        "vc_mill_rough": 75.0,
        "vc_mill_finish": 110.0,
        "vc_drill": 30.0,
        "vc_tap": 6.0,
        "vc_turn_rough": 130.0,
        "vc_turn_finish": 180.0,
        "fz_factor": 0.70,
        "ap_rough_ratio": 0.25,
        "ae_rough_pct": 35.0,
        "ae_finish_pct": 10.0,
        "coolant": "flood_high_pressure",
    },
    "SS316": {
        "name": "316L Stainless Steel",
        "iso_group": "M",
        "hardness": "190 HB",
        "vc_mill_rough": 65.0,
        "vc_mill_finish": 95.0,
        "vc_drill": 26.0,
        "vc_tap": 5.0,
        "vc_turn_rough": 115.0,
        "vc_turn_finish": 160.0,
        "fz_factor": 0.65,
        "ap_rough_ratio": 0.22,
        "ae_rough_pct": 32.0,
        "ae_finish_pct": 9.0,
        "coolant": "flood_high_pressure",
    },
    "TITANIUM_TC4": {
        "name": "Ti-6Al-4V (TC4) Titanium",
        "iso_group": "S",
        "hardness": "36 HRC",
        "vc_mill_rough": 48.0,
        "vc_mill_finish": 70.0,
        "vc_drill": 20.0,
        "vc_tap": 4.0,
        "vc_turn_rough": 55.0,
        "vc_turn_finish": 80.0,
        "fz_factor": 0.60,
        "ap_rough_ratio": 0.20,
        "ae_rough_pct": 25.0,
        "ae_finish_pct": 8.0,
        "coolant": "flood_high_pressure",
    },
    "BRASS_C360": {
        "name": "C36000 Free-Cutting Brass",
        "iso_group": "N",
        "hardness": "120 HB",
        "vc_mill_rough": 240.0,
        "vc_mill_finish": 340.0,
        "vc_drill": 90.0,
        "vc_tap": 22.0,
        "vc_turn_rough": 260.0,
        "vc_turn_finish": 380.0,
        "fz_factor": 1.05,
        "ap_rough_ratio": 0.50,
        "ae_rough_pct": 50.0,
        "ae_finish_pct": 14.0,
        "coolant": "light_oil_or_dry",
    },
    "COPPER_C110": {
        "name": "C110 / T2 Pure Copper",
        "iso_group": "N",
        "hardness": "85 HB",
        "vc_mill_rough": 180.0,
        "vc_mill_finish": 260.0,
        "vc_drill": 65.0,
        "vc_tap": 14.0,
        "vc_turn_rough": 200.0,
        "vc_turn_finish": 290.0,
        "fz_factor": 0.85,
        "ap_rough_ratio": 0.35,
        "ae_rough_pct": 40.0,
        "ae_finish_pct": 12.0,
        "coolant": "flood",
    },
    "CAST_IRON_HT250": {
        "name": "HT250 / GG25 Gray Cast Iron",
        "iso_group": "K",
        "hardness": "210 HB",
        "vc_mill_rough": 135.0,
        "vc_mill_finish": 180.0,
        "vc_drill": 60.0,
        "vc_tap": 14.0,
        "vc_turn_rough": 190.0,
        "vc_turn_finish": 250.0,
        "fz_factor": 0.90,
        "ap_rough_ratio": 0.40,
        "ae_rough_pct": 45.0,
        "ae_finish_pct": 12.0,
        "coolant": "dry_or_air",
    },
    "POM_DELRIN": {
        "name": "POM / Delrin Acetal",
        "iso_group": "N",
        "hardness": "85 Shore D",
        "vc_mill_rough": 380.0,
        "vc_mill_finish": 520.0,
        "vc_drill": 120.0,
        "vc_tap": 28.0,
        "vc_turn_rough": 320.0,
        "vc_turn_finish": 460.0,
        "fz_factor": 1.30,
        "ap_rough_ratio": 0.80,
        "ae_rough_pct": 60.0,
        "ae_finish_pct": 18.0,
        "coolant": "air_blast",
    },
    "PEEK": {
        "name": "PEEK Engineering Polymer",
        "iso_group": "N",
        "hardness": "90 Shore D",
        "vc_mill_rough": 240.0,
        "vc_mill_finish": 340.0,
        "vc_drill": 85.0,
        "vc_tap": 18.0,
        "vc_turn_rough": 220.0,
        "vc_turn_finish": 310.0,
        "fz_factor": 1.05,
        "ap_rough_ratio": 0.60,
        "ae_rough_pct": 50.0,
        "ae_finish_pct": 15.0,
        "coolant": "air_blast",
    },
}

_MATERIAL_ALIASES = {
    "6061": "AL6061",
    "6061_t6": "AL6061",
    "al": "AL6061",
    "aluminum": "AL6061",
    "aluminium": "AL6061",
    "铝": "AL6061",
    "铝合金": "AL6061",
    "7075": "AL7075",
    "7075_t6": "AL7075",
    "45": "STEEL_45",
    "45#": "STEEL_45",
    "1045": "STEEL_45",
    "c45": "STEEL_45",
    "steel": "STEEL_45",
    "碳钢": "STEEL_45",
    "45钢": "STEEL_45",
    "p20": "STEEL_P20",
    "h13": "STEEL_H13",
    "s136": "STEEL_S136",
    "420": "STEEL_S136",
    "304": "SS304",
    "sus304": "SS304",
    "stainless": "SS304",
    "不锈钢": "SS304",
    "316": "SS316",
    "316l": "SS316",
    "tc4": "TITANIUM_TC4",
    "ti6al4v": "TITANIUM_TC4",
    "titanium": "TITANIUM_TC4",
    "钛合金": "TITANIUM_TC4",
    "brass": "BRASS_C360",
    "c360": "BRASS_C360",
    "黄铜": "BRASS_C360",
    "copper": "COPPER_C110",
    "c110": "COPPER_C110",
    "t2": "COPPER_C110",
    "紫铜": "COPPER_C110",
    "cast_iron": "CAST_IRON_HT250",
    "ht250": "CAST_IRON_HT250",
    "gg25": "CAST_IRON_HT250",
    "铸铁": "CAST_IRON_HT250",
    "pom": "POM_DELRIN",
    "delrin": "POM_DELRIN",
    "赛钢": "POM_DELRIN",
    "peek": "PEEK",
}

_TOOL_MATERIAL_FACTORS = {
    "carbide": 1.0,
    "coated_carbide": 1.25,
    "hss": 0.42,
    "pcd": 2.2,
    "ceramic": 1.8,
}

_BASE_FZ_BY_DIA = (
    (1.5, 0.012),
    (3.0, 0.020),
    (6.0, 0.038),
    (10.0, 0.058),
    (16.0, 0.085),
    (25.0, 0.115),
    (50.0, 0.160),
    (9999.0, 0.210),
)


def resolve_material_key(material):
    if not material:
        return "AL6061"
    raw = str(material).strip()
    upper = raw.upper().replace("-", "_").replace(" ", "_")
    if upper in _MATERIALS:
        return upper
    low = normalize_token(raw)
    if low in _MATERIAL_ALIASES:
        return _MATERIAL_ALIASES[low]
    raise ValueError(
        "Unsupported material %r. Valid codes: %s"
        % (material, ", ".join(sorted(_MATERIALS.keys())))
    )


def _base_fz(tool_diameter_mm):
    for max_dia, fz in _BASE_FZ_BY_DIA:
        if tool_diameter_mm <= max_dia:
            return fz
    return 0.12


def recommend_cutting_parameters(
    material="AL6061",
    operation_category="rough_mill",
    tool_diameter=10.0,
    flute_count=4,
    tool_material="coated_carbide",
    max_spindle_rpm=12000.0,
    pitch_mm=None,
):
    """Compute conservative shop-floor starting S/F/ap/ae recommendations (metric mm, RPM, mm/min)."""
    mat_key = resolve_material_key(material)
    mat = _MATERIALS[mat_key]
    dia = positive_number("tool_diameter", tool_diameter)
    flutes = safe_int("flute_count", flute_count, 1, 24)
    max_rpm = positive_number("max_spindle_rpm", max_spindle_rpm)
    tmat = normalize_token(tool_material, "coated_carbide")
    if tmat not in _TOOL_MATERIAL_FACTORS:
        raise ValueError(
            "tool_material must be one of: %s" % ", ".join(sorted(_TOOL_MATERIAL_FACTORS.keys()))
        )
    vc_factor = _TOOL_MATERIAL_FACTORS[tmat]
    if tmat == "pcd" and mat["iso_group"] not in ("N",):
        vc_factor = 1.0  # PCD is not used for ferrous/titanium alloys

    cat = normalize_token(operation_category, "rough_mill")
    if cat in ("rough", "rough_mill", "cavity_mill", "rest_milling", "face_milling", "planar_mill", "slot_mill", "groove_milling", "adaptive_roughing", "plunge_milling", "rotary_rough", "rotary_roughing", "turn_milling", "blade_rough", "impeller_rough", "blisk_rough"):
        vc = mat["vc_mill_rough"] * vc_factor
        fz = _base_fz(dia) * mat["fz_factor"]
        rpm = min(max_rpm, (1000.0 * vc) / (math.pi * dia))
        rpm = max(100.0, round(rpm / 50.0) * 50.0)
        cut_feed = round(max(40.0, rpm * flutes * fz), 1)
        engage_feed = round(cut_feed * 0.45, 1)
        plunge_feed = round(cut_feed * 0.28, 1)
        ap = round(max(0.25, dia * mat["ap_rough_ratio"]), 2)
        ae_pct = mat["ae_rough_pct"]
        ae_mm = round(dia * ae_pct / 100.0, 2)
        return {
            "ok": True,
            "material": mat_key,
            "material_name": mat["name"],
            "iso_group": mat["iso_group"],
            "tool_material": tmat,
            "operation_category": cat,
            "surface_speed_m_min": round(vc, 1),
            "feed_per_tooth_mm": round(fz, 4),
            "spindle_rpm": rpm,
            "cut_feed": cut_feed,
            "engage_feed": engage_feed,
            "plunge_feed": plunge_feed,
            "depth_per_cut": ap,
            "stepover_percent": ae_pct,
            "stepover_mm": ae_mm,
            "part_stock": 0.3 if "face" not in cat else 0.0,
            "floor_stock": 0.2 if "face" not in cat else 0.0,
            "coolant": mat["coolant"],
            "note": "Starting recommendation — verify against cutter vendor datasheet & machine rigidity.",
        }

    if cat in ("semi", "semi_finish", "floor_wall", "pocketing", "wall_profiling", "planar_profile", "rotary_floor"):
        vc = (mat["vc_mill_rough"] + mat["vc_mill_finish"]) * 0.5 * vc_factor
        fz = _base_fz(dia) * mat["fz_factor"] * 0.85
        rpm = max(100.0, round(min(max_rpm, (1000.0 * vc) / (math.pi * dia)) / 50.0) * 50.0)
        cut_feed = round(max(40.0, rpm * flutes * fz), 1)
        ap = round(max(0.2, dia * mat["ap_rough_ratio"] * 0.6), 2)
        ae_pct = round(max(15.0, mat["ae_rough_pct"] * 0.65), 1)
        return {
            "ok": True,
            "material": mat_key,
            "material_name": mat["name"],
            "iso_group": mat["iso_group"],
            "tool_material": tmat,
            "operation_category": cat,
            "surface_speed_m_min": round(vc, 1),
            "feed_per_tooth_mm": round(fz, 4),
            "spindle_rpm": rpm,
            "cut_feed": cut_feed,
            "engage_feed": round(cut_feed * 0.5, 1),
            "plunge_feed": round(cut_feed * 0.3, 1),
            "depth_per_cut": ap,
            "stepover_percent": ae_pct,
            "stepover_mm": round(dia * ae_pct / 100.0, 2),
            "part_stock": 0.1,
            "floor_stock": 0.05,
            "coolant": mat["coolant"],
            "note": "Starting recommendation — verify against cutter vendor datasheet & machine rigidity.",
        }

    if cat in ("finish", "finish_mill", "zlevel_profile", "zlevel_undercut", "area_mill", "fixed_contour", "contour_surface_area", "streamline", "curve_drive", "flowcut", "flow_mill_single", "flow_mill_multiple", "flow_mill_ref_tool", "variable_contour", "variable_guiding_curves", "variable_streamline", "swarf_drive", "zlevel_5axis", "multi_axis_deburring", "deburring_3axis", "planar_deburring", "rotary_deburring", "chamfer", "deburring", "blade_finish", "hub_finish", "rotary_finish"):
        vc = mat["vc_mill_finish"] * vc_factor
        fz = _base_fz(dia) * mat["fz_factor"] * 0.62
        rpm = max(100.0, round(min(max_rpm, (1000.0 * vc) / (math.pi * dia)) / 50.0) * 50.0)
        cut_feed = round(max(30.0, rpm * flutes * fz), 1)
        ap = round(max(0.1, min(1.5, dia * 0.12)), 2)
        ae_pct = mat["ae_finish_pct"]
        return {
            "ok": True,
            "material": mat_key,
            "material_name": mat["name"],
            "iso_group": mat["iso_group"],
            "tool_material": tmat,
            "operation_category": cat,
            "surface_speed_m_min": round(vc, 1),
            "feed_per_tooth_mm": round(fz, 4),
            "spindle_rpm": rpm,
            "cut_feed": cut_feed,
            "engage_feed": round(cut_feed * 0.6, 1),
            "plunge_feed": round(cut_feed * 0.35, 1),
            "depth_per_cut": ap,
            "stepover_percent": ae_pct,
            "stepover_mm": round(dia * ae_pct / 100.0, 2),
            "part_stock": 0.0,
            "floor_stock": 0.0,
            "coolant": mat["coolant"],
            "note": "Starting recommendation — verify against cutter vendor datasheet & machine rigidity.",
        }

    if cat in ("drill", "drilling", "peck_drilling", "spot_drilling", "reaming", "boring", "centerline_drill"):
        vc = mat["vc_drill"] * vc_factor
        if cat == "spot_drilling":
            vc *= 0.85
        elif cat == "reaming":
            vc *= 0.45
        f_rev = max(0.03, min(0.28, 0.018 * dia * mat["fz_factor"]))
        if cat == "reaming":
            f_rev *= 1.35
        rpm = max(80.0, round(min(max_rpm, (1000.0 * vc) / (math.pi * dia)) / 25.0) * 25.0)
        cut_feed = round(max(20.0, rpm * f_rev), 1)
        peck = round(max(1.0, dia * 0.55), 2) if cat == "peck_drilling" else None
        return {
            "ok": True,
            "material": mat_key,
            "material_name": mat["name"],
            "iso_group": mat["iso_group"],
            "tool_material": tmat,
            "operation_category": cat,
            "surface_speed_m_min": round(vc, 1),
            "feed_per_rev_mm": round(f_rev, 4),
            "spindle_rpm": rpm,
            "cut_feed": cut_feed,
            "engage_feed": cut_feed,
            "plunge_feed": cut_feed,
            "peck_depth": peck,
            "coolant": mat["coolant"],
            "note": "Starting recommendation — verify against cutter vendor datasheet & machine rigidity.",
        }

    if cat in ("tap", "tapping", "thread_milling"):
        pitch = positive_number("pitch_mm", pitch_mm if pitch_mm is not None else 1.0)
        if cat == "tapping":
            vc = mat["vc_tap"] * (1.0 if tmat == "hss" else 1.35)
            rpm = max(60.0, round(min(1500.0, max_rpm, (1000.0 * vc) / (math.pi * dia)) / 10.0) * 10.0)
            cut_feed = round(rpm * pitch, 2)
            return {
                "ok": True,
                "material": mat_key,
                "material_name": mat["name"],
                "iso_group": mat["iso_group"],
                "tool_material": tmat,
                "operation_category": cat,
                "pitch_mm": pitch,
                "surface_speed_m_min": round(vc, 1),
                "feed_per_rev_mm": pitch,
                "spindle_rpm": rpm,
                "cut_feed": cut_feed,
                "coolant": mat["coolant"],
                "note": "Rigid tap feed strictly equals spindle_rpm * pitch_mm.",
            }
        vc = mat["vc_mill_finish"] * 0.7 * vc_factor
        fz = max(0.015, _base_fz(dia) * 0.55 * mat["fz_factor"])
        rpm = max(100.0, round(min(max_rpm, (1000.0 * vc) / (math.pi * dia)) / 50.0) * 50.0)
        cut_feed = round(rpm * flutes * fz, 1)
        return {
            "ok": True,
            "material": mat_key,
            "material_name": mat["name"],
            "iso_group": mat["iso_group"],
            "tool_material": tmat,
            "operation_category": cat,
            "pitch_mm": pitch,
            "surface_speed_m_min": round(vc, 1),
            "feed_per_tooth_mm": round(fz, 4),
            "spindle_rpm": rpm,
            "cut_feed": cut_feed,
            "coolant": mat["coolant"],
            "note": "Thread milling starting parameters; verify radial step-in passes.",
        }

    if cat in ("turn_rough", "rough_turn_od", "rough_bore_id", "facing", "groove_od", "groove_id", "groove_face", "part_off", "turn_finish", "finish_turn_od", "finish_bore_id", "thread_od", "thread_id"):
        is_finish = cat in ("turn_finish", "finish_turn_od", "finish_bore_id")
        is_groove = "groove" in cat or cat == "part_off"
        is_thread = "thread" in cat
        vc = (mat["vc_turn_finish"] if is_finish else mat["vc_turn_rough"]) * vc_factor
        if is_groove:
            vc *= 0.68
        elif is_thread:
            vc *= 0.55
        f_rev = 0.10 if is_finish else (0.08 if is_groove else 0.22 * mat["fz_factor"])
        if is_thread:
            f_rev = positive_number("pitch_mm", pitch_mm if pitch_mm is not None else 1.5)
        doc = 0.25 if is_finish else (1.5 if mat["iso_group"] in ("P", "M", "H", "S") else 2.5)
        return {
            "ok": True,
            "material": mat_key,
            "material_name": mat["name"],
            "iso_group": mat["iso_group"],
            "tool_material": tmat,
            "operation_category": cat,
            "surface_speed_m_min": round(vc, 1),
            "max_spindle_rpm": min(3500.0, max_rpm),
            "feed_per_rev_mm": round(f_rev, 4),
            "depth_per_cut": round(doc, 2),
            "coolant": mat["coolant"],
            "note": "Turning CSS (G96) starting parameters with max RPM clamp.",
        }

    raise ValueError("Unsupported operation_category %r" % operation_category)


def op_list_cam_materials(_ops, _params):
    items = []
    for code in sorted(_MATERIALS.keys()):
        entry = _MATERIALS[code]
        items.append(
            {
                "code": code,
                "name": entry["name"],
                "iso_group": entry["iso_group"],
                "hardness": entry["hardness"],
                "coolant": entry["coolant"],
            }
        )
    return {
        "ok": True,
        "count": len(items),
        "materials": items,
        "tool_materials": sorted(_TOOL_MATERIAL_FACTORS.keys()),
    }


def op_recommend_cam_cutting_parameters(_ops, params):
    return recommend_cutting_parameters(
        material=params.get("material", "AL6061"),
        operation_category=params.get("operation_category", "rough_mill"),
        tool_diameter=params.get("tool_diameter", 10.0),
        flute_count=params.get("flute_count", 4),
        tool_material=params.get("tool_material", "coated_carbide"),
        max_spindle_rpm=params.get("max_spindle_rpm", 12000.0),
        pitch_mm=params.get("pitch_mm"),
    )
