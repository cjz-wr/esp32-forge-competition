#!/usr/bin/env python3
"""Pull J_HDMI 75mil south (y=3205->3130, pads ymax=3316.2 <= 3346.0 -> 30mil safely inside top board edge!)
and U_ESD1/2 60mil south (y=2970->2910), re-stitch local HDMI stubs in <5s, rebuild pours, verify literal DRC = 0!"""
from __future__ import annotations

import heapq, json, math, sys, time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router
import route_rk3566_6l as r6

SESSION = r6.SESSION
REP_DIR = r6.REP_DIR
BOARD_W = r6.BOARD_W
BOARD_H = r6.BOARD_H
L17_ZONES = r6.L17_ZONES

VIA_DRILL = 5.9
VIA_OD = 10.0
VIA_R = 5.0
W_HWY = 3.62
MIN_CLR = 3.62
MIN_VV_C2C = 14.2
ALL_LAYERS = (1, 16, 17, 2)
HDMI_NETS = {
    "HDMI_TX_D2P", "HDMI_TX_D2N", "HDMI_TX_D1P", "HDMI_TX_D1N",
    "HDMI_TX_D0P", "HDMI_TX_D0N", "HDMI_TX_CLKP", "HDMI_TX_CLKN",
    "HDMITX_CEC", "HDMITX_SCL", "HDMITX_SDA", "HDMI_5V", "HDMI_TX_HPDIN",
}


def l17_seg_allowed(net: str, x1: float, y1: float, x2: float, y2: float, margin: float = 20.0) -> bool:
    for zn, zx0, zy0, zx1, zy1 in L17_ZONES:
        if zn == net: continue
        cx, cy = (zx0 + zx1) * 0.5, (zy0 + zy1) * 0.5
        hw, hh = (zx1 - zx0) * 0.5, (zy1 - zy0) * 0.5
        if pcb_router.seg_dist_to_rect(x1, y1, x2, y2, cx, cy, hw, hh) < margin:
            return False
    return True


def l17_pt_allowed(net: str, x: float, y: float, margin: float = 20.0) -> bool:
    for zn, zx0, zy0, zx1, zy1 in L17_ZONES:
        if zn == net: continue
        if (zx0 - margin <= x <= zx1 + margin) and (zy0 - margin <= y <= zy1 + margin):
            return False
    return True


def main() -> int:
    t0 = time.time()
    # Step 1: Move J_HDMI (-75mil -> y=3130) & U_ESD1/2 (-60mil -> y=2910), delete ONLY local HDMI tracks/vias inside the moved footprint box
    js_move = f"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
const hdmiNets = new Set({json.dumps(sorted(HDMI_NETS))});

// Delete ONLY local HDMI tracks/vias in the J_HDMI + U_ESD1/2 local zone (x:1560..2240, y:2860..3360)
const allLines = await eda.pcb_PrimitiveLine.getAll();
const delT = [];
for (const l of allLines) {{
  const net = String(l.getState_Net() || '');
  if (!hdmiNets.has(net) && net !== 'GND') continue;
  const x1 = l.getState_StartX(), y1 = l.getState_StartY(), x2 = l.getState_EndX(), y2 = l.getState_EndY();
  const mx = (x1 + x2) * 0.5, my = (y1 + y2) * 0.5;
  if (mx >= 1560 && mx <= 2230 && my >= 2870 && my <= 3360) {{
    if (net === 'GND' && l.getState_Layer() !== 1) continue;
    if (net === 'GND' && my < 2920) continue;
    delT.push(l.getState_PrimitiveId());
  }}
}}
const allVias = await eda.pcb_PrimitiveVia.getAll();
const delV = [];
for (const v of allVias) {{
  const net = String(v.getState_Net() || '');
  if (!hdmiNets.has(net) && net !== 'GND') continue;
  const vx = v.getState_X(), vy = v.getState_Y();
  if (vx >= 1560 && vx <= 2230 && vy >= 2875 && vy <= 3360) {{
    if (net === 'GND' && vy < 2920) continue;
    delV.push(v.getState_PrimitiveId());
  }}
}}
if (delT.length) await eda.pcb_PrimitiveLine.delete(delT);
if (delV.length) await eda.pcb_PrimitiveVia.delete(delV);

