"""Phase 1: Zero-click workspace lifecycle, session deduplication, auto-page activation & canvas capture.

Eliminates every manual GUI bottleneck from v0.1.0:
  - Reuses existing alive windows instead of spawning duplicate windows.
  - Automatically launches JLCEDA Pro when no window is open.
  - Automatically creates a `.eprj3` project + linked Board (Schematic + PCB) if missing.
  - Automatically opens and activates the requested schematic page or PCB tab (zero manual clicks!).
  - Captures rendered 2D/3D canvas snapshots to PNG for visual QA.
"""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any

from .bridge import BridgeError, EasyEdaBridge

JS_INSPECT_SESSION_STATE = """
const project = await eda.dmt_Project.getCurrentProjectInfo().catch(() => null);
if (!project?.uuid) {
  return { project: null, current: null, boards: [], schematics: [], pcbs: [] };
}
const current = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
const boards = await eda.dmt_Board.getAllBoardsInfo().catch(() => []);
const schematics = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
return {
  project: {
    uuid: project.uuid,
    name: project.name ?? null,
    friendlyName: project.friendlyName ?? null,
    path: project.path ?? null,
    folderUuid: project.folderUuid ?? null,
  },
  current: current ? {
    uuid: current.uuid,
    tabId: current.tabId ?? null,
    documentType: current.documentType ?? null,
    parentProjectUuid: current.parentProjectUuid ?? null,
    title: current.title ?? null,
  } : null,
  boards: (Array.isArray(boards) ? boards : []).map(b => ({
    uuid: b.uuid ?? null,
    name: b.name ?? null,
    schematicUuid: b.schematic?.uuid ?? null,
    schematicName: b.schematic?.name ?? null,
    pcbUuid: b.pcb?.uuid ?? null,
    pcbName: b.pcb?.name ?? null,
  })),
  schematics: (Array.isArray(schematics) ? schematics : []).map(s => ({
    uuid: s.uuid,
    name: s.name,
    parentBoardName: s.parentBoardName ?? null,
    pages: (Array.isArray(s.page) ? s.page : []).map(p => ({
      uuid: p.uuid,
      name: p.name,
      title: p.title ?? p.name,
    })),
  })),
  pcbs: (Array.isArray(pcbs) ? pcbs : []).map(p => ({
    uuid: p.uuid,
    name: p.name,
    parentBoardName: p.parentBoardName ?? null,
  })),
};
"""

JS_CREATE_PROJECT_AND_BOARD = """
const a = __CLI__.args;
const waitReady = async () => {
  await eda.dmt_Project.waitForReady().catch(() => false);
};
const delay = (ms) => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('ea-' + Math.random().toString(36).slice(2), ms, resolve));

const projectUuid = await eda.dmt_Project.createProject(
  a.friendly_name,
  a.project_slug || undefined,
  undefined,
  undefined,
  a.description || 'Created by EngiAxis EasyEDA Pro Automation Engine',
  undefined,
  'eprj3',
);
if (!projectUuid) {
  throw new Error('CREATE_PROJECT_FAILED: eda.dmt_Project.createProject returned undefined');
}
await delay(800);
await waitReady();
const opened = await eda.dmt_Project.openProject(projectUuid).catch(() => false);
await delay(1000);
await waitReady();

let boards = await eda.dmt_Board.getAllBoardsInfo().catch(() => []);
if (!Array.isArray(boards) || boards.length === 0) {
  const boardName = await eda.dmt_Board.createBoard();
  if (!boardName) {
    // Fallback: create schematic + pcb then bind into a board
    const schUuid = await eda.dmt_Schematic.createSchematic();
    await waitReady();
    const pcbUuid = await eda.dmt_Pcb.createPcb();
    await waitReady();
    if (schUuid && pcbUuid) {
      await eda.dmt_Board.createBoard(schUuid, pcbUuid).catch(() => null);
    }
  }
  await delay(800);
  await waitReady();
}

let schematics = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
let pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
if ((!Array.isArray(schematics) || schematics.length === 0) && (!Array.isArray(pcbs) || pcbs.length === 0)) {
  await delay(1200);
  await waitReady();
  schematics = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
  pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
}

let activeTab = null;
let targetUuid = null;
if (a.open_target === 'pcb' && pcbs.length > 0) {
  targetUuid = pcbs[0].uuid;
} else if (schematics.length > 0 && Array.isArray(schematics[0].page) && schematics[0].page.length > 0) {
  targetUuid = schematics[0].page[0].uuid;
} else if (pcbs.length > 0) {
  targetUuid = pcbs[0].uuid;
}

if (targetUuid) {
  activeTab = await eda.dmt_EditorControl.openDocument(targetUuid).catch(() => null);
  if (activeTab) {
    await eda.dmt_EditorControl.waitForDocumentReady(activeTab, 12000).catch(() => false);
    await eda.dmt_EditorControl.activateDocument(activeTab).catch(() => false);
  }
}

const project = await eda.dmt_Project.getCurrentProjectInfo().catch(() => null);
const current = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
boards = await eda.dmt_Board.getAllBoardsInfo().catch(() => []);
return {
  opened,
  projectUuid,
  project: project ? { uuid: project.uuid, name: project.name ?? null, friendlyName: project.friendlyName ?? null } : null,
  current: current ? { uuid: current.uuid, tabId: current.tabId ?? null, documentType: current.documentType ?? null } : null,
  boards: (Array.isArray(boards) ? boards : []).map(b => ({
    name: b.name ?? null,
    schematicUuid: b.schematic?.uuid ?? null,
    pcbUuid: b.pcb?.uuid ?? null,
  })),
  schematics: (Array.isArray(schematics) ? schematics : []).map(s => ({
    uuid: s.uuid,
    name: s.name,
    pages: (Array.isArray(s.page) ? s.page : []).map(p => ({ uuid: p.uuid, name: p.name })),
  })),
  pcbs: (Array.isArray(pcbs) ? pcbs : []).map(p => ({ uuid: p.uuid, name: p.name })),
};
"""

