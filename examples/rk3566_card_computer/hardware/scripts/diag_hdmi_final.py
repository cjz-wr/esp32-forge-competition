#!/usr/bin/env python3
"""3-second exact diagnostic of the 6 Clearance Errors & 6 remaining HDMI TMDS nets."""
from __future__ import annotations
import json, math, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const clr = [];
for (const g of (drcRaw || [])) {
  if (g.name === 'Clearance Error') {
    for (const s of (g.list || [])) {
      for (const it of (s.list || [])) {
        const e = it.explanation && it.explanation.errData ? it.explanation.errData : {};
        clr.push({ sub: s.name, obj1: e.obj1, obj1Type: e.obj1Type, obj1Suf: e.obj1Suffix, obj2: e.obj2, obj2Type: e.obj2Type, obj2Suf: e.obj2Suffix, layers: e.layerIds, pos: e.position });
      }
    }
  }
}
const allComps = await eda.pcb_PrimitiveComponent.getAll();
const padOwner = {};
for (const c of allComps) {
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const cid = String(c.getState_PrimitiveId());
  for (const r of (c.getState_Pads ? c.getState_Pads() : []) || []) {
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    padOwner[cid + sid] = des; padOwner[sid] = des;
  }
}
const tracks = (await eda.pcb_PrimitiveLine.getAll()).filter(l => [1,2,16,17].includes(l.getState_Layer())).map(l => ({
  id: l.getState_PrimitiveId(), net: String(l.getState_Net()||''), layer: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(), w: l.getState_LineWidth()||3.8
}));
const vias = (await eda.pcb_PrimitiveVia.getAll()).map(v => ({
  id: v.getState_PrimitiveId(), net: String(v.getState_Net()||''), x: v.getState_X(), y: v.getState_Y()
}));
const pads = (await eda.pcb_PrimitivePad.getAll()).map(p => ({
  des: padOwner[String(p.getState_PrimitiveId())] || '',
  num: String(p.getState_PadNumber()||''), net: String(p.getState_Net()||''),
  x: p.getState_X(), y: p.getState_Y(), layer: p.getState_Layer()
}));
return { clr, tracks, vias, pads };
"""
d = invoke_js_body(SESSION, js, timeout_ms=60000)["parsed"]["value"]
print("CLEARANCE ERRORS (6):")
for c in d["clr"]:
    print(" ", c)

print("\nU1 RING-2 HDMI BALLS (AP32, AP33, AP35, AP36):")
for p in d["pads"]:
    if p["des"] == "U1" and p["num"] in ("AP32", "AP33", "AP35", "AP36"):
        px, py = p["x"], p["y"]
        nt = [(t["layer"], t["net"], round(pcb_router._point_to_seg_dist(px, py, t["x1"], t["y1"], t["x2"], t["y2"]), 1), t["id"])
              for t in d["tracks"] if pcb_router._point_to_seg_dist(px, py, t["x1"], t["y1"], t["x2"], t["y2"]) < 14.0]
        nv = [(v["net"], round(math.hypot(px-v["x"], py-v["y"]), 1), v["id"]) for v in d["vias"] if math.hypot(px-v["x"], py-v["y"]) < 16.0]
        print(f"  U1.{p['num']} ({p['net']}) @ ({px:.1f},{py:.1f}): tracks<14={nt} | vias<16={nv}")
