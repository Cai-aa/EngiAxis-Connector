# -*- coding: utf-8 -*-
"""G-code safety auditing, bilingual CNC Setup/Program Sheet generation, and manufacturing pack export."""

from __future__ import print_function

import csv
import datetime
import hashlib
import html
import io
import json
import os
import re

from nx_cam._helpers import ask_bounding_box_mm, effective_workspace, safe_file_basename, safe_int


_GCODE_WORD_RE = re.compile(r"\b([GMTFSHDXYZABCUVIJKR])([+-]?\d+(?:\.\d+)?)\b", re.IGNORECASE)


def audit_nc_gcode_safety(text, max_preview_lines=10, machine_limits=None, safe_rapid_z_floor=None):
    """Parse NC G-code and execute shop-floor safety rule checks.

    Returns both summary statistics (`g_codes`, `m_codes`, `tools`, `axis_bounds`, ...)
    and `safety_checks` (pass/warn/fail items). Output is NEVER production-certified.
    """
    lines = (text or "").splitlines()
    non_empty = [ln.strip() for ln in lines if ln.strip()]
    g_codes = set()
    m_codes = set()
    tools = set()
    h_regs = set()
    d_regs = set()
    max_spindle = None
    max_feed = None
    rapid_moves = 0
    cutting_moves = 0
    bounds = {}

    modal_motion = None
    spindle_on = False
    active_tool = None
    active_h = None
    first_cut_without_spindle_line = None
    g43_mismatch_lines = []
    rapid_below_floor_lines = []
    has_wcs = False
    tool_changes = []

    for lineno, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("%") or line.startswith("(") or line.startswith(";"):
            continue
        code_part = re.sub(r"\([^)]*\)", "", line).split(";")[0].strip()
        if not code_part:
            continue
        words = []
        for l_raw, n_raw in _GCODE_WORD_RE.findall(code_part):
            letter = l_raw.upper()
            try:
                val = float(n_raw)
            except ValueError:
                continue
            words.append((letter, val, n_raw))

        line_has_cut_move = False
        line_has_rapid = False
        line_z = None
        line_g43 = False
        line_h = None
        for letter, val, n_raw in words:
            if letter == "G":
                if abs(val - int(val)) < 1e-6:
                    iv = int(val)
                    fmt = "G%02d" % iv if 0 <= iv < 10 else "G%d" % iv
                else:
                    fmt = "G%s" % n_raw
                g_codes.add(fmt)
                if fmt in ("G00", "G0"):
                    modal_motion = "G00"
                    rapid_moves += 1
                    line_has_rapid = True
                elif fmt in ("G01", "G02", "G03"):
                    modal_motion = fmt
                    cutting_moves += 1
                    line_has_cut_move = True
                elif fmt in ("G54", "G55", "G56", "G57", "G58", "G59"):
                    has_wcs = True
                elif fmt == "G43":
                    line_g43 = True
            elif letter == "M":
                iv = int(val)
                fmt = "M%02d" % iv if 0 <= iv < 10 else "M%d" % iv
                m_codes.add(fmt)
                if fmt in ("M03", "M04"):
                    spindle_on = True
                elif fmt == "M05":
                    spindle_on = False
                elif fmt == "M06":
                    tool_changes.append({"line": lineno, "tool": active_tool})
            elif letter == "T":
                iv = int(val)
                active_tool = iv
                tools.add("T%d" % iv)
            elif letter == "H":
                iv = int(val)
                active_h = iv
                line_h = iv
                h_regs.add("H%d" % iv)
            elif letter == "D":
                d_regs.add("D%d" % int(val))
            elif letter == "S":
                max_spindle = val if max_spindle is None else max(max_spindle, val)
            elif letter == "F":
                max_feed = val if max_feed is None else max(max_feed, val)
            elif letter in ("X", "Y", "Z", "A", "B", "C", "U", "V"):
                if letter == "Z":
                    line_z = val
                entry = bounds.get(letter)
                if entry is None:
                    bounds[letter] = [val, val]
                else:
                    entry[0] = min(entry[0], val)
                    entry[1] = max(entry[1], val)

        if line_g43 and line_h is not None and active_tool is not None and line_h != active_tool:
            g43_mismatch_lines.append({"line": lineno, "T": active_tool, "H": line_h})
        if (
            line_has_cut_move
            and not spindle_on
            and first_cut_without_spindle_line is None
            and not any(c in g_codes for c in ("G96", "G97"))
        ):
            # Ignore pure wire EDM / dry moves where M03 isn't used (only flag if milling spindle codes absent? track as warn)
            first_cut_without_spindle_line = lineno
        if (
            safe_rapid_z_floor is not None
            and modal_motion == "G00"
            and line_z is not None
            and line_z < float(safe_rapid_z_floor)
            and not line_has_cut_move
        ):
            rapid_below_floor_lines.append({"line": lineno, "Z": line_z})

    has_program_end = any(c in m_codes for c in ("M30", "M02")) or any(
        "M30" in ln.upper() or "M02" in ln.upper() or "END PGM" in ln.upper()
        for ln in non_empty[-10:]
    )

    safety_checks = []
    safety_checks.append(
        {
            "rule": "program_end",
            "status": "pass" if has_program_end else "warn",
            "detail": "Found M30/M02/END PGM" if has_program_end else "No standard M30/M02 program end found in last 10 lines",
        }
    )
    if has_wcs:
        safety_checks.append({"rule": "work_offset", "status": "pass", "detail": "Found WCS offset (G54-G59)"})
    else:
        safety_checks.append({"rule": "work_offset", "status": "warn", "detail": "No G54-G59 offset detected (verify controller default WCS)"})

    if tools:
        if g43_mismatch_lines:
            safety_checks.append(
                {
                    "rule": "tool_length_comp_match",
                    "status": "warn",
                    "detail": "G43 H register differs from active T on lines: %s" % g43_mismatch_lines[:5],
                }
            )
        else:
            safety_checks.append(
                {
                    "rule": "tool_length_comp_match",
                    "status": "pass",
                    "detail": "Tool offsets consistent across %d tool(s)" % len(tools),
                }
            )

    if first_cut_without_spindle_line is not None and ("M03" in m_codes or "M04" in m_codes):
        safety_checks.append(
            {
                "rule": "spindle_before_cut",
                "status": "fail",
                "detail": "Cutting move at line %d precedes spindle start (M03/M04)" % first_cut_without_spindle_line,
            }
        )
    elif "M03" in m_codes or "M04" in m_codes:
        safety_checks.append({"rule": "spindle_before_cut", "status": "pass", "detail": "Spindle started before cutting moves"})

    if safe_rapid_z_floor is not None:
        safety_checks.append(
            {
                "rule": "safe_rapid_z_floor",
                "status": "warn" if rapid_below_floor_lines else "pass",
                "detail": (
                    "Rapid G00 Z below %.2f mm on %d line(s): %s"
                    % (float(safe_rapid_z_floor), len(rapid_below_floor_lines), rapid_below_floor_lines[:5])
                    if rapid_below_floor_lines
                    else "All G00 Z rapids stay >= %.2f mm" % float(safe_rapid_z_floor)
                ),
            }
        )

    if isinstance(machine_limits, dict):
        limit_violations = []
        for axis, lim in machine_limits.items():
            ax = str(axis).upper()
            if ax not in bounds or not isinstance(lim, (list, tuple)) or len(lim) != 2:
                continue
            lo, hi = float(lim[0]), float(lim[1])
            b_lo, b_hi = bounds[ax]
            if b_lo < lo or b_hi > hi:
                limit_violations.append({"axis": ax, "actual": [b_lo, b_hi], "limit": [lo, hi]})
        safety_checks.append(
            {
                "rule": "machine_axis_limits",
                "status": "fail" if limit_violations else "pass",
                "detail": (
                    "Travel limit exceeded: %s" % limit_violations
                    if limit_violations
                    else "All NC axes within specified machine limits"
                ),
            }
        )

    has_fail = any(c["status"] == "fail" for c in safety_checks)
    has_warn = any(c["status"] == "warn" for c in safety_checks)
    return {
        "total_lines": len(lines),
        "non_empty_lines": len(non_empty),
        "g_codes": sorted(g_codes),
        "m_codes": sorted(m_codes),
        "tools": sorted(tools),
        "h_registers": sorted(h_regs),
        "d_registers": sorted(d_regs),
        "tool_change_count": len(tool_changes),
        "max_spindle_rpm": max_spindle,
        "max_feed_rate": max_feed,
        "rapid_move_words": rapid_moves,
        "cutting_move_words": cutting_moves,
        "axis_bounds": {ax: {"min": round(rng[0], 4), "max": round(rng[1], 4)} for ax, rng in sorted(bounds.items())},
        "has_program_end": has_program_end,
        "header_preview": non_empty[:max_preview_lines],
        "footer_preview": non_empty[-max_preview_lines:] if len(non_empty) > max_preview_lines else non_empty,
        "safety_checks": safety_checks,
        "safety_status": "fail" if has_fail else ("warn" if has_warn else "pass"),
    }


