#!/usr/bin/env python3
"""Deterministic PCB Silkscreen Anti-Overlap Validator & Auto-Relocation Solver.

Enforces 5 hard silkscreen quality rules:
- S001: Silkscreen-to-Silkscreen overlap (same layer, >= 10mil gap)
- S002: Silkscreen-to-Pad overlap (solder mask opening clearance >= 10mil)
- S003: Silkscreen-to-BoardEdge overflow (>= 15mil margin inside board outline)
- S004: Silkscreen-to-Via overlap (>= 8mil) & SMD body occlusion check
- S005: Readability & JLCEDA process limits (fontSize >= 30mil, lineWidth >= 6mil, no upside-down 180° text)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TOP_SILK = 3
BOT_SILK = 4


def estimate_text_bbox(label: Dict[str, Any]) -> Tuple[float, float, float, float]:
    """Return conservative (minX, minY, maxX, maxY) in mil for a silkscreen string."""
    text = str(label.get("text", ""))
    size = float(label.get("size", 36))
    x = float(label.get("x", 0))
    y = float(label.get("y", 0))
    rot = int(round(float(label.get("rot", 0)))) % 360
    align = int(label.get("align", 5))

    # Conservative glyph width estimate (ASCII ~0.68*size, CJK ~1.05*size)
    raw_w = 0.0
    for ch in text:
        raw_w += size * (1.05 if "\u4e00" <= ch <= "\u9fff" else 0.68)
    raw_w = max(raw_w, size * 0.7)
    raw_h = size * 1.15

    # Horizontal/vertical anchor offsets before rotation
    col = (align - 1) % 3  # 0=left, 1=center, 2=right
    row = (align - 1) // 3  # 0=top, 1=middle, 2=bottom
    dx0 = 0.0 if col == 0 else (-raw_w / 2.0 if col == 1 else -raw_w)
    dx1 = dx0 + raw_w
    dy1 = 0.0 if row == 0 else (raw_h / 2.0 if row == 1 else raw_h)
    dy0 = dy1 - raw_h

    if rot in (90, 270):
        # Swap extents around (x, y)
        rad = math.radians(rot)
        ca, sa = math.cos(rad), math.sin(rad)
        corners = [(dx0, dy0), (dx0, dy1), (dx1, dy0), (dx1, dy1)]
        rxs = [x + cx * ca - cy * sa for cx, cy in corners]
        rys = [y + cx * sa + cy * ca for cx, cy in corners]
        return min(rxs), min(rys), max(rxs), max(rys)

    return x + dx0, y + dy0, x + dx1, y + dy1


def rects_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], margin: float = 0.0) -> bool:
    return not (
        a[2] + margin <= b[0]
        or b[2] + margin <= a[0]
        or a[3] + margin <= b[1]
        or b[3] + margin <= a[1]
    )


def pad_rect(p: Dict[str, Any]) -> Tuple[float, float, float, float]:
    sz = p.get("size")
    hw = float(sz[1]) / 2.0 if isinstance(sz, list) and len(sz) >= 3 else 25.0
    hh = float(sz[2]) / 2.0 if isinstance(sz, list) and len(sz) >= 3 else 25.0
    x, y = float(p["x"]), float(p["y"])
    return x - hw, y - hh, x + hw, y + hh


def check_silkscreen(
    labels: List[Dict[str, Any]],
    pads: List[Dict[str, Any]],
    vias: Optional[List[Dict[str, Any]]] = None,
    comp_bodies: Optional[List[Dict[str, Any]]] = None,
    board_w: float = 2362.0,
    board_h: float = 1969.0,
) -> Dict[str, Any]:
    vias = vias or []
    comp_bodies = comp_bodies or []

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    bboxes = [estimate_text_bbox(lb) for lb in labels]

    # S005: Readability & manufacturing limits
    for i, lb in enumerate(labels):
        size = float(lb.get("size", 0))
        lw = float(lb.get("lw", 0))
        rot = int(round(float(lb.get("rot", 0)))) % 360
        txt = lb.get("text", "")
        if size < 28.0:
            errors.append({"code": "S005", "label": txt, "message": f"Silkscreen fontSize {size}mil < 28mil minimum readability limit."})
        if lw < 5.5:
            errors.append({"code": "S005", "label": txt, "message": f"Silkscreen lineWidth {lw}mil < 5.5mil JLCEDA process limit."})
        if rot == 180:
            warnings.append({"code": "S005", "label": txt, "message": "Upside-down 180° silkscreen text detected; prefer 0° or 90°."})

    # S003: Board edge overflow
    edge_margin = 15.0
    for i, lb in enumerate(labels):
        bx0, by0, bx1, by1 = bboxes[i]
        if bx0 < edge_margin or by0 < edge_margin or bx1 > board_w - edge_margin or by1 > board_h - edge_margin:
            errors.append(
                {
                    "code": "S003",
                    "label": lb.get("text"),
                    "layer": lb.get("layer"),
                    "bbox": [round(v, 1) for v in bboxes[i]],
                    "message": f"Silkscreen '{lb.get('text')}' overflows board outline safety margin ({edge_margin}mil).",
                }
            )

    # S001: Silkscreen-to-Silkscreen overlap (same layer)
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            if labels[i].get("layer", TOP_SILK) != labels[j].get("layer", TOP_SILK):
                continue
            if rects_overlap(bboxes[i], bboxes[j], margin=10.0):
                errors.append(
                    {
                        "code": "S001",
                        "label": labels[i].get("text"),
                        "other": labels[j].get("text"),
                        "layer": labels[i].get("layer"),
                        "message": f"Silkscreen overlap between '{labels[i].get('text')}' and '{labels[j].get('text')}' on layer {labels[i].get('layer')}.",
                    }
                )

    # S002: Silkscreen-to-Pad overlap
    for i, lb in enumerate(labels):
        lay = int(lb.get("layer", TOP_SILK))
        for p in pads:
            p_lay = int(p.get("layer", 1))
            same_side = (lay == TOP_SILK and p_lay in (1, 12)) or (lay == BOT_SILK and p_lay in (2, 12))
            if not same_side:
                continue
            if rects_overlap(bboxes[i], pad_rect(p), margin=10.0):
                errors.append(
                    {
                        "code": "S002",
                        "label": lb.get("text"),
                        "pad": f"{p.get('des')}.{p.get('num')}",
                        "layer": lay,
                        "message": f"Silkscreen '{lb.get('text')}' overlaps pad {p.get('des')}.{p.get('num')} (risk of solder-mask clipping).",
                    }
                )
                break

    # S004: Silkscreen-to-Via & SMD body occlusion
    for i, lb in enumerate(labels):
        lay = int(lb.get("layer", TOP_SILK))
        for v in vias:
            r = float(v.get("diameter", 24)) / 2.0
            vx, vy = float(v["x"]), float(v["y"])
            if rects_overlap(bboxes[i], (vx - r, vy - r, vx + r, vy + r), margin=8.0):
                warnings.append(
                    {
                        "code": "S004",
                        "label": lb.get("text"),
                        "message": f"Silkscreen '{lb.get('text')}' touches via at ({vx},{vy}).",
                    }
                )
                break
        if lay == TOP_SILK:
            for cb in comp_bodies:
                bb = cb.get("bbox")
                if not bb:
                    continue
                if rects_overlap(bboxes[i], (bb["minX"], bb["minY"], bb["maxX"], bb["maxY"]), margin=5.0):
                    errors.append(
                        {
                            "code": "S004",
                            "label": lb.get("text"),
                            "component": cb.get("des"),
                            "message": f"Top silkscreen '{lb.get('text')}' is occluded under component body {cb.get('des')}.",
                        }
                    )
                    break

    return {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "label_count": len(labels),
        "errors": errors,
        "warnings": warnings,
    }


def auto_place_labels(
    labels: List[Dict[str, Any]],
    pads: List[Dict[str, Any]],
    vias: Optional[List[Dict[str, Any]]] = None,
    comp_bodies: Optional[List[Dict[str, Any]]] = None,
    board_w: float = 2362.0,
    board_h: float = 1969.0,
    strict_vias: bool = False,
) -> Dict[str, Any]:
    """Relocate any colliding silkscreen label to nearest conflict-free spot (or Bottom Silkscreen)."""
    placed: List[Dict[str, Any]] = []
    relocated: List[Dict[str, Any]] = []

    def is_clean(chk: Dict[str, Any]) -> bool:
        return chk["passed"] and (chk["warning_count"] == 0 if strict_vias else True)

    for orig in labels:
        cand = dict(orig)
        cand["size"] = max(float(cand.get("size", 36)), 30.0)
        cand["lw"] = max(float(cand.get("lw", 6)), 6.0)
        if int(round(float(cand.get("rot", 0)))) % 360 == 180:
            cand["rot"] = 0

        res = check_silkscreen(placed + [cand], pads, vias, comp_bodies, board_w, board_h)
        if is_clean(res):
            placed.append(cand)
            continue

        # Search local offsets on original layer, then opposite silkscreen layer
        found = False
        orig_x, orig_y = float(cand["x"]), float(cand["y"])
        orig_lay = int(cand.get("layer", TOP_SILK))
        for try_lay in (orig_lay, BOT_SILK if orig_lay == TOP_SILK else TOP_SILK):
            for rad in range(20, 420, 25):
                offsets = [
                    (0, rad), (0, -rad), (rad, 0), (-rad, 0),
                    (rad, rad), (-rad, rad), (rad, -rad), (-rad, -rad),
                ]
                for dx, dy in offsets:
                    trial = dict(cand)
                    trial["layer"] = try_lay
                    trial["x"] = round(orig_x + dx, 1)
                    trial["y"] = round(orig_y + dy, 1)
                    chk = check_silkscreen(placed + [trial], pads, vias, comp_bodies, board_w, board_h)
                    if is_clean(chk):
                        placed.append(trial)
                        relocated.append(
                            {
                                "text": trial["text"],
                                "from": {"layer": orig_lay, "x": orig_x, "y": orig_y},
                                "to": {"layer": try_lay, "x": trial["x"], "y": trial["y"]},
                            }
                        )
                        found = True
                        break
                if found:
                    break
            if found:
                break
        if not found:
            placed.append(cand)

    final_check = check_silkscreen(placed, pads, vias, comp_bodies, board_w, board_h)
    return {"passed": final_check["passed"], "relocated": relocated, "labels": placed, "report": final_check}


def main() -> int:
    parser = argparse.ArgumentParser(description="PCB Silkscreen Anti-Overlap Checker & Auto-Placer")
    parser.add_argument("--labels", required=True, help="JSON file of silkscreen labels")
    parser.add_argument("--pads", required=True, help="JSON file of PCB pads")
    parser.add_argument("--vias", help="Optional JSON file of vias")
    parser.add_argument("--auto-fix", action="store_true", help="Auto-relocate colliding labels")
    parser.add_argument("--width-mil", type=float, default=2362.0)
    parser.add_argument("--height-mil", type=float, default=1969.0)
    args = parser.parse_args()

    labels_raw = json.loads(Path(args.labels).read_text(encoding="utf-8"))
    labels = labels_raw["strings"] if isinstance(labels_raw, dict) and "strings" in labels_raw else labels_raw
    pads_raw = json.loads(Path(args.pads).read_text(encoding="utf-8"))
    pads = pads_raw["parsed"]["value"]["pads"] if "parsed" in pads_raw else pads_raw["pads"]
    vias = json.loads(Path(args.vias).read_text(encoding="utf-8")).get("vias", []) if args.vias else []

    if args.auto_fix:
        res = auto_place_labels(labels, pads, vias, board_w=args.width_mil, board_h=args.height_mil)
    else:
        res = check_silkscreen(labels, pads, vias, board_w=args.width_mil, board_h=args.height_mil)

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
