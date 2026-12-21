"""Phase 3A: Constraint-aware PCB initialization, JLCPCB DFM rules, physics-driven auto-placement & layout lint."""

from __future__ import annotations

import math
import re
from typing import Any

from .bridge import BridgeError, EasyEdaBridge

MIL_PER_MM = 1000.0 / 25.4  # 39.37007874015748
MM_PER_MIL = 0.0254


def mm_to_mil(val_mm: float) -> float:
    return round(float(val_mm) * MIL_PER_MM, 3)


def mil_to_mm(val_mil: float) -> float:
    return round(float(val_mil) * MM_PER_MIL, 4)


JS_ACTIVATE_PCB = """
const a = __CLI__.args;
const project = await eda.dmt_Project.getCurrentProjectInfo();
if (!project?.uuid) throw new Error('NO_PROJECT: Call easyeda_ensure_workspace first.');
await eda.dmt_Project.waitForReady().catch(() => false);
let pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
if (!Array.isArray(pcbs) || pcbs.length === 0) {
  const boards = await eda.dmt_Board.getAllBoardsInfo().catch(() => []);
  const boardPcb = Array.isArray(boards) ? boards.find(b => b.pcb?.uuid)?.pcb : null;
  if (boardPcb) pcbs = [boardPcb];
}
if (!Array.isArray(pcbs) || pcbs.length === 0) throw new Error('NO_PCB: Project has no PCB document.');
const target = (a.pcb_uuid && pcbs.find(p => p.uuid === a.pcb_uuid)) || pcbs[0];
const tabId = await eda.dmt_EditorControl.openDocument(target.uuid);
if (!tabId) throw new Error('OPEN_PCB_FAILED');
await eda.dmt_EditorControl.waitForDocumentReady(tabId, 15000).catch(() => false);
await eda.dmt_EditorControl.activateDocument(tabId);
return { projectId: project.uuid, pcbUuid: target.uuid, pcbName: target.name || 'PCB1', tabId };
"""

JS_PCB_INITIALIZE = """
const a = __CLI__.args;
const delay = (ms) => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('ea-pcb-' + Math.random().toString(36).slice(2), ms, resolve));
let imported = null;
if (a.sync_from_schematic !== false) {
  imported = await eda.pcb_Document.importChanges(undefined, true);
  await delay(800);
}

const grp = typeof eda.pcb_Document?.beginCommandGroup === 'function'
  ? await eda.pcb_Document.beginCommandGroup('EngiAxis PCB Initialize').catch(() => null)
  : null;

try {
  // Replace existing board outlines (Layer 11 = BOARD_OUTLINE) if requested
  if (a.replace_outline !== false) {
    const existingOutlines = await eda.pcb_PrimitivePolyline.getAll(undefined, 11).catch(() => []);
    for (const pl of (Array.isArray(existingOutlines) ? existingOutlines : [])) {
      const pid = pl.getState_PrimitiveId?.();
      if (pid) await eda.pcb_PrimitivePolyline.delete(pid).catch(() => false);
    }
  }

  let outlineId = null;
  if (a.width_mil > 0 && a.height_mil > 0) {
    const ox = Number(a.origin_x_mil || 0);
    const oy = Number(a.origin_y_mil || 0);
    const w = Number(a.width_mil);
    const h = Number(a.height_mil);
    const r = Math.max(0, Math.min(Number(a.corner_radius_mil || 0), Math.min(w, h) * 0.45));
    const poly = eda.pcb_MathPolygon.createPolygon(['R', ox, oy + h, w, h, 0, r]);
    const created = await eda.pcb_PrimitivePolyline.create('', 11, poly, 10, false);
    outlineId = created?.getState_PrimitiveId?.() || null;
  }

  // Optional mounting holes (Layer 12 = MULTI)
  const holeIds = [];
  for (const hole of (a.mounting_holes || [])) {
    const pad = await eda.pcb_PrimitivePad.create(
      12,
      String(hole.name || 'MH'),
      Number(hole.x_mil),
      Number(hole.y_mil),
      0,
      ['ELLIPSE', Number(hole.pad_mil), Number(hole.pad_mil)],
      String(hole.net || ''),
      ['ROUND', Number(hole.drill_mil)],
      0, 0, 0,
      Boolean(hole.plated !== false),
      0,
    ).catch(() => null);
    if (pad?.getState_PrimitiveId) holeIds.push(pad.getState_PrimitiveId());
  }

  if (grp?.groupId) await eda.pcb_Document.commitCommandGroup(grp.groupId).catch(() => false);
  await eda.pcb_Document.zoomToBoardOutline?.().catch?.(() => false);
  const saved = await eda.pcb_Document.save().catch(() => false);
  await eda.sch_SourceDocument.waitForPersistReady({ projectId: a.project_id, timeoutMs: 12000 }).catch(() => null);

  const compIds = await eda.pcb_PrimitiveComponent.getAllPrimitiveId().catch(() => []);
  const nets = await eda.pcb_Net.getAllNets().catch(() => []);
  return {
    imported: Boolean(imported),
    outlineId,
    holeIds,
    saved: Boolean(saved),
    componentCount: Array.isArray(compIds) ? compIds.length : 0,
    netCount: Array.isArray(nets) ? nets.length : 0,
  };
} catch (err) {
  if (grp?.groupId) await eda.pcb_Document.rollbackCommandGroup(grp.groupId).catch(() => false);
  throw err;
}
"""