def _read_text_auto(path):
    """Read raw file bytes and decode UTF-8, falling back to GB18030 (Chinese Windows NX locale) then Latin-1."""
    with open(path, "rb") as handle:
        raw = handle.read()
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _op_total_time_minutes(op):
    val = op.get("total_time_minutes")
    if val is None:
        val = op.get("toolpath_time_minutes")
    return float(val or 0.0)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def render_shop_doc_html(data):
    """Render a zero-CDN, print-friendly bilingual CNC Setup & Program Sheet HTML."""
    esc = html.escape
    part_name = esc(str(data.get("part_name") or "NX Part"))
    created_at = esc(str(data.get("generated_at") or ""))
    material = esc(str(data.get("material") or "Unspecified"))
    total_time = data.get("total_time_minutes", 0.0)
    cut_time = data.get("total_cutting_time_minutes", 0.0)
    bbox = data.get("part_dimensions_mm")

    tool_rows = []
    for t in data.get("tools", []):
        tool_rows.append(
            "<tr><td>T%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>H%s / D%s</td></tr>"
            % (
                esc(str(t.get("tool_number", "-"))),
                esc(str(t.get("name", ""))),
                esc(str(t.get("tool_type", ""))),
                esc(str(t.get("diameter", "-"))),
                esc(str(t.get("corner_radius", "-"))),
                esc("%s / %s" % (t.get("flute_length", "-"), t.get("overall_length", "-"))),
                esc(str(t.get("length_offset_register", t.get("tool_number", "-")))),
                esc(str(t.get("cutcom_register", t.get("tool_number", "-")))),
            )
        )

    op_rows = []
    for idx, op in enumerate(data.get("operations", []), start=1):
        status = "OK" if op.get("path_exists") else "MISSING"
        badge_cls = "ok" if op.get("path_exists") else "err"
        op_rows.append(
            "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td><span class='badge %s'>%s</span></td></tr>"
            % (
                idx,
                esc(str(op.get("name", ""))),
                esc(str(op.get("type", ""))),
                esc(str(op.get("tool_name", "-"))),
                esc(str(round(float(op.get("toolpath_length") or 0.0), 1))),
                esc(str(round(float(op.get("cutting_time_minutes") or 0.0), 2))),
                esc(str(round(_op_total_time_minutes(op), 2))),
                badge_cls,
                status,
            )
        )

    mcs_rows = []
    for m in data.get("mcs_setups", []):
        mcs_rows.append(
            "<tr><td>%s</td><td>G%s</td><td>%s</td></tr>"
            % (
                esc(str(m.get("name", ""))),
                esc(str(53 + int(m.get("fixture_offset") or 1))),
                esc(str(m.get("origin", ""))),
            )
        )

    dim_str = " × ".join("%.2f" % float(d) for d in bbox) + " mm" if bbox else "—"
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>CNC 加工程序单 / Setup Sheet — {part}</title>
<style>
  body {{ font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; color: #111827; margin: 24px; line-height: 1.45; }}
  h1 {{ font-size: 20px; margin: 0 0 6px; border-bottom: 2px solid #0f172a; padding-bottom: 8px; }}
  h2 {{ font-size: 14px; margin: 18px 0 8px; color: #0f172a; text-transform: uppercase; letter-spacing: 0.02em; }}
  .meta {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; background: #f8fafc; border: 1px solid #cbd5e1; padding: 10px 12px; border-radius: 6px; font-size: 12px; }}
  .meta b {{ display: block; color: #475569; font-size: 11px; margin-bottom: 2px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 4px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }}
  th {{ background: #1e293b; color: #ffffff; font-weight: 600; }}
  tr:nth-child(even) td {{ background: #f8fafc; }}
  .badge {{ padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 600; }}
  .ok {{ background: #dcfce7; color: #166534; }}
  .err {{ background: #fee2e2; color: #991b1b; }}
  .warn {{ background: #fef3c7; color: #92400e; margin-top: 16px; padding: 8px 12px; border-left: 4px solid #d97706; font-size: 12px; }}
  @media print {{ body {{ margin: 10mm; }} }}
</style>
</head>
<body>
  <h1>CNC 加工程序单 / Setup &amp; Program Sheet</h1>
  <div class="meta">
    <div><b>零件 / Part</b>{part}</div>
    <div><b>材料 / Material</b>{mat}</div>
    <div><b>外形尺寸 / Envelope</b>{dim}</div>
    <div><b>生成时间 / Generated</b>{ts}</div>
    <div><b>工序数量 / Operations</b>{op_cnt}</div>
    <div><b>刀具数量 / Tools</b>{tool_cnt}</div>
    <div><b>切削工时 / Cut Time</b>{cut_t:.2f} min</div>
    <div><b>总工时 / Total Time</b>{tot_t:.2f} min</div>
  </div>
  <h2>坐标系与装夹 / MCS &amp; Work Offsets</h2>
  <table><thead><tr><th>MCS 名称</th><th>偏置</th><th>原点 (mm)</th></tr></thead><tbody>{mcs}</tbody></table>
  <h2>刀具清单 / Tool Crib List</h2>
  <table><thead><tr><th>刀号</th><th>名称</th><th>类型</th><th>直径 (mm)</th><th>R角</th><th>刃长/总长</th><th>偏置 H/D</th></tr></thead><tbody>{tools}</tbody></table>
  <h2>工序明细 / Operation Sequence</h2>
  <table><thead><tr><th>#</th><th>工序名称</th><th>类型</th><th>刀具</th><th>刀轨长度 (mm)</th><th>切削时间 (min)</th><th>总时间 (min)</th><th>状态</th></tr></thead><tbody>{ops}</tbody></table>
  <div class="warn"><b>安全核查提示 / Safety Notice：</b>本程序单与对应 NC 文件未经生产认证（non-certified）。上机首件切削前必须完成：1) 机床行程与夹具碰撞仿真；2) 对刀仪复测刀长与半径补偿；3) 降速 25% 单段空运行（Dry Run）与操机员签字确认。</div>
</body>
</html>
""".format(
        part=part_name,
        mat=material,
        dim=esc(dim_str),
        ts=created_at,
        op_cnt=len(data.get("operations", [])),
        tool_cnt=len(data.get("tools", [])),
        cut_t=float(cut_time or 0.0),
        tot_t=float(total_time or 0.0),
        mcs="".join(mcs_rows) or "<tr><td colspan='3'>—</td></tr>",
        tools="".join(tool_rows) or "<tr><td colspan='7'>—</td></tr>",
        ops="".join(op_rows) or "<tr><td colspan='8'>—</td></tr>",
    )


def render_shop_doc_csv(data):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Seq", "Operation", "Type", "Tool", "PathExists", "PathLength_mm", "CutTime_min", "TotalTime_min"])
    for idx, op in enumerate(data.get("operations", []), start=1):
        writer.writerow(
            [
                idx,
                op.get("name", ""),
                op.get("type", ""),
                op.get("tool_name", ""),
                bool(op.get("path_exists")),
                round(float(op.get("toolpath_length") or 0.0), 3),
                round(float(op.get("cutting_time_minutes") or 0.0), 3),
                round(_op_total_time_minutes(op), 3),
            ]
        )
    return buf.getvalue()


def collect_shop_doc_snapshot(ops, params):
    work = ops._work_part()
    setup = ops._cam_setup()
    ops_report = ops._op_inspect_cam_operations({"include_times": True})
    tools_list = []
    try:
        t_mod = ops._load_companion_module("nx_cam.tooling")
        tools_report = t_mod.op_inspect_cam_tools(ops, {})
        tools_list = tools_report.get("tools", [])
    except Exception:
        pass
    mcs_list = []
    try:
        c_mod = ops._load_companion_module("nx_cam.context")
        mcs_report = c_mod.op_list_cam_mcs_setups(ops, {})
        mcs_list = mcs_report.get("mcs_setups", [])
    except Exception:
        pass
    dims = None
    try:
        bodies = list(work.Bodies)
        if bodies:
            bb = ask_bounding_box_mm(bodies[0].Tag)
            dims = [bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]]
    except Exception:
        pass
    operations = []
    for raw_op in ops_report.get("operations", []):
        op_copy = dict(raw_op)
        tot_min = _op_total_time_minutes(op_copy)
        op_copy["total_time_minutes"] = round(tot_min, 3)
        operations.append(op_copy)
    total_time = sum(float(o.get("total_time_minutes") or 0.0) for o in operations)
    cut_time = sum(float(o.get("cutting_time_minutes") or 0.0) for o in operations)
    return {
        "part_name": getattr(work, "Leaf", None) or "NX_PART",
        "part_path": getattr(work, "FullPath", None),
        "material": params.get("material") or "Unspecified",
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "part_dimensions_mm": dims,
        "mcs_setups": mcs_list,
        "tools": tools_list,
        "operations": operations,
        "operation_count": len(operations),
        "all_have_toolpaths": bool(ops_report.get("all_have_toolpaths")),
        "total_cutting_time_minutes": round(cut_time, 3),
        "total_time_minutes": round(total_time, 3),
        "production_certified": False,
    }


def op_inspect_cam_nc_output_pro(ops, params):
    path = ops._workspace_exchange_path(
        params.get("file_name"),
        {".nc", ".tap", ".mpf", ".ptp", ".h", ".iso", ".eia"},
        must_exist=True,
    )
    max_preview = safe_int("max_preview_lines", params.get("max_preview_lines", 10), 1, 50)
    content = _read_text_auto(path)
    summary = audit_nc_gcode_safety(
        content,
        max_preview_lines=max_preview,
        machine_limits=params.get("machine_limits"),
        safe_rapid_z_floor=params.get("safe_rapid_z_floor"),
    )
    return {
        "ok": True,
        "file_path": path,
        "file_name": os.path.basename(path),
        "file_size": os.path.getsize(path),
        "summary": summary,
        "production_certified": False,
    }


def op_generate_cam_shop_docs(ops, params):
    ws = effective_workspace(ops, params)
    base_name = safe_file_basename(params.get("output_prefix") or "cam_shop_doc")
    snap = collect_shop_doc_snapshot(ops, params)
    out_dir = os.path.abspath(os.path.join(ws, "shop_docs"))
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    html_path = os.path.join(out_dir, "%s.html" % base_name)
    csv_path = os.path.join(out_dir, "%s.csv" % base_name)
    json_path = os.path.join(out_dir, "%s.json" % base_name)

    with open(html_path, "w", encoding="utf-8") as f:
        f.write(render_shop_doc_html(snap))
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(render_shop_doc_csv(snap))
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)

    return {
        "ok": True,
        "output_dir": out_dir,
        "html_file": html_path,
        "csv_file": csv_path,
        "json_file": json_path,
        "operation_count": snap["operation_count"],
        "tool_count": len(snap["tools"]),
        "total_time_minutes": snap["total_time_minutes"],
        "production_certified": False,
    }


def op_export_cam_manufacturing_pack(ops, params):
    """Export NC G-code + optional CLSF + Shop Docs (HTML/CSV/JSON) + manifest + SHA256SUMS."""
    ws = effective_workspace(ops, params)
    pack_name = safe_file_basename(
        params.get("pack_name") or ("cam_pack_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    )
    machine_type = str(params.get("machine_type") or "MILL_3_AXIS").strip()
    nc_ext = str(params.get("nc_extension") or ".nc").strip().lower()
    if not nc_ext.startswith("."):
        nc_ext = "." + nc_ext
    if nc_ext not in (".nc", ".tap", ".mpf", ".ptp", ".h"):
        raise ValueError("nc_extension must be one of .nc, .tap, .mpf, .ptp, .h")

    pack_dir = os.path.abspath(os.path.join(ws, pack_name))
    if os.path.commonpath([ws, pack_dir]) != ws:
        raise ValueError("pack_name escapes workspace")
    if not os.path.isdir(pack_dir):
        os.makedirs(pack_dir)

    artifacts = []
    nc_filename = "%s%s" % (pack_name, nc_ext)
    post_res = ops._op_postprocess_cam_program_locked(
        {
            "file_name": nc_filename,
            "machine_type": machine_type,
            "operation_names": params.get("operation_names"),
            "units": params.get("units", "metric"),
            "overwrite": bool(params.get("overwrite", True)),
            "confirmation": params.get("confirmation"),
        }
    )
    nc_src = post_res["output_file"]
    nc_dst = os.path.join(pack_dir, nc_filename)
    if os.path.abspath(nc_src) != os.path.abspath(nc_dst):
        with open(nc_src, "rb") as s, open(nc_dst, "wb") as d:
            d.write(s.read())
    artifacts.append({"role": "nc_gcode", "file": nc_filename, "path": nc_dst, "size": os.path.getsize(nc_dst), "sha256": _sha256_file(nc_dst)})

    nc_safety = audit_nc_gcode_safety(
        _read_text_auto(nc_dst),
        machine_limits=params.get("machine_limits"),
        safe_rapid_z_floor=params.get("safe_rapid_z_floor"),
    )

    if bool(params.get("include_clsf", True)):
        clsf_name = "%s.cls" % pack_name
        clsf_res = ops._op_export_cam_clsf(
            {
                "file_name": clsf_name,
                "operation_names": params.get("operation_names"),
                "units": params.get("units", "metric"),
                "overwrite": True,
            }
        )
        clsf_src = clsf_res["output_file"]
        clsf_dst = os.path.join(pack_dir, clsf_name)
        if os.path.abspath(clsf_src) != os.path.abspath(clsf_dst):
            with open(clsf_src, "rb") as s, open(clsf_dst, "wb") as d:
                d.write(s.read())
        artifacts.append({"role": "clsf", "file": clsf_name, "path": clsf_dst, "size": os.path.getsize(clsf_dst), "sha256": _sha256_file(clsf_dst)})

    snap = collect_shop_doc_snapshot(ops, params)
    html_name, csv_name, json_name = "setup_sheet.html", "operations.csv", "program_data.json"
    html_p = os.path.join(pack_dir, html_name)
    csv_p = os.path.join(pack_dir, csv_name)
    json_p = os.path.join(pack_dir, json_name)
    with open(html_p, "w", encoding="utf-8") as f:
        f.write(render_shop_doc_html(snap))
    with open(csv_p, "w", encoding="utf-8-sig", newline="") as f:
        f.write(render_shop_doc_csv(snap))
    with open(json_p, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
    for role, fn, fp in (
        ("shop_doc_html", html_name, html_p),
        ("shop_doc_csv", csv_name, csv_p),
        ("shop_doc_json", json_name, json_p),
    ):
        artifacts.append({"role": role, "file": fn, "path": fp, "size": os.path.getsize(fp), "sha256": _sha256_file(fp)})

    manifest = {
        "pack_name": pack_name,
        "part_name": snap["part_name"],
        "machine_type": machine_type,
        "material": snap["material"],
        "generated_at": snap["generated_at"],
        "all_have_toolpaths": snap["all_have_toolpaths"],
        "total_time_minutes": snap["total_time_minutes"],
        "nc_safety_status": nc_safety["safety_status"],
        "nc_safety_checks": nc_safety["safety_checks"],
        "artifacts": artifacts,
        "production_certified": False,
    }
    manifest_p = os.path.join(pack_dir, "manifest.json")
    with open(manifest_p, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    sums_lines = ["%s  %s" % (a["sha256"], a["file"]) for a in artifacts]
    sums_lines.append("%s  manifest.json" % _sha256_file(manifest_p))
    sums_p = os.path.join(pack_dir, "SHA256SUMS.txt")
    with open(sums_p, "w", encoding="utf-8") as f:
        f.write("\n".join(sums_lines) + "\n")

    return {
        "ok": True,
        "pack_dir": pack_dir,
        "manifest_file": manifest_p,
        "checksums_file": sums_p,
        "artifact_count": len(artifacts) + 2,
        "nc_safety_status": nc_safety["safety_status"],
        "nc_summary": nc_safety,
        "production_certified": False,
    }
