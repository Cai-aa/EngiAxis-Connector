"""Phase 2: Declarative Schematic Circuit Compiler, incremental editing, auto-tidy & authoritative ERC/netlist audit.

Key innovations:
  - Single-call declarative circuit authoring (`build_circuit`): resolves LCSC/library parts,
    lays out functional blocks left-to-right with zero overlaps, places all components via
    `SCH_SourcePrimitiveComponent.add`, reads exact pin coordinates & sides via
    `SCH_SourcePin.getGeometry`, draws clean non-overlapping orthogonal stubs with net names
    and official POWER/GROUND NetFlags, frames functional blocks, runs `waitForAllDocsConsistent`,
    saves cleanly (`waitForPersistReady`), and verifies every declared net against authoritative
    `eda.sch_Netlist.getNetlist('JLCEDA')` + `eda.sch_Drc.check(true, false, true)`!
"""

from __future__ import annotations

import json
import re
from typing import Any

from .bridge import BridgeError, EasyEdaBridge
from .library import resolve_parts

RESERVED_SCH_PROPS = frozenset({
    "Symbol", "SymbolName", "Symbols", "Device", "DeviceName", "Devices",
    "Footprint", "FootprintName", "Footprints", "Unique ID", "Designator",
    "Reuse Block", "Group ID", "Channel ID", "Multi-Part Group",
})

GROUND_NET_RE = re.compile(r"^(?:GND|AGND|DGND|PGND|VSS|GND_.*|.*_GND)$", re.I)
POWER_NET_RE = re.compile(r"^(?:VCC|VDD|VBUS|VIN|VOUT|VBAT|VSYS|[+-]?\d+(?:\.\d+)?V(?:[0-9A-Z_]*)|V(?:IN|OUT|CC|DD)_[A-Z0-9_]+)$", re.I)

JS_RESOLVE_SCH_IDENTITY = """
const a = __CLI__.args;
const project = await eda.dmt_Project.getCurrentProjectInfo();
if (!project?.uuid) throw new Error('NO_PROJECT: Call easyeda_ensure_workspace first.');
const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
if (!Array.isArray(schematics) || schematics.length === 0) throw new Error('NO_SCHEMATIC: No schematic in project.');

let targetSch = null;
let targetPage = null;
for (const s of schematics) {
  for (const p of (s.page || [])) {
    if (a.page_uuid && p.uuid === a.page_uuid) {
      targetSch = s; targetPage = p; break;
    }
    if (!a.page_uuid && a.page_name && p.name === a.page_name) {
      targetSch = s; targetPage = p; break;
    }
  }
  if (targetPage) break;
}
if (!targetPage) {
  targetSch = schematics[0];
  targetPage = targetSch.page?.[0];
}
if (!targetPage) throw new Error('NO_SCHEMATIC_PAGE');

// Open & activate page automatically so user sees live progress and canvas-based APIs work immediately
if (a.activate !== false) {
  const tabId = await eda.dmt_EditorControl.openDocument(targetPage.uuid).catch(() => null);
  if (tabId) {
    await eda.dmt_EditorControl.waitForDocumentReady(tabId, 12000).catch(() => false);
    await eda.dmt_EditorControl.activateDocument(tabId).catch(() => false);
  }
}
return {
  projectId: project.uuid,
  schematicUuid: targetSch.uuid,
  schematicName: targetSch.name,
  pageUuid: targetPage.uuid,
  pageName: targetPage.name,
};
"""

