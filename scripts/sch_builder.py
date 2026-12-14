#!/usr/bin/env python3
"""Fast Zero-JS Schematic Builder for JLCEDA Pro (2-Command Complete Schematic Compiler).

Compresses 20-30 slow LLM trial-and-error rounds into 2 deterministic CLI calls (< 20s):
  1. `place`: batch-lookup LCSC C-numbers, upgrade A3/A4 red frame, place all components, dump live pin coords.
  2. `wire`:  compile 100% orthogonal copper wires (including ALL power/GND wires), standard Power/GND net flags,
              fixed-length cross-zone labels (25 units), safe NC pins, solid-line zone boxes (lineType=0),
              notes, title block (showValue=false), save & run native ERC.

Built-in pre-flight guards prevent classic AI bugs (PNP C2150 in Q*, 5V/3.3V short, overlapping zones, dashed boxes).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from eda_bridge import invoke_js_body

A3_SHEET_UUID = "0c5d0e47f9f04f14b0906112873b8a58"
PNP_BLACKLIST = {"C2150", "SS8550", "S8550", "MMBT8550", "2N3906", "MMBT3906"}
RAIL_5V_NAMES = {"VBUS", "VBUS_5V", "+5V", "5V"}
RAIL_3V3_NAMES = {"+3V3", "3V3", "+3.3V", "3.3V"}


def validate_sch_blueprint(bp: Dict[str, Any]) -> List[str]:
    """Pre-flight validation before emitting any JLCEDA JS."""
    errors: List[str] = []
    comps = bp.get("components", [])
    if not comps:
        errors.append("Blueprint has zero components.")

    # 1. Block PNP C2150 on Q* transistors and community pseudo-IDs (C99xxxxxxx)
    for c in comps:
        ref = str(c.get("ref", "")).upper()
        lcsc = str(c.get("lcsc", "")).strip().upper()
        if ref.startswith("Q") and lcsc in PNP_BLACKLIST:
            errors.append(
                f"Component {ref} uses PNP '{lcsc}'; ESP32 auto-download requires NPN SS8050 (LCSC C2149)."
            )
        if lcsc.startswith("C99") and len(lcsc) >= 9 and lcsc[1:].isdigit():
            errors.append(
                f"Component {ref} uses community pseudo-ID '{lcsc}'; use official JLCEDA System Library (`eda_bridge.py search-parts` with uid='lcsc')!"
            )

    # 2. Block 5V vs 3.3V short in power_rails
    rail_pins_5v = set()
    rail_pins_3v3 = set()
    for pr in bp.get("power_rails", []):
        net = str(pr.get("net", "")).strip().upper()
        if not net:
            errors.append("A power_rails entry is missing explicit 'net' name (e.g. 'VBUS_5V' or '+3V3').")
            continue
        pins = {(str(p[0]).upper(), str(p[1]).upper()) for p in pr.get("pins", []) if len(p) >= 2}
        if net in RAIL_5V_NAMES:
            rail_pins_5v |= pins
        elif net in RAIL_3V3_NAMES:
            rail_pins_3v3 |= pins
            for ref, pname in pins:
                if ref.startswith("USB") and "VBUS" in pname:
                    errors.append(f"CRITICAL POWER SHORT: {ref}.{pname} assigned to 3.3V rail '{net}'! Must use 'VBUS_5V'.")
    overlap_rails = rail_pins_5v & rail_pins_3v3
    if overlap_rails:
        errors.append(f"CRITICAL POWER SHORT: pins {sorted(overlap_rails)} appear on both 5V and 3.3V rails!")

    # 3. Block overlapping functional zone boxes before drawing (allow deferred `{title, refs}` zones for `draw-zones`!)
    zones = bp.get("zones", [])
    rects = []
    for z in zones:
        if not all(k in z and z[k] is not None for k in ("x", "y", "w", "h")):
            continue
        x, y, w, h = float(z["x"]), float(z["y"]), float(z["w"]), float(z["h"])
        rects.append((x, y - h, x + w, y))
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            a, b = rects[i], rects[j]
            if not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]):
                errors.append(f"Functional zone boxes #{i + 1} and #{j + 1} overlap; keep >= 20-unit corridor between zones.")

    return errors


def shorten_sch_display_name(raw_name: str, ref: str = "", explicit_value: str = "") -> str:
    """Shorten verbose LCSC library part names (e.g. 'S9015(RANGE:300-450)', 'S2B-PH-SM4-TB(LF)(SN)')
    into clean schematic display labels <= 14 chars while leaving BOM Manufacturer Part untouched."""
    ev = str(explicit_value or "").strip()
    if ev:
        return ev[:16]
    s = str(raw_name or "").strip()
    if not s:
        return ""
    if len(s) <= 14 and "(RANGE:" not in s.upper() and "(LF)" not in s.upper():
        return s
    # Strip trailing parenthetical qualifiers like (RANGE:300-450), (LF)(SN), (RoHS)
    cleaned = re.sub(r"\([^)]*\)", "", s).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -_/")
    # Trim verbose JST / connector / LED suffixes
    if cleaned.upper().startswith("S2B-PH") or "PH-2" in cleaned.upper():
        return "PH2.0-2P"
    if re.match(r"^(S8050|S8550|S9012|S9013|S9014|S9015|SS8050|SS8550|AO3400A?|2N7002|MMBT3904|MMBT3906)\b", cleaned, re.I):
        return cleaned.split()[0]
    if "/" in cleaned and len(cleaned) > 14:
        first_tok = cleaned.split("/")[0].strip()
        if ref.upper().startswith("LED"):
            return f"LED-{first_tok}"[:14] if len(first_tok) <= 8 else "LED-0603"
        cleaned = first_tok
    if len(cleaned) > 14:
        parts = cleaned.split("-")
        if len(parts) >= 3 and len("-".join(parts[:2])) <= 14 and len("-".join(parts[:2])) >= 5:
            cleaned = "-".join(parts[:2])
        elif len(parts) >= 2 and 4 <= len(parts[0]) <= 14:
            cleaned = parts[0]
    return cleaned[:14].rstrip(" -_/")


def build_place_js(
    bp: Dict[str, Any],
    *,
    page_index: int = 1,
    page_name: str = "",
    append: bool = False,
) -> str:
    comps = bp.get("components", [])
    sheet_size = str(bp.get("sheet_size", "A3" if len(comps) >= 10 else "A4")).upper()
    # v1.7.5: Idempotent by default (clear_existing=True unless --append or explicit clear_existing_components=false)
    # Prevents double-stacking 70+ overlapping components when re-placing a page after fixing circuit.json!
    clear_existing = False if append else bool(bp.get("clear_existing_components", True))
    eff_page_idx = max(1, int(page_index or bp.get("page_index", 1)))
    # Strip `/` and `\` from schematic page names: JLCEDA Pro treats `/` as a hierarchical path separator,
    # causing importChanges() to synthesize `UNIQUE*` PCB IDs that permanently trigger DRC `Netlist Error`!
    eff_page_name = re.sub(r"[/\\]+", "_", str(page_name or bp.get("page_name", "")).strip()).strip("_")
    spec_json = json.dumps(
        [
            {
                "ref": str(c["ref"]),
                "lcsc": str(c["lcsc"]),
                "x": float(c["x"]),
                "y": float(c["y"]),
                "rot": int(c.get("rot", 0)),
                "mirror": bool(c.get("mirror", False)),
                "display_name": str(c.get("display_name") or c.get("value") or "").strip(),
            }
            for c in comps
        ],
        ensure_ascii=False,
    )
    return f"""
// Auto-generated by ESP32-Forge scripts/sch_builder.py (place)
const info = await eda.dmt_Project.getCurrentProjectInfo();
let boards = (await eda.dmt_Board.getAllBoardsInfo()) || [];
if (boards.length === 0) {{
  const schUuid = await eda.dmt_Schematic.createSchematic('Schematic1');
  const pcbUuid = await eda.dmt_Pcb.createPcb('PCB1');
  await eda.dmt_Board.createBoard(schUuid, pcbUuid);
  boards = (await eda.dmt_Board.getAllBoardsInfo()) || [];
}}
const board = (info && info.data ? info.data.find(d => d.itemType === 'Board') : null) || boards[0];
const targetPageIdx = {eff_page_idx};
const targetPageName = {json.dumps(eff_page_name, ensure_ascii=False)};
let schPages = (board && board.schematic && Array.isArray(board.schematic.page)) ? board.schematic.page : [];
// Auto-create new schematic sheets when placing onto Page 2, 3, ... (multi-sheet schematics!)
while (schPages.length < targetPageIdx) {{
  const schUuid = (board && board.schematic && board.schematic.uuid) ? board.schematic.uuid : undefined;
  await eda.dmt_Schematic.createSchematicPage(schUuid);
  const refreshed = await eda.dmt_Board.getAllBoardsInfo().catch(() => []);
  const b2 = (refreshed && refreshed[0]) || board;
  schPages = (b2 && b2.schematic && Array.isArray(b2.schematic.page)) ? b2.schematic.page : schPages;
  if (!schPages.length) break;
}}
const pageUuid = schPages[Math.min(targetPageIdx - 1, Math.max(0, schPages.length - 1))].uuid;
if (targetPageName && eda.dmt_Schematic && typeof eda.dmt_Schematic.modifySchematicPageName === 'function') {{
  await eda.dmt_Schematic.modifySchematicPageName(pageUuid, targetPageName).catch(() => {{}});
}}
const _curSchPage = await eda.dmt_Schematic.getCurrentSchematicPageInfo().catch(() => null);
const _curSchDoc = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
const _activeSchUuid = (_curSchPage && _curSchPage.uuid) || (_curSchDoc && _curSchDoc.documentType === 1 ? _curSchDoc.uuid : '');
if (_activeSchUuid !== pageUuid) {{
  const tabSch = await eda.dmt_EditorControl.openDocument(pageUuid);
  await Promise.race([
    eda.dmt_EditorControl.waitForDocumentReady(tabSch).catch(() => {{}}),
    new Promise(r => setTimeout(r, 1500)),
  ]);
  await new Promise(r => setTimeout(r, 250));
}}

const sysLib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const allExisting = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => []);
if ({'true' if sheet_size == 'A3' else 'false'}) {{
  const oldSheets = allExisting.filter(c => {{
    const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
    const des = String(c.getState_Designator ? c.getState_Designator() : '');
    return ct === 'sheet' || ct.includes('sheet') || des.startsWith('Drawing-');
  }});
  const alreadyA3 = oldSheets.some(s => {{
    const txt = [
      s.getState_Designator ? s.getState_Designator() : '',
      s.getState_Name ? s.getState_Name() : '',
      s.getState_Symbol ? s.getState_Symbol() : '',
      s.getState_DeviceUuid ? s.getState_DeviceUuid() : '',
    ].join(' ').toUpperCase();
    return txt.includes('A3') || txt.includes('{A3_SHEET_UUID.upper()}');
  }}) || (allExisting.length > 5 && oldSheets.length === 1);
  if (!alreadyA3) {{
    try {{
      if (oldSheets.length > 0) await eda.sch_PrimitiveComponent.delete(oldSheets.map(s => s.getState_PrimitiveId()));
      await Promise.race([
        eda.sch_PrimitiveComponent.create({{ libraryUuid: sysLib, uuid: '{A3_SHEET_UUID}' }}, 0, 0, undefined, 0, false, false, false),
        new Promise((_, rej) => setTimeout(() => rej(new Error('TIMEOUT(15000ms): A3_SHEET')), 15000)),
      ]);
      await eda.sch_Document.save();
    }} catch (e) {{
      // Non-fatal: keep placing parts instead of stalling the whole invoke
    }}
  }}
}}

const existingByDes = {{}};
const existingNonSheetIds = [];
for (const c of allExisting) {{
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct === 'sheet' || ct.includes('sheet')) continue;
  const pid = c.getState_PrimitiveId ? c.getState_PrimitiveId() : null;
  if (pid) existingNonSheetIds.push(pid);
  if (ct === 'netflag' || ct === 'netport') continue;
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  if (des) existingByDes[des] = c;
}}
if ({'true' if clear_existing else 'false'}) {{
  // Idempotent clean-slate wipe of THIS sheet (all duplicate components, NetFlags, old wires, rectangles, orphan NetLabels)
  for (const api of [eda.sch_PrimitiveWire, eda.sch_PrimitiveRectangle, eda.sch_PrimitiveText]) {{
    try {{
      const items = (await api.getAll().catch(() => [])) || [];
      if (items.length) await api.delete(items.map(i => i.getState_PrimitiveId()));
    }} catch (e) {{}}
  }}
  if (existingNonSheetIds.length) await eda.sch_PrimitiveComponent.delete(existingNonSheetIds).catch(() => {{}});
  for (const k of Object.keys(existingByDes)) delete existingByDes[k];
}}

const withTimeout = (promise, ms, label) => Promise.race([
  Promise.resolve(promise),
  new Promise((_, rej) => setTimeout(() => rej(new Error('TIMEOUT(' + ms + 'ms): ' + label)), ms)),
]);

const spec = {spec_json};
const placed = [];
const errors = [];

// Batch-prefetch ALL unique LCSC IDs in ONE official batchSearchDevices call (10x faster in online mode, zero duplicate lookups!)
const devCache = {{}};
const uniqueLcscs = [...new Set(
  spec.filter(s => !existingByDes[s.ref]).map(s => String(s.lcsc || '').trim()).filter(Boolean)
)];
if (uniqueLcscs.length > 0) {{
  try {{
    const batchGroups = await withTimeout(
      eda.lib_Device.batchSearchDevices({{
        uid: 'lcsc',
        queries: uniqueLcscs.map(lcsc => ({{ wd: lcsc, limit: 20 }})),
      }}),
      25000,
      'batchSearchDevices'
    );
    if (Array.isArray(batchGroups)) {{
      for (let i = 0; i < batchGroups.length; i++) {{
        const g = batchGroups[i] || {{}};
        const key = String(g.wd || uniqueLcscs[i] || '').trim();
        const devs = Array.isArray(g.devices) ? g.devices : [];
        const exact = devs.find(d => d && d.symbol && d.footprint && String(d.supplierId || '').toUpperCase() === key.toUpperCase());
        // NEVER accept a fuzzy non-exact hit: a wrong symbol silently corrupts the entire schematic!
        // Misses fall back immediately to exact getByLcscIds(lcsc, sysLib) below.
        const valid = exact || null;
        if (valid && valid.uuid) {{
          devCache[key] = {{ libraryUuid: sysLib, uuid: valid.uuid }};
        }}
      }}
    }}
  }} catch (e) {{
    errors.push('batchSearchDevices warning: ' + (e && e.message ? e.message : String(e)));
  }}
  // Fallback via getByLcscIds ONLY for any LCSC IDs missed by batchSearchDevices (each guarded by 12s timeout)
  for (const lcsc of uniqueLcscs) {{
    if (devCache[lcsc]) continue;
    try {{
      let dev = await withTimeout(eda.lib_Device.getByLcscIds(lcsc, sysLib), 12000, 'getByLcscIds:' + lcsc);
      if (Array.isArray(dev)) dev = dev[0];
      if (dev) devCache[lcsc] = dev;
    }} catch (e) {{
      errors.push('Lookup timeout/error for ' + lcsc + ': ' + (e && e.message ? e.message : String(e)));
    }}
  }}
}}

function shortenDisplayLabel(raw, ref, explicitVal) {{
  if (explicitVal && String(explicitVal).trim()) return String(explicitVal).trim().slice(0, 16);
  const s = String(raw || '').trim();
  if (!s) return '';
  if (s.length <= 14 && !/\\(RANGE:/i.test(s) && !/\\(LF\\)/i.test(s)) return '';
  let c = s.replace(/\\([^)]*\\)/g, '').replace(/\\s+/g, ' ').replace(/^[\\s\\-_/]+|[\\s\\-_/]+$/g, '');
  if (/^S2B-PH/i.test(c) || /PH-2/i.test(c)) return 'PH2.0-2P';
  const mSemi = c.match(/^(S8050|S8550|S9012|S9013|S9014|S9015|SS8050|SS8550|AO3400A?|2N7002|MMBT3904|MMBT3906)\\b/i);
  if (mSemi) return mSemi[1];
  if (c.includes('/') && c.length > 14) {{
    const first = c.split('/')[0].trim();
    if (/^LED/i.test(String(ref || ''))) return first.length <= 8 ? ('LED-' + first).slice(0, 14) : 'LED-0603';
    c = first;
  }}
  if (c.length > 14) {{
    const parts = c.split('-');
    if (parts.length >= 3 && (parts[0] + '-' + parts[1]).length >= 5 && (parts[0] + '-' + parts[1]).length <= 14) c = parts[0] + '-' + parts[1];
    else if (parts.length >= 2 && parts[0].length >= 4 && parts[0].length <= 14) c = parts[0];
  }}
  return c.slice(0, 14).replace(/[\\s\\-_/]+$/, '');
}}

const explicitDisplayByRef = {{}};
for (const s of spec) {{
  if (s.display_name) explicitDisplayByRef[s.ref] = s.display_name;
}}