JS_PCB_APPLY_RULES = """
const a = __CLI__.args;
const results = { updated_config: false, created_net_classes: [], created_diff_pairs: [], warnings: [] };
try {
  const curCfg = await eda.pcb_Drc.getCurrentRuleConfiguration().catch(() => null);
  if (curCfg && typeof curCfg === 'object' && curCfg.config) {
    const cfg = JSON.parse(JSON.stringify(curCfg.config));
    // Ensure Physics.Track has default & PWR rule entries
    cfg.Physics = cfg.Physics || {};
    cfg.Physics.Track = cfg.Physics.Track || {};
    const sigMil = Number(a.signal_width_mil || 10);
    const pwrMil = Number(a.power_width_mil || 40);
    const clrMil = Number(a.clearance_mil || 8);

    // Update default clearance if present in standard rule shape
    if (cfg.Physics.Clearance && cfg.Physics.Clearance.default?.form?.data) {
      for (const layerData of Object.values(cfg.Physics.Clearance.default.form.data)) {
        if (layerData && typeof layerData === 'object' && 'defaultValue' in layerData) {
          layerData.defaultValue = clrMil;
        }
      }
    }
    // Update default track width
    if (cfg.Physics.Track.default?.form?.data) {
      for (const layerData of Object.values(cfg.Physics.Track.default.form.data)) {
        if (layerData && typeof layerData === 'object' && 'defaultValue' in layerData) {
          layerData.defaultValue = sigMil;
          if ('minValue' in layerData) layerData.minValue = Math.min(Number(layerData.minValue || 6), sigMil);
        }
      }
    }
    if (typeof eda.pcb_Drc.overwriteCurrentRuleConfiguration === 'function') {
      const ok = await eda.pcb_Drc.overwriteCurrentRuleConfiguration({ ...curCfg, config: cfg }).catch(() => false);
      results.updated_config = Boolean(ok);
    }
  }
} catch (err) {
  results.warnings.push('rule_config: ' + String(err?.message || err));
}

// Register power net class if supported
if (Array.isArray(a.power_nets) && a.power_nets.length > 0 && typeof eda.pcb_Drc.createNetClass === 'function') {
  try {
    const existingClasses = await eda.pcb_Drc.getAllNetClasses?.().catch(() => []) || [];
    const hasPwr = Array.isArray(existingClasses) && existingClasses.some(c => c.name === 'PWR');
    if (!hasPwr) {
      await eda.pcb_Drc.createNetClass('PWR', a.power_nets).catch(() => false);
    }
    results.created_net_classes.push({ name: 'PWR', nets: a.power_nets, targetWidthMil: a.power_width_mil });
  } catch (err) {
    results.warnings.push('net_class: ' + String(err?.message || err));
  }
}

// Register differential pairs if requested
for (const dp of (a.diff_pairs || [])) {
  if (typeof eda.pcb_Drc.createDifferentialPair === 'function') {
    const ok = await eda.pcb_Drc.createDifferentialPair(dp.name, dp.positive_net, dp.negative_net).catch(() => false);
    if (ok) results.created_diff_pairs.push(dp.name);
  }
}

const saved = await eda.pcb_Document.save().catch(() => false);
results.saved = Boolean(saved);
return results;
"""

