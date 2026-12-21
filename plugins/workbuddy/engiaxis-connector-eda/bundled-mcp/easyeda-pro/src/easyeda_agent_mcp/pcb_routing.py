"""Phase 3B: Three-engine hybrid PCB router (Native ULTRA_FAST + FreeRouting DSN/SES + 2-layer A*),
intelligent copper pour + GND stitching vias, detailed DRC/parity audit & transaction manager.
"""

from __future__ import annotations

import asyncio
import base64
import heapq
import math
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .bridge import BridgeError, EasyEdaBridge
from .pcb_layout import activate_pcb, extract_board_bbox_mil, inspect_pcb, mil_to_mm, mm_to_mil
from .schematic import parse_jlceda_netlist

JS_START_NATIVE_AUTOROUTE = """
const a = __CLI__.args;
const delay = (ms) => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('ea-rt-' + Math.random().toString(36).slice(2), ms, resolve));
const layersRaw = await eda.pcb_Layer.getAllLayers().catch(() => []);
const signalLayers = (Array.isArray(layersRaw) ? layersRaw : [])
  .filter(l => String(l.type || '').toUpperCase() === 'SIGNAL' && l.layerStatus === 1)
  .map((l, idx) => ({ id: Number(l.id), dir: idx % 2 === 0 ? 'V' : 'H' }));
if (signalLayers.length === 0) {
  signalLayers.push({ id: 1, dir: 'V' }, { id: 2, dir: 'H' });
}

const existingMode = a.rip_existing
  ? (typeof EPCB_AutoRoutingExistingPrimitiveMode !== 'undefined' ? EPCB_AutoRoutingExistingPrimitiveMode.REMOVE : 'remove')
  : (typeof EPCB_AutoRoutingExistingPrimitiveMode !== 'undefined' ? EPCB_AutoRoutingExistingPrimitiveMode.KEEP : 'keep');

const classes = [];
if (Array.isArray(a.power_nets) && a.power_nets.length > 0) {
  classes.push({
    name: 'PWR',
    nets: a.power_nets,
    width: Number(a.power_width_mil || 40),
    priority: 20,
    layers: signalLayers.map(l => l.id),
  });
}

let job = null;
let engineUsed = 'native_ultra_fast';
try {
  const optUltra = typeof EPCB_AutoRoutingOptimization !== 'undefined'
    ? EPCB_AutoRoutingOptimization.ULTRA_FAST
    : 'ULTRA_FAST';
  const props = {
    optimization: optUltra,
    existingPrimitiveMode: existingMode,
    engineConfig: {
      layers: signalLayers,
      ...(classes.length > 0 ? { classes } : {}),
      ...(Array.isArray(a.skip_nets) && a.skip_nets.length > 0 ? { skipNets: a.skip_nets } : {}),
    },
  };
  job = await eda.pcb_Document.startAutoRouting(props);
} catch (firstErr) {
  engineUsed = 'native_standard';
  const fallbackProps = {
    existingPrimitiveMode: existingMode,
    ...(Array.isArray(a.skip_nets) && a.skip_nets.length > 0 ? { ignoreNets: a.skip_nets } : {}),
  };
  job = await eda.pcb_Document.startAutoRouting(fallbackProps);
}

if (!job?.jobId) throw new Error('AUTOROUTE_JOB_START_FAILED');
const deadline = Date.now() + Number(a.max_wait_ms || 90000);
let status = null;
while (Date.now() < deadline) {
  status = await eda.pcb_Document.getAutoJobStatus(job.jobId);
  const st = String(status?.status || status?.state || '').toLowerCase();
  if (st === 'completed' || st === 'succeeded' || st === 'done' || st === 'failed' || st === 'cancelled' || st === 'error') {
    break;
  }
  await delay(800);
}
const stFinal = String(status?.status || status?.state || '').toLowerCase();
if (!['completed', 'succeeded', 'done', 'failed', 'cancelled', 'error'].includes(stFinal)) {
  await eda.pcb_Document.cancelAutoJob(job.jobId).catch(() => false);
}
const log = await eda.pcb_Document.getAutoJobLog?.(job.jobId).catch(() => null);
const saved = await eda.pcb_Document.save().catch(() => false);
return { engineUsed, jobId: job.jobId, status, log, saved: Boolean(saved) };
"""

