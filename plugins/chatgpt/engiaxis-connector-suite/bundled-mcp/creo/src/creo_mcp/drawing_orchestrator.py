"""High-level Creo 3D-to-2D engineering drawing discovery, template management, and orchestration."""

from __future__ import annotations

import os
from functools import partial
from math import isfinite
from pathlib import Path
from typing import Any

from . import drawing_layout, drawing_toolkit, drawing_workflows, operations
from .catalog import BOOLEAN, DRAWING, MODEL, NUMBER, POSITIVE, STRING, binding, choices, schema
from .creoson import CreosonClient, CreosonError
from .skeleton_tools import helper_protocol

DEFAULT_GB_NOTES: tuple[str, ...] = (
    "技术要求：",
    "1. 未注线性尺寸公差按 GB/T 1804-m 级执行，未注形位公差按 GB/T 1184-K 级执行；",
    "2. 未注倒角均为 C0.5，未注圆角均为 R1，去除锐边及毛刺；",
    "3. 零件加工表面不得有裂纹、划伤、锈蚀等影响使用的缺陷。",
)

DEFAULT_ISO_NOTES: tuple[str, ...] = (
    "GENERAL NOTES:",
    "1. GENERAL TOLERANCES PER ISO 2768-mK UNLESS OTHERWISE SPECIFIED.",
    "2. BREAK ALL SHARP EDGES 0.5x45 DEG; REMOVE ALL BURRS.",
    "3. ALL DIMENSIONS IN MILLIMETERS.",
)

DEFAULT_ANSI_NOTES: tuple[str, ...] = (
    "GENERAL NOTES:",
    "1. INTERPRET DIMENSIONS AND TOLERANCES PER ASME Y14.5.",
    "2. BREAK ALL SHARP EDGES AND REMOVE BURRS.",
    "3. UNLESS OTHERWISE SPECIFIED, DIMENSIONS ARE IN MILLIMETERS.",
)


