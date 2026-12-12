#!/usr/bin/env python3
"""Inspect exact pad/via/track islands of the last 6 open nets on live PCB."""
import json, math, sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router
import route_rk3566_6l as r6

NETS = ["VCC_3V3", "CLK32K_IN", "HDMITX_SCL", "HDMITX_SDA", "VCCA1V8_PMU", "HDMI_5V"]

js = f"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
const target = new Set({json.dumps(NETS)});
const comps = await eda.pcb_PrimitiveComponent.getAll();
const padOwner = {{}};
for (const c of comps) {{
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const cid = String(c.getState_PrimitiveId());
  for (const r of (c.getState_Pads ? c.getState_Pads() : []) || []) {{
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    padOwner[cid + sid] = des; padOwner[sid] = des;
  }}
}}
const allLines = await eda.pcb_PrimitiveLine.getAll();
const allVias = await eda.pcb_PrimitiveVia.getAll();
const allPads = await eda.pcb_PrimitivePad.getAll();
return {{
  pads: allPads.filter(p => target.has(String(p.getState_Net()||''))).map(p => ({{
    des: padOwner[String(p.getState_PrimitiveId())] || '',
    num: String(p.getState_PadNumber()||''), net: String(p.getState_Net()),
    x: Math.round(p.getState_X()*10)/10, y: Math.round(p.getState_Y()*10)/10,
    lay: p.getState_Layer(), size: p.getState_Pad(), rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0)||0),
  }})),
  vias: allVias.filter(v => target.has(String(v.getState_Net()||''))).map(v => ({{
    net: String(v.getState_Net()), x: Math.round(v.getState_X()*10)/10, y: Math.round(v.getState_Y()*10)/10,
  }})),
  tracks: allLines.filter(l => target.has(String(l.getState_Net()||''))).map(l => ({{
    net: String(l.getState_Net()), lay: l.getState_Layer(),
    x1: Math.round(l.getState_StartX()*10)/10, y1: Math.round(l.getState_StartY()*10)/10,
    x2: Math.round(l.getState_EndX()*10)/10, y2: Math.round(l.getState_EndY()*10)/10,
    w: l.getState_LineWidth() || 3.8,
  }})),
}};
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]

for net in NETS:
    ps = [p for p in res["pads"] if p["net"] == net]
    vs = [v for v in res["vias"] if v["net"] == net]
    ts = [t for t in res["tracks"] if t["net"] == net]
    # STRICT connectivity: track endpoint must be inside pad bbox (dist <= 0.1) or via center within via_r
    P, V, T = len(ps), len(vs), len(ts)
    uf = list(range(P + V + T))
    def find(k):
        while uf[k] != k: uf[k] = uf[uf[k]]; k = uf[k]
        return k
    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb: uf[rb] = ra
    for pi, p in enumerate(ps):
        hw, hh = pcb_router.pad_half_extents(p["size"], p["rot"])
        lays = {1,2,16,17} if p["lay"] == 12 else {p["lay"]}
        for vi, v in enumerate(vs):
            if pcb_router.seg_dist_to_rect(v["x"], v["y"], v["x"], v["y"], p["x"], p["y"], hw, hh) <= 2.5:
                union(pi, P + vi)
        for ti, t in enumerate(ts):
            if t["lay"] in lays:
                if pcb_router.seg_dist_to_rect(t["x1"], t["y1"], t["x2"], t["y2"], p["x"], p["y"], hw, hh) <= 0.5:
                    union(pi, P + V + ti)
    for vi, v in enumerate(vs):
        for ti, t in enumerate(ts):
            if pcb_router._point_to_seg_dist(v["x"], v["y"], t["x1"], t["y1"], t["x2"], t["y2"]) <= 4.0:
                union(P + vi, P + V + ti)
    for i in range(T):
        for j in range(i + 1, T):
            if ts[i]["lay"] == ts[j]["lay"]:
                if pcb_router._seg_to_seg_dist(ts[i]["x1"], ts[i]["y1"], ts[i]["x2"], ts[i]["y2"], ts[j]["x1"], ts[j]["y1"], ts[j]["x2"], ts[j]["y2"]) <= 1.0:
                    union(P + V + i, P + V + j)
    # Also union via-in-L17-zone ONLY for VCC_3V3
    zones = [z for z in r6.L17_ZONES if z[0] == net]
    for _, zx0, zy0, zx1, zy1 in zones:
        in_z = [P + vi for vi, v in enumerate(vs) if zx0 <= v["x"] <= zx1 and zy0 <= v["y"] <= zy1]
        for k in range(1, len(in_z)): union(in_z[0], in_z[k])
    grps = defaultdict(list)
    for pi, p in enumerate(ps):
        grps[find(pi)].append(f"{p['des']}.{p['num']}({p['x']},{p['y']},L{p['lay']})")
    print(f"\n=== {net} ({len(ps)} pads, {len(vs)} vias, {len(ts)} trks) -> {len(grps)} strict islands ===")
    for k, (r, members) in enumerate(sorted(grps.items(), key=lambda kv: len(kv[1]))):
        print(f"  Island {k} ({len(members)} pads): {members[:8]}")
