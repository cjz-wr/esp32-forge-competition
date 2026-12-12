#!/usr/bin/env python3
"""Check exact pad extents of all edge connectors against board outline [0..3858, 0..3346]."""
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router
import route_rk3566_6l as r6

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const comps = await eda.pcb_PrimitiveComponent.getAll();
const padOwner = {};
const compPos = {};
for (const c of comps) {
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  compPos[des] = { x: c.getState_X(), y: c.getState_Y(), rot: c.getState_Rotation ? c.getState_Rotation() : 0 };
  const cid = String(c.getState_PrimitiveId());
  for (const r of (c.getState_Pads ? c.getState_Pads() : []) || []) {
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    padOwner[cid + sid] = des; padOwner[sid] = des;
  }
}
const allPads = await eda.pcb_PrimitivePad.getAll();
const target = new Set(['J_HDMI','J_TF','USB_A1','USB_A2','J_ETH','USB_PWR1','USB_DBG1','J_ANT','U_ESD1','U_ESD2','D_HDMI5V','C_HDMI5V','R_HD_HPD','R_HD_SCL','R_HD_SDA']);
const out = {};
for (const p of allPads) {
  const des = padOwner[String(p.getState_PrimitiveId())] || '';
  if (!target.has(des)) continue;
  if (!out[des]) out[des] = [];
  out[des].push({
    num: String(p.getState_PadNumber()||''),
    x: p.getState_X(), y: p.getState_Y(), lay: p.getState_Layer(),
    size: p.getState_Pad(), rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0)||0),
  });
}
return { compPos, out };
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]
W, H = r6.BOARD_W, r6.BOARD_H
print(f"Board Outline: X=[0 .. {W}], Y=[0 .. {H}] (98.0 x 85.0 mm)\n")
for des, ps in sorted(res["out"].items()):
    xmin = min(p["x"] - pcb_router.pad_half_extents(p["size"], p["rot"])[0] for p in ps)
    xmax = max(p["x"] + pcb_router.pad_half_extents(p["size"], p["rot"])[0] for p in ps)
    ymin = min(p["y"] - pcb_router.pad_half_extents(p["size"], p["rot"])[1] for p in ps)
    ymax = max(p["y"] + pcb_router.pad_half_extents(p["size"], p["rot"])[1] for p in ps)
    cp = res["compPos"].get(des, {})
    flags = []
    if xmin < 15: flags.append(f"LEFT_OUT({xmin:.1f})")
    if xmax > W - 15: flags.append(f"RIGHT_OUT({W-xmax:.1f})")
    if ymin < 15: flags.append(f"BOT_OUT({ymin:.1f})")
    if ymax > H - 15: flags.append(f"TOP_OUT({H-ymax:.1f})")
    print(f"{des:10s} pos=({cp.get('x',0):6.1f},{cp.get('y',0):6.1f},rot={cp.get('rot',0):3.0f}) | pads X=[{xmin:6.1f}..{xmax:6.1f}] Y=[{ymin:6.1f}..{ymax:6.1f}] | {'OK' if not flags else 'WARN: ' + ', '.join(flags)}")