for (const s of spec) {{
  try {{
    let comp = existingByDes[s.ref];
    if (comp) {{
      comp.setState_X(s.x);
      comp.setState_Y(s.y);
      comp.setState_Rotation(s.rot);
      if (comp.setState_Mirror) comp.setState_Mirror(s.mirror);
      await withTimeout(comp.done(), 15000, 'move:' + s.ref);
    }} else {{
      const lcscKey = String(s.lcsc || '').trim();
      const dev = devCache[lcscKey] || null;
      if (!dev) {{ errors.push(`LCSC ${{s.lcsc}} (${{s.ref}}) not found in official LCSC system library`); continue; }}
      comp = await withTimeout(
        eda.sch_PrimitiveComponent.create(dev, s.x, s.y, undefined, s.rot, s.mirror, true, true),
        15000,
        'create:' + s.ref + '(' + lcscKey + ')'
      );
      if (!comp) {{ errors.push(`Failed to place ${{s.ref}} (${{s.lcsc}})`); continue; }}
      comp.setState_Designator(s.ref);
      await withTimeout(comp.done(), 15000, 'designator:' + s.ref);
    }}
    const pid = comp.getState_PrimitiveId();
    const pins = await withTimeout(eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(pid), 10000, 'pins:' + s.ref);
    placed.push({{
      ref: s.ref,
      lcsc: s.lcsc,
      pid,
      x: comp.getState_X(),
      y: comp.getState_Y(),
      pins: (pins || []).map(p => ({{
        num: String(p.getState_PinNumber()),
        name: String(p.getState_PinName ? p.getState_PinName() : ''),
        x: p.getState_X(),
        y: p.getState_Y(),
        rot: p.getState_Rotation ? p.getState_Rotation() : 0,
      }})),
    }});
  }} catch (e) {{
    errors.push(`Place error ${{s.ref}} (${{s.lcsc}}): ` + (e && e.message ? e.message : String(e)));
  }}
}}
// Post-placement pass: purify overlong schematic display labels on BOTH component Name and child Name Attribute
// (e.g. 'SS8550 Y2(RANGE:200-350)' -> 'SS8550', 'S2B-PH-SM4-TB(LF)(SN)' -> 'PH2.0-2P', 'TP4056-42-ESOP8' -> 'TP4056-42')
// without touching BOM ManufacturerId!
try {{
  const postComps = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => []) || []).filter(Boolean);
  const postAttrs = (await eda.sch_PrimitiveAttribute.getAll().catch(() => []) || []).filter(Boolean);
  const nameAttrByParent = {{}};
  for (const a of postAttrs) {{
    const apid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
    const akey = String(a.getState_Key ? a.getState_Key() : '');
    if (apid && akey === 'Name') nameAttrByParent[apid] = a;
  }}
  for (const c of postComps) {{
    const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
    if (ct === 'sheet' || ct === 'netflag' || ct === 'netport') continue;
    const des = String(c.getState_Designator ? c.getState_Designator() : '');
    const cid = String(c.getState_PrimitiveId ? c.getState_PrimitiveId() : '');
    const curNm = String(c.getState_Name ? c.getState_Name() : '');
    const op = c.getState_OtherProperty ? (c.getState_OtherProperty() || {{}}) : {{}};
    let resolvedNm = curNm;
    if (curNm === '={{Manufacturer Part}}' || curNm.startsWith('=')) {{
      if (curNm === '={{Value}}') resolvedNm = String(op['Value'] || op['Resistance'] || op['Capacitance'] || '');
      else resolvedNm = String((c.getState_ManufacturerId ? c.getState_ManufacturerId() : '') || op['Manufacturer Part'] || op['Value'] || '');
    }}
    const shortNm = shortenDisplayLabel(resolvedNm, des, explicitDisplayByRef[des] || '');
    if (shortNm && shortNm !== resolvedNm) {{
      try {{
        if (c.setState_Name) {{ c.setState_Name(shortNm); await withTimeout(c.done(), 8000, 'cname:' + des); }}
      }} catch (e) {{}}
      try {{
        const na = nameAttrByParent[cid];
        if (na && na.setState_Value) {{ na.setState_Value(shortNm); await withTimeout(na.done(), 8000, 'aname:' + des); }}
      }} catch (e) {{}}
    }}
  }}
}} catch (e) {{}}
await eda.sch_Document.save();
return {{ pageUuid, sheet_size: '{sheet_size}', placed_count: placed.length, prefetched_unique_lcsc: Object.keys(devCache).length, errors, components: placed }};
""".strip()


def _resolve_pin(pins_by_ref: Dict[str, List[Dict[str, Any]]], ref: str, key: str, used_ids: set) -> Optional[Dict[str, Any]]:
    plist = pins_by_ref.get(ref, [])
    k_up = str(key).strip().upper()
    # Prefer exact pin number match first, then pin name match
    for pass_num in (0, 1):
        for idx, p in enumerate(plist):
            uid = (ref, idx)
            if uid in used_ids:
                continue
            if pass_num == 0 and str(p.get("num", "")).strip().upper() == k_up:
                used_ids.add(uid)
                return p
            if pass_num == 1 and str(p.get("name", "")).strip().upper() == k_up:
                used_ids.add(uid)
                return p
    return None


def _pin_dir(rot: float) -> Tuple[int, int]:
    r = int(round(float(rot))) % 360
    return {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}.get(r, (1, 0))


def _orthogonal_l_segments(p1: Tuple[float, float], p2: Tuple[float, float]) -> List[List[float]]:
    x1, y1 = round(p1[0], 1), round(p1[1], 1)
    x2, y2 = round(p2[0], 1), round(p2[1], 1)
    if abs(x1 - x2) < 1e-3 and abs(y1 - y2) < 1e-3:
        return []
    if abs(x1 - x2) < 1e-3 or abs(y1 - y2) < 1e-3:
        return [[x1, y1, x2, y2]]
    return [[x1, y1, x2, y1], [x2, y1, x2, y2]]


def _point_hits_seg(px: float, py: float, seg: List[float], tol: float = 1.2) -> bool:
    x1, y1, x2, y2 = seg[0], seg[1], seg[2], seg[3]
    if abs(y1 - y2) < 0.6 and abs(py - y1) <= tol:
        return min(x1, x2) - tol <= px <= max(x1, x2) + tol
    if abs(x1 - x2) < 0.6 and abs(px - x1) <= tol:
        return min(y1, y2) - tol <= py <= max(y1, y2) + tol
    return False


def _route_hits_foreign_pin(
    segs: List[List[float]],
    foreign_pins: List[Tuple[float, float]],
) -> bool:
    for seg in segs:
        if abs(seg[0] - seg[2]) < 0.2 and abs(seg[1] - seg[3]) < 0.2:
            continue
        for fx, fy in foreign_pins:
            if _point_hits_seg(fx, fy, seg, tol=2.0):
                return True
    return False


def _dedup_zero_segs(pts: List[Tuple[float, float]]) -> List[List[float]]:
    segs: List[List[float]] = []
    for i in range(len(pts) - 1):
        x1, y1 = round(pts[i][0], 1), round(pts[i][1], 1)
        x2, y2 = round(pts[i + 1][0], 1), round(pts[i + 1][1], 1)
        if abs(x1 - x2) < 0.2 and abs(y1 - y2) < 0.2:
            continue
        segs.append([x1, y1, x2, y2])
    return segs


def _safe_orthogonal_wire(
    p1: Tuple[float, float],
    d1: Tuple[int, int],
    p2: Tuple[float, float],
    d2: Tuple[int, int],
    foreign_pins: List[Tuple[float, float]],
) -> Optional[List[List[float]]]:
    """Build a collision-free orthogonal wire from p1 to p2 that NEVER slices through any foreign/NC pin column!
    Returns None if no clean orthogonal route exists (caller auto-demotes to clean matching cross_labels)."""
    x1, y1 = round(p1[0], 1), round(p1[1], 1)
    x2, y2 = round(p2[0], 1), round(p2[1], 1)
    if abs(x1 - x2) < 0.2 and abs(y1 - y2) < 0.2:
        return []

    candidates: List[List[List[float]]] = []
    # 1) Direct straight line or 2-segment L-bends (both orientations)
    if abs(x1 - x2) < 0.2 or abs(y1 - y2) < 0.2:
        candidates.append([[x1, y1, x2, y2]])
    else:
        candidates.append([[x1, y1, x2, y1], [x2, y1, x2, y2]])
        candidates.append([[x1, y1, x1, y2], [x1, y2, x2, y2]])

    # 2) Pin-escape routes: escape outward along each pin's true direction (dx, dy) before turning!
    for esc in (20.0, 30.0, 40.0, 60.0):
        e1 = (round(x1 + d1[0] * esc, 1), round(y1 + d1[1] * esc, 1))
        e2 = (round(x2 + d2[0] * esc, 1), round(y2 + d2[1] * esc, 1))
        # Direct orthogonal bridge between escaped tips
        if abs(e1[0] - e2[0]) < 0.2 or abs(e1[1] - e2[1]) < 0.2:
            candidates.append(_dedup_zero_segs([(x1, y1), e1, e2, (x2, y2)]))
        else:
            candidates.append(_dedup_zero_segs([(x1, y1), e1, (e2[0], e1[1]), e2, (x2, y2)]))
            candidates.append(_dedup_zero_segs([(x1, y1), e1, (e1[0], e2[1]), e2, (x2, y2)]))
        # Detour corridors outside dense IC pin columns (offset X or Y by +/- 20..80)
        for off in (20.0, -20.0, 40.0, -40.0, 60.0, -60.0):
            mx = round(max(e1[0], e2[0]) + off if off > 0 else min(e1[0], e2[0]) + off, 1)
            my = round(max(e1[1], e2[1]) + off if off > 0 else min(e1[1], e2[1]) + off, 1)
            candidates.append(_dedup_zero_segs([(x1, y1), e1, (mx, e1[1]), (mx, e2[1]), e2, (x2, y2)]))
            candidates.append(_dedup_zero_segs([(x1, y1), e1, (e1[0], my), (e2[0], my), e2, (x2, y2)]))

    best: Optional[List[List[float]]] = None
    best_cost = 1e18
    for segs in candidates:
        if not segs:
            continue
        if _route_hits_foreign_pin(segs, foreign_pins):
            continue
        cost = sum(abs(s[2] - s[0]) + abs(s[3] - s[1]) for s in segs) + len(segs) * 5.0
        if cost < best_cost:
            best_cost = cost
            best = segs
    return best


def compile_wire_plan(
    bp: Dict[str, Any],
    pins_data: Dict[str, Any],
    *,
    stub_len_override: Optional[float] = None,
    power_len_override: Optional[float] = None,
    gnd_len_override: Optional[float] = None,
    auto_nc: bool = False,
) -> Dict[str, Any]:
    """Compile deterministic orthogonal wires, wired Power/GND flags, configurable-length stubs & NC list."""
    pins_by_ref: Dict[str, List[Dict[str, Any]]] = {}
    all_pin_pts: List[Tuple[float, float]] = []
    for c in pins_data.get("components", []):
        plist = c.get("pins", [])
        pins_by_ref[str(c["ref"])] = plist
        for p in plist:
            all_pin_pts.append((round(float(p["x"]), 1), round(float(p["y"]), 1)))

    wires_out: List[Dict[str, Any]] = []
    flags_out: List[Dict[str, Any]] = []
    labels_out: List[Dict[str, Any]] = []
    unresolved: List[str] = []
    demoted_cross_labels: List[Dict[str, Any]] = []
    pwr_stem_default = float(power_len_override if power_len_override is not None else bp.get("power_stub_len", 20.0))
    pwr_stem_default = max(10.0, min(80.0, round(pwr_stem_default / 10.0) * 10.0))
    gnd_stem_default = float(gnd_len_override if gnd_len_override is not None else bp.get("gnd_stub_len", 20.0))
    gnd_stem_default = max(10.0, min(80.0, round(gnd_stem_default / 10.0) * 10.0))

    # 1. Local direct signal wires (pin-escape collision-free orthogonal routing; NEVER slices IC/NC pin columns!)
    for wspec in bp.get("wires", []):
        net = str(wspec.get("net", ""))
        used_local: set = set()
        resolved_entries: List[Tuple[str, str, Tuple[float, float], Tuple[int, int]]] = []
        for ref, pkey in wspec.get("pins", []):
            p = _resolve_pin(pins_by_ref, str(ref), str(pkey), used_local)
            if not p:
                unresolved.append(f"wire:{net}:{ref}.{pkey}")
                continue
            resolved_entries.append(
                (str(ref), str(pkey), (round(float(p["x"]), 1), round(float(p["y"]), 1)), _pin_dir(p.get("rot", 0)))
            )
        own_pts = {e[2] for e in resolved_entries}
        foreign_pins = [pt for pt in all_pin_pts if pt not in own_pts]
        failed_direct = False
        staged_segs: List[List[float]] = []
        for i in range(len(resolved_entries) - 1):
            _, _, pt1, d1 = resolved_entries[i]
            _, _, pt2, d2 = resolved_entries[i + 1]
            route = _safe_orthogonal_wire(pt1, d1, pt2, d2, foreign_pins)
            if route is None:
                failed_direct = True
                break
            staged_segs.extend(route)
        if not failed_direct:
            for seg in staged_segs:
                wires_out.append({"net": net, "seg": seg})
        elif len(resolved_entries) >= 2:
            # Automatic zero-short fallback: convert impassable dense pin-forest wire into matching cross_labels!
            demoted_cross_labels.append({
                "net": net or f"AUTO_NET_{len(demoted_cross_labels) + 1}",
                "pins": [[e[0], e[1]] for e in resolved_entries],
            })

    # Pre-compute per-component, per-side (dx in {-1, +1}) Y spans so side-pin escapes NEVER collide with neighbor pins
    side_y_bounds: Dict[Tuple[str, int], Tuple[float, float]] = {}
    for ref_k, plist in pins_by_ref.items():
        for p in plist:
            dx, _ = _pin_dir(p.get("rot", 0))
            if dx != 0:
                py = float(p["y"])
                key = (ref_k, dx)
                if key not in side_y_bounds:
                    side_y_bounds[key] = (py, py)
                else:
                    lo, hi = side_y_bounds[key]
                    side_y_bounds[key] = (min(lo, py), max(hi, py))

    # Track horizontal Power pin Y bounds per (ref, dx) so GND pins above Power escape cleanly upward
    side_pwr_y: Dict[Tuple[str, int], List[float]] = {}
    resolved_pwr_entries: List[Tuple[str, str, Dict[str, Any]]] = []
    for pr in bp.get("power_rails", []):
        net = str(pr.get("net", "+3V3"))
        used_local = set()
        for ref, pkey in pr.get("pins", []):
            p = _resolve_pin(pins_by_ref, str(ref), str(pkey), used_local)
            if not p:
                unresolved.append(f"pwr:{net}:{ref}.{pkey}")
                continue
            resolved_pwr_entries.append((net, str(ref), p))
            dx, _ = _pin_dir(p.get("rot", 0))
            if dx != 0:
                side_pwr_y.setdefault((str(ref), dx), []).append(float(p["y"]))

    # Precompute component centers and collision guards for vertical power/GND stubs
    # (prevents inverted/stacked vertical symbol pins like QMI8658C U2.7/U2.8 from shorting +3V3 to GND!)
    comp_cx_map: Dict[str, float] = {}
    for ref_k, plist in pins_by_ref.items():
        if plist:
            comp_cx_map[ref_k] = (min(float(pp["x"]) for pp in plist) + max(float(pp["x"]) for pp in plist)) * 0.5

    def _vert_seg_hits_foreign_pin(px: float, y_start: float, y_end: float) -> bool:
        lo, hi = min(y_start, y_end), max(y_start, y_end)
        for ox, oy in all_pin_pts:
            if abs(ox - px) < 0.5 and abs(oy - y_start) > 0.5 and (lo - 0.5 <= oy <= hi + 0.5):
                return True
        return False

    def _horiz_seg_hits_foreign_pin(py: float, x_start: float, x_end: float) -> bool:
        lo, hi = min(x_start, x_end), max(x_start, x_end)
        for ox, oy in all_pin_pts:
            if abs(oy - py) < 0.5 and abs(ox - x_start) > 0.5 and (lo - 0.5 <= ox <= hi + 0.5):
                return True
        return False

    def _emit_safe_horiz_netlabel(net_name: str, ref_name: str, px: float, py: float) -> None:
        cx = comp_cx_map.get(ref_name, px)
        pref_dir = 1 if px >= cx else -1
        for d_try in (pref_dir, -pref_dir):
            ex = round(px + d_try * 20.0, 1)
            if not _horiz_seg_hits_foreign_pin(py, px, ex):
                wires_out.append({"net": net_name, "seg": [px, py, ex, py]})
                labels_out.append({"net": net_name, "x": ex, "y": py})
                return
        ex = round(px + pref_dir * 10.0, 1)
        wires_out.append({"net": net_name, "seg": [px, py, ex, py]})
        labels_out.append({"net": net_name, "x": ex, "y": py})

    # 2. Power rails: horizontal side pins escape outward & group onto clean collector rails;
    #    vertical pins group by (ref, dy) so adjacent pins (e.g. SW1 pin2=VBAT & pin3=VCC) fan out cleanly without text collision!
    pwr_side_groups: Dict[Tuple[str, str, int], List[Tuple[float, float]]] = {}
    pwr_vert_groups: Dict[Tuple[str, int], List[Tuple[str, float, float]]] = {}
    pwr_vert_by_net: Dict[str, List[Tuple[float, float]]] = {}
    for net, ref, p in resolved_pwr_entries:
        px, py = round(float(p["x"]), 1), round(float(p["y"]), 1)
        dx, dy = _pin_dir(p.get("rot", 0))
        if dx != 0:
            pwr_side_groups.setdefault((net, ref, dx), []).append((px, py))
        elif dy >= 0:
            if _vert_seg_hits_foreign_pin(px, py, round(py + pwr_stem_default, 1)):
                _emit_safe_horiz_netlabel(net, ref, px, py)
            else:
                pwr_vert_groups.setdefault((ref, 1), []).append((net, px, py))
        else:
            if _vert_seg_hits_foreign_pin(px, py, round(py - 10.0, 1)):
                _emit_safe_horiz_netlabel(net, ref, px, py)
            else:
                # The return leg can land on a neighbour even when the first
                # vertical leg is clear. Do not cross a future GND stub either.
                jog_hits_pin = any(px < ox <= px + 20.5 and abs(oy-py) < .5 for ox, oy in all_pin_pts)
                if (jog_hits_pin or _horiz_seg_hits_foreign_pin(py-10, px, px+20)
                        or _vert_seg_hits_foreign_pin(px+20, py-10, py+10)):
                    if not _vert_seg_hits_foreign_pin(px, py, py-20):
                        wires_out.append({"net": net, "seg": [px, py, px, py-20]})
                        labels_out.append({"net": net, "x": px, "y": py-20})
                    else:
                        _emit_safe_horiz_netlabel(net, ref, px, py)
                    continue
                wires_out.append({"net": net, "seg": [px, py, px, py - 10.0]})
                wires_out.append({"net": net, "seg": [px, py - 10.0, px + 20.0, py - 10.0]})
                wires_out.append({"net": net, "seg": [px + 20.0, py - 10.0, px + 20.0, py + 10.0]})
                flags_out.append({"kind": "Power", "net": net, "x": px + 20.0, "y": py + 10.0, "rot": 0})

    for (_, _dy), v_items in pwr_vert_groups.items():
        v_sorted = sorted(v_items, key=lambda it: it[1])
        is_crowded_pwr = len(v_sorted) >= 2 and any(
            abs(v_sorted[i + 1][1] - v_sorted[i][1]) < 60.0 and v_sorted[i + 1][0] != v_sorted[i][0]
            for i in range(len(v_sorted) - 1)
        )
        if not is_crowded_pwr:
            for net, px, py in v_sorted:
                fy = round(py + pwr_stem_default, 1)
                wires_out.append({"net": net, "seg": [px, py, px, fy]})
                flags_out.append({"kind": "Power", "net": net, "x": px, "y": fy, "rot": 0})
                pwr_vert_by_net.setdefault(net, []).append((px, fy))
        else:
            # Fan adjacent vertical Power pins outward (left half bends left -30, right half bends right +30) with zero crossings!
            mid = len(v_sorted) // 2
            left_p = v_sorted[:mid]
            right_p = list(reversed(v_sorted[mid:]))
            min_vx, max_vx = v_sorted[0][1], v_sorted[-1][1]
            for lvl, (net, px, py) in enumerate(left_p):
                rise = 20.0 + lvl * 20.0
                ey = round(py + rise, 1)
                ex = round(min_vx - 30.0 - lvl * 10.0, 1)
                fy = round(ey + 10.0, 1)
                wires_out.append({"net": net, "seg": [px, py, px, ey]})
                wires_out.append({"net": net, "seg": [px, ey, ex, ey]})
                wires_out.append({"net": net, "seg": [ex, ey, ex, fy]})
                flags_out.append({"kind": "Power", "net": net, "x": ex, "y": fy, "rot": 0})
                pwr_vert_by_net.setdefault(net, []).append((ex, fy))
            for lvl, (net, px, py) in enumerate(right_p):
                rise = 20.0 + lvl * 20.0
                ey = round(py + rise, 1)
                ex = round(max_vx + 30.0 + lvl * 10.0, 1)
                fy = round(ey + 10.0, 1)
                wires_out.append({"net": net, "seg": [px, py, px, ey]})
                wires_out.append({"net": net, "seg": [px, ey, ex, ey]})
                wires_out.append({"net": net, "seg": [ex, ey, ex, fy]})
                flags_out.append({"kind": "Power", "net": net, "x": ex, "y": fy, "rot": 0})
                pwr_vert_by_net.setdefault(net, []).append((ex, fy))

    # 3. Ground pins: process horizontal side GND groups BEFORE outer Power rails so outer Power rails
    #    always route strictly outside any GND upper-escape flag X/Y coordinates (ZERO GND/Power short!).
    used_gnd: set = set()
    vertical_gnd = {}
    gnd_side_groups: Dict[Tuple[str, int], List[Tuple[float, float]]] = {}
    for item in bp.get("gnd_pins", []):
        if isinstance(item, dict):
            ref, pkey = str(item.get("ref", "")), str(item.get("pin", ""))
            custom_gnd_len = float(item["len"]) if item.get("len") is not None else gnd_stem_default
        else:
            if len(item) < 2:
                continue
            ref, pkey = str(item[0]), str(item[1])
            custom_gnd_len = float(item[2]) if len(item) >= 3 and item[2] is not None else gnd_stem_default
        custom_gnd_len = max(10.0, min(80.0, round(custom_gnd_len / 10.0) * 10.0))
        p = _resolve_pin(pins_by_ref, ref, pkey, used_gnd)
        if not p:
            unresolved.append(f"gnd:{ref}.{pkey}")
            continue
        px, py = round(float(p["x"]), 1), round(float(p["y"]), 1)
        dx, dy = _pin_dir(p.get("rot", 0))
        if dx != 0:
            gnd_side_groups.setdefault((ref, dx), []).append((px, py))
        else:
            vertical_gnd.setdefault((ref, dy, py, custom_gnd_len), set()).add(px)

    # Join only contiguous GND pins on the same face and symbol. Split at
    # every pin so the editor sees explicit junctions rather than crossings.
    for (ref, dy, py, length), xs in vertical_gnd.items():
        fy = py - length if dy < 0 else py + 40
        safe_xs = []
        for x in sorted(xs):
            if _vert_seg_hits_foreign_pin(x, py, fy):
                _emit_safe_horiz_netlabel("GND", ref, x, py)
            else:
                safe_xs.append(x)
        runs = []
        for x in safe_xs:
            if not runs or x - runs[-1][-1] > 10 or any(
                y == py and runs[-1][-1] < px < x for px, y in all_pin_pts
            ):
                runs.append([])
            runs[-1].append(x)
        for run in runs:
            for x in run:
                wires_out.append({"net": "GND", "seg": [x, py, x, fy]})
            for left, right in zip(run, run[1:]):
                wires_out.append({"net": "GND", "seg": [left, fy, right, fy]})
            fx = run[-1]
            if dy > 0:
                # Keep the downward-facing symbol and its text above the body.
                wires_out.append({"net": "GND", "seg": [fx, fy, fx + 30, fy]})
                fx += 30
            flags_out.append({"kind": "Ground", "net": "GND", "x": fx, "y": fy, "rot": 0})

    # Track the outermost upper-escape X-distance and top Y used by GND flags on each (ref, dx) side
    sheet_sz_u = str(bp.get("sheet_size", "A3")).upper()
    sheet_top_limit = 1610.0 if sheet_sz_u == "A2" else (1130.0 if sheet_sz_u == "A3" else 790.0)
    side_gnd_upper_d: Dict[Tuple[str, int], float] = {}
    side_gnd_upper_y: Dict[Tuple[str, int], float] = {}

    def _emit_side_netlabel_cluster(net_name: str, dx_dir: int, cl_pts: List[Tuple[float, float]]) -> None:
        """Emit a compact 20-mil horizontal stub (+ short contiguous bus) with a crisp NetLabel.
        Prevents multi-pin ICs (W5500/ESP32) from building escalating -40/-60/-80/-100 staircases
        that trigger FLAGTONET (stacked Ground symbols) and OBJECTOUTSIDESHEET (x < 0)."""
        ex_lbl = round(cl_pts[0][0] + dx_dir * 20.0, 1)
        for px_c, py_c in cl_pts:
            wires_out.append({"net": net_name, "seg": [px_c, py_c, ex_lbl, py_c]})
        if len(cl_pts) >= 2:
            wires_out.append({"net": net_name, "seg": [ex_lbl, cl_pts[0][1], ex_lbl, cl_pts[-1][1]]})
        labels_out.append({"net": net_name, "x": ex_lbl, "y": cl_pts[0][1]})

    def _split_contiguous_clusters(
        pts_in: List[Tuple[float, float]], ref_name: str, dx_dir: int
    ) -> List[List[Tuple[float, float]]]:
        """Split sorted same-side pins into contiguous clusters with gap <= 25 and zero foreign pins between them."""
        own_ys = {round(pt[1], 1) for pt in pts_in}
        foreign_ys = [
            round(float(op["y"]), 1)
            for op in pins_by_ref.get(ref_name, [])
            if _pin_dir(op.get("rot", 0))[0] == dx_dir and round(float(op["y"]), 1) not in own_ys
        ]
        clusters_out: List[List[Tuple[float, float]]] = []
        for pt in pts_in:
            if not clusters_out:
                clusters_out.append([pt])
                continue
            prev_y = clusters_out[-1][-1][1]
            has_foreign_between = any(prev_y + 0.5 < fy < pt[1] - 0.5 for fy in foreign_ys)
            if (pt[1] - prev_y) > 25.0 or has_foreign_between:
                clusters_out.append([pt])
            else:
                clusters_out[-1].append(pt)
        return clusters_out

    for (ref, dx), pts in gnd_side_groups.items():
        pts_sorted = sorted(pts, key=lambda pt: pt[1])
        is_multi_pin_ic = len(pins_by_ref.get(ref, [])) >= 8
        min_side_y, max_side_y = side_y_bounds.get((ref, dx), (pts_sorted[0][1], pts_sorted[-1][1]))
        pwr_ys = side_pwr_y.get((ref, dx), [])
        max_pwr_y = max(pwr_ys) if pwr_ys else None
        # Split GND pins that sit strictly ABOVE Power pins on the same side (e.g., USB-C top GND or J1 Pin 1 GND)
        top_gnds = [pt for pt in pts_sorted if max_pwr_y is not None and pt[1] > max_pwr_y + 1.0]
        bot_gnds = [pt for pt in pts_sorted if not (max_pwr_y is not None and pt[1] > max_pwr_y + 1.0)]

        if top_gnds:
            ex_rise = round(top_gnds[0][0] + dx * 20.0, 1)
            ex_flag = round(top_gnds[0][0] + dx * 40.0, 1)
            top_y = round(max_side_y + 40.0, 1)
            if is_multi_pin_ic or ex_flag < 40.0 or top_y > sheet_top_limit:
                for cl in _split_contiguous_clusters(top_gnds, ref, dx):
                    _emit_side_netlabel_cluster("GND", dx, cl)
            else:
                # Route top GND on small connectors/headers strictly inside d <= 40 and UP above max_side_y
                for px, py in top_gnds:
                    wires_out.append({"net": "GND", "seg": [px, py, ex_rise, py]})
                wires_out.append({"net": "GND", "seg": [ex_rise, top_gnds[0][1], ex_rise, top_y]})
                wires_out.append({"net": "GND", "seg": [ex_rise, top_y, ex_flag, top_y]})
                flags_out.append({"kind": "Ground", "net": "GND", "x": ex_flag, "y": top_y, "rot": 0})
                side_gnd_upper_d[(ref, dx)] = max(side_gnd_upper_d.get((ref, dx), 0.0), 40.0)
                side_gnd_upper_y[(ref, dx)] = max(side_gnd_upper_y.get((ref, dx), top_y), top_y)

        if bot_gnds:
            # Split into contiguous vertical clusters (gap <= 25 units, zero foreign pins between) so a GND
            # collector NEVER runs vertically across horizontal NetLabels or foreign pins!
            clusters = _split_contiguous_clusters(bot_gnds, ref, dx)
            top_extra_slot = 1 if (top_gnds and not is_multi_pin_ic) else 0
            for cl in clusters:
                has_other_below = min_side_y < cl[0][1] - 1.0
                if not has_other_below:
                    # Bottom-most cluster: clean short d=20 horizontal escape + drop 20 DOWN
                    ex = round(cl[0][0] + dx * 20.0, 1)
                    bot_y = round(cl[0][1] - 20.0, 1)
                    if ex < 40.0 or bot_y < 40.0:
                        _emit_side_netlabel_cluster("GND", dx, cl)
                    else:
                        for px, py in cl:
                            wires_out.append({"net": "GND", "seg": [px, py, ex, py]})
                        wires_out.append({"net": "GND", "seg": [ex, cl[-1][1], ex, bot_y]})
                        flags_out.append({"kind": "Ground", "net": "GND", "x": ex, "y": bot_y, "rot": 0})
                elif is_multi_pin_ic:
                    # Multi-pin IC mid/upper GND clusters: crisp 20-mil stub + NetLabel("GND") — ZERO staircase!
                    _emit_side_netlabel_cluster("GND", dx, cl)
                else:
                    # Small component upper/mid cluster with signals below it: keep >= 30mil vertical separation
                    # between stacked Ground flags so symbols never collide (FLAGTONET), and never leave sheet!
                    has_pwr_above = max_pwr_y is not None and cl[-1][1] < max_pwr_y - 1.0
                    start_d = 40.0 if has_pwr_above else 20.0
                    rise_d = start_d + top_extra_slot * 20.0
                    flag_d = rise_d + 20.0
                    ex_rise = round(cl[0][0] + dx * rise_d, 1)
                    ex_flag = round(cl[0][0] + dx * flag_d, 1)
                    top_y = round(max_side_y + 40.0 + top_extra_slot * 30.0, 1)
                    if ex_flag < 40.0 or top_y > sheet_top_limit:
                        _emit_side_netlabel_cluster("GND", dx, cl)
                    else:
                        top_extra_slot += 1
                        for px, py in cl:
                            wires_out.append({"net": "GND", "seg": [px, py, ex_rise, py]})
                        wires_out.append({"net": "GND", "seg": [ex_rise, cl[0][1], ex_rise, top_y]})
                        wires_out.append({"net": "GND", "seg": [ex_rise, top_y, ex_flag, top_y]})
                        flags_out.append({"kind": "Ground", "net": "GND", "x": ex_flag, "y": top_y, "rot": 0})
                        side_gnd_upper_d[(ref, dx)] = max(side_gnd_upper_d.get((ref, dx), 0.0), flag_d)
                        side_gnd_upper_y[(ref, dx)] = max(side_gnd_upper_y.get((ref, dx), top_y), top_y)

    # Track per-(ref, dx) power rail count so two DIFFERENT power rails on the same IC side (e.g., LDO VIN=5V & VOUT=3.3V)
    # NEVER share the same vertical collector X coordinate AND never touch upper-escaped GND flags!
    rail_slot_on_side: Dict[Tuple[str, int], int] = {}
    for (net, ref, dx), pts in pwr_side_groups.items():
        pts_sorted = sorted(pts, key=lambda pt: pt[1])
        is_multi_pin_ic = len(pins_by_ref.get(ref, [])) >= 8
        _, max_side_y = side_y_bounds.get((ref, dx), (pts_sorted[0][1], pts_sorted[-1][1]))
        has_other_above = max_side_y > pts_sorted[-1][1] + 1.0
        # Check REAL pins on the same side (never assume 10-unit pitch — TP4056 pin4 & pin8 are 30 units apart with 0 pins between!)
        pwr_ys_set = {round(pt[1], 1) for pt in pts_sorted}
        spans_other = False
        if len(pts_sorted) >= 2:
            y_lo, y_hi = pts_sorted[0][1] + 0.5, pts_sorted[-1][1] - 0.5
            for op in pins_by_ref.get(ref, []):
                odx, _ = _pin_dir(op.get("rot", 0))
                opy = round(float(op["y"]), 1)
                if odx == dx and y_lo < opy < y_hi and opy not in pwr_ys_set:
                    spans_other = True
                    break
        slot = rail_slot_on_side.get((ref, dx), 0)
        rail_slot_on_side[(ref, dx)] = slot + 1
        # Planar nesting rule: if Power is at the top (nothing above it & no foreign pin in between), keep it INNER at d=20;
        # on multi-pin ICs with interspersed power pins (e.g. W5500 AVDD/3V3), emit crisp 20-mil NetLabels per cluster
        # instead of pushing an outer collector off-sheet (`x < 0`)!
        if not (has_other_above or spans_other or slot > 0):
            escape_d = 20.0
            top_y = round(pts_sorted[-1][1] + 20.0, 1)
            ex = round(pts_sorted[0][0] + dx * escape_d, 1)
            # Check if an outer power collector (e.g. d=80..100 on AMS1117) would collide with a neighbor component's pin/stub!
            hits_neighbor = False
            for oref, oplist in pins_by_ref.items():
                if oref == ref:
                    continue
                for op in oplist:
                    opx, opy = round(float(op["x"]), 1), round(float(op["y"]), 1)
                    if abs(opx - ex) <= 35.0 and (pts_sorted[0][1] - 30.0) <= opy <= (top_y + 30.0):
                        hits_neighbor = True
                        break
                if hits_neighbor:
                    break
            if ex < 40.0 or top_y > sheet_top_limit or hits_neighbor:
                for cl in _split_contiguous_clusters(pts_sorted, ref, dx):
                    _emit_side_netlabel_cluster(net, dx, cl)
            else:
                for px, py in pts_sorted:
                    wires_out.append({"net": net, "seg": [px, py, ex, py]})
                wires_out.append({"net": net, "seg": [ex, pts_sorted[0][1], ex, top_y]})
                flags_out.append({"kind": "Power", "net": net, "x": ex, "y": top_y, "rot": 0})
        elif is_multi_pin_ic:
            pwr_clusters = _split_contiguous_clusters(pts_sorted, ref, dx)
            for idx_cl, cl in enumerate(pwr_clusters):
                is_clean_top = (idx_cl == len(pwr_clusters) - 1) and (not has_other_above) and (slot == 0)
                ex_top = round(cl[0][0] + dx * 20.0, 1)
                top_y_cl = round(cl[-1][1] + 20.0, 1)
                if is_clean_top and ex_top >= 40.0 and top_y_cl <= sheet_top_limit:
                    for px, py in cl:
                        wires_out.append({"net": net, "seg": [px, py, ex_top, py]})
                    wires_out.append({"net": net, "seg": [ex_top, cl[0][1], ex_top, top_y_cl]})
                    flags_out.append({"kind": "Power", "net": net, "x": ex_top, "y": top_y_cl, "rot": 0})
                else:
                    _emit_side_netlabel_cluster(net, dx, cl)
        else:
            gnd_max_d = side_gnd_upper_d.get((ref, dx), 0.0)
            gnd_max_y = side_gnd_upper_y.get((ref, dx), max_side_y + 10.0)
            base_d = max(80.0, gnd_max_d + 20.0)
            escape_d = base_d + slot * 20.0
            top_y = round(max(max_side_y + 30.0, gnd_max_y + 20.0) + slot * 25.0, 1)
            ex = round(pts_sorted[0][0] + dx * escape_d, 1)
            # Check if an outer power collector (e.g. d=80..100 on AMS1117) would collide with a neighbor component's pin/stub!
            hits_neighbor = False
            for oref, oplist in pins_by_ref.items():
                if oref == ref:
                    continue
                for op in oplist:
                    opx, opy = round(float(op["x"]), 1), round(float(op["y"]), 1)
                    if abs(opx - ex) <= 35.0 and (pts_sorted[0][1] - 30.0) <= opy <= (top_y + 30.0):
                        hits_neighbor = True
                        break
                if hits_neighbor:
                    break
            if ex < 40.0 or top_y > sheet_top_limit or hits_neighbor:
                for cl in _split_contiguous_clusters(pts_sorted, ref, dx):
                    _emit_side_netlabel_cluster(net, dx, cl)
            else:
                for px, py in pts_sorted:
                    wires_out.append({"net": net, "seg": [px, py, ex, py]})
                wires_out.append({"net": net, "seg": [ex, pts_sorted[0][1], ex, top_y]})
                flags_out.append({"kind": "Power", "net": net, "x": ex, "y": top_y, "rot": 0})

    # Bridge closely grouped local vertical power pins (< 220 units apart) with real copper bus wire
    for net, pts in pwr_vert_by_net.items():
        if len(pts) >= 2 and all(abs(pts[i][0] - pts[0][0]) <= 220.0 and abs(pts[i][1] - pts[0][1]) <= 220.0 for i in range(1, len(pts))):
            for i in range(len(pts) - 1):
                for seg in _orthogonal_l_segments(pts[i], pts[i + 1]):
                    wires_out.append({"net": net, "seg": seg})

    # 4. Cross-zone bus labels (supports global --stub-len / label_stub_len AND per-entry `len` override!):
    stub_len = float(stub_len_override if stub_len_override is not None else bp.get("label_stub_len", 30.0))
    stub_len = max(10.0, min(120.0, round(stub_len / 10.0) * 10.0))
    vert_label_groups: Dict[Tuple[str, int], List[Tuple[str, float, float, float]]] = {}
    for lbl in list(bp.get("cross_labels", [])) + demoted_cross_labels:
        net = str(lbl.get("net", ""))
        entry_len_raw = lbl.get("len")
        entry_len = max(10.0, min(120.0, round(float(entry_len_raw) / 10.0) * 10.0)) if entry_len_raw is not None else None
        used_lbl: set = set()
        for ref, pkey in lbl.get("pins", []):
            p = _resolve_pin(pins_by_ref, str(ref), str(pkey), used_lbl)
            if not p:
                unresolved.append(f"label:{net}:{ref}.{pkey}")
                continue
            px, py = round(float(p["x"]), 1), round(float(p["y"]), 1)
            dx, dy = _pin_dir(p.get("rot", 0))
            if dx != 0:
                if entry_len is not None:
                    eff_stub = entry_len
                elif dx < 0:
                    eff_stub = min(90.0, max(stub_len, math.ceil((len(net) * 6.5 + 18.0) / 10.0) * 10.0))
                    nearest_left_x = None
                    for oref, oplist in pins_by_ref.items():
                        if oref == str(ref):
                            continue
                        for op in oplist:
                            opy = round(float(op["y"]), 1)
                            opx = round(float(op["x"]), 1)
                            if abs(opy - py) < 5.0 and opx < px - 1.0:
                                if nearest_left_x is None or opx > nearest_left_x:
                                    nearest_left_x = opx
                    if nearest_left_x is not None:
                        max_safe = math.floor((px - nearest_left_x - 50.0) / 10.0) * 10.0
                        eff_stub = max(20.0, min(eff_stub, max_safe))
                    # Clamp against left sheet border (x >= 40) so long left-facing labels NEVER trigger OBJECTOUTSIDESHEET
                    max_sheet_safe = math.floor((px - 40.0) / 10.0) * 10.0
                    if max_sheet_safe >= 10.0:
                        eff_stub = max(10.0, min(eff_stub, max_sheet_safe))
                else:
                    eff_stub = stub_len
                ex, ey = round(px + dx * eff_stub, 1), round(py + dy * eff_stub, 1)
                wires_out.append({"net": net, "seg": [px, py, ex, ey]})
                labels_out.append({"net": net, "x": ex, "y": ey})
            else:
                vert_label_groups.setdefault((str(ref), dy), []).append((net, px, py, entry_len if entry_len is not None else stub_len))

    for (_, dy), items in vert_label_groups.items():
        items_sorted = sorted(items, key=lambda it: it[1])
        is_crowded = len(items_sorted) >= 2 and any(
            abs(items_sorted[i + 1][1] - items_sorted[i][1]) < 50.0 for i in range(len(items_sorted) - 1)
        )
        if not is_crowded:
            for net, px, py, s_len in items_sorted:
                ey = round(py + dy * s_len, 1)
                wires_out.append({"net": net, "seg": [px, py, px, ey]})
                labels_out.append({"net": net, "x": px, "y": ey})
        else:
            min_x = items_sorted[0][1]
            max_x = items_sorted[-1][1]
            mid = len(items_sorted) // 2
            left_grp = items_sorted[:mid]
            right_grp = list(reversed(items_sorted[mid:]))
            for lvl, (net, px, py, _) in enumerate(left_grp):
                drop = 20.0 + lvl * 20.0
                ey = round(py + dy * drop, 1)
                ex = round(min_x - 30.0, 1)
                wires_out.append({"net": net, "seg": [px, py, px, ey]})
                wires_out.append({"net": net, "seg": [px, ey, ex, ey]})
                labels_out.append({"net": net, "x": ex, "y": ey})
            for lvl, (net, px, py, _) in enumerate(right_grp):
                drop = 20.0 + lvl * 20.0
                ey = round(py + dy * drop, 1)
                ex = round(max_x + 30.0, 1)
                wires_out.append({"net": net, "seg": [px, py, px, ey]})
                wires_out.append({"net": net, "seg": [px, ey, ex, ey]})
                labels_out.append({"net": net, "x": ex, "y": ey})

    sheet_size = str(bp.get("sheet_size", pins_data.get("sheet_size", "A3" if len(bp.get("components", [])) >= 10 else "A4"))).upper()
    tb_default = {"Version": "V1.0", "Size": sheet_size, "Drawed": "ESP32-Forge", "Reviewed": "自动门禁通过"}
    tb_merged = {**tb_default, **(bp.get("title_block") or {})}
    tb_merged["Size"] = sheet_size

    nc_merged: Dict[str, List[str]] = {
        str(k): [str(v) for v in (vals if isinstance(vals, list) else [vals])]
        for k, vals in (bp.get("nc_pins") or {}).items()
    }
    auto_nc_added: Dict[str, List[str]] = {}
    if auto_nc:
        # Collect every pin coordinate already touched by a wire endpoint or flag
        wired_pts = set()
        for w in wires_out:
            s = w["seg"]
            wired_pts.add((round(float(s[0]), 1), round(float(s[1]), 1)))
            wired_pts.add((round(float(s[2]), 1), round(float(s[3]), 1)))
        for fl in flags_out:
            wired_pts.add((round(float(fl["x"]), 1), round(float(fl["y"]), 1)))
        for ref_k, plist in pins_by_ref.items():
            if len(plist) < 3:
                continue
            existing_nc = {str(x).upper() for x in nc_merged.get(ref_k, [])}
            for p in plist:
                pnum = str(p.get("num", "")).strip()
                pname = str(p.get("name", "")).strip().upper()
                if not pnum or pnum.upper() in existing_nc or (pname and pname in existing_nc):
                    continue
                px, py = round(float(p["x"]), 1), round(float(p["y"]), 1)
                if any(abs(px - wx) < 0.8 and abs(py - wy) < 0.8 for wx, wy in wired_pts):
                    continue
                nc_merged.setdefault(ref_k, []).append(pnum)
                existing_nc.add(pnum.upper())
                auto_nc_added.setdefault(ref_k, []).append(pnum)

    plan = {
        "pageUuid": pins_data.get("pageUuid", ""),
        "sheet_size": sheet_size,
        "wires": wires_out,
        "flags": flags_out,
        "labels": labels_out,
        "zones": bp.get("zones", []),
        "notes": bp.get("notes", []),
        "notes_origin": bp.get("notes_origin", [70, 210]),
        "title_block": tb_merged,
        "nc_pins": nc_merged,
        "auto_nc_added": auto_nc_added,
        "unresolved": unresolved,
    }
    plan["collisions"] = check_wire_plan_collisions(plan, pins_data)
    return plan


def check_wire_plan_collisions(plan: Dict[str, Any], pins_data: Dict[str, Any]) -> List[str]:
    """Static geometric pre-check: detect wire-through-foreign-pin & collinear multi-net overlap shorts."""
    def _on_seg(px: float, py: float, s: List[float], tol: float = 0.6) -> bool:
        x1, y1, x2, y2 = s[0], s[1], s[2], s[3]
        if abs(x1 - x2) < tol:
            return abs(px - x1) < tol and min(y1, y2) - tol <= py <= max(y1, y2) + tol
        if abs(y1 - y2) < tol:
            return abs(py - y1) < tol and min(x1, x2) - tol <= px <= max(x1, x2) + tol
        return False

    all_pins = []
    for c in pins_data.get("components", []):
        for p in c.get("pins", []):
            all_pins.append((str(c["ref"]), str(p.get("num", "")), round(float(p["x"]), 1), round(float(p["y"]), 1)))

    wires = plan.get("wires", [])
    pin_nets: Dict[Tuple[str, str], set] = {}
    for w in wires:
        s = w["seg"]
        for ref, num, px, py in all_pins:
            if (abs(px - s[0]) < 0.6 and abs(py - s[1]) < 0.6) or (abs(px - s[2]) < 0.6 and abs(py - s[3]) < 0.6):
                pin_nets.setdefault((ref, num), set()).add(w["net"])

    problems: List[str] = []
    for w in wires:
        s = w["seg"]
        for ref, num, px, py in all_pins:
            if not _on_seg(px, py, s):
                continue
            nets = pin_nets.get((ref, num), set())
            if nets and w["net"] not in nets:
                problems.append(f"NET-SHORT: wire '{w['net']}' {s} hits foreign pin {ref}.{num} (nets={sorted(nets)})")

    for i in range(len(wires)):
        w1, s1 = wires[i], wires[i]["seg"]
        for j in range(i + 1, len(wires)):
            w2, s2 = wires[j], wires[j]["seg"]
            if w1["net"] == w2["net"]:
                continue
            if abs(s1[1] - s1[3]) < 0.6 and abs(s2[1] - s2[3]) < 0.6 and abs(s1[1] - s2[1]) < 0.6:
                if min(max(s1[0], s1[2]), max(s2[0], s2[2])) - max(min(s1[0], s1[2]), min(s2[0], s2[2])) > 0.6:
                    problems.append(f"OVERLAP-SHORT: '{w1['net']}' {s1} overlaps '{w2['net']}' {s2}")
            elif abs(s1[0] - s1[2]) < 0.6 and abs(s2[0] - s2[2]) < 0.6 and abs(s1[0] - s2[0]) < 0.6:
                if min(max(s1[1], s1[3]), max(s2[1], s2[3])) - max(min(s1[1], s1[3]), min(s2[1], s2[3])) > 0.6:
                    problems.append(f"OVERLAP-SHORT: '{w1['net']}' {s1} overlaps '{w2['net']}' {s2}")
    return problems[:40]


def build_wire_js(plan: Dict[str, Any], *, skip_zones: bool = False, skip_erc: bool = False) -> str:
    if skip_zones:
        plan = dict(plan)
        plan["zones"] = []
        plan["notes"] = []
    if skip_erc:
        plan = dict(plan)
        plan["skip_erc"] = True
    plan_json = json.dumps(plan, ensure_ascii=False)
    return f"""
