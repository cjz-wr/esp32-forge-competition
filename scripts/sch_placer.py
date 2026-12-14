#!/usr/bin/env python3
"""Deterministic Schematic Component Placer & Visual-Refinement Helper for ESP32-Forge.

Designed specifically so even lightweight / weak AI models achieve clean, textbook-grade
schematic placement with ONE command (zero coordinate guesswork!):

  # 1-shot automatic placement cleanup using real symbol pin extents from pins.json:
  python scripts/sch_placer.py auto --blueprint hardware/sch_blueprint.json --pins hardware/pins.json --out hardware/sch_blueprint.json

  # Targeted visual-review micro-adjustments (all 10-mil grid snapped):
  python scripts/sch_placer.py align      --blueprint sch_blueprint.json --refs R4,LED1 --axis y --out sch_blueprint.json
  python scripts/sch_placer.py distribute --blueprint sch_blueprint.json --refs LED3,LED4,LED5,LED6,LED7,LED8,LED9,LED10 --axis y --step 100 --out sch_blueprint.json
  python scripts/sch_placer.py score      --blueprint sch_blueprint.json --pins pins.json

After updating sch_blueprint.json, re-run `sch_builder.py place` + `wire --no-zones` + `audit-live --kind sch`
(or for small local shifts on an already-wired schematic, use `sch_builder.py move-group`).
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

GRID = 10.0


def _snap(val: float, grid: float = GRID) -> float:
    return round(round(float(val) / grid) * grid, 1)


def _sheet_usable_bounds(sheet_size: str) -> Tuple[float, float, float, float]:
    if str(sheet_size).upper() == "A3":
        return (90.0, 230.0, 1580.0, 1080.0)
    return (80.0, 220.0, 1100.0, 770.0)


def _title_block_rect(sheet_size: str) -> Tuple[float, float, float, float]:
    if str(sheet_size).upper() == "A3":
        return (1135.0, 20.0, 1635.0, 205.0)
    return (655.0, 20.0, 1150.0, 200.0)


def _build_symbol_extents(
    bp: Dict[str, Any], pins_data: Optional[Dict[str, Any]]
) -> Dict[str, Tuple[float, float, float, float]]:
    """Return per-ref relative body half-extents (left, bottom, right, top) around component (x, y).
    Uses exact live pins from pins.json when available, with generous text/label breathing margin."""
    pins_by_ref: Dict[str, Dict[str, Any]] = {}
    for c in (pins_data or {}).get("components", []):
        ref = str(c.get("ref", "")).strip()
        if ref:
            pins_by_ref[ref] = c

    # Collect per-(ref, pin) signal NetLabel lengths so 2-pin passives carrying long horizontal NetLabels
    # (e.g. L1: BUCK3V3_LX, R30: BUCK3V3_FB, R20: I2C_SDA) also reserve enough side margin inside their zone box!
    pwr_flag_nets = {"GND", "AGND", "PGND", "DGND", "3V3", "+3V3", "3.3V", "5V", "+5V", "VBUS", "VBUS_5V", "VCC", "VDD", "VSYS", "VBAT", "VBAT_SW", "+VBAT"}
    pin_sig_len: Dict[Tuple[str, str], int] = {}
    for nl in (bp.get("net_labels") or []):
        if isinstance(nl, dict):
            nname = str(nl.get("net") or "").strip()
            r_nl = str(nl.get("ref") or "").strip()
            p_nl = str(nl.get("pin") or "").strip()
            if nname and nname.upper() not in pwr_flag_nets and r_nl and p_nl:
                pin_sig_len[(r_nl, p_nl)] = max(pin_sig_len.get((r_nl, p_nl), 0), len(nname))
    for conn in (bp.get("connections") or []) + (bp.get("cross_labels") or []):
        if isinstance(conn, dict):
            nname = str(conn.get("net") or "").strip()
            if not nname or nname.upper() in pwr_flag_nets:
                continue
            for ep in (conn.get("pins") or []):
                if isinstance(ep, (list, tuple)) and len(ep) >= 2:
                    r_ep, p_ep = str(ep[0]).strip(), str(ep[1]).strip()
                    pin_sig_len[(r_ep, p_ep)] = max(pin_sig_len.get((r_ep, p_ep), 0), len(nname))
    for nname, plist in (bp.get("nets") or {}).items():
        nn = str(nname or "").strip()
        if not nn or nn.upper() in pwr_flag_nets or not isinstance(plist, list):
            continue
        for ep in plist:
            if isinstance(ep, (list, tuple)) and len(ep) >= 2:
                r_ep, p_ep = str(ep[0]).strip(), str(ep[1]).strip()
                pin_sig_len[(r_ep, p_ep)] = max(pin_sig_len.get((r_ep, p_ep), 0), len(nn))

    extents: Dict[str, Tuple[float, float, float, float]] = {}
    for comp in bp.get("components", []):
        ref = str(comp.get("ref", "")).strip()
        if not ref:
            continue
        pinfo = pins_by_ref.get(ref)
        if pinfo and pinfo.get("pins"):
            ox = float(pinfo.get("x", comp.get("x", 0.0)))
            oy = float(pinfo.get("y", comp.get("y", 0.0)))
            dxs = [float(p["x"]) - ox for p in pinfo["pins"]]
            dys = [float(p["y"]) - oy for p in pinfo["pins"]]
            # Add symbol body + designator/value text + horizontal stub/NetLabel breathing padding around pins.
            # Tall RF modules / large ICs (>=24 pins, e.g. ESP32-S3-WROOM-1) have an antenna/body box
            # extending ~70-85 mil ABOVE their highest pin — reserve 95 mil top headroom so they never
            # punch through the blue zone title bar or A3 top frame!
            pins = pinfo["pins"]
            is_multi = len(pins) >= 3
            has_left_pins = any((float(p["x"]) - ox) < -1.0 or int(p.get("rot", -1)) == 180 for p in pins)
            has_right_pins = any((float(p["x"]) - ox) > 1.0 or int(p.get("rot", -1)) == 0 for p in pins)
            has_bot_pins = any((float(p["y"]) - oy) < -1.0 or int(p.get("rot", -1)) == 270 for p in pins)
            left_pad = 36.0 if (is_multi and has_left_pins) else 18.0
            right_pad = 36.0 if (is_multi and has_right_pins) else 18.0
            # Expand side pad to cover actual long horizontal signal NetLabels attached to left/right pins
            max_left_lbl = max(
                (pin_sig_len.get((ref, str(p.get("num", ""))), 0)
                 for p in pins if (float(p["x"]) - ox) < -1.0 or int(p.get("rot", -1)) == 180),
                default=0,
            )
            max_right_lbl = max(
                (pin_sig_len.get((ref, str(p.get("num", ""))), 0)
                 for p in pins if (float(p["x"]) - ox) > 1.0 or int(p.get("rot", -1)) == 0),
                default=0,
            )
            if max_left_lbl >= 4:
                left_pad = max(left_pad, min(64.0, 20.0 + max_left_lbl * 4.2))
            if max_right_lbl >= 4:
                right_pad = max(right_pad, min(64.0, 20.0 + max_right_lbl * 4.2))
            bot_pad = 30.0 if (is_multi and has_bot_pins) else 22.0
            top_pad = 95.0 if len(pins) >= 24 else 32.0
            left = max(25.0, -min(dxs) + left_pad)
            right = max(25.0, max(dxs) + right_pad)
            bottom = max(25.0, -min(dys) + bot_pad)
            top = max(25.0, max(dys) + top_pad)
            extents[ref] = (round(left, 1), round(bottom, 1), round(right, 1), round(top, 1))
        else:
            ref_u = ref.upper()
            if ref_u.startswith(("U", "J", "USB", "CN")):
                extents[ref] = (65.0, 65.0, 65.0, 65.0)
            else:
                extents[ref] = (35.0, 30.0, 35.0, 30.0)
    return extents


def _comp_bbox(comp: Dict[str, Any], ext: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
    cx, cy = float(comp.get("x", 0.0)), float(comp.get("y", 0.0))
    return (cx - ext[0], cy - ext[1], cx + ext[2], cy + ext[3])


def _rects_gap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> Tuple[float, float]:
    """Return (dx_gap, dy_gap): negative means overlap along that axis."""
    dx = max(b[0] - a[2], a[0] - b[2])
    dy = max(b[1] - a[3], a[1] - b[3])
    return dx, dy


def _clamp_to_sheet(
    comp: Dict[str, Any],
    ext: Tuple[float, float, float, float],
    sheet_size: str,
) -> None:
    xmin, ymin, xmax, ymax = _sheet_usable_bounds(sheet_size)
    tb = _title_block_rect(sheet_size)
    ref_u = str(comp.get("ref", "")).upper()
    # Multi-pin ICs / connectors need extra left stub room so left NetLabels / flags NEVER approach x = 0
    extra_left = 40.0 if (ref_u.startswith(("U", "J", "USB", "CN")) or ext[0] >= 55.0) else 0.0
    cx = max(xmin + ext[0] + extra_left, min(xmax - ext[2], float(comp["x"])))
    cy = max(ymin + ext[1], min(ymax - ext[3], float(comp["y"])))
    # Keep strictly clear of bottom-right title block
    if (cx + ext[2] > tb[0]) and (cy - ext[1] < tb[3]):
        cy = max(cy, tb[3] + ext[1] + 20.0)
    comp["x"] = _snap(cx)
    comp["y"] = _snap(cy)


def score_sch_placement(
    bp: Dict[str, Any],
    pins_data: Optional[Dict[str, Any]] = None,
    *,
    min_gap_x: float = 40.0,
    min_gap_y: float = 45.0,
) -> Dict[str, Any]:
    """Evaluate schematic placement quality: real symbol crowding, off-grid parts, title-block intrusion & wire HPWL."""
    sheet_size = str(bp.get("sheet_size", "A3" if len(bp.get("components", [])) >= 10 else "A4")).upper()
    extents = _build_symbol_extents(bp, pins_data)
    comps = bp.get("components", [])
    comp_map = {str(c.get("ref", "")): c for c in comps}
    tb = _title_block_rect(sheet_size)
    usable = _sheet_usable_bounds(sheet_size)

    crowded_pairs: List[Dict[str, Any]] = []
    off_grid: List[str] = []
    out_of_bounds: List[str] = []

    for c in comps:
        ref = str(c.get("ref", ""))
        cx, cy = float(c.get("x", 0.0)), float(c.get("y", 0.0))
        if abs(cx - _snap(cx)) > 0.1 or abs(cy - _snap(cy)) > 0.1:
            off_grid.append(ref)
        bb = _comp_bbox(c, extents.get(ref, (35.0, 30.0, 35.0, 30.0)))
        if bb[0] < usable[0] - 20 or bb[2] > usable[2] + 20 or bb[1] < usable[1] - 20 or bb[3] > usable[3] + 20:
            out_of_bounds.append(ref)
        elif bb[2] > tb[0] and bb[1] < tb[3]:
            out_of_bounds.append(ref)

    for i in range(len(comps)):
        r1 = str(comps[i].get("ref", ""))
        b1 = _comp_bbox(comps[i], extents.get(r1, (35.0, 30.0, 35.0, 30.0)))
        for j in range(i + 1, len(comps)):
            r2 = str(comps[j].get("ref", ""))
            b2 = _comp_bbox(comps[j], extents.get(r2, (35.0, 30.0, 35.0, 30.0)))
            gx, gy = _rects_gap(b1, b2)
            if gx < min_gap_x and gy < min_gap_y:
                crowded_pairs.append({"pair": [r1, r2], "gap_x": round(gx, 1), "gap_y": round(gy, 1)})

    # Compute local wire Manhattan HPWL and misaligned 2-pin direct pairs
    hpwl = 0.0
    bent_direct_pairs = 0
    for w in bp.get("wires", []):
        pts = []
        for ref, _ in w.get("pins", []):
            c = comp_map.get(str(ref))
            if c:
                pts.append((float(c["x"]), float(c["y"])))
        if len(pts) >= 2:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            hpwl += (max(xs) - min(xs)) + (max(ys) - min(ys))
            if len(pts) == 2 and abs(pts[0][0] - pts[1][0]) > 5.0 and abs(pts[0][1] - pts[1][1]) > 5.0:
                bent_direct_pairs += 1

    multi_rec = len(comps) > 48
    return {
        "sheet_size": sheet_size,
        "component_count": len(comps),
        "crowded_pair_count": len(crowded_pairs),
        "crowded_pairs": crowded_pairs[:20],
        "off_grid": off_grid,
        "out_of_bounds": out_of_bounds,
        "bent_direct_pairs": bent_direct_pairs,
        "wire_hpwl_units": round(hpwl, 1),
        "multi_sheet_recommended": multi_rec,
        "recommended_pages": max(1, math.ceil(len(comps) / 45)),
        "clean": len(crowded_pairs) == 0 and len(off_grid) == 0 and len(out_of_bounds) == 0 and not multi_rec,
    }


def align_sch_components(
    bp: Dict[str, Any],
    refs: List[str],
    *,
    axis: str = "y",
    anchor: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Align specified schematic components horizontally (axis='y', same Y) or vertically (axis='x', same X)."""
    out = copy.deepcopy(bp)
    wanted = {r.strip().upper() for r in refs if r.strip()}
    targets = [c for c in out.get("components", []) if str(c.get("ref", "")).strip().upper() in wanted]
    if len(targets) < 2:
        return out, {"ok": False, "error": "Need at least 2 matching components to align", "matched": [c.get("ref") for c in targets]}

    key = "y" if axis.lower() == "y" else "x"
    anchor_u = (anchor or "").strip().upper()
    ref_comp = next((c for c in targets if str(c.get("ref", "")).strip().upper() == anchor_u), targets[0])
    target_val = _snap(float(ref_comp[key]))
    moved = []
    for c in targets:
        if abs(float(c[key]) - target_val) > 0.1:
            c[key] = target_val
            moved.append(str(c["ref"]))
        c["x"] = _snap(float(c["x"]))
        c["y"] = _snap(float(c["y"]))
    return out, {"ok": True, "axis": key, "aligned_value": target_val, "moved_refs": moved}