JS_BUILD_CIRCUIT_BATCH = """
const a = __CLI__.args;
const identity = a.identity;
const delay = (ms) => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('ea-sch-' + Math.random().toString(36).slice(2), ms, resolve));
const snap10 = (v) => Math.round(Number(v) / 10) * 10;

// Optional clear existing schematic primitives before clean rebuild
if (a.clear_existing) {
  const existingIds = await eda.sch_PrimitiveComponent.getAllPrimitiveId().catch(() => []);
  for (const pid of (Array.isArray(existingIds) ? existingIds : [])) {
    await eda.sch_SourcePrimitiveComponent.remove({ ...identity, primitiveId: pid }).catch(() => null);
  }
}

// 1. Place block frames & labels
const placedFrames = [];
for (const frame of (a.frames || [])) {
  const rectRes = await eda.sch_SourcePrimitiveRectangle.add({
    ...identity,
    x: snap10(frame.x),
    y: snap10(frame.y),
    width: snap10(frame.width),
    height: snap10(frame.height),
  }).catch(err => ({ ok: false, error: { message: String(err?.message || err) } }));
  const txtRes = await eda.sch_SourcePrimitiveText.add({
    ...identity,
    x: snap10(frame.x + 15),
    y: snap10(frame.y + frame.height - 25),
    content: String(frame.title || ''),
  }).catch(err => ({ ok: false, error: { message: String(err?.message || err) } }));
  placedFrames.push({ title: frame.title, rectOk: rectRes?.ok === true, textOk: txtRes?.ok === true });
}

// 2. Place all components and immediately query real pin geometry
const placedComponents = [];
const pinMap = {}; // designator -> { pinNumber -> { x, y, side, name, number } }
const errors = [];

for (const comp of (a.components || [])) {
  const addOpts = {
    ...identity,
    libraryUuid: comp.libraryUuid,
    name: comp.deviceName,
    x: snap10(comp.x),
    y: snap10(comp.y),
    rotation: Number(comp.rotation || 0),
    mirror: Boolean(comp.mirror || false),
  };
  if (comp.designator) addOpts.designator = comp.designator;
  if (comp.properties && Object.keys(comp.properties).length > 0) {
    addOpts.properties = comp.properties;
  }
  const addRes = await eda.sch_SourcePrimitiveComponent.add(addOpts).catch(err => ({
    ok: false,
    error: { code: 'ADD_EXCEPTION', message: String(err?.message || err) },
  }));
  if (addRes?.ok !== true || !addRes.value?.primitiveId) {
    errors.push({ step: 'place_component', designator: comp.designator, deviceName: comp.deviceName, error: addRes?.error || addRes });
    continue;
  }
  const pid = addRes.value.primitiveId;
  const actualDes = addRes.value.designator || comp.designator;

  const pinRes = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: pid }).catch(() => null);
  const pinsRaw = (pinRes?.ok === true && Array.isArray(pinRes.value)) ? pinRes.value : [];
  const pins = {};
  for (const p of pinsRaw) {
    const num = String(p.number ?? p.pinNumber ?? p.name ?? '');
    const pname = String(p.name ?? p.pinName ?? num);
    const entry = {
      number: num,
      name: pname,
      x: Number(p.x),
      y: Number(p.y),
      side: String(p.side || 'left').toLowerCase(),
      direction: p.direction || null,
    };
    if (num) pins[num] = entry;
    if (pname && !pins[pname.toUpperCase()]) pins[pname.toUpperCase()] = entry;
  }
  pinMap[actualDes] = pins;
  if (comp.designator && comp.designator !== actualDes) {
    pinMap[comp.designator] = pins;
  }
  placedComponents.push({
    primitiveId: pid,
    designator: actualDes,
    requestedDesignator: comp.designator || null,
    deviceName: comp.deviceName,
    supplierId: comp.supplierId || null,
    x: addOpts.x,
    y: addOpts.y,
    pinCount: pinsRaw.length,
    pins: pinsRaw.map(p => ({ number: String(p.number ?? p.pinNumber ?? ''), name: String(p.name ?? p.pinName ?? ''), x: p.x, y: p.y, side: p.side })),
  });
}

// 3. Connect all declared nets using real pin geometry & outward stubs + NetLabels + Power/Ground NetFlags
const sideDelta = {
  left: [-1, 0],
  right: [1, 0],
  top: [0, 1],
  bottom: [0, -1],
};
const placedWires = [];
const placedFlags = [];
const netFlagTypes = a.net_flag_types || {};

for (const conn of (a.net_stubs || [])) {
  const des = conn.designator;
  const pinKey = String(conn.pin);
  const compPins = pinMap[des];
  const pin = compPins ? (compPins[pinKey] || compPins[pinKey.toUpperCase()]) : null;
  if (!pin) {
    errors.push({ step: 'connect_pin', net: conn.net, ref: des + '.' + pinKey, error: 'PIN_NOT_FOUND', availablePins: compPins ? Object.keys(compPins) : [] });
    continue;
  }
  const vec = sideDelta[pin.side] || [1, 0];
  const stubLen = Number(conn.stub_len || 50);
  const ex = snap10(pin.x + vec[0] * stubLen);
  const ey = snap10(pin.y + vec[1] * stubLen);
  const px = pin.x;
  const py = pin.y;

  // Ensure strictly orthogonal 1-segment stub
  const endX = (vec[0] !== 0) ? ex : px;
  const endY = (vec[1] !== 0) ? ey : py;

  const wireOpts = { ...identity, line: [[px, py], [endX, endY]] };
  const flagType = netFlagTypes[conn.net] || null;
  // Always tag net on wire unless attaching an official POWER/GROUND flag (attaching both is even safer for netlist clarity)
  wireOpts.net = conn.net;

  const wRes = await eda.sch_SourcePrimitiveWire.add(wireOpts).catch(err => ({
    ok: false,
    error: { message: String(err?.message || err) },
  }));
  if (wRes?.ok === true) {
    placedWires.push({ net: conn.net, ref: des + '.' + pinKey, primitiveId: wRes.value?.primitiveId || null, from: [px, py], to: [endX, endY] });
  } else {
    errors.push({ step: 'add_wire', net: conn.net, ref: des + '.' + pinKey, error: wRes?.error || wRes });
  }

  // Attach official POWER / GROUND NetFlag at stub tip when applicable
  if (flagType && typeof eda.sch_SourcePrimitiveComponent?.addNetFlag === 'function') {
    let flagX = endX;
    let flagY = endY;
    let flagRot = 0;
    if (flagType === 'GROUND') {
      // Default GROUND points down (pin at top). If stub went up, add small horizontal elbow or rotate 180.
      if (pin.side === 'top') flagRot = 180;
    } else if (flagType === 'POWER') {
      // Default POWER points up (pin at bottom). If stub went down, rotate 180.
      if (pin.side === 'bottom') flagRot = 180;
    }
    const fRes = await eda.sch_SourcePrimitiveComponent.addNetFlag({
      ...identity,
      netFlagType: flagType,
      net: conn.net,
      x: flagX,
      y: flagY,
      rotation: flagRot,
    }).catch(err => ({ ok: false, error: { message: String(err?.message || err) } }));
    if (fRes?.ok === true) {
      placedFlags.push({ net: conn.net, type: flagType, x: flagX, y: flagY, primitiveId: fRes.value?.primitiveId || null });
    }
  }
}

// 4. Optional title block update
if (a.title_block && typeof eda.dmt_Schematic?.modifySchematicPageTitleBlock === 'function') {
  await eda.dmt_Schematic.modifySchematicPageTitleBlock(a.page_uuid, a.title_block).catch(() => false);
}

// 5. Wait for canvas consistency, save & wait for disk persistence, then read authoritative netlist & DRC
await delay(1000);
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 15000 }).catch(() => ({ ok: false }));
const saved = await eda.sch_Document.save().catch(() => false);
const persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: identity.projectId, timeoutMs: 15000 }).catch(() => null);
await eda.dmt_EditorControl.zoomToAllPrimitives().catch(() => false);

const netlistRaw = await eda.sch_Netlist.getNetlist('JLCEDA').catch(() => null);
const overlaps = typeof eda.sch_Document?.checkComponentOverlaps === 'function'
  ? await eda.sch_Document.checkComponentOverlaps().catch(() => null)
  : null;
const drc = await eda.sch_Drc.check(true, false, true).catch(() => null);

return {
  identity,
  placedComponents,
  placedWiresCount: placedWires.length,
  placedFlagsCount: placedFlags.length,
  placedFrames,
  errors,
  consistent,
  saved,
  persist,
  overlaps,
  drc,
  netlistRaw,
};
"""

