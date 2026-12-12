#!/usr/bin/env python3
"""Normalize stretched 1-pin NetLabel stub wires (from batch move-group) back to crisp 50-mil stubs
across all 4 RK3566 schematic pages, fix the 2 tiny blue-box overlaps (P1 Z2/Z3 & P4 C_WL_LDO),
verify literal global ERC = 0, and re-render all 4 schematic PNGs!"""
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
REP_DIR = r6.REP_DIR

PAGES = [
    ("P1", "fcb8236d4c82e9bb", "schematic_page_1.png"),
    ("P2", "4e93af6363a0f9b3", "schematic_page_2.png"),
    ("P3", "87207a2152d337a6", "schematic_page_3.png"),
    ("P4", "0f8d63bb95f22e8b", "schematic_page_4.png"),
]

JS_NORMALIZE = r"""
const tab = await eda.dmt_EditorControl.openDocument(__PAGE_UUID__);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
const wires = await eda.sch_PrimitiveWire.getAll().catch(()=>[]);

// Collect ALL pin coordinates of ALL real components + netflags/netports (so we NEVER trim a wire connecting 2 pins or a netflag!)
const pinPts = [];
const flagPts = [];
for (const c of comps) {
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct === 'sheet') continue;
  const cid = String(c.getState_PrimitiveId());
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(()=>[]);
  for (const p of (Array.isArray(pins) ? pins : [])) {
    const pt = [Number(p.getState_X()), Number(p.getState_Y())];
    if (ct === 'netflag' || ct === 'netport') flagPts.push(pt);
    else pinPts.push(pt);
  }
}

function nearAny(x, y, pts, tol = 2.0) {
  for (const [px, py] of pts) {
    if (Math.abs(x - px) <= tol && Math.abs(y - py) <= tol) return [px, py];
  }
  return null;
}

// Parse all wire segments to detect junctions (shared endpoints between 2+ wires)
const parsed = [];
const endCount = new Map();
function ptKey(x, y) { return Math.round(x) + ',' + Math.round(y); }

for (const w of wires) {
  const raw = w.getState_Line ? w.getState_Line() : [];
  const flat = Array.isArray(raw[0]) ? raw.flat() : raw;
  const net = String(w.getState_Net ? w.getState_Net() : '').trim();
  const id = String(w.getState_PrimitiveId());
  if (flat.length === 4) {
    const x1 = Number(flat[0]), y1 = Number(flat[1]), x2 = Number(flat[2]), y2 = Number(flat[3]);
    parsed.push({ w, id, net, x1, y1, x2, y2, nested: Array.isArray(raw[0]) });
    const k1 = ptKey(x1, y1), k2 = ptKey(x2, y2);
    endCount.set(k1, (endCount.get(k1) || 0) + 1);
    endCount.set(k2, (endCount.get(k2) || 0) + 1);
  } else {
    for (let i = 0; i + 1 < flat.length; i += 2) {
      const k = ptKey(Number(flat[i]), Number(flat[i+1]));
      endCount.set(k, (endCount.get(k) || 0) + 2);
    }
  }
}

// Any 2-point horizontal or vertical wire > 75mil long that has:
//   - a Net name (NetLabel stub!)
//   - ONE end on a component pin (or connected nowhere else except that pin)
//   - the OTHER end completely FREE (not on any pin, not on any flag, not touching any other wire!)
// is a stretched NetLabel stub -> trim it cleanly back to 55mil from the pin!
let trimmed = 0;
const STUB_LEN = 55;
for (const item of parsed) {
  if (!item.net) continue;
  const len = Math.hypot(item.x2 - item.x1, item.y2 - item.y1);
  if (len <= 75) continue;
  const isH = Math.abs(item.y1 - item.y2) < 1.5;
  const isV = Math.abs(item.x1 - item.x2) < 1.5;
  if (!isH && !isV) continue;

  const p1Pin = nearAny(item.x1, item.y1, pinPts);
  const p2Pin = nearAny(item.x2, item.y2, pinPts);
  const p1Flag = nearAny(item.x1, item.y1, flagPts);
  const p2Flag = nearAny(item.x2, item.y2, flagPts);
  const c1 = endCount.get(ptKey(item.x1, item.y1)) || 0;
  const c2 = endCount.get(ptKey(item.x2, item.y2)) || 0;

  let nx1 = item.x1, ny1 = item.y1, nx2 = item.x2, ny2 = item.y2;
  let doTrim = false;
  if (p1Pin && !p2Pin && !p2Flag && c2 === 1) {
    // End 1 is anchored on pin, End 2 is free stub!
    if (isH) { nx2 = item.x1 + (item.x2 > item.x1 ? STUB_LEN : -STUB_LEN); ny2 = item.y1; doTrim = true; }
    else     { ny2 = item.y1 + (item.y2 > item.y1 ? STUB_LEN : -STUB_LEN); nx2 = item.x1; doTrim = true; }
  } else if (p2Pin && !p1Pin && !p1Flag && c1 === 1) {
    // End 2 is anchored on pin, End 1 is free stub!
    if (isH) { nx1 = item.x2 + (item.x1 > item.x2 ? STUB_LEN : -STUB_LEN); ny1 = item.y2; doTrim = true; }
    else     { ny1 = item.y2 + (item.y1 > item.y2 ? STUB_LEN : -STUB_LEN); nx1 = item.x2; doTrim = true; }
  }
  if (doTrim) {
    const newLine = item.nested ? [[nx1, ny1, nx2, ny2]] : [nx1, ny1, nx2, ny2];
    await eda.sch_PrimitiveWire.modify(item.id, { line: newLine }).catch(()=>null);
    trimmed++;
  }
}

await eda.sch_Document.save();
return { trimmed };
"""

