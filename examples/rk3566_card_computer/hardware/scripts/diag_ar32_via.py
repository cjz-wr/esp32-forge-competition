#!/usr/bin/env python3
"""Check exact via_clear candidates inside AR32 (HDMI_TX_CLKP) L1 reach pocket [1948..2024, 1376..1416]."""
import math, sys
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
const allLines = await eda.pcb_PrimitiveLine.getAll();
const allVias = await eda.pcb_PrimitiveVia.getAll();
const allPads = await eda.pcb_PrimitivePad.getAll();
return {
  tracks: allLines.filter(l => [1,2,16,17].includes(l.getState_Layer())).map(l => ({
    id: l.getState_PrimitiveId(), net: String(l.getState_Net()||''), layer: l.getState_Layer(),
    x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(),
    width: l.getState_LineWidth()||3.8,
  })),
  vias: allVias.map(v => ({ net: String(v.getState_Net()||''), x: v.getState_X(), y: v.getState_Y(), diameter: v.getState_Diameter()||10.0 })),
  pads: allPads.filter(p => p.getState_X() >= 1920 && p.getState_X() <= 2060 && p.getState_Y() >= 1350 && p.getState_Y() <= 1450).map(p => ({
    net: String(p.getState_Net()||''), x: p.getState_X(), y: p.getState_Y(), layer: p.getState_Layer(),
    size: p.getState_Pad(), rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0)||0),
  })),
};
"""
live = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]
tracks = live["tracks"]; vias = live["vias"]
pads = []
for p in live["pads"]:
    hw, hh = pcb_router.pad_half_extents(p["size"], p["rot"])
    pads.append({**p, "hw": hw, "hh": hh})

def check_pt(vx, vy):
    hits = []
    for v in vias:
        d = math.hypot(vx - v["x"], vy - v["y"])
        if d < 14.2: hits.append(f"V:{v['net']}({v['x']:.0f},{v['y']:.0f}) d={d:.1f}")
    for p in pads:
        if p["net"] == "HDMI_TX_CLKP": continue
        d = pcb_router.seg_dist_to_rect(vx, vy, vx, vy, p["x"], p["y"], p["hw"], p["hh"])
        if d < 8.7: hits.append(f"P:{p['net']}({p['x']:.1f},{p['y']:.1f}) d={d:.1f}")
    for t in tracks:
        if t["net"] == "HDMI_TX_CLKP": continue
        d = pcb_router._point_to_seg_dist(vx, vy, t["x1"], t["y1"], t["x2"], t["y2"])
        if d < 5.0 + t["width"]*0.5 + 3.62:
            hits.append(f"T:L{t['layer']}:{t['net']}({t['id'][:6]}) d={d:.1f}")
    return hits

print("=== Check AR32 (2016.8, 1412.3) ===")
print(" ", check_pt(2016.8, 1412.3))

print("=== Best points in x=1950..2022, y=1378..1414 (step 3) ===")
best = []
for x in range(1950, 2023, 3):
    for y in range(1378, 1415, 3):
        h = check_pt(x, y)
        if len(h) <= 1:
            best.append((len(h), x, y, h))
best.sort()
for item in best[:20]:
    print(" ", item)
