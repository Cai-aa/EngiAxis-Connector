# -*- coding: utf-8 -*-
"""Toolpath quality audit (gouge check, tool overhang, duplicate T#, efficiency) and built-in sim01-sim18 machine library."""

from __future__ import print_function

import os
import re

from nx_cam._helpers import safe_destroy
from nx_cam.tooling import op_inspect_cam_tools


def _sim_template_dirs():
    dirs = []
    ugii = os.environ.get("UGII_BASE_DIR", "").strip()
    if ugii:
        dirs.append(os.path.join(ugii, "MACH", "resource", "template_part", "metric"))
        dirs.append(os.path.join(ugii, "MACH", "resource", "library", "machine", "installed_machines"))
    return dirs


def op_list_builtin_sim_machines(_ops, params):
    """Enumerate Siemens NX's installed sim01-sim18 simulation machines."""
    query = str(params.get("query") or "").strip().lower()
    seen = set()
    machines = []
    pattern = re.compile(r"^(sim\d{2}_[a-z0-9_]+)\.prt$", re.IGNORECASE)
    for d in _sim_template_dirs():
        if not os.path.isdir(d):
            continue
        for entry in sorted(os.listdir(d)):
            m = pattern.match(entry)
            if not m:
                continue
            name = m.group(1)
            key = name.lower()
            if key in seen:
                continue
            if query and query not in key:
                continue
            seen.add(key)
            axes = "5ax" if "5ax" in key else ("4ax" if "4ax" in key else ("millturn" if ("millturn" in key or "turnmill" in key) else ("2ax_turn" if "turn" in key else "3ax")))
            ctrl = "fanuc" if "fanuc" in key else ("sinumerik" if "sinumerik" in key else ("heidenhain" if "tnc" in key else ("okuma" if "okuma" in key else "other")))
            machines.append(
                {
                    "id": name,
                    "axes": axes,
                    "controller": ctrl,
                    "file": entry,
                }
            )
    return {"ok": True, "count": len(machines), "machines": machines}


def op_mount_builtin_sim_machine(ops, params):
    """Resolve an installed sim01-sim18 machine, check simulation readiness, and delegate binding safely."""
    machine_query = str(params.get("machine_id") or params.get("machine_query") or "").strip()
    if not machine_query:
        raise ValueError("machine_id or machine_query is required")
    matches = op_list_builtin_sim_machines(ops, {"query": machine_query})
    if not matches.get("machines"):
        raise ValueError("No installed NX simulation machine matched %r" % machine_query)
    selected = matches["machines"][0]
    dry_run = bool(params.get("dry_run", True))
    req_axes = params.get("required_axes")
    if req_axes is None:
        if selected["axes"] == "5ax":
            req_axes = ["X", "Y", "Z", "B", "C"]
        elif selected["axes"] == "4ax":
            req_axes = ["X", "Y", "Z", "A"]
        elif selected["axes"] == "2ax_turn":
            req_axes = ["X", "Z"]
        else:
            req_axes = ["X", "Y", "Z"]

    readiness = None
    if hasattr(ops, "_op_inspect_machine_simulation_readiness"):
        try:
            readiness = ops._op_inspect_machine_simulation_readiness(
                {"machine_query": selected["id"], "required_axes": req_axes}
            )
        except Exception as exc:
            readiness = {"ok": False, "error": str(exc)}

    bind_result = None
    if hasattr(ops, "_op_bind_machine_tool_from_library"):
        bind_params = {
            "machine_query": selected["id"],
            "dry_run": dry_run,
            "replace_existing": bool(params.get("replace_existing", False)),
        }
        if params.get("confirmation"):
            bind_params["confirmation"] = params["confirmation"]
        try:
            bind_result = ops._op_bind_machine_tool_from_library(bind_params)
        except Exception as exc:
            bind_result = {"ok": False, "error": str(exc)}

    return {
        "ok": True,
        "selected_machine": selected,
        "required_axes": req_axes,
        "dry_run": dry_run,
        "readiness": readiness,
        "bind_result": bind_result,
    }


