#!/usr/bin/env python3
import json, sys
from pathlib import Path
from collections import defaultdict

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const allLines = await eda.pcb_PrimitiveLine.getAll();
const allVias = await eda.pcb_PrimitiveVia.getAll();
const hdmiNets = new Set(['HDMI_TX_CLKN','HDMI_TX_CLKP','HDMI_TX_D0N','HDMI_TX_D0P','HDMI_TX_D1N','HDMI_TX_D1P','HDMI_TX_D2N','HDMI_TX_D2P','HDMITX_SCL','HDMITX_SDA','HDMI_TX_HPDIN','HDMITX_CEC','HDMI_5V']);
const tracks = allLines.filter(l => hdmiNets.has(String(l.getState_Net()||''))).map(l => ({
  id: l.getState_PrimitiveId(), net: String(l.getState_Net()), lay: l.getState_Layer(),
  x1: Math.round(l.getState_StartX()*10)/10, y1: Math.round(l.getState_StartY()*10)/10,
  x2: Math.round(l.getState_EndX()*10)/10, y2: Math.round(l.getState_EndY()*10)/10,
  w: Math.round((l.getState_LineWidth()||3.8)*100)/100
}));
const vias = allVias.filter(v => hdmiNets.has(String(v.getState_Net()||''))).map(v => ({
  id: v.getState_PrimitiveId(), net: String(v.getState_Net()),
  x: Math.round(v.getState_X()*10)/10, y: Math.round(v.getState_Y()*10)/10
}));
return { tracks, vias };
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]
by_net_t = defaultdict(list)
for t in res["tracks"]: by_net_t[t["net"]].append(t)
by_net_v = defaultdict(list)
for v in res["vias"]: by_net_v[v["net"]].append(v)

for n in sorted(set(list(by_net_t.keys()) + list(by_net_v.keys()))):
    ts = by_net_t[n]; vs = by_net_v[n]
    south_t = [t for t in ts if min(t["y1"], t["y2"]) < 2000]
    north_t = [t for t in ts if min(t["y1"], t["y2"]) >= 2000]
    south_v = [v for v in vs if v["y"] < 2000]
    north_v = [v for v in vs if v["y"] >= 2000]
    print(f"{n:16s} | south: {len(south_t):2d} trk, {len(south_v):2d} via | north: {len(north_t):2d} trk, {len(north_v):2d} via")
    for v in south_v:
        print(f"    S-via {v['id']} ({v['x']},{v['y']})")
    if n in ('HDMI_TX_CLKN','HDMI_TX_CLKP','HDMI_TX_D0N','HDMI_TX_D0P','HDMI_TX_D1N','HDMI_TX_D2P') and south_t:
        lays = sorted(set(t["lay"] for t in south_t))
        xs = [x for t in south_t for x in (t["x1"], t["x2"])]
        ys = [y for t in south_t for y in (t["y1"], t["y2"])]
        print(f"    S-trk lays={lays} x=[{min(xs)},{max(xs)}] y=[{min(ys)},{max(ys)}]")
