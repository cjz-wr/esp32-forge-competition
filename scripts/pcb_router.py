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
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

GRID_MIL = 20.0
TOP = 0
BOT = 1
IN2 = 2  # 6-Layer Inner2 (JLCEDA Layer 16) shielded signal expressway between L15(GND) and L17(+3V3)!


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
    only_nets: Optional[Set[str]] = None,
    merge_only: Optional[Set[str]] = None,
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
            if s.get("_dead") or (only_nets is not None and s["net"] not in only_nets) or (
                    merge_only is not None and s["net"] not in merge_only):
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
        lay_idx = TOP if lay == 1 else (BOT if lay == 2 else IN2)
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
        for v in vias:
            if v["net"] == net:
                continue
            via_rad = float(v.get("diameter", 20.0) or 20.0) * 0.5
            req_via = via_rad + width / 2.0 + clearance_mil
            if _point_to_seg_dist(v["x"], v["y"], x1, y1, x2, y2) < req_via:
                return False
        for idx, other in enumerate(segs + new_miters):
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
        if only_nets is not None and s["net"] not in only_nets:
            continue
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
        if l1 < 4.5 or l2 < 4.5:
            continue
        u1x, u1y = v1x / l1, v1y / l1
        u2x, u2y = v2x / l2, v2y / l2
        dot = u1x * u2x + u1y * u2y
        # Right angle (or acute < 95°)
        if abs(dot) > 0.15:
            continue

        max_d = min(l1 - 1.5, l2 - 1.5, 20.0)
        w_miter = min(s1["width"], s2["width"])
        chosen_d = None
        for cand_d in (20.0, 16.0, 12.0, 10.0, 8.0, 6.0, 5.0, 4.0, 3.0):
            d = min(cand_d, max_d)
            if d < 2.8:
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
        pwr_nets = _resolve_inner_power_nets(pads, layers=eff_layers, inner_power_net=inner_power_net)
        pwr1 = pwr_nets[0] if pwr_nets else "GND"
        if eff_layers == 6:
            # Gold-standard 6-Layer EMI/SI stackup (Sig / GND / Sig / PWR / GND / Sig):
            # L1=Top Signal, L15=GND, L16=Inner2 Signal (shielded!), L17=Primary Power (+3V3), L18=GND, L2=Bottom Signal
            inner_planes: List[Dict[str, Any]] = [
                {"layer": 15, "net": "GND"},
                {"layer": 17, "net": pwr1},
                {"layer": 18, "net": "GND"},
            ]
            plan["signal_layers"] = [1, 16, 2]
        else:
            inner_planes = [
                {"layer": 15, "net": "GND"},
                {"layer": 16, "net": pwr1},
            ]
            plan["signal_layers"] = [1, 2]
        plan["inner_power_net"] = pwr1
        plan["inner_power_nets"] = [pwr1] if (eff_layers == 6 and pwr1 != "GND") else list(pwr_nets)
        plan["inner_planes"] = inner_planes
    else:
        plan["signal_layers"] = [1, 2]
    return plan


def _resolve_inner_power_nets(pads: List[Dict[str, Any]], layers: int, inner_power_net: str = "auto") -> List[str]:
    eff_layers = layers if layers in (2, 4, 6) else 2
    if eff_layers < 4:
        return []
    rail_counts: Dict[str, int] = defaultdict(int)
    for p in pads:
        n = str(p.get("net") or "").strip()
        nu = n.upper()
        if n and nu not in ("GND", "AGND", "DGND", "PGND") and _is_power_rail(n):
            rail_counts[n] += 1

    pwr_spec = str(inner_power_net or "auto").strip()
    primary: Optional[str] = None
    explicit_list: List[str] = []
    if pwr_spec.lower() != "auto" and pwr_spec:
        for tok in pwr_spec.split(","):
            t = tok.strip()
            if t and t.upper() != "GND" and t not in explicit_list:
                explicit_list.append(t)
        if explicit_list:
            primary = explicit_list[0]
    else:
        preferred = [k for k in rail_counts if any(tok in k.upper() for tok in ("3V3", "3.3V", "VDD_3V3", "VCC_3V3"))]
        if preferred:
            primary = max(preferred, key=lambda k: rail_counts[k])
        elif rail_counts:
            top_rail, top_cnt = max(rail_counts.items(), key=lambda kv: kv[1])
            primary = top_rail if top_cnt >= 4 else None

    if not primary:
        return []
    # Both 4L (L16=pwr1) and 6L (L15=GND, L16=Inner2 Signal, L17=pwr1, L18=GND) dedicate 1 solid inner power plane
    # so 6L gains a full shielded 3rd signal layer on L16 instead of wasting a whole copper plane on a tiny 3-pad rail!
    return [primary]


def _resolve_inner_power_net(pads: List[Dict[str, Any]], layers: int, inner_power_net: str = "auto") -> Optional[str]:
    nets_list = _resolve_inner_power_nets(pads, layers=layers, inner_power_net=inner_power_net)
    return nets_list[0] if nets_list else None


def _parse_layer_token(tok: Any) -> Optional[int]:
    if tok is None:
        return None
    s = str(tok).strip().upper()
    if not s or s in ("ANY", "AUTO", "*"):
        return None
    if s in ("1", "L1", "TOP", "T"):
        return TOP
    if s in ("2", "L2", "BOT", "BOTTOM", "B"):
        return BOT
    if s in ("16", "L16", "IN2", "INNER2"):
        return IN2
    return None


def parse_waypoints_spec(raw: Optional[str]) -> Dict[str, List[Tuple[float, float, Optional[int]]]]:
    """Parse AI-guided surgical waypoints from compact CLI string or JSON string/file.
    CLI format: "SPI_SCK:1320,2240,L2->1720,620,L2;AMP_CTRL:1200,2180"
    JSON format: {"SPI_SCK": [[1320, 2240, "L2"], [1720, 620, 2]]}
    """
    out: Dict[str, List[Tuple[float, float, Optional[int]]]] = {}
    if not raw or not str(raw).strip():
        return out
    text = str(raw).strip()
    p_cand = Path(text)
    if text.endswith(".json") and p_cand.exists():
        text = p_cand.read_text(encoding="utf-8-sig").strip()
    if text.startswith("{"):
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("--waypoints JSON must be an object mapping net_name -> [[x_mil, y_mil, optional_layer], ...]")
        for net_k, pts in data.items():
            if not isinstance(pts, list):
                continue
            parsed_pts: List[Tuple[float, float, Optional[int]]] = []
            for pt in pts:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    parsed_pts.append((float(pt[0]), float(pt[1]), _parse_layer_token(pt[2]) if len(pt) >= 3 else None))
                elif isinstance(pt, dict) and "x" in pt and "y" in pt:
                    parsed_pts.append((float(pt["x"]), float(pt["y"]), _parse_layer_token(pt.get("layer"))))
            if parsed_pts:
                out[str(net_k).strip()] = parsed_pts
        return out
    for entry in text.split(";"):
        entry = entry.strip()
        if not entry or ":" not in entry:
            continue
        net_k, pts_str = entry.split(":", 1)
        net_k = net_k.strip()
        parsed_pts = []
        for seg in pts_str.split("->"):
            parts = [x.strip() for x in seg.split(",") if x.strip()]
            if len(parts) >= 2:
                parsed_pts.append((float(parts[0]), float(parts[1]), _parse_layer_token(parts[2]) if len(parts) >= 3 else None))
        if net_k and parsed_pts:
            out[net_k] = parsed_pts
    return out


def surgical_patch_route_plan(
    pads: List[Dict[str, Any]],
    base_plan: Dict[str, Any],
    *,
    board_w: float = 2362.0,
    board_h: float = 1969.0,
    antenna_keepout_y: float = 1650.0,
    rip_nets: Optional[List[str]] = None,
    prioritize_nets: Optional[List[str]] = None,
    net_waypoints: Optional[Dict[str, List[Tuple[float, float, Optional[int]]]]] = None,
    auto_rip: bool = False,
    polish_all_on_success: bool = False,
    layers: Optional[int] = None,
    inner_power_net: str = "auto",
    allow_microvia: bool = False,
) -> Dict[str, Any]:
    """Incremental AI-Guided Surgical Patch (<2s): locks 95-98% untouched nets from `base_plan`,
    rips ONLY the failed nets + AI-selected blocking nets (`rip_nets`), and routes `prioritize_nets`
    first (optionally guided through AI `net_waypoints`) with 100% deterministic DRC collision checking!
    """
    eff_layers = int(layers if layers is not None else base_plan.get("layers", 2))
    if int(base_plan.get("layers", eff_layers)) != eff_layers:
        raise ValueError("Stackup changed: rebuild the full route instead of patching")
    eff_grid = float(base_plan.get("grid_mil", 10.0))
    eff_pw = float(base_plan.get("power_width_mil", 20.0))
    plane_pwrs = _resolve_inner_power_nets(pads, layers=eff_layers, inner_power_net=inner_power_net)
    plane_pwr_set = set(plane_pwrs)

    failed_nets: List[str] = []
    priority_plane_pads: Set[str] = set()
    for fc in (base_plan.get("failed_connections") or []):
        parts_fc = str(fc).split(":", 1)
        net_n = parts_fc[0].strip()
        pad_tag = parts_fc[1].strip() if len(parts_fc) > 1 else ""
        if net_n in ("GND",) or net_n in plane_pwr_set:
            if pad_tag:
                priority_plane_pads.add(f"{net_n}:{pad_tag}")
            if net_n not in failed_nets:
                failed_nets.append(net_n)
        elif net_n and net_n not in failed_nets:
            failed_nets.append(net_n)

    rip_list: List[str] = []
    for n in (prioritize_nets or []):
        n_s = str(n).strip()
        if n_s and n_s not in rip_list:
            rip_list.append(n_s)
    for n in failed_nets:
        if n not in rip_list:
            rip_list.append(n)
    for n in (net_waypoints or {}).keys():
        if n not in rip_list:
            rip_list.append(n)
    for n in (rip_nets or []):
        n_s = str(n).strip()
        if n_s and n_s not in rip_list:
            rip_list.append(n_s)
    if auto_rip or (not rip_nets and not prioritize_nets and not net_waypoints):
        diag_list = base_plan.get("congestion_diagnosis") or []
        added_auto = 0
        for item in diag_list:
            for bnet in (item.get("blocking_nets") or []):
                if bnet and bnet != "GND" and bnet not in plane_pwr_set and bnet not in rip_list:
                    rip_list.append(bnet)
                    added_auto += 1
                    if added_auto >= 3:
                        break
            if added_auto >= 3:
                break

    rip_set: Set[str] = set(rip_list)
    promo_order: List[str] = [n for n in rip_list if n != "GND" and n not in plane_pwr_set]

    patched = _route_pcb_single_pass(
        pads,
        board_w=board_w,
        board_h=board_h,
        antenna_keepout_y=antenna_keepout_y,
        promoted_nets=promo_order,
        priority_plane_pads=priority_plane_pads,
        grid_mil=eff_grid,
        power_width_mil=eff_pw,
        polish_failed_pass=True,
        plane_power_nets=plane_pwrs,
        layers=eff_layers,
        allow_microvia=allow_microvia,
        seed_plan=base_plan,
        polish_all_on_success=polish_all_on_success,
        rip_nets=rip_set,
        net_waypoints=net_waypoints,
    )
    patched["surgical_patch"] = {
        "ripped_nets": rip_list,
        "prioritized_nets": promo_order[:len(prioritize_nets or failed_nets)],
        "waypoints_used": sorted((net_waypoints or {}).keys()),
        "failed_before": len(base_plan.get("failed_connections") or []),
        "failed_after": len(patched.get("failed_connections") or []),
    }
    return _attach_stackup_meta(
        patched,
        pads,
        board_w,
        board_h,
        layers=eff_layers,
        inner_power_net=inner_power_net,
    )


def refine_local_routes(pads, plan, **options):
    """Try finer search lattices without reducing copper widths or clearance."""
    best = plan
    history = []
    for mode, step in (("escape", 6), ("unblock", 6), ("finish", 5)):
        failures = best.get("failed_connections", [])
        if best.get("passed") or not 1 <= len(failures) <= 4:
            break
        failed = list(dict.fromkeys(f.split(":", 1)[0].strip() for f in failures))
        priority = list(reversed(failed)) if mode == "escape" else failed[:]
        if mode == "unblock":
            planes = {p["net"] for p in best.get("inner_planes", [])} | {"GND"}
            for item in best.get("congestion_diagnosis", []):
                # Limit the disturbed area to one additional signal per obstruction.
                for net in reversed(item.get("blocking_nets", [])):
                    if net and net not in planes and net not in priority:
                        priority.append(net)
                        break
        grid = min(step, best.get("grid_mil", 10))
        candidate = surgical_patch_route_plan(
            pads, dict(best, grid_mil=grid), prioritize_nets=priority,
            polish_all_on_success=True, **options)
        after = candidate["failed_connections"]
        accepted = (len(after) < len(failures) and candidate["passed"] == (not after)
                    and candidate["layers"] == best["layers"])
        history.append(dict(mode=mode, grid_mil=grid, priority=priority,
                            before=len(failures), after=len(after), accepted=accepted))
        if accepted:
            best = candidate
    return dict(best, repair_history=history) if history else best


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
    allow_microvia: bool = False,
) -> Dict[str, Any]:
    best_plan: Optional[Dict[str, Any]] = None
    best_args: Optional[Tuple[float, List[str], Set[str]]] = None
    plane_pwrs = _resolve_inner_power_nets(pads, layers=layers, inner_power_net=inner_power_net)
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
    t_route_start = time.time()
    for g_step in grid_schedule:
        promoted: List[str] = []
        priority_plane_pads: Set[str] = set()
        tries = min(3, max(1, max_retries)) if g_step > 12.0 else min(5, max(1, max_retries))
        prev_best_fail = 10**9
        no_improve_streak = 0
        for pass_idx in range(tries):
            plan = _route_pcb_single_pass(
                pads,
                board_w=board_w,
                board_h=board_h,
                antenna_keepout_y=antenna_keepout_y,
                promoted_nets=promoted,
                priority_plane_pads=priority_plane_pads,
                grid_mil=g_step,
                power_width_mil=power_width_mil,
                polish_failed_pass=False,
                plane_power_nets=plane_pwrs,
                layers=layers,
                allow_microvia=allow_microvia,
            )
            cur_fail = len(plan["failed_connections"])
            if best_plan is None or cur_fail < len(best_plan["failed_connections"]):
                best_plan = plan
                best_args = (g_step, list(promoted), set(priority_plane_pads))
            if cur_fail < prev_best_fail:
                prev_best_fail = cur_fail
                no_improve_streak = 0
            else:
                no_improve_streak += 1
            if plan["passed"]:
                return _attach_stackup_meta(
                    plan,
                    pads,
                    board_w,
                    board_h,
                    layers=layers,
                    inner_power_net=inner_power_net,
                )
            # Fast-stop guard: stop burning minutes when consecutive rip-up passes stop reducing failures or time budget expires!
            # When actively converging near zero failures (<= 12 fails & still improving), grant up to 110s so the last rip-up pass can hit 0!
            time_budget = 110.0 if (cur_fail <= 12 and no_improve_streak == 0) else 45.0
            if no_improve_streak >= 2 or (pass_idx >= 1 and (time.time() - t_route_start) > time_budget):
                break
            # Rip-up-and-reroute: promote failed signal nets AND failed plane-stitch pads (inner power rails & GND)!
            new_promoted = []
            new_plane_pads = set(priority_plane_pads)
            for fc in plan["failed_connections"]:
                parts_fc = fc.split(":", 1)
                net_name = parts_fc[0].strip()
                pad_tag = parts_fc[1].strip() if len(parts_fc) > 1 else ""
                if pad_tag and (net_name == "GND" or net_name in plane_pwrs):
                    new_plane_pads.add(f"{net_name}:{pad_tag}")
                elif net_name and net_name not in new_promoted:
                    new_promoted.append(net_name)
            for n in promoted:
                if n not in new_promoted:
                    new_promoted.append(n)
            if new_promoted == promoted and new_plane_pads == priority_plane_pads:
                break
            promoted = new_promoted
            priority_plane_pads = new_plane_pads
    assert best_args is not None
    final_plan = _attach_stackup_meta(
        _route_pcb_single_pass(
            pads,
            board_w=board_w,
            board_h=board_h,
            antenna_keepout_y=antenna_keepout_y,
            promoted_nets=best_args[1],
            priority_plane_pads=best_args[2],
            grid_mil=best_args[0],
            power_width_mil=power_width_mil,
            polish_failed_pass=True,
            plane_power_nets=plane_pwrs,
            layers=layers,
            allow_microvia=allow_microvia,
        ),
        pads,
        board_w,
        board_h,
        layers=layers,
        inner_power_net=inner_power_net,
    )
    # Automatic ~1s local surgical patch rescue when 1..4 connections remain blocked by specific routed nets!
    if not final_plan["passed"] and 0 < len(final_plan.get("failed_connections") or []) <= 4 and final_plan.get("congestion_diagnosis"):
        try:
            cand_patch = surgical_patch_route_plan(
                pads,
                final_plan,
                board_w=board_w,
                board_h=board_h,
                antenna_keepout_y=antenna_keepout_y,
                auto_rip=True,
                layers=layers,
                inner_power_net=inner_power_net,
                allow_microvia=allow_microvia,
            )
            if cand_patch.get("passed") or len(cand_patch.get("failed_connections") or []) < len(final_plan.get("failed_connections") or []):
                final_plan = cand_patch
        except Exception:
            pass
    return final_plan