def distribute_sch_components(
    bp: Dict[str, Any],
    refs: List[str],
    *,
    axis: str = "y",
    step: float = 100.0,
    align_other_axis: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Evenly space a list of schematic components along X (left->right) or Y (top->down) with fixed step."""
    out = copy.deepcopy(bp)
    order_u = [r.strip().upper() for r in refs if r.strip()]
    by_ref = {str(c.get("ref", "")).strip().upper(): c for c in out.get("components", [])}
    targets = [by_ref[r] for r in order_u if r in by_ref]
    if len(targets) < 2:
        return out, {"ok": False, "error": "Need at least 2 matching components to distribute"}

    step_s = max(20.0, _snap(abs(step)))
    x0 = _snap(float(targets[0]["x"]))
    y0 = _snap(float(targets[0]["y"]))
    moved = []
    for idx, c in enumerate(targets):
        nx = _snap(x0 + idx * step_s) if axis.lower() == "x" else (x0 if align_other_axis else _snap(float(c["x"])))
        ny = _snap(y0 - idx * step_s) if axis.lower() == "y" else (y0 if align_other_axis else _snap(float(c["y"])))
        if abs(float(c["x"]) - nx) > 0.1 or abs(float(c["y"]) - ny) > 0.1:
            moved.append(str(c["ref"]))
        c["x"], c["y"] = nx, ny
    return out, {"ok": True, "axis": axis.lower(), "step": step_s, "count": len(targets), "moved_refs": moved}


def _pack_zone_shelves(zones, extents, gx, gy):
    """Fit complete functional groups (1..10 zones) into compact A3 shelves with wire-stub & inter-zone corridors."""
    refs = [str(r) for z in zones for r in z.get("refs", [])]
    if not 1 <= len(zones) <= 10 or sorted(refs) != sorted(extents):
        return None
    up = lambda n: int(math.ceil(n / 10)) * 10
    dims = {r: tuple(map(up, extents[r])) for r in refs}

    def group(zone, box_h, pad_x, top_m, bot_m):
        avail_h = box_h - top_m - bot_m
        if avail_h <= 0:
            return None
        columns = []
        for ref in sorted(map(str, zone["refs"]), key=lambda r: -sum(dims[r][1::2])):
            left, bottom, right, top = dims[ref]
            if top + bottom > avail_h:
                return None
            for col in columns:
                if col[1] + top + bottom <= avail_h:
                    break
            else:
                col = [0, 0, []]
                columns.append(col)
            col[2].append((ref, left, col[1] + top))
            col[1] += top + bottom + up(gy)
            col[0] = max(col[0], left + right)
        x, coords = pad_x, {}
        for width, _, items in columns:
            for ref, left, dy in items:
                coords[ref] = (x + left, top_m + dy)
            x += width + up(gx)
        return (x - up(gx) + pad_x) if columns else (2 * pad_x), coords

    # Try wire-safe comfortable corridors first (40 mil inner stub margin, 30 mil inter-zone corridor),
    # then gracefully fall back to tighter 30/20 mil corridors on unusually dense sheets.
    tiers = [
        (40, 30, 30, 65, 30),
        (30, 20, 20, 55, 20),
    ]

    if len(zones) == 1:
        # Compact single-zone shelf packing (eliminates sprawling A3 voids on single-group pages like 33-part Power!)
        z0 = zones[0]
        for pad_x, _zgx, _zgy, top_m, bot_m in tiers:
            best = None
            for h in range(360, 841, 20):
                placement = group(z0, h, pad_x, top_m, bot_m)
                if not placement:
                    continue
                box_w, coords = placement
                if box_w <= 1490:
                    used_h = max((dy + dims[r][1] for r, (_, dy) in coords.items()), default=h) + bot_m
                    box_h = min(h, up(used_h))
                    # Minimize bounding area while favoring a pleasing ~1.6:1 landscape ratio
                    area = box_w * box_h
                    aspect_pen = abs((box_w / max(1.0, box_h)) - 1.65) * 80000.0
                    score = (area + aspect_pen, box_w)
                    points = {r: (90 + dx, 1080 - dy) for r, (dx, dy) in coords.items()}
                    boxes = [(90, 1080, box_w, box_h)]
                    if not best or score < best[0]:
                        best = score, points, boxes
            if best:
                return best
        return None

    for pad_x, zgap_x, zgap_y, top_m, bot_m in tiers:
        best = None
        for h in range(300, 561, 10):
            row1_h = h - zgap_y
            row2_h = 850 - h
            if row1_h < 220 or row2_h < 220:
                continue
            for cut in range(1, len(zones)):
                points, boxes, widths = {}, [], []
                for row, y, row_box_h in ((zones[:cut], 1080, row1_h), (zones[cut:], 1080 - h, row2_h)):
                    x = 90
                    for zone in row:
                        placement = group(zone, row_box_h, pad_x, top_m, bot_m)
                        if not placement:
                            break
                        box_w, coords = placement
                        boxes.append((x, y, box_w, row_box_h))
                        points.update({r: (x + dx, y - dy) for r, (dx, dy) in coords.items()})
                        x += box_w + zgap_x
                    widths.append(max(0, (x - zgap_x) - 90))
                score = max(widths), abs(h - 425)
                if len(boxes) == len(zones) and max(widths) <= 1490 and (not best or score < best[0]):
                    best = score, points, boxes
        if best:
            return best
    return None


def auto_place_schematic(
    bp: Dict[str, Any],
    pins_data: Optional[Dict[str, Any]] = None,
    *,
    min_gap_x: float = 40.0,
    min_gap_y: float = 45.0,
    max_iters: int = 40,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """One-shot deterministic schematic placement optimizer for weak models:
    1. Snap all parts to 10-mil grid & auto-upgrade to A3 if >= 10 components.
    2. Straighten directly wired 2-pin local pairs (e.g. R+LED, R+IC pin) onto exact pin-aligned lines when close.
    3. Iteratively push apart any crowded/overlapping real symbol bounding boxes so zero labels/values collide.
    4. Clamp cleanly inside usable red sheet frame and clear of bottom-right title block.
    """
    out = copy.deepcopy(bp)
    comps = out.get("components", [])
    if len(comps) >= 10:
        out["sheet_size"] = "A3"
    sheet_size = str(out.get("sheet_size", "A3" if len(comps) >= 10 else "A4")).upper()
    extents = _build_symbol_extents(out, pins_data)

    before = score_sch_placement(out, pins_data, min_gap_x=min_gap_x, min_gap_y=min_gap_y)
    orig_pos = {str(c.get("ref", "")): (float(c.get("x", 0.0)), float(c.get("y", 0.0))) for c in comps}

    # 1. Grid snap first
    for c in comps:
        c["x"] = _snap(float(c.get("x", 0.0)))
        c["y"] = _snap(float(c.get("y", 0.0)))

    # 2. Straighten small 2-pin passives/LEDs directly wired to another component when nearly aligned (<= 40 units)
    comp_by_ref = {str(c.get("ref", "")): c for c in comps}
    pins_by_ref: Dict[str, Dict[str, Tuple[float, float]]] = {}
    for pc in (pins_data or {}).get("components", []):
        r = str(pc.get("ref", ""))
        ox, oy = float(pc.get("x", 0.0)), float(pc.get("y", 0.0))
        pmap: Dict[str, Tuple[float, float]] = {}
        for p in pc.get("pins", []):
            dx, dy = float(p["x"]) - ox, float(p["y"]) - oy
            if p.get("num"):
                pmap[str(p["num"]).upper()] = (dx, dy)
            if p.get("name"):
                pmap[str(p["name"]).upper()] = (dx, dy)
        pins_by_ref[r] = pmap

    aligned_pairs: List[List[str]] = []
    for w in out.get("wires", []):
        wpins = w.get("pins", [])
        if len(wpins) != 2:
            continue
        (r1, p1), (r2, p2) = (str(wpins[0][0]), str(wpins[0][1]).upper()), (str(wpins[1][0]), str(wpins[1][1]).upper())
        c1, c2 = comp_by_ref.get(r1), comp_by_ref.get(r2)
        if not c1 or not c2 or r1 == r2:
            continue
        # Move the smaller passive/LED toward the larger IC/connector anchor
        r1_heavy = r1.upper().startswith(("U", "J", "USB", "SW", "Q"))
        r2_heavy = r2.upper().startswith(("U", "J", "USB", "SW", "Q"))
        if r2_heavy and not r1_heavy:
            r1, p1, c1, r2, p2, c2 = r2, p2, c2, r1, p1, c1
        off1 = pins_by_ref.get(r1, {}).get(p1, (0.0, 0.0))
        off2 = pins_by_ref.get(r2, {}).get(p2, (0.0, 0.0))
        p1x, p1y = float(c1["x"]) + off1[0], float(c1["y"]) + off1[1]
        p2x, p2y = float(c2["x"]) + off2[0], float(c2["y"]) + off2[1]
        dx_abs, dy_abs = abs(p1x - p2x), abs(p1y - p2y)
        if dx_abs >= dy_abs and 0.1 < dy_abs <= 40.0:
            c2["y"] = _snap(p1y - off2[1])
            aligned_pairs.append([r1, r2])
        elif dy_abs > dx_abs and 0.1 < dx_abs <= 40.0:
            c2["x"] = _snap(p1x - off2[0])
            aligned_pairs.append([r1, r2])

    # Map each component to its functional zone bounds (if present) so separation keeps parts inside their zone!
    comp_zone_bounds: Dict[str, Tuple[float, float, float, float]] = {}
    for z in out.get("zones", []):
        if not all(k in z for k in ("x", "y", "w", "h")):
            continue
        zx0, zy1 = float(z["x"]), float(z["y"])
        zx1, zy0 = zx0 + float(z["w"]), zy1 - float(z["h"])
        z_refs = {str(r).upper() for r in (z.get("refs") or [])}
        for c in comps:
            r = str(c.get("ref", ""))
            cx, cy = float(c.get("x", 0.0)), float(c.get("y", 0.0))
            if (z_refs and r.upper() in z_refs) or (not z_refs and zx0 - 10 <= cx <= zx1 + 10 and zy0 - 10 <= cy <= zy1 + 10):
                comp_zone_bounds[r] = (zx0 + 25.0, zy0 + 25.0, zx1 - 25.0, zy1 - 55.0)

    def _clamp_comp(c: Dict[str, Any], ext: Tuple[float, float, float, float]) -> None:
        _clamp_to_sheet(c, ext, sheet_size)
        zb = comp_zone_bounds.get(str(c.get("ref", "")))
        if zb:
            zx0, zy0, zx1, zy1 = zb
            if zx1 - zx0 > ext[0] + ext[2] + 20.0:
                c["x"] = _snap(max(zx0 + ext[0], min(zx1 - ext[2], float(c["x"]))))
            if zy1 - zy0 > ext[1] + ext[3] + 20.0:
                c["y"] = _snap(max(zy0 + ext[1], min(zy1 - ext[3], float(c["y"]))))

    # 3. Deterministic force-free collision & crowding resolution with adaptive large-symbol corridors
    def _run_separation_pass(use_zone_bounds: bool) -> None:
        for _ in range(max_iters):
            any_push = False
            for i in range(len(comps)):
                c1 = comps[i]
                r1 = str(c1.get("ref", ""))
                e1 = extents.get(r1, (35.0, 30.0, 35.0, 30.0))
                b1 = _comp_bbox(c1, e1)
                for j in range(i + 1, len(comps)):
                    c2 = comps[j]
                    r2 = str(c2.get("ref", ""))
                    e2 = extents.get(r2, (35.0, 30.0, 35.0, 30.0))
                    b2 = _comp_bbox(c2, e2)
                    r1_heavy = r1.upper().startswith(("U", "J", "USB")) or (e1[0] + e1[2] > 100.0)
                    r2_heavy = r2.upper().startswith(("U", "J", "USB")) or (e2[0] + e2[2] > 100.0)
                    # Large IC/connector pairs get wider wiring corridors (>= 150x70 mil) automatically so W5500/MagJack labels never touch!
                    eff_gx = max(min_gap_x, 150.0) if (r1_heavy and r2_heavy) else (max(min_gap_x, 75.0) if (r1_heavy or r2_heavy) else min_gap_x)
                    eff_gy = max(min_gap_y, 70.0) if (r1_heavy and r2_heavy) else min_gap_y
                    gx, gy = _rects_gap(b1, b2)
                    if gx < eff_gx and gy < eff_gy:
                        need_x = eff_gx - gx
                        need_y = eff_gy - gy
                        w1 = 0.25 if (r1_heavy and not r2_heavy) else (0.75 if (r2_heavy and not r1_heavy) else 0.5)
                        w2 = 1.0 - w1
                        if need_x <= need_y:
                            sgn = -1.0 if float(c1["x"]) <= float(c2["x"]) else 1.0
                            c1["x"] = _snap(float(c1["x"]) + sgn * max(GRID, math.ceil(need_x * w1 / GRID) * GRID))
                            c2["x"] = _snap(float(c2["x"]) - sgn * max(GRID, math.ceil(need_x * w2 / GRID) * GRID))
                        else:
                            sgn = -1.0 if float(c1["y"]) <= float(c2["y"]) else 1.0
                            c1["y"] = _snap(float(c1["y"]) + sgn * max(GRID, math.ceil(need_y * w1 / GRID) * GRID))
                            c2["y"] = _snap(float(c2["y"]) - sgn * max(GRID, math.ceil(need_y * w2 / GRID) * GRID))
                        if use_zone_bounds:
                            _clamp_comp(c1, e1)
                            _clamp_comp(c2, e2)
                        else:
                            _clamp_to_sheet(c1, e1, sheet_size)
                            _clamp_to_sheet(c2, e2, sheet_size)
                        b1 = _comp_bbox(c1, e1)
                        any_push = True
            if not any_push:
                break

    _run_separation_pass(use_zone_bounds=True)

    # 4. Final clamp; if tiny pre-drawn zone boxes trapped a large IC (e.g. ESP32-S3 overlapping R5/SW1),
    # automatically relax zone-box clamping (draw-zones auto-fits boxes AFTER wiring anyway!) so ZERO overlaps remain!
    mid_score = score_sch_placement(out, pins_data, min_gap_x=min_gap_x, min_gap_y=min_gap_y)
    if mid_score["crowded_pair_count"] > 0 and comp_zone_bounds:
        _run_separation_pass(use_zone_bounds=False)
        for c in comps:
            r = str(c.get("ref", ""))
            _clamp_to_sheet(c, extents.get(r, (35.0, 30.0, 35.0, 30.0)), sheet_size)
    else:
        for c in comps:
            r = str(c.get("ref", ""))
            _clamp_comp(c, extents.get(r, (35.0, 30.0, 35.0, 30.0)))

    # 5. Zone-Group Separation Pass (v1.8.7): prevent components from one functional zone drifting into
    # an adjacent zone's bounding box (which previously forced draw-zones to slice blue borders across parts!).
    zones_list = out.get("zones") or []
    zone_group_shifts: List[Dict[str, Any]] = []
    if len(zones_list) >= 2:
        usable_lim = _sheet_usable_bounds(sheet_size)
        tb_lim = _title_block_rect(sheet_size)
        z_members: List[List[Dict[str, Any]]] = []
        assigned_z: Set[str] = set()
        for z in zones_list:
            z_refs = {str(r).strip().upper() for r in (z.get("refs") or []) if str(r).strip()}
            mem: List[Dict[str, Any]] = []
            if z_refs:
                for c in comps:
                    ru = str(c.get("ref", "")).strip().upper()
                    if ru in z_refs and ru not in assigned_z:
                        mem.append(c)
                        assigned_z.add(ru)
            elif all(k in z and z[k] is not None for k in ("x", "y", "w", "h")):
                zx0, zy1 = float(z["x"]), float(z["y"])
                zx1, zy0 = zx0 + float(z["w"]), zy1 - float(z["h"])
                for c in comps:
                    ru = str(c.get("ref", "")).strip().upper()
                    if ru in assigned_z:
                        continue
                    cx, cy = float(c.get("x", 0.0)), float(c.get("y", 0.0))
                    if zx0 - 20.0 <= cx <= zx1 + 20.0 and zy0 - 20.0 <= cy <= zy1 + 20.0:
                        mem.append(c)
                        assigned_z.add(ru)
            z_members.append(mem)

        def _group_bbox(mem: List[Dict[str, Any]]) -> Optional[Tuple[float, float, float, float]]:
            if not mem:
                return None
            xs0, ys0, xs1, ys1 = [], [], [], []
            for c in mem:
                r = str(c.get("ref", ""))
                ext = extents.get(r, (35.0, 30.0, 35.0, 30.0))
                b = _comp_bbox(c, ext)
                # Include realistic room for horizontal stubs (30), GND flag below (35), and Power flag + title banner above (65)
                xs0.append(b[0] - 35.0)
                ys0.append(b[1] - 35.0)
                xs1.append(b[2] + 35.0)
                ys1.append(b[3] + 65.0)
            return (min(xs0), min(ys0), max(xs1), max(ys1))

        def _shift_group(mem: List[Dict[str, Any]], dx_g: float, dy_g: float) -> Tuple[float, float]:
            if not mem or (abs(dx_g) < 0.1 and abs(dy_g) < 0.1):
                return (0.0, 0.0)
            # Clamp whole-group shift so NO member exits sheet frame or enters bottom-right title block
            dx_lo, dx_hi = -1e9, 1e9
            dy_lo, dy_hi = -1e9, 1e9
            for c in mem:
                r = str(c.get("ref", ""))
                ext = extents.get(r, (35.0, 30.0, 35.0, 30.0))
                cx, cy = float(c["x"]), float(c["y"])
                extra_l = 40.0 if (r.upper().startswith(("U", "J", "USB", "CN")) or ext[0] >= 55.0) else 0.0
                dx_lo = max(dx_lo, (usable_lim[0] + ext[0] + extra_l) - cx)
                dx_hi = min(dx_hi, (usable_lim[2] - ext[2]) - cx)
                dy_lo = max(dy_lo, (usable_lim[1] + ext[1]) - cy)
                dy_hi = min(dy_hi, (usable_lim[3] - ext[3]) - cy)
            eff_dx = _snap(max(dx_lo, min(dx_hi, dx_g)))
            eff_dy = _snap(max(dy_lo, min(dy_hi, dy_g)))
            # Reject shift if it pushes any member into bottom-right title block
            for c in mem:
                r = str(c.get("ref", ""))
                ext = extents.get(r, (35.0, 30.0, 35.0, 30.0))
                nx_c, ny_c = float(c["x"]) + eff_dx, float(c["y"]) + eff_dy
                if (nx_c + ext[2] > tb_lim[0]) and (ny_c - ext[1] < tb_lim[3]):
                    if eff_dy < 0:
                        eff_dy = 0.0
                    if eff_dx > 0:
                        eff_dx = 0.0
            if abs(eff_dx) >= GRID or abs(eff_dy) >= GRID:
                for c in mem:
                    c["x"] = _snap(float(c["x"]) + eff_dx)
                    c["y"] = _snap(float(c["y"]) + eff_dy)
                return (eff_dx, eff_dy)
            return (0.0, 0.0)

        min_zone_gap = 30.0
        for _ in range(12):
            moved_any_z = False
            for i in range(len(zones_list)):
                ba = _group_bbox(z_members[i])
                if ba is None:
                    continue
                for j in range(i + 1, len(zones_list)):
                    bb = _group_bbox(z_members[j])
                    if bb is None:
                        continue
                    gx_z, gy_z = _rects_gap(ba, bb)
                    if gx_z < min_zone_gap and gy_z < min_zone_gap:
                        need_x = math.ceil((min_zone_gap - gx_z) / GRID) * GRID
                        need_y = math.ceil((min_zone_gap - gy_z) / GRID) * GRID
                        acx, acy = (ba[0] + ba[2]) / 2.0, (ba[1] + ba[3]) / 2.0
                        bcx, bcy = (bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0
                        if need_x <= need_y:
                            sgn = -1.0 if acx <= bcx else 1.0
                            s1 = _shift_group(z_members[i], sgn * _snap(need_x * 0.5), 0.0)
                            s2 = _shift_group(z_members[j], -sgn * _snap(need_x - abs(s1[0])), 0.0)
                            if abs(s1[0]) + abs(s2[0]) < need_x:
                                # One side hit sheet border; push the other side the remainder!
                                rem = need_x - (abs(s1[0]) + abs(s2[0]))
                                _shift_group(z_members[j] if abs(s1[0]) < abs(s2[0]) else z_members[i], (-sgn if abs(s1[0]) < abs(s2[0]) else sgn) * rem, 0.0)
                        else:
                            sgn = -1.0 if acy <= bcy else 1.0
                            s1 = _shift_group(z_members[i], 0.0, sgn * _snap(need_y * 0.5))
                            s2 = _shift_group(z_members[j], 0.0, -sgn * _snap(need_y - abs(s1[1])))
                            if abs(s1[1]) + abs(s2[1]) < need_y:
                                rem = need_y - (abs(s1[1]) + abs(s2[1]))
                                _shift_group(z_members[j] if abs(s1[1]) < abs(s2[1]) else z_members[i], 0.0, (-sgn if abs(s1[1]) < abs(s2[1]) else sgn) * rem)
                        ba_new = _group_bbox(z_members[i])
                        bb_new = _group_bbox(z_members[j])
                        if ba_new != ba or bb_new != bb:
                            moved_any_z = True
                            ba = ba_new or ba
                            zone_group_shifts.append({"pair": [str(zones_list[i].get("title", i)), str(zones_list[j].get("title", j))]})
            if not moved_any_z:
                break

        # Sync updated disjoint zone boxes back into blueprint zones[] (always guarantee >= 20-unit corridor so validate_sch_blueprint never rejects!)
        proposed: List[Optional[List[float]]] = []
        for zi, z in enumerate(zones_list):
            gb = _group_bbox(z_members[zi])
            if gb is not None:
                zx0 = max(usable_lim[0], _snap(gb[0]))
                zy0 = max(usable_lim[1], _snap(gb[1]))
                zx1 = min(usable_lim[2], _snap(gb[2]))
                zy1 = min(usable_lim[3], _snap(gb[3]))
                if zx1 > tb_lim[0] and zy0 < tb_lim[3]:
                    if zy0 >= tb_lim[3] - 40.0:
                        zy0 = _snap(tb_lim[3] + 10.0)
                    else:
                        zx1 = _snap(tb_lim[0] - 10.0)
                if zx1 - zx0 >= 80.0 and zy1 - zy0 >= 80.0:
                    proposed.append([zx0, zy0, zx1, zy1])
                else:
                    proposed.append(None)
            else:
                proposed.append(None)
        # Resolve any residual box-to-box overlap along the shallowest axis so every pair keeps >= 20-unit gap
        for _trim_it in range(6):
            any_trim = False
            for i in range(len(proposed)):
                bi = proposed[i]
                if bi is None:
                    continue
                for j in range(i + 1, len(proposed)):
                    bj = proposed[j]
                    if bj is None:
                        continue
                    ox = min(bi[2], bj[2]) - max(bi[0], bj[0])
                    oy = min(bi[3], bj[3]) - max(bi[1], bj[1])
                    if ox > -20.0 and oy > -20.0:
                        any_trim = True
                        if ox <= oy:
                            # Trim horizontally around midpoint
                            if (bi[0] + bi[2]) <= (bj[0] + bj[2]):
                                mid = _snap((bi[2] + bj[0]) / 2.0)
                                bi[2] = max(bi[0] + 60.0, mid - 10.0)
                                bj[0] = min(bj[2] - 60.0, mid + 10.0)
                            else:
                                mid = _snap((bj[2] + bi[0]) / 2.0)
                                bj[2] = max(bj[0] + 60.0, mid - 10.0)
                                bi[0] = min(bi[2] - 60.0, mid + 10.0)
                        else:
                            # Trim vertically around midpoint
                            if (bi[1] + bi[3]) <= (bj[1] + bj[3]):
                                mid = _snap((bi[3] + bj[1]) / 2.0)
                                bi[3] = max(bi[1] + 60.0, mid - 10.0)
                                bj[1] = min(bj[3] - 60.0, mid + 10.0)
                            else:
                                mid = _snap((bj[3] + bi[1]) / 2.0)
                                bj[3] = max(bj[1] + 60.0, mid - 10.0)
                                bi[1] = min(bi[3] - 60.0, mid + 10.0)
            if not any_trim:
                break
        # Only write synced coordinates if pairwise strictly disjoint; otherwise preserve existing valid zone boxes for draw-zones!
        all_disjoint = True
        for i in range(len(proposed)):
            bi = proposed[i]
            if bi is None:
                continue
            for j in range(i + 1, len(proposed)):
                bj = proposed[j]
                if bj is None:
                    continue
                if min(bi[2], bj[2]) - max(bi[0], bj[0]) > -1.0 and min(bi[3], bj[3]) - max(bi[1], bj[1]) > -1.0:
                    all_disjoint = False
                    break
            if not all_disjoint:
                break
        if all_disjoint:
            for zi, z in enumerate(zones_list):
                pb = proposed[zi]
                if pb is not None and pb[2] - pb[0] >= 60.0 and pb[3] - pb[1] >= 60.0:
                    z["x"], z["y"], z["w"], z["h"] = pb[0], pb[3], round(pb[2] - pb[0], 1), round(pb[3] - pb[1], 1)
                    if not z.get("refs") and z_members[zi]:
                        z["refs"] = [str(c.get("ref", "")) for c in z_members[zi]]

    if pins_data and sheet_size == "A3" and zones_list and all(z.get("refs") for z in zones_list):
        current = score_sch_placement(out, pins_data, min_gap_x=min_gap_x, min_gap_y=min_gap_y)
        xs_cur = [float(c["x"]) for c in comps]
        ys_cur = [float(c["y"]) for c in comps]
        span_area = ((max(xs_cur) - min(xs_cur) + 120.0) * (max(ys_cur) - min(ys_cur) + 120.0)) if comps else 0.0
        comp_area = sum((e[0] + e[2] + min_gap_x) * (e[1] + e[3] + min_gap_y) for e in extents.values())
        is_sparse = len(comps) >= 8 and span_area > max(420000.0, comp_area * 2.15)
        if current["crowded_pairs"] or current["out_of_bounds"] or is_sparse:
            packed = _pack_zone_shelves(zones_list, extents, min_gap_x, min_gap_y)
            if packed:
                _, points, boxes = packed
                p_xs = [pt[0] for pt in points.values()]
                p_ys = [pt[1] for pt in points.values()]
                packed_area = (max(p_xs) - min(p_xs) + 120.0) * (max(p_ys) - min(p_ys) + 120.0) if points else span_area
                # Always accept when fixing overlaps/bounds; when compacting sparse sheets, accept if genuinely tighter!
                if current["crowded_pairs"] or current["out_of_bounds"] or packed_area < span_area * 0.90:
                    for comp in comps:
                        comp["x"], comp["y"] = points[str(comp["ref"])]
                    for zone, box in zip(zones_list, boxes):
                        zone["x"], zone["y"], zone["w"], zone["h"] = box
                    aligned_pairs = []
    moved_refs = [
        str(c.get("ref", ""))
        for c in comps
        if abs(float(c["x"]) - orig_pos[str(c.get("ref", ""))][0]) > 0.1
        or abs(float(c["y"]) - orig_pos[str(c.get("ref", ""))][1]) > 0.1
    ]
    after = score_sch_placement(out, pins_data, min_gap_x=min_gap_x, min_gap_y=min_gap_y)
    return out, {
        "ok": True,
        "sheet_size": sheet_size,
        "moved_count": len(moved_refs),
        "moved_refs": moved_refs,
        "aligned_pairs": aligned_pairs[:20],
        "before_crowded_pairs": before["crowded_pair_count"],
        "after_crowded_pairs": after["crowded_pair_count"],
        "multi_sheet_recommended": after["multi_sheet_recommended"],
        "recommended_pages": after["recommended_pages"],
        "after_score": after,
    }


# Visual-weight map for multi-pin / tall symbols so split-pages gives ESP32 / W5500 / MagJack spacious sheets on try #1!
_HUGE_SYMBOL_LCSCS = {"C2913202", "C2934560", "C5366877", "C701342", "C32843", "C12074", "C54946538", "C49166969", "C54928213"}
_MED_SYMBOL_LCSCS = {"C970942", "C84681", "C165948", "C16581"}


def _comp_visual_weight(comp: Dict[str, Any]) -> int:
    cid = str(comp.get("lcsc") or "").strip().upper()
    if cid in _HUGE_SYMBOL_LCSCS:
        return 8
    if cid in _MED_SYMBOL_LCSCS:
        return 3
    return 1


def split_schematic_pages(
    bp: Dict[str, Any],
    *,
    max_per_page: int = 45,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Automatically split an overcrowded schematic blueprint (> max_per_page components or visual weight) into
    multiple spacious A3 pages grouped by functional zones, converting cross-page wires into
    matching cross-sheet NetLabels (`cross_labels`) so Global Multi-Sheet ERC = 0!"""
    comps = bp.get("components", [])
    total_weight = sum(_comp_visual_weight(c) for c in comps)
    if len(comps) <= max_per_page and total_weight <= max_per_page:
        single = copy.deepcopy(bp)
        single["page_index"] = 1
        return [single], {"ok": True, "split_performed": False, "page_count": 1, "total_components": len(comps)}

    # Group components by their enclosing zone (or explicit zone.refs), preserving zone integrity
    zones = bp.get("zones", [])
    comp_by_ref = {str(c["ref"]): c for c in comps}
    clusters: List[Tuple[str, List[Dict[str, Any]]]] = []
    assigned: set = set()

    for idx, z in enumerate(zones):
        title = str(z.get("title") or f"Section {idx + 1}")
        z_refs = [str(r) for r in (z.get("refs") or []) if str(r) in comp_by_ref]
        z_comps: List[Dict[str, Any]] = []
        if z_refs:
            for r in z_refs:
                if r not in assigned:
                    z_comps.append(comp_by_ref[r])
                    assigned.add(r)
        elif all(k in z for k in ("x", "y", "w", "h")):
            zx0, zy1 = float(z["x"]), float(z["y"])
            zx1, zy0 = zx0 + float(z["w"]), zy1 - float(z["h"])
            for c in comps:
                r = str(c["ref"])
                if r in assigned:
                    continue
                cx, cy = float(c.get("x", 0)), float(c.get("y", 0))
                if zx0 - 20 <= cx <= zx1 + 20 and zy0 - 20 <= cy <= zy1 + 20:
                    z_comps.append(c)
                    assigned.add(r)
        if z_comps:
            clusters.append((title, z_comps))

    leftover = [c for c in comps if str(c["ref"]) not in assigned]
    if leftover:
        clusters.append(("Other Circuits", leftover))

    # Pack clusters into pages respecting max_per_page (sub-splitting any single huge cluster cleanly)
    expanded_clusters: List[Tuple[str, List[Dict[str, Any]]]] = []
    for title, clist in clusters:
        if len(clist) <= max_per_page:
            expanded_clusters.append((title, clist))
        else:
            # Keep existing page boundaries except for a single orphan.
            chunks = [clist[k:k + max_per_page] for k in range(0, len(clist), max_per_page)]
            if max_per_page >= 3 and len(chunks[-1]) == 1:
                chunks[-1].insert(0, chunks[-2].pop())
            for index, chunk in enumerate(chunks, 1):
                expanded_clusters.append((f"{title} ({index})", chunk))

    page_buckets: List[List[Tuple[str, List[Dict[str, Any]]]]] = []
    cur_bucket: List[Tuple[str, List[Dict[str, Any]]]] = []
    cur_cnt = 0
    cur_wt = 0
    for title, clist in expanded_clusters:
        cl_wt = sum(_comp_visual_weight(c) for c in clist)
        # Never pack two huge-IC clusters (e.g. ESP32-S3 + W5500/MagJack) tightly if combined visual weight exceeds max_per_page!
        if cur_bucket and (cur_cnt + len(clist) > max_per_page or cur_wt + cl_wt > max_per_page):
            page_buckets.append(cur_bucket)
            cur_bucket = []
            cur_cnt = 0
            cur_wt = 0
        cur_bucket.append((title, clist))
        cur_cnt += len(clist)
        cur_wt += cl_wt
    if cur_bucket:
        page_buckets.append(cur_bucket)

    # Map every ref -> page_index (1-based)
    ref_to_page: Dict[str, int] = {}
    for pi, bucket in enumerate(page_buckets, 1):
        for _, clist in bucket:
            for c in clist:
                ref_to_page[str(c["ref"])] = pi

    pages: List[Dict[str, Any]] = []
    cross_page_nets: set = set()
    nc_all = bp.get("nc_pins", {}) or {}
    tb_base = copy.deepcopy(bp.get("title_block") or {})

    for pi, bucket in enumerate(page_buckets, 1):
        p_refs = {str(c["ref"]) for _, clist in bucket for c in clist}
        p_comps: List[Dict[str, Any]] = []
        p_zones: List[Dict[str, Any]] = []
        # Arrange this page's clusters cleanly onto a spacious A3 grid (1655x1170):
        # When 1-2 clusters contain a huge IC (ESP32/W5500/MagJack), give each cluster a full-width row (1480 mil wide)!
        n_cl = len(bucket)
        has_huge_ic = any(
            str(c.get("lcsc") or "").strip().upper() in _HUGE_SYMBOL_LCSCS
            for _, clist in bucket
            for c in clist
        )
        cols_per_row = 1 if (n_cl <= 2 and has_huge_ic) else min(2, max(1, math.ceil(n_cl / 2)))
        rows_n = math.ceil(n_cl / cols_per_row)
        cell_w = 1480.0 / cols_per_row
        cell_h = 820.0 / max(1, rows_n)

        for ci, (ztitle, clist) in enumerate(bucket):
            row_i = ci // cols_per_row
            col_i = ci % cols_per_row
            # If this is the last row and has only 1 solo cluster (e.g. 3 clusters -> 2 on row 0, 1 solo MCU on row 1),
            # expand its width to full 1480 mil so large ICs like ESP32-S3 NEVER get squeezed into a half-width box!
            items_in_this_row = min(cols_per_row, n_cl - row_i * cols_per_row)
            eff_cell_w = 1480.0 / max(1, items_in_this_row)
            bx0 = _snap(70.0 + col_i * eff_cell_w)
            by_top = _snap(1080.0 - row_i * cell_h)
            sub_cols = max(2, min(6 if items_in_this_row == 1 else 5, int(math.ceil(math.sqrt(len(clist) * 1.6)))))
            step_x = max(145.0, min(190.0, _snap((eff_cell_w - 130.0) / max(1, sub_cols))))
            step_y = max(115.0, min(135.0, _snap((cell_h - 130.0) / max(1, math.ceil(len(clist) / sub_cols)))))
            z_ref_list = []
            zxs, zys = [], []
            for k, orig_c in enumerate(clist):
                c_copy = copy.deepcopy(orig_c)
                cx = _snap(bx0 + 80.0 + (k % sub_cols) * step_x)
                cy = _snap(by_top - 85.0 - (k // sub_cols) * step_y)
                c_copy["x"] = min(1540.0, max(90.0, cx))
                c_copy["y"] = min(1040.0, max(250.0, cy))
                p_comps.append(c_copy)
                z_ref_list.append(str(c_copy["ref"]))
                zxs.append(c_copy["x"])
                zys.append(c_copy["y"])
            # Also emit clean, disjoint initial x/y/w/h boxes inside this cell (compatible with both validate_sch_blueprint & draw-zones!)
            zx = _snap(bx0)
            zy = _snap(by_top)
            zw = max(120.0, _snap(eff_cell_w - 30.0))
            zh = max(120.0, _snap(cell_h - 30.0))
            p_zones.append({"title": ztitle, "x": zx, "y": zy, "w": zw, "h": zh, "refs": z_ref_list})

        # Partition wires: intra-page stays in `wires`; cross-page converts cleanly to matching `cross_labels`!
        p_wires: List[Dict[str, Any]] = []
        p_cross: List[Dict[str, Any]] = []
        for w in bp.get("wires", []):
            wpins = w.get("pins", [])
            on_this = [pair for pair in wpins if str(pair[0]) in p_refs]
            if not on_this:
                continue
            all_on_this = len(on_this) == len(wpins)
            if all_on_this:
                p_wires.append(copy.deepcopy(w))
            else:
                net_name = str(w.get("net") or f"XPAGE_{len(cross_page_nets) + 1}")
                cross_page_nets.add(net_name)
                if len(on_this) >= 2:
                    p_wires.append({"net": net_name, "pins": copy.deepcopy(on_this)})
                p_cross.append({"net": net_name, "pins": [copy.deepcopy(on_this[0])]})

        for cl in bp.get("cross_labels", []):
            on_this = [pair for pair in cl.get("pins", []) if str(pair[0]) in p_refs]
            if on_this:
                p_cross.append({"net": str(cl.get("net", "")), "pins": copy.deepcopy(on_this)})

        p_pwr = []
        for pr in bp.get("power_rails", []):
            on_this = [pair for pair in pr.get("pins", []) if str(pair[0]) in p_refs]
            if on_this:
                p_pwr.append({"net": str(pr.get("net", "+3V3")), "pins": copy.deepcopy(on_this)})

        p_gnd = [copy.deepcopy(g) for g in bp.get("gnd_pins", []) if len(g) >= 2 and str(g[0]) in p_refs]
        p_nc = {r: copy.deepcopy(v) for r, v in nc_all.items() if r in p_refs}

        tb_page = copy.deepcopy(tb_base)
        tb_page["Size"] = "A3"
        tb_page["Sheet"] = f"{pi}/{len(page_buckets)}"
        dominant_title = max(
            bucket,
            key=lambda item: (sum(_comp_visual_weight(c) for c in item[1]), len(item[1])),
        )[0]
        clean_title = re.sub(r"\s*\(\d+\)\s*$", "", str(dominant_title)).strip() or str(dominant_title)
        # JLCEDA Pro V4.1.x treats `/` or `\` in schematic page names as hierarchical sheet separators,
        # which mangles PCB Unique IDs into `UNIQUE*` during importChanges() and triggers a permanent Netlist Error!
        clean_title = re.sub(r"[/\\]+", "_", clean_title).strip("_") or f"Sheet{pi}"
        pages.append(
            {
                "sheet_size": "A3",
                "page_index": pi,
                "page_name": f"P{pi}_{clean_title[:18]}",
                "clear_existing_components": True,
                "components": p_comps,
                "zones": p_zones,
                "wires": p_wires,
                "cross_labels": p_cross,
                "power_rails": p_pwr,
                "gnd_pins": p_gnd,
                "nc_pins": p_nc,
                "notes": bp.get("notes", []) if pi == 1 else [f"Page {pi}/{len(page_buckets)} — Cross-sheet signals linked via matching NetLabels."],
                "title_block": tb_page,
            }
        )

    return pages, {
        "ok": True,
        "split_performed": True,
        "page_count": len(pages),
        "total_components": len(comps),
        "per_page_counts": [len(p["components"]) for p in pages],
        "cross_page_nets": sorted(cross_page_nets),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic Schematic Component Placer for ESP32-Forge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_auto = sub.add_parser("auto", help="1-shot automatic placement cleanup using real symbol extents from pins.json")
    p_auto.add_argument("--blueprint", required=True, help="Path to sch_blueprint.json")
    p_auto.add_argument("--pins", help="Optional path to live pins.json from `sch_builder.py place`")
    p_auto.add_argument("--min-gap-x", type=float, default=40.0, help="Min horizontal gap between symbol boxes (default 40 mil)")
    p_auto.add_argument("--min-gap-y", type=float, default=45.0, help="Min vertical gap between symbol boxes (default 45 mil)")
    p_auto.add_argument("--out", help="Output path (defaults to overwriting --blueprint)")

    p_al = sub.add_parser("align", help="Align components onto the same horizontal (axis=y) or vertical (axis=x) line")
    p_al.add_argument("--blueprint", required=True)
    p_al.add_argument("--refs", required=True, help="Comma-separated component refs (e.g. R4,LED1)")
    p_al.add_argument("--axis", choices=["x", "y"], default="y")
    p_al.add_argument("--anchor", help="Optional anchor ref whose coordinate is copied")
    p_al.add_argument("--out")

    p_dist = sub.add_parser("distribute", help="Evenly space components along X or Y with fixed step")
    p_dist.add_argument("--blueprint", required=True)
    p_dist.add_argument("--refs", required=True, help="Comma-separated ordered component refs (e.g. LED3,LED4,LED5,LED6)")
    p_dist.add_argument("--axis", choices=["x", "y"], default="y")
    p_dist.add_argument("--step", type=float, default=100.0, help="Grid step in schematic mil (default 100)")
    p_dist.add_argument("--no-align-other", action="store_true")
    p_dist.add_argument("--out")

    p_sc = sub.add_parser("score", help="Audit schematic placement crowding, grid alignment & wire HPWL")
    p_sc.add_argument("--blueprint", required=True)
    p_sc.add_argument("--pins")
    p_sc.add_argument("--min-gap-x", type=float, default=40.0)
    p_sc.add_argument("--min-gap-y", type=float, default=45.0)

    p_sp = sub.add_parser("split-pages", help="Auto-split an overcrowded schematic (>45 parts) into multiple clean A3 pages with cross-sheet NetLabels")
    p_sp.add_argument("--blueprint", required=True, help="Path to monolithic sch_blueprint.json")
    p_sp.add_argument("--out-dir", required=True, help="Output directory for page_1.json, page_2.json, ...")
    p_sp.add_argument("--max-per-page", type=int, default=45, help="Max components per A3 schematic sheet (default 45)")

    args = parser.parse_args(argv)
    bp_path = Path(args.blueprint)
    bp = json.loads(bp_path.read_text(encoding="utf-8"))

    if args.cmd == "split-pages":
        pages, summary = split_schematic_pages(bp, max_per_page=args.max_per_page)
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        page_files = []
        cmds = []
        for idx, pbp in enumerate(pages, 1):
            pf = out_dir / f"page_{idx}.json"
            pf.write_text(json.dumps(pbp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            page_files.append(str(pf))
            cmds.append(
                f"python scripts/sch_builder.py place --blueprint {pf} --page-index {idx} --session <UUID> --pins-out {out_dir / f'pins_{idx}.json'}"
            )
        summary["page_files"] = page_files
        summary["next_commands"] = cmds
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "score":
        pins_d = json.loads(Path(args.pins).read_text(encoding="utf-8")) if args.pins and Path(args.pins).exists() else None
        rep = score_sch_placement(bp, pins_d, min_gap_x=args.min_gap_x, min_gap_y=args.min_gap_y)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["clean"] else 1

    if args.cmd == "auto":
        pins_d = json.loads(Path(args.pins).read_text(encoding="utf-8")) if args.pins and Path(args.pins).exists() else None
        out_bp, summary = auto_place_schematic(bp, pins_d, min_gap_x=args.min_gap_x, min_gap_y=args.min_gap_y)
        out_p = Path(args.out or args.blueprint)
        out_p.write_text(json.dumps(out_bp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary["out"] = str(out_p)
        if summary.get("multi_sheet_recommended"):
            summary["split_command"] = (
                f"python scripts/sch_placer.py split-pages --blueprint {out_p} --out-dir hardware/pages --max-per-page 45"
            )
            summary["next_action"] = (
                f"TOO MANY COMPONENTS ({summary['after_score']['component_count']} > 48) for a single A3 sheet! "
                f"Split into {summary['recommended_pages']} sheets FIRST: {summary['split_command']}"
            )
        else:
            summary["next_action"] = (
                f"Re-apply cleaned placement & wire without premature borders: "
                f"sch_builder.py place --blueprint {out_p} --session <UUID> --pins-out pins.json -> "
                f"sch_builder.py wire --blueprint {out_p} --pins pins.json --no-zones --session <UUID> -> "
                f"eda_bridge.py audit-live --session <UUID> --kind sch --out-dir hardware/reports"
            )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "align":
        refs = [r.strip() for r in args.refs.split(",") if r.strip()]
        out_bp, summary = align_sch_components(bp, refs, axis=args.axis, anchor=args.anchor)
        if summary.get("ok"):
            out_p = Path(args.out or args.blueprint)
            out_p.write_text(json.dumps(out_bp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            summary["out"] = str(out_p)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary.get("ok") else 1

    if args.cmd == "distribute":
        refs = [r.strip() for r in args.refs.split(",") if r.strip()]
        out_bp, summary = distribute_sch_components(
            bp, refs, axis=args.axis, step=args.step, align_other_axis=not args.no_align_other
        )
        if summary.get("ok"):
            out_p = Path(args.out or args.blueprint)
            out_p.write_text(json.dumps(out_bp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            summary["out"] = str(out_p)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary.get("ok") else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