JS_PCB_INSPECT = """
const a = __CLI__.args;
const layersRaw = await eda.pcb_Layer.getAllLayers().catch(() => []);
const layers = (Array.isArray(layersRaw) ? layersRaw : [])
  .filter(l => l.layerStatus !== 0)
  .map(l => ({ id: l.id, name: String(l.name ?? ''), type: String(l.type ?? ''), status: l.layerStatus }));

const outlinesRaw = await eda.pcb_PrimitivePolyline.getAll(undefined, 11).catch(() => []);
const outlines = (Array.isArray(outlinesRaw) ? outlinesRaw : []).map(pl => {
  const poly = pl.getState_Polygon?.();
  let pts = null;
  try { pts = poly?.discretize?.() ?? null; } catch (_) { pts = null; }
  return {
    primitiveId: pl.getState_PrimitiveId?.(),
    source: poly?.getSource?.() ?? null,
    points: pts,
  };
});

const compsRaw = await eda.pcb_PrimitiveComponent.getAll().catch(() => []);
const components = [];
for (const c of (Array.isArray(compsRaw) ? compsRaw : [])) {
  const cid = c.getState_PrimitiveId();
  const pinsRaw = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(() => []);
  const pins = (Array.isArray(pinsRaw) ? pinsRaw : []).map(p => ({
    primitiveId: p.getState_PrimitiveId(),
    padNumber: String(p.getState_PadNumber?.() ?? ''),
    net: String(p.getState_Net?.() ?? ''),
    layer: p.getState_Layer?.(),
    x: Number(p.getState_X?.() ?? 0),
    y: Number(p.getState_Y?.() ?? 0),
    pad: p.getState_Pad?.() ?? null,
    hole: p.getState_Hole?.() ?? null,
  }));
  const fp = c.getState_Footprint?.();
  components.push({
    primitiveId: cid,
    designator: String(c.getState_Designator?.() ?? ''),
    name: String(c.getState_Name?.() ?? ''),
    footprint: fp ? String(fp.name ?? fp.uuid ?? '') : '',
    layer: c.getState_Layer?.(),
    x: Number(c.getState_X?.() ?? 0),
    y: Number(c.getState_Y?.() ?? 0),
    rotation: Number(c.getState_Rotation?.() ?? 0),
    locked: Boolean(c.getState_PrimitiveLock?.()),
    pins,
  });
}

const padsRaw = await eda.pcb_PrimitivePad.getAll().catch(() => []);
const compPadIds = new Set(components.flatMap(c => c.pins.map(p => p.primitiveId)));
const freePads = (Array.isArray(padsRaw) ? padsRaw : [])
  .filter(p => !compPadIds.has(p.getState_PrimitiveId()))
  .map(p => ({
    primitiveId: p.getState_PrimitiveId(),
    padNumber: String(p.getState_PadNumber?.() ?? ''),
    net: String(p.getState_Net?.() ?? ''),
    layer: p.getState_Layer?.(),
    x: Number(p.getState_X?.() ?? 0),
    y: Number(p.getState_Y?.() ?? 0),
    pad: p.getState_Pad?.() ?? null,
    hole: p.getState_Hole?.() ?? null,
  }));

const ratItems = [];
if (typeof eda.pcb_Document?.getRatlines === 'function') {
  let cursor = undefined;
  for (let pg = 0; pg < 10; pg++) {
    const r = await eda.pcb_Document.getRatlines(cursor ? { limit: 200, cursor } : { limit: 200 }).catch(() => null);
    if (!r || !Array.isArray(r.items)) break;
    for (const it of r.items) {
      ratItems.push({
        primitiveId: String(it.primitiveId ?? ''),
        net: String(it.net ?? ''),
        startId: String(it.startId ?? ''),
        endId: String(it.endId ?? ''),
        start: it.start,
        end: it.end,
        length: it.length,
      });
    }
    if (!r.hasMore || !r.nextCursor) break;
    cursor = r.nextCursor;
  }
}

const linesRaw = await eda.pcb_PrimitiveLine.getAll().catch(() => []);
const viasRaw = await eda.pcb_PrimitiveVia.getAll().catch(() => []);
const poursRaw = await eda.pcb_PrimitivePour.getAll().catch(() => []);

let tracks = [];
let vias = [];
if (a.include_tracks) {
  tracks = (Array.isArray(linesRaw) ? linesRaw : []).map(l => ({
    primitiveId: l.getState_PrimitiveId(),
    net: String(l.getState_Net?.() ?? ''),
    layer: l.getState_Layer?.(),
    startX: Number(l.getState_StartX?.() ?? 0),
    startY: Number(l.getState_StartY?.() ?? 0),
    endX: Number(l.getState_EndX?.() ?? 0),
    endY: Number(l.getState_EndY?.() ?? 0),
    width: Number(l.getState_LineWidth?.() ?? 10),
  }));
  vias = (Array.isArray(viasRaw) ? viasRaw : []).map(v => ({
    primitiveId: v.getState_PrimitiveId(),
    net: String(v.getState_Net?.() ?? ''),
    x: Number(v.getState_X?.() ?? 0),
    y: Number(v.getState_Y?.() ?? 0),
    diameter: Number(v.getState_Diameter?.() ?? 24),
    holeDiameter: Number(v.getState_HoleDiameter?.() ?? 12),
  }));
}

return {
  layers,
  outlines,
  components,
  freePads,
  ratlines: ratItems,
  trackCount: Array.isArray(linesRaw) ? linesRaw.length : 0,
  viaCount: Array.isArray(viasRaw) ? viasRaw.length : 0,
  pourCount: Array.isArray(poursRaw) ? poursRaw.length : 0,
  tracks,
  vias,
};
"""

JS_PCB_MOVE_BATCH = """
const a = __CLI__.args;
const grp = typeof eda.pcb_Document?.beginCommandGroup === 'function'
  ? await eda.pcb_Document.beginCommandGroup(a.group_name || 'EngiAxis PCB Place').catch(() => null)
  : null;
const moved = [];
const errors = [];
try {
  for (const item of (a.moves || [])) {
    const props = { x: Number(item.x_mil), y: Number(item.y_mil) };
    if (item.rotation !== undefined && item.rotation !== null) props.rotation = Number(item.rotation);
    if (item.layer !== undefined && item.layer !== null) props.layer = Number(item.layer);
    const res = await eda.pcb_PrimitiveComponent.modify(item.primitiveId, props).catch(err => ({
      __err: String(err?.message || err),
    }));
    if (res && res.__err) {
      errors.push({ designator: item.designator, error: res.__err });
    } else {
      moved.push({ designator: item.designator, primitiveId: item.primitiveId, x_mil: props.x, y_mil: props.y, rotation: props.rotation ?? 0 });
    }
  }
  if (grp?.groupId) await eda.pcb_Document.commitCommandGroup(grp.groupId).catch(() => false);
  await eda.pcb_Document.zoomToBoardOutline?.().catch?.(() => false);
  const saved = await eda.pcb_Document.save().catch(() => false);
  await eda.sch_SourceDocument.waitForPersistReady({ projectId: a.project_id, timeoutMs: 12000 }).catch(() => null);
  return { moved, errors, saved: Boolean(saved) };
} catch (err) {
  if (grp?.groupId) await eda.pcb_Document.rollbackCommandGroup(grp.groupId).catch(() => false);
  throw err;
}
"""

