#!/usr/bin/env python3
"""Deterministic 2-Layer A* Manhattan PCB Router for ESP32-Forge (Stdlib-Only).

Reads exact pad geometries dumped from JLCEDA Pro (`pcb_pads_full.json`),
builds a 2-layer obstacle map enforcing pad-to-track, track-to-track, via-to-track,
board-edge, and ESP32 RF antenna keep-out clearances, routes all nets via A* with
MST net decomposition, and emits clean JLCEDA track/via/pour commands.
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

GRID_MIL = 20.0
TOP = 0
BOT = 1


def pad_half_extents(size_spec: Any, rot: float = 0.0) -> Tuple[float, float]:
    if isinstance(size_spec, list) and len(size_spec) >= 2:
        shape = str(size_spec[0]).upper()
        if shape == "POLYGON" and isinstance(size_spec[1], list):
            # Extract numeric (x, y) vertex coordinates from JLCEDA polygon path [x1, y1, 'L', x2, y2, ...]
            xs: List[float] = []
            ys: List[float] = []
            nums: List[float] = []
            for tok in size_spec[1]:
                if isinstance(tok, (int, float)):
                    nums.append(float(tok))
                else:
                    # Flush current numeric run as (x, y) pairs
                    for i in range(0, len(nums) - 1, 2):
                        xs.append(nums[i])
                        ys.append(nums[i + 1])
                    nums = []
            for i in range(0, len(nums) - 1, 2):
                xs.append(nums[i])
                ys.append(nums[i + 1])
            if xs and ys:
                hw = max(4.0, (max(xs) - min(xs)) / 2.0)
                hh = max(4.0, (max(ys) - min(ys)) / 2.0)
                return hw, hh
        if len(size_spec) >= 3:
            try:
                hw, hh = float(size_spec[1]) / 2.0, float(size_spec[2]) / 2.0
                if int(round(abs(float(rot or 0.0)))) % 180 == 90:
                    hw, hh = hh, hw
                return hw, hh
            except Exception:
                pass
    return 25.0, 25.0


def seg_dist_to_rect(x1: float, y1: float, x2: float, y2: float, rx: float, ry: float, hw: float, hh: float) -> float:
    """Exact O(1) distance for axis-aligned segments to axis-aligned rectangles, with fast fallback for diagonals."""
    if abs(y1 - y2) < 1e-6:
        sx0, sx1 = (x1, x2) if x1 <= x2 else (x2, x1)
        dx = max(0.0, sx0 - (rx + hw), (rx - hw) - sx1)
        dy = max(0.0, abs(y1 - ry) - hh)
        return math.hypot(dx, dy) if (dx > 0.0 and dy > 0.0) else (dx + dy)
    if abs(x1 - x2) < 1e-6:
        sy0, sy1 = (y1, y2) if y1 <= y2 else (y2, y1)
        dx = max(0.0, abs(x1 - rx) - hw)
        dy = max(0.0, sy0 - (ry + hh), (ry - hh) - sy1)
        return math.hypot(dx, dy) if (dx > 0.0 and dy > 0.0) else (dx + dy)
    steps = max(2, int(math.hypot(x2 - x1, y2 - y1) / 5.0) + 1)
    best = 1e9
    for i in range(steps + 1):
        t = i / steps
        px = x1 + (x2 - x1) * t
        py = y1 + (y2 - y1) * t
        dx = max(abs(px - rx) - hw, 0.0)
        dy = max(abs(py - ry) - hh, 0.0)
        d = math.hypot(dx, dy)
        if d < best:
            best = d
    return best


def _point_to_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 < 1e-9:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _seg_to_seg_dist(
    ax1: float, ay1: float, ax2: float, ay2: float,
    bx1: float, by1: float, bx2: float, by2: float,
) -> float:
    def orient(px: float, py: float, qx: float, qy: float, rx: float, ry: float) -> float:
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)

    def on_seg(px: float, py: float, qx: float, qy: float, rx: float, ry: float) -> bool:
        return min(px, rx) - 1e-6 <= qx <= max(px, rx) + 1e-6 and min(py, ry) - 1e-6 <= qy <= max(py, ry) + 1e-6

    o1 = orient(ax1, ay1, ax2, ay2, bx1, by1)
    o2 = orient(ax1, ay1, ax2, ay2, bx2, by2)
    o3 = orient(bx1, by1, bx2, by2, ax1, ay1)
    o4 = orient(bx1, by1, bx2, by2, ax2, ay2)
    if (o1 * o2 < 0) and (o3 * o4 < 0):
        return 0.0
    if abs(o1) < 1e-6 and on_seg(ax1, ay1, bx1, by1, ax2, ay2):
        return 0.0
    if abs(o2) < 1e-6 and on_seg(ax1, ay1, bx2, by2, ax2, ay2):
        return 0.0
    if abs(o3) < 1e-6 and on_seg(bx1, by1, ax1, ay1, bx2, by2):
        return 0.0
    if abs(o4) < 1e-6 and on_seg(bx1, by1, ax2, ay2, bx2, by2):
        return 0.0
    return min(
        _point_to_seg_dist(ax1, ay1, bx1, by1, bx2, by2),
        _point_to_seg_dist(ax2, ay2, bx1, by1, bx2, by2),
        _point_to_seg_dist(bx1, by1, ax1, ay1, ax2, ay2),
        _point_to_seg_dist(bx2, by2, ax1, ay1, ax2, ay2),
    )


def _chamfer_right_angles(
    tracks: List[Dict[str, Any]],
    vias: List[Dict[str, Any]],
    enriched_pads: List[Dict[str, Any]],
    clearance_mil: float = 6.5,
) -> Tuple[List[Dict[str, Any]], int]:
    """Convert 90-degree elbows into collision-free 45-degree chamfered (135-degree obtuse) bends."""
    def pt_key(x: float, y: float) -> Tuple[float, float]:
        return (round(x, 1), round(y, 1))

    # Build quick pin/via anchor lookup so we never clip a vertex sitting directly on a pad or via
    anchors: Set[Tuple[float, float]] = set()
    for p in enriched_pads:
        anchors.add(pt_key(p["x"], p["y"]))
    for v in vias:
        anchors.add(pt_key(v["x"], v["y"]))

    # Copy tracks as mutable list
    segs: List[Dict[str, Any]] = [dict(t) for t in tracks]

    # Step 1: Merge collinear adjacent degree-2 segments on same (net, layer, width)
    changed = True
    while changed:
        changed = False
        adj: Dict[Tuple[str, int, Tuple[float, float]], List[int]] = defaultdict(list)
        for idx, s in enumerate(segs):
            if s.get("_dead"):
                continue
            adj[(s["net"], s["layer"], pt_key(s["x1"], s["y1"]))].append(idx)
            adj[(s["net"], s["layer"], pt_key(s["x2"], s["y2"]))].append(idx)
        for (net, lay, pk), idxs in adj.items():
            if len(idxs) != 2 or pk in anchors:
                continue
            i1, i2 = idxs
            s1, s2 = segs[i1], segs[i2]
            if s1.get("_dead") or s2.get("_dead"):
                continue
            p1 = (s1["x1"], s1["y1"]) if pt_key(s1["x2"], s1["y2"]) == pk else (s1["x2"], s1["y2"])
            p2 = (s2["x2"], s2["y2"]) if pt_key(s2["x1"], s2["y1"]) == pk else (s2["x1"], s2["y1"])
            v1x, v1y = pk[0] - p1[0], pk[1] - p1[1]
            v2x, v2y = p2[0] - pk[0], p2[1] - pk[1]
            l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
            if l1 < 0.1 or l2 < 0.1:
                continue
            dot = (v1x * v2x + v1y * v2y) / (l1 * l2)
            if dot > 0.999 and abs(s1["width"] - s2["width"]) <= 0.05:  # Collinear same direction (180° straight-through)
                s1["x1"], s1["y1"], s1["x2"], s1["y2"] = round(p1[0], 2), round(p1[1], 2), round(p2[0], 2), round(p2[1], 2)
                s2["_dead"] = True
                changed = True
                break
            if dot < -0.999:  # 0° backtrack overlap along same line -> collapse redundant stub (even across width transition)
                if l1 >= l2:
                    s1["x1"], s1["y1"], s1["x2"], s1["y2"] = round(p1[0], 2), round(p1[1], 2), round(p2[0], 2), round(p2[1], 2)
                    s2["_dead"] = True
                else:
                    s2["x1"], s2["y1"], s2["x2"], s2["y2"] = round(p2[0], 2), round(p2[1], 2), round(p1[0], 2), round(p1[1], 2)
                    s1["_dead"] = True
                changed = True
                break

    segs = [s for s in segs if not s.get("_dead")]

    def chamfer_clear(x1: float, y1: float, x2: float, y2: float, lay: int, net: str, width: float, ignore_ids: Set[int]) -> bool:
        lay_idx = TOP if lay == 1 else BOT
        req_pad = width / 2.0 + clearance_mil
        for p in enriched_pads:
            if lay_idx not in p["layers"]:
                continue
            if p.get("is_shell_ko"):
                if seg_dist_to_rect(x1, y1, x2, y2, p["x"], p["y"], p["hw"], p["hh"]) < width / 2.0 + 14.0:
                    return False
                continue
            if p.get("is_slot_tht"):
                req_slot = width / 2.0 + (15.0 if p["net"] == net else 18.0)
                if seg_dist_to_rect(x1, y1, x2, y2, p["x"], p["y"], p["hw"], p["hh"]) < req_slot:
                    return False
                continue
            if p["net"] == net:
                continue
            if seg_dist_to_rect(x1, y1, x2, y2, p["x"], p["y"], p["hw"], p["hh"]) < req_pad:
                return False
        req_via = 12.0 + width / 2.0 + clearance_mil
        for v in vias:
            if v["net"] == net:
                continue
            if _point_to_seg_dist(v["x"], v["y"], x1, y1, x2, y2) < req_via:
                return False
        for idx, other in enumerate(segs):
            if idx in ignore_ids or other.get("_dead") or other["layer"] != lay or other["net"] == net:
                continue
            req_trk = (width + other["width"]) / 2.0 + clearance_mil
            if _seg_to_seg_dist(x1, y1, x2, y2, other["x1"], other["y1"], other["x2"], other["y2"]) < req_trk:
                return False
        return True

    # Step 2: Chamfer every degree-2 right-angle elbow into a 45-degree miter
    chamfer_count = 0
    adj2: Dict[Tuple[str, int, Tuple[float, float]], List[int]] = defaultdict(list)
    for idx, s in enumerate(segs):
        adj2[(s["net"], s["layer"], pt_key(s["x1"], s["y1"]))].append(idx)
        adj2[(s["net"], s["layer"], pt_key(s["x2"], s["y2"]))].append(idx)

    new_miters: List[Dict[str, Any]] = []
    for (net, lay, pk), idxs in list(adj2.items()):
        if len(idxs) != 2 or pk in anchors:
            continue
        i1, i2 = idxs
        s1, s2 = segs[i1], segs[i2]
        if s1.get("_dead") or s2.get("_dead"):
            continue
        # Orient A -> B (=pk) -> C
        s1_end_at_b = pt_key(s1["x2"], s1["y2"]) == pk
        s2_start_at_b = pt_key(s2["x1"], s2["y1"]) == pk
        ax, ay = (s1["x1"], s1["y1"]) if s1_end_at_b else (s1["x2"], s1["y2"])
        bx, by = (s1["x2"], s1["y2"]) if s1_end_at_b else (s1["x1"], s1["y1"])
        cx, cy = (s2["x2"], s2["y2"]) if s2_start_at_b else (s2["x1"], s2["y1"])

        v1x, v1y = ax - bx, ay - by  # B -> A
        v2x, v2y = cx - bx, cy - by  # B -> C
        l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
        if l1 < 6.0 or l2 < 6.0:
            continue
        u1x, u1y = v1x / l1, v1y / l1
        u2x, u2y = v2x / l2, v2y / l2
        dot = u1x * u2x + u1y * u2y
        # Right angle (or acute < 95°)
        if abs(dot) > 0.15:
            continue

        max_d = min(l1 - 2.0, l2 - 2.0, 20.0)
        w_miter = min(s1["width"], s2["width"])
        chosen_d = None
        for cand_d in (20.0, 16.0, 12.0, 10.0, 8.0, 6.0, 5.0, 4.0):
            d = min(cand_d, max_d)
            if d < 3.5:
                continue
            b1x, b1y = round(bx + u1x * d, 2), round(by + u1y * d, 2)
            b2x, b2y = round(bx + u2x * d, 2), round(by + u2y * d, 2)
            if chamfer_clear(b1x, b1y, b2x, b2y, lay, net, w_miter, {i1, i2}):
                chosen_d = (b1x, b1y, b2x, b2y)
                break
        if chosen_d is None:
            continue

        b1x, b1y, b2x, b2y = chosen_d
        if s1_end_at_b:
            s1["x2"], s1["y2"] = b1x, b1y
        else:
            s1["x1"], s1["y1"] = b1x, b1y
        if s2_start_at_b:
            s2["x1"], s2["y1"] = b2x, b2y
        else:
            s2["x2"], s2["y2"] = b2x, b2y
        new_miters.append({
            "net": net,
            "layer": lay,
            "x1": b1x,
            "y1": b1y,
            "x2": b2x,
            "y2": b2y,
            "width": w_miter,
        })
        chamfer_count += 1

    final_tracks = [s for s in segs if math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) >= 0.2] + new_miters
    return final_tracks, chamfer_count


def _attach_stackup_meta(
    plan: Dict[str, Any],
    pads: List[Dict[str, Any]],
    board_w: float,
    board_h: float,
    layers: int = 2,
    inner_power_net: str = "auto",
) -> Dict[str, Any]:
    eff_layers = int(layers) if int(layers) in (2, 4, 6) else 2
    plan["layers"] = eff_layers
    plan["board_w"] = board_w
    plan["board_h"] = board_h
    if eff_layers >= 4:
        pwr_net = str(inner_power_net or "auto").strip()
        if pwr_net.lower() == "auto":
            rail_counts: Dict[str, int] = defaultdict(int)
            for p in pads:
                n = str(p.get("net") or "").strip()
                nu = n.upper()
                if n and nu not in ("GND", "AGND", "DGND", "PGND") and _is_power_rail(n):
                    rail_counts[n] += 1
            preferred = [k for k in rail_counts if any(tok in k.upper() for tok in ("3V3", "3.3V", "VDD_3V3", "VCC_3V3"))]
            if preferred:
                pwr_net = max(preferred, key=lambda k: rail_counts[k])
            elif rail_counts:
                top_rail, top_cnt = max(rail_counts.items(), key=lambda kv: kv[1])
                pwr_net = top_rail if top_cnt >= 4 else "GND"
            else:
                pwr_net = "GND"
        inner_planes: List[Dict[str, Any]] = [
            {"layer": 15, "net": "GND"},
            {"layer": 16, "net": pwr_net},
        ]
        if eff_layers == 6:
            inner_planes.extend([
                {"layer": 17, "net": pwr_net},
                {"layer": 18, "net": "GND"},
            ])
        plan["inner_power_net"] = pwr_net
        plan["inner_planes"] = inner_planes
    return plan


def _resolve_inner_power_net(pads: List[Dict[str, Any]], layers: int, inner_power_net: str = "auto") -> Optional[str]:
    eff_layers = layers if layers in (2, 4, 6) else 2
    if eff_layers < 4:
        return None
    pwr_net = str(inner_power_net or "auto").strip()
    if pwr_net.lower() != "auto" and pwr_net:
        return pwr_net if pwr_net.upper() != "GND" else None
    rail_counts: Dict[str, int] = defaultdict(int)
    for p in pads:
        n = str(p.get("net") or "").strip()
        nu = n.upper()
        if n and nu not in ("GND", "AGND", "DGND", "PGND") and _is_power_rail(n):
            rail_counts[n] += 1
    preferred = [k for k in rail_counts if any(tok in k.upper() for tok in ("3V3", "3.3V", "VDD_3V3", "VCC_3V3"))]
    if preferred:
        return max(preferred, key=lambda k: rail_counts[k])
    if rail_counts:
        top_rail, top_cnt = max(rail_counts.items(), key=lambda kv: kv[1])
        return top_rail if top_cnt >= 4 else None
    return None


def route_pcb_from_pads(
    pads: List[Dict[str, Any]],
    board_w: float = 2362.0,
    board_h: float = 1969.0,
    antenna_keepout_y: float = 1650.0,
    max_retries: int = 8,
    grid_mil: float = GRID_MIL,
    power_width_mil: float = 20.0,
    layers: int = 2,
    inner_power_net: str = "auto",
) -> Dict[str, Any]:
    best_plan: Optional[Dict[str, Any]] = None
    best_args: Optional[Tuple[float, List[str]]] = None
    plane_pwr = _resolve_inner_power_net(pads, layers=layers, inner_power_net=inner_power_net)
    # Detect fine-pitch multi-pin ICs (e.g. 0.4/0.5mm LQFP-48 W5500, QFN) so we skip doomed 20mil passes!
    fine_smd_cnt = 0
    for p in pads:
        if p.get("layer", 1) == 1 and p.get("net"):
            hw, hh = pad_half_extents(p.get("size"), float(p.get("rot", 0.0) or 0.0))
            if min(hw, hh) <= 8.5:
                fine_smd_cnt += 1
    if grid_mil <= 10.0:
        grid_schedule = [grid_mil]
    elif fine_smd_cnt >= 12:
        grid_schedule = [10.0]
    elif grid_mil <= 12.0:
        grid_schedule = [grid_mil]
    else:
        grid_schedule = [grid_mil, 12.0]
    for g_step in grid_schedule:
        promoted: List[str] = []
        tries = min(3, max(1, max_retries)) if (g_step > 12.0 or fine_smd_cnt >= 12) else min(5, max(1, max_retries))
        for _ in range(tries):
            plan = _route_pcb_single_pass(
                pads,
                board_w=board_w,
                board_h=board_h,
                antenna_keepout_y=antenna_keepout_y,
                promoted_nets=promoted,
                grid_mil=g_step,
                power_width_mil=power_width_mil,
                finalize_polish=False,
                plane_power_net=plane_pwr,
            )
            if best_plan is None or len(plan["failed_connections"]) < len(best_plan["failed_connections"]):
                best_plan = plan
                best_args = (g_step, list(promoted))
            if plan["passed"]:
                return _attach_stackup_meta(
                    _route_pcb_single_pass(
                        pads,
                        board_w=board_w,
                        board_h=board_h,
                        antenna_keepout_y=antenna_keepout_y,
                        promoted_nets=promoted,
                        grid_mil=g_step,
                        power_width_mil=power_width_mil,
                        finalize_polish=True,
                        plane_power_net=plane_pwr,
                    ),
                    pads,
                    board_w,
                    board_h,
                    layers=layers,
                    inner_power_net=inner_power_net,
                )
            # Rip-up-and-reroute: promote nets with failed connections to route earlier
            new_promoted = []
            for fc in plan["failed_connections"]:
                net_name = fc.split(":", 1)[0].strip()
                if net_name and net_name not in new_promoted:
                    new_promoted.append(net_name)
            for n in promoted:
                if n not in new_promoted:
                    new_promoted.append(n)
            if new_promoted == promoted:
                break
            promoted = new_promoted
    assert best_args is not None
    return _attach_stackup_meta(
        _route_pcb_single_pass(
            pads,
            board_w=board_w,
            board_h=board_h,
            antenna_keepout_y=antenna_keepout_y,
            promoted_nets=best_args[1],
            grid_mil=best_args[0],
            power_width_mil=power_width_mil,
            finalize_polish=True,
            plane_power_net=plane_pwr,
        ),
        pads,
        board_w,
        board_h,
        layers=layers,
        inner_power_net=inner_power_net,
    )


def _is_power_rail(net: str) -> bool:
    u = net.upper()
    return u in {"VBUS_5V", "VBUS", "+5V", "5V", "+3V3", "3V3", "3.3V", "VBAT", "BAT_P"} or u.startswith(("VDD_", "VCC_", "+3V3_", "+5V_"))


def _is_crystal_net(net: str) -> bool:
    u = net.upper()
    return any(tok in u for tok in ("XTAL", "OSC_IN", "OSC_OUT", "PHY_XI", "PHY_XO"))


def _route_pcb_single_pass(
    pads: List[Dict[str, Any]],
    board_w: float = 2362.0,
    board_h: float = 1969.0,
    antenna_keepout_y: float = 1650.0,
    promoted_nets: Optional[List[str]] = None,
    grid_mil: float = GRID_MIL,
    power_width_mil: float = 20.0,
    finalize_polish: bool = True,
    plane_power_net: Optional[str] = None,
) -> Dict[str, Any]:
    g_mil = float(grid_mil)
    nx = int(board_w // g_mil) + 1
    ny = int(board_h // g_mil) + 1

    # Enrich pads with half-extents and occupied layers
    enriched = []
    nets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for idx, p in enumerate(pads):
        hw, hh = pad_half_extents(p.get("size"), p.get("rot", 0.0))
        layer_id = int(p.get("layer", 1))
        layers = {TOP, BOT} if layer_id == 12 else ({BOT} if layer_id == 2 else {TOP})
        raw_shape = str(p.get("size", [""])[0]).upper() if isinstance(p.get("size"), list) and p.get("size") else ""
        is_tht_pad = (TOP in layers and BOT in layers)
        is_slot_tht = is_tht_pad and raw_shape in {"OVAL", "SLOT"}
        item = {
            "idx": idx,
            "des": p["des"],
            "num": str(p["num"]),
            "net": p.get("net") or "",
            "x": float(p["x"]),
            "y": float(p["y"]),
            "hw": hw,
            "hh": hh,
            "layers": layers,
            "is_slot_tht": is_slot_tht,
            "is_shell_ko": False,
        }
        enriched.append(item)
        if item["net"]:
            nets[item["net"]].append(item)

    # Synthesize mechanical shell-body interior keepout for connectors with >=3 OVAL/SLOT THT mounting legs
    # (e.g. Type-C 16P C165948 has two hidden NPTH plastic locator holes inside the 4 shell legs on all 4 rotations!)
    slot_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in enriched:
        if p["is_slot_tht"] and p["des"]:
            slot_groups[p["des"]].append(p)
    for des_key, spads in slot_groups.items():
        if len(spads) >= 3:
            sx0 = min(sp["x"] for sp in spads)
            sx1 = max(sp["x"] for sp in spads)
            sy0 = min(sp["y"] for sp in spads)
            sy1 = max(sp["y"] for sp in spads)
            if (sx1 - sx0) >= 60.0 and (sy1 - sy0) >= 60.0:
                enriched.append({
                    "idx": len(enriched),
                    "des": des_key,
                    "num": "__SHELL_KO__",
                    "net": "",
                    "x": (sx0 + sx1) / 2.0,
                    "y": (sy0 + sy1) / 2.0,
                    "hw": (sx1 - sx0) / 2.0,
                    "hh": (sy1 - sy0) / 2.0,
                    "layers": {TOP, BOT},
                    "is_slot_tht": False,
                    "is_shell_ko": True,
                })

    # Precompute static pad obstacle map: cell -> set of blocking net names (or "__NC__" for netless pads)
    pad_owners: List[List[List[Set[str]]]] = [[ [set() for _ in range(ny)] for _ in range(nx)] for _ in range(2)]
    pad_via_block: List[List[Set[str]]] = [[set() for _ in range(ny)] for _ in range(nx)]
    tht_via_block: List[List[bool]] = [[False] * ny for _ in range(nx)]

    for p in enriched:
        is_tht = (TOP in p["layers"] and BOT in p["layers"])
        is_slot_tht = bool(p.get("is_slot_tht"))
        is_shell_ko = bool(p.get("is_shell_ko"))
        # Slotted THT shell tabs (e.g. Type-C OVAL legs) and connector shell interiors MUST block ALL tracks
        # (including SAME-NET GND!) so GND stitch tracks never cut across thin annular rings or hidden NPTH locator pegs.
        if is_shell_ko or (is_slot_tht and p["net"] in ("", "GND")):
            owner = f"__SLOT_KO_{p['idx']}__"
        else:
            owner = p["net"] if p["net"] else f"__NC_{p['idx']}__"
        # Track clearance margin: fine-pitch SMD pads (0.4/0.5mm LQFP-48 W5500, QFN, TSOT-23-6) use tight 8.5mil halo
        # so neighbor pads never seal off adjacent fine-grid routing cells; standard pads use 14mil; THT slots use 20mil!
        is_fine_smd = (not is_tht) and (not is_shell_ko) and (min(p["hw"], p["hh"]) <= 8.5)
        margin_t = 14.0 if is_shell_ko else (20.0 if is_slot_tht else (8.5 if is_fine_smd else 14.0))
        # Via clearance margin: pad half-extent + 24mil (28mil on THT slot pads, 18mil on shell interior box)
        margin_v = 18.0 if is_shell_ko else (28.0 if is_slot_tht else (20.0 if is_fine_smd else 24.0))
        for lay in p["layers"]:
            gx0 = max(0, int(math.floor((p["x"] - p["hw"] - margin_t) / g_mil)))
            gx1 = min(nx - 1, int(math.ceil((p["x"] + p["hw"] + margin_t) / g_mil)))
            gy0 = max(0, int(math.floor((p["y"] - p["hh"] - margin_t) / g_mil)))
            gy1 = min(ny - 1, int(math.ceil((p["y"] + p["hh"] + margin_t) / g_mil)))
            for gx in range(gx0, gx1 + 1):
                for gy in range(gy0, gy1 + 1):
                    pad_owners[lay][gx][gy].add(owner)

        vx0 = max(0, int(math.floor((p["x"] - p["hw"] - margin_v) / g_mil)))
        vx1 = min(nx - 1, int(math.ceil((p["x"] + p["hw"] + margin_v) / g_mil)))
        vy0 = max(0, int(math.floor((p["y"] - p["hh"] - margin_v) / g_mil)))
        vy1 = min(ny - 1, int(math.ceil((p["y"] + p["hh"] + margin_v) / g_mil)))
        for gx in range(vx0, vx1 + 1):
            for gy in range(vy0, vy1 + 1):
                pad_via_block[gx][gy].add(owner)
                if is_tht:
                    tht_via_block[gx][gy] = True

    # Dynamic occupancy: occupied[layer][gx][gy] = net_name occupying or halo-blocking this cell
    # We track exact track owner vs halo blockers so a net can join its own tracks!
    track_owner: List[List[List[Optional[str]]]] = [[[None] * ny for _ in range(nx)] for _ in range(2)]
    halo_owners: List[List[List[Set[str]]]] = [[[set() for _ in range(ny)] for _ in range(nx)] for _ in range(2)]
    via_cells: Set[Tuple[int, int]] = set()
    via_owner: Dict[Tuple[int, int], str] = {}
    tracks_out: List[Dict[str, Any]] = []
    vias_out: List[Dict[str, Any]] = []
    failed_connections: List[str] = []

    # Safety guard: antenna_keepout_y MUST NEVER cut across actual populated signal pads on the board!
    # (When ESP32-WROOM sits at top edge with antenna overhanging the top, its pads reach up to max_pad_y.)
    max_real_pad_y = max(
        (p["y"] + p["hh"] for p in enriched if p["net"] and not p.get("is_shell_ko")),
        default=0.0,
    )
    route_keepout_y = min(board_h - 15.0, max(antenna_keepout_y, max_real_pad_y + 25.0)) if max_real_pad_y > antenna_keepout_y - 20.0 else antenna_keepout_y

    def cell_allowed(lay: int, gx: int, gy: int, net: str, allow_keepout: bool = False) -> bool:
        edge_cells = max(1, int(math.ceil(25.0 / g_mil)))
        if gx < edge_cells or gx >= nx - edge_cells or gy < edge_cells or gy >= ny - edge_cells:
            return False
        if not allow_keepout and gy * g_mil > route_keepout_y:
            return False
        po = pad_owners[lay][gx][gy]
        if po and any(o != net for o in po):
            return False
        ho = halo_owners[lay][gx][gy]
        if ho and any(o != net for o in ho):
            return False
        return True

    def via_allowed(gx: int, gy: int, net: str) -> bool:
        edge_v = max(2, int(math.ceil(40.0 / g_mil)))
        if gx < edge_v or gx >= nx - edge_v or gy < edge_v or gy >= ny - edge_v:
            return False
        if gy * g_mil > route_keepout_y - 15.0:
            return False
        if tht_via_block[gx][gy]:
            return False
        pv = pad_via_block[gx][gy]
        if pv and any(o != net for o in pv):
            return False
        if not cell_allowed(TOP, gx, gy, net) or not cell_allowed(BOT, gx, gy, net):
            return False
        # Exact circular clearance check (28mil via-to-via, 18mil via-to-foreign-track) instead of blunt 5x5 square!
        vr_via = max(1, int(math.ceil(28.0 / g_mil)))
        for dx in range(-vr_via, vr_via + 1):
            for dy in range(-vr_via, vr_via + 1):
                dist_m = math.hypot(dx, dy) * g_mil
                nx_, ny_ = gx + dx, gy + dy
                if dist_m <= 28.0 and (nx_, ny_) in via_cells:
                    return False
                if dist_m <= 16.0:
                    if not cell_allowed(TOP, nx_, ny_, net) or not cell_allowed(BOT, nx_, ny_, net):
                        return False
        return True

    def mark_track_cell(lay: int, gx: int, gy: int, net: str, wide: bool = False) -> None:
        track_owner[lay][gx][gy] = net
        # On 10-12mil grids, r=1 ALREADY guarantees 20-24mil center-to-center pitch (12-16mil copper gap >> 5mil JLCEDA rule!).
        # Using r=2 on 10mil grid forced 30mil pitch and sealed every 19.7mil W5500/USB-C pad shut!
        r = 1 if g_mil >= 10.0 else max(1, int(round(14.0 / g_mil)))
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                nx_, ny_ = gx + dx, gy + dy
                if 0 <= nx_ < nx and 0 <= ny_ < ny:
                    halo_owners[lay][nx_][ny_].add(net)
        if wide:
            rw = r + 1
            for dx, dy in ((-rw, 0), (rw, 0), (0, -rw), (0, rw)):
                nx_, ny_ = gx + dx, gy + dy
                if 0 <= nx_ < nx and 0 <= ny_ < ny:
                    halo_owners[lay][nx_][ny_].add(net)

    def mark_via_cell(gx: int, gy: int, net: str) -> None:
        via_cells.add((gx, gy))
        via_owner[(gx, gy)] = net
        # Exact circular 22mil via clearance halo (22/2 + 6 + 8/2 = 21mil to tracks) instead of oversized diamond!
        vr = max(1, int(math.ceil(21.0 / g_mil)))
        for lay in (TOP, BOT):
            for dx in range(-vr, vr + 1):
                for dy in range(-vr, vr + 1):
                    if math.hypot(dx, dy) * g_mil <= 21.0:
                        nx_, ny_ = gx + dx, gy + dy
                        if 0 <= nx_ < nx and 0 <= ny_ < ny:
                            halo_owners[lay][nx_][ny_].add(net)

    def mark_segment_cells(lay: int, x1: float, y1: float, x2: float, y2: float, net: str, wide: bool = False) -> None:
        steps = max(1, int(math.hypot(x2 - x1, y2 - y1) / (g_mil * 0.5)) + 1)
        for i in range(steps + 1):
            t = i / steps
            gx = int(round((x1 + (x2 - x1) * t) / g_mil))
            gy = int(round((y1 + (y2 - y1) * t) / g_mil))
            if 0 <= gx < nx and 0 <= gy < ny:
                mark_track_cell(lay, gx, gy, net, wide=wide)

    def segment_clear_of_foreign_pads(x1: float, y1: float, x2: float, y2: float, lay: int, net: str, trace_w: float) -> bool:
        req = trace_w / 2.0 + (4.8 if trace_w <= 6.2 else 7.2)
        req_shell = trace_w / 2.0 + 14.0
        req_slot_same = trace_w / 2.0 + 15.0
        req_slot_diff = trace_w / 2.0 + 18.0
        max_req = max(req, req_shell, req_slot_diff)
        s_min_x = (x1 if x1 < x2 else x2) - max_req
        s_max_x = (x2 if x1 < x2 else x1) + max_req
        s_min_y = (y1 if y1 < y2 else y2) - max_req
        s_max_y = (y2 if y1 < y2 else y1) + max_req
        for p in enriched:
            if lay not in p["layers"]:
                continue
            if p["x"] + p["hw"] < s_min_x or p["x"] - p["hw"] > s_max_x or p["y"] + p["hh"] < s_min_y or p["y"] - p["hh"] > s_max_y:
                continue
            if p.get("is_shell_ko"):
                if seg_dist_to_rect(x1, y1, x2, y2, p["x"], p["y"], p["hw"], p["hh"]) < req_shell:
                    return False
                continue
            if p.get("is_slot_tht"):
                # Allow terminating directly on a non-GND slotted THT pad, but NEVER pass close to any slot hole!
                if p["net"] == net and net != "GND":
                    if (abs(x1 - p["x"]) < 0.5 and abs(y1 - p["y"]) < 0.5) or (abs(x2 - p["x"]) < 0.5 and abs(y2 - p["y"]) < 0.5):
                        continue
                req_s = req_slot_same if p["net"] == net else req_slot_diff
                if seg_dist_to_rect(x1, y1, x2, y2, p["x"], p["y"], p["hw"], p["hh"]) < req_s:
                    return False
                continue
            if p["net"] == net:
                continue
            if seg_dist_to_rect(x1, y1, x2, y2, p["x"], p["y"], p["hw"], p["hh"]) < req:
                return False
        steps = max(1, int(math.hypot(x2 - x1, y2 - y1) / (g_mil * 0.5)) + 1)
        for i in range(steps + 1):
            t = i / steps
            gx = int(round((x1 + (x2 - x1) * t) / g_mil))
            gy = int(round((y1 + (y2 - y1) * t) / g_mil))
            if 0 <= gx < nx and 0 <= gy < ny:
                ho = halo_owners[lay][gx][gy]
                if ho and any(o != net for o in ho):
                    return False
        return True

    # Precompute 4-direction monotonic symmetric fanout for fine-pitch connectors (0.5mm = 19.7mil pitch)
    # Supports horizontal pin rows (bottom/top edge, rot=0/180) AND vertical pin columns (left/right edge, rot=270/90)!
    # Detect by GEOMETRY as well as by "USB" prefix so J1 / CN1 / CON1 / TYPEC1 fine-pitch connectors
    # with >= 2 sub-8mil SMD signal pads ALWAYS get clean symmetric fanout (never drop 24mil vias onto 0.5mm pads!).
    _fine_des: set = set()
    _fine_cnt: Dict[str, int] = defaultdict(int)
    for _p in enriched:
        if BOT not in _p["layers"] and _p["net"] and _p["net"] != "GND" and min(_p["hw"], _p["hh"]) <= 8.0:
            _fine_cnt[str(_p["des"])] += 1
    for _des, _cnt in _fine_cnt.items():
        _du = _des.upper()
        if _cnt >= 2 and (_du.startswith(("USB", "J", "CN", "CON", "TYPEC", "P"))):
            _fine_des.add(_des)

    usb_smd_cands = [
        p for p in enriched
        if (str(p["des"]).upper().startswith("USB") or str(p["des"]) in _fine_des)
        and BOT not in p["layers"]
        and p["net"]
        and p["net"] != "GND"
        and min(p["hw"], p["hh"]) <= 18.0
    ]
    usb_fanout_map: Dict[int, Tuple[int, int, List[Tuple[float, float, float, float, int, float]]]] = {}
    if usb_smd_cands:
        span_x = max(p["x"] for p in usb_smd_cands) - min(p["x"] for p in usb_smd_cands)
        span_y = max(p["y"] for p in usb_smd_cands) - min(p["y"] for p in usb_smd_cands)
        if span_x >= span_y:
            # Horizontal pin row (bottom or top edge)
            usb_top_pads = sorted(usb_smd_cands, key=lambda item: item["x"])
            avg_y = sum(p["y"] for p in usb_top_pads) / len(usb_top_pads)
            y_dir = 1.0 if avg_y <= board_h * 0.55 else -1.0
            edge_y = max(p["y"] + p["hh"] for p in usb_top_pads) if y_dir > 0 else min(p["y"] - p["hh"] for p in usb_top_pads)
            # On fine 10-12mil grids (e.g. dense 4L boards with W5500 above USB1), use compact 24/20mil fanout depths
            # so USB1 arms stay within 2.6mm of USB1 and NEVER shoot 6mm up into neighboring ICs!
            usb_base_off = 24.0 if g_mil <= 12.0 else 55.0
            usb_step_y = 20.0 if g_mil <= 12.0 else 40.0
            usb_mid_bump = 20.0 if g_mil <= 12.0 else 60.0
            usb_mid_side = 10.0 if g_mil <= 12.0 else 20.0
            usb_step_x = 34.0 if g_mil <= 12.0 else 58.0
            base_ty = (math.ceil((edge_y + usb_base_off) / g_mil) if y_dir > 0 else math.floor((edge_y - usb_base_off) / g_mil)) * g_mil
            mid_idx = len(usb_top_pads) // 2
            used_fanout_ys: List[Tuple[float, str]] = []
            for rank, up in enumerate(usb_top_pads):
                if rank < mid_idx:
                    depth = rank
                    ty = base_ty + y_dir * (depth * usb_step_y + (usb_mid_side if rank == mid_idx - 1 else 0.0))
                    tx = math.floor((up["x"] - (mid_idx - rank) * usb_step_x) / g_mil) * g_mil
                else:
                    depth = (len(usb_top_pads) - 1) - rank
                    ty = base_ty + y_dir * (depth * usb_step_y + (usb_mid_bump if rank == mid_idx else usb_mid_side if rank == mid_idx + 1 else 0.0))
                    tx = math.ceil((up["x"] + (rank - mid_idx + 1) * usb_step_x) / g_mil) * g_mil
                tx = max(40.0, min(board_w - 40.0, tx))
                ty = max(40.0, min(antenna_keepout_y - 40.0, ty))
                gx, gy = int(round(tx / g_mil)), int(round(ty / g_mil))
                is_vbus = _is_power_rail(up["net"])
                stem_w = 8.0 if is_vbus else 5.5
                arm_w = power_width_mil if is_vbus else 6.0
                # If nominal fanout tip lands inside a nearby component's pad halo (e.g. R1/R2 above USB1),
                # nudge (tx, ty) to the closest clear grid cell that also stays >=18mil clear of other USB fanout lanes!
                if not cell_allowed(TOP, gx, gy, up["net"], allow_keepout=True):
                    found_clear = False
                    for dy_try in (0.0, -y_dir * g_mil, y_dir * g_mil, -y_dir * 2 * g_mil, y_dir * 2 * g_mil, -y_dir * 3 * g_mil, -y_dir * 4 * g_mil):
                        for dx_try in (0.0, g_mil, -g_mil, 2 * g_mil, -2 * g_mil, 3 * g_mil, -3 * g_mil):
                            ctx = max(40.0, min(board_w - 40.0, tx + dx_try))
                            cty = max(40.0, min(antenna_keepout_y - 40.0, ty + dy_try))
                            if y_dir > 0 and cty < edge_y + 20.0:
                                continue
                            if y_dir < 0 and cty > edge_y - 20.0:
                                continue
                            cgx, cgy = int(round(ctx / g_mil)), int(round(cty / g_mil))
                            if cell_allowed(TOP, cgx, cgy, up["net"], allow_keepout=True) and segment_clear_of_foreign_pads(up["x"], cty, ctx, cty, TOP, up["net"], arm_w):
                                tx, ty, gx, gy = ctx, cty, cgx, cgy
                                found_clear = True
                                break
                        if found_clear:
                            break
                used_fanout_ys.append((ty, up["net"]))
                segs = [(up["x"], up["y"], up["x"], ty, TOP, stem_w)]
                if abs(up["x"] - tx) > 0.1:
                    segs.append((up["x"], ty, tx, ty, TOP, arm_w))
                usb_fanout_map[up["idx"]] = (gx, gy, segs)
                # Mark immediately so subsequent USB pins never nudge onto this pin's arm!
                for s in segs:
                    steps_s = max(1, int(math.hypot(s[2] - s[0], s[3] - s[1]) / (g_mil * 0.5)) + 1)
                    pad_r = max(1, int(math.ceil(14.0 / g_mil)))
                    for k in range(steps_s + 1):
                        tt = k / steps_s
                        px_s = s[0] + (s[2] - s[0]) * tt
                        py_s = s[1] + (s[3] - s[1]) * tt
                        sx = int(round(px_s / g_mil))
                        sy = int(round(py_s / g_mil))
                        if 0 <= sx < nx and 0 <= sy < ny:
                            track_owner[TOP][sx][sy] = up["net"]
                        for dgx in range(-pad_r, pad_r + 1):
                            for dgy in range(-pad_r, pad_r + 1):
                                nx_, ny_ = sx + dgx, sy + dgy
                                if 0 <= nx_ < nx and 0 <= ny_ < ny and math.hypot(nx_ * g_mil - px_s, ny_ * g_mil - py_s) <= 15.0:
                                    halo_owners[TOP][nx_][ny_].add(up["net"])
                mark_track_cell(TOP, gx, gy, up["net"], wide=False)
        else:
            # Vertical pin column (left or right edge, e.g. rot=270 or rot=90)
            usb_col_pads = sorted(usb_smd_cands, key=lambda item: item["y"])
            avg_x = sum(p["x"] for p in usb_col_pads) / len(usb_col_pads)
            x_dir = 1.0 if avg_x <= board_w * 0.5 else -1.0
            edge_x = max(p["x"] + p["hw"] for p in usb_col_pads) if x_dir > 0 else min(p["x"] - p["hw"] for p in usb_col_pads)
            base_tx = (math.ceil((edge_x + 55.0) / g_mil) if x_dir > 0 else math.floor((edge_x - 55.0) / g_mil)) * g_mil
            mid_idx = len(usb_col_pads) // 2
            used_fanout_xs: List[Tuple[float, str]] = []
            for rank, up in enumerate(usb_col_pads):
                if rank < mid_idx:
                    depth = rank
                    tx = base_tx + x_dir * (depth * 40.0 + (20.0 if rank == mid_idx - 1 else 0.0))
                    ty = math.floor((up["y"] - (mid_idx - rank) * 58.0) / g_mil) * g_mil
                else:
                    depth = (len(usb_col_pads) - 1) - rank
                    tx = base_tx + x_dir * (depth * 40.0 + (60.0 if rank == mid_idx else 20.0 if rank == mid_idx + 1 else 0.0))
                    ty = math.ceil((up["y"] + (rank - mid_idx + 1) * 58.0) / g_mil) * g_mil
                tx = max(40.0, min(board_w - 40.0, tx))
                ty = max(40.0, min(antenna_keepout_y - 40.0, ty))
                gx, gy = int(round(tx / g_mil)), int(round(ty / g_mil))
                is_vbus = _is_power_rail(up["net"])
                stem_w = 8.0 if is_vbus else 5.5
                arm_w = power_width_mil if is_vbus else 6.0
                if not cell_allowed(TOP, gx, gy, up["net"], allow_keepout=True):
                    found_clear = False
                    for dx_try in (0.0, -x_dir * g_mil, x_dir * g_mil, -x_dir * 2 * g_mil, x_dir * 2 * g_mil, -x_dir * 3 * g_mil, -x_dir * 4 * g_mil):
                        for dy_try in (0.0, g_mil, -g_mil, 2 * g_mil, -2 * g_mil, 3 * g_mil, -3 * g_mil):
                            ctx = max(40.0, min(board_w - 40.0, tx + dx_try))
                            cty = max(40.0, min(antenna_keepout_y - 40.0, ty + dy_try))
                            if x_dir > 0 and ctx < edge_x + 20.0:
                                continue
                            if x_dir < 0 and ctx > edge_x - 20.0:
                                continue
                            cgx, cgy = int(round(ctx / g_mil)), int(round(cty / g_mil))
                            if cell_allowed(TOP, cgx, cgy, up["net"], allow_keepout=True) and segment_clear_of_foreign_pads(ctx, up["y"], ctx, cty, TOP, up["net"], arm_w):
                                tx, ty, gx, gy = ctx, cty, cgx, cgy
                                found_clear = True
                                break
                        if found_clear:
                            break
                used_fanout_xs.append((tx, up["net"]))
                segs = [(up["x"], up["y"], tx, up["y"], TOP, stem_w)]
                if abs(up["y"] - ty) > 0.1:
                    segs.append((tx, up["y"], tx, ty, TOP, arm_w))
                usb_fanout_map[up["idx"]] = (gx, gy, segs)
                for s in segs:
                    steps_s = max(1, int(math.hypot(s[2] - s[0], s[3] - s[1]) / (g_mil * 0.5)) + 1)
                    pad_r = max(1, int(math.ceil(14.0 / g_mil)))
                    for k in range(steps_s + 1):
                        tt = k / steps_s
                        px_s = s[0] + (s[2] - s[0]) * tt
                        py_s = s[1] + (s[3] - s[1]) * tt
                        sx = int(round(px_s / g_mil))
                        sy = int(round(py_s / g_mil))
                        if 0 <= sx < nx and 0 <= sy < ny:
                            track_owner[TOP][sx][sy] = up["net"]
                        for dgx in range(-pad_r, pad_r + 1):
                            for dgy in range(-pad_r, pad_r + 1):
                                nx_, ny_ = sx + dgx, sy + dgy
                                if 0 <= nx_ < nx and 0 <= ny_ < ny and math.hypot(nx_ * g_mil - px_s, ny_ * g_mil - py_s) <= 15.0:
                                    halo_owners[TOP][nx_][ny_].add(up["net"])
                mark_track_cell(TOP, gx, gy, up["net"], wide=False)

        # Mark exact stem cells (radius 0 on dense fine-pitch stems) and full halo at fanout tip (gx, gy)
        for uidx, (gx, gy, segs) in usb_fanout_map.items():
            unet = enriched[uidx]["net"]
            for s in segs:
                steps_s = max(1, int(math.hypot(s[2] - s[0], s[3] - s[1]) / (g_mil * 0.5)) + 1)
                for k in range(steps_s + 1):
                    tt = k / steps_s
                    sx = int(round((s[0] + (s[2] - s[0]) * tt) / g_mil))
                    sy = int(round((s[1] + (s[3] - s[1]) * tt) / g_mil))
                    if 0 <= sx < nx and 0 <= sy < ny:
                        track_owner[TOP][sx][sy] = unet
                        halo_owners[TOP][sx][sy].add(unet)
            mark_track_cell(TOP, gx, gy, unet, wide=False)

    # 4-Sided Fine-Pitch IC Fanout (e.g., 0.4/0.5mm LQFP-48 W5500, QFN-32/48):
    # Pre-fanout each side's dense signal pads outward into staggered clear grid tips (5.5mil stems, radius-0 stem marking)
    # so adjacent 19.7mil-pitch pads NEVER seal each other off with 24mil halos!
    fine_ic_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for _p in enriched:
        _du = str(_p["des"]).upper()
        if (
            BOT not in _p["layers"]
            and _p["net"]
            and _p["net"] != "GND"
            and (not plane_power_net or _p["net"] != plane_power_net)
            and _p["idx"] not in usb_fanout_map
            and _du.startswith("U")
            and min(_p["hw"], _p["hh"]) <= 8.5
        ):
            fine_ic_groups[str(_p["des"])].append(_p)

    for _ic_des, _ic_pads in fine_ic_groups.items():
        if len(_ic_pads) < 8:
            continue
        all_ic_pads = [p for p in enriched if str(p["des"]) == _ic_des and BOT not in p["layers"]]
        ic_cx = (min(p["x"] for p in all_ic_pads) + max(p["x"] for p in all_ic_pads)) / 2.0
        ic_cy = (min(p["y"] for p in all_ic_pads) + max(p["y"] for p in all_ic_pads)) / 2.0
        ic_min_x = min(p["x"] - p["hw"] for p in all_ic_pads)
        ic_max_x = max(p["x"] + p["hw"] for p in all_ic_pads)
        ic_min_y = min(p["y"] - p["hh"] for p in all_ic_pads)
        ic_max_y = max(p["y"] + p["hh"] for p in all_ic_pads)
        sides: Dict[str, List[Dict[str, Any]]] = {"B": [], "T": [], "L": [], "R": []}
        for ip in _ic_pads:
            dx_c, dy_c = ip["x"] - ic_cx, ip["y"] - ic_cy
            if abs(dy_c) >= abs(dx_c):
                sides["T" if dy_c > 0 else "B"].append(ip)
            else:
                sides["R" if dx_c > 0 else "L"].append(ip)
        for s_key, s_pads in sides.items():
            if not s_pads:
                continue
            is_horiz = s_key in ("B", "T")
            s_pads.sort(key=(lambda it: it["x"]) if is_horiz else (lambda it: it["y"]))
            out_dir = 1.0 if s_key in ("T", "R") else -1.0
            mid_i = len(s_pads) // 2
            for rank, ip in enumerate(s_pads):
                # Fan outward symmetrically from the side center with compact staggered depths
                lat_step = 20.0
                if rank < mid_i:
                    depth = rank
                    lat_off = -(mid_i - rank) * lat_step
                else:
                    depth = (len(s_pads) - 1) - rank
                    lat_off = (rank - mid_i + 1) * lat_step
                reach = 24.0 + depth * 14.0
                if is_horiz:
                    base_y = ic_max_y if out_dir > 0 else ic_min_y
                    ty = max(36.0, min(route_keepout_y - 24.0, round((base_y + out_dir * reach) / g_mil) * g_mil))
                    tx = max(36.0, min(board_w - 36.0, round((ip["x"] + lat_off) / g_mil) * g_mil))
                else:
                    base_x = ic_max_x if out_dir > 0 else ic_min_x
                    tx = max(36.0, min(board_w - 36.0, round((base_x + out_dir * reach) / g_mil) * g_mil))
                    ty = max(36.0, min(route_keepout_y - 24.0, round((ip["y"] + lat_off) / g_mil) * g_mil))
                gx, gy = int(round(tx / g_mil)), int(round(ty / g_mil))
                if not cell_allowed(TOP, gx, gy, ip["net"], allow_keepout=True):
                    found_ic = False
                    for r_nudge in range(1, 7):
                        for ddx in range(-r_nudge, r_nudge + 1):
                            for ddy in range(-r_nudge, r_nudge + 1):
                                if max(abs(ddx), abs(ddy)) != r_nudge:
                                    continue
                                cgx, cgy = gx + ddx, gy + ddy
                                ctx, cty = cgx * g_mil, cgy * g_mil
                                if is_horiz and out_dir > 0 and cty < ic_max_y + 12.0:
                                    continue
                                if is_horiz and out_dir < 0 and cty > ic_min_y - 12.0:
                                    continue
                                if (not is_horiz) and out_dir > 0 and ctx < ic_max_x + 12.0:
                                    continue
                                if (not is_horiz) and out_dir < 0 and ctx > ic_min_x - 12.0:
                                    continue
                                if cell_allowed(TOP, cgx, cgy, ip["net"], allow_keepout=True):
                                    gx, gy, tx, ty = cgx, cgy, ctx, cty
                                    found_ic = True
                                    break
                            if found_ic:
                                break
                        if found_ic:
                            break
                if cell_allowed(TOP, gx, gy, ip["net"], allow_keepout=True):
                    if is_horiz:
                        segs = [(ip["x"], ip["y"], ip["x"], ty, TOP, 5.5)]
                        if abs(ip["x"] - tx) > 0.1:
                            segs.append((ip["x"], ty, tx, ty, TOP, 6.0))
                    else:
                        segs = [(ip["x"], ip["y"], tx, ip["y"], TOP, 5.5)]
                        if abs(ip["y"] - ty) > 0.1:
                            segs.append((tx, ip["y"], tx, ty, TOP, 6.0))
                    # CRITICAL: Verify fanout stem/arm NEVER crosses an already-placed foreign fanout track (e.g. U4 vs USB1!)
                    stem_clear = True
                    for s in segs:
                        if not segment_clear_of_foreign_pads(s[0], s[1], s[2], s[3], TOP, ip["net"], s[5]):
                            stem_clear = False
                            break
                        steps_chk = max(1, int(math.hypot(s[2] - s[0], s[3] - s[1]) / (g_mil * 0.5)) + 1)
                        for k_c in range(1, steps_chk + 1):
                            tt_c = k_c / steps_chk
                            cx_c = s[0] + (s[2] - s[0]) * tt_c
                            cy_c = s[1] + (s[3] - s[1]) * tt_c
                            if math.hypot(cx_c - ip["x"], cy_c - ip["y"]) < 18.0:
                                continue
                            sx_c, sy_c = int(round(cx_c / g_mil)), int(round(cy_c / g_mil))
                            if 0 <= sx_c < nx and 0 <= sy_c < ny:
                                ho_c = halo_owners[TOP][sx_c][sy_c]
                                if ho_c and any(o != ip["net"] for o in ho_c):
                                    stem_clear = False
                                    break
                        if not stem_clear:
                            break
                    if not stem_clear:
                        continue
                    # On 4-layer boards (where BOT is pure signal), drop odd-rank fine-pitch IC pins to BOT via
                    # so adjacent TOP channels double from 19.7mil to 39.4mil pitch!
                    entry_lay = TOP
                    if plane_power_net and (rank % 2 == 1) and via_allowed(gx, gy, ip["net"]):
                        vias_out.append({"net": ip["net"], "x": tx, "y": ty, "hole": 12, "diameter": 22})
                        mark_via_cell(gx, gy, ip["net"])
                        entry_lay = BOT
                    usb_fanout_map[ip["idx"]] = (entry_lay, gx, gy, segs)  # type: ignore[assignment]
                    for s in segs:
                        steps_s = max(1, int(math.hypot(s[2] - s[0], s[3] - s[1]) / (g_mil * 0.5)) + 1)
                        for k in range(steps_s + 1):
                            tt = k / steps_s
                            sx = int(round((s[0] + (s[2] - s[0]) * tt) / g_mil))
                            sy = int(round((s[1] + (s[3] - s[1]) * tt) / g_mil))
                            if 0 <= sx < nx and 0 <= sy < ny:
                                track_owner[TOP][sx][sy] = ip["net"]
                                halo_owners[TOP][sx][sy].add(ip["net"])
                    mark_track_cell(entry_lay, gx, gy, ip["net"], wide=False)

    def find_escape_node(p: Dict[str, Any], net: str, trace_w: float) -> Tuple[int, int, int, List[Tuple[float, float, float, float, int, float]]]:
        """Find a clean grid entry node (lay, gx, gy) and escape segment(s) from exact pad center."""
        if p["idx"] in usb_fanout_map:
            item = usb_fanout_map[p["idx"]]
            if len(item) == 4:
                return item[0], item[1], item[2], item[3]  # type: ignore[index]
            gx, gy, segs = item
            return TOP, gx, gy, segs

        # General pad escape: try nearest grid points in expanding ring (auto-neckdown to 10mil -> 6mil -> 5.2mil on fine-pitch LQFP-48/TSOT-23-6!)
        gx0 = int(round(p["x"] / g_mil))
        gy0 = int(round(p["y"] / g_mil))
        pref_layers = [BOT, TOP] if BOT in p["layers"] else [TOP]
        max_rad = max(12, int(round(240.0 / g_mil)))
        is_fine_pad = (BOT not in p["layers"]) and (min(p["hw"], p["hh"]) <= 8.5)
        if is_fine_pad:
            width_tiers = [min(trace_w, 6.0), 5.2]
        elif trace_w > 10.5:
            width_tiers = [trace_w, 10.0, 6.0]
        else:
            width_tiers = [trace_w, 6.0] if trace_w > 6.5 else [trace_w]
        for tier_idx, w_try in enumerate(width_tiers):
            rad_limit = min(4, max_rad) if (tier_idx == 0 and len(width_tiers) > 1 and not is_fine_pad) else max_rad
            for rad in range(0, rad_limit):
                cands = []
                for dx in range(-rad, rad + 1):
                    for dy in range(-rad, rad + 1):
                        if max(abs(dx), abs(dy)) != rad:
                            continue
                        gx, gy = gx0 + dx, gy0 + dy
                        dist = math.hypot(gx * g_mil - p["x"], gy * g_mil - p["y"])
                        cands.append((dist, gx, gy))
                cands.sort()
                for _, gx, gy in cands:
                    tx, ty = gx * g_mil, gy * g_mil
                    for lay in pref_layers:
                        if not cell_allowed(lay, gx, gy, net, allow_keepout=True):
                            continue
                        # Try L-bend H then V, or V then H
                        for mid in ((tx, p["y"]), (p["x"], ty)):
                            if segment_clear_of_foreign_pads(p["x"], p["y"], mid[0], mid[1], lay, net, w_try) and segment_clear_of_foreign_pads(mid[0], mid[1], tx, ty, lay, net, w_try):
                                segs = []
                                if math.hypot(mid[0] - p["x"], mid[1] - p["y"]) > 0.1:
                                    segs.append((p["x"], p["y"], mid[0], mid[1], lay, w_try))
                                if math.hypot(tx - mid[0], ty - mid[1]) > 0.1:
                                    segs.append((mid[0], mid[1], tx, ty, lay, w_try))
                                return lay, gx, gy, segs
        # Fallback: direct snap on pad's layer
        lay = next(iter(p["layers"]))
        return lay, gx0, gy0, [(p["x"], p["y"], gx0 * g_mil, gy0 * g_mil, lay, min(trace_w, 10.0))]

    def astar(start: Tuple[int, int, int], targets: Set[Tuple[int, int, int]], net: str, max_expansions: int = 25000) -> Optional[List[Tuple[int, int, int]]]:
        t_list = list(targets)
        use_exact = len(t_list) <= 12
        if not use_exact:
            min_tx = min(tx for _, tx, _ in t_list)
            max_tx = max(tx for _, tx, _ in t_list)
            min_ty = min(ty for _, _, ty in t_list)
            max_ty = max(ty for _, _, ty in t_list)

        def h(node: Tuple[int, int, int]) -> int:
            l, x, y = node
            if use_exact:
                return min(abs(x - tx) + abs(y - ty) + (3 if l != tl else 0) for tl, tx, ty in t_list) * 10
            dx = (min_tx - x) if x < min_tx else ((x - max_tx) if x > max_tx else 0)
            dy = (min_ty - y) if y < min_ty else ((y - max_ty) if y > max_ty else 0)
            return (dx + dy) * 10

        pq = [(h(start), 0, start)]
        came: Dict[Tuple[int, int, int], Optional[Tuple[int, int, int]]] = {start: None}
        g_score = {start: 0}
        expansions = 0

        while pq:
            _, g, cur = heapq.heappop(pq)
            if cur in targets:
                path = []
                n = cur
                while n is not None:
                    path.append(n)
                    n = came[n]
                path.reverse()
                return path
            if g > g_score.get(cur, 10**9):
                continue
            expansions += 1
            if expansions > max_expansions:
                return None

            l, x, y = cur
            # 4 orthogonal neighbors on same layer
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx_, ny_ = x + dx, y + dy
                nxt = (l, nx_, ny_)
                if nxt not in targets and not cell_allowed(l, nx_, ny_, net):
                    continue
                # Prefer Horizontal on TOP, Vertical on BOT
                step_cost = 10 if ((l == TOP and dy == 0) or (l == BOT and dx == 0)) else 15
                if track_owner[l][nx_][ny_] == net:
                    step_cost = 1  # reuse own net trace cheaply!
                ng = g + step_cost
                if ng < g_score.get(nxt, 10**9):
                    g_score[nxt] = ng
                    came[nxt] = cur
                    heapq.heappush(pq, (ng + h(nxt), ng, nxt))

            # Via layer switch (never place a via inside a THT drill hole! 3.5x penalty on crystal nets to keep 0-via Top Layer!)
            ol = 1 - l
            nxt_v = (ol, x, y)
            via_cost = 160 if _is_crystal_net(net) else 45
            if not tht_via_block[x][y] and (nxt_v in targets or via_allowed(x, y, net)):
                ng = g + via_cost
                if ng < g_score.get(nxt_v, 10**9):
                    g_score[nxt_v] = ng
                    came[nxt_v] = cur
                    heapq.heappush(pq, (ng + h(nxt_v), ng, nxt_v))
        return None

    def emit_seg(net: str, lay: int, x1: float, y1: float, x2: float, y2: float, w: float) -> None:
        if math.hypot(x2 - x1, y2 - y1) < 0.1:
            return
        tracks_out.append({
            "net": net,
            "layer": 1 if lay == TOP else 2,
            "x1": round(x1, 2),
            "y1": round(y1, 2),
            "x2": round(x2, 2),
            "y2": round(y2, 2),
            "width": w,
        })

    # Route order: promoted rip-up nets -> crystals (0-via Top!) -> fine-pitch USB -> auto-download/UART -> SPI -> control -> power!
    crystal_nets = [n for n in sorted(nets.keys()) if _is_crystal_net(n)]
    preferred_order = [
        "USB_CC1", "USB_CC2", "USB_DP", "USB_DN",
        "Q1_BASE", "Q2_BASE", "USB_RTS", "USB_DTR",
        "UART0_RXD", "UART0_TXD",
        "LED_ANODE", "LED_STATUS", "SENSOR_IN",
        "TFT_SCK", "TFT_MOSI", "TFT_RST", "TFT_DC", "TFT_CS", "TFT_BLK",
        "CHIP_EN", "BOOT_IO0",
    ]
    # Reserve Inner2 plane power net (+3V3 on 4/6L boards) for post-signal via-stitching (just like GND -> Inner1!)
    # so 20mil surface power buses NEVER clog signal channels and +3V3 vias never block fine-pitch IC fanout!
    skip_surface_pwr = plane_power_net if (plane_power_net and plane_power_net in nets and len(nets[plane_power_net]) >= 2) else None
    power_order = [n for n in sorted(nets.keys()) if _is_power_rail(n) and n != skip_surface_pwr]
    other_nets = [
        n for n in sorted(nets.keys())
        if n not in crystal_nets and n not in preferred_order and n not in power_order and n != "GND"
    ]
    base_order = crystal_nets + [n for n in preferred_order if n in nets and n not in crystal_nets] + other_nets + power_order
    promo = [n for n in (promoted_nets or []) if n in nets and n != "GND" and n != skip_surface_pwr]
    route_order = promo + [n for n in base_order if n not in promo]

    for net in route_order:
        plist = nets[net]
        if len(plist) < 2:
            continue
        is_power = _is_power_rail(net)
        trace_w = float(power_width_mil) if is_power else 8.0

        # Compute escape node for every pad in this net and immediately mark escape cells!
        escapes = []
        for p in plist:
            esc_w = 6.0 if str(p["des"]).upper().startswith("USB") else trace_w
            lay, gx, gy, segs = find_escape_node(p, net, esc_w)
            is_usb_fanout = p["idx"] in usb_fanout_map
            for s in segs:
                emit_seg(net, s[4], s[0], s[1], s[2], s[3], s[5])
                if not is_usb_fanout:
                    mark_segment_cells(s[4], s[0], s[1], s[2], s[3], net, wide=is_power)
            mark_track_cell(lay, gx, gy, net, wide=(is_power and not is_usb_fanout))
            escapes.append((lay, gx, gy, p))

        # Power-net decoupling-first ordering: anchor MST at primary IC (U*) so adjacent decoupling caps (C*) get shortest loops first!
        if is_power and len(escapes) > 2:
            escapes.sort(key=lambda e: (0 if str(e[3]["des"]).upper().startswith("U") else (1 if str(e[3]["des"]).upper().startswith("C") else 2), e[3]["x"], e[3]["y"]))

        # Connect pads incrementally (Prim-like MST growth; decoupling C* pads near connected ICs prioritized!)
        connected_nodes: Set[Tuple[int, int, int]] = {(escapes[0][0], escapes[0][1], escapes[0][2])}
        if TOP in escapes[0][3]["layers"] and BOT in escapes[0][3]["layers"]:
            connected_nodes.add((TOP, escapes[0][1], escapes[0][2]))
            connected_nodes.add((BOT, escapes[0][1], escapes[0][2]))
        remaining = escapes[1:]
        while remaining:
            # Pick remaining pad closest to any connected node (bias close decoupling caps C* within 15 grid steps first!)
            best_idx = 0
            best_score = 1e9
            for idx, (rl, rx, ry, rp_cand) in enumerate(remaining):
                d = min(abs(rx - cx) + abs(ry - cy) for _, cx, cy in connected_nodes)
                is_close_cap = is_power and str(rp_cand["des"]).upper().startswith("C") and (d * g_mil <= 320.0)
                score = d * 0.6 if is_close_cap else float(d)
                if score < best_score:
                    best_score = score
                    best_idx = idx
            rl, rx, ry, rp = remaining.pop(best_idx)
            start = (rl, rx, ry)
            if start in connected_nodes:
                continue
            path = astar(start, connected_nodes, net)
            if not path:
                failed_connections.append(f"{net}: {rp['des']}.{rp['num']}")
                continue

            # Compress collinear segments & emit tracks + vias
            seg_start = path[0]
            prev = path[0]
            mark_track_cell(prev[0], prev[1], prev[2], net, wide=is_power)
            connected_nodes.add(prev)
            for i in range(1, len(path)):
                cur = path[i]
                if cur[0] != prev[0]:
                    # Flush current layer segment, place via
                    emit_seg(net, seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, trace_w)
                    vias_out.append({"net": net, "x": prev[1] * g_mil, "y": prev[2] * g_mil, "hole": 12, "diameter": 24})
                    mark_via_cell(prev[1], prev[2], net)
                    seg_start = cur
                else:
                    # Check direction change
                    if i >= 2 and path[i - 2][0] == prev[0]:
                        dx1, dy1 = prev[1] - path[i - 2][1], prev[2] - path[i - 2][2]
                        dx2, dy2 = cur[1] - prev[1], cur[2] - prev[2]
                        if (dx1, dy1) != (dx2, dy2):
                            emit_seg(net, seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, trace_w)
                            seg_start = prev
                mark_track_cell(cur[0], cur[1], cur[2], net, wide=is_power)
                connected_nodes.add(cur)
                prev = cur
            emit_seg(net, seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, trace_w)
            if TOP in rp["layers"] and BOT in rp["layers"]:
                connected_nodes.add((TOP, rx, ry))
                connected_nodes.add((BOT, rx, ry))

    # 4/6-Layer Inner2 Power Plane Via-Stitching (runs AFTER signal routing, just like GND -> Inner1!)
    # Also precompute hollow centers of large 4-sided fine-pitch ICs (e.g. W5500 LQFP-48) so GND/+3V3 pads
    # on those ICs can drop short inward 5.5mil stubs + vias straight into the empty 6x6mm IC cavity!
    ic_hollow_centers: Dict[str, Tuple[float, float]] = {}
    for _ic_d in fine_ic_groups:
        _ips = [p for p in enriched if str(p["des"]) == _ic_d and BOT not in p["layers"]]
        if len(_ips) >= 20:
            ic_hollow_centers[_ic_d] = (
                (min(p["x"] for p in _ips) + max(p["x"] for p in _ips)) / 2.0,
                (min(p["y"] for p in _ips) + max(p["y"] for p in _ips)) / 2.0,
            )

    def _stitch_plane_pad_inward_or_nearby(
        pp: Dict[str, Any],
        plane_net: str,
        connected_set: Optional[Set[Tuple[int, int, int]]] = None,
    ) -> bool:
        """Connect an SMD pad on `plane_net` (GND or +3V3) to a clean via (preferring hollow IC interior first!)."""
        gx0 = int(round(pp["x"] / g_mil))
        gy0 = int(round(pp["y"] / g_mil))
        is_fine = min(pp["hw"], pp["hh"]) <= 8.5
        stub_w = 5.2 if is_fine else (8.0 if plane_net == "GND" else 10.0)
        hc = ic_hollow_centers.get(str(pp["des"]))
        max_rad = max(20, int(round(360.0 / g_mil)))
        for rad in range(1, max_rad):
            cands = []
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    if max(abs(dx), abs(dy)) != rad:
                        continue
                    gx, gy = gx0 + dx, gy0 + dy
                    if not via_allowed(gx, gy, plane_net):
                        continue
                    vx, vy = gx * g_mil, gy * g_mil
                    d_pad = math.hypot(vx - pp["x"], vy - pp["y"])
                    # Strongly bias inward into hollow LQFP-48 cavity when available!
                    if hc is not None:
                        d_hc = math.hypot(vx - hc[0], vy - hc[1])
                        score = d_pad + 0.35 * d_hc
                    else:
                        score = d_pad
                    cands.append((score, gx, gy))
            cands.sort()
            for _, gx, gy in cands:
                vx, vy = gx * g_mil, gy * g_mil
                # Prefer perpendicular-first escape out of narrow fine-pitch pad (along longer pad axis!)
                mids = ((pp["x"], vy), (vx, pp["y"])) if pp["hh"] >= pp["hw"] else ((vx, pp["y"]), (pp["x"], vy))
                for mid in mids:
                    if not (segment_clear_of_foreign_pads(pp["x"], pp["y"], mid[0], mid[1], TOP, plane_net, stub_w) and segment_clear_of_foreign_pads(mid[0], mid[1], vx, vy, TOP, plane_net, stub_w)):
                        continue
                    ok_cells = True
                    for (ax, ay, bx, by) in ((pp["x"], pp["y"], mid[0], mid[1]), (mid[0], mid[1], vx, vy)):
                        steps = max(1, int(math.hypot(bx - ax, by - ay) / (g_mil * 0.5)))
                        for s in range(1, steps + 1):
                            cx_s = ax + (bx - ax) * s / steps
                            cy_s = ay + (by - ay) * s / steps
                            if math.hypot(cx_s - pp["x"], cy_s - pp["y"]) < 14.0:
                                continue
                            cx = int(round(cx_s / g_mil))
                            cy = int(round(cy_s / g_mil))
                            if 0 <= cx < nx and 0 <= cy < ny:
                                ho = halo_owners[TOP][cx][cy]
                                if ho and any(o != plane_net for o in ho):
                                    ok_cells = False
                                    break
                        if not ok_cells:
                            break
                    if ok_cells:
                        emit_seg(plane_net, TOP, pp["x"], pp["y"], mid[0], mid[1], stub_w)
                        emit_seg(plane_net, TOP, mid[0], mid[1], vx, vy, stub_w)
                        vias_out.append({"net": plane_net, "x": vx, "y": vy, "hole": 12, "diameter": 22})
                        mark_via_cell(gx, gy, plane_net)
                        mark_segment_cells(TOP, pp["x"], pp["y"], mid[0], mid[1], plane_net, wide=False)
                        mark_segment_cells(TOP, mid[0], mid[1], vx, vy, plane_net, wide=False)
                        if connected_set is not None:
                            connected_set.add((TOP, gx, gy))
                            connected_set.add((BOT, gx, gy))
                        return True
        return False

    if skip_surface_pwr:
        pwr_connected_nodes: Set[Tuple[int, int, int]] = set()
        pwr_need_fallback: List[Dict[str, Any]] = []
        for pp in nets[skip_surface_pwr]:
            if TOP in pp["layers"] and BOT in pp["layers"]:
                pgx, pgy = int(round(pp["x"] / g_mil)), int(round(pp["y"] / g_mil))
                pwr_connected_nodes.add((TOP, pgx, pgy))
                pwr_connected_nodes.add((BOT, pgx, pgy))
                continue  # THT pad already connects directly to Inner2 plane
            if not _stitch_plane_pad_inward_or_nearby(pp, skip_surface_pwr, pwr_connected_nodes):
                pwr_need_fallback.append(pp)
        # Fallback: connect any remaining tight +3V3 SMD pad to nearest already-stitched +3V3 via via A*!
        for pp in pwr_need_fallback:
            if not pwr_connected_nodes:
                failed_connections.append(f"{skip_surface_pwr}: {pp['des']}.{pp['num']}")
                continue
            lay_e, gx_e, gy_e, segs_e = find_escape_node(pp, skip_surface_pwr, 6.0)
            path_p = astar((lay_e, gx_e, gy_e), pwr_connected_nodes, skip_surface_pwr)
            if not path_p:
                failed_connections.append(f"{skip_surface_pwr}: {pp['des']}.{pp['num']}")
                continue
            for s in segs_e:
                emit_seg(skip_surface_pwr, s[4], s[0], s[1], s[2], s[3], s[5])
            seg_start = path_p[0]
            prev = path_p[0]
            for i in range(1, len(path_p)):
                cur = path_p[i]
                if cur[0] != prev[0]:
                    emit_seg(skip_surface_pwr, seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, 8.0)
                    vias_out.append({"net": skip_surface_pwr, "x": prev[1] * g_mil, "y": prev[2] * g_mil, "hole": 12, "diameter": 22})
                    mark_via_cell(prev[1], prev[2], skip_surface_pwr)
                    seg_start = cur
                elif i >= 2 and path_p[i - 2][0] == prev[0]:
                    if (prev[1] - path_p[i - 2][1], prev[2] - path_p[i - 2][2]) != (cur[1] - prev[1], cur[2] - prev[2]):
                        emit_seg(skip_surface_pwr, seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, 8.0)
                        seg_start = prev
                mark_track_cell(cur[0], cur[1], cur[2], skip_surface_pwr, wide=False)
                pwr_connected_nodes.add(cur)
                prev = cur
            emit_seg(skip_surface_pwr, seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, 8.0)

    # Skip expensive GND stitching + 45-deg chamfering on intermediate rip-up retry passes!
    if not finalize_polish:
        return {
            "passed": len(failed_connections) == 0,
            "grid_mil": g_mil,
            "power_width_mil": power_width_mil,
            "routed_nets": len(route_order),
            "track_count": len(tracks_out),
            "chamfered_corners": 0,
            "via_count": len(vias_out),
            "gnd_stitch_vias": 0,
            "failed_connections": failed_connections,
            "tracks": tracks_out,
            "vias": vias_out,
            "gnd_pour_rect": ["R", 20, route_keepout_y, board_w - 40, route_keepout_y - 20, 0, 80],
        }

    # GND Stitching: place a clean GND via connected to every SMD GND pad (including U1.1/40/41 & USB1 GND/EH) so Bottom GND plane ties 100% of GND pads!
    # Connect clustered same-component SMD GND pads (e.g. QFN/ESP32 3x3 thermal pad array) on TOP so no via island is isolated
    gnd_pads = nets.get("GND", [])
    by_comp_gnd: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for gp in gnd_pads:
        if BOT not in gp["layers"]:
            by_comp_gnd[f"{gp['des']}:{gp['num']}"].append(gp)
    for key, cluster in by_comp_gnd.items():
        if len(cluster) > 1:
            for i in range(len(cluster)):
                for j in range(i + 1, len(cluster)):
                    a, b = cluster[i], cluster[j]
                    if math.hypot(a["x"] - b["x"], a["y"] - b["y"]) <= 80.0:
                        if segment_clear_of_foreign_pads(a["x"], a["y"], b["x"], b["y"], TOP, "GND", 8.0):
                            emit_seg("GND", TOP, a["x"], a["y"], b["x"], b["y"], 8.0)

    gnd_via_count = 0
    gnd_connected_nodes: Set[Tuple[int, int, int]] = set()
    for gp in gnd_pads:
        if BOT in gp["layers"]:
            ggx, ggy = int(round(gp["x"] / g_mil)), int(round(gp["y"] / g_mil))
            gnd_connected_nodes.add((TOP, ggx, ggy))
            gnd_connected_nodes.add((BOT, ggx, ggy))
            continue  # THT GND pad already touches Bottom/Inner1 GND pour directly!
        if _stitch_plane_pad_inward_or_nearby(gp, "GND", gnd_connected_nodes):
            gnd_via_count += 1
            continue
        # Fallback: connect via A* to nearest already-stitched GND via (never leave a fine-pitch W5500 GND pad floating!)
        if gnd_connected_nodes:
            lay_g, gx_g, gy_g, segs_g = find_escape_node(gp, "GND", 5.5)
            path_g = astar((lay_g, gx_g, gy_g), gnd_connected_nodes, "GND", max_expansions=12000)
            if path_g:
                for s in segs_g:
                    emit_seg("GND", s[4], s[0], s[1], s[2], s[3], s[5])
                seg_start = path_g[0]
                prev = path_g[0]
                for i in range(1, len(path_g)):
                    cur = path_g[i]
                    if cur[0] != prev[0]:
                        emit_seg("GND", seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, 6.0)
                        vias_out.append({"net": "GND", "x": prev[1] * g_mil, "y": prev[2] * g_mil, "hole": 12, "diameter": 22})
                        mark_via_cell(prev[1], prev[2], "GND")
                        gnd_via_count += 1
                        seg_start = cur
                    elif i >= 2 and path_g[i - 2][0] == prev[0]:
                        if (prev[1] - path_g[i - 2][1], prev[2] - path_g[i - 2][2]) != (cur[1] - prev[1], cur[2] - prev[2]):
                            emit_seg("GND", seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, 6.0)
                            seg_start = prev
                    mark_track_cell(cur[0], cur[1], cur[2], "GND", wide=False)
                    gnd_connected_nodes.add(cur)
                    prev = cur
                emit_seg("GND", seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, 6.0)

    # Espressif RF Counterpoise GND Stitching: place clean GND vias along the antenna keep-out boundary
    boundary_gy = int(round((route_keepout_y - 40.0) / g_mil))
    if 3 <= boundary_gy < ny - 3:
        for bx in range(120, int(board_w) - 100, 220):
            bgx = int(round(bx / g_mil))
            if via_allowed(bgx, boundary_gy, "GND"):
                vias_out.append({"net": "GND", "x": bgx * g_mil, "y": boundary_gy * g_mil, "hole": 12, "diameter": 22})
                mark_via_cell(bgx, boundary_gy, "GND")
                gnd_via_count += 1

    tracks_smoothed, chamfer_count = _chamfer_right_angles(tracks_out, vias_out, enriched)

    return {
        "passed": len(failed_connections) == 0,
        "grid_mil": g_mil,
        "power_width_mil": power_width_mil,
        "routed_nets": len(route_order),
        "track_count": len(tracks_smoothed),
        "chamfered_corners": chamfer_count,
        "via_count": len(vias_out),
        "gnd_stitch_vias": gnd_via_count,
        "failed_connections": failed_connections,
        "tracks": tracks_smoothed,
        "vias": vias_out,
        "gnd_pour_rect": ["R", 20, route_keepout_y, board_w - 40, route_keepout_y - 20, 0, 80],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic 2/4/6-Layer 45-deg A* PCB Router")
    parser.add_argument("--pads-json", "--input", "-i", dest="pads_json", required=True, help="JSON file containing pad geometries")
    parser.add_argument("--out", "--output", "-o", dest="out", required=True, help="Output route plan JSON")
    parser.add_argument("--width-mil", type=float, default=None, help="Board width in mil (auto-read from JSON if omitted)")
    parser.add_argument("--height-mil", type=float, default=None, help="Board height in mil (auto-read from JSON if omitted)")
    parser.add_argument("--antenna-keepout-y", type=float, default=None, help="Antenna keepout Y in mil (auto-read from JSON if omitted)")
    parser.add_argument("--layers", type=int, choices=[2, 4, 6], default=None, help="Copper layer count (2, 4, or 6; auto-reads pads JSON `layers`)")
    parser.add_argument("--inner-power-net", default=None, help="Inner2 (Layer 16) power plane net for 4/6L boards (default: auto-detect +3V3 or GND)")
    args = parser.parse_args(argv)

    raw = json.loads(Path(args.pads_json).read_text(encoding="utf-8"))
    payload = raw["parsed"]["value"] if "parsed" in raw and isinstance(raw["parsed"], dict) else raw
    pads = payload["pads"]
    comp_rot_map = {str(c.get("des", "")): float(c.get("rot", 0.0) or 0.0) for c in (payload.get("components") or []) if isinstance(c, dict)}
    for p in pads:
        if "rot" not in p and p.get("des") in comp_rot_map:
            p["rot"] = comp_rot_map[p["des"]]
    w_mil = float(args.width_mil if args.width_mil is not None else payload.get("board_w", 2362.0))
    h_mil = float(args.height_mil if args.height_mil is not None else payload.get("board_h", 1969.0))
    ant_y = float(args.antenna_keepout_y if args.antenna_keepout_y is not None else payload.get("antenna_keepout_y", max(400.0, h_mil - 420.0)))
    layers = int(args.layers if args.layers is not None else payload.get("layers", 2))
    inner_pwr = str(args.inner_power_net if args.inner_power_net is not None else payload.get("inner_power_net", "auto"))
    plan = route_pcb_from_pads(pads, w_mil, h_mil, ant_y, layers=layers, inner_power_net=inner_pwr)
    Path(args.out).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {k: plan[k] for k in ("passed", "layers", "routed_nets", "track_count", "chamfered_corners", "via_count", "gnd_stitch_vias", "failed_connections") if k in plan}
    if plan.get("inner_planes"):
        summary["inner_planes"] = plan["inner_planes"]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if plan["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
