#!/usr/bin/env python3
"""Inspect the final 7 SHOWDANDLING wires and nearby pins on P1 & P4."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
async function check(sheet, ids) {
  const tab = await eda.dmt_EditorControl.openDocument(sheet);
  await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
  const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
  const allPins = [];
  for (const c of (comps||[])) {
    const des = String(c.getState_Designator ? (c.getState_Designator()||'') : '');
    const ps = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId()).catch(()=>[]);
    for (const p of (ps||[])) {
      allPins.push({ des, num: p.getState_PinNumber(), name: p.getState_PinName(), x: Math.round(p.getState_X()), y: Math.round(p.getState_Y()) });
    }
  }
  const out = [];
  for (const id of ids) {
    const w = await eda.sch_PrimitiveWire.get(id).catch(()=>null);
    if (!w) { out.push({ id, missing: true }); continue; }
    const line = w.getState_Line();
    const flat = Array.isArray(line[0]) ? line.flat() : line;
    const pts = [];
    for (let i=0; i<flat.length; i+=2) pts.push([Math.round(flat[i]), Math.round(flat[i+1])]);
    const hits = [];
    for (const p of allPins) {
      for (const [x,y] of pts) {
        if (Math.abs(p.x - x) <= 25 && Math.abs(p.y - y) <= 25) hits.push({ ...p, dx: p.x-x, dy: p.y-y });
      }
    }
    out.push({ id, net: w.getState_Net ? w.getState_Net() : '', line, hits });
  }
  return out;
}
return {
  p1: await check('fcb8236d4c82e9bb', ['7c206712763fe5ed','e6238925e21080f8','8f8bfe7a2337fe52','8325a200fb30ed5c']),
  p4: await check('0f8d63bb95f22e8b', ['5a8a0c2aad34feb5','19964c2e1133f4d8','7026e312002fdacf'])
};
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=45000)["parsed"]["value"]
print(json.dumps(res, indent=2, ensure_ascii=False))