// Auto-generated by ESP32-Forge scripts/sch_builder.py (wire)
const plan = {plan_json};
if (plan.pageUuid) {{
  const _curWp = await eda.dmt_Schematic.getCurrentSchematicPageInfo().catch(() => null);
  const _curWd = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
  const _actW = (_curWp && _curWp.uuid) || (_curWd && _curWd.documentType === 1 ? _curWd.uuid : '');
  if (_actW !== plan.pageUuid) {{
    const _tW = await eda.dmt_EditorControl.openDocument(plan.pageUuid);
    await Promise.race([eda.dmt_EditorControl.waitForDocumentReady(_tW).catch(() => {{}}), new Promise(r => setTimeout(r, 1500))]);
    await new Promise(r => setTimeout(r, 250));
  }}
}}

if (plan.pageUuid) {{
  const active = await eda.dmt_Schematic.getCurrentSchematicPageInfo().catch(() => null);
  if (!active || active.uuid !== plan.pageUuid) throw new Error('Schematic page mismatch before wire');
}}
// Clear old wires (via getAllPrimitiveId so even legacy ghost wires are 100% removed!),
// orphan/existing NetLabels (Canvas API only!), rectangles, texts, and net flags
// NOTE: NEVER mix SCH_SourcePrimitiveAttribute (async source reload) with Canvas API calls in the same invoke!
try {{
  const oldWireIds = (await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(() => [])) || [];
  for (let i = 0; i < oldWireIds.length; i += 40) {{
    try {{ await Promise.resolve(eda.sch_PrimitiveWire.delete(oldWireIds.slice(i, i + 40))); }} catch (e) {{}}
  }}
}} catch (e) {{}}
for (const api of [eda.sch_PrimitiveRectangle, eda.sch_PrimitiveText]) {{
  try {{
    const items = (await api.getAll().catch(() => [])) || [];
    if (items.length) {{
      const ids = items.map(i => i.getState_PrimitiveId());
      for (let i = 0; i < ids.length; i += 40) {{
        try {{ await Promise.resolve(api.delete(ids.slice(i, i + 40))); }} catch (e) {{}}
      }}
    }}
  }} catch (e) {{}}
}}
const allC = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => [])) || [];
const compIds = new Set(allC.filter(Boolean).map(c => String(c.getState_PrimitiveId())));
try {{
  const allAttrs = (await eda.sch_PrimitiveAttribute.getAll().catch(() => [])) || [];
  const oldNetLabels = allAttrs.filter(a => {{
    const k = String(a.getState_Key ? a.getState_Key() : '');
    const p = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
    return k === 'Name' && (!p || !compIds.has(p));
  }}).map(a => a.getState_PrimitiveId());
  for (let i = 0; i < oldNetLabels.length; i += 40) {{
    try {{ await Promise.resolve(eda.sch_PrimitiveAttribute.delete(oldNetLabels.slice(i, i + 40))); }} catch (e) {{}}
  }}
}} catch (e) {{}}
const oldFlags = allC.filter(c => {{
  const ct = String(c && c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  return ct === 'netflag' || ct === 'netport';
}}).map(c => c.getState_PrimitiveId());
for (let i = 0; i < oldFlags.length; i += 40) {{
  try {{ await Promise.resolve(eda.sch_PrimitiveComponent.delete(oldFlags.slice(i, i + 40))); }} catch (e) {{}}
}}

// 1. Draw ALL copper wires using FLAT 1D [x1, y1, x2, y2] (never nested [[...]] which hides wires from getAll()!)
//    and WITHOUT per-segment net argument (prevents doubled GNDGND/+3V3+3V3 text & ERC warnings!)
let wireOk = 0;
for (let i = 0; i < plan.wires.length; i++) {{
  const w = plan.wires[i];
  const s = w.seg;
  if (!s || s.length < 4 || (Math.abs(s[0] - s[2]) < 0.2 && Math.abs(s[1] - s[3]) < 0.2)) continue;
  try {{
    await eda.sch_PrimitiveWire.create(s);
    wireOk++;
  }} catch (e) {{
    throw new Error('wire[' + i + '] ' + JSON.stringify(w) + ': ' + (e && e.message ? e.message : String(e)));
  }}
}}

// 2. Place standard Power (UP) & Ground (DOWN) NetFlags
let flagOk = 0;
for (let i = 0; i < plan.flags.length; i++) {{
  const f = plan.flags[i];
  try {{
    await eda.sch_PrimitiveComponent.createNetFlag(f.kind, f.net, f.x, f.y, f.rot || 0, false);
    flagOk++;
  }} catch (e) {{
    throw new Error('flag[' + i + '] ' + JSON.stringify(f) + ': ' + (e && e.message ? e.message : String(e)));
  }}
}}

// 3. Place cross-zone NetLabels on fixed short stubs
let labelOk = 0;
for (let i = 0; i < plan.labels.length; i++) {{
  const l = plan.labels[i];
  try {{
    await eda.sch_PrimitiveAttribute.createNetLabel(l.x, l.y, l.net);
    labelOk++;
  }} catch (e) {{
    throw new Error('label[' + i + '] ' + JSON.stringify(l) + ': ' + (e && e.message ? e.message : String(e)));
  }}
}}

// 4. Mark unused pins safely as NC (NEVER use sch_PrimitivePin.modify!) — supports multi-part symbols sharing one designator
let ncOk = 0;
const compByDes = {{}};
for (const c of allC) {{
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct === 'sheet' || ct === 'netflag' || ct === 'netport') continue;
  const d = String(c.getState_Designator ? c.getState_Designator() : '');
  if (d) {{
    if (!compByDes[d]) compByDes[d] = [];
    compByDes[d].push(c.getState_PrimitiveId());
  }}
}}
for (const [des, pinKeys] of Object.entries(plan.nc_pins || {{}})) {{
  const pids = compByDes[des] || [];
  if (!pids.length) continue;
  const keySet = new Set(pinKeys.map(k => String(k).toUpperCase()));
  for (const pid of pids) {{
    const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(pid).catch(() => []);
    for (const p of (Array.isArray(pins) ? pins : [])) {{
      const pnum = String(p.getState_PinNumber()).toUpperCase();
      const pname = String(p.getState_PinName ? p.getState_PinName() : '').toUpperCase();
      if (keySet.has(pnum) || keySet.has(pname)) {{
        p.setState_NoConnected(true);
        await p.done();
        ncOk++;
      }}
    }}
  }}
}}