JS_SCH_INSPECT = """
const a = __CLI__.args;
const identity = a.identity;
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 12000 }).catch(() => null);
const ids = await eda.sch_PrimitiveComponent.getAllPrimitiveId().catch(() => []);
const components = [];
for (const pid of (Array.isArray(ids) ? ids : [])) {
  const res = await eda.sch_SourcePrimitiveComponent.get({ ...identity, primitiveId: pid }).catch(() => null);
  if (res?.ok === true && res.value) {
    const pinsRes = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: pid }).catch(() => null);
    components.push({
      primitiveId: pid,
      designator: res.value.designator || res.value.properties?.Designator || null,
      name: res.value.name || res.value.properties?.Name || null,
      value: res.value.properties?.Value || null,
      x: res.value.x,
      y: res.value.y,
      rotation: res.value.rotation,
      properties: res.value.properties || {},
      pins: (pinsRes?.ok === true && Array.isArray(pinsRes.value))
        ? pinsRes.value.map(p => ({ number: String(p.number ?? p.pinNumber ?? ''), name: String(p.name ?? p.pinName ?? ''), x: p.x, y: p.y, side: p.side }))
        : [],
    });
  }
}
const netlistRaw = await eda.sch_Netlist.getNetlist('JLCEDA').catch(() => null);
return { identity, componentCount: components.length, components, netlistRaw };
"""

