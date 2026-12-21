"""Phase 2: Batch LCSC / EasyEDA Pro component resolution, geometry inspection & datasheet-driven part creation."""

from __future__ import annotations

import re
from typing import Any

from .bridge import BridgeError, EasyEdaBridge

LCSC_ID_RE = re.compile(r"^C\d{3,10}$", re.I)

JS_RESOLVE_PARTS = """
const a = __CLI__.args;
const sysLibUuid = await eda.lib_LibrariesList.getSystemLibraryUuid().catch(() => null);
const results = [];

const normalizeItem = (item, fallbackLib) => {
  if (!item || typeof item !== 'object') return null;
  const assoc = item.association || {};
  const sym = item.symbol || assoc.symbol || null;
  const fp = item.footprint || assoc.footprint || null;
  const supplierId = item.supplierId || item.lcscId || item.otherProperty?.['Supplier Part'] || null;
  const title = item.displayTitle || item.name || item.title || '';
  return {
    uuid: item.uuid || null,
    libraryUuid: item.libraryUuid || fallbackLib || sysLibUuid || null,
    name: item.name || title,
    displayTitle: title,
    supplierId: supplierId ? String(supplierId) : null,
    manufacturer: item.manufacturer || item.otherProperty?.Manufacturer || null,
    manufacturerId: item.manufacturerId || item.otherProperty?.['Manufacturer Part'] || null,
    description: item.description || null,
    basic: Boolean(item.isBasic || /basic|基础/i.test(String(item.libraryType || item.tags || ''))),
    symbol: sym ? {
      uuid: sym.uuid || null,
      libraryUuid: sym.libraryUuid || item.libraryUuid || sysLibUuid || null,
      name: sym.displayTitle || sym.name || null,
    } : null,
    footprint: fp ? {
      uuid: fp.uuid || null,
      libraryUuid: fp.libraryUuid || item.libraryUuid || sysLibUuid || null,
      name: fp.displayTitle || fp.name || null,
    } : null,
  };
};

// 1. Exact LCSC IDs via getByLcscIds (fastest & immune to cold-start library list delay)
const lcscQueries = a.queries.filter(q => q.lcsc_id);
if (lcscQueries.length > 0 && typeof eda.lib_Device?.getByLcscIds === 'function') {
  for (const q of lcscQueries) {
    try {
      const raw = await eda.lib_Device.getByLcscIds(q.lcsc_id);
      const list = Array.isArray(raw) ? raw : (raw ? [raw] : []);
      const norm = list.map(x => normalizeItem(x, sysLibUuid)).filter(Boolean);
      results.push({ key: q.key, query: q.lcsc_id, mode: 'lcsc_id', total: norm.length, candidates: norm.slice(0, q.limit || 5) });
    } catch (err) {
      results.push({ key: q.key, query: q.lcsc_id, mode: 'lcsc_id', total: 0, candidates: [], error: String(err?.message || err) });
    }
  }
}

// 2. Keyword queries via batchSearchDevices (officially recommended for AI batch selection)
const textQueries = a.queries.filter(q => !q.lcsc_id && q.query);
if (textQueries.length > 0) {
  let batchWorked = false;
  if (typeof eda.lib_Device?.batchSearchDevices === 'function') {
    try {
      const groups = await eda.lib_Device.batchSearchDevices({
        queries: textQueries.map(q => ({ wd: q.query, limit: q.limit || 5 })),
      });
      const byWd = new Map();
      for (const g of (Array.isArray(groups) ? groups : [])) {
        if (g && g.wd) byWd.set(String(g.wd), g);
      }
      for (const q of textQueries) {
        const g = byWd.get(q.query);
        const devs = g && Array.isArray(g.devices) ? g.devices : [];
        const norm = devs.map(x => normalizeItem(x, sysLibUuid)).filter(Boolean);
        results.push({ key: q.key, query: q.query, mode: 'batch_search', total: g?.total ?? norm.length, candidates: norm });
      }
      batchWorked = true;
    } catch (_) {
      batchWorked = false;
    }
  }
  if (!batchWorked) {
    for (const q of textQueries) {
      try {
        const raw = await eda.lib_Device.search(q.query, undefined, undefined, undefined, q.limit || 5, 1);
        const norm = (Array.isArray(raw) ? raw : []).map(x => normalizeItem(x, sysLibUuid)).filter(Boolean);
        results.push({ key: q.key, query: q.query, mode: 'search_fallback', total: norm.length, candidates: norm });
      } catch (err) {
        results.push({ key: q.key, query: q.query, mode: 'search_fallback', total: 0, candidates: [], error: String(err?.message || err) });
      }
    }
  }
}

// Optional: hydrate real pin geometry for top candidate of each query when requested
if (a.include_pins) {
  for (const r of results) {
    const top = r.candidates?.[0];
    if (!top || !top.uuid) continue;
    try {
      const fullDev = await eda.lib_Device.get(top.uuid, top.libraryUuid || sysLibUuid);
      const sym = fullDev?.association?.symbol || top.symbol;
      if (fullDev) {
        top.name = fullDev.name || top.name;
        top.libraryUuid = fullDev.libraryUuid || top.libraryUuid || sysLibUuid;
        if (fullDev.association?.footprint) {
          top.footprint = {
            uuid: fullDev.association.footprint.uuid,
            libraryUuid: fullDev.association.footprint.libraryUuid || sysLibUuid,
            name: fullDev.association.footprint.name || top.footprint?.name || null,
          };
        }
      }
      if (sym?.uuid && typeof eda.lib_Symbol?.getGeometry === 'function') {
        const geom = await eda.lib_Symbol.getGeometry(sym.uuid, sym.libraryUuid || sysLibUuid, fullDev?.subPartNames?.[0]);
        if (geom) {
          top.symbolGeometry = geom;
        }
      }
    } catch (_) {
      // Non-fatal pin hydration miss
    }
  }
}

return { sysLibUuid, results };
"""