JS_EXPORT_DSN = """
const file = await eda.pcb_ManufactureData.getDsnFile();
if (!file) throw new Error('DSN_EXPORT_FAILED');
const text = await file.text();
return { name: file.name || 'board.dsn', text };
"""

JS_IMPORT_SES = """
const a = __CLI__.args;
const bytes = Uint8Array.from(atob(a.ses_base64), c => c.charCodeAt(0));
const file = new File([bytes], a.filename || 'board.ses', { type: 'text/plain' });
const ok = await eda.pcb_Document.importAutoRouteSesFile(file);
const saved = await eda.pcb_Document.save().catch(() => false);
return { imported: Boolean(ok), saved: Boolean(saved) };
"""

JS_COMMIT_ASTAR_ROUTES = """
const a = __CLI__.args;
const grp = typeof eda.pcb_Document?.beginCommandGroup === 'function'
  ? await eda.pcb_Document.beginCommandGroup('EngiAxis A* Route Refinement').catch(() => null)
  : null;
const createdTracks = [];
const createdVias = [];
const errors = [];
try {
  for (const seg of (a.tracks || [])) {
    const tr = await eda.pcb_PrimitiveLine.create(
      String(seg.net || ''),
      Number(seg.layer || 1),
      Number(seg.startX),
      Number(seg.startY),
      Number(seg.endX),
      Number(seg.endY),
      Number(seg.width || 10),
      false,
    ).catch(err => ({ __err: String(err?.message || err) }));
    if (tr && tr.__err) errors.push({ kind: 'track', net: seg.net, error: tr.__err });
    else if (tr?.getState_PrimitiveId) createdTracks.push(tr.getState_PrimitiveId());
  }
  for (const v of (a.vias || [])) {
    const via = await eda.pcb_PrimitiveVia.create(
      String(v.net || ''),
      Number(v.x),
      Number(v.y),
      Number(v.holeDiameter || 12),
      Number(v.diameter || 24),
      0,
    ).catch(err => ({ __err: String(err?.message || err) }));
    if (via && via.__err) errors.push({ kind: 'via', net: v.net, error: via.__err });
    else if (via?.getState_PrimitiveId) createdVias.push(via.getState_PrimitiveId());
  }
  if (grp?.groupId) await eda.pcb_Document.commitCommandGroup(grp.groupId).catch(() => false);
  if (typeof eda.pcb_Document?.startCalculatingRatline === 'function') {
    await eda.pcb_Document.startCalculatingRatline().catch(() => false);
  }
  await new Promise(resolve => eda.sys_Timer.setTimeoutTimer('ea-pour-' + Math.random().toString(36).slice(2), 600, resolve));
  const saved = await eda.pcb_Document.save().catch(() => false);
  return { createdTracksCount: createdTracks.length, createdViasCount: createdVias.length, errors, saved: Boolean(saved) };
} catch (err) {
  if (grp?.groupId) await eda.pcb_Document.rollbackCommandGroup(grp.groupId).catch(() => false);
  throw err;
}
"""

