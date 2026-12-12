#!/usr/bin/env python3
"""Phase 2C (v7): PathFinder Negotiated-Congestion 6-Layer JLC06161H-3313 BGA Router for RK3566-Card-Computer.

Architecture:
  - JLCPCB 6L Free Prototype: 3.5/3.5mil trace/space, 0.15/0.25mm (5.9/10.0mil) VIP, GRID=8.0mil.
  - Level 1A: Inner-core BGA GND & L17 5-zone power VIPs (NEVER blocks U1 0.40mm Ring-1/2!).
  - Level 1B: Local L1 same-net BGA power clustering (merges VDD_CPU/LOGIC/GPU/NPU/VCC0V6_DDR/U_CPU_BUCK GND).
  - Level 1A.5: Pre-emit VIPs on EVERY inner-core BGA signal ball BEFORE Level 1C -> prevents sibling tracks
                from stepping on future VIP sites -> 0 BGA fanout misses!
  - Level 1C: Rockchip-spec Ring-1/2 L1 depopulated-gate fanout + 2.5mil fine-grid local BGA escape A* + 6-cell runways.
  - Level 1D: Clean perpendicular QFN pin fanout (U_PMIC, U_PHY, U_UART) with 4-cell runways.
  - Level 2: TRUE PathFinder Targeted Rip-Up & Reroute with History Congestion across L1(V)/L16(H)/L2(V)!
             Instead of throwing away 165 routed nets, rips up ONLY the 1-2 dynamic highway nets blocking a
             failed connection, bumps congestion history, and re-routes until failed == 0!
  - Level 3: Multi-stage GND stitcher (VIP -> BGA L1 bridge -> straight via -> 2.5mil local A* to ANY GND via/pad!).
"""
from __future__ import annotations

import heapq
import json
import math
import sys
import time
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router

SESSION = "50dc02e9-03f1-48bf-9a16-dd7c7210f101"
PROJ_DIR = Path(__file__).resolve().parents[2]
REP_DIR = PROJ_DIR / "hardware" / "reports"

BOARD_W = 3858.0
BOARD_H = 3386.0

SIG_LAYERS = (1, 16, 2)
L_TOP, L_IN2, L_BOT = 0, 1, 2

L17_ZONES: List[Tuple[str, float, float, float, float]] = [
    ("VCC_DDR",    1250.0, 2260.0, 2020.0, 2860.0),
    ("VCC0V6_DDR",  820.0, 2140.0, 1210.0, 2860.0),
    ("VCC3V3_SYS",  820.0,  440.0, 2460.0, 1120.0),
    ("VCC_3V3",      80.0,  960.0, 1440.0, 2080.0),
    ("VCC_3V3",    2180.0, 2140.0, 2900.0, 2860.0),
    ("VBUS_5V",    2760.0,  820.0, 3680.0, 2340.0),
]

BGA_VIP_DES = {"U1", "U_DRAM", "U_EMMC", "U_CPU_BUCK"}
QFN_FANOUT_DES = {"U_PMIC", "U_PHY", "U_UART", "USB_PWR1", "USB_DBG1"}

VIA_DRILL = 5.9
VIA_OD = 10.0
VIA_R = VIA_OD * 0.5   # 5.0 mil
GRID = 8.0             # 8.0 mil highway grid
BGA_W = 3.6            # 3.6 mil BGA escape trace (> 3.5mil!)
SIG_W = 3.8            # 3.8 mil highway signal trace (> 3.5mil!)
PWR_W = 4.4            # 4.4 mil power trace (4.4/2 + 3.8/2 + 3.65 = 7.75 < 8.0mil!)
MIN_CLR = 3.65         # >= 3.65 mil (> 3.5mil JLCPCB 6L DRC!)


def in_l17_zone(net: str, x: float, y: float, inset: float = 22.0) -> Optional[int]:
    for idx, (zn, x0, y0, x1, y1) in enumerate(L17_ZONES):
        if zn == net and (x0 + inset <= x <= x1 - inset) and (y0 + inset <= y <= y1 - inset):
            return idx
    return None


def is_power_net(net: str) -> bool:
    u = net.upper()
    return u in {
        "VBUS_5V", "DBG_VBUS", "VCC3V3_SYS", "VCC0V6_DDR",
        "VDD_LOGIC", "VDD_GPU", "VCC_DDR", "VDD_NPU", "VDD_CPU", "VCC_1V8",
        "VDDA0V9_IMAGE", "VDDA_0V9", "VDDA0V9_PMU",
        "VCCIO_ACODEC", "VCCIO_SD", "VCC3V3_PMU",
        "VCCA_1V8", "VCCA1V8_PMU", "VCCA1V8_IMAGE",
        "VCC_3V3", "VCC3V3_SD", "PHY_1V05", "CH343_V3",
        "SW_3V3", "LX_0V6", "CPU_LX", "PM_SW1", "PM_SW2", "PM_SW3", "PM_SW4", "PM_SW5", "PHY_LX",
    }


