#!/usr/bin/env python3
"""Snap ALL remaining stretched 1-pin-to-NetFlag/NetPort/NetLabel wires (> 90mil) on Pages 1, 2, 3
back to crisp 55-mil stubs (moving the attached NetFlag/NetPort together with the wire endpoint!),
verify literal global ERC = 0, and re-render Pages 1, 2, 3!"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

SESSION = r6.SESSION
PREV_DIR = r6.PROJ_DIR / "hardware" / "previews"

PAGES = [
    ("P1", "fcb8236d4c82e9bb", "schematic_page_1.png"),
    ("P2", "4e93af6363a0f9b3", "schematic_page_2.png"),
    ("P3", "87207a2152d337a6", "schematic_page_3.png"),
]

JS_SNAP = r"""
const tab = await eda.dmt_EditorControl.openDocument(__PAGE_UUID__);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
const wires = await eda.sch_PrimitiveWire.getAll().catch(()=>[]);

const pinPts = [];
const flagByPt = new Map(); // "rx,ry" -> [{ id, x, y, px, py }]
function pk(x, y) { return Math.round(x) + ',' + Math.round(y); }

for (const c of comps) {
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct === 'sheet') continue;
  const cid = String(c.getState_PrimitiveId());
  const cx = Number(c.getState_X()), cy = Number(c.getState_Y());
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(()=>[]);
  for (const p of (Array.isArray(pins) ? pins : [])) {
    const px = Number(p.getState_X()), py = Number(p.getState_Y());
    if (ct === 'netflag' || ct === 'netport') {
      const k = pk(px, py);
      if (!flagByPt.has(k)) flagByPt.set(k, []);
      flagByPt.get(k).push({ id: cid, x: cx, y: cy, px, py });
    } else {
      pinPts.push([px, py]);
    }
  }
}

function nearPin(x, y, tol = 2.0) {
  for (const [px, py] of pinPts) {
    if (Math.abs(x - px) <= tol && Math.abs(y - py) <= tol) return [px, py];
  }
  return null;
}

function findFlag(x, y) {
  for (let dx = -2; dx <= 2; dx++) {
    for (let dy = -2; dy <= 2; dy++) {
      const hit = flagByPt.get((Math.round(x) + dx) + ',' + (Math.round(y) + dy));
      if (hit && hit.length) return hit;
    }
  }
  return null;
}

const parsed = [];
const endCount = new Map();
for (const w of wires) {
  const raw = w.getState_Line ? w.getState_Line() : [];
  const flat = Array.isArray(raw[0]) ? raw.flat() : raw;
  const id = String(w.getState_PrimitiveId());
  if (flat.length === 4) {
    const x1 = Number(flat[0]), y1 = Number(flat[1]), x2 = Number(flat[2]), y2 = Number(flat[3]);
    parsed.push({ id, x1, y1, x2, y2, nested: Array.isArray(raw[0]) });
    endCount.set(pk(x1, y1), (endCount.get(pk(x1, y1)) || 0) + 1);
    endCount.set(pk(x2, y2), (endCount.get(pk(x2, y2)) || 0) + 1);
  } else {
    for (let i = 0; i + 1 < flat.length; i += 2) {
      const k = pk(Number(flat[i]), Number(flat[i+1]));
      endCount.set(k, (endCount.get(k) || 0) + 2);
    }
  }
}