JS_PCB_POWER_POUR = """
const a = __CLI__.args;
const grp = typeof eda.pcb_Document?.beginCommandGroup === 'function'
  ? await eda.pcb_Document.beginCommandGroup('EngiAxis Power Pour & Stitching').catch(() => null)
  : null;
const createdPours = [];
const createdVias = [];
const rebuiltLayers = [];
try {
  // Remove previous pours on target layers + same net to stay idempotent
  if (a.replace_existing !== false) {
    const existing = await eda.pcb_PrimitivePour.getAll().catch(() => []);
    for (const p of (Array.isArray(existing) ? existing : [])) {
      const pNet = String(p.getState_Net?.() ?? '');
      const pLayer = Number(p.getState_Layer?.() ?? 0);
      if (pNet === a.net && a.layers.includes(pLayer)) {
        const pid = p.getState_PrimitiveId?.();
        if (pid) await eda.pcb_PrimitivePour.delete(pid).catch(() => false);
      }
    }
  }

  for (const layerId of a.layers) {
    // EasyEDA 'R' polygon uses ['R', topLeftX, topLeftY, width, height, rotDeg, cornerRadius]
    const poly = eda.pcb_MathPolygon.createPolygon(['R', a.x_mil, a.y_mil + a.h_mil, a.w_mil, a.h_mil, 0, a.r_mil]);
    const pour = await eda.pcb_PrimitivePour.create(
      a.net,
      Number(layerId),
      poly,
      a.fill_method || 'solid',
      Boolean(a.preserve_silos || false),
      `${a.net}_L${layerId}`,
      Number(a.priority ?? 5),
      Number(a.line_width_mil || 10),
      false,
    );
    if (pour?.getState_PrimitiveId) {
      createdPours.push({ primitiveId: pour.getState_PrimitiveId(), layer: layerId, net: a.net });
    }
  }

  for (const sv of (a.stitching_vias || [])) {
    const via = await eda.pcb_PrimitiveVia.create(
      a.net,
      Number(sv.x),
      Number(sv.y),
      Number(a.via_hole_mil || 12),
      Number(a.via_diameter_mil || 24),
      2, // SUTURE stitching via
    ).catch(() => null);
    if (via?.getState_PrimitiveId) createdVias.push(via.getState_PrimitiveId());
  }

  for (const layerId of a.layers) {
    if (typeof eda.pcb_PrimitivePour?.rebuildCopperRegionsByLayer === 'function') {
      const ok = await eda.pcb_PrimitivePour.rebuildCopperRegionsByLayer(Number(layerId)).catch(() => false);
      rebuiltLayers.push({ layer: layerId, rebuilt: Boolean(ok) });
    }
  }

  if (grp?.groupId) await eda.pcb_Document.commitCommandGroup(grp.groupId).catch(() => false);
  if (typeof eda.pcb_Document?.startCalculatingRatline === 'function') {
    await eda.pcb_Document.startCalculatingRatline().catch(() => false);
  }
  await new Promise(resolve => eda.sys_Timer.setTimeoutTimer('ea-pour-' + Math.random().toString(36).slice(2), 600, resolve));
  const saved = await eda.pcb_Document.save().catch(() => false);
  await eda.sch_SourceDocument.waitForPersistReady({ projectId: a.project_id, timeoutMs: 12000 }).catch(() => null);
  return { createdPours, stitchingViasCount: createdVias.length, rebuiltLayers, saved: Boolean(saved) };
} catch (err) {
  if (grp?.groupId) await eda.pcb_Document.rollbackCommandGroup(grp.groupId).catch(() => false);
  throw err;
}
"""

JS_PCB_DRC_AND_PARITY = """
const a = __CLI__.args;
let drc = null;
let drcIncomplete = false;
try {
  drc = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
} catch (err) {
  const msg = String(err?.message || err);
  if (msg.includes('INCOMPLETE_RESULT')) {
    drcIncomplete = true;
    drc = { incomplete: true, message: msg };
  } else {
    throw err;
  }
}

const ratItems = [];
if (typeof eda.pcb_Document?.getRatlines === 'function') {
  let cursor = undefined;
  for (let pg = 0; pg < 10; pg++) {
    const r = await eda.pcb_Document.getRatlines(cursor ? { limit: 200, cursor } : { limit: 200 }).catch(() => null);
    if (!r || !Array.isArray(r.items)) break;
    for (const it of r.items) ratItems.push({ net: String(it.net ?? ''), start: it.start, end: it.end, length: it.length });
    if (!r.hasMore || !r.nextCursor) break;
    cursor = r.nextCursor;
  }
}

const pcbNetlistRaw = await eda.pcb_Net.getNetlist('JLCEDA').catch(() => null);
const schNetlistRaw = await eda.sch_Netlist.getNetlist('JLCEDA').catch(() => null);
return { drc, drcIncomplete, ratlines: ratItems, pcbNetlistRaw, schNetlistRaw };
"""

JS_PCB_TRANSACTION = """
const a = __CLI__.args;
if (a.action === 'save') {
  const saved = await eda.pcb_Document.save();
  const persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: a.project_id, timeoutMs: 15000 }).catch(() => null);
  return { action: 'save', saved: Boolean(saved), persist };
}
if (a.action === 'undo') {
  const ok = await eda.pcb_Document.undoLastCommandGroup();
  const saved = await eda.pcb_Document.save().catch(() => false);
  return { action: 'undo', undone: Boolean(ok), saved: Boolean(saved) };
}
if (a.action === 'redo') {
  const ok = await eda.pcb_Document.redoLastCommandGroup();
  const saved = await eda.pcb_Document.save().catch(() => false);
  return { action: 'redo', redone: Boolean(ok), saved: Boolean(saved) };
}
if (a.action === 'clear_routing') {
  const ok = await eda.pcb_Document.clearRouting();
  const saved = await eda.pcb_Document.save().catch(() => false);
  return { action: 'clear_routing', cleared: Boolean(ok), saved: Boolean(saved) };
}
throw new Error('INVALID_ARGUMENT: Unknown transaction action ' + a.action);
"""