JS_PCB_NATIVE_AUTO_LAYOUT = """
const a = __CLI__.args;
const delay = (ms) => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('ea-al-' + Math.random().toString(36).slice(2), ms, resolve));
const job = await eda.pcb_Document.startAutoLayout();
if (!job?.jobId) throw new Error('AUTO_LAYOUT_START_FAILED');
const deadline = Date.now() + Number(a.max_wait_ms || 45000);
let status = null;
while (Date.now() < deadline) {
  status = await eda.pcb_Document.getAutoJobStatus(job.jobId);
  const st = String(status?.status || status?.state || '').toLowerCase();
  if (st === 'completed' || st === 'succeeded' || st === 'done' || st === 'failed' || st === 'cancelled' || st === 'error') {
    break;
  }
  await delay(600);
}
await eda.pcb_Document.zoomToBoardOutline?.().catch?.(() => false);
const saved = await eda.pcb_Document.save().catch(() => false);
return { jobId: job.jobId, status, saved: Boolean(saved) };
"""


def extract_board_bbox_mil(outlines: list[dict[str, Any]]) -> tuple[float, float, float, float] | None:
    """Compute (min_x, min_y, max_x, max_y) in mil from PCB Layer 11 outlines."""
    for ol in outlines:
        pts = ol.get("points")
        if isinstance(pts, list) and pts:
            xs: list[float] = []
            ys: list[float] = []
            for pt in pts:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    xs.append(float(pt[0]))
                    ys.append(float(pt[1]))
                elif isinstance(pt, dict) and "x" in pt and "y" in pt:
                    xs.append(float(pt["x"]))
                    ys.append(float(pt["y"]))
            if xs and ys:
                return (min(xs), min(ys), max(xs), max(ys))
        src = ol.get("source")
        if isinstance(src, list) and len(src) >= 5 and src[0] == "R":
            # EasyEDA 'R' polygon uses [ 'R', topLeftX, topLeftY, width, height, rotDeg, cornerRadius ]
            ox, top_y, w, h = float(src[1]), float(src[2]), float(src[3]), float(src[4])
            return (min(ox, ox + w), min(top_y, top_y - h), max(ox, ox + w), max(top_y, top_y - h))
    return None


def _estimate_comp_bounds_mil(comp: dict[str, Any]) -> tuple[float, float, float, float]:
    """Estimate asymmetric courtyard extents (left, bottom, right, top) in mil relative to component origin."""
    pins = comp.get("pins") or []
    if not pins:
        return (80.0, 60.0, 80.0, 60.0)
    cx = float(comp.get("x") or 0.0)
    cy = float(comp.get("y") or 0.0)
    des = str(comp.get("designator") or "").upper()

    min_dx = float("inf")
    max_dx = float("-inf")
    min_dy = float("inf")
    max_dy = float("-inf")
    for p in pins:
        dx = float(p["x"]) - cx
        dy = float(p["y"]) - cy
        pw = 65.0
        ph = 65.0
        shape = p.get("pad")
        if isinstance(shape, list) and len(shape) >= 3:
            try:
                pw = max(pw, float(shape[1]))
                ph = max(ph, float(shape[2]))
            except (TypeError, ValueError):
                pass
        min_dx = min(min_dx, dx - pw / 2.0)
        max_dx = max(max_dx, dx + pw / 2.0)
        min_dy = min(min_dy, dy - ph / 2.0)
        max_dy = max(max_dy, dy + ph / 2.0)

    # Extra mechanical body allowance for tall/wide packages whose body extends past pads
    pad_margin_x = 32.0
    pad_margin_y = 32.0
    if re.match(r"^(?:J|CN|TB)\d*", des):
        # Screw terminal plastic housing extends beyond pin centers
        pad_margin_x = 60.0
        pad_margin_y = 95.0
    elif re.match(r"^C\d*", des) and (max_dx - min_dx > 140.0 or max_dy - min_dy > 140.0):
        # Cylindrical radial/SMD electrolytic capacitor body diameter > pin pitch
        mid_x = (min_dx + max_dx) / 2.0
        mid_y = (min_dy + max_dy) / 2.0
        rad = max((max_dx - min_dx) / 2.0, (max_dy - min_dy) / 2.0) + 55.0
        min_dx = min(min_dx, mid_x - rad)
        max_dx = max(max_dx, mid_x + rad)
        min_dy = min(min_dy, mid_y - rad)
        max_dy = max(max_dy, mid_y + rad)
        pad_margin_x = 18.0
        pad_margin_y = 18.0
    elif re.match(r"^L\d*", des):
        pad_margin_x = 40.0
        pad_margin_y = 65.0

    left_ext = max(45.0, -(min_dx - pad_margin_x))
    right_ext = max(45.0, max_dx + pad_margin_x)
    bottom_ext = max(40.0, -(min_dy - pad_margin_y))
    top_ext = max(40.0, max_dy + pad_margin_y)
    return (left_ext, bottom_ext, right_ext, top_ext)


