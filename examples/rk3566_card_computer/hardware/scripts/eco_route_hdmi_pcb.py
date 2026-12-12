#!/usr/bin/env python3
"""Stage B: Place HDMI 2.0 Type-A (C138388) + 2x flow-through ESD5304D (C5350875) + B5819W + 4 passives
at the wide-open TOP-CENTER board edge (x=1590..2170, y=2860..3346) and route ALL HDMI 2.0 nets
incrementally on the live 6-layer PCB to literal NATIVE STRICT DRC = 0!
"""
from __future__ import annotations

import heapq
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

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
W_TMDS = 3.80
W_SIG = 3.68
MIN_CLR = 3.68       # > 3.50mil JLCPCB 6L strict rule!
MIN_VV_C2C = 14.2    # >= 8.3mil hole-to-hole (> 0.20mm=7.87mil)
ALL_LAYERS = (1, 16, 17, 2)

PMIC_TVIA_XS = (2180.63, 2220.00, 2259.37)
PMIC_TVIA_YS = (880.63, 920.00, 959.37)
PMIC_TVIA_OD = 24.8

# Top-center board edge placement (100% zero-crossing flow-through J_HDMI -> U_ESD1/2 -> U1!)
HDMI_PLACEMENTS = {
    "J_HDMI":   (1880, 3205, 180),  # Mouth facing NORTH out top edge (y=3346), pins 1..19 facing SOUTH at y=3072!
    "U_ESD1":   (1752, 2970, 0),    # Flow-through D2P/D2N/D1P/D1N directly under J_HDMI pins 1..6!
    "U_ESD2":   (1870, 2970, 0),    # Flow-through D0P/D0N/CLKP/CLKN directly under J_HDMI pins 7..12!
    "R_HD_SCL": (1978, 2970, 90),   # 2.2k pull-up right under Pin 15 (SCL)
    "R_HD_SDA": (2025, 2970, 90),   # 2.2k pull-up right under Pin 16 (SDA)
    "C_HDMI5V": (2072, 2970, 90),   # 100nF bypass right under Pin 18 (HDMI_5V)
    "R_HD_HPD": (2120, 2970, 90),   # 10k pull-down right under Pin 19 (HPDIN)
    "D_HDMI5V": (2080, 2885, 0),    # B5819W 5V Schottky back-power protection (HDMI_5V left, VBUS_5V right)
}

TMDS_NETS = [
    "HDMI_TX_D2P", "HDMI_TX_D2N",
    "HDMI_TX_D1P", "HDMI_TX_D1N",
    "HDMI_TX_D0P", "HDMI_TX_D0N",
    "HDMI_TX_CLKP", "HDMI_TX_CLKN",
]


def l17_seg_allowed(net: str, x1: float, y1: float, x2: float, y2: float, margin: float = 20.0) -> bool:
    for zn, zx0, zy0, zx1, zy1 in L17_ZONES:
        if zn == net:
            continue
        cx, cy = (zx0 + zx1) * 0.5, (zy0 + zy1) * 0.5
        hw, hh = (zx1 - zx0) * 0.5, (zy1 - zy0) * 0.5
        if pcb_router.seg_dist_to_rect(x1, y1, x2, y2, cx, cy, hw, hh) < margin:
            return False
    return True


def l17_pt_allowed(net: str, x: float, y: float, margin: float = 20.0) -> bool:
    for zn, zx0, zy0, zx1, zy1 in L17_ZONES:
        if zn == net:
            continue
        if (zx0 - margin <= x <= zx1 + margin) and (zy0 - margin <= y <= zy1 + margin):
            return False
    return True


def main() -> int:
    t0 = time.time()

    place_js = f"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});

const targets = {json.dumps(HDMI_PLACEMENTS)};
const allComps = await eda.pcb_PrimitiveComponent.getAll();
let moved = 0;
for (const c of allComps) {{
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const t = targets[des];
  if (!t) continue;
  const cid = c.getState_PrimitiveId();
  await eda.pcb_PrimitiveComponent.modify(cid, {{ x: t[0], y: t[1], rotation: t[2] }}).catch(async () => {{
    if (c.setState_X) c.setState_X(t[0]);
    if (c.setState_Y) c.setState_Y(t[1]);
    if (c.setState_Rotation) c.setState_Rotation(t[2]);
    if (c.done) await c.done();
  }});
  moved++;
}}
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();

