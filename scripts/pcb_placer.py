#!/usr/bin/env python3
"""Deterministic PCB Component Placer & Visual-Refinement Engine for ESP32-Forge.

Designed specifically so even weak / lightweight AI models achieve clean, collision-free,
production-grade PCB component placement BEFORE routing — using real `pad_bbox_mil` and
`center_offset_mil` from `pcb_pads.json` (zero manual coordinate guesswork!):

  # 1-shot automatic PCB placement optimization (snap edge connectors + pull decoupling caps
  # close to ICs + resolve ALL real-envelope collisions + avoid MH1~MH4 & antenna keepout + score HPWL):
  python scripts/pcb_placer.py auto --blueprint hardware/pcb_blueprint.json --pads hardware/pcb_pads.json --out hardware/pcb_blueprint.json

  # Visual-review precision micro-adjustments (all coordinates in mm, written straight to pcb_blueprint.json):
  python scripts/pcb_placer.py snap-edge  --blueprint pcb_blueprint.json --pads pcb_pads.json --ref J1 --edge left --overhang-mm 0.8 --rot 90
  python scripts/pcb_placer.py move-group --blueprint pcb_blueprint.json --refs U1,C1,C2,R3 --dx-mm 4.0 --dy-mm -2.0
  python scripts/pcb_placer.py align      --blueprint pcb_blueprint.json --refs LED1,LED2,R4,R5 --axis y
  python scripts/pcb_placer.py ring       --blueprint pcb_blueprint.json --refs LED3,LED4,LED5,LED6,LED7,LED8,LED9,LED10 --cx-mm 51.5 --cy-mm 16.0 --radius-mm 12.2 --start-deg 135 --step-deg -45
  python scripts/pcb_placer.py score      --blueprint pcb_blueprint.json --pads pcb_pads.json

Then apply updated placement in ~3 seconds (skipping netlist re-import!) and re-verify visually:
  python scripts/pcb_builder.py layout --blueprint hardware/pcb_blueprint.json --session <UUID> --skip-import --pads-out hardware/pcb_pads.json
  python scripts/eda_bridge.py audit-live --session <UUID> --kind pcb --stage layout --out-dir hardware/reports
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MM_TO_MIL = 39.3700787
MIL_TO_MM = 1.0 / MM_TO_MIL
EDGE_PREFIXES = ("USB", "J", "SW", "BT", "DC", "ETH", "RJ", "TF", "SD", "KEY", "BTN", "CON", "CN", "ANT")
POWER_NETS = {"VBUS", "VBUS_5V", "+5V", "5V", "+3V3", "3V3", "3.3V", "VCC", "VDD", "VBAT", "VBAT_SW", "+VBAT", "BAT_P"}


def _get_xy_mm(entry: Dict[str, Any]) -> Tuple[float, float]:
    """Read component (x_mm, y_mm) supporting both {x_mm, y_mm} and {x, y} (mil) formats."""
    if "x_mm" in entry and "y_mm" in entry:
        return float(entry["x_mm"]), float(entry["y_mm"])
    return float(entry.get("x", 0.0)) * MIL_TO_MM, float(entry.get("y", 0.0)) * MIL_TO_MM


def _set_xy_mm(entry: Dict[str, Any], x_mm: float, y_mm: float, rot: Optional[float] = None) -> None:
    """Write component coordinates preserving the blueprint's preferred unit convention."""
    rx = round(float(x_mm), 2)
    ry = round(float(y_mm), 2)
    if "x_mm" in entry or "y_mm" in entry or ("x" not in entry and "y" not in entry):
        entry["x_mm"] = rx
        entry["y_mm"] = ry
        entry["x"] = round(rx * MM_TO_MIL, 1)
        entry["y"] = round(ry * MM_TO_MIL, 1)
    else:
        entry["x"] = round(rx * MM_TO_MIL, 1)
        entry["y"] = round(ry * MM_TO_MIL, 1)
    if rot is not None:
        entry["rot"] = int(round(float(rot))) % 360