def route_6layer_bga(pads_raw: List[Dict[str, Any]], comps_raw: List[Dict[str, Any]]) -> Dict[str, Any]:
    t_start = time.time()
    nx = int(math.ceil(BOARD_W / GRID)) + 1
    ny = int(math.ceil(BOARD_H / GRID)) + 1

    enriched: List[Dict[str, Any]] = []
    nets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    comp_bbox: Dict[str, Tuple[float, float, float, float]] = {}
    for c in comps_raw:
        if c.get("bbox"):
            comp_bbox[c["des"]] = tuple(c["bbox"])  # type: ignore[assignment]

    for idx, p in enumerate(pads_raw):
        hw, hh = pcb_router.pad_half_extents(p.get("size"), p.get("rot", 0.0))
        lay_id = int(p.get("layer", 1))
        is_tht = (lay_id == 12)
        lays = {L_TOP, L_IN2, L_BOT} if is_tht else ({L_BOT} if lay_id == 2 else {L_TOP})
        item = {
            "idx": idx,
            "des": str(p["des"]),
            "num": str(p["num"]),
            "net": str(p.get("net") or ""),
            "x": float(p["x"]),
            "y": float(p["y"]),
            "hw": hw,
            "hh": hh,
            "is_tht": is_tht,
            "layers": lays,
        }
        enriched.append(item)
        if item["net"]:
            nets[item["net"]].append(item)

    # 4 corner M3 mounting holes as hard keepout obstacles across all layers
    for mref, mx, my in (("MH1", 150.0, 150.0), ("MH2", BOARD_W - 150.0, 150.0), ("MH3", 150.0, BOARD_H - 150.0), ("MH4", BOARD_W - 150.0, BOARD_H - 150.0)):
        enriched.append({"idx": len(enriched), "des": "", "num": mref, "net": "__MH__", "x": mx, "y": my, "hw": 115.0, "hh": 115.0, "is_tht": True, "layers": {L_TOP, L_IN2, L_BOT}})

    # Static pad maps & buckets
    pad_owners: List[List[List[Set[str]]]] = [[[set() for _ in range(ny)] for _ in range(nx)] for _ in range(3)]
    pad_via_owners: List[List[Set[str]]] = [[set() for _ in range(ny)] for _ in range(nx)]
    tht_block: List[List[bool]] = [[False] * ny for _ in range(nx)]
    pad_buckets: Dict[Tuple[int, int], List[Dict[str, Any]]] = defaultdict(list)

    for p in enriched:
        owner = p["net"] if p["net"] else f"__NC_{p['idx']}__"
        bx0_p = int((p["x"] - p["hw"] - 25.0) // 50.0)
        bx1_p = int((p["x"] + p["hw"] + 25.0) // 50.0)
        by0_p = int((p["y"] - p["hh"] - 25.0) // 50.0)
        by1_p = int((p["y"] + p["hh"] + 25.0) // 50.0)
        for bx in range(bx0_p, bx1_p + 1):
            for by in range(by0_p, by1_p + 1):
                pad_buckets[(bx, by)].append(p)

        pad_m = 6.0 if not p["is_tht"] else 10.5
        gx0 = max(0, int(math.floor((p["x"] - p["hw"] - pad_m) / GRID)))
        gx1 = min(nx - 1, int(math.ceil((p["x"] + p["hw"] + pad_m) / GRID)))
        gy0 = max(0, int(math.floor((p["y"] - p["hh"] - pad_m) / GRID)))
        gy1 = min(ny - 1, int(math.ceil((p["y"] + p["hh"] + pad_m) / GRID)))
        for lay in p["layers"]:
            for gx in range(gx0, gx1 + 1):
                for gy in range(gy0, gy1 + 1):
                    dx_r = max(abs(gx * GRID - p["x"]) - p["hw"], 0.0)
                    dy_r = max(abs(gy * GRID - p["y"]) - p["hh"], 0.0)
                    if math.hypot(dx_r, dy_r) <= pad_m:
                        pad_owners[lay][gx][gy].add(owner)

        pvm = (VIA_R + MIN_CLR + 0.3) if not p["is_tht"] else 15.0
        pvx0 = max(0, int(math.floor((p["x"] - p["hw"] - pvm) / GRID)))
        pvx1 = min(nx - 1, int(math.ceil((p["x"] + p["hw"] + pvm) / GRID)))
        pvy0 = max(0, int(math.floor((p["y"] - p["hh"] - pvm) / GRID)))
        pvy1 = min(ny - 1, int(math.ceil((p["y"] + p["hh"] + pvm) / GRID)))
        for gx in range(pvx0, pvx1 + 1):
            for gy in range(pvy0, pvy1 + 1):
                dx_r = max(abs(gx * GRID - p["x"]) - p["hw"], 0.0)
                dy_r = max(abs(gy * GRID - p["y"]) - p["hh"], 0.0)
                if math.hypot(dx_r, dy_r) <= pvm:
                    pad_via_owners[gx][gy].add(owner)
                    if p["is_tht"]:
                        tht_block[gx][gy] = True

    # =========================================================================
    # SEPARATED STATIC (Level-1) vs DYNAMIC RIPPABLE (Level-2) STATE!
    # =========================================================================
    static_halo: List[List[List[Set[str]]]] = [[[set() for _ in range(ny)] for _ in range(nx)] for _ in range(3)]
    static_via_near: List[List[Set[str]]] = [[set() for _ in range(ny)] for _ in range(nx)]
    static_via_any: List[List[bool]] = [[False] * ny for _ in range(nx)]
    static_tracks: List[Dict[str, Any]] = []
    static_vias: List[Dict[str, Any]] = []

    dyn_halo: List[List[List[Dict[str, int]]]] = [[[{} for _ in range(ny)] for _ in range(nx)] for _ in range(3)]
    dyn_via_near: List[List[Dict[str, int]]] = [[{} for _ in range(ny)] for _ in range(nx)]
    dyn_via_any: List[List[Dict[str, int]]] = [[{} for _ in range(ny)] for _ in range(nx)]
    dyn_track_owner: List[List[List[Dict[str, int]]]] = [[[{} for _ in range(ny)] for _ in range(nx)] for _ in range(3)]
    history_cost: List[List[List[int]]] = [[[0] * ny for _ in range(nx)] for _ in range(3)]

    hw_tracks: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    hw_vias: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    hw_halo_cells: Dict[str, List[Tuple[int, int, int]]] = defaultdict(list)
    hw_vnear_cells: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
    hw_vany_cells: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
    hw_town_cells: Dict[str, List[Tuple[int, int, int]]] = defaultdict(list)
    hw_tb_recs: Dict[str, List[Tuple[Tuple[int, int], Tuple[str, int, float, float, float, float, float]]]] = defaultdict(list)
    hw_vb_recs: Dict[str, List[Tuple[Tuple[int, int], Tuple[str, float, float]]]] = defaultdict(list)

    reserved_owner: Dict[Tuple[int, int, int], str] = {}
    reserved_by_net: Dict[str, List[Tuple[int, int, int]]] = defaultdict(list)

    via_buckets: Dict[Tuple[int, int], List[Tuple[str, float, float]]] = defaultdict(list)
    track_buckets: Dict[Tuple[int, int], List[Tuple[str, int, float, float, float, float, float]]] = defaultdict(list)

    def _inc(d: Dict[str, int], k: str) -> None:
        d[k] = d.get(k, 0) + 1

    def _dec(d: Dict[str, int], k: str) -> None:
        v = d.get(k, 0)
        if v <= 1:
            d.pop(k, None)
        else:
            d[k] = v - 1

    def reserve_runway(lay: int, gx: int, gy: int, idx_dx: int, idx_dy: int, net: str, steps: int = 6) -> None:
        for k in range(steps):
            cell = (lay, gx + k * idx_dx, gy + k * idx_dy)
            if cell not in reserved_owner:
                reserved_owner[cell] = net
                reserved_by_net[net].append(cell)

    def release_net_runways(net: str) -> None:
        for cell in reserved_by_net.pop(net, ()):
            if reserved_owner.get(cell) == net:
                del reserved_owner[cell]

    def seg_hits_foreign_reserve(lay: int, x1: float, y1: float, x2: float, y2: float, net: str, w: float) -> bool:
        halo_r = w * 0.5 + PWR_W * 0.5 + MIN_CLR + 0.12
        gx0 = max(0, int(math.floor((min(x1, x2) - halo_r) / GRID)))
        gx1 = min(nx - 1, int(math.ceil((max(x1, x2) + halo_r) / GRID)))
        gy0 = max(0, int(math.floor((min(y1, y2) - halo_r) / GRID)))
        gy1 = min(ny - 1, int(math.ceil((max(y1, y2) + halo_r) / GRID)))
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                ro = reserved_owner.get((lay, gx, gy))
                if ro is not None and ro != net:
                    if pcb_router._point_to_seg_dist(gx * GRID, gy * GRID, x1, y1, x2, y2) <= halo_r:
                        return True
        return False

    def emit_via(net: str, vx: float, vy: float, dynamic: bool = False) -> None:
        rx, ry = round(vx, 2), round(vy, 2)
        vdict = {"net": net, "x": rx, "y": ry, "hole": VIA_DRILL, "diameter": VIA_OD}
        bkey = (int(rx // 50.0), int(ry // 50.0))
        vrec = (net, rx, ry)
        via_buckets[bkey].append(vrec)
        if dynamic:
            hw_vias[net].append(vdict)
            hw_vb_recs[net].append((bkey, vrec))
        else:
            static_vias.append(vdict)

        req_r = math.hypot(VIA_R + PWR_W * 0.5 + MIN_CLR + 0.15, GRID * 0.5)
        vv_r = VIA_OD + MIN_CLR + 0.25
        max_r = max(req_r, vv_r)
        gx0 = max(0, int(math.floor((rx - max_r) / GRID)))
        gx1 = min(nx - 1, int(math.ceil((rx + max_r) / GRID)))
        gy0 = max(0, int(math.floor((ry - max_r) / GRID)))
        gy1 = min(ny - 1, int(math.ceil((ry + max_r) / GRID)))
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                dm = math.hypot(gx * GRID - rx, gy * GRID - ry)
                if dm <= req_r:
                    if dynamic:
                        for lay in (L_TOP, L_IN2, L_BOT):
                            _inc(dyn_halo[lay][gx][gy], net)
                            hw_halo_cells[net].append((lay, gx, gy))
                    else:
                        for lay in (L_TOP, L_IN2, L_BOT):
                            static_halo[lay][gx][gy].add(net)
                if dm <= vv_r:
                    if dynamic:
                        _inc(dyn_via_any[gx][gy], net)
                        hw_vany_cells[net].append((gx, gy))
                    else:
                        static_via_any[gx][gy] = True

    def emit_seg(net: str, lay: int, x1: float, y1: float, x2: float, y2: float, w: float, dynamic: bool = False) -> None:
        if math.hypot(x2 - x1, y2 - y1) < 0.1:
            return
        rx1, ry1, rx2, ry2 = round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)
        tdict = {"net": net, "layer": SIG_LAYERS[lay], "x1": rx1, "y1": ry1, "x2": rx2, "y2": ry2, "width": w}
        bx0, bx1 = int(min(rx1, rx2) // 50.0), int(max(rx1, rx2) // 50.0)
        by0, by1 = int(min(ry1, ry2) // 50.0), int(max(ry1, ry2) // 50.0)
        trec = (net, lay, rx1, ry1, rx2, ry2, w)
        if dynamic:
            hw_tracks[net].append(tdict)
            for bx in range(bx0, bx1 + 1):
                for by in range(by0, by1 + 1):
                    track_buckets[(bx, by)].append(trec)
                    hw_tb_recs[net].append(((bx, by), trec))
        else:
            static_tracks.append(tdict)
            for bx in range(bx0, bx1 + 1):
                for by in range(by0, by1 + 1):
                    track_buckets[(bx, by)].append(trec)

        halo_r = w * 0.5 + (SIG_W if w > SIG_W else PWR_W) * 0.5 + MIN_CLR + 0.12
        tv_r = VIA_R + w * 0.5 + MIN_CLR + 0.22
        max_r = max(halo_r, tv_r)
        gx0 = max(0, int(math.floor((min(rx1, rx2) - max_r) / GRID)))
        gx1 = min(nx - 1, int(math.ceil((max(rx1, rx2) + max_r) / GRID)))
        gy0 = max(0, int(math.floor((min(ry1, ry2) - max_r) / GRID)))
        gy1 = min(ny - 1, int(math.ceil((max(ry1, ry2) + max_r) / GRID)))
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                d = pcb_router._point_to_seg_dist(gx * GRID, gy * GRID, rx1, ry1, rx2, ry2)
                if d <= halo_r:
                    if dynamic:
                        _inc(dyn_halo[lay][gx][gy], net)
                        hw_halo_cells[net].append((lay, gx, gy))
                    else:
                        static_halo[lay][gx][gy].add(net)
                if d <= tv_r:
                    if dynamic:
                        _inc(dyn_via_near[gx][gy], net)
                        hw_vnear_cells[net].append((gx, gy))
                    else:
                        static_via_near[gx][gy].add(net)
                if d <= GRID * 0.52 and dynamic:
                    _inc(dyn_track_owner[lay][gx][gy], net)
                    hw_town_cells[net].append((lay, gx, gy))

    def rip_up_net(net: str) -> None:
        """O(len(net)) exact removal of a dynamic highway net from all grid maps & spatial buckets!"""
        for lay, gx, gy in hw_halo_cells.pop(net, ()):
            _dec(dyn_halo[lay][gx][gy], net)
        for gx, gy in hw_vnear_cells.pop(net, ()):
            _dec(dyn_via_near[gx][gy], net)
        for gx, gy in hw_vany_cells.pop(net, ()):
            _dec(dyn_via_any[gx][gy], net)
        for lay, gx, gy in hw_town_cells.pop(net, ()):
            _dec(dyn_track_owner[lay][gx][gy], net)
        for bkey, trec in hw_tb_recs.pop(net, ()):
            lst = track_buckets.get(bkey)
            if lst:
                try:
                    lst.remove(trec)
                except ValueError:
                    pass
        for bkey, vrec in hw_vb_recs.pop(net, ()):
            lst = via_buckets.get(bkey)
            if lst:
                try:
                    lst.remove(vrec)
                except ValueError:
                    pass
        hw_tracks.pop(net, None)
        hw_vias.pop(net, None)

    def cell_static_ok(lay: int, gx: int, gy: int, net: str, check_res: bool = True) -> bool:
        if gx < 4 or gx >= nx - 4 or gy < 4 or gy >= ny - 4:
            return False
        if check_res:
            ro = reserved_owner.get((lay, gx, gy))
            if ro is not None and ro != net:
                return False
        po = pad_owners[lay][gx][gy]
        if po and any(o != net for o in po):
            return False
        sh = static_halo[lay][gx][gy]
        if sh and any(o != net for o in sh):
            return False
        return True

    def cell_ok(lay: int, gx: int, gy: int, net: str, check_res: bool = True) -> bool:
        if not cell_static_ok(lay, gx, gy, net, check_res=check_res):
            return False
        dh = dyn_halo[lay][gx][gy]
        if dh and (len(dh) > 1 or net not in dh):
            return False
        return True

    def via_static_ok(gx: int, gy: int, net: str) -> bool:
        if gx < 5 or gx >= nx - 5 or gy < 5 or gy >= ny - 5:
            return False
        if tht_block[gx][gy] or static_via_any[gx][gy]:
            return False
        pvo = pad_via_owners[gx][gy]
        if pvo and any(o != net for o in pvo):
            return False
        svn = static_via_near[gx][gy]
        if svn and any(o != net for o in svn):
            return False
        return True

    def via_cell_ok_fast(gx: int, gy: int, net: str) -> bool:
        if not via_static_ok(gx, gy, net):
            return False
        if dyn_via_any[gx][gy]:
            return False
        dvn = dyn_via_near[gx][gy]
        if dvn and (len(dvn) > 1 or net not in dvn):
            return False
        return True

    def via_ok_exact(vx: float, vy: float, net: str, allow_own_pad: bool = False) -> bool:
        if vx < 36.0 or vx > BOARD_W - 36.0 or vy < 36.0 or vy > BOARD_H - 36.0:
            return False
        gx, gy = int(round(vx / GRID)), int(round(vy / GRID))
        if not (3 <= gx < nx - 3 and 3 <= gy < ny - 3) or tht_block[gx][gy]:
            return False
        bx, by = int(vx // 50.0), int(vy // 50.0)
        for dbx in (-1, 0, 1):
            for dby in (-1, 0, 1):
                for (vn, ovx, ovy) in via_buckets.get((bx + dbx, by + dby), ()):
                    req = (VIA_OD + MIN_CLR + 0.15) if vn != net else (VIA_OD + 0.8)
                    if math.hypot(vx - ovx, vy - ovy) < req:
                        return False
                for (tn, _tlay, tx1, ty1, tx2, ty2, tw) in track_buckets.get((bx + dbx, by + dby), ()):
                    if tn == net:
                        continue
                    if pcb_router._point_to_seg_dist(vx, vy, tx1, ty1, tx2, ty2) < VIA_R + tw * 0.5 + MIN_CLR + 0.15:
                        return False
                for fp in pad_buckets.get((bx + dbx, by + dby), ()):
                    if fp["net"] == net and (allow_own_pad or not fp["is_tht"]):
                        continue
                    req_p = VIA_R + (MIN_CLR + 0.15 if not fp["is_tht"] else 10.0)
                    if pcb_router.seg_dist_to_rect(vx, vy, vx, vy, fp["x"], fp["y"], fp["hw"], fp["hh"]) < req_p:
                        return False
        return True

    def seg_clear_exact(lay: int, x1: float, y1: float, x2: float, y2: float, net: str, w: float) -> bool:
        req_p = w * 0.5 + MIN_CLR + 0.08
        req_v = VIA_R + w * 0.5 + MIN_CLR + 0.08
        bx0, bx1 = int((min(x1, x2) - 25.0) // 50.0), int((max(x1, x2) + 25.0) // 50.0)
        by0, by1 = int((min(y1, y2) - 25.0) // 50.0), int((max(y1, y2) + 25.0) // 50.0)
        for bx in range(bx0, bx1 + 1):
            for by in range(by0, by1 + 1):
                for fp in pad_buckets.get((bx, by), ()):
                    if lay not in fp["layers"] or fp["net"] == net:
                        continue
                    if pcb_router.seg_dist_to_rect(x1, y1, x2, y2, fp["x"], fp["y"], fp["hw"], fp["hh"]) < (req_p if not fp["is_tht"] else w * 0.5 + 9.0):
                        return False
                for (vn, ovx, ovy) in via_buckets.get((bx, by), ()):
                    if vn == net:
                        continue
                    if pcb_router._point_to_seg_dist(ovx, ovy, x1, y1, x2, y2) < req_v:
                        return False
                for (tn, tlay, tx1, ty1, tx2, ty2, tw) in track_buckets.get((bx, by), ()):
                    if tlay != lay or tn == net:
                        continue
                    if pcb_router._seg_to_seg_dist(x1, y1, x2, y2, tx1, ty1, tx2, ty2) < (w + tw) * 0.5 + MIN_CLR + 0.08:
                        return False
        return True

    # =========================================================================
    # LEVEL 1A: Inner-Core BGA GND, QFN-EP GND & L17 Power Zone VIPs!
    # =========================================================================
    gnd_stitched_idxs: Set[int] = set()
    l17_stitched_idxs: Set[int] = set()
    l17_zone_nodes: Dict[int, List[Tuple[int, int, int]]] = defaultdict(list)

    u1_bx0, u1_by0, u1_bx1, u1_by1 = comp_bbox["U1"]
    ud_bx0, ud_by0, ud_bx1, ud_by1 = comp_bbox["U_DRAM"]
    for p in enriched:
        if not p["net"] or p["net"] == "__MH__":
            continue
        is_u1_outer2 = (
            p["des"] == "U1" and
            min(p["x"] - u1_bx0, u1_bx1 - p["x"], p["y"] - u1_by0, u1_by1 - p["y"]) < 28.0
        )
        is_inner_bga_vip = (p["des"] in {"U1", "U_DRAM", "U_EMMC"} and not is_u1_outer2) or (p["des"] in QFN_FANOUT_DES and p["hw"] >= 25.0)
        if p["net"] == "GND":
            if p["is_tht"]:
                gnd_stitched_idxs.add(p["idx"])
            elif is_inner_bga_vip and via_ok_exact(p["x"], p["y"], "GND", allow_own_pad=True):
                emit_via("GND", p["x"], p["y"])
                gnd_stitched_idxs.add(p["idx"])
        else:
            zidx = in_l17_zone(p["net"], p["x"], p["y"], inset=22.0)
            if zidx is not None:
                if p["is_tht"]:
                    l17_stitched_idxs.add(p["idx"])
                    l17_zone_nodes[zidx].append((L_IN2, int(round(p["x"] / GRID)), int(round(p["y"] / GRID))))
                elif is_inner_bga_vip and via_ok_exact(p["x"], p["y"], p["net"], allow_own_pad=True):
                    emit_via(p["net"], p["x"], p["y"])
                    l17_stitched_idxs.add(p["idx"])
                    l17_zone_nodes[zidx].append((L_IN2, int(round(p["x"] / GRID)), int(round(p["y"] / GRID))))

    # =========================================================================
    # LEVEL 1B: Same-Net Local BGA Ball Clustering on L1
    # =========================================================================
    merged_bga_idxs: Set[int] = set()
    cluster_members: Dict[int, List[Dict[str, Any]]] = {}
    for bdes in BGA_VIP_DES:
        by_n: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for p in enriched:
            if p["des"] == bdes and p["net"] and p["idx"] not in l17_stitched_idxs and p["idx"] not in gnd_stitched_idxs:
                if p["net"] == "GND" and bdes != "U_CPU_BUCK":
                    continue
                by_n[p["net"]].append(p)
        bx0, by0, bx1, by1 = comp_bbox[bdes]
        for n_b, b_pads in by_n.items():
            if len(b_pads) < 2:
                continue
            b_pads.sort(key=lambda it: (it["x"], it["y"]))
            uf = {p["idx"]: p["idx"] for p in b_pads}
            def find_uf(k: int) -> int:
                while uf[k] != k:
                    uf[k] = uf[uf[k]]; k = uf[k]
                return k
            edges = []
            for i in range(len(b_pads)):
                for j in range(i + 1, len(b_pads)):
                    d = math.hypot(b_pads[i]["x"] - b_pads[j]["x"], b_pads[i]["y"] - b_pads[j]["y"])
                    if d <= 42.0:
                        edges.append((d, b_pads[i], b_pads[j]))
            edges.sort(key=lambda e: e[0])
            for _d, pa, pb in edges:
                ra, rb = find_uf(pa["idx"]), find_uf(pb["idx"])
                if ra == rb:
                    continue
                if seg_clear_exact(L_TOP, pa["x"], pa["y"], pb["x"], pb["y"], n_b, BGA_W):
                    emit_seg(n_b, L_TOP, pa["x"], pa["y"], pb["x"], pb["y"], BGA_W)
                    uf[rb] = ra
            clusters: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
            for p in b_pads:
                clusters[find_uf(p["idx"])].append(p)
            for c_pads in clusters.values():
                if len(c_pads) > 1:
                    c_pads.sort(key=lambda it: min(it["x"] - bx0, bx1 - it["x"], it["y"] - by0, by1 - it["y"]))
                    cluster_members[c_pads[0]["idx"]] = list(c_pads)
                    for extra_p in c_pads[1:]:
                        merged_bga_idxs.add(extra_p["idx"])
                        if n_b == "GND":
                            gnd_stitched_idxs.add(extra_p["idx"])

    # =========================================================================
    # LEVEL 1A.5: Pre-Emit VIPs on ALL Inner-Core BGA Signal Balls BEFORE Level 1C!
    # Prevents ANY earlier L16/L2 escape trace from stepping on a sibling's future VIP site!
    # =========================================================================
    pre_viad_idxs: Set[int] = set()
    for p in enriched:
        if not p["net"] or p["net"] == "GND" or p["idx"] in l17_stitched_idxs or p["idx"] in merged_bga_idxs:
            continue
        if p["des"] == "U1":
            d_e = min(p["x"] - u1_bx0, u1_bx1 - p["x"], p["y"] - u1_by0, u1_by1 - p["y"])
            if d_e >= 28.0 and via_ok_exact(p["x"], p["y"], p["net"], allow_own_pad=True):
                emit_via(p["net"], p["x"], p["y"])
                pre_viad_idxs.add(p["idx"])
        elif p["des"] == "U_DRAM":
            d_e = min(p["x"] - ud_bx0, ud_bx1 - p["x"], p["y"] - ud_by0, ud_by1 - p["y"])
            if d_e >= 38.0 and via_ok_exact(p["x"], p["y"], p["net"], allow_own_pad=True):
                emit_via(p["net"], p["x"], p["y"])
                pre_viad_idxs.add(p["idx"])

    # =========================================================================
    # LEVEL 1C: Rockchip-Spec 2-Stage BGA Escape Fanout WITH Runway Protection!
    # =========================================================================
    bga_escape_map: Dict[int, Tuple[int, int, int]] = {}
    bga_fanout_failed = 0
    bga_astar_rescued = 0
    bga_missed_list: List[str] = []

    def simplify_pts(pts: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
        if len(pts) <= 2:
            return pts
        out = [pts[0]]
        for pt in pts[1:]:
            if math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) < 0.05:
                continue
            if len(out) >= 2:
                ax, ay = out[-2]; bx, by = out[-1]; cx, cy = pt
                dx1, dy1 = bx - ax, by - ay
                dx2, dy2 = cx - bx, cy - by
                if abs(dx1 * dy2 - dy1 * dx2) < 1e-3 and (dx1 * dx2 + dy1 * dy2) > 0:
                    out[-1] = pt
                    continue
            out.append(pt)
        return out

    def local_bga_escape_astar(p: Dict[str, Any], lay: int, bx0: float, by0: float, bx1: float, by1: float, max_exp: int = 5000, pref_edge: Optional[str] = None) -> Optional[Tuple[int, int, int, int, List[Tuple[float, float]]]]:
        net = p["net"]
        step = 2.5
        sx = round(p["x"] / step) * step
        sy = round(p["y"] / step) * step
        if math.hypot(sx - p["x"], sy - p["y"]) > 0.05:
            if not seg_clear_exact(lay, p["x"], p["y"], sx, sy, net, BGA_W):
                sx, sy = p["x"], p["y"]
        min_x, max_x = bx0 - 144.0, bx1 + 144.0
        min_y, max_y = by0 - 144.0, by1 + 144.0
        out_x0, out_y0, out_x1, out_y1 = bx0 - 16.0, by0 - 16.0, bx1 + 16.0, by1 + 16.0

        def dist_to_outside(cx: float, cy: float) -> float:
            if cx < out_x0 or cx > out_x1 or cy < out_y0 or cy > out_y1:
                return 0.0
            if pref_edge == "E": return max(0.0, out_x1 - cx)
            if pref_edge == "W": return max(0.0, cx - out_x0)
            if pref_edge == "N": return max(0.0, out_y1 - cy)
            if pref_edge == "S": return max(0.0, cy - out_y0)
            return min(cx - out_x0, out_x1 - cx, cy - out_y0, out_y1 - cy)

        def key_pt(cx: float, cy: float) -> Tuple[int, int]:
            return (int(round(cx * 10)), int(round(cy * 10)))

        sk = key_pt(sx, sy)
        pq: List[Tuple[float, float, float, float]] = [(dist_to_outside(sx, sy) * 1.4, 0.0, sx, sy)]
        came: Dict[Tuple[int, int], Optional[Tuple[float, float]]] = {sk: None}
        g_sc: Dict[Tuple[int, int], float] = {sk: 0.0}
        exp = 0
        dirs8 = ((step, 0.0), (-step, 0.0), (0.0, step), (0.0, -step),
                 (step, step), (step, -step), (-step, step), (-step, -step))
        while pq and exp < max_exp:
            _, g, cx, cy = heapq.heappop(pq)
            ck = key_pt(cx, cy)
            if g > g_sc.get(ck, 1e9) + 1e-4:
                continue
            exp += 1
            if (cx < out_x0 or cx > out_x1 or cy < out_y0 or cy > out_y1):
                tgx, tgy = int(round(cx / GRID)), int(round(cy / GRID))
                tx, ty = tgx * GRID, tgy * GRID
                odx = 1 if cx > out_x1 else (-1 if cx < out_x0 else 0)
                ody = 1 if cy > out_y1 else (-1 if cy < out_y0 else 0)
                if odx != 0 and ody != 0:
                    if abs(cx - (bx0 + bx1) / 2) >= abs(cy - (by0 + by1) / 2): ody = 0
                    else: odx = 0
                if (math.hypot(tx - cx, ty - cy) <= 5.0
                    and cell_ok(lay, tgx, tgy, net, check_res=False)
                    and cell_ok(lay, tgx + odx, tgy + ody, net, check_res=False)):
                    if seg_clear_exact(lay, cx, cy, tx, ty, net, BGA_W):
                        pts = [(tx, ty)]
                        cur_pt: Optional[Tuple[float, float]] = (cx, cy)
                        while cur_pt is not None:
                            pts.append(cur_pt)
                            cur_pt = came[key_pt(cur_pt[0], cur_pt[1])]
                        pts.append((p["x"], p["y"]))
                        pts.reverse()
                        return (tgx, tgy, odx, ody, pts)
            for dx, dy in dirs8:
                nx_, ny_ = round(cx + dx, 2), round(cy + dy, 2)
                if nx_ < min_x or nx_ > max_x or ny_ < min_y or ny_ > max_y:
                    continue
                nk = key_pt(nx_, ny_)
                sc = step if (dx == 0.0 or dy == 0.0) else step * 1.4142
                ng = g + sc
                if ng >= g_sc.get(nk, 1e9) - 1e-4:
                    continue
                if not seg_clear_exact(lay, cx, cy, nx_, ny_, net, BGA_W):
                    continue
                g_sc[nk] = ng
                came[nk] = (cx, cy)
                heapq.heappush(pq, (ng + dist_to_outside(nx_, ny_) * 2.2, ng, nx_, ny_))
        return None

    for bdes in ("U1", "U_DRAM", "U_EMMC", "U_CPU_BUCK"):
        if bdes not in comp_bbox:
            continue
        bx0, by0, bx1, by1 = comp_bbox[bdes]
        b_pads = [
            p for p in enriched
            if p["des"] == bdes and p["net"] and p["net"] != "GND"
            and p["idx"] not in l17_stitched_idxs and p["idx"] not in merged_bga_idxs
        ]
        # Sort outer rings first; inside inner core, prioritize deep crowded nets (EMMC_RSTn, VCC_1V8) first so NC cavity stays open!
        b_pads.sort(key=lambda p: (
            0 if min(p["x"] - bx0, bx1 - p["x"], p["y"] - by0, by1 - p["y"]) < 28.0 else 1,
            0 if p["net"] in ("EMMC_RSTn", "VCC_1V8", "VDD_CPU", "EMMC_DS") else 1,
            int(min(p["x"] - bx0, bx1 - p["x"], p["y"] - by0, by1 - p["y"]) // 10.0),
            p["x"], p["y"]
        ))

        for p in b_pads:
            net = p["net"]
            px, py = p["x"], p["y"]
            d_edge = min(px - bx0, bx1 - px, py - by0, by1 - py)
            has_vip = (p["idx"] in pre_viad_idxs)
            dirs = [
                (by1 - py, "N", 0.0,  1.0, by1 + 20.0),
                (py - by0, "S", 0.0, -1.0, by0 - 20.0),
                (bx1 - px, "E", 1.0,  0.0, bx1 + 20.0),
                (px - bx0, "W",-1.0,  0.0, bx0 - 20.0),
            ]
            dirs.sort(key=lambda d: d[0])
            escaped = False

            if has_vip:
                layer_try = [L_IN2, L_BOT, L_TOP]
            elif bdes == "U1":
                layer_try = [L_TOP, L_IN2, L_BOT] if d_edge < 28.0 else [L_IN2, L_BOT]
            elif bdes == "U_DRAM":
                layer_try = [L_TOP, L_IN2, L_BOT] if d_edge < 38.0 else [L_IN2, L_BOT, L_TOP]
            else:
                layer_try = [L_TOP, L_IN2, L_BOT]

            lat_offsets = [0.0, 8.0, -8.0, 12.8, -12.8, 16.0, -16.0, 24.0, -24.0]
            ext_rings = [0.0, 16.0, 32.0, 48.0, 72.0]

            for lay in layer_try:
                if lay != L_TOP and not has_vip and not via_ok_exact(px, py, net, allow_own_pad=True):
                    continue
                for _dist_e, dname, dx, dy, edge_coord in dirs:
                    is_v = (dname in ("N", "S"))
                    idx_dx, idx_dy = int(round(dx)), int(round(dy))
                    for ext in ext_rings:
                        for lat in lat_offsets:
                            if is_v:
                                tx = round((px + lat) / GRID) * GRID
                                ty = round((edge_coord + dy * ext) / GRID) * GRID
                                ch_x = px + lat
                                step_y = py + dy * abs(lat)
                                pts = [(px, py)]
                                if abs(lat) > 0.2:
                                    pts.append((ch_x, step_y))
                                pts.append((ch_x, ty - dy * 4.0 if abs(tx - ch_x) > 0.2 else ty))
                                if abs(tx - ch_x) > 0.2:
                                    pts.append((tx, ty))
                            else:
                                tx = round((edge_coord + dx * ext) / GRID) * GRID
                                ty = round((py + lat) / GRID) * GRID
                                ch_y = py + lat
                                step_x = px + dx * abs(lat)
                                pts = [(px, py)]
                                if abs(lat) > 0.2:
                                    pts.append((step_x, ch_y))
                                pts.append((tx - dx * 4.0 if abs(ty - ch_y) > 0.2 else tx, ch_y))
                                if abs(ty - ch_y) > 0.2:
                                    pts.append((tx, ty))
                            tgx, tgy = int(round(tx / GRID)), int(round(ty / GRID))
                            if not (cell_ok(lay, tgx, tgy, net) and cell_ok(lay, tgx + idx_dx, tgy + idx_dy, net) and cell_ok(lay, tgx + 2 * idx_dx, tgy + 2 * idx_dy, net)):
                                continue
                            ok_all = True
                            for k in range(len(pts) - 1):
                                if (not seg_clear_exact(lay, pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], net, BGA_W)
                                    or seg_hits_foreign_reserve(lay, pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], net, BGA_W)):
                                    ok_all = False
                                    break
                            if ok_all:
                                if lay != L_TOP and not has_vip:
                                    emit_via(net, px, py)
                                for k in range(len(pts) - 1):
                                    emit_seg(net, lay, pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], BGA_W)
                                bga_escape_map[p["idx"]] = (lay, tgx, tgy)
                                reserve_runway(lay, tgx, tgy, idx_dx, idx_dy, net, steps=6)
                                escaped = True
                                break
                        if escaped:
                            break
                    if escaped:
                        break
                if escaped:
                    break

            if not escaped:
                # Try both primary pad and any L1-bridged sibling ball in the same power cluster, across directed edges!
                cand_balls = cluster_members.get(p["idx"], [p])
                for try_p in cand_balls:
                    tpx, tpy = try_p["x"], try_p["y"]
                    t_has_vip = (try_p["idx"] in pre_viad_idxs)
                    for lay in (layer_try if L_TOP in layer_try else layer_try + [L_TOP]):
                        if lay != L_TOP and not t_has_vip and not via_ok_exact(tpx, tpy, net, allow_own_pad=True):
                            continue
                        for pe in (None, "E", "S", "W", "N"):
                            loc = local_bga_escape_astar(try_p, lay, bx0, by0, bx1, by1, max_exp=5000, pref_edge=pe)
                            if loc is not None:
                                tgx, tgy, odx, ody, pts_raw = loc
                                pts = simplify_pts(pts_raw)
                                if lay != L_TOP and not t_has_vip:
                                    emit_via(net, tpx, tpy)
                                for k in range(len(pts) - 1):
                                    emit_seg(net, lay, pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], BGA_W)
                                bga_escape_map[p["idx"]] = (lay, tgx, tgy)
                                reserve_runway(lay, tgx, tgy, odx, ody, net, steps=6)
                                escaped = True
                                bga_astar_rescued += 1
                                break
                        if escaped:
                            break
                    if escaped:
                        break

            if not escaped:
                bga_fanout_failed += 1
                bga_missed_list.append(f"{p['des']}.{p['num']}({net})")

    # Pre-stitch SMD & QFN pads strictly inside their own L17 zones BEFORE Level-1D QFN fanout!
    # (Connects U_PMIC VCC3V3_SYS pins, C_0V6_IN, etc. straight down to solid L17 power planes!)
    for net, plist_all in nets.items():
        if net == "GND":
            continue
        for p in plist_all:
            if p["idx"] in l17_stitched_idxs or p["idx"] in merged_bga_idxs or p["idx"] in bga_escape_map:
                continue
            if p["des"] in BGA_VIP_DES:
                continue
            zidx = in_l17_zone(net, p["x"], p["y"], inset=18.0)
            if zidx is not None:
                stitched_z = False
                gx0, gy0 = int(round(p["x"] / GRID)), int(round(p["y"] / GRID))
                w_z = BGA_W if p["des"] in QFN_FANOUT_DES else SIG_W
                for rad in range(0, 12):
                    cands_z = []
                    for dx in range(-rad, rad + 1):
                        for dy in range(-rad, rad + 1):
                            if max(abs(dx), abs(dy)) != rad:
                                continue
                            vx, vy = (gx0 + dx) * GRID, (gy0 + dy) * GRID
                            cands_z.append((math.hypot(vx - p["x"], vy - p["y"]), gx0 + dx, gy0 + dy, vx, vy))
                    cands_z.sort()
                    for _, vgx, vgy, vx, vy in cands_z:
                        if in_l17_zone(net, vx, vy, inset=16.0) != zidx:
                            continue
                        if via_ok_exact(vx, vy, net) and seg_clear_exact(L_TOP, p["x"], p["y"], vx, vy, net, w_z):
                            emit_seg(net, L_TOP, p["x"], p["y"], vx, vy, w_z)
                            emit_via(net, vx, vy)
                            l17_stitched_idxs.add(p["idx"])
                            l17_zone_nodes[zidx].append((L_IN2, vgx, vgy))
                            stitched_z = True
                            break
                    if stitched_z:
                        break

    # =========================================================================
    # LEVEL 1D: Clean Perpendicular QFN & Type-C Pin Fanout (U_PMIC, U_PHY, U_UART, USB_PWR1, USB_DBG1)
    # =========================================================================
    qfn_escaped = 0
    for qdes in QFN_FANOUT_DES:
        if qdes not in comp_bbox:
            continue
        qbx0, qby0, qbx1, qby1 = comp_bbox[qdes]
        qcx, qcy = (qbx0 + qbx1) / 2.0, (qby0 + qby1) / 2.0
        q_pads = [
            p for p in enriched
            if p["des"] == qdes and p["net"] and p["net"] != "GND"
            and p["hw"] < 25.0 and p["idx"] not in l17_stitched_idxs
        ]
        # Bridge adjacent same-net pins on Type-C connectors cleanly WITHOUT crossing!
        # Pads at y=112.6 extend [87.0 .. 138.2]: bridge DP on NORTH (y=152) and DM on SOUTH (y=72) -> 0 crossing, 0 vias!
        if qdes in ("USB_PWR1", "USB_DBG1"):
            by_un: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            for p in q_pads:
                by_un[p["net"]].append(p)
            for n_u, upads in by_un.items():
                if len(upads) >= 2:
                    upads.sort(key=lambda it: (it["x"], it["y"]))
                    for k_u in range(len(upads) - 1):
                        pa, pb = upads[k_u], upads[k_u + 1]
                        if math.hypot(pa["x"] - pb["x"], pa["y"] - pb["y"]) <= 55.0:
                            is_dm = n_u.endswith("_DM")
                            by_bridge = (min(pa["y"], pb["y"]) - 40.0) if is_dm else (max(pa["y"], pb["y"]) + 39.0)
                            pts_b = [(pa["x"], pa["y"]), (pa["x"], by_bridge), (pb["x"], by_bridge), (pb["x"], pb["y"])]
                            if all(seg_clear_exact(L_TOP, pts_b[m][0], pts_b[m][1], pts_b[m+1][0], pts_b[m+1][1], n_u, BGA_W) for m in range(len(pts_b)-1)):
                                for m in range(len(pts_b)-1):
                                    emit_seg(n_u, L_TOP, pts_b[m][0], pts_b[m][1], pts_b[m+1][0], pts_b[m+1][1], BGA_W)
                                # Keep left pad (B6) for DP and right pad (B7) for DM so both exit straight NORTH cleanly!
                                merged_bga_idxs.add(pb["idx"] if not is_dm else pa["idx"])
            q_pads = [p for p in q_pads if p["idx"] not in merged_bga_idxs]

        for p in q_pads:
            net = p["net"]
            px, py = p["x"], p["y"]
            if qdes in ("USB_PWR1", "USB_DBG1"):
                # Bottom-edge Type-C connectors ALWAYS fan straight NORTH (+Y) into the board!
                sx, sy = 0.0, 1.0
            else:
                dx_c, dy_c = px - qcx, py - qcy
                if abs(dx_c) >= abs(dy_c):
                    sx = 1.0 if dx_c >= 0 else -1.0; sy = 0.0
                else:
                    sx = 0.0; sy = 1.0 if dy_c >= 0 else -1.0
            idx_dx, idx_dy = int(round(sx)), int(round(sy))
            done_q = False
            exts_q = (48.0, 56.0, 64.0, 72.0, 88.0, 104.0) if qdes in ("USB_PWR1", "USB_DBG1") else (16.0, 24.0, 32.0, 40.0, 56.0, 72.0)
            for ext in exts_q:
                for lat in (0.0, 8.0, -8.0, 16.0, -16.0):
                    tx = round((px + sx * ext + (0.0 if sx else lat)) / GRID) * GRID
                    ty = round((py + sy * ext + (lat if sx else 0.0)) / GRID) * GRID
                    tgx, tgy = int(round(tx / GRID)), int(round(ty / GRID))
                    if not (cell_ok(L_TOP, tgx, tgy, net) and cell_ok(L_TOP, tgx + idx_dx, tgy + idx_dy, net)):
                        continue
                    mid_x = px + sx * 12.0 if abs(lat) > 0.1 else tx
                    mid_y = py + sy * 12.0 if abs(lat) > 0.1 else ty
                    pts = [(px, py), (mid_x, mid_y), (tx, ty)] if abs(lat) > 0.1 else [(px, py), (tx, ty)]
                    if all(seg_clear_exact(L_TOP, pts[k][0], pts[k][1], pts[k+1][0], pts[k+1][1], net, BGA_W)
                           and not seg_hits_foreign_reserve(L_TOP, pts[k][0], pts[k][1], pts[k+1][0], pts[k+1][1], net, BGA_W)
                           for k in range(len(pts)-1)):
                        for k in range(len(pts)-1):
                            emit_seg(net, L_TOP, pts[k][0], pts[k][1], pts[k+1][0], pts[k+1][1], BGA_W)
                        bga_escape_map[p["idx"]] = (L_TOP, tgx, tgy)
                        reserve_runway(L_TOP, tgx, tgy, idx_dx, idx_dy, net, steps=4)
                        qfn_escaped += 1
                        done_q = True
                        break
                if done_q:
                    break

    # LEVEL 1C.5: Stitch U1 Ring-1/2 GND pads BEFORE Level-2 highway tracks arrive!
    u1_gnd_all = [p for p in nets.get("GND", []) if p["des"] == "U1"]
    for p in u1_gnd_all:
        if p["idx"] in gnd_stitched_idxs:
            continue
        if via_ok_exact(p["x"], p["y"], "GND", allow_own_pad=True):
            emit_via("GND", p["x"], p["y"])
            gnd_stitched_idxs.add(p["idx"])
    for _ in range(4):
        prog = False
        for p in u1_gnd_all:
            if p["idx"] in gnd_stitched_idxs:
                continue
            nbrs_g = sorted(
                [(math.hypot(q["x"] - p["x"], q["y"] - p["y"]), q)
                 for q in u1_gnd_all if q["idx"] in gnd_stitched_idxs and math.hypot(q["x"] - p["x"], q["y"] - p["y"]) <= 52.0],
                key=lambda t: t[0]
            )
            for _, q in nbrs_g:
                if seg_clear_exact(L_TOP, p["x"], p["y"], q["x"], q["y"], "GND", BGA_W):
                    emit_seg("GND", L_TOP, p["x"], p["y"], q["x"], q["y"], BGA_W)
                    gnd_stitched_idxs.add(p["idx"])
                    prog = True
                    break
        if not prog:
            break
    # Any still-unstitched U1 Ring-1/2 GND pad (e.g. B18/B21/AP2): 2.0mil local L1 escape to clear GND via or inner GND pad!
    for p in u1_gnd_all:
        if p["idx"] in gnd_stitched_idxs:
            continue
        step = 2.0
        sx, sy = round(p["x"] / step) * step, round(p["y"] / step) * step
        if not seg_clear_exact(L_TOP, p["x"], p["y"], sx, sy, "GND", BGA_W):
            sx, sy = p["x"], p["y"]
        def kpt_u(cx: float, cy: float) -> Tuple[int, int]:
            return (int(round(cx * 10)), int(round(cy * 10)))
        near_u_gnd = [(q["x"], q["y"]) for q in u1_gnd_all if q["idx"] in gnd_stitched_idxs and math.hypot(q["x"] - p["x"], q["y"] - p["y"]) <= 120.0]
        sk = kpt_u(sx, sy)
        pq_u = [(0.0, sx, sy)]
        came_u: Dict[Tuple[int, int], Optional[Tuple[float, float]]] = {sk: None}
        g_u = {sk: 0.0}
        exp_u = 0
        while pq_u and exp_u < 3500:
            gd, cx, cy = heapq.heappop(pq_u)
            ck = kpt_u(cx, cy)
            if gd > g_u.get(ck, 1e9) + 1e-4:
                continue
            exp_u += 1
            hit_q = None
            for tx, ty in near_u_gnd:
                if math.hypot(tx - cx, ty - cy) <= 18.0 and seg_clear_exact(L_TOP, cx, cy, tx, ty, "GND", BGA_W):
                    hit_q = (tx, ty); break
            if hit_q is not None or (gd > 4.0 and via_ok_exact(cx, cy, "GND")):
                pts = [hit_q] if hit_q is not None else []
                cur_p: Optional[Tuple[float, float]] = (cx, cy)
                while cur_p is not None:
                    pts.append(cur_p); cur_p = came_u[kpt_u(cur_p[0], cur_p[1])]
                pts.append((p["x"], p["y"]))
                pts.reverse()
                pts = simplify_pts(pts)
                for k in range(len(pts) - 1):
                    emit_seg("GND", L_TOP, pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], BGA_W)
                if hit_q is None:
                    emit_via("GND", cx, cy)
                gnd_stitched_idxs.add(p["idx"])
                break
            for dx, dy in ((step, 0.0), (-step, 0.0), (0.0, step), (0.0, -step), (step, step), (step, -step), (-step, step), (-step, -step)):
                nx_, ny_ = round(cx + dx, 2), round(cy + dy, 2)
                if abs(nx_ - p["x"]) > 130.0 or abs(ny_ - p["y"]) > 130.0:
                    continue
                nk = kpt_u(nx_, ny_)
                ng = gd + (step if dx == 0.0 or dy == 0.0 else step * 1.4142)
                if ng >= g_u.get(nk, 1e9) - 1e-4:
                    continue
                if not seg_clear_exact(L_TOP, cx, cy, nx_, ny_, "GND", BGA_W):
                    continue
                g_u[nk] = ng; came_u[nk] = (cx, cy)
                heapq.heappush(pq_u, (ng, nx_, ny_))

    print(f"  [Level-1] {time.time()-t_start:.1f}s | pre_vip={len(pre_viad_idxs)} bga={len(bga_escape_map)-qfn_escaped} (astar={bga_astar_rescued}) qfn={qfn_escaped} merged={len(merged_bga_idxs)} gnd_vip={len(gnd_stitched_idxs)} l17_vip={len(l17_stitched_idxs)} miss={bga_fanout_failed} {bga_missed_list[:8]}", flush=True)
    trapped_static = []
    for p_idx, (el, egx, egy) in bga_escape_map.items():
        p_net = enriched[p_idx]["net"]
        if all(not cell_static_ok(el, egx + dx, egy + dy, p_net, check_res=False) for dx, dy in ((1,0),(-1,0),(0,1),(0,-1))):
            trapped_static.append(f"{enriched[p_idx]['des']}.{enriched[p_idx]['num']}({p_net})")
    if trapped_static:
        print(f"  [WARN] Static-trapped escape nodes ({len(trapped_static)}): {trapped_static[:12]}", flush=True)

    # =========================================================================
    # LEVEL 2: PathFinder Targeted Rip-Up & Reroute Highway Router!
    # =========================================================================
    def find_escapes(p: Dict[str, Any], net: str, w: float, allow_ripup: bool = False, max_cands: int = 4) -> List[Tuple[int, int, int, List[Tuple[int, float, float, float, float, float]], Optional[Tuple[float, float]]]]:
        if p["idx"] in bga_escape_map:
            el, egx, egy = bga_escape_map[p["idx"]]
            return [(el, egx, egy, [], None)]
        gx0, gy0 = int(round(p["x"] / GRID)), int(round(p["y"] / GRID))
        pref_lays = [L_IN2, L_BOT, L_TOP] if p["is_tht"] else [L_TOP]
        out_cands = []
        for rad in range(0, 18):
            ring_pts = []
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    if max(abs(dx), abs(dy)) != rad:
                        continue
                    gx, gy = gx0 + dx, gy0 + dy
                    ring_pts.append((math.hypot(gx * GRID - p["x"], gy * GRID - p["y"]), gx, gy))
            ring_pts.sort()
            for _, gx, gy in ring_pts:
                tx, ty = gx * GRID, gy * GRID
                for lay in pref_lays:
                    ok_c = cell_static_ok(lay, gx, gy, net, check_res=not allow_ripup) if allow_ripup else cell_ok(lay, gx, gy, net)
                    if not ok_c:
                        continue
                    if allow_ripup or seg_clear_exact(lay, p["x"], p["y"], tx, ty, net, w):
                        segs = [(lay, p["x"], p["y"], tx, ty, w)] if math.hypot(tx - p["x"], ty - p["y"]) > 0.1 else []
                        out_cands.append((lay, gx, gy, segs, None))
                        if len(out_cands) >= max_cands:
                            return out_cands
                        break
        if not out_cands and not p["is_tht"] and not allow_ripup:
            for rad in range(0, 16):
                for dx in range(-rad, rad + 1):
                    for dy in range(-rad, rad + 1):
                        if max(abs(dx), abs(dy)) != rad:
                            continue
                        gx, gy = gx0 + dx, gy0 + dy
                        vx, vy = gx * GRID, gy * GRID
                        if not via_ok_exact(vx, vy, net):
                            continue
                        if not seg_clear_exact(L_TOP, p["x"], p["y"], vx, vy, net, w):
                            continue
                        for lay in (L_IN2, L_BOT):
                            if cell_ok(lay, gx, gy, net):
                                segs = [(L_TOP, p["x"], p["y"], vx, vy, w)] if math.hypot(vx - p["x"], vy - p["y"]) > 0.1 else []
                                out_cands.append((lay, gx, gy, segs, (vx, vy)))
                                if len(out_cands) >= 2:
                                    return out_cands
                                break
        return out_cands

    def astar_3l(start: Tuple[int, int, int], targets: Set[Tuple[int, int, int]], net: str,
                 max_exp: int = 50000, allow_ripup: bool = False, forbidden_rip: Optional[Set[str]] = None) -> Optional[List[Tuple[int, int, int]]]:
        t_list = list(targets)
        use_exact = len(t_list) <= 12
        if not use_exact:
            min_tx = min(tx for _, tx, _ in t_list); max_tx = max(tx for _, tx, _ in t_list)
            min_ty = min(ty for _, _, ty in t_list); max_ty = max(ty for _, _, ty in t_list)

        def h(node: Tuple[int, int, int]) -> int:
            l, x, y = node
            if use_exact:
                raw = min(abs(x - tx) + abs(y - ty) + (3 if l != tl else 0) for tl, tx, ty in t_list) * 10
            else:
                dx = (min_tx - x) if x < min_tx else ((x - max_tx) if x > max_tx else 0)
                dy = (min_ty - y) if y < min_ty else ((y - max_ty) if y > max_ty else 0)
                raw = (dx + dy) * 10
            return (raw * 27) // 20

        pq = [(h(start), 0, start)]
        came: Dict[Tuple[int, int, int], Optional[Tuple[int, int, int]]] = {start: None}
        g_score = {start: 0}
        exp = 0
        forb = forbidden_rip or set()
        while pq:
            _, g, cur = heapq.heappop(pq)
            if cur in targets:
                path = []
                n = cur
                while n is not None:
                    path.append(n); n = came[n]
                path.reverse()
                return path
            if g > g_score.get(cur, 10**9):
                continue
            exp += 1
            if exp > max_exp:
                return None
            l, x, y = cur
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx_, ny_ = x + dx, y + dy
                nxt = (l, nx_, ny_)
                pen = 0
                if nxt not in targets:
                    if not cell_static_ok(l, nx_, ny_, net, check_res=True):
                        continue
                    dh = dyn_halo[l][nx_][ny_]
                    if dh and (len(dh) > 1 or net not in dh):
                        if not allow_ripup:
                            continue
                        if forb and any(o in forb for o in dh if o != net):
                            continue
                        pen = 140 + 70 * sum(1 for o in dh if o != net)
                pref = (dx == 0) if l in (L_TOP, L_BOT) else (dy == 0)
                dto = dyn_track_owner[l][nx_][ny_]
                sc = (1 if net in dto else (10 if pref else 20)) + history_cost[l][nx_][ny_] + pen
                ng = g + sc
                if ng < g_score.get(nxt, 10**9):
                    g_score[nxt] = ng; came[nxt] = cur
                    heapq.heappush(pq, (ng + h(nxt), ng, nxt))

            # Via layer transition
            if via_static_ok(x, y, net):
                vpen = 0
                v_ok = True
                dva = dyn_via_any[x][y]
                dvn = dyn_via_near[x][y]
                has_foreign_va = bool(dva)
                has_foreign_vn = bool(dvn and (len(dvn) > 1 or net not in dvn))
                if has_foreign_va or has_foreign_vn:
                    if not allow_ripup:
                        v_ok = False
                    else:
                        if forb and (any(o in forb for o in dva if o != net) or any(o in forb for o in dvn if o != net)):
                            v_ok = False
                        else:
                            vpen = 180
                if v_ok:
                    for ol in (L_TOP, L_IN2, L_BOT):
                        if ol == l:
                            continue
                        nxt_v = (ol, x, y)
                        tpen = 0
                        if nxt_v not in targets:
                            if not cell_static_ok(ol, x, y, net, check_res=True):
                                continue
                            dh = dyn_halo[ol][x][y]
                            if dh and (len(dh) > 1 or net not in dh):
                                if not allow_ripup:
                                    continue
                                if forb and any(o in forb for o in dh if o != net):
                                    continue
                                tpen = 140
                        ng = g + 34 + vpen + tpen + history_cost[ol][x][y]
                        if ng < g_score.get(nxt_v, 10**9):
                            g_score[nxt_v] = ng; came[nxt_v] = cur
                            heapq.heappush(pq, (ng + h(nxt_v), ng, nxt_v))
        return None

    def path_blockers(path: List[Tuple[int, int, int]], net: str) -> Set[str]:
        """Find EVERY dynamic foreign net whose tracks or vias conflict with `path`!"""
        blks: Set[str] = set()
        for k, (l, x, y) in enumerate(path):
            for o in dyn_halo[l][x][y]:
                if o != net:
                    blks.add(o)
            if k > 0 and path[k - 1][0] != l:
                # Via dropped at (x, y) — check dyn_via_any, dyn_via_near, AND all 3 layers' dyn_halo within via clearance!
                for o in dyn_via_any[x][y]:
                    if o != net:
                        blks.add(o)
                for o in dyn_via_near[x][y]:
                    if o != net:
                        blks.add(o)
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        nx_, ny_ = x + dx, y + dy
                        if 0 <= nx_ < nx and 0 <= ny_ < ny:
                            for lay in (L_TOP, L_IN2, L_BOT):
                                for o in dyn_track_owner[lay][nx_][ny_]:
                                    if o != net:
                                        blks.add(o)
        return blks

    def commit_path(net: str, path: List[Tuple[int, int, int]], w: float, connected_nodes: Set[Tuple[int, int, int]]) -> None:
        seg_s = path[0]; prev = path[0]
        connected_nodes.add(prev)
        for k in range(1, len(path)):
            cur = path[k]
            if cur[0] != prev[0]:
                emit_seg(net, seg_s[0], seg_s[1]*GRID, seg_s[2]*GRID, prev[1]*GRID, prev[2]*GRID, w, dynamic=True)
                emit_via(net, prev[1]*GRID, prev[2]*GRID, dynamic=True)
                seg_s = cur
            elif k >= 2 and path[k-2][0] == prev[0]:
                if (prev[1]-path[k-2][1], prev[2]-path[k-2][2]) != (cur[1]-prev[1], cur[2]-prev[2]):
                    emit_seg(net, seg_s[0], seg_s[1]*GRID, seg_s[2]*GRID, prev[1]*GRID, prev[2]*GRID, w, dynamic=True)
                    seg_s = prev
            connected_nodes.add(cur)
            prev = cur
        emit_seg(net, seg_s[0], seg_s[1]*GRID, seg_s[2]*GRID, prev[1]*GRID, prev[2]*GRID, w, dynamic=True)

    def net_priority(n: str) -> Tuple[int, str]:
        if n.startswith("DDR_CK_"): return (1, n)
        if n.startswith("DDR_DQS"): return (2, n)
        if n.startswith(("DDR_DQ", "DDR_DM")): return (3, n)
        if n.startswith("DDR_"): return (4, n)
        if n.startswith(("X24M", "X32K", "ETH_X")): return (5, n)
        if n.startswith("EMMC_"): return (6, n)
        if n.startswith("ETH_"): return (7, n)
        if n.startswith(("USB_", "USB1", "USB2", "USB3", "USB4", "DBG_")): return (8, n)
        if n.startswith("TF_"): return (9, n)
        if not is_power_net(n): return (10, n)
        return (11, n)

    all_route_nets = [n for n in nets.keys() if n != "GND"]
    all_route_nets.sort(key=net_priority)

    # Pre-build each net's required pad list + L17 zone anchors
    net_required_pads: Dict[str, List[Dict[str, Any]]] = {}
    net_zone_anchors: Dict[str, List[Tuple[int, int, int]]] = {}
    net_zone_all_nodes: Dict[str, List[Tuple[int, int, int]]] = {}
    for net in all_route_nets:
        plist = [p for p in nets[net] if p["idx"] not in l17_stitched_idxs and p["idx"] not in merged_bga_idxs]
        own_zones = [zi for zi, (zn, *_rest) in enumerate(L17_ZONES) if zn == net]
        z_ancs = []
        z_nodes = []
        for zi in own_zones:
            if l17_zone_nodes[zi]:
                z_ancs.append(l17_zone_nodes[zi][0])
                z_nodes.extend(l17_zone_nodes[zi][:12])
            else:
                _, zx0, zy0, zx1, zy1 = L17_ZONES[zi]
                cgx, cgy = int(round((zx0 + zx1) / 2 / GRID)), int(round((zy0 + zy1) / 2 / GRID))
                if via_ok_exact(cgx * GRID, cgy * GRID, net):
                    emit_via(net, cgx * GRID, cgy * GRID)
                    z_ancs.append((L_IN2, cgx, cgy))
                    z_nodes.append((L_IN2, cgx, cgy))
        net_required_pads[net] = plist
        net_zone_anchors[net] = z_ancs
        net_zone_all_nodes[net] = z_nodes

    def route_one_net(net: str, allow_ripup: bool = False, forbidden_rip: Optional[Set[str]] = None) -> Tuple[List[str], Set[str]]:
        """Route a single net completely. Returns (failed_pad_labels, ripped_blocker_nets)."""
        rip_up_net(net)  # ensure clean slate if re-routing
        plist = net_required_pads[net]
        z_ancs = net_zone_anchors[net]
        if not plist and len(z_ancs) <= 1:
            release_net_runways(net)
            return [], set()

        w_use = SIG_W if not is_power_net(net) else PWR_W
        max_exp_net = 65000 if allow_ripup else 48000
        ripped: Set[str] = set()
        fails: List[str] = []

        connected_nodes: Set[Tuple[int, int, int]] = set()
        if z_ancs:
            connected_nodes.add(z_ancs[0])
            for extra_za in z_ancs[1:]:
                pz = astar_3l(extra_za, connected_nodes, net, max_exp=max_exp_net, allow_ripup=False)
                if not pz and allow_ripup:
                    pz = astar_3l(extra_za, connected_nodes, net, max_exp=max_exp_net, allow_ripup=True, forbidden_rip=forbidden_rip)
                    if pz:
                        blks = path_blockers(pz, net)
                        for b in blks:
                            rip_up_net(b); ripped.add(b)
                        for l, x, y in pz:
                            history_cost[l][x][y] = min(history_cost[l][x][y] + 10, 60)
                if pz:
                    commit_path(net, pz, w_use, connected_nodes)
            for zn_node in net_zone_all_nodes[net]:
                connected_nodes.add(zn_node)

        if not plist or (len(plist) == 1 and not connected_nodes):
            release_net_runways(net)
            return [], ripped

        pad_cands = []
        for p in plist:
            cands = find_escapes(p, net, BGA_W, allow_ripup=False, max_cands=4)
            if not cands and allow_ripup:
                # Try finding blockers around this SMD pad's immediate escape ring and rip them!
                cands_r = find_escapes(p, net, BGA_W, allow_ripup=True, max_cands=2)
                if cands_r:
                    el, egx, egy, _, _ = cands_r[0]
                    near_blks = set()
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            if 0 <= egx + dx < nx and 0 <= egy + dy < ny:
                                for o in dyn_halo[el][egx + dx][egy + dy]:
                                    if o != net and (not forbidden_rip or o not in forbidden_rip):
                                        near_blks.add(o)
                    for b in near_blks:
                        rip_up_net(b); ripped.add(b)
                    cands = find_escapes(p, net, BGA_W, allow_ripup=False, max_cands=4)
            if not cands:
                fails.append(f"{net}: {p['des']}.{p['num']}")
                continue
            pad_cands.append((p, cands))

        if not pad_cands:
            release_net_runways(net)
            return fails, ripped

        if not connected_nodes:
            p0, c0 = pad_cands.pop(0)
            l0, gx0, gy0, segs0, via0 = c0[0]
            for s in segs0:
                emit_seg(net, s[0], s[1], s[2], s[3], s[4], s[5], dynamic=True)
            if via0 is not None:
                emit_via(net, via0[0], via0[1], dynamic=True)
            connected_nodes.add((l0, gx0, gy0))

        while pad_cands:
            best_i = 0; best_d = 1e9
            for idx_c, (_pc, c_list) in enumerate(pad_cands):
                _, rx, ry, _, _ = c_list[0]
                d_min = min(abs(rx - cx) + abs(ry - cy) for _, cx, cy in connected_nodes)
                if d_min < best_d:
                    best_d = d_min; best_i = idx_c
            rp, c_list = pad_cands.pop(best_i)
            path = None; chosen_esc = None
            # 1) Try zero-conflict A* first!
            for esc in c_list:
                st = (esc[0], esc[1], esc[2])
                if st in connected_nodes:
                    chosen_esc = esc; path = [st]; break
                p_try = astar_3l(st, connected_nodes, net, max_exp=max_exp_net, allow_ripup=False)
                if p_try:
                    chosen_esc = esc; path = p_try; break
            # 2) Targeted PathFinder Rip-Up if hard A* blocked!
            if not path and allow_ripup:
                for esc in c_list[:2]:
                    st = (esc[0], esc[1], esc[2])
                    p_try = astar_3l(st, connected_nodes, net, max_exp=max_exp_net, allow_ripup=True, forbidden_rip=forbidden_rip)
                    if p_try:
                        blks = path_blockers(p_try, net)
                        for b in blks:
                            rip_up_net(b); ripped.add(b)
                        for l, x, y in p_try:
                            history_cost[l][x][y] = min(history_cost[l][x][y] + 10, 60)
                        # Rip EVERY blocker (including any corner-clipping dynamic net) and commit cleanly!
                        for _clean_try in range(2):
                            p_clean = astar_3l(st, connected_nodes, net, max_exp=max_exp_net, allow_ripup=False)
                            if p_clean:
                                chosen_esc = esc; path = p_clean; break
                            extra_blks = path_blockers(p_try, net)
                            if not extra_blks:
                                chosen_esc = esc; path = p_try; break
                            for b in extra_blks:
                                rip_up_net(b); ripped.add(b)
                        if path:
                            break
            if not path or chosen_esc is None:
                fails.append(f"{net}: {rp['des']}.{rp['num']}")
                continue
            for s in chosen_esc[3]:
                emit_seg(net, s[0], s[1], s[2], s[3], s[4], s[5], dynamic=True)
            if chosen_esc[4] is not None:
                emit_via(net, chosen_esc[4][0], chosen_esc[4][1], dynamic=True)
            commit_path(net, path, w_use, connected_nodes)

        if not fails:
            release_net_runways(net)
        return fails, ripped

    # --- Phase 2A: Initial Clean Pass (zero rip-up, fast!) ---
    t_p2 = time.time()
    failed_map: Dict[str, List[str]] = {}
    for net_i, net in enumerate(all_route_nets):
        if net_i % 50 == 0:
            cur_f = sum(len(v) for v in failed_map.values())
            cur_t = len(static_tracks) + sum(len(v) for v in hw_tracks.values())
            cur_v = len(static_vias) + sum(len(v) for v in hw_vias.values())
            print(f"    [Init] net {net_i}/{len(all_route_nets)} ({net}) | tracks={cur_t} vias={cur_v} fail={cur_f}", flush=True)
        fl, _ = route_one_net(net, allow_ripup=False)
        if fl:
            failed_map[net] = fl

    init_fail_cnt = sum(len(v) for v in failed_map.values())
    print(f"  [Init Pass] {time.time()-t_p2:.1f}s | failed_nets={len(failed_map)} failed_conns={init_fail_cnt}", flush=True)

    # --- Phase 2B: PathFinder Tabu Targeted Rip-Up & Reroute Loop! ---
    # CRITICAL: Clear all temporary Init-Pass runway reservations so PathFinder negotiates ALL open cells freely!
    reserved_owner.clear()
    reserved_by_net.clear()
    t_rip = time.time()
    reroute_q: deque[str] = deque(failed_map.keys())
    in_queue: Set[str] = set(failed_map.keys())
    tabu_until: Dict[str, int] = {}
    max_iters = 550
    it = 0
    while (reroute_q or failed_map) and it < max_iters:
        if not reroute_q:
            for fn in list(failed_map.keys()):
                reroute_q.append(fn)
                in_queue.add(fn)
            tabu_until.clear()
        it += 1
        net = reroute_q.popleft()
        in_queue.discard(net)
        forb = {k for k, u_it in tabu_until.items() if u_it > it}
        fl, ripped = route_one_net(net, allow_ripup=True, forbidden_rip=forb)
        tabu_until[net] = it + 3
        if fl:
            failed_map[net] = fl
        else:
            failed_map.pop(net, None)
        for b in ripped:
            if b not in in_queue:
                reroute_q.append(b)
                in_queue.add(b)
        if it % 25 == 0 or (not reroute_q and not failed_map):
            rem_f = sum(len(v) for v in failed_map.values())
            print(f"    [RipUp iter {it:3d}] {time.time()-t_rip:.1f}s | queue={len(reroute_q)} failed_nets={len(failed_map)} failed_conns={rem_f} ripped_now={len(ripped)}", flush=True)

    # Final cleanup pass on any remaining failed nets with allow_ripup=False (just in case space opened up!)
    for net in list(failed_map.keys()):
        fl, _ = route_one_net(net, allow_ripup=False)
        if fl:
            failed_map[net] = fl
        else:
            failed_map.pop(net, None)

    failed_conns: List[str] = [x for fl in failed_map.values() for x in fl]
    sig_fail_cnt = len(failed_conns)

    # =========================================================================
    # LEVEL 3: Multi-Stage GND Stitcher (VIP -> BGA Bridge -> Straight Via -> 2.5mil A* to ANY GND Via/Pad!)
    # =========================================================================
    gnd_pads_all = nets.get("GND", [])
    gnd_by_des: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in gnd_pads_all:
        gnd_by_des[p["des"]].append(p)

    # 3A: Direct VIP on clear BGA GND pads
    for p in gnd_pads_all:
        if p["idx"] in gnd_stitched_idxs:
            continue
        if p["des"] in BGA_VIP_DES and via_ok_exact(p["x"], p["y"], "GND", allow_own_pad=True):
            emit_via("GND", p["x"], p["y"])
            gnd_stitched_idxs.add(p["idx"])

    # 3B: Bridge remaining BGA GND pads on L1 to nearby stitched same-chip GND pads
    for _ in range(5):
        prog = False
        for p in gnd_pads_all:
            if p["idx"] in gnd_stitched_idxs or p["des"] not in BGA_VIP_DES:
                continue
            cands_nbr = [
                (math.hypot(q["x"] - p["x"], q["y"] - p["y"]), q)
                for q in gnd_by_des[p["des"]]
                if q["idx"] in gnd_stitched_idxs and math.hypot(q["x"] - p["x"], q["y"] - p["y"]) <= 58.0
            ]
            cands_nbr.sort(key=lambda t: t[0])
            for _, q in cands_nbr:
                if seg_clear_exact(L_TOP, p["x"], p["y"], q["x"], q["y"], "GND", BGA_W):
                    emit_seg("GND", L_TOP, p["x"], p["y"], q["x"], q["y"], BGA_W)
                    gnd_stitched_idxs.add(p["idx"])
                    prog = True
                    break
        if not prog:
            break

    # 3C: Straight L1 trace to nearest clear GND via (or connect directly to an existing GND via!)
    gnd_vias_list = [(v["x"], v["y"]) for v in static_vias if v["net"] == "GND"]
    for p in gnd_pads_all:
        if p["idx"] in gnd_stitched_idxs:
            continue
        ok_g = False
        w_gnd = BGA_W if p["des"] in BGA_VIP_DES else 4.2
        # Try existing GND vias within 120mil first (0 extra vias!)
        near_gv = sorted(
            [(math.hypot(vx - p["x"], vy - p["y"]), vx, vy) for vx, vy in gnd_vias_list if math.hypot(vx - p["x"], vy - p["y"]) <= 120.0]
        )
        for _, vx, vy in near_gv[:12]:
            if seg_clear_exact(L_TOP, p["x"], p["y"], vx, vy, "GND", w_gnd):
                emit_seg("GND", L_TOP, p["x"], p["y"], vx, vy, w_gnd)
                gnd_stitched_idxs.add(p["idx"])
                ok_g = True
                break
        if ok_g:
            continue
        gx0, gy0 = int(round(p["x"] / GRID)), int(round(p["y"] / GRID))
        for rad in range(0, 28):
            cands_g = []
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    if max(abs(dx), abs(dy)) != rad:
                        continue
                    vx, vy = (gx0 + dx) * GRID, (gy0 + dy) * GRID
                    cands_g.append((math.hypot(vx - p["x"], vy - p["y"]), vx, vy))
            cands_g.sort()
            for _, vx, vy in cands_g:
                if via_ok_exact(vx, vy, "GND") and seg_clear_exact(L_TOP, p["x"], p["y"], vx, vy, "GND", w_gnd):
                    emit_seg("GND", L_TOP, p["x"], p["y"], vx, vy, w_gnd)
                    emit_via("GND", vx, vy)
                    gnd_vias_list.append((vx, vy))
                    gnd_stitched_idxs.add(p["idx"])
                    ok_g = True
                    break
            if ok_g:
                break
        if not ok_g:
            # 3D: 2.0mil fine-grid local L1 A* to ANY clear new GND via OR ANY existing GND via/stitched GND pad!
            step = 2.0
            sx, sy = round(p["x"] / step) * step, round(p["y"] / step) * step
            if not seg_clear_exact(L_TOP, p["x"], p["y"], sx, sy, "GND", BGA_W):
                sx, sy = p["x"], p["y"]
            def kpt(cx: float, cy: float) -> Tuple[int, int]:
                return (int(round(cx * 10)), int(round(cy * 10)))
            near_targets = [(q["x"], q["y"]) for q in gnd_pads_all if q["idx"] in gnd_stitched_idxs and math.hypot(q["x"] - p["x"], q["y"] - p["y"]) <= 220.0]
            near_targets.extend([(vx, vy) for vx, vy in gnd_vias_list if math.hypot(vx - p["x"], vy - p["y"]) <= 220.0])
            sk = kpt(sx, sy)
            pq_g = [(0.0, sx, sy)]
            came_g: Dict[Tuple[int, int], Optional[Tuple[float, float]]] = {sk: None}
            g_g = {sk: 0.0}
            exp_g = 0
            while pq_g and exp_g < 5000:
                gd, cx, cy = heapq.heappop(pq_g)
                ck = kpt(cx, cy)
                if gd > g_g.get(ck, 1e9) + 1e-4:
                    continue
                exp_g += 1
                # Check if we can drop a new GND via right here OR reach an existing GND via/pad!
                hit_existing = None
                for tx, ty in near_targets:
                    if math.hypot(tx - cx, ty - cy) <= 18.0 and seg_clear_exact(L_TOP, cx, cy, tx, ty, "GND", BGA_W):
                        hit_existing = (tx, ty)
                        break
                if hit_existing is not None or (gd > 4.0 and via_ok_exact(cx, cy, "GND")):
                    pts = []
                    if hit_existing is not None:
                        pts.append(hit_existing)
                    cur_p: Optional[Tuple[float, float]] = (cx, cy)
                    while cur_p is not None:
                        pts.append(cur_p); cur_p = came_g[kpt(cur_p[0], cur_p[1])]
                    pts.append((p["x"], p["y"]))
                    pts.reverse()
                    pts = simplify_pts(pts)
                    for k in range(len(pts) - 1):
                        emit_seg("GND", L_TOP, pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], BGA_W)
                    if hit_existing is None:
                        emit_via("GND", cx, cy)
                        gnd_vias_list.append((cx, cy))
                    gnd_stitched_idxs.add(p["idx"])
                    ok_g = True
                    break
                for dx, dy in ((step, 0.0), (-step, 0.0), (0.0, step), (0.0, -step), (step, step), (step, -step), (-step, step), (-step, -step)):
                    nx_, ny_ = round(cx + dx, 2), round(cy + dy, 2)
                    if abs(nx_ - p["x"]) > 180.0 or abs(ny_ - p["y"]) > 180.0:
                        continue
                    nk = kpt(nx_, ny_)
                    ng = gd + (step if dx == 0.0 or dy == 0.0 else step * 1.4142)
                    if ng >= g_g.get(nk, 1e9) - 1e-4:
                        continue
                    if not seg_clear_exact(L_TOP, cx, cy, nx_, ny_, "GND", BGA_W):
                        continue
                    g_g[nk] = ng; came_g[nk] = (cx, cy)
                    heapq.heappush(pq_g, (ng, nx_, ny_))
        if not ok_g:
            failed_conns.append(f"GND: {p['des']}.{p['num']}")

    all_tracks = list(static_tracks)
    for tl in hw_tracks.values():
        all_tracks.extend(tl)
    all_vias = list(static_vias)
    for vl in hw_vias.values():
        all_vias.extend(vl)

    gnd_fail_cnt = len(failed_conns) - sig_fail_cnt
    print(f"  [FINAL] {time.time()-t_start:.1f}s | tracks={len(all_tracks)} vias={len(all_vias)} sig_fail={sig_fail_cnt} gnd_fail={gnd_fail_cnt} (gnd={len(gnd_stitched_idxs)}/{len(gnd_pads_all)})", flush=True)
    if failed_conns:
        print(f"  Remaining fails ({len(failed_conns)}): {failed_conns[:20]}", flush=True)

    return {
        "passed": len(failed_conns) == 0,
        "failed_connections": failed_conns,
        "tracks": all_tracks,
        "vias": all_vias,
    }


def apply_6l_to_eda(plan: Dict[str, Any]) -> Dict[str, Any]:
    clear_js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
await eda.pcb_Layer.setTheNumberOfCopperLayers(6).catch(()=>{});
const oldLines = (await eda.pcb_PrimitiveLine.getAll().catch(()=>[])) || [];
const nonBo = oldLines.filter(l => l.getState_Layer() !== 11);
if (nonBo.length) await eda.pcb_PrimitiveLine.delete(nonBo.map(l => l.getState_PrimitiveId())).catch(()=>{});
const oldVias = (await eda.pcb_PrimitiveVia.getAll().catch(()=>[])) || [];
if (oldVias.length) await eda.pcb_PrimitiveVia.delete(oldVias.map(v => v.getState_PrimitiveId())).catch(()=>{});
const oldPours = (await eda.pcb_PrimitivePour.getAll().catch(()=>[])) || [];
if (oldPours.length) await eda.pcb_PrimitivePour.delete(oldPours.map(p => p.getState_PrimitiveId())).catch(()=>{});
return { clearedTracks: nonBo.length, clearedVias: oldVias.length, clearedPours: oldPours.length };
"""
    print("Clearing old copper:", invoke_js_body(SESSION, clear_js, timeout_ms=60000)["parsed"]["value"], flush=True)

    tracks = plan["tracks"]
    t_ok = 0
    for i in range(0, len(tracks), 400):
        chunk = tracks[i:i + 400]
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
    print(f"Applied {t_ok}/{len(tracks)} tracks!", flush=True)

    vias = plan["vias"]
    v_ok = 0
    for i in range(0, len(vias), 250):
        chunk = vias[i:i + 250]
        js_v = f"""
const arr = {json.dumps(chunk)};
let ok = 0;
for (const v of arr) {{
  const r = await eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, v.hole, v.diameter).catch(()=>null);
  if (r) ok++;
}}
return {{ ok }};
"""
        v_ok += invoke_js_body(SESSION, js_v, timeout_ms=90000)["parsed"]["value"]["ok"]
    print(f"Applied {v_ok}/{len(vias)} vias!", flush=True)

    pours_spec = [
        {"net": "GND", "layer": 15, "poly": [35, 35, BOARD_W - 35, 35, BOARD_W - 35, BOARD_H - 35, 35, BOARD_H - 35]},
        {"net": "GND", "layer": 18, "poly": [35, 35, BOARD_W - 35, 35, BOARD_W - 35, BOARD_H - 35, 35, BOARD_H - 35]},
        {"net": "GND", "layer": 1,  "poly": [35, 35, BOARD_W - 35, 35, BOARD_W - 35, BOARD_H - 35, 35, BOARD_H - 35]},
        {"net": "GND", "layer": 2,  "poly": [35, 35, BOARD_W - 35, 35, BOARD_W - 35, BOARD_H - 35, 35, BOARD_H - 35]},
    ]
    for zn, x0, y0, x1, y1 in L17_ZONES:
        pours_spec.append({"net": zn, "layer": 17, "poly": [x0, y0, x1, y0, x1, y1, x0, y1]})

    js_p = f"""
const specs = {json.dumps(pours_spec)};
let pOk = 0;
for (const sp of specs) {{
  const poly = eda.pcb_MathPolygon.createPolygon(sp.poly);
  const pr = await eda.pcb_PrimitivePour.create(sp.net, sp.layer, poly, true, false, 1, 0, true, 1, 1, false, false, false).catch(()=>null);
  if (pr) pOk++;
}}
await eda.pcb_PrimitivePour.rebuildAllCopperRegions().catch(()=>{{}});
await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {{}};
const samples = {{}};
for (const grp of (drcRaw || [])) {{
  const nm = grp.name || 'DRC';
  const lst = grp.list || [];
  byType[nm] = (byType[nm] || 0) + (grp.count !== undefined ? grp.count : lst.length);
  if (!samples[nm]) samples[nm] = lst.slice(0, 10);
}}
return {{ pOk, drcPassed, byType, samples }};
"""
    res = invoke_js_body(SESSION, js_p, timeout_ms=180000)["parsed"]["value"]
    print("Pours & Native Strict DRC:", json.dumps(res, ensure_ascii=False, indent=2), flush=True)
    return res


def main() -> int:
    if "--apply-only" in sys.argv:
        plan = json.loads((REP_DIR / "route_plan_6l.json").read_text(encoding="utf-8"))
        drc_res = apply_6l_to_eda(plan)
        (REP_DIR / "drc_after_route.json").write_text(json.dumps(drc_res, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if drc_res.get("drcPassed") else 1
    data = json.loads((REP_DIR / "pcb_pads_placed.json").read_text(encoding="utf-8"))
    print(f"=== 6L PathFinder BGA Router v12 RK3566 ({len(data['comps'])} comps, {len(data['pads'])} pads, GRID={GRID}mil) ===", flush=True)
    plan = route_6layer_bga(data["pads"], data["comps"])
    (REP_DIR / "route_plan_6l.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    print(f"Routing finished: passed={plan['passed']} tracks={len(plan['tracks'])} vias={len(plan['vias'])} failed={len(plan['failed_connections'])}", flush=True)
    if "--dry-run" in sys.argv or (not plan["passed"] and "--force-apply" not in sys.argv):
        return 0 if plan["passed"] else 1
    drc_res = apply_6l_to_eda(plan)
    (REP_DIR / "drc_after_route.json").write_text(json.dumps(drc_res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if drc_res.get("drcPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