JS_ENSURE_BOARD_AND_ACTIVATE = """
const a = __CLI__.args;
const waitReady = async () => {
  await eda.dmt_Project.waitForReady().catch(() => false);
};
let schematics = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
let pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
if ((!Array.isArray(schematics) || schematics.length === 0) && (!Array.isArray(pcbs) || pcbs.length === 0)) {
  await eda.dmt_Board.createBoard().catch(() => null);
  await waitReady();
  schematics = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
  pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
}
let targetUuid = a.document_uuid || null;
if (!targetUuid) {
  if (a.target_kind === 'pcb') {
    targetUuid = pcbs[0]?.uuid ?? null;
  } else {
    targetUuid = schematics[0]?.page?.[0]?.uuid ?? null;
  }
}
let tabId = null;
let activated = false;
if (targetUuid) {
  tabId = await eda.dmt_EditorControl.openDocument(targetUuid);
  if (tabId) {
    await eda.dmt_EditorControl.waitForDocumentReady(tabId, 12000).catch(() => false);
    activated = Boolean(await eda.dmt_EditorControl.activateDocument(tabId).catch(() => false));
  }
}
const current = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
const project = await eda.dmt_Project.getCurrentProjectInfo().catch(() => null);
const boards = await eda.dmt_Board.getAllBoardsInfo().catch(() => []);
return {
  activated,
  tabId,
  targetUuid,
  project: project ? { uuid: project.uuid, name: project.name ?? null, friendlyName: project.friendlyName ?? null } : null,
  current: current ? { uuid: current.uuid, tabId: current.tabId ?? null, documentType: current.documentType ?? null } : null,
  boards: (Array.isArray(boards) ? boards : []).map(b => ({
    name: b.name ?? null,
    schematicUuid: b.schematic?.uuid ?? null,
    pcbUuid: b.pcb?.uuid ?? null,
  })),
  schematics: (Array.isArray(schematics) ? schematics : []).map(s => ({
    uuid: s.uuid,
    name: s.name,
    pages: (Array.isArray(s.page) ? s.page : []).map(p => ({ uuid: p.uuid, name: p.name })),
  })),
  pcbs: (Array.isArray(pcbs) ? pcbs : []).map(p => ({ uuid: p.uuid, name: p.name })),
};
"""

