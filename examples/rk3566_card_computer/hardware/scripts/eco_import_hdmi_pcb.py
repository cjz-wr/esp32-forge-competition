#!/usr/bin/env python3
"""Non-destructive PCB ECO import of the 8 new HDMI 2.0 components + probe exact relative pad positions."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"

js = r"""
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const st4 = await eda.dmt_EditorControl.openDocument(pages[3].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(st4).catch(()=>{});
await eda.sch_Document.save().catch(()=>{});
await new Promise(r => setTimeout(r, 500));

const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

const preLines = (await eda.pcb_PrimitiveLine.getAll()).length;
const preVias = (await eda.pcb_PrimitiveVia.getAll()).length;
const imp = await eda.pcb_Document.importChanges(undefined, true).catch(e => ({ err: String(e) }));
await new Promise(r => setTimeout(r, 1200));
await eda.pcb_Document.save();

const postLines = (await eda.pcb_PrimitiveLine.getAll()).length;
const postVias = (await eda.pcb_PrimitiveVia.getAll()).length;
const comps = await eda.pcb_PrimitiveComponent.getAll();
const pads = await eda.pcb_PrimitivePad.getAll();
const padById = {};
for (const p of pads) {
  padById[String(p.getState_PrimitiveId())] = {
    x: p.getState_X(), y: p.getState_Y(), num: String(p.getState_PadNumber()),
    net: String(p.getState_Net() || ''), size: p.getState_Pad(), layer: p.getState_Layer()
  };
}
const newRefs = new Set(['J_HDMI','U_ESD1','U_ESD2','D_HDMI5V','C_HDMI5V','R_HD_SCL','R_HD_SDA','R_HD_HPD']);
const out = {};
for (const c of comps) {
  const des = String(c.getState_Designator() || '');
  if (!newRefs.has(des)) continue;
  const cx = c.getState_X(), cy = c.getState_Y();
  const cid = String(c.getState_PrimitiveId());
  const ps = [];
  for (const r of (c.getState_Pads ? c.getState_Pads() : []) || []) {
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    const g = padById[cid + sid] || padById[sid];
    if (g) ps.push({ num: g.num, net: g.net, dx: Math.round((g.x - cx)*10)/10, dy: Math.round((g.y - cy)*10)/10, lay: g.layer });
  }
  out[des] = { cx: Math.round(cx), cy: Math.round(cy), pads: ps };
}
// Also check existing L1 tracks in top-center pocket x=[1500..2550], y=[2780..3346]
const l1Top = (await eda.pcb_PrimitiveLine.getAll()).filter(l => l.getState_Layer() === 1).filter(l => {
  const mx = (l.getState_StartX() + l.getState_EndX()) * 0.5;
  const my = (l.getState_StartY() + l.getState_EndY()) * 0.5;
  return mx >= 1480 && mx <= 2560 && my >= 2780 && my <= 3346;
}).map(l => ({ net: l.getState_Net(), x1: Math.round(l.getState_StartX()), y1: Math.round(l.getState_StartY()), x2: Math.round(l.getState_EndX()), y2: Math.round(l.getState_EndY()) }));

return { imp, preLines, postLines, preVias, postVias, totalComps: comps.length, out, l1Top };
"""
res = invoke_js_body(SESSION, js, timeout_ms=120000)["parsed"]["value"]
print(json.dumps(res, ensure_ascii=False, indent=2))
