#!/usr/bin/env python3
"""Inspect the exact bounding box & blocking tracks/vias around the south islands of TMDS + PMIC_INT_L + UART2_RX."""
import json, math, sys
from collections import defaultdict, Counter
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
const tracks = allLines.filter(l => [1,2,16,17].includes(l.getState_Layer())).map(l => ({
  id: l.getState_PrimitiveId(), net: String(l.getState_Net() || ''), layer: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(),
  width: l.getState_LineWidth() || 3.8,
}));
const vias = allVias.map(v => ({
  id: v.getState_PrimitiveId(), net: String(v.getState_Net() || ''),
  x: v.getState_X(), y: v.getState_Y(), diameter: v.getState_Diameter() || 10.0,
}));
return { tracks, vias };
"""
live = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]
tracks = live["tracks"]
vias = live["vias"]

# Check what crosses the horizontal box x in [1920..2260], y in [1310..1460] on each layer!
print("=== LONG/WALL TRACKS IN SOUTH-BGA BOX (x:1920..2250, y:1310..1450) ===")
for lay in (1, 16, 17, 2):
    print(f"\n--- LAYER {lay} ---")
    hits = []
    for t in tracks:
        if t["layer"] != lay: continue
        if max(t["x1"], t["x2"]) >= 1940 and min(t["x1"], t["x2"]) <= 2200 and max(t["y1"], t["y2"]) >= 1320 and min(t["y1"], t["y2"]) <= 1435:
            hits.append(t)
    # Group by net and show x/y span
    by_n = defaultdict(list)
    for t in hits: by_n[t["net"]].append(t)
    for n, ts in sorted(by_n.items()):
        xs = [x for t in ts for x in (t["x1"], t["x2"])]
        ys = [y for t in ts for y in (t["y1"], t["y2"])]
        print(f"  {n:18s} ({len(ts):2d} segs) x=[{min(xs):6.1f}..{max(xs):6.1f}] y=[{min(ys):6.1f}..{max(ys):6.1f}]")

# Also check PMIC_INT_L & UART2_RX exact two islands (vias & tracks)
for net in ("PMIC_INT_L", "UART2_RX"):
    print(f"\n=== {net} VIA & TRACK ENDPOINTS ===")
    for v in vias:
        if v["net"] == net and 1250 <= v["y"] <= 1650:
            print(f"  VIA {v['id']} ({v['x']:.1f},{v['y']:.1f})")
    for t in tracks:
        if t["net"] == net and max(t["y1"], t["y2"]) >= 1250 and min(t["y1"], t["y2"]) <= 1650:
            print(f"  TRK L{t['layer']} {t['id']} ({t['x1']:.1f},{t['y1']:.1f})->({t['x2']:.1f},{t['y2']:.1f})")
