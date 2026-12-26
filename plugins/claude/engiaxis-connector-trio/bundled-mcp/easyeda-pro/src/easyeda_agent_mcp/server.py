"""EngiAxis Connector closed-source EasyEDA Pro / JLCEDA Pro Autonomous MCP Server (v1.0.0).

Exposes 24 high-semantics, zero-click tools across 6 engineering stages:
  1. Environment & Zero-Click Session Lifecycle (5)
  2. LCSC / Library Resolution & Datasheet Part Creation (3)
  3. Declarative Schematic Compiler, Editing, Tidy & Audit (5)
  4. Constraint-Aware PCB Initialization, Rules, Auto-Place & Layout Lint (5)
  5. Hybrid 3-Engine Auto-Routing, Power Pour, DRC/Parity & Transactions (4)
  6. Verified JLCPCB Manufacturing Pack & Unified Offline Viewer Handoff (2)
"""

from __future__ import annotations

import functools
import inspect
import json
from contextlib import asynccontextmanager
from typing import Any, Literal

try:
    from mcp.server import MCPServer as _McpServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as _McpServerClass

from . import __version__
from .bridge import BridgeError, EasyEdaBridge
from .fabrication import export_manufacturing_pack, open_in_viewer_payload
from .library import create_part, inspect_device, resolve_parts
from .pcb_layout import apply_pcb_rules, initialize_pcb, inspect_pcb, layout_lint, place_pcb_components
from .pcb_routing import drc_and_parity, pcb_transaction, power_pour, route_pcb
from .schematic import audit_schematic, build_circuit, edit_schematic, inspect_schematic, tidy_schematic
from .settings import Settings
from .workspace import capture_canvas, ensure_workspace, health_check, manage_document, session_control

INSTRUCTIONS = """EasyEDA Pro / JLCEDA Pro Autonomous Engine (v1.0.0).
Never ask the user to manually create projects or switch tabs: call `easyeda_ensure_workspace` first, then `easyeda_lib_resolve_parts` -> `easyeda_sch_build_circuit` -> `easyeda_pcb_initialize` -> `easyeda_pcb_apply_rules` -> `easyeda_pcb_place` + `easyeda_pcb_layout_lint` -> `easyeda_pcb_route` -> `easyeda_pcb_power_pour` -> `easyeda_pcb_drc_and_parity` + `easyeda_capture_canvas` -> `easyeda_export_manufacturing_pack`.
"""

_SCHEMA_MAP_KEYS = frozenset({"properties", "$defs", "definitions", "patternProperties", "dependentSchemas"})
_SCHEMA_PRIMITIVE_TYPES = frozenset({"string", "integer", "number", "boolean", "array", "object"})
_SCHEMA_COMPOSITE_KEYS = frozenset({"anyOf", "oneOf", "allOf", "not", "$ref"})


def _is_null_branch(branch: object) -> bool:
    return (
        isinstance(branch, dict)
        and branch.get("type") == "null"
        and set(branch.keys()).issubset({"type", "title"})
    )


def _compact_input_schema(node: object, *, is_map: bool = False, is_required_prop: bool = False) -> object:
    if isinstance(node, list):
        return [_compact_input_schema(item, is_map=False) for item in node]
    if not isinstance(node, dict):
        return node
    if is_map:
        return {k: _compact_input_schema(v, is_map=False) for k, v in node.items()}

    if "anyOf" in node and isinstance(node["anyOf"], list) and len(node["anyOf"]) >= 2:
        if "type" not in node and not any(ck in node for ck in ("oneOf", "allOf", "not", "$ref")):
            branches = node["anyOf"]
            non_null = [b for b in branches if not _is_null_branch(b)]
            if len(non_null) < len(branches) and len(non_null) == 1 and isinstance(non_null[0], dict):
                t = non_null[0]
                t_type = t.get("type")
                if (
                    isinstance(t_type, str)
                    and t_type in _SCHEMA_PRIMITIVE_TYPES
                    and not any(ck in t for ck in _SCHEMA_COMPOSITE_KEYS)
                ):
                    merged = dict(t)
                    merged["type"] = [t_type, "null"]
                    for k, v in node.items():
                        if k in {"anyOf", "title", "$schema"}:
                            continue
                        if k == "default" and v is None and not is_required_prop:
                            continue
                        if k not in merged:
                            merged[k] = v
                    return _compact_input_schema(merged, is_map=False, is_required_prop=is_required_prop)

    req_list = node.get("required")
    req_set = set(req_list) if isinstance(req_list, list) else set()
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k in {"title", "$schema"}:
            continue
        if k == "default" and v is None and not is_required_prop:
            continue
        if k == "required" and isinstance(v, list) and len(v) == 0:
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {
                pk: _compact_input_schema(pv, is_map=False, is_required_prop=(pk in req_set))
                for pk, pv in v.items()
            }
        elif k in _SCHEMA_MAP_KEYS and isinstance(v, dict):
            out[k] = _compact_input_schema(v, is_map=True)
        else:
            out[k] = _compact_input_schema(v, is_map=False)
    return out


