"""FastMCP server for Ansys ICEM CFD meshing automation."""

from __future__ import annotations

import json
import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from .tcl_bridge import (
    build_blocking_hex_tcl,
    build_export_mesh_tcl,
    build_geometry_diagnostics_tcl,
    build_import_geometry_tcl,
    build_manage_parts_tcl,
    build_mesh_params_tcl,
    build_quality_check_tcl,
    build_raw_tcl,
    build_tetra_prism_tcl,
    execute_icem_tcl,
    resolve_icem_executable,
    resolve_workspace_dir,
)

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


class _CompactFastMCP(FastMCP):
    """Lossless FastMCP wrapper: compact inputSchema, paired outputSchema/structuredContent removal, compact JSON."""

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

    async def call_tool(self, name: str, arguments: dict[str, Any]):  # type: ignore[override]
        result = await super().call_tool(name, arguments)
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


mcp = _CompactFastMCP("ansys-icem-mcp")


@mcp.tool()
def icem_status() -> dict[str, Any]:
    """Check Ansys ICEM CFD installation, executable path, and workspace status."""
    exe = resolve_icem_executable()
    workspace = resolve_workspace_dir()
    return {
        "ok": exe is not None,
        "icem_executable": exe,
        "icem_root": os.environ.get("ICEM_ROOT"),
        "ansys_root": os.environ.get("ANSYS_ROOT"),
        "workspace": str(workspace),
    }


@mcp.tool()
def icem_import_geometry(
    file_path: str,
    format: str | None = None,
    project_path: str | None = None,
    save_tin_path: str | None = None,
    build_topology: bool = True,
    tolerance: float = 0.01,
) -> dict[str, Any]:
    """Import STEP, IGES, Parasolid, or TIN geometry into Ansys ICEM CFD and optionally build topology."""
    tcl = build_import_geometry_tcl(
        file_path=file_path,
        fmt=format,
        project_path=project_path,
        save_tin_path=save_tin_path,
        build_topology=build_topology,
        tolerance=tolerance,
    )
    return execute_icem_tcl(tcl, script_prefix="icem_import")


@mcp.tool()
def icem_geometry_diagnostics(
    project_path: str,
    check_duplicates: bool = True,
    build_topology: bool = False,
    tolerance: float = 0.01,
) -> dict[str, Any]:
    """Run geometry topology and duplicate curve diagnostics and list parts in an ICEM .tin project."""
    tcl = build_geometry_diagnostics_tcl(
        project_path=project_path,
        check_duplicates=check_duplicates,
        build_topology=build_topology,
        tolerance=tolerance,
    )
    return execute_icem_tcl(tcl, script_prefix="icem_diag")


@mcp.tool()
def icem_manage_parts(
    project_path: str,
    action: str,
    part_name: str | None = None,
    new_part_name: str | None = None,
    entity_type: str = "surface",
    entity_names: list[str] | None = None,
    save_tin_path: str | None = None,
) -> dict[str, Any]:
    """List, create, rename, delete, or assign entities to ICEM CFD parts."""
    tcl = build_manage_parts_tcl(
        project_path=project_path,
        action=action,
        part_name=part_name,
        new_part_name=new_part_name,
        entity_type=entity_type,
        entity_names=entity_names,
        save_tin_path=save_tin_path,
    )
    return execute_icem_tcl(tcl, script_prefix="icem_parts")


