#!/usr/bin/env python3
"""Quick 2D ASCII X-ray of L17, L16, L2 around U1 south (x=1960..2800, y=1140..1580) + flood-fill extent of AP35/AP36/PMIC_INT_L."""
import math, sys
from collections import deque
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
    id: l.getState_PrimitiveId(), net: String(l.getState_Net() || ''), layer: l.getState_Layer(),
    x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(),
    width: l.getState_LineWidth() || 3.8,
  })),
  vias: allVias.map(v => ({
    id: v.getState_PrimitiveId(), net: String(v.getState_Net() || ''),
    x: v.getState_X(), y: v.getState_Y(), diameter: v.getState_Diameter() || 10.0,
  })),
  pads: allPads.filter(p => p.getState_Layer() === 12).map(p => ({
    net: String(p.getState_Net() || ''), x: p.getState_X(), y: p.getState_Y(),
    size: p.getState_Pad(), rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
  })),
};
"""
live = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]
tracks = live["tracks"]
vias = live["vias"]

# Check ALL L17 tracks with y in [1120..1500] and x in [1950..2760]
print("=== ALL L17 TRACKS in x=[1950..2760], y=[1120..1500] ===")
l17_nets = {}
for t in tracks:
    if t["layer"] != 17: continue
    if max(t["x1"], t["x2"]) >= 1950 and min(t["x1"], t["x2"]) <= 2760 and max(t["y1"], t["y2"]) >= 1120 and min(t["y1"], t["y2"]) <= 1500:
        l17_nets.setdefault(t["net"], []).append(t)
for n, ts in sorted(l17_nets.items()):
    xs = [x for t in ts for x in (t["x1"], t["x2"])]
    ys = [y for t in ts for y in (t["y1"], t["y2"])]
    print(f"  {n:18s} ({len(ts):2d}) x=[{min(xs):6.1f}..{max(xs):6.1f}] y=[{min(ys):6.1f}..{max(ys):6.1f}]")

# Check what tracks/vias block straight-line L17 from (2064, 1406) -> (2064, 1200) -> (2720, 1200)
print("\n=== SCAN L17 HORIZONTAL CHANNELS x=2060..2720 for y=1150..1380 (step 12) ===")
for y in range(1150, 1390, 12):
    blockers = set()
    for t in tracks:
        if t["layer"] != 17: continue
        if pcb_router._seg_to_seg_dist(2060, y, 2720, y, t["x1"], t["y1"], t["x2"], t["y2"]) < 6.0:
            blockers.add(f"T:{t['net']}")
    for v in vias:
        if pcb_router._point_to_seg_dist(v["x"], v["y"], 2060, y, 2720, y) < 10.6:
            blockers.add(f"V:{v['net']}({v['x']:.0f},{v['y']:.0f})")
    print(f"  y={y}: {len(blockers):2d} blockers -> {sorted(blockers)[:6]}")

print("\n=== SCAN L17 VERTICAL DROP x=2056..2110 from y=1406 down to y=1160 ===")
for x in range(2056, 2116, 8):
    blockers = set()
    for t in tracks:
        if t["layer"] != 17: continue
        if pcb_router._seg_to_seg_dist(x, 1160, x, 1406, t["x1"], t["y1"], t["x2"], t["y2"]) < 6.0:
            blockers.add(f"T:{t['net']}")
    for v in vias:
        if pcb_router._point_to_seg_dist(v["x"], v["y"], x, 1160, x, 1406) < 10.6:
            blockers.add(f"V:{v['net']}({v['x']:.0f},{v['y']:.0f})")
    print(f"  x={x}: {len(blockers):2d} blockers -> {sorted(blockers)[:6]}")

# Also check PMIC_INT_L north island (2037.5, 1539.2) surrounding blockers!
print("\n=== PMIC_INT_L (2037.5, 1539.2) & UART2_RX (2037.5, 1462.5) VIAS within 60mil ===")
for label, vx0, vy0 in [("PMIC_INT_L", 2037.5, 1539.2), ("UART2_RX", 2037.5, 1462.5)]:
    print(f"-- {label} ({vx0},{vy0}) --")
    for lay in (16, 17, 2):
        # check 8 directions length 40mil
        dirs = []
        for dx, dy, dn in [(0,-1,"S"),(0,1,"N"),(1,0,"E"),(-1,0,"W"),(1,-1,"SE"),(-1,-1,"SW"),(1,1,"NE"),(-1,1,"NW")]:
            x2, y2 = vx0 + dx*35, vy0 + dy*35
            hit = None
            for t in tracks:
                if t["layer"] != lay or t["net"] == label: continue
                if pcb_router._seg_to_seg_dist(vx0, vy0, x2, y2, t["x1"], t["y1"], t["x2"], t["y2"]) < 6.0:
                    hit = f"T:{t['net']}"; break
            if not hit:
                for v in vias:
                    if v["net"] == label or math.hypot(v["x"]-vx0, v["y"]-vy0) < 2: continue
                    if pcb_router._point_to_seg_dist(v["x"], v["y"], vx0, vy0, x2, y2) < 10.5:
                        hit = f"V:{v['net']}"; break
            dirs.append(f"{dn}:{'OPEN' if not hit else hit}")
        print(f"  L{lay}: " + " | ".join(dirs))