JS_MANAGE_DOCUMENT = """
const a = __CLI__.args;
const waitReady = async () => {
  await eda.dmt_Project.waitForReady().catch(() => false);
};
const action = a.action;
if (action === 'list') {
  const project = await eda.dmt_Project.getCurrentProjectInfo().catch(() => null);
  const current = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
  const boards = await eda.dmt_Board.getAllBoardsInfo().catch(() => []);
  const schematics = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
  const pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
  return {
    project: project ? { uuid: project.uuid, name: project.name ?? null, friendlyName: project.friendlyName ?? null } : null,
    current,
    boards,
    schematics: (Array.isArray(schematics) ? schematics : []).map(s => ({
      uuid: s.uuid,
      name: s.name,
      parentBoardName: s.parentBoardName ?? null,
      pages: (Array.isArray(s.page) ? s.page : []).map(p => ({ uuid: p.uuid, name: p.name })),
    })),
    pcbs: (Array.isArray(pcbs) ? pcbs : []).map(p => ({
      uuid: p.uuid,
      name: p.name,
      parentBoardName: p.parentBoardName ?? null,
    })),
  };
}
if (action === 'create_board') {
  const boardName = await eda.dmt_Board.createBoard();
  await waitReady();
  const boards = await eda.dmt_Board.getAllBoardsInfo().catch(() => []);
  return { created: true, boardName, boards };
}
if (action === 'create_schematic_page') {
  const schematics = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
  const schUuid = a.schematic_uuid || schematics[0]?.uuid;
  if (!schUuid) throw new Error('NO_SCHEMATIC: Create a board or schematic first.');
  const pageUuid = await eda.dmt_Schematic.createSchematicPage(schUuid);
  if (!pageUuid) throw new Error('CREATE_PAGE_FAILED');
  await waitReady();
  if (a.name) {
    await eda.dmt_Schematic.modifySchematicPageName(pageUuid, a.name).catch(() => false);
    await waitReady();
  }
  const tabId = await eda.dmt_EditorControl.openDocument(pageUuid).catch(() => null);
  if (tabId) {
    await eda.dmt_EditorControl.waitForDocumentReady(tabId, 10000).catch(() => false);
    await eda.dmt_EditorControl.activateDocument(tabId).catch(() => false);
  }
  const info = await eda.dmt_Schematic.getSchematicPageInfo(pageUuid).catch(() => null);
  return { created: true, schematicUuid: schUuid, pageUuid, pageName: info?.name ?? a.name ?? null, tabId };
}
if (action === 'open' || action === 'activate') {
  const schematics = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
  const pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
  let targetUuid = a.document_uuid || null;
  if (!targetUuid && a.kind === 'pcb') {
    const match = a.name ? pcbs.find(p => p.name === a.name) : pcbs[0];
    targetUuid = match?.uuid ?? null;
  } else if (!targetUuid && a.kind === 'schematic') {
    for (const s of schematics) {
      for (const p of (s.page || [])) {
        if (!a.name || p.name === a.name || s.name === a.name) {
          targetUuid = p.uuid;
          break;
        }
      }
      if (targetUuid) break;
    }
  }
  if (!targetUuid) throw new Error('DOCUMENT_NOT_FOUND: No matching schematic page or PCB found.');
  const tabId = await eda.dmt_EditorControl.openDocument(targetUuid);
  if (!tabId) throw new Error('OPEN_DOCUMENT_FAILED');
  await eda.dmt_EditorControl.waitForDocumentReady(tabId, 12000).catch(() => false);
  const activated = Boolean(await eda.dmt_EditorControl.activateDocument(tabId));
  const current = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
  return { opened: true, activated, tabId, targetUuid, current };
}
if (action === 'rename') {
  if (!a.document_uuid || !a.name) throw new Error('INVALID_ARGUMENT: document_uuid and name are required');
  let ok = false;
  if (a.kind === 'pcb') {
    ok = Boolean(await eda.dmt_Pcb.modifyPcbName(a.document_uuid, a.name));
  } else {
    ok = Boolean(await eda.dmt_Schematic.modifySchematicPageName(a.document_uuid, a.name));
  }
  await waitReady();
  return { renamed: ok, document_uuid: a.document_uuid, name: a.name };
}
throw new Error('INVALID_ARGUMENT: Unsupported action ' + action);
"""

