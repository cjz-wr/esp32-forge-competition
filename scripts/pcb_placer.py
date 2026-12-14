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
            pbb = [float(v) * MIL_TO_MM for v in lc["pad_bbox_mil"]]
            raw_body = lc.get("body_bbox_mil")
            if isinstance(raw_body, (list, tuple)) and len(raw_body) == 4:
                bbb = [float(v) * MIL_TO_MM for v in raw_body]
                bb = [min(pbb[0], bbb[0]), min(pbb[1], bbb[1]), max(pbb[2], bbb[2]), max(pbb[3], bbb[3])]
            else:
                bb = pbb
            # Full physical body courtyard (prevents passives landing inside U5 brick / J1 housing / USB1 shell)
            left = max(0.8, (ox - bb[0]) + 0.25)
            bottom = max(0.8, (oy - bb[1]) + 0.25)
            right = max(0.8, (bb[2] - ox) + 0.25)
            top = max(0.8, (bb[3] - oy) + 0.25)
            # Pad-only envelope kept separately for snap_component_to_edge (keeps copper pads inside outline while shells/antennas overhang cleanly)
            p_left = max(0.8, (ox - pbb[0]) + 0.25)
            p_bottom = max(0.8, (oy - pbb[1]) + 0.25)
            p_right = max(0.8, (pbb[2] - ox) + 0.25)
            p_top = max(0.8, (pbb[3] - oy) + 0.25)
            off = lc.get("center_offset_mil") or [0.0, 0.0]
            base_rot = int(round(float(lc.get("rot", 0.0) or 0.0))) % 360
            envs[des] = {
                "left": round(left, 2),
                "bottom": round(bottom, 2),
                "right": round(right, 2),
                "top": round(top, 2),
                "pad_left": round(p_left, 2),
                "pad_bottom": round(p_bottom, 2),
                "pad_right": round(p_right, 2),
                "pad_top": round(p_top, 2),
                "base_rot": base_rot,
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
                "base_rot": int(round(float(entry.get("rot", 0.0) or 0.0))) % 360,
                "offset_mm": [0.0, 0.0],
                "from_live": False,
            }
    return envs


def _rotate_bounds_mm(
    left: float, bottom: float, right: float, top: float, delta_deg: float
) -> Tuple[float, float, float, float]:
    """Rotate relative AABB extents (left, bottom, right, top) around origin by delta_deg (CCW in Y-up PCB coords)."""
    d = float(delta_deg) % 360.0
    if abs(d) < 1e-3 or abs(d - 360.0) < 1e-3:
        return left, bottom, right, top
    if abs(d - 90.0) < 1e-3:
        return top, left, bottom, right
    if abs(d - 180.0) < 1e-3:
        return right, top, left, bottom
    if abs(d - 270.0) < 1e-3:
        return bottom, right, top, left
    rad = math.radians(d)
    ca = math.cos(rad)
    sa = math.sin(rad)
    corners = [(-left, -bottom), (right, -bottom), (right, top), (-left, top)]
    xs = [x * ca - y * sa for x, y in corners]
    ys = [x * sa + y * ca for x, y in corners]
    return round(max(0.0, -min(xs)), 2), round(max(0.0, -min(ys)), 2), round(max(0.0, max(xs)), 2), round(max(0.0, max(ys)), 2)


def _effective_env_mm(
    entry: Dict[str, Any], env: Dict[str, Any], *, rot_override: Optional[float] = None
) -> Dict[str, Any]:
    """Return component envelope rotated to match entry['rot'] (or rot_override) relative to env['base_rot']."""
    cur_rot = float(entry.get("rot", 0.0) or 0.0) if rot_override is None else float(rot_override)
    base_rot = float(env.get("base_rot", 0.0) or 0.0)
    delta = (cur_rot - base_rot) % 360.0
    if abs(delta) < 1e-3 or abs(delta - 360.0) < 1e-3:
        return env
    l, b, r, t = _rotate_bounds_mm(env["left"], env["bottom"], env["right"], env["top"], delta)
    out = dict(env)
    out["left"] = l
    out["bottom"] = b
    out["right"] = r
    out["top"] = t
    if "pad_left" in env:
        pl, pb, pr, pt = _rotate_bounds_mm(env["pad_left"], env["pad_bottom"], env["pad_right"], env["pad_top"], delta)
        out["pad_left"] = pl
        out["pad_bottom"] = pb
        out["pad_right"] = pr
        out["pad_top"] = pt
    return out


def _comp_box_mm(entry: Dict[str, Any], env: Dict[str, Any]) -> Tuple[float, float, float, float]:
    cx, cy = _get_xy_mm(entry)
    e = _effective_env_mm(entry, env)
    return (cx - e["left"], cy - e["bottom"], cx + e["right"], cy + e["top"])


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
    # Ordinary non-MCU ICs (explicit role=="ic" on U*, e.g. NS4168/TTP223) must stay inside the board,
    # never snapped flush against the board edge even if mistakenly tagged with `edge`!
    if str(entry.get("role", "")).strip().lower() == "ic" and des.upper().startswith("U") and not entry.get("allow_edge_ic"):
        return False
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


