"""Model edits that run directly on a loaded Creo part through Pro/TOOLKIT."""

from functools import partial
from pathlib import Path

from .catalog import BOOLEAN, binding, choices, schema
from .creoson import CreosonError
from .native_schema import ENTITY_ID
from .skeleton_tools import ASSEMBLY, NAME, TEMPLATE, helper_protocol, request_json


def _fields(data, keys):
    if any(type(data.get(key)) is not int or data[key] < 0 for key in keys):
        raise CreosonError("Creo's helper returned incomplete geometry evidence.", write_outcome="unknown")
    return {key: data[key] for key in keys}


def create_body(client, args, *, runner):
    part = args["model"]
    data = request_json(client, runner, {"op": "body_create", "model": Path(part).stem}, writes=True)
    return {"model": part, **_fields(data, ("body_id", "body_count", "active_bodies")), "verified": True}


def partition_body(client, args, *, runner):
    part = args["model"]
    cutter_kind, cutter_id = next(iter(args["cutter"].items()))
    operation = args["operation"]
    if operation == "split" and "keep_region" in args:
        raise CreosonError("Select a region only when trimming one side of the body.")
    payload = {
        "op": "body_partition",
        "model": Path(part).stem,
        "operation": operation,
        "body_id": int(args["body_id"]),
        "cutter_type": "quilt" if cutter_kind == "quilt_id" else "surface",
        "cutter_id": int(cutter_id),
        "keep_region": args.get("keep_region", "first"),
        "extend_cutter": bool(args.get("extend_cutter", False)),
    }
    data = request_json(client, runner, payload, writes=True, unknown_stages=("partition_body",))
    return {"model": part, "operation": operation, "source_body": args["body_id"],
            **_fields(data, ("feature_id", "body_count", "active_bodies", "previous_active_bodies")),
            "verified": True}


def shrinkwrap(client, args, *, runner):
    source, result = Path(args["model"]), args["new_part"]
    is_assembly = source.suffix.lower() == ".asm"
    if not is_assembly and source.stem.casefold() == result.casefold():
        raise CreosonError("Use a new part name for the shrinkwrap output.")
    payload = {
        "op": "shrinkwrap",
        "model": source.stem,
        "model_type": "assembly" if is_assembly else "part",
        "new_part": result,
        "quality": int(args.get("quality", 2)),
    }
    data = request_json(client, runner, payload, writes=True)
    counts = _fields(data, ("solid_surface_count", "quilt_count"))
    if counts["solid_surface_count" if is_assembly else "quilt_count"] < 1:
        raise CreosonError("Creo did not confirm geometry in the shrinkwrap part.", write_accepted=True)
    return {"source": args["model"], "part": f"{result}.prt",
            "representation": "merged_solid" if is_assembly else "surface_subset",
            **counts, "verified": True}


def tools(runner):
    if helper_protocol(runner) < 2:
        return {}
    cutter = {"type": "object", "properties": {"plane_id": ENTITY_ID, "quilt_id": ENTITY_ID}, "additionalProperties": False}
    return {entry.tool.name: entry for entry in (
        binding("body_create_empty", "Create an empty body in a loaded part.",
                partial(create_body, runner=runner), {"model": TEMPLATE}, writes=True),
        binding("body_partition", "Split or trim a part body with a plane or quilt.",
                partial(partition_body, runner=runner),
                {"model": TEMPLATE, "body_id": ENTITY_ID, "cutter": cutter, "operation": choices("split", "trim"),
                 "keep_region": choices("first", "second"), "extend_cutter": BOOLEAN},
                required=("model", "body_id", "cutter", "operation"), writes=True),
        binding("document_shrinkwrap", "Create a shrinkwrap part from a part or assembly.",
                partial(shrinkwrap, runner=runner),
                {"model": TEMPLATE, "new_part": NAME, "quality": {"type": "integer"}},
                required=("model", "new_part"), writes=True),
    )}