JS_CAPTURE_CANVAS = """
const a = __CLI__.args;
let tabId = null;
if (a.view === 'pcb_2d') {
  tabId = await eda.dmt_EditorControl.openPcb2DPreview().catch(() => null);
  if (tabId) await eda.dmt_EditorControl.waitForDocumentReady(tabId, 12000).catch(() => false);
} else if (a.view === 'pcb_3d') {
  tabId = await eda.dmt_EditorControl.openPcb3DPreview().catch(() => null);
  if (tabId) await eda.dmt_EditorControl.waitForDocumentReady(tabId, 12000).catch(() => false);
} else {
  const schematics = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
  const pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
  let targetUuid = a.document_uuid || null;
  if (!targetUuid && a.view === 'pcb') targetUuid = pcbs[0]?.uuid ?? null;
  if (!targetUuid && a.view === 'schematic') targetUuid = schematics[0]?.page?.[0]?.uuid ?? null;
  if (targetUuid) {
    tabId = await eda.dmt_EditorControl.openDocument(targetUuid).catch(() => null);
    if (tabId) {
      await eda.dmt_EditorControl.waitForDocumentReady(tabId, 10000).catch(() => false);
      await eda.dmt_EditorControl.activateDocument(tabId).catch(() => false);
    }
  }
  if (a.zoom_to_fit !== false) {
    if (a.view === 'pcb' && typeof eda.pcb_Document?.zoomToBoardOutline === 'function') {
      await eda.pcb_Document.zoomToBoardOutline().catch(() => false);
    } else {
      await eda.dmt_EditorControl.zoomToAllPrimitives().catch(() => false);
    }
    await new Promise(resolve => eda.sys_Timer.setTimeoutTimer('ea-cap-' + Math.random().toString(36).slice(2), a.view === 'schematic' ? 950 : 500, resolve));
  }
}
let blob = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId || undefined);
if (!blob) {
  return { ok: false, reason: 'Canvas returned no image blob (window may be minimized or headless without render).' };
}
let arrBuf = await blob.arrayBuffer();
let bytes = new Uint8Array(arrBuf);
// Schematic canvas occasionally needs an explicit region zoom + second frame before WebGL flushes
if (a.view === 'schematic' && bytes.length < 22000) {
  await eda.dmt_EditorControl.zoomToRegion(-50, 1250, 900, -50).catch(() => false);
  await new Promise(resolve => eda.sys_Timer.setTimeoutTimer('ea-cap2-' + Math.random().toString(36).slice(2), 900, resolve));
  const retryBlob = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId || undefined).catch(() => null);
  if (retryBlob) {
    const retryBuf = await retryBlob.arrayBuffer();
    if (retryBuf.byteLength > bytes.length) {
      blob = retryBlob;
      bytes = new Uint8Array(retryBuf);
    }
  }
}
let binary = '';
const chunk = 8192;
for (let i = 0; i < bytes.length; i += chunk) {
  binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
}
const b64 = btoa(binary);
return { ok: true, mimeType: blob.type || 'image/png', size: bytes.length, base64: b64, tabId };
"""


def _sanitize_slug(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9-]+", "-", name.strip()).strip("-")
    if not cleaned:
        cleaned = "EngiAxis-Board"
    if not cleaned[0].isalpha():
        cleaned = f"EA-{cleaned}"
    return cleaned[:48]


def _sync_ctx_from_state(bridge: EasyEdaBridge, session_id: str, state: dict[str, Any], local_path: str | None = None) -> None:
    bridge.ctx.session_id = session_id
    if local_path:
        bridge.ctx.project_path = local_path
    proj = state.get("project") or {}
    new_proj_uuid = proj.get("uuid")
    if new_proj_uuid:
        if bridge.ctx.project_uuid and bridge.ctx.project_uuid != new_proj_uuid:
            # Clear stale document UUIDs whenever switching to a different project
            bridge.ctx.schematic_uuid = None
            bridge.ctx.schematic_name = None
            bridge.ctx.page_uuid = None
            bridge.ctx.page_name = None
            bridge.ctx.pcb_uuid = None
            bridge.ctx.pcb_name = None
            bridge.ctx.board_name = None
        bridge.ctx.project_uuid = new_proj_uuid
        bridge.ctx.project_name = proj.get("friendlyName") or proj.get("name")
    boards = state.get("boards") or []
    if boards:
        bridge.ctx.board_name = boards[0].get("name")
        if boards[0].get("pcbUuid"):
            bridge.ctx.pcb_uuid = boards[0]["pcbUuid"]
        if boards[0].get("schematicUuid"):
            bridge.ctx.schematic_uuid = boards[0]["schematicUuid"]
    schs = state.get("schematics") or []
    if schs:
        bridge.ctx.schematic_uuid = schs[0].get("uuid")
        bridge.ctx.schematic_name = schs[0].get("name")
        pages = schs[0].get("pages") or []
        if pages:
            bridge.ctx.page_uuid = pages[0].get("uuid")
            bridge.ctx.page_name = pages[0].get("name")
    pcbs = state.get("pcbs") or []
    if pcbs:
        bridge.ctx.pcb_uuid = pcbs[0].get("uuid")
        bridge.ctx.pcb_name = pcbs[0].get("name")