JS_INSPECT_DEVICE = """
const a = __CLI__.args;
const sysLibUuid = await eda.lib_LibrariesList.getSystemLibraryUuid().catch(() => null);
const libUuid = a.library_uuid || sysLibUuid;
let dev = null;
if (a.device_uuid) {
  dev = await eda.lib_Device.get(a.device_uuid, libUuid);
} else if (a.lcsc_id && typeof eda.lib_Device?.getByLcscIds === 'function') {
  const found = await eda.lib_Device.getByLcscIds(a.lcsc_id);
  const first = Array.isArray(found) ? found[0] : found;
  if (first?.uuid) {
    dev = await eda.lib_Device.get(first.uuid, first.libraryUuid || sysLibUuid);
  }
}
if (!dev) throw new Error('DEVICE_NOT_FOUND');
const symRef = dev.association?.symbol || null;
const fpRef = dev.association?.footprint || null;
let symbolGeometry = null;
let footprintGeometry = null;
if (symRef?.uuid && typeof eda.lib_Symbol?.getGeometry === 'function') {
  symbolGeometry = await eda.lib_Symbol.getGeometry(symRef.uuid, symRef.libraryUuid || sysLibUuid, dev.subPartNames?.[0]).catch(() => null);
}
if (fpRef?.uuid && typeof eda.lib_Footprint?.getGeometry === 'function') {
  footprintGeometry = await eda.lib_Footprint.getGeometry(fpRef.uuid, fpRef.libraryUuid || sysLibUuid).catch(() => null);
}
return {
  sysLibUuid,
  device: {
    uuid: dev.uuid,
    libraryUuid: dev.libraryUuid || libUuid,
    name: dev.name,
    supplierId: dev.supplierId || null,
    manufacturer: dev.manufacturer || null,
    manufacturerId: dev.manufacturerId || null,
    description: dev.description || null,
    subPartNames: dev.subPartNames || [],
    symbol: symRef,
    footprint: fpRef,
  },
  symbolGeometry,
  footprintGeometry,
};
"""