def _is_power_rail(net: str) -> bool:
    u = net.upper()
    return u in {
        "VBUS_5V", "VBUS", "+5V", "5V", "+3V3", "3V3", "3.3V",
        "+1V8", "1V8", "1.8V", "+4V", "4V", "VBAT", "VBAT_4V", "BAT_P",
    } or u.startswith(("VDD_", "VCC_", "+3V3_", "+5V_", "+1V8_", "+4V_", "VBAT_"))


def _is_crystal_net(net: str) -> bool:
    u = net.upper()
    return any(tok in u for tok in ("XTAL", "OSC_IN", "OSC_OUT", "PHY_XI", "PHY_XO"))


def _route_pcb_single_pass(
    pads: List[Dict[str, Any]],
    board_w: float = 2362.0,
    board_h: float = 1969.0,
    antenna_keepout_y: float = 1650.0,
    promoted_nets: Optional[List[str]] = None,
    priority_plane_pads: Optional[Set[str]] = None,
    grid_mil: float = GRID_MIL,
    power_width_mil: float = 20.0,
    polish_failed_pass: bool = True,
    plane_power_net: Optional[str] = None,
    plane_power_nets: Optional[List[str]] = None,
    layers: int = 2,
    allow_microvia: bool = False,
    seed_plan: Optional[Dict[str, Any]] = None,
    polish_all_on_success: bool = False,
    rip_nets: Optional[Set[str]] = None,
    net_waypoints: Optional[Dict[str, List[Tuple[float, float, Optional[int]]]]] = None,
) -> Dict[str, Any]:
    g_mil = float(grid_mil)
    is_6l = int(layers) >= 6
    n_sig_layers = 3 if is_6l else 2
    sig_layer_ids = (TOP, BOT, IN2) if is_6l else (TOP, BOT)
    use_6l_microvia = is_6l and bool(allow_microvia)
    is_surgical_patch = seed_plan is not None and rip_nets is not None
    rip_net_set: Set[str] = set(rip_nets or ())
    nx = int(board_w // g_mil) + 1
    ny = int(board_h // g_mil) + 1

    # Enrich pads with half-extents and occupied layers
    enriched = []
    nets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for idx, p in enumerate(pads):
        hw, hh = pad_half_extents(p.get("size"), p.get("rot", 0.0))
        layer_id = int(p.get("layer", 1))
        if layer_id == 12:
            pad_layers = set(sig_layer_ids)
        elif layer_id == 2:
            pad_layers = {BOT}
        else:
            pad_layers = {TOP}
        raw_shape = str(p.get("size", [""])[0]).upper() if isinstance(p.get("size"), list) and p.get("size") else ""
        is_tht_pad = (TOP in pad_layers and BOT in pad_layers)
        is_slot_tht = is_tht_pad and (raw_shape in {"OVAL", "SLOT"} or str(p.get("num", "")).upper() == "NPTH")
        item = {
            "idx": idx,
            "des": p["des"],
            "num": str(p["num"]),
            "net": p.get("net") or "",
            "x": float(p["x"]),
            "y": float(p["y"]),
            "hw": hw,
            "hh": hh,
            "layers": pad_layers,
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
                    "layers": set(sig_layer_ids),
                    "is_slot_tht": False,
                    "is_shell_ko": True,
                })

    # Precompute static pad obstacle map: cell -> set of blocking net names (or "__NC__" for netless pads)
    pad_owners: List[List[List[Set[str]]]] = [[[set() for _ in range(ny)] for _ in range(nx)] for _ in range(n_sig_layers)]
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
        # Track clearance margin: 6L uses JLCPCB free 4mil trace/space (5.2mil fine-pad halo),
        # while keeping free 12/18mil via halo (16.5mil) unless --microvia is explicitly enabled (12.5mil)!
        is_fine_smd = (not is_tht) and (not is_shell_ko) and (min(p["hw"], p["hh"]) <= 8.5)
        margin_t = 14.0 if is_shell_ko else (20.0 if is_slot_tht else ((5.2 if is_6l else 8.5) if is_fine_smd else 14.0))
        margin_v = 18.0 if is_shell_ko else (28.0 if is_slot_tht else ((12.5 if use_6l_microvia else (16.5 if is_6l else 20.0)) if is_fine_smd else 24.0))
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

    # Dynamic occupancy: track_owner, halo_owners, wide_track_cells, and O(1) via_wide_halo (for wide power rails)
    track_owner: List[List[List[Optional[str]]]] = [[[None] * ny for _ in range(nx)] for _ in range(n_sig_layers)]
    halo_owners: List[List[List[Set[str]]]] = [[[set() for _ in range(ny)] for _ in range(nx)] for _ in range(n_sig_layers)]
    wide_track_cells: List[List[List[Optional[str]]]] = [[[None] * ny for _ in range(nx)] for _ in range(n_sig_layers)]
    via_wide_halo: List[List[Set[str]]] = [[set() for _ in range(ny)] for _ in range(nx)]
    via_cells: Set[Tuple[int, int]] = set()
    via_owner: Dict[Tuple[int, int], str] = {}
    via_buckets: Dict[Tuple[int, int], List[Tuple[str, float, float]]] = defaultdict(list)
    track_buckets: Dict[Tuple[int, int], List[Tuple[str, float, float, float, float, float]]] = defaultdict(list)
    tracks_out: List[Dict[str, Any]] = []
    vias_out: List[Dict[str, Any]] = []
    failed_connections: List[str] = []

    # Soft Top-layer Pin-Escape Protection Corridor for multi-pin SMD modules/ICs (>=8 pads, e.g. ESP32-WROOM / LQFP / FPC):
    # Deepens to 60 mil (with 3-cell-wide throat) on large >=20-pad modules so neighbor nets NEVER slide sideways
    # across an unrouted bottom/side pin mouth and drop a via directly in front of it!
    escape_corridor: List[List[Optional[Set[str]]]] = [[None] * ny for _ in range(nx)]
    _smd_by_des: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for _p in enriched:
        if BOT not in _p["layers"] and not _p.get("is_shell_ko") and _p.get("des"):
            _smd_by_des[str(_p["des"])].append(_p)
    for _cdes, _cpads in _smd_by_des.items():
        if len(_cpads) < 8:
            continue
        _is_big_mod = len(_cpads) >= 20
        _corr_steps = (6 if _is_big_mod else 3) if g_mil <= 12.0 else (4 if _is_big_mod else 2)
        _cx = (min(_p["x"] for _p in _cpads) + max(_p["x"] for _p in _cpads)) * 0.5
        _cy = (min(_p["y"] for _p in _cpads) + max(_p["y"] for _p in _cpads)) * 0.5
        for _p in _cpads:
            _pnet = _p["net"]
            if not _pnet or _pnet == "GND":
                continue
            _dx, _dy = _p["x"] - _cx, _p["y"] - _cy
            if abs(_dy) >= abs(_dx):
                _ox, _oy = 0, (1 if _dy >= 0 else -1)
                _edge_px = _p["x"]
                _edge_py = _p["y"] + _oy * (_p["hh"] + 6.0)
            else:
                _ox, _oy = (1 if _dx >= 0 else -1), 0
                _edge_px = _p["x"] + _ox * (_p["hw"] + 6.0)
                _edge_py = _p["y"]
            _bgx = int(round(_edge_px / g_mil))
            _bgy = int(round(_edge_py / g_mil))
            for _step in range(1, _corr_steps + 1):
                _lat_offs = (-1, 0, 1) if (_is_big_mod and g_mil <= 12.0 and _step <= 4) else (0,)
                for _lo in _lat_offs:
                    _cgx = _bgx + _ox * _step + (_lo if _ox == 0 else 0)
                    _cgy = _bgy + _oy * _step + (_lo if _oy == 0 else 0)
                    if 0 <= _cgx < nx and 0 <= _cgy < ny:
                        _cur_ec = escape_corridor[_cgx][_cgy]
                        if _cur_ec is None:
                            escape_corridor[_cgx][_cgy] = {_pnet}
                        else:
                            _cur_ec.add(_pnet)

    # Safety guard: antenna_keepout_y MUST NEVER cut across actual populated signal pads on the board!
    # (When ESP32-WROOM sits at top edge with antenna overhanging the top, its pads reach up to max_pad_y.)
    max_real_pad_y = max(
        (p["y"] + p["hh"] for p in enriched if p["net"] and not p.get("is_shell_ko")),
        default=0.0,
    )
    route_keepout_y = min(board_h - 15.0, max(antenna_keepout_y, max_real_pad_y + 25.0)) if max_real_pad_y > antenna_keepout_y - 20.0 else antenna_keepout_y

    # JLCPCB process-aware via & trace dimensions (verified against live 2026 JLCPCB 6L CAM rules!):
    # - 6-Layer FREE-COUPON default (`allow_microvia=False`): 12mil/18mil (0.30/0.46mm) vias -> ZERO TG155/4-wire surcharge!
    #   Still enjoys FREE 4.0mil/4.8mil traces & dual inner power planes (L16/L17)!
    # - 6-Layer PAID microvia mode (`--microvia`): 8mil/14mil (0.20/0.35mm) vias + 6/12mil VIP (for 0.35mm QFN / BGA)
    # - 4-Layer free process: 12mil/20mil (0.30/0.50mm) vias + 5.2mil fine stems / 5.8mil signals
    # - 2-Layer free process: 12mil/22mil vias + 8.0mil signals
    via_hole = 8 if use_6l_microvia else 12
    via_od = 14 if use_6l_microvia else (18 if is_6l else (20 if g_mil <= 10.5 else 22))
    via_r = via_od * 0.5
    via_to_via_clr = 18.5 if use_6l_microvia else (23.0 if is_6l else (26.5 if via_od <= 20 else 28.0))
    clr_fine = 4.2 if is_6l else 6.15
    clr_via_track = 4.2 if is_6l else 6.05
    fine_stem_w = 4.0 if is_6l else 5.2
    sig_w_fine = 4.8 if is_6l else 5.8
    eff_power_w = min(float(power_width_mil), 12.0 if is_6l else 15.0) if g_mil <= 10.5 else float(power_width_mil)
    wide_via_clr = via_r + eff_power_w / 2.0 + (4.5 if is_6l else 6.5)

    # Resolve active inner power plane rails early so USB & fine-pitch IC fanout know BOT is pure signal!
    _raw_plane_pwrs: List[str] = []
    if plane_power_nets:
        _raw_plane_pwrs.extend(plane_power_nets)
    elif plane_power_net:
        _raw_plane_pwrs.append(plane_power_net)
    skip_surface_pwrs: List[str] = [
        pn for pn in dict.fromkeys(_raw_plane_pwrs)
        if pn and pn != "GND" and pn in nets and len(nets[pn]) >= 2
    ]
    skip_surface_pwr_set: Set[str] = set(skip_surface_pwrs)
    has_inner_planes = bool(skip_surface_pwrs) or is_6l

    # Clearance geometry is constant for a pass. Occupancy remains live.
    edge_cells = max(1, math.ceil(25.0 / g_mil))
    edge_v = max(2, math.ceil(40.0 / g_mil))
    sig_via_clr = 12.2 if use_6l_microvia else (14.2 if is_6l else (15.0 if g_mil <= 10.5 else 21.0))
    vr_via = max(2, int(math.ceil(max(via_to_via_clr, wide_via_clr) / g_mil)))
    via_offsets = [(dx, dy, math.hypot(dx, dy) * g_mil)
                   for dx in range(-vr_via, vr_via + 1)
                   for dy in range(-vr_via, vr_via + 1)]

    def cell_allowed(lay: int, gx: int, gy: int, net: str, allow_keepout: bool = False, wide: bool = False) -> bool:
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
        if wide:
            vwh = via_wide_halo[gx][gy]
            if vwh and any(o != net for o in vwh):
                return False
        return True

    def via_allowed(gx: int, gy: int, net: str, tight_plane_stitch: bool = False) -> bool:
        if gx < edge_v or gx >= nx - edge_v or gy < edge_v or gy >= ny - edge_v:
            return False
        if gy * g_mil > route_keepout_y - 15.0:
            return False
        if tht_via_block[gx][gy]:
            return False
        pv = pad_via_block[gx][gy]
        if pv and any(o != net for o in pv):
            return False
        if not all(cell_allowed(lay_v, gx, gy, net) for lay_v in sig_layer_ids):
            return False
        # Exact circular clearance for 22mil via: 28.0mil via-to-via ((2,2)=28.28mil -> 6.28mil >= 6mil!),
        # 15.0mil to 5.8mil signals on 10mil grid ((2,0)=20.0mil -> 20-11-2.9 = 6.1mil > 6.0mil!),
        # 21.0mil to 8mil signals on 12-20mil grids, and wide_via_clr (24.5mil) to 13.5mil power tracks!
        for dx, dy, dist_m in via_offsets:
            nx_, ny_ = gx + dx, gy + dy
            if dist_m <= via_to_via_clr and (nx_, ny_) in via_cells:
                return False
            if not (0 <= nx_ < nx and 0 <= ny_ < ny):
                continue
            if dist_m <= wide_via_clr:
                for lay_v in sig_layer_ids:
                    wo_v = wide_track_cells[lay_v][nx_][ny_]
                    if wo_v is not None and wo_v != net:
                        return False
            if dist_m <= sig_via_clr:
                for lay_v in sig_layer_ids:
                    to_v = track_owner[lay_v][nx_][ny_]
                    if to_v is not None and to_v != net:
                        return False
            if tight_plane_stitch:
                if dist_m <= (9.5 if is_6l else 12.0):
                    for lay_v in sig_layer_ids:
                        po_v = pad_owners[lay_v][nx_][ny_]
                        if po_v and any(o != net for o in po_v):
                            return False
            else:
                if dist_m <= (11.5 if is_6l else (14.5 if g_mil <= 10.5 else 16.0)):
                    if not all(cell_allowed(lay_v, nx_, ny_, net) for lay_v in sig_layer_ids):
                        return False
        vx_m, vy_m = gx * g_mil, gy * g_mil
        bx_m, by_m = int(vx_m // 50.0), int(vy_m // 50.0)
        for dbx in (-1, 0, 1):
            for dby in (-1, 0, 1):
                for (t_net, tx1, ty1, tx2, ty2, tw) in track_buckets.get((bx_m + dbx, by_m + dby), ()):
                    if t_net == net:
                        continue
                    if seg_dist_to_rect(tx1, ty1, tx2, ty2, vx_m, vy_m, 0.0, 0.0) < via_r + tw * 0.5 + clr_via_track:
                        return False
                for (ev_net, evx, evy) in via_buckets.get((bx_m + dbx, by_m + dby), ()):
                    req_vv = (via_od + (4.5 if is_6l else 6.5)) if ev_net != net else (via_od + 2.0)
                    if math.hypot(vx_m - evx, vy_m - evy) < req_vv:
                        return False
        return True

    def segment_clear_of_foreign_vias(x1: float, y1: float, x2: float, y2: float, net: str, trace_w: float) -> bool:
        req = via_r + trace_w * 0.5 + (4.3 if is_6l else 6.2)
        bx0 = int((min(x1, x2) - req - 5.0) // 50.0)
        bx1 = int((max(x1, x2) + req + 5.0) // 50.0)
        by0 = int((min(y1, y2) - req - 5.0) // 50.0)
        by1 = int((max(y1, y2) + req + 5.0) // 50.0)
        for bx in range(bx0, bx1 + 1):
            for by in range(by0, by1 + 1):
                for (ev_net, evx, evy) in via_buckets.get((bx, by), ()):
                    if ev_net == net:
                        continue
                    if _point_to_seg_dist(evx, evy, x1, y1, x2, y2) < req:
                        return False
        return True

    def _index_track_bucket(net: str, x1: float, y1: float, x2: float, y2: float, w: float) -> None:
        rx1, ry1, rx2, ry2 = round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)
        bx0, bx1 = int(min(rx1, rx2) // 50.0), int(max(rx1, rx2) // 50.0)
        by0, by1 = int(min(ry1, ry2) // 50.0), int(max(ry1, ry2) // 50.0)
        rec = (net, rx1, ry1, rx2, ry2, float(w))
        for bx in range(bx0, bx1 + 1):
            for by in range(by0, by1 + 1):
                track_buckets[(bx, by)].append(rec)

    def mark_track_cell(lay: int, gx: int, gy: int, net: str, wide: bool = False) -> None:
        track_owner[lay][gx][gy] = net
        if wide:
            wide_track_cells[lay][gx][gy] = net
        # On 10-12mil grids, r=1 ALREADY guarantees 20-24mil center-to-center pitch (12mil sig-sig, 9.25mil pwr-sig, 6.5mil pwr-pwr!).
        r = 1 if g_mil >= 10.0 else max(1, int(round(14.0 / g_mil)))
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                nx_, ny_ = gx + dx, gy + dy
                if 0 <= nx_ < nx and 0 <= ny_ < ny:
                    halo_owners[lay][nx_][ny_].add(net)
        if wide and eff_power_w > 14.5:
            rw = r + 1
            for dx, dy in ((-rw, 0), (rw, 0), (0, -rw), (0, rw)):
                nx_, ny_ = gx + dx, gy + dy
                if 0 <= nx_ < nx and 0 <= ny_ < ny:
                    halo_owners[lay][nx_][ny_].add(net)

    def mark_via_cell(gx: int, gy: int, net: str, exact_xy: Optional[Tuple[float, float]] = None) -> None:
        vx, vy = exact_xy if exact_xy is not None else (gx * g_mil, gy * g_mil)
        via_cells.add((gx, gy))
        via_owner[(gx, gy)] = net
        via_buckets[(int(vx // 50.0), int(vy // 50.0))].append((net, vx, vy))
        # On 10mil grid with 5.8mil signal traces & 22mil vias: (2,0)=20mil gives 20-11-2.9=6.1mil > 6.0mil DRC!
        # For off-grid vias (e.g. hollow-cavity pre-stitch), compute TRUE Euclidean distance to (vx, vy) and inflate
        # by +0.9mil midpoint margin so orthogonal grid tracks passing between grid nodes still keep >=6.3mil clearance!
        is_offgrid = (abs(vx - gx * g_mil) > 0.25) or (abs(vy - gy * g_mil) > 0.25)
        # At finer pitches 3 grid steps may be only 15-18 mil. The 10-mil
        # lattice shortcut would let a signal graze an existing via.
        if is_offgrid or g_mil < 10:
            sig_w_ref = sig_w_fine if g_mil <= 10.5 else 8.0
            sig_halo_r = math.hypot(via_r + sig_w_ref * 0.5 + (4.3 if is_6l else 6.3), g_mil * 0.5)
            wide_clr = math.hypot(wide_via_clr, g_mil * 0.5)
            vr = max(2, int(math.ceil((max(sig_halo_r, wide_clr) + g_mil) / g_mil)))
        else:
            sig_halo_r = 12.2 if use_6l_microvia else (14.2 if is_6l else (15.0 if g_mil <= 10.5 else 21.0))
            wide_clr = wide_via_clr
            vr = max(2, int(math.ceil(wide_clr / g_mil)))
        for dx in range(-vr, vr + 1):
            for dy in range(-vr, vr + 1):
                nx_, ny_ = gx + dx, gy + dy
                if not (0 <= nx_ < nx and 0 <= ny_ < ny):
                    continue
                dm = math.hypot(nx_ * g_mil - vx, ny_ * g_mil - vy) if is_offgrid else (math.hypot(dx, dy) * g_mil)
                if dm <= sig_halo_r:
                    for lay_v in sig_layer_ids:
                        halo_owners[lay_v][nx_][ny_].add(net)
                if dm <= wide_clr:
                    via_wide_halo[nx_][ny_].add(net)

    def mark_segment_cells(lay: int, x1: float, y1: float, x2: float, y2: float, net: str, wide: bool = False) -> None:
        steps = max(1, int(math.hypot(x2 - x1, y2 - y1) / (g_mil * 0.5)) + 1)
        for i in range(steps + 1):
            t = i / steps
            gx = int(round((x1 + (x2 - x1) * t) / g_mil))
            gy = int(round((y1 + (y2 - y1) * t) / g_mil))
            if 0 <= gx < nx and 0 <= gy < ny:
                mark_track_cell(lay, gx, gy, net, wide=wide)

    def segment_clear_of_foreign_pads(x1: float, y1: float, x2: float, y2: float, lay: int, net: str, trace_w: float, skip_start_halo_mil: float = 0.0, check_halo: bool = True) -> bool:
        req = trace_w / 2.0 + (clr_fine if trace_w <= 6.2 else (5.0 if is_6l else 7.2))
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
                # Allow an SMD pad on the outside rim of a USB shell (e.g. USB1.A1B12 GND) to escape STRICTLY AWAY from the shell!
                d_start = seg_dist_to_rect(x1, y1, x1, y1, p["x"], p["y"], p["hw"], p["hh"])
                d_end = seg_dist_to_rect(x2, y2, x2, y2, p["x"], p["y"], p["hw"], p["hh"])
                if d_start >= 1.0 and d_end > d_start + 4.0 and seg_dist_to_rect(x1, y1, x2, y2, p["x"], p["y"], p["hw"], p["hh"]) >= d_start - 0.5:
                    continue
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
        if not check_halo:
            return True
        steps = max(1, int(math.hypot(x2 - x1, y2 - y1) / (g_mil * 0.5)) + 1)
        for i in range(steps + 1):
            t = i / steps
            px_s = x1 + (x2 - x1) * t
            py_s = y1 + (y2 - y1) * t
            if skip_start_halo_mil > 0.0 and math.hypot(px_s - x1, py_s - y1) < skip_start_halo_mil:
                continue
            gx = int(round(px_s / g_mil))
            gy = int(round(py_s / g_mil))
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

    def _segs_clear_of_foreign_tracks(
        segs_chk: List[Tuple[float, float, float, float, int, float]],
        net: str,
        min_clr: float,
    ) -> bool:
        for (ax1, ay1, ax2, ay2, _lay, aw) in segs_chk:
            bx0 = int((min(ax1, ax2) - min_clr - aw - 5.0) // 50.0)
            bx1 = int((max(ax1, ax2) + min_clr + aw + 5.0) // 50.0)
            by0 = int((min(ay1, ay2) - min_clr - aw - 5.0) // 50.0)
            by1 = int((max(ay1, ay2) + min_clr + aw + 5.0) // 50.0)
            for bx in range(bx0, bx1 + 1):
                for by in range(by0, by1 + 1):
                    for (t_net, sx1, sy1, sx2, sy2, sw) in track_buckets.get((bx, by), ()):
                        if t_net == net:
                            continue
                        if _seg_to_seg_dist(ax1, ay1, ax2, ay2, sx1, sy1, sx2, sy2) < (aw + sw) * 0.5 + min_clr:
                            return False
        return True

    # Incremental Surgical Patch Seeding: lock all untouched nets from `seed_plan` into occupancy grid (<0.05s)
    # BEFORE any fanout or A* routing runs, so ripped/failed nets avoid 100% of existing copper cleanly!
    seeded_gnd_vias = 0
    seeded_gnd_nodes: Set[Tuple[int, int, int]] = set()
    seeded_pwr_nodes: Dict[str, Set[Tuple[int, int, int]]] = {pn: set() for pn in skip_surface_pwrs}
    if is_surgical_patch and isinstance(seed_plan, dict):
        for _st in (seed_plan.get("tracks") or []):
            _snet = str(_st.get("net") or "")
            if not _snet or _snet in rip_net_set:
                continue
            _slay_raw = int(_st.get("layer", 1))
            _slay = TOP if _slay_raw == 1 else (BOT if _slay_raw == 2 else (IN2 if (_slay_raw == 16 and is_6l) else -1))
            if _slay < 0:
                continue
            _sx1, _sy1 = float(_st["x1"]), float(_st["y1"])
            _sx2, _sy2 = float(_st["x2"]), float(_st["y2"])
            _sw = float(_st.get("width", 8.0))
            tracks_out.append({
                "net": _snet,
                "layer": _slay_raw,
                "x1": round(_sx1, 2),
                "y1": round(_sy1, 2),
                "x2": round(_sx2, 2),
                "y2": round(_sy2, 2),
                "width": _sw,
            })
            _index_track_bucket(_snet, _sx1, _sy1, _sx2, _sy2, _sw)
            mark_segment_cells(_slay, _sx1, _sy1, _sx2, _sy2, _snet, wide=(_sw >= 12.0))
        for _sv in (seed_plan.get("vias") or []):
            _vnet = str(_sv.get("net") or "")
            if not _vnet or _vnet in rip_net_set:
                continue
            _vx, _vy = float(_sv["x"]), float(_sv["y"])
            _vgx, _vgy = int(round(_vx / g_mil)), int(round(_vy / g_mil))
            vias_out.append(dict(_sv))
            if 0 <= _vgx < nx and 0 <= _vgy < ny:
                mark_via_cell(_vgx, _vgy, _vnet, exact_xy=(_vx, _vy))
                if _vnet == "GND":
                    seeded_gnd_vias += 1
                    seeded_gnd_nodes.add((TOP, _vgx, _vgy))
                    seeded_gnd_nodes.add((BOT, _vgx, _vgy))
                elif _vnet in seeded_pwr_nodes:
                    seeded_pwr_nodes[_vnet].add((TOP, _vgx, _vgy))
                    seeded_pwr_nodes[_vnet].add((BOT, _vgx, _vgy))

    # Group fine-pitch connectors strictly PER DESIGNATOR so separate connectors on different board edges
    # (e.g. USB1 bottom-left, J1 40P FPC bottom, J2 24P FPC right, J3 TF top-right) NEVER merge into one giant span!
    conn_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in enriched:
        if is_surgical_patch and p["net"] not in rip_net_set:
            continue
        if (
            (str(p["des"]).upper().startswith("USB") or str(p["des"]) in _fine_des)
            and BOT not in p["layers"]
            and p["net"]
            and p["net"] != "GND"
            and min(p["hw"], p["hh"]) <= 18.0
        ):
            conn_groups[str(p["des"])].append(p)

    usb_fanout_map: Dict[int, Tuple[int, int, int, List[Tuple[float, float, float, float, int, float]]]] = {}
    _conn_clr = clr_fine if is_6l else 5.8
    for _conn_des in sorted(conn_groups.keys()):
        usb_smd_cands = conn_groups[_conn_des]
        if not usb_smd_cands:
            continue
        span_x = max(p["x"] for p in usb_smd_cands) - min(p["x"] for p in usb_smd_cands)
        span_y = max(p["y"] for p in usb_smd_cands) - min(p["y"] for p in usb_smd_cands)
        _conn_u = _conn_des.upper()
        is_multi_fpc = (
            (len(usb_smd_cands) > 8)
            or ("FPC" in _conn_u)
            or (len(usb_smd_cands) >= 6 and not _conn_u.startswith(("USB", "TYPEC")))
        )
        if span_x >= span_y:
            # Horizontal pin row (bottom or top edge)
            usb_top_pads = sorted(usb_smd_cands, key=lambda item: item["x"])
            avg_y = sum(p["y"] for p in usb_top_pads) / len(usb_top_pads)
            y_dir = 1.0 if avg_y <= board_h * 0.55 else -1.0
            edge_y = max(p["y"] + p["hh"] for p in usb_top_pads) if y_dir > 0 else min(p["y"] - p["hh"] for p in usb_top_pads)
            if is_multi_fpc:
                # Compact 3-ring straight-out staggered fanout for 10..40P FPC connectors (<= 1.8mm depth, ZERO sideways arms!)
                fpc_stem_w = fine_stem_w if is_6l else 5.2
                for rank, up in enumerate(usb_top_pads):
                    is_pwr_p = _is_power_rail(up["net"])
                    stem_w = (8.0 if not is_6l else 5.2) if is_pwr_p else fpc_stem_w
                    ring = rank % 3
                    reach = 22.0 + ring * 24.0
                    ty_nom = max(40.0, min(route_keepout_y - 30.0, round((edge_y + y_dir * reach) / g_mil) * g_mil))
                    tx_nom = max(40.0, min(board_w - 40.0, round(up["x"] / g_mil) * g_mil))
                    skip_tip = max(up["hw"], up["hh"]) + 3.0
                    chosen_fpc = None
                    for dy_try in (0.0, y_dir * g_mil, -y_dir * g_mil, y_dir * 2 * g_mil, y_dir * 3 * g_mil):
                        for dx_try in (0.0, g_mil, -g_mil):
                            ctx = max(40.0, min(board_w - 40.0, tx_nom + dx_try))
                            cty = max(40.0, min(route_keepout_y - 30.0, ty_nom + dy_try))
                            if y_dir > 0 and cty < edge_y + 14.0:
                                continue
                            if y_dir < 0 and cty > edge_y - 14.0:
                                continue
                            cgx, cgy = int(round(ctx / g_mil)), int(round(cty / g_mil))
                            if not cell_allowed(TOP, cgx, cgy, up["net"], allow_keepout=True):
                                continue
                            cand_segs: List[Tuple[float, float, float, float, int, float]] = [(up["x"], up["y"], up["x"], cty, TOP, stem_w)]
                            if abs(up["x"] - ctx) > 0.1:
                                cand_segs.append((up["x"], cty, ctx, cty, TOP, stem_w))
                            ok_s = True
                            for idx_s, s in enumerate(cand_segs):
                                if not segment_clear_of_foreign_pads(s[0], s[1], s[2], s[3], TOP, up["net"], s[5], skip_start_halo_mil=(skip_tip if idx_s == 0 else 0.0), check_halo=False):
                                    ok_s = False
                                    break
                                if not segment_clear_of_foreign_vias(s[0], s[1], s[2], s[3], up["net"], s[5]):
                                    ok_s = False
                                    break
                            if ok_s and _segs_clear_of_foreign_tracks(cand_segs, up["net"], _conn_clr):
                                chosen_fpc = (ctx, cty, cgx, cgy, cand_segs)
                                break
                        if chosen_fpc is not None:
                            break
                    if chosen_fpc is None:
                        continue
                    tx, ty, gx, gy, segs = chosen_fpc
                    entry_lay = TOP
                    if has_inner_planes and ring in (1, 2) and via_allowed(gx, gy, up["net"]):
                        vias_out.append({"net": up["net"], "x": tx, "y": ty, "hole": via_hole, "diameter": via_od})
                        mark_via_cell(gx, gy, up["net"])
                        entry_lay = IN2 if (is_6l and ring == 2) else BOT
                    usb_fanout_map[up["idx"]] = (entry_lay, gx, gy, segs)
                    for s in segs:
                        _index_track_bucket(up["net"], s[0], s[1], s[2], s[3], s[5])
                        steps_s = max(1, int(math.hypot(s[2] - s[0], s[3] - s[1]) / (g_mil * 0.5)) + 1)
                        for k in range(steps_s + 1):
                            tt = k / steps_s
                            sx = int(round((s[0] + (s[2] - s[0]) * tt) / g_mil))
                            sy = int(round((s[1] + (s[3] - s[1]) * tt) / g_mil))
                            if 0 <= sx < nx and 0 <= sy < ny:
                                track_owner[TOP][sx][sy] = up["net"]
                                halo_owners[TOP][sx][sy].add(up["net"])
                    mark_track_cell(entry_lay, gx, gy, up["net"], wide=False)
                continue
            # Compact symmetric butterfly fanout (<= 8 signal pads, e.g. USB-C)
            usb_base_off = 24.0 if g_mil <= 12.0 else 55.0
            usb_step_y = 20.0 if g_mil <= 12.0 else 40.0
            usb_mid_bump = 20.0 if g_mil <= 12.0 else 60.0
            usb_mid_side = 10.0 if g_mil <= 12.0 else 20.0
            usb_step_x = 34.0 if g_mil <= 12.0 else 58.0
            base_ty = (math.ceil((edge_y + usb_base_off) / g_mil) if y_dir > 0 else math.floor((edge_y - usb_base_off) / g_mil)) * g_mil
            mid_idx = len(usb_top_pads) // 2
            min_ux = min(p["x"] for p in usb_top_pads)
            max_ux = max(p["x"] for p in usb_top_pads)
            for rank, up in enumerate(usb_top_pads):
                if rank < mid_idx:
                    depth = rank
                    ty = base_ty + y_dir * (depth * usb_step_y + (usb_mid_side if rank == mid_idx - 1 else 0.0))
                    tx_nom = min(up["x"] - (mid_idx - rank) * usb_step_x, min_ux - 24.0 - (mid_idx - 1 - rank) * 20.0)
                    tx = math.floor(tx_nom / g_mil) * g_mil
                else:
                    depth = (len(usb_top_pads) - 1) - rank
                    ty = base_ty + y_dir * (depth * usb_step_y + (usb_mid_bump if rank == mid_idx else usb_mid_side if rank == mid_idx + 1 else 0.0))
                    tx_nom = max(up["x"] + (rank - mid_idx + 1) * usb_step_x, max_ux + 24.0 + (rank - mid_idx) * 20.0)
                    tx = math.ceil(tx_nom / g_mil) * g_mil
                tx = max(40.0, min(board_w - 40.0, tx))
                ty = max(40.0, min(route_keepout_y - 40.0, ty))
                gx, gy = int(round(tx / g_mil)), int(round(ty / g_mil))
                is_vbus = _is_power_rail(up["net"])
                stem_w = 8.0 if is_vbus else (fine_stem_w if is_6l else 5.2)
                arm_w = min(eff_power_w, 10.0 if is_6l else 12.0) if (is_vbus and g_mil <= 10.5) else (eff_power_w if is_vbus else (fine_stem_w if is_6l else 5.2))
                skip_tip = max(up["hw"], up["hh"]) + 3.0

                def _usb_h_ok(ctx: float, cty: float, cgx: int, cgy: int) -> bool:
                    if not cell_allowed(TOP, cgx, cgy, up["net"], allow_keepout=True):
                        return False
                    c_segs = [(up["x"], up["y"], up["x"], cty, TOP, stem_w)]
                    if abs(up["x"] - ctx) > 0.1:
                        c_segs.append((up["x"], cty, ctx, cty, TOP, arm_w))
                    for idx_s, s in enumerate(c_segs):
                        if not segment_clear_of_foreign_pads(s[0], s[1], s[2], s[3], TOP, up["net"], s[5], skip_start_halo_mil=(skip_tip if idx_s == 0 else 0.0)):
                            return False
                        if not segment_clear_of_foreign_vias(s[0], s[1], s[2], s[3], up["net"], s[5]):
                            return False
                    return _segs_clear_of_foreign_tracks(c_segs, up["net"], _conn_clr)

                found_clear = _usb_h_ok(tx, ty, gx, gy)
                if not found_clear:
                    for dy_try in (0.0, -y_dir * g_mil, y_dir * g_mil, -y_dir * 2 * g_mil, y_dir * 2 * g_mil, -y_dir * 3 * g_mil, y_dir * 3 * g_mil, -y_dir * 4 * g_mil):
                        for dx_try in (0.0, g_mil, -g_mil, 2 * g_mil, -2 * g_mil, 3 * g_mil, -3 * g_mil):
                            ctx = max(40.0, min(board_w - 40.0, tx + dx_try))
                            cty = max(40.0, min(route_keepout_y - 40.0, ty + dy_try))
                            if y_dir > 0 and cty < edge_y + 18.0:
                                continue
                            if y_dir < 0 and cty > edge_y - 18.0:
                                continue
                            cgx, cgy = int(round(ctx / g_mil)), int(round(cty / g_mil))
                            if _usb_h_ok(ctx, cty, cgx, cgy):
                                tx, ty, gx, gy = ctx, cty, cgx, cgy
                                found_clear = True
                                break
                        if found_clear:
                            break
                if not found_clear:
                    continue
                usb_entry_lay = TOP
                unet_up = str(up["net"]).upper()
                if has_inner_planes and (unet_up.endswith(("DN", "DM", "D-", "D_N")) or "USB_DN" in unet_up or "USB_DM" in unet_up):
                    if via_allowed(gx, gy, up["net"]):
                        vias_out.append({"net": up["net"], "x": tx, "y": ty, "hole": via_hole, "diameter": via_od})
                        mark_via_cell(gx, gy, up["net"])
                        usb_entry_lay = BOT
                segs = [(up["x"], up["y"], up["x"], ty, TOP, stem_w)]
                if abs(up["x"] - tx) > 0.1:
                    segs.append((up["x"], ty, tx, ty, TOP, arm_w))
                usb_fanout_map[up["idx"]] = (usb_entry_lay, gx, gy, segs)
                for s in segs:
                    _index_track_bucket(up["net"], s[0], s[1], s[2], s[3], s[5])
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
                mark_track_cell(usb_entry_lay, gx, gy, up["net"], wide=False)
        else:
            # Vertical pin column (left or right edge, e.g. rot=270 or rot=90)
            usb_col_pads = sorted(usb_smd_cands, key=lambda item: item["y"])
            avg_x = sum(p["x"] for p in usb_col_pads) / len(usb_col_pads)
            x_dir = 1.0 if avg_x <= board_w * 0.5 else -1.0
            edge_x = max(p["x"] + p["hw"] for p in usb_col_pads) if x_dir > 0 else min(p["x"] - p["hw"] for p in usb_col_pads)
            if is_multi_fpc:
                # Compact 3-ring straight-out staggered fanout for vertical 10..40P FPC connectors (supports 2-row zigzag!)
                fpc_stem_w = fine_stem_w if is_6l else 5.2
                for rank, up in enumerate(usb_col_pads):
                    is_pwr_p = _is_power_rail(up["net"])
                    stem_w = (8.0 if not is_6l else 5.2) if is_pwr_p else fpc_stem_w
                    ring = rank % 3
                    reach = 22.0 + ring * 24.0
                    tx_nom = max(40.0, min(board_w - 40.0, round((edge_x + x_dir * reach) / g_mil) * g_mil))
                    ty_nom = max(40.0, min(route_keepout_y - 30.0, round(up["y"] / g_mil) * g_mil))
                    skip_tip = max(up["hw"], up["hh"]) + 3.0
                    chosen_fpc = None
                    for dx_try in (0.0, x_dir * g_mil, -x_dir * g_mil, x_dir * 2 * g_mil, x_dir * 3 * g_mil):
                        for dy_try in (0.0, g_mil, -g_mil):
                            ctx = max(40.0, min(board_w - 40.0, tx_nom + dx_try))
                            cty = max(40.0, min(route_keepout_y - 30.0, ty_nom + dy_try))
                            if x_dir > 0 and ctx < edge_x + 14.0:
                                continue
                            if x_dir < 0 and ctx > edge_x - 14.0:
                                continue
                            cgx, cgy = int(round(ctx / g_mil)), int(round(cty / g_mil))
                            if not cell_allowed(TOP, cgx, cgy, up["net"], allow_keepout=True):
                                continue
                            cand_segs = [(up["x"], up["y"], ctx, up["y"], TOP, stem_w)]
                            if abs(up["y"] - cty) > 0.1:
                                cand_segs.append((ctx, up["y"], ctx, cty, TOP, stem_w))
                            ok_s = True
                            for idx_s, s in enumerate(cand_segs):
                                if not segment_clear_of_foreign_pads(s[0], s[1], s[2], s[3], TOP, up["net"], s[5], skip_start_halo_mil=(skip_tip if idx_s == 0 else 0.0), check_halo=False):
                                    ok_s = False
                                    break
                                if not segment_clear_of_foreign_vias(s[0], s[1], s[2], s[3], up["net"], s[5]):
                                    ok_s = False
                                    break
                            if ok_s and _segs_clear_of_foreign_tracks(cand_segs, up["net"], _conn_clr):
                                chosen_fpc = (ctx, cty, cgx, cgy, cand_segs)
                                break
                        if chosen_fpc is not None:
                            break
                    if chosen_fpc is None:
                        continue
                    tx, ty, gx, gy, segs = chosen_fpc
                    entry_lay = TOP
                    if has_inner_planes and ring in (1, 2) and via_allowed(gx, gy, up["net"]):
                        vias_out.append({"net": up["net"], "x": tx, "y": ty, "hole": via_hole, "diameter": via_od})
                        mark_via_cell(gx, gy, up["net"])
                        entry_lay = IN2 if (is_6l and ring == 2) else BOT
                    usb_fanout_map[up["idx"]] = (entry_lay, gx, gy, segs)
                    for s in segs:
                        _index_track_bucket(up["net"], s[0], s[1], s[2], s[3], s[5])
                        steps_s = max(1, int(math.hypot(s[2] - s[0], s[3] - s[1]) / (g_mil * 0.5)) + 1)
                        for k in range(steps_s + 1):
                            tt = k / steps_s
                            sx = int(round((s[0] + (s[2] - s[0]) * tt) / g_mil))
                            sy = int(round((s[1] + (s[3] - s[1]) * tt) / g_mil))
                            if 0 <= sx < nx and 0 <= sy < ny:
                                track_owner[TOP][sx][sy] = up["net"]
                                halo_owners[TOP][sx][sy].add(up["net"])
                    mark_track_cell(entry_lay, gx, gy, up["net"], wide=False)
                continue
            usb_base_off = 24.0 if g_mil <= 12.0 else 55.0
            usb_step_x = 20.0 if g_mil <= 12.0 else 40.0
            usb_mid_bump = 20.0 if g_mil <= 12.0 else 60.0
            usb_mid_side = 10.0 if g_mil <= 12.0 else 20.0
            usb_step_y = 34.0 if g_mil <= 12.0 else 58.0
            base_tx = (math.ceil((edge_x + usb_base_off) / g_mil) if x_dir > 0 else math.floor((edge_x - usb_base_off) / g_mil)) * g_mil
            mid_idx = len(usb_col_pads) // 2
            min_uy = min(p["y"] for p in usb_col_pads)
            max_uy = max(p["y"] for p in usb_col_pads)
            for rank, up in enumerate(usb_col_pads):
                if rank < mid_idx:
                    depth = rank
                    tx = base_tx + x_dir * (depth * usb_step_x + (usb_mid_side if rank == mid_idx - 1 else 0.0))
                    ty_nom = min(up["y"] - (mid_idx - rank) * usb_step_y, min_uy - 24.0 - (mid_idx - 1 - rank) * 20.0)
                    ty = math.floor(ty_nom / g_mil) * g_mil
                else:
                    depth = (len(usb_col_pads) - 1) - rank
                    tx = base_tx + x_dir * (depth * usb_step_x + (usb_mid_bump if rank == mid_idx else usb_mid_side if rank == mid_idx + 1 else 0.0))
                    ty_nom = max(up["y"] + (rank - mid_idx + 1) * usb_step_y, max_uy + 24.0 + (rank - mid_idx) * 20.0)
                    ty = math.ceil(ty_nom / g_mil) * g_mil
                tx = max(40.0, min(board_w - 40.0, tx))
                ty = max(40.0, min(route_keepout_y - 40.0, ty))
                gx, gy = int(round(tx / g_mil)), int(round(ty / g_mil))
                is_vbus = _is_power_rail(up["net"])
                stem_w = 8.0 if is_vbus else (fine_stem_w if is_6l else 5.2)
                arm_w = min(eff_power_w, 10.0 if is_6l else 12.0) if (is_vbus and g_mil <= 10.5) else (eff_power_w if is_vbus else (fine_stem_w if is_6l else 5.2))
                skip_tip = max(up["hw"], up["hh"]) + 3.0

                def _usb_v_ok(ctx: float, cty: float, cgx: int, cgy: int) -> bool:
                    if not cell_allowed(TOP, cgx, cgy, up["net"], allow_keepout=True):
                        return False
                    c_segs = [(up["x"], up["y"], ctx, up["y"], TOP, stem_w)]
                    if abs(up["y"] - cty) > 0.1:
                        c_segs.append((ctx, up["y"], ctx, cty, TOP, arm_w))
                    for idx_s, s in enumerate(c_segs):
                        if not segment_clear_of_foreign_pads(s[0], s[1], s[2], s[3], TOP, up["net"], s[5], skip_start_halo_mil=(skip_tip if idx_s == 0 else 0.0)):
                            return False
                        if not segment_clear_of_foreign_vias(s[0], s[1], s[2], s[3], up["net"], s[5]):
                            return False
                    return _segs_clear_of_foreign_tracks(c_segs, up["net"], _conn_clr)

                found_clear = _usb_v_ok(tx, ty, gx, gy)
                if not found_clear:
                    for dx_try in (0.0, -x_dir * g_mil, x_dir * g_mil, -x_dir * 2 * g_mil, x_dir * 2 * g_mil, -x_dir * 3 * g_mil, -x_dir * 4 * g_mil):
                        for dy_try in (0.0, g_mil, -g_mil, 2 * g_mil, -2 * g_mil, 3 * g_mil, -3 * g_mil):
                            ctx = max(40.0, min(board_w - 40.0, tx + dx_try))
                            cty = max(40.0, min(route_keepout_y - 40.0, ty + dy_try))
                            if x_dir > 0 and ctx < edge_x + 18.0:
                                continue
                            if x_dir < 0 and ctx > edge_x - 18.0:
                                continue
                            cgx, cgy = int(round(ctx / g_mil)), int(round(cty / g_mil))
                            if _usb_v_ok(ctx, cty, cgx, cgy):
                                tx, ty, gx, gy = ctx, cty, cgx, cgy
                                found_clear = True
                                break
                        if found_clear:
                            break
                if not found_clear:
                    continue
                segs = [(up["x"], up["y"], tx, up["y"], TOP, stem_w)]
                if abs(up["y"] - ty) > 0.1:
                    segs.append((tx, up["y"], tx, ty, TOP, arm_w))
                usb_fanout_map[up["idx"]] = (TOP, gx, gy, segs)
                for s in segs:
                    _index_track_bucket(up["net"], s[0], s[1], s[2], s[3], s[5])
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
    for uidx, fval in usb_fanout_map.items():
        e_lay, gx, gy, segs = fval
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
        mark_track_cell(e_lay, gx, gy, unet, wide=False)

    # 4-Sided Fine-Pitch IC & Multi-Pin Module Fanout (e.g., 0.4/0.5mm LQFP-48 W5500, QFN-20 ES8311, LGA-16 LIS3DH, 88P ESP32-P4-Module):
    # Pre-fanout each side's dense signal pads outward into staggered clear grid tips (with alternating BOT/IN2 vias on 4L/6L)
    # so adjacent pads NEVER seal each other off or escape inward into a small QFN/LGA pad cage!
    fine_ic_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    _total_fine_ic_pads: Dict[str, int] = defaultdict(int)
    _mod_ic_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for _p in enriched:
        _du = str(_p["des"]).upper()
        if BOT not in _p["layers"] and _du.startswith("U") and min(_p["hw"], _p["hh"]) <= 8.5:
            _total_fine_ic_pads[str(_p["des"])] += 1
        if (
            BOT not in _p["layers"]
            and _p["net"]
            and _p["net"] != "GND"
            and _p["net"] not in skip_surface_pwr_set
            and _p["idx"] not in usb_fanout_map
            and _du.startswith("U")
        ):
            if min(_p["hw"], _p["hh"]) <= 8.5:
                fine_ic_groups[str(_p["des"])].append(_p)
            elif is_6l and min(_p["hw"], _p["hh"]) <= 18.0:
                _mod_ic_groups[str(_p["des"])].append(_p)
    for _md, _mpads in _mod_ic_groups.items():
        if len(_mpads) >= 24 and _md not in fine_ic_groups:
            fine_ic_groups[_md] = _mpads

    # Track small 4-sided IC interior boxes (width/height < 260mil, e.g. LIS3DH/ES8311/BME280)
    # so general pad escape NEVER steps INWARD into a 4-walled pad cage!
    _small_ic_interiors: Dict[str, Tuple[float, float, float, float]] = {}
    _u_smd_by_des: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for _p in enriched:
        if BOT not in _p["layers"] and str(_p["des"]).upper().startswith("U"):
            _u_smd_by_des[str(_p["des"])].append(_p)
    for _ud, _upads in _u_smd_by_des.items():
        if len(_upads) >= 8:
            _ux0 = min(p["x"] for p in _upads)
            _ux1 = max(p["x"] for p in _upads)
            _uy0 = min(p["y"] for p in _upads)
            _uy1 = max(p["y"] for p in _upads)
            if 40.0 <= (_ux1 - _ux0) <= 260.0 and 40.0 <= (_uy1 - _uy0) <= 260.0:
                _small_ic_interiors[_ud] = (_ux0 + 4.0, _uy0 + 4.0, _ux1 - 4.0, _uy1 - 4.0)

    for _ic_des, _ic_pads in fine_ic_groups.items():
        if len(_ic_pads) < 8 and _total_fine_ic_pads.get(_ic_des, 0) < 8:
            continue
        is_coarse_mod = min(min(p["hw"], p["hh"]) for p in _ic_pads) > 8.5
        all_ic_pads = [p for p in enriched if str(p["des"]) == _ic_des and BOT not in p["layers"]]
        ic_cx = (min(p["x"] for p in all_ic_pads) + max(p["x"] for p in all_ic_pads)) / 2.0
        ic_cy = (min(p["y"] for p in all_ic_pads) + max(p["y"] for p in all_ic_pads)) / 2.0
        ic_min_x = min(p["x"] - p["hw"] for p in all_ic_pads)
        ic_max_x = max(p["x"] + p["hw"] for p in all_ic_pads)
        ic_min_y = min(p["y"] - p["hh"] for p in all_ic_pads)
        ic_max_y = max(p["y"] + p["hh"] for p in all_ic_pads)
        # Check if this coarse multi-pin module has a wide empty hollow cavity (e.g. 88P ESP32-P4-Module, NO center thermal pad)
        # so odd pins can fan INWARD to BOT vias while even pins fan OUTWARD on TOP — doubling pitch to 2.0mm on BOTH layers!
        mod_in_x0, mod_in_x1 = ic_min_x + 95.0, ic_max_x - 95.0
        mod_in_y0, mod_in_y1 = ic_min_y + 95.0, ic_max_y - 95.0
        is_hollow_coarse_mod = (
            is_coarse_mod
            and (mod_in_x1 - mod_in_x0) >= 220.0
            and (mod_in_y1 - mod_in_y0) >= 220.0
            and not any(
                (p["x"] + p["hw"] > mod_in_x0 and p["x"] - p["hw"] < mod_in_x1 and p["y"] + p["hh"] > mod_in_y0 and p["y"] - p["hh"] < mod_in_y1)
                for p in enriched if TOP in p["layers"]
            )
        )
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
            side_coords = [ip["x"] if is_horiz else ip["y"] for ip in s_pads]
            side_pitch = min((side_coords[i + 1] - side_coords[i] for i in range(len(side_coords) - 1)), default=20.0)
            is_ultra_fine_side = (not is_coarse_mod) and side_pitch < 19.0
            # On 6L, use compact staggered straight-out fanout for >= 6-pin sides, ultra-fine (<0.48mm) sides, AND 1.0mm multi-pin modules!
            use_6l_compact_rings = is_6l and (is_coarse_mod or len(s_pads) >= 6 or (len(s_pads) >= 2 and is_ultra_fine_side))
            for rank, ip in enumerate(s_pads):
                pin_dir = out_dir
                if use_6l_compact_rings:
                    if is_coarse_mod:
                        ring = rank % 2
                        if is_hollow_coarse_mod and ring == 1:
                            # Odd pins fan INWARD into the empty module cavity and drop straight to BOT via!
                            pin_dir = -out_dir
                            reach = 40.0
                        else:
                            reach = 32.0 + ring * 20.0
                        lat_off = 0.0
                    elif is_ultra_fine_side and len(s_pads) <= 6:
                        # 0.4mm QFN (e.g. ES8311, 3-5 pins/side): 2-ring stagger (22/48mil) + slight outward spread to 20mil grid spacing
                        # so even FREE 12/18mil vias fit with >= 28mil diagonal pitch and ZERO DRC errors!
                        ring = rank % 2
                        reach = 22.0 + ring * 26.0
                        lat_off = (rank - (len(s_pads) - 1) / 2.0) * max(0.0, 21.0 - side_pitch)
                    else:
                        ring = rank % 3
                        reach = 18.0 + ring * 22.0
                        lat_off = 0.0
                else:
                    lat_step = 20.0
                    if rank < mid_i:
                        depth = rank
                        lat_off = -(mid_i - rank) * lat_step
                    else:
                        depth = (len(s_pads) - 1) - rank
                        lat_off = (rank - mid_i + 1) * lat_step
                    reach = 24.0 + depth * 14.0
                if is_horiz:
                    if pin_dir != out_dir:
                        base_y = ip["y"] + pin_dir * ip["hh"]
                    else:
                        base_y = ic_max_y if out_dir > 0 else ic_min_y
                    ty = max(36.0, min(route_keepout_y - 24.0, round((base_y + pin_dir * reach) / g_mil) * g_mil))
                    tx = max(36.0, min(board_w - 36.0, round((ip["x"] + lat_off) / g_mil) * g_mil))
                else:
                    if pin_dir != out_dir:
                        base_x = ip["x"] + pin_dir * ip["hw"]
                    else:
                        base_x = ic_max_x if out_dir > 0 else ic_min_x
                    tx = max(36.0, min(board_w - 36.0, round((base_x + pin_dir * reach) / g_mil) * g_mil))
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
                                if pin_dir == out_dir:
                                    if is_horiz and out_dir > 0 and cty < ic_max_y + 12.0:
                                        continue
                                    if is_horiz and out_dir < 0 and cty > ic_min_y - 12.0:
                                        continue
                                    if (not is_horiz) and out_dir > 0 and ctx < ic_max_x + 12.0:
                                        continue
                                    if (not is_horiz) and out_dir < 0 and ctx > ic_min_x - 12.0:
                                        continue
                                else:
                                    if is_horiz and pin_dir > 0 and cty < base_y + 16.0:
                                        continue
                                    if is_horiz and pin_dir < 0 and cty > base_y - 16.0:
                                        continue
                                    if (not is_horiz) and pin_dir > 0 and ctx < base_x + 16.0:
                                        continue
                                    if (not is_horiz) and pin_dir < 0 and ctx > base_x - 16.0:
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
                    ic_stem_w = sig_w_fine if is_coarse_mod else fine_stem_w
                    if is_horiz:
                        segs = [(ip["x"], ip["y"], ip["x"], ty, TOP, ic_stem_w)]
                        if abs(ip["x"] - tx) > 0.1:
                            segs.append((ip["x"], ty, tx, ty, TOP, ic_stem_w))
                    else:
                        segs = [(ip["x"], ip["y"], tx, ip["y"], TOP, ic_stem_w)]
                        if abs(ip["y"] - ty) > 0.1:
                            segs.append((tx, ip["y"], tx, ty, TOP, ic_stem_w))
                    stem_clear = True
                    skip_tip = (max(ip["hw"], ip["hh"]) + 3.0) if is_6l else 0.0
                    for idx_seg, s in enumerate(segs):
                        if not segment_clear_of_foreign_pads(s[0], s[1], s[2], s[3], TOP, ip["net"], s[5], skip_start_halo_mil=(skip_tip if idx_seg == 0 else 0.0), check_halo=(not is_ultra_fine_side and not is_coarse_mod)):
                            stem_clear = False
                            break
                        if not segment_clear_of_foreign_vias(s[0], s[1], s[2], s[3], ip["net"], s[5]):
                            stem_clear = False
                            break
                    if stem_clear and not _segs_clear_of_foreign_tracks(segs, ip["net"], _conn_clr):
                        stem_clear = False
                    if not stem_clear:
                        continue
                    # Drop odd-rank (or ring 1 & 2 on 6L!) fine-pitch IC pins to BOT via so TOP channels stay wide open!
                    entry_lay = TOP
                    if is_coarse_mod or (use_6l_compact_rings and is_ultra_fine_side and len(s_pads) <= 6):
                        want_bot_drop = (rank % 2 == 1)
                    elif use_6l_compact_rings:
                        want_bot_drop = ((rank % 3) in (1, 2))
                    else:
                        want_bot_drop = (rank % 2 == 1)
                    if has_inner_planes and want_bot_drop and via_allowed(gx, gy, ip["net"]):
                        vias_out.append({"net": ip["net"], "x": tx, "y": ty, "hole": via_hole, "diameter": via_od})
                        mark_via_cell(gx, gy, ip["net"])
                        entry_lay = IN2 if (is_6l and (not is_coarse_mod) and (rank % 3 == 2)) else (IN2 if (is_6l and is_coarse_mod and (rank % 4 == 3)) else BOT)
                    usb_fanout_map[ip["idx"]] = (entry_lay, gx, gy, segs)
                    for s in segs:
                        _index_track_bucket(ip["net"], s[0], s[1], s[2], s[3], s[5])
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
            width_tiers = [min(trace_w, 6.0), fine_stem_w]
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
                    _ibox = _small_ic_interiors.get(str(p["des"]))
                    if _ibox is not None and _ibox[0] <= tx <= _ibox[2] and _ibox[1] <= ty <= _ibox[3]:
                        continue
                    for lay in pref_layers:
                        if not cell_allowed(lay, gx, gy, net, allow_keepout=True):
                            continue
                        # Try L-bend H then V, or V then H
                        skip_fh = (max(p["hw"], p["hh"]) + 4.0) if is_fine_pad else 0.0
                        for mid in ((tx, p["y"]), (p["x"], ty)):
                            if (
                                segment_clear_of_foreign_pads(p["x"], p["y"], mid[0], mid[1], lay, net, w_try, skip_start_halo_mil=skip_fh)
                                and segment_clear_of_foreign_pads(mid[0], mid[1], tx, ty, lay, net, w_try)
                                and segment_clear_of_foreign_vias(p["x"], p["y"], mid[0], mid[1], net, w_try)
                                and segment_clear_of_foreign_vias(mid[0], mid[1], tx, ty, net, w_try)
                            ):
                                segs = []
                                if math.hypot(mid[0] - p["x"], mid[1] - p["y"]) > 0.1:
                                    segs.append((p["x"], p["y"], mid[0], mid[1], lay, w_try))
                                if math.hypot(tx - mid[0], ty - mid[1]) > 0.1:
                                    segs.append((mid[0], mid[1], tx, ty, lay, w_try))
                                return lay, gx, gy, segs
        # Fallback: direct snap on pad's layer
        lay = next(iter(p["layers"]))
        return lay, gx0, gy0, [(p["x"], p["y"], gx0 * g_mil, gy0 * g_mil, lay, min(trace_w, 10.0))]

    def find_escape_candidates(p: Dict[str, Any], net: str, trace_w: float, max_cands: int = 6) -> List[Tuple[int, int, int, List[Tuple[float, float, float, float, int, float]]]]:
        """Return up to `max_cands` escape nodes spanning distinct quadrants around `p` so a cul-de-sac on one side never traps a pad."""
        gx0 = int(round(p["x"] / g_mil))
        gy0 = int(round(p["y"] / g_mil))
        pref_layers = [BOT, TOP] if BOT in p["layers"] else [TOP]
        max_rad = max(12, int(round(200.0 / g_mil)))
        is_fine_pad = (BOT not in p["layers"]) and (min(p["hw"], p["hh"]) <= 8.5)
        w_try = min(trace_w, fine_stem_w) if is_fine_pad else min(trace_w, 6.0)
        skip_fh = (max(p["hw"], p["hh"]) + 4.0) if is_fine_pad else 0.0
        found: List[Tuple[int, int, int, List[Tuple[float, float, float, float, int, float]]]] = []
        used_dirs: Set[Tuple[int, int]] = set()
        for rad in range(1, max_rad):
            cands = []
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    if max(abs(dx), abs(dy)) != rad:
                        continue
                    gx, gy = gx0 + dx, gy0 + dy
                    cands.append((math.hypot(gx * g_mil - p["x"], gy * g_mil - p["y"]), gx, gy))
            cands.sort()
            for _, gx, gy in cands:
                tx, ty = gx * g_mil, gy * g_mil
                _ibox = _small_ic_interiors.get(str(p["des"]))
                if _ibox is not None and _ibox[0] <= tx <= _ibox[2] and _ibox[1] <= ty <= _ibox[3]:
                    continue
                d_key = (1 if tx > p["x"] + 10.0 else (-1 if tx < p["x"] - 10.0 else 0), 1 if ty > p["y"] + 10.0 else (-1 if ty < p["y"] - 10.0 else 0))
                if d_key in used_dirs and len(found) >= 2:
                    continue
                for lay in pref_layers:
                    if not cell_allowed(lay, gx, gy, net, allow_keepout=True):
                        continue
                    for mid in ((p["x"], ty), (tx, p["y"])) if p["hh"] >= p["hw"] else ((tx, p["y"]), (p["x"], ty)):
                        if (
                            segment_clear_of_foreign_pads(p["x"], p["y"], mid[0], mid[1], lay, net, w_try, skip_start_halo_mil=skip_fh)
                            and segment_clear_of_foreign_pads(mid[0], mid[1], tx, ty, lay, net, w_try)
                            and segment_clear_of_foreign_vias(p["x"], p["y"], mid[0], mid[1], net, w_try)
                            and segment_clear_of_foreign_vias(mid[0], mid[1], tx, ty, net, w_try)
                        ):
                            segs = []
                            if math.hypot(mid[0] - p["x"], mid[1] - p["y"]) > 0.1:
                                segs.append((p["x"], p["y"], mid[0], mid[1], lay, w_try))
                            if math.hypot(tx - mid[0], ty - mid[1]) > 0.1:
                                segs.append((mid[0], mid[1], tx, ty, lay, w_try))
                            found.append((lay, gx, gy, segs))
                            used_dirs.add(d_key)
                            break
                    if len(found) >= max_cands:
                        return found
        return found

    def astar(start: Tuple[int, int, int], targets: Set[Tuple[int, int, int]], net: str, max_expansions: Optional[int] = None, wide: bool = False) -> Optional[List[Tuple[int, int, int]]]:
        if max_expansions is None:
            # Bounded node budget prevents dead-end fine-pitch pins from burning minutes in pure-Python exhaustion!
            max_expansions = min(48000, max(28000, int(18000 * (20.0 / g_mil) ** 2)))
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
                raw = min(abs(x - tx) + abs(y - ty) + (3 if l != tl else 0) for tl, tx, ty in t_list) * 10
            else:
                dx = (min_tx - x) if x < min_tx else ((x - max_tx) if x > max_tx else 0)
                dy = (min_ty - y) if y < min_ty else ((y - max_ty) if y > max_ty else 0)
                raw = (dx + dy) * 10
            # Mild 1.15x weighted A* focuses search toward target (4x faster on 10mil grids with near-optimal detours)
            return (raw * 23) // 20

        pq = [(h(start), 0, start)]
        came: Dict[Tuple[int, int, int], Optional[Tuple[int, int, int]]] = {start: None}
        g_score = {start: 0}
        expansions = 0

        via_cost = 160 if _is_crystal_net(net) else 45
        # Occupancy cannot change during this one search.
        via_checks = {}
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
                previous = g_score.get(nxt, 10**9)
                if g + 1 >= previous:
                    continue
                if nxt not in targets and not cell_allowed(l, nx_, ny_, net, wide=wide):
                    continue
                # Prefer Horizontal on TOP & IN2, Vertical on BOT
                step_cost = 10 if ((l in (TOP, IN2) and dy == 0) or (l == BOT and dx == 0)) else 15
                if l == TOP:
                    _ec = escape_corridor[nx_][ny_]
                    if _ec is not None and net not in _ec:
                        step_cost += 35
                if track_owner[l][nx_][ny_] == net:
                    step_cost = 1  # reuse own net trace cheaply!
                ng = g + step_cost
                if ng < previous:
                    g_score[nxt] = ng
                    came[nxt] = cur
                    heapq.heappush(pq, (ng + h(nxt), ng, nxt))

            # Via layer switch (never place a via inside a THT drill hole! Penalize foreign vias inside another pin's escape corridor!)
            if not tht_via_block[x][y]:
                _ec_v = escape_corridor[x][y]
                _ec_via_pen = 140 if (_ec_v is not None and net not in _ec_v) else 0
                for ol in sig_layer_ids:
                    if ol == l:
                        continue
                    nxt_v = (ol, x, y)
                    vc = via_cost + (8 if ol == IN2 else 0) + _ec_via_pen
                    ng = g + vc
                    if ng >= g_score.get(nxt_v, 10**9):
                        continue
                    xy = (x, y)
                    if xy not in via_checks:
                        via_checks[xy] = via_owner.get(xy) == net or via_allowed(x, y, net)
                    if via_checks[xy]:
                        g_score[nxt_v] = ng
                        came[nxt_v] = cur
                        heapq.heappush(pq, (ng + h(nxt_v), ng, nxt_v))
        return None

    def emit_seg(net: str, lay: int, x1: float, y1: float, x2: float, y2: float, w: float) -> None:
        if math.hypot(x2 - x1, y2 - y1) < 0.1:
            return
        rx1, ry1, rx2, ry2 = round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)
        tracks_out.append({
            "net": net,
            "layer": 1 if lay == TOP else (2 if lay == BOT else 16),
            "x1": rx1,
            "y1": ry1,
            "x2": rx2,
            "y2": ry2,
            "width": w,
        })
        _index_track_bucket(net, rx1, ry1, rx2, ry2, w)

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
    # Power plane nets already resolved above (`skip_surface_pwrs` / `skip_surface_pwr_set`)
    power_order = [n for n in sorted(nets.keys()) if _is_power_rail(n) and n not in skip_surface_pwr_set]
    other_nets = [
        n for n in sorted(nets.keys())
        if n not in crystal_nets and n not in preferred_order and n not in power_order and n != "GND" and n not in skip_surface_pwr_set
    ]
    base_order = crystal_nets + [n for n in preferred_order if n in nets and n not in crystal_nets] + other_nets + power_order
    promo = [n for n in (promoted_nets or []) if n in nets and n != "GND" and n not in skip_surface_pwr_set]
    route_order = promo + [n for n in base_order if n not in promo]
    if is_surgical_patch:
        route_order = [n for n in route_order if n in rip_net_set]

    # Precompute hollow centers & interior boxes of large 4-sided fine-pitch ICs (e.g. W5500 LQFP-48) so GND/+3V3 pads
    # on those ICs drop short inward 5.2mil stubs + vias straight into the empty 6x6mm IC cavity FIRST!
    # Safety guard: ONLY treat as hollow if ZERO component pads sit inside the cavity box (excludes QFN/ESP32 thermal pads!).
    ic_hollow_centers: Dict[str, Tuple[float, float]] = {}
    ic_hollow_boxes: Dict[str, Tuple[float, float, float, float]] = {}
    for _ic_d in fine_ic_groups:
        _ips = [p for p in enriched if str(p["des"]) == _ic_d and BOT not in p["layers"]]
        if len(_ips) >= 20:
            _minx, _maxx = min(p["x"] for p in _ips), max(p["x"] for p in _ips)
            _miny, _maxy = min(p["y"] for p in _ips), max(p["y"] for p in _ips)
            _bx0, _by0, _bx1, _by1 = _minx + 36.0, _miny + 36.0, _maxx - 36.0, _maxy - 36.0
            if _bx1 - _bx0 >= 120.0 and _by1 - _by0 >= 120.0:
                _has_inner_pad = any(
                    (_bx0 - 5.0 <= p["x"] <= _bx1 + 5.0 and _by0 - 5.0 <= p["y"] <= _by1 + 5.0)
                    for p in enriched
                )
                if not _has_inner_pad:
                    ic_hollow_centers[_ic_d] = ((_minx + _maxx) / 2.0, (_miny + _maxy) / 2.0)
                    ic_hollow_boxes[_ic_d] = (_bx0, _by0, _bx1, _by1)

    def _stitch_plane_pad_inward_or_nearby(
        pp: Dict[str, Any],
        plane_net: str,
        connected_set: Optional[Set[Tuple[int, int, int]]] = None,
        inside_hollow_only: bool = False,
    ) -> bool:
        """Connect an SMD pad on `plane_net` (GND or +3V3) to a clean via (preferring hollow IC interior first!)."""
        gx0 = int(round(pp["x"] / g_mil))
        gy0 = int(round(pp["y"] / g_mil))
        is_fine = min(pp["hw"], pp["hh"]) <= 8.5
        stub_w = fine_stem_w if is_fine else (sig_w_fine if g_mil <= 10.5 else (8.0 if plane_net == "GND" else 10.0))
        hc = ic_hollow_centers.get(str(pp["des"]))
        hbox = ic_hollow_boxes.get(str(pp["des"])) if inside_hollow_only else None
        if inside_hollow_only and hbox is None:
            return False
        max_rad = max(20, int(round(360.0 / g_mil)))
        for rad in range(1, max_rad):
            cands = []
            for dx in range(-rad, rad + 1):
                for dy in range(-rad, rad + 1):
                    if max(abs(dx), abs(dy)) != rad:
                        continue
                    gx, gy = gx0 + dx, gy0 + dy
                    vx, vy = gx * g_mil, gy * g_mil
                    if hbox is not None and not (hbox[0] <= vx <= hbox[2] and hbox[1] <= vy <= hbox[3]):
                        continue
                    if not via_allowed(gx, gy, plane_net, tight_plane_stitch=True):
                        continue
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
                pad_tip_r = max(14.0, max(pp["hw"], pp["hh"]) + 4.0) if is_fine else 14.0
                skip_h = pad_tip_r if is_fine else 0.0
                for mid in mids:
                    if not (segment_clear_of_foreign_pads(pp["x"], pp["y"], mid[0], mid[1], TOP, plane_net, stub_w, skip_start_halo_mil=skip_h) and segment_clear_of_foreign_pads(mid[0], mid[1], vx, vy, TOP, plane_net, stub_w)):
                        continue
                    ok_cells = True
                    for (ax, ay, bx, by) in ((pp["x"], pp["y"], mid[0], mid[1]), (mid[0], mid[1], vx, vy)):
                        steps = max(1, int(math.hypot(bx - ax, by - ay) / (g_mil * 0.5)))
                        for s in range(1, steps + 1):
                            cx_s = ax + (bx - ax) * s / steps
                            cy_s = ay + (by - ay) * s / steps
                            if math.hypot(cx_s - pp["x"], cy_s - pp["y"]) < pad_tip_r:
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
                        vias_out.append({"net": plane_net, "x": vx, "y": vy, "hole": via_hole, "diameter": via_od})
                        mark_via_cell(gx, gy, plane_net)
                        mark_segment_cells(TOP, pp["x"], pp["y"], mid[0], mid[1], plane_net, wide=False)
                        mark_segment_cells(TOP, mid[0], mid[1], vx, vy, plane_net, wide=False)
                        if connected_set is not None:
                            connected_set.add((TOP, gx, gy))
                            connected_set.add((BOT, gx, gy))
                        return True
        return False

    # Rip-up-promoted plane-stitch pads stitch AFTER `promo` signal nets and BEFORE `rest_order` nets!
    # That way promoted signal nets (e.g. ETH_CS, ETH_TXN) route first, then tight plane pads (U4.16/U4.19/R15.2)
    # lock their short vias, and the remaining non-conflicting nets route cleanly around both!
    pwr_connected_map: Dict[str, Set[Tuple[int, int, int]]] = {pn: set(seeded_pwr_nodes.get(pn, ())) for pn in skip_surface_pwrs}
    pre_stitched_pwr_idxs: Set[int] = set()
    pre_stitched_gnd_idxs: Set[int] = set()
    gnd_connected_nodes: Set[Tuple[int, int, int]] = set(seeded_gnd_nodes)

    # Exact-geometry staggered hollow-cavity pre-stitch for 4-sided fine-pitch ICs (e.g. W5500 LQFP-48):
    # Alternating 19.7mil-pitch GND/power pads drop straight 5.2mil inward stubs into two staggered rings
    # (56mil / 88mil / 120mil inside the 260x260mil empty cavity), guaranteeing >= 7.1mil stub-to-via and
    # >= 17.6mil via-to-via DRC clearance while leaving 100% of the IC's outer perimeter free for signals!
    def _pre_stitch_hollow_ic_plane_pads() -> None:
        if not ic_hollow_boxes:
            return
        plane_targets: List[str] = ["GND"] + list(skip_surface_pwrs)
        cavity_vias: List[Tuple[str, float, float]] = []
        cavity_segs: List[Tuple[str, float, float, float, float, float]] = []

        def _pt_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
            dx, dy = x2 - x1, y2 - y1
            l2 = dx * dx + dy * dy
            if l2 < 1e-9:
                return math.hypot(px - x1, py - y1)
            t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
            return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))

        def _segs_min_dist(ax1: float, ay1: float, ax2: float, ay2: float, bx1: float, by1: float, bx2: float, by2: float) -> float:
            # Check intersection first
            def _ccw(px: float, py: float, qx: float, qy: float, rx: float, ry: float) -> float:
                return (qx - px) * (ry - py) - (qy - py) * (rx - px)
            d1, d2 = _ccw(ax1, ay1, ax2, ay2, bx1, by1), _ccw(ax1, ay1, ax2, ay2, bx2, by2)
            d3, d4 = _ccw(bx1, by1, bx2, by2, ax1, ay1), _ccw(bx1, by1, bx2, by2, ax2, ay2)
            if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
                return 0.0
            return min(
                _pt_seg_dist(ax1, ay1, bx1, by1, bx2, by2),
                _pt_seg_dist(ax2, ay2, bx1, by1, bx2, by2),
                _pt_seg_dist(bx1, by1, ax1, ay1, ax2, ay2),
                _pt_seg_dist(bx2, by2, ax1, ay1, ax2, ay2),
            )

        for _ic_d, hbox in ic_hollow_boxes.items():
            ic_cx, ic_cy = ic_hollow_centers[_ic_d]
            bx0, by0, bx1, by1 = hbox
            ic_plane_pads = [
                p for p in enriched
                if str(p["des"]) == _ic_d and BOT not in p["layers"] and p["net"] in plane_targets
            ]
            # Group by side so adjacent 19.7mil pads stagger cleanly into inner/outer rings
            sides_p: Dict[str, List[Dict[str, Any]]] = {"B": [], "T": [], "L": [], "R": []}
            for pp in ic_plane_pads:
                dx_c, dy_c = pp["x"] - ic_cx, pp["y"] - ic_cy
                if abs(dy_c) >= abs(dx_c):
                    sides_p["T" if dy_c > 0 else "B"].append(pp)
                else:
                    sides_p["R" if dx_c > 0 else "L"].append(pp)

            stub_w = 5.2
            via_r = via_od / 2.0
            for s_key, spads in sides_p.items():
                if not spads:
                    continue
                is_h = s_key in ("B", "T")
                spads.sort(key=(lambda it: it["x"]) if is_h else (lambda it: it["y"]))
                in_dir = -1.0 if s_key in ("T", "R") else 1.0
                for rank, pp in enumerate(spads):
                    pnet = pp["net"]
                    px, py = pp["x"], pp["y"]
                    # Alternate depths for adjacent pads: 58 / 90 / 122mil inward so 20mil vias clear by 17.6mil!
                    depth_order = [58.0, 90.0, 122.0, 74.0, 106.0] if (rank % 2 == 0) else [90.0, 58.0, 122.0, 106.0, 74.0]
                    lat_order = [0.0, 10.0, -10.0, 20.0, -20.0]
                    placed_ok = False
                    for dep in depth_order:
                        for lat in lat_order:
                            if is_h:
                                vx = px + lat
                                vy = py + in_dir * dep
                                segs_try = [(px, py, px, vy)] if abs(lat) < 0.1 else [(px, py, px, py + in_dir * 42.0), (px, py + in_dir * 42.0, vx, vy)]
                            else:
                                vx = px + in_dir * dep
                                vy = py + lat
                                segs_try = [(px, py, vx, py)] if abs(lat) < 0.1 else [(px, py, px + in_dir * 42.0, py), (px + in_dir * 42.0, py, vx, vy)]
                            if not (bx0 + via_r + 2.0 <= vx <= bx1 - via_r - 2.0 and by0 + via_r + 2.0 <= vy <= by1 - via_r - 2.0):
                                continue
                            if vy > route_keepout_y - 15.0:
                                continue
                            gx, gy = int(round(vx / g_mil)), int(round(vy / g_mil))
                            if not (2 <= gx < nx - 2 and 2 <= gy < ny - 2):
                                continue
                            if tht_via_block[gx][gy]:
                                continue
                            # Check exact geometric clearance vs ALL existing vias (both cavity vias and already-placed fanout vias!)
                            geo_ok = True
                            bx_v, by_v = int(vx // 50.0), int(vy // 50.0)
                            for dbx in (-1, 0, 1):
                                for dby in (-1, 0, 1):
                                    for vnet, ovx, ovy in via_buckets.get((bx_v + dbx, by_v + dby), ()):
                                        d_vv = math.hypot(vx - ovx, vy - ovy)
                                        req_vv = (via_od + 6.5) if vnet != pnet else (via_od + 2.0)
                                        if d_vv < req_vv:
                                            geo_ok = False
                                            break
                                    if not geo_ok:
                                        break
                                if not geo_ok:
                                    break
                            if not geo_ok:
                                continue
                            # Check exact geometric clearance vs ALL already-emitted foreign tracks (both cavity stubs & IC fanout stems!)
                            for dbx in (-1, 0, 1):
                                for dby in (-1, 0, 1):
                                    for snet, sx1, sy1, sx2, sy2, sw in track_buckets.get((bx_v + dbx, by_v + dby), ()):
                                        if snet == pnet:
                                            continue
                                        if _pt_seg_dist(vx, vy, sx1, sy1, sx2, sy2) < via_r + sw / 2.0 + 6.4:
                                            geo_ok = False
                                            break
                                        for (ax1, ay1, ax2, ay2) in segs_try:
                                            if _segs_min_dist(ax1, ay1, ax2, ay2, sx1, sy1, sx2, sy2) < (stub_w + sw) / 2.0 + 6.4:
                                                geo_ok = False
                                                break
                                        if not geo_ok:
                                            break
                                    if not geo_ok:
                                        break
                                if not geo_ok:
                                    break
                            if not geo_ok:
                                continue
                            # Also check our candidate stubs against ALL existing foreign vias!
                            for (ax1, ay1, ax2, ay2) in segs_try:
                                if not segment_clear_of_foreign_vias(ax1, ay1, ax2, ay2, pnet, stub_w):
                                    geo_ok = False
                                    break
                            if not geo_ok:
                                continue
                            # Check foreign pads clearance along stub & via (exact geometry vs vias/tracks already checked above -> check_halo=False!)
                            pad_tip_r = max(14.0, max(pp["hw"], pp["hh"]) + 4.0)
                            for idx_s, (ax1, ay1, ax2, ay2) in enumerate(segs_try):
                                sk = pad_tip_r if idx_s == 0 else 0.0
                                if not segment_clear_of_foreign_pads(ax1, ay1, ax2, ay2, TOP, pnet, stub_w, skip_start_halo_mil=sk, check_halo=False):
                                    geo_ok = False
                                    break
                            if not geo_ok:
                                continue
                            # Check via clear of all foreign pads on TOP & BOT
                            for fp in enriched:
                                if fp["net"] == pnet and not fp.get("is_shell_ko") and not fp.get("is_slot_tht"):
                                    continue
                                if seg_dist_to_rect(vx, vy, vx, vy, fp["x"], fp["y"], fp["hw"], fp["hh"]) < via_r + 7.5:
                                    geo_ok = False
                                    break
                            if not geo_ok:
                                continue
                            # Emit crisp exact-coordinate radial stub + cavity via!
                            sig_w_guard = 5.8 if g_mil <= 10.5 else 8.0
                            stub_halo_r = stub_w * 0.5 + sig_w_guard * 0.5 + 6.8
                            for (ax1, ay1, ax2, ay2) in segs_try:
                                emit_seg(pnet, TOP, ax1, ay1, ax2, ay2, stub_w)
                                cavity_segs.append((pnet, ax1, ay1, ax2, ay2, stub_w))
                                sx0 = max(0, int(math.floor((min(ax1, ax2) - stub_halo_r) / g_mil)))
                                sx1 = min(nx - 1, int(math.ceil((max(ax1, ax2) + stub_halo_r) / g_mil)))
                                sy0 = max(0, int(math.floor((min(ay1, ay2) - stub_halo_r) / g_mil)))
                                sy1 = min(ny - 1, int(math.ceil((max(ay1, ay2) + stub_halo_r) / g_mil)))
                                for sx in range(sx0, sx1 + 1):
                                    for sy in range(sy0, sy1 + 1):
                                        d_st = _pt_seg_dist(sx * g_mil, sy * g_mil, ax1, ay1, ax2, ay2)
                                        if d_st <= stub_halo_r:
                                            halo_owners[TOP][sx][sy].add(pnet)
                                        if d_st <= g_mil * 0.6:
                                            track_owner[TOP][sx][sy] = pnet
                            vias_out.append({"net": pnet, "x": round(vx, 2), "y": round(vy, 2), "hole": via_hole, "diameter": via_od})
                            cavity_vias.append((pnet, vx, vy))
                            mark_via_cell(gx, gy, pnet, exact_xy=(vx, vy))
                            if pnet == "GND":
                                pre_stitched_gnd_idxs.add(pp["idx"])
                                gnd_connected_nodes.add((TOP, gx, gy))
                                gnd_connected_nodes.add((BOT, gx, gy))
                            else:
                                pre_stitched_pwr_idxs.add(pp["idx"])
                                pwr_connected_map[pnet].add((TOP, gx, gy))
                                pwr_connected_map[pnet].add((BOT, gx, gy))
                            placed_ok = True
                            break
                        if placed_ok:
                            break

    # 6-Layer JLCPCB Free Via-in-Pad (VIP: 6mil/12mil = 0.15/0.30mm resin-plugged):
    # On 6-layer boards, drop compact 6/12mil Via-in-Pad directly on fine-pitch IC power/GND pads
    # (e.g. 0.35mm QFN-104 ESP32-P4, 0.40mm WQFN-20 ES8311) so inner-plane pins connect instantly
    # with ZERO perimeter routing consumption and >= 3.6mil clearance to neighbor pads!
    def _pre_stitch_6l_fine_vip() -> None:
        if not use_6l_microvia:
            return
        vip_targets: Set[str] = {"GND"} | skip_surface_pwr_set
        vip_r = 6.0  # 12mil OD (0.30mm) / 6mil drill (0.15mm) — JLCPCB 6L free resin-plugged VIP
        for _ic_d in fine_ic_groups:
            ic_plane_pads = [
                p for p in enriched
                if str(p["des"]) == _ic_d
                and BOT not in p["layers"]
                and p["net"] in vip_targets
                and min(p["hw"], p["hh"]) <= 8.5
                and p["idx"] not in pre_stitched_gnd_idxs
                and p["idx"] not in pre_stitched_pwr_idxs
            ]
            for pp in ic_plane_pads:
                pnet = pp["net"]
                vx, vy = pp["x"], pp["y"]
                gx, gy = int(round(vx / g_mil)), int(round(vy / g_mil))
                if not (2 <= gx < nx - 2 and 2 <= gy < ny - 2) or tht_via_block[gx][gy]:
                    continue
                vip_ok = True
                for fp in enriched:
                    if fp["idx"] == pp["idx"] or (fp["net"] == pnet and not fp.get("is_shell_ko") and not fp.get("is_slot_tht")):
                        continue
                    if seg_dist_to_rect(vx, vy, vx, vy, fp["x"], fp["y"], fp["hw"], fp["hh"]) < vip_r + 3.6:
                        vip_ok = False
                        break
                if not vip_ok:
                    continue
                bx_v, by_v = int(vx // 50.0), int(vy // 50.0)
                for dbx in (-1, 0, 1):
                    for dby in (-1, 0, 1):
                        for vnet, ovx, ovy in via_buckets.get((bx_v + dbx, by_v + dby), ()):
                            if math.hypot(vx - ovx, vy - ovy) < (15.8 if vnet != pnet else 13.5):
                                vip_ok = False
                                break
                        if not vip_ok:
                            break
                    if not vip_ok:
                        break
                if not vip_ok:
                    continue
                vias_out.append({"net": pnet, "x": round(vx, 2), "y": round(vy, 2), "hole": 6, "diameter": 12})
                via_buckets[(bx_v, by_v)].append((pnet, vx, vy))
                via_cells.add((gx, gy))
                via_owner[(gx, gy)] = pnet
                vr_bot = max(1, int(math.ceil((vip_r + sig_w_fine * 0.5 + 4.2) / g_mil)))
                for dx_b in range(-vr_bot, vr_bot + 1):
                    for dy_b in range(-vr_bot, vr_bot + 1):
                        nx_b, ny_b = gx + dx_b, gy + dy_b
                        if 0 <= nx_b < nx and 0 <= ny_b < ny:
                            if math.hypot(nx_b * g_mil - vx, ny_b * g_mil - vy) <= vip_r + sig_w_fine * 0.5 + 4.4:
                                halo_owners[BOT][nx_b][ny_b].add(pnet)
                if pnet == "GND":
                    pre_stitched_gnd_idxs.add(pp["idx"])
                    gnd_connected_nodes.add((TOP, gx, gy))
                    gnd_connected_nodes.add((BOT, gx, gy))
                else:
                    pre_stitched_pwr_idxs.add(pp["idx"])
                    pwr_connected_map[pnet].add((TOP, gx, gy))
                    pwr_connected_map[pnet].add((BOT, gx, gy))

    if not is_surgical_patch:
        _pre_stitch_hollow_ic_plane_pads()
        _pre_stitch_6l_fine_vip()

    def _stitch_priority_plane_pads() -> None:
        if not priority_plane_pads:
            return
        for pnet in skip_surface_pwrs:
            pnodes = pwr_connected_map[pnet]
            for pp in nets[pnet]:
                tag = f"{pnet}:{pp['des']}.{pp['num']}"
                if (tag in priority_plane_pads or f"{pp['des']}.{pp['num']}" in priority_plane_pads) and BOT not in pp["layers"]:
                    in_hollow = str(pp["des"]) in ic_hollow_centers
                    if _stitch_plane_pad_inward_or_nearby(pp, pnet, pnodes, inside_hollow_only=in_hollow) or _stitch_plane_pad_inward_or_nearby(pp, pnet, pnodes, inside_hollow_only=False):
                        pre_stitched_pwr_idxs.add(pp["idx"])
        for gp in nets.get("GND", []):
            tag_g = f"GND:{gp['des']}.{gp['num']}"
            if tag_g in priority_plane_pads and BOT not in gp["layers"]:
                in_hollow = str(gp["des"]) in ic_hollow_centers
                if _stitch_plane_pad_inward_or_nearby(gp, "GND", gnd_connected_nodes, inside_hollow_only=in_hollow) or _stitch_plane_pad_inward_or_nearby(gp, "GND", gnd_connected_nodes, inside_hollow_only=False):
                    pre_stitched_gnd_idxs.add(gp["idx"])

    promo_set_len = len(promo)
    plane_pads_stitched_mid = False
    if promo_set_len == 0:
        _stitch_priority_plane_pads()
        plane_pads_stitched_mid = True

    for net_idx_loop, net in enumerate(route_order):
        if (not plane_pads_stitched_mid) and net_idx_loop == promo_set_len:
            _stitch_priority_plane_pads()
            plane_pads_stitched_mid = True
        plist = nets[net]
        if len(plist) < 2:
            continue
        is_power = _is_power_rail(net)
        # On dense 10mil fine-grid 4L/6L boards, use 5.8mil (0.147mm) signal traces: 4.5mil clear of 5.2mil fanouts
        # at 10mil pitch, 14.2mil clear of signals at 20mil pitch, and 6.10mil > 6.0mil clear of 22mil vias at 20mil!
        trace_w = eff_power_w if is_power else (sig_w_fine if g_mil <= 10.5 else 8.0)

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
            for lay_t in sig_layer_ids:
                connected_nodes.add((lay_t, escapes[0][1], escapes[0][2]))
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
            seg_w = trace_w
            seg_wide = is_power
            path = None
            # AI-Guided Strategic Waypoint Chaining (when `--waypoints` specifies intermediate points for this net):
            # Snaps each waypoint to the nearest DRC-clear cell within +-2 grid cells so AI never needs exact grid math!
            _wps = (net_waypoints or {}).get(net)
            if _wps:
                _cur_node = start
                _chain: List[Tuple[int, int, int]] = []
                _wp_ok = True
                for _wx, _wy, _wlay in _wps:
                    _wgx, _wgy = int(round(_wx / g_mil)), int(round(_wy / g_mil))
                    _cand_lays = (_wlay,) if (_wlay is not None and _wlay in sig_layer_ids) else sig_layer_ids
                    _wp_zone: Set[Tuple[int, int, int]] = set()
                    for _rad in range(0, 3):
                        for _dxw in range(-_rad, _rad + 1):
                            for _dyw in range(-_rad, _rad + 1):
                                for _wl in _cand_lays:
                                    if cell_allowed(_wl, _wgx + _dxw, _wgy + _dyw, net, wide=seg_wide):
                                        _wp_zone.add((_wl, _wgx + _dxw, _wgy + _dyw))
                        if _wp_zone:
                            break
                    if not _wp_zone:
                        _wp_ok = False
                        break
                    _seg_p = astar(_cur_node, _wp_zone, net, wide=seg_wide)
                    if not _seg_p:
                        _wp_ok = False
                        break
                    _chain.extend(_seg_p if not _chain else _seg_p[1:])
                    _cur_node = _seg_p[-1]
                if _wp_ok and _chain:
                    _seg_last = astar(_cur_node, connected_nodes, net, wide=seg_wide)
                    if _seg_last:
                        path = _chain + _seg_last[1:]
            if not path:
                path = astar(start, connected_nodes, net, wide=seg_wide)
            def _seg_clear_tracks(sx1: float, sy1: float, sx2: float, sy2: float, s_lay: int, s_net: str, s_w: float) -> bool:
                s_layer_id = 1 if s_lay == TOP else (2 if s_lay == BOT else 16)
                trk_clr = 5.2 if is_6l else 6.5
                for ot in tracks_out:
                    if ot["layer"] != s_layer_id or ot["net"] == s_net:
                        continue
                    if _seg_to_seg_dist(sx1, sy1, sx2, sy2, ot["x1"], ot["y1"], ot["x2"], ot["y2"]) < (s_w + ot["width"]) * 0.5 + trk_clr:
                        return False
                return True

            if not path and is_power and g_mil <= 10.5:
                seg_w = sig_w_fine
                seg_wide = False
                path = astar(start, connected_nodes, net, max_expansions=25000, wide=False)
                if path:
                    # Upgrade fallback surface power trunk to the widest DRC-safe width (12.0 mil -> 10.0 mil)
                    # so +5V / VBUS trunks avoid PCB-Q07 (<12 mil) wherever copper clearance actually allows!
                    for cand_pw in (12.0, 10.0):
                        if cand_pw <= seg_w:
                            break
                        pw_ok = True
                        for _pi in range(1, len(path)):
                            _a, _b = path[_pi - 1], path[_pi]
                            if _a[0] != _b[0]:
                                continue
                            _x1, _y1 = _a[1] * g_mil, _a[2] * g_mil
                            _x2, _y2 = _b[1] * g_mil, _b[2] * g_mil
                            if not segment_clear_of_foreign_pads(_x1, _y1, _x2, _y2, _a[0], net, cand_pw):
                                pw_ok = False
                                break
                            if not segment_clear_of_foreign_vias(_x1, _y1, _x2, _y2, net, cand_pw):
                                pw_ok = False
                                break
                            if not _seg_clear_tracks(_x1, _y1, _x2, _y2, _a[0], net, cand_pw):
                                pw_ok = False
                                break
                        if pw_ok:
                            seg_w = cand_pw
                            break
            if not path:
                # Multi-quadrant escape rescue (throttled to 15,000 expansions/cand so dead-end pins never burn minutes!)
                alt_w = min(seg_w, sig_w_fine) if g_mil <= 10.5 else min(seg_w, 6.0)
                extra_targets: Dict[Tuple[int, int, int], List[Tuple[float, float, float, float, int, float]]] = {}
                _e0p = escapes[0][3]
                if len(plist) == 2 and not (_e0p["idx"] in usb_fanout_map and min(_e0p["hw"], _e0p["hh"]) <= 8.5):
                    for al_t, agx_t, agy_t, asegs_t in find_escape_candidates(_e0p, net, alt_w, max_cands=3):
                        tnode = (al_t, agx_t, agy_t)
                        if tnode not in connected_nodes:
                            extra_targets[tnode] = asegs_t
                all_targets = connected_nodes | set(extra_targets.keys())
                if extra_targets:
                    path = astar(start, all_targets, net, max_expansions=15000, wide=False)
                    if path:
                        seg_w = alt_w
                        seg_wide = False
                if not path and not (rp["idx"] in usb_fanout_map and min(rp["hw"], rp["hh"]) <= 8.5):
                    for al_s, agx_s, agy_s, asegs_s in find_escape_candidates(rp, net, alt_w, max_cands=4):
                        if (al_s, agx_s, agy_s) == start:
                            continue
                        path_alt = astar((al_s, agx_s, agy_s), all_targets, net, max_expansions=15000, wide=False)
                        if path_alt:
                            for s_alt in asegs_s:
                                emit_seg(net, s_alt[4], s_alt[0], s_alt[1], s_alt[2], s_alt[3], s_alt[5])
                                mark_segment_cells(s_alt[4], s_alt[0], s_alt[1], s_alt[2], s_alt[3], net, wide=False)
                            mark_track_cell(al_s, agx_s, agy_s, net, wide=False)
                            path = path_alt
                            seg_w = alt_w
                            seg_wide = False
                            break
                if path and path[-1] in extra_targets:
                    for s_tgt in extra_targets[path[-1]]:
                        emit_seg(net, s_tgt[4], s_tgt[0], s_tgt[1], s_tgt[2], s_tgt[3], s_tgt[5])
                        mark_segment_cells(s_tgt[4], s_tgt[0], s_tgt[1], s_tgt[2], s_tgt[3], net, wide=False)
                    mark_track_cell(path[-1][0], path[-1][1], path[-1][2], net, wide=False)
                    connected_nodes.add(path[-1])
            if not path:
                failed_connections.append(f"{net}: {rp['des']}.{rp['num']}")
                continue

            # Compress collinear segments & emit tracks + vias (with per-segment DRC-safe power trunk widening
            # so fallback surface power routes neck down ONLY at tight pads while trunks stay >= 12~15 mil!)
            def _emit_path_seg(s_lay: int, sx1: float, sy1: float, sx2: float, sy2: float, base_w: float) -> None:
                use_w = base_w
                if is_power and use_w < eff_power_w and math.hypot(sx2 - sx1, sy2 - sy1) >= 40.0:
                    for cand_pw in (eff_power_w, 12.0, 10.0):
                        if cand_pw <= use_w:
                            break
                        if (
                            segment_clear_of_foreign_pads(sx1, sy1, sx2, sy2, s_lay, net, cand_pw)
                            and segment_clear_of_foreign_vias(sx1, sy1, sx2, sy2, net, cand_pw)
                            and _seg_clear_tracks(sx1, sy1, sx2, sy2, s_lay, net, cand_pw)
                        ):
                            use_w = cand_pw
                            break
                emit_seg(net, s_lay, sx1, sy1, sx2, sy2, use_w)
                if use_w >= 11.5 and not seg_wide:
                    mark_segment_cells(s_lay, sx1, sy1, sx2, sy2, net, wide=True)

            seg_start = path[0]
            prev = path[0]
            mark_track_cell(prev[0], prev[1], prev[2], net, wide=seg_wide)
            connected_nodes.add(prev)
            for i in range(1, len(path)):
                cur = path[i]
                if cur[0] != prev[0]:
                    # Flush current layer segment, place via only if no same-net via already exists at (prev[1], prev[2])!
                    _emit_path_seg(seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, seg_w)
                    if (prev[1], prev[2]) not in via_cells:
                        vias_out.append({"net": net, "x": prev[1] * g_mil, "y": prev[2] * g_mil, "hole": via_hole, "diameter": via_od})
                        mark_via_cell(prev[1], prev[2], net)
                    seg_start = cur
                else:
                    # Check direction change
                    if i >= 2 and path[i - 2][0] == prev[0]:
                        dx1, dy1 = prev[1] - path[i - 2][1], prev[2] - path[i - 2][2]
                        dx2, dy2 = cur[1] - prev[1], cur[2] - prev[2]
                        if (dx1, dy1) != (dx2, dy2):
                            _emit_path_seg(seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, seg_w)
                            seg_start = prev
                mark_track_cell(cur[0], cur[1], cur[2], net, wide=seg_wide)
                connected_nodes.add(cur)
                prev = cur
            _emit_path_seg(seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, seg_w)
            if TOP in rp["layers"] and BOT in rp["layers"]:
                for lay_t in sig_layer_ids:
                    connected_nodes.add((lay_t, rx, ry))

    # 4/6-Layer Inner Power Plane Via-Stitching for all remaining external SMD power pads (after signals!)
    for pnet in skip_surface_pwrs:
        if is_surgical_patch and pnet not in rip_net_set:
            continue
        pwr_nodes = pwr_connected_map[pnet]
        pwr_need_fallback: List[Dict[str, Any]] = []
        for pp in nets[pnet]:
            if pp["idx"] in pre_stitched_pwr_idxs:
                continue
            if TOP in pp["layers"] and BOT in pp["layers"]:
                pgx, pgy = int(round(pp["x"] / g_mil)), int(round(pp["y"] / g_mil))
                pwr_nodes.add((TOP, pgx, pgy))
                pwr_nodes.add((BOT, pgx, pgy))
                continue  # THT pad already connects directly to inner power plane
            if not _stitch_plane_pad_inward_or_nearby(pp, pnet, pwr_nodes):
                pwr_need_fallback.append(pp)
        # Fallback: connect any remaining tight SMD power pad via A* to EITHER an already-stitched node
        # OR any open `via_allowed` cell within 260mil (dropping a fresh via straight into its inner plane!)
        for pp in pwr_need_fallback:
            pgx0, pgy0 = int(round(pp["x"] / g_mil)), int(round(pp["y"] / g_mil))
            open_via_targets: Set[Tuple[int, int, int]] = set()
            r_lim = max(14, int(round(260.0 / g_mil)))
            for dx in range(-r_lim, r_lim + 1):
                for dy in range(-r_lim, r_lim + 1):
                    if dx * dx + dy * dy <= r_lim * r_lim:
                        gx_v, gy_v = pgx0 + dx, pgy0 + dy
                        if via_allowed(gx_v, gy_v, pnet, tight_plane_stitch=True):
                            open_via_targets.add((TOP, gx_v, gy_v))
                            open_via_targets.add((BOT, gx_v, gy_v))
            combined_targets = pwr_nodes | open_via_targets
            if not combined_targets:
                failed_connections.append(f"{pnet}: {pp['des']}.{pp['num']}")
                continue
            esc_w_p = fine_stem_w if min(pp["hw"], pp["hh"]) <= 8.5 else (sig_w_fine if g_mil <= 10.5 else 6.0)
            stitch_run_w = sig_w_fine if g_mil <= 10.5 else 8.0
            esc_cands = find_escape_candidates(pp, pnet, esc_w_p, max_cands=4)
            if not esc_cands:
                esc_cands = [find_escape_node(pp, pnet, esc_w_p)]
            path_p = None
            segs_e: List[Tuple[float, float, float, float, int, float]] = []
            for lay_e, gx_e, gy_e, segs_try in esc_cands:
                path_try = astar((lay_e, gx_e, gy_e), combined_targets, pnet, max_expansions=15000)
                if path_try:
                    path_p = path_try
                    segs_e = segs_try
                    break
            if not path_p:
                failed_connections.append(f"{pnet}: {pp['des']}.{pp['num']}")
                continue
            for s in segs_e:
                emit_seg(pnet, s[4], s[0], s[1], s[2], s[3], s[5])
                mark_segment_cells(s[4], s[0], s[1], s[2], s[3], pnet, wide=False)
            seg_start = path_p[0]
            prev = path_p[0]
            for i in range(1, len(path_p)):
                cur = path_p[i]
                if cur[0] != prev[0]:
                    emit_seg(pnet, seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, stitch_run_w)
                    vias_out.append({"net": pnet, "x": prev[1] * g_mil, "y": prev[2] * g_mil, "hole": via_hole, "diameter": via_od})
                    mark_via_cell(prev[1], prev[2], pnet)
                    seg_start = cur
                elif i >= 2 and path_p[i - 2][0] == prev[0]:
                    if (prev[1] - path_p[i - 2][1], prev[2] - path_p[i - 2][2]) != (cur[1] - prev[1], cur[2] - prev[2]):
                        emit_seg(pnet, seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, stitch_run_w)
                        seg_start = prev
                mark_track_cell(cur[0], cur[1], cur[2], pnet, wide=False)
                pwr_nodes.add(cur)
                prev = cur
            emit_seg(pnet, seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, stitch_run_w)
            if prev not in pwr_nodes or prev in open_via_targets:
                vias_out.append({"net": pnet, "x": prev[1] * g_mil, "y": prev[2] * g_mil, "hole": via_hole, "diameter": via_od})
                mark_via_cell(prev[1], prev[2], pnet)
                pwr_nodes.add((TOP, prev[1], prev[2]))
                pwr_nodes.add((BOT, prev[1], prev[2]))

    # GND Stitching (runs on EVERY pass so any boxed-in GND SMD pad is caught & rip-up-promoted to priority_plane_pads!):
    # Connect clustered same-component SMD GND pads (e.g. QFN/ESP32 3x3 thermal pad array) on TOP so no via island is isolated
    gnd_pads = nets.get("GND", [])
    by_comp_gnd: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for gp in gnd_pads:
        if BOT not in gp["layers"]:
            by_comp_gnd[f"{gp['des']}:{gp['num']}"].append(gp)
    gnd_run_w = 5.8 if g_mil <= 10.5 else 6.0
    for key, cluster in by_comp_gnd.items():
        if len(cluster) > 1:
            for i in range(len(cluster)):
                for j in range(i + 1, len(cluster)):
                    a, b = cluster[i], cluster[j]
                    if math.hypot(a["x"] - b["x"], a["y"] - b["y"]) <= 80.0:
                        if segment_clear_of_foreign_pads(a["x"], a["y"], b["x"], b["y"], TOP, "GND", gnd_run_w):
                            emit_seg("GND", TOP, a["x"], a["y"], b["x"], b["y"], gnd_run_w)

    gnd_via_count = len(pre_stitched_gnd_idxs) + seeded_gnd_vias
    for gp in ([] if (is_surgical_patch and "GND" not in rip_net_set) else gnd_pads):
        if gp["idx"] in pre_stitched_gnd_idxs:
            continue
        if BOT in gp["layers"]:
            ggx, ggy = int(round(gp["x"] / g_mil)), int(round(gp["y"] / g_mil))
            gnd_connected_nodes.add((TOP, ggx, ggy))
            gnd_connected_nodes.add((BOT, ggx, ggy))
            continue  # THT GND pad already touches Bottom/Inner1 GND pour directly!
        if _stitch_plane_pad_inward_or_nearby(gp, "GND", gnd_connected_nodes):
            gnd_via_count += 1
            continue
        # Full multi-quadrant fallback: connect any remaining tight GND SMD pad via A* to EITHER an already-stitched GND node
        # OR any open `via_allowed` cell within 260mil (dropping a fresh 22mil GND via straight into Inner1/BOT!)
        pgx0, pgy0 = int(round(gp["x"] / g_mil)), int(round(gp["y"] / g_mil))
        open_gnd_targets: Set[Tuple[int, int, int]] = set()
        r_lim_g = max(14, int(round(260.0 / g_mil)))
        for dx in range(-r_lim_g, r_lim_g + 1):
            for dy in range(-r_lim_g, r_lim_g + 1):
                if dx * dx + dy * dy <= r_lim_g * r_lim_g:
                    gx_v, gy_v = pgx0 + dx, pgy0 + dy
                    if via_allowed(gx_v, gy_v, "GND", tight_plane_stitch=True):
                        open_gnd_targets.add((TOP, gx_v, gy_v))
                        open_gnd_targets.add((BOT, gx_v, gy_v))
        gnd_targets = gnd_connected_nodes | open_gnd_targets
        stitched_ok = False
        if gnd_targets:
            esc_w_g = fine_stem_w if min(gp["hw"], gp["hh"]) <= 8.5 else gnd_run_w
            esc_cands_g = find_escape_candidates(gp, "GND", esc_w_g, max_cands=4)
            if not esc_cands_g:
                esc_cands_g = [find_escape_node(gp, "GND", esc_w_g)]
            path_g = None
            segs_g: List[Tuple[float, float, float, float, int, float]] = []
            for lay_g, gx_g, gy_g, segs_try_g in esc_cands_g:
                path_try_g = astar((lay_g, gx_g, gy_g), gnd_targets, "GND", max_expansions=15000)
                if path_try_g:
                    path_g = path_try_g
                    segs_g = segs_try_g
                    break
            if path_g:
                stitched_ok = True
                for s in segs_g:
                    emit_seg("GND", s[4], s[0], s[1], s[2], s[3], s[5])
                    mark_segment_cells(s[4], s[0], s[1], s[2], s[3], "GND", wide=False)
                seg_start = path_g[0]
                prev = path_g[0]
                for i in range(1, len(path_g)):
                    cur = path_g[i]
                    if cur[0] != prev[0]:
                        emit_seg("GND", seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, gnd_run_w)
                        vias_out.append({"net": "GND", "x": prev[1] * g_mil, "y": prev[2] * g_mil, "hole": via_hole, "diameter": via_od})
                        mark_via_cell(prev[1], prev[2], "GND")
                        gnd_via_count += 1
                        seg_start = cur
                    elif i >= 2 and path_g[i - 2][0] == prev[0]:
                        if (prev[1] - path_g[i - 2][1], prev[2] - path_g[i - 2][2]) != (cur[1] - prev[1], cur[2] - prev[2]):
                            emit_seg("GND", seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, gnd_run_w)
                            seg_start = prev
                    mark_track_cell(cur[0], cur[1], cur[2], "GND", wide=False)
                    gnd_connected_nodes.add(cur)
                    prev = cur
                emit_seg("GND", seg_start[0], seg_start[1] * g_mil, seg_start[2] * g_mil, prev[1] * g_mil, prev[2] * g_mil, gnd_run_w)
                if prev not in gnd_connected_nodes or prev in open_gnd_targets:
                    vias_out.append({"net": "GND", "x": prev[1] * g_mil, "y": prev[2] * g_mil, "hole": via_hole, "diameter": via_od})
                    mark_via_cell(prev[1], prev[2], "GND")
                    gnd_via_count += 1
                    gnd_connected_nodes.add((TOP, prev[1], prev[2]))
                    gnd_connected_nodes.add((BOT, prev[1], prev[2]))
        if not stitched_ok and has_inner_planes:
            # On 4L/6L boards where GND has Inner1 plane, record unstitched SMD GND pads so rip-up promotes them!
            if len(by_comp_gnd.get(f"{gp['des']}:{gp['num']}", [])) <= 1:
                failed_connections.append(f"GND: {gp['des']}.{gp['num']}")

    # Skip expensive 45-deg chamfering + antenna counterpoise stitching on intermediate rip-up retry passes!
    if failed_connections and not polish_failed_pass:
        return {
            "passed": len(failed_connections) == 0,
            "grid_mil": g_mil,
            "power_width_mil": power_width_mil,
            "routed_nets": len(route_order),
            "track_count": len(tracks_out),
            "chamfered_corners": 0,
            "via_count": len(vias_out),
            "gnd_stitch_vias": gnd_via_count,
            "failed_connections": failed_connections,
            "tracks": tracks_out,
            "vias": vias_out,
            "gnd_pour_rect": ["R", 20, route_keepout_y, board_w - 40, route_keepout_y - 20, 0, 98],
        }

    # Espressif RF Counterpoise GND Stitching: place clean GND vias along the antenna keep-out boundary
    if not is_surgical_patch:
        boundary_gy = int(round((route_keepout_y - 40.0) / g_mil))
        if 3 <= boundary_gy < ny - 3:
            for bx in range(120, int(board_w) - 100, 220):
                bgx = int(round(bx / g_mil))
                if via_allowed(bgx, boundary_gy, "GND"):
                    vias_out.append({"net": "GND", "x": bgx * g_mil, "y": boundary_gy * g_mil, "hole": 12, "diameter": via_od})
                    mark_via_cell(bgx, boundary_gy, "GND")
                    gnd_via_count += 1

    # Rich local congestion diagnosis when 1+ connections remain unrouted (powers AI-guided 1-second surgical patch!)
    congestion_diagnosis: List[Dict[str, Any]] = []
    if failed_connections:
        pad_by_tag: Dict[str, Dict[str, Any]] = {f"{p['des']}.{p['num']}": p for p in enriched}
        for fc_idx, fc in enumerate(failed_connections[:4]):
            parts_fc = fc.split(":", 1)
            f_net = parts_fc[0].strip()
            f_tag = parts_fc[1].strip() if len(parts_fc) > 1 else ""
            fp = pad_by_tag.get(f_tag)
            if not fp:
                continue
            fgx = int(round(fp["x"] / g_mil))
            fgy = int(round(fp["y"] / g_mil))
            b_dist: Dict[str, float] = {}
            for _dx in range(-6, 7):
                for _dy in range(-6, 7):
                    _qx, _qy = fgx + _dx, fgy + _dy
                    if not (0 <= _qx < nx and 0 <= _qy < ny):
                        continue
                    _dm = math.hypot(_dx, _dy) * g_mil
                    for _ql in sig_layer_ids:
                        _on = track_owner[_ql][_qx][_qy]
                        if _on and _on != f_net and (_on not in b_dist or _dm < b_dist[_on]):
                            b_dist[_on] = _dm
                    _vo = via_owner.get((_qx, _qy))
                    if _vo and _vo != f_net and (_vo not in b_dist or _dm < b_dist[_vo]):
                        b_dist[_vo] = _dm
            blocking_sorted = [k for k, _ in sorted(b_dist.items(), key=lambda kv: (kv[1], kv[0]))[:6]]
            nearest_via_mil = None
            best_vd = 1e9
            for _dx in range(-10, 11):
                for _dy in range(-10, 11):
                    _qx, _qy = fgx + _dx, fgy + _dy
                    if via_allowed(_qx, _qy, f_net):
                        _vd = math.hypot(_dx, _dy)
                        if _vd < best_vd:
                            best_vd = _vd
                            nearest_via_mil = [round(_qx * g_mil, 1), round(_qy * g_mil, 1)]
            diag_item: Dict[str, Any] = {
                "failed": fc,
                "net": f_net,
                "pad": f_tag,
                "pos_mil": [round(fp["x"], 1), round(fp["y"], 1)],
                "blocking_nets": blocking_sorted,
                "nearest_free_via_mil": nearest_via_mil,
            }
            if fc_idx < 2:
                legend_nets = blocking_sorted[:5]
                net_sym = {bn: str(i + 1) for i, bn in enumerate(legend_nets)}
                rows_ascii: List[str] = []
                for _dy in range(4, -5, -1):
                    row_chars: List[str] = []
                    for _dx in range(-4, 5):
                        _qx, _qy = fgx + _dx, fgy + _dy
                        if _dx == 0 and _dy == 0:
                            row_chars.append("P")
                        elif not (0 <= _qx < nx and 0 <= _qy < ny):
                            row_chars.append("X")
                        else:
                            _tn = track_owner[TOP][_qx][_qy]
                            if _tn in net_sym:
                                row_chars.append(net_sym[_tn])
                            elif _tn and _tn != f_net:
                                row_chars.append("*")
                            elif pad_owners[TOP][_qx][_qy] and any(o != f_net for o in pad_owners[TOP][_qx][_qy]):
                                row_chars.append("#")
                            elif via_allowed(_qx, _qy, f_net):
                                row_chars.append("v")
                            elif cell_allowed(TOP, _qx, _qy, f_net):
                                row_chars.append(".")
                            else:
                                row_chars.append(":")
                    rows_ascii.append("".join(row_chars))
                diag_item["top_grid_9x9"] = rows_ascii
                diag_item["legend"] = {v: k for k, v in net_sym.items()}
            congestion_diagnosis.append(diag_item)

    # Final safety guard: strictly deduplicate any coincident same-coordinate vias (prevents JLCEDA Hole-to-Hole DRC!)
    _seen_via_xy: Set[Tuple[float, float]] = set()
    _dedup_vias: List[Dict[str, Any]] = []
    for _v in vias_out:
        _vk = (round(float(_v["x"]), 1), round(float(_v["y"]), 1))
        if _vk not in _seen_via_xy:
            _seen_via_xy.add(_vk)
            _dedup_vias.append(_v)
    vias_out = _dedup_vias

    tracks_smoothed, chamfer_count = _chamfer_right_angles(
        tracks_out,
        vias_out,
        enriched,
        only_nets=(rip_net_set if is_surgical_patch and
                   (failed_connections or not polish_all_on_success) else None),
        merge_only=rip_net_set if is_surgical_patch else None,
    )

    out_plan: Dict[str, Any] = {
        "passed": len(failed_connections) == 0,
        "grid_mil": g_mil,
        "power_width_mil": power_width_mil,
        "routed_nets": len(nets) - (1 if "GND" in nets else 0) if is_surgical_patch else len(route_order),
        "track_count": len(tracks_smoothed),
        "chamfered_corners": chamfer_count,
        "via_count": len(vias_out),
        "gnd_stitch_vias": gnd_via_count,
        "failed_connections": failed_connections,
        "tracks": tracks_smoothed,
        "vias": vias_out,
        "gnd_pour_rect": ["R", 20, route_keepout_y, board_w - 40, route_keepout_y - 20, 0, 98],
    }
    if congestion_diagnosis:
        out_plan["congestion_diagnosis"] = congestion_diagnosis
    return out_plan


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic 2/4/6-Layer 45-deg A* PCB Router")
    parser.add_argument("--pads-json", "--input", "-i", dest="pads_json", required=True, help="JSON file containing pad geometries")
    parser.add_argument("--out", "--output", "-o", dest="out", required=True, help="Output route plan JSON")
    parser.add_argument("--width-mil", type=float, default=None, help="Board width in mil (auto-read from JSON if omitted)")
    parser.add_argument("--height-mil", type=float, default=None, help="Board height in mil (auto-read from JSON if omitted)")
    parser.add_argument("--antenna-keepout-y", type=float, default=None, help="Antenna keepout Y in mil (auto-read from JSON if omitted)")
    parser.add_argument("--layers", type=int, choices=[2, 4, 6], default=None, help="Copper layer count (2, 4, or 6; auto-reads pads JSON `layers`)")
    parser.add_argument("--inner-power-net", default=None, help="Inner2 (Layer 16) power plane net for 4/6L boards (default: auto-detect +3V3 or GND)")
    parser.add_argument("--microvia", action="store_true", help="Allow <0.30mm vias (8/14mil + 6/12mil VIP) on 6L boards (triggers JLCPCB TG155 + 4-wire paid process; omit for 0-cost free 6L coupon!)")
    parser.add_argument("--repair", action="store_true", help="Bounded finer-grid retries and local obstacle negotiation")
    parser.add_argument("--patch-plan", default=None, help="Incremental AI-Guided Surgical Patch (<2s): path to an existing route_plan.json to lock 95-98% untouched nets and rip/reroute only failed + blocking nets")
    parser.add_argument("--rip-nets", default="", help="Comma-separated blocking net names to rip & re-route alongside failed nets in --patch-plan mode")
    parser.add_argument("--prioritize-nets", default="", help="Comma-separated net names to route FIRST in --patch-plan mode")
    parser.add_argument("--waypoints", default=None, help="AI-guided strategic waypoints: 'NET:x_mil,y_mil[,L1|L2|L16][->x2,y2];...' or path/JSON dict")
    parser.add_argument("--auto-rip", action="store_true", help="Auto-rip top blocking nets from congestion_diagnosis in --patch-plan mode")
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
    if args.patch_plan:
        base_plan = json.loads(Path(args.patch_plan).read_text(encoding="utf-8"))
        rip_list = [x.strip() for x in str(args.rip_nets or "").split(",") if x.strip()]
        prio_list = [x.strip() for x in str(args.prioritize_nets or "").split(",") if x.strip()]
        wps_map = parse_waypoints_spec(args.waypoints)
        plan = surgical_patch_route_plan(
            pads,
            base_plan,
            board_w=w_mil,
            board_h=h_mil,
            antenna_keepout_y=ant_y,
            rip_nets=rip_list,
            prioritize_nets=prio_list,
            net_waypoints=wps_map,
            auto_rip=bool(args.auto_rip),
            layers=args.layers,
            inner_power_net=inner_pwr,
            allow_microvia=bool(args.microvia),
        )
    else:
        plan = route_pcb_from_pads(pads, w_mil, h_mil, ant_y, layers=layers, inner_power_net=inner_pwr, allow_microvia=bool(args.microvia))
        if args.repair and not plan["passed"] and 0 < len(plan["failed_connections"]) <= 12 and plan["grid_mil"] > 10:
            # One bounded attempt, without changing placement, stackup or via process.
            candidate = route_pcb_from_pads(pads, w_mil, h_mil, ant_y, max_retries=1, grid_mil=10.0,
                                            layers=layers, inner_power_net=inner_pwr, allow_microvia=bool(args.microvia))
            if len(candidate["failed_connections"]) < len(plan["failed_connections"]):
                plan = candidate
    if (args.patch_plan and (args.auto_rip or Path(args.patch_plan).resolve() == Path(args.out).resolve())
            and not plan["passed"] and len(plan["failed_connections"]) >= len(base_plan["failed_connections"])):
        plan = base_plan
    if args.repair and not plan["passed"]:
        plan = refine_local_routes(pads, plan, board_w=w_mil, board_h=h_mil,
                                   antenna_keepout_y=ant_y, layers=plan["layers"],
                                   inner_power_net=inner_pwr, allow_microvia=bool(args.microvia))
    plan["free_6l_via_compliant"] = all(float(v.get("hole", 12)) >= 11.8 and float(v.get("diameter", 18)) >= 15.8 for v in plan.get("vias", []))
    # Deterministic next-step guidance on routing failure (prefers <2s AI surgical patch over slow blind loops!)
    if not plan["passed"] and plan.get("failed_connections"):
        _blk_cnt: Dict[str, int] = defaultdict(int)
        for _fc in plan["failed_connections"]:
            _rhs = _fc.split(":", 1)[1].strip() if ":" in _fc else ""
            _des = _rhs.split(".", 1)[0].strip() if "." in _rhs else ""
            if _des:
                _blk_cnt[_des] += 1
        _top_blockers = [k for k, _ in sorted(_blk_cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:4]]
        plan["blocker_components"] = _top_blockers
        _diag = plan.get("congestion_diagnosis") or []
        _failed_nets_u = list(dict.fromkeys(_fc.split(":", 1)[0].strip() for _fc in plan["failed_connections"] if ":" in _fc))
        _blocking_nets_u: List[str] = []
        for _di in _diag:
            for _bn in (_di.get("blocking_nets") or []):
                if _bn and _bn != "GND" and _bn not in _failed_nets_u and _bn not in _blocking_nets_u:
                    _blocking_nets_u.append(_bn)
        if 0 < len(plan["failed_connections"]) <= 4 and _blocking_nets_u and not args.patch_plan:
            _rip_arg = ",".join(_blocking_nets_u[:3])
            _prio_arg = ",".join(_failed_nets_u[:3])
            plan["recommended_action"] = "surgical_patch"
            plan["next_fix_cmd"] = (
                f"python scripts/pcb_router.py --pads-json {args.pads_json} --patch-plan {args.out} "
                f"--rip-nets {_rip_arg} --prioritize-nets {_prio_arg} --out {args.out}"
            )
            plan["fix_note"] = (
                "98%+ routed! Run 1-second AI-guided surgical patch (`--patch-plan --rip-nets --prioritize-nets` "
                "and optional `--waypoints \"NET:x_mil,y_mil,L2\"`) using `congestion_diagnosis` instead of re-routing the whole board!"
            )
        elif len(plan["failed_connections"]) >= 4:
            plan["recommended_action"] = "inspect_congestion"
            plan["next_fix_cmd"] = "python scripts/pcb_vision.py --project . --failures-only"
            plan["fix_note"] = "Inspect local congestion before moving parts. Preserve the requested stackup."
        else:
            _movable_blockers = [d for d in _top_blockers if not d.upper().startswith(("USB", "J", "ETH", "RJ", "TF", "SD", "U1"))]
            _refs_arg = ",".join((_movable_blockers or _top_blockers)[:2]) if _top_blockers else "U1"
            plan["recommended_action"] = "move_parts_locally"
            plan["next_fix_cmd"] = (
                f"python scripts/pcb_placer.py move-group --blueprint hardware/pcb_blueprint.json "
                f"--refs {_refs_arg} --dx-mm 3.0 --dy-mm 2.0 --out hardware/pcb_blueprint.json ; "
                f"python scripts/forge_run.py --stage reroute --project . --session <UUID>"
            )
            plan["fix_note"] = (
                "Localized routing blockage: nudge the blocking component(s) 2-4mm with move-group + `--stage reroute` "
                "(or use `--patch-plan --waypoints` for 1s surgical patch). DO NOT rewrite hardware/circuit.json or re-run schematic!"
            )
    Path(args.out).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {
        k: plan[k]
        for k in (
            "passed", "layers", "free_6l_via_compliant", "routed_nets", "track_count",
            "chamfered_corners", "via_count", "gnd_stitch_vias", "failed_connections",
            "surgical_patch", "repair_history", "congestion_diagnosis", "blocker_components",
            "recommended_action", "next_fix_cmd", "fix_note",
        )
        if k in plan
    }
    if plan.get("inner_planes"):
        summary["inner_planes"] = plan["inner_planes"]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if plan["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