async def health_check(bridge: EasyEdaBridge) -> dict[str, Any]:
    """Passively inspect EasyEDA Pro installation, mode, active sessions, and open project state."""
    installs = bridge.discover_installations()
    if not installs:
        return {
            "ok": False,
            "installed": False,
            "installations": [],
            "message": "JLCEDA Pro / EasyEDA Pro not detected on this computer.",
            "recovery_hint": "Install JLCEDA Pro 4.1.70+ or set EASYEDA_MCP_CLI to lceda-pro.exe.",
        }
    probe = await bridge.probe()
    run_mode = await bridge.query_mode()
    sessions = await bridge.list_sessions()
    alive = [s for s in sessions if s.get("status") == "alive"]
    active_details: list[dict[str, Any]] = []
    for s in alive:
        sid = s["sessionId"]
        detail: dict[str, Any] = {
            "session_id": sid,
            "origin": s.get("origin"),
            "headless": bool(s.get("headless")),
            "path": s.get("path"),
            "title": s.get("title"),
            "render_id": s.get("renderId"),
        }
        try:
            st = await bridge.invoke(JS_INSPECT_SESSION_STATE, session_id=sid, timeout=12.0)
            detail["state"] = st
        except BridgeError as exc:
            detail["inspect_warning"] = exc.message
        active_details.append(detail)

    if len(alive) == 1 and active_details and isinstance(active_details[0].get("state"), dict):
        _sync_ctx_from_state(bridge, alive[0]["sessionId"], active_details[0]["state"], alive[0].get("path"))

    return {
        "ok": True,
        "installed": True,
        "product": probe.product,
        "build": probe.build,
        "exe": probe.exe,
        "run_mode": run_mode,
        "mcp_mode": bridge.settings.mode,
        "capabilities": {
            "native_mcp": probe.supports_mcp,
            "open_cli": probe.supports_open,
            "session_cli": probe.supports_session,
            "format_validate": probe.supports_format_validate,
            "freerouting_available": bridge.settings.freerouting_jar is not None,
        },
        "alive_sessions": active_details,
        "closed_session_count": len(sessions) - len(alive),
        "workspace_dir": str(bridge.settings.workspace),
        "artifact_root": str(bridge.settings.artifact_root),
        "active_context": {
            "session_id": bridge.ctx.session_id,
            "project_uuid": bridge.ctx.project_uuid,
            "project_name": bridge.ctx.project_name,
            "page_uuid": bridge.ctx.page_uuid,
            "pcb_uuid": bridge.ctx.pcb_uuid,
        },
    }