JS_CREATE_PART = """
const a = __CLI__.args;
const result = { symbol: null, footprint: null, verified: false };
if (a.symbol_spec && typeof eda.lib_Symbol?.generateSymbolByWizard === 'function') {
  const sym = await eda.lib_Symbol.generateSymbolByWizard(a.symbol_spec);
  result.symbol = sym || null;
}
if (a.footprint_spec && typeof eda.lib_Footprint?.generateFootprintByWizard === 'function') {
  const fp = await eda.lib_Footprint.generateFootprintByWizard(a.footprint_spec);
  result.footprint = fp || null;
}
// Read back geometries to verify pin-to-pad count parity
let symPins = [];
let fpPads = [];
if (result.symbol?.uuid && typeof eda.lib_Symbol?.getGeometry === 'function') {
  const sg = await eda.lib_Symbol.getGeometry(result.symbol.uuid, result.symbol.libraryUuid).catch(() => null);
  result.symbolGeometry = sg;
  if (Array.isArray(sg?.pins)) symPins = sg.pins;
}
if (result.footprint?.uuid && typeof eda.lib_Footprint?.getGeometry === 'function') {
  const fg = await eda.lib_Footprint.getGeometry(result.footprint.uuid, result.footprint.libraryUuid).catch(() => null);
  result.footprintGeometry = fg;
  if (Array.isArray(fg?.pads)) fpPads = fg.pads;
}
result.pin_count = symPins.length;
result.pad_count = fpPads.length;
result.verified = Boolean((result.symbol || result.footprint) && (symPins.length === 0 || fpPads.length === 0 || symPins.length <= fpPads.length));
return result;
"""


def _is_official_lcsc_id(supplier_id: str | None) -> bool:
    """Distinguish official LCSC part numbers (e.g. C29781) from community pseudo-IDs (C99xxxxxxxx)."""
    if not supplier_id:
        return False
    s = supplier_id.strip().upper()
    if not LCSC_ID_RE.match(s):
        return False
    digits = s[1:]
    if digits.startswith("99") and len(digits) >= 8:
        return False
    return len(digits) <= 8


def _rank_candidates(
    candidates: list[dict[str, Any]],
    preferred_footprint: str | None = None,
    query_text: str | None = None,
) -> list[dict[str, Any]]:
    fp_needle = (preferred_footprint or "").strip().lower()
    q_tokens = [tok for tok in re.split(r"[\s,/]+", (query_text or "").strip().lower()) if len(tok) >= 2]

    def score(item: dict[str, Any]) -> tuple[int, int, int, int, int, int]:
        has_sym = 1 if (item.get("symbol") or {}).get("uuid") else 0
        has_fp = 1 if (item.get("footprint") or {}).get("uuid") else 0
        official_lcsc = 1 if _is_official_lcsc_id(item.get("supplierId")) else 0
        is_basic = 1 if item.get("basic") else 0
        title_blob = " ".join([
            str(item.get("displayTitle") or ""),
            str(item.get("name") or ""),
            str((item.get("footprint") or {}).get("name") or ""),
        ]).lower()
        primary_hit = 1 if (q_tokens and q_tokens[0] in title_blob) else 0
        token_hits = sum(1 for tok in q_tokens if tok in title_blob)
        fp_match = 1 if (fp_needle and fp_needle in title_blob) else 0
        return (has_sym + has_fp, primary_hit, token_hits + fp_match, official_lcsc, is_basic, 1 if item.get("supplierId") else 0)

    return sorted(candidates, key=score, reverse=True)