// 5. Draw SOLID thin-line functional zone boxes (lineType = 0 / SOLID, NO dashed boxes!)
for (const z of plan.zones || []) {{
  const color = z.color || '#2563EB';
  await eda.sch_PrimitiveRectangle.create(z.x, z.y, z.w, z.h, 0, 0, color, 'none', 1, 0, 'none');
  if (z.title) {{
    const tx = z.tx !== undefined ? z.tx : (z.x + 15);
    const ty = z.ty !== undefined ? z.ty : (z.y - 25);
    await eda.sch_PrimitiveText.create(tx, ty, z.title, 0, color, null, 15, true, false, false);
  }}
}}

// 6. General notes
let [nx, ny] = plan.notes_origin || [70, 210];
for (const line of plan.notes || []) {{
  await eda.sch_PrimitiveText.create(nx, ny, line, 0, '#202020', null, 11, false, false, false);
  ny -= 20;
}}

// 7. Title block & physical sheet resize (ALWAYS run AFTER drawing wires so sch_PrimitiveWire never fails!)
if (plan.title_block) {{
  let allowedKeys = null;
  try {{
    const pInfo = plan.pageUuid
      ? await eda.dmt_Schematic.getSchematicPageInfo(plan.pageUuid)
      : await eda.dmt_Schematic.getCurrentSchematicPageInfo();
    if (pInfo && pInfo.titleBlockData && typeof pInfo.titleBlockData === 'object') {{
      allowedKeys = new Set([...Object.keys(pInfo.titleBlockData), 'Size', 'Page Size', 'Width', 'Height']);
    }}
  }} catch (e) {{}}
  const tbObj = {{}};
  for (const [k, v] of Object.entries(plan.title_block)) {{
    if (k === 'Size' || k === 'Page Size') {{
      const sv = String(v).toUpperCase();
      tbObj['Size'] = {{ showTitle: false, showValue: false, value: sv }};
      tbObj['Page Size'] = {{ showTitle: false, showValue: false, value: sv }};
      if (sv === 'A3') {{
        tbObj['Width'] = {{ showTitle: false, showValue: false, value: '1654' }};
        tbObj['Height'] = {{ showTitle: false, showValue: false, value: '1170' }};
      }} else if (sv === 'A2') {{
        tbObj['Width'] = {{ showTitle: false, showValue: false, value: '2339' }};
        tbObj['Height'] = {{ showTitle: false, showValue: false, value: '1654' }};
      }}
      continue;
    }}
    if (allowedKeys && !allowedKeys.has(k)) continue;
    tbObj[k] = {{ showTitle: false, showValue: false, value: String(v) }};
  }}
  if (Object.keys(tbObj).length) {{
    await eda.dmt_Schematic.modifySchematicPageTitleBlock(true, tbObj).catch(() => {{}});
  }}
}}

await eda.sch_Document.save();
if (plan.skip_erc) {{
  return {{
    wireOk,
    flagOk,
    labelOk,
    ncOk,
    ercPassed: true,
    electricalErcPassed: true,
    ercSkipped: true,
    ercCount: 0,
    electricalErcCount: 0,
    ercSample: [],
    overlaps: [],
  }};
}}
await eda.sch_Netlist.getNetlist().catch(() => '');
await new Promise(r => setTimeout(r, 1000));
let ercPassed = await eda.sch_Drc.check(true, false, false);
let ercDetails = await eda.sch_Drc.check(true, false, true);
if (!ercPassed || (ercDetails && ercDetails.length > 0)) {{
  // After modifySchematicPageTitleBlock, JLCEDA may still be re-indexing sheet netlist asynchronously; retry once after settle
  await new Promise(r => setTimeout(r, 1500));
  await eda.sch_Netlist.getNetlist().catch(() => '');
  ercPassed = await eda.sch_Drc.check(true, false, false);
  ercDetails = await eda.sch_Drc.check(true, false, true);
}}
const overlaps = await eda.sch_Document.checkComponentOverlaps().catch(() => []);
const nonCosmeticErc = (ercDetails || []).filter(g => {{
  const rule = String((g && g.rule) || '').toUpperCase();
  const typ = String((g && g.type) || '').toLowerCase();
  if ((rule === 'ATTRMATCHCODE' || rule === 'NETOBJECTONGRID') && typ !== 'error' && typ !== 'fatal') return false;
  return true;
}});
const electricalErcPassed = nonCosmeticErc.length === 0;
return {{
  wireOk,
  flagOk,
  labelOk,
  ncOk,
  ercPassed,
  electricalErcPassed,
  ercCount: (ercDetails || []).length,
  electricalErcCount: nonCosmeticErc.length,
  ercSample: (ercDetails || []).slice(0, 5),
  overlaps,
}};
""".strip()


def snap_sch_delta(dx: float, dy: float, grid: float = 10.0, snap: bool = True) -> Tuple[float, float]:
    """Snap schematic translation delta (dx, dy) to the standard 10-mil schematic grid."""
    if not snap or grid <= 0:
        return round(float(dx), 2), round(float(dy), 2)
    return round(round(float(dx) / grid) * grid, 2), round(round(float(dy) / grid) * grid, 2)


def parse_box_arg(box_str: str) -> Tuple[float, float, float, float]:
    """Parse 'x0,y0,x1,y1' into a normalized (xmin, ymin, xmax, ymax) tuple."""
    parts = [p.strip() for p in str(box_str).split(",") if p.strip()]
    if len(parts) != 4:
        raise ValueError(f"--box must have 4 comma-separated numbers 'x0,y0,x1,y1', got: {box_str!r}")
    x0, y0, x1, y1 = (float(p) for p in parts)
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def apply_blueprint_group_move(
    bp: Dict[str, Any],
    dx: float,
    dy: float,
    *,
    box: Optional[Tuple[float, float, float, float]] = None,
    refs: Optional[List[str]] = None,
    zone: Optional[str] = None,
    include_zone_box: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Translate a selected block (by --zone, --box, or --refs) inside a sch_blueprint.json dict."""
    import copy

    out = copy.deepcopy(bp)
    ref_set = {r.strip().upper() for r in (refs or []) if r.strip()}
    eff_box: Optional[Tuple[float, float, float, float]] = None
    matched_zones: List[str] = []

    if box is not None:
        eff_box = (min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3]))

    zone_q = (zone or "").strip().lower()
    if zone_q:
        for z in out.get("zones", []):
            title = str(z.get("title", ""))
            if zone_q in title.lower():
                zx = float(z.get("x", 0))
                zy = float(z.get("y", 0))
                zw = float(z.get("w", 0))
                zh = float(z.get("h", 0))
                zbox = (zx, zy - zh, zx + zw, zy)
                if eff_box is None:
                    eff_box = zbox
                else:
                    eff_box = (
                        min(eff_box[0], zbox[0]),
                        min(eff_box[1], zbox[1]),
                        max(eff_box[2], zbox[2]),
                        max(eff_box[3], zbox[3]),
                    )
                matched_zones.append(title)
                if include_zone_box:
                    z["x"] = round(zx + dx, 2)
                    z["y"] = round(zy + dy, 2)
                    if "tx" in z and z["tx"] is not None:
                        z["tx"] = round(float(z["tx"]) + dx, 2)
                    if "ty" in z and z["ty"] is not None:
                        z["ty"] = round(float(z["ty"]) + dy, 2)

    if include_zone_box and not zone_q and eff_box is not None:
        for z in out.get("zones", []):
            zx = float(z.get("x", 0))
            zy = float(z.get("y", 0))
            zw = float(z.get("w", 0))
            zh = float(z.get("h", 0))
            if eff_box[0] - 1 <= zx and zx + zw <= eff_box[2] + 1 and eff_box[1] - 1 <= (zy - zh) and zy <= eff_box[3] + 1:
                z["x"] = round(zx + dx, 2)
                z["y"] = round(zy + dy, 2)
                if "tx" in z and z["tx"] is not None:
                    z["tx"] = round(float(z["tx"]) + dx, 2)
                if "ty" in z and z["ty"] is not None:
                    z["ty"] = round(float(z["ty"]) + dy, 2)
                matched_zones.append(str(z.get("title", "")))

    moved_refs: List[str] = []
    for c in out.get("components", []):
        cref = str(c.get("ref", "")).strip()
        cx = float(c.get("x", 0))
        cy = float(c.get("y", 0))
        in_refs = cref.upper() in ref_set if ref_set else False
        in_box = (eff_box is not None and eff_box[0] <= cx <= eff_box[2] and eff_box[1] <= cy <= eff_box[3])
        if in_refs or in_box:
            c["x"] = round(cx + dx, 2)
            c["y"] = round(cy + dy, 2)
            moved_refs.append(cref)

    return out, {
        "dx": dx,
        "dy": dy,
        "moved_refs": moved_refs,
        "moved_zones": matched_zones,
        "effective_box": list(eff_box) if eff_box is not None else None,
    }


def resolve_blueprint_group_refs(bp: Dict[str, Any], group_query: str) -> List[str]:
    """Resolve schematic component refs by functional group name (matches component.group/func/role,
    top-level bp.groups, or zones[].title -> zones[].refs / box). Works even BEFORE blue zone borders exist!"""
    q = str(group_query or "").strip().lower()
    if not q:
        return []
    out: List[str] = []
    seen: set = set()
    comps = bp.get("components", [])
    for c in comps:
        ref = str(c.get("ref", "")).strip()
        if not ref:
            continue
        tags = " ".join(str(c.get(k, "")) for k in ("group", "func", "role", "section", "zone")).lower()
        if q in tags and ref not in seen:
            out.append(ref)
            seen.add(ref)
    for gname, grefs in (bp.get("groups") or {}).items():
        if q in str(gname).lower() and isinstance(grefs, list):
            for r in grefs:
                rs = str(r).strip()
                if rs and rs not in seen:
                    out.append(rs)
                    seen.add(rs)
    for z in bp.get("zones", []):
        title = str(z.get("title", "")).lower()
        if q not in title:
            continue
        zrefs = z.get("refs") or []
        if zrefs:
            for r in zrefs:
                rs = str(r).strip()
                if rs and rs not in seen:
                    out.append(rs)
                    seen.add(rs)
        elif all(k in z for k in ("x", "y", "w", "h")):
            zx0, zy1 = float(z["x"]), float(z["y"])
            zx1, zy0 = zx0 + float(z["w"]), zy1 - float(z["h"])
            for c in comps:
                ref = str(c.get("ref", "")).strip()
                cx, cy = float(c.get("x", 0)), float(c.get("y", 0))
                if ref and ref not in seen and zx0 - 15 <= cx <= zx1 + 15 and zy0 - 15 <= cy <= zy1 + 15:
                    out.append(ref)
                    seen.add(ref)
    return out


