#!/usr/bin/env python3
"""Inspect all 15 ERC items on P1 & P4 + exact PCB BoardOutline primitive API."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const out = {};
const P1 = 'fcb8236d4c82e9bb';
const P4 = '0f8d63bb95f22e8b';

// 1. Page 1 ERC + wires near U1.2 / U1.4
const tab1 = await eda.dmt_EditorControl.openDocument(P1);
await eda.dmt_EditorControl.waitForDocumentReady(tab1).catch(()=>{});
const ercRaw = await eda.sch_Drc.check(true, false, true);
out.ercCount = Array.isArray(ercRaw) ? ercRaw.length : ercRaw;
out.ercItems = ercRaw;

const p1WireIds = await eda.sch_PrimitiveWire.getAllPrimitiveId();
const p1Wires = [];
for (const id of (p1WireIds || [])) {
  const w = await eda.sch_PrimitiveWire.get(id);
  if (!w) continue;
  const line = w.getState_Line();
  const flat = Array.isArray(line[0]) ? line.flat() : line;
  const xs = flat.filter((_, i) => i % 2 === 0);
  if (Math.max(...xs) >= 1580 && Math.min(...xs) <= 2050) {
    p1Wires.push({ id, line, net: w.getState_Net ? w.getState_Net() : null });
  }
}
out.p1WiresNearU12 = p1Wires;

const p1Comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
const p1CompsInfo = [];
for (const c of (p1Comps || [])) {
  const x = c.getState_X(), y = c.getState_Y();
  const des = String(c.getState_Designator ? (c.getState_Designator() || '') : '');
  const sub = String(c.getState_SubPartName ? (c.getState_SubPartName() || '') : '');
  if (des.startsWith('U1') || (x >= 1450 && x <= 2120)) {
    const cid = c.getState_PrimitiveId();
    const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(()=>[]);
    p1CompsInfo.push({
      id: cid, des, sub, x, y,
      pinCount: (pins||[]).length,
      pins: (pins||[]).map(p => ({num: p.getState_PinNumber ? p.getState_PinNumber() : '', name: p.getState_PinName ? p.getState_PinName() : '', x: p.getState_X(), y: p.getState_Y()}))
    });
  }
}
out.p1CompsNear = p1CompsInfo;

// Also check NetFlags on P1 near U1.2 (x=1780..2080)
const p1AllComps = await eda.sch_PrimitiveComponent.getAll(undefined, true).catch(()=>[]);
const p1Flags = [];
for (const c of (p1AllComps || [])) {
  const x = c.getState_X(), y = c.getState_Y();
  if (x >= 1550 && x <= 2120) {
    const typ = c.getState_ComponentType ? c.getState_ComponentType() : '';
    if (typ !== 'part' && typ !== 'Part') {
      p1Flags.push({ id: c.getState_PrimitiveId(), typ, des: c.getState_Designator ? c.getState_Designator() : '', net: c.getState_Net ? c.getState_Net() : '', x, y });
    }
  }
}
out.p1FlagsNear = p1Flags;

// 2. Page 4 flagged wires + nearby wires/components
const tab4 = await eda.dmt_EditorControl.openDocument(P4);
await eda.dmt_EditorControl.waitForDocumentReady(tab4).catch(()=>{});
const p4FlaggedIds = new Set(['6174ec1c80cd06ab','73262c7c6b3977f7','5a8a0c2aad34feb5','19964c2e1133f4d8','7026e312002fdacf']);
const p4WireIds = await eda.sch_PrimitiveWire.getAllPrimitiveId();
const p4Flagged = [];
const p4AllWires = [];
for (const id of (p4WireIds || [])) {
  const w = await eda.sch_PrimitiveWire.get(id);
  if (!w) continue;
  const item = { id, line: w.getState_Line(), net: w.getState_Net ? w.getState_Net() : null };
  p4AllWires.push(item);
  if (p4FlaggedIds.has(id)) p4Flagged.push(item);
}
out.p4FlaggedWires = p4Flagged;

// Find bounding box of flagged wires and dump all P4 wires & pins near them
const p4Nearby = [];
for (const w of p4AllWires) {
  const flat = Array.isArray(w.line[0]) ? w.line.flat() : w.line;
  const xs = flat.filter((_,i)=>i%2===0), ys = flat.filter((_,i)=>i%2===1);
  // Check if near any flagged wire
  for (const fw of p4Flagged) {
    const fflat = Array.isArray(fw.line[0]) ? fw.line.flat() : fw.line;
    const fxs = fflat.filter((_,i)=>i%2===0), fys = fflat.filter((_,i)=>i%2===1);
    if (Math.max(...xs) >= Math.min(...fxs)-60 && Math.min(...xs) <= Math.max(...fxs)+60 &&
        Math.max(...ys) >= Math.min(...fys)-60 && Math.min(...ys) <= Math.max(...fys)+60) {
      p4Nearby.push(w);
      break;
    }
  }
}
out.p4NearbyWires = p4Nearby;

const p4Comps = await eda.sch_PrimitiveComponent.getAll(undefined, true).catch(()=>[]);
const p4PinsNear = [];
for (const c of (p4Comps || [])) {
  const cx = c.getState_X(), cy = c.getState_Y();
  const des = c.getState_Designator ? c.getState_Designator() : '';
  const typ = c.getState_ComponentType ? c.getState_ComponentType() : '';
  if (['J_HDMI','U_ESD1','U_ESD2','D_HDMI5V','C_HDMI5V','R_HD_SCL','R_HD_SDA','R_HD_HPD','J_EXP1','J_EXP2'].includes(des) || typ !== 'part') {
    const cid = c.getState_PrimitiveId();
    const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(()=>[]);
    p4PinsNear.push({
      id: cid, des, typ, net: c.getState_Net ? c.getState_Net() : '', x: cx, y: cy,
      pins: (pins||[]).map(p => ({num: p.getState_PinNumber ? p.getState_PinNumber() : '', name: p.getState_PinName ? p.getState_PinName() : '', x: p.getState_X(), y: p.getState_Y()}))
    });
  }
}
out.p4Comps = p4PinsNear;

// 3. Probe PCB BoardOutline on layer 11 via getAll() (no args!)
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tabP = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabP).catch(()=>{});
const allLines = await eda.pcb_PrimitiveLine.getAll().catch(()=>[]);
const boLines = (allLines || []).filter(l => l.getState_Layer() === 11).map(l => ({
  id: l.getState_PrimitiveId(),
  x1: l.getState_StartX(), y1: l.getState_StartY(),
  x2: l.getState_EndX(), y2: l.getState_EndY()
}));
const allPolys = await eda.pcb_PrimitivePolyline.getAll().catch(()=>[]);
const boPolys = (allPolys || []).filter(p => p.getState_Layer() === 11).map(p => ({
  id: p.getState_PrimitiveId(),
  poly: p.getState_Polygon ? p.getState_Polygon() : null
}));
out.pcbOutline = { lineCount: (allLines||[]).length, boLines, boPolys };
return out;
"""

raw_resp = invoke_js_body(r6.SESSION, js, timeout_ms=120000)
if "value" not in raw_resp.get("parsed", {}):
    print("RAW ERROR:", json.dumps(raw_resp, indent=2, ensure_ascii=False)[:2000])
    sys.exit(1)
res = raw_resp["parsed"]["value"]
out_path = Path(__file__).parent / "_inspect_erc15_bo.json"
out_path.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")

print("ERC count:", res["ercCount"])
for i, it in enumerate(res["ercItems"] or []):
    print(f"  [{i}] {json.dumps(it, ensure_ascii=False)[:260]}")
print("\nP1 wires near U1.2:", len(res["p1WiresNearU12"]))
print("P4 flagged wires:", json.dumps(res["p4FlaggedWires"], ensure_ascii=False))
print("\nPCB outline:", json.dumps(res["pcbOutline"], ensure_ascii=False))
