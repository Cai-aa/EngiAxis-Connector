"""Phase 4: Zero-mutation verified JLCPCB manufacturing package exporter & Unified Offline Viewer handoff."""

from __future__ import annotations

import base64
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .bridge import BridgeError, EasyEdaBridge
from .pcb_layout import activate_pcb
from .pcb_routing import drc_and_parity

JS_EXPORT_SINGLE_ARTIFACT = """
const a = __CLI__.args;
const callMap = {
  gerber: () => eda.pcb_ManufactureData.getGerberFile(),
  bom: () => eda.pcb_ManufactureData.getBomFile(),
  cpl: () => eda.pcb_ManufactureData.getPickAndPlaceFile(),
  step: () => eda.pcb_ManufactureData.get3DFile(),
  ibom: () => eda.pcb_ManufactureData.getInteractiveBomFile(),
  pdf: () => eda.pcb_ManufactureData.getPdfFile('PCB_Assembly', 'merged'),
};
const defaultExt = {
  gerber: '.zip',
  bom: '.xlsx',
  cpl: '.csv',
  step: '.step',
  ibom: '.html',
  pdf: '.pdf',
};
const fn = callMap[a.kind];
if (!fn) throw new Error('UNKNOWN_ARTIFACT_KIND: ' + a.kind);
const fileObj = await fn();
if (!fileObj) return { ok: false, error: 'Export returned empty/null file' };
let fname = String(fileObj.name || (a.kind + (defaultExt[a.kind] || '.bin')));
if (!/\\.[A-Za-z0-9]{2,5}$/.test(fname) && defaultExt[a.kind]) {
  fname += defaultExt[a.kind];
}
const size = Number(fileObj.size || 0);

// Prefer direct filesystem write to bypass the 8 MB JSON-RPC payload ceiling (crucial for 3D STEP & iBOM)
if (a.dest_dir && typeof eda.sys_FileSystem?.saveFileToFileSystem === 'function') {
  try {
    const dirUri = a.dest_dir.endsWith('/') ? a.dest_dir : (a.dest_dir + '/');
    const saved = await eda.sys_FileSystem.saveFileToFileSystem(dirUri, fileObj, fname);
    if (saved) {
      return {
        ok: true,
        savedToDisk: true,
        name: fname,
        mimeType: fileObj.type || 'application/octet-stream',
        size,
      };
    }
  } catch (_) {}
}

// Fallback: base64 transfer over JSON-RPC when file fits safely inside 5.5 MB
const buf = await fileObj.arrayBuffer();
const bytes = new Uint8Array(buf);
if (bytes.length > 5500000) {
  return {
    ok: false,
    error: `Artifact '${fname}' is ${(bytes.length / 1048576).toFixed(2)} MB and direct saveFileToFileSystem was unavailable.`,
  };
}
let bin = '';
const chunk = 8192;
for (let i = 0; i < bytes.length; i += chunk) {
  bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
}
return {
  ok: true,
  savedToDisk: false,
  name: fname,
  mimeType: fileObj.type || 'application/octet-stream',
  size: bytes.length,
  base64: btoa(bin),
};
"""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_gerber_zip(zip_path: Path) -> dict[str, Any]:
    """Independently inspect exported Gerber archive for RS-274X copper layers & Excellon drill files."""
    if not zip_path.is_file():
        return {"valid": False, "reason": "Gerber file missing"}
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            has_copper = any(n.lower().endswith((".gtl", ".gbl", ".gbr", ".g1", ".g2")) for n in names)
            has_outline = any(n.lower().endswith((".gko", ".gm1", ".gm2", ".gbr")) for n in names)
            has_drill = any(n.lower().endswith((".drl", ".xln", ".txt")) and "drill" in n.lower() or n.lower().endswith(".drl") for n in names)
            return {
                "valid": len(names) > 0 and has_copper,
                "entry_count": len(names),
                "has_copper": has_copper,
                "has_outline": has_outline,
                "has_drill": has_drill,
                "entries": names[:40],
            }
    except zipfile.BadZipFile:
        return {"valid": False, "reason": "Not a valid ZIP archive"}