def _build_comp_envelopes_mm(
    bp: Dict[str, Any], pads_data: Optional[Dict[str, Any]]
) -> Dict[str, Dict[str, Any]]:
    """Build per-component relative real envelope (left, bottom, right, top in mm around component origin)
    plus center_offset_mm, derived from live `pcb_pads.json` when available."""
    live_by_des: Dict[str, Dict[str, Any]] = {}
    for c in (pads_data or {}).get("components", []):
        des = str(c.get("des", "")).strip()
        if des:
            live_by_des[des] = c

    envs: Dict[str, Dict[str, Any]] = {}
    comps = bp.get("components", {})
    for des, entry in comps.items():
        lc = live_by_des.get(des)
        if lc and isinstance(lc.get("pad_bbox_mil"), (list, tuple)) and len(lc["pad_bbox_mil"]) == 4:
            ox = float(lc.get("x", 0.0)) * MIL_TO_MM
            oy = float(lc.get("y", 0.0)) * MIL_TO_MM
            bb = [float(v) * MIL_TO_MM for v in lc["pad_bbox_mil"]]
            # Add small body courtyard allowance (0.25mm) around pad bbox
            left = max(0.8, (ox - bb[0]) + 0.25)
            bottom = max(0.8, (oy - bb[1]) + 0.25)
            right = max(0.8, (bb[2] - ox) + 0.25)
            top = max(0.8, (bb[3] - oy) + 0.25)
            off = lc.get("center_offset_mil") or [0.0, 0.0]
            envs[des] = {
                "left": round(left, 2),
                "bottom": round(bottom, 2),
                "right": round(right, 2),
                "top": round(top, 2),
                "offset_mm": [round(float(off[0]) * MIL_TO_MM, 2), round(float(off[1]) * MIL_TO_MM, 2)],
                "from_live": True,
            }
        else:
            du = des.upper()
            if du.startswith(("USB", "J1")):
                hw, hh = 4.6, 4.2
            elif du.startswith(("J", "CN", "CON", "BT")):
                hw, hh = 3.8, 3.6
            elif du.startswith(("SW", "KEY", "BTN")):
                hw, hh = 3.5, 2.2
            elif du.startswith("U"):
                hw, hh = 3.2, 3.2
            elif du.startswith(("Q", "D", "Y")):
                hw, hh = 1.8, 1.8
            else:
                hw, hh = 1.3, 0.9
            envs[des] = {
                "left": hw,
                "bottom": hh,
                "right": hw,
                "top": hh,
                "offset_mm": [0.0, 0.0],
                "from_live": False,
            }
    return envs


def _comp_box_mm(entry: Dict[str, Any], env: Dict[str, Any]) -> Tuple[float, float, float, float]:
    cx, cy = _get_xy_mm(entry)
    return (cx - env["left"], cy - env["bottom"], cx + env["right"], cy + env["top"])


def _mounting_holes_mm(bp: Dict[str, Any], pads_data: Optional[Dict[str, Any]]) -> List[Tuple[float, float, float]]:
    holes = (pads_data or {}).get("mounting_holes") or bp.get("mounting_holes") or []
    out: List[Tuple[float, float, float]] = []
    for h in holes:
        hx = float(h.get("x_mm", float(h.get("x", 0.0)) * MIL_TO_MM))
        hy = float(h.get("y_mm", float(h.get("y", 0.0)) * MIL_TO_MM))
        hr = float(h.get("keepout_radius_mm", float(h.get("keepout_radius_mil", 118.0)) * MIL_TO_MM))
        out.append((hx, hy, hr))
    return out


def _is_edge_part(des: str, entry: Dict[str, Any]) -> bool:
    if entry.get("edge"):
        return True
    return des.upper().startswith(EDGE_PREFIXES)


def _extract_net_graph(pads_data: Optional[Dict[str, Any]]) -> Tuple[Dict[str, set], Dict[str, set]]:
    """Return (net_to_comps, comp_to_nets) from live pcb_pads.json."""
    net_to_comps: Dict[str, set] = defaultdict(set)
    comp_to_nets: Dict[str, set] = defaultdict(set)
    for p in (pads_data or {}).get("pads", []):
        des = str(p.get("des", "")).strip()
        net = str(p.get("net", "")).strip()
        if des and net:
            net_to_comps[net].add(des)
            comp_to_nets[des].add(net)
    return net_to_comps, comp_to_nets