def _compact_json_text(text: str) -> str:
    if "\n" not in text:
        return text
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return text
    try:
        parsed = json.loads(stripped)
    except Exception:
        return text
    return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))


class _CompactMcpServer(_McpServerClass):
    """Lossless MCP wrapper: compact inputSchema, paired outputSchema/structuredContent removal, compact JSON."""

    async def list_tools(self):  # type: ignore[override]
        tools = await super().list_tools()
        out = []
        for tool in tools:
            updates: dict[str, Any] = {}
            if hasattr(tool, "inputSchema") and isinstance(tool.inputSchema, dict):
                updates["inputSchema"] = _compact_input_schema(tool.inputSchema)
            elif hasattr(tool, "input_schema") and isinstance(tool.input_schema, dict):
                updates["input_schema"] = _compact_input_schema(tool.input_schema)
            if hasattr(tool, "outputSchema") and tool.outputSchema is not None:
                updates["outputSchema"] = None
            elif hasattr(tool, "output_schema") and tool.output_schema is not None:
                updates["output_schema"] = None
            out.append(tool.model_copy(update=updates) if updates and hasattr(tool, "model_copy") else tool)
        return out

    async def call_tool(self, name: str, arguments: dict[str, Any], *args: Any, **kwargs: Any):  # type: ignore[override]
        result = await super().call_tool(name, arguments, *args, **kwargs)
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
            result = result[0]
        if isinstance(result, (list, tuple)):
            compacted = []
            for item in result:
                if getattr(item, "type", None) == "text" and isinstance(getattr(item, "text", None), str):
                    new_text = _compact_json_text(item.text)
                    if new_text != item.text and hasattr(item, "model_copy"):
                        item = item.model_copy(update={"text": new_text})
                compacted.append(item)
            return compacted
        if hasattr(result, "content") and isinstance(result.content, list):
            compacted = []
            changed = False
            for item in result.content:
                if getattr(item, "type", None) == "text" and isinstance(getattr(item, "text", None), str):
                    new_text = _compact_json_text(item.text)
                    if new_text != item.text and hasattr(item, "model_copy"):
                        item = item.model_copy(update={"text": new_text})
                        changed = True
                compacted.append(item)
            updates: dict[str, Any] = {}
            if changed:
                updates["content"] = compacted
            if getattr(result, "structured_content", None) is not None:
                updates["structured_content"] = None
            if getattr(result, "structuredContent", None) is not None:
                updates["structuredContent"] = None
            if updates and hasattr(result, "model_copy"):
                return result.model_copy(update=updates)
        return result


settings = Settings.from_environment()
bridge = EasyEdaBridge(settings)


@asynccontextmanager
async def _lifespan(_server: _McpServerClass):
    try:
        yield {}
    finally:
        await bridge.close()


mcp = _CompactMcpServer(
    "engiaxis-easyeda-pro",
    instructions=INSTRUCTIONS,
    lifespan=_lifespan,
)