JS_SCH_EDIT = """
const a = __CLI__.args;
const identity = a.identity;
const results = [];
for (const op of (a.operations || [])) {
  const act = op.action;
  if (act === 'update_properties') {
    const got = await eda.sch_SourcePrimitiveComponent.get({ ...identity, primitiveId: op.primitive_id });
    if (got?.ok !== true) { results.push({ action: act, ok: false, error: got?.error || 'NOT_FOUND' }); continue; }
    const reserved = new Set(['Symbol','SymbolName','Symbols','Device','DeviceName','Devices','Footprint','FootprintName','Footprints','Unique ID','Designator','Reuse Block','Group ID','Channel ID','Multi-Part Group']);
    const merged = Object.fromEntries(Object.entries(got.value.properties || {}).filter(([k]) => !reserved.has(k)));
    for (const [k, v] of Object.entries(op.properties || {})) {
      if (!reserved.has(k)) merged[k] = String(v);
    }
    const upd = await eda.sch_SourcePrimitiveComponent.update({ ...identity, primitiveId: op.primitive_id, properties: merged });
    results.push({ action: act, ok: upd?.ok === true, value: upd?.value || null, error: upd?.error || null });
  } else if (act === 'move_component') {
    const upd = await eda.sch_SourcePrimitiveComponent.update({ ...identity, primitiveId: op.primitive_id, x: op.x, y: op.y, ...(op.rotation !== undefined ? { rotation: op.rotation } : {}) });
    results.push({ action: act, ok: upd?.ok === true, value: upd?.value || null, error: upd?.error || null });
  } else if (act === 'delete_component') {
    const rm = await eda.sch_SourcePrimitiveComponent.remove({ ...identity, primitiveId: op.primitive_id });
    results.push({ action: act, ok: rm?.ok === true, error: rm?.error || null });
  } else if (act === 'add_wire') {
    const add = await eda.sch_SourcePrimitiveWire.add({ ...identity, line: op.line, ...(op.net ? { net: op.net } : {}) });
    results.push({ action: act, ok: add?.ok === true, value: add?.value || null, error: add?.error || null });
  } else if (act === 'add_net_flag') {
    const add = await eda.sch_SourcePrimitiveComponent.addNetFlag({ ...identity, netFlagType: op.flag_type || 'POWER', net: op.net, x: op.x, y: op.y, rotation: Number(op.rotation || 0) });
    results.push({ action: act, ok: add?.ok === true, value: add?.value || null, error: add?.error || null });
  } else if (act === 'add_text') {
    const add = await eda.sch_SourcePrimitiveText.add({ ...identity, x: op.x, y: op.y, content: String(op.content || '') });
    results.push({ action: act, ok: add?.ok === true, value: add?.value || null, error: add?.error || null });
  } else {
    results.push({ action: act, ok: false, error: 'UNSUPPORTED_ACTION' });
  }
}
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 12000 }).catch(() => null);
const saved = await eda.sch_Document.save().catch(() => false);
await eda.sch_SourceDocument.waitForPersistReady({ projectId: identity.projectId, timeoutMs: 12000 }).catch(() => null);
return { identity, saved, results };
"""

JS_SCH_AUDIT = """
const a = __CLI__.args;
const identity = a.identity;
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 15000 }).catch(() => null);
const netlistRaw = await eda.sch_Netlist.getNetlist('JLCEDA').catch(() => null);
const drc = await eda.sch_Drc.check(true, false, true).catch(() => null);
const overlaps = typeof eda.sch_Document?.checkComponentOverlaps === 'function'
  ? await eda.sch_Document.checkComponentOverlaps().catch(() => null)
  : null;
return { identity, netlistRaw, drc, overlaps };
"""