async def ensure_workspace(
    bridge: EasyEdaBridge,
    *,
    project_name: str | None = None,
    project_path: str | None = None,
    target_kind: str = "schematic",
    create_if_missing: bool = True,
    reuse_existing: bool = True,
    bring_to_front: bool = True,
    headless: bool | None = None,
) -> dict[str, Any]:
    """Zero-click workspace bootstrap: reuse or open a single window, create `.eprj3` + board if needed, and activate target document."""
    bridge.settings.workspace.mkdir(parents=True, exist_ok=True)
    sessions = await bridge.list_sessions()
    alive = [s for s in sessions if s.get("status") == "alive" and s.get("sessionId")]

    chosen_sid: str | None = None
    chosen_path: str | None = None
    reused = False

    # 1. If caller gave an explicit project_path on disk, check if it's already open first
    norm_requested = str(Path(project_path).expanduser().resolve()).lower() if project_path else None
    if norm_requested:
        for s in alive:
            spath = s.get("path")
            if spath and str(Path(spath).resolve()).lower() == norm_requested:
                chosen_sid = s["sessionId"]
                chosen_path = spath
                reused = True
                break
        if not chosen_sid:
            opened = await bridge.open_editor(project_path, headless=headless)
            chosen_sid = opened.get("sessionId")
            chosen_path = opened.get("path") or str(Path(project_path).expanduser().resolve())

    # 2. If caller gave a project_name, check alive sessions by title / path / friendlyName
    if not chosen_sid and project_name and reuse_existing:
        needle = project_name.strip().lower()
        for s in alive:
            title = str(s.get("title") or "").lower()
            spath = str(s.get("path") or "").lower()
            if needle in title or needle in spath:
                chosen_sid = s["sessionId"]
                chosen_path = s.get("path")
                reused = True
                break

    # 3. Always reuse an existing alive window as the editor host instead of spawning duplicate windows!
    if not chosen_sid and alive:
        preferred = sorted(
            alive,
            key=lambda s: (1 if s.get("path") else 0, int(s.get("renderId") or 0)),
            reverse=True,
        )[0]
        chosen_sid = preferred["sessionId"]
        chosen_path = preferred.get("path")
        reused = True

    # 4. If no window is alive at all, launch a bare EasyEDA Pro window automatically
    if not chosen_sid:
        opened = await bridge.open_editor(None, headless=headless)
        chosen_sid = opened.get("sessionId")
        chosen_path = opened.get("path")
        if not chosen_sid:
            # Refresh session list right after open
            after = [s for s in await bridge.list_sessions() if s.get("status") == "alive"]
            if after:
                chosen_sid = after[-1]["sessionId"]
                chosen_path = after[-1].get("path")
        if not chosen_sid:
            raise BridgeError("OPEN_FAILED", "EasyEDA Pro launched but did not register an alive session.")

    if bring_to_front and not (headless is True):
        try:
            await bridge.activate_window()
        except BridgeError:
            pass

    state = await bridge.invoke(JS_INSPECT_SESSION_STATE, session_id=chosen_sid, timeout=20.0)
    proj = state.get("project") if isinstance(state, dict) else None

    # Decide whether we need to create a new .eprj3 project inside the live editor
    need_create = False
    if not proj or not proj.get("uuid"):
        need_create = create_if_missing
    elif project_name and not reuse_existing:
        need_create = True
    elif project_name and proj:
        existing_names = {
            str(proj.get("friendlyName") or "").strip().lower(),
            str(proj.get("name") or "").strip().lower(),
        }
        # If the user explicitly asked for a brand-new named project that differs from the currently open one
        if project_name.strip().lower() not in existing_names and not reused:
            need_create = create_if_missing

    created_new = False
    if need_create:
        friendly = (project_name or "EngiAxis_PCB_Project").strip()
        slug = _sanitize_slug(friendly)
        created_state = await bridge.invoke(
            JS_CREATE_PROJECT_AND_BOARD,
            {
                "friendly_name": friendly,
                "project_slug": slug,
                "open_target": "pcb" if target_kind == "pcb" else "schematic",
            },
            session_id=chosen_sid,
            timeout=45.0,
        )
        created_new = True
        state = created_state
    else:
        # Ensure at least one board exists and activate the requested schematic/PCB tab automatically
        state = await bridge.invoke(
            JS_ENSURE_BOARD_AND_ACTIVATE,
            {"target_kind": "pcb" if target_kind == "pcb" else "schematic"},
            session_id=chosen_sid,
            timeout=25.0,
        )

    _sync_ctx_from_state(bridge, chosen_sid, state, chosen_path)
    # Warn cleanly if the user manually opened a legacy .eprj2 file, while keeping workflow smooth
    format_note: str | None = None
    if chosen_path and chosen_path.lower().endswith(".eprj2"):
        format_note = (
            "Current window is a single-file .eprj2 project. Live edits work in-session via editor APIs; "
            "for automatic two-way disk sync, create a new .eprj3 folder project via easyeda_ensure_workspace(reuse_existing=false)."
        )

    return {
        "ok": True,
        "session_id": chosen_sid,
        "reused_window": reused,
        "created_project": created_new,
        "project_path": chosen_path,
        "project": state.get("project"),
        "active_document": state.get("current"),
        "boards": state.get("boards", []),
        "schematics": state.get("schematics", []),
        "pcbs": state.get("pcbs", []),
        "format_note": format_note,
        "ready": True,
    }


