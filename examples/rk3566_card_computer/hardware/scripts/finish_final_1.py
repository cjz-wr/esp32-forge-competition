#!/usr/bin/env python3
"""Connect the FINAL 1 wire (DDR_DQ9_B) by ripping only DDR_DQ10_B + DDR_DM1_B highway tracks,
re-routing all 3 cleanly on 4.0mil 4-layer exact-DRC A*, then applying the 100%-routed 6L board to live JLCEDA Pro + strict DRC!
"""
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import route_rk3566_6l as r6
import finish_last_12 as fl12

REP_DIR = r6.REP_DIR


def main() -> int:
    t0 = time.time()
    plan = json.loads((REP_DIR / "route_plan_6l_complete.json").read_text(encoding="utf-8"))
    board = json.loads((REP_DIR / "pcb_pads_placed.json").read_text(encoding="utf-8"))
    comp_bbox = {c["des"]: tuple(c["bbox"]) for c in board["comps"] if c.get("bbox")}
    u1_bx0, u1_by0, u1_bx1, u1_by1 = comp_bbox["U1"]
    ud_bx0, ud_by0, ud_bx1, ud_by1 = comp_bbox["U_DRAM"]

    blockers = {"DDR_DQ10_B", "DDR_DM1_B"}
    tracks = [t for t in plan["tracks"] if not (t["net"] in blockers and t["width"] > 3.61)]
    vias = []
    for v in plan["vias"]:
        if v["net"] in blockers:
            in_u1 = (u1_bx0 - 5 <= v["x"] <= u1_bx1 + 5 and u1_by0 - 5 <= v["y"] <= u1_by1 + 5)
            in_ud = (ud_bx0 - 5 <= v["x"] <= ud_bx1 + 5 and ud_by0 - 5 <= v["y"] <= ud_by1 + 5)
            if not in_u1 and not in_ud:
                continue
        vias.append(v)

    ordered = ["DDR_DQ9_B", "DDR_DQ10_B", "DDR_DM1_B"]
    tmp_plan = {
        "passed": False,
        "failed_connections": [f"{n}: U1.X" for n in ordered],
        "tracks": tracks,
        "vias": vias,
    }
    (REP_DIR / "route_plan_6l.json").write_text(json.dumps(tmp_plan, ensure_ascii=False), encoding="utf-8")
    rc = fl12.main()
    print(f"Total finish_final_1 elapsed: {time.time()-t0:.1f}s | rc={rc}", flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