def score_pcb_placement(
    bp: Dict[str, Any],
    pads_data: Optional[Dict[str, Any]] = None,
    *,
    min_gap_mm: float = 0.45,
) -> Dict[str, Any]:
    """Score PCB placement before routing: real-envelope overlaps, edge overflow, mounting hole intrusion,
    decoupling distances, and total ratline HPWL (mm)."""
    bw = float(bp.get("width_mm", float((pads_data or {}).get("board_w", 2362.0)) * MIL_TO_MM))
    bh = float(bp.get("height_mm", float((pads_data or {}).get("board_h", 1969.0)) * MIL_TO_MM))
    ant_y_mm = float(bp.get("antenna_keepout_y", float((pads_data or {}).get("antenna_keepout_y", bh * MM_TO_MIL)))) * MIL_TO_MM
    if ant_y_mm <= 0 or ant_y_mm > bh + 5.0:
        ant_y_mm = bh
    envs = _build_comp_envelopes_mm(bp, pads_data)
    holes = _mounting_holes_mm(bp, pads_data)
    comps = bp.get("components", {})
    refs = list(comps.keys())

    overlaps: List[Dict[str, Any]] = []
    hole_collisions: List[Dict[str, Any]] = []
    out_of_board: List[str] = []
    antenna_intrusions: List[str] = []

    for r in refs:
        b = _comp_box_mm(comps[r], envs[r])
        cx, cy = _get_xy_mm(comps[r])
        if not _is_edge_part(r, comps[r]):
            if b[0] < 0.3 or b[1] < 0.3 or b[2] > bw - 0.3 or b[3] > bh - 0.3:
                out_of_board.append(r)
        else:
            if cx < -1.5 or cy < -1.5 or cx > bw + 1.5 or cy > bh + 1.5:
                out_of_board.append(r)
        if ant_y_mm < bh - 2.0 and not r.upper().startswith(("ANT", "U_ESP", "U1")) and b[3] > ant_y_mm:
            antenna_intrusions.append(r)
        for hx, hy, hr in holes:
            # Distance from hole center to component AABB
            dx = max(b[0] - hx, 0.0, hx - b[2])
            dy = max(b[1] - hy, 0.0, hy - b[3])
            if math.hypot(dx, dy) < hr - 0.3:
                hole_collisions.append({"ref": r, "hole_xy_mm": [round(hx, 1), round(hy, 1)]})
                break

    for i in range(len(refs)):
        r1 = refs[i]
        b1 = _comp_box_mm(comps[r1], envs[r1])
        for j in range(i + 1, len(refs)):
            r2 = refs[j]
            b2 = _comp_box_mm(comps[r2], envs[r2])
            gx = max(b2[0] - b1[2], b1[0] - b2[2])
            gy = max(b2[1] - b1[3], b1[1] - b2[3])
            if gx < min_gap_mm and gy < min_gap_mm:
                overlaps.append({"pair": [r1, r2], "gap_mm": round(max(gx, gy), 2)})

    # Compute total signal/power ratline HPWL (mm) & max decoupling distance
    net_to_comps, comp_to_nets = _extract_net_graph(pads_data)
    total_hpwl_mm = 0.0
    for net, cset in net_to_comps.items():
        if net.upper() == "GND" or len(cset) < 2:
            continue
        pts = [_get_xy_mm(comps[c]) for c in cset if c in comps]
        if len(pts) >= 2:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            total_hpwl_mm += (max(xs) - min(xs)) + (max(ys) - min(ys))

    max_decouple_mm = 0.0
    for r in refs:
        if not r.upper().startswith("C"):
            continue
        cnets = comp_to_nets.get(r, set())
        if "GND" not in {n.upper() for n in cnets}:
            continue
        pwr_rails = [n for n in cnets if n.upper() in POWER_NETS or n.upper().startswith(("VDD", "VCC", "+3V3", "+5V"))]
        if not pwr_rails:
            continue
        cx, cy = _get_xy_mm(comps[r])
        best_ic = None
        for pr in pwr_rails:
            for other in net_to_comps.get(pr, set()):
                if other != r and other in comps and other.upper().startswith("U"):
                    ox, oy = _get_xy_mm(comps[other])
                    d = math.hypot(cx - ox, cy - oy)
                    if best_ic is None or d < best_ic:
                        best_ic = d
        if best_ic is not None and best_ic > max_decouple_mm:
            max_decouple_mm = best_ic

    return {
        "board_mm": [round(bw, 2), round(bh, 2)],
        "component_count": len(refs),
        "overlap_count": len(overlaps),
        "overlaps": overlaps[:20],
        "hole_collisions": hole_collisions,
        "out_of_board": out_of_board,
        "antenna_intrusions": antenna_intrusions,
        "total_ratline_hpwl_mm": round(total_hpwl_mm, 1),
        "max_decoupling_dist_mm": round(max_decouple_mm, 1),
        "clean": len(overlaps) == 0 and len(hole_collisions) == 0 and len(out_of_board) == 0 and len(antenna_intrusions) == 0,
    }