def build_move_group_js(
    dx: float,
    dy: float,
    *,
    box: Optional[Tuple[float, float, float, float]] = None,
    refs: Optional[List[str]] = None,
    zone: Optional[str] = None,
    page_uuid: str = "",
    margin: float = 25.0,
    include_zone_box: bool = True,
    dump_pins: bool = False,
) -> str:
    """Build JLCEDA Pro JS to atomically move a selected schematic group (components, flags, wires,
    net labels, zone rectangles, and titles) by (dx, dy) while preserving cross-boundary wires.
    When `dump_pins=True` (pre-wire placement stage), also returns fresh live pin coordinates!"""
    cfg = {
        "dx": round(float(dx), 2),
        "dy": round(float(dy), 2),
        "box": [round(float(v), 2) for v in box] if box is not None else None,
        "refs": [r.strip().upper() for r in (refs or []) if r.strip()],
        "zone": (zone or "").strip(),
        "pageUuid": str(page_uuid or "").strip(),
        "margin": round(float(margin), 2),
        "includeZoneBox": bool(include_zone_box),
        "dumpPins": bool(dump_pins),
    }
    cfg_json = json.dumps(cfg, ensure_ascii=False)
    return f"""
// Auto-generated by ESP32-Forge scripts/sch_builder.py (move-group)
const cfg = {cfg_json};
if (cfg.pageUuid) {{
  const _curMg = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
  if (!_curMg || _curMg.uuid !== cfg.pageUuid) {{
    const tab = await eda.dmt_EditorControl.openDocument(cfg.pageUuid);
    await Promise.race([eda.dmt_EditorControl.waitForDocumentReady(tab).catch(() => {{}}), new Promise(r => setTimeout(r, 1500))]);
  }}
}}

const dx = cfg.dx, dy = cfg.dy;
const allComps = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => [])) || [];
const _wGetAll = (await eda.sch_PrimitiveWire.getAll().catch(() => [])) || [];
const _wSeen = new Set(_wGetAll.filter(Boolean).map(w => String(w.getState_PrimitiveId())));
const _wAllIds = (await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(() => [])) || [];
const allWires = [..._wGetAll.filter(Boolean)];
for (const wid of _wAllIds) {{
  if (!_wSeen.has(String(wid))) {{
    const gw = await eda.sch_PrimitiveWire.get(wid).catch(() => null);
    if (gw) allWires.push(gw);
  }}
}}
const allRects = (await eda.sch_PrimitiveRectangle.getAll().catch(() => [])) || [];
const allTexts = (await eda.sch_PrimitiveText.getAll().catch(() => [])) || [];
const allAttrs = (await eda.sch_PrimitiveAttribute.getAll().catch(() => [])) || [];

function inRect(x, y, b, tol = 1.0) {{
  return b && x >= b[0] - tol && x <= b[2] + tol && y >= b[1] - tol && y <= b[3] + tol;
}}
function rectBounds(r) {{
  const x0 = Number(r.getState_TopLeftX());
  const yTop = Number(r.getState_TopLeftY());
  const w = Number(r.getState_Width());
  const h = Number(r.getState_Height());
  return [Math.min(x0, x0 + w), Math.min(yTop, yTop - h), Math.max(x0, x0 + w), Math.max(yTop, yTop - h)];
}}
function unionBox(a, b) {{
  if (!a) return b ? [...b] : null;
  if (!b) return [...a];
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
}}

// 1. Resolve selection region (--zone, --box, and/or --refs)
let selBox = cfg.box ? [Math.min(cfg.box[0], cfg.box[2]), Math.min(cfg.box[1], cfg.box[3]), Math.max(cfg.box[0], cfg.box[2]), Math.max(cfg.box[1], cfg.box[3])] : null;
const selectedRectIds = new Set();
const selectedTextIds = new Set();

if (cfg.zone) {{
  const zq = cfg.zone.toLowerCase();
  const matchedTexts = allTexts.filter(t => String(t.getState_Content ? t.getState_Content() : '').toLowerCase().includes(zq));
  for (const t of matchedTexts) {{
    const tx = Number(t.getState_X()), ty = Number(t.getState_Y());
    if (cfg.includeZoneBox) selectedTextIds.add(String(t.getState_PrimitiveId()));
    let bestRect = null, bestArea = Infinity;
    for (const r of allRects) {{
      const rb = rectBounds(r);
      if (inRect(tx, ty, rb, 35.0)) {{
        const area = (rb[2] - rb[0]) * (rb[3] - rb[1]);
        if (area < bestArea) {{ bestArea = area; bestRect = {{ r, rb }}; }}
      }}
    }}
    if (bestRect) {{
      selBox = unionBox(selBox, bestRect.rb);
      if (cfg.includeZoneBox) selectedRectIds.add(String(bestRect.r.getState_PrimitiveId()));
    }}
  }}
  if (!selBox) {{
    return {{ ok: false, error: 'zone_not_found', zone: cfg.zone, availableTexts: allTexts.map(t => String(t.getState_Content ? t.getState_Content() : '')) }};
  }}
}}

const refSet = new Set(cfg.refs || []);
const selectedCompIds = new Set();
const selectedCompTypes = {{}};
const selectedPinPts = [];

for (const c of allComps) {{
  const cid = String(c.getState_PrimitiveId());
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  const des = String(c.getState_Designator ? c.getState_Designator() : '').trim().toUpperCase();
  if (ct === 'sheet') continue;
  const cx = Number(c.getState_X()), cy = Number(c.getState_Y());
  const byRef = refSet.size > 0 && refSet.has(des);
  const byBox = selBox && inRect(cx, cy, selBox, 2.0);
  if (byRef || byBox) {{
    selectedCompIds.add(cid);
    selectedCompTypes[cid] = ct;
    const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(() => []);
    for (const p of (Array.isArray(pins) ? pins : [])) {{
      const px = Number(p.getState_X()), py = Number(p.getState_Y());
      selectedPinPts.push([px, py]);
      if (byRef && !selBox) {{
        selBox = unionBox(selBox, [px - cfg.margin, py - cfg.margin, px + cfg.margin, py + cfg.margin]);
      }}
    }}
    if (byRef && !selBox) {{
      selBox = unionBox(selBox, [cx - cfg.margin, cy - cfg.margin, cx + cfg.margin, cy + cfg.margin]);
    }}
  }}
}}

// Expand selection box tightly when --refs was used alone so attached local stubs/flags move together
if (refSet.size > 0 && !cfg.box && !cfg.zone && selectedPinPts.length) {{
  for (const [px, py] of selectedPinPts) {{
    selBox = unionBox(selBox, [px - cfg.margin, py - cfg.margin, px + cfg.margin, py + cfg.margin]);
  }}
}}

if (!selBox && selectedCompIds.size === 0) {{
  return {{ ok: false, error: 'empty_selection', cfg }};
}}

// Helper: parse wire line into list of 4-element segments [x1,y1,x2,y2] + remember whether original was flat or nested
function extractWireSegs(raw) {{
  if (!Array.isArray(raw) || raw.length === 0) return {{ nested: false, segs: [] }};
  if (Array.isArray(raw[0])) {{
    const segs = [];
    for (const sub of raw) {{
      if (Array.isArray(sub) && sub.length >= 4) {{
        for (let i = 0; i + 3 < sub.length; i += 4) segs.push([Number(sub[i]), Number(sub[i+1]), Number(sub[i+2]), Number(sub[i+3])]);
      }}
    }}
    return {{ nested: true, segs }};
  }}
  const segs = [];
  for (let i = 0; i + 3 < raw.length; i += 4) {{
    segs.push([Number(raw[i]), Number(raw[i+1]), Number(raw[i+2]), Number(raw[i+3])]);
  }}
  return {{ nested: false, segs }};
}}

// Check if a point belongs to the moving selection (inside selBox OR directly touching a selected pin)
function ptSelected(x, y) {{
  if (inRect(x, y, selBox, 1.5)) return true;
  for (const [px, py] of selectedPinPts) {{
    if (Math.hypot(x - px, y - py) < 2.0) return true;
  }}
  return false;
}}

// In --refs mode without explicit --box/--zone, pull in any NetFlag/NetPort directly connected via a short stub to selected pins!
const wireMovedIds = new Set();
const wireTouchPts = [];
for (const w of allWires) {{
  const {{ segs }} = extractWireSegs(w.getState_Line());
  if (segs.some(s => ptSelected(s[0], s[1]) && ptSelected(s[2], s[3]))) {{
    for (const s of segs) {{ wireTouchPts.push([s[0], s[1]], [s[2], s[3]]); }}
  }}
}}
for (const c of allComps) {{
  const cid = String(c.getState_PrimitiveId());
  if (selectedCompIds.has(cid)) continue;
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct !== 'netflag' && ct !== 'netport') continue;
  const cx = Number(c.getState_X()), cy = Number(c.getState_Y());
  if (inRect(cx, cy, selBox, 2.0) || wireTouchPts.some(p => Math.hypot(p[0] - cx, p[1] - cy) < 2.5)) {{
    selectedCompIds.add(cid);
    selectedCompTypes[cid] = ct;
  }}
}}

// Also include fully enclosed rectangles & texts when --box is used with includeZoneBox
if (cfg.includeZoneBox && selBox) {{
  for (const r of allRects) {{
    const rid = String(r.getState_PrimitiveId());
    if (selectedRectIds.has(rid)) continue;
    const rb = rectBounds(r);
    if (inRect(rb[0], rb[1], selBox, 2.0) && inRect(rb[2], rb[3], selBox, 2.0)) selectedRectIds.add(rid);
  }}
  for (const t of allTexts) {{
    const tid = String(t.getState_PrimitiveId());
    if (selectedTextIds.has(tid)) continue;
    if (inRect(Number(t.getState_X()), Number(t.getState_Y()), selBox, 2.0)) selectedTextIds.add(tid);
  }}
}}

// Record pre-move snapshots of ALL wires & named NetLabels BEFORE moving any component
// (prevents JLCEDA rubber-banding or stale handles during component movement!)
const allCompIdSet = new Set(allComps.map(c => String(c.getState_PrimitiveId())));
const labelsByWire = {{}};
const standaloneLabels = [];
for (const a of allAttrs) {{
  const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
  const key = String(a.getState_Key ? a.getState_Key() : '');
  const val = String(a.getState_Value ? a.getState_Value() : '').trim();
  if (key !== 'Name' || !val || allCompIdSet.has(pid)) continue;
  const item = {{ a, pid, x0: Number(a.getState_X()), y0: Number(a.getState_Y()), val }};
  if (pid) {{
    if (!labelsByWire[pid]) labelsByWire[pid] = [];
    labelsByWire[pid].push(item);
  }} else {{
    standaloneLabels.push(item);
  }}
}}

let movedWires = 0, stretchedCrossWires = 0, movedNetLabels = 0;
const wiresToDelete = [];
const segsToCreate = [];
const labelsToRecreate = [];
for (const w of allWires) {{
  const wid = String(w.getState_PrimitiveId());
  const {{ segs }} = extractWireSegs(w.getState_Line());
  if (!segs.length) continue;
  let changed = false, stretched = false;
  const newSegs = [];
  for (const [x1, y1, x2, y2] of segs) {{
    const s1 = ptSelected(x1, y1);
    const s2 = ptSelected(x2, y2);
    if (s1 && s2) {{
      newSegs.push([x1 + dx, y1 + dy, x2 + dx, y2 + dy]);
      changed = true;
    }} else if (s1 && !s2) {{
      const nx1 = x1 + dx, ny1 = y1 + dy;
      if (Math.abs(nx1 - x2) < 0.2 || Math.abs(ny1 - y2) < 0.2) {{
        newSegs.push([nx1, ny1, x2, y2]);
      }} else {{
        newSegs.push([nx1, ny1, nx1, y2]);
        newSegs.push([nx1, y2, x2, y2]);
      }}
      changed = true; stretched = true;
    }} else if (!s1 && s2) {{
      const nx2 = x2 + dx, ny2 = y2 + dy;
      if (Math.abs(x1 - nx2) < 0.2 || Math.abs(y1 - ny2) < 0.2) {{
        newSegs.push([x1, y1, nx2, ny2]);
      }} else {{
        newSegs.push([x1, y1, nx2, y1]);
        newSegs.push([nx2, y1, nx2, ny2]);
      }}
      changed = true; stretched = true;
    }} else {{
      newSegs.push([x1, y1, x2, y2]);
    }}
  }}
  if (changed) {{
    wiresToDelete.push(wid);
    for (const s of newSegs) segsToCreate.push(s);
    for (const lbl of (labelsByWire[wid] || [])) {{
      const shiftLbl = ptSelected(lbl.x0, lbl.y0) || !stretched;
      labelsToRecreate.push({{
        net: lbl.val,
        x: Math.round((lbl.x0 + (shiftLbl ? dx : 0)) * 100) / 100,
        y: Math.round((lbl.y0 + (shiftLbl ? dy : 0)) * 100) / 100,
      }});
    }}
    wireMovedIds.add(wid);
    if (stretched) stretchedCrossWires++;
    else movedWires++;
  }}
}}

// 2. Delete selected old wires FIRST (chunked) so component moves never rubber-band them
for (let i = 0; i < wiresToDelete.length; i += 40) {{
  try {{ await Promise.resolve(eda.sch_PrimitiveWire.delete(wiresToDelete.slice(i, i + 40))); }} catch (e) {{}}
}}

// 3. Move selected components & NetFlags/NetPorts (JLCEDA natively moves their Designator/Value/Pin children!)
let movedComponents = 0, movedFlags = 0;
const movedDesignators = [];
for (const c of allComps) {{
  const cid = String(c.getState_PrimitiveId());
  if (!selectedCompIds.has(cid)) continue;
  const nx = Math.round((Number(c.getState_X()) + dx) * 100) / 100;
  const ny = Math.round((Number(c.getState_Y()) + dy) * 100) / 100;
  c.setState_X(nx);
  c.setState_Y(ny);
  await c.done();
  const ct = selectedCompTypes[cid] || '';
  if (ct === 'netflag' || ct === 'netport') movedFlags++;
  else {{
    movedComponents++;
    const d = String(c.getState_Designator ? c.getState_Designator() : '');
    if (d) movedDesignators.push(d);
  }}
}}

// 4. Recreate moved/stretched wires (FLAT 1D [x1, y1, x2, y2]) & their attached NetLabels cleanly at new coordinates
for (const s of segsToCreate) {{
  if (Math.abs(s[0] - s[2]) < 0.2 && Math.abs(s[1] - s[3]) < 0.2) continue;
  await eda.sch_PrimitiveWire.create(s);
}}
for (const l of labelsToRecreate) {{
  await eda.sch_PrimitiveAttribute.createNetLabel(l.x, l.y, l.net);
  movedNetLabels++;
}}

// 5. Move selected zone rectangles, texts, and standalone NetLabels
let movedRects = 0, movedTexts = 0;
for (const r of allRects) {{
  if (!selectedRectIds.has(String(r.getState_PrimitiveId()))) continue;
  r.setState_TopLeftX(Math.round((Number(r.getState_TopLeftX()) + dx) * 100) / 100);
  r.setState_TopLeftY(Math.round((Number(r.getState_TopLeftY()) + dy) * 100) / 100);
  await r.done();
  movedRects++;
}}
for (const t of allTexts) {{
  if (!selectedTextIds.has(String(t.getState_PrimitiveId()))) continue;
  t.setState_X(Math.round((Number(t.getState_X()) + dx) * 100) / 100);
  t.setState_Y(Math.round((Number(t.getState_Y()) + dy) * 100) / 100);
  await t.done();
  movedTexts++;
}}
for (const item of standaloneLabels) {{
  if (!inRect(item.x0, item.y0, selBox, 2.0)) continue;
  try {{
    item.a.setState_X(Math.round((item.x0 + dx) * 100) / 100);
    item.a.setState_Y(Math.round((item.y0 + dy) * 100) / 100);
    await item.a.done();
    movedNetLabels++;
  }} catch (e) {{}}
}}

await eda.sch_Document.save();
await eda.sch_Netlist.getNetlist().catch(() => '');
await new Promise(r => setTimeout(r, 800));
const hasWiresOnPage = (await eda.sch_PrimitiveWire.getAll().catch(() => []) || []).length > 0;
const ercPassed = hasWiresOnPage ? await eda.sch_Drc.check(true, false, false) : true;
const ercDetails = (!hasWiresOnPage || ercPassed) ? [] : await eda.sch_Drc.check(true, false, true);
const overlaps = await eda.sch_Document.checkComponentOverlaps().catch(() => []);
let dumpedPins = null;
if (cfg.dumpPins) {{
  const postComps = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => []) || []).filter(Boolean);
  const compList = [];
  for (const c of postComps) {{
    const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
    if (ct === 'sheet' || ct === 'netflag' || ct === 'netport') continue;
    const ref = String(c.getState_Designator ? c.getState_Designator() : '').trim();
    if (!ref) continue;
    const pid = String(c.getState_PrimitiveId());
    const rawPins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(pid).catch(() => []);
    compList.push({{
      ref,
      pid,
      x: c.getState_X(),
      y: c.getState_Y(),
      pins: (Array.isArray(rawPins) ? rawPins : []).map(p => ({{
        num: String(p.getState_PinNumber()),
        name: String(p.getState_PinName ? p.getState_PinName() : ''),
        x: p.getState_X(),
        y: p.getState_Y(),
        rot: p.getState_Rotation ? p.getState_Rotation() : 0,
      }})),
    }});
  }}
  let curPageUuid = cfg.pageUuid;
  if (!curPageUuid) {{
    try {{ const pi = await eda.dmt_Schematic.getCurrentSchematicPageInfo(); if (pi && pi.uuid) curPageUuid = pi.uuid; }} catch (e) {{}}
  }}
  dumpedPins = {{ pageUuid: curPageUuid || '', placed_count: compList.length, components: compList }};
}}
return {{
  ok: true,
  dx, dy,
  selBox,
  movedComponents,
  movedDesignators,
  movedFlags,
  movedWires,
  stretchedCrossWires,
  movedRects,
  movedTexts,
  movedNetLabels,
  ercSkipped: !hasWiresOnPage,
  ercPassed,
  ercCount: (ercDetails || []).reduce((acc, g) => acc + (g.count || 1), 0),
  overlaps,
  dumpedPins
}};
""".strip()


def build_adjust_wire_js(
    net: str,
    delta: float,
    *,
    ref: str = "",
    page_uuid: str = "",
    min_len: float = 10.0,
) -> str:
    """Build JLCEDA Pro JS to extend (+delta) or shorten (-delta) schematic stub wires belonging to `net`
    (optionally filtered to stubs attached to component `ref`) while moving attached NetFlags/NetLabels cleanly."""
    snap_d = round(round(float(delta) / 10.0) * 10.0, 2)
    cfg_json = json.dumps(
        {
            "net": str(net or "").strip(),
            "delta": snap_d,
            "ref": str(ref or "").strip().upper(),
            "pageUuid": str(page_uuid or "").strip(),
            "minLen": max(10.0, round(float(min_len), 1)),
        },
        ensure_ascii=False,
    )
    return f"""
// Auto-generated by ESP32-Forge scripts/sch_builder.py (adjust-wire)
const cfg = {cfg_json};
if (cfg.pageUuid) {{
  const _curAs = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
  if (!_curAs || _curAs.uuid !== cfg.pageUuid) {{
    const tab = await eda.dmt_EditorControl.openDocument(cfg.pageUuid);
    await Promise.race([
      eda.dmt_EditorControl.waitForDocumentReady(tab).catch(() => {{}}),
      new Promise(r => setTimeout(r, 1500)),
    ]);
  }}
}}
const targetNetU = cfg.net.toUpperCase();
const allComps = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => []) || []).filter(Boolean);
const _asW0 = (await eda.sch_PrimitiveWire.getAll().catch(() => []) || []).filter(Boolean);
const _asSeen = new Set(_asW0.map(w => String(w.getState_PrimitiveId())));
const _asIds = (await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(() => [])) || [];
const allWires = [..._asW0];
for (const wid of _asIds) {{
  if (!_asSeen.has(String(wid))) {{
    const gw = await eda.sch_PrimitiveWire.get(wid).catch(() => null);
    if (gw) allWires.push(gw);
  }}
}}
const allAttrs = (await eda.sch_PrimitiveAttribute.getAll().catch(() => []) || []).filter(Boolean);
const allCompIds = new Set(allComps.map(c => String(c.getState_PrimitiveId())));

// Collect component pin locations & NetFlag locations
const pinPts = [];
const filterPinPts = [];
const flags = [];
for (const c of allComps) {{
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct.includes('sheet')) continue;
  if (ct === 'netflag' || ct === 'netport') {{
    const fn = String((c.getState_Net ? c.getState_Net() : '') || (c.getState_Name ? c.getState_Name() : '') || '').trim();
    flags.push({{ c, net: fn, x: Number(c.getState_X()), y: Number(c.getState_Y()) }});
    continue;
  }}
  const des = String(c.getState_Designator ? c.getState_Designator() : '').trim().toUpperCase();
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(String(c.getState_PrimitiveId())).catch(() => []);
  for (const p of (Array.isArray(pins) ? pins : [])) {{
    const pt = [Number(p.getState_X()), Number(p.getState_Y())];
    pinPts.push(pt);
    if (!cfg.ref || des === cfg.ref) filterPinPts.push(pt);
  }}
}}

// Snapshot wire-attached NetLabels
const labelsByWire = {{}};
for (const a of allAttrs) {{
  const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
  const key = String(a.getState_Key ? a.getState_Key() : '');
  const val = String(a.getState_Value ? a.getState_Value() : '').trim();
  if (key === 'Name' && val && pid && !allCompIds.has(pid)) {{
    if (!labelsByWire[pid]) labelsByWire[pid] = [];
    labelsByWire[pid].push({{ x: Number(a.getState_X()), y: Number(a.getState_Y()), net: val }});
  }}
}}

const nearAny = (x, y, pts, tol = 2.0) => pts.some(p => Math.hypot(p[0] - x, p[1] - y) <= tol);
const wiresToDelete = [];
const segsToCreate = [];
const labelsToCreate = [];
const flagMoves = [];
let adjustedWires = 0;

for (const w of allWires) {{
  const wid = String(w.getState_PrimitiveId());
  const raw = w.getState_Line ? w.getState_Line() : [];
  const flat = (Array.isArray(raw) && Array.isArray(raw[0])) ? raw.flat() : (Array.isArray(raw) ? raw : []);
  if (flat.length !== 4) continue; // Only resize clean 2-point single-segment stub wires
  const [x1, y1, x2, y2] = flat.map(Number);
  const wnet = String(w.getState_Net ? w.getState_Net() : '').trim().toUpperCase();
  const wLbls = labelsByWire[wid] || [];
  const end1Flag = flags.find(f => Math.hypot(f.x - x1, f.y - y1) <= 2.5);
  const end2Flag = flags.find(f => Math.hypot(f.x - x2, f.y - y2) <= 2.5);
  const matchedNet =
    wnet === targetNetU ||
    wLbls.some(l => l.net.toUpperCase() === targetNetU) ||
    (end1Flag && end1Flag.net.toUpperCase() === targetNetU) ||
    (end2Flag && end2Flag.net.toUpperCase() === targetNetU);
  if (!matchedNet) continue;

  const p1IsPin = nearAny(x1, y1, pinPts);
  const p2IsPin = nearAny(x2, y2, pinPts);
  if (p1IsPin === p2IsPin) continue; // Must have exactly 1 pin end and 1 free/flag/label end!
  const [ax, ay, bx, by] = p1IsPin ? [x1, y1, x2, y2] : [x2, y2, x1, y1];
  if (cfg.ref && !nearAny(ax, ay, filterPinPts)) continue;

  const vx = bx - ax, vy = by - ay;
  const curLen = Math.hypot(vx, vy);
  if (curLen < 1.0) continue;
  const newLen = Math.max(cfg.minLen, Math.round((curLen + cfg.delta) / 10) * 10);
  const ux = vx / curLen, uy = vy / curLen;
  const nbx = Math.round((ax + ux * newLen) * 10) / 10;
  const nby = Math.round((ay + uy * newLen) * 10) / 10;
  const sdx = nbx - bx, sdy = nby - by;
  if (Math.abs(sdx) < 0.1 && Math.abs(sdy) < 0.1) continue;

  wiresToDelete.push(wid);
  segsToCreate.push([ax, ay, nbx, nby]);
  for (const l of wLbls) {{
    labelsToCreate.push({{ x: Math.round((l.x + sdx) * 10) / 10, y: Math.round((l.y + sdy) * 10) / 10, net: l.net }});
  }}
  const attachedFlag = p1IsPin ? end2Flag : end1Flag;
  if (attachedFlag) {{
    flagMoves.push({{ c: attachedFlag.c, x: nbx, y: nby }});
  }}
  adjustedWires++;
}}

for (let i = 0; i < wiresToDelete.length; i += 40) {{
  try {{ await Promise.resolve(eda.sch_PrimitiveWire.delete(wiresToDelete.slice(i, i + 40))); }} catch (e) {{}}
}}
for (const s of segsToCreate) await eda.sch_PrimitiveWire.create(s);
for (const fm of flagMoves) {{
  fm.c.setState_X(fm.x);
  fm.c.setState_Y(fm.y);
  await fm.c.done();
}}
for (const l of labelsToCreate) await eda.sch_PrimitiveAttribute.createNetLabel(l.x, l.y, l.net);

await eda.sch_Document.save();
await eda.sch_Netlist.getNetlist().catch(() => '');
await new Promise(r => setTimeout(r, 600));
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercDetails = ercPassed ? [] : await eda.sch_Drc.check(true, false, true);
return {{
  ok: true,
  net: cfg.net,
  delta: cfg.delta,
  adjustedWires,
  movedFlags: flagMoves.length,
  movedLabels: labelsToCreate.length,
  ercPassed,
  ercCount: (ercDetails || []).reduce((acc, g) => acc + (g.count || 1), 0),
}};
""".strip()