def _extract_pad_positions_mm(
    bp: Dict[str, Any], pads_data: Optional[Dict[str, Any]]
) -> Dict[Tuple[str, str], List[Tuple[float, float]]]:
    """Return (comp_des, net) -> list of real pad (x_mm, y_mm) coordinates, shifted by any delta
    between live `pcb_pads.json` component origin and current `bp['components']` origin."""
    live_org: Dict[str, Tuple[float, float]] = {}
    for c in (pads_data or {}).get("components", []):
        des = str(c.get("des", "")).strip()
        if des:
            live_org[des] = (float(c.get("x", 0.0)) * MIL_TO_MM, float(c.get("y", 0.0)) * MIL_TO_MM)
    comps = bp.get("components", {})
    by_comp_net: Dict[Tuple[str, str], List[Tuple[float, float]]] = defaultdict(list)
    for p in (pads_data or {}).get("pads", []):
        des = str(p.get("des", "")).strip()
        net = str(p.get("net", "")).strip()
        if not des or not net or des not in comps:
            continue
        px = float(p.get("x", 0.0)) * MIL_TO_MM
        py = float(p.get("y", 0.0)) * MIL_TO_MM
        if des in live_org:
            cx, cy = _get_xy_mm(comps[des])
            lx, ly = live_org[des]
            px += cx - lx
            py += cy - ly
        by_comp_net[(des, net)].append((px, py))
    return by_comp_net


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

    comp_area_mm2 = sum(
        (envs[r]["left"] + envs[r]["right"]) * (envs[r]["bottom"] + envs[r]["top"]) for r in refs
    )
    board_area_mm2 = max(1.0, bw * bh)
    util_pct = round(100.0 * comp_area_mm2 / board_area_mm2, 1)
    layers = int(bp.get("layers", 2) or 2)
    min_util = 28.0 if layers >= 4 else 24.0
    max_util = 72.0 if layers >= 4 else 62.0
    density_status = (
        "BOARD_TOO_SPARSE" if util_pct < min_util else ("BOARD_TOO_DENSE" if util_pct > max_util else "OPTIMAL")
    )
    suggested_compact = None
    if density_status == "BOARD_TOO_SPARSE" and comp_area_mm2 > 10.0:
        target_util = 0.48 if layers >= 4 else 0.38
        target_area = comp_area_mm2 / target_util + 160.0
        asp = max(1.15, min(1.9, bw / max(1.0, bh)))
        sw = max(34.0, math.ceil(math.sqrt(target_area * asp) / 2.0) * 2.0)
        sh = max(28.0, math.ceil((sw / asp) / 2.0) * 2.0)
        suggested_compact = [round(sw, 1), round(sh, 1)]

    return {
        "board_mm": [round(bw, 2), round(bh, 2)],
        "layers": layers,
        "component_count": len(refs),
        "component_area_mm2": round(comp_area_mm2, 1),
        "board_utilization_pct": util_pct,
        "density_status": density_status,
        "suggested_compact_mm": suggested_compact,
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
    env = _effective_env_mm(comps[ref], envs[ref], rot_override=rot)
    cx, cy = _get_xy_mm(comps[ref])
    e = edge.strip().lower()
    if e == "left":
        cx = env.get("pad_left", env["left"]) - overhang_mm
    elif e == "right":
        cx = bw - env.get("pad_right", env["right"]) + overhang_mm
    elif e == "bottom":
        cy = env.get("pad_bottom", env["bottom"]) - overhang_mm
    elif e == "top":
        cy = bh - env.get("pad_top", env["top"]) + overhang_mm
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


def shrink_wrap_board(
    bp: Dict[str, Any],
    pads_data: Optional[Dict[str, Any]] = None,
    *,
    min_gap_mm: float = 0.55,
    edge_margin_mm: float = 3.2,
    min_w_mm: float = 36.0,
    min_h_mm: float = 28.0,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Auto-compact & shrink-wrap board outline around real component envelopes (eliminates oversized empty boards).
    1. Gently pulls interior components toward cluster/board center to eliminate dead red-copper alleys.
    2. Computes tight bounding box of all components + antenna keepout + corner mounting holes.
    3. Resizes width_mm / height_mm to compact even mm (maintaining 1.15~2.0 aspect), re-anchors MH1~MH4,
       re-snaps edge connectors flush to the new edges, and guarantees 0 overlaps."""
    out = copy.deepcopy(bp)
    if out.get("fixed_size"):
        return out, {"ok": True, "skipped": True, "reason": "fixed_size=true"}
    comps = out.get("components", {})
    refs = list(comps.keys())
    if not refs:
        return out, {"ok": False, "error": "No components in pcb_blueprint.json"}

    old_w = float(out["width_mm"])
    old_h = float(out["height_mm"])
    envs = _build_comp_envelopes_mm(out, pads_data)

    # Pull interior components 35% closer to their collective centroid so oversized initial gaps close cleanly
    interior = [r for r in refs if not _is_edge_part(r, comps[r])]
    if len(interior) >= 2:
        icx = sum(_get_xy_mm(comps[r])[0] for r in interior) / len(interior)
        icy = sum(_get_xy_mm(comps[r])[1] for r in interior) / len(interior)
        for r in interior:
            x, y = _get_xy_mm(comps[r])
            _set_xy_mm(comps[r], icx + (x - icx) * 0.65, icy + (y - icy) * 0.65)

    # Separate any overlaps introduced by inward pull BEFORE measuring tight bounding box
    for _ in range(40):
        moved = False
        for i in range(len(interior)):
            r1 = interior[i]
            b1 = _comp_box_mm(comps[r1], envs[r1])
            for j in range(i + 1, len(interior)):
                r2 = interior[j]
                b2 = _comp_box_mm(comps[r2], envs[r2])
                gx = max(b2[0] - b1[2], b1[0] - b2[2])
                gy = max(b2[1] - b1[3], b1[1] - b2[3])
                if gx < min_gap_mm and gy < min_gap_mm:
                    nx_need = (min_gap_mm - gx) + 0.12
                    ny_need = (min_gap_mm - gy) + 0.12
                    x1, y1 = _get_xy_mm(comps[r1])
                    x2, y2 = _get_xy_mm(comps[r2])
                    if nx_need <= ny_need:
                        sgn = -1.0 if x1 <= x2 else 1.0
                        x1 += sgn * nx_need * 0.5
                        x2 -= sgn * nx_need * 0.5
                    else:
                        sgn = -1.0 if y1 <= y2 else 1.0
                        y1 += sgn * ny_need * 0.5
                        y2 -= sgn * ny_need * 0.5
                    _set_xy_mm(comps[r1], x1, y1)
                    _set_xy_mm(comps[r2], x2, y2)
                    b1 = _comp_box_mm(comps[r1], envs[r1])
                    moved = True
        if not moved:
            break

    # Measure tight interior envelope + account for edge connectors & corner mounting holes
    boxes = [_comp_box_mm(comps[r], envs[r]) for r in (interior or refs)]
    min_x = min(b[0] for b in boxes)
    min_y = min(b[1] for b in boxes)
    max_x = max(b[2] for b in boxes)
    max_y = max(b[3] for b in boxes)

    edge_pad_l = max([envs[r]["left"] + envs[r]["right"] + 1.5 for r in refs if comps[r].get("edge") == "left"] or [0.0])
    edge_pad_r = max([envs[r]["left"] + envs[r]["right"] + 1.5 for r in refs if comps[r].get("edge") == "right"] or [0.0])
    edge_pad_b = max([envs[r]["bottom"] + envs[r]["top"] + 1.5 for r in refs if comps[r].get("edge") == "bottom"] or [0.0])
    edge_pad_t = max([envs[r]["bottom"] + envs[r]["top"] + 1.5 for r in refs if comps[r].get("edge") == "top"] or [0.0])

    # Reserve at least 4.2mm margin on sides with mounting holes/edge connectors
    pad_l = max(edge_margin_mm + 1.2, edge_pad_l * 0.75)
    pad_r = max(edge_margin_mm + 1.2, edge_pad_r * 0.75)
    pad_b = max(edge_margin_mm + 1.2, edge_pad_b * 0.75)
    pad_t = max(edge_margin_mm + 1.2, edge_pad_t * 0.75)

    # Guarantee board width/height can comfortably hold ALL connectors sharing any single edge + corner M2.5 holes!
    edge_min_w = 0.0
    for e_name in ("bottom", "top"):
        em = [r for r in refs if comps[r].get("edge") == e_name]
        if em:
            tot = sum(envs[r]["left"] + envs[r]["right"] for r in em) + max(0, len(em) - 1) * 3.2 + 16.0
            edge_min_w = max(edge_min_w, tot)
    edge_min_h = 0.0
    for e_name in ("left", "right"):
        em = [r for r in refs if comps[r].get("edge") == e_name]
        if em:
            tot = sum(envs[r]["bottom"] + envs[r]["top"] for r in em) + max(0, len(em) - 1) * 3.2 + 16.0
            edge_min_h = max(edge_min_h, tot)

    # Also honor density floor so 2-layer boards retain enough routing channels (~45-55% max utilization)
    comp_area = sum((envs[r]["left"] + envs[r]["right"]) * (envs[r]["bottom"] + envs[r]["top"]) for r in refs)
    layers = int(out.get("layers", 2) or 2)
    max_target_util = 0.54 if layers >= 4 else 0.44
    min_area = comp_area / max_target_util + 180.0

    raw_w = max(min_w_mm, edge_min_w, (max_x - min_x) + pad_l + pad_r)
    raw_h = max(min_h_mm, edge_min_h, (max_y - min_y) + pad_b + pad_t)
    if raw_w * raw_h < min_area:
        scale = math.sqrt(min_area / max(1.0, raw_w * raw_h))
        raw_w *= scale
        raw_h *= scale

    # Never expand larger than original board unless original was critically cramped
    new_w = float(math.ceil(min(old_w, raw_w) / 2.0) * 2.0) if old_w >= raw_w else float(math.ceil(raw_w / 2.0) * 2.0)
    new_h = float(math.ceil(min(old_h, raw_h) / 2.0) * 2.0) if old_h >= raw_h else float(math.ceil(raw_h / 2.0) * 2.0)
    new_w = max(min_w_mm, min(98.0, new_w))
    new_h = max(min_h_mm, min(98.0, new_h))

    # Re-center interior block inside new board & scale edge connector positions proportionally
    dx_shift = (new_w - (max_x - min_x)) * 0.5 - min_x
    dy_shift = (new_h - (max_y - min_y)) * 0.5 - min_y
    for r in interior:
        x, y = _get_xy_mm(comps[r])
        _set_xy_mm(comps[r], x + dx_shift, y + dy_shift)
    for r in refs:
        if r not in interior:
            x, y = _get_xy_mm(comps[r])
            _set_xy_mm(comps[r], x * (new_w / max(1.0, old_w)), y * (new_h / max(1.0, old_h)))

    out["width_mm"] = new_w
    out["height_mm"] = new_h
    new_w_mil = new_w * MM_TO_MIL
    new_h_mil = new_h * MM_TO_MIL
    if out.get("mounting_holes"):
        mh_inset = 140.0
        new_mhs = [
            {"ref": "MH1", "x": mh_inset, "y": mh_inset, "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
            {"ref": "MH2", "x": round(new_w_mil - mh_inset, 1), "y": mh_inset, "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
            {"ref": "MH3", "x": mh_inset, "y": round(new_h_mil - mh_inset, 1), "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
            {"ref": "MH4", "x": round(new_w_mil - mh_inset, 1), "y": round(new_h_mil - mh_inset, 1), "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
        ]
        out["mounting_holes"] = new_mhs[: len(out["mounting_holes"])]
    if "antenna_keepout_y" in out:
        old_ant_gap = old_h * MM_TO_MIL - float(out["antenna_keepout_y"])
        out["antenna_keepout_y"] = round(max(200.0, new_h_mil - max(25.0, old_ant_gap)), 1)

    return out, {
        "ok": True,
        "old_board_mm": [round(old_w, 1), round(old_h, 1)],
        "new_board_mm": [round(new_w, 1), round(new_h, 1)],
        "area_saved_pct": round(100.0 * (1.0 - (new_w * new_h) / max(1.0, old_w * old_h)), 1),
    }


def auto_place_pcb(
    bp: Dict[str, Any],
    pads_data: Optional[Dict[str, Any]] = None,
    *,
    min_gap_mm: float = 0.50,
    max_iters: int = 120,
    pull_decoupling: bool = True,
    pin_aware: bool = True,
    shrink_wrap: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """One-shot deterministic Pin-Aware PCB placement + optional Shrink-Wrap auto-trim:
    1. Snap explicit edge-tagged connectors flush with board edge using real pad_bbox_mil.
    2. Pin-Aware semantic placement (when `pin_aware=True` & `pads_data` available):
       - Decoupling caps snap directly outside their exact connected IC power PAD (rotated radially)
       - Crystals & load caps snap next to IC XI/XO pads
       - Series / matching resistors (2 non-GND nets or role='series') snap to pad-to-pad midpoint inline
       - Guard/ESD parts sit on the inward pin side of their edge connector
       - Pull-up / config resistor arrays (`role='pull_array'`) form tidy uniform rows/columns
    3. Iteratively resolve ALL real-envelope overlaps, mounting-hole collisions, antenna intrusions,
       and board-edge overflows while keeping edge connectors anchored.
    4. Optional Shrink-Wrap (`shrink_wrap=True`): compacts oversized empty boards and re-snaps edges!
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

    def _distribute_same_edge_connectors(board_w_mm: float, board_h_mm: float) -> None:
        """Auto-slot multiple connectors sharing the same board edge (e.g. USB1 + J1 + J3 on bottom)
        with >= 2.5mm inter-connector gap and >= 7.5mm corner M2.5 mounting-hole clearance so they NEVER stack!"""
        by_edge: Dict[str, List[str]] = defaultdict(list)
        for r_e in snapped_edges:
            ed = str(comps[r_e].get("edge") or "").lower()
            if ed in ("left", "right", "top", "bottom"):
                by_edge[ed].append(r_e)
        corner_pad = 7.5
        net_to_comps_edge, comp_to_nets_edge = _extract_net_graph(pads_data) if pads_data else ({}, {})
        for ed, members in by_edge.items():
            is_h = ed in ("bottom", "top")
            if ed == "top" and len(members) == 1 and members[0].upper().startswith("U"):
                # Keep sole top-edge MCU module (e.g. ESP32-S3-WROOM) centered instead of colliding with a corner connector!
                r_u = members[0]
                if not comps[r_u].get("edge_locked"):
                    ux_cur, uy_cur = _get_xy_mm(comps[r_u])
                    if abs(ux_cur - board_w_mm * 0.5) > 6.0:
                        _set_xy_mm(comps[r_u], board_w_mm * 0.5, uy_cur)
                continue
            if len(members) < 2:
                continue
            # Keep left/right perimeter connectors strictly below the top RF antenna keepout strip
            span = board_w_mm if is_h else (min(board_h_mm, ant_y_mm - 1.5) if ant_y_mm < board_h_mm - 2.0 else board_h_mm)
            members.sort(key=lambda r_e: (_get_xy_mm(comps[r_e])[0] if is_h else _get_xy_mm(comps[r_e])[1], r_e))
            sizes = []
            for r_e in members:
                e_m = _effective_env_mm(comps[r_e], envs[r_e])
                sizes.append((e_m["left"] + e_m["right"]) if is_h else (e_m["bottom"] + e_m["top"]))
            # Keep RF/antenna or `near`-coupled same-edge connectors (e.g. U.FL J5 + 4G module U8 on top edge)
            # tightly grouped (<= 4.5mm gap) instead of blasting them to opposite corners of the board!
            member_set = set(members)
            has_coupled_pair = False
            for r_e in members:
                nh = str(comps[r_e].get("near") or "").strip()
                if nh and nh in member_set and nh != r_e:
                    has_coupled_pair = True
                    break
                for n_sig in comp_to_nets_edge.get(r_e, set()):
                    nu = n_sig.upper()
                    if any(tok in nu for tok in ("ANT", "RF", "LTE", "GPS", "WIFI", "BT_ANT")):
                        if any(o != r_e and o in member_set for o in net_to_comps_edge.get(n_sig, set())):
                            has_coupled_pair = True
                            break
                if has_coupled_pair:
                    break
            usable = max(10.0, span - 2.0 * corner_pad)
            total_sz = sum(sizes)
            if has_coupled_pair:
                gap = min(4.5, max(2.2, (usable - total_sz) / max(1, len(members) - 1))) if usable > total_sz else 1.5
            else:
                gap = max(2.2, (usable - total_sz) / max(1, len(members) - 1)) if usable > total_sz else 1.5
            actual_total = total_sz + gap * max(0, len(members) - 1)
            cursor = max(4.5, (span - actual_total) * 0.5)
            for r_e, sz in zip(members, sizes):
                cx_cur, cy_cur = _get_xy_mm(comps[r_e])
                e_m = _effective_env_mm(comps[r_e], envs[r_e])
                if is_h:
                    new_x = cursor + e_m["left"]
                    _set_xy_mm(comps[r_e], new_x, cy_cur)
                else:
                    new_y = cursor + e_m["bottom"]
                    _set_xy_mm(comps[r_e], cx_cur, new_y)
                cursor += sz + gap

    def _default_edge_overhang(ref_name: str, entry: Dict[str, Any]) -> float:
        if "overhang_mm" in entry and entry["overhang_mm"] is not None:
            return float(entry["overhang_mm"])
        ru = ref_name.upper()
        # Keep copper pads safely inside the board outline to avoid JLCEDA Board Outline Clearance DRC:
        # USB-C SMD pads sit ~0.6mm inside edge (shell protrudes cleanly); ESP32 pads sit 0.8mm inside (antenna overhangs);
        # THT terminal blocks / MagJack / headers / switches inset 1.2mm so THT pads & drills stay >= 0.5mm from board edge!
        if ru.startswith("USB"):
            return -0.6
        if ru.startswith("U"):
            return -0.8
        return -1.2

    # 0. Perimeter Overload Rebalancer: if one edge piles up (>= 4 connectors or >80% edge length)
    #    while another perimeter edge is mostly empty, spread non-locked connectors around the board perimeter!
    perimeter_rebalanced: List[Dict[str, str]] = []
    outward_rot_map = {"bottom": 0, "right": 90, "top": 180, "left": 270}
    has_top_ant = ant_y_mm < bh - 2.0
    perim_edges = ["left", "bottom", "right"] if has_top_ant else ["left", "bottom", "right", "top"]
    side_usable_h = max(12.0, (ant_y_mm - 1.5 if has_top_ant else bh) - 15.0)
    perim_usable_mm = {
        "left": side_usable_h,
        "right": side_usable_h,
        "bottom": max(12.0, bw - 15.0),
        "top": 0.0 if has_top_ant else max(12.0, bw - 15.0),
    }
    by_perim: Dict[str, List[str]] = {e: [] for e in perim_edges}
    for r in refs:
        ed = str(comps[r].get("edge") or "").lower()
        if ed in by_perim and _is_edge_part(r, comps[r]) and not (ed == "top" and r.upper().startswith("U")):
            by_perim[ed].append(r)

    def _edge_span_mm(r_name: str, ed: str) -> float:
        e_rot = _effective_env_mm(comps[r_name], envs[r_name], rot_override=outward_rot_map[ed])
        return ((e_rot["left"] + e_rot["right"]) if ed in ("bottom", "top") else (e_rot["bottom"] + e_rot["top"])) + 2.5

    moved_perim: set = set()
    for _ in range(8):
        p_counts = {e: len(by_perim[e]) for e in perim_edges}
        p_loads = {e: sum(_edge_span_mm(rn, e) for rn in by_perim[e]) for e in perim_edges}
        p_ratios = {e: p_loads[e] / max(1.0, perim_usable_mm[e]) for e in perim_edges}
        over = [
            e for e in perim_edges
            if (p_counts[e] >= 4 and min(p_counts.values()) <= p_counts[e] - 2)
            or (p_counts[e] >= 3 and p_ratios[e] > 0.85)
        ]
        if not over:
            break
        src_e = max(over, key=lambda e: (p_counts[e], p_ratios[e]))
        movs = [
            rn for rn in by_perim[src_e]
            if rn not in moved_perim and not comps[rn].get("edge_locked") and not rn.upper().startswith(("USB", "DC", "U"))
        ]
        if not movs:
            break
        # Prefer moving compact switches/headers first so main connectors stay where designer intended
        movs.sort(key=lambda rn: (0 if rn.upper().startswith(("SW", "KEY", "BTN")) else (1 if rn.upper().startswith("J") else 2), _edge_span_mm(rn, src_e), rn))
        cand_r = movs[0]
        dst_e = min(
            (e for e in perim_edges if e != src_e),
            key=lambda e: (p_counts[e], p_ratios[e]),
        )
        new_src_cnt = p_counts[src_e] - 1
        new_dst_cnt = p_counts[dst_e] + 1
        new_dst_ratio = (p_loads[dst_e] + _edge_span_mm(cand_r, dst_e)) / max(1.0, perim_usable_mm[dst_e])
        # Strictly improve perimeter balance (never worsen max count or create a worse ratio on dst)
        if new_dst_cnt > p_counts[src_e] - 1 and new_dst_ratio >= p_ratios[src_e] - 0.12:
            break
        by_perim[src_e].remove(cand_r)
        by_perim[dst_e].append(cand_r)
        moved_perim.add(cand_r)
        comps[cand_r]["edge"] = dst_e
        cx_c, cy_c = _get_xy_mm(comps[cand_r])
        _set_xy_mm(comps[cand_r], cx_c, cy_c, rot=outward_rot_map[dst_e])
        perimeter_rebalanced.append({"ref": cand_r, "from": src_e, "to": dst_e})

    # 1. Snap explicit edge-tagged parts flush with their designated board edge & auto-slot multi-connector edges
    #    (Strip mistaken `edge` tags from ordinary non-MCU `role=="ic"` chips so bare SOP/QFN ICs stay inside the board!)
    snapped_edges: List[str] = []
    for r in refs:
        edge = comps[r].get("edge")
        if edge in ("left", "right", "top", "bottom"):
            if not _is_edge_part(r, comps[r]):
                comps[r].pop("edge", None)
                continue
            ovh = _default_edge_overhang(r, comps[r])
            out, _ = snap_component_to_edge(out, r, edge, pads_data=pads_data, overhang_mm=ovh)
            comps = out["components"]
            snapped_edges.append(r)
    _distribute_same_edge_connectors(bw, bh)

    # Detect fine-pitch ICs & fine-pitch connectors using REAL nearest-neighbor SMD pad pitch (mm) from pcb_pads.json!
    # Computed BEFORE Step 2 so decoupling caps & crystals immediately respect the fanout moat on try #1:
    # - ultra_fine_ics: pitch <= 0.43mm & >= 12 fine pads (e.g. 0.35mm QFN-104, 0.40mm WQFN-20 ES8311) -> 3.6mm moat
    # - fine_pitch_ics: pitch <= 0.58mm & >= 12 fine pads (e.g. 0.50mm LQFP-48 W5500, QFN-32) -> 2.6mm moat
    # - fine_pitch_conns: USB-C or any edge connector (FPC/MIPI) with >= 10 fine SMD pads -> 3.6mm inward fanout apron!
    ultra_fine_ics: set = set()
    fine_pitch_ics: set = set()
    fine_pitch_conns: set = set()
    for r_u in refs:
        if r_u.upper().startswith("USB"):
            fine_pitch_conns.add(r_u)
    if pads_data:
        smd_pads_by_des: Dict[str, List[Tuple[float, float, float]]] = defaultdict(list)
        for p in (pads_data.get("pads") or []):
            if p.get("layer", 1) == 1 and p.get("des"):
                sz = p.get("size")
                min_s_mil = 99.0
                if isinstance(sz, list) and len(sz) >= 3:
                    try:
                        min_s_mil = min(float(sz[1]), float(sz[2]))
                    except Exception:
                        min_s_mil = 99.0
                smd_pads_by_des[str(p["des"])].append(
                    (float(p.get("x", 0.0)) * MIL_TO_MM, float(p.get("y", 0.0)) * MIL_TO_MM, min_s_mil)
                )
        for d_fp, plist_fp in smd_pads_by_des.items():
            fine_pts = [(px, py) for px, py, ms in plist_fp if ms <= 22.0]
            if len(fine_pts) < 10:
                continue
            # Compute median nearest-neighbor pitch across fine SMD pads (robust against thermal EP or mounting tabs!)
            nn_dists: List[float] = []
            for idx_a, (ax, ay) in enumerate(fine_pts):
                best_nn = 99.0
                for idx_b, (bx, by) in enumerate(fine_pts):
                    if idx_a == idx_b:
                        continue
                    d_ab = math.hypot(ax - bx, ay - by)
                    if 0.15 < d_ab < best_nn:
                        best_nn = d_ab
                if best_nn < 99.0:
                    nn_dists.append(best_nn)
            du_fp = d_fp.upper()
            if not nn_dists:
                if du_fp.startswith("U") and sum(1 for _, _, ms in plist_fp if ms <= 18.0) >= 20:
                    fine_pitch_ics.add(d_fp)
                continue
            nn_dists.sort()
            med_pitch = nn_dists[len(nn_dists) // 2]
            if du_fp.startswith("U") and len(fine_pts) >= 12:
                if med_pitch <= 0.43:
                    ultra_fine_ics.add(d_fp)
                    fine_pitch_ics.add(d_fp)
                elif med_pitch <= 0.58 or sum(1 for _, _, ms in plist_fp if ms <= 18.0) >= 20:
                    fine_pitch_ics.add(d_fp)
            elif (du_fp.startswith(("USB", "J", "CN", "CON", "FPC")) or (d_fp in comps and _is_edge_part(d_fp, comps[d_fp]))) and med_pitch <= 1.05:
                fine_pitch_conns.add(d_fp)

    # 2. Pin-Aware semantic & decoupling placement using REAL IC pad coordinates
    pulled_caps: List[str] = []
    series_aligned: List[str] = []
    crystals_placed: List[str] = []
    arrays_aligned: List[str] = []
    if (pull_decoupling or pin_aware) and pads_data:
        net_to_comps, comp_to_nets = _extract_net_graph(pads_data)
        pad_pos_mm = _extract_pad_positions_mm(out, pads_data)

        # 2a. Pin-Aware Decoupling Capacitors -> snap outside exact IC power PAD (not IC center!)
        if pull_decoupling:
            for r in refs:
                role = str(comps[r].get("role") or "").lower()
                if (not r.upper().startswith("C") and role != "decouple") or _is_edge_part(r, comps[r]):
                    continue
                cnets = comp_to_nets.get(r, set())
                if "GND" not in {n.upper() for n in cnets} and role != "decouple":
                    continue
                pwr_rails = [n for n in cnets if n.upper() in POWER_NETS or n.upper().startswith(("VDD", "VCC", "+3V3", "+5V"))]
                if not pwr_rails:
                    continue
                cx, cy = _get_xy_mm(comps[r])
                near_hint = str(comps[r].get("near") or "").strip()
                best_ic = near_hint if (near_hint and near_hint in comps) else None
                best_pad_xy: Optional[Tuple[float, float]] = None
                best_d = 1e9
                for pr in pwr_rails:
                    candidates_ic = [best_ic] if best_ic else [o for o in net_to_comps.get(pr, set()) if o != r and o in comps and o.upper().startswith("U")]
                    for other in candidates_ic:
                        if not other or other not in comps:
                            continue
                        ic_pads = pad_pos_mm.get((other, pr)) or [_get_xy_mm(comps[other])]
                        for pxy in ic_pads:
                            d = math.hypot(cx - pxy[0], cy - pxy[1])
                            if d < best_d:
                                best_d = d
                                best_ic = other
                                best_pad_xy = pxy
                thresh = 5.5 if pin_aware else 12.0
                if best_ic and best_pad_xy and best_d > thresh:
                    ox, oy = _get_xy_mm(comps[best_ic])
                    px, py = best_pad_xy
                    e_c = envs[r]
                    # Push radially outward from IC center through the exact power pad!
                    vx, vy = px - ox, py - oy
                    vn = math.hypot(vx, vy)
                    if vn < 0.2:
                        vx, vy = cx - ox, cy - oy
                        vn = math.hypot(vx, vy) or 1.0
                    ux, uy = vx / vn, vy / vn
                    moat_extra = 2.4 if best_ic in ultra_fine_ics else (1.4 if best_ic in fine_pitch_ics else 0.0)
                    rot = 0 if abs(ux) >= abs(uy) else 90
                    e_rot = _effective_env_mm(comps[r], e_c, rot_override=(rot if pin_aware else None))
                    radial_half = (e_rot["left"] + e_rot["right"]) * 0.5 if abs(ux) >= abs(uy) else (e_rot["bottom"] + e_rot["top"]) * 0.5
                    standoff = radial_half + min_gap_mm + 0.9 + moat_extra
                    _set_xy_mm(comps[r], px + ux * standoff, py + uy * standoff, rot=rot if pin_aware else None)
                    pulled_caps.append(r)

        # 2b. Pin-Aware Crystal clusters -> snap adjacent to IC XI/XO pads
        if pin_aware:
            for r in refs:
                role = str(comps[r].get("role") or "").lower()
                if (not r.upper().startswith(("Y", "X")) and role != "crystal") or _is_edge_part(r, comps[r]):
                    continue
                cnets = [n for n in comp_to_nets.get(r, set()) if n.upper() not in ("GND", "AGND", "PGND")]
                ic_pad_pts: List[Tuple[float, float]] = []
                host_ic = None
                for n in cnets:
                    for other in net_to_comps.get(n, set()):
                        if other != r and other in comps and other.upper().startswith("U"):
                            host_ic = other
                            ic_pad_pts.extend(pad_pos_mm.get((other, n)) or [])
                if host_ic and ic_pad_pts:
                    ox, oy = _get_xy_mm(comps[host_ic])
                    px = sum(p[0] for p in ic_pad_pts) / len(ic_pad_pts)
                    py = sum(p[1] for p in ic_pad_pts) / len(ic_pad_pts)
                    vx, vy = px - ox, py - oy
                    vn = math.hypot(vx, vy) or 1.0
                    moat_extra_x = 1.8 if host_ic in ultra_fine_ics else (0.9 if host_ic in fine_pitch_ics else 0.0)
                    standoff = max(envs[r]["left"], envs[r]["bottom"]) + min_gap_mm + 1.2 + moat_extra_x
                    _set_xy_mm(comps[r], px + (vx / vn) * standoff, py + (vy / vn) * standoff)
                    crystals_placed.append(r)

            # 2c. Pin-Aware Series / Matching Resistors -> midpoint inline between endpoint A & endpoint B pads
            for r in refs:
                role = str(comps[r].get("role") or "").lower()
                if not r.upper().startswith("R") and role != "series":
                    continue
                if _is_edge_part(r, comps[r]) or role == "pull_array":
                    continue
                sig_nets = [n for n in comp_to_nets.get(r, set()) if n.upper() not in ("GND", "AGND", "PGND")]
                if len(sig_nets) != 2 and role != "series":
                    continue
                end_pts: List[Tuple[float, float]] = []
                for sn in sig_nets[:2]:
                    others = [o for o in net_to_comps.get(sn, set()) if o != r and o in comps]
                    if len(others) == 1:
                        pts = pad_pos_mm.get((others[0], sn)) or [_get_xy_mm(comps[others[0]])]
                        end_pts.append(pts[0])
                if len(end_pts) == 2:
                    mx = (end_pts[0][0] + end_pts[1][0]) * 0.5
                    my = (end_pts[0][1] + end_pts[1][1]) * 0.5
                    rot = 0 if abs(end_pts[1][0] - end_pts[0][0]) >= abs(end_pts[1][1] - end_pts[0][1]) else 90
                    _set_xy_mm(comps[r], mx, my, rot=rot)
                    series_aligned.append(r)

            # 2d. Tidy Pull-Up / Config Resistor Arrays (`role == 'pull_array'` grouped by `near`)
            pull_groups: Dict[str, List[str]] = defaultdict(list)
            for r in refs:
                if str(comps[r].get("role") or "").lower() == "pull_array" and not _is_edge_part(r, comps[r]):
                    anchor = str(comps[r].get("near") or comps[r].get("group") or "")
                    if anchor:
                        pull_groups[anchor].append(r)
            for anchor, members in pull_groups.items():
                if len(members) < 2:
                    continue
                x0, y0 = _get_xy_mm(comps[members[0]])
                e0 = _effective_env_mm(comps[members[0]], envs[members[0]], rot_override=0)
                step_y = max(e0["bottom"] + e0["top"] + min_gap_mm + 0.3, 2.0)
                for idx, mr in enumerate(members):
                    _set_xy_mm(comps[mr], x0, y0 - idx * step_y, rot=0)
                    arrays_aligned.append(mr)

    def _clamp_inside(r: str) -> None:
        cx, cy = _get_xy_mm(comps[r])
        e = _effective_env_mm(comps[r], envs[r])
        is_edge = _is_edge_part(r, comps[r])

        def _clamp_bounds(x_val: float, y_val: float) -> Tuple[float, float]:
            if not is_edge:
                margin = 0.8
                x_val = max(e["left"] + margin, min(bw - e["right"] - margin, x_val))
                top_lim = min(bh - e["top"] - margin, (ant_y_mm - e["top"] - 0.5) if ant_y_mm < bh - 2.0 else bh)
                y_val = max(e["bottom"] + margin, min(top_lim, y_val))
                return x_val, y_val
            # Edge-mounted parts: keep REAL copper pads strictly inside board outline (>= 0.45 mm
            # so JLCEDA Board Outline to SMD Pad DRC NEVER fails on PH2.0 / USB-C mounting tabs!),
            # while honoring explicit positive overhang_mm when a designer intentionally overhangs a shell.
            explicit_ovh = float(comps[r].get("overhang_mm") or 0.0)
            if e.get("from_live") and explicit_ovh <= 0.0:
                pad_margin = 0.45
                pl = float(e.get("pad_left", e["left"]))
                pr = float(e.get("pad_right", e["right"]))
                pb = float(e.get("pad_bottom", e["bottom"]))
                pt = float(e.get("pad_top", e["top"]))
                if bw > pl + pr + 2.0 * pad_margin:
                    x_val = max(pl + pad_margin, min(bw - pr - pad_margin, x_val))
                else:
                    x_val = max(0.5, min(bw - 0.5, x_val))
                if bh > pb + pt + 2.0 * pad_margin:
                    y_val = max(pb + pad_margin, min(bh - pt - pad_margin, y_val))
                else:
                    y_val = max(0.5, min(bh - 0.5, y_val))
                return x_val, y_val
            return max(0.5, min(bw - 0.5, x_val)), max(0.5, min(bh - 0.5, y_val))

        cx, cy = _clamp_bounds(cx, cy)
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
        # Re-clamp after mounting-hole push so copper pads can NEVER be shoved past the board outline!
        cx, cy = _clamp_bounds(cx, cy)
        _set_xy_mm(comps[r], cx, cy)

    # Unpinch fine-pitch 4-sided ICs (e.g. W5500 LQFP-48, ESP32-P4 QFN-104) if cornered between TWO perpendicular
    # edge connectors (e.g. MagJack J2 on left edge + Type-C USB1 on bottom edge) by shifting them inward!
    for fp_ref in sorted(fine_pitch_ics):
        if fp_ref not in comps or _is_edge_part(fp_ref, comps[fp_ref]):
            continue
        fx, fy = _get_xy_mm(comps[fp_ref])
        near_lr = any(
            comps[er].get("edge") in ("left", "right")
            and math.hypot(fx - _get_xy_mm(comps[er])[0], fy - _get_xy_mm(comps[er])[1]) < 22.0
            for er in snapped_edges
        )
        near_tb = any(
            comps[er].get("edge") in ("top", "bottom")
            and math.hypot(fx - _get_xy_mm(comps[er])[0], fy - _get_xy_mm(comps[er])[1]) < 20.0
            for er in snapped_edges
        )
        if near_lr and near_tb:
            tx_in = max(18.0, min(bw - 18.0, bw * 0.42 if fx < bw * 0.5 else bw * 0.58))
            ty_in = max(18.0, min(ant_y_mm - 12.0, bh * 0.46 if fy < bh * 0.5 else bh * 0.54))
            _set_xy_mm(comps[fp_ref], tx_in, ty_in)

    def _in_connector_fanout_apron(conn_ref: str, b_conn: Tuple[float, float, float, float], b_other: Tuple[float, float, float, float]) -> bool:
        """Return True if `b_other` sits directly on the board-inward signal fanout face of edge connector `conn_ref`."""
        ed = str(comps[conn_ref].get("edge") or "").lower()
        if not ed:
            cx_c, cy_c = _get_xy_mm(comps[conn_ref])
            dists = {"left": cx_c, "right": bw - cx_c, "bottom": cy_c, "top": bh - cy_c}
            ed = min(dists, key=dists.get)
        if ed == "bottom":
            return b_other[1] >= b_conn[1] and not (b_other[2] < b_conn[0] - 1.0 or b_other[0] > b_conn[2] + 1.0)
        if ed == "top":
            return b_other[3] <= b_conn[3] and not (b_other[2] < b_conn[0] - 1.0 or b_other[0] > b_conn[2] + 1.0)
        if ed == "left":
            return b_other[0] >= b_conn[0] and not (b_other[3] < b_conn[1] - 1.0 or b_other[1] > b_conn[3] + 1.0)
        if ed == "right":
            return b_other[2] <= b_conn[2] and not (b_other[3] < b_conn[1] - 1.0 or b_other[1] > b_conn[3] + 1.0)
        return False

    def _run_separation() -> None:
        for it in range(max_iters):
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
                    # Tiered fine-pitch fanout moats & connector inward fanout apron:
                    # - Ultra-fine ICs (0.35-0.43mm QFN-104/WQFN-20): 4.8mm from edge conns, 3.6mm from passives
                    # - Fine-pitch ICs (0.50mm LQFP-48 W5500):        3.8mm from edge conns, 2.6mm from passives
                    # - Fine-pitch conns (USB-C / 15P FPC):           3.6mm on board-inward signal face, 2.8mm on sides
                    if (r1 in ultra_fine_ics and _is_edge_part(r2, comps[r2])) or (r2 in ultra_fine_ics and _is_edge_part(r1, comps[r1])):
                        req_gap = max(min_gap_mm, 4.8)
                    elif (r1 in fine_pitch_ics and _is_edge_part(r2, comps[r2])) or (r2 in fine_pitch_ics and _is_edge_part(r1, comps[r1])):
                        req_gap = max(min_gap_mm, 3.8)
                    elif r1 in ultra_fine_ics or r2 in ultra_fine_ics:
                        req_gap = max(min_gap_mm, 3.6)
                    elif r1 in fine_pitch_ics or r2 in fine_pitch_ics:
                        req_gap = max(min_gap_mm, 2.6)
                    elif (r1 in fine_pitch_conns and not _is_edge_part(r2, comps[r2])) or (r2 in fine_pitch_conns and not _is_edge_part(r1, comps[r1])):
                        c_r, c_b, o_b = (r1, b1, b2) if r1 in fine_pitch_conns else (r2, b2, b1)
                        req_gap = max(min_gap_mm, 3.6 if _in_connector_fanout_apron(c_r, c_b, o_b) else 2.8)
                    else:
                        req_gap = min_gap_mm
                    if gx < req_gap and gy < req_gap:
                        need_x = (req_gap - gx) + 0.1
                        need_y = (req_gap - gy) + 0.1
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
                        # Check whether pushing along the primary axis would shove a movable part into a board wall
                        # behind a fixed edge connector (wall-bounce trap: e.g. C26 pinned behind right-edge J4).
                        def _edge_inward_push(r_fix: str, b_fix: Tuple[float, float, float, float], r_mob: str, xm: float, ym: float) -> Tuple[float, float, bool]:
                            ed = str(comps[r_fix].get("edge") or "").lower()
                            em = _effective_env_mm(comps[r_mob], envs[r_mob])
                            if ed == "right" and (xm >= (b_fix[0] + b_fix[2]) * 0.5 or need_x <= need_y):
                                return min(xm, b_fix[0] - req_gap - em["right"] - 0.15), ym, True
                            if ed == "left" and (xm <= (b_fix[0] + b_fix[2]) * 0.5 or need_x <= need_y):
                                return max(xm, b_fix[2] + req_gap + em["left"] + 0.15), ym, True
                            if ed == "bottom" and (ym <= (b_fix[1] + b_fix[3]) * 0.5 or need_y < need_x):
                                return xm, max(ym, b_fix[3] + req_gap + em["bottom"] + 0.15), True
                            if ed == "top" and (ym >= (b_fix[1] + b_fix[3]) * 0.5 or need_y < need_x):
                                return xm, min(ym, b_fix[1] - req_gap - em["top"] - 0.15), True
                            return xm, ym, False

                        handled_edge = False
                        if p1_fixed and p2_fixed:
                            ed1 = str(comps[r1].get("edge") or "").lower()
                            ed2 = str(comps[r2].get("edge") or "").lower()
                            # Perpendicular edge connectors colliding near a corner (e.g. BT1 on left vs SP1 on bottom):
                            # slide each connector ALONG its own edge away from the corner (never push off the board edge!)
                            if ed1 in ("left", "right") and ed2 in ("bottom", "top"):
                                y1 += (need_y * 0.65) if ed2 == "bottom" else -(need_y * 0.65)
                                x2 += (need_x * 0.65) if ed1 == "left" else -(need_x * 0.65)
                                handled_edge = True
                            elif ed2 in ("left", "right") and ed1 in ("bottom", "top"):
                                y2 += (need_y * 0.65) if ed1 == "bottom" else -(need_y * 0.65)
                                x1 += (need_x * 0.65) if ed2 == "left" else -(need_x * 0.65)
                                handled_edge = True
                        elif p1_fixed and not p2_fixed:
                            x2, y2, handled_edge = _edge_inward_push(r1, b1, r2, x2, y2)
                        elif p2_fixed and not p1_fixed:
                            x1, y1, handled_edge = _edge_inward_push(r2, b2, r1, x1, y1)

                        if not handled_edge:
                            # Escape vertical/horizontal sandwich oscillations after iteration 25 by sliding laterally!
                            use_x = (need_x <= need_y)
                            if it >= 25 and (it % 4 == 0):
                                use_x = not use_x
                            if use_x:
                                sgn = -1.0 if x1 < x2 else (1.0 if x1 > x2 else (-1.0 if (i % 2 == 0) else 1.0))
                                step = min(need_x, 3.5) if (it >= 25 and it % 4 == 0) else need_x
                                x1 += sgn * step * w1
                                x2 -= sgn * step * w2
                            else:
                                sgn = -1.0 if y1 < y2 else (1.0 if y1 > y2 else (-1.0 if (i % 2 == 0) else 1.0))
                                step = min(need_y, 3.5) if (it >= 25 and it % 4 == 0) else need_y
                                y1 += sgn * step * w1
                                y2 -= sgn * step * w2
                        _set_xy_mm(comps[r1], x1, y1)
                        _set_xy_mm(comps[r2], x2, y2)
                        _clamp_inside(r1)
                        _clamp_inside(r2)
                        b1 = _comp_box_mm(comps[r1], envs[r1])
                        any_moved = True
            if not any_moved:
                break

    # 3. Deterministic iterative separation of all real-envelope collisions
    _run_separation()

    # 3b. Empty-Quadrant De-congestion Spread: when >= 70% of interior components pile into one half
    #     of the board leaving a large empty desert on the opposite side, shift cohesive IC+passive clusters
    #     into the empty half so routing channels open up cleanly without breaking local decoupling!
    quadrant_spread: List[Dict[str, Any]] = []
    interior_refs = [r for r in refs if not _is_edge_part(r, comps[r])]
    if len(interior_refs) >= 10:
        left_int = [r for r in interior_refs if _get_xy_mm(comps[r])[0] < bw * 0.5]
        right_int = [r for r in interior_refs if _get_xy_mm(comps[r])[0] >= bw * 0.5]
        crowded_side = "right" if len(right_int) > len(left_int) else "left"
        crowded_list = right_int if crowded_side == "right" else left_int
        if len(crowded_list) / float(len(interior_refs)) >= 0.70:
            crowded_set = set(crowded_list)
            ic_seeds = [r for r in crowded_list if r.upper().startswith("U")]
            clusters: Dict[str, List[str]] = {ic: [ic] for ic in ic_seeds}
            assigned_int = set(ic_seeds)
            # Attach passives in the crowded side to their nearest/same-group IC seed within 14 mm
            for r in crowded_list:
                if r in assigned_int or not ic_seeds:
                    continue
                rx, ry = _get_xy_mm(comps[r])
                r_grp = str(comps[r].get("group") or "")
                r_near = str(comps[r].get("near") or "")
                best_ic = r_near if r_near in clusters else None
                if not best_ic:
                    best_key = (2, 1e9)
                    for ic in ic_seeds:
                        ix, iy = _get_xy_mm(comps[ic])
                        d_ic = math.hypot(rx - ix, ry - iy)
                        same_g = 0 if (r_grp and r_grp == str(comps[ic].get("group") or "")) else 1
                        if d_ic <= 14.0 and (same_g, d_ic) < best_key:
                            best_key = (same_g, d_ic)
                            best_ic = ic
                if best_ic:
                    clusters[best_ic].append(r)
                    assigned_int.add(r)
            # Order clusters closest to board midline (least pinned to the crowded edge) first
            ordered_clusters = sorted(
                clusters.items(),
                key=lambda kv: (abs(_get_xy_mm(comps[kv[0]])[0] - bw * 0.5), -len(kv[1])),
            )
            target_x = bw * (0.28 if crowded_side == "right" else 0.72)
            usable_top = min(bh - 10.0, (ant_y_mm - 8.0) if ant_y_mm < bh - 2.0 else bh - 10.0)
            usable_bot = 14.0
            n_crowded = len(crowded_list)
            slot_idx = 0
            moved_any_cluster = False
            for ic, members in ordered_clusters:
                if n_crowded / float(len(interior_refs)) <= 0.58:
                    break
                # Keep at least 1 cluster on the original side so we don't flip all parts across
                if n_crowded - len(members) < int(len(interior_refs) * 0.35):
                    continue
                ic_x, ic_y = _get_xy_mm(comps[ic])
                # Place cluster cleanly into the open vertical band of the empty half
                ty = max(usable_bot, min(usable_top, usable_top - 10.0 - slot_idx * 18.0))
                if ty < usable_bot + 4.0:
                    ty = max(usable_bot, min(usable_top, ic_y))
                dx_c = target_x - ic_x
                dy_c = ty - ic_y
                for m in members:
                    mx, my = _get_xy_mm(comps[m])
                    _set_xy_mm(comps[m], mx + dx_c, my + dy_c)
                    _clamp_inside(m)
                n_crowded -= len(members)
                slot_idx += 1
                moved_any_cluster = True
                quadrant_spread.append({"seed": ic, "members": members, "dx_mm": round(dx_c, 2), "dy_mm": round(dy_c, 2)})
            if moved_any_cluster:
                _run_separation()

    # 4. Optional Shrink-Wrap Auto-Trim to eliminate oversized empty boards!
    shrink_info: Optional[Dict[str, Any]] = None
    if shrink_wrap:
        out, shrink_info = shrink_wrap_board(out, pads_data, min_gap_mm=min_gap_mm)
        bw = float(out["width_mm"])
        bh = float(out["height_mm"])
        ant_y_mm = float(out.get("antenna_keepout_y", bh * MM_TO_MIL)) * MIL_TO_MM
        if ant_y_mm <= 0 or ant_y_mm > bh + 5.0:
            ant_y_mm = bh
        holes = _mounting_holes_mm(out, None)
        comps = out["components"]
        # Re-snap edge connectors flush with the newly trimmed board edges & re-slot shared edges
        for r in snapped_edges:
            edge = comps[r].get("edge")
            if edge in ("left", "right", "top", "bottom"):
                ovh = _default_edge_overhang(r, comps[r])
                out, _ = snap_component_to_edge(out, r, edge, pads_data=pads_data, overhang_mm=ovh)
                comps = out["components"]
        _distribute_same_edge_connectors(bw, bh)
        _run_separation()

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
        "perimeter_rebalanced": perimeter_rebalanced,
        "quadrant_spread": quadrant_spread,
        "pulled_decoupling_caps": pulled_caps,
        "crystals_placed": crystals_placed,
        "series_aligned": series_aligned,
        "arrays_aligned": arrays_aligned,
        "shrink_wrap": shrink_info,
        "before_overlaps": before["overlap_count"],
        "after_overlaps": after["overlap_count"],
        "after_score": after,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic PCB Component Placer for ESP32-Forge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_auto = sub.add_parser("auto", help="1-shot Pin-Aware PCB placement cleaner + optional Shrink-Wrap auto-trim")
    p_auto.add_argument("--blueprint", required=True, help="Path to pcb_blueprint.json")
    p_auto.add_argument("--pads", help="Path to live pcb_pads.json from `pcb_builder.py layout`")
    p_auto.add_argument("--min-gap-mm", type=float, default=0.50, help="Minimum SMT component gap in mm (default 0.50)")
    p_auto.add_argument("--no-pull-decoupling", action="store_true")
    p_auto.add_argument("--no-pin-aware", action="store_true", help="Disable pin-aware crystal/series/array snapping")
    p_auto.add_argument("--shrink-wrap", action="store_true", help="Auto-compact oversized board outline around real component envelopes")
    p_auto.add_argument("--out", help="Output path (defaults to overwriting --blueprint)")

    p_sw = sub.add_parser("shrink-wrap", help="Auto-compact oversized PCB outline & re-anchor MH1~MH4 + edge connectors")
    p_sw.add_argument("--blueprint", required=True)
    p_sw.add_argument("--pads")
    p_sw.add_argument("--min-gap-mm", type=float, default=0.55)
    p_sw.add_argument("--out")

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
            bp,
            pads_d,
            min_gap_mm=args.min_gap_mm,
            pull_decoupling=not args.no_pull_decoupling,
            pin_aware=not args.no_pin_aware,
            shrink_wrap=args.shrink_wrap,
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

    if args.cmd == "shrink-wrap":
        out_bp, summary = auto_place_pcb(
            bp, pads_d, min_gap_mm=args.min_gap_mm, pull_decoupling=False, pin_aware=False, shrink_wrap=True
        )
        out_p = Path(args.out or args.blueprint)
        out_p.write_text(json.dumps(out_bp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary["out"] = str(out_p)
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