JS_SCH_TIDY = """
const a = __CLI__.args;
const identity = a.identity;
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 12000 }).catch(() => null);
const beforeOverlaps = typeof eda.sch_Document?.checkComponentOverlaps === 'function'
  ? await eda.sch_Document.checkComponentOverlaps().catch(() => null)
  : null;
const moved = [];
const overlapList = Array.isArray(beforeOverlaps) ? beforeOverlaps : (Array.isArray(beforeOverlaps?.overlaps) ? beforeOverlaps.overlaps : []);
if (overlapList.length > 0) {
  let offset = 150;
  for (const item of overlapList) {
    const pid = item?.primitiveId || item?.secondPrimitiveId || item?.b?.primitiveId;
    if (!pid) continue;
    const got = await eda.sch_SourcePrimitiveComponent.get({ ...identity, primitiveId: pid }).catch(() => null);
    if (got?.ok === true && got.value) {
      const nx = Math.round((Number(got.value.x) + offset) / 10) * 10;
      const ny = Math.round(Number(got.value.y) / 10) * 10;
      const upd = await eda.sch_SourcePrimitiveComponent.update({ ...identity, primitiveId: pid, x: nx, y: ny }).catch(() => null);
      if (upd?.ok === true) {
        moved.push({ primitiveId: pid, designator: got.value.designator, to: [nx, ny] });
        offset += 150;
      }
    }
  }
}
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 12000 }).catch(() => null);
const saved = await eda.sch_Document.save().catch(() => false);
await eda.sch_Document.zoomToAllPrimitives?.().catch?.(() => false);
await eda.dmt_EditorControl.zoomToAllPrimitives().catch(() => false);
const afterOverlaps = typeof eda.sch_Document?.checkComponentOverlaps === 'function'
  ? await eda.sch_Document.checkComponentOverlaps().catch(() => null)
  : null;
return { identity, saved, moved, beforeOverlaps, afterOverlaps };
"""


def parse_jlceda_netlist(raw: str | dict[str, Any] | None) -> dict[str, Any]:
    """Parse JLCEDA JSON netlist into a clean net -> [designator.pin] map & component inventory."""
    if not raw:
        return {"components": {}, "nets": {}, "single_pin_nets": []}
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except ValueError:
            return {"components": {}, "nets": {}, "single_pin_nets": [], "raw_unparsed": True}
    else:
        data = raw

    components_out: dict[str, dict[str, Any]] = {}
    nets_out: dict[str, list[str]] = {}

    raw_comps = data.get("components") if isinstance(data, dict) else None
    if isinstance(raw_comps, dict):
        for comp_uid, comp in raw_comps.items():
            if not isinstance(comp, dict):
                continue
            props = comp.get("props") or {}
            des = str(props.get("Designator") or comp.get("designator") or comp_uid)
            pin_map = comp.get("pinInfoMap") or {}
            pins_clean: dict[str, str] = {}
            for pnum, pinfo in (pin_map.items() if isinstance(pin_map, dict) else []):
                net = str((pinfo or {}).get("net") or "").strip() if isinstance(pinfo, dict) else ""
                if net:
                    pins_clean[str(pnum)] = net
                    nets_out.setdefault(net, []).append(f"{des}.{pnum}")
            components_out[des] = {
                "unique_id": comp_uid,
                "name": props.get("Name") or props.get("Device") or "",
                "value": props.get("Value") or "",
                "footprint": props.get("Footprint") or "",
                "pins": pins_clean,
            }

    for net_name in list(nets_out.keys()):
        nets_out[net_name] = sorted(set(nets_out[net_name]))
    single_pin_nets = sorted([n for n, refs in nets_out.items() if len(refs) == 1])
    return {
        "components": components_out,
        "nets": nets_out,
        "single_pin_nets": single_pin_nets,
    }


def _classify_net_flag(net_name: str, explicit_rails: dict[str, str] | None = None) -> str | None:
    if explicit_rails and net_name in explicit_rails:
        val = explicit_rails[net_name].upper()
        if val in {"POWER", "GROUND", "ANALOG_GROUND", "PROTECT_GROUND"}:
            return val
    if GROUND_NET_RE.match(net_name):
        return "GROUND"
    if POWER_NET_RE.match(net_name):
        return "POWER"
    return None