async def export_manufacturing_pack(
    bridge: EasyEdaBridge,
    *,
    output_dir: str | None = None,
    include_step: bool = True,
    include_ibom: bool = True,
    include_pdf: bool = True,
    require_clean_drc: bool = False,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Export verified JLCPCB Gerber/Drill, BOM, CPL, 3D STEP, iBOM & PDF with SHA-256 manifest."""
    info = await activate_pcb(bridge, pcb_uuid=pcb_uuid, session_id=session_id)
    audit = await drc_and_parity(bridge, pcb_uuid=info["pcbUuid"], session_id=session_id)
    if require_clean_drc and not audit.get("manufacturing_ready"):
        raise BridgeError(
            "DRC_GATE_FAILED",
            "PCB failed manufacturing readiness gate (unrouted ratlines, DRC violations, or netlist mismatch).",
            recovery_hint="Resolve DRC/ratlines first, or set require_clean_drc=false to export a draft package.",
            details={
                "violation_count": audit.get("violation_count"),
                "unrouted_ratline_count": audit.get("unrouted_ratline_count"),
                "parity_ok": audit.get("parity_ok"),
            },
        )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    proj_label = (bridge.ctx.project_name or info.get("pcbName") or "pcb").replace(" ", "_")
    dest_dir = Path(output_dir).expanduser().resolve() if output_dir else (bridge.settings.artifact_root / f"{proj_label}_{stamp}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_dir_uri = dest_dir.as_posix().rstrip("/") + "/"

    kinds = ["gerber", "bom", "cpl"]
    if include_ibom:
        kinds.append("ibom")
    if include_pdf:
        kinds.append("pdf")
    if include_step:
        kinds.append("step")

    files_map: dict[str, dict[str, Any]] = {}
    export_errors: dict[str, str] = {}
    for kind in kinds:
        per_timeout = 55.0 if kind in {"step", "pdf", "ibom"} else 25.0
        try:
            res = await bridge.invoke(
                JS_EXPORT_SINGLE_ARTIFACT,
                {"kind": kind, "dest_dir": dest_dir_uri},
                session_id=session_id,
                timeout=per_timeout,
            )
            if isinstance(res, dict) and res.get("ok") and (res.get("savedToDisk") or res.get("base64")):
                files_map[kind] = res
            else:
                export_errors[kind] = str((res or {}).get("error") or "Empty export result")
        except BridgeError as exc:
            export_errors[kind] = exc.message

    written: list[dict[str, Any]] = []
    sum_lines: list[str] = []
    gerber_validation: dict[str, Any] | None = None
    viewer_inputs: list[str] = []

    for kind, meta in files_map.items():
        fname = Path(str(meta.get("name") or f"{kind}.bin")).name
        fpath = dest_dir / fname
        if meta.get("savedToDisk") and fpath.is_file():
            raw_bytes = fpath.read_bytes()
        elif meta.get("base64"):
            raw_bytes = base64.b64decode(meta["base64"])
            fpath.write_bytes(raw_bytes)
        else:
            export_errors[kind] = f"Expected artifact file {fpath} was not found on disk."
            continue
        sha = _sha256_bytes(raw_bytes)
        sum_lines.append(f"{sha}  {fname}")
        entry: dict[str, Any] = {
            "kind": kind,
            "filename": fname,
            "path": str(fpath),
            "size_bytes": len(raw_bytes),
            "sha256": sha,
        }
        if kind == "gerber" and fname.lower().endswith(".zip"):
            gerber_validation = _validate_gerber_zip(fpath)
            entry["validation"] = gerber_validation
            viewer_inputs.append(str(fpath))
        elif kind == "step":
            viewer_inputs.append(str(fpath))
        written.append(entry)

    sums_path = dest_dir / "SHA256SUMS.txt"
    sums_path.write_text("\n".join(sum_lines) + ("\n" if sum_lines else ""), encoding="utf-8")

    manifest_obj = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pcb": info,
        "manufacturing_ready": bool(audit.get("manufacturing_ready")),
        "drc_clean": bool(audit.get("drc_clean")),
        "unrouted_ratline_count": int(audit.get("unrouted_ratline_count") or 0),
        "parity_ok": bool(audit.get("parity_ok")),
        "artifacts": written,
        "export_errors": export_errors,
    }
    manifest_path = dest_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "ok": len(written) > 0,
        "output_dir": str(dest_dir),
        "manifest_path": str(manifest_path),
        "checksums_path": str(sums_path),
        "manufacturing_ready": manifest_obj["manufacturing_ready"],
        "drc_clean": manifest_obj["drc_clean"],
        "unrouted_ratline_count": manifest_obj["unrouted_ratline_count"],
        "parity_ok": manifest_obj["parity_ok"],
        "gerber_validation": gerber_validation,
        "artifacts": written,
        "export_errors": manifest_obj["export_errors"],
        "viewer_inputs": viewer_inputs,
    }


async def open_in_viewer_payload(
    bridge: EasyEdaBridge,
    *,
    artifact_dir: str | None = None,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Prepare exported Gerber/STEP paths (exporting fresh if needed) for EngiAxis Unified Offline Viewer."""
    files: list[str] = []
    if artifact_dir:
        root = Path(artifact_dir).expanduser().resolve()
        if root.is_dir():
            for p in sorted(root.iterdir()):
                if p.is_file() and p.suffix.lower() in {".zip", ".step", ".stp", ".gbr", ".drl", ".dxf"}:
                    files.append(str(p))
    if not files:
        exp = await export_manufacturing_pack(
            bridge,
            include_step=True,
            include_ibom=False,
            include_pdf=False,
            require_clean_drc=False,
            pcb_uuid=pcb_uuid,
            session_id=session_id,
        )
        files = exp.get("viewer_inputs") or []
        artifact_dir = exp.get("output_dir")

    return {
        "ok": len(files) > 0,
        "artifact_dir": artifact_dir,
        "viewer_files": files,
        "next_step": "Pass `viewer_files` into EngiAxis Connector's `connector_viewer_open` tool to inspect 2D Gerber layers & 3D STEP interactively offline.",
    }