def snap_component_to_edge(
    bp: Dict[str, Any],
    ref: str,
    edge: str,
    *,
    pads_data: Optional[Dict[str, Any]] = None,
    overhang_mm: float = 0.0,
    rot: Optional[float] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Snap a connector/switch flush with 'left'|'right'|'top'|'bottom' board edge using real pad_bbox_mil."""
    out = copy.deepcopy(bp)
    comps = out.get("components", {})
    if ref not in comps:
        return out, {"ok": False, "error": f"Component {ref!r} not found in pcb_blueprint.json"}
    bw = float(out["width_mm"])
    bh = float(out["height_mm"])
    envs = _build_comp_envelopes_mm(out, pads_data)
    env = envs[ref]
    cx, cy = _get_xy_mm(comps[ref])
    e = edge.strip().lower()
    if e == "left":
        cx = env["left"] - overhang_mm
    elif e == "right":
        cx = bw - env["right"] + overhang_mm
    elif e == "bottom":
        cy = env["bottom"] - overhang_mm
    elif e == "top":
        cy = bh - env["top"] + overhang_mm
    else:
        return out, {"ok": False, "error": f"Invalid edge {edge!r}; expected left|right|top|bottom"}
    _set_xy_mm(comps[ref], cx, cy, rot=rot)
    comps[ref]["edge"] = e
    return out, {"ok": True, "ref": ref, "edge": e, "x_mm": round(cx, 2), "y_mm": round(cy, 2), "rot": comps[ref].get("rot", 0)}


def resolve_pcb_group_refs(bp: Dict[str, Any], group_query: str) -> List[str]:
    """Resolve PCB component refs belonging to a functional group (matches component.group/func/role or bp.groups)."""
    q = str(group_query or "").strip().lower()
    if not q:
        return []
    out: List[str] = []
    seen: set = set()
    comps = bp.get("components", {})
    for des, entry in comps.items():
        if not isinstance(entry, dict):
            continue
        tags = " ".join(str(entry.get(k, "")) for k in ("group", "func", "role", "zone", "section")).lower()
        if q in tags and des not in seen:
            out.append(des)
            seen.add(des)
    for gname, grefs in (bp.get("groups") or {}).items():
        if q in str(gname).lower() and isinstance(grefs, list):
            for r in grefs:
                rs = str(r).strip()
                if rs in comps and rs not in seen:
                    out.append(rs)
                    seen.add(rs)
    return out


def move_pcb_group(
    bp: Dict[str, Any],
    refs: List[str],
    dx_mm: float,
    dy_mm: float,
    *,
    group: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Translate a group of PCB components (by explicit refs and/or functional --group) by (dx_mm, dy_mm) atomically."""
    out = copy.deepcopy(bp)
    comps = out.get("components", {})
    wanted = {r.strip().upper() for r in refs if r.strip()}
    if group:
        for gr in resolve_pcb_group_refs(out, group):
            wanted.add(gr.upper())
    moved = []
    for des, entry in comps.items():
        if des.upper() in wanted:
            cx, cy = _get_xy_mm(entry)
            _set_xy_mm(entry, cx + dx_mm, cy + dy_mm)
            moved.append(des)
    return out, {"ok": bool(moved), "group": group, "dx_mm": dx_mm, "dy_mm": dy_mm, "moved_refs": moved}


def align_pcb_components(
    bp: Dict[str, Any],
    refs: List[str],
    *,
    axis: str = "y",
    step_mm: Optional[float] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Align PCB components along horizontal (axis='y') or vertical (axis='x') line, with optional uniform spacing."""
    out = copy.deepcopy(bp)
    comps = out.get("components", {})
    ordered = [r.strip() for r in refs if r.strip() and r.strip() in comps]
    if len(ordered) < 2:
        return out, {"ok": False, "error": "Need at least 2 matching components to align"}
    x0, y0 = _get_xy_mm(comps[ordered[0]])
    for idx, des in enumerate(ordered):
        cx, cy = _get_xy_mm(comps[des])
        if axis.lower() == "y":
            ny = y0
            nx = (x0 + idx * step_mm) if step_mm is not None else cx
        else:
            nx = x0
            ny = (y0 + idx * step_mm) if step_mm is not None else cy
        _set_xy_mm(comps[des], nx, ny)
    return out, {"ok": True, "axis": axis.lower(), "step_mm": step_mm, "refs": ordered}


def ring_pcb_components(
    bp: Dict[str, Any],
    refs: List[str],
    *,
    cx_mm: float,
    cy_mm: float,
    radius_mm: float,
    start_deg: float = 135.0,
    step_deg: Optional[float] = None,
    radial_rotate: bool = True,
    rot_offset_deg: float = 0.0,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Place a list of components on a precise polar circle (e.g., BREATH-555 8-LED sunburst ring)."""
    out = copy.deepcopy(bp)
    comps = out.get("components", {})
    ordered = [r.strip() for r in refs if r.strip() and r.strip() in comps]
    if not ordered:
        return out, {"ok": False, "error": "No matching refs found for polar ring placement"}
    d_ang = float(step_deg) if step_deg is not None else (-360.0 / len(ordered))
    placed = []
    for idx, des in enumerate(ordered):
        ang = (start_deg + idx * d_ang) % 360.0
        rad = math.radians(ang)
        x = cx_mm + radius_mm * math.cos(rad)
        y = cy_mm + radius_mm * math.sin(rad)
        rot = (ang + rot_offset_deg) % 360.0 if radial_rotate else None
        _set_xy_mm(comps[des], x, y, rot=rot)
        placed.append({"ref": des, "x_mm": round(x, 2), "y_mm": round(y, 2), "deg": round(ang, 1)})
    return out, {"ok": True, "center_mm": [cx_mm, cy_mm], "radius_mm": radius_mm, "placed": placed}


def auto_place_pcb(
    bp: Dict[str, Any],
    pads_data: Optional[Dict[str, Any]] = None,
    *,
    min_gap_mm: float = 0.50,
    max_iters: int = 60,
    pull_decoupling: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """One-shot deterministic PCB placement cleaner for weak models:
    1. Snap any explicit edge-tagged connectors flush with board edge using real pad_bbox_mil.
    2. Pull far-away decoupling capacitors (> 12mm from their target IC) next to their IC when `pull_decoupling=True`.
    3. Iteratively resolve ALL real-envelope body overlaps, mounting-hole collisions, antenna intrusions,
       and board-edge overflows while keeping edge connectors anchored.
    """
    out = copy.deepcopy(bp)
    bw = float(out["width_mm"])
    bh = float(out["height_mm"])
    ant_y_mm = float(out.get("antenna_keepout_y", float((pads_data or {}).get("antenna_keepout_y", bh * MM_TO_MIL)))) * MIL_TO_MM
    if ant_y_mm <= 0 or ant_y_mm > bh + 5.0:
        ant_y_mm = bh
    envs = _build_comp_envelopes_mm(out, pads_data)
    holes = _mounting_holes_mm(out, pads_data)
    comps = out.get("components", {})
    refs = list(comps.keys())
    before = score_pcb_placement(out, pads_data, min_gap_mm=min_gap_mm)
    orig_xy = {r: _get_xy_mm(comps[r]) for r in refs}

    # 1. Snap explicit edge-tagged parts flush with their designated board edge
    snapped_edges: List[str] = []
    for r in refs:
        edge = comps[r].get("edge")
        if edge in ("left", "right", "top", "bottom"):
            ovh = float(comps[r].get("overhang_mm", 0.6 if r.upper().startswith(("USB", "J1")) else 0.0))
            out, _ = snap_component_to_edge(out, r, edge, pads_data=pads_data, overhang_mm=ovh)
            comps = out["components"]
            snapped_edges.append(r)

    # 2. Pull excessively distant decoupling capacitors (> 12mm from IC) closer to their target IC
    pulled_caps: List[str] = []
    if pull_decoupling and pads_data:
        net_to_comps, comp_to_nets = _extract_net_graph(pads_data)
        for r in refs:
            if not r.upper().startswith("C") or _is_edge_part(r, comps[r]):
                continue
            cnets = comp_to_nets.get(r, set())
            if "GND" not in {n.upper() for n in cnets}:
                continue
            pwr_rails = [n for n in cnets if n.upper() in POWER_NETS or n.upper().startswith(("VDD", "VCC", "+3V3", "+5V"))]
            if not pwr_rails:
                continue
            cx, cy = _get_xy_mm(comps[r])
            target_ic = None
            best_d = 1e9
            for pr in pwr_rails:
                for other in net_to_comps.get(pr, set()):
                    if other != r and other in comps and other.upper().startswith("U"):
                        ox, oy = _get_xy_mm(comps[other])
                        d = math.hypot(cx - ox, cy - oy)
                        if d < best_d:
                            best_d = d
                            target_ic = other
            if target_ic and best_d > 12.0:
                ox, oy = _get_xy_mm(comps[target_ic])
                e_ic = envs[target_ic]
                e_c = envs[r]
                # Place cap neatly to the side of the IC along current direction vector
                ang = math.atan2(cy - oy, cx - ox)
                dist_target = max(e_ic["right"] + e_c["left"], e_ic["top"] + e_c["bottom"]) + min_gap_mm + 0.6
                _set_xy_mm(comps[r], ox + dist_target * math.cos(ang), oy + dist_target * math.sin(ang))
                pulled_caps.append(r)

    def _clamp_inside(r: str) -> None:
        cx, cy = _get_xy_mm(comps[r])
        e = envs[r]
        if not _is_edge_part(r, comps[r]):
            margin = 0.8
            cx = max(e["left"] + margin, min(bw - e["right"] - margin, cx))
            top_lim = min(bh - e["top"] - margin, (ant_y_mm - e["top"] - 0.5) if ant_y_mm < bh - 2.0 else bh)
            cy = max(e["bottom"] + margin, min(top_lim, cy))
        else:
            cx = max(0.5, min(bw - 0.5, cx))
            cy = max(0.5, min(bh - 0.5, cy))
        # Push clear of mounting holes
        for hx, hy, hr in holes:
            b = (cx - e["left"], cy - e["bottom"], cx + e["right"], cy + e["top"])
            dx = max(b[0] - hx, 0.0, hx - b[2])
            dy = max(b[1] - hy, 0.0, hy - b[3])
            dist = math.hypot(dx, dy)
            if dist < hr:
                vx, vy = cx - hx, cy - hy
                vn = math.hypot(vx, vy) or 1.0
                push = (hr - dist) + 0.4
                cx += (vx / vn) * push
                cy += (vy / vn) * push
        _set_xy_mm(comps[r], cx, cy)

    # 3. Deterministic iterative separation of all real-envelope collisions
    for _ in range(max_iters):
        any_moved = False
        for r in refs:
            _clamp_inside(r)
        for i in range(len(refs)):
            r1 = refs[i]
            b1 = _comp_box_mm(comps[r1], envs[r1])
            for j in range(i + 1, len(refs)):
                r2 = refs[j]
                b2 = _comp_box_mm(comps[r2], envs[r2])
                gx = max(b2[0] - b1[2], b1[0] - b2[2])
                gy = max(b2[1] - b1[3], b1[1] - b2[3])
                if gx < min_gap_mm and gy < min_gap_mm:
                    need_x = (min_gap_mm - gx) + 0.1
                    need_y = (min_gap_mm - gy) + 0.1
                    # Keep edge connectors / heavy ICs anchored so small passives yield cleanly!
                    p1_fixed = _is_edge_part(r1, comps[r1])
                    p2_fixed = _is_edge_part(r2, comps[r2])
                    p1_ic = r1.upper().startswith("U")
                    p2_ic = r2.upper().startswith("U")
                    if p1_fixed and not p2_fixed:
                        w1, w2 = 0.0, 1.0
                    elif p2_fixed and not p1_fixed:
                        w1, w2 = 1.0, 0.0
                    elif p1_ic and not p2_ic:
                        w1, w2 = 0.15, 0.85
                    elif p2_ic and not p1_ic:
                        w1, w2 = 0.85, 0.15
                    else:
                        w1, w2 = 0.5, 0.5
                    x1, y1 = _get_xy_mm(comps[r1])
                    x2, y2 = _get_xy_mm(comps[r2])
                    if need_x <= need_y:
                        sgn = -1.0 if x1 <= x2 else 1.0
                        x1 += sgn * need_x * w1
                        x2 -= sgn * need_x * w2
                    else:
                        sgn = -1.0 if y1 <= y2 else 1.0
                        y1 += sgn * need_y * w1
                        y2 -= sgn * need_y * w2
                    _set_xy_mm(comps[r1], x1, y1)
                    _set_xy_mm(comps[r2], x2, y2)
                    _clamp_inside(r1)
                    _clamp_inside(r2)
                    b1 = _comp_box_mm(comps[r1], envs[r1])
                    any_moved = True
        if not any_moved:
            break

    moved_refs = [
        r for r in refs
        if math.hypot(_get_xy_mm(comps[r])[0] - orig_xy[r][0], _get_xy_mm(comps[r])[1] - orig_xy[r][1]) > 0.05
    ]
    after = score_pcb_placement(out, pads_data, min_gap_mm=min_gap_mm)
    return out, {
        "ok": True,
        "moved_count": len(moved_refs),
        "moved_refs": moved_refs,
        "snapped_edges": snapped_edges,
        "pulled_decoupling_caps": pulled_caps,
        "before_overlaps": before["overlap_count"],
        "after_overlaps": after["overlap_count"],
        "after_score": after,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic PCB Component Placer for ESP32-Forge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_auto = sub.add_parser("auto", help="1-shot automatic PCB placement cleaner (snap edges, pull decoupling caps, resolve all real-bbox collisions)")
    p_auto.add_argument("--blueprint", required=True, help="Path to pcb_blueprint.json")
    p_auto.add_argument("--pads", help="Path to live pcb_pads.json from `pcb_builder.py layout`")
    p_auto.add_argument("--min-gap-mm", type=float, default=0.50, help="Minimum SMT component gap in mm (default 0.50)")
    p_auto.add_argument("--no-pull-decoupling", action="store_true")
    p_auto.add_argument("--out", help="Output path (defaults to overwriting --blueprint)")

    p_se = sub.add_parser("snap-edge", help="Snap a connector/switch flush with a board edge using real pad_bbox_mil")
    p_se.add_argument("--blueprint", required=True)
    p_se.add_argument("--pads")
    p_se.add_argument("--ref", required=True)
    p_se.add_argument("--edge", choices=["left", "right", "top", "bottom"], required=True)
    p_se.add_argument("--overhang-mm", type=float, default=0.0)
    p_se.add_argument("--rot", type=float, default=None)
    p_se.add_argument("--out")

    p_mg = sub.add_parser("move-group", help="Translate a group of PCB components (by --refs and/or functional --group) by (dx-mm, dy-mm)")
    p_mg.add_argument("--blueprint", required=True)
    p_mg.add_argument("--refs", default="", help="Comma-separated designators (e.g. U1,C1,C2,R3)")
    p_mg.add_argument("--group", help="Functional group name substring (matches component.group/func/role or blueprint groups)")
    p_mg.add_argument("--dx-mm", type=float, required=True)
    p_mg.add_argument("--dy-mm", type=float, required=True)
    p_mg.add_argument("--out")

    p_al = sub.add_parser("align", help="Align PCB components onto a clean horizontal (axis=y) or vertical (axis=x) line")
    p_al.add_argument("--blueprint", required=True)
    p_al.add_argument("--refs", required=True)
    p_al.add_argument("--axis", choices=["x", "y"], default="y")
    p_al.add_argument("--step-mm", type=float, default=None)
    p_al.add_argument("--out")

    p_rg = sub.add_parser("ring", help="Place components in a precise polar circle (e.g. 8-LED sunburst ring)")
    p_rg.add_argument("--blueprint", required=True)
    p_rg.add_argument("--refs", required=True)
    p_rg.add_argument("--cx-mm", type=float, required=True)
    p_rg.add_argument("--cy-mm", type=float, required=True)
    p_rg.add_argument("--radius-mm", type=float, required=True)
    p_rg.add_argument("--start-deg", type=float, default=135.0)
    p_rg.add_argument("--step-deg", type=float, default=None)
    p_rg.add_argument("--no-radial-rotate", action="store_true")
    p_rg.add_argument("--rot-offset-deg", type=float, default=0.0)
    p_rg.add_argument("--out")

    p_sc = sub.add_parser("score", help="Score PCB placement overlaps, hole/antenna clearance, decoupling distance & ratline HPWL")
    p_sc.add_argument("--blueprint", required=True)
    p_sc.add_argument("--pads")
    p_sc.add_argument("--min-gap-mm", type=float, default=0.45)

    args = parser.parse_args(argv)
    bp_path = Path(args.blueprint)
    bp = json.loads(bp_path.read_text(encoding="utf-8"))
    pads_d = json.loads(Path(args.pads).read_text(encoding="utf-8")) if getattr(args, "pads", None) and Path(args.pads).exists() else None

    if args.cmd == "score":
        rep = score_pcb_placement(bp, pads_d, min_gap_mm=args.min_gap_mm)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["clean"] else 1

    if args.cmd == "auto":
        out_bp, summary = auto_place_pcb(
            bp, pads_d, min_gap_mm=args.min_gap_mm, pull_decoupling=not args.no_pull_decoupling
        )
        out_p = Path(args.out or args.blueprint)
        out_p.write_text(json.dumps(out_bp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary["out"] = str(out_p)
        summary["next_action"] = (
            f"Apply cleaned placement in ~3s & run Pre-Route Visual Gate BEFORE routing: "
            f"pcb_builder.py layout --blueprint {out_p} --session <UUID> --skip-import --pads-out hardware/pcb_pads.json -> "
            f"eda_bridge.py audit-live --session <UUID> --kind pcb --stage layout --out-dir hardware/reports"
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "snap-edge":
        out_bp, summary = snap_component_to_edge(
            bp, args.ref, args.edge, pads_data=pads_d, overhang_mm=args.overhang_mm, rot=args.rot
        )
    elif args.cmd == "move-group":
        refs = [r.strip() for r in (args.refs or "").split(",") if r.strip()]
        out_bp, summary = move_pcb_group(bp, refs, args.dx_mm, args.dy_mm, group=args.group)
    elif args.cmd == "align":
        refs = [r.strip() for r in args.refs.split(",") if r.strip()]
        out_bp, summary = align_pcb_components(bp, refs, axis=args.axis, step_mm=args.step_mm)
    elif args.cmd == "ring":
        refs = [r.strip() for r in args.refs.split(",") if r.strip()]
        out_bp, summary = ring_pcb_components(
            bp,
            refs,
            cx_mm=args.cx_mm,
            cy_mm=args.cy_mm,
            radius_mm=args.radius_mm,
            start_deg=args.start_deg,
            step_deg=args.step_deg,
            radial_rotate=not args.no_radial_rotate,
            rot_offset_deg=args.rot_offset_deg,
        )
    else:
        return 1

    if summary.get("ok"):
        out_p = Path(args.out or args.blueprint)
        out_p.write_text(json.dumps(out_bp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary["out"] = str(out_p)
        summary["next_action"] = (
            f"pcb_builder.py layout --blueprint {out_p} --session <UUID> --skip-import --pads-out hardware/pcb_pads.json"
        )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
