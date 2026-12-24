# -*- coding: utf-8 -*-
"""One-click intelligent 3-axis CNC machining process planner (analyze -> preview / execute)."""

from __future__ import print_function

from nx_cam._helpers import positive_number
from nx_cam.context import op_create_cam_mcs_setup
from nx_cam.geometry_fbm import analyze_body_cam_features
from nx_cam.hole_making import op_create_cam_hole_operation
from nx_cam.material_db import recommend_cutting_parameters, resolve_material_key
from nx_cam.milling_3axis import op_create_cam_3axis_operation
from nx_cam.tooling import op_create_cam_tool_pro


def build_process_plan(analysis, material="AL6061", max_spindle_rpm=12000.0, blank_offset=2.0, include_finishing=True, include_holes=True, include_chamfer=True):
    """Build deterministic tooling + ordered operation sequence from part geometric analysis."""
    mat_key = resolve_material_key(material)
    dims = analysis.get("dimensions_mm") or [100.0, 100.0, 30.0]
    min_xy = max(1.0, min(float(dims[0]), float(dims[1])))
    min_r = analysis.get("min_internal_corner_radius_mm")

    # Select roughing end mill proportional to part size
    if min_xy >= 90.0:
        rough_dia = 12.0
    elif min_xy >= 45.0:
        rough_dia = 10.0
    else:
        rough_dia = 6.0
    rough_len = max(24.0, min(float(dims[2]) + 10.0, rough_dia * 4.0))

    tools = [
        {
            "name": "T01_FACE_EM%d" % int(rough_dia),
            "tool_type": "end_mill",
            "tool_number": 1,
            "diameter": rough_dia,
            "flute_length": round(rough_len, 1),
            "overall_length": round(max(75.0, rough_len + 35.0), 1),
            "flute_count": 3 if mat_key.startswith("AL") else 4,
        }
    ]
    ops_plan = []

    p_face = recommend_cutting_parameters(mat_key, "face_milling", rough_dia, tools[0]["flute_count"], max_spindle_rpm=max_spindle_rpm)
    face_op = {
        "stage": "facing",
        "name": "OP01_FACE_TOP",
        "kind": "mill",
        "operation_type": "face_milling",
        "tool_name": tools[0]["name"],
        "depth_per_cut": min(p_face["depth_per_cut"], max(0.5, float(blank_offset))),
        "stepover_percent": p_face["stepover_percent"],
        "part_stock": 0.0,
        "floor_stock": 0.0,
        "spindle_rpm": p_face["spindle_rpm"],
        "cut_feed": p_face["cut_feed"],
        "engage_feed": p_face["engage_feed"],
        "ncm": {"open_engage_type": "arc", "safe_clearance_mm": 10.0},
    }
    if analysis.get("planar_tops"):
        face_op["cut_area_face_selectors"] = [
            {"index": f["face_index"], "uf_type": 22, "normal": [0.0, 0.0, 1.0]}
            for f in analysis["planar_tops"] if "face_index" in f
        ]
    ops_plan.append(face_op)

    p_rough = recommend_cutting_parameters(mat_key, "cavity_mill", rough_dia, tools[0]["flute_count"], max_spindle_rpm=max_spindle_rpm)
    ops_plan.append(
        {
            "stage": "roughing",
            "name": "OP02_CAVITY_ROUGH",
            "kind": "mill",
            "operation_type": "cavity_mill",
            "tool_name": tools[0]["name"],
            "depth_per_cut": p_rough["depth_per_cut"],
            "stepover_percent": p_rough["stepover_percent"],
            "cut_pattern": "follow_part",
            "part_stock": 0.3,
            "floor_stock": 0.2,
            "spindle_rpm": p_rough["spindle_rpm"],
            "cut_feed": p_rough["cut_feed"],
            "engage_feed": p_rough["engage_feed"],
            "ncm": {"closed_engage_type": "helical", "ramp_angle_deg": 3.0, "safe_clearance_mm": 10.0},
        }
    )

    next_t = 2
    finish_dia = rough_dia
    # Add smaller cutter for rest milling / tight internal corners
    if min_r is not None and min_r < rough_dia * 0.45:
        rest_dia = max(3.0, min(8.0, round(min_r * 1.5, 1)))
        rest_name = "T%02d_REST_EM%d" % (next_t, int(round(rest_dia)))
        tools.append(
            {
                "name": rest_name,
                "tool_type": "end_mill",
                "tool_number": next_t,
                "diameter": rest_dia,
                "flute_length": round(max(18.0, rest_dia * 3.5), 1),
                "overall_length": round(max(60.0, rest_dia * 3.5 + 32.0), 1),
                "flute_count": 3 if mat_key.startswith("AL") else 4,
            }
        )
        p_rest = recommend_cutting_parameters(mat_key, "rest_milling", rest_dia, tools[-1]["flute_count"], max_spindle_rpm=max_spindle_rpm)
        ops_plan.append(
            {
                "stage": "rest_roughing",
                "name": "OP03_REST_MILL",
                "kind": "mill",
                "operation_type": "rest_milling",
                "tool_name": rest_name,
                "reference_tool_name": tools[0]["name"],
                "use_ipw": True,
                "depth_per_cut": p_rest["depth_per_cut"],
                "stepover_percent": 40.0,
                "part_stock": 0.2,
                "floor_stock": 0.1,
                "spindle_rpm": p_rest["spindle_rpm"],
                "cut_feed": p_rest["cut_feed"],
                "engage_feed": p_rest["engage_feed"],
            }
        )
        finish_dia = rest_dia
        next_t += 1

    if include_finishing:
        ball_dia = max(4.0, min(8.0, finish_dia))
        fin_name = "T%02d_FIN_BALL%d" % (next_t, int(round(ball_dia)))
        tools.append(
            {
                "name": fin_name,
                "tool_type": "ball_mill",
                "tool_number": next_t,
                "diameter": ball_dia,
                "flute_length": round(max(16.0, ball_dia * 3.0), 1),
                "overall_length": round(max(60.0, ball_dia * 3.0 + 30.0), 1),
                "flute_count": 2,
            }
        )
        next_t += 1
        if analysis.get("planar_floors"):
            p_fw = recommend_cutting_parameters(mat_key, "floor_wall", tools[0]["diameter"], tools[0]["flute_count"], max_spindle_rpm=max_spindle_rpm)
            ops_plan.append(
                {
                    "stage": "finish_floor_wall",
                    "name": "OP04_FLOOR_WALL_FIN",
                    "kind": "mill",
                    "operation_type": "floor_wall",
                    "tool_name": tools[0]["name"],
                    "cut_area_face_selectors": [
                        {"index": f["face_index"], "uf_type": 22, "normal": [0.0, 0.0, 1.0]}
                        for f in analysis["planar_floors"] if "face_index" in f
                    ],
                    "stepover_percent": 45.0,
                    "part_stock": 0.0,
                    "floor_stock": 0.0,
                    "spindle_rpm": p_fw["spindle_rpm"],
                    "cut_feed": p_fw["cut_feed"],
                    "engage_feed": p_fw["engage_feed"],
                    "ncm": {"open_engage_type": "arc", "cutter_compensation": "final_finish"},
                }
            )
        if analysis.get("steep_face_count", 0) > 0:
            p_zl = recommend_cutting_parameters(mat_key, "zlevel_profile", ball_dia, 2, max_spindle_rpm=max_spindle_rpm)
            ops_plan.append(
                {
                    "stage": "finish_steep",
                    "name": "OP05_ZLEVEL_FIN",
                    "kind": "mill",
                    "operation_type": "zlevel_profile",
                    "tool_name": fin_name,
                    "depth_per_cut": p_zl["depth_per_cut"],
                    "part_stock": 0.0,
                    "spindle_rpm": p_zl["spindle_rpm"],
                    "cut_feed": p_zl["cut_feed"],
                    "engage_feed": p_zl["engage_feed"],
                }
            )

    if include_holes and analysis.get("holes"):
        z_holes = [h for h in analysis["holes"] if h.get("z_aligned")]
        if z_holes:
            spot_name = "T%02d_SPOT_D10" % next_t
            tools.append(
                {
                    "name": spot_name,
                    "tool_type": "spot_drill",
                    "tool_number": next_t,
                    "diameter": 10.0,
                    "tip_angle_deg": 90.0,
                    "flute_length": 25.0,
                    "overall_length": 75.0,
                    "flute_count": 2,
                }
            )
            next_t += 1
            p_spot = recommend_cutting_parameters(mat_key, "spot_drilling", 10.0, 2, max_spindle_rpm=max_spindle_rpm)
            ops_plan.append(
                {
                    "stage": "spot_drill",
                    "name": "OP06_SPOT_ALL",
                    "kind": "hole",
                    "operation_type": "spot_drilling",
                    "tool_name": spot_name,
                    "auto_detect_holes": True,
                    "z_aligned_only": True,
                    "spindle_rpm": p_spot["spindle_rpm"],
                    "cut_feed": p_spot["cut_feed"],
                }
            )
            # Group holes by rounded diameter
            groups = {}
            for h in z_holes:
                key = round(float(h["diameter"]), 2)
                groups.setdefault(key, []).append(h)
            for idx, (dia, hlist) in enumerate(sorted(groups.items()), start=1):
                drill_name = "T%02d_DRILL_D%s" % (next_t, str(dia).replace(".", "P"))
                max_depth = max(float(h.get("depth") or dia * 2.0) for h in hlist)
                tools.append(
                    {
                        "name": drill_name,
                        "tool_type": "drill",
                        "tool_number": next_t,
                        "diameter": dia,
                        "tip_angle_deg": 118.0,
                        "flute_length": round(max(20.0, max_depth + 12.0), 1),
                        "overall_length": round(max(65.0, max_depth + 40.0), 1),
                        "flute_count": 2,
                    }
                )
                next_t += 1
                p_dr = recommend_cutting_parameters(mat_key, "peck_drilling", dia, 2, max_spindle_rpm=max_spindle_rpm)
                ops_plan.append(
                    {
                        "stage": "drilling",
                        "name": "OP07_PECK_D%s" % str(dia).replace(".", "P"),
                        "kind": "hole",
                        "operation_type": "peck_drilling",
                        "tool_name": drill_name,
                        "auto_detect_holes": True,
                        "z_aligned_only": True,
                        "hole_diameter": dia,
                        "peck_depth": p_dr["peck_depth"],
                        "total_depth": round(max_depth + (2.0 if any(h.get("through") for h in hlist) else 0.0), 2),
                        "spindle_rpm": p_dr["spindle_rpm"],
                        "cut_feed": p_dr["cut_feed"],
                    }
                )
                # Tap suggestion notice if metric tap-drill match exists
                tap_match = hlist[0].get("tap_drill_match")
                if tap_match:
                    tap_name = "T%02d_TAP_%s" % (next_t, tap_match["thread_spec"])
                    tools.append(
                        {
                            "name": tap_name,
                            "tool_type": "tap",
                            "tool_number": next_t,
                            "diameter": float(tap_match["thread_spec"][1:]),
                            "pitch_mm": tap_match["pitch_mm"],
                            "flute_length": round(max(18.0, max_depth + 6.0), 1),
                            "overall_length": round(max(65.0, max_depth + 35.0), 1),
                            "flute_count": 3,
                        }
                    )
                    next_t += 1
                    p_tap = recommend_cutting_parameters(
                        mat_key, "tapping", float(tap_match["thread_spec"][1:]), 3,
                        max_spindle_rpm=max_spindle_rpm, pitch_mm=tap_match["pitch_mm"],
                    )
                    ops_plan.append(
                        {
                            "stage": "tapping",
                            "name": "OP08_TAP_%s" % tap_match["thread_spec"],
                            "kind": "hole",
                            "operation_type": "tapping",
                            "tool_name": tap_name,
                            "auto_detect_holes": True,
                            "z_aligned_only": True,
                            "hole_diameter": dia,
                            "pitch_mm": tap_match["pitch_mm"],
                            "spindle_rpm": p_tap["spindle_rpm"],
                            "cut_feed": p_tap["cut_feed"],
                        }
                    )

    if include_chamfer:
        ch_name = "T%02d_CHAMFER_D10" % next_t
        tools.append(
            {
                "name": ch_name,
                "tool_type": "chamfer_mill",
                "tool_number": next_t,
                "diameter": 10.0,
                "tip_angle_deg": 90.0,
                "flute_length": 15.0,
                "overall_length": 65.0,
                "flute_count": 2,
            }
        )
        p_ch = recommend_cutting_parameters(mat_key, "chamfer", 10.0, 2, max_spindle_rpm=max_spindle_rpm)
        ops_plan.append(
            {
                "stage": "deburr_chamfer",
                "name": "OP09_DEBURR",
                "kind": "mill",
                "operation_type": "planar_deburring",
                "tool_name": ch_name,
                "spindle_rpm": p_ch["spindle_rpm"],
                "cut_feed": p_ch["cut_feed"],
            }
        )

    return {
        "material": mat_key,
        "blank_offset_mm": blank_offset,
        "tool_count": len(tools),
        "operation_count": len(ops_plan),
        "tools": tools,
        "operations": ops_plan,
        "has_3plus2_features": bool(analysis.get("has_3plus2_features")),
        "is_rotational_part": bool(analysis.get("is_rotational_part")),
    }