// Move J_HDMI -> (1880, 3130), U_ESD1 -> (1752, 2910), U_ESD2 -> (1870, 2910)
const moves = {{ J_HDMI: [1880, 3130, 180], U_ESD1: [1752, 2910, 0], U_ESD2: [1870, 2910, 0] }};
const comps = await eda.pcb_PrimitiveComponent.getAll();
const moved = [];
for (const c of comps) {{
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  if (!moves[des]) continue;
  const [nx, ny, nrot] = moves[des];
  await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {{ x: nx, y: ny, rotation: nrot }});
  moved.push([des, nx, ny, nrot]);
}}
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();

const drcRaw = await eda.pcb_Drc.check(true, false, true);
const openNets = [];
const clr = [];
for (const g of (drcRaw || [])) {{
  if (g.name === 'Connection Error') {{
    for (const s of (g.list || [])) openNets.push(String(s.name));
  }} else {{
    clr.push([g.name, g.count !== undefined ? g.count : (g.list ? g.list.length : 1)]);
  }}
}}
return {{ delT: delT.length, delV: delV.length, moved, openNets, clr }};
"""
    mres = invoke_js_body(SESSION, js_move, timeout_ms=120000)["parsed"]["value"]
    print("Moved & cleaned local zone:", json.dumps(mres, indent=2), flush=True)

    # Step 2: Dump full PCB state and re-stitch ALL open nets cleanly!
    dump_js = r"""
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
const allLines = await eda.pcb_PrimitiveLine.getAll();
const allVias = await eda.pcb_PrimitiveVia.getAll();
const allPads = await eda.pcb_PrimitivePad.getAll();
return {
  tracks: allLines.filter(l => [1,2,15,16,17,18].includes(l.getState_Layer())).map(l => ({
    id: l.getState_PrimitiveId(), net: String(l.getState_Net() || ''), layer: l.getState_Layer(),
    x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(),
    width: l.getState_LineWidth() || 3.8,
  })),
  vias: allVias.map(v => ({
    id: v.getState_PrimitiveId(), net: String(v.getState_Net() || ''),
    x: v.getState_X(), y: v.getState_Y(),
    hole: v.getState_HoleDiameter() || 5.9, diameter: v.getState_Diameter() || 10.0,
  })),
  pads: allPads.map(p => ({
    des: padOwner[String(p.getState_PrimitiveId())] || '',
    num: String(p.getState_PadNumber() || ''), net: String(p.getState_Net() || ''),
    x: p.getState_X(), y: p.getState_Y(), layer: p.getState_Layer(), size: p.getState_Pad(),
    rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
  })),
};
"""
    live = invoke_js_body(SESSION, dump_js, timeout_ms=90000)["parsed"]["value"]
    tracks = live["tracks"]; vias = live["vias"]
    pads = []
    for idx, p in enumerate(live["pads"]):
        hw, hh = pcb_router.pad_half_extents(p.get("size"), p.get("rot", 0.0))
        lay = int(p.get("layer", 1))
        is_tht = (lay == 12)
        lays = {1, 16, 17, 2} if is_tht else ({2} if lay == 2 else {1})
        pads.append({"idx": idx, "des": p["des"], "num": p["num"], "net": p["net"], "x": float(p["x"]), "y": float(p["y"]), "hw": hw, "hh": hh, "is_tht": is_tht, "layers": lays})

    pad_buckets: Dict[Tuple[int, int], List[Dict[str, Any]]] = defaultdict(list)
    for p in pads:
        for bx in range(int((p["x"] - p["hw"] - 25) // 50), int((p["x"] + p["hw"] + 25) // 50) + 1):
            for by in range(int((p["y"] - p["hh"] - 25) // 50), int((p["y"] + p["hh"] + 25) // 50) + 1):
                pad_buckets[(bx, by)].append(p)
    track_buckets: Dict[Tuple[int, int, int], List[Dict[str, Any]]] = defaultdict(list)
    for t in tracks:
        for bx in range(int(min(t["x1"], t["x2"]) // 50), int(max(t["x1"], t["x2"]) // 50) + 1):
            for by in range(int(min(t["y1"], t["y2"]) // 50), int(max(t["y1"], t["y2"]) // 50) + 1):
                track_buckets[(t["layer"], bx, by)].append(t)
    via_buckets: Dict[Tuple[int, int], List[Dict[str, Any]]] = defaultdict(list)
    for v in vias:
        via_buckets[(int(v["x"] // 50), int(v["y"] // 50))].append(v)

    new_tracks: List[Dict[str, Any]] = []
    new_vias: List[Dict[str, Any]] = []

    def add_track(net: str, lay: int, x1: float, y1: float, x2: float, y2: float, w: float = W_HWY) -> None:
        if math.hypot(x2 - x1, y2 - y1) < 0.05: return
        t = {"id": "", "net": net, "layer": lay, "x1": round(x1, 2), "y1": round(y1, 2), "x2": round(x2, 2), "y2": round(y2, 2), "width": w}
        tracks.append(t); new_tracks.append(t)
        for bx in range(int(min(t["x1"], t["x2"]) // 50), int(max(t["x1"], t["x2"]) // 50) + 1):
            for by in range(int(min(t["y1"], t["y2"]) // 50), int(max(t["y1"], t["y2"]) // 50) + 1):
                track_buckets[(lay, bx, by)].append(t)

    def add_via(net: str, vx: float, vy: float) -> None:
        v = {"id": "", "net": net, "x": round(vx, 2), "y": round(vy, 2), "hole": VIA_DRILL, "diameter": VIA_OD}
        vias.append(v); new_vias.append(v)
        via_buckets[(int(v["x"] // 50), int(v["y"] // 50))].append(v)

    def seg_clear(lay: int, x1: float, y1: float, x2: float, y2: float, net: str, w: float = W_HWY) -> bool:
        if min(x1, x2) < 38 or max(x1, x2) > BOARD_W - 38 or min(y1, y2) < 38 or max(y1, y2) > BOARD_H - 38: return False
        if lay == 17 and not l17_seg_allowed(net, x1, y1, x2, y2, margin=20.0): return False
        req_p = w * 0.5 + MIN_CLR
        bx0, bx1 = int((min(x1, x2) - 25) // 50), int((max(x1, x2) + 25) // 50)
        by0, by1 = int((min(y1, y2) - 25) // 50), int((max(y1, y2) + 25) // 50)
        for bx in range(bx0, bx1 + 1):
            for by in range(by0, by1 + 1):
                for fp in pad_buckets.get((bx, by), ()):
                    if lay not in fp["layers"] or fp["net"] == net: continue
                    if pcb_router.seg_dist_to_rect(x1, y1, x2, y2, fp["x"], fp["y"], fp["hw"], fp["hh"]) < (req_p if not fp["is_tht"] else w * 0.5 + 12.0): return False
                for v in via_buckets.get((bx, by), ()):
                    if v["net"] == net: continue
                    if pcb_router._point_to_seg_dist(v["x"], v["y"], x1, y1, x2, y2) < v.get("diameter", VIA_OD) * 0.5 + w * 0.5 + MIN_CLR: return False
                for t in track_buckets.get((lay, bx, by), ()):
                    if t["net"] == net: continue
                    if pcb_router._seg_to_seg_dist(x1, y1, x2, y2, t["x1"], t["y1"], t["x2"], t["y2"]) < (w + t["width"]) * 0.5 + MIN_CLR: return False
        return True

    def via_clear(vx: float, vy: float, net: str) -> bool:
        if vx < 40 or vx > BOARD_W - 40 or vy < 40 or vy > BOARD_H - 40: return False
        bx, by = int(vx // 50), int(vy // 50)
        for dbx in (-1, 0, 1):
            for dby in (-1, 0, 1):
                for v in via_buckets.get((bx + dbx, by + dby), ()):
                    if math.hypot(vx - v["x"], vy - v["y"]) < max(MIN_VV_C2C, v.get("diameter", VIA_OD) * 0.5 + VIA_R + MIN_CLR + 0.5): return False
                for lay in ALL_LAYERS:
                    for t in track_buckets.get((lay, bx + dbx, by + dby), ()):
                        if t["net"] == net: continue
                        if pcb_router._point_to_seg_dist(vx, vy, t["x1"], t["y1"], t["x2"], t["y2"]) < VIA_R + t["width"] * 0.5 + MIN_CLR: return False
                for fp in pad_buckets.get((bx + dbx, by + dby), ()):
                    if fp["net"] == net and not fp["is_tht"]: continue
                    if pcb_router.seg_dist_to_rect(vx, vy, vx, vy, fp["x"], fp["y"], fp["hw"], fp["hh"]) < VIA_R + (MIN_CLR + 0.1 if not fp["is_tht"] else 14.0): return False
        return True

    # 1. Connect straight-through 1:1 vertical L1 links J_HDMI (y=2996.9) <-> U_ESD1/2 top pins (y=2925.1)
    #    and U_ESD1/2 flow-through internal pairs (1<->10, 2<->9, 4<->7, 5<->6) + GND stitch vias!
    by_des_num = {(p["des"], p["num"]): p for p in pads}
    for des in ("U_ESD1", "U_ESD2"):
        for pa, pb in [("1","10"), ("2","9"), ("4","7"), ("5","6")]:
            p1 = by_des_num[(des, pa)]; p2 = by_des_num[(des, pb)]
            add_track(p1["net"], 1, p1["x"], p1["y"], p2["x"], p2["y"], 3.60)
        # GND stitch on pins 3 & 8
        for gnum in ("3", "8"):
            pg = by_des_num[(des, gnum)]
            for dy_g in (-26.0, 26.0, -34.0, 34.0):
                if via_clear(pg["x"], pg["y"] + dy_g, "GND") and seg_clear(1, pg["x"], pg["y"], pg["x"], pg["y"] + dy_g, "GND", 4.0):
                    add_track("GND", 1, pg["x"], pg["y"], pg["x"], pg["y"] + dy_g, 4.0)
                    add_via("GND", pg["x"], pg["y"] + dy_g)
                    break

    # Direct J_HDMI -> U_ESD1/2 links (1:1 zero-crossing!)
    for jnum, edes, epin in [
        ("1",  "U_ESD1", "1"), ("3",  "U_ESD1", "2"), ("4",  "U_ESD1", "4"), ("6",  "U_ESD1", "5"),
        ("7",  "U_ESD2", "1"), ("9",  "U_ESD2", "2"), ("10", "U_ESD2", "4"), ("12", "U_ESD2", "5"),
    ]:
        pj = by_des_num[("J_HDMI", jnum)]; pe = by_des_num[(edes, epin)]
        # Direct 45-deg link on L1
        ym = 2940.0
        add_track(pj["net"], 1, pj["x"], pj["y"], pj["x"], ym, 3.60)
        add_track(pj["net"], 1, pj["x"], ym, pe["x"], pe["y"], 3.60)

    # J_HDMI GND signal pins (2, 5, 8, 11, 17) stitch to GND via north or south
    for jg in ("2", "5", "8", "11", "17"):
        pg = by_des_num[("J_HDMI", jg)]
        for dy_g in (60.0, 72.0, 84.0, -68.0):
            if via_clear(pg["x"], pg["y"] + dy_g, "GND") and seg_clear(1, pg["x"], pg["y"], pg["x"], pg["y"] + dy_g, "GND", 3.8):
                add_track("GND", 1, pg["x"], pg["y"], pg["x"], pg["y"] + dy_g, 3.8)
                add_via("GND", pg["x"], pg["y"] + dy_g)
                break

    # Drop staggered vias south of U_ESD1/2 (y=2856..2874 — wait: VCC_DDR L17 starts at 2860, so drop vias into L16/L2 at y=2872/2858 or north-side!)
    # Better: drop vias cleanly on L1 south to y=2878 or route directly via A* below!
    def get_strict_islands(net: str) -> List[List[Tuple[int, float, float]]]:
        n_pads = [p for p in pads if p["net"] == net]
        n_tracks = [t for t in tracks if t["net"] == net]
        n_vias = [v for v in vias if v["net"] == net]
        own_zones = [zi for zi, (zn, *_r) in enumerate(L17_ZONES) if zn == net]
        P, V, T, Z = len(n_pads), len(n_vias), len(n_tracks), len(own_zones)
        uf = list(range(P + V + T + Z))
        def find(k: int) -> int:
            while uf[k] != k: uf[k] = uf[uf[k]]; k = uf[k]
            return k
        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb: uf[rb] = ra
        for pi, p in enumerate(n_pads):
            for vi, v in enumerate(n_vias):
                if pcb_router.seg_dist_to_rect(v["x"], v["y"], v["x"], v["y"], p["x"], p["y"], p["hw"], p["hh"]) <= 2.5: union(pi, P + vi)
            for ti, t in enumerate(n_tracks):
                if t["layer"] in p["layers"]:
                    if pcb_router.seg_dist_to_rect(t["x1"], t["y1"], t["x2"], t["y2"], p["x"], p["y"], p["hw"], p["hh"]) <= 0.5: union(pi, P + V + ti)
        for vi, v in enumerate(n_vias):
            for ti, t in enumerate(n_tracks):
                if pcb_router._point_to_seg_dist(v["x"], v["y"], t["x1"], t["y1"], t["x2"], t["y2"]) <= 4.0: union(P + vi, P + V + ti)
        for i in range(T):
            ta = n_tracks[i]
            for j in range(i + 1, T):
                tb = n_tracks[j]
                if ta["layer"] == tb["layer"]:
                    if pcb_router._seg_to_seg_dist(ta["x1"], ta["y1"], ta["x2"], ta["y2"], tb["x1"], tb["y1"], tb["x2"], tb["y2"]) <= 1.0: union(P + V + i, P + V + j)
        for zk, zi in enumerate(own_zones):
            _, zx0, zy0, zx1, zy1 = L17_ZONES[zi]
            z_id = P + V + T + zk
            for vi, v in enumerate(n_vias):
                if zx0 + 15 <= v["x"] <= zx1 - 15 and zy0 + 15 <= v["y"] <= zy1 - 15: union(P + vi, z_id)
            for pi, p in enumerate(n_pads):
                if p["is_tht"] and zx0 + 15 <= p["x"] <= zx1 - 15 and zy0 + 15 <= p["y"] <= zy1 - 15: union(pi, z_id)
        pad_roots = set(find(pi) for pi in range(P))
        isl_nodes: Dict[int, List[Tuple[int, float, float]]] = defaultdict(list)
        for ti, t in enumerate(n_tracks):
            r = find(P + V + ti)
            if r in pad_roots:
                isl_nodes[r].append((t["layer"], t["x1"], t["y1"]))
                isl_nodes[r].append((t["layer"], t["x2"], t["y2"]))
        for pi, p in enumerate(n_pads):
            r = find(pi)
            for lay in (1, 16, 2) if p["is_tht"] else (list(p["layers"])[:1]):
                isl_nodes[r].append((lay, p["x"], p["y"]))
        for vi, v in enumerate(n_vias):
            r = find(P + vi)
            if r in pad_roots:
                for lay in ALL_LAYERS:
                    if lay != 17 or l17_pt_allowed(net, v["x"], v["y"]):
                        isl_nodes[r].append((lay, v["x"], v["y"]))
        return list(isl_nodes.values())

    def route_between(net: str, isl_a: List[Tuple[int, float, float]], isl_b: List[Tuple[int, float, float]], step: float = 4.0, w: float = W_HWY) -> bool:
        def dedup(pts):
            seen = set(); out = []
            for l, x, y in pts:
                k = (l, int(round(x * 2)), int(round(y * 2)))
                if k not in seen: seen.add(k); out.append((l, x, y))
            return out
        pts_a = dedup(isl_a); pts_b = dedup(isl_b)
        pts_a.sort(key=lambda a: min(math.hypot(a[1] - b[1], a[2] - b[2]) for b in pts_b))
        pts_b.sort(key=lambda b: min(math.hypot(b[1] - a[1], b[2] - a[2]) for a in pts_a))
        starts = []
        for l, x, y in pts_a[:50]:
            gx, gy = int(round(x / step)), int(round(y / step))
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    sx, sy = (gx + dx) * step, (gy + dy) * step
                    if math.hypot(sx - x, sy - y) <= step * 2.3 and seg_clear(l, x, y, sx, sy, net, w):
                        starts.append((l, gx + dx, gy + dy, (l, x, y)))
        target_map: Dict[Tuple[int, int, int], Tuple[int, float, float]] = {}
        for l, x, y in pts_b[:50]:
            gx, gy = int(round(x / step)), int(round(y / step))
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    tx, ty = (gx + dx) * step, (gy + dy) * step
                    if math.hypot(tx - x, ty - y) <= step * 2.3 and seg_clear(l, x, y, tx, ty, net, w):
                        if (l, gx + dx, gy + dy) not in target_map:
                            target_map[(l, gx + dx, gy + dy)] = (l, x, y)
        if not starts or not target_map: return False
        t_sample = list(target_map.keys())[:24]
        def h(l: int, gx: int, gy: int) -> float:
            return min(abs(gx - tx) + abs(gy - ty) + (2 if l != tl else 0) for tl, tx, ty in t_sample) * step * 1.12
        pq = []; came: Dict[Tuple[int, int, int], Optional[Tuple[int, int, int]]] = {}; g_sc: Dict[Tuple[int, int, int], float] = {}; start_origin = {}
        for l, gx, gy, orig in starts:
            node = (l, gx, gy)
            if node not in g_sc:
                g_sc[node] = 0.0; came[node] = None; start_origin[node] = orig
                heapq.heappush(pq, (h(l, gx, gy), 0.0, node))
        gx_min, gx_max = int(45 / step), int((BOARD_W - 45) / step)
        gy_min, gy_max = int(45 / step), int((BOARD_H - 45) / step)
        via_cache: Dict[Tuple[int, int], bool] = {}
        exp = 0
        while pq and exp < 80000:
            _, g, cur = heapq.heappop(pq)
            if cur in target_map:
                path = []; n: Optional[Tuple[int, int, int]] = cur
                while n is not None: path.append(n); n = came[n]
                path.reverse()
                orig_s = start_origin[path[0]]
                add_track(net, orig_s[0], orig_s[1], orig_s[2], path[0][1] * step, path[0][2] * step, w)
                seg_s = path[0]; prev = path[0]
                for k in range(1, len(path)):
                    cnode = path[k]
                    if cnode[0] != prev[0]:
                        add_track(net, seg_s[0], seg_s[1] * step, seg_s[2] * step, prev[1] * step, prev[2] * step, w)
                        add_via(net, prev[1] * step, prev[2] * step)
                        seg_s = cnode
                    elif k >= 2 and path[k - 2][0] == prev[0]:
                        if (prev[1] - path[k - 2][1], prev[2] - path[k - 2][2]) != (cnode[1] - prev[1], cnode[2] - prev[2]):
                            add_track(net, seg_s[0], seg_s[1] * step, seg_s[2] * step, prev[1] * step, prev[2] * step, w)
                            seg_s = prev
                    prev = cnode
                add_track(net, seg_s[0], seg_s[1] * step, seg_s[2] * step, prev[1] * step, prev[2] * step, w)
                orig_t = target_map[path[-1]]
                add_track(net, orig_t[0], path[-1][1] * step, path[-1][2] * step, orig_t[1], orig_t[2], w)
                return True
            if g > g_sc.get(cur, 1e18) + 1e-4: continue
            exp += 1; l, gx, gy = cur; cx, cy = gx * step, gy * step
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                nx_, ny_ = gx + dx, gy + dy
                if nx_ < gx_min or nx_ > gx_max or ny_ < gy_min or ny_ > gy_max: continue
                nxt = (l, nx_, ny_); ng = g + (step if (dx == 0 or dy == 0) else step * 1.4142)
                if ng >= g_sc.get(nxt, 1e18) - 1e-4: continue
                if not seg_clear(l, cx, cy, nx_ * step, ny_ * step, net, w): continue
                g_sc[nxt] = ng; came[nxt] = cur; heapq.heappush(pq, (ng + h(l, nx_, ny_), ng, nxt))
            vkey = (gx, gy); vok = via_cache.get(vkey)
            if vok is None: vok = via_clear(cx, cy, net); via_cache[vkey] = vok
            if vok:
                for ol in ALL_LAYERS:
                    if ol == l: continue
                    if ol == 17 and not l17_pt_allowed(net, cx, cy, margin=20.0): continue
                    nxt_v = (ol, gx, gy); ng = g + 24.0
                    if ng < g_sc.get(nxt_v, 1e18) - 1e-4:
                        g_sc[nxt_v] = ng; came[nxt_v] = cur; heapq.heappush(pq, (ng + h(ol, gx, gy), ng, nxt_v))
        return False

    failed = []
    for net in sorted(set(mres["openNets"]) | HDMI_NETS):
        if net == "GND": continue
        tn = time.time()
        islands = get_strict_islands(net)
        if len(islands) <= 1: continue
        print(f"  [{net:14s}] islands={len(islands)}", end="", flush=True)
        while len(islands) > 1:
            islands.sort(key=len)
            a = islands[0]
            best_j = min(range(1, len(islands)), key=lambda j: min(math.hypot(pa[1]-pb[1], pa[2]-pb[2]) for pa in a[:25] for pb in islands[j][:45]))
            b = islands[best_j]
            ok = route_between(net, a, b, step=4.0) or route_between(net, a, b, step=8.0) or route_between(net, a, b, step=3.0, w=3.55)
            if not ok:
                failed.append(net); print(f" -> FAILED ({time.time()-tn:.1f}s)", flush=True); break
            islands = get_strict_islands(net)
        else:
            print(f" -> CONNECTED! ({time.time()-tn:.1f}s)", flush=True)

    print(f"Re-stitched +{len(new_tracks)} tracks, +{len(new_vias)} vias | failed={failed} ({time.time()-t0:.1f}s)", flush=True)
    if failed: return 1

    js_t = f"const arr = {json.dumps(new_tracks)}; let ok = 0; for (const t of arr) {{ const r = await eda.pcb_PrimitiveLine.create(t.net, t.layer, t.x1, t.y1, t.x2, t.y2, t.width).catch(()=>null); if (r) ok++; }} return {{ ok }};"
    t_ok = invoke_js_body(SESSION, js_t, timeout_ms=90000)["parsed"]["value"]["ok"]
    js_v = f"const arr = {json.dumps(new_vias)}; let ok = 0; for (const v of arr) {{ const r = await eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, v.hole, v.diameter).catch(()=>null); if (r) {{ await eda.pcb_PrimitiveVia.modify(r.getState_PrimitiveId(), {{ viaType: 0 }}).catch(()=>{{}}); ok++; }} }} return {{ ok }};"
    v_ok = invoke_js_body(SESSION, js_v, timeout_ms=90000)["parsed"]["value"]["ok"]
    print(f"Applied +{t_ok} tracks & +{v_ok} vias!", flush=True)

    # Also nudge U_ESD1/2, J_HDMI, HDMI 2.0 silkscreen to match new y=3130 / y=2910
    js_drc = r"""
