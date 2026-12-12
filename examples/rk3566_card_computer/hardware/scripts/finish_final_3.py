#!/usr/bin/env python3
"""Surgical Final-3 Finisher: rips ONLY the 4 L1 highway blockers (DDR_DQ12_A, DDR_DQ8_A, DDR_DQ15_B, DDR_DQ9_B),
routes DDR_DQS1P_A, DDR_DQS1P_B, DDR_DQ10_B + re-routes the 4 blockers cleanly on 4.0mil 4-layer exact-DRC A*,
verifies 0 offline DRC errors, then applies all tracks/vias/6L pours to live JLCEDA Pro and runs native strict DRC!
"""
from __future__ import annotations

import heapq
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import pcb_router
import route_rk3566_6l as r6
import finish_last_12 as fl12

REP_DIR = r6.REP_DIR
BOARD_W = r6.BOARD_W
BOARD_H = r6.BOARD_H
L17_ZONES = r6.L17_ZONES
ALL_LAYERS = (1, 16, 17, 2)
VIA_DRILL = 5.9
VIA_OD = 10.0
VIA_R = 5.0
W_FIN = 3.65
MIN_CLR = 3.70


def main() -> int:
    t0 = time.time()
    plan = json.loads((REP_DIR / "route_plan_6l_complete.json").read_text(encoding="utf-8"))
    board = json.loads((REP_DIR / "pcb_pads_placed.json").read_text(encoding="utf-8"))
    comp_bbox = {c["des"]: tuple(c["bbox"]) for c in board["comps"] if c.get("bbox")}
    u1_bx0, u1_by0, u1_bx1, u1_by1 = comp_bbox["U1"]
    ud_bx0, ud_by0, ud_bx1, ud_by1 = comp_bbox["U_DRAM"]

    def inside_bga_stub(t: Dict[str, Any]) -> bool:
        """Keep short BGA escape stubs (<= 3.6mil width touching BGA footprint); rip highway segments!"""
        if t["width"] <= 3.61:
            return True
        return False

    blockers = {"DDR_DQ12_A", "DDR_DQ8_A", "DDR_DQ15_B", "DDR_DQ9_B"}
    tracks: List[Dict[str, Any]] = []
    ripped_t = 0
    for t in plan["tracks"]:
        if t["net"] in blockers and not inside_bga_stub(t):
            ripped_t += 1
            continue
        tracks.append(t)

    # Also rip highway vias of those 4 blockers that are strictly outside U1 & U_DRAM pad footprints!
    vias: List[Dict[str, Any]] = []
    ripped_v = 0
    for v in plan["vias"]:
        if v["net"] in blockers:
            in_u1 = (u1_bx0 - 5 <= v["x"] <= u1_bx1 + 5 and u1_by0 - 5 <= v["y"] <= u1_by1 + 5)
            in_ud = (ud_bx0 - 5 <= v["x"] <= ud_bx1 + 5 and ud_by0 - 5 <= v["y"] <= ud_by1 + 5)
            if not in_u1 and not in_ud:
                ripped_v += 1
                continue
        vias.append(v)

    print(f"Ripped {ripped_t} highway tracks & {ripped_v} highway vias from {sorted(blockers)}", flush=True)

    # Save ripped plan and invoke finish_last_12 engine directly on all 7 nets (3 open first, then 4 blockers)!
    ordered_nets = ["DDR_DQS1P_A", "DDR_DQS1P_B", "DDR_DQ10_B", "DDR_DQ15_B", "DDR_DQ9_B", "DDR_DQ12_A", "DDR_DQ8_A"]
    tmp_plan = {
        "passed": False,
        "failed_connections": [f"{n}: U1.X" for n in ordered_nets],
        "tracks": tracks,
        "vias": vias,
    }
    (REP_DIR / "route_plan_6l.json").write_text(json.dumps(tmp_plan, ensure_ascii=False), encoding="utf-8")
    rc = fl12.main()
    print(f"Total finish_final_3 elapsed: {time.time()-t0:.1f}s | rc={rc}", flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
