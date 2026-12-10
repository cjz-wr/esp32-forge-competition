#!/usr/bin/env python3
"""Offline 0.2s Schematic Blueprint Auto-Fitter & Collision Inspector (Weak-Model Guard).

Reads `sch_blueprint.json` + live `pins.json` (dumped by `sch_builder.py place`) to compute every
component's REAL JLCEDA Pro symbol bounding box, then:
  - Detects components poking outside their solid blue zone boxes (e.g., U1 protruding above zone)
  - Detects component-to-component overlaps or tight crowding (< min_gap)
  - Detects zone-to-zone overlap, sheet overflow, and title-block collisions
  - With `--auto-fit`: cleanly expands/reflows zone boxes to snugly wrap real component bboxes with
    generous margins, keeps >= 20-unit corridors, upgrades sheet_size to A3 if needed, and writes back
    a spotless `sch_blueprint.json` ready for `sch_builder.py wire`!
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SHEET_USABLE = {
    "A4": (30.0, 30.0, 1140.0, 795.0),
    "A3": (30.0, 30.0, 1625.0, 1140.0),
}
TITLE_BLOCK = {
    "A4": (660.0, 25.0, 1145.0, 185.0),
    "A3": (1145.0, 25.0, 1630.0, 185.0),
}


def _snap10(v: float) -> float:
    return round(v / 10.0) * 10.0


def _rects_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], margin: float = 0.0) -> bool:
    return not (a[2] + margin <= b[0] or b[2] + margin <= a[0] or a[3] + margin <= b[1] or b[3] + margin <= a[1])


def _real_comp_bboxes(pins_data: Dict[str, Any], pad: float = 15.0) -> Dict[str, Tuple[float, float, float, float]]:
    bboxes: Dict[str, Tuple[float, float, float, float]] = {}
    for c in pins_data.get("components", []):
        ref = str(c.get("ref", ""))
        pins = c.get("pins", [])
        cx, cy = float(c.get("x", 0.0)), float(c.get("y", 0.0))
        if pins:
            xs = [float(p["x"]) for p in pins]
            ys = [float(p["y"]) for p in pins]
            bboxes[ref] = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
        else:
            bboxes[ref] = (cx - 25.0, cy - 25.0, cx + 25.0, cy + 25.0)
    return bboxes


def _zone_rect(z: Dict[str, Any]) -> Tuple[float, float, float, float]:
    x, y, w, h = float(z["x"]), float(z["y"]), float(z["w"]), float(z["h"])
    return (x, y - h, x + w, y)


def _assign_components_to_zones(
    comp_bboxes: Dict[str, Tuple[float, float, float, float]],
    zones: List[Dict[str, Any]],
) -> Dict[int, List[str]]:
    buckets: Dict[int, List[str]] = {i: [] for i in range(len(zones))}
    if not zones:
        return buckets
    zrects = [_zone_rect(z) for z in zones]
    for ref, bb in comp_bboxes.items():
        cx = (bb[0] + bb[2]) / 2.0
        cy = (bb[1] + bb[3]) / 2.0
        chosen = None
        for idx, zr in enumerate(zrects):
            if zr[0] <= cx <= zr[2] and zr[1] <= cy <= zr[3]:
                chosen = idx
                break
        if chosen is None:
            best_d = float("inf")
            for idx, zr in enumerate(zrects):
                dx = max(zr[0] - cx, 0.0, cx - zr[2])
                dy = max(zr[1] - cy, 0.0, cy - zr[3])
                d = math.hypot(dx, dy)
                if d < best_d:
                    best_d = d
                    chosen = idx
        if chosen is not None:
            buckets[chosen].append(ref)
    return buckets


def inspect_blueprint_geometry(
    bp: Dict[str, Any],
    pins_data: Dict[str, Any],
    *,
    min_comp_gap: float = 20.0,
) -> Dict[str, Any]:
    sheet_size = str(bp.get("sheet_size", pins_data.get("sheet_size", "A3" if len(bp.get("components", [])) >= 10 else "A4"))).upper()
    if sheet_size not in SHEET_USABLE:
        sheet_size = "A3"
    sb = SHEET_USABLE[sheet_size]
    tb = TITLE_BLOCK[sheet_size]

    bboxes = _real_comp_bboxes(pins_data, pad=10.0)
    zones = bp.get("zones", [])
    zrects = [_zone_rect(z) for z in zones]
    buckets = _assign_components_to_zones(bboxes, zones)

    issues: List[Dict[str, Any]] = []

    # 1. Component protruding outside its assigned zone box
    for zidx, refs in buckets.items():
        zr = zrects[zidx]
        for ref in refs:
            bb = bboxes[ref]
            if bb[0] < zr[0] + 5.0 or bb[1] < zr[1] + 5.0 or bb[2] > zr[2] - 5.0 or bb[3] > zr[3] - 35.0:
                issues.append({
                    "code": "ZONE_PROTRUSION",
                    "component": ref,
                    "zone_index": zidx,
                    "zone_title": zones[zidx].get("title", f"Zone#{zidx + 1}"),
                    "comp_bbox": [round(v, 1) for v in bb],
                    "zone_bbox": [round(v, 1) for v in zr],
                    "message": f"Component {ref} protrudes outside or crowds the title of zone '{zones[zidx].get('title', zidx + 1)}'.",
                })

    # 2. Component-to-component overlaps / crowding
    refs_list = sorted(bboxes.keys())
    for i in range(len(refs_list)):
        for j in range(i + 1, len(refs_list)):
            r1, r2 = refs_list[i], refs_list[j]
            if _rects_overlap(bboxes[r1], bboxes[r2], margin=min_comp_gap / 2.0):
                issues.append({
                    "code": "COMP_CROWDED",
                    "pair": [r1, r2],
                    "message": f"Components {r1} and {r2} overlap or are closer than {min_comp_gap} units.",
                })

    # 3. Zone-to-zone overlaps
    for i in range(len(zrects)):
        for j in range(i + 1, len(zrects)):
            if _rects_overlap(zrects[i], zrects[j], margin=10.0):
                issues.append({
                    "code": "ZONE_OVERLAP",
                    "zones": [i, j],
                    "message": f"Zone boxes #{i + 1} and #{j + 1} overlap or lack >= 20-unit corridor.",
                })

    # 4. Sheet bounds & title block collisions
    for ref, bb in bboxes.items():
        if bb[0] < sb[0] or bb[1] < sb[1] or bb[2] > sb[2] or bb[3] > sb[3]:
            issues.append({"code": "SHEET_OVERFLOW", "target": ref, "sheet_size": sheet_size, "message": f"Component {ref} overflows {sheet_size} sheet bounds."})
        if _rects_overlap(bb, tb, margin=10.0):
            issues.append({"code": "TITLE_BLOCK_HIT", "target": ref, "message": f"Component {ref} collides with {sheet_size} title block."})
    for idx, zr in enumerate(zrects):
        if zr[0] < sb[0] or zr[1] < sb[1] or zr[2] > sb[2] or zr[3] > sb[3]:
            issues.append({"code": "SHEET_OVERFLOW", "target": f"Zone#{idx + 1}", "sheet_size": sheet_size, "message": f"Zone #{idx + 1} overflows {sheet_size} sheet bounds."})
        if _rects_overlap(zr, tb, margin=5.0):
            issues.append({"code": "TITLE_BLOCK_HIT", "target": f"Zone#{idx + 1}", "message": f"Zone #{idx + 1} collides with {sheet_size} title block."})

    return {
        "passed": len(issues) == 0,
        "sheet_size": sheet_size,
        "component_count": len(bboxes),
        "zone_count": len(zones),
        "issue_count": len(issues),
        "issues": issues,
    }


def autofit_blueprint(bp: Dict[str, Any], pins_data: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Snap components to 10-unit grid, expand/reflow zone boxes cleanly around real pin bboxes, and upgrade to A3."""
    fixed = json.loads(json.dumps(bp))
    actions: List[str] = []

    # 0. Snap any off-grid (e.g. .5 half-grid) component x/y coordinates to 10-unit grid (eliminates SCH-L01 warnings!)
    snapped_refs: List[str] = []
    for comp in fixed.get("components", []):
        if "x" in comp and "y" in comp:
            ox, oy = float(comp["x"]), float(comp["y"])
            nx, ny = _snap10(ox), _snap10(oy)
            if abs(nx - ox) > 1e-6 or abs(ny - oy) > 1e-6:
                comp["x"] = nx
                comp["y"] = ny
                snapped_refs.append(str(comp.get("ref", "?")))
    if snapped_refs:
        actions.append(f"Snapped {len(snapped_refs)} off-grid component(s) to 10-unit grid: {', '.join(snapped_refs)}.")

    bboxes = _real_comp_bboxes(pins_data, pad=10.0)
    zones = fixed.get("zones", [])
    if not zones or not bboxes:
        return fixed, actions

    buckets = _assign_components_to_zones(bboxes, zones)

    # 1. Expand each zone box to comfortably wrap every member component (+80 top for title & VBUS flags, +95 left for dynamic left-labels & outer power rails, +80 right for net labels, +45 bottom)
    for zidx, refs in buckets.items():
        if not refs:
            continue
        z = zones[zidx]
        old_r = _zone_rect(z)
        min_x = min(bboxes[r][0] for r in refs) - 95.0
        min_y = min(bboxes[r][1] for r in refs) - 35.0
        max_x = max(bboxes[r][2] for r in refs) + 80.0
        max_y = max(bboxes[r][3] for r in refs) + 80.0

        new_x0 = _snap10(min(old_r[0], min_x))
        new_y0 = _snap10(min(old_r[1], min_y))
        new_x1 = _snap10(max(old_r[2], max_x))
        new_y1 = _snap10(max(old_r[3], max_y))

        new_x0 = max(40.0, new_x0)
        new_y0 = max(40.0, new_y0)

        if (new_x0, new_y0, new_x1, new_y1) != old_r:
            z["x"] = new_x0
            z["y"] = new_y1
            z["w"] = max(100.0, new_x1 - new_x0)
            z["h"] = max(100.0, new_y1 - new_y0)
            actions.append(f"Expanded zone #{zidx + 1} ('{z.get('title', '')}') to x={z['x']}, y={z['y']}, w={z['w']}, h={z['h']} to wrap {len(refs)} components cleanly.")

    # 2. Trim overlapping edges between neighboring zones where safe (leaving >= 20-unit corridor)
    corridor = 20.0
    for i in range(len(zones)):
        for j in range(i + 1, len(zones)):
            ri = _zone_rect(zones[i])
            rj = _zone_rect(zones[j])
            if not _rects_overlap(ri, rj, margin=corridor / 2.0):
                continue
            ov_x = min(ri[2], rj[2]) - max(ri[0], rj[0])
            ov_y = min(ri[3], rj[3]) - max(ri[1], rj[1])
            if ov_x <= ov_y:
                # Split horizontally along midpoint
                left_idx, right_idx = (i, j) if ri[0] <= rj[0] else (j, i)
                rl, rr = _zone_rect(zones[left_idx]), _zone_rect(zones[right_idx])
                mid = _snap10((rl[2] + rr[0]) / 2.0)
                new_lw = max(80.0, mid - corridor / 2.0 - rl[0])
                new_rx = mid + corridor / 2.0
                new_rw = max(80.0, rr[2] - new_rx)
                zones[left_idx]["w"] = new_lw
                zones[right_idx]["x"] = new_rx
                zones[right_idx]["w"] = new_rw
                actions.append(f"Separated horizontally overlapping zones #{left_idx + 1} and #{right_idx + 1} with {corridor}-unit corridor.")
            else:
                # Split vertically along midpoint (remember y is top edge, y-h is bottom edge)
                top_idx, bot_idx = (i, j) if ri[3] >= rj[3] else (j, i)
                rt, rb = _zone_rect(zones[top_idx]), _zone_rect(zones[bot_idx])
                mid = _snap10((rt[1] + rb[3]) / 2.0)
                new_th = max(80.0, rt[3] - (mid + corridor / 2.0))
                new_by = mid - corridor / 2.0
                new_bh = max(80.0, new_by - rb[1])
                zones[top_idx]["h"] = new_th
                zones[bot_idx]["y"] = new_by
                zones[bot_idx]["h"] = new_bh
                actions.append(f"Separated vertically overlapping zones #{top_idx + 1} and #{bot_idx + 1} with {corridor}-unit corridor.")

    # 3. Auto-upgrade A4 -> A3 if any zone or component exceeds A4 bounds or hits A4 title block
    max_x_all = max([_zone_rect(z)[2] for z in zones] + [bb[2] for bb in bboxes.values()])
    max_y_all = max([_zone_rect(z)[3] for z in zones] + [bb[3] for bb in bboxes.values()])
    cur_size = str(fixed.get("sheet_size", "A4")).upper()
    if cur_size == "A4" and (max_x_all > SHEET_USABLE["A4"][2] or max_y_all > SHEET_USABLE["A4"][3] or len(bboxes) >= 10):
        fixed["sheet_size"] = "A3"
        tb = fixed.setdefault("title_block", {})
        tb["Size"] = "A3"
        actions.append("Auto-upgraded sheet_size and title_block.Size from A4 to A3 to fit layout cleanly.")
    else:
        tb = fixed.setdefault("title_block", {})
        tb["Size"] = cur_size

    # 4. Clamp zones cleanly inside sheet usable area & above title block
    sb = SHEET_USABLE.get(fixed.get("sheet_size", "A3"), SHEET_USABLE["A3"])
    tb_rect = TITLE_BLOCK.get(fixed.get("sheet_size", "A3"), TITLE_BLOCK["A3"])
    for zidx, z in enumerate(zones):
        r = _zone_rect(z)
        if r[2] > sb[2]:
            z["w"] = _snap10(max(80.0, sb[2] - z["x"]))
            actions.append(f"Clamped zone #{zidx + 1} right edge inside {fixed.get('sheet_size', 'A3')} border.")
        if r[3] > sb[3]:
            diff = r[3] - sb[3]
            z["y"] = _snap10(sb[3])
            z["h"] = _snap10(max(80.0, z["h"] - diff))
            actions.append(f"Clamped zone #{zidx + 1} top edge inside {fixed.get('sheet_size', 'A3')} border.")
        r = _zone_rect(z)
        if _rects_overlap(r, tb_rect, margin=5.0) and r[3] > tb_rect[3] + 60.0:
            z["h"] = _snap10(r[3] - (tb_rect[3] + 15.0))
            actions.append(f"Raised zone #{zidx + 1} bottom edge above title block.")

    return fixed, actions


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Offline 0.2s Schematic Blueprint Auto-Fitter & Collision Inspector")
    parser.add_argument("--blueprint", required=True, help="Path to sch_blueprint.json")
    parser.add_argument("--pins", required=True, help="Path to live pins.json dumped by sch_builder.py place")
    parser.add_argument("--auto-fit", action="store_true", help="Automatically expand/reflow zone boxes & upgrade A3")
    parser.add_argument("--out", help="Output path for fixed blueprint (defaults to overwriting --blueprint when --auto-fit is set)")
    args = parser.parse_args(argv)

    bp_path = Path(args.blueprint)
    bp = json.loads(bp_path.read_text(encoding="utf-8"))
    pins_data = json.loads(Path(args.pins).read_text(encoding="utf-8"))

    before = inspect_blueprint_geometry(bp, pins_data)
    if not args.auto_fit:
        print(json.dumps({"mode": "inspect", **before}, ensure_ascii=False, indent=2))
        return 0 if before["passed"] else 1

    fixed_bp, actions = autofit_blueprint(bp, pins_data)
    after = inspect_blueprint_geometry(fixed_bp, pins_data)
    out_path = Path(args.out) if args.out else bp_path
    out_path.write_text(json.dumps(fixed_bp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "mode": "auto-fit",
        "out": str(out_path),
        "actions": actions,
        "before_issues": before["issue_count"],
        "after_issues": after["issue_count"],
        "passed": after["passed"],
        "remaining_issues": after["issues"],
    }, ensure_ascii=False, indent=2))
    return 0 if after["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
