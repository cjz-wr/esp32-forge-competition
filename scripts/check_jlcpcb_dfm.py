#!/usr/bin/env python3
"""Unified JLCPCB DFM & Free-Prototype Compliance Aggregator.

Combines:
- Board outline & 100x100mm JLCPCB free-prototype window check (R015)
- PCB trace width, via annular ring, power trunk width, edge clearance,
  3D module physical envelope, and SMT/hand-solder component spacing (PCB-Q01..Q10)
- Top/Bottom silkscreen manufacturability & non-overlap checks (S001..S005)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pcb_layout_checker import check_pcb_layout
from silkscreen_checker import check_silkscreen


def run_jlcpcb_dfm(
    *,
    pcb_data: Optional[Dict[str, Any]] = None,
    silk_data: Optional[Dict[str, Any]] = None,
    board_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    sections: Dict[str, Any] = {}

    if board_config:
        w_mm = float(board_config.get("width_mm", 0.0))
        h_mm = float(board_config.get("height_mm", 0.0))
        free_proto = bool(board_config.get("free_prototype_eligible", True))
        layers = int(board_config.get("layers", 2))
        sections["board_window"] = {
            "width_mm": w_mm,
            "height_mm": h_mm,
            "layers": layers,
            "free_prototype_eligible": free_proto,
            "within_100x100mm": w_mm <= 100.0 and h_mm <= 100.0,
        }
        if free_proto and (w_mm > 100.0 or h_mm > 100.0):
            errors.append(
                {
                    "code": "DFM-R015",
                    "message": f"Board {w_mm}x{h_mm}mm exceeds JLCPCB 100x100mm free-prototype window.",
                }
            )
        elif free_proto and (w_mm > 99.0 or h_mm > 99.0):
            warnings.append(
                {
                    "code": "DFM-R015",
                    "message": f"Board {w_mm}x{h_mm}mm is within 1mm of the 100x100mm limit; recommend <= 99x99mm.",
                }
            )

    if pcb_data:
        pcb_in = dict(pcb_data)
        if board_config:
            if "layer_count" not in pcb_in and "layers" not in pcb_in and board_config.get("layers"):
                pcb_in["layer_count"] = int(board_config["layers"])
            if "board_w" not in pcb_in and float(board_config.get("width_mm", 0) or 0) > 0:
                pcb_in["board_w"] = round(float(board_config["width_mm"]) * 39.3701, 1)
            if "board_h" not in pcb_in and float(board_config.get("height_mm", 0) or 0) > 0:
                pcb_in["board_h"] = round(float(board_config["height_mm"]) * 39.3701, 1)
        pcb_rep = check_pcb_layout(pcb_in)
        sections["pcb_layout"] = pcb_rep["summary"]
        errors.extend(pcb_rep["errors"])
        warnings.extend(pcb_rep["warnings"])

    if silk_data:
        silk_rep = check_silkscreen(
            silk_data.get("labels", silk_data.get("silkscreens", [])),
            silk_data.get("pads", []),
            board_w=float(silk_data.get("board_w", 2362.0)),
            board_h=float(silk_data.get("board_h", 1969.0)),
        )
        sections["silkscreen"] = {
            "passed": silk_rep["passed"],
            "error_count": len(silk_rep["errors"]),
            "warning_count": len(silk_rep.get("warnings", [])),
        }
        errors.extend(silk_rep["errors"])
        warnings.extend(silk_rep.get("warnings", []))

    return {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "sections": sections,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run unified JLCPCB DFM compliance checks")
    parser.add_argument("--pcb", help="Path to PCB geometry JSON")
    parser.add_argument("--silk", help="Path to silkscreen geometry JSON")
    parser.add_argument("--board-config", help="Path to spec/board_config.json")
    parser.add_argument("--output", "-o", help="Optional output JSON report path")
    args = parser.parse_args(argv)

    pcb_d = json.loads(Path(args.pcb).read_text(encoding="utf-8")) if args.pcb else None
    silk_d = json.loads(Path(args.silk).read_text(encoding="utf-8")) if args.silk else None
    bc_d = json.loads(Path(args.board_config).read_text(encoding="utf-8")) if args.board_config else None

    rep = run_jlcpcb_dfm(pcb_data=pcb_d, silk_data=silk_d, board_config=bc_d)
    out_txt = json.dumps(rep, ensure_ascii=False, indent=2)
    if args.output:
        p = Path(args.output)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(out_txt + "\n", encoding="utf-8")
    else:
        print(out_txt)
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
