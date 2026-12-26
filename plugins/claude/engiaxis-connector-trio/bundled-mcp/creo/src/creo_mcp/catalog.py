"""Public tool schemas and their mappings to documented CREOSON functions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from mcp import types

from . import operations
from .creoson import CreosonClient


STRING = {"type": "string"}
BOOLEAN = {"type": "boolean"}
NUMBER = {"type": "number"}
POSITIVE = {"type": "number", "exclusiveMinimum": 0}
INDEX = {"type": "integer", "minimum": 1}
IDS = {"type": "array", "items": INDEX}
VALUE = {"type": ["string", "boolean", "integer", "number"]}
MODEL = {"model": STRING}
DRAWING = {"drawing": STRING}
DIRECTORY = STRING
DESTINATION = STRING


def choices(*values: str) -> dict:
    return {"type": "string", "enum": list(values)}


def schema(fields: dict, required: tuple[str, ...] | None = None) -> dict:
    out: dict = {"type": "object", "properties": fields, "additionalProperties": False}
    req = list(fields if required is None else required)
    if req:
        out["required"] = req
    return out


@dataclass(frozen=True)
class Binding:
    tool: types.Tool
    execute: Callable[[CreosonClient, dict], dict]


def binding(name, description, execute, fields=None, *, required=None, writes=False) -> Binding:
    return Binding(
        types.Tool(
            name=f"creo_{name}",
            description=description,
            inputSchema=schema(fields or {}, required),
            annotations=types.ToolAnnotations(
                readOnlyHint=not writes, destructiveHint=True if writes else None
            ),
        ),
        execute,
    )


def direct(
    name, description, endpoint, fields=None, *, required=None, writes=False,
    version_sensitive=False, rename=None, fixed=None,
) -> Binding:
    command, function = endpoint.split(":")
    rename = {"model": "file"} if rename is None else rename

    def execute(client, args):
        payload = {rename.get(key, key): value for key, value in args.items()}
        if writes:
            for key in ("file", "drawing", "model", "name", "view", "model_view"):
                if key in payload:
                    operations.exact_name(payload[key])
        payload.update(fixed or {})
        return client.call(
            command, function, payload or None, write=writes, version_sensitive=version_sensitive
        )

    return binding(name, description, execute, fields, required=required, writes=writes)


CATALOG = (
    direct("session_active_model", "Read the active Creo model.", "file:get_active"),
    direct("session_models", "List loaded models in the Creo session, optionally matching a pattern.",
           "file:list", {"pattern": STRING}, required=(), rename={"pattern": "file"}),
    direct("session_directory", "Read Creo working directory.", "creo:pwd"),
    direct("inspect_document", "Read model filename, directory, and revision.", "file:get_fileinfo", MODEL),
    binding("inspect_model_summary", "Read model identity, units, envelope, and optional mass properties.",
            operations.model_summary, {**MODEL, "include_mass": BOOLEAN}, required=("model",)),
    direct("inspect_accuracy", "Read model geometry accuracy.", "file:get_accuracy", MODEL),
    direct("inspect_open_errors", "Check Creo open errors for model.", "file:open_errors", MODEL),
    binding("inspect_units", "Read native length and mass units.", operations.model_units, MODEL),
    direct("inspect_mass", "Read mass, volume, area, COG, and inertia.", "file:massprops", MODEL),
    direct("inspect_envelope", "Read axis-aligned bounding box.", "geometry:bound_box", MODEL),
    direct("inspect_surfaces", "List model surfaces and IDs.", "geometry:get_surfaces", MODEL),
    direct("inspect_edges", "List edges on given surface IDs.", "geometry:get_edges",
           {**MODEL, "surface_ids": IDS}),
    direct("inspect_features", "List model features with optional IDs and paths.",
           "feature:list", {**MODEL, "name": STRING, "status": STRING, "type": STRING, "paths": BOOLEAN,
                            "inc_unnamed": BOOLEAN, "no_datum": BOOLEAN, "no_comp": BOOLEAN},
           required=("model",)),
    direct("inspect_dimensions", "List model dimensions with optional name/type filter.",
           "dimension:list", {**MODEL, "name": STRING,
                              "dim_type": choices("linear", "radial", "diameter", "angular")},
           required=("model",)),
    direct("inspect_parameters", "List model parameters, types, and values.", "parameter:list",
           {**MODEL, "name": STRING}, required=("model",)),
    direct("inspect_relations", "Read model relations in source order.", "file:relations_get", MODEL),
    direct("material_current", "Read part's assigned material.", "file:get_cur_material", MODEL),
    direct("material_list", "List materials loaded on a part.", "file:list_materials", MODEL),
    direct("assembly_tree", "Read assembly BOM tree with paths and optional transforms.",
           "bom:get_paths", {**MODEL, "top_level": BOOLEAN, "get_transforms": BOOLEAN,
                             "skeletons": BOOLEAN, "get_simpreps": BOOLEAN}, required=("model",),
           fixed={"paths": True}),
    direct("assembly_transform", "Read component transform relative to root assembly.",
           "file:get_transform", {"assembly": STRING, "component_path": IDS, "csys": STRING},
           required=("assembly", "component_path"), rename={"assembly": "asm", "component_path": "path"}),
    direct("family_instances", "List Family Table instances.", "file:list_instances", MODEL),
    direct("family_row", "Read one Family Table instance row.", "familytable:get_row",
           {**MODEL, "instance": STRING}),
    direct("inspect_representations", "List simplified representations.", "file:list_simp_reps", MODEL),
    direct("inspect_layers", "List model layers and status.", "layer:list", MODEL),
    direct("inspect_orientations", "List saved view orientations.", "view:list", MODEL),
    direct("drawing_views", "List drawing views, sheet, position, scale, and models.",
           "drawing:list_view_details", DRAWING),
    direct("drawing_models", "List models referenced by drawing.", "drawing:list_models", DRAWING),
    direct("drawing_sheets", "Read drawing sheet count.", "drawing:get_num_sheets", DRAWING),
    binding("document_open", "Open a Creo model.",
            operations.open_model, {**MODEL, "directory": DIRECTORY, "generic": STRING, "activate": BOOLEAN},
            required=("model",), writes=True),
    direct("document_show", "Display and activate a Creo model.", "file:display",
           MODEL, writes=True, fixed={"activate": True}),
    direct("edit_regenerate", "Regenerate a Creo model.",
           "file:regenerate", MODEL, writes=True, version_sensitive=True),
    binding("edit_dimension", "Set one numeric dimension and read back value.",
            operations.set_dimension, {**MODEL, "name": STRING, "value": NUMBER, "expected_value": NUMBER},
            required=("model", "name", "value"), writes=True),
    binding("edit_parameter", "Set or create one parameter and read it back.",
            operations.set_parameter, {**MODEL, "name": STRING, "value": VALUE, "expected_value": VALUE,
                                       "create_type": choices("STRING", "INTEGER", "DOUBLE", "BOOL")},
            required=("model", "name", "value"), writes=True),
    binding("edit_feature_state", "Suppress or resume one feature by ID.",
            operations.set_feature_state, {**MODEL, "feature_id": INDEX, "suppressed": BOOLEAN,
                                           "with_children": BOOLEAN},
            required=("model", "feature_id", "suppressed"), writes=True),
    direct("document_save", "Save a Creo model.", "file:save", MODEL, writes=True),
    binding("document_backup", "Back up a Creo model to directory.",
            operations.backup_model, {**MODEL, "directory": DIRECTORY}, writes=True),
    binding("assembly_insert", "Insert a component by matching CSYS.",
            operations.assemble_component, {"assembly": STRING, "component": STRING, "assembly_csys": STRING,
                                            "component_csys": STRING, "component_path": IDS,
                                            "directory": DIRECTORY},
            required=("assembly", "component", "assembly_csys", "component_csys"), writes=True),
    direct("drawing_create", "Create a drawing from model and template.",
           "drawing:create", {**MODEL, **DRAWING, "template": STRING, "scale": POSITIVE}, rename={},
           required=("model", "drawing", "template"), writes=True),
    direct("drawing_add_view", "Create a general drawing view at sheet point.",
           "drawing:create_gen_view",
           {**DRAWING, **MODEL, "view": STRING, "model_view": STRING, "sheet": INDEX,
            "point": schema({"x": NUMBER, "y": NUMBER}), "scale": POSITIVE},
           required=("drawing", "model", "view", "model_view", "point"), rename={}, writes=True),
    direct("document_orient", "Activate a saved view orientation.", "view:activate",
           {**MODEL, "name": STRING}, writes=True),
    binding("exchange_model", "Export STEP/IGES/DXF/Neutral/VRML/PV and verify file.",
            operations.export_file, {**MODEL, "destination": DESTINATION,
                                     "format": choices("STEP", "IGES", "DXF", "NEUTRAL", "VRML", "PV"),
                                     "geometry": choices("solids", "surfaces", "wireframe",
                                                         "wireframe_surfaces", "quilts", "default")},
            required=("model", "destination", "format"), writes=True),
    binding("exchange_pdf", "Export a drawing PDF and verify file.",
            partial(operations.export_file, format_="PDF"),
            {**MODEL, "destination": DESTINATION, "sheet_range": STRING},
            required=("model", "destination"), writes=True),
    binding("exchange_image", "Export a displayed model image (JPEG/BMP/TIFF).",
            operations.export_file, {**MODEL, "destination": DESTINATION,
                                     "format": choices("JPEG", "BMP", "TIFF")}, writes=True),
    binding("exchange_import", "Import STEP/IGES/Neutral/PV into a Creo model.",
            operations.import_model, {"source": STRING,
                                      "format": choices("STEP", "IGES", "NEUTRAL", "PV"),
                                      "new_name": STRING, "model_type": choices("prt", "asm")}, writes=True),
)

TOOLS = {entry.tool.name: entry for entry in CATALOG}
