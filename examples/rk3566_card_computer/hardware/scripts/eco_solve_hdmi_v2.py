#!/usr/bin/env python3
"""HDMI 2.0 v2 DRC=0 Solver:
1. Lifts the ~40 earlier HDMI/ECO L17/L1 fence segments (HDMITX_SCL/SDA/CEC/HPDIN, HDMI_TX_D1P, I2C0_SCL)
   in the south-east BGA choke box, unlocking the 600mil-wide L17 superhighway (x=2040..2740, y=1140..1540)!
2. Reserves & escapes AP32/AP33/AP35/AP36 VIPs + AR32/AR33 L1 south exits.
3. Routes in optimal priority order:
   - Priority 1: PMIC_INT_L & UART2_RX (tight inner-BGA pins)
   - Priority 2: All 7 open TMDS nets (D2P, D1P, D1N, D0P, D0N, CLKP, CLKN) via parallel L2 east trunks
   - Priority 3: Low-speed & power nets (HDMITX_CEC/SCL/SDA/HPDIN, I2C0_SCL, CLK32K_IN, PMIC_PWRON, VBUS_5V, VCCA1V8_PMU, VCC_3V3, HDMI_5V)
4. Only applies to live PCB when failed == [], then rebuilds all pours & runs literal native strict DRC!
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
W_HWY = 3.62
MIN_CLR = 3.62
MIN_VV_C2C = 14.2
ALL_LAYERS = (1, 16, 17, 2)

PMIC_TVIA_XS = (2180.63, 2220.00, 2259.37)
PMIC_TVIA_YS = (880.63, 920.00, 959.37)
PMIC_TVIA_OD = 24.8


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
    dump_js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const openNets = [];
const clr = [];
for (const g of (drcRaw || [])) {
  if (g.name === 'Connection Error') {
    for (const s of (g.list || [])) openNets.push(String(s.name));
  } else {
    clr.push([g.name, g.count !== undefined ? g.count : (g.list ? g.list.length : 1)]);
  }
}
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
const tracks = allLines.filter(l => [1,2,15,16,17,18].includes(l.getState_Layer())).map(l => ({
  id: l.getState_PrimitiveId(), net: String(l.getState_Net() || ''), layer: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(),
  width: l.getState_LineWidth() || 3.8,
}));
const vias = allVias.map(v => ({
  id: v.getState_PrimitiveId(), net: String(v.getState_Net() || ''),
  x: v.getState_X(), y: v.getState_Y(),
  hole: v.getState_HoleDiameter() || 5.9, diameter: v.getState_Diameter() || 10.0,
}));
const pads = allPads.map(p => ({
  des: padOwner[String(p.getState_PrimitiveId())] || '',
  num: String(p.getState_PadNumber() || ''), net: String(p.getState_Net() || ''),
  x: p.getState_X(), y: p.getState_Y(), layer: p.getState_Layer(), size: p.getState_Pad(),
  rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
}));
return { openNets, clr, tracks, vias, pads };
"""
    live = invoke_js_body(SESSION, dump_js, timeout_ms=90000)["parsed"]["value"]
    open_nets_set: Set[str] = set(live["openNets"])
    raw_tracks: List[Dict[str, Any]] = live["tracks"]
    vias: List[Dict[str, Any]] = live["vias"]
    pads_raw: List[Dict[str, Any]] = live["pads"]
    print(f"Live PCB: clr={live['clr']} | openNets ({len(open_nets_set)}): {sorted(open_nets_set)}", flush=True)

    # Identify removable L17 & L1 fence segments in south-east BGA choke box
    l17_fence_nets = {"HDMITX_SCL", "HDMITX_SDA", "HDMITX_CEC", "HDMI_TX_D1P", "I2C0_SCL"}
    del_track_ids: List[str] = []
    tracks: List[Dict[str, Any]] = []
    for t in raw_tracks:
        lift = False
        if t["layer"] == 17 and t["net"] in l17_fence_nets:
            if max(t["x1"], t["x2"]) >= 1820 and min(t["x1"], t["x2"]) <= 2420 and max(t["y1"], t["y2"]) >= 1135 and min(t["y1"], t["y2"]) <= 1960:
                lift = True
        elif t["layer"] == 1 and t["net"] == "HDMI_TX_HPDIN":
            if max(t["x1"], t["x2"]) >= 1985 and min(t["x1"], t["x2"]) <= 2070 and max(t["y1"], t["y2"]) >= 1325 and min(t["y1"], t["y2"]) <= 1390:
                lift = True
        elif t["id"] == "00cf1ca86d12c25f":  # I2C2_SDA L1 (1944,1392)->(1944,1312) blocking AR32 (HDMI_TX_CLKP) L1 gate
            lift = True
        if lift:
            del_track_ids.append(t["id"])
            open_nets_set.add(t["net"])
        else:
            tracks.append(t)
    print(f"Lifted {len(del_track_ids)} L17/L1 fence segments in memory; openNets now {len(open_nets_set)}", flush=True)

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
            vias.append({"id": "", "net": "__PMIC_TVIA__", "x": tx, "y": ty, "hole": 11.81, "diameter": PMIC_TVIA_OD})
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

    def via_clear(vx: float, vy: float, net: str, allow_own_pad: bool = False) -> bool:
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
                    if fp["net"] == net and (allow_own_pad or not fp["is_tht"]): continue
                    if pcb_router.seg_dist_to_rect(vx, vy, vx, vy, fp["x"], fp["y"], fp["hw"], fp["hh"]) < VIA_R + (MIN_CLR + 0.1 if not fp["is_tht"] else 14.0): return False
        return True

    def get_net_islands(net: str) -> List[List[Tuple[int, float, float]]]:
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
                if pcb_router.seg_dist_to_rect(v["x"], v["y"], v["x"], v["y"], p["x"], p["y"], p["hw"], p["hh"]) <= VIA_R + 0.5: union(pi, P + vi)
        for pi, p in enumerate(n_pads):
            for ti, t in enumerate(n_tracks):
                if t["layer"] in p["layers"]:
                    if pcb_router.seg_dist_to_rect(t["x1"], t["y1"], t["x2"], t["y2"], p["x"], p["y"], p["hw"], p["hh"]) <= t["width"] * 0.5 + 0.5: union(pi, P + V + ti)
        for vi, v in enumerate(n_vias):
            for ti, t in enumerate(n_tracks):
                if pcb_router._point_to_seg_dist(v["x"], v["y"], t["x1"], t["y1"], t["x2"], t["y2"]) <= VIA_R + t["width"] * 0.5 + 0.3: union(P + vi, P + V + ti)
        for i in range(T):
            ta = n_tracks[i]
            for j in range(i + 1, T):
                tb = n_tracks[j]
                if ta["layer"] == tb["layer"]:
                    if pcb_router._seg_to_seg_dist(ta["x1"], ta["y1"], ta["x2"], ta["y2"], tb["x1"], tb["y1"], tb["x2"], tb["y2"]) <= (ta["width"] + tb["width"]) * 0.5 + 0.3: union(P + V + i, P + V + j)
        for zk, zi in enumerate(own_zones):
            _, zx0, zy0, zx1, zy1 = L17_ZONES[zi]
            z_id = P + V + T + zk
            for vi, v in enumerate(n_vias):
                if zx0 <= v["x"] <= zx1 and zy0 <= v["y"] <= zy1: union(P + vi, z_id)
            for pi, p in enumerate(n_pads):
                if p["is_tht"] and zx0 <= p["x"] <= zx1 and zy0 <= p["y"] <= zy1: union(pi, z_id)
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

    def route_between(net: str, isl_a: List[Tuple[int, float, float]], isl_b: List[Tuple[int, float, float]], step: float = 8.0, w: float = W_HWY, debug: bool = False) -> bool:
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
        for l, x, y in pts_a[:60]:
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
            if debug: print(f" [empty s={len(starts)} t={len(target_map)}]", end="")
            return False

        t_sample = list(target_map.keys())[:24]
        def h(l: int, gx: int, gy: int) -> float:
            return min(abs(gx - tx) + abs(gy - ty) + (2 if l != tl else 0) for tl, tx, ty in t_sample) * step * 1.12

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
        max_exp = 90000 if step >= 6.0 else 70000
        while pq and exp < max_exp:
            _, g, cur = heapq.heappop(pq)
            if cur in target_map:
                path = []
                n: Optional[Tuple[int, int, int]] = cur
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
            exp += 1
            l, gx, gy = cur
            cx, cy = gx * step, gy * step
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                nx_, ny_ = gx + dx, gy + dy
                if nx_ < gx_min or nx_ > gx_max or ny_ < gy_min or ny_ > gy_max: continue
                nxt = (l, nx_, ny_)
                ng = g + (step if (dx == 0 or dy == 0) else step * 1.4142)
                if ng >= g_sc.get(nxt, 1e18) - 1e-4: continue
                if not seg_clear(l, cx, cy, nx_ * step, ny_ * step, net, w): continue
                g_sc[nxt] = ng; came[nxt] = cur
                heapq.heappush(pq, (ng + h(l, nx_, ny_), ng, nxt))
            vkey = (gx, gy)
            vok = via_cache.get(vkey)
            if vok is None:
                vok = via_clear(cx, cy, net)
                via_cache[vkey] = vok
            if vok:
                for ol in ALL_LAYERS:
                    if ol == l: continue
                    if ol == 17 and not l17_pt_allowed(net, cx, cy, margin=20.0): continue
                    nxt_v = (ol, gx, gy)
                    ng = g + 24.0
                    if ng < g_sc.get(nxt_v, 1e18) - 1e-4:
                        g_sc[nxt_v] = ng; came[nxt_v] = cur
                        heapq.heappush(pq, (ng + h(ol, gx, gy), ng, nxt_v))
        if debug: print(f" [exp={exp} s={len(starts)} t={len(target_map)}]", end="")
        return False

    # === Phase 0: Reserve Ring-2 VIPs (AP32/33/35/36) + Deterministic Parallel L17 South Chute (x=2064/2072/2080)! ===
    print("=== Phase 0: Ring-2 VIPs + Deterministic 3-Lane L17 Chute + Ring-1 Escapes ===", flush=True)
    for pnum, net, px, py in [
        ("AP32", "HDMI_TX_CLKN", 2016.8, 1428.0),
        ("AP33", "HDMI_TX_D0P",  2032.6, 1428.0),
        ("AP35", "HDMI_TX_D1N",  2064.1, 1428.0),
        ("AP36", "HDMI_TX_D2P",  2079.8, 1428.0),
    ]:
        if net not in open_nets_set: continue
        if via_clear(px, py, net, allow_own_pad=True):
            add_via(net, px, py)
            print(f"  [VIP  ] U1.{pnum} ({net}) VIP placed at ({px},{py})", flush=True)
        else:
            print(f"  [WARN ] U1.{pnum} ({net}) via_clear=False!", flush=True)

    # Deterministic 4 non-crossing L17 escapes for all 4 Ring-2 TMDS VIPs:
    #   CLKN (AP32, 2016.8,1428): L17 east along y=1442.0 (14mil north of AP32..AP37, 14mil south of VCCA1V8_PMU(2080,1456) & I2C0_SDA(2136,1456)) -> (2144, 1442)!
    #   D2P  (AP36, 2079.8,1428): L17 chute x=2080 -> 2084 down to y=1260
    #   D1N  (AP35, 2064.1,1428): L17 chute x=2072 -> 2076 down to y=1244
    #   D0P  (AP33, 2032.6,1428): L17 through y=1417 gap (between AP34 GND(2048.3,1428) and D1P(2052,1406)) -> chute x=2064 -> 2068 down to y=1228
    chutes = [
        ("HDMI_TX_CLKN", 17, [(2016.8, 1428.0), (2030.8, 1442.0), (2144.0, 1442.0)]),
        ("HDMI_TX_D2P",  17, [(2079.8, 1428.0), (2080.0, 1428.0), (2080.0, 1360.0), (2084.0, 1356.0), (2084.0, 1260.0)]),
        ("HDMI_TX_D1N",  17, [(2064.1, 1428.0), (2064.0, 1406.0), (2072.0, 1398.0), (2072.0, 1356.0), (2076.0, 1352.0), (2076.0, 1244.0)]),
    ]
    for net, lay, pts in chutes:
        if net not in open_nets_set: continue
        bad = [k for k in range(len(pts) - 1) if not seg_clear(lay, pts[k][0], pts[k][1], pts[k+1][0], pts[k+1][1], net, 3.55)]
        if not bad:
            for k in range(len(pts) - 1):
                add_track(net, lay, pts[k][0], pts[k][1], pts[k+1][0], pts[k+1][1], 3.55)
            print(f"  [CHUTE] {net:14s} L{lay} deterministic chute -> {pts[-1]}!", flush=True)
        else:
            px, py = pts[0]
            print(f"  [FALLB] {net:14s} chute blocked at segs {bad}: {[ (pts[k], pts[k+1]) for k in bad ]}", flush=True)
            for fl in (17, 16, 2):
                if seg_clear(fl, px, py, px, py - 22.0, net, 3.55):
                    add_track(net, fl, px, py, px, py - 22.0, 3.55)
                    break

    # Give D0P its clean 22mil straight-south L17 stub (proven 1.5s connect!)
    if "HDMI_TX_D0P" in open_nets_set and seg_clear(17, 2032.6, 1428.0, 2032.6, 1406.0, "HDMI_TX_D0P", 3.55):
        add_track("HDMI_TX_D0P", 17, 2032.6, 1428.0, 2032.6, 1406.0, 3.55)
        print("  [VIP+S] U1.AP33 (HDMI_TX_D0P) L17 south to y=1406.0", flush=True)

    # Ring-1 balls (AR33 D0N straight-south L1; AR32 CLKP west-south L1 through unlocked I2C2_SDA gate!)
    if "HDMI_TX_D0N" in open_nets_set:
        px, py = 2032.6, 1412.3
        for dy_try in (36.0, 32.0, 28.0, 24.0, 20.0):
            if seg_clear(1, px, py, px, py - dy_try, "HDMI_TX_D0N", 3.55):
                add_track("HDMI_TX_D0N", 1, px, py, px, py - dy_try, 3.55)
                print(f"  [L1+S ] U1.AR33 (HDMI_TX_D0N) L1 south to y={py-dy_try:.1f}", flush=True)
                break
    if "HDMI_TX_CLKP" in open_nets_set:
        pts_clkp = [(2016.8, 1412.3), (2002.0, 1412.0), (1992.0, 1402.0), (1970.0, 1402.0), (1956.0, 1388.0), (1944.0, 1376.0)]
        ok_chain = True
        for k in range(len(pts_clkp) - 1):
            if not seg_clear(1, pts_clkp[k][0], pts_clkp[k][1], pts_clkp[k+1][0], pts_clkp[k+1][1], "HDMI_TX_CLKP", 3.55):
                ok_chain = False; break
        if ok_chain:
            for k in range(len(pts_clkp) - 1):
                add_track("HDMI_TX_CLKP", 1, pts_clkp[k][0], pts_clkp[k][1], pts_clkp[k+1][0], pts_clkp[k+1][1], 3.55)
            print("  [L1+SW] U1.AR32 (HDMI_TX_CLKP) L1 escaped cleanly to (1944,1376)!", flush=True)

    # Staggered vias below U_ESD1/2 into open L17
    for net, x0, y0, vy in [
        ("HDMI_TX_D2P",  1712.6, 2929.0, 2912.0),
        ("HDMI_TX_D1N",  1791.4, 2929.0, 2912.0),
        ("HDMI_TX_D0P",  1830.6, 2929.0, 2890.0),
        ("HDMI_TX_D0N",  1850.3, 2929.0, 2912.0),
        ("HDMI_TX_CLKP", 1889.7, 2929.0, 2890.0),
        ("HDMI_TX_CLKN", 1909.4, 2929.0, 2912.0),
    ]:
        if net in open_nets_set and seg_clear(1, x0, y0, x0, vy, net, 3.60):
            add_track(net, 1, x0, y0, x0, vy, 3.60)
            if via_clear(x0, vy, net):
                add_via(net, x0, vy)

    failed: List[str] = []

    def solve_general_net(net: str, steps=(4.0, 3.0, 8.0, 2.5)) -> bool:
        tn = time.time()
        islands = get_net_islands(net)
        print(f"  [{net:16s}] islands={len(islands)}", end="", flush=True)
        while len(islands) > 1:
            islands.sort(key=len)
            a = islands[0]
            best_j = min(range(1, len(islands)), key=lambda j: min(math.hypot(pa[1]-pb[1], pa[2]-pb[2]) for pa in a[:25] for pb in islands[j][:45]))
            b = islands[best_j]
            ok = False
            for st in steps:
                if route_between(net, a, b, step=st, w=(3.55 if st <= 3.0 else W_HWY), debug=True):
                    ok = True; break
            if not ok:
                failed.append(net); print(f" -> FAILED ({time.time()-tn:.1f}s)", flush=True); return False
            islands = get_net_islands(net)
        print(f" -> CONNECTED! ({time.time()-tn:.1f}s)", flush=True)
        return True

    def diag_island_reach(net: str, isl: List[Tuple[int, float, float]]) -> None:
        st = 4.0; q = []; vis = set()
        for l, x, y in isl[:30]:
            gx, gy = int(round(x / st)), int(round(y / st))
            if seg_clear(l, x, y, gx*st, gy*st, net, 3.55):
                if (l, gx, gy) not in vis: vis.add((l, gx, gy)); q.append((l, gx, gy))
        idx = 0; by_l = defaultdict(list)
        while idx < len(q) and idx < 2000:
            l, gx, gy = q[idx]; idx += 1
            cx, cy = gx*st, gy*st
            by_l[l].append((cx, cy))
            for dx, dy in ((1,0),(-1,0),(0,1),(0,-1),(1,1),(1,-1),(-1,1),(-1,-1)):
                nx_, ny_ = gx+dx, gy+dy
                if (l, nx_, ny_) not in vis and seg_clear(l, cx, cy, nx_*st, ny_*st, net, 3.55):
                    vis.add((l, nx_, ny_)); q.append((l, nx_, ny_))
            if via_clear(cx, cy, net):
                for ol in ALL_LAYERS:
                    if ol != l and (ol != 17 or l17_pt_allowed(net, cx, cy, margin=20.0)):
                        if (ol, gx, gy) not in vis: vis.add((ol, gx, gy)); q.append((ol, gx, gy))
        info = []
        for l in sorted(by_l):
            xs = [p[0] for p in by_l[l]]; ys = [p[1] for p in by_l[l]]
            info.append(f"L{l}({len(xs)}):x[{min(xs):.0f}..{max(xs):.0f}],y[{min(ys):.0f}..{max(ys):.0f}]")
        print(f"    [DIAG {net}] reach({len(vis)}): " + " | ".join(info), flush=True)

    # === Phase 1: Exact winning escape of task-8939 (UART2_RX->(2180,1456), PMIC_INT_L->(2212,1524)) + extend PMIC_INT_L north to (2228,1612)! ===
    print("=== Phase 1: Inner-BGA East Escape ONLY (keeps L17 y=1140..1450 100% OPEN for TMDS!) ===", flush=True)
    if "PMIC_INT_L" in open_nets_set:
        tn = time.time()
        islands = get_net_islands("PMIC_INT_L")
        if len(islands) == 2:
            isl_hi = max(islands, key=lambda isl: max(p[2] for p in isl))
            wp1 = [(17, 2212.0, 1524.0)]
            ok1 = route_between("PMIC_INT_L", isl_hi, wp1, step=4.0, w=3.55, debug=True) or route_between("PMIC_INT_L", isl_hi, wp1, step=3.0, w=3.55, debug=True)
            # Extend north to (2228, 1612) strictly above y=1520 so Phase 2 TMDS is 100% identical to task-8939!
            wp2 = [(17, 2228.0, 1612.0)]
            ok2 = ok1 and (route_between("PMIC_INT_L", wp1, wp2, step=4.0, w=3.55, debug=True) or route_between("PMIC_INT_L", wp1, wp2, step=8.0, debug=True))
            print(f"  [PMIC_INT_L      ] BGA-EAST-ESC -> (2212,1524)->(2228,1612) ok={ok1},{ok2} ({time.time()-tn:.1f}s)", flush=True)
    if "UART2_RX" in open_nets_set:
        tn = time.time()
        islands = get_net_islands("UART2_RX")
        if len(islands) == 2:
            isl_hi = max(islands, key=lambda isl: max(p[2] for p in isl))
            wp1 = [(17, 2180.0, 1456.0)]
            ok1 = route_between("UART2_RX", isl_hi, wp1, step=4.0, w=3.55, debug=True) or route_between("UART2_RX", isl_hi, wp1, step=3.0, w=3.55, debug=True)
            print(f"  [UART2_RX        ] BGA-EAST-ESC -> (2180,1456) ok={ok1} ({time.time()-tn:.1f}s)", flush=True)

    # === Phase 2: All 7 Open TMDS Nets over 100% UNOBSTRUCTED L17 Superhighway -> L2 East Trunks! ===
    print("=== Phase 2: All 7 Open TMDS Nets (Non-Crossing Order -> L2 East Trunks) ===", flush=True)
    tmds_order = [n for n in ("HDMI_TX_CLKN", "HDMI_TX_D0P", "HDMI_TX_D1N", "HDMI_TX_D2P", "HDMI_TX_D0N", "HDMI_TX_CLKP", "HDMI_TX_D1P") if n in open_nets_set]
    next_trunk_x = 2900
    def route_with_l2_trunk(net: str) -> bool:
        nonlocal next_trunk_x
        tn = time.time()
        islands = get_net_islands(net)
        if len(islands) < 2:
            print(f"  [{net:16s}] already connected! (islands={len(islands)})", flush=True)
            return True
        while len(islands) > 2:
            best_pair = None; best_d = 1e18
            for i in range(len(islands)):
                for j in range(i + 1, len(islands)):
                    d = min(math.hypot(pa[1]-pb[1], pa[2]-pb[2]) for pa in islands[i][:20] for pb in islands[j][:20])
                    if d < best_d: best_d = d; best_pair = (i, j)
            i, j = best_pair
            if not (route_between(net, islands[i], islands[j], step=4.0, debug=True) or route_between(net, islands[i], islands[j], step=8.0, debug=True)):
                break
            islands = get_net_islands(net)
        if len(islands) < 2:
            print(f"  [{net:16s}] -> CONNECTED! ({time.time()-tn:.1f}s)", flush=True)
            return True
        isl_n = max(islands, key=lambda isl: max(p[2] for p in isl))
        isl_s = min(islands, key=lambda isl: min(p[2] for p in isl))

        for bx_try in range(next_trunk_x, 3560, 8):
            yt_ok = next((yt for yt in (2880.0, 2896.0, 2912.0, 2864.0, 2928.0) if via_clear(bx_try, yt, net)), None)
            yb_ok = next((yb for yb in (1680.0, 1700.0, 1720.0, 1740.0, 1760.0, 1780.0, 1800.0, 1660.0, 1640.0) if via_clear(bx_try, yb, net)), None)
            if yt_ok is not None and yb_ok is not None and seg_clear(2, bx_try, yb_ok, bx_try, yt_ok, net, W_HWY):
                next_trunk_x = bx_try + 14
                add_track(net, 2, bx_try, yb_ok, bx_try, yt_ok, W_HWY)
                add_via(net, bx_try, yt_ok)
                add_via(net, bx_try, yb_ok)
                trunk_node = [(16, bx_try, yt_ok), (2, bx_try, yt_ok), (17, bx_try, yt_ok), (1, bx_try, yt_ok)]
                trunk_bot = [(2, bx_try, yb_ok), (16, bx_try, yb_ok), (1, bx_try, yb_ok)]
                ok_n = route_between(net, isl_n, trunk_node, step=8.0, debug=True) or route_between(net, isl_n, trunk_node, step=4.0, debug=True)
                ok_s = ok_n and (
                    route_between(net, isl_s, trunk_bot, step=4.0, w=3.55, debug=True)
                    or route_between(net, isl_s, trunk_bot, step=8.0, debug=True)
                    or route_between(net, isl_s, trunk_bot, step=3.0, w=3.55, debug=True)
                )
                if ok_n and ok_s:
                    print(f"  [{net:16s}] TRUNK x={bx_try} (y={yb_ok:.0f}..{yt_ok:.0f}) -> CONNECTED! ({time.time()-tn:.1f}s)", flush=True)
                    return True
                else:
                    print(f"  [{net:16s}] TRUNK x={bx_try} partial ok_n={ok_n} ok_s={ok_s} ({time.time()-tn:.1f}s)", flush=True)
                    diag_island_reach(net, isl_s)
                    failed.append(net)
                    return False
        print(f"  [{net:16s}] no clean L2 trunk found!", flush=True)
        failed.append(net)
        return False

    for net in tmds_order:
        route_with_l2_trunk(net)

    # === Phase 2.5: Now finish PMIC_INT_L & UART2_RX from their safe east-flank stubs down to their south vias! ===
    print("=== Phase 2.5: Finish PMIC_INT_L & UART2_RX ===", flush=True)
    for net in ("PMIC_INT_L", "UART2_RX"):
        if net in open_nets_set:
            solve_general_net(net, steps=(8.0, 4.0, 3.0))

    # === Phase 3: Long-haul DDC/CEC nets via L2 East Trunks, then remaining short/power nets ===
    print("=== Phase 3: Remaining Low-Speed & Power Nets ===", flush=True)
    for net in ("HDMITX_SCL", "HDMITX_SDA"):
        if net in open_nets_set:
            route_with_l2_trunk(net)
    done_set = {"GND", "PMIC_INT_L", "UART2_RX", "HDMITX_SCL", "HDMITX_SDA"} | set(tmds_order)
    rem_nets = [n for n in sorted(open_nets_set) if n not in done_set]
    for net in rem_nets:
        solve_general_net(net, steps=(4.0, 8.0, 3.0))

    print(f"\nSolved: del={len(del_track_ids)} tracks, +{len(new_tracks)} tracks, +{len(new_vias)} vias | failed={failed} ({time.time()-t0:.1f}s)", flush=True)
    if failed:
        print("Aborting live apply since failed != []!", flush=True)
        return 1

    # Apply deletions first, then new tracks & vias!
    if del_track_ids:
        js_del = f"await eda.pcb_PrimitiveLine.delete({json.dumps(del_track_ids)}); return {{ deleted: {len(del_track_ids)} }};"
        dres = invoke_js_body(SESSION, js_del, timeout_ms=90000)["parsed"]["value"]
        print(f"Deleted {dres['deleted']} fence tracks on live PCB.", flush=True)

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
    print(f"Applied +{t_ok} tracks & +{v_ok} vias!", flush=True)

    js_drc = r"""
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
    print("FINAL LIVE STRICT DRC:", json.dumps(drc, ensure_ascii=False, indent=2), flush=True)
    return 0 if drc.get("drcPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