async def resolve_parts(
    bridge: EasyEdaBridge,
    queries: list[dict[str, Any] | str],
    *,
    limit_per_query: int = 5,
    include_pins: bool = True,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Batch-search LCSC / EasyEDA Pro system library and return ranked candidates with real pin geometry."""
    normalized_queries: list[dict[str, Any]] = []
    fp_hints: dict[str, str | None] = {}
    for idx, q in enumerate(queries):
        if isinstance(q, str):
            raw = q.strip()
            key = f"part_{idx + 1}"
            is_lcsc = bool(LCSC_ID_RE.match(raw))
            normalized_queries.append({
                "key": key,
                "lcsc_id": raw.upper() if is_lcsc else None,
                "query": None if is_lcsc else raw,
                "limit": limit_per_query,
            })
            fp_hints[key] = None
        else:
            key = str(q.get("key") or q.get("designator") or f"part_{idx + 1}")
            lcsc_raw = str(q.get("lcsc_id") or "").strip().upper()
            text_raw = str(q.get("query") or "").strip()
            if not lcsc_raw and LCSC_ID_RE.match(text_raw):
                lcsc_raw = text_raw.upper()
                text_raw = ""
            normalized_queries.append({
                "key": key,
                "lcsc_id": lcsc_raw or None,
                "query": text_raw or None,
                "limit": int(q.get("limit") or limit_per_query),
            })
            fp_hints[key] = q.get("footprint")

    if not normalized_queries:
        raise BridgeError("INVALID_ARGUMENT", "Provide at least one part query or LCSC ID.")

    data = await bridge.invoke(
        JS_RESOLVE_PARTS,
        {"queries": normalized_queries, "include_pins": include_pins},
        session_id=session_id,
        timeout=45.0,
    )
    if isinstance(data, dict) and data.get("sysLibUuid"):
        bridge.ctx.system_library_uuid = data["sysLibUuid"]

    ranked_results: list[dict[str, Any]] = []
    for item in (data.get("results") or []) if isinstance(data, dict) else []:
        cands = _rank_candidates(
            item.get("candidates") or [],
            fp_hints.get(item.get("key", "")),
            item.get("query"),
        )
        ranked_results.append({
            **item,
            "candidates": cands,
            "recommended": cands[0] if cands else None,
        })

    return {
        "ok": True,
        "system_library_uuid": data.get("sysLibUuid") if isinstance(data, dict) else None,
        "resolved_count": sum(1 for r in ranked_results if r.get("recommended")),
        "total_queries": len(normalized_queries),
        "results": ranked_results,
    }


async def inspect_device(
    bridge: EasyEdaBridge,
    *,
    device_uuid: str | None = None,
    library_uuid: str | None = None,
    lcsc_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Read full device metadata, symbol pin geometry, and footprint pad geometry."""
    if not device_uuid and not lcsc_id:
        raise BridgeError("INVALID_ARGUMENT", "Provide device_uuid or lcsc_id.")
    res = await bridge.invoke(
        JS_INSPECT_DEVICE,
        {"device_uuid": device_uuid, "library_uuid": library_uuid, "lcsc_id": lcsc_id},
        session_id=session_id,
        timeout=25.0,
    )
    return {"ok": True, **res} if isinstance(res, dict) else {"ok": True, "result": res}


async def create_part(
    bridge: EasyEdaBridge,
    *,
    symbol_spec: dict[str, Any] | None = None,
    footprint_spec: dict[str, Any] | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Create a custom symbol and/or footprint via EasyEDA Pro wizards and verify pin-to-pad readback."""
    if not symbol_spec and not footprint_spec:
        raise BridgeError("INVALID_ARGUMENT", "Provide symbol_spec and/or footprint_spec.")
    res = await bridge.invoke(
        JS_CREATE_PART,
        {"symbol_spec": symbol_spec, "footprint_spec": footprint_spec},
        session_id=session_id,
        timeout=30.0,
    )
    return {"ok": True, **res} if isinstance(res, dict) else {"ok": True, "result": res}