const allAttrs = (await eda.pcb_PrimitiveAttribute.getAll().catch(()=>[])) || [];
const silkFix = { J_HDMI: [1465, 3100], U_ESD1: [1625, 2910], U_ESD2: [2005, 2910] };
for (const a of allAttrs) {
  if (String(a.getState_Key ? a.getState_Key() : '') !== 'Designator') continue;
  const val = String(a.getState_Value ? a.getState_Value() : '');
  if (!silkFix[val]) continue;
  if (a.setState_X) a.setState_X(silkFix[val][0]);
  if (a.setState_Y) a.setState_Y(silkFix[val][1]);
  if (a.done) await a.done();
}
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {};
for (const grp of (drcRaw || [])) {
  byType[grp.name || 'DRC'] = grp.count !== undefined ? grp.count : (grp.list ? grp.list.length : 1);
}
return {
  drcPassed, byType,
  totalComps: (await eda.pcb_PrimitiveComponent.getAll()).length,
  totalLines: (await eda.pcb_PrimitiveLine.getAll()).length,
  totalVias: (await eda.pcb_PrimitiveVia.getAll()).length,
  totalPours: (await eda.pcb_PrimitivePour.getAll()).length,
};
"""
    drc = invoke_js_body(SESSION, js_drc, timeout_ms=120000)["parsed"]["value"]
    (REP_DIR / "final_drc_zero_verified.json").write_text(json.dumps(drc, ensure_ascii=False, indent=2), encoding="utf-8")
    print("FINAL LIVE STRICT DRC:", json.dumps(drc, indent=2), flush=True)
    return 0 if drc.get("drcPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
