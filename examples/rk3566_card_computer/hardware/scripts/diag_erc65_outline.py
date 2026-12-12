#!/usr/bin/env python3
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
// 1. Check what the 65 ERC items are (type + rule counts + first 5 on P2)
const tabS = await eda.dmt_EditorControl.openDocument('4e93af6363a0f9b3');
await eda.dmt_EditorControl.waitForDocumentReady(tabS).catch(()=>{});
const ercRaw = await eda.sch_Drc.check(true, false, true);
const byRule = {};
for (const e of (ercRaw || [])) {
  const k = e.type + ':' + e.rule;
  byRule[k] = (byRule[k] || 0) + 1;
}
// Check if cfec52706f1f3274 is a pin on a component!
const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
let pinHit = null;
for (const c of comps) {
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId()).catch(()=>[]);
  for (const p of (pins || [])) {
    if (String(p.getState_PrimitiveId()) === 'cfec52706f1f3274') {
      pinHit = { des: c.getState_Designator(), num: p.getState_PinNumber(), name: p.getState_PinName(), x: p.getState_X(), y: p.getState_Y() };
    }
  }
}

// 2. Check PCB Layer 11 (Board Outline) primitives
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tabP = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabP).catch(()=>{});
const l11Lines = (await eda.pcb_PrimitiveLine.getAll()).filter(l => l.getState_Layer() === 11).map(l => ({
  id: l.getState_PrimitiveId(), x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY()
}));
const l11Arcs = eda.pcb_PrimitiveArc ? (await eda.pcb_PrimitiveArc.getAll().catch(()=>[])).filter(a => a.getState_Layer() === 11).length : -1;
const l11Polys = eda.pcb_PrimitivePolyline ? (await eda.pcb_PrimitivePolyline.getAll().catch(()=>[])).filter(p => p.getState_Layer() === 11).length : -1;
const gndPours = (await eda.pcb_PrimitivePour.getAll()).filter(p => p.getState_Net() === 'GND').map(p => ({
  id: p.getState_PrimitiveId(), lay: p.getState_Layer(), polyType: p.getState_Polygon ? typeof p.getState_Polygon() : null,
}));
return { byRule, pinHit, l11Lines, l11Arcs, l11Polys, gndPours };
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=90000)["parsed"], indent=2))