def op_plan_cam_machining_process(ops, params):
    """Preview (execute=False) or build & generate (execute=True) a complete 3-axis CAM process plan."""
    work = ops._work_part()
    bodies = list(work.Bodies)
    if not bodies:
        raise RuntimeError("Work part has no solid bodies to plan")
    body_index = int(params.get("body_index", 0))
    analysis = analyze_body_cam_features(ops, bodies[body_index])
    material = params.get("material", "AL6061")
    max_rpm = positive_number("max_spindle_rpm", params.get("max_spindle_rpm", 12000.0))
    blank_offset = float(params.get("blank_offset", 2.0))
    plan = build_process_plan(
        analysis,
        material=material,
        max_spindle_rpm=max_rpm,
        blank_offset=blank_offset,
        include_finishing=bool(params.get("include_finishing", True)),
        include_holes=bool(params.get("include_holes", True)),
        include_chamfer=bool(params.get("include_chamfer", False)),
    )

    if not bool(params.get("execute", False)):
        return {
            "ok": True,
            "mode": "preview",
            "analysis_summary": {
                "dimensions_mm": analysis["dimensions_mm"],
                "hole_count": analysis["hole_count"],
                "boss_count": analysis["boss_count"],
                "min_internal_corner_radius_mm": analysis["min_internal_corner_radius_mm"],
                "has_3plus2_features": analysis["has_3plus2_features"],
                "is_rotational_part": analysis["is_rotational_part"],
            },
            "plan": plan,
        }

    ctx_res = op_create_cam_mcs_setup(
        ops,
        {
            "program_name": params.get("program_name", "MCP_PROGRAM"),
            "method_name": params.get("method_name", "MCP_METHOD"),
            "mcs_name": params.get("mcs_name", "MCP_MCS_G54"),
            "geometry_name": params.get("geometry_name", "MCP_WORKPIECE"),
            "fixture_offset": params.get("fixture_offset", 1),
            "blank_offset": blank_offset,
            "part_body_indices": [body_index],
        },
    )

    created_tools = []
    for t_spec in plan["tools"]:
        created_tools.append(op_create_cam_tool_pro(ops, t_spec))

    created_ops = []
    op_errors = []
    for op_spec in plan["operations"]:
        try:
            call_params = dict(op_spec)
            call_params["program_name"] = ctx_res["program_name"]
            call_params["method_name"] = ctx_res["method_name"]
            call_params["geometry_name"] = ctx_res["geometry_name"]
            call_params["part_body_indices"] = [body_index]
            call_params["generate_toolpath"] = False
            if op_spec["kind"] == "hole":
                res = op_create_cam_hole_operation(ops, call_params)
            else:
                res = op_create_cam_3axis_operation(ops, call_params)
            created_ops.append({"name": op_spec["name"], "stage": op_spec["stage"], "ok": res["ok"], "warnings": res.get("warnings", [])})
        except Exception as exc:
            op_errors.append({"name": op_spec["name"], "stage": op_spec["stage"], "error": str(exc)})

    gen_report = None
    if bool(params.get("generate_toolpaths", True)) and created_ops:
        gen_report = ops._op_generate_cam_toolpath(
            {
                "operation_names": [o["name"] for o in created_ops],
                "backend": str(params.get("backend", "auto")),
            }
        )

    return {
        "ok": len(op_errors) == 0 and (gen_report is None or bool(gen_report.get("ok"))),
        "mode": "executed",
        "context": ctx_res,
        "tools_created": len(created_tools),
        "operations_created": created_ops,
        "operation_errors": op_errors,
        "generation_report": gen_report,
        "analysis_summary": {
            "dimensions_mm": analysis["dimensions_mm"],
            "hole_count": analysis["hole_count"],
            "boss_count": analysis["boss_count"],
            "min_internal_corner_radius_mm": analysis["min_internal_corner_radius_mm"],
        },
    }