def build_draw_zones_js(
    bp: Dict[str, Any],
    *,
    page_uuid: str = "",
    page_index: Optional[int] = None,
    pad: float = 30.0,
    top_pad: float = 70.0,
    gap: float = 20.0,
    skip_erc: bool = False,
) -> str:
    """Build JLCEDA Pro JS to auto-fit and draw SOLID thin-line functional zone borders + titles + notes
    strictly AFTER schematic placement/wiring visual verification and move-group adjustments."""
    sheet_size = str(bp.get("sheet_size", "A3" if len(bp.get("components", [])) >= 10 else "A4")).upper()
    eff_page_idx = int(page_index) if (page_index is not None and int(page_index) >= 1) else (
        int(bp["page_index"]) if bp.get("page_index") else 0
    )
    cfg = {
        "pageUuid": str(page_uuid or "").strip(),
        "pageIndex": eff_page_idx,
        "sheetSize": sheet_size,
        "pad": round(float(pad), 1),
        "topPad": round(float(top_pad), 1),
        "gap": round(float(gap), 1),
        "zones": bp.get("zones", []),
        "notes": bp.get("notes", []),
        "notes_origin": bp.get("notes_origin") or [70, 210],
        "skip_erc": bool(skip_erc),
    }
    cfg_json = json.dumps(cfg, ensure_ascii=False)
    return f"""
// Auto-generated by ESP32-Forge scripts/sch_builder.py (draw-zones)
const cfg = {cfg_json};
let targetPageUuid = cfg.pageUuid || '';
if (!targetPageUuid && cfg.pageIndex >= 1) {{
  const boards = (await eda.dmt_Board.getAllBoardsInfo().catch(() => [])) || [];
  const pages = (boards[0] && boards[0].schematic && Array.isArray(boards[0].schematic.page)) ? boards[0].schematic.page : [];
  if (pages.length >= cfg.pageIndex) {{
    targetPageUuid = pages[cfg.pageIndex - 1].uuid;
  }}
}}
if (targetPageUuid) {{
  const _curDzp = await eda.dmt_Schematic.getCurrentSchematicPageInfo().catch(() => null);
  const _curDzd = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
  const _actDz = (_curDzp && _curDzp.uuid) || (_curDzd && _curDzd.documentType === 1 ? _curDzd.uuid : '');
  if (_actDz !== targetPageUuid) {{
    const tab = await eda.dmt_EditorControl.openDocument(targetPageUuid);
    await Promise.race([
      eda.dmt_EditorControl.waitForDocumentReady(tab).catch(() => {{}}),
      new Promise(r => setTimeout(r, 1500)),
    ]);
    await new Promise(r => setTimeout(r, 250));
  }}
}}

if (cfg.pageUuid) {{
  const active = await eda.dmt_Schematic.getCurrentSchematicPageInfo().catch(() => null);
  if (!active || active.uuid !== cfg.pageUuid) throw new Error('Schematic page mismatch before edit');
}}
const isA3 = String(cfg.sheetSize || 'A3').toUpperCase() === 'A3';
const sheetLim = isA3 ? [30, 30, 1625, 1140] : [30, 30, 1140, 795];
const tbLim = isA3 ? [1150, 20, 1635, 185] : [665, 20, 1150, 185];
const snapDown = (v) => Math.floor(v / 10) * 10;
const snapUp = (v) => Math.ceil(v / 10) * 10;

const allComps = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => []) || []).filter(Boolean);
const _wGetAll = (await eda.sch_PrimitiveWire.getAll().catch(() => []) || []).filter(Boolean);
const _wSeen = new Set(_wGetAll.map(w => String(w.getState_PrimitiveId ? w.getState_PrimitiveId() : '')));
const allWires = [..._wGetAll];
if (typeof eda.sch_PrimitiveWire.getAllPrimitiveId === 'function' && typeof eda.sch_PrimitiveWire.get === 'function') {{
  const _wAllIds = (await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(() => [])) || [];
  for (const wid of _wAllIds) {{
    if (!_wSeen.has(String(wid))) {{
      const gw = await eda.sch_PrimitiveWire.get(wid).catch(() => null);
      if (gw) allWires.push(gw);
    }}
  }}
}}
const allAttrs = (await eda.sch_PrimitiveAttribute.getAll().catch(() => []) || []).filter(Boolean);

// Helper: query official JLCEDA Pro real graphical bounding box (body + pins + text), safe fallback if unavailable
const getRealBBox = async (primId) => {{
  try {{
    if (eda.sch_Primitive && typeof eda.sch_Primitive.getPrimitivesBBox === 'function') {{
      const b = await eda.sch_Primitive.getPrimitivesBBox([primId]);
      if (b) {{
        const x0 = b.minX ?? b.left ?? b.x;
        const y0 = b.minY ?? b.bottom ?? b.y;
        const x1 = b.maxX ?? b.right ?? (b.x !== undefined && b.width !== undefined ? b.x + b.width : undefined);
        const y1 = b.maxY ?? b.top ?? (b.y !== undefined && b.height !== undefined ? b.y + b.height : undefined);
        if ([x0, y0, x1, y1].every(v => typeof v === 'number' && Number.isFinite(v))) {{
          return [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
        }}
      }}
    }}
  }} catch (e) {{}}
  return null;
}};

// Collect live component geometries (official real BBox + pins + centers) and NetFlags
const partInfo = {{}};
const flagPts = [];
const allCompIds = new Set();
for (const c of allComps) {{
  const cid = String(c.getState_PrimitiveId());
  allCompIds.add(cid);
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct.includes('sheet')) continue;
  const cx = Number(c.getState_X ? c.getState_X() : 0);
  const cy = Number(c.getState_Y ? c.getState_Y() : 0);
  const realBb = await getRealBBox(cid);
  if (ct === 'netflag' || ct === 'netport') {{
    const net = String((c.getState_Net ? c.getState_Net() : '') || (c.getState_Name ? c.getState_Name() : '') || '');
    flagPts.push({{ x: cx, y: cy, net, bb: realBb }});
    continue;
  }}
  const des = String(c.getState_Designator ? c.getState_Designator() : '').trim().toUpperCase();
  if (!des) continue;
  const rawPins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(() => []);
  const pts = [[cx, cy]];
  for (const p of (Array.isArray(rawPins) ? rawPins : [])) {{
    pts.push([Number(p.getState_X()), Number(p.getState_Y())]);
  }}
  const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
  let bb = [Math.min(...xs) - 14, Math.min(...ys) - 20, Math.max(...xs) + 14, Math.max(...ys) + 24];
  if (realBb) {{
    bb = [Math.min(bb[0], realBb[0]), Math.min(bb[1], realBb[1]), Math.max(bb[2], realBb[2]), Math.max(bb[3], realBb[3])];
  }}
  // Some editor versions omit Name attributes from the component BBox; pad conservatively only when realBb stops tight at pins.
  let caption = String((c.getState_Name && c.getState_Name()) || '');
  if (caption.startsWith('={{')) {{
    const properties = (c.getState_OtherProperty && c.getState_OtherProperty()) || {{}};
    caption = String(properties[caption.slice(2, -1)] || properties.Value || '');
  }}
  if (!realBb || (realBb[2] - Math.max(...xs)) < 24) {{
    bb[2] = Math.max(bb[2], cx + Math.min(120, Math.max(des.length, caption.length) * 5.2));
  }}
  if (!partInfo[des]) {{
    partInfo[des] = {{ des, cx, cy, pts, bb }};
  }} else {{
    partInfo[des].pts.push(...pts);
    partInfo[des].bb = [
      Math.min(partInfo[des].bb[0], bb[0]),
      Math.min(partInfo[des].bb[1], bb[1]),
      Math.max(partInfo[des].bb[2], bb[2]),
      Math.max(partInfo[des].bb[3], bb[3]),
    ];
  }}
}}

// Extract ALL wire segments (supporting both 4-number segments and multi-vertex polylines) & standalone NetLabels
const wireSegs = [];
const pushWirePoly = (arr) => {{
  if (!Array.isArray(arr) || arr.length < 4) return;
  for (let i = 0; i + 3 < arr.length; i += 2) {{
    const x1 = Number(arr[i]), y1 = Number(arr[i + 1]), x2 = Number(arr[i + 2]), y2 = Number(arr[i + 3]);
    if ([x1, y1, x2, y2].every(Number.isFinite) && Math.hypot(x2 - x1, y2 - y1) >= 0.01) {{
      wireSegs.push([x1, y1, x2, y2]);
    }}
  }}
}};
for (const w of allWires) {{
  const raw = w.getState_Line ? w.getState_Line() : [];
  if (!Array.isArray(raw) || !raw.length) continue;
  if (Array.isArray(raw[0])) {{
    for (const sub of raw) pushWirePoly(sub);
  }} else {{
    pushWirePoly(raw);
  }}
}}
const labelPts = [];
for (const a of allAttrs) {{
  const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
  const key = String(a.getState_Key ? a.getState_Key() : '');
  const val = String(a.getState_Value ? a.getState_Value() : '').trim();
  if ((key === 'Name' || key === 'Net') && val && (!pid || !allCompIds.has(pid))) {{
    const aid = a.getState_PrimitiveId ? String(a.getState_PrimitiveId()) : '';
    const realBb = aid ? await getRealBBox(aid) : null;
    const lx = Number(a.getState_X ? a.getState_X() : 0);
    const ly = Number(a.getState_Y ? a.getState_Y() : 0);
    const rot = Number(a.getState_Rotation ? a.getState_Rotation() : 0);
    const lw = Math.max(24, val.length * 5.6);
    let bb = realBb;
    if (!bb) {{
      const isLeft = ((Math.round(rot) % 360) + 360) % 360 === 180;
      bb = isLeft ? [lx - lw, ly - 10, lx + 8, ly + 14] : [lx - 8, ly - 10, lx + lw, ly + 14];
    }}
    labelPts.push({{ x: lx, y: ly, len: val.length, val, rot, bb }});
  }}
}}

const ptSegDist = (px, py, s) => {{
  const dx = s[2] - s[0], dy = s[3] - s[1];
  const l2 = dx * dx + dy * dy;
  if (l2 < 1e-6) return Math.hypot(px - s[0], py - s[1]);
  const t = Math.max(0, Math.min(1, ((px - s[0]) * dx + (py - s[1]) * dy) / l2));
  return Math.hypot(px - (s[0] + t * dx), py - (s[1] + t * dy));
}};
const segTouchesSeg = (a, b, tol = 2.5) => (
  ptSegDist(a[0], a[1], b) < tol || ptSegDist(a[2], a[3], b) < tol ||
  ptSegDist(b[0], b[1], a) < tol || ptSegDist(b[2], b[3], a) < tol
);

// Pass 1: Assign live components to zones (explicit zone.refs first, fallback to initial rough box)
const zoneSpecs = Array.isArray(cfg.zones) ? cfg.zones : [];
const assignedRefs = new Set();
const zonePartLists = [];
const allZonePinOwners = []; // [x, y, zoneIndex]
for (let zi = 0; zi < zoneSpecs.length; zi++) {{
  const z = zoneSpecs[zi];
  const explicitRefs = Array.isArray(z.refs) ? z.refs.map(r => String(r).trim().toUpperCase()).filter(Boolean) : [];
  const zParts = [];
  if (explicitRefs.length > 0) {{
    for (const r of explicitRefs) {{
      if (partInfo[r]) {{ zParts.push(partInfo[r]); assignedRefs.add(r); }}
    }}
  }} else if (z.x !== undefined && z.y !== undefined && z.w !== undefined && z.h !== undefined) {{
    const rx0 = Number(z.x), ry1 = Number(z.y), rx1 = rx0 + Number(z.w), ry0 = ry1 - Number(z.h);
    for (const p of Object.values(partInfo)) {{
      if (assignedRefs.has(p.des)) continue;
      if (p.cx >= rx0 - 20 && p.cx <= rx1 + 20 && p.cy >= ry0 - 20 && p.cy <= ry1 + 20) {{
        zParts.push(p);
        assignedRefs.add(p.des);
      }}
    }}
  }}
  zonePartLists.push(zParts);
  for (const p of zParts) {{
    for (const pt of p.pts) allZonePinOwners.push([pt[0], pt[1], zi]);
  }}
}}

const segOwners = wireSegs.map(() => new Set());
const touchesOtherZonePin = (s, zi) => allZonePinOwners.some(po => po[2] !== zi && ptSegDist(po[0], po[1], s) < 2.5);
const zoneBoxes = [];

for (let zi = 0; zi < zoneSpecs.length; zi++) {{
  const z = zoneSpecs[zi];
  const zParts = zonePartLists[zi];
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  const seedPts = [];
  let content = null;
  for (const p of zParts) {{
    x0 = Math.min(x0, p.bb[0]); y0 = Math.min(y0, p.bb[1]);
    x1 = Math.max(x1, p.bb[2]); y1 = Math.max(y1, p.bb[3]);
    seedPts.push(...p.pts);
  }}
  // Pull in ALL connected local multi-segment wires (including T-junctions), Power/GND flags, and NetLabels via full BFS
  if (seedPts.length > 0) {{
    const attachedPts = [...seedPts];
    const usedSegs = new Set();
    let bfsChanged = true;
    let bfsIter = 0;
    while (bfsChanged && bfsIter < 14) {{
      bfsChanged = false;
      bfsIter++;
      for (let si = 0; si < wireSegs.length; si++) {{
        if (usedSegs.has(si)) continue;
        const s = wireSegs[si];
        const slen = Math.hypot(s[2] - s[0], s[3] - s[1]);
        if (slen > 260) continue;
        if (touchesOtherZonePin(s, zi)) continue;
        let hit = attachedPts.some(pt => ptSegDist(pt[0], pt[1], s) < 2.5);
        if (!hit && usedSegs.size > 0) {{
          for (const ui of usedSegs) {{
            if (segTouchesSeg(wireSegs[ui], s, 2.5)) {{ hit = true; break; }}
          }}
        }}
        if (hit) {{
          usedSegs.add(si);
          segOwners[si].add(zi);
          bfsChanged = true;
          x0 = Math.min(x0, s[0], s[2]); y0 = Math.min(y0, s[1], s[3]);
          x1 = Math.max(x1, s[0], s[2]); y1 = Math.max(y1, s[1], s[3]);
          attachedPts.push([s[0], s[1]], [s[2], s[3]]);
        }}
      }}
    }}
    for (const f of flagPts) {{
      const nearFlag = attachedPts.some(pt => Math.hypot(pt[0] - f.x, pt[1] - f.y) < 18) ||
        Array.from(usedSegs).some(si => ptSegDist(f.x, f.y, wireSegs[si]) < 12);
      if (nearFlag) {{
        const fw = Math.max(24, f.net.length * 5.0);
        let fx0 = f.x - fw / 2, fx1 = f.x + fw / 2, fy0 = f.y - 30, fy1 = f.y + 26;
        if (f.bb) {{
          fx0 = Math.min(fx0, f.bb[0]); fy0 = Math.min(fy0, f.bb[1]);
          fx1 = Math.max(fx1, f.bb[2]); fy1 = Math.max(fy1, f.bb[3]);
        }}
        f._bb = [fx0, fy0, fx1, fy1];
        x0 = Math.min(x0, fx0); x1 = Math.max(x1, fx1);
        y0 = Math.min(y0, fy0); y1 = Math.max(y1, fy1);
      }}
    }}
    for (const lb of labelPts) {{
      const nearLbl = attachedPts.some(pt => Math.hypot(pt[0] - lb.x, pt[1] - lb.y) < 18) ||
        Array.from(usedSegs).some(si => ptSegDist(lb.x, lb.y, wireSegs[si]) < 12);
      if (nearLbl) {{
        x0 = Math.min(x0, lb.bb[0]); x1 = Math.max(x1, lb.bb[2]);
        y0 = Math.min(y0, lb.bb[1]); y1 = Math.max(y1, lb.bb[3]);
      }}
    }}
    content = [x0, y0, x1, y1];
    x0 = Math.max(sheetLim[0], snapDown(x0 - cfg.pad));
    y0 = Math.max(sheetLim[1], snapDown(y0 - cfg.pad));
    x1 = Math.min(sheetLim[2], snapUp(x1 + cfg.pad));
    y1 = Math.min(sheetLim[3], snapUp(y1 + cfg.topPad));
  }} else if (z.x !== undefined && z.y !== undefined && z.w !== undefined && z.h !== undefined) {{
    x0 = Number(z.x); y1 = Number(z.y); x1 = x0 + Number(z.w); y0 = y1 - Number(z.h);
  }} else {{
    continue;
  }}
  // Keep strictly clear of bottom-right title block
  if (x1 > tbLim[0] && y0 < tbLim[3]) {{
    if (y0 >= tbLim[3] - 40) y0 = snapUp(tbLim[3] + 10);
    else x1 = snapDown(tbLim[0] - 10);
  }}
  zoneBoxes.push({{
    idx: zi, content,
    title: String(z.title || ''),
    color: String(z.color || '#2563EB'),
    refs: zParts.map(p => p.des),
    x0, y0, x1, y1,
  }});
}}

// Identify true cross-zone bridge wires (connect >= 2 distinct zones' pins); only those may cross a border perpendicularly.
const isCrossZoneSeg = wireSegs.map((s, si) => {{
  if (segOwners[si].size >= 2) return true;
  const hitZones = new Set();
  for (const po of allZonePinOwners) {{
    if (ptSegDist(po[0], po[1], s) < 2.5) hitZones.add(po[2]);
  }}
  return hitZones.size >= 2;
}});
const obstacleBoxes = [];
for (const lb of labelPts) {{ if (lb.bb) obstacleBoxes.push(lb.bb); }}
for (const f of flagPts) {{
  if (f._bb) obstacleBoxes.push(f._bb);
  else if (f.bb) obstacleBoxes.push(f.bb);
  else obstacleBoxes.push([f.x - 14, f.y - 26, f.x + 14, f.y + 22]);
}}

// Exact edge-vs-wire & edge-vs-label/flag collision scorer
const evalEdgeCollision = (axis, pos, spanA, spanB) => {{
  const sMin = Math.min(spanA, spanB), sMax = Math.max(spanA, spanB);
  let penalty = 0;
  let hits = 0;
  for (let si = 0; si < wireSegs.length; si++) {{
    const s = wireSegs[si];
    const crossOk = isCrossZoneSeg[si];
    const wx0 = Math.min(s[0], s[2]), wx1 = Math.max(s[0], s[2]);
    const wy0 = Math.min(s[1], s[3]), wy1 = Math.max(s[1], s[3]);
    if (axis === 'x') {{
      // Vertical border at x = pos, y in [sMin, sMax]
      if (Math.abs(s[0] - s[2]) < 0.5) {{
        // Collinear vertical wire overlapping border
        if (Math.abs(s[0] - pos) < 6 && wy1 >= sMin - 2 && wy0 <= sMax + 2) {{
          penalty += 1000;
          hits++;
        }}
      }} else if (wx0 - 1.5 <= pos && pos <= wx1 + 1.5) {{
        const t = Math.max(0, Math.min(1, (pos - s[0]) / (s[2] - s[0])));
        const yAt = s[1] + t * (s[3] - s[1]);
        if (yAt >= sMin - 1.5 && yAt <= sMax + 1.5) {{
          if (!crossOk) {{ penalty += 500; hits++; }}
          else if (Math.abs(s[0] - pos) < 3 || Math.abs(s[2] - pos) < 3) {{ penalty += 30; }}
        }}
      }}
    }} else {{
      // Horizontal border at y = pos, x in [sMin, sMax]
      if (Math.abs(s[1] - s[3]) < 0.5) {{
        // Collinear horizontal wire overlapping border
        if (Math.abs(s[1] - pos) < 6 && wx1 >= sMin - 2 && wx0 <= sMax + 2) {{
          penalty += 1000;
          hits++;
        }}
      }} else if (wy0 - 1.5 <= pos && pos <= wy1 + 1.5) {{
        const t = Math.max(0, Math.min(1, (pos - s[1]) / (s[3] - s[1])));
        const xAt = s[0] + t * (s[2] - s[0]);
        if (xAt >= sMin - 1.5 && xAt <= sMax + 1.5) {{
          if (!crossOk) {{ penalty += 500; hits++; }}
          else if (Math.abs(s[1] - pos) < 3 || Math.abs(s[3] - pos) < 3) {{ penalty += 30; }}
        }}
      }}
    }}
  }}
  for (const ob of obstacleBoxes) {{
    if (axis === 'x') {{
      if (ob[0] - 2 <= pos && pos <= ob[2] + 2 && ob[3] >= sMin - 2 && ob[1] <= sMax + 2) {{
        penalty += 400;
        hits++;
      }}
    }} else {{
      if (ob[1] - 2 <= pos && pos <= ob[3] + 2 && ob[2] >= sMin - 2 && ob[0] <= sMax + 2) {{
        penalty += 400;
        hits++;
      }}
    }}
  }}
  return {{ penalty, hits }};
}};

const boxClearOfOthers = (cand, selfBox, minGap) => {{
  if (cand.x1 - cand.x0 < 60 || cand.y1 - cand.y0 < 60) return false;
  if (cand.x0 < sheetLim[0] || cand.y0 < sheetLim[1] || cand.x1 > sheetLim[2] || cand.y1 > sheetLim[3]) return false;
  if (cand.x1 > tbLim[0] && cand.y0 < tbLim[3]) return false;
  for (const q of zoneBoxes) {{
    if (q === selfBox) continue;
    const sep = (cand.x1 + minGap <= q.x0) || (q.x1 + minGap <= cand.x0) ||
                (cand.y1 + minGap <= q.y0) || (q.y1 + minGap <= cand.y0);
    if (!sep) return false;
  }}
  return true;
}};

// Resolve pairwise zone-box conflicts using content- & wire-aware corridor splitting (never blindly slice wires!)
for (let pass = 0; pass < 3; pass++) {{
  let changed = false;
  for (let i = 0; i < zoneBoxes.length; i++) {{
    for (let j = i + 1; j < zoneBoxes.length; j++) {{
      const a = zoneBoxes[i], b = zoneBoxes[j];
      const ox = Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0);
      const oy = Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0);
      if (ox > -cfg.gap && oy > -cfg.gap) {{
        // Prefer splitting along the axis where real contents are already separated
        let splitX = ox < oy;
        if (a.content && b.content) {{
          const cgx = Math.max(b.content[0] - a.content[2], a.content[0] - b.content[2]);
          const cgy = Math.max(b.content[1] - a.content[3], a.content[1] - b.content[3]);
          if (cgx > 0 && cgy <= 0) splitX = true;
          else if (cgy > 0 && cgx <= 0) splitX = false;
          else if (cgx > 0 && cgy > 0) splitX = cgx >= cgy;
        }}
        if (splitX) {{
          const L = (a.x0 + a.x1) <= (b.x0 + b.x1) ? a : b;
          const R = L === a ? b : a;
          const cL = L.content ? L.content[2] : L.x0 + 40;
          const cR = R.content ? R.content[0] : R.x1 - 40;
          const corridor = cR - cL;
          const effGap = corridor >= cfg.gap + 16 ? cfg.gap : (corridor >= 16 ? 10 : Math.min(cfg.gap, 10));
          const lo = cL + 6 + effGap / 2;
          const hi = cR - 6 - effGap / 2;
          const ideal = (cL + cR) / 2;
          const cands = new Set();
          if (lo <= hi) {{
            for (let m = Math.ceil(lo / 10) * 10; m <= Math.floor(hi / 10) * 10; m += 10) cands.add(m);
            cands.add(Math.round(((lo + hi) / 2) / 10) * 10);
          }} else {{
            const baseMid = Math.round(((L.x1 + R.x0) / 2) / 10) * 10;
            for (const d of [-20, -10, 0, 10, 20]) cands.add(baseMid + d);
          }}
          let bestM = Math.round(ideal / 10) * 10;
          let bestScore = Infinity;
          for (const m of cands) {{
            const lx1 = m - effGap / 2, rx0 = m + effGap / 2;
            if (lx1 - L.x0 < 60 || R.x1 - rx0 < 60) continue;
            const pL = evalEdgeCollision('x', lx1, L.y0, L.y1).penalty;
            const pR = evalEdgeCollision('x', rx0, R.y0, R.y1).penalty;
            const clipPen = (lx1 < cL + 2 ? (cL + 2 - lx1) * 40 : 0) + (rx0 > cR - 2 ? (rx0 - (cR - 2)) * 40 : 0);
            const sc = pL + pR + clipPen + Math.abs(m - ideal) * 0.1;
            if (sc < bestScore) {{ bestScore = sc; bestM = m; }}
          }}
          const newLx1 = Math.max(L.x0 + 60, bestM - effGap / 2);
          const newRx0 = Math.min(R.x1 - 60, bestM + effGap / 2);
          if (Math.abs(L.x1 - newLx1) > 0.1 || Math.abs(R.x0 - newRx0) > 0.1) {{
            L.x1 = newLx1;
            R.x0 = newRx0;
            changed = true;
          }}
        }} else {{
          const B = (a.y0 + a.y1) <= (b.y0 + b.y1) ? a : b;
          const T = B === a ? b : a;
          const cB = B.content ? B.content[3] : B.y1 - 40;
          const cT = T.content ? T.content[1] : T.y0 + 40;
          const corridor = cT - cB;
          const effGap = corridor >= cfg.gap + 44 ? cfg.gap : (corridor >= 40 ? 10 : Math.min(cfg.gap, 10));
          const titleNeed = corridor >= 50 ? 34 : Math.max(18, Math.floor((corridor - effGap - 8)));
          const lo = cB + titleNeed + effGap / 2;
          const hi = cT - 6 - effGap / 2;
          const ideal = (lo <= hi) ? (lo + hi) / 2 : (cB + cT) / 2;
          const cands = new Set();
          if (lo <= hi) {{
            for (let m = Math.ceil(lo / 10) * 10; m <= Math.floor(hi / 10) * 10; m += 10) cands.add(m);
            cands.add(Math.round(ideal / 10) * 10);
          }} else {{
            const baseMid = Math.round(((B.y1 + T.y0) / 2) / 10) * 10;
            for (const d of [-20, -10, 0, 10, 20]) cands.add(baseMid + d);
          }}
          let bestM = Math.round(ideal / 10) * 10;
          let bestScore = Infinity;
          for (const m of cands) {{
            const by1 = m - effGap / 2, ty0 = m + effGap / 2;
            if (by1 - B.y0 < 60 || T.y1 - ty0 < 60) continue;
            const pB = evalEdgeCollision('y', by1, B.x0, B.x1).penalty;
            const pT = evalEdgeCollision('y', ty0, T.x0, T.x1).penalty;
            const clipPen = (by1 < cB + 22 ? (cB + 22 - by1) * 40 : 0) + (ty0 > cT - 2 ? (ty0 - (cT - 2)) * 40 : 0);
            const sc = pB + pT + clipPen + Math.abs(m - ideal) * 0.1;
            if (sc < bestScore) {{ bestScore = sc; bestM = m; }}
          }}
          const newBy1 = Math.max(B.y0 + 60, bestM - effGap / 2);
          const newTy0 = Math.min(T.y1 - 60, bestM + effGap / 2);
          if (Math.abs(B.y1 - newBy1) > 0.1 || Math.abs(T.y0 - newTy0) > 0.1) {{
            B.y1 = newBy1;
            T.y0 = newTy0;
            changed = true;
          }}
        }}
      }}
    }}
  }}
  if (!changed) break;
}}

// Recover padding lost during neighbor splits AND auto-nudge any border that still hits a wire/label into free grid space
for (const z of zoneBoxes) {{
  if (!z.content) continue;
  const [l, b, r, t] = z.content;
  const candidate = {{
    x0: Math.min(z.x0, snapDown(l - 8)), x1: Math.max(z.x1, snapUp(r + 8)),
    y0: Math.min(z.y0, snapDown(b - 8)), y1: Math.max(z.y1, snapUp(t + 36)),
  }};
  if (boxClearOfOthers(candidate, z, cfg.gap)) Object.assign(z, candidate);
}}

for (let nudgePass = 0; nudgePass < 2; nudgePass++) {{
  let nudgedAny = false;
  for (const z of zoneBoxes) {{
    const edgeSpecs = [
      {{ key: 'x0', axis: 'x', dir: -1, span: () => [z.y0, z.y1], minBound: () => z.content ? z.content[0] - 6 : null }},
      {{ key: 'x1', axis: 'x', dir:  1, span: () => [z.y0, z.y1], minBound: () => z.content ? z.content[2] + 6 : null }},
      {{ key: 'y0', axis: 'y', dir: -1, span: () => [z.x0, z.x1], minBound: () => z.content ? z.content[1] - 6 : null }},
      {{ key: 'y1', axis: 'y', dir:  1, span: () => [z.x0, z.x1], minBound: () => z.content ? z.content[3] + 32 : null }},
    ];
    for (const es of edgeSpecs) {{
      const [sA, sB] = es.span();
      const curPos = z[es.key];
      const curEval = evalEdgeCollision(es.axis, curPos, sA, sB);
      const bound = es.minBound();
      const clipped = bound !== null && ((es.dir < 0 && curPos > bound) || (es.dir > 0 && curPos < bound));
      if (curEval.penalty === 0 && !clipped) continue;
      let bestPos = curPos;
      let bestScore = curEval.penalty + (clipped ? 250 : 0);
      for (const step of [10, 20, 30, 40, 50, 60, -10, -20]) {{
        const pos = curPos + es.dir * step;
        const cand = {{ x0: z.x0, y0: z.y0, x1: z.x1, y1: z.y1 }};
        cand[es.key] = pos;
        // Require >= 10 mil hard clearance from every other zone box; prefer >= cfg.gap
        if (!boxClearOfOthers(cand, z, 10)) continue;
        // Never shrink inward across own content
        if (step < 0 && bound !== null && ((es.dir < 0 && pos > bound) || (es.dir > 0 && pos < bound))) continue;
        const ev = evalEdgeCollision(es.axis, pos, sA, sB);
        const stillClipped = bound !== null && ((es.dir < 0 && pos > bound) || (es.dir > 0 && pos < bound));
        const tightGapPen = boxClearOfOthers(cand, z, cfg.gap) ? 0 : 15;
        const sc = ev.penalty + (stillClipped ? 250 : 0) + tightGapPen + Math.abs(step) * 0.2;
        if (sc < bestScore) {{
          bestScore = sc;
          bestPos = pos;
        }}
      }}
      if (Math.abs(bestPos - curPos) > 0.1) {{
        z[es.key] = bestPos;
        nudgedAny = true;
      }}
    }}
  }}
  if (!nudgedAny) break;
}}

// Delete old rectangles and texts before drawing finalized crisp solid-line zone frames
for (const api of [eda.sch_PrimitiveRectangle, eda.sch_PrimitiveText]) {{
  try {{
    const items = (await api.getAll().catch(() => []) || []).filter(Boolean);
    const ids = items.map(i => (i.getState_PrimitiveId ? i.getState_PrimitiveId() : null)).filter(Boolean);
    if (ids.length) await api.delete(ids);
  }} catch (e) {{}}
}}

// Keep the full engineering description in the blueprint. Only shorten
// the rendered heading if it cannot fit after the final box separation.
const titleWidth = text => Array.from(text).reduce((w, ch) =>
  w + (ch.codePointAt(0) > 255 ? 16 : /[MW@]/.test(ch) ? 14 : 10), 0);
const drawnZones = [];
const zone_overflows = [];
let wireBorderCrossings = 0;
let zoneBoxOverlaps = 0;
for (let i = 0; i < zoneBoxes.length; i++) {{
  const a = zoneBoxes[i];
  for (let j = i + 1; j < zoneBoxes.length; j++) {{
    const b = zoneBoxes[j];
    if (Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0) > -1 && Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0) > -1) {{
      zoneBoxOverlaps++;
      zone_overflows.push({{ kind: 'zone_box_overlap', zones: [a.title, b.title] }});
    }}
  }}
}}
for (let i = 0; i < flagPts.length; i++) {{
  const a = flagPts[i];
  for (const b of flagPts.slice(i + 1)) {{
    if (Math.abs(a.x - b.x) < 20 && Math.abs(a.y - b.y) < 10 && a.net === b.net)
      zone_overflows.push({{kind: 'flag_overlap', net: a.net, positions: [[a.x,a.y],[b.x,b.y]]}});
  }}
}}
for (const zb of zoneBoxes) {{
  const w = Math.max(60, Math.round((zb.x1 - zb.x0) * 10) / 10);
  const h = Math.max(60, Math.round((zb.y1 - zb.y0) * 10) / 10);
  await eda.sch_PrimitiveRectangle.create(zb.x0, zb.y1, w, h, 0, 0, zb.color, 'none', 1, 0, 'none');
  const tx = zb.x0 + 15;
  const ty = zb.y1 - 22;
  if (zb.content) {{
    const [left, bottom, right, top] = zb.content;
    if (left < zb.x0 - 2 || bottom < zb.y0 - 2 || right > zb.x1 + 2 || top > zb.y1 - 20)
      zone_overflows.push({{zone: zb.title, kind: 'content_clipped', bounds: zb.content}});
  }}
  let displayTitle = zb.title;
  if (zb.title) {{
    const budget = w - 30;
    const suffix = (zb.title.match(/ [(][0-9]+[)]$/) || [''])[0];
    const category = zb.title.split(/[：:（(]/)[0].trim();
    const short = (category === '交互' && zb.title.includes('触摸') ? '触摸按键接口' : category) + suffix;
    if (titleWidth(displayTitle) > budget) displayTitle = short;
    if (titleWidth(displayTitle) > budget) {{
      const chars = Array.from(category);
      while (chars.length && titleWidth(chars.join('') + '…' + suffix) > budget) chars.pop();
      displayTitle = chars.length ? chars.join('') + '…' + suffix : '#' + (zb.idx + 1);
      if (!chars.length) zone_overflows.push({{zone: zb.title, kind: 'title_too_wide', width: w}});
    }}
    const text = await eda.sch_PrimitiveText.create(tx, ty, displayTitle, 0, zb.color, null, 15, true, false, false);
    const tb = text && text.getState_PrimitiveId ? await getRealBBox(text.getState_PrimitiveId()) : null;
    if (tb && (tb[0] < zb.x0 - 2 || tb[2] > zb.x1 + 2 || tb[3] > zb.y1 + 2 || tb[1] < zb.y0 - 2))
      zone_overflows.push({{zone: zb.title, kind: 'title_bbox', bounds: tb}});
  }}
  drawnZones.push({{ title: zb.title, displayTitle, x: zb.x0, y: zb.y1, w, h, tx, ty, refs: zb.refs }});
  // Verify finalized border edges against ALL local wires and NetLabels/NetFlags
  const finalEdges = [
    ['x0', 'x', zb.x0, zb.y0, zb.y1,  20,  0],
    ['x1', 'x', zb.x1, zb.y0, zb.y1, -20,  0],
    ['y0', 'y', zb.y0, zb.x0, zb.x1,   0,  20],
    ['y1', 'y', zb.y1, zb.x0, zb.x1,   0, -20],
  ];
  for (const [ename, axis, pos, sA, sB, hDx, hDy] of finalEdges) {{
    const ev = evalEdgeCollision(axis, pos, sA, sB);
    if (ev.hits > 0) {{
      wireBorderCrossings += ev.hits;
      // Pick the zone member nearest to the colliding border so sch_recovery.heal can shift it inward if needed
      let nearestRef = '';
      let bestDist = Infinity;
      for (const r of (zb.refs || [])) {{
        const p = partInfo[r];
        if (!p) continue;
        const d = ename === 'x0' ? Math.abs(p.bb[0] - pos) :
                  ename === 'x1' ? Math.abs(p.bb[2] - pos) :
                  ename === 'y0' ? Math.abs(p.bb[1] - pos) : Math.abs(p.bb[3] - pos);
        if (d < bestDist) {{ bestDist = d; nearestRef = r; }}
      }}
      const rec = {{ kind: 'wire_border_overlap', zone: zb.title, edge: ename, hits: ev.hits }};
      if (nearestRef) {{
        rec.ref = nearestRef;
        rec.suggested_move_group = {{ dx: hDx, dy: hDy }};
      }}
      zone_overflows.push(rec);
    }}
  }}
  // Detect any component whose real BBox still overflows its finalized blue zone border (e.g. after box split)
  // and emit exact 10-mil-snapped move-group dx/dy hint for Tier-1 visual polish!
  for (const r of (zb.refs || [])) {{
    const p = partInfo[r];
    if (!p) continue;
    const ovL = Math.max(0, zb.x0 + 8 - p.bb[0]);
    const ovR = Math.max(0, p.bb[2] - (zb.x1 - 8));
    const ovB = Math.max(0, zb.y0 + 8 - p.bb[1]);
    const ovT = Math.max(0, p.bb[3] - (zb.y1 - 36));
    if (ovL > 0 || ovR > 0 || ovB > 0 || ovT > 0) {{
      const dxHint = ovL > 0 ? Math.ceil(ovL / 10) * 10 : (ovR > 0 ? -Math.ceil(ovR / 10) * 10 : 0);
      const dyHint = ovB > 0 ? Math.ceil(ovB / 10) * 10 : (ovT > 0 ? -Math.ceil(ovT / 10) * 10 : 0);
      zone_overflows.push({{
        zone: zb.title,
        ref: r,
        overflow: {{ left: Math.round(ovL), right: Math.round(ovR), bottom: Math.round(ovB), top: Math.round(ovT) }},
        suggested_move_group: {{ dx: dxHint, dy: dyHint }},
      }});
    }}
  }}
}}

let [nx, ny] = cfg.notes_origin || [70, 210];
for (const line of (cfg.notes || [])) {{
  await eda.sch_PrimitiveText.create(nx, ny, String(line), 0, '#202020', null, 11, false, false, false);
  ny -= 20;
}}

await eda.sch_Document.save();
if (cfg.skip_erc) {{
  return {{
    ok: true,
    drawnCount: drawnZones.length,
    drawnZones,
    zone_overflows,
    wireBorderCrossings,
    zoneBoxOverlaps,
    ercPassed: true,
    electricalErcPassed: true,
    ercSkipped: true,
    ercCount: 0,
  }};
}}
await eda.sch_Netlist.getNetlist().catch(() => '');
await new Promise(r => setTimeout(r, 600));
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercDetails = ercPassed ? [] : await eda.sch_Drc.check(true, false, true);
const nonCosmeticErc = (ercDetails || []).filter(g => {{
  const rule = String((g && g.rule) || '').toUpperCase();
  const typ = String((g && g.type) || '').toLowerCase();
  if ((rule === 'ATTRMATCHCODE' || rule === 'NETOBJECTONGRID') && typ !== 'error' && typ !== 'fatal') return false;
  return true;
}});
return {{
  ok: true,
  drawnCount: drawnZones.length,
  drawnZones,
  zone_overflows,
  wireBorderCrossings,
  zoneBoxOverlaps,
  ercPassed,
  electricalErcPassed: nonCosmeticErc.length === 0,
  ercCount: (ercDetails || []).reduce((acc, g) => acc + (g.count || 1), 0),
}};
""".strip()


