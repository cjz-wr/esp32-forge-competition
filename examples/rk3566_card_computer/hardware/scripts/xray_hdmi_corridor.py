#!/usr/bin/env python3
"""3-second reachability X-ray: find the EXACT y-band blocking the north-south corridor (y=1450..2910)
between U_ESD1/2 and U1 across ALL 4 routing layers (L1, L16, L17, L2)!"""
from __future__ import annotations
import json, math, sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router
import route_rk3566_6l as r6

SESSION = r6.SESSION
L17_ZONES = r6.L17_ZONES

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const tracks = (await eda.pcb_PrimitiveLine.getAll()).filter(l => [1,2,16,17].includes(l.getState_Layer())).map(l => ({
  net: String(l.getState_Net()||''), layer: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(), w: l.getState_LineWidth()||3.8
}));
const vias = (await eda.pcb_PrimitiveVia.getAll()).map(v => ({
  net: String(v.getState_Net()||''), x: v.getState_X(), y: v.getState_Y(), d: v.getState_Diameter()||10
}));
return { tracks, vias };
"""
d = invoke_js_body(SESSION, js, timeout_ms=60000)["parsed"]["value"]
tracks, vias = d["tracks"], d["vias"]

# Check how many open vertical 12mil slots exist across x=100..3750 at y=1600, 1800, 2000, 2200, 2400, 2600, 2800 on each layer!
for lay in (1, 16, 17, 2):
    print(f"\n=== Layer L{lay} open X-windows (clear of tracks & L17 zones, step=20mil) ===")
    ltracks = [t for t in tracks if t["layer"] == lay]
    for y in (1500, 1700, 1900, 2100, 2300, 2500, 2700, 2880):
        open_xs = []
        for x in range(100, 3760, 20):
            ok = True
            if lay == 17:
                for zn, x0, y0, x1, y1 in L17_ZONES:
                    if x0 - 15 <= x <= x1 + 15 and y0 - 15 <= y <= y1 + 15:
                        ok = False; break
            if ok:
                for t in ltracks:
                    if pcb_router._point_to_seg_dist(x, y, t["x1"], t["y1"], t["x2"], t["y2"]) < 10.0:
                        ok = False; break
            if ok:
                open_xs.append(x)
        # Compress contiguous runs >= 60mil
        runs = []
        if open_xs:
            s = p = open_xs[0]
            for x in open_xs[1:]:
                if x == p + 20: p = x
                else:
                    if p - s >= 60: runs.append((s, p))
                    s = p = x
            if p - s >= 60: runs.append((s, p))
        print(f"  y={y:4d}: {runs}")