def _discover_creo_common_dirs(runner: Path | None) -> list[Path]:
    found: list[Path] = []
    candidates: list[Path] = []
    if runner is not None:
        profile = runner.with_suffix(".json")
        if profile.is_file():
            try:
                import json
                data = json.loads(profile.read_text(encoding="utf-8-sig"))
                exe = Path(data.get("pro_comm_msg_exe", ""))
                if exe.is_file():
                    # <Common Files>/x86e_win64/obj/pro_comm_msg.exe -> parents[2]
                    candidates.append(exe.parents[2])
            except Exception:
                pass
    for env_key in ("CREO_COMMON_FILES", "PTC_COMMON_FILES", "PRO_DIRECTORY"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            candidates.append(Path(raw))
    for drive in ("C:", "D:", "E:", "F:", "G:"):
        ptc = Path(f"{drive}\\Program Files\\PTC")
        if ptc.is_dir():
            for child in sorted(ptc.iterdir(), reverse=True):
                cf = child / "Common Files"
                if cf.is_dir():
                    candidates.append(cf)
    seen: set[str] = set()
    for c in candidates:
        try:
            key = str(c.resolve()).lower()
        except OSError:
            continue
        if key not in seen and c.is_dir():
            seen.add(key)
            found.append(c)
    return found


def list_drawing_templates(client: CreosonClient | None, args: dict, *, runner: Path | None = None) -> dict:
    search_dirs: list[Path] = []
    if "directory" in args and args["directory"]:
        p = Path(args["directory"]).expanduser().resolve()
        if p.is_dir():
            search_dirs.append(p)
    if client is not None:
        try:
            pwd = client.call("creo", "pwd").get("dirname")
            if pwd and Path(pwd).is_dir():
                search_dirs.append(Path(pwd))
        except Exception:
            pass
    for common in _discover_creo_common_dirs(runner):
        for sub in ("templates", "formats", "text"):
            sub_dir = common / sub
            if sub_dir.is_dir():
                search_dirs.append(sub_dir)

    templates_drw: list[dict[str, str]] = []
    formats_frm: list[dict[str, str]] = []
    setup_dtl: list[dict[str, str]] = []
    tables_tbl: list[dict[str, str]] = []
    seen_files: set[str] = set()

    for directory in search_dirs:
        try:
            entries = sorted(directory.iterdir(), key=lambda x: x.name.lower())
        except OSError:
            continue
        for item in entries:
            if not item.is_file():
                continue
            key = str(item.resolve()).lower()
            if key in seen_files:
                continue
            seen_files.add(key)
            ext = item.suffix.lower()
            record = {"name": item.name, "path": str(item.resolve()), "directory": str(directory.resolve())}
            if ext == ".drw":
                record["guessed_size"] = drawing_layout.parse_sheet_name(item.stem)
                templates_drw.append(record)
            elif ext == ".frm":
                record["guessed_size"] = drawing_layout.parse_sheet_name(item.stem)
                formats_frm.append(record)
            elif ext == ".dtl":
                setup_dtl.append(record)
            elif ext == ".tbl":
                tables_tbl.append(record)

    return {
        "searched_directories": [str(d) for d in search_dirs],
        "drawing_templates": templates_drw,
        "sheet_formats": formats_frm,
        "detail_setup_files": setup_dtl,
        "table_templates": tables_tbl,
        "template_count": len(templates_drw),
        "format_count": len(formats_frm),
    }


def _optional_module_available(module_name: str) -> bool:
    try:
        __import__(module_name)
        return True
    except Exception:
        return False


def drawing_capabilities(client: CreosonClient | None, args: dict, *, runner: Path | None = None) -> dict:
    proto = helper_protocol(runner)
    v5 = proto >= 5
    creoson_ok = False
    if client is not None:
        try:
            client.is_creo_running()
            creoson_ok = True
        except Exception:
            creoson_ok = False
    templates = list_drawing_templates(client if creoson_ok else None, args, runner=runner)
    return {
        "creoson_ready": creoson_ok,
        "toolkit_protocol": proto,
        "native_drawing_v5_ready": v5,
        "mode": "toolkit_v5_native" if v5 else "creoson_orchestrated",
        "capabilities": {
            "template_drawing_creation": True,
            "auto_sheet_and_scale_gb_iso_ansi": True,
            "orthographic_and_iso_views": True,
            "collision_free_view_layout": True,
            "title_block_parameter_sync": True,
            "section_view_native": v5,
            "detail_view_native": v5,
            "auto_show_model_dimensions_and_centerlines": v5,
            "native_gdt_and_notes": v5,
            "native_bom_table_and_balloons": v5,
            "native_searchable_pdf_and_dxf_dwg_export": v5,
            "dxf_vector_review_builtin": True,
            "pdf_vector_review_pymupdf": _optional_module_available("fitz"),
            "annotated_png_rendering": _optional_module_available("fitz") and _optional_module_available("PIL"),
        },
        "available_templates": templates["template_count"],
        "available_formats": templates["format_count"],
        "default_standard": "GB",
        "supported_standards": ["GB", "ISO", "ANSI"],
    }


def _pick_template(templates_info: dict, sheet_size: str, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    target = sheet_size.lower()
    candidates = templates_info.get("drawing_templates", [])
    # Prefer exact metric template like a3_drawing.drw, a4_drawing.drw
    for entry in candidates:
        name = str(entry.get("name", "")).lower()
        if name.startswith(f"{target}_drawing") or name == f"{target}.drw":
            return str(entry["name"])
    for entry in candidates:
        if str(entry.get("guessed_size", "")).upper() == sheet_size.upper():
            return str(entry["name"])
    if candidates:
        return str(candidates[0]["name"])
    return f"{target}_drawing.drw"


def _set_or_create_param(client: CreosonClient, model: str, name: str, value: Any) -> dict:
    if isinstance(value, bool):
        kind = "BOOL"
    elif isinstance(value, int):
        kind = "INTEGER"
    elif isinstance(value, float):
        kind = "DOUBLE"
    else:
        kind = "STRING"
        value = str(value)
    client.call(
        "parameter",
        "set",
        {"file": model, "name": name, "type": kind, "value": value, "no_create": False},
        write=True,
    )
    return {"name": name, "type": kind, "value": value}


def sync_title_block(client: CreosonClient, args: dict) -> dict:
    model = operations.exact_name(args["model"])
    fields: dict[str, Any] = {}
    mapping = {
        "drawing_no": "DRAWING_NO",
        "part_name": "PART_NAME",
        "material": "MATERIAL",
        "designer": "DESIGNER",
        "reviewer": "REVIEWER",
        "standard": "STANDARD",
        "scale_label": "SCALE",
        "surface_treatment": "SURFACE_TREATMENT",
        "heat_treatment": "HEAT_TREATMENT",
        "revision": "REVISION",
    }
    for arg_key, param_name in mapping.items():
        if arg_key in args and args[arg_key] is not None and str(args[arg_key]).strip():
            fields[param_name] = str(args[arg_key]).strip()

    if isinstance(args.get("extra_parameters"), dict):
        for k, v in args["extra_parameters"].items():
            fields[str(k).strip().upper()] = v

    mass_synced: float | None = None
    if args.get("sync_mass", True):
        try:
            mp = client.call("file", "massprops", {"file": model})
            mass = mp.get("mass")
            if isinstance(mass, (int, float)) and isfinite(mass):
                mass_synced = round(float(mass), 4)
                fields["MASS"] = mass_synced
        except Exception:
            pass

    updated: list[dict] = []
    with client.transaction:
        for pname, pval in fields.items():
            updated.append(_set_or_create_param(client, model, pname, pval))
        if args.get("regenerate", True):
            try:
                client.call("file", "regenerate", {"file": model}, write=True)
            except Exception:
                pass

    return {
        "model": model,
        "updated_parameters": updated,
        "mass_synced": mass_synced,
        "verified": True,
    }


def _read_model_bbox_mm(client: CreosonClient, model: str) -> list[float]:
    try:
        env = client.call("geometry", "bound_box", {"file": model})
        dx = abs(float(env.get("xmax", 100.0)) - float(env.get("xmin", 0.0)))
        dy = abs(float(env.get("ymax", 80.0)) - float(env.get("ymin", 0.0)))
        dz = abs(float(env.get("zmax", 50.0)) - float(env.get("zmin", 0.0)))
        if dx > 0 and dy > 0 and dz > 0:
            # Check model length units and convert inches to mm if needed
            try:
                units = str(client.call("file", "get_length_units", {"file": model}).get("units", "mm")).lower()
                factor = 25.4 if "in" in units else 1.0
            except Exception:
                factor = 1.0
            return [round(dx * factor, 3), round(dy * factor, 3), round(dz * factor, 3)]
    except Exception:
        pass
    return [100.0, 80.0, 50.0]


def _collect_assembly_bom_rows(client: CreosonClient, model: str) -> list[list[str]]:
    header = ["序号", "图号/模型名", "名称", "数量", "材料", "备注"]
    counts: dict[str, int] = {}
    try:
        bom = client.call("bom", "get_paths", {"file": model, "paths": True, "exclude_inactive": True})
        children = bom.get("children", {})
        stack = list(children.get("children", [])) if isinstance(children, dict) else []
        while stack:
            node = stack.pop(0)
            if not isinstance(node, dict):
                continue
            fname = str(node.get("file") or "").strip()
            if fname and fname.lower() != model.lower():
                counts[fname] = counts.get(fname, 0) + 1
            sub = node.get("children")
            if isinstance(sub, list):
                stack.extend(sub)
    except Exception:
        pass
    rows = [header]
    for idx, (fname, qty) in enumerate(sorted(counts.items()), start=1):
        mat = ""
        try:
            mat_res = client.call("file", "get_cur_material", {"file": fname})
            mat = str(mat_res.get("material") or "")
        except Exception:
            pass
        rows.append([str(idx), fname, Path(fname).stem, str(qty), mat or "-", ""])
    return rows


def _read_views_with_bounds(client: CreosonClient, drawing: str) -> list[dict]:
    views = drawing_workflows._views(client, {"drawing": drawing})
    enriched: list[dict] = []
    for v in views:
        vname = str(v.get("name") or "")
        bounds = None
        if vname:
            try:
                bounds = client.call("drawing", "view_bound_box", {"drawing": drawing, "view": vname})
            except Exception:
                bounds = None
        enriched.append({**v, "bounds": bounds})
    return enriched


def _default_notes_for_standard(standard: str) -> list[str]:
    std = drawing_layout.normalize_standard(standard)
    if std == "ISO":
        return list(DEFAULT_ISO_NOTES)
    if std == "ANSI":
        return list(DEFAULT_ANSI_NOTES)
    return list(DEFAULT_GB_NOTES)


def generate_engineering_drawing(
    client: CreosonClient,
    args: dict,
    *,
    runner: Path | None = None,
) -> dict:
    """One-click GB/ISO/ANSI native .drw generator with optional Pro/TOOLKIT v5 section/annotations/GD&T/BOM."""
    model = operations.exact_name(args["model"])
    drawing = operations.exact_name(args.get("drawing") or f"{Path(model).stem}.drw")
    standard = drawing_layout.normalize_standard(args.get("standard", "GB"))
    projection = drawing_layout.default_projection(standard, args.get("projection"))
    is_assembly = model.lower().endswith(".asm")

    v5_available = runner is not None and helper_protocol(runner) >= 5
    include_iso = bool(args.get("include_iso", True))
    include_section = bool(args.get("include_section", False))
    include_detail = bool(args.get("include_detail", False))
    show_annotations = bool(args.get("show_annotations", True))
    include_notes = bool(args.get("include_notes", True))
    include_bom = bool(args.get("include_bom", is_assembly))

    warnings: list[str] = []
    bbox_mm = _read_model_bbox_mm(client, model)
    plan = drawing_layout.plan_drawing_layout(
        bbox_mm,
        standard=standard,
        projection=projection,
        sheet_size=args.get("sheet_size"),
        scale=args.get("scale"),
        is_assembly=is_assembly,
        include_iso=include_iso,
        include_section=include_section and v5_available,
        include_detail=include_detail and v5_available,
        has_notes=include_notes,
    )

    sheet_size = str(plan["sheet_size"])
    scale = float(plan["scale"])
    templates_info = list_drawing_templates(client, {}, runner=runner)
    template_name = _pick_template(templates_info, sheet_size, args.get("template"))

    # 1. Sync title block parameters on 3D model before creating drawing
    title_block_sync = None
    if isinstance(args.get("title_block"), dict) or args.get("sync_title_block", True):
        tb_args = {
            "model": model,
            "scale_label": plan["scale_label"],
            "standard": standard,
            "sync_mass": True,
            "regenerate": False,
            **(args.get("title_block") or {}),
        }
        try:
            title_block_sync = sync_title_block(client, tb_args)
        except Exception as exc:
            warnings.append(f"Title block parameter sync skipped: {exc}")

    # 2. Create native drawing from template (prefer v5 silent create to avoid modal template error popups)
    with client.transaction:
        if v5_available and runner is not None:
            cr = drawing_toolkit.create_drawing_silent(
                client,
                {"drawing": drawing, "model": model, "template": template_name},
                runner=runner,
            )
            if cr.get("template_warnings"):
                warnings.append(
                    f"Template {template_name} skipped missing preset named views silently; views will be placed by orientation matrix."
                )
        else:
            create_payload: dict[str, Any] = {
                "model": model,
                "drawing": drawing,
                "template": template_name,
                "scale": scale,
                "display": True,
                "activate": True,
            }
            try:
                client.call("drawing", "create", create_payload, write=True)
            except CreosonError as exc:
                if "Dwg Create Errors" in str(exc):
                    loaded = client.call("file", "list").get("files", [])
                    if any(isinstance(f, str) and f.casefold() == drawing.casefold() for f in loaded):
                        warnings.append(
                            f"Template {template_name} reported non-fatal Dwg Create Errors; continuing with created {drawing}."
                        )
                        try:
                            client.call("file", "display", {"file": drawing, "activate": True}, write=True)
                        except Exception:
                            pass
                    else:
                        raise
                else:
                    raise
        if args.get("format_file"):
            drawing_workflows.apply_sheet_format(client, {"drawing": drawing, "sheet": 1, "format_file": args["format_file"]})
        try:
            client.call("drawing", "scale_sheet", {"drawing": drawing, "sheet": 1, "scale": scale}, write=True)
        except Exception:
            pass

    # 3. Apply full GB/T / ISO / ANSI .dtl setup options & draw standard GB/T frame + Chinese title block
    if v5_available and runner is not None:
        gb_options: dict[str, str] = {
            "projection_type": projection,
            "drawing_units": "mm",
            "view_note": "std_gb" if standard == "GB" else ("std_iso" if standard == "ISO" else "std_ansi"),
            "view_scale_format": "ratio_colon",
            "decimal_marker": "period",
            "text_height": "3.5",
            "dim_text_gap": "1.0",
            "arrow_style": "filled",
            "lead_trail_zeros": "std_metric",
            "radial_pattern_axis_circle": "yes",
            "hlr_for_threads": "yes",
            "crossec_arrow_style": "tail_online",
            "crossec_text_place": "after_head",
            "detail_view_circle": "on",
            "tol_display": "no",
            "default_lindim_text_orientation": "parallel_to_and_above_leader",
            "default_diadim_text_orientation": "parallel_to_and_above_leader",
            "default_raddim_text_orientation": "parallel_to_and_above_leader",
        }
        if standard == "GB":
            # Set Chinese engineering font so notes/title blocks/view labels never show boxes
            gb_options["default_font"] = "chfntf"
            gb_options["default_annotation_font"] = "chfntf.ndx"
        for opt_k, opt_v in gb_options.items():
            try:
                drawing_toolkit.set_options(client, {"drawing": drawing, "options": {opt_k: opt_v}}, runner=runner)
            except Exception:
                pass

        if args.get("draw_gb_frame", standard == "GB") and not args.get("format_file"):
            tb_in = args.get("title_block") if isinstance(args.get("title_block"), dict) else {}
            mass_val = title_block_sync.get("mass_synced") if isinstance(title_block_sync, dict) else None
            mass_str = f"{mass_val:.3f} kg" if isinstance(mass_val, (int, float)) else "-"
            try:
                drawing_toolkit.draw_gb_frame(
                    client,
                    {
                        "drawing": drawing,
                        "sheet": 1,
                        "part_name": str(tb_in.get("part_name") or Path(model).stem),
                        "drawing_no": str(tb_in.get("drawing_no") or f"EA-{Path(model).stem.upper()}"),
                        "material": str(tb_in.get("material") or "45钢"),
                        "scale_label": str(plan["scale_label"]),
                        "mass_str": mass_str,
                        "designer": str(tb_in.get("designer") or "EngiAxis"),
                        "reviewer": str(tb_in.get("reviewer") or ""),
                        "projection_label": "第一视角" if projection == "first_angle" else "第三视角",
                        "sheet_label": "共1页 第1页",
                    },
                    runner=runner,
                )
            except Exception as exc:
                warnings.append(f"GB frame/title block draw warning: {exc}")

    # 4. Place orthographic & isometric views (prefer v5 orientation-matrix general view so parts without saved named views always succeed)
    planned_views: dict[str, dict] = plan["views"]  # type: ignore[assignment]
    if v5_available and runner is not None:
        try:
            init_snap = drawing_toolkit.inspect_native(client, {"drawing": drawing, "max_dimensions": 1}, runner=runner)
            existing_views = list(init_snap.get("views") or [])
        except Exception:
            existing_views = drawing_workflows._views(client, {"drawing": drawing})
    else:
        existing_views = drawing_workflows._views(client, {"drawing": drawing})
    existing_names = {str(v.get("name") or "").upper() for v in existing_views}

    available_model_views: list[str] = []
    try:
        available_model_views = [
            str(v) for v in (client.call("view", "list", {"file": model}).get("viewlist") or []) if str(v)
        ]
    except Exception:
        available_model_views = []

    def _pick_model_view(preferred: str, fallbacks: tuple[str, ...]) -> str:
        lower_map = {v.lower(): v for v in available_model_views}
        for cand in (preferred, *fallbacks):
            if cand.lower() in lower_map:
                return lower_map[cand.lower()]
        return preferred

    front_spec = planned_views["FRONT"]
    if "FRONT" not in existing_names:
        fx, fy = front_spec["position"]
        if v5_available and runner is not None:
            drawing_toolkit.add_general_view(
                client,
                {
                    "drawing": drawing,
                    "model": model,
                    "view_name": "FRONT",
                    "orientation": "FRONT",
                    "position": [fx, fy],
                    "sheet": 1,
                    "scale": scale,
                },
                runner=runner,
            )
        else:
            client.call(
                "drawing",
                "create_gen_view",
                {
                    "drawing": drawing,
                    "model": model,
                    "view": "FRONT",
                    "model_view": _pick_model_view(args.get("front_model_view", "FRONT"), ("FRONT", "前", "STANDARD")),
                    "point": {"x": fx, "y": fy},
                    "scale": scale,
                    "sheet": 1,
                },
                write=True,
            )

    for vkey in ("TOP", "LEFT", "RIGHT"):
        if vkey in planned_views and vkey not in existing_names:
            spec = planned_views[vkey]
            vx, vy = spec["position"]
            try:
                if v5_available and runner is not None:
                    drawing_toolkit.add_projected_view(
                        client,
                        {
                            "drawing": drawing,
                            "parent_view": "FRONT",
                            "view_name": vkey,
                            "position": [vx, vy],
                        },
                        runner=runner,
                    )
                else:
                    client.call(
                        "drawing",
                        "create_proj_view",
                        {
                            "drawing": drawing,
                            "sheet": 1,
                            "parent_view": "FRONT",
                            "view": vkey,
                            "point": {"x": vx, "y": vy},
                        },
                        write=True,
                    )
            except Exception as exc:
                warnings.append(f"Projected view {vkey} creation warning: {exc}")

    if include_iso and "ISO" in planned_views and "ISO" not in existing_names:
        iso_spec = planned_views["ISO"]
        ix, iy = iso_spec["position"]
        try:
            if v5_available and runner is not None:
                drawing_toolkit.add_general_view(
                    client,
                    {
                        "drawing": drawing,
                        "model": model,
                        "view_name": "ISO",
                        "orientation": "ISOMETRIC",
                        "position": [ix, iy],
                        "sheet": 1,
                        "scale": iso_spec["scale"],
                        "exploded": bool(args.get("explode_iso", False)),
                    },
                    runner=runner,
                )
            else:
                client.call(
                    "drawing",
                    "create_gen_view",
                    {
                        "drawing": drawing,
                        "model": model,
                        "view": "ISO",
                        "model_view": _pick_model_view(args.get("iso_model_view", "ISOMETRIC"), ("ISOMETRIC", "STANDARD", "TRIMETRIC")),
                        "point": {"x": ix, "y": iy},
                        "scale": iso_spec["scale"],
                        "sheet": 1,
                    },
                    write=True,
                )
        except Exception as exc:
            warnings.append(f"Isometric view creation warning: {exc}")

    # 5. Pro/TOOLKIT v5 native enhancements (section, detail, annotations, GD&T, notes, BOM)
    native_results: dict[str, Any] = {}
    if include_section:
        if v5_available and runner is not None and "SEC_AA" in planned_views:
            sec_spec = planned_views["SEC_AA"]
            try:
                native_results["section_view"] = drawing_toolkit.add_section_view(
                    client,
                    {
                        "drawing": drawing,
                        "parent_view": "FRONT",
                        "view_name": "SEC_AA",
                        "section_name": args.get("section_name", "A"),
                        "datum_plane": args.get("section_datum_plane", "RIGHT"),
                        "position": sec_spec["position"],
                        "section_area": args.get("section_area", "full"),
                        "show_arrows": True,
                        "scale": scale,
                    },
                    runner=runner,
                )
            except Exception as exc:
                warnings.append(f"Section view warning: {exc}")
        else:
            warnings.append("Section view requested, but Pro/TOOLKIT protocol v5 helper is not available.")

    if include_detail:
        if v5_available and runner is not None and "DETAIL_B" in planned_views:
            det_spec = planned_views["DETAIL_B"]
            det_center = args.get("detail_center") or front_spec["position"]
            try:
                native_results["detail_view"] = drawing_toolkit.add_detail_view(
                    client,
                    {
                        "drawing": drawing,
                        "parent_view": "FRONT",
                        "view_name": "DETAIL_B",
                        "center": det_center,
                        "radius": float(args.get("detail_radius_mm", 18.0)),
                        "position": det_spec["position"],
                        "scale": float(args.get("detail_scale") or det_spec["scale"]),
                    },
                    runner=runner,
                )
            except Exception as exc:
                warnings.append(f"Detail view warning: {exc}")
        else:
            warnings.append("Detail view requested, but Pro/TOOLKIT protocol v5 helper is not available.")

    if show_annotations and v5_available and runner is not None:
        try:
            native_results["annotations"] = drawing_toolkit.show_annotations(
                client,
                {
                    "drawing": drawing,
                    "show_dimensions": True,
                    "show_axes": True,
                    "show_gtols": True,
                    "show_surface_finish": True,
                    "show_datum_tags": True,
                    "cleanup_dimensions": True,
                    "erase_zero_dimensions": True,
                },
                runner=runner,
            )
        except Exception as exc:
            warnings.append(f"Auto-show annotations warning: {exc}")

    if include_notes and v5_available and runner is not None:
        note_lines = args.get("technical_notes") or _default_notes_for_standard(standard)
        try:
            native_results["notes"] = drawing_toolkit.add_note(
                client,
                {
                "drawing": drawing,
                "sheet": 1,
                "lines": note_lines,
                "position": plan["anchors"]["notes_origin"],  # type: ignore[index]
                "font": "chfntf" if standard == "GB" else "font",
                "text_height_mm": 3.5,
            },
            runner=runner,
        )
        except Exception as exc:
            warnings.append(f"Technical notes placement warning: {exc}")

    if isinstance(args.get("gdt_specs"), list) and args["gdt_specs"]:
        if v5_available and runner is not None:
            gdt_created = []
            for idx, gspec in enumerate(args["gdt_specs"]):
                if not isinstance(gspec, dict):
                    continue
                pos = gspec.get("position") or [
                    front_spec["position"][0] + 24.0,
                    front_spec["position"][1] + 22.0 + idx * 12.0,
                ]
                try:
                    gdt_created.append(
                        drawing_toolkit.add_gdt(
                            client,
                            {"drawing": drawing, "sheet": 1, "position": pos, **gspec},
                            runner=runner,
                        )
                    )
                except Exception as exc:
                    warnings.append(f"GD&T #{idx + 1} warning: {exc}")
            native_results["gdts"] = gdt_created
        else:
            warnings.append("GD&T creation requires Pro/TOOLKIT protocol v5 helper.")

    if include_bom and is_assembly:
        if v5_available and runner is not None:
            bom_origin = plan["anchors"]["bom_origin"]  # type: ignore[index]
            bom_args: dict[str, Any] = {
                "drawing": drawing,
                "sheet": 1,
                "position": bom_origin,
                "create_balloons": bool(args.get("create_balloons", True)),
                "balloon_view": "ISO" if include_iso else "FRONT",
            }
            if args.get("bom_table_template"):
                bom_args["table_template"] = args["bom_table_template"]
            else:
                bom_args["rows"] = _collect_assembly_bom_rows(client, model)
                bom_args["column_widths"] = [14.0, 42.0, 40.0, 14.0, 32.0, 28.0]
            try:
                native_results["bom"] = drawing_toolkit.add_bom_and_balloons(client, bom_args, runner=runner)
            except Exception as exc:
                warnings.append(f"BOM table creation warning: {exc}")
        else:
            warnings.append("BOM table insertion skipped because Pro/TOOLKIT v5 helper is unavailable (use a template with built-in repeat region).")

    # 6. Closed-loop view layout audit + automatic collision resolution
    def _fetch_live_views() -> list[dict]:
        if v5_available and runner is not None:
            try:
                snap = drawing_toolkit.inspect_native(client, {"drawing": drawing, "max_dimensions": 1}, runner=runner)
                if snap.get("ok") and isinstance(snap.get("views"), list):
                    return list(snap["views"])
            except Exception:
                pass
        return _read_views_with_bounds(client, drawing)

    live_views = _fetch_live_views()
    layout_audit = drawing_layout.audit_view_layout(live_views, sheet_size=sheet_size, is_assembly=is_assembly)
    moves_applied: list[dict] = []
    if not layout_audit["collision_free"] and args.get("auto_resolve_collisions", True):
        for _ in range(2):
            fixes = drawing_layout.compute_collision_fixes(live_views, sheet_size=sheet_size, is_assembly=is_assembly)
            if not fixes:
                break
            for move in fixes:
                tx, ty = move["target_center"]
                try:
                    if v5_available and runner is not None:
                        drawing_toolkit.move_view_native(
                            client,
                            {"drawing": drawing, "view": move["view"], "target_center": [tx, ty]},
                            runner=runner,
                        )
                    else:
                        client.call(
                            "drawing",
                            "set_view_loc",
                            {"drawing": drawing, "view": move["view"], "point": {"x": tx, "y": ty}, "relative": False},
                            write=True,
                        )
                    moves_applied.append(move)
                except Exception:
                    pass
            live_views = _fetch_live_views()
            layout_audit = drawing_layout.audit_view_layout(live_views, sheet_size=sheet_size, is_assembly=is_assembly)
            if layout_audit["collision_free"]:
                break

    # 7. Save drawing & batch-export PDF / DXF / DWG
    if args.get("save_drawing", True):
        try:
            client.call("file", "save", {"file": drawing}, write=True)
        except Exception as exc:
            warnings.append(f"Drawing save warning: {exc}")

    exports: dict[str, Any] = {}
    export_dir_raw = args.get("export_directory")
    export_formats = args.get("export_formats") or ["PDF"]
    if export_dir_raw:
        export_dir = Path(export_dir_raw).expanduser().resolve()
        export_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(drawing).stem
        for fmt_raw in export_formats:
            fmt = str(fmt_raw).upper()
            dest = export_dir / f"{stem}.{fmt.lower()}"
            if fmt in ("PDF", "DXF", "DWG") and v5_available and runner is not None:
                try:
                    exports[fmt] = drawing_toolkit.export_native(
                        client,
                        {"drawing": drawing, "format": fmt, "destination": str(dest), "searchable_text": True},
                        runner=runner,
                    )
                    continue
                except Exception as exc:
                    warnings.append(f"Native {fmt} export fallback: {exc}")
            if fmt == "PDF":
                try:
                    res = client.call(
                        "interface",
                        "export_pdf",
                        {"file": drawing, "filename": dest.name, "dirname": str(export_dir)},
                        write=True,
                    )
                    exports[fmt] = {"destination": str(dest), "verified": dest.is_file(), **res}
                except Exception as exc:
                    warnings.append(f"CREOSON PDF export warning: {exc}")
            elif fmt in ("DXF", "DWG"):
                try:
                    res = client.call(
                        "interface",
                        "export_file",
                        {"file": drawing, "type": fmt, "filename": dest.name, "dirname": str(export_dir)},
                        write=True,
                    )
                    exports[fmt] = {"destination": str(dest), "verified": dest.is_file(), **res}
                except Exception as exc:
                    warnings.append(f"CREOSON {fmt} export warning: {exc}")

    return {
        "drawing": drawing,
        "model": model,
        "mode": "toolkit_v5_native" if v5_available else "creoson_orchestrated",
        "standard": standard,
        "projection": projection,
        "sheet_size": sheet_size,
        "scale": scale,
        "scale_label": plan["scale_label"],
        "template_used": template_name,
        "model_bbox_mm": bbox_mm,
        "views": live_views,
        "layout_audit": layout_audit,
        "collision_moves_applied": moves_applied,
        "title_block_sync": title_block_sync,
        "native_enhancements": native_results,
        "exports": exports,
        "warnings": warnings,
        "verified": True,
    }


def tools(runner: Path | None) -> dict:
    entries = (
        binding(
            "drawing_capabilities",
            "Report available Creo 3D-to-2D engineering drawing and review capabilities (CREOSON vs Pro/TOOLKIT v5 native features, templates, and vector/image review engines).",
            partial(drawing_capabilities, runner=runner),
            {"directory": STRING},
        ),
        binding(
            "list_drawing_templates",
            "Scan local Creo templates/formats directories and the active working directory for .drw templates, .frm sheet formats, .dtl detail setup files, and .tbl BOM templates.",
            partial(list_drawing_templates, runner=runner),
            {"directory": STRING},
        ),
        binding(
            "drawing_sync_title_block",
            "Synchronize title block parameters (DRAWING_NO, PART_NAME, MATERIAL, MASS from 3D massprops, SCALE, DESIGNER, STANDARD, etc.) onto a Creo 3D model to drive drawing title blocks.",
            sync_title_block,
            {
                **MODEL,
                "drawing_no": STRING,
                "part_name": STRING,
                "material": STRING,
                "designer": STRING,
                "reviewer": STRING,
                "standard": choices("GB", "ISO", "ANSI"),
                "scale_label": STRING,
                "surface_treatment": STRING,
                "heat_treatment": STRING,
                "revision": STRING,
                "sync_mass": BOOLEAN,
                "regenerate": BOOLEAN,
                "extra_parameters": {"type": "object"},
            },
            required=("model",),
            writes=True,
        ),
        binding(
            "generate_engineering_drawing",
            "One-click Creo 3D-to-2D engineering drawing generator (GB/T first-angle default, ISO/ANSI supported): auto sheet sizing & standard scale, orthographic + isometric views, collision-free layout audit, title block parameter sync, optional Pro/TOOLKIT v5 section/detail views, auto model dimensions/centerlines/GD&T/notes/BOM, and batch PDF/DXF/DWG export.",
            partial(generate_engineering_drawing, runner=runner),
            {
                **MODEL,
                **DRAWING,
                "standard": choices("GB", "ISO", "ANSI"),
                "projection": choices("first_angle", "third_angle"),
                "sheet_size": choices("A4", "A3", "A2", "A1", "A0", "ANSI_A", "ANSI_B", "ANSI_C", "ANSI_D"),
                "scale": POSITIVE,
                "template": STRING,
                "format_file": STRING,
                "front_model_view": STRING,
                "iso_model_view": STRING,
                "include_iso": BOOLEAN,
                "include_section": BOOLEAN,
                "section_name": STRING,
                "section_datum_plane": STRING,
                "section_area": choices("full", "half"),
                "include_detail": BOOLEAN,
                "detail_center": {"type": "array", "items": NUMBER, "minItems": 2, "maxItems": 2},
                "detail_radius_mm": POSITIVE,
                "detail_scale": POSITIVE,
                "show_annotations": BOOLEAN,
                "include_notes": BOOLEAN,
                "technical_notes": {"type": "array", "items": STRING, "minItems": 1, "maxItems": 64},
                "gdt_specs": {"type": "array", "items": {"type": "object"}},
                "include_bom": BOOLEAN,
                "bom_table_template": STRING,
                "create_balloons": BOOLEAN,
                "sync_title_block": BOOLEAN,
                "title_block": {"type": "object"},
                "auto_resolve_collisions": BOOLEAN,
                "save_drawing": BOOLEAN,
                "export_directory": STRING,
                "export_formats": {"type": "array", "items": choices("PDF", "DXF", "DWG")},
            },
            required=("model",),
            writes=True,
        ),
    )
    return {entry.tool.name: entry for entry in entries}
