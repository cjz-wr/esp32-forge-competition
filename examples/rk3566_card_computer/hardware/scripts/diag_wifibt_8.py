#!/usr/bin/env python3
"""3-second exact X-ray diagnostic of why the remaining 8 Wi-Fi/BT nets couldn't exit."""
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
  id: v.getState_PrimitiveId(), net: String(v.getState_Net()||''), x: v.getState_X(), y: v.getState_Y(), d: v.getState_Diameter()||10
}));
const pads = (await eda.pcb_PrimitivePad.getAll()).map(p => ({
  des: padOwner[String(p.getState_PrimitiveId())] || '',
  num: String(p.getState_PadNumber()||''), net: String(p.getState_Net()||''),
  x: p.getState_X(), y: p.getState_Y(), layer: p.getState_Layer(), size: p.getState_Pad(),
  rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0)||0),
}));
return { tracks, vias, pads };
"""
d = invoke_js_body(SESSION, js, timeout_ms=60000)["parsed"]["value"]
tracks, vias, pads = d["tracks"], d["vias"], d["pads"]

# 1. Inspect the 3 blocked U1 pads (1D18, F37, G37) — what is within 20mil on L1, L16, L17, L2?
for p in pads:
    if p["des"] == "U1" and p["num"] in ("1D18", "F37", "G37"):
        px, py = p["x"], p["y"]
        near_t = []
        for t in tracks:
            dist = pcb_router._point_to_seg_dist(px, py, t["x1"], t["y1"], t["x2"], t["y2"])
            if dist < 24.0:
                near_t.append((t["layer"], t["net"], round(dist, 1), t["id"]))
        near_v = [(v["net"], round(math.hypot(px-v["x"], py-v["y"]), 1)) for v in vias if math.hypot(px-v["x"], py-v["y"]) < 24.0]
        print(f"U1.{p['num']} ({p['net']}) @ ({px:.1f},{py:.1f}): near_tracks={near_t} | near_vias={near_v}")

# 2. Inspect U_WIFI pads for UART1_TX/RX, BT_REG_ON, BT_WAKE_HOST, BT_HOST_WAKE — check pad extents and nearby obstacles!
for p in pads:
    if p["des"] == "U_WIFI" and p["net"] in ("UART1_TX", "UART1_RX", "BT_REG_ON", "BT_WAKE_HOST", "BT_HOST_WAKE", "SDMMC1_D2"):
        hw, hh = pcb_router.pad_half_extents(p["size"], p["rot"])
        print(f"U_WIFI.{p['num']} ({p['net']}) @ ({p['x']:.1f},{p['y']:.1f}) size={p['size']} hw={hw:.1f} hh={hh:.1f}")
        # Check neighbors
        nbrs = [(q["num"], q["net"], round(math.hypot(q["x"]-p["x"], q["y"]-p["y"]), 1)) for q in pads if q["des"] == "U_WIFI" and q is not p and math.hypot(q["x"]-p["x"], q["y"]-p["y"]) < 42]
        print(f"   nbrs: {nbrs}")