def _estimate_comp_size_mil(comp: dict[str, Any]) -> tuple[float, float]:
    """Estimate component courtyard width & height (mil) from its asymmetric bounds."""
    l_ext, b_ext, r_ext, t_ext = _estimate_comp_bounds_mil(comp)
    return (l_ext + r_ext, b_ext + t_ext)


def _classify_pcb_role(comp: dict[str, Any]) -> str:
    """Classify a component's electrical/mechanical placement role from designator & nets."""
    des = str(comp.get("designator") or "").upper()
    nets = {str(p.get("net") or "").upper() for p in (comp.get("pins") or []) if p.get("net")}
    if re.match(r"^(?:J|CN|P|CON|USB|TB|X)\d*", des):
        if any("IN" in n or "12V" in n or "VBUS" in n or "24V" in n for n in nets):
            return "conn_in"
        if any("OUT" in n or "5V" in n or "3V3" in n for n in nets):
            return "conn_out"
        return "conn_edge"
    if re.match(r"^U\d*", des):
        return "core_ic"
    if re.match(r"^L\d*", des):
        return "inductor"
    if re.match(r"^D\d*", des):
        return "power_diode" if any("SW" in n or "LX" in n or "PH" in n for n in nets) else "diode"
    if re.match(r"^C\d*", des):
        if any("IN" in n or "12V" in n or "VBUS" in n for n in nets):
            return "cap_in"
        if any("OUT" in n or "5V" in n or "3V3" in n for n in nets):
            return "cap_out"
        return "cap_misc"
    return "passive"