let snapped = 0, flagsMoved = 0;
const STUB = 55;
for (const it of parsed) {
  const len = Math.hypot(it.x2 - it.x1, it.y2 - it.y1);
  if (len <= 85) continue;
  const isH = Math.abs(it.y1 - it.y2) < 1.5;
  const isV = Math.abs(it.x1 - it.x2) < 1.5;
  if (!isH && !isV) continue;

  const p1 = nearPin(it.x1, it.y1);
  const p2 = nearPin(it.x2, it.y2);
  const f1 = findFlag(it.x1, it.y1);
  const f2 = findFlag(it.x2, it.y2);
  const c1 = endCount.get(pk(it.x1, it.y1)) || 0;
  const c2 = endCount.get(pk(it.x2, it.y2)) || 0;

  let nx1 = it.x1, ny1 = it.y1, nx2 = it.x2, ny2 = it.y2;
  let movedFlagList = null;
  let fdx = 0, fdy = 0;

  if (p1 && !p2 && c2 === 1) {
    // End 1 is real pin, End 2 is free stub or single NetFlag/NetPort!
    if (isH) { nx2 = it.x1 + (it.x2 > it.x1 ? STUB : -STUB); fdx = nx2 - it.x2; }
    else     { ny2 = it.y1 + (it.y2 > it.y1 ? STUB : -STUB); fdy = ny2 - it.y2; }
    movedFlagList = f2;
  } else if (p2 && !p1 && c1 === 1) {
    // End 2 is real pin, End 1 is free stub or single NetFlag/NetPort!
    if (isH) { nx1 = it.x2 + (it.x1 > it.x2 ? STUB : -STUB); fdx = nx1 - it.x1; }
    else     { ny1 = it.y2 + (it.y1 > it.y2 ? STUB : -STUB); fdy = ny1 - it.y1; }
    movedFlagList = f1;
  } else {
    continue;
  }

  const newLine = it.nested ? [[nx1, ny1, nx2, ny2]] : [nx1, ny1, nx2, ny2];
  await eda.sch_PrimitiveWire.modify(it.id, { line: newLine }).catch(()=>null);
  snapped++;
  if (movedFlagList) {
    for (const fl of movedFlagList) {
      await eda.sch_PrimitiveComponent.modify(fl.id, { x: fl.x + fdx, y: fl.y + fdy }).catch(()=>null);
      flagsMoved++;
    }
  }
}

// On Page 3, also raise Zone 1 top edge slightly to 1140 to enclose J_ETH LED wires cleanly
if (__PAGE_UUID__ === '87207a2152d337a6') {
  const rects = await eda.sch_PrimitiveRectangle.getAll().catch(()=>[]);
  const texts = await eda.sch_PrimitiveText.getAll().catch(()=>[]);
  for (const r of rects) {
    if (Math.round(Number(r.getState_TopLeftX())) === 20) {
      await eda.sch_PrimitiveRectangle.modify(r.getState_PrimitiveId(), { topLeftY: 1140, height: 890 }).catch(()=>{});
    }
  }
  for (const t of texts) {
    if (String(t.getState_Content ? t.getState_Content() : '').includes('千兆以太网')) {
      await eda.sch_PrimitiveText.modify(t.getState_PrimitiveId(), { y: 1116 }).catch(()=>{});
    }
  }
}

await eda.sch_Document.save();
return { snapped, flagsMoved };
"""

for pname, uuid, fname in PAGES:
    res = invoke_js_body(SESSION, JS_SNAP.replace("__PAGE_UUID__", json.dumps(uuid)), timeout_ms=90000)["parsed"]["value"]
    print(f"  [{pname}] snapped {res['snapped']} long stubs (moved {res['flagsMoved']} flags)!", flush=True)

erc = invoke_js_body(SESSION, "const p = await eda.sch_Drc.check(true, false, false); const d = await eda.sch_Drc.check(true, false, true); return { ercPassed: p, ercCount: Array.isArray(d) ? d.length : 0 };", timeout_ms=90000)["parsed"]["value"]
print("GLOBAL STRICT ERC:", json.dumps(erc), flush=True)

for pname, uuid, fname in PAGES:
    js_img = f"""
const tab = await eda.dmt_EditorControl.openDocument({json.dumps(uuid)});
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
await eda.dmt_EditorControl.zoomToAllPrimitives(tab).catch(()=>{{}});
await new Promise(r => setTimeout(r, 350));
const f = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab);
const buf = new Uint8Array(await f.arrayBuffer());
let bin = '';
for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
return {{ size: buf.length, b64: btoa(bin) }};
"""
    val = invoke_js_body(SESSION, js_img, timeout_ms=60000)["parsed"]["value"]
    (PREV_DIR / fname).write_bytes(base64.b64decode(val["b64"]))
    print(f"Rendered {fname}: {val['size']} bytes", flush=True)

sys.exit(0 if erc.get("ercPassed") else 1)