def op_audit_cam_toolpaths(ops, params):
    """Run deep quality audit across all CAM operations and cutting tools."""
    setup = ops._cam_setup()
    ops_report = ops._op_inspect_cam_operations({"include_times": True})
    tools_report = op_inspect_cam_tools(ops, {})
    tool_by_name = {t["name"]: t for t in tools_report.get("tools", [])}

    findings = []
    op_audits = []
    run_gouge = bool(params.get("run_gouge_check", False))

    if tools_report.get("duplicate_tool_numbers"):
        findings.append(
            {
                "severity": "fail",
                "rule": "duplicate_tool_number",
                "detail": "Duplicate T-numbers found: %s" % tools_report["duplicate_tool_numbers"],
            }
        )

    for op_rec in ops_report.get("operations", []):
        name = op_rec.get("name")
        has_path = bool(op_rec.get("path_exists"))
        path_len = float(op_rec.get("toolpath_length") or 0.0)
        cut_t = float(op_rec.get("cutting_time_minutes") or 0.0)
        tot_t = float(
            op_rec.get("total_time_minutes")
            if op_rec.get("total_time_minutes") is not None
            else (op_rec.get("toolpath_time_minutes") or 0.0)
        )
        eff_pct = round(100.0 * cut_t / tot_t, 1) if tot_t > 1e-6 else None

        item = {
            "name": name,
            "path_exists": has_path,
            "toolpath_length_mm": round(path_len, 2),
            "cutting_time_minutes": round(cut_t, 3),
            "total_time_minutes": round(tot_t, 3),
            "cutting_efficiency_pct": eff_pct,
            "gouge_check": "skipped",
        }
        if not has_path:
            findings.append({"severity": "fail", "rule": "missing_toolpath", "operation": name, "detail": "Operation has no generated toolpath"})
        elif path_len <= 0.0:
            findings.append({"severity": "warn", "rule": "zero_length_toolpath", "operation": name, "detail": "Generated toolpath length is 0 mm"})

        # Overhang check vs tool flute/overall length
        t_name = op_rec.get("tool_name")
        t_info = tool_by_name.get(t_name) if t_name else None
        if t_info and t_info.get("flute_length") and t_info.get("overall_length"):
            if float(t_info["overall_length"]) <= float(t_info["flute_length"]):
                findings.append({"severity": "warn", "rule": "tool_overhang_invalid", "operation": name, "tool": t_name, "detail": "overall_length <= flute_length"})

        # Optional NX gouge check using verified setup.CreateGougeCheckBuilder
        if run_gouge and has_path and hasattr(setup, "CreateGougeCheckBuilder"):
            try:
                op_obj = ops._cam_find_operation(setup, name)
                gb = setup.CreateGougeCheckBuilder([op_obj])
                try:
                    gb.CheckToolHolder = True
                    gb.Commit()
                    item["gouge_check"] = "executed"
                finally:
                    safe_destroy(gb)
            except Exception as exc:
                item["gouge_check"] = "error: %s" % exc
                findings.append({"severity": "warn", "rule": "gouge_check_error", "operation": name, "detail": str(exc)})

        op_audits.append(item)

    has_fail = any(f["severity"] == "fail" for f in findings)
    has_warn = any(f["severity"] == "warn" for f in findings)
    return {
        "ok": not has_fail,
        "audit_status": "fail" if has_fail else ("warn" if has_warn else "pass"),
        "all_have_toolpaths": bool(ops_report.get("all_have_toolpaths")),
        "operation_count": len(op_audits),
        "tool_count": tools_report.get("count", 0),
        "duplicate_tool_numbers": tools_report.get("duplicate_tool_numbers", {}),
        "operations": op_audits,
        "findings": findings,
        "production_certified": False,
    }