def _compute_zoned_layout(
    components: list[dict[str, Any]],
    blocks: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute clean, non-overlapping schematic coordinates arranged left-to-right by functional block."""
    block_order: list[str] = []
    block_titles: dict[str, str] = {}
    for b in (blocks or []):
        bid = str(b.get("id") or b.get("name") or "")
        if bid and bid not in block_order:
            block_order.append(bid)
            block_titles[bid] = str(b.get("title") or bid)

    grouped: dict[str, list[dict[str, Any]]] = {}
    for c in components:
        bid = str(c.get("block") or "main")
        if bid not in block_order:
            block_order.append(bid)
            block_titles.setdefault(bid, bid.replace("_", " ").title())
        grouped.setdefault(bid, []).append(c)

    placed: list[dict[str, Any]] = []
    frames: list[dict[str, Any]] = []

    cursor_x = 180.0
    base_y = 640.0
    cell_w = 210.0
    cell_h = 180.0
    block_gap_x = 90.0

    for bid in block_order:
        items = grouped.get(bid, [])
        if not items:
            continue
        cols = 1 if len(items) <= 3 else 2
        rows = (len(items) + cols - 1) // cols
        min_x = cursor_x
        max_x = cursor_x + (cols - 1) * cell_w
        min_y = base_y - (rows - 1) * cell_h
        max_y = base_y

        for idx, comp in enumerate(items):
            r = idx // cols
            col = idx % cols
            cx = float(comp["x"]) if comp.get("x") is not None else (cursor_x + col * cell_w)
            cy = float(comp["y"]) if comp.get("y") is not None else (base_y - r * cell_h)
            placed.append({**comp, "x": cx, "y": cy})
            min_x = min(min_x, cx)
            max_x = max(max_x, cx)
            min_y = min(min_y, cy)
            max_y = max(max_y, cy)

        if blocks:
            frames.append({
                "id": bid,
                "title": block_titles.get(bid, bid),
                "x": max(40.0, min_x - 95.0),
                "y": max(60.0, min_y - 80.0),
                "width": (max_x - min_x) + 190.0,
                "height": (max_y - min_y) + 170.0,
            })

        cursor_x = max_x + cell_w + block_gap_x

    return placed, frames


async def _resolve_identity(
    bridge: EasyEdaBridge,
    *,
    page_uuid: str | None = None,
    page_name: str | None = None,
    activate: bool = True,
    session_id: str | None = None,
) -> dict[str, Any]:
    ident = await bridge.invoke(
        JS_RESOLVE_SCH_IDENTITY,
        {"page_uuid": page_uuid or bridge.ctx.page_uuid, "page_name": page_name, "activate": activate},
        session_id=session_id,
        timeout=20.0,
    )
    if not isinstance(ident, dict) or not ident.get("projectId"):
        raise BridgeError("NO_SCHEMATIC_PAGE", "Could not resolve active schematic page identity.")
    bridge.ctx.project_uuid = ident["projectId"]
    bridge.ctx.schematic_uuid = ident["schematicUuid"]
    bridge.ctx.schematic_name = ident["schematicName"]
    bridge.ctx.page_uuid = ident["pageUuid"]
    bridge.ctx.page_name = ident["pageName"]
    return ident


async def build_circuit(
    bridge: EasyEdaBridge,
    *,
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
    """Declaratively compile a full circuit spec onto the schematic page with LCSC resolution, zoned layout, wiring & netlist verification."""
    if not components:
        raise BridgeError("INVALID_ARGUMENT", "components list must not be empty.")
    identity = await _resolve_identity(bridge, page_uuid=page_uuid, page_name=page_name, activate=True, session_id=session_id)

    # 1. Batch-resolve any component missing explicit (library_uuid, device_name)
    to_resolve: list[dict[str, Any]] = []
    for idx, comp in enumerate(components):
        if not comp.get("device_name") or not comp.get("library_uuid"):
            key = str(comp.get("designator") or f"comp_{idx + 1}")
            to_resolve.append({
                "key": key,
                "lcsc_id": comp.get("lcsc_id"),
                "query": comp.get("query") or comp.get("value") or comp.get("name"),
                "footprint": comp.get("footprint"),
                "limit": 5,
            })

    resolved_map: dict[str, dict[str, Any]] = {}
    if to_resolve:
        lib_res = await resolve_parts(bridge, to_resolve, include_pins=False, session_id=session_id)
        for item in lib_res.get("results") or []:
            if item.get("recommended"):
                resolved_map[item["key"]] = item["recommended"]

    sys_lib = await bridge.get_system_library_uuid(session_id=session_id)

    prepared_components: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    for idx, comp in enumerate(components):
        des = str(comp.get("designator") or f"U{idx + 1}")
        rec = resolved_map.get(des) or resolved_map.get(f"comp_{idx + 1}")
        dev_name = comp.get("device_name") or (rec.get("name") if rec else None)
        lib_uuid = comp.get("library_uuid") or (rec.get("libraryUuid") if rec else None) or sys_lib
        supplier_id = comp.get("lcsc_id") or (rec.get("supplierId") if rec else None)
        if not dev_name:
            unresolved.append({"designator": des, "query": comp.get("query"), "lcsc_id": comp.get("lcsc_id")})
            continue
        props = {
            k: str(v)
            for k, v in (comp.get("properties") or {}).items()
            if k not in RESERVED_SCH_PROPS and v is not None
        }
        if comp.get("value") is not None and "Value" not in props:
            props["Value"] = str(comp["value"])
        prepared_components.append({
            "designator": des,
            "deviceName": dev_name,
            "libraryUuid": lib_uuid,
            "supplierId": supplier_id,
            "block": comp.get("block") or "main",
            "x": comp.get("x"),
            "y": comp.get("y"),
            "rotation": comp.get("rotation", 0),
            "mirror": comp.get("mirror", False),
            "properties": props,
        })

    if unresolved:
        return {
            "ok": False,
            "error": {
                "code": "PARTS_UNRESOLVED",
                "message": f"Failed to resolve {len(unresolved)} part(s) from EasyEDA/LCSC library.",
                "unresolved": unresolved,
                "recovery_hint": "Call easyeda_lib_resolve_parts with explicit LCSC IDs (e.g. C29781) or broader search terms, then retry easyeda_sch_build_circuit.",
            },
        }

    laid_out, frames = _compute_zoned_layout(prepared_components, blocks)

    # 2. Expand declarative nets into pin stub commands + Power/Ground NetFlag classification
    net_stubs: list[dict[str, Any]] = []
    net_flag_types: dict[str, str] = {}
    for net_name, endpoints in (nets or {}).items():
        clean_net = str(net_name).strip()
        if not clean_net:
            continue
        flag_type = _classify_net_flag(clean_net, power_rails)
        if flag_type:
            net_flag_types[clean_net] = flag_type
        for ep in endpoints:
            if "." not in str(ep):
                continue
            des, pin = str(ep).split(".", 1)
            net_stubs.append({
                "net": clean_net,
                "designator": des.strip(),
                "pin": pin.strip(),
                "stub_len": 30,
            })

    batch_res = await bridge.invoke(
        JS_BUILD_CIRCUIT_BATCH,
        {
            "identity": {
                "projectId": identity["projectId"],
                "schematicName": identity["schematicName"],
                "pageName": identity["pageName"],
            },
            "page_uuid": identity["pageUuid"],
            "clear_existing": clear_existing,
            "frames": frames,
            "components": laid_out,
            "net_stubs": net_stubs,
            "net_flag_types": net_flag_types,
            "title_block": title_block,
        },
        session_id=session_id,
        timeout=90.0,
    )

    # 3. Verify authoritative netlist connectivity against requested nets
    parsed_nl = parse_jlceda_netlist(batch_res.get("netlistRaw") if isinstance(batch_res, dict) else None)
    if parsed_nl["nets"]:
        bridge.ctx.last_sch_nets = sorted(parsed_nl["nets"].keys())
    actual_nets_upper = {k.upper(): set(v) for k, v in parsed_nl["nets"].items()}
    missing_connections: list[dict[str, Any]] = []
    for net_name, endpoints in (nets or {}).items():
        actual_set = actual_nets_upper.get(net_name.strip().upper(), set())
        for ep in endpoints:
            if ep not in actual_set:
                missing_connections.append({"net": net_name, "expected_pin": ep})

    drc_summary = _summarize_sch_drc(batch_res.get("drc") if isinstance(batch_res, dict) else None)
    errors = (batch_res.get("errors") or []) if isinstance(batch_res, dict) else []

    return {
        "ok": len(errors) == 0,
        "identity": identity,
        "placed_components": batch_res.get("placedComponents", []) if isinstance(batch_res, dict) else [],
        "placed_wires_count": batch_res.get("placedWiresCount", 0) if isinstance(batch_res, dict) else 0,
        "placed_flags_count": batch_res.get("placedFlagsCount", 0) if isinstance(batch_res, dict) else 0,
        "saved": bool(batch_res.get("saved")) if isinstance(batch_res, dict) else False,
        "errors": errors,
        "verification": {
            "authoritative_net_count": len(parsed_nl["nets"]),
            "single_pin_nets": parsed_nl["single_pin_nets"],
            "missing_connections": missing_connections,
            "netlist_parity_ok": len(missing_connections) == 0,
            "erc": drc_summary,
            "overlaps": batch_res.get("overlaps") if isinstance(batch_res, dict) else None,
        },
    }


def _summarize_sch_drc(raw_drc: Any) -> dict[str, Any]:
    if not isinstance(raw_drc, list):
        return {"available": False, "fatal_count": 0, "error_count": 0, "warning_count": 0, "items": []}
    fatals, errs, warns = [], [], []
    for item in raw_drc:
        if isinstance(item, dict):
            typ = str(item.get("type") or "").lower()
            if "fatal" in typ:
                fatals.append(item)
            elif "err" in typ:
                errs.append(item)
            else:
                warns.append(item)
        else:
            warns.append({"message": str(item)})
    return {
        "available": True,
        "passed_no_errors": (len(fatals) + len(errs)) == 0,
        "fatal_count": len(fatals),
        "error_count": len(errs),
        "warning_count": len(warns),
        "errors": (fatals + errs)[:50],
        "warnings": warns[:30],
    }


async def inspect_schematic(
    bridge: EasyEdaBridge,
    *,
    page_uuid: str | None = None,
    page_name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Read placed components, real pin coordinates, and authoritative netlist of the schematic page."""
    identity = await _resolve_identity(bridge, page_uuid=page_uuid, page_name=page_name, activate=True, session_id=session_id)
    res = await bridge.invoke(
        JS_SCH_INSPECT,
        {"identity": {"projectId": identity["projectId"], "schematicName": identity["schematicName"], "pageName": identity["pageName"]}},
        session_id=session_id,
        timeout=30.0,
    )
    parsed = parse_jlceda_netlist(res.get("netlistRaw") if isinstance(res, dict) else None)
    return {
        "ok": True,
        "identity": identity,
        "component_count": res.get("componentCount", 0) if isinstance(res, dict) else 0,
        "components": res.get("components", []) if isinstance(res, dict) else [],
        "netlist": parsed,
    }


async def edit_schematic(
    bridge: EasyEdaBridge,
    *,
    operations: list[dict[str, Any]],
    page_uuid: str | None = None,
    page_name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Apply incremental schematic edits (properties, move, delete, wires, net flags, notes) and save."""
    if not operations:
        raise BridgeError("INVALID_ARGUMENT", "operations list must not be empty.")
    identity = await _resolve_identity(bridge, page_uuid=page_uuid, page_name=page_name, activate=True, session_id=session_id)
    res = await bridge.invoke(
        JS_SCH_EDIT,
        {
            "identity": {"projectId": identity["projectId"], "schematicName": identity["schematicName"], "pageName": identity["pageName"]},
            "operations": operations,
        },
        session_id=session_id,
        timeout=45.0,
    )
    return {"ok": True, **res} if isinstance(res, dict) else {"ok": True, "result": res}


async def audit_schematic(
    bridge: EasyEdaBridge,
    *,
    page_uuid: str | None = None,
    page_name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Run authoritative schematic netlist analysis, ERC violation audit, and overlap check."""
    identity = await _resolve_identity(bridge, page_uuid=page_uuid, page_name=page_name, activate=True, session_id=session_id)
    res = await bridge.invoke(
        JS_SCH_AUDIT,
        {"identity": {"projectId": identity["projectId"], "schematicName": identity["schematicName"], "pageName": identity["pageName"]}},
        session_id=session_id,
        timeout=30.0,
    )
    parsed = parse_jlceda_netlist(res.get("netlistRaw") if isinstance(res, dict) else None)
    erc = _summarize_sch_drc(res.get("drc") if isinstance(res, dict) else None)
    return {
        "ok": True,
        "identity": identity,
        "component_count": len(parsed["components"]),
        "net_count": len(parsed["nets"]),
        "single_pin_nets": parsed["single_pin_nets"],
        "nets": parsed["nets"],
        "erc": erc,
        "overlaps": res.get("overlaps") if isinstance(res, dict) else None,
    }


async def tidy_schematic(
    bridge: EasyEdaBridge,
    *,
    page_uuid: str | None = None,
    page_name: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Detect and resolve overlapping schematic components automatically, then zoom to fit."""
    identity = await _resolve_identity(bridge, page_uuid=page_uuid, page_name=page_name, activate=True, session_id=session_id)
    res = await bridge.invoke(
        JS_SCH_TIDY,
        {"identity": {"projectId": identity["projectId"], "schematicName": identity["schematicName"], "pageName": identity["pageName"]}},
        session_id=session_id,
        timeout=30.0,
    )
    return {"ok": True, **res} if isinstance(res, dict) else {"ok": True, "result": res}