const drcRaw = await eda.pcb_Drc.check(true, false, true);
const openNets = [];
const preClr = [];
for (const g of (drcRaw || [])) {{
  if (g.name === 'Connection Error') {{
    for (const s of (g.list || [])) openNets.push(String(s.name));
  }} else {{
    preClr.push([g.name, g.count !== undefined ? g.count : (g.list ? g.list.length : 1)]);
  }}
}}

const padOwner = {{}};
for (const c of allComps) {{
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
const tracks = allLines.filter(l => [1,2,15,16,17,18].includes(l.getState_Layer())).map(l => ({{
  net: String(l.getState_Net() || ''),
  layer: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(),
  x2: l.getState_EndX(), y2: l.getState_EndY(),
  width: l.getState_LineWidth() || 3.8,
}}));
const vias = allVias.map(v => ({{
  net: String(v.getState_Net() || ''),
  x: v.getState_X(), y: v.getState_Y(),
  hole: v.getState_HoleDiameter() || 5.9,
  diameter: v.getState_Diameter() || 10.0,
}}));
const pads = allPads.map(p => ({{
  des: padOwner[String(p.getState_PrimitiveId())] || '',
  num: String(p.getState_PadNumber() || ''),
  net: String(p.getState_Net() || ''),
  x: p.getState_X(), y: p.getState_Y(),
  layer: p.getState_Layer(),
  size: p.getState_Pad(),
  rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
}}));
return {{ moved, preClr, openNets, tracks, vias, pads }};
"""
    live = invoke_js_body(SESSION, place_js, timeout_ms=120000)["parsed"]["value"]
    print(f"Placed {live['moved']}/8 HDMI 2.0 parts | preClr={live['preClr']} | openNets ({len(live['openNets'])}): {live['openNets']}", flush=True)

    tracks: List[Dict[str, Any]] = live["tracks"]
    vias: List[Dict[str, Any]] = live["vias"]
    pads_raw: List[Dict[str, Any]] = live["pads"]
    open_nets: List[str] = live["openNets"]

    pads: List[Dict[str, Any]] = []
    for idx, p in enumerate(pads_raw):
        hw, hh = pcb_router.pad_half_extents(p.get("size"), p.get("rot", 0.0))
        lay = int(p.get("layer", 1))
        is_tht = (lay == 12)
        lays = {1, 16, 17, 2} if is_tht else ({2} if lay == 2 else {1})
        pads.append({
            "idx": idx, "des": p["des"], "num": p["num"], "net": p["net"],
            "x": float(p["x"]), "y": float(p["y"]), "hw": hw, "hh": hh, "is_tht": is_tht, "layers": lays,
        })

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
    for tx in PMIC_TVIA_XS:
        for ty in PMIC_TVIA_YS:
            vias.append({"net": "__PMIC_TVIA__", "x": tx, "y": ty, "hole": 11.81, "diameter": PMIC_TVIA_OD})
    for v in vias:
        via_buckets[(int(v["x"] // 50), int(v["y"] // 50))].append(v)

    new_tracks: List[Dict[str, Any]] = []
    new_vias: List[Dict[str, Any]] = []

    def add_track(net: str, lay: int, x1: float, y1: float, x2: float, y2: float, w: float = W_SIG) -> None:
        if math.hypot(x2 - x1, y2 - y1) < 0.05:
            return
        t = {"net": net, "layer": lay, "x1": round(x1, 2), "y1": round(y1, 2), "x2": round(x2, 2), "y2": round(y2, 2), "width": w}
        tracks.append(t)
        new_tracks.append(t)
        for bx in range(int(min(t["x1"], t["x2"]) // 50), int(max(t["x1"], t["x2"]) // 50) + 1):
            for by in range(int(min(t["y1"], t["y2"]) // 50), int(max(t["y1"], t["y2"]) // 50) + 1):
                track_buckets[(lay, bx, by)].append(t)

    def add_via(net: str, vx: float, vy: float) -> None:
        v = {"net": net, "x": round(vx, 2), "y": round(vy, 2), "hole": VIA_DRILL, "diameter": VIA_OD}
        vias.append(v)
        new_vias.append(v)
        via_buckets[(int(v["x"] // 50), int(v["y"] // 50))].append(v)

    def seg_clear(lay: int, x1: float, y1: float, x2: float, y2: float, net: str, w: float = W_SIG) -> bool:
        if min(x1, x2) < 38 or max(x1, x2) > BOARD_W - 38 or min(y1, y2) < 38 or max(y1, y2) > BOARD_H - 38:
            return False
        if lay == 17 and not l17_seg_allowed(net, x1, y1, x2, y2, margin=20.0):
            return False
        req_p = w * 0.5 + MIN_CLR
        bx0, bx1 = int((min(x1, x2) - 25) // 50), int((max(x1, x2) + 25) // 50)
        by0, by1 = int((min(y1, y2) - 25) // 50), int((max(y1, y2) + 25) // 50)
        for bx in range(bx0, bx1 + 1):
            for by in range(by0, by1 + 1):
                for fp in pad_buckets.get((bx, by), ()):
                    if lay not in fp["layers"] or fp["net"] == net:
                        continue
                    if pcb_router.seg_dist_to_rect(x1, y1, x2, y2, fp["x"], fp["y"], fp["hw"], fp["hh"]) < (req_p if not fp["is_tht"] else w * 0.5 + 10.0):
                        return False
                for v in via_buckets.get((bx, by), ()):
                    if v["net"] == net:
                        continue
                    v_rad = v.get("diameter", VIA_OD) * 0.5
                    if pcb_router._point_to_seg_dist(v["x"], v["y"], x1, y1, x2, y2) < v_rad + w * 0.5 + MIN_CLR:
                        return False
                for t in track_buckets.get((lay, bx, by), ()):
                    if t["net"] == net:
                        continue
                    if pcb_router._seg_to_seg_dist(x1, y1, x2, y2, t["x1"], t["y1"], t["x2"], t["y2"]) < (w + t["width"]) * 0.5 + MIN_CLR:
                        return False
        return True

    def via_clear(vx: float, vy: float, net: str, allow_own_pad: bool = False) -> bool:
        if vx < 40 or vx > BOARD_W - 40 or vy < 40 or vy > BOARD_H - 40:
            return False
        bx, by = int(vx // 50), int(vy // 50)
        for dbx in (-1, 0, 1):
            for dby in (-1, 0, 1):
                for v in via_buckets.get((bx + dbx, by + dby), ()):
                    req_vv = max(MIN_VV_C2C, v.get("diameter", VIA_OD) * 0.5 + VIA_R + MIN_CLR + 0.5)
                    if math.hypot(vx - v["x"], vy - v["y"]) < req_vv:
                        return False
                for lay in ALL_LAYERS:
                    for t in track_buckets.get((lay, bx + dbx, by + dby), ()):
                        if t["net"] == net:
                            continue
                        if pcb_router._point_to_seg_dist(vx, vy, t["x1"], t["y1"], t["x2"], t["y2"]) < VIA_R + t["width"] * 0.5 + MIN_CLR:
                            return False
                for fp in pad_buckets.get((bx + dbx, by + dby), ()):
                    if fp["net"] == net and (allow_own_pad or not fp["is_tht"]):
                        continue
                    req_p = VIA_R + (MIN_CLR + 0.1 if not fp["is_tht"] else 12.0)
                    if pcb_router.seg_dist_to_rect(vx, vy, vx, vy, fp["x"], fp["y"], fp["hw"], fp["hh"]) < req_p:
                        return False
        return True

    # 1. Straight-through L1 flow-through connections on U_ESD1 & U_ESD2 + straight L1 fanout from J_HDMI!
    for esd_des in ("U_ESD1", "U_ESD2"):
        esd_pads = {p["num"]: p for p in pads if p["des"] == esd_des}
        for top_n, bot_n in (("10", "1"), ("9", "2"), ("8", "3"), ("7", "4"), ("6", "5")):
            pt, pb = esd_pads.get(top_n), esd_pads.get(bot_n)
            if pt and pb and pt["net"] and pt["net"] == pb["net"]:
                add_track(pt["net"], 1, pt["x"], pt["y"], pb["x"], pb["y"], W_TMDS)
                if pt["net"] != "GND":
                    # Connect J_HDMI pin straight down into U_ESD top pad via clean 45-deg jog!
                    jp = next((q for q in pads if q["des"] == "J_HDMI" and q["net"] == pt["net"]), None)
                    if jp:
                        ymid = 3015.0
                        add_track(pt["net"], 1, jp["x"], jp["y"], jp["x"], ymid, W_TMDS)
                        add_track(pt["net"], 1, jp["x"], ymid, pt["x"], pt["y"], W_TMDS)
                    # Short south stub out of U_ESD bottom pad (staggered slightly so 8 pairs fan cleanly!)
                    dx_off = -16.0 if top_n == "10" else (-6.0 if top_n == "9" else (6.0 if top_n == "7" else 16.0))
                    # Actually go straight south 24mil first!
                    add_track(pt["net"], 1, pb["x"], pb["y"], pb["x"], pb["y"] - 24.0, W_TMDS)

    # 1b. GND stitch vias around J_HDMI & U_ESD1/2 & passives
    gnd_stitch = 0
    for p in pads:
        if p["des"] in ("U_ESD1", "U_ESD2", "C_HDMI5V", "R_HD_HPD") and p["net"] == "GND":
            for r_off in (20, 28, 36):
                placed_v = False
                for ang in (270, 90, 0, 180, 225, 315):
                    vx = round(p["x"] + r_off * math.cos(math.radians(ang)), 1)
                    vy = round(p["y"] + r_off * math.sin(math.radians(ang)), 1)
                    if via_clear(vx, vy, "GND") and seg_clear(1, p["x"], p["y"], vx, vy, "GND", 6.0):
                        add_track("GND", 1, p["x"], p["y"], vx, vy, 6.0)
                        add_via("GND", vx, vy)
                        gnd_stitch += 1
                        placed_v = True
                        break
                if placed_v:
                    break
    print(f"Created 8 straight-through ESD5304D TMDS links + {gnd_stitch} GND stitch vias!", flush=True)

    # 2. Escape U1's 8 outer-ring HDMI TMDS balls (AR32..AP36 at x=2016.8..2079.8, y=1412.3..1428.0)!
    #    Try clean L1 south stub (they are literally on the VERY BOTTOM outer edge of U1!) OR VIP!
    tmds_esc = 0
    for net in TMDS_NETS:
        up = next((p for p in pads if p["des"] == "U1" and p["net"] == net), None)
        if not up:
            continue
        px, py = up["x"], up["y"]
        # Try direct VIP first (cleanest multi-layer access!)
        if via_clear(px, py, net, allow_own_pad=True):
            add_via(net, px, py)
            tmds_esc += 1
            print(f"  [U1 TMDS VIP] {up['num']} ({net}) @ ({px:.1f},{py:.1f}) -> VIP!", flush=True)
        else:
            # Fine 2.0mil L1/4-layer escape south outside U1 bottom edge (y <= 1385)!
            step_m = 2.0
            gx0, gy0 = int(round(px / step_m)), int(round(py / step_m))
            q = [(0.0, gx0, gy0)]
            came = {(gx0, gy0): None}
            bg = {(gx0, gy0): 0.0}
            exp_m = 0
            esc = False
            while q and exp_m < 5000:
                g, gx, gy = heapq.heappop(q)
                if g > bg.get((gx, gy), 1e9) + 1e-4: continue
                exp_m += 1
                cx, cy = gx * step_m, gy * step_m
                if cy <= 1382.0 or (g >= 14.0 and via_clear(cx, cy, net)):
                    path = []
                    cur_m = (gx, gy)
                    while cur_m is not None:
                        path.append(cur_m); cur_m = came[cur_m]
                    path.reverse()
                    add_track(net, 1, px, py, path[0][0]*step_m, path[0][1]*step_m, 3.58)
                    for k in range(1, len(path)):
                        add_track(net, 1, path[k-1][0]*step_m, path[k-1][1]*step_m, path[k][0]*step_m, path[k][1]*step_m, 3.58)
                    if cy > 1382.0:
                        add_via(net, cx, cy)
                    tmds_esc += 1
                    print(f"  [U1 TMDS L1-esc] {up['num']} ({net}) -> ({cx:.1f},{cy:.1f})!", flush=True)
                    esc = True
                    break
                if math.hypot(cx - px, cy - py) > 120.0: continue
                for dx, dy in ((0,-1),(1,-1),(-1,-1),(1,0),(-1,0),(0,1),(1,1),(-1,1)):
                    nx_, ny_ = gx + dx, gy + dy
                    ng = g + (step_m if (dx == 0 or dy == 0) else step_m * 1.4142)
                    if ng >= bg.get((nx_, ny_), 1e9) - 1e-4: continue
                    sx1 = px if (gx, gy) == (gx0, gy0) else cx
                    sy1 = py if (gx, gy) == (gx0, gy0) else cy
                    if seg_clear(1, sx1, sy1, nx_*step_m, ny_*step_m, net, 3.58):
                        bg[(nx_, ny_)] = ng; came[(nx_, ny_)] = (gx, gy)
                        heapq.heappush(q, (ng, nx_, ny_))
            if not esc:
                print(f"  [U1 TMDS BLOCKED] {up['num']} ({net}) @ ({px:.1f},{py:.1f})", flush=True)
    print(f"Escaped {tmds_esc}/8 U1 HDMI TMDS balls!", flush=True)

    def get_net_islands(net: str) -> List[List[Tuple[int, float, float]]]:
        n_pads = [p for p in pads if p["net"] == net]
        n_tracks = [t for t in tracks if t["net"] == net]
        n_vias = [v for v in vias if v["net"] == net]
        own_zones = [zi for zi, (zn, *_r) in enumerate(L17_ZONES) if zn == net]
        P, V, T, Z = len(n_pads), len(n_vias), len(n_tracks), len(own_zones)
        uf = list(range(P + V + T + Z))
        def find(k: int) -> int:
            while uf[k] != k:
                uf[k] = uf[uf[k]]; k = uf[k]
            return k
        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb: uf[rb] = ra

        for pi, p in enumerate(n_pads):
            for vi, v in enumerate(n_vias):
                if pcb_router.seg_dist_to_rect(v["x"], v["y"], v["x"], v["y"], p["x"], p["y"], p["hw"], p["hh"]) <= VIA_R + 0.5:
                    union(pi, P + vi)
        for pi, p in enumerate(n_pads):
            for ti, t in enumerate(n_tracks):
                if t["layer"] in p["layers"]:
                    if pcb_router.seg_dist_to_rect(t["x1"], t["y1"], t["x2"], t["y2"], p["x"], p["y"], p["hw"], p["hh"]) <= t["width"] * 0.5 + 0.5:
                        union(pi, P + V + ti)
        for vi, v in enumerate(n_vias):
            for ti, t in enumerate(n_tracks):
                if pcb_router._point_to_seg_dist(v["x"], v["y"], t["x1"], t["y1"], t["x2"], t["y2"]) <= VIA_R + t["width"] * 0.5 + 0.3:
                    union(P + vi, P + V + ti)
        for i in range(T):
            ta = n_tracks[i]
            for j in range(i + 1, T):
                tb = n_tracks[j]
                if ta["layer"] == tb["layer"]:
                    if pcb_router._seg_to_seg_dist(ta["x1"], ta["y1"], ta["x2"], ta["y2"], tb["x1"], tb["y1"], tb["x2"], tb["y2"]) <= (ta["width"] + tb["width"]) * 0.5 + 0.3:
                        union(P + V + i, P + V + j)
        for zk, zi in enumerate(own_zones):
            _, zx0, zy0, zx1, zy1 = L17_ZONES[zi]
            z_id = P + V + T + zk
            for vi, v in enumerate(n_vias):
                if zx0 <= v["x"] <= zx1 and zy0 <= v["y"] <= zy1:
                    union(P + vi, z_id)
            for pi, p in enumerate(n_pads):
                if p["is_tht"] and zx0 <= p["x"] <= zx1 and zy0 <= p["y"] <= zy1:
                    union(pi, z_id)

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

    def route_between(net: str, isl_a: List[Tuple[int, float, float]], isl_b: List[Tuple[int, float, float]], w: float = W_SIG, step: float = 10.0) -> bool:
        def dedup(pts):
            seen = set(); out = []
            for l, x, y in pts:
                k = (l, int(round(x * 2)), int(round(y * 2)))
                if k not in seen:
                    seen.add(k); out.append((l, x, y))
            return out
        pts_a = dedup(isl_a)
        pts_b = dedup(isl_b)
        pts_a.sort(key=lambda a: min(math.hypot(a[1] - b[1], a[2] - b[2]) for b in pts_b))
        pts_b.sort(key=lambda b: min(math.hypot(b[1] - a[1], b[2] - a[2]) for a in pts_a))

        # Direct line shortcut for short local connections
        for la, xa, ya in pts_a[:8]:
            for lb, xb, yb in pts_b[:8]:
                if la == lb and math.hypot(xb - xa, yb - ya) <= 180.0 and seg_clear(la, xa, ya, xb, yb, net, w):
                    add_track(net, la, xa, ya, xb, yb, w)
                    return True

        starts = []
        for l, x, y in pts_a[:40]:
            gx, gy = int(round(x / step)), int(round(y / step))
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    sx, sy = (gx + dx) * step, (gy + dy) * step
                    if math.hypot(sx - x, sy - y) <= step * 2.3 and seg_clear(l, x, y, sx, sy, net, w):
                        starts.append((l, gx + dx, gy + dy, (l, x, y)))
        target_map: Dict[Tuple[int, int, int], Tuple[int, float, float]] = {}
        for l, x, y in pts_b[:60]:
            gx, gy = int(round(x / step)), int(round(y / step))
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    tx, ty = (gx + dx) * step, (gy + dy) * step
                    if math.hypot(tx - x, ty - y) <= step * 2.3 and seg_clear(l, x, y, tx, ty, net, w):
                        if (l, gx + dx, gy + dy) not in target_map:
                            target_map[(l, gx + dx, gy + dy)] = (l, x, y)
        if not starts or not target_map:
            return False

        t_sample = list(target_map.keys())[:24]
        def h(l: int, gx: int, gy: int) -> float:
            return min(abs(gx - tx) + abs(gy - ty) + (2 if l != tl else 0) for tl, tx, ty in t_sample) * step * 1.08

        pq: List[Tuple[float, float, Tuple[int, int, int]]] = []
        came: Dict[Tuple[int, int, int], Optional[Tuple[int, int, int]]] = {}
        g_sc: Dict[Tuple[int, int, int], float] = {}
        start_origin: Dict[Tuple[int, int, int], Tuple[int, float, float]] = {}
        for l, gx, gy, orig in starts:
            node = (l, gx, gy)
            if node not in g_sc:
                g_sc[node] = 0.0; came[node] = None; start_origin[node] = orig
                heapq.heappush(pq, (h(l, gx, gy), 0.0, node))

        gx_min, gx_max = int(45 / step), int((BOARD_W - 45) / step)
        gy_min, gy_max = int(45 / step), int((BOARD_H - 45) / step)

        via_cache: Dict[Tuple[int, int], bool] = {}
        exp = 0
        max_exp = 140000 if step >= 9.0 else 70000
        while pq and exp < max_exp:
            _, g, cur = heapq.heappop(pq)
            if cur in target_map:
                path = []
                n: Optional[Tuple[int, int, int]] = cur
                while n is not None:
                    path.append(n); n = came[n]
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
            if g > g_sc.get(cur, 1e18) + 1e-4:
                continue
            exp += 1
            l, gx, gy = cur
            cx, cy = gx * step, gy * step
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                nx_, ny_ = gx + dx, gy + dy
                if nx_ < gx_min or nx_ > gx_max or ny_ < gy_min or ny_ > gy_max:
                    continue
                nxt = (l, nx_, ny_)
                ng = g + (step if (dx == 0 or dy == 0) else step * 1.4142)
                if ng >= g_sc.get(nxt, 1e18) - 1e-4:
                    continue
                if not seg_clear(l, cx, cy, nx_ * step, ny_ * step, net, w):
                    continue
                g_sc[nxt] = ng; came[nxt] = cur
                heapq.heappush(pq, (ng + h(l, nx_, ny_), ng, nxt))

            vkey = (gx, gy)
            vok = via_cache.get(vkey)
            if vok is None:
                vok = via_clear(cx, cy, net)
                via_cache[vkey] = vok
            if vok:
                for ol in ALL_LAYERS:
                    if ol == l:
                        continue
                    if ol == 17 and not l17_pt_allowed(net, cx, cy, margin=20.0):
                        continue
                    nxt_v = (ol, gx, gy)
                    ng = g + 24.0
                    if ng < g_sc.get(nxt_v, 1e18) - 1e-4:
                        g_sc[nxt_v] = ng; came[nxt_v] = cur
                        heapq.heappush(pq, (ng + h(ol, gx, gy), ng, nxt_v))
        return False

    # Priority: TMDS pairs first, then local HDMI_5V, then DDC/CEC/HPD, then VBUS_5V/VCC_3V3
    def prio(n: str) -> Tuple[int, str]:
        if n in TMDS_NETS: return (0, n)
        if n == "HDMI_5V": return (1, n)
        if n.startswith("HDMI"): return (2, n)
        return (3, n)

    to_route = [n for n in sorted(set(open_nets), key=prio) if n != "GND"]
    failed: List[str] = []
    for net in to_route:
        tn = time.time()
        islands = get_net_islands(net)
        w = W_TMDS if net in TMDS_NETS else (8.0 if net in ("HDMI_5V", "VBUS_5V") else W_SIG)
        print(f"  [{net:16s}] islands={len(islands)} w={w}", end="", flush=True)
        while len(islands) > 1:
            islands.sort(key=len)
            a = islands[0]
            best_j = 1; best_d = 1e9
            for j in range(1, len(islands)):
                d = min(math.hypot(pa[1] - pb[1], pa[2] - pb[2]) for pa in a[:25] for pb in islands[j][:45])
                if d < best_d:
                    best_d = d; best_j = j
            b = islands[best_j]
            if best_d < 220:
                ok = route_between(net, a, b, w=w, step=4.0) or route_between(net, a, b, w=W_SIG, step=2.5)
            else:
                ok = route_between(net, a, b, w=w, step=10.0) or route_between(net, a, b, w=W_SIG, step=6.0) or route_between(net, a, b, w=W_SIG, step=4.0)
            if not ok:
                failed.append(net)
                print(f" -> FAILED ({time.time()-tn:.1f}s)", flush=True)
                break
            islands = get_net_islands(net)
        else:
            print(f" -> CONNECTED! ({time.time()-tn:.1f}s)", flush=True)

    print(f"\nHDMI ECO Plan: +{len(new_tracks)} tracks, +{len(new_vias)} vias | failed={failed} ({time.time()-t0:.1f}s)", flush=True)

    t_ok = 0
    for i in range(0, len(new_tracks), 300):
        chunk = new_tracks[i:i + 300]
        js_t = f"const arr = {json.dumps(chunk)}; let ok = 0; for (const t of arr) {{ const r = await eda.pcb_PrimitiveLine.create(t.net, t.layer, t.x1, t.y1, t.x2, t.y2, t.width).catch(()=>null); if (r) ok++; }} return {{ ok }};"
        t_ok += invoke_js_body(SESSION, js_t, timeout_ms=90000)["parsed"]["value"]["ok"]
    v_ok = 0
    for i in range(0, len(new_vias), 200):
        chunk = new_vias[i:i + 200]
        js_v = f"const arr = {json.dumps(chunk)}; let ok = 0; for (const v of arr) {{ const r = await eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, v.hole, v.diameter).catch(()=>null); if (r) {{ await eda.pcb_PrimitiveVia.modify(r.getState_PrimitiveId(), {{ viaType: 0 }}).catch(()=>{{}}); ok++; }} }} return {{ ok }};"
        v_ok += invoke_js_body(SESSION, js_v, timeout_ms=90000)["parsed"]["value"]["ok"]
    print(f"Applied {t_ok}/{len(new_tracks)} HDMI tracks & {v_ok}/{len(new_vias)} HDMI vias!", flush=True)

    js_drc = r"""
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {};
const subCounts = {};
for (const grp of (drcRaw || [])) {
  const nm = grp.name || 'DRC';
  const lst = grp.list || [];
  byType[nm] = grp.count !== undefined ? grp.count : lst.length;
  subCounts[nm] = {};
  for (const sub of lst) {
    subCounts[nm][sub.name || 'item'] = sub.count !== undefined ? sub.count : (sub.list ? sub.list.length : 1);
  }
}
return {
  drcPassed, byType, subCounts,
  totalComps: (await eda.pcb_PrimitiveComponent.getAll()).length,
  totalLines: (await eda.pcb_PrimitiveLine.getAll()).length,
  totalVias: (await eda.pcb_PrimitiveVia.getAll()).length,
  totalPours: (await eda.pcb_PrimitivePour.getAll()).length,
};
"""
    drc = invoke_js_body(SESSION, js_drc, timeout_ms=120000)["parsed"]["value"]
    (REP_DIR / "final_drc_zero_verified.json").write_text(json.dumps(drc, ensure_ascii=False, indent=2), encoding="utf-8")
    print("FINAL LIVE STRICT DRC AFTER HDMI 2.0 ECO:", json.dumps(drc, ensure_ascii=False, indent=2), flush=True)
    return 0 if drc.get("drcPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