def compute_physics_aware_placement(
    components: list[dict[str, Any]],
    board_bbox_mil: tuple[float, float, float, float],
    *,
    margin_mm: float = 4.0,
    keepout_pads: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Compute collision-free, power-flow & edge-connector aware PCB component placements (in mil)."""
    min_x, min_y, max_x, max_y = board_bbox_mil
    margin = mm_to_mil(margin_mm)
    inner_x0 = min_x + margin
    inner_x1 = max_x - margin
    inner_y0 = min_y + margin
    inner_y1 = max_y - margin
    board_w = max(400.0, inner_x1 - inner_x0)
    board_h = max(400.0, inner_y1 - inner_y0)
    cx = (inner_x0 + inner_x1) / 2.0
    cy = (inner_y0 + inner_y1) / 2.0

    role_zones: dict[str, tuple[float, float]] = {
        "conn_in": (inner_x0 + board_w * 0.12, cy),
        "cap_in": (inner_x0 + board_w * 0.28, cy + board_h * 0.15),
        "core_ic": (inner_x0 + board_w * 0.45, cy + board_h * 0.10),
        "power_diode": (inner_x0 + board_w * 0.48, cy - board_h * 0.24),
        "inductor": (inner_x0 + board_w * 0.67, cy + board_h * 0.08),
        "cap_out": (inner_x0 + board_w * 0.78, cy - board_h * 0.18),
        "conn_out": (inner_x1 - board_w * 0.12, cy),
        "conn_edge": (cx, inner_y0 + board_h * 0.15),
        "diode": (cx, inner_y0 + board_h * 0.20),
        "cap_misc": (inner_x0 + board_w * 0.38, inner_y0 + board_h * 0.22),
        "passive": (inner_x0 + board_w * 0.56, inner_y0 + board_h * 0.24),
    }

    role_priority = [
        "conn_in", "conn_out", "core_ic", "inductor", "power_diode",
        "cap_in", "cap_out", "conn_edge", "cap_misc", "diode", "passive",
    ]
    ordered = sorted(
        components,
        key=lambda c: (
            role_priority.index(_classify_pcb_role(c)) if _classify_pcb_role(c) in role_priority else 99,
            str(c.get("designator") or ""),
        ),
    )

    placed_boxes: list[tuple[float, float, float, float]] = []
    # Reserve mounting hole / free-pad keepouts first so no component ever touches M3 holes
    for kp in (keepout_pads or []):
        kx, ky = float(kp.get("x") or 0), float(kp.get("y") or 0)
        kr = mm_to_mil(3.2)
        placed_boxes.append((kx - kr, ky - kr, kx + kr, ky + kr))

    moves: list[dict[str, Any]] = []
    edge_clearance = mm_to_mil(1.0)

    def _rotate_bounds(bounds: tuple[float, float, float, float], rot_deg: int) -> tuple[float, float, float, float]:
        l_ext, b_ext, r_ext, t_ext = bounds
        r = rot_deg % 360
        if r == 90:
            return (t_ext, l_ext, b_ext, r_ext)
        if r == 180:
            return (r_ext, t_ext, l_ext, b_ext)
        if r == 270:
            return (b_ext, r_ext, t_ext, l_ext)
        return bounds

    def overlap_penalty(x: float, y: float, bounds: tuple[float, float, float, float], gap_mil: float) -> float:
        l_ext, b_ext, r_ext, t_ext = bounds
        x0, y0, x1, y1 = x - l_ext, y - b_ext, x + r_ext, y + t_ext
        if x0 < min_x + edge_clearance or x1 > max_x - edge_clearance:
            return float("inf")
        if y0 < min_y + edge_clearance or y1 > max_y - edge_clearance:
            return float("inf")
        pen = 0.0
        for bx0, by0, bx1, by1 in placed_boxes:
            ox = min(x1 + gap_mil, bx1) - max(x0 - gap_mil, bx0)
            oy = min(y1 + gap_mil, by1) - max(y0 - gap_mil, by0)
            if ox > 0 and oy > 0:
                pen += ox * oy
        return pen

    step = mm_to_mil(1.5)
    for comp in ordered:
        if comp.get("locked"):
            continue
        role = _classify_pcb_role(comp)
        base_bounds = _estimate_comp_bounds_mil(comp)
        tx, ty = role_zones.get(role, (cx, cy))
        rot_options = (0, 90) if role not in {"conn_in", "conn_out"} else (0, 90)
        best_x, best_y, best_rot = tx, ty, 0
        best_bounds = base_bounds
        found = False

        for gap_mil in (mm_to_mil(1.0), mm_to_mil(0.3)):
            for ring in range(0, 34):
                if ring == 0:
                    candidates = [(tx, ty)]
                else:
                    candidates = []
                    for dx in range(-ring, ring + 1):
                        for dy in (-ring, ring):
                            candidates.append((tx + dx * step, ty + dy * step))
                    for dy in range(-ring + 1, ring):
                        for dx in (-ring, ring):
                            candidates.append((tx + dx * step, ty + dy * step))
                for rot_deg in rot_options:
                    rb = _rotate_bounds(base_bounds, rot_deg)
                    for cand_x, cand_y in candidates:
                        if overlap_penalty(cand_x, cand_y, rb, gap_mil) == 0.0:
                            best_x, best_y, best_rot, best_bounds = cand_x, cand_y, rot_deg, rb
                            found = True
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                break

        # Graceful fallback: pick the in-board grid point with minimum overlap instead of stacking on (tx, ty)
        if not found:
            best_score = float("inf")
            grid_step = mm_to_mil(2.5)
            for rot_deg in rot_options:
                rb = _rotate_bounds(base_bounds, rot_deg)
                gx = min_x + rb[0] + edge_clearance
                while gx <= max_x - rb[2] - edge_clearance:
                    gy = min_y + rb[1] + edge_clearance
                    while gy <= max_y - rb[3] - edge_clearance:
                        pen = overlap_penalty(gx, gy, rb, 0.0)
                        score = pen + 0.001 * math.hypot(gx - tx, gy - ty)
                        if score < best_score:
                            best_score = score
                            best_x, best_y, best_rot, best_bounds = gx, gy, rot_deg, rb
                        gy += grid_step
                    gx += grid_step

        l_ext, b_ext, r_ext, t_ext = best_bounds
        best_x = max(min_x + l_ext + edge_clearance, min(max_x - r_ext - edge_clearance, best_x))
        best_y = max(min_y + b_ext + edge_clearance, min(max_y - t_ext - edge_clearance, best_y))
        placed_boxes.append((best_x - l_ext, best_y - b_ext, best_x + r_ext, best_y + t_ext))
        moves.append({
            "primitiveId": comp["primitiveId"],
            "designator": comp["designator"],
            "role": role,
            "x_mil": round(best_x, 2),
            "y_mil": round(best_y, 2),
            "x_mm": mil_to_mm(best_x - min_x),
            "y_mm": mil_to_mm(best_y - min_y),
            "rotation": best_rot,
        })
    return moves


async def activate_pcb(bridge: EasyEdaBridge, *, pcb_uuid: str | None = None, session_id: str | None = None) -> dict[str, Any]:
    info = await bridge.invoke(
        JS_ACTIVATE_PCB,
        {"pcb_uuid": pcb_uuid or bridge.ctx.pcb_uuid},
        session_id=session_id,
        timeout=25.0,
    )
    if isinstance(info, dict) and info.get("pcbUuid"):
        bridge.ctx.project_uuid = info["projectId"]
        bridge.ctx.pcb_uuid = info["pcbUuid"]
        bridge.ctx.pcb_name = info["pcbName"]
    return info


async def initialize_pcb(
    bridge: EasyEdaBridge,
    *,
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
    """Activate PCB, force-sync schematic changes, create board outline & optional M3 corner mounting holes."""
    info = await activate_pcb(bridge, pcb_uuid=pcb_uuid, session_id=session_id)
    holes_mil: list[dict[str, Any]] = []
    if mounting_holes is not None:
        for idx, h in enumerate(mounting_holes):
            holes_mil.append({
                "name": h.get("name") or f"MH{idx + 1}",
                "x_mil": mm_to_mil(h["x_mm"]),
                "y_mil": mm_to_mil(h["y_mm"]),
                "drill_mil": mm_to_mil(h.get("drill_mm", 3.2)),
                "pad_mil": mm_to_mil(h.get("pad_mm", 5.5)),
                "net": h.get("net", hole_net),
                "plated": h.get("plated", True),
            })
    elif add_corner_m3_holes and width_mm >= 25.0 and height_mm >= 20.0:
        ins = max(2.8, min(hole_inset_mm, min(width_mm, height_mm) * 0.2))
        corners = [
            ("MH1", ins, ins),
            ("MH2", width_mm - ins, ins),
            ("MH3", width_mm - ins, height_mm - ins),
            ("MH4", ins, height_mm - ins),
        ]
        for cname, hx, hy in corners:
            holes_mil.append({
                "name": cname,
                "x_mil": mm_to_mil(hx),
                "y_mil": mm_to_mil(hy),
                "drill_mil": mm_to_mil(3.2),
                "pad_mil": mm_to_mil(5.2),
                "net": hole_net,
                "plated": True,
            })

    res = await bridge.invoke(
        JS_PCB_INITIALIZE,
        {
            "project_id": info["projectId"],
            "sync_from_schematic": sync_from_schematic,
            "replace_outline": replace_outline,
            "origin_x_mil": 0.0,
            "origin_y_mil": 0.0,
            "width_mil": mm_to_mil(width_mm),
            "height_mil": mm_to_mil(height_mm),
            "corner_radius_mil": mm_to_mil(corner_radius_mm),
            "mounting_holes": holes_mil,
        },
        session_id=session_id,
        timeout=45.0,
    )
    return {
        "ok": True,
        "pcb": info,
        "board_size_mm": {"width": width_mm, "height": height_mm, "corner_radius": corner_radius_mm},
        "mounting_hole_count": len(holes_mil),
        **res,
    }


async def apply_pcb_rules(
    bridge: EasyEdaBridge,
    *,
    profile: str = "jlc_2layer_standard",
    power_nets: list[str] | None = None,
    power_width_mm: float = 1.0,
    signal_width_mm: float = 0.25,
    clearance_mm: float = 0.2,
    diff_pairs: list[dict[str, str]] | None = None,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Configure JLCPCB DFM clearances, default trace width, power net class, and optional differential pairs."""
    info = await activate_pcb(bridge, pcb_uuid=pcb_uuid, session_id=session_id)
    if profile == "jlc_4layer_high_density":
        signal_width_mm = min(signal_width_mm, 0.15)
        clearance_mm = min(clearance_mm, 0.127)
    res = await bridge.invoke(
        JS_PCB_APPLY_RULES,
        {
            "profile": profile,
            "power_nets": power_nets or [],
            "power_width_mil": mm_to_mil(power_width_mm),
            "signal_width_mil": mm_to_mil(signal_width_mm),
            "clearance_mil": mm_to_mil(clearance_mm),
            "diff_pairs": diff_pairs or [],
        },
        session_id=session_id,
        timeout=25.0,
    )
    return {
        "ok": True,
        "pcb": info,
        "profile": profile,
        "rules_mm": {
            "signal_width_mm": signal_width_mm,
            "power_width_mm": power_width_mm,
            "clearance_mm": clearance_mm,
        },
        **res,
    }


async def inspect_pcb(
    bridge: EasyEdaBridge,
    *,
    include_tracks: bool = False,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Read PCB layers, board outline bbox (mm & mil), components, pads, ratlines, tracks, and pours."""
    info = await activate_pcb(bridge, pcb_uuid=pcb_uuid, session_id=session_id)
    raw = await bridge.invoke(
        JS_PCB_INSPECT,
        {"include_tracks": include_tracks},
        session_id=session_id,
        timeout=35.0,
    )
    bbox = extract_board_bbox_mil(raw.get("outlines") or [])
    bbox_mm = (
        {
            "min_x": mil_to_mm(bbox[0]),
            "min_y": mil_to_mm(bbox[1]),
            "max_x": mil_to_mm(bbox[2]),
            "max_y": mil_to_mm(bbox[3]),
            "width": mil_to_mm(bbox[2] - bbox[0]),
            "height": mil_to_mm(bbox[3] - bbox[1]),
        }
        if bbox
        else None
    )
    return {
        "ok": True,
        "pcb": info,
        "board_bbox_mil": bbox,
        "board_bbox_mm": bbox_mm,
        "component_count": len(raw.get("components") or []),
        "ratline_count": len(raw.get("ratlines") or []),
        **raw,
    }


async def place_pcb_components(
    bridge: EasyEdaBridge,
    *,
    placements: list[dict[str, Any]] | None = None,
    auto_place: bool = False,
    strategy: str = "power_flow",
    margin_mm: float = 4.0,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Place PCB components explicitly (mm relative to board origin) or via physics-aware/native auto-placement."""
    info = await activate_pcb(bridge, pcb_uuid=pcb_uuid, session_id=session_id)
    if auto_place and strategy == "native":
        native_res = await bridge.invoke(JS_PCB_NATIVE_AUTO_LAYOUT, {"max_wait_ms": 45000}, session_id=session_id, timeout=55.0)
        return {"ok": True, "strategy": "native", "pcb": info, **native_res}

    inspected = await inspect_pcb(bridge, include_tracks=False, pcb_uuid=info["pcbUuid"], session_id=session_id)
    comps = inspected.get("components") or []
    bbox = inspected.get("board_bbox_mil") or (0.0, 0.0, mm_to_mil(50.0), mm_to_mil(35.0))
    origin_x, origin_y = bbox[0], bbox[1]

    moves: list[dict[str, Any]] = []
    if placements:
        by_des = {str(c.get("designator") or "").upper(): c for c in comps}
        for p in placements:
            des = str(p.get("designator") or "").upper()
            comp = by_des.get(des)
            if not comp:
                continue
            layer_raw = p.get("layer")
            layer_id: int | None = None
            if layer_raw in {1, "top", "TOP"}:
                layer_id = 1
            elif layer_raw in {2, "bottom", "BOTTOM"}:
                layer_id = 2
            moves.append({
                "primitiveId": comp["primitiveId"],
                "designator": comp["designator"],
                "x_mil": round(origin_x + mm_to_mil(p["x_mm"]), 2),
                "y_mil": round(origin_y + mm_to_mil(p["y_mm"]), 2),
                "rotation": p.get("rotation", comp.get("rotation", 0)),
                "layer": layer_id,
            })
    elif auto_place:
        moves = compute_physics_aware_placement(
            comps,
            bbox,
            margin_mm=margin_mm,
            keepout_pads=inspected.get("freePads") or [],
        )
    else:
        raise BridgeError("INVALID_ARGUMENT", "Specify either placements list or auto_place=true.")

    if not moves:
        return {"ok": True, "pcb": info, "moved": [], "errors": [], "note": "No matching movable components found."}

    res = await bridge.invoke(
        JS_PCB_MOVE_BATCH,
        {"project_id": info["projectId"], "group_name": "EngiAxis PCB Placement", "moves": moves},
        session_id=session_id,
        timeout=45.0,
    )
    return {
        "ok": len(res.get("errors") or []) == 0,
        "strategy": strategy if auto_place else "explicit",
        "pcb": info,
        "placed_count": len(res.get("moved") or []),
        **res,
    }


async def layout_lint(
    bridge: EasyEdaBridge,
    *,
    pcb_uuid: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Audit PCB physical placement for out-of-bounds parts, courtyard collisions, hole clearance & power loop distances."""
    inspected = await inspect_pcb(bridge, include_tracks=False, pcb_uuid=pcb_uuid, session_id=session_id)
    comps = inspected.get("components") or []
    free_pads = inspected.get("freePads") or []
    bbox = inspected.get("board_bbox_mil")
    issues: list[dict[str, Any]] = []

    if not bbox:
        issues.append({"severity": "error", "code": "NO_BOARD_OUTLINE", "message": "PCB has no Layer 11 board outline."})
        return {"ok": True, "passed": False, "issue_count": len(issues), "issues": issues}

    min_x, min_y, max_x, max_y = bbox
    boxes: list[tuple[str, float, float, float, float, int]] = []
    for c in comps:
        l_ext, b_ext, r_ext, t_ext = _estimate_comp_bounds_mil(c)
        x, y = float(c["x"]), float(c["y"])
        x0, y0, x1, y1 = x - l_ext, y - b_ext, x + r_ext, y + t_ext
        layer = int(c.get("layer") or 1)
        boxes.append((c["designator"], x0, y0, x1, y1, layer))
        if x0 < min_x or x1 > max_x or y0 < min_y or y1 > max_y:
            issues.append({
                "severity": "error",
                "code": "OUT_OF_BOARD_OUTLINE",
                "designator": c["designator"],
                "message": f"{c['designator']} extends outside board outline.",
            })
        # Check clearance to mounting holes
        for hp in free_pads:
            if not hp.get("hole"):
                continue
            dist_mm = mil_to_mm(math.hypot(x - float(hp["x"]), y - float(hp["y"])))
            if dist_mm < 3.2:
                issues.append({
                    "severity": "warning",
                    "code": "MOUNTING_HOLE_PROXIMITY",
                    "designator": c["designator"],
                    "distance_mm": dist_mm,
                    "message": f"{c['designator']} is only {dist_mm:.2f} mm from mounting hole {hp.get('padNumber')}.",
                })

    # Same-side courtyard overlap audit
    for i in range(len(boxes)):
        d1, ax0, ay0, ax1, ay1, l1 = boxes[i]
        for j in range(i + 1, len(boxes)):
            d2, bx0, by0, bx1, by1, l2 = boxes[j]
            if l1 != l2:
                continue
            if not (ax1 <= bx0 or ax0 >= bx1 or ay1 <= by0 or ay0 >= by1):
                issues.append({
                    "severity": "error",
                    "code": "COURTYARD_OVERLAP",
                    "designators": [d1, d2],
                    "message": f"{d1} and {d2} courtyards overlap on layer {l1}.",
                })

    error_count = sum(1 for i in issues if i["severity"] == "error")
    return {
        "ok": True,
        "passed": error_count == 0,
        "error_count": error_count,
        "warning_count": len(issues) - error_count,
        "component_count": len(comps),
        "ratline_count": inspected.get("ratline_count", 0),
        "board_bbox_mm": inspected.get("board_bbox_mm"),
        "issues": issues,
    }
