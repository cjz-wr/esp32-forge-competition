#!/usr/bin/env python3
"""Audit pad-to-board-edge clearance in mm across ALL 143 components! Flags any pad < 1.0mm (39.4mil) from board edge."""
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router
import route_rk3566_6l as r6

js = r"""
const cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(()=>null);
if (!cur || cur.documentType !== 3) {
  const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
  await new Promise(r => setTimeout(r, 600));
}
const comps = await eda.pcb_PrimitiveComponent.getAll();
const padOwner = {};
for (const c of comps) {
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const cid = String(c.getState_PrimitiveId());
  for (const r of (c.getState_Pads ? c.getState_Pads() : []) || []) {
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    padOwner[cid + sid] = des; padOwner[sid] = des;
  }
}
const allPads = await eda.pcb_PrimitivePad.getAll();
const byDes = {};
for (const p of allPads) {
  const des = padOwner[String(p.getState_PrimitiveId())] || '(free)';
  if (!byDes[des]) byDes[des] = [];
  byDes[des].push({
    num: String(p.getState_PadNumber()||''), x: p.getState_X(), y: p.getState_Y(), lay: p.getState_Layer(),
    size: p.getState_Pad(), rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0)||0),
  });
}
return byDes;
"""
by_des = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]
W, H = r6.BOARD_W, r6.BOARD_H
rows = []
for des, ps in by_des.items():
    if des == "(free)": continue
    d_left = min(p["x"] - pcb_router.pad_half_extents(p["size"], p["rot"])[0] for p in ps)
    d_right = min(W - (p["x"] + pcb_router.pad_half_extents(p["size"], p["rot"])[0]) for p in ps)
    d_bot = min(p["y"] - pcb_router.pad_half_extents(p["size"], p["rot"])[1] for p in ps)
    d_top = min(H - (p["y"] + pcb_router.pad_half_extents(p["size"], p["rot"])[1]) for p in ps)
    d_min = min(d_left, d_right, d_bot, d_top)
    edge = ["LEFT", "RIGHT", "BOT", "TOP"][[d_left, d_right, d_bot, d_top].index(d_min)]
    rows.append((d_min, des, edge))
rows.sort()
print(f"=== ALL COMPONENTS WITH PAD-TO-EDGE < 3.0mm (118mil) ===")
for d_min, des, edge in rows:
    mm = d_min * 0.0254
    if mm < 3.0:
        status = "OK (>=1.0mm)" if mm >= 1.0 else ("TIGHT (0.5-1.0mm)" if mm >= 0.5 else "TOO_CLOSE (<0.5mm)")
        print(f"  {des:12s} | {edge:5s} edge | {d_min:6.1f} mil ({mm:5.2f} mm) | {status}")