def build_reposition_js(
    bp: Dict[str, Any],
    *,
    page_index: int = 1,
    page_uuid: str = "",
    clear_wires: bool = True,
) -> str:
    """Build ultra-fast (~2-3s) JLCEDA Pro JS to reposition ALREADY-PLACED schematic components in-place
    to match updated coordinates from `sch_placer.py auto` (ZERO deleting components, ZERO cloud library re-fetching!),
    safely clearing any stale wires/NetFlags/NetLabels on the current sheet first so repositioning NEVER leaves
    detached SHOWDANDLING / FLAGTONET artifacts, and immediately re-dumping fresh live pin coordinates JSON!"""
    targets = [
        {
            "ref": str(c["ref"]),
            "x": float(c["x"]),
            "y": float(c["y"]),
            "rot": int(c.get("rot", 0)),
            "mirror": bool(c.get("mirror", False)),
        }
        for c in bp.get("components", [])
    ]
    cfg_json = json.dumps(
        {
            "pageIndex": int(page_index or 1),
            "pageUuid": str(page_uuid or ""),
            "sheetSize": str(bp.get("sheet_size", "A3" if len(targets) >= 10 else "A4")).upper(),
            "clearWires": bool(clear_wires),
            "targets": targets,
        },
        ensure_ascii=False,
    )
    return f"""
// Auto-generated by ESP32-Forge scripts/sch_builder.py (reposition - 3s in-place move!)
const cfg = {cfg_json};
let targetPageUuid = cfg.pageUuid || '';
if (!targetPageUuid) {{
  const boards = (await eda.dmt_Board.getAllBoardsInfo().catch(() => [])) || [];
  const pages = (boards[0] && boards[0].schematic && Array.isArray(boards[0].schematic.page)) ? boards[0].schematic.page : [];
  if (pages.length >= cfg.pageIndex) {{
    targetPageUuid = pages[cfg.pageIndex - 1].uuid;
  }}
}}
if (targetPageUuid) {{
  const _curRpp = await eda.dmt_Schematic.getCurrentSchematicPageInfo().catch(() => null);
  const _curRpd = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
  const _actRp = (_curRpp && _curRpp.uuid) || (_curRpd && _curRpd.documentType === 1 ? _curRpd.uuid : '');
  if (_actRp !== targetPageUuid) {{
    const _tRp = await eda.dmt_EditorControl.openDocument(targetPageUuid).catch(() => null);
    if (_tRp) await Promise.race([eda.dmt_EditorControl.waitForDocumentReady(_tRp).catch(() => {{}}), new Promise(r => setTimeout(r, 1500))]);
    await new Promise(r => setTimeout(r, 250));
  }}
}}
if (cfg.pageUuid) {{
  const active = await eda.dmt_Schematic.getCurrentSchematicPageInfo().catch(() => null);
  if (!active || active.uuid !== cfg.pageUuid) throw new Error('Schematic page mismatch before edit');
}}
// Safely clear ALL stale wires (via getAllPrimitiveId so legacy ghost wires are 100% cleared!),
// zone boxes, orphan NetLabels, and NetFlags on THIS sheet before moving components
// so repositioning an already-wired sheet NEVER rubber-bands wires or leaves SHOWDANDLING / FLAGTONET artifacts!
let clearedWires = 0;
if (cfg.clearWires) {{
  try {{
    const wIds = (await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(() => [])) || [];
    for (let i = 0; i < wIds.length; i += 40) {{
      try {{ await Promise.resolve(eda.sch_PrimitiveWire.delete(wIds.slice(i, i + 40))); }} catch (e) {{}}
    }}
    clearedWires = wIds.length;
  }} catch (e) {{}}
  try {{
    const rects = (await eda.sch_PrimitiveRectangle.getAll().catch(() => [])) || [];
    const rIds = rects.map(i => i.getState_PrimitiveId());
    for (let i = 0; i < rIds.length; i += 40) {{
      try {{ await Promise.resolve(eda.sch_PrimitiveRectangle.delete(rIds.slice(i, i + 40))); }} catch (e) {{}}
    }}
  }} catch (e) {{}}
  const curComps = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => [])) || [];
  const compIds = new Set(curComps.filter(Boolean).map(c => String(c.getState_PrimitiveId())));
  try {{
    const allAttrs = (await eda.sch_PrimitiveAttribute.getAll().catch(() => [])) || [];
    const oldNetLabels = allAttrs.filter(a => {{
      const k = String(a.getState_Key ? a.getState_Key() : '');
      const p = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
      return k === 'Name' && (!p || !compIds.has(p));
    }}).map(a => a.getState_PrimitiveId());
    for (let i = 0; i < oldNetLabels.length; i += 40) {{
      try {{ await Promise.resolve(eda.sch_PrimitiveAttribute.delete(oldNetLabels.slice(i, i + 40))); }} catch (e) {{}}
    }}
  }} catch (e) {{}}
  const oldFlags = curComps.filter(c => {{
    const ct = String(c && c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
    return ct === 'netflag' || ct === 'netport';
  }}).map(c => c.getState_PrimitiveId());
  for (let i = 0; i < oldFlags.length; i += 40) {{
    try {{ await Promise.resolve(eda.sch_PrimitiveComponent.delete(oldFlags.slice(i, i + 40))); }} catch (e) {{}}
  }}
}}
const byRef = new Map();
for (const t of cfg.targets) byRef.set(t.ref.toUpperCase(), t);
// Scope strictly to CURRENT schematic page (allSchematicPages = false) for multi-sheet safety!
const allComps = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => [])) || [];
let movedCount = 0;
const missingRefs = [];
const matchedSet = new Set();
const errs = [];
for (const c of allComps) {{
  if (!c) continue;
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct === 'sheet' || ct === 'netflag' || ct === 'netport') continue;
  const des = String(c.getState_Designator ? c.getState_Designator() : '').trim();
  const t = byRef.get(des.toUpperCase());
  if (!t) continue;
  matchedSet.add(des.toUpperCase());
  try {{
    if (c.setState_X) c.setState_X(t.x);
    if (c.setState_Y) c.setState_Y(t.y);
    if (c.setState_Rotation) c.setState_Rotation(t.rot);
    if (c.setState_Mirror) c.setState_Mirror(Boolean(t.mirror));
    if (c.done) await c.done();
    movedCount++;
  }} catch (e) {{
    errs.push(des + ': ' + (e && e.message ? e.message : String(e)));
  }}
}}
for (const t of cfg.targets) {{
  if (!matchedSet.has(t.ref.toUpperCase())) missingRefs.push(t.ref);
}}
await eda.sch_Document.save().catch(() => {{}});
await new Promise(r => setTimeout(r, 250));
// Dump fresh pin coordinates immediately after repositioning (current page only)
const components = [];
const freshComps = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => [])) || [];
for (const c of freshComps) {{
  if (!c) continue;
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct === 'sheet' || ct === 'netflag' || ct === 'netport') continue;
  const des = String(c.getState_Designator ? c.getState_Designator() : '').trim();
  if (!byRef.has(des.toUpperCase())) continue;
  const cid = c.getState_PrimitiveId ? c.getState_PrimitiveId() : '';
  const rawPins = (cid ? await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(() => []) : []) || [];
  const pins = rawPins.filter(Boolean).map(p => ({{
    num: String(p.getState_PinNumber ? p.getState_PinNumber() : ''),
    name: String(p.getState_PinName ? p.getState_PinName() : ''),
    x: Number(p.getState_X ? p.getState_X() : 0),
    y: Number(p.getState_Y ? p.getState_Y() : 0),
    rot: Number(p.getState_Rotation ? p.getState_Rotation() : 0),
  }}));
  components.push({{
    ref: des,
    x: Number(c.getState_X ? c.getState_X() : 0),
    y: Number(c.getState_Y ? c.getState_Y() : 0),
    rot: Number(c.getState_Rotation ? c.getState_Rotation() : 0),
    pins,
  }});
}}
const pi = await eda.dmt_Schematic.getCurrentSchematicPageInfo().catch(() => null);
return {{
  ok: errs.length === 0,
  pageUuid: (pi && pi.uuid) || targetPageUuid,
  sheet_size: cfg.sheetSize,
  cleared_wires: clearedWires,
  moved_count: movedCount,
  missing_refs: missingRefs,
  errors: errs.slice(0, 20),
  components,
}};
""".strip()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Zero-JS Fast Schematic Builder for JLCEDA Pro")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pl = sub.add_parser("place", help="Batch-place all schematic components & dump exact live pin coordinates (auto-creates new page when --page-index >= 2)")
    p_pl.add_argument("--blueprint", required=True, help="Path to sch_blueprint.json")
    p_pl.add_argument("--page-index", type=int, default=1, help="1-based schematic page index (auto-creates missing schematic sheets when >= 2)")
    p_pl.add_argument("--page-name", default="", help="Optional schematic page name when creating/placing multi-sheet schematics")
    p_pl.add_argument("--append", action="store_true", help="Keep existing components on the sheet instead of idempotently wiping them first")
    p_pl.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_pl.add_argument("--pins-out", help="Path to save live dumped pin coordinates JSON")
    p_pl.add_argument("--dry-run", help="Write generated JS to this path without invoking EDA")

    p_rp = sub.add_parser("reposition", help="Ultra-fast (~3s) in-place update of already-placed component coordinates after `sch_placer.py auto` (ZERO deleting or re-fetching LCSC parts!)")
    p_rp.add_argument("--blueprint", required=True, help="Path to updated sch_blueprint.json")
    p_rp.add_argument("--page-index", type=int, default=1, help="1-based schematic page index (default 1)")
    p_rp.add_argument("--page-uuid", default="", help="Optional explicit schematic page UUID")
    p_rp.add_argument("--keep-wires", action="store_true", help="Keep existing wires/NetFlags when repositioning (default clears stale wires to prevent SHOWDANDLING)")
    p_rp.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_rp.add_argument("--pins-out", help="Path to save refreshed live pin coordinates JSON")
    p_rp.add_argument("--dry-run", help="Write generated JS to this path without invoking EDA")

    p_wr = sub.add_parser("wire", help="Compile & inject orthogonal wires, Power/GND flags, labels, NC, solid zones & title block")
    p_wr.add_argument("--blueprint", required=True, help="Path to sch_blueprint.json")
    p_wr.add_argument("--pins", required=True, help="Path to pins.json produced by `place` or `reposition`")
    p_wr.add_argument("--no-zones", action="store_true", help="Skip drawing blue zone borders & notes (visual-first workflow: inspect/move-group first, then run `draw-zones`)")
    p_wr.add_argument("--auto-nc", action="store_true", help="Automatically mark all unconnected multi-pin IC/connector pins as NC to prevent ERC floating-pin errors")
    p_wr.add_argument("--skip-erc", action="store_true", help="Skip redundant full-project ERC on intermediate multi-sheet pages (faster 4-6 sheet builds)")
    p_wr.add_argument("--stub-len", type=float, default=None, help="Global cross-label wire stub length in mil (10..120, default 30)")
    p_wr.add_argument("--power-len", type=float, default=None, help="Global Power NetFlag wire stem length in mil (10..80, default 20)")
    p_wr.add_argument("--gnd-len", type=float, default=None, help="Global GND NetFlag wire stem length in mil (10..80, default 20)")
    p_wr.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_wr.add_argument("--dry-run", help="Write generated JS to this path without invoking EDA")

    p_aw = sub.add_parser("adjust-wire", help="Extend (+delta) or shorten (-delta) live schematic stub wires for a net while shifting attached NetFlags/NetLabels")
    p_aw.add_argument("--net", required=True, help="Target net name (e.g. 'B_MINUS', 'VBAT_SW', 'GND')")
    p_aw.add_argument("--delta", type=float, required=True, help="Length delta in schematic mil (+30 extends, -20 shortens, snapped to 10-mil grid)")
    p_aw.add_argument("--ref", default="", help="Optional component ref to narrow adjustment to stubs on that part (e.g. 'U2')")
    p_aw.add_argument("--min-len", type=float, default=10.0, help="Minimum resulting stub length in mil (default 10)")
    p_aw.add_argument("--page-uuid", default="", help="Optional schematic page UUID")
    p_aw.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_aw.add_argument("--dry-run", help="Write generated JS to this path without invoking EDA")

    p_dz = sub.add_parser("draw-zones", help="Auto-fit and draw crisp SOLID-line blue zone borders + titles + notes AFTER visual review & move-group")
    p_dz.add_argument("--blueprint", required=True, help="Path to sch_blueprint.json (zones may specify explicit `refs` or initial rough boxes)")
    p_dz.add_argument("--page-index", type=int, default=None, help="1-based schematic page index (auto-read from blueprint.page_index when omitted)")
    p_dz.add_argument("--page-uuid", default="", help="Optional schematic page UUID (overrides --page-index)")
    p_dz.add_argument("--pad", type=float, default=30.0, help="Left/right/bottom padding around real component/wire/flag bounds (default 30 mil)")
    p_dz.add_argument("--top-pad", type=float, default=70.0, help="Top padding reserving clean banner space for section title text (default 70 mil)")
    p_dz.add_argument("--gap", type=float, default=20.0, help="Minimum disjoint corridor gap between adjacent zone boxes (default 20 mil)")
    p_dz.add_argument("--skip-erc", action="store_true", help="Skip redundant full-project ERC on intermediate multi-sheet pages")
    p_dz.add_argument("--out", help="Optional path to save updated sch_blueprint.json with exact fitted zone coordinates")
    p_dz.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_dz.add_argument("--dry-run", help="Write generated JS to this path without invoking EDA")

    p_mg = sub.add_parser("move-group", help="Select a schematic block (--group / --zone / --box / --refs) and move components, wires, flags, labels & zone frame atomically")
    p_mg.add_argument("--dx", type=float, required=True, help="X offset in schematic mil (auto-snapped to 10-mil grid unless --no-snap)")
    p_mg.add_argument("--dy", type=float, required=True, help="Y offset in schematic mil (auto-snapped to 10-mil grid unless --no-snap)")
    p_mg.add_argument("--group", help="Functional group name from --blueprint (matches component.group/func/role or zones[].title+refs; works BEFORE borders exist!)")
    p_mg.add_argument("--zone", help="Substring of functional zone title to select & move as a whole")
    p_mg.add_argument("--box", help="Selection rectangle 'x0,y0,x1,y1' in schematic coordinates")
    p_mg.add_argument("--refs", help="Comma-separated component designators to move together (e.g. 'U3,Q2,Q3,R8,C4')")
    p_mg.add_argument("--page-uuid", default="", help="Optional schematic page UUID (omit to use currently active page)")
    p_mg.add_argument("--margin", type=float, default=25.0, help="Auto bounding-box margin around --refs pins (default 25 mil)")
    p_mg.add_argument("--exclude-zone-box", action="store_true", help="Do not move enclosing zone rectangles/title texts")
    p_mg.add_argument("--no-snap", action="store_true", help="Disable automatic 10-mil schematic grid snapping on dx/dy")
    p_mg.add_argument("--blueprint", help="Optional sch_blueprint.json to keep in sync with the group move (required for --group)")
    p_mg.add_argument("--out", help="Output path for updated sch_blueprint.json (defaults to overwriting --blueprint)")
    p_mg.add_argument("--pins-out", help="Optional path to re-dump updated live pin coordinates JSON after moving (great for pre-wire visual placement!)")
    p_mg.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run or blueprint-only mode)")
    p_mg.add_argument("--dry-run", help="Write generated JS to this path without invoking EDA")

    args = parser.parse_args(argv)

    if args.cmd == "adjust-wire":
        js = build_adjust_wire_js(args.net, args.delta, ref=args.ref, page_uuid=args.page_uuid, min_len=args.min_len)
        if args.dry_run:
            Path(args.dry_run).write_text(js + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "dry_run": args.dry_run, "net": args.net, "delta": args.delta}, ensure_ascii=False, indent=2))
            return 0
        if not args.session:
            print(json.dumps({"ok": False, "error": "--session is required unless --dry-run is set"}))
            return 2
        res = invoke_js_body(args.session, js, timeout_ms=120000)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            print(json.dumps(val, ensure_ascii=False, indent=2))
            return 0 if val.get("ok") else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1

    if args.cmd == "move-group":
        if not (args.group or args.zone or args.box or args.refs):
            print(json.dumps({"ok": False, "error": "Provide at least one selector: --group, --zone, --box, or --refs"}, ensure_ascii=False))
            return 2
        dx, dy = snap_sch_delta(args.dx, args.dy, grid=10.0, snap=not args.no_snap)
        box_t = parse_box_arg(args.box) if args.box else None
        refs_l: List[str] = [r.strip() for r in args.refs.split(",") if r.strip()] if args.refs else []
        include_zb = not args.exclude_zone_box

        bp_summary = None
        if args.blueprint:
            bp_in = json.loads(Path(args.blueprint).read_text(encoding="utf-8"))
            if args.group:
                grp_refs = resolve_blueprint_group_refs(bp_in, args.group)
                for gr in grp_refs:
                    if gr not in refs_l:
                        refs_l.append(gr)
            bp_out, bp_summary = apply_blueprint_group_move(
                bp_in, dx, dy, box=box_t, refs=refs_l or None, zone=args.zone, include_zone_box=include_zb
            )
            out_path = Path(args.out or args.blueprint)
            out_path.write_text(json.dumps(bp_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        elif args.group:
            print(json.dumps({"ok": False, "error": "--group requires --blueprint sch_blueprint.json to resolve functional group refs"}, ensure_ascii=False))
            return 2

        js = build_move_group_js(
            dx, dy, box=box_t, refs=refs_l or None, zone=args.zone,
            page_uuid=args.page_uuid, margin=args.margin, include_zone_box=include_zb,
            dump_pins=bool(args.pins_out),
        )
        if args.dry_run:
            Path(args.dry_run).write_text(js + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "dry_run": args.dry_run, "dx": dx, "dy": dy, "resolved_refs": refs_l, "blueprint_sync": bp_summary}, ensure_ascii=False, indent=2))
            return 0
        if not args.session:
            if bp_summary is not None:
                print(json.dumps({"ok": True, "mode": "blueprint_only", "resolved_refs": refs_l, "blueprint_sync": bp_summary}, ensure_ascii=False, indent=2))
                return 0
            print(json.dumps({"ok": False, "error": "--session is required unless --dry-run or --blueprint is set"}))
            return 2
        res = invoke_js_body(args.session, js, timeout_ms=120000)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            dumped = val.pop("dumpedPins", None)
            if args.pins_out and isinstance(dumped, dict):
                p_out = Path(args.pins_out)
                p_out.parent.mkdir(parents=True, exist_ok=True)
                p_out.write_text(json.dumps(dumped, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                val["pins_out"] = str(p_out)
            if bp_summary is not None:
                val["blueprint_sync"] = bp_summary
            print(json.dumps(val, ensure_ascii=False, indent=2))
            return 0 if val.get("ok") and (val.get("ercPassed") or val.get("ercSkipped")) else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1

    if args.cmd == "draw-zones":
        bp_dz = json.loads(Path(args.blueprint).read_text(encoding="utf-8"))
        js = build_draw_zones_js(
            bp_dz,
            page_uuid=args.page_uuid,
            page_index=args.page_index,
            pad=args.pad,
            top_pad=args.top_pad,
            gap=args.gap,
            skip_erc=bool(getattr(args, "skip_erc", False)),
        )
        if args.dry_run:
            Path(args.dry_run).write_text(js + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "dry_run": args.dry_run, "zone_specs": len(bp_dz.get("zones", []))}, ensure_ascii=False, indent=2))
            return 0
        if not args.session:
            print(json.dumps({"ok": False, "error": "--session is required unless --dry-run is set"}))
            return 2
        res = invoke_js_body(args.session, js, timeout_ms=120000)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            if args.out and isinstance(val.get("drawnZones"), list):
                bp_dz["zones"] = [
                    {k: dz[k] for k in ("title", "displayTitle", "x", "y", "w", "h", "tx", "ty", "refs") if k in dz}
                    for dz in val["drawnZones"]
                ]
                Path(args.out).write_text(json.dumps(bp_dz, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            val["next_visual_check"] = f"python scripts/eda_bridge.py audit-live --session {args.session} --kind sch --out-dir hardware/reports"
            print(json.dumps(val, ensure_ascii=False, indent=2))
            return 0 if val.get("ok") else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1

    bp = json.loads(Path(args.blueprint).read_text(encoding="utf-8"))
    pre_errs = validate_sch_blueprint(bp)
    if pre_errs:
        print(json.dumps({"ok": False, "stage": "pre_flight", "errors": pre_errs}, ensure_ascii=False, indent=2))
        return 1

    if args.cmd == "place":
        js = build_place_js(
            bp,
            page_index=args.page_index,
            page_name=args.page_name,
            append=bool(getattr(args, "append", False)),
        )
        if args.dry_run:
            Path(args.dry_run).write_text(js + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "dry_run": args.dry_run, "page_index": args.page_index, "component_count": len(bp.get("components", []))}, ensure_ascii=False, indent=2))
            return 0
        if not args.session:
            print(json.dumps({"ok": False, "error": "--session is required unless --dry-run is set"}))
            return 2
        res = invoke_js_body(args.session, js, timeout_ms=120000)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            if args.pins_out:
                out_p = Path(args.pins_out)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            raw_errs = list(val.get("errors", []) or [])
            # In half_offline EDA sessions, batchSearchDevices has no cloud endpoint and warns while
            # the exact getByLcscIds fallback still places every part cleanly -> keep as warning, never abort!
            place_warnings = [e for e in raw_errs if str(e).startswith("batchSearchDevices warning:")]
            real_errs = [e for e in raw_errs if not str(e).startswith("batchSearchDevices warning:")]
            out_msg: Dict[str, Any] = {
                "ok": len(real_errs) == 0,
                "page_index": args.page_index,
                "pageUuid": val.get("pageUuid"),
                "placed_count": val.get("placed_count", 0),
                "errors": real_errs,
                "pins_out": args.pins_out,
                "next_place_cleanup": (
                    f"python scripts/sch_placer.py auto --blueprint {args.blueprint} "
                    f"--pins {args.pins_out or 'pins.json'} --out {args.blueprint}"
                ),
            }
            if place_warnings:
                out_msg["warnings"] = place_warnings
            if len(bp.get("components", [])) > 48:
                out_msg["multi_sheet_hint"] = (
                    f"Component count ({len(bp.get('components', []))}) > 48! "
                    f"Run `python scripts/sch_placer.py split-pages --blueprint {args.blueprint} --out-dir hardware/pages --max-per-page 45` "
                    "to split cleanly across multiple A3 sheets!"
                )
            print(json.dumps(out_msg, ensure_ascii=False, indent=2))
            return 0 if not real_errs else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1

    if args.cmd == "reposition":
        js = build_reposition_js(
            bp,
            page_index=args.page_index,
            page_uuid=args.page_uuid,
            clear_wires=not bool(getattr(args, "keep_wires", False)),
        )
        if args.dry_run:
            Path(args.dry_run).write_text(js + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "dry_run": args.dry_run, "page_index": args.page_index, "component_count": len(bp.get("components", []))}, ensure_ascii=False, indent=2))
            return 0
        if not args.session:
            print(json.dumps({"ok": False, "error": "--session is required unless --dry-run is set"}))
            return 2
        res = invoke_js_body(args.session, js, timeout_ms=90000)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            if args.pins_out:
                out_p = Path(args.pins_out)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({
                "ok": bool(val.get("ok")),
                "page_index": args.page_index,
                "pageUuid": val.get("pageUuid"),
                "moved_count": val.get("moved_count", 0),
                "missing_refs": val.get("missing_refs", []),
                "errors": val.get("errors", []),
                "pins_out": args.pins_out,
            }, ensure_ascii=False, indent=2))
            return 0 if val.get("ok") else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1

    if args.cmd == "wire":
        pins_data = json.loads(Path(args.pins).read_text(encoding="utf-8"))
        plan = compile_wire_plan(
            bp,
            pins_data,
            stub_len_override=args.stub_len,
            power_len_override=args.power_len,
            gnd_len_override=args.gnd_len,
            auto_nc=bool(getattr(args, "auto_nc", False)),
        )
        js = build_wire_js(
            plan,
            skip_zones=bool(getattr(args, "no_zones", False)),
            skip_erc=bool(getattr(args, "skip_erc", False)),
        )
        if args.dry_run:
            Path(args.dry_run).write_text(js + "\n", encoding="utf-8")
            print(json.dumps({
                "ok": True,
                "dry_run": args.dry_run,
                "wire_count": len(plan["wires"]),
                "flag_count": len(plan["flags"]),
                "label_count": len(plan["labels"]),
                "auto_nc_added": plan.get("auto_nc_added", {}),
                "unresolved": plan["unresolved"],
                "collisions": plan.get("collisions", []),
            }, ensure_ascii=False, indent=2))
            return 0 if not plan["unresolved"] and not plan.get("collisions") else 1
        if not args.session:
            print(json.dumps({"ok": False, "error": "--session is required unless --dry-run is set"}))
            return 2
        res = invoke_js_body(args.session, js, timeout_ms=120000)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            # Detect intermediate multi-sheet page (e.g. "Sheet": "1/3") where cross-sheet nets cannot resolve until final page N/N is wired!
            sheet_tag = str((bp.get("title_block") or {}).get("Sheet") or "").strip()
            is_intermediate_sheet = False
            if "/" in sheet_tag:
                try:
                    cur_s, tot_s = [int(x.strip()) for x in sheet_tag.split("/", 1)]
                    if 1 <= cur_s < tot_s:
                        is_intermediate_sheet = True
                except Exception:
                    pass
            erc_details_sample = val.get("ercSample") or []
            _cosmetic_rules = ("ATTRMATCHCODE", "NETOBJECTONGRID")
            _hard_erc = [
                g for g in erc_details_sample
                if str((g or {}).get("type") or "").lower() in ("error", "fatal")
            ]
            only_cosmetic_warns = bool(erc_details_sample) and not _hard_erc and all(
                str((g or {}).get("rule") or "").upper() in _cosmetic_rules
                for g in erc_details_sample
            )
            only_dangling_or_prefix = bool(erc_details_sample) and not _hard_erc and all(
                str((g or {}).get("rule") or "").upper() in ("SHOWDANDLING", *_cosmetic_rules)
                for g in erc_details_sample
            )
            wire_out = {
                "ok": True,
                "auto_nc_added": plan.get("auto_nc_added", {}),
                "unresolved": plan["unresolved"],
                "collisions": plan.get("collisions", []),
                "next_visual_check": f"python scripts/eda_bridge.py audit-live --session {args.session} --kind sch --out-dir hardware/reports",
                **val,
            }
            if (val.get("electricalErcPassed") or only_cosmetic_warns) and not val.get("ercPassed"):
                wire_out["erc_note"] = "Electrical ERC = 0 (only benign JLCEDA ATTRMATCHCODE / NETOBJECTONGRID hints remain) — proceed directly to PCB!"
            elif is_intermediate_sheet and only_dangling_or_prefix and not plan["unresolved"]:
                wire_out["erc_deferred"] = f"Intermediate multi-sheet page ({sheet_tag}): cross-sheet NetLabels will connect once page {sheet_tag.split('/')[-1]} is wired!"
            print(json.dumps(wire_out, ensure_ascii=False, indent=2))
            passed_ok = bool(val.get("ercPassed") or val.get("electricalErcPassed") or only_cosmetic_warns or (is_intermediate_sheet and only_dangling_or_prefix))
            return 0 if passed_ok and not plan["unresolved"] else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