@mcp.tool()
def icem_set_mesh_params(
    project_path: str,
    global_max_element: float,
    min_size_limit: float | None = None,
    curvature_refinement: bool | None = None,
    proximity_refinement: bool | None = None,
    prism_layers: int | None = None,
    prism_initial_height: float | None = None,
    prism_growth_ratio: float | None = None,
    part_sizes: list[dict[str, Any]] | None = None,
    save_tin_path: str | None = None,
) -> dict[str, Any]:
    """Configure global and per-part mesh sizing, curvature/proximity refinement, and prism boundary layers."""
    tcl = build_mesh_params_tcl(
        project_path=project_path,
        global_max_element=global_max_element,
        min_size_limit=min_size_limit,
        curvature_refinement=curvature_refinement,
        proximity_refinement=proximity_refinement,
        prism_layers=prism_layers,
        prism_initial_height=prism_initial_height,
        prism_growth_ratio=prism_growth_ratio,
        part_sizes=part_sizes,
        save_tin_path=save_tin_path,
    )
    return execute_icem_tcl(tcl, script_prefix="icem_mesh_params")


@mcp.tool()
def icem_generate_blocking_hex_mesh(
    project_path: str,
    part_names: list[str] | None = None,
    ogrid_offset: float | None = None,
    edge_nodes: int | None = None,
    default_spacing: float | None = None,
    save_blocking_path: str | None = None,
    save_uns_path: str | None = None,
) -> dict[str, Any]:
    """Initialize structured blocking, apply optional O-grid and edge sizing, and generate hexahedral mesh."""
    tcl = build_blocking_hex_tcl(
        project_path=project_path,
        part_names=part_names,
        ogrid_offset=ogrid_offset,
        edge_nodes=edge_nodes,
        default_spacing=default_spacing,
        save_blocking_path=save_blocking_path,
        save_uns_path=save_uns_path,
    )
    return execute_icem_tcl(tcl, script_prefix="icem_hex_mesh", timeout_s=300)


@mcp.tool()
def icem_generate_tetra_prism_mesh(
    project_path: str,
    method: str = "octree",
    run_prism: bool = False,
    prism_parts: list[str] | None = None,
    smooth_iterations: int | None = None,
    save_uns_path: str | None = None,
) -> dict[str, Any]:
    """Generate octree or Delaunay tetrahedral mesh with optional prism boundary layers."""
    tcl = build_tetra_prism_tcl(
        project_path=project_path,
        method=method,
        run_prism=run_prism,
        prism_parts=prism_parts,
        smooth_iterations=smooth_iterations,
        save_uns_path=save_uns_path,
    )
    return execute_icem_tcl(tcl, script_prefix="icem_tetra_mesh", timeout_s=300)


@mcp.tool()
def icem_check_mesh_quality(
    mesh_path: str,
    metric: str = "all",
) -> dict[str, Any]:
    """Evaluate mesh quality metrics (determinant 2x2x2, equiangle skewness, orthogonal quality)."""
    tcl = build_quality_check_tcl(mesh_path=mesh_path, metric=metric)
    return execute_icem_tcl(tcl, script_prefix="icem_quality")


@mcp.tool()
def icem_export_mesh(
    mesh_path: str,
    output_path: str,
    format: str = "fluent",
    dimension: str = "3d",
    scaling_factor: float = 1.0,
) -> dict[str, Any]:
    """Export ICEM unstructured mesh (.uns) to Fluent (.msh), CFX, CGNS, or Nastran solver format."""
    tcl = build_export_mesh_tcl(
        mesh_path=mesh_path,
        output_path=output_path,
        fmt=format,
        dimension=dimension,
        scaling_factor=scaling_factor,
    )
    return execute_icem_tcl(tcl, script_prefix="icem_export")


@mcp.tool()
def icem_run_tcl(
    script: str,
    project_path: str | None = None,
    mesh_path: str | None = None,
    save_tin_path: str | None = None,
    save_uns_path: str | None = None,
) -> dict[str, Any]:
    """Safely execute custom ICEM CFD Tcl commands in batch mode with safety guards and log capture."""
    try:
        tcl = build_raw_tcl(
            script=script,
            project_path=project_path,
            mesh_path=mesh_path,
            save_tin_path=save_tin_path,
            save_uns_path=save_uns_path,
            allow_unsafe=False,
        )
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    return execute_icem_tcl(tcl, script_prefix="icem_raw_tcl")


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