def _bound_tool(fn):
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            res = fn(*args, **kwargs)
            if inspect.isawaitable(res):
                res = await res
            raw = json.dumps(res, ensure_ascii=False, default=str)
            if len(raw.encode("utf-8")) > settings.max_result_bytes:
                return {
                    "ok": True,
                    "truncated": True,
                    "preview": raw[: settings.max_result_bytes // 2],
                }
            return res
        except BridgeError as exc:
            return exc.to_dict()
        except Exception as exc:
            return BridgeError("INTERNAL_ERROR", f"{type(exc).__name__}: {exc}").to_dict()

    return mcp.tool()(wrapper)


# ── 1. Environment & Zero-Click Session Lifecycle (5) ─────────────────────────


@_bound_tool
async def easyeda_health() -> dict[str, Any]:
    """Inspect EasyEDA Pro installation, build, run mode, alive window sessions, and active workspace context."""
    return await health_check(bridge)


@_bound_tool
async def easyeda_ensure_workspace(
    project_name: str | None = None,
    project_path: str | None = None,
    target_kind: Literal["schematic", "pcb"] = "schematic",
    create_if_missing: bool = True,
    reuse_existing: bool = True,
    bring_to_front: bool = True,
    headless: bool | None = None,
) -> dict[str, Any]:
    """Zero-click bootstrap: reuse active window or launch EasyEDA Pro, auto-create `.eprj3` project + board if needed, and activate target tab."""
    return await ensure_workspace(
        bridge,
        project_name=project_name,
        project_path=project_path,
        target_kind=target_kind,
        create_if_missing=create_if_missing,
        reuse_existing=reuse_existing,
        bring_to_front=bring_to_front,
        headless=headless,
    )


@_bound_tool
async def easyeda_manage_document(
    action: Literal["list", "create_board", "create_schematic_page", "open", "activate", "rename"],
    kind: Literal["schematic", "pcb"] = "schematic",
    document_uuid: str | None = None,
    schematic_uuid: str | None = None,
    name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """List, create, rename, open, or activate schematic pages and PCB documents automatically."""
    return await manage_document(
        bridge,
        action=action,
        kind=kind,
        document_uuid=document_uuid,
        schematic_uuid=schematic_uuid,
        name=name,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_session_control(
    action: Literal["list", "activate", "close", "abort", "deduplicate"],
    session_id: str | None = None,
    destroy: bool = False,
) -> dict[str, Any]:
    """Focus EasyEDA Pro window, list/close sessions, or deduplicate multiple open windows."""
    return await session_control(bridge, action=action, session_id=session_id, destroy=destroy)


@_bound_tool
async def easyeda_capture_canvas(
    view: Literal["current", "schematic", "pcb", "pcb_2d", "pcb_3d"] = "current",
    document_uuid: str | None = None,
    output_path: str | None = None,
    zoom_to_fit: bool = True,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Capture a rendered PNG snapshot of the schematic, PCB 2D, or PCB 3D canvas for visual self-review."""
    return await capture_canvas(
        bridge,
        view=view,
        document_uuid=document_uuid,
        output_path=output_path,
        zoom_to_fit=zoom_to_fit,
        session_id=session_id,
    )


# ── 2. Library Resolution & Datasheet Part Creation (3) ───────────────────────


@_bound_tool
async def easyeda_lib_resolve_parts(
    queries: list[dict[str, Any] | str],
    limit_per_query: int = 5,
    include_pins: bool = True,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Batch-search LCSC IDs or keywords in EasyEDA Pro system library, ranking basic/in-stock parts with real pin geometry."""
    return await resolve_parts(
        bridge,
        queries=queries,
        limit_per_query=limit_per_query,
        include_pins=include_pins,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_lib_inspect_device(
    device_uuid: str | None = None,
    library_uuid: str | None = None,
    lcsc_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Inspect a device's full metadata, symbol pin geometry, and footprint pad geometry."""
    return await inspect_device(
        bridge,
        device_uuid=device_uuid,
        library_uuid=library_uuid,
        lcsc_id=lcsc_id,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_lib_create_part(
    symbol_spec: dict[str, Any] | None = None,
    footprint_spec: dict[str, Any] | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Create a datasheet-driven custom symbol and/or footprint via EasyEDA Pro wizards with pin-to-pad readback verification."""
    return await create_part(
        bridge,
        symbol_spec=symbol_spec,
        footprint_spec=footprint_spec,
        session_id=session_id,
    )


# ── 3. Declarative Schematic Compiler, Editing, Tidy & Audit (5) ──────────────


@_bound_tool
async def easyeda_sch_build_circuit(
    components: list[dict[str, Any]],
    nets: dict[str, list[str]],
    blocks: list[dict[str, Any]] | None = None,
    power_rails: dict[str, str] | None = None,
    title_block: dict[str, str] | None = None,
    page_uuid: str | None = None,
    page_name: str | None = None,
    clear_existing: bool = False,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Declaratively build a complete schematic circuit in one call: LCSC resolve, zoned layout, pin-accurate stubs, POWER/GROUND flags, save & authoritative netlist/ERC verification."""
    return await build_circuit(
        bridge,
        components=components,
        nets=nets,
        blocks=blocks,
        power_rails=power_rails,
        title_block=title_block,
        page_uuid=page_uuid,
        page_name=page_name,
        clear_existing=clear_existing,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_sch_edit(
    operations: list[dict[str, Any]],
    page_uuid: str | None = None,
    page_name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Apply incremental schematic edits (update_properties, move_component, delete_component, add_wire, add_net_flag, add_text) and save."""
    return await edit_schematic(
        bridge,
        operations=operations,
        page_uuid=page_uuid,
        page_name=page_name,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_sch_tidy(
    page_uuid: str | None = None,
    page_name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Detect and resolve overlapping schematic components automatically and zoom to fit."""
    return await tidy_schematic(bridge, page_uuid=page_uuid, page_name=page_name, session_id=session_id)


@_bound_tool
async def easyeda_sch_audit(
    page_uuid: str | None = None,
    page_name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Run authoritative schematic netlist check (eda.sch_Netlist), ERC violations, single-pin dangling nets & overlap audit."""
    return await audit_schematic(bridge, page_uuid=page_uuid, page_name=page_name, session_id=session_id)


@_bound_tool
async def easyeda_sch_inspect(
    page_uuid: str | None = None,
    page_name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Inspect placed schematic components, real pin coordinates, properties, and authoritative netlist."""
    return await inspect_schematic(bridge, page_uuid=page_uuid, page_name=page_name, session_id=session_id)


# ── 4. Constraint-Aware PCB Initialization, Rules, Auto-Place & Lint (5) ──────


@_bound_tool
async def easyeda_pcb_initialize(
    width_mm: float = 50.0,
    height_mm: float = 35.0,
    corner_radius_mm: float = 2.0,
    mounting_holes: list[dict[str, Any]] | None = None,
    add_corner_m3_holes: bool = True,
    hole_inset_mm: float = 3.5,
    hole_net: str = "GND",
    sync_from_schematic: bool = True,
    replace_outline: bool = True,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Auto-open PCB, force-import schematic netlist/footprints, draw Layer 11 board outline & add M3 mounting holes."""
    return await initialize_pcb(
        bridge,
        width_mm=width_mm,
        height_mm=height_mm,
        corner_radius_mm=corner_radius_mm,
        mounting_holes=mounting_holes,
        add_corner_m3_holes=add_corner_m3_holes,
        hole_inset_mm=hole_inset_mm,
        hole_net=hole_net,
        sync_from_schematic=sync_from_schematic,
        replace_outline=replace_outline,
        pcb_uuid=pcb_uuid,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_pcb_apply_rules(
    profile: Literal["jlc_2layer_standard", "jlc_4layer_high_density"] = "jlc_2layer_standard",
    power_nets: list[str] | None = None,
    power_width_mm: float = 1.0,
    signal_width_mm: float = 0.25,
    clearance_mm: float = 0.2,
    diff_pairs: list[dict[str, str]] | None = None,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Apply JLCPCB DFM clearances, default trace width, power net class rules, and differential pairs."""
    return await apply_pcb_rules(
        bridge,
        profile=profile,
        power_nets=power_nets,
        power_width_mm=power_width_mm,
        signal_width_mm=signal_width_mm,
        clearance_mm=clearance_mm,
        diff_pairs=diff_pairs,
        pcb_uuid=pcb_uuid,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_pcb_place(
    placements: list[dict[str, Any]] | None = None,
    auto_place: bool = False,
    strategy: Literal["power_flow", "native"] = "power_flow",
    margin_mm: float = 4.0,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Place PCB components via physics/power-flow auto-placement, native auto-layout, or explicit mm coordinates."""
    return await place_pcb_components(
        bridge,
        placements=placements,
        auto_place=auto_place,
        strategy=strategy,
        margin_mm=margin_mm,
        pcb_uuid=pcb_uuid,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_pcb_layout_lint(
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Audit PCB placement for out-of-outline parts, courtyard overlaps, and mounting hole proximity."""
    return await layout_lint(bridge, pcb_uuid=pcb_uuid, session_id=session_id)


@_bound_tool
async def easyeda_pcb_inspect(
    include_tracks: bool = False,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Read PCB layers, board outline dimensions (mm/mil), components, pads, unrouted ratlines, tracks & pours."""
    return await inspect_pcb(bridge, include_tracks=include_tracks, pcb_uuid=pcb_uuid, session_id=session_id)


# ── 5. Hybrid Auto-Routing, Power Pour, DRC/Parity & Transactions (4) ─────────


@_bound_tool
async def easyeda_pcb_route(
    engine: Literal["hybrid", "native", "freerouting", "astar"] = "hybrid",
    power_nets: list[str] | None = None,
    power_width_mm: float = 1.0,
    signal_width_mm: float = 0.25,
    skip_nets: list[str] | None = None,
    rip_existing: bool = False,
    confirm_clear_all: bool = False,
    max_wait_sec: float = 90.0,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Route PCB using 3-engine hybrid pipeline: JLCEDA Pro native ULTRA_FAST job, optional FreeRouting DSN/SES, and deterministic 2-layer A* refinement."""
    return await route_pcb(
        bridge,
        engine=engine,
        power_nets=power_nets,
        power_width_mm=power_width_mm,
        signal_width_mm=signal_width_mm,
        skip_nets=skip_nets,
        rip_existing=rip_existing,
        confirm_clear_all=confirm_clear_all,
        max_wait_sec=max_wait_sec,
        pcb_uuid=pcb_uuid,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_pcb_power_pour(
    net: str = "GND",
    layers: list[str | int] | None = None,
    inset_mm: float = 0.35,
    fill_method: Literal["solid", "45grid", "90grid"] = "solid",
    preserve_silos: bool = False,
    add_stitching_vias: bool = True,
    stitching_pitch_mm: float = 8.0,
    replace_existing: bool = True,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Create inset copper pours (default GND on bottom + top), add GND stitching vias, and rebuild copper regions."""
    return await power_pour(
        bridge,
        net=net,
        layers=layers,
        inset_mm=inset_mm,
        fill_method=fill_method,
        preserve_silos=preserve_silos,
        add_stitching_vias=add_stitching_vias,
        stitching_pitch_mm=stitching_pitch_mm,
        replace_existing=replace_existing,
        pcb_uuid=pcb_uuid,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_pcb_drc_and_parity(
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Run full native PCB detailed DRC, unrouted ratline count, and schematic-to-PCB netlist parity verification."""
    return await drc_and_parity(bridge, pcb_uuid=pcb_uuid, session_id=session_id)


@_bound_tool
async def easyeda_transaction(
    action: Literal["save", "undo", "redo", "clear_routing"],
    confirm_clear_all: bool = False,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Save with disk persistence barrier, undo/redo last PCB command group, or clear all PCB routing (guarded)."""
    return await pcb_transaction(
        bridge,
        action=action,
        confirm_clear_all=confirm_clear_all,
        pcb_uuid=pcb_uuid,
        session_id=session_id,
    )


# ── 6. Verified JLCPCB Manufacturing Pack & Offline Viewer Handoff (2) ────────


@_bound_tool
async def easyeda_export_manufacturing_pack(
    output_dir: str | None = None,
    include_step: bool = True,
    include_ibom: bool = True,
    include_pdf: bool = True,
    require_clean_drc: bool = False,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Export complete JLCPCB manufacturing package (Gerber, Drill, BOM, CPL, 3D STEP, iBOM, PDF + SHA-256 manifest) with independent Gerber validation."""
    return await export_manufacturing_pack(
        bridge,
        output_dir=output_dir,
        include_step=include_step,
        include_ibom=include_ibom,
        include_pdf=include_pdf,
        require_clean_drc=require_clean_drc,
        pcb_uuid=pcb_uuid,
        session_id=session_id,
    )


@_bound_tool
async def easyeda_open_in_viewer(
    artifact_dir: str | None = None,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Prepare exported Gerber/STEP files for interactive preview in EngiAxis Unified Offline Viewer."""
    return await open_in_viewer_payload(bridge, artifact_dir=artifact_dir, pcb_uuid=pcb_uuid, session_id=session_id)


def main() -> None:
    mcp.run(transport="stdio")
