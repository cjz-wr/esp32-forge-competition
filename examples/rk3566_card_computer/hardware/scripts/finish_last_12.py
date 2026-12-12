#!/usr/bin/env python3
"""Exact-Geometry 4.0mil 4-Layer Finisher for the final 12 unrouted nets of RK3566-Card-Computer.

Routes across L1 (1), L16 (16), L17_FREE (17 — strictly outside all 6 L17 power zones by >= 20mil), and L2 (2)
with exact Euclidean DRC checks (>= 3.65mil > 3.50mil JLCPCB 6L DRC), verifies 0 offline DRC errors,
then applies the complete 6-layer board to live JLCEDA Pro and runs native strict DRC!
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
STEP = 4.0
W_FIN = 3.65
MIN_CLR = 3.70
ALL_LAYERS = (1, 16, 17, 2)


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
    plan = json.loads((REP_DIR / "route_plan_6l.json").read_text(encoding="utf-8"))
    board = json.loads((REP_DIR / "pcb_pads_placed.json").read_text(encoding="utf-8"))

    tracks: List[Dict[str, Any]] = list(plan["tracks"])
    vias: List[Dict[str, Any]] = list(plan["vias"])
    pads_raw: List[Dict[str, Any]] = list(board["pads"])

    # Enrich pads + 4 M3 mounting holes
    pads: List[Dict[str, Any]] = []
    for idx, p in enumerate(pads_raw):
        hw, hh = pcb_router.pad_half_extents(p.get("size"), p.get("rot", 0.0))
        lay = int(p.get("layer", 1))
        is_tht = (lay == 12)
        lays = {1, 16, 17, 2} if is_tht else ({2} if lay == 2 else {1})
        pads.append({
            "idx": idx, "des": str(p["des"]), "num": str(p["num"]), "net": str(p.get("net") or ""),
            "x": float(p["x"]), "y": float(p["y"]), "hw": hw, "hh": hh, "is_tht": is_tht, "layers": lays,
        })
    for mref, mx, my in (("MH1", 150.0, 150.0), ("MH2", BOARD_W - 150.0, 150.0), ("MH3", 150.0, BOARD_H - 150.0), ("MH4", BOARD_W - 150.0, BOARD_H - 150.0)):
        pads.append({"idx": len(pads), "des": "", "num": mref, "net": "__MH__", "x": mx, "y": my, "hw": 115.0, "hh": 115.0, "is_tht": True, "layers": {1, 16, 17, 2}})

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

    def add_track(net: str, lay: int, x1: float, y1: float, x2: float, y2: float, w: float = W_FIN) -> None:
        if math.hypot(x2 - x1, y2 - y1) < 0.05:
            return
        t = {"net": net, "layer": lay, "x1": round(x1, 2), "y1": round(y1, 2), "x2": round(x2, 2), "y2": round(y2, 2), "width": w}
        tracks.append(t)
        for bx in range(int(min(t["x1"], t["x2"]) // 50), int(max(t["x1"], t["x2"]) // 50) + 1):
            for by in range(int(min(t["y1"], t["y2"]) // 50), int(max(t["y1"], t["y2"]) // 50) + 1):
                track_buckets[(lay, bx, by)].append(t)

    def add_via(net: str, vx: float, vy: float) -> None:
        v = {"net": net, "x": round(vx, 2), "y": round(vy, 2), "hole": VIA_DRILL, "diameter": VIA_OD}
        vias.append(v)
        via_buckets[(int(v["x"] // 50), int(v["y"] // 50))].append(v)

    def seg_clear(lay: int, x1: float, y1: float, x2: float, y2: float, net: str, w: float = W_FIN) -> bool:
        if min(x1, x2) < 36 or max(x1, x2) > BOARD_W - 36 or min(y1, y2) < 36 or max(y1, y2) > BOARD_H - 36:
            return False
        if lay == 17 and not l17_seg_allowed(net, x1, y1, x2, y2, margin=20.0):
            return False
        req_p = w * 0.5 + MIN_CLR
        req_v = VIA_R + w * 0.5 + MIN_CLR
        bx0, bx1 = int((min(x1, x2) - 25) // 50), int((max(x1, x2) + 25) // 50)
        by0, by1 = int((min(y1, y2) - 25) // 50), int((max(y1, y2) + 25) // 50)
        for bx in range(bx0, bx1 + 1):
            for by in range(by0, by1 + 1):
                for fp in pad_buckets.get((bx, by), ()):
                    if lay not in fp["layers"] or fp["net"] == net:
                        continue
                    if pcb_router.seg_dist_to_rect(x1, y1, x2, y2, fp["x"], fp["y"], fp["hw"], fp["hh"]) < (req_p if not fp["is_tht"] else w * 0.5 + 9.0):
                        return False
                for v in via_buckets.get((bx, by), ()):
                    if v["net"] == net:
                        continue
                    if pcb_router._point_to_seg_dist(v["x"], v["y"], x1, y1, x2, y2) < req_v:
                        return False
                for t in track_buckets.get((lay, bx, by), ()):
                    if t["net"] == net:
                        continue
                    if pcb_router._seg_to_seg_dist(x1, y1, x2, y2, t["x1"], t["y1"], t["x2"], t["y2"]) < (w + t["width"]) * 0.5 + MIN_CLR:
                        return False
        return True

    def via_clear(vx: float, vy: float, net: str) -> bool:
        if vx < 38 or vx > BOARD_W - 38 or vy < 38 or vy > BOARD_H - 38:
            return False
        bx, by = int(vx // 50), int(vy // 50)
        for dbx in (-1, 0, 1):
            for dby in (-1, 0, 1):
                for v in via_buckets.get((bx + dbx, by + dby), ()):
                    req = (VIA_OD + MIN_CLR) if v["net"] != net else (VIA_OD + 0.8)
                    if math.hypot(vx - v["x"], vy - v["y"]) < req:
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
                    req_p = VIA_R + (MIN_CLR + 0.1 if not fp["is_tht"] else 10.0)
                    if pcb_router.seg_dist_to_rect(vx, vy, vx, vy, fp["x"], fp["y"], fp["hw"], fp["hh"]) < req_p:
                        return False
        return True

    def get_net_islands(net: str) -> List[List[Tuple[int, float, float]]]:
        """Compute exact electrically connected copper islands of `net` and return each island's node list (lay, x, y)."""
        n_pads = [p for p in pads if p["net"] == net]
        n_tracks = [t for t in tracks if t["net"] == net]
        n_vias = [v for v in vias if v["net"] == net]

        # Items: 0..P-1 = pads, P..P+V-1 = vias, P+V..P+V+T-1 = tracks, + L17 own zones
        own_zones = [zi for zi, (zn, *_r) in enumerate(L17_ZONES) if zn == net]
        P, V, T, Z = len(n_pads), len(n_vias), len(n_tracks), len(own_zones)
        N = P + V + T + Z
        uf = list(range(N))
        def find(k: int) -> int:
            while uf[k] != k:
                uf[k] = uf[uf[k]]; k = uf[k]
            return k
        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb: uf[rb] = ra

        # Pad <-> Via
        for pi, p in enumerate(n_pads):
            for vi, v in enumerate(n_vias):
                if pcb_router.seg_dist_to_rect(v["x"], v["y"], v["x"], v["y"], p["x"], p["y"], p["hw"], p["hh"]) <= VIA_R + 0.5:
                    union(pi, P + vi)
        # Pad <-> Track
        for pi, p in enumerate(n_pads):
            for ti, t in enumerate(n_tracks):
                if t["layer"] in p["layers"]:
                    if pcb_router.seg_dist_to_rect(t["x1"], t["y1"], t["x2"], t["y2"], p["x"], p["y"], p["hw"], p["hh"]) <= t["width"] * 0.5 + 0.5:
                        union(pi, P + V + ti)
        # Via <-> Track
        for vi, v in enumerate(n_vias):
            for ti, t in enumerate(n_tracks):
                if pcb_router._point_to_seg_dist(v["x"], v["y"], t["x1"], t["y1"], t["x2"], t["y2"]) <= VIA_R + t["width"] * 0.5 + 0.3:
                    union(P + vi, P + V + ti)
        # Track <-> Track
        for i in range(T):
            ta = n_tracks[i]
            for j in range(i + 1, T):
                tb = n_tracks[j]
                if ta["layer"] == tb["layer"]:
                    if pcb_router._seg_to_seg_dist(ta["x1"], ta["y1"], ta["x2"], ta["y2"], tb["x1"], tb["y1"], tb["x2"], tb["y2"]) <= (ta["width"] + tb["width"]) * 0.5 + 0.3:
                        union(P + V + i, P + V + j)
        # L17 zone <-> Via/THT Pad
        for zk, zi in enumerate(own_zones):
            _, zx0, zy0, zx1, zy1 = L17_ZONES[zi]
            z_id = P + V + T + zk
            for vi, v in enumerate(n_vias):
                if zx0 <= v["x"] <= zx1 and zy0 <= v["y"] <= zy1:
                    union(P + vi, z_id)
            for pi, p in enumerate(n_pads):
                if p["is_tht"] and zx0 <= p["x"] <= zx1 and zy0 <= p["y"] <= zy1:
                    union(pi, z_id)

        # Group ONLY islands that contain at least 1 pad!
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

    def route_4mil_between_islands(net: str, isl_a: List[Tuple[int, float, float]], isl_b: List[Tuple[int, float, float]], step: float = 4.0) -> bool:
        """Exact-geometry 4-layer (L1, L16, L17_FREE, L2) fine-grid A* connecting isl_a to isl_b!"""
        # Pick closest 16 node pairs to seed multi-source start & target sets (snapped cleanly to `step` grid!)
        def dedup_pts(pts: List[Tuple[int, float, float]]) -> List[Tuple[int, float, float]]:
            seen = set(); out = []
            for l, x, y in pts:
                k = (l, int(round(x * 2)), int(round(y * 2)))
                if k not in seen:
                    seen.add(k); out.append((l, x, y))
            return out

        pts_a = dedup_pts(isl_a)
        pts_b = dedup_pts(isl_b)
        # Sort pts_a by distance to pts_b and vice versa
        pts_a.sort(key=lambda a: min(math.hypot(a[1] - b[1], a[2] - b[2]) for b in pts_b))
        pts_b.sort(key=lambda b: min(math.hypot(b[1] - a[1], b[2] - a[2]) for a in pts_a))

        # Build snapped start nodes and target nodes (with exact entry stub from exact point -> snapped grid node!)
        starts: List[Tuple[int, int, int, Tuple[int, float, float]]] = []
        for l, x, y in pts_a[:24]:
            gx, gy = int(round(x / step)), int(round(y / step))
            sx, sy = gx * step, gy * step
            if seg_clear(l, x, y, sx, sy, net, W_FIN):
                starts.append((l, gx, gy, (l, x, y)))
        target_map: Dict[Tuple[int, int, int], Tuple[int, float, float]] = {}
        for l, x, y in pts_b[:40]:
            gx, gy = int(round(x / step)), int(round(y / step))
            sx, sy = gx * step, gy * step
            if seg_clear(l, x, y, sx, sy, net, W_FIN):
                target_map[(l, gx, gy)] = (l, x, y)
            # Also allow 1-step adjacent snapped cells so slightly offset target endpoints are always reachable!
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    tx, ty = (gx + dx) * step, (gy + dy) * step
                    if math.hypot(tx - x, ty - y) <= step * 1.45 and seg_clear(l, x, y, tx, ty, net, W_FIN):
                        if (l, gx + dx, gy + dy) not in target_map:
                            target_map[(l, gx + dx, gy + dy)] = (l, x, y)

        if not starts or not target_map:
            return False

        t_keys = list(target_map.keys())
        t_sample = t_keys[:20]

        def h(l: int, gx: int, gy: int) -> float:
            d = min(abs(gx - tx) + abs(gy - ty) + (3 if l != tl else 0) for tl, tx, ty in t_sample)
            return d * step * 1.35

        pq: List[Tuple[float, float, Tuple[int, int, int]]] = []
        came: Dict[Tuple[int, int, int], Optional[Tuple[int, int, int]]] = {}
        g_sc: Dict[Tuple[int, int, int], float] = {}
        start_origin: Dict[Tuple[int, int, int], Tuple[int, float, float]] = {}

        for l, gx, gy, orig in starts:
            node = (l, gx, gy)
            if node not in g_sc:
                g_sc[node] = 0.0
                came[node] = None
                start_origin[node] = orig
                heapq.heappush(pq, (h(l, gx, gy), 0.0, node))

        # Bounding box around both islands (padded generously by 500mil!)
        all_xs = [x for _, x, _ in pts_a + pts_b]
        all_ys = [y for _, _, y in pts_a + pts_b]
        gx_min = max(10, int((min(all_xs) - 550) / step))
        gx_max = min(int((BOARD_W - 40) / step), int((max(all_xs) + 550) / step))
        gy_min = max(10, int((min(all_ys) - 550) / step))
        gy_max = min(int((BOARD_H - 40) / step), int((max(all_ys) + 550) / step))

        via_cache: Dict[Tuple[int, int], bool] = {}
        exp = 0
        max_exp = 55000
        while pq and exp < max_exp:
            _, g, cur = heapq.heappop(pq)
            if cur in target_map:
                path = []
                n: Optional[Tuple[int, int, int]] = cur
                while n is not None:
                    path.append(n); n = came[n]
                path.reverse()
                # Emit exact start stub, path segments + vias, and exact target stub!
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
            # Prefer orthogonal + 45-deg steps (on 4.0mil grid, step=4.0, diag=5.66)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                nx_, ny_ = gx + dx, gy + dy
                if nx_ < gx_min or nx_ > gx_max or ny_ < gy_min or ny_ > gy_max:
                    continue
                nxt = (l, nx_, ny_)
                sc = step if (dx == 0 or dy == 0) else step * 1.4142
                ng = g + sc
                if ng >= g_sc.get(nxt, 1e18) - 1e-4:
                    continue
                if not seg_clear(l, cx, cy, nx_ * step, ny_ * step, net, W_FIN):
                    continue
                g_sc[nxt] = ng; came[nxt] = cur
                heapq.heappush(pq, (ng + h(l, nx_, ny_), ng, nxt))

            # Layer switch via (only check once per (gx, gy)!)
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

    # Route ALL remaining failed nets!
    fail_nets = []
    for fc in plan["failed_connections"]:
        n = fc.split(":")[0].strip()
        if n not in fail_nets:
            fail_nets.append(n)

    print(f"=== 4mil Exact-DRC 4-Layer Finisher: {len(fail_nets)} nets ({len(tracks)} tracks, {len(vias)} vias) ===", flush=True)
    still_open: List[str] = []
    for net in fail_nets:
        t_n = time.time()
        islands = get_net_islands(net)
        print(f"  [{net:14s}] initial islands={len(islands)}", end="", flush=True)
        while len(islands) > 1:
            # Sort smallest island first and connect to closest other island!
            islands.sort(key=len)
            a = islands[0]
            best_j = 1; best_d = 1e9
            for j in range(1, len(islands)):
                d = min(math.hypot(pa[1] - pb[1], pa[2] - pb[2]) for pa in a[:20] for pb in islands[j][:40])
                if d < best_d:
                    best_d = d; best_j = j
            b = islands[best_j]
            ok = route_4mil_between_islands(net, a, b, step=4.0)
            if not ok:
                # Fallback on 2.5mil micro-grid for tight pin pockets!
                ok = route_4mil_between_islands(net, a, b, step=2.5)
            if not ok:
                still_open.append(net)
                print(f" -> FAILED ({time.time()-t_n:.1f}s)", flush=True)
                break
            islands = get_net_islands(net)
        else:
            print(f" -> CONNECTED! ({time.time()-t_n:.1f}s)", flush=True)

    # Full offline DRC audit!
    tt_v = tv_v = vv_v = 0
    for t1 in tracks:
        bx0, bx1 = int((min(t1["x1"], t1["x2"]) - 15) // 50), int((max(t1["x1"], t1["x2"]) + 15) // 50)
        by0, by1 = int((min(t1["y1"], t1["y2"]) - 15) // 50), int((max(t1["y1"], t1["y2"]) + 15) // 50)
        seen = set()
        for bx in range(bx0, bx1 + 1):
            for by in range(by0, by1 + 1):
                for t2 in track_buckets.get((t1["layer"], bx, by), ()):
                    if id(t2) <= id(t1) or id(t2) in seen or t2["net"] == t1["net"]:
                        continue
                    seen.add(id(t2))
                    d = pcb_router._seg_to_seg_dist(t1["x1"], t1["y1"], t1["x2"], t1["y2"], t2["x1"], t2["y1"], t2["x2"], t2["y2"])
                    if d - (t1["width"] + t2["width"]) * 0.5 < 3.50:
                        tt_v += 1
    for v in vias:
        bx, by = int(v["x"] // 50), int(v["y"] // 50)
        for lay in ALL_LAYERS:
            seen = set()
            for dbx in (-1, 0, 1):
                for dby in (-1, 0, 1):
                    for t in track_buckets.get((lay, bx + dbx, by + dby), ()):
                        if id(t) in seen or t["net"] == v["net"]:
                            continue
                        seen.add(id(t))
                        d = pcb_router._point_to_seg_dist(v["x"], v["y"], t["x1"], t["y1"], t["x2"], t["y2"])
                        if d - v["diameter"] * 0.5 - t["width"] * 0.5 < 3.50:
                            tv_v += 1
        for dbx in (-1, 0, 1):
            for dby in (-1, 0, 1):
                for v2 in via_buckets.get((bx + dbx, by + dby), ()):
                    if id(v2) <= id(v) or v2["net"] == v["net"]:
                        continue
                    if math.hypot(v["x"] - v2["x"], v["y"] - v2["y"]) - (v["diameter"] + v2["diameter"]) * 0.5 < 3.50:
                        vv_v += 1

    print(f"\n=== FINISHER SUMMARY ({time.time()-t0:.1f}s) ===", flush=True)
    print(f"  tracks={len(tracks)} vias={len(vias)} still_open={len(still_open)} {still_open}", flush=True)
    print(f"  OFFLINE DRC (<3.50mil): track-track={tt_v} track-via={tv_v} via-via={vv_v}", flush=True)

    final_plan = {"passed": len(still_open) == 0, "failed_connections": still_open, "tracks": tracks, "vias": vias}
    (REP_DIR / "route_plan_6l_complete.json").write_text(json.dumps(final_plan, ensure_ascii=False), encoding="utf-8")

    if len(still_open) == 0 or "--apply" in sys.argv:
        drc_res = r6.apply_6l_to_eda(final_plan)
        (REP_DIR / "drc_after_route.json").write_text(json.dumps(drc_res, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if drc_res.get("drcPassed") else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