async def manage_document(
    bridge: EasyEdaBridge,
    *,
    action: str,
    kind: str = "schematic",
    document_uuid: str | None = None,
    schematic_uuid: str | None = None,
    name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """List, create, rename, open, or activate schematic pages and PCB documents automatically."""
    res = await bridge.invoke(
        JS_MANAGE_DOCUMENT,
        {
            "action": action,
            "kind": kind,
            "document_uuid": document_uuid,
            "schematic_uuid": schematic_uuid,
            "name": name,
        },
        session_id=session_id,
        timeout=25.0,
    )
    if isinstance(res, dict):
        if res.get("pageUuid"):
            bridge.ctx.page_uuid = res["pageUuid"]
            bridge.ctx.page_name = res.get("pageName")
        elif res.get("targetUuid"):
            if kind == "pcb":
                bridge.ctx.pcb_uuid = res["targetUuid"]
            else:
                bridge.ctx.page_uuid = res["targetUuid"]
    return {"ok": True, **res} if isinstance(res, dict) else {"ok": True, "result": res}


async def session_control(
    bridge: EasyEdaBridge,
    *,
    action: str,
    session_id: str | None = None,
    destroy: bool = False,
) -> dict[str, Any]:
    """Focus window, close redundant sessions, or deduplicate multiple windows cleanly."""
    if action == "activate":
        res = await bridge.activate_window()
        return {"ok": True, "action": "activate", "result": res}
    if action == "list":
        return {"ok": True, "action": "list", "sessions": await bridge.list_sessions()}
    if action in {"close", "abort"}:
        if not session_id:
            raise BridgeError("INVALID_ARGUMENT", "session_id is required for close/abort.")
        res = await bridge.close_session(session_id, destroy=destroy, abort=(action == "abort"))
        return {"ok": True, "action": action, "session_id": session_id, "result": res}
    if action == "deduplicate":
        sessions = await bridge.list_sessions()
        alive = [s for s in sessions if s.get("status") == "alive" and s.get("sessionId")]
        if len(alive) <= 1:
            return {"ok": True, "action": "deduplicate", "closed": [], "kept": alive[0]["sessionId"] if alive else None}
        # Keep the explicitly requested or most recently active window
        keep_id = session_id or bridge.ctx.session_id or max(alive, key=lambda s: int(s.get("renderId") or 0))["sessionId"]
        closed: list[str] = []
        for s in alive:
            sid = s["sessionId"]
            if sid == keep_id:
                continue
            try:
                await bridge.close_session(sid, destroy=True, abort=False)
                closed.append(sid)
            except BridgeError:
                pass
        bridge.ctx.session_id = keep_id
        return {"ok": True, "action": "deduplicate", "kept": keep_id, "closed": closed}
    raise BridgeError("INVALID_ARGUMENT", f"Unsupported session_control action: {action}")


async def capture_canvas(
    bridge: EasyEdaBridge,
    *,
    view: str = "current",
    document_uuid: str | None = None,
    output_path: str | None = None,
    zoom_to_fit: bool = True,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Render and save a PNG snapshot of the schematic, PCB 2D, or PCB 3D canvas for visual QA."""
    res = await bridge.invoke(
        JS_CAPTURE_CANVAS,
        {
            "view": view,
            "document_uuid": document_uuid,
            "zoom_to_fit": zoom_to_fit,
        },
        session_id=session_id,
        timeout=30.0,
    )
    if not isinstance(res, dict) or not res.get("ok"):
        return {
            "ok": False,
            "view": view,
            "reason": (res or {}).get("reason", "Failed to capture canvas image.") if isinstance(res, dict) else "No image returned.",
        }
    raw_bytes = base64.b64decode(res["base64"])
    if output_path:
        dest = Path(output_path).expanduser().resolve()
    else:
        snap_dir = bridge.settings.artifact_root / "snapshots"
        snap_dir.mkdir(parents=True, exist_ok=True)
        dest = snap_dir / f"easyeda_{view}.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw_bytes)
    return {
        "ok": True,
        "view": view,
        "image_path": str(dest),
        "mime_type": res.get("mimeType", "image/png"),
        "size_bytes": len(raw_bytes),
    }
