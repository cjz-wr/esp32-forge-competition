#!/usr/bin/env python3
"""Surgical final DRC=0 solver for RK3566 6-layer PCB.
1. Fixes L17 VCC3V3_SYS ring pours around TRUE U_PMIC thermal vias X=(2180.63,2220.0,2259.37), Y=(880.63,920.0,959.37).
2. Removes tracks crossing U_PMIC's 9 thermal vias + orphan unused DDR_DQ10_B via(s).
3. Performs in-memory rip-up & exact-DRC 4-layer A* reroute (with PathFinder-style local blocker rip-up)
   until ALL open nets (PMIC detours + 6 DDR nets + any ripped DDR blockers) are 100% connected with ZERO violations!
4. Applies exact minimal deletes/creates to live JLCEDA Pro, syncs new vias (viaType=0), rebuilds pours,
   saves, and verifies literal NATIVE STRICT DRC = 0!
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
W_FIN = 3.63         # > 3.50mil (0.0889mm) JLCPCB 6L min track width & > 3.62 stub threshold!
MIN_CLR = 3.68       # > 3.50mil (0.0889mm) JLCPCB 6L min spacing!
MIN_VV_C2C = 14.2    # >= 8.3mil hole-to-hole (> 0.20mm=7.87mil)
ALL_LAYERS = (1, 16, 17, 2)

# TRUE U_PMIC (RK809-5 QFN-68 EP) built-in un-netted 11.81/23.62mil thermal vias!
PMIC_TVIA_XS = (2180.63, 2220.00, 2259.37)
PMIC_TVIA_YS = (880.63, 920.00, 959.37)
PMIC_TVIA_OD = 24.8  # real 23.62mil + 1.18mil extra guard margin!

INITIAL_BLOCKERS = [
    "DDR_CA5_B", "DDR_ODT_CA_B",
    "DDR_DQ3_B", "DDR_DQS0N_B",
    "DDR_DQ0_A", "DDR_DQ11_A", "DDR_DQ4_A",
    "DDR_DQ12_A", "DDR_DM0_A",
    "DDR_DQ8_A", "DDR_DM1_A", "DDR_CK_N_A",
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

    # 1. Fix L17 VCC3V3_SYS ring pours immediately around TRUE PMIC thermal via bounds [2156..2284, 856..984]
    #    and dump ALL live primitives WITH their primitiveIds!
    dump_js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

// Fix L17 VCC3V3_SYS ring pours around TRUE U_PMIC thermal vias X=[2180.63..2259.37], Y=[880.63..959.37] (r=11.81)
// Cutout [2156..2284, 856..984] leaves >= 12.8mil clearance on ALL 4 sides!
const allPours = (await eda.pcb_PrimitivePour.getAll().catch(()=>[])) || [];
const oldSysPours = allPours.filter(p => p.getState_Layer() === 17 && p.getState_Net() === 'VCC3V3_SYS');
if (oldSysPours.length) {
  await eda.pcb_PrimitivePour.delete(oldSysPours.map(p => p.getState_PrimitiveId())).catch(()=>{});
}
const ringRects = [
  ['R',  820, 1120, 2156 - 820,  1120 - 440, 0, 0], // LEFT  (x <= 2156)
  ['R', 2284, 1120, 2460 - 2284, 1120 - 440, 0, 0], // RIGHT (x >= 2284)
  ['R', 2150, 1120, 2290 - 2150, 1120 - 984, 0, 0], // TOP   (y >= 984)
  ['R', 2150,  856, 2290 - 2150,  856 - 440, 0, 0], // BOT   (y <= 856)
];
for (const rr of ringRects) {
  const poly = eda.pcb_MathPolygon.createPolygon(rr);
  await eda.pcb_PrimitivePour.create('VCC3V3_SYS', 17, poly, 'solid');
}

const allLines = await eda.pcb_PrimitiveLine.getAll();
const allVias = await eda.pcb_PrimitiveVia.getAll();
const allPads = await eda.pcb_PrimitivePad.getAll();
const tracks = allLines.filter(l => [1,2,15,16,17,18].includes(l.getState_Layer())).map(l => ({
  id: l.getState_PrimitiveId(),
  net: String(l.getState_Net() || ''),
  layer: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(),
  x2: l.getState_EndX(), y2: l.getState_EndY(),
  width: l.getState_LineWidth() || 3.8,
}));
const vias = allVias.map(v => ({
  id: v.getState_PrimitiveId(),
  net: String(v.getState_Net() || ''),
  x: v.getState_X(), y: v.getState_Y(),
  hole: v.getState_HoleDiameter() || 5.9,
  diameter: v.getState_Diameter() || 10.0,
}));
const pads = allPads.map(p => ({
  num: String(p.getState_PadNumber() || ''),
  net: String(p.getState_Net() || ''),
  x: p.getState_X(), y: p.getState_Y(),
  layer: p.getState_Layer(),
  size: p.getState_Pad(),
  rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
}));
return { tracks, vias, pads };
"""
    live = invoke_js_body(SESSION, dump_js, timeout_ms=90000)["parsed"]["value"]
    orig_tracks: List[Dict[str, Any]] = live["tracks"]
    orig_vias: List[Dict[str, Any]] = live["vias"]
    pads_raw: List[Dict[str, Any]] = live["pads"]
    print(f"Loaded live PCB: {len(orig_tracks)} tracks, {len(orig_vias)} vias, {len(pads_raw)} pads", flush=True)

    pads: List[Dict[str, Any]] = []
    for idx, p in enumerate(pads_raw):
        hw, hh = pcb_router.pad_half_extents(p.get("size"), p.get("rot", 0.0))
        lay = int(p.get("layer", 1))
        is_tht = (lay == 12)
        lays = {1, 16, 17, 2} if is_tht else ({2} if lay == 2 else {1})
        pads.append({
            "idx": idx, "num": p["num"], "net": p["net"],
            "x": float(p["x"]), "y": float(p["y"]), "hw": hw, "hh": hh, "is_tht": is_tht, "layers": lays,
        })

    pad_buckets: Dict[Tuple[int, int], List[Dict[str, Any]]] = defaultdict(list)
    for p in pads:
        for bx in range(int((p["x"] - p["hw"] - 25) // 50), int((p["x"] + p["hw"] + 25) // 50) + 1):
            for by in range(int((p["y"] - p["hh"] - 25) // 50), int((p["y"] + p["hh"] + 25) // 50) + 1):
                pad_buckets[(bx, by)].append(p)

    # Identify all tracks violating TRUE U_PMIC thermal vias!
    pmic_tvias = [
        {"id": "", "net": "__PMIC_TVIA__", "x": tx, "y": ty, "hole": 11.81, "diameter": PMIC_TVIA_OD}
        for tx in PMIC_TVIA_XS for ty in PMIC_TVIA_YS
    ]
    del_track_ids: Set[str] = set()
    del_via_ids: Set[str] = set()
    affected_nets: Set[str] = set()

    for t in orig_tracks:
        if t["layer"] in (1, 2, 16, 17):
            for tv in pmic_tvias:
                if pcb_router._point_to_seg_dist(tv["x"], tv["y"], t["x1"], t["y1"], t["x2"], t["y2"]) < tv["diameter"] * 0.5 + t["width"] * 0.5 + MIN_CLR:
                    del_track_ids.add(t["id"])
                    if t["net"]:
                        affected_nets.add(t["net"])
                    break
    print(f"Found {len(del_track_ids)} tracks hitting TRUE U_PMIC thermal vias -> nets: {sorted(affected_nets)}", flush=True)

    # Also detect orphan unused vias on DDR_DQ10_B (vias not touching ANY track or pad of their net!)
    for v in orig_vias:
        if v["net"] == "DDR_DQ10_B":
            touches = False
            for t in orig_tracks:
                if t["net"] == v["net"] and t["id"] not in del_track_ids:
                    if pcb_router._point_to_seg_dist(v["x"], v["y"], t["x1"], t["y1"], t["x2"], t["y2"]) <= VIA_R + t["width"] * 0.5 + 0.5:
                        touches = True
                        break
            if not touches:
                for p in pads:
                    if p["net"] == v["net"]:
                        if pcb_router.seg_dist_to_rect(v["x"], v["y"], v["x"], v["y"], p["x"], p["y"], p["hw"], p["hh"]) <= VIA_R + 0.5:
                            touches = True
                            break
            if not touches:
                del_via_ids.add(v["id"])
                print(f"Found orphan unused DDR_DQ10_B via {v['id']} at ({v['x']}, {v['y']}) -> deleting!", flush=True)

    # Check if DDR_DQ10_B has any remaining islands after deleting orphan via
    open_ddr_6 = ["DDR_CA0_B", "DDR_DQS0P_B", "DDR_DQS0N_A", "DDR_DQ5_A", "DDR_DQ9_A", "DDR_DQ10_A"]
    nets_to_route: List[str] = sorted(affected_nets) + open_ddr_6 + ["DDR_DQ10_B"]

    # Helper: rip ONLY highway tracks (width > 3.62) & non-stub highway vias of a DDR blocker net!
    # Wait: keep every stub track (width <= 3.62) and every via that touches a stub track or pad!
    active_tracks: List[Dict[str, Any]] = [t for t in orig_tracks if t["id"] not in del_track_ids]
    active_vias: List[Dict[str, Any]] = [v for v in orig_vias if v["id"] not in del_via_ids] + pmic_tvias

    ripped_nets: Set[str] = set()

    def rip_highway(net: str) -> int:
        nonlocal active_tracks, active_vias
        if net in ripped_nets:
            return 0
        ripped_nets.add(net)
        kept_t: List[Dict[str, Any]] = []
        rip_cnt = 0
        net_stubs: List[Dict[str, Any]] = []
        for t in active_tracks:
            if t["net"] == net and (t["width"] > 3.62 or t.get("is_new")):
                if t.get("id"):
                    del_track_ids.add(t["id"])
                rip_cnt += 1
            else:
                kept_t.append(t)
                if t["net"] == net:
                    net_stubs.append(t)
        active_tracks = kept_t

        # Rip vias of this net that do NOT touch any remaining stub track or pad!
        net_pads = [p for p in pads if p["net"] == net]
        kept_v: List[Dict[str, Any]] = []
        v_rip = 0
        for v in active_vias:
            if v["net"] == net:
                touches = False
                for st in net_stubs:
                    if pcb_router._point_to_seg_dist(v["x"], v["y"], st["x1"], st["y1"], st["x2"], st["y2"]) <= VIA_R + st["width"] * 0.5 + 0.5:
                        touches = True; break
                if not touches:
                    for p in net_pads:
                        if pcb_router.seg_dist_to_rect(v["x"], v["y"], v["x"], v["y"], p["x"], p["y"], p["hw"], p["hh"]) <= VIA_R + 0.5:
                            touches = True; break
                if not touches:
                    if v.get("id"):
                        del_via_ids.add(v["id"])
                    v_rip += 1
                    continue
            kept_v.append(v)
        active_vias = kept_v
        print(f"  [RIP highway] {net:15s}: ripped {rip_cnt} tracks & {v_rip} highway vias (kept {len(net_stubs)} BGA stubs)", flush=True)
        return rip_cnt

    # Rip the 12 known blocker DDR highways before routing the 6 blocked DDR nets!
    for bn in INITIAL_BLOCKERS:
        rip_highway(bn)
        if bn not in nets_to_route:
            nets_to_route.append(bn)

    # Spatial indices (rebuildable whenever we dynamically rip an extra blocker!)
    track_buckets: Dict[Tuple[int, int, int], List[Dict[str, Any]]] = defaultdict(list)
    via_buckets: Dict[Tuple[int, int], List[Dict[str, Any]]] = defaultdict(list)

    def rebuild_buckets() -> None:
        track_buckets.clear()
        via_buckets.clear()
        for t in active_tracks:
            for bx in range(int(min(t["x1"], t["x2"]) // 50), int(max(t["x1"], t["x2"]) // 50) + 1):
                for by in range(int(min(t["y1"], t["y2"]) // 50), int(max(t["y1"], t["y2"]) // 50) + 1):
                    track_buckets[(t["layer"], bx, by)].append(t)
        for v in active_vias:
            via_buckets[(int(v["x"] // 50), int(v["y"] // 50))].append(v)

    rebuild_buckets()

    def add_track(net: str, lay: int, x1: float, y1: float, x2: float, y2: float, w: float = W_FIN) -> None:
        if math.hypot(x2 - x1, y2 - y1) < 0.05:
            return
        t = {"id": "", "is_new": True, "net": net, "layer": lay, "x1": round(x1, 2), "y1": round(y1, 2), "x2": round(x2, 2), "y2": round(y2, 2), "width": w}
        active_tracks.append(t)
        for bx in range(int(min(t["x1"], t["x2"]) // 50), int(max(t["x1"], t["x2"]) // 50) + 1):
            for by in range(int(min(t["y1"], t["y2"]) // 50), int(max(t["y1"], t["y2"]) // 50) + 1):
                track_buckets[(lay, bx, by)].append(t)

    def add_via(net: str, vx: float, vy: float) -> None:
        v = {"id": "", "is_new": True, "net": net, "x": round(vx, 2), "y": round(vy, 2), "hole": VIA_DRILL, "diameter": VIA_OD}
        active_vias.append(v)
        via_buckets[(int(v["x"] // 50), int(v["y"] // 50))].append(v)

    def seg_clear(lay: int, x1: float, y1: float, x2: float, y2: float, net: str, w: float = W_FIN) -> bool:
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

    def via_clear(vx: float, vy: float, net: str) -> bool:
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
                    if fp["net"] == net and not fp["is_tht"]:
                        continue
                    req_p = VIA_R + (MIN_CLR + 0.1 if not fp["is_tht"] else 12.0)
                    if pcb_router.seg_dist_to_rect(vx, vy, vx, vy, fp["x"], fp["y"], fp["hw"], fp["hh"]) < req_p:
                        return False
        return True

    def get_net_islands(net: str) -> List[List[Tuple[int, float, float]]]:
        n_pads = [p for p in pads if p["net"] == net]
        n_tracks = [t for t in active_tracks if t["net"] == net]
        n_vias = [v for v in active_vias if v["net"] == net]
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

    def route_between(net: str, isl_a: List[Tuple[int, float, float]], isl_b: List[Tuple[int, float, float]], step: float = 4.0) -> bool:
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

        starts: List[Tuple[int, int, int, Tuple[int, float, float]]] = []
        for l, x, y in pts_a[:40]:
            gx, gy = int(round(x / step)), int(round(y / step))
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    sx, sy = (gx + dx) * step, (gy + dy) * step
                    if math.hypot(sx - x, sy - y) <= step * 2.25 and seg_clear(l, x, y, sx, sy, net, W_FIN):
                        starts.append((l, gx + dx, gy + dy, (l, x, y)))
        target_map: Dict[Tuple[int, int, int], Tuple[int, float, float]] = {}
        for l, x, y in pts_b[:60]:
            gx, gy = int(round(x / step)), int(round(y / step))
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    tx, ty = (gx + dx) * step, (gy + dy) * step
                    if math.hypot(tx - x, ty - y) <= step * 2.25 and seg_clear(l, x, y, tx, ty, net, W_FIN):
                        if (l, gx + dx, gy + dy) not in target_map:
                            target_map[(l, gx + dx, gy + dy)] = (l, x, y)
        if not starts or not target_map:
            return False

        t_sample = list(target_map.keys())[:24]
        def h(l: int, gx: int, gy: int) -> float:
            return min(abs(gx - tx) + abs(gy - ty) + (3 if l != tl else 0) for tl, tx, ty in t_sample) * step * 1.65

        pq: List[Tuple[float, float, Tuple[int, int, int]]] = []
        came: Dict[Tuple[int, int, int], Optional[Tuple[int, int, int]]] = {}
        g_sc: Dict[Tuple[int, int, int], float] = {}
        start_origin: Dict[Tuple[int, int, int], Tuple[int, float, float]] = {}
        for l, gx, gy, orig in starts:
            node = (l, gx, gy)
            if node not in g_sc:
                g_sc[node] = 0.0; came[node] = None; start_origin[node] = orig
                heapq.heappush(pq, (h(l, gx, gy), 0.0, node))

        all_xs = [x for _, x, _ in pts_a + pts_b]
        all_ys = [y for _, _, y in pts_a + pts_b]
        gx_min = max(10, int((min(all_xs) - 700) / step))
        gx_max = min(int((BOARD_W - 42) / step), int((max(all_xs) + 700) / step))
        gy_min = max(10, int((min(all_ys) - 700) / step))
        gy_max = min(int((BOARD_H - 42) / step), int((max(all_ys) + 700) / step))

        via_cache: Dict[Tuple[int, int], bool] = {}
        exp = 0
        max_exp = 65000 if step >= 3.5 else 12000
        while pq and exp < max_exp:
            _, g, cur = heapq.heappop(pq)
            if cur in target_map:
                path = []
                n: Optional[Tuple[int, int, int]] = cur
                while n is not None:
                    path.append(n); n = came[n]
                path.reverse()
                orig_s = start_origin[path[0]]
                add_track(net, orig_s[0], orig_s[1], orig_s[2], path[0][1] * step, path[0][2] * step, W_FIN)
                seg_s = path[0]; prev = path[0]
                for k in range(1, len(path)):
                    cnode = path[k]
                    if cnode[0] != prev[0]:
                        add_track(net, seg_s[0], seg_s[1] * step, seg_s[2] * step, prev[1] * step, prev[2] * step, W_FIN)
                        add_via(net, prev[1] * step, prev[2] * step)
                        seg_s = cnode
                    elif k >= 2 and path[k - 2][0] == prev[0]:
                        if (prev[1] - path[k - 2][1], prev[2] - path[k - 2][2]) != (cnode[1] - prev[1], cnode[2] - prev[2]):
                            add_track(net, seg_s[0], seg_s[1] * step, seg_s[2] * step, prev[1] * step, prev[2] * step, W_FIN)
                            seg_s = prev
                    prev = cnode
                add_track(net, seg_s[0], seg_s[1] * step, seg_s[2] * step, prev[1] * step, prev[2] * step, W_FIN)
                orig_t = target_map[path[-1]]
                add_track(net, orig_t[0], path[-1][1] * step, path[-1][2] * step, orig_t[1], orig_t[2], W_FIN)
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
                if not seg_clear(l, cx, cy, nx_ * step, ny_ * step, net, W_FIN):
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
                    ng = g + 26.0
                    if ng < g_sc.get(nxt_v, 1e18) - 1e-4:
                        g_sc[nxt_v] = ng; came[nxt_v] = cur
                        heapq.heappush(pq, (ng + h(ol, gx, gy), ng, nxt_v))
        return False

    def find_local_blockers(net: str, isl_a: List[Tuple[int, float, float]], isl_b: List[Tuple[int, float, float]]) -> List[str]:
        """Find nearest highway tracks of other DDR_* nets blocking the stub tips."""
        cand: Dict[str, float] = {}
        for l, x, y in (isl_a[:12] + isl_b[:12]):
            for t in active_tracks:
                tn = t["net"]
                if tn == net or not tn.startswith("DDR_") or t["width"] <= 3.62:
                    continue
                if t["layer"] != l:
                    continue
                d = pcb_router._point_to_seg_dist(x, y, t["x1"], t["y1"], t["x2"], t["y2"])
                if d < 35.0:
                    if tn not in cand or d < cand[tn]:
                        cand[tn] = d
        return [k for k, _ in sorted(cand.items(), key=lambda kv: kv[1])[:2]]

    def try_route_net(net: str) -> bool:
        islands = get_net_islands(net)
        if len(islands) <= 1:
            return True
        while len(islands) > 1:
            islands.sort(key=len)
            a = islands[0]
            best_j = 1; best_d = 1e9
            for j in range(1, len(islands)):
                d = min(math.hypot(pa[1] - pb[1], pa[2] - pb[2]) for pa in a[:25] for pb in islands[j][:40])
                if d < best_d:
                    best_d = d; best_j = j
            b = islands[best_j]
            ok = route_between(net, a, b, step=4.0)
            if not ok:
                ok = route_between(net, a, b, step=2.5)
            if not ok:
                return False
            islands = get_net_islands(net)
        return True

    # Route queue with up to 16 dynamic rip-up passes (fast ~15s/pass!)
    queue = list(nets_to_route)
    ripped_counts: Dict[str, int] = defaultdict(int)
    for rnd in range(1, 17):
        failed_this_round: List[str] = []
        print(f"\n=== Pass {rnd}: routing {len(queue)} nets ===", flush=True)
        for net in queue:
            tn = time.time()
            islands = get_net_islands(net)
            if len(islands) <= 1:
                print(f"  [{net:15s}] already connected! (islands={len(islands)})", flush=True)
                continue
            ok = try_route_net(net)
            if ok:
                print(f"  [{net:15s}] CONNECTED! ({time.time()-tn:.1f}s)", flush=True)
            else:
                failed_this_round.append(net)
                print(f"  [{net:15s}] FAILED ({time.time()-tn:.1f}s)", flush=True)
        if not failed_this_round:
            print(f"\nALL NETS 100% CONNECTED IN PASS {rnd}! ({time.time()-t0:.1f}s)", flush=True)
            break
        # Rip 2-3 local DDR blockers (preferring less-ripped blockers to break cycles!)
        extra_ripped: List[str] = []
        for fn in failed_this_round:
            isls = get_net_islands(fn)
            if len(isls) >= 2:
                # Search slightly wider radius on later rounds to break local deadlocks
                rad = 38.0 + rnd * 6.0
                cand: Dict[str, float] = {}
                for l, x, y in (isls[0][:16] + isls[1][:16]):
                    for t in active_tracks:
                        tn = t["net"]
                        if tn == fn or not tn.startswith("DDR_") or (t["width"] <= 3.62 and not t.get("is_new")):
                            continue
                        if t["layer"] != l:
                            continue
                        d = pcb_router._point_to_seg_dist(x, y, t["x1"], t["y1"], t["x2"], t["y2"])
                        if d < rad:
                            sc = d + ripped_counts[tn] * 8.0
                            if tn not in cand or sc < cand[tn]:
                                cand[tn] = sc
                k_rip = 2 if rnd <= 8 else 3
                bns = [k for k, _ in sorted(cand.items(), key=lambda kv: kv[1])[:k_rip]]
                # Fallback: if no same-layer highway within rad, check ALL layers!
                if not bns:
                    for l, x, y in (isls[0][:16] + isls[1][:16]):
                        for t in active_tracks:
                            tn = t["net"]
                            if tn == fn or not tn.startswith("DDR_") or (t["width"] <= 3.62 and not t.get("is_new")):
                                continue
                            d = pcb_router._point_to_seg_dist(x, y, t["x1"], t["y1"], t["x2"], t["y2"])
                            if d < rad:
                                sc = d + ripped_counts[tn] * 8.0
                                if tn not in cand or sc < cand[tn]:
                                    cand[tn] = sc
                    bns = [k for k, _ in sorted(cand.items(), key=lambda kv: kv[1])[:k_rip]]
                print(f"  Local blockers for {fn}: {bns}", flush=True)
                for bn in bns:
                    if bn not in failed_this_round:
                        ripped_counts[bn] += 1
                        ripped_nets.discard(bn)
                        rip_highway(bn)
                        if bn not in extra_ripped:
                            extra_ripped.append(bn)
        rebuild_buckets()
        queue = failed_this_round + extra_ripped
    else:
        print(f"\nWARNING: still failed after 16 passes: {failed_this_round}", flush=True)
        return 1

    # Gather exact new tracks & vias (only those still in active_tracks/active_vias and marked is_new=True!)
    new_tracks = [
        {"net": t["net"], "layer": t["layer"], "x1": t["x1"], "y1": t["y1"], "x2": t["x2"], "y2": t["y2"], "width": t["width"]}
        for t in active_tracks if t.get("is_new")
    ]
    new_vias = [
        {"net": v["net"], "x": v["x"], "y": v["y"], "hole": v["hole"], "diameter": v["diameter"]}
        for v in active_vias if v.get("is_new")
    ]
    del_t_list = sorted(del_track_ids)
    del_v_list = sorted(del_via_ids)
    print(f"\nApplying to LIVE JLCEDA Pro: -{len(del_t_list)} tracks, -{len(del_v_list)} vias | +{len(new_tracks)} tracks, +{len(new_vias)} vias", flush=True)

    # 2. Apply deletes
    if del_t_list:
        for i in range(0, len(del_t_list), 200):
            chunk = del_t_list[i:i + 200]
            invoke_js_body(SESSION, f"await eda.pcb_PrimitiveLine.delete({json.dumps(chunk)}).catch(()=>{{}}); return {{ ok: true }};", timeout_ms=60000)
    if del_v_list:
        for i in range(0, len(del_v_list), 200):
            chunk = del_v_list[i:i + 200]
            invoke_js_body(SESSION, f"await eda.pcb_PrimitiveVia.delete({json.dumps(chunk)}).catch(()=>{{}}); return {{ ok: true }};", timeout_ms=60000)

    # 3. Apply new tracks & new vias (with viaType=0!)
    t_ok = 0
    for i in range(0, len(new_tracks), 300):
        chunk = new_tracks[i:i + 300]
        js_t = f"""
const arr = {json.dumps(chunk)};
let ok = 0;
for (const t of arr) {{
  const r = await eda.pcb_PrimitiveLine.create(t.net, t.layer, t.x1, t.y1, t.x2, t.y2, t.width).catch(()=>null);
  if (r) ok++;
}}
return {{ ok }};
"""
        t_ok += invoke_js_body(SESSION, js_t, timeout_ms=90000)["parsed"]["value"]["ok"]

    v_ok = 0
    for i in range(0, len(new_vias), 200):
        chunk = new_vias[i:i + 200]
        js_v = f"""
const arr = {json.dumps(chunk)};
let ok = 0;
for (const v of arr) {{
  const r = await eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, v.hole, v.diameter).catch(()=>null);
  if (r) {{
    await eda.pcb_PrimitiveVia.modify(r.getState_PrimitiveId(), {{ viaType: 0 }}).catch(()=>{{}});
    ok++;
  }}
}}
return {{ ok }};
"""
        v_ok += invoke_js_body(SESSION, js_v, timeout_ms=90000)["parsed"]["value"]["ok"]
    print(f"Applied {t_ok}/{len(new_tracks)} new tracks & {v_ok}/{len(new_vias)} new vias!", flush=True)

    # 4. Rebuild ALL copper pours, save & run NATIVE STRICT DRC!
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
  totalLines: (await eda.pcb_PrimitiveLine.getAll()).length,
  totalVias: (await eda.pcb_PrimitiveVia.getAll()).length,
  totalPours: (await eda.pcb_PrimitivePour.getAll()).length,
};
"""
    drc = invoke_js_body(SESSION, js_drc, timeout_ms=120000)["parsed"]["value"]
    (REP_DIR / "drc_after_solve_zero.json").write_text(json.dumps(drc, ensure_ascii=False, indent=2), encoding="utf-8")
    print("FINAL LIVE STRICT DRC:", json.dumps(drc, ensure_ascii=False, indent=2), flush=True)
    return 0 if drc.get("drcPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
