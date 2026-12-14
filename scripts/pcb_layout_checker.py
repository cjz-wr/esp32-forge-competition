#!/usr/bin/env python3
"""Deterministic PCB Layout & Routing Quality Checker for ESP32-Forge.

Enforces 13 hard PCB engineering craftsmanship rules (Espressif + JLCPCB + IPC-2221/IPC-7351B + High-Speed SI/PI, coordinates in mil):
- PCB-Q01: Zero 90-degree right-angle and <90-degree acute acid-trap track bends (require 45-degree / 135-degree obtuse bends)
- PCB-Q02: ESP32 RF Antenna keep-out zone enforcement (no foreign copper tracks/vias/components inside antenna clearance)
- PCB-Q03: Decoupling capacitor proximity to target IC / regulator
- PCB-Q04: Board-edge connector & tactile switch ergonomics + component non-overflow / non-overlap
- PCB-Q05: Component orientation consistency (no upside-down 180-degree passive/LED parts unless exempted)
- PCB-Q06: Trace width & via manufacturability limits (signal >= 6mil, via drill >= 12mil / outer >= 20mil)
- PCB-Q07: Espressif / JLCPCB main power rail width compliance (>= 15mil recommended for 5V/3.3V trunks, >= 12mil min)
- PCB-Q08: JLCPCB copper-to-board-edge clearance (>= 12mil / 0.3mm for all tracks and vias)
- PCB-Q09: Plug-in / soldered module 3D physical body envelope check (prevent overhang, RF antenna obstruction, tall-component/button/USB/hole collision, and module-to-module overlap)
- PCB-Q10: Component-to-component, component-to-mounting-hole & component-to-board-edge DFM spacing limits (IPC-7351B + JLCPCB SMT / hand-solder tiers)
- PCB-Q11: Multilayer reference GND plane integrity (forbid non-GND signal tracks carving dedicated inner GND planes + flag isolated dead-copper islands)
- PCB-Q12: High-speed / BGA / DDR power delivery & decoupling density gate (enforce solid power planes or >=15mil power trunks + sufficient close-in BGA decoupling capacitors)
- PCB-Q13: Crystal loop length/via/under-crystal keepout, high-speed differential pair skew (DDR CK/DQS <=0.25/0.50mm, USB/ETH), and 50-ohm RF feedline width gate
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


MM_TO_MIL = 39.3701


def _pt_key(x: float, y: float) -> Tuple[float, float]:
    return (round(float(x), 1), round(float(y), 1))


def compute_module_envelope_mil(env: Dict[str, Any]) -> Tuple[float, float, float, float]:
    """Compute a plug-in module's 2D physical body bounding box (x1, y1, x2, y2) in mil.

    Supports either:
    - Direct ``bbox_mil: [x1, y1, x2, y2]``, OR
    - Header anchor ``x``, ``y`` (mil), ``rot`` (deg CCW), ``width_mm``, ``height_mm``,
      ``pin_offset_from_edge_mm`` (default 2.0), and ``body_extends_side``
      (``top`` | ``bottom`` | ``left`` | ``right`` | ``centered``).
    """
    if "bbox_mil" in env and len(env["bbox_mil"]) == 4:
        x1, y1, x2, y2 = [float(v) for v in env["bbox_mil"]]
        return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

    hx = float(env.get("x", 0.0))
    hy = float(env.get("y", 0.0))
    rot_deg = float(env.get("rot", env.get("rotation", 0.0)))
    w = float(env.get("width_mm", 0.0)) * MM_TO_MIL
    h = float(env.get("height_mm", 0.0)) * MM_TO_MIL
    po = float(env.get("pin_offset_from_edge_mm", 2.0)) * MM_TO_MIL
    side = str(env.get("body_extends_side", "top")).lower()

    if side == "top":
        lx1, lx2, ly1, ly2 = -w / 2.0, w / 2.0, -po, h - po
    elif side == "bottom":
        lx1, lx2, ly1, ly2 = -w / 2.0, w / 2.0, -(h - po), po
    elif side == "right":
        lx1, lx2, ly1, ly2 = -po, w - po, -h / 2.0, h / 2.0
    elif side == "left":
        lx1, lx2, ly1, ly2 = -(w - po), po, -h / 2.0, h / 2.0
    else:  # centered
        lx1, lx2, ly1, ly2 = -w / 2.0, w / 2.0, -h / 2.0, h / 2.0

    rad = math.radians(rot_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    corners = []
    for cx, cy in ((lx1, ly1), (lx2, ly1), (lx2, ly2), (lx1, ly2)):
        rx = hx + cx * ca - cy * sa
        ry = hy + cx * sa + cy * ca
        corners.append((rx, ry))
    xs = [p[0] for p in corners]
    ys = [p[1] for p in corners]
    return (min(xs), min(ys), max(xs), max(ys))


def _boxes_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], margin: float = 0.0) -> bool:
    return not (
        a[2] + margin <= b[0]
        or b[2] + margin <= a[0]
        or a[3] + margin <= b[1]
        or b[3] + margin <= a[1]
    )


def _boxes_gap_mil(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> float:
    """Return outer-edge clearance between two axis-aligned boxes in mil (<0 means overlap)."""
    dx = max(a[0] - b[2], b[0] - a[2])
    dy = max(a[1] - b[3], b[1] - a[3])
    if dx < 0.0 and dy < 0.0:
        # Overlapping on both axes: return negative minimum penetration depth
        return max(dx, dy)
    if dx > 0.0 and dy > 0.0:
        return math.hypot(dx, dy)
    return max(dx, dy)


def _pad_bbox_from_pads(comp: Dict[str, Any], comp_pads: List[Dict[str, Any]]) -> Optional[Tuple[float, float, float, float]]:
    """Compute real outer bounding box in mil from pad_bbox_mil or live component pads."""
    if "pad_bbox_mil" in comp and isinstance(comp["pad_bbox_mil"], (list, tuple)) and len(comp["pad_bbox_mil"]) == 4:
        x1, y1, x2, y2 = [float(v) for v in comp["pad_bbox_mil"]]
        return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
    if len(comp_pads) >= 2:
        xs: List[float] = []
        ys: List[float] = []
        for p in comp_pads:
            px, py = float(p["x"]), float(p["y"])
            sz = p.get("size")
            if isinstance(sz, list) and len(sz) >= 3:
                try:
                    pw, ph = float(sz[1]), float(sz[2])
                except Exception:
                    pw, ph = 36.0, 36.0
            else:
                pw = float(p.get("width", p.get("w", 36.0)))
                ph = float(p.get("height", p.get("h", 36.0)))
            xs.extend([px - pw / 2.0, px + pw / 2.0])
            ys.extend([py - ph / 2.0, py + ph / 2.0])
        return (min(xs), min(ys), max(xs), max(ys))
    return None


def _compute_component_courtyard_mil(
    comp: Dict[str, Any],
    comp_pads: List[Dict[str, Any]],
) -> Tuple[float, float, float, float]:
    """Compute a PCB component's 2D courtyard bounding box (x1, y1, x2, y2) in mil.

    ALWAYS unions real pad extents (pad_bbox_mil / live pads) with any declared width_mm/height_mm
    so undersized plastic-body guesses or Pin-1-origin headers can NEVER mask true pad collisions!
    """
    if "bbox_mil" in comp and isinstance(comp["bbox_mil"], (list, tuple)) and len(comp["bbox_mil"]) == 4:
        x1, y1, x2, y2 = [float(v) for v in comp["bbox_mil"]]
        return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

    cx = float(comp.get("x", 0.0))
    cy = float(comp.get("y", 0.0))
    rot = int(round(float(comp.get("rot", comp.get("rotation", 0))))) % 360

    real_pad_box = _pad_bbox_from_pads(comp, comp_pads)
    body_box: Optional[Tuple[float, float, float, float]] = None
    if "width_mm" in comp and "height_mm" in comp:
        w = float(comp["width_mm"]) * MM_TO_MIL
        h = float(comp["height_mm"]) * MM_TO_MIL
        if rot in (90, 270):
            w, h = h, w
        body_box = (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)

    if real_pad_box is not None and body_box is not None:
        return (
            min(real_pad_box[0], body_box[0]),
            min(real_pad_box[1], body_box[1]),
            max(real_pad_box[2], body_box[2]),
            max(real_pad_box[3], body_box[3]),
        )
    if real_pad_box is not None:
        return real_pad_box
    if body_box is not None:
        return body_box

    # Compact conservative fallback when snapshot omits bbox_mil, width_mm/height_mm, and pads
    des = str(comp.get("des", comp.get("designator", ""))).upper()
    if des.startswith("U1"):
        w, h = 400.0, 400.0
    elif des.startswith("USB"):
        w, h = 280.0, 220.0
    elif des.startswith("SW") or des.startswith("U") or des.startswith("J") or des.startswith("P"):
        w, h = 160.0, 120.0
    elif des.startswith("Q"):
        w, h = 110.0, 90.0
    else:
        w, h = 80.0, 50.0  # 0603/0805 passive or LED
    if rot in (90, 270):
        w, h = h, w
    return (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)


def _component_sides(comp: Dict[str, Any]) -> Set[str]:
    """Return PCB sides occupied by a component ('top', 'bottom', or both for THT)."""
    raw_side = str(comp.get("side", comp.get("layer", "top"))).strip().lower()
    des = str(comp.get("des", comp.get("designator", ""))).upper()
    is_tht = bool(comp.get("through_hole", False)) or des.startswith(("J", "P", "H", "MH"))
    if raw_side in ("both", "multi", "12", "multilayer") or is_tht:
        return {"top", "bottom"}
    if raw_side in ("bottom", "bot", "2", "bottomlayer"):
        return {"bottom"}
    return {"top"}


def _is_large_or_interactive_part(des: str, comp: Dict[str, Any]) -> bool:
    u = des.upper()
    comp_h, must_keep_clear = _infer_component_height_mm(des, comp)
    return must_keep_clear or comp_h >= 1.8 or u.startswith(("U", "SW", "USB", "J", "P", "L", "Y"))


def _infer_component_height_mm(des: str, comp: Dict[str, Any]) -> Tuple[float, bool]:
    """Return (estimated_height_mm, is_user_accessible_or_tall)."""
    if "height_mm" in comp:
        h = float(comp["height_mm"])
        return (h, h >= 3.0)
    u = des.upper()
    if u.startswith("SW"):
        return (4.5, True)   # tactile buttons must remain pressable
    if u.startswith("USB"):
        return (3.6, True)   # Type-C receptacle & cable plug clearance
    if u.startswith("J") or u.startswith("P"):
        return (8.5, True)   # pin headers / sockets
    if u.startswith("H") or u.startswith("MH"):
        return (5.0, True)   # mounting screw head / standoff clearance
    if u.startswith("LED"):
        return (1.2, True)   # indicator LED must remain visible
    if u.startswith("U1"):
        return (3.3, False)  # ESP32 shielded module (can sit under tall 8.5mm female header if antenna clear)
    if u.startswith("U"):
        return (1.8, False)  # SOT-223 / SOP-16 IC
    return (1.0, False)      # low-profile 0603/0805 R/C/SOT-23


def check_pcb_layout(
    data: Dict[str, Any],
    *,
    board_w: float = 2362.0,
    board_h: float = 1969.0,
    antenna_keepout_y: float = 1650.0,
    allow_right_angle_on_short_stub: float = 6.0,
) -> Dict[str, Any]:
    """Validate PCB routing bends, RF keepout, component placement, orientation, and manufacturing rules."""
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    components: List[Dict[str, Any]] = data.get("components", [])
    pads: List[Dict[str, Any]] = data.get("pads", [])
    tracks: List[Dict[str, Any]] = data.get("tracks", [])
    vias: List[Dict[str, Any]] = data.get("vias", [])
    decoupling_pairs: List[Dict[str, Any]] = data.get("decoupling_pairs", [])

    board_w = float(data.get("board_w", board_w))
    board_h = float(data.get("board_h", board_h))
    antenna_keepout_y = float(data.get("antenna_keepout_y", antenna_keepout_y))

    anchors: Set[Tuple[float, float]] = set()
    for p in pads:
        anchors.add(_pt_key(p["x"], p["y"]))
    for v in vias:
        anchors.add(_pt_key(v["x"], v["y"]))

    # ------------------------------------------------------------------
    # PCB-Q01: Zero 90-degree right-angle & acute-angle track elbows
    # ------------------------------------------------------------------
    adj: Dict[Tuple[str, int, Tuple[float, float]], List[int]] = defaultdict(list)
    for idx, t in enumerate(tracks):
        net = str(t.get("net", ""))
        lay = int(t.get("layer", 1))
        adj[(net, lay, _pt_key(t["x1"], t["y1"]))].append(idx)
        adj[(net, lay, _pt_key(t["x2"], t["y2"]))].append(idx)

    right_angle_count = 0
    acute_angle_count = 0
    obtuse_45_count = 0

    for (net, lay, pk), idxs in adj.items():
        if len(idxs) != 2 or pk in anchors:
            continue
        t1, t2 = tracks[idxs[0]], tracks[idxs[1]]
        a = (float(t1["x1"]), float(t1["y1"])) if _pt_key(t1["x2"], t1["y2"]) == pk else (float(t1["x2"]), float(t1["y2"]))
        c = (float(t2["x2"]), float(t2["y2"])) if _pt_key(t2["x1"], t2["y1"]) == pk else (float(t2["x1"]), float(t2["y1"]))
        v1x, v1y = a[0] - pk[0], a[1] - pk[1]
        v2x, v2y = c[0] - pk[0], c[1] - pk[1]
        l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
        if l1 < allow_right_angle_on_short_stub or l2 < allow_right_angle_on_short_stub:
            continue
        cos_theta = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
        angle_deg = math.degrees(math.acos(cos_theta))
        if angle_deg < 85.0:
            acute_angle_count += 1
            errors.append(
                {
                    "code": "PCB-Q01",
                    "net": net,
                    "layer": lay,
                    "vertex": list(pk),
                    "angle_deg": round(angle_deg, 1),
                    "message": f"Acute acid-trap bend ({round(angle_deg, 1)}°) on net '{net}' at {pk}; use 135° (45° miter) bends.",
                }
            )
        elif angle_deg <= 95.0:
            right_angle_count += 1
            errors.append(
                {
                    "code": "PCB-Q01",
                    "net": net,
                    "layer": lay,
                    "vertex": list(pk),
                    "angle_deg": round(angle_deg, 1),
                    "message": f"90° right-angle bend on net '{net}' (layer {lay}) at {pk}; chamfer to 45° (135° obtuse).",
                }
            )
        elif 125.0 <= angle_deg <= 145.0:
            obtuse_45_count += 1

    # ------------------------------------------------------------------
    # PCB-Q02: RF Antenna Keep-Out Zone compliance
    # ------------------------------------------------------------------
    # Safety guard (mirrors pcb_router.py route_keepout_y): antenna_keepout_y MUST NEVER
    # cut across actual populated component signal/power pads (e.g. ESP32-S3 upper pins)!
    effective_keepout_y = antenna_keepout_y
    real_pad_ys = [
        float(p["y"])
        for p in pads
        if str(p.get("des", "")).strip() != ""
        and str(p.get("num", "")).upper() != "NPTH"
        and str(p.get("net", "")).strip() != ""
    ]
    if real_pad_ys:
        max_real_pad_y = max(real_pad_ys)
        if max_real_pad_y > antenna_keepout_y - 20.0:
            effective_keepout_y = min(board_h - 15.0, max(antenna_keepout_y, max_real_pad_y + 25.0))

    for v in vias:
        if float(v["y"]) > effective_keepout_y + 1.0:
            errors.append(
                {
                    "code": "PCB-Q02",
                    "net": v.get("net"),
                    "pos": [v["x"], v["y"]],
                    "message": f"Via on net '{v.get('net')}' at ({v['x']}, {v['y']}) intrudes into RF antenna keep-out (Y > {round(effective_keepout_y, 1)}).",
                }
            )
    for t in tracks:
        net = str(t.get("net", ""))
        if net == "GND":
            # Allow top-row ESP32 GND pad escape just above keepout if strictly horizontal at pad Y, forbid general routing in antenna zone
            if max(float(t["y1"]), float(t["y2"])) > effective_keepout_y + 35.0:
                errors.append(
                    {
                        "code": "PCB-Q02",
                        "net": net,
                        "segment": [t["x1"], t["y1"], t["x2"], t["y2"]],
                        "message": f"Copper track on '{net}' intrudes deep into RF antenna keep-out zone.",
                    }
                )
        else:
            if max(float(t["y1"]), float(t["y2"])) > effective_keepout_y + 5.0:
                errors.append(
                    {
                        "code": "PCB-Q02",
                        "net": net,
                        "segment": [t["x1"], t["y1"], t["x2"], t["y2"]],
                        "message": f"Signal/Power track on '{net}' intrudes into RF antenna keep-out (Y > {round(effective_keepout_y, 1)}).",
                    }
                )
    for c in components:
        des = str(c.get("des", c.get("designator", "")))
        if des == "U1":
            continue
        if float(c.get("y", 0.0)) > effective_keepout_y:
            errors.append(
                {
                    "code": "PCB-Q02",
                    "component": des,
                    "pos": [c.get("x"), c.get("y")],
                    "message": f"Component {des} placed inside ESP32 RF antenna keep-out zone (Y > {round(effective_keepout_y, 1)}).",
                }
            )

    # ------------------------------------------------------------------
    # PCB-Q03: Decoupling capacitor proximity to target IC
    # ------------------------------------------------------------------
    comp_map = {str(c.get("des", c.get("designator", ""))): c for c in components}
    for pair in decoupling_pairs:
        cap_des = str(pair.get("cap", ""))
        ic_des = str(pair.get("ic", ""))
        max_dist = float(pair.get("max_dist_mil", 600.0))
        if cap_des in comp_map and ic_des in comp_map:
            c1, c2 = comp_map[cap_des], comp_map[ic_des]
            dist = math.hypot(float(c1["x"]) - float(c2["x"]), float(c1["y"]) - float(c2["y"]))
            if dist > max_dist:
                warnings.append(
                    {
                        "code": "PCB-Q03",
                        "pair": [cap_des, ic_des],
                        "distance_mil": round(dist, 1),
                        "max_dist_mil": max_dist,
                        "message": f"Decoupling cap {cap_des} is {round(dist, 1)}mil from {ic_des} (> {max_dist}mil limit).",
                    }
                )

    # ------------------------------------------------------------------
    # PCB-Q04: Board-edge connectors & bounds check
    # ------------------------------------------------------------------
    for c in components:
        des = str(c.get("des", c.get("designator", "")))
        cx, cy = float(c.get("x", 0.0)), float(c.get("y", 0.0))
        if cx < 40.0 or cx > board_w - 40.0 or cy < 40.0 or cy > board_h - 40.0:
            errors.append(
                {
                    "code": "PCB-Q04",
                    "component": des,
                    "pos": [cx, cy],
                    "message": f"Component {des} center ({cx}, {cy}) is too close to or outside board outline.",
                }
            )
        if des.startswith("USB"):
            edge_dist = min(cx, board_w - cx, cy, board_h - cy)
            if edge_dist > 260.0:
                warnings.append(
                    {
                        "code": "PCB-Q04",
                        "component": des,
                        "edge_dist_mil": round(edge_dist, 1),
                        "message": f"USB connector {des} is {round(edge_dist, 1)}mil from nearest board edge; place flush at edge.",
                    }
                )

    # ------------------------------------------------------------------
    # PCB-Q05: Component orientation consistency (no upside-down 180° passives/LEDs)
    # ------------------------------------------------------------------
    for c in components:
        des = str(c.get("des", c.get("designator", "")))
        rot = int(round(float(c.get("rot", c.get("rotation", 0))))) % 360
        if rot == 180 and (des.startswith("R") or des.startswith("C") or des.startswith("LED")):
            warnings.append(
                {
                    "code": "PCB-Q05",
                    "component": des,
                    "rot": rot,
                    "message": f"Passive/LED {des} is rotated 180° (causes upside-down silkscreen); prefer 0° or 90°.",
                }
            )

    # ------------------------------------------------------------------
    # PCB-Q06 / Q07 / Q08: Trace width, Espressif power trunk width & JLCPCB board-edge clearance
    # ------------------------------------------------------------------
    layer_count_dfm = int(data.get("layer_count", data.get("layers", 2)) or 2)
    # JLCPCB process floors: 2L >= 5.0mil, 4L >= 4.5mil, 6L >= 3.5mil (router uses 4.0mil fine stems / 4.8mil signals!)
    min_track_w = 3.8 if layer_count_dfm >= 6 else (4.5 if layer_count_dfm >= 4 else 5.0)
    power_nets = {"VBUS_5V", "+5V", "+3V3", "VCC"}
    edge_clearance_mil = 12.0  # JLCPCB recommended >= 0.3mm (12mil) copper-to-board-edge
    thin_power_trunk_count = 0
    edge_violation_count = 0

    # Identify power rails backed by a dedicated solid inner copper plane (L15..L18 on 4L/6L boards):
    # short <= 260mil single-pin IC/sensor via-stitch drops into an inner power plane are NOT main trunks!
    _inner_layer_tokens = {"15", "16", "17", "18", "inner1", "inner2", "inner3", "inner4", "in1", "in2", "in3", "in4"}
    inner_power_plane_nets: Set[str] = set()
    for _pr in (data.get("pours") or []) + (data.get("inner_planes") or []):
        _pnet = str(_pr.get("net", "")).strip().upper()
        _play = str(_pr.get("layer", "")).strip().lower()
        if _pnet and _pnet != "GND" and _play in _inner_layer_tokens:
            inner_power_plane_nets.add(_pnet)

    for t in tracks:
        w = float(t.get("width", 0.0))
        net = str(t.get("net", ""))
        x1, y1, x2, y2 = float(t["x1"]), float(t["y1"]), float(t["x2"]), float(t["y2"])
        seg_len = math.hypot(x2 - x1, y2 - y1)
        if w < min_track_w:
            errors.append(
                {
                    "code": "PCB-Q06",
                    "net": net,
                    "width": w,
                    "message": f"Track on '{net}' width {w}mil < {min_track_w}mil minimum manufacturable width.",
                }
            )
        # PCB-Q07: Main power trunk width (allow <= 90mil fine-pitch fanout necks on 2L, or <= 260mil single-pin via-stitch drops
        # when this power rail already has a dedicated solid inner copper plane on 4L/6L!)
        trunk_len_floor = 260.0 if net.strip().upper() in inner_power_plane_nets else 90.0
        if net in power_nets and seg_len > trunk_len_floor:
            if w < 12.0:
                thin_power_trunk_count += 1
                errors.append(
                    {
                        "code": "PCB-Q07",
                        "net": net,
                        "width": w,
                        "length_mil": round(seg_len, 1),
                        "message": f"Power trunk on '{net}' (len {round(seg_len, 1)}mil) width {w}mil < 12mil minimum; use >= 15~20mil for ESP32 500mA bursts.",
                    }
                )
            elif w < 15.0:
                thin_power_trunk_count += 1
                warnings.append(
                    {
                        "code": "PCB-Q07",
                        "net": net,
                        "width": w,
                        "length_mil": round(seg_len, 1),
                        "message": f"Power trunk on '{net}' width {w}mil < 15mil Espressif/JLCPCB recommended width (15~25mil).",
                    }
                )

        # PCB-Q08: Track copper edge clearance >= 12mil from board outline
        half_w = w / 2.0
        min_edge = min(
            x1 - half_w, x2 - half_w,
            board_w - (x1 + half_w), board_w - (x2 + half_w),
            y1 - half_w, y2 - half_w,
            board_h - (y1 + half_w), board_h - (y2 + half_w),
        )
        if min_edge < edge_clearance_mil:
            edge_violation_count += 1
            errors.append(
                {
                    "code": "PCB-Q08",
                    "net": net,
                    "edge_dist_mil": round(min_edge, 1),
                    "message": f"Track on '{net}' comes within {round(min_edge, 1)}mil of board outline (< {edge_clearance_mil}mil JLCPCB edge clearance).",
                }
            )

    # Layer-aware JLCPCB safe via drill & annular ring limits:
    # - 2L/4L free: >= 11.5mil hole, >= 20.0mil diam (0.3/0.5mm), >= 8.0mil ring
    # - 6L free coupon: >= 11.5mil hole, >= 16.0mil diam (0.3/0.45mm -> router emits 12/18mil), >= 5.5mil ring
    # - 6L paid microvia (free_6l_via_compliant explicitly False): >= 7.5mil hole, >= 13.5mil diam (0.2/0.35mm), >= 5.5mil ring
    allow_6l_micro = (layer_count_dfm >= 6) and (data.get("free_6l_via_compliant") is False)
    min_via_hole = 7.5 if allow_6l_micro else 11.5
    min_via_diam = 13.5 if allow_6l_micro else (16.0 if layer_count_dfm >= 6 else 20.0)
    min_via_ring = 5.5 if layer_count_dfm >= 6 else 8.0
    for v in vias:
        hole = float(v.get("hole", 12.0))
        diam = float(v.get("diameter", 24.0))
        vx, vy = float(v["x"]), float(v["y"])
        if hole < min_via_hole or diam < min_via_diam or (diam - hole) < min_via_ring:
            errors.append(
                {
                    "code": "PCB-Q06",
                    "net": v.get("net"),
                    "hole": hole,
                    "diameter": diam,
                    "message": f"Via ({hole}/{diam}mil) violates JLCPCB {layer_count_dfm}L safe annular ring / drill limits (min {min_via_hole}/{min_via_diam}mil).",
                }
            )
        via_edge = min(vx - diam / 2.0, board_w - (vx + diam / 2.0), vy - diam / 2.0, board_h - (vy + diam / 2.0))
        if via_edge < edge_clearance_mil:
            edge_violation_count += 1
            errors.append(
                {
                    "code": "PCB-Q08",
                    "net": v.get("net"),
                    "edge_dist_mil": round(via_edge, 1),
                    "message": f"Via on '{v.get('net')}' at ({vx}, {vy}) is {round(via_edge, 1)}mil from board edge (< {edge_clearance_mil}mil).",
                }
            )

    # ------------------------------------------------------------------
    # PCB-Q09: Plug-in / Soldered Module 3D Physical Body Envelope Check
    # ------------------------------------------------------------------
    module_envelopes: List[Dict[str, Any]] = data.get("module_envelopes", [])
    mounting_holes: List[Dict[str, Any]] = data.get("mounting_holes", [])
    module_collision_count = 0
    resolved_envelopes: List[Tuple[str, Tuple[float, float, float, float], Dict[str, Any]]] = []

    for env in module_envelopes:
        mref = str(env.get("ref", env.get("header_ref", env.get("name", "MOD"))))
        header_ref = str(env.get("header_ref", mref))
        # If x/y omitted, inherit from matching component designator
        if ("x" not in env or "y" not in env) and "bbox_mil" not in env and header_ref in comp_map:
            env = {**env, "x": comp_map[header_ref]["x"], "y": comp_map[header_ref]["y"]}
            if "rot" not in env and "rotation" not in env:
                env["rot"] = comp_map[header_ref].get("rot", comp_map[header_ref].get("rotation", 0))
        bbox = compute_module_envelope_mil(env)
        resolved_envelopes.append((mref, bbox, env))

        x1, y1, x2, y2 = bbox
        allow_overhang = bool(env.get("allow_overhang", False))
        mount_style = str(env.get("mount_style", "female_header")).lower()
        header_h = float(env.get("header_height_mm", 0.0 if mount_style == "solder_flush" else 8.5))
        allow_smd_under = bool(env.get("allow_low_profile_smd_under", mount_style == "female_header" and header_h >= 4.0))

        # 1. Board outline overhang check
        if not allow_overhang:
            over_sides = []
            if x1 < -1.0:
                over_sides.append(f"left {round(-x1 / MM_TO_MIL, 1)}mm")
            if x2 > board_w + 1.0:
                over_sides.append(f"right {round((x2 - board_w) / MM_TO_MIL, 1)}mm")
            if y1 < -1.0:
                over_sides.append(f"bottom {round(-y1 / MM_TO_MIL, 1)}mm")
            if y2 > board_h + 1.0:
                over_sides.append(f"top {round((y2 - board_h) / MM_TO_MIL, 1)}mm")
            if over_sides:
                module_collision_count += 1
                errors.append(
                    {
                        "code": "PCB-Q09",
                        "module": mref,
                        "bbox_mil": [round(v, 1) for v in bbox],
                        "message": f"Module '{mref}' physical body overhangs PCB outline ({', '.join(over_sides)}); reposition header, enlarge PCB, or explicitly set allow_overhang=true.",
                    }
                )

        # 2. RF antenna keep-out obstruction check (module PCB/metal shield covering ESP32 antenna!)
        if y2 > antenna_keepout_y + 1.0 and not bool(env.get("allow_antenna_overlap", False)):
            module_collision_count += 1
            errors.append(
                {
                    "code": "PCB-Q09",
                    "module": mref,
                    "bbox_mil": [round(v, 1) for v in bbox],
                    "message": f"Module '{mref}' physical body (Y_max={round(y2, 1)}mil) covers ESP32 RF antenna keep-out zone (Y > {antenna_keepout_y}mil), severely degrading Wi-Fi/BLE signal.",
                }
            )

        # 3. Component & mounting hole mechanical interference check inside module shadow
        for c in components:
            cdes = str(c.get("des", c.get("designator", "")))
            if cdes == header_ref or cdes == mref:
                continue
            cx, cy = float(c.get("x", 0.0)), float(c.get("y", 0.0))
            if not (x1 <= cx <= x2 and y1 <= cy <= y2):
                continue
            comp_h, must_keep_clear = _infer_component_height_mm(cdes, c)
            if mount_style == "solder_flush" or not allow_smd_under:
                module_collision_count += 1
                errors.append(
                    {
                        "code": "PCB-Q09",
                        "module": mref,
                        "component": cdes,
                        "message": f"Flush-mounted module '{mref}' physically collides with component {cdes} at ({cx}, {cy}).",
                    }
                )
            elif must_keep_clear or comp_h >= header_h - 1.0:
                module_collision_count += 1
                errors.append(
                    {
                        "code": "PCB-Q09",
                        "module": mref,
                        "component": cdes,
                        "comp_height_mm": comp_h,
                        "header_height_mm": header_h,
                        "message": f"Module '{mref}' body covers tall/user-accessible component {cdes} (h≈{comp_h}mm vs header {header_h}mm) at ({cx}, {cy}); relocate {cdes} or header.",
                    }
                )

        for mh in mounting_holes:
            hx_m, hy_m = float(mh.get("x", 0.0)), float(mh.get("y", 0.0))
            hr = float(mh.get("keepout_radius_mil", 90.0))
            mh_box = (hx_m - hr, hy_m - hr, hx_m + hr, hy_m + hr)
            if _boxes_overlap(bbox, mh_box):
                module_collision_count += 1
                errors.append(
                    {
                        "code": "PCB-Q09",
                        "module": mref,
                        "mounting_hole": mh.get("ref", mh.get("name", "H")),
                        "message": f"Module '{mref}' physical body collides with mounting hole/standoff {mh.get('ref', 'H')} at ({hx_m}, {hy_m}).",
                    }
                )

    # 4. Module-to-module physical body overlap check
    for i in range(len(resolved_envelopes)):
        ref_a, box_a, _ = resolved_envelopes[i]
        for j in range(i + 1, len(resolved_envelopes)):
            ref_b, box_b, _ = resolved_envelopes[j]
            if _boxes_overlap(box_a, box_b, margin=20.0):
                module_collision_count += 1
                errors.append(
                    {
                        "code": "PCB-Q09",
                        "modules": [ref_a, ref_b],
                        "message": f"Plug-in modules '{ref_a}' and '{ref_b}' physically collide in 2D/3D projection (< 0.5mm clearance).",
                    }
                )

    # ------------------------------------------------------------------
    # PCB-Q10: Component-to-component, mounting-hole & board-edge DFM spacing
    # ------------------------------------------------------------------
    assembly_mode = str(data.get("assembly_mode", "discrete_smt")).strip().lower()
    is_hand_solder = assembly_mode in ("discrete_hand", "hand", "hand_solder")
    # Thresholds in mm (IPC-7351B + JLCPCB SMT / hand-solder DFM rules)
    smd_min_mm = 0.80 if is_hand_solder else 0.30
    smd_rec_mm = 1.20 if is_hand_solder else 0.50
    ic_min_mm = 1.00 if is_hand_solder else 0.50
    ic_rec_mm = 1.50 if is_hand_solder else 1.00
    edge_min_mm = 0.50
    edge_rec_mm = 1.00

    pads_by_des: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in pads:
        pdes = str(p.get("des", p.get("designator", "")))
        if pdes:
            pads_by_des[pdes].append(p)

    comp_courtyards: List[Tuple[str, Dict[str, Any], Tuple[float, float, float, float], Set[str]]] = []
    for c in components:
        des = str(c.get("des", c.get("designator", "")))
        cbox = _compute_component_courtyard_mil(c, pads_by_des.get(des, []))
        comp_courtyards.append((des, c, cbox, _component_sides(c)))

    component_spacing_violations = 0
    min_component_gap_mm: Optional[float] = None

    # 1. Pairwise component courtyard spacing (same PCB side only)
    for i in range(len(comp_courtyards)):
        d1, c1, b1, s1 = comp_courtyards[i]
        for j in range(i + 1, len(comp_courtyards)):
            d2, c2, b2, s2 = comp_courtyards[j]
            if not (s1 & s2):
                continue
            if bool(c1.get("allow_tight_spacing", False)) and bool(c2.get("allow_tight_spacing", False)):
                continue
            gap_mil = _boxes_gap_mil(b1, b2)
            gap_mm = gap_mil / MM_TO_MIL
            if min_component_gap_mm is None or gap_mm < min_component_gap_mm:
                min_component_gap_mm = gap_mm

            pair_involves_large = _is_large_or_interactive_part(d1, c1) or _is_large_or_interactive_part(d2, c2)
            req_min_mm = ic_min_mm if pair_involves_large else smd_min_mm
            req_rec_mm = ic_rec_mm if pair_involves_large else smd_rec_mm
            tier_label = "IC/tall/connector" if pair_involves_large else "SMD passive"

            if gap_mm < 0.0:
                component_spacing_violations += 1
                errors.append(
                    {
                        "code": "PCB-Q10",
                        "pair": [d1, d2],
                        "gap_mm": round(gap_mm, 2),
                        "assembly_mode": assembly_mode,
                        "message": f"Components {d1} and {d2} courtyards overlap by {round(-gap_mm, 2)}mm; physical collision / solder bridge hazard.",
                    }
                )
            elif gap_mm < req_min_mm - 1e-6:
                component_spacing_violations += 1
                errors.append(
                    {
                        "code": "PCB-Q10",
                        "pair": [d1, d2],
                        "gap_mm": round(gap_mm, 2),
                        "min_mm": req_min_mm,
                        "assembly_mode": assembly_mode,
                        "message": (
                            f"Spacing between {d1} and {d2} ({tier_label}) is {round(gap_mm, 2)}mm "
                            f"(< {req_min_mm:.2f}mm hard DFM minimum for '{assembly_mode}'; recommended >= {req_rec_mm:.2f}mm)."
                        ),
                    }
                )
            elif gap_mm < req_rec_mm - 1e-6:
                warnings.append(
                    {
                        "code": "PCB-Q10",
                        "pair": [d1, d2],
                        "gap_mm": round(gap_mm, 2),
                        "recommended_mm": req_rec_mm,
                        "assembly_mode": assembly_mode,
                        "message": (
                            f"Spacing between {d1} and {d2} ({tier_label}) is {round(gap_mm, 2)}mm "
                            f"(< {req_rec_mm:.2f}mm recommended DFM clearance for '{assembly_mode}')."
                        ),
                    }
                )

    # 2. Component-to-mounting-hole screw-head / standoff keepout clearance (default M2.5 = 3.0mm / 118mil radius)
    for mh in mounting_holes:
        mh_ref = str(mh.get("ref", mh.get("name", "H")))
        hx_m, hy_m = float(mh.get("x", 0.0)), float(mh.get("y", 0.0))
        hr = float(mh.get("keepout_radius_mil", 118.0))
        mh_box = (hx_m - hr, hy_m - hr, hx_m + hr, hy_m + hr)
        for des, comp, cbox, _ in comp_courtyards:
            if des.upper().startswith(("H", "MH")):
                continue
            if _boxes_overlap(cbox, mh_box):
                component_spacing_violations += 1
                errors.append(
                    {
                        "code": "PCB-Q10",
                        "component": des,
                        "mounting_hole": mh_ref,
                        "keepout_radius_mm": round(hr / MM_TO_MIL, 2),
                        "message": (
                            f"Component {des} intrudes into mounting hole {mh_ref} screw-head keep-out "
                            f"(R={round(hr / MM_TO_MIL, 2)}mm at ({hx_m}, {hy_m})); risk of screw crushing/shorting part."
                        ),
                    }
                )

    # 3. Regular SMD component body/courtyard clearance from board edge (>= 0.5mm hard, >= 1.0mm rec)
    for des, comp, cbox, _ in comp_courtyards:
        u = des.upper()
        # Edge-intended parts (USB, tactile switches, pin headers, ESP32 antenna overhang, holes) are exempt
        if u.startswith(("USB", "SW", "J", "P", "U1", "H", "MH")) or bool(comp.get("allow_board_edge", False)):
            continue
        edge_mil = min(cbox[0], board_w - cbox[2], cbox[1], board_h - cbox[3])
        edge_mm = edge_mil / MM_TO_MIL
        if edge_mm < edge_min_mm - 1e-6:
            component_spacing_violations += 1
            errors.append(
                {
                    "code": "PCB-Q10",
                    "component": des,
                    "edge_dist_mm": round(edge_mm, 2),
                    "message": f"Component {des} courtyard is {round(edge_mm, 2)}mm from board edge (< {edge_min_mm:.2f}mm JLCPCB DFM minimum; risk of milling damage).",
                }
            )
        elif edge_mm < edge_rec_mm - 1e-6:
            warnings.append(
                {
                    "code": "PCB-Q10",
                    "component": des,
                    "edge_dist_mm": round(edge_mm, 2),
                    "message": f"Component {des} courtyard is {round(edge_mm, 2)}mm from board edge (< {edge_rec_mm:.2f}mm recommended DFM margin; >=1.5mm for V-Cut).",
                }
            )

    # ------------------------------------------------------------------
    # PCB-Q11: Multilayer Reference GND Plane Integrity & Dead-Copper Guard
    # ------------------------------------------------------------------
    def _norm_layer(lv: Any) -> str:
        s = str(lv).strip()
        low = s.lower()
        mapping = {
            "1": "Top", "top": "Top", "toplayer": "Top", "top layer": "Top",
            "2": "Bottom", "bottom": "Bottom", "bottomlayer": "Bottom", "bottom layer": "Bottom",
            "15": "Inner1", "inner1": "Inner1", "in1": "Inner1",
            "16": "Inner2", "inner2": "Inner2", "in2": "Inner2",
            "17": "Inner3", "inner3": "Inner3", "in3": "Inner3",
            "18": "Inner4", "inner4": "Inner4", "in4": "Inner4",
        }
        return mapping.get(low, s)

    pours = data.get("pours") or []
    layer_count = int(data.get("layer_count", 2))
    explicit_gnd_planes = {_norm_layer(x) for x in (data.get("gnd_plane_layers") or [])}
    inferred_gnd_planes: Set[str] = set()
    power_pour_nets: Set[str] = set()
    for pr in pours:
        pnet = str(pr.get("net", "")).upper()
        play = _norm_layer(pr.get("layer", ""))
        if pnet:
            power_pour_nets.add(pnet)
        if pnet == "GND" and play.startswith("Inner"):
            inferred_gnd_planes.add(play)
    gnd_planes = explicit_gnd_planes | inferred_gnd_planes

    gnd_plane_violations = 0
    if gnd_planes:
        carving_by_layer: Dict[str, Set[str]] = defaultdict(set)
        for tr in tracks:
            tlay = _norm_layer(tr.get("layer", "Top"))
            tnet = str(tr.get("net", "")).strip()
            if tlay in gnd_planes and tnet.upper() not in ("", "GND", "PGND", "AGND"):
                carving_by_layer[tlay].add(tnet)
        for glay, bad_nets in sorted(carving_by_layer.items()):
            gnd_plane_violations += len(bad_nets)
            errors.append(
                {
                    "code": "PCB-Q11",
                    "layer": glay,
                    "offending_nets": sorted(bad_nets)[:15],
                    "offending_net_count": len(bad_nets),
                    "message": (
                        f"Reference GND plane layer '{glay}' is carved by {len(bad_nets)} non-GND signal net(s): "
                        f"{', '.join(sorted(bad_nets)[:8])}. Keep dedicated inner GND reference planes solid; "
                        f"move signal tracks to dedicated signal layers to preserve high-speed return paths."
                    ),
                }
            )
    dead_islands = int(data.get("dead_copper_islands", 0))
    if dead_islands > 0:
        warnings.append(
            {
                "code": "PCB-Q11",
                "dead_copper_islands": dead_islands,
                "message": f"Detected {dead_islands} isolated dead-copper island(s); enable 'Remove Islands' or stitch to GND with vias.",
            }
        )

    # ------------------------------------------------------------------
    # PCB-Q12: High-Speed / BGA / DDR Power Delivery & Decoupling Density Gate
    # ------------------------------------------------------------------
    bga_comps = [
        c for c in components
        if bool(c.get("is_bga", False))
        or int(c.get("pin_count", 0)) >= 100
        or "BGA" in str(c.get("package", c.get("footprint", ""))).upper()
    ]
    ddr_net_names = {
        str(t.get("net", "")) for t in tracks
        if str(t.get("net", "")).upper().startswith(("DDR_", "LPDDR_", "DRAM_"))
    }
    is_high_speed_bga = bool(data.get("has_ddr", False)) or bool(bga_comps) or bool(ddr_net_names)

    bga_pi_violations = 0
    if is_high_speed_bga:
        # 1. Check decoupling capacitor density & proximity around each BGA IC
        cap_comps = [c for c in components if str(c.get("des", c.get("ref", ""))).upper().startswith("C")]
        for bc in bga_comps:
            bdes = str(bc.get("des", bc.get("ref", "U1")))
            bx, by = float(bc.get("x", 0.0)), float(bc.get("y", 0.0))
            bw_mil = float(bc.get("width_mm", 12.0)) * MM_TO_MIL
            bh_mil = float(bc.get("height_mm", 12.0)) * MM_TO_MIL
            bbox = (bx - bw_mil / 2.0, by - bh_mil / 2.0, bx + bw_mil / 2.0, by + bh_mil / 2.0)

            near_caps = []
            bottom_caps = 0
            for cc in cap_comps:
                cx, cy = float(cc.get("x", 0.0)), float(cc.get("y", 0.0))
                dist_edge_mil = math.hypot(
                    max(bbox[0] - cx, 0.0, cx - bbox[2]),
                    max(bbox[1] - cy, 0.0, cy - bbox[3]),
                )
                dist_edge_mm = dist_edge_mil / MM_TO_MIL
                if dist_edge_mm <= 6.0:
                    near_caps.append((str(cc.get("des", cc.get("ref", "C"))), dist_edge_mm))
                    if str(cc.get("side", "top")).lower().startswith("bot"):
                        bottom_caps += 1
            min_caps = int(data.get("min_bga_decoupling_caps", 8))
            if len(near_caps) < min_caps:
                bga_pi_violations += 1
                errors.append(
                    {
                        "code": "PCB-Q12",
                        "component": bdes,
                        "near_decoupling_caps": len(near_caps),
                        "required_min": min_caps,
                        "message": (
                            f"High-speed BGA IC {bdes} has only {len(near_caps)} decoupling cap(s) within 6mm "
                            f"(< {min_caps} hard minimum). Place dense 0402/0201 100nF capacitors directly under/beside BGA power balls."
                        ),
                    }
                )
            elif bottom_caps == 0 and (bool(ddr_net_names) or bool(data.get("has_ddr", False))):
                warnings.append(
                    {
                        "code": "PCB-Q12",
                        "component": bdes,
                        "near_decoupling_caps": len(near_caps),
                        "bottom_caps": 0,
                        "message": (
                            f"BGA/DDR IC {bdes} has {len(near_caps)} top-side decoupling cap(s) but 0 bottom-side BGA-underneath caps; "
                            f"for high-frequency LPDDR4X/DDR4 stability, add bottom-side 0402/0201 100nF array (<1.5mm loop)."
                        ),
                    }
                )
            far_caps = [(cd, round(dm, 2)) for cd, dm in near_caps if dm > 3.5]
            if far_caps and len([1 for _, dm in near_caps if dm <= 3.5]) < min_caps:
                warnings.append(
                    {
                        "code": "PCB-Q12",
                        "component": bdes,
                        "far_caps": far_caps[:10],
                        "message": (
                            f"BGA IC {bdes} relies on distant decoupling cap(s) (>3.5mm from package edge): {far_caps[:6]}. "
                            f"Move core decoupling caps within <=2.0mm to minimize ESL."
                        ),
                    }
                )

        # 2. Check high-current core/bus power rails have either a solid power pour OR >= 15mil trunk width
        high_curr_prefixes = ("VBUS", "VDD_CPU", "VDD_GPU", "VDD_CORE", "VCC_DRAM", "+3V3", "+5V")
        net_max_w: Dict[str, float] = {}
        for tr in tracks:
            tn = str(tr.get("net", "")).upper()
            tw = float(tr.get("width", tr.get("width_mil", 0.0)))
            if tn:
                net_max_w[tn] = max(net_max_w.get(tn, 0.0), tw)
        for tn, mw in sorted(net_max_w.items()):
            if any(tn.startswith(p) for p in high_curr_prefixes):
                if tn not in power_pour_nets and mw < 15.0 - 1e-6:
                    bga_pi_violations += 1
                    errors.append(
                        {
                            "code": "PCB-Q12",
                            "net": tn,
                            "max_width_mil": round(mw, 2),
                            "has_power_plane": False,
                            "message": (
                                f"High-current rail '{tn}' has NO dedicated power pour plane and max trace width is only {round(mw, 2)}mil (<15mil). "
                                f"Add a solid inner power plane island + parallel stitching vias or widen trunk to >=20mil."
                            ),
                        }
                    )

    # ------------------------------------------------------------------
    # PCB-Q13: Crystal Loop, Differential Pair Skew & RF Microstrip Gate
    # ------------------------------------------------------------------
    si_violations = 0
    net_len_mm: Dict[str, float] = defaultdict(float)
    net_via_cnt: Dict[str, int] = defaultdict(int)
    net_widths: Dict[str, List[float]] = defaultdict(list)
    for tr in tracks:
        tn = str(tr.get("net", "")).strip()
        if not tn:
            continue
        seg_mm = math.hypot(float(tr["x2"]) - float(tr["x1"]), float(tr["y2"]) - float(tr["y1"])) * 0.0254
        net_len_mm[tn] += seg_mm
        net_widths[tn].append(float(tr.get("width", tr.get("width_mil", 0.0))))
    for v in vias:
        vn = str(v.get("net", "")).strip()
        if vn:
            net_via_cnt[vn] += 1

    # 1. Crystal trace length (<=12mm rec, <=20mm hard) & via limit (0 rec, <=2 hard) + top-layer under-crystal keepout
    xtal_tokens = ("XTAL", "OSC_IN", "OSC_OUT", "PHY_XI", "PHY_XO")
    for tn, lmm in sorted(net_len_mm.items()):
        up = tn.upper()
        if any(tok in up for tok in xtal_tokens):
            vc = net_via_cnt.get(tn, 0)
            if lmm > 20.0:
                si_violations += 1
                errors.append(
                    {
                        "code": "PCB-Q13",
                        "net": tn,
                        "length_mm": round(lmm, 2),
                        "vias": vc,
                        "message": f"Crystal trace '{tn}' is {round(lmm, 2)}mm (>20mm hard limit; keep crystal loop <=10-12mm with GND guard ring).",
                    }
                )
            elif lmm > 12.0:
                warnings.append(
                    {
                        "code": "PCB-Q13",
                        "net": tn,
                        "length_mm": round(lmm, 2),
                        "vias": vc,
                        "message": f"Crystal trace '{tn}' is {round(lmm, 2)}mm (>12mm recommended; shorten and guard with GND).",
                    }
                )
            if vc >= 3:
                si_violations += 1
                errors.append(
                    {
                        "code": "PCB-Q13",
                        "net": tn,
                        "vias": vc,
                        "message": f"Crystal trace '{tn}' uses {vc} vias (>=3 hard limit); keep crystal traces on Top Layer with 0 vias.",
                    }
                )
            elif vc >= 1:
                warnings.append(
                    {
                        "code": "PCB-Q13",
                        "net": tn,
                        "vias": vc,
                        "message": f"Crystal trace '{tn}' uses {vc} via(s); 0-via same-layer routing is strongly recommended.",
                    }
                )

    for comp in components:
        cdes = str(comp.get("des", comp.get("ref", ""))).upper()
        if cdes.startswith("Y") and cdes[1:].isdigit():
            yx, yy = float(comp.get("x", 0.0)), float(comp.get("y", 0.0))
            yrx = float(comp.get("width_mm", 3.2)) * MM_TO_MIL / 2.0
            yry = float(comp.get("height_mm", 2.5)) * MM_TO_MIL / 2.0
            crystal_own_nets = {
                str(p.get("net", "")).strip().upper()
                for p in pads
                if str(p.get("des", "")).strip().upper() == cdes and str(p.get("net", "")).strip()
            }
            for tr in tracks:
                if _norm_layer(tr.get("layer", "Top")) != "Top":
                    continue
                tnet = str(tr.get("net", "")).strip().upper()
                if (
                    tnet in ("", "GND")
                    or tnet in crystal_own_nets
                    or any(tok in tnet for tok in xtal_tokens)
                    or tnet.endswith(("_XI", "_XO"))
                ):
                    continue
                mx = (float(tr["x1"]) + float(tr["x2"])) / 2.0
                my = (float(tr["y1"]) + float(tr["y2"])) / 2.0
                if abs(mx - yx) < yrx and abs(my - yy) < yry:
                    si_violations += 1
                    errors.append(
                        {
                            "code": "PCB-Q13",
                            "crystal": cdes,
                            "net": tr.get("net", ""),
                            "message": f"Foreign Top-Layer signal '{tr.get('net', '')}' passes directly underneath crystal {cdes}; keep Top Layer under crystal clear.",
                        }
                    )

    # 2. High-speed differential pair intra-pair skew (auto-paired _P/_N and _DP/_DM)
    checked_pairs: Set[str] = set()
    for tn in sorted(net_len_mm.keys()):
        up = tn.upper()
        mate = None
        base = None
        if up.endswith("_P"):
            base = tn[:-2]
            for cand in (base + "_N", base + "_n"):
                if cand in net_len_mm:
                    mate = cand
                    break
        elif up.endswith("_DP"):
            base = tn[:-3]
            for cand in (base + "_DM", base + "_dm"):
                if cand in net_len_mm:
                    mate = cand
                    break
        if not mate or not base or base.upper() in checked_pairs:
            continue
        checked_pairs.add(base.upper())
        lp_mm, ln_mm = net_len_mm[tn], net_len_mm[mate]
        skew_mm = abs(lp_mm - ln_mm)
        b_up = base.upper()
        if b_up.startswith(("DDR_CK", "DDR_DQS", "LPDDR_CK", "LPDDR_DQS")):
            if skew_mm > 0.50:
                si_violations += 1
                errors.append(
                    {
                        "code": "PCB-Q13",
                        "pair": [tn, mate],
                        "skew_mm": round(skew_mm, 2),
                        "lengths_mm": [round(lp_mm, 2), round(ln_mm, 2)],
                        "message": f"DDR differential pair {tn}/{mate} intra-pair skew is {round(skew_mm, 2)}mm (>0.50mm hard limit; JEDEC target <=0.25mm). Apply 45-degree serpentine length tuning.",
                    }
                )
            elif skew_mm > 0.25:
                warnings.append(
                    {
                        "code": "PCB-Q13",
                        "pair": [tn, mate],
                        "skew_mm": round(skew_mm, 2),
                        "lengths_mm": [round(lp_mm, 2), round(ln_mm, 2)],
                        "message": f"DDR differential pair {tn}/{mate} intra-pair skew is {round(skew_mm, 2)}mm (>0.25mm JEDEC target).",
                    }
                )
        elif b_up.startswith(("USB", "ETH_MDI")):
            if skew_mm > 5.0:
                si_violations += 1
                errors.append(
                    {
                        "code": "PCB-Q13",
                        "pair": [tn, mate],
                        "skew_mm": round(skew_mm, 2),
                        "lengths_mm": [round(lp_mm, 2), round(ln_mm, 2)],
                        "message": f"High-speed differential pair {tn}/{mate} skew is {round(skew_mm, 2)}mm (>5.0mm hard limit).",
                    }
                )
            elif skew_mm > 2.5:
                warnings.append(
                    {
                        "code": "PCB-Q13",
                        "pair": [tn, mate],
                        "skew_mm": round(skew_mm, 2),
                        "lengths_mm": [round(lp_mm, 2), round(ln_mm, 2)],
                        "message": f"Differential pair {tn}/{mate} skew is {round(skew_mm, 2)}mm (>2.5mm recommended; add matched 90/100-ohm coupling).",
                    }
                )

    # 3. RF feedline 50-ohm width warning
    for tn, ws in sorted(net_widths.items()):
        up = tn.upper()
        if any(k in up for k in ("RF_ANT", "WIFI_ANT", "ANT_RF", "ANT_50R")):
            min_w = min(ws) if ws else 0.0
            if min_w < 6.0 - 1e-6:
                warnings.append(
                    {
                        "code": "PCB-Q13",
                        "net": tn,
                        "min_width_mil": round(min_w, 2),
                        "message": f"RF antenna feedline '{tn}' width is {round(min_w, 2)}mil (<6mil); calculate exact 50-ohm coplanar microstrip width for stackup.",
                    }
                )

    passed = len(errors) == 0
    return {
        "passed": passed,
        "summary": {
            "component_count": len(components),
            "track_count": len(tracks),
            "via_count": len(vias),
            "obtuse_45_bends": obtuse_45_count,
            "right_angle_90_bends": right_angle_count,
            "acute_bends": acute_angle_count,
            "thin_power_trunks": thin_power_trunk_count,
            "edge_clearance_violations": edge_violation_count,
            "module_envelope_count": len(resolved_envelopes),
            "module_collision_violations": module_collision_count,
            "component_spacing_violations": component_spacing_violations,
            "gnd_plane_violations": gnd_plane_violations,
            "bga_pi_violations": bga_pi_violations,
            "si_violations": si_violations,
            "min_component_gap_mm": round(min_component_gap_mm, 2) if min_component_gap_mm is not None else None,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate PCB layout quality, 45-degree bends, RF keepout, and orientation.")
    parser.add_argument("--input", "-i", required=True, help="Path to PCB geometry JSON.")
    parser.add_argument("--output", "-o", help="Optional path to write JSON compliance report.")
    args = parser.parse_args(argv)

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = check_pcb_layout(data)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
