#!/usr/bin/env python3
"""Deterministic Schematic Layout & Engineering Compliance Checker for ESP32-Forge.

Enforces 10 engineering schematic quality rules (JLCEDA Pro 10-mil coordinate units, +Y up):
- SCH-L01: Grid alignment (10-unit grid) & component-to-component non-overlap / spacing
- SCH-L02: Strict wire orthogonality (no diagonal wires) & no wire-through-foreign-component-body
- SCH-L03: Modular functional zoning (non-overlapping SOLID-line divider rectangles + section titles; ZERO box collisions, NO dashed zone boxes)
- SCH-L04: Standard Power/Ground net-flag usage and orientation (Power UP rot=0, Ground DOWN rot=0)
- SCH-L05: Standard red drawing sheet border presence (sheet_count >= 1), usable bounds & title-block clearance
- SCH-L06: Net-label hygiene (no overlapping net labels)
- SCH-L07: Zero 4-way wire crosses (industrial standard: use staggered 3-way T-junctions instead of '+' crosses)
- SCH-L08: Title block metadata completeness (Project Name, Version, Page Size, Drawn By)
- SCH-L09: Anti-fake Power/GND text stubs (forbid GND as plain NetLabel; forbid excessive raw Power text stubs)
- SCH-L10: Anti-fragmentation local direct-wiring gate (forbid chopping LDO+caps, EN RC+switch, LED+R, etc. into disconnected net-label islands)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


Rect = Tuple[float, float, float, float]


def _normalize_rect(r: List[float] | Tuple[float, float, float, float]) -> Rect:
    x0, y0, x1, y1 = float(r[0]), float(r[1]), float(r[2]), float(r[3])
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def rects_overlap(a: Rect, b: Rect, margin: float = 0.0) -> bool:
    return not (
        a[2] + margin <= b[0]
        or b[2] + margin <= a[0]
        or a[3] + margin <= b[1]
        or b[3] + margin <= a[1]
    )


def point_in_rect(x: float, y: float, r: Rect, tol: float = 0.0) -> bool:
    return (r[0] - tol) <= x <= (r[2] + tol) and (r[1] - tol) <= y <= (r[3] + tol)


def _segment_intersects_interior(
    x1: float, y1: float, x2: float, y2: float, body: Rect, inset: float = 4.0
) -> bool:
    """Check if an orthogonal segment passes through the shrunk interior of a component body."""
    bx0, by0, bx1, by1 = body
    ix0, iy0, ix1, iy1 = bx0 + inset, by0 + inset, bx1 - inset, by1 - inset
    if ix0 >= ix1 or iy0 >= iy1:
        return False

    if abs(y1 - y2) < 1e-6:  # Horizontal segment
        sy = y1
        if not (iy0 < sy < iy1):
            return False
        sx0, sx1 = min(x1, x2), max(x1, x2)
        return sx1 > ix0 and sx0 < ix1
    if abs(x1 - x2) < 1e-6:  # Vertical segment
        sx = x1
        if not (ix0 < sx < ix1):
            return False
        sy0, sy1 = min(y1, y2), max(y1, y2)
        return sy1 > iy0 and sy0 < iy1
    return False


def _iter_wire_segments(
    wires: List[Dict[str, Any]],
    default_format: str = "polyline",
) -> List[Tuple[str, float, float, float, float, str]]:
    """Extract individual (wire_id, x1, y1, x2, y2, net) segments from polyline or segment wire formats."""
    segments: List[Tuple[str, float, float, float, float, str]] = []
    for idx, w in enumerate(wires):
        wid = str(w.get("id", f"W{idx + 1}"))
        net = str(w.get("net", ""))
        fmt = str(w.get("format", default_format)).lower()
        pts = w.get("line")
        if isinstance(pts, list) and pts:
            # Format A: [[x1, y1, x2, y2], ...] or [[x1, y1], [x2, y2], ...]
            if isinstance(pts[0], list):
                if len(pts[0]) == 4:
                    for seg in pts:
                        if len(seg) >= 4:
                            segments.append((wid, float(seg[0]), float(seg[1]), float(seg[2]), float(seg[3]), net))
                elif len(pts[0]) == 2:
                    for i in range(len(pts) - 1):
                        segments.append(
                            (wid, float(pts[i][0]), float(pts[i][1]), float(pts[i + 1][0]), float(pts[i + 1][1]), net)
                        )
            # Format B: JLCEDA Pro flat 4-tuple segments [x1, y1, x2, y2, x3, y3, x4, y4, ...]
            elif fmt == "segments" and len(pts) >= 4 and len(pts) % 4 == 0:
                for i in range(0, len(pts), 4):
                    segments.append(
                        (wid, float(pts[i]), float(pts[i + 1]), float(pts[i + 2]), float(pts[i + 3]), net)
                    )
            # Format C: flat continuous polyline [x1, y1, x2, y2, x3, y3, ...]
            elif len(pts) >= 4 and len(pts) % 2 == 0:
                for i in range(0, len(pts) - 2, 2):
                    segments.append(
                        (wid, float(pts[i]), float(pts[i + 1]), float(pts[i + 2]), float(pts[i + 3]), net)
                    )
        elif all(k in w for k in ("x1", "y1", "x2", "y2")):
            segments.append((wid, float(w["x1"]), float(w["y1"]), float(w["x2"]), float(w["y2"]), net))
    return segments


def _is_on_grid(val: float, grid: float = 10.0, tol: float = 0.05) -> bool:
    if grid <= 0:
        return True
    rem = abs(val - round(val / grid) * grid)
    return rem <= tol


def check_schematic_layout(
    data: Dict[str, Any],
    *,
    grid_unit: float = 10.0,
    min_comp_gap: float = 10.0,
    recommended_comp_gap: float = 20.0,
    min_label_gap: float = 10.0,
    require_zoning_min_comps: int = 4,
    strict_zoning: bool = False,
) -> Dict[str, Any]:
    """Validate schematic layout quality and return a deterministic compliance report."""
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    raw_comps = data.get("components", [])
    net_flags = data.get("net_flags", [])
    wires = data.get("wires", [])
    rectangles = data.get("rectangles", [])
    texts = data.get("texts", [])
    net_labels = data.get("net_labels", [])
    sheet_bbox_raw = data.get("sheet_bbox")
    title_block_raw = data.get("title_block_bbox")

    # Separate regular functional components from sheet frames / net flags if mixed in components[]
    comps: List[Dict[str, Any]] = []
    all_net_flags: List[Dict[str, Any]] = list(net_flags)
    for c in raw_comps:
        ctype = str(c.get("type", "component")).lower()
        des = str(c.get("designator", ""))
        if ctype in ("frame", "sheet", "drawing_symbol") or des.startswith("Drawing-"):
            continue
        if ctype in ("netflag", "net_flag", "power", "ground", "netport"):
            all_net_flags.append(c)
            continue
        comps.append(c)

    # Multi-page legacy snapshot guard: if an older snapshot dumped components from ALL schematic pages
    # (`getAll(undefined, true)`) alongside ONLY the active page's wires/zones, inactive-page components
    # have `pins: []`. Filter to active-page components so Page 1..N never falsely collide or sit outside zones!
    _sheet_cnt = int(data.get("sheet_count", 1) or 1)
    _mixed_multipage = (
        _sheet_cnt > 1
        and any(bool(c.get("pins")) for c in comps)
        and any(not c.get("pins") for c in comps)
    )
    if _mixed_multipage:
        comps = [c for c in comps if c.get("pins")]
        # Also filter inactive-page net_flags that sit far from every active-page wire & pin
        _act_pts: List[Tuple[float, float]] = []
        for _c in comps:
            for _p in (_c.get("pins") or []):
                _act_pts.append((float(_p.get("x", 0.0)), float(_p.get("y", 0.0))))
        for _w in wires:
            _ln = _w.get("line") if isinstance(_w, dict) else None
            if isinstance(_ln, list) and len(_ln) >= 4:
                for _i in range(0, len(_ln) - 1, 2):
                    _act_pts.append((float(_ln[_i]), float(_ln[_i + 1])))
        if _act_pts:
            all_net_flags = [
                nf for nf in all_net_flags
                if any(
                    abs(float(nf.get("x", 0.0)) - px) <= 6.0 and abs(float(nf.get("y", 0.0)) - py) <= 6.0
                    for px, py in _act_pts
                )
            ]
    comp_bboxes: List[Tuple[Dict[str, Any], Rect]] = []
    for c in comps:
        des = str(c.get("designator", c.get("id", "UNKNOWN")))
        cx, cy = float(c.get("x", 0.0)), float(c.get("y", 0.0))
        if not (_is_on_grid(cx, grid_unit / 2.0) and _is_on_grid(cy, grid_unit / 2.0)):
            errors.append(
                {
                    "code": "SCH-L01",
                    "target": des,
                    "message": f"Component {des} at ({cx}, {cy}) is off the half-grid ({grid_unit / 2.0}).",
                }
            )
        elif not (_is_on_grid(cx, grid_unit) and _is_on_grid(cy, grid_unit)):
            warnings.append(
                {
                    "code": "SCH-L01",
                    "target": des,
                    "message": f"Component {des} at ({cx}, {cy}) is not aligned to the {grid_unit}-unit standard grid.",
                }
            )

        if "bbox" in c and isinstance(c["bbox"], (list, tuple)) and len(c["bbox"]) == 4:
            comp_bboxes.append((c, _normalize_rect(c["bbox"])))

    min_comp_gap_seen: Optional[float] = None
    for i in range(len(comp_bboxes)):
        c1, b1 = comp_bboxes[i]
        d1 = str(c1.get("designator", c1.get("id", f"C{i}")))
        for j in range(i + 1, len(comp_bboxes)):
            c2, b2 = comp_bboxes[j]
            d2 = str(c2.get("designator", c2.get("id", f"C{j}")))
            dx = max(b1[0] - b2[2], b2[0] - b1[2])
            dy = max(b1[1] - b2[3], b2[1] - b1[3])
            gap_units = max(dx, dy) if (dx <= 0.0 or dy <= 0.0) else math.hypot(dx, dy)
            if min_comp_gap_seen is None or gap_units < min_comp_gap_seen:
                min_comp_gap_seen = gap_units
            if rects_overlap(b1, b2, margin=0.0):
                errors.append(
                    {
                        "code": "SCH-L01",
                        "pair": [d1, d2],
                        "gap_units": round(gap_units, 1),
                        "message": f"Component bodies {d1} and {d2} overlap.",
                    }
                )
            elif min_comp_gap > 0 and rects_overlap(b1, b2, margin=min_comp_gap):
                errors.append(
                    {
                        "code": "SCH-L01",
                        "pair": [d1, d2],
                        "gap_units": round(gap_units, 1),
                        "min_gap_units": min_comp_gap,
                        "message": (
                            f"Components {d1} and {d2} spacing is {round(gap_units, 1)} units "
                            f"(< {min_comp_gap} units / 1 grid hard minimum; causes pin/label collisions)."
                        ),
                    }
                )
            elif recommended_comp_gap > min_comp_gap and rects_overlap(b1, b2, margin=recommended_comp_gap):
                warnings.append(
                    {
                        "code": "SCH-L01",
                        "pair": [d1, d2],
                        "gap_units": round(gap_units, 1),
                        "recommended_gap_units": recommended_comp_gap,
                        "message": (
                            f"Components {d1} and {d2} spacing is {round(gap_units, 1)} units "
                            f"(< {recommended_comp_gap} units / 2 grids recommended for clean wiring and readable labels)."
                        ),
                    }
                )

    # ------------------------------------------------------------------
    # SCH-L02: Wire orthogonality & wire-through-foreign-component-body
    # ------------------------------------------------------------------
    wire_format = str(data.get("wire_format", "polyline"))
    segments = _iter_wire_segments(wires, default_format=wire_format)
    pin_index_by_comp: Dict[str, List[Tuple[float, float]]] = {}
    for c in comps:
        des = str(c.get("designator", c.get("id", "")))
        pts: List[Tuple[float, float]] = []
        for p in c.get("pins", []):
            pts.append((float(p["x"]), float(p["y"])))
        pin_index_by_comp[des] = pts

    for wid, x1, y1, x2, y2, net in segments:
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dx < 1e-6 and dy < 1e-6:
            warnings.append(
                {
                    "code": "SCH-L02",
                    "wire": wid,
                    "net": net,
                    "message": f"Degenerate zero-length wire segment at ({x1}, {y1}).",
                }
            )
            continue
        if dx > 1e-3 and dy > 1e-3:
            errors.append(
                {
                    "code": "SCH-L02",
                    "wire": wid,
                    "net": net,
                    "segment": [x1, y1, x2, y2],
                    "message": f"Diagonal non-orthogonal wire ({x1},{y1})->({x2},{y2}) on net '{net}'.",
                }
            )
            continue

        # Check wire passing through foreign component body
        for c, body in comp_bboxes:
            des = str(c.get("designator", c.get("id", "")))
            if not _segment_intersects_interior(x1, y1, x2, y2, body, inset=4.0):
                continue
            # If segment endpoint touches one of this component's own pins, allow pin entry
            own_pins = pin_index_by_comp.get(des, [])
            touches_own_pin = any(
                (abs(px - x1) <= 2.0 and abs(py - y1) <= 2.0)
                or (abs(px - x2) <= 2.0 and abs(py - y2) <= 2.0)
                for px, py in own_pins
            )
            if not touches_own_pin:
                errors.append(
                    {
                        "code": "SCH-L02",
                        "wire": wid,
                        "net": net,
                        "component": des,
                        "segment": [x1, y1, x2, y2],
                        "message": f"Wire on net '{net}' cuts through foreign component {des} body.",
                    }
                )

    # ------------------------------------------------------------------
    # SCH-L03: Modular functional zoning (solid-line rectangles + section titles)
    # ------------------------------------------------------------------
    zone_rects: List[Rect] = []
    zone_rect_meta: List[Dict[str, Any]] = []
    for r in rectangles:
        parsed_rect: Optional[Rect] = None
        if "bbox" in r and len(r["bbox"]) == 4:
            parsed_rect = _normalize_rect(r["bbox"])
        elif all(k in r for k in ("x", "y", "width", "height")):
            # JLCEDA schematic rectangle: topLeftX, topLeftY, width (+X), height (-Y in +Y-up sheet)
            tx, ty = float(r["x"]), float(r["y"])
            w, h = float(r["width"]), float(r["height"])
            # Support both topLeftY with positive height downward or bottom-up normalized
            if r.get("origin") == "bottom_left":
                parsed_rect = _normalize_rect([tx, ty, tx + w, ty + h])
            else:
                parsed_rect = _normalize_rect([tx, ty - h, tx + w, ty])
        if parsed_rect is not None:
            zone_rects.append(parsed_rect)
            zone_rect_meta.append(r)

    # Check zone box lineType: industrial schematics use SOLID thin borders (ESCH_PrimitiveLineType.SOLID = 0), NOT dashed!
    for idx, meta in enumerate(zone_rect_meta):
        raw_lt = meta.get("lineType", meta.get("line_type"))
        if raw_lt is not None and raw_lt != "":
            lt_norm = str(raw_lt).strip().lower()
            is_solid = lt_norm in ("0", "solid", "esch_primitivelinetype.solid")
            if not is_solid:
                errors.append(
                    {
                        "code": "SCH-L03",
                        "zone": idx + 1,
                        "lineType": raw_lt,
                        "message": (
                            f"Functional zone box #{idx + 1} uses non-solid lineType ({raw_lt}); "
                            "schematic functional zone & notes boxes MUST use solid thin lines "
                            "(ESCH_PrimitiveLineType.SOLID / 0), NOT dashed lines."
                        ),
                    }
                )

    title_texts = [t for t in texts if str(t.get("content", t.get("text", ""))).strip()]
    if len(comps) >= require_zoning_min_comps:
        if len(zone_rects) < 2:
            errors.append(
                {
                    "code": "SCH-L03",
                    "zone_count": len(zone_rects),
                    "message": (
                        f"Schematic has {len(comps)} components but only {len(zone_rects)} modular section box(es); "
                        "group Power, MCU, and Peripherals into >= 2 clean divider boxes."
                    ),
                }
            )
        if len(title_texts) < max(2, len(zone_rects)):
            errors.append(
                {
                    "code": "SCH-L03",
                    "title_count": len(title_texts),
                    "zone_count": len(zone_rects),
                    "message": (
                        f"Found {len(title_texts)} annotation/section title text(s) for {len(zone_rects)} zone(s); "
                        "every functional zone must have a clear section title."
                    ),
                }
            )

        # Check every component resides inside at least one zone box AND clears the top zone title strip
        if zone_rects:
            for c, body in comp_bboxes:
                des = str(c.get("designator", c.get("id", "")))
                cx = (body[0] + body[2]) / 2.0
                cy = (body[1] + body[3]) / 2.0
                enclosing = [zr for zr in zone_rects if point_in_rect(cx, cy, zr, tol=5.0)]
                if not enclosing:
                    item = {
                        "code": "SCH-L03",
                        "target": des,
                        "message": f"Component {des} center ({round(cx, 1)}, {round(cy, 1)}) sits outside all functional zone boxes.",
                    }
                    if strict_zoning:
                        errors.append(item)
                    else:
                        warnings.append(item)
                else:
                    # Top 26 units inside a zone box hold the blue section title text (ty = y_top - 22);
                    # flag components whose top edge intrudes into the title banner (e.g. LED3 hitting Zone D title!)
                    zr = enclosing[0]
                    if body[3] > zr[3] - 26.0:
                        warnings.append(
                            {
                                "code": "SCH-L03",
                                "target": des,
                                "top_gap_units": round(zr[3] - body[3], 1),
                                "message": (
                                    f"Component {des} top edge (y={round(body[3], 1)}) crowds the zone title strip "
                                    f"(zone top y={round(zr[3], 1)}, gap={round(zr[3] - body[3], 1)} < 26 units); "
                                    "move down >= 30 units (or expand zone top) so designator never collides with section title."
                                ),
                            }
                        )

        # Check zone boxes don't overlap each other (HARD ERROR — never let zone/notes boxes slice through each other!)
        for i in range(len(zone_rects)):
            for j in range(i + 1, len(zone_rects)):
                if rects_overlap(zone_rects[i], zone_rects[j], margin=-1.0):
                    errors.append(
                        {
                            "code": "SCH-L03",
                            "zones": [i + 1, j + 1],
                            "message": f"Functional zone boxes #{i + 1} and #{j + 1} overlap; keep all solid-line zone and notes boxes strictly disjoint.",
                        }
                    )

    # ------------------------------------------------------------------
    # SCH-L04: Standard Power & Ground net-flag compliance
    # ------------------------------------------------------------------
    power_flag_count = 0
    ground_flag_count = 0
    for nf in all_net_flags:
        kind = str(nf.get("identification", nf.get("kind", nf.get("type", "")))).lower()
        net = str(nf.get("net", ""))
        rot = int(round(float(nf.get("rot", nf.get("rotation", 0))))) % 360
        is_gnd = "ground" in kind or kind == "gnd" or net.upper() in ("GND", "AGND", "DGND", "PGND")
        is_pwr = ("power" in kind or kind == "pwr" or net.startswith("+") or "VCC" in net.upper() or "VBUS" in net.upper() or "3V3" in net.upper() or "5V" in net.upper()) and not is_gnd

        if is_pwr:
            power_flag_count += 1
            if rot == 180:
                errors.append(
                    {
                        "code": "SCH-L04",
                        "net": net,
                        "rot": rot,
                        "message": f"Power net flag '{net}' is upside-down (rot=180°); Power symbols must point UP (rot=0°).",
                    }
                )
            elif rot in (90, 270):
                warnings.append(
                    {
                        "code": "SCH-L04",
                        "net": net,
                        "rot": rot,
                        "message": f"Power net flag '{net}' is sideways (rot={rot}°); prefer pointing UP (rot=0°).",
                    }
                )
        elif is_gnd:
            ground_flag_count += 1
            if rot == 180:
                errors.append(
                    {
                        "code": "SCH-L04",
                        "net": net,
                        "rot": rot,
                        "message": f"Ground net flag '{net}' is upside-down (rot=180°); Ground symbols must point DOWN (rot=0°).",
                    }
                )
            elif rot in (90, 270):
                warnings.append(
                    {
                        "code": "SCH-L04",
                        "net": net,
                        "rot": rot,
                        "message": f"Ground net flag '{net}' is sideways (rot={rot}°); prefer pointing DOWN (rot=0°).",
                    }
                )

    if len(comps) >= require_zoning_min_comps:
        if power_flag_count == 0:
            errors.append(
                {
                    "code": "SCH-L04",
                    "message": "No standard Power net flags found; use standard Power symbols (+3V3/VBUS_5V) instead of raw text stubs.",
                }
            )
        if ground_flag_count == 0:
            errors.append(
                {
                    "code": "SCH-L04",
                    "message": "No standard Ground net flags found; use standard GND symbols pointing DOWN instead of raw text stubs.",
                }
            )

    # ------------------------------------------------------------------
    # SCH-L05: Standard red sheet frame presence, usable bounds & title block clearance
    # ------------------------------------------------------------------
    if "sheet_count" in data and int(data.get("sheet_count") or 0) < 1:
        errors.append(
            {
                "code": "SCH-L05",
                "sheet_count": int(data.get("sheet_count") or 0),
                "message": "Missing standard JLCEDA red drawing sheet border & title block (sheet_count=0); never draw on a blank infinite grid.",
            }
        )

    if sheet_bbox_raw and len(sheet_bbox_raw) == 4:
        sb = _normalize_rect(sheet_bbox_raw)
        for c, body in comp_bboxes:
            des = str(c.get("designator", c.get("id", "")))
            if body[0] < sb[0] or body[1] < sb[1] or body[2] > sb[2] or body[3] > sb[3]:
                errors.append(
                    {
                        "code": "SCH-L05",
                        "target": des,
                        "bbox": [round(v, 1) for v in body],
                        "sheet_bbox": [round(v, 1) for v in sb],
                        "message": f"Component {des} overflows drawing sheet usable area.",
                    }
                )
        for idx, zr in enumerate(zone_rects):
            if zr[0] < sb[0] or zr[1] < sb[1] or zr[2] > sb[2] or zr[3] > sb[3]:
                errors.append(
                    {
                        "code": "SCH-L05",
                        "target": f"Zone#{idx + 1}",
                        "bbox": [round(v, 1) for v in zr],
                        "sheet_bbox": [round(v, 1) for v in sb],
                        "message": f"Functional zone box #{idx + 1} overflows drawing sheet usable area.",
                    }
                )

    if title_block_raw and len(title_block_raw) == 4:
        tb = _normalize_rect(title_block_raw)
        for c, body in comp_bboxes:
            des = str(c.get("designator", c.get("id", "")))
            if rects_overlap(body, tb, margin=5.0):
                errors.append(
                    {
                        "code": "SCH-L05",
                        "target": des,
                        "message": f"Component {des} collides with the schematic title block.",
                    }
                )
        for idx, zr in enumerate(zone_rects):
            if rects_overlap(zr, tb, margin=2.0):
                errors.append(
                    {
                        "code": "SCH-L05",
                        "target": f"Zone#{idx + 1}",
                        "message": f"Functional zone box #{idx + 1} collides with the schematic title block.",
                    }
                )

    # ------------------------------------------------------------------
    # SCH-L06: Net-label hygiene (no overlapping labels)
    # ------------------------------------------------------------------
    for i in range(len(net_labels)):
        l1 = net_labels[i]
        x1, y1 = float(l1.get("x", 0.0)), float(l1.get("y", 0.0))
        n1 = str(l1.get("net", l1.get("text", "")))
        for j in range(i + 1, len(net_labels)):
            l2 = net_labels[j]
            x2, y2 = float(l2.get("x", 0.0)), float(l2.get("y", 0.0))
            n2 = str(l2.get("net", l2.get("text", "")))
            dist = math.hypot(x2 - x1, y2 - y1)
            if dist < min_label_gap:
                errors.append(
                    {
                        "code": "SCH-L06",
                        "pair": [n1, n2],
                        "distance": round(dist, 2),
                        "message": f"Net labels '{n1}' and '{n2}' overlap (distance {round(dist, 1)} < {min_label_gap}).",
                    }
                )

    # Visual-quality extension to SCH-L06: detect overlong component display names (>14 chars)
    # that bleed across neighboring parts/wires (e.g. 'S2B-PH-SM4-TB(LF)(SN)', 'S9015(RANGE:300-450)')
    for c in comps:
        des = str(c.get("designator", c.get("id", "")))
        disp = str(c.get("display_name") or "").strip()
        if len(disp) > 14:
            warnings.append(
                {
                    "code": "SCH-L06",
                    "target": des,
                    "display_name": disp,
                    "message": (
                        f"Component {des} has an overlong display name '{disp}' ({len(disp)} chars > 14); "
                        "shorten the schematic display Name (keep BOM Manufacturer Part intact) so blue text does not bleed over adjacent wires/parts."
                    ),
                }
            )

    # ------------------------------------------------------------------
    # SCH-L07: Zero 4-way '+' wire junctions (must use staggered T-junctions)
    # ------------------------------------------------------------------
    endpoint_dirs: Dict[Tuple[float, float], set] = {}
    for _, x1, y1, x2, y2, _ in segments:
        if abs(x2 - x1) < 1e-6 and abs(y2 - y1) < 1e-6:
            continue
        p1 = (round(x1, 1), round(y1, 1))
        p2 = (round(x2, 1), round(y2, 1))
        if abs(y1 - y2) < 1e-6:  # horizontal
            d1, d2 = ("E", "W") if x2 > x1 else ("W", "E")
        elif abs(x1 - x2) < 1e-6:  # vertical
            d1, d2 = ("N", "S") if y2 > y1 else ("S", "N")
        else:
            continue
        endpoint_dirs.setdefault(p1, set()).add(d1)
        endpoint_dirs.setdefault(p2, set()).add(d2)

    four_way_crosses = 0
    for pt, dirs in endpoint_dirs.items():
        if len(dirs) >= 4:
            four_way_crosses += 1
            errors.append(
                {
                    "code": "SCH-L07",
                    "vertex": list(pt),
                    "message": f"4-way '+' wire junction detected at {pt}; industrial schematic standard requires staggered 3-way T-junctions.",
                }
            )

    # ------------------------------------------------------------------
    # SCH-L08: Title block metadata completeness (when provided)
    # ------------------------------------------------------------------
    title_block = data.get("title_block")
    if isinstance(title_block, dict):
        for req_key in ("project_name", "version", "page_size"):
            if not str(title_block.get(req_key, "")).strip():
                errors.append(
                    {
                        "code": "SCH-L08",
                        "field": req_key,
                        "message": f"Schematic title block missing required metadata field '{req_key}'.",
                    }
                )
        if not str(title_block.get("drawn_by", "")).strip():
            warnings.append(
                {
                    "code": "SCH-L08",
                    "field": "drawn_by",
                    "message": "Schematic title block 'drawn_by' (制图人) is empty; populate author or tool name.",
                }
            )

    # ------------------------------------------------------------------
    # SCH-L09: Anti-fake Power/GND plain-text NetLabels (must use real Power/Ground symbols)
    # ------------------------------------------------------------------
    gnd_text_labels: List[str] = []
    pwr_text_labels: List[str] = []
    for nl in net_labels:
        n_up = str(nl.get("net", nl.get("text", ""))).strip().upper()
        if not n_up:
            continue
        if n_up in {"GND", "AGND", "DGND", "PGND", "VSS"}:
            gnd_text_labels.append(n_up)
        elif n_up in {"+3V3", "3V3", "3.3V", "+3.3V", "VCC", "VDD", "+5V", "5V", "VBUS", "VBUS_5V"}:
            pwr_text_labels.append(n_up)

    if gnd_text_labels:
        errors.append(
            {
                "code": "SCH-L09",
                "count": len(gnd_text_labels),
                "message": (
                    f"Found {len(gnd_text_labels)} plain-text GND NetLabel(s) ({sorted(set(gnd_text_labels))}); "
                    "ALWAYS connect ground pins directly to standard downward Ground symbols instead of text labels."
                ),
            }
        )
    if len(pwr_text_labels) >= 3:
        errors.append(
            {
                "code": "SCH-L09",
                "count": len(pwr_text_labels),
                "message": (
                    f"Found {len(pwr_text_labels)} plain-text Power NetLabels ({sorted(set(pwr_text_labels))}); "
                    "use standard upward Power symbols (+3V3 / VBUS_5V) instead of raw text stubs."
                ),
            }
        )

    # ------------------------------------------------------------------
    # SCH-L10: Anti-fragmentation local direct-wiring gate
    # Prevent chopping local subcircuits (LDO+caps, EN RC+switch, LED+R, header+pull-up)
    # into isolated 2-pin net-label islands!
    # ------------------------------------------------------------------
    isolated_local_parts: List[str] = []
    if len(comps) >= 6 and segments and any(c.get("pins") for c in comps):
        # Build copper connectivity via union-find over rounded wire endpoints & T-junctions
        parent: Dict[Tuple[int, int], Tuple[int, int]] = {}

        def _snap(x: float, y: float) -> Tuple[int, int]:
            return (int(round(x / 2.0)), int(round(y / 2.0)))

        def _find(a: Tuple[int, int]) -> Tuple[int, int]:
            parent.setdefault(a, a)
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def _union(a: Tuple[int, int], b: Tuple[int, int]) -> None:
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[ra] = rb

        # Collect all segment endpoints + pin points + flag points for T-junction splits
        all_pts: List[Tuple[float, float]] = []
        for _, x1, y1, x2, y2, _ in segments:
            _union(_snap(x1, y1), _snap(x2, y2))
            all_pts.append((x1, y1))
            all_pts.append((x2, y2))
        for c in comps:
            for p in c.get("pins", []):
                all_pts.append((float(p["x"]), float(p["y"])))
        flag_snaps: Dict[Tuple[int, int], str] = {}
        flag_net_by_snap: Dict[Tuple[int, int], str] = {}
        pin_snaps: set = set()
        for c in comps:
            for p in c.get("pins", []):
                pin_snaps.add(_snap(float(p["x"]), float(p["y"])))
        for nf in all_net_flags:
            fx, fy = float(nf.get("x", 0.0)), float(nf.get("y", 0.0))
            kind = str(nf.get("identification", nf.get("kind", ""))).lower()
            net = str(nf.get("net", "")).upper()
            fs = _snap(fx, fy)
            flag_snaps[fs] = "GND" if ("ground" in kind or "GND" in net) else "PWR"
            flag_net_by_snap[fs] = net
            all_pts.append((fx, fy))

        # Union any point lying strictly on an orthogonal wire segment (T-junctions)
        for _, x1, y1, x2, y2, _ in segments:
            s1 = _snap(x1, y1)
            if abs(y1 - y2) < 1e-3:
                xmin, xmax = min(x1, x2) - 2.0, max(x1, x2) + 2.0
                for px, py in all_pts:
                    if abs(py - y1) <= 2.5 and xmin <= px <= xmax:
                        _union(s1, _snap(px, py))
            elif abs(x1 - x2) < 1e-3:
                ymin, ymax = min(y1, y2) - 2.0, max(y1, y2) + 2.0
                for px, py in all_pts:
                    if abs(px - x1) <= 2.5 and ymin <= py <= ymax:
                        _union(s1, _snap(px, py))

        # Map each copper island root -> set of component designators, flag types, and raw power net names touching it
        island_comps: Dict[Tuple[int, int], set] = {}
        island_flags: Dict[Tuple[int, int], set] = {}
        island_pwr_nets: Dict[Tuple[int, int], set] = {}
        floating_flags: List[str] = []
        for fsnap, fkind in flag_snaps.items():
            fnet = flag_net_by_snap.get(fsnap, "")
            if fsnap in parent:
                root = _find(fsnap)
                island_flags.setdefault(root, set()).add(fkind)
                if fnet:
                    island_pwr_nets.setdefault(root, set()).add(fnet)
            elif fsnap not in pin_snaps:
                floating_flags.append(fnet or fkind)
        if floating_flags:
            errors.append(
                {
                    "code": "SCH-L10",
                    "floating_flag_count": len(floating_flags),
                    "floating_flags": floating_flags[:12],
                    "message": (
                        f"Found {len(floating_flags)} floating Power/Ground NetFlag(s) with zero wire or pin attached "
                        f"({floating_flags[:8]}); ALWAYS draw real SCH_PrimitiveWire copper wires connecting power/GND pins to their net flags!"
                    ),
                }
            )
        for c in comps:
            des = str(c.get("designator", c.get("id", "")))
            for p in c.get("pins", []):
                ps = _snap(float(p["x"]), float(p["y"]))
                if ps in parent:
                    root = _find(ps)
                    island_comps.setdefault(root, set()).add(des)
                    pname = str(p.get("name", "")).upper()
                    if des.upper().startswith("USB") and "VBUS" in pname:
                        nets_here = island_pwr_nets.get(root, set())
                        if any(n in {"+3V3", "3V3", "+3.3V", "3.3V"} for n in nets_here):
                            errors.append(
                                {
                                    "code": "SCH-L09",
                                    "target": des,
                                    "nets": sorted(nets_here),
                                    "message": f"CRITICAL POWER SHORT: {des}.{pname} (5V USB VBUS) is directly tied to 3.3V rail ({sorted(nets_here)})! Use distinct 'VBUS_5V' flag on 5V side and '+3V3' only after LDO VOUT.",
                                }
                            )
        for root, nets_here in island_pwr_nets.items():
            has_5v = any(n in {"VBUS", "VBUS_5V", "+5V", "5V"} for n in nets_here)
            has_3v3 = any(n in {"+3V3", "3V3", "+3.3V", "3.3V"} for n in nets_here)
            if has_5v and has_3v3:
                errors.append(
                    {
                        "code": "SCH-L09",
                        "nets": sorted(nets_here),
                        "message": f"CRITICAL POWER SHORT: 5V rail and 3.3V rail are shorted together on the same copper net ({sorted(nets_here)})!",
                    }
                )

        # Check every local passive/switch/LED/transistor (R*, SW*, LED*, D*, Q*)
        local_candidates = []
        for c in comps:
            des = str(c.get("designator", c.get("id", ""))).upper()
            if not c.get("pins"):
                continue
            if not (
                des.startswith("R")
                or des.startswith("SW")
                or des.startswith("LED")
                or des.startswith("D")
                or des.startswith("Q")
                or des.startswith("C")
            ):
                continue
            # Check if any pin shares a copper island with ANOTHER component
            touches_other_comp = False
            pin_flag_kinds = set()
            for p in c.get("pins", []):
                ps = _snap(float(p["x"]), float(p["y"]))
                if ps not in parent:
                    continue
                root = _find(ps)
                if len(island_comps.get(root, set()) - {des}) > 0:
                    touches_other_comp = True
                pin_flag_kinds |= island_flags.get(root, set())
            # Pure decoupling capacitor (one pin PWR flag + one pin GND flag) is standard and exempt
            if des.startswith("C") and {"PWR", "GND"}.issubset(pin_flag_kinds):
                continue
            local_candidates.append(des)
            if not touches_other_comp:
                isolated_local_parts.append(des)
                if des.startswith("LED"):
                    errors.append(
                        {
                            "code": "SCH-L10",
                            "target": des,
                            "message": f"LED {des} is floating with zero direct copper wire to its current-limiting resistor; directly wire R+LED together.",
                        }
                    )

        if len(local_candidates) >= 4 and (
            len(isolated_local_parts) >= 5 or (len(isolated_local_parts) / len(local_candidates)) > 0.45
        ):
            errors.append(
                {
                    "code": "SCH-L10",
                    "isolated_parts": isolated_local_parts,
                    "isolated_ratio": round(len(isolated_local_parts) / len(local_candidates), 2),
                    "message": (
                        f"Schematic is fragmented into disconnected net-label islands ({len(isolated_local_parts)}/{len(local_candidates)} local parts isolated: {isolated_local_parts}); "
                        "directly wire local subcircuits (LDO+caps, EN RC+reset switch, LED+resistor, header+pull-up, transistor+base resistor) with real wires!"
                    ),
                }
            )

    passed = len(errors) == 0
    return {
        "passed": passed,
        "summary": {
            "component_count": len(comps),
            "wire_segment_count": len(segments),
            "zone_box_count": len(zone_rects),
            "title_text_count": len(title_texts),
            "power_flag_count": power_flag_count,
            "ground_flag_count": ground_flag_count,
            "net_label_count": len(net_labels),
            "four_way_cross_count": four_way_crosses,
            "gnd_text_label_count": len(gnd_text_labels),
            "pwr_text_label_count": len(pwr_text_labels),
            "isolated_local_part_count": len(isolated_local_parts),
            "min_component_gap_units": round(min_comp_gap_seen, 1) if min_comp_gap_seen is not None else None,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate schematic layout neatness, modular zoning, orthogonality, and Power/GND compliance."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to schematic geometry snapshot JSON.")
    parser.add_argument("--output", "-o", help="Optional path to write JSON compliance report.")
    parser.add_argument("--grid", type=float, default=10.0, help="Schematic grid unit (default: 10).")
    parser.add_argument("--min-comp-gap", type=float, default=10.0, help="Hard minimum component clearance margin in units (default: 10 = 1 grid).")
    parser.add_argument("--recommended-comp-gap", type=float, default=20.0, help="Recommended component clearance margin in units (default: 20 = 2 grids).")
    parser.add_argument("--strict-zoning", action="store_true", help="Treat components outside zone boxes as errors.")
    args = parser.parse_args(argv)

    in_path = Path(args.input)
    data = json.loads(in_path.read_text(encoding="utf-8"))
    report = check_schematic_layout(
        data,
        grid_unit=args.grid,
        min_comp_gap=args.min_comp_gap,
        recommended_comp_gap=args.recommended_comp_gap,
        strict_zoning=args.strict_zoning,
    )

    out_text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_text + "\n", encoding="utf-8")
    else:
        print(out_text)

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