for pname, uuid, fname in PAGES:
    res = invoke_js_body(SESSION, JS_NORMALIZE.replace("__PAGE_UUID__", json.dumps(uuid)), timeout_ms=90000)["parsed"]["value"]
    print(f"  [{pname}] trimmed {res['trimmed']} stretched stub wires!", flush=True)

# Fix tiny visual zone-frame polish on Page 1 (raise Zone 2 bottom from y=190 -> y=340 so it never overlaps Zone 3 [60..325];
# move R_I2C0_S/D up inside Zone 2!) and Page 3 (expand Zone 1 right edge to include J_ETH right border!)
js_p1_p3_fix = r"""
// 1. Page 1: move R_I2C0_S/D (+120 up? Wait: just shrink Zone 2 bottom or move Zone 3 right edge clear!)
// Actually on Page 1: Zone 2 had [585, 190, 1275, 1190] because R_I2C0_S/D was at y=250 (inside Zone 3 height!).
// Let's keep Zone 3 [50..1180, 60..325] strictly below y=325 and adjust Zone 2 rect to [585, 345, 1275, 1190] -> Wait: R_I2C0_S/D is at y=250, so move Zone 3 maxX=1040 or keep R_I2C0_S/D inside Zone 3!
// Even cleaner: on Page 1, resize Zone 3 to [50, 60, 1275, 325] and Zone 2 to [585, 340, 1275, 1190] (ZERO overlap, R_I2C0_S/D sits cleanly in the bottom debug/I2C bar!).
{
  const tab = await eda.dmt_EditorControl.openDocument('fcb8236d4c82e9bb');
  await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
  const rects = await eda.sch_PrimitiveRectangle.getAll().catch(()=>[]);
  for (const r of rects) {
    const x = Math.round(Number(r.getState_TopLeftX()));
    const yTop = Math.round(Number(r.getState_TopLeftY()));
    const h = Math.round(Number(r.getState_Height()));
    if (x === 585 && yTop === 1190) {
      // Zone 2: yTop=1190, bottom=340 -> h=850 (clears Zone 3 completely!)
      await eda.sch_PrimitiveRectangle.modify(r.getState_PrimitiveId(), { height: 850 }).catch(()=>{});
    } else if (x === 50 && yTop === 325) {
      // Zone 3: x=50..1275 (w=1225), y=60..325 (h=265) -> neatly encloses USB_DBG1 + CH343P + SW* + R_I2C0_S/D + R_INT!
      await eda.sch_PrimitiveRectangle.modify(r.getState_PrimitiveId(), { width: 1225 }).catch(()=>{});
    }
  }
  await eda.sch_Document.save();
}

// 2. Page 3: widen Zone 1 slightly to x=1310 (clears J_ETH right body + top LED wires!) and raise yTop to 1085!
{
  const tab = await eda.dmt_EditorControl.openDocument('87207a2152d337a6');
  await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
  const rects = await eda.sch_PrimitiveRectangle.getAll().catch(()=>[]);
  const texts = await eda.sch_PrimitiveText.getAll().catch(()=>[]);
  for (const r of rects) {
    const x = Math.round(Number(r.getState_TopLeftX()));
    if (x === 20) {
      await eda.sch_PrimitiveRectangle.modify(r.getState_PrimitiveId(), { topLeftY: 1110, width: 1310, height: 860 }).catch(()=>{});
    }
  }
  for (const t of texts) {
    if (String(t.getState_Content ? t.getState_Content() : '').includes('千兆以太网')) {
      await eda.sch_PrimitiveText.modify(t.getState_PrimitiveId(), { y: 1086 }).catch(()=>{});
    }
  }
  await eda.sch_Document.save();
}

// 3. Page 4: lower Zone 4 bottom slightly to y=475 -> wait: Zone 5 is [130..495], so shift Zone 5 top to 470 and Zone 4 bottom to 485 (gives C_WL_LDO GND clean clearance!)
{
  const tab = await eda.dmt_EditorControl.openDocument('0f8d63bb95f22e8b');
  await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
  const rects = await eda.sch_PrimitiveRectangle.getAll().catch(()=>[]);
  const texts = await eda.sch_PrimitiveText.getAll().catch(()=>[]);
  for (const r of rects) {
    const x = Math.round(Number(r.getState_TopLeftX()));
    const yTop = Math.round(Number(r.getState_TopLeftY()));
    if (x === 1580 && yTop === 1230) {
      // Zone 4 (Wi-Fi): yTop=1230, bottom=480 -> h=750
      await eda.sch_PrimitiveRectangle.modify(r.getState_PrimitiveId(), { height: 750 }).catch(()=>{});
    } else if (x === 1580 && yTop === 495) {
      // Zone 5 (HDMI): yTop=465, bottom=115 -> h=350
      await eda.sch_PrimitiveRectangle.modify(r.getState_PrimitiveId(), { topLeftY: 465, height: 350 }).catch(()=>{});
    }
  }
  for (const t of texts) {
    if (String(t.getState_Content ? t.getState_Content() : '').includes('板载 HDMI 2.0')) {
      await eda.sch_PrimitiveText.modify(t.getState_PrimitiveId(), { y: 441 }).catch(()=>{});
    }
  }
  await eda.sch_Document.save();
}

const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercDetails = await eda.sch_Drc.check(true, false, true);
return { ercPassed, ercCount: Array.isArray(ercDetails) ? ercDetails.length : 0 };
"""
fres = invoke_js_body(SESSION, js_p1_p3_fix, timeout_ms=90000)["parsed"]["value"]
print("Zone polish + Global Strict ERC:", json.dumps(fres), flush=True)

# Re-render all 4 fresh PNGs!
for idx, (pname, uuid, fname) in enumerate(PAGES):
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
sys.exit(0 if fres.get("ercPassed") else 1)
