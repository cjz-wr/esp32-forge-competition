#!/usr/bin/env python3
"""Inspect relative pad positions of U_WIFI (AP6256) & J_ANT (U.FL) + existing tracks in left pocket."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const comps = await eda.pcb_PrimitiveComponent.getAll();
const pads = await eda.pcb_PrimitivePad.getAll();
const padById = {};
for (const p of pads) {
  padById[String(p.getState_PrimitiveId())] = {
    x: p.getState_X(), y: p.getState_Y(),
    num: String(p.getState_PadNumber()), net: String(p.getState_Net() || ''),
    size: p.getState_Pad()
  };
}
const out = {};
for (const c of comps) {
  const des = String(c.getState_Designator() || '');
  if (!['U_WIFI', 'J_ANT', 'L_WL', 'R_WL_RF'].includes(des)) continue;
  const cx = c.getState_X(), cy = c.getState_Y();
  const cid = String(c.getState_PrimitiveId());
  const ps = [];
  for (const r of (c.getState_Pads ? c.getState_Pads() : []) || []) {
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    const g = padById[cid + sid] || padById[sid];
    if (g) ps.push({ num: g.num, net: g.net, dx: Math.round((g.x - cx)*10)/10, dy: Math.round((g.y - cy)*10)/10 });
  }
  out[des] = { cx, cy, count: ps.length, keyPins: ps.filter(p => p.net || ['1','2','9','12','14','18','21','22','23','24','34','41','42','43','44'].includes(p.num)) };
}
// Also check existing L1 tracks in x in [100..1000], y in [1700..2650]
const lines = await eda.pcb_PrimitiveLine.getAll();
const l1InPocket = lines.filter(l => l.getState_Layer() === 1).filter(l => {
  const mx = (l.getState_StartX() + l.getState_EndX()) * 0.5;
  const my = (l.getState_StartY() + l.getState_EndY()) * 0.5;
  return mx >= 80 && mx <= 1020 && my >= 1680 && my <= 2650;
}).map(l => ({ net: l.getState_Net(), x1: Math.round(l.getState_StartX()), y1: Math.round(l.getState_StartY()), x2: Math.round(l.getState_EndX()), y2: Math.round(l.getState_EndY()) }));
return { out, l1InPocket };
"""
res = invoke_js_body(SESSION, js, timeout_ms=60000)["parsed"]["value"]
print(json.dumps(res, ensure_ascii=False, indent=2))