def plan_2layer_astar_routes(
    ratlines: list[dict[str, Any]],
    board_bbox_mil: tuple[float, float, float, float],
    existing_pads: list[dict[str, Any]],
    existing_tracks: list[dict[str, Any]],
    *,
    power_nets: set[str] | None = None,
    power_width_mil: float = 40.0,
    signal_width_mil: float = 10.0,
    grid_mil: float = 20.0,
    max_expansions: int = 8000,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic 2-layer grid A* router for remaining unrouted ratlines.

    Returns (tracks, vias, stuck_ratlines).
    """
    min_x, min_y, max_x, max_y = board_bbox_mil
    nx = max(4, min(260, int(math.ceil((max_x - min_x) / grid_mil))))
    ny = max(4, min(260, int(math.ceil((max_y - min_y) / grid_mil))))
    pwr_upper = {n.upper() for n in (power_nets or set())}

    def to_cell(x: float, y: float) -> tuple[int, int]:
        ix = max(1, min(nx - 2, int(round((x - min_x) / grid_mil))))
        iy = max(1, min(ny - 2, int(round((y - min_y) / grid_mil))))
        return (ix, iy)

    def to_mil(ix: int, iy: int) -> tuple[float, float]:
        return (round(min_x + ix * grid_mil, 2), round(min_y + iy * grid_mil, 2))

    # Build per-layer obstacle maps storing net ownership
    blocked: dict[tuple[int, int, int], str] = {}

    for pad in existing_pads:
        pnet = str(pad.get("net") or "").upper()
        cx, cy = to_cell(float(pad.get("x") or 0), float(pad.get("y") or 0))
        player = int(pad.get("layer") or 12)
        layers = (1, 2) if player == 12 else (player,)
        for ly in layers:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    blocked[(cx + dx, cy + dy, ly)] = pnet or "__PAD__"

    for tr in existing_tracks:
        tnet = str(tr.get("net") or "").upper()
        ly = int(tr.get("layer") or 1)
        x0, y0 = float(tr.get("startX") or 0), float(tr.get("startY") or 0)
        x1, y1 = float(tr.get("endX") or 0), float(tr.get("endY") or 0)
        steps = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) / (grid_mil * 0.5))))
        for s in range(steps + 1):
            px = x0 + (x1 - x0) * (s / steps)
            py = y0 + (y1 - y0) * (s / steps)
            cx, cy = to_cell(px, py)
            blocked[(cx, cy, ly)] = tnet or "__TRK__"

    out_tracks: list[dict[str, Any]] = []
    out_vias: list[dict[str, Any]] = []
    stuck: list[dict[str, Any]] = []

    for rat in ratlines:
        net = str(rat.get("net") or "").strip()
        start_pt = rat.get("start")
        end_pt = rat.get("end")
        if not net or not isinstance(start_pt, dict) or not isinstance(end_pt, dict):
            continue
        sx, sy = float(start_pt["x"]), float(start_pt["y"])
        ex, ey = float(end_pt["x"]), float(end_pt["y"])
        sc = to_cell(sx, sy)
        ec = to_cell(ex, ey)
        net_u = net.upper()
        width = power_width_mil if net_u in pwr_upper else signal_width_mil

        # A* search over (ix, iy, layer)
        pq: list[tuple[float, float, int, int, int]] = []
        g_score: dict[tuple[int, int, int], float] = {}
        parent: dict[tuple[int, int, int], tuple[int, int, int] | None] = {}
        for start_layer in (1, 2):
            node = (sc[0], sc[1], start_layer)
            g_score[node] = 0.0
            parent[node] = None
            h = abs(sc[0] - ec[0]) + abs(sc[1] - ec[1])
            heapq.heappush(pq, (h, 0.0, sc[0], sc[1], start_layer))

        goal_node: tuple[int, int, int] | None = None
        expansions = 0
        while pq and expansions < max_expansions:
            _, g, ix, iy, ly = heapq.heappop(pq)
            if (ix, iy) == ec:
                goal_node = (ix, iy, ly)
                break
            if g > g_score.get((ix, iy, ly), float("inf")) + 1e-6:
                continue
            expansions += 1

            # 4-way planar moves + layer via transition
            neighbors = [
                (ix + 1, iy, ly, 1.0 if ly == 2 else 1.15),
                (ix - 1, iy, ly, 1.0 if ly == 2 else 1.15),
                (ix, iy + 1, ly, 1.0 if ly == 1 else 1.15),
                (ix, iy - 1, ly, 1.0 if ly == 1 else 1.15),
                (ix, iy, 2 if ly == 1 else 1, 6.0),
            ]
            for nx_i, ny_i, nly, step_cost in neighbors:
                if not (1 <= nx_i < nx - 1 and 1 <= ny_i < ny - 1):
                    continue
                if (nx_i, ny_i) != ec and (nx_i, ny_i) != sc:
                    owner = blocked.get((nx_i, ny_i, nly))
                    if owner is not None and owner != net_u:
                        continue
                ng = g + step_cost
                nnode = (nx_i, ny_i, nly)
                if ng < g_score.get(nnode, float("inf")):
                    g_score[nnode] = ng
                    parent[nnode] = (ix, iy, ly)
                    nh = abs(nx_i - ec[0]) + abs(ny_i - ec[1])
                    heapq.heappush(pq, (ng + nh, ng, nx_i, ny_i, nly))

        if goal_node is None:
            stuck.append({"net": net, "start": start_pt, "end": end_pt, "reason": "astar_path_blocked"})
            continue

        # Reconstruct path & compress collinear segments
        path: list[tuple[int, int, int]] = []
        cur: tuple[int, int, int] | None = goal_node
        while cur is not None:
            path.append(cur)
            cur = parent.get(cur)
        path.reverse()

        for ix, iy, ly in path:
            blocked[(ix, iy, ly)] = net_u

        # Emit clean segments starting at EXACT pad center coordinates (no rounding gap!)
        first_mil = to_mil(path[0][0], path[0][1])
        if math.hypot(first_mil[0] - sx, first_mil[1] - sy) > 1e-4:
            out_tracks.append({
                "net": net, "layer": path[0][2],
                "startX": sx, "startY": sy,
                "endX": first_mil[0], "endY": first_mil[1],
                "width": width,
            })

        seg_start = path[0]
        prev = path[0]
        for node in path[1:]:
            if node[2] != prev[2]:
                # Finish previous planar segment before placing via
                if (prev[0], prev[1]) != (seg_start[0], seg_start[1]):
                    p0 = to_mil(seg_start[0], seg_start[1])
                    p1 = to_mil(prev[0], prev[1])
                    out_tracks.append({
                        "net": net, "layer": seg_start[2],
                        "startX": p0[0], "startY": p0[1],
                        "endX": p1[0], "endY": p1[1],
                        "width": width,
                    })
                vp = to_mil(prev[0], prev[1])
                out_vias.append({"net": net, "x": vp[0], "y": vp[1], "holeDiameter": 12.0, "diameter": 24.0})
                seg_start = node
            else:
                # Check if direction changed
                dx0 = prev[0] - seg_start[0]
                dy0 = prev[1] - seg_start[1]
                dx1 = node[0] - prev[0]
                dy1 = node[1] - prev[1]
                if (dx0 != 0 or dy0 != 0) and (dx0 * dy1 != dy0 * dx1):
                    p0 = to_mil(seg_start[0], seg_start[1])
                    p1 = to_mil(prev[0], prev[1])
                    out_tracks.append({
                        "net": net, "layer": seg_start[2],
                        "startX": p0[0], "startY": p0[1],
                        "endX": p1[0], "endY": p1[1],
                        "width": width,
                    })
                    seg_start = prev
            prev = node

        if (prev[0], prev[1]) != (seg_start[0], seg_start[1]):
            p0 = to_mil(seg_start[0], seg_start[1])
            p1 = to_mil(prev[0], prev[1])
            out_tracks.append({
                "net": net, "layer": seg_start[2],
                "startX": p0[0], "startY": p0[1],
                "endX": p1[0], "endY": p1[1],
                "width": width,
            })

        last_mil = to_mil(path[-1][0], path[-1][1])
        if math.hypot(last_mil[0] - ex, last_mil[1] - ey) > 1e-4:
            out_tracks.append({
                "net": net, "layer": path[-1][2],
                "startX": last_mil[0], "startY": last_mil[1],
                "endX": ex, "endY": ey,
                "width": width,
            })

    return out_tracks, out_vias, stuck


async def _run_freerouting_dsn_ses(bridge: EasyEdaBridge, session_id: str | None = None) -> dict[str, Any]:
    jar = bridge.settings.freerouting_jar
    if not jar:
        raise BridgeError(
            "FREEROUTING_NOT_FOUND",
            "FreeRouting JAR/CLI is not installed on this machine.",
            recovery_hint="Use engine='hybrid' or 'native' for zero-dependency JLCEDA Pro ULTRA_FAST routing, or set EASYEDA_FREEROUTING_JAR.",
        )
    dsn_res = await bridge.invoke(JS_EXPORT_DSN, {}, session_id=session_id, timeout=30.0)
    with tempfile.TemporaryDirectory(prefix="ea-freerouting-") as tmp:
        dsn_path = Path(tmp) / "board.dsn"
        ses_path = Path(tmp) / "board.ses"
        dsn_path.write_text(dsn_res["text"], encoding="utf-8")
        if jar.lower().endswith(".jar"):
            java_exe = shutil.which("java")
            if not java_exe:
                raise BridgeError("JAVA_NOT_FOUND", "Java runtime is required to execute FreeRouting JAR.")
            cmd = [java_exe, "-jar", jar, "-de", str(dsn_path), "-do", str(ses_path), "-mp", "25"]
        else:
            cmd = [jar, "-de", str(dsn_path), "-do", str(ses_path), "-mp", "25"]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(proc.communicate(), timeout=120.0)
        if not ses_path.is_file():
            raise BridgeError("FREEROUTING_FAILED", "FreeRouting did not emit a .ses file.")
        ses_b64 = base64.b64encode(ses_path.read_bytes()).decode("ascii")
    imp_res = await bridge.invoke(
        JS_IMPORT_SES,
        {"ses_base64": ses_b64, "filename": "board.ses"},
        session_id=session_id,
        timeout=35.0,
    )
    return {"engineUsed": "freerouting_dsn_ses", **imp_res}


async def route_pcb(
    bridge: EasyEdaBridge,
    *,
    engine: str = "hybrid",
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
    """Hybrid 3-engine PCB router: Native ULTRA_FAST -> optional FreeRouting DSN/SES -> deterministic 2-layer A* refinement."""
    info = await activate_pcb(bridge, pcb_uuid=pcb_uuid, session_id=session_id)
    before = await inspect_pcb(bridge, include_tracks=False, pcb_uuid=info["pcbUuid"], session_id=session_id)
    if rip_existing and int(before.get("trackCount") or 0) > 0 and not confirm_clear_all:
        raise BridgeError(
            "CONFIRMATION_REQUIRED",
            f"PCB currently has {before['trackCount']} existing copper track(s). Pass confirm_clear_all=true to rip and reroute existing copper.",
            recovery_hint="Re-call easyeda_pcb_route with rip_existing=false to preserve existing copper, or pass confirm_clear_all=true.",
        )

    stages: list[dict[str, Any]] = []
    if engine in {"hybrid", "native"}:
        try:
            native_res = await bridge.invoke(
                JS_START_NATIVE_AUTOROUTE,
                {
                    "power_nets": power_nets or [],
                    "power_width_mil": mm_to_mil(power_width_mm),
                    "skip_nets": skip_nets or [],
                    "rip_existing": rip_existing,
                    "max_wait_ms": int(max_wait_sec * 1000),
                },
                session_id=session_id,
                timeout=max_wait_sec + 25.0,
            )
            stages.append({"stage": "native", "ok": True, **native_res})
        except BridgeError as exc:
            stages.append({"stage": "native", "ok": False, "error": exc.message})
            if engine == "native":
                raise

    if engine == "freerouting":
        fr_res = await _run_freerouting_dsn_ses(bridge, session_id=session_id)
        stages.append({"stage": "freerouting", "ok": True, **fr_res})

    # Inspect remaining open ratlines and run deterministic 2-layer A* refinement if needed
    mid = await inspect_pcb(bridge, include_tracks=True, pcb_uuid=info["pcbUuid"], session_id=session_id)
    skip_upper = {n.upper() for n in (skip_nets or [])}
    remaining = [r for r in (mid.get("ratlines") or []) if str(r.get("net") or "").upper() not in skip_upper]

    if remaining and engine in {"hybrid", "astar"}:
        bbox = mid.get("board_bbox_mil") or (0.0, 0.0, mm_to_mil(50.0), mm_to_mil(35.0))
        all_pads = list(mid.get("freePads") or [])
        for c in (mid.get("components") or []):
            all_pads.extend(c.get("pins") or [])
        tracks, vias, stuck = plan_2layer_astar_routes(
            remaining,
            bbox,
            all_pads,
            mid.get("tracks") or [],
            power_nets=set(power_nets or []),
            power_width_mil=mm_to_mil(power_width_mm),
            signal_width_mil=mm_to_mil(signal_width_mm),
        )
        if tracks or vias:
            commit_res = await bridge.invoke(
                JS_COMMIT_ASTAR_ROUTES,
                {"tracks": tracks, "vias": vias},
                session_id=session_id,
                timeout=45.0,
            )
            stages.append({"stage": "astar_refinement", "ok": True, "stuck_count": len(stuck), "stuck": stuck, **commit_res})
        else:
            stages.append({"stage": "astar_refinement", "ok": False, "stuck_count": len(stuck), "stuck": stuck})

    after = await inspect_pcb(bridge, include_tracks=False, pcb_uuid=info["pcbUuid"], session_id=session_id)
    return {
        "ok": True,
        "engine": engine,
        "pcb": info,
        "ratlines_before": before.get("ratline_count", 0),
        "ratlines_after": after.get("ratline_count", 0),
        "track_count": after.get("trackCount", 0),
        "via_count": after.get("viaCount", 0),
        "stages": stages,
    }


def compute_stitching_vias(
    board_bbox_mil: tuple[float, float, float, float],
    existing_pads: list[dict[str, Any]],
    *,
    inset_mm: float = 3.0,
    pitch_mm: float = 8.0,
    clearance_mm: float = 2.0,
    max_vias: int = 32,
) -> list[dict[str, float]]:
    """Generate a clean grid of GND stitching vias inside the board while avoiding all pads/holes."""
    min_x, min_y, max_x, max_y = board_bbox_mil
    ins = mm_to_mil(inset_mm)
    pitch = mm_to_mil(max(3.5, pitch_mm))
    clr = mm_to_mil(max(1.2, clearance_mm))
    pad_pts = [(float(p.get("x") or 0), float(p.get("y") or 0)) for p in existing_pads]

    vias: list[dict[str, float]] = []
    x = min_x + ins
    while x <= max_x - ins and len(vias) < max_vias:
        y = min_y + ins
        while y <= max_y - ins and len(vias) < max_vias:
            if all(math.hypot(x - px, y - py) >= clr for px, py in pad_pts):
                vias.append({"x": round(x, 2), "y": round(y, 2)})
            y += pitch
        x += pitch
    return vias


async def power_pour(
    bridge: EasyEdaBridge,
    *,
    net: str = "GND",
    layers: list[str | int] | None = None,
    inset_mm: float = 0.35,
    fill_method: str = "solid",
    preserve_silos: bool = False,
    add_stitching_vias: bool = True,
    stitching_pitch_mm: float = 8.0,
    replace_existing: bool = True,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Pour copper zones inset from the board outline, optionally add GND stitching vias, and rebuild copper."""
    info = await activate_pcb(bridge, pcb_uuid=pcb_uuid, session_id=session_id)
    inspected = await inspect_pcb(bridge, include_tracks=False, pcb_uuid=info["pcbUuid"], session_id=session_id)
    bbox = inspected.get("board_bbox_mil")
    if not bbox:
        raise BridgeError("NO_BOARD_OUTLINE", "Create a PCB board outline (easyeda_pcb_initialize) before pouring copper.")

    layer_ids: list[int] = []
    for raw_l in (layers or ["bottom", "top"]):
        if raw_l in {1, "top", "TOP", "TopLayer"}:
            layer_ids.append(1)
        elif raw_l in {2, "bottom", "BOTTOM", "BottomLayer"}:
            layer_ids.append(2)
        elif isinstance(raw_l, int) and raw_l > 0:
            layer_ids.append(raw_l)
    layer_ids = sorted(set(layer_ids)) or [2, 1]

    min_x, min_y, max_x, max_y = bbox
    ins = mm_to_mil(inset_mm)
    w = max(40.0, (max_x - min_x) - 2 * ins)
    h = max(40.0, (max_y - min_y) - 2 * ins)

    stitching: list[dict[str, float]] = []
    if add_stitching_vias and len(layer_ids) >= 2:
        all_pads = list(inspected.get("freePads") or [])
        for c in (inspected.get("components") or []):
            all_pads.extend(c.get("pins") or [])
        stitching = compute_stitching_vias(bbox, all_pads, pitch_mm=stitching_pitch_mm)

    res = await bridge.invoke(
        JS_PCB_POWER_POUR,
        {
            "project_id": info["projectId"],
            "net": net,
            "layers": layer_ids,
            "x_mil": round(min_x + ins, 2),
            "y_mil": round(min_y + ins, 2),
            "w_mil": round(w, 2),
            "h_mil": round(h, 2),
            "r_mil": mm_to_mil(1.5),
            "fill_method": fill_method,
            "preserve_silos": preserve_silos,
            "replace_existing": replace_existing,
            "stitching_vias": stitching,
            "via_hole_mil": 12.0,
            "via_diameter_mil": 24.0,
        },
        session_id=session_id,
        timeout=45.0,
    )
    return {"ok": True, "pcb": info, "net": net, "layers": layer_ids, **res}


async def drc_and_parity(
    bridge: EasyEdaBridge,
    *,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Run full native PCB detailed DRC, unrouted ratline count, and schematic-to-PCB netlist parity check."""
    info = await activate_pcb(bridge, pcb_uuid=pcb_uuid, session_id=session_id)
    res = await bridge.invoke(JS_PCB_DRC_AND_PARITY, {}, session_id=session_id, timeout=45.0)
    drc_raw = res.get("drc")
    violations: list[Any] = []
    if isinstance(drc_raw, dict):
        if isinstance(drc_raw.get("errors"), list):
            violations.extend(drc_raw["errors"])
        if isinstance(drc_raw.get("items"), list):
            violations.extend(drc_raw["items"])
        if isinstance(drc_raw.get("list"), list):
            violations.extend(drc_raw["list"])
    elif isinstance(drc_raw, list):
        violations = drc_raw

    sch_nl = parse_jlceda_netlist(res.get("schNetlistRaw"))
    pcb_nl = parse_jlceda_netlist(res.get("pcbNetlistRaw"))
    sch_nets = set(sch_nl["nets"].keys())
    if not sch_nets and bridge.ctx.last_sch_nets:
        sch_nets = set(bridge.ctx.last_sch_nets)
    pcb_nets = set(pcb_nl["nets"].keys())
    missing_in_pcb = sorted(sch_nets - pcb_nets)
    extra_in_pcb = sorted(pcb_nets - sch_nets) if sch_nets else []
    ratlines_all = res.get("ratlines") or []
    # Filter sub-0.01 mil floating-point zero-length ratline artifacts emitted by native canvas
    ratlines = [r for r in ratlines_all if float(r.get("length") or 0.0) > 0.05]

    drc_clean = (not res.get("drcIncomplete")) and len(violations) == 0
    parity_ok = len(missing_in_pcb) == 0
    return {
        "ok": True,
        "pcb": info,
        "drc_clean": drc_clean,
        "drc_incomplete": bool(res.get("drcIncomplete")),
        "violation_count": len(violations),
        "violations": violations[:60],
        "unrouted_ratline_count": len(ratlines),
        "ratlines": ratlines[:50],
        "parity_ok": parity_ok,
        "missing_nets_in_pcb": missing_in_pcb,
        "extra_nets_in_pcb": extra_in_pcb,
        "manufacturing_ready": drc_clean and len(ratlines) == 0 and parity_ok,
    }


async def pcb_transaction(
    bridge: EasyEdaBridge,
    *,
    action: str,
    confirm_clear_all: bool = False,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Save, undo/redo last command group, or explicitly clear all PCB routing."""
    if action == "clear_routing" and not confirm_clear_all:
        raise BridgeError(
            "CONFIRMATION_REQUIRED",
            "Clearing all PCB routing is destructive and requires confirm_clear_all=true.",
        )
    info = await activate_pcb(bridge, pcb_uuid=pcb_uuid, session_id=session_id)
    res = await bridge.invoke(
        JS_PCB_TRANSACTION,
        {"action": action, "project_id": info["projectId"]},
        session_id=session_id,
        timeout=25.0,
    )
    return {"ok": True, "pcb": info, **res}
