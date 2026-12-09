#!/usr/bin/env python3
"""Unit tests for scripts/pcb_layout_checker.py."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.pcb_layout_checker import check_pcb_layout, main


def _clean_pcb() -> dict:
    return {
        "board_w": 2362.0,
        "board_h": 1969.0,
        "antenna_keepout_y": 1650.0,
        "components": [
            {"des": "U1", "x": 1180, "y": 1320, "rot": 0},
            {"des": "USB1", "x": 1180, "y": 165, "rot": 0},
            {"des": "C2", "x": 680, "y": 1560, "rot": 0},
            {"des": "R1", "x": 820, "y": 260, "rot": 0},
        ],
        "pads": [
            {"des": "U1", "num": "3", "net": "SIG1", "x": 800, "y": 1200},
            {"des": "R1", "num": "1", "net": "SIG1", "x": 1000, "y": 1000},
        ],
        "tracks": [
            # Smooth 45-degree chamfered path: (800,1200)->(980,1200)->(1000,1180)->(1000,1000)
            {"net": "SIG1", "layer": 1, "x1": 800, "y1": 1200, "x2": 980, "y2": 1200, "width": 8.0},
            {"net": "SIG1", "layer": 1, "x1": 980, "y1": 1200, "x2": 1000, "y2": 1180, "width": 8.0},
            {"net": "SIG1", "layer": 1, "x1": 1000, "y1": 1180, "x2": 1000, "y2": 1000, "width": 8.0},
        ],
        "vias": [
            {"net": "GND", "x": 700, "y": 1500, "hole": 12, "diameter": 24},
        ],
        "decoupling_pairs": [
            {"cap": "C2", "ic": "U1", "max_dist_mil": 600},
        ],
    }


class TestPcbLayoutChecker(unittest.TestCase):
    def test_clean_45_degree_pcb_passes(self) -> None:
        rep = check_pcb_layout(_clean_pcb())
        self.assertTrue(rep["passed"], rep)
        self.assertEqual(rep["summary"]["right_angle_90_bends"], 0)
        self.assertEqual(rep["summary"]["acute_bends"], 0)
        self.assertEqual(rep["summary"]["obtuse_45_bends"], 2)
        self.assertEqual(rep["summary"]["warning_count"], 0)

    def test_q01_rejects_90_degree_and_acute_bends(self) -> None:
        d = _clean_pcb()
        d["tracks"] = [
            {"net": "SIG1", "layer": 1, "x1": 800, "y1": 1200, "x2": 1000, "y2": 1200, "width": 8.0},
            {"net": "SIG1", "layer": 1, "x1": 1000, "y1": 1200, "x2": 1000, "y2": 1000, "width": 8.0},
            {"net": "SIG2", "layer": 1, "x1": 500, "y1": 500, "x2": 600, "y2": 500, "width": 8.0},
            {"net": "SIG2", "layer": 1, "x1": 600, "y1": 500, "x2": 550, "y2": 550, "width": 8.0},
        ]
        rep = check_pcb_layout(d)
        self.assertFalse(rep["passed"])
        self.assertEqual(rep["summary"]["right_angle_90_bends"], 1)
        self.assertEqual(rep["summary"]["acute_bends"], 1)

    def test_q02_q05_q06_detect_antenna_intrusion_upside_down_and_thin_track(self) -> None:
        d = _clean_pcb()
        d["vias"].append({"net": "SIG1", "x": 1100, "y": 1750, "hole": 12, "diameter": 24})
        d["components"][3]["rot"] = 180
        d["tracks"][0]["width"] = 4.0
        rep = check_pcb_layout(d)
        self.assertFalse(rep["passed"])
        err_codes = {e["code"] for e in rep["errors"]}
        warn_codes = {w["code"] for w in rep["warnings"]}
        self.assertIn("PCB-Q02", err_codes)
        self.assertIn("PCB-Q06", err_codes)
        self.assertIn("PCB-Q05", warn_codes)

    def test_q07_q08_detect_thin_power_trunk_and_board_edge_violation(self) -> None:
        d = _clean_pcb()
        # Long thin +3V3 trunk (width 10mil < 12mil min) + track only 5mil from left board edge
        d["tracks"].append({"net": "+3V3", "layer": 1, "x1": 200, "y1": 500, "x2": 500, "y2": 500, "width": 10.0})
        d["tracks"].append({"net": "SIG_EDGE", "layer": 1, "x1": 8, "y1": 400, "x2": 8, "y2": 600, "width": 8.0})
        rep = check_pcb_layout(d)
        self.assertFalse(rep["passed"])
        err_codes = {e["code"] for e in rep["errors"]}
        self.assertIn("PCB-Q07", err_codes)
        self.assertIn("PCB-Q08", err_codes)

    def test_q09_module_body_overhang_antenna_tall_collision_and_valid_elevated(self) -> None:
        # 1. Valid elevated 8.5mm female header module over low-profile 0603 R1 -> PASS (0 errors)
        d_ok = _clean_pcb()
        d_ok["components"].append({"des": "J1", "x": 1000, "y": 400, "rot": 0})
        d_ok["components"].append({"des": "R2", "x": 1000, "y": 800, "rot": 0})  # low-profile 0603 under 8.5mm header
        d_ok["module_envelopes"] = [
            {
                "ref": "MOD_OLED",
                "header_ref": "J1",
                "width_mm": 27.3,
                "height_mm": 27.8,
                "pin_offset_from_edge_mm": 2.0,
                "body_extends_side": "top",
                "mount_style": "female_header",
                "header_height_mm": 8.5,
            }
        ]
        rep_ok = check_pcb_layout(d_ok)
        self.assertTrue(rep_ok["passed"], rep_ok)
        self.assertEqual(rep_ok["summary"]["module_envelope_count"], 1)
        self.assertEqual(rep_ok["summary"]["module_collision_violations"], 0)

        # 2. Module body triggers overhang + RF antenna cover + SW1 button collision + mounting hole + 2nd module overlap
        d_bad = _clean_pcb()
        d_bad["components"].extend(
            [
                {"des": "J1", "x": 1180, "y": 660, "rot": 0},
                {"des": "SW1", "x": 1180, "y": 1100, "rot": 0},  # buried under TFT module!
                {"des": "J2", "x": 1400, "y": 1000, "rot": 0},
            ]
        )
        d_bad["mounting_holes"] = [{"ref": "H1", "x": 1180, "y": 1400, "keepout_radius_mil": 90}]
        d_bad["module_envelopes"] = [
            {
                "ref": "MOD_TFT",
                "header_ref": "J1",
                "width_mm": 32.0,
                "height_mm": 44.0,  # 660 + (44-2.5)*39.37 = 2294mil > board_h (1969) AND > antenna_keepout_y (1650)!
                "pin_offset_from_edge_mm": 2.5,
                "body_extends_side": "top",
                "mount_style": "female_header",
                "header_height_mm": 8.5,
            },
            {
                "ref": "MOD_SENS",
                "header_ref": "J2",
                "width_mm": 14.0,
                "height_mm": 20.0,
                "pin_offset_from_edge_mm": 2.0,
                "body_extends_side": "centered",
                "mount_style": "solder_flush",
            },
        ]
        rep_bad = check_pcb_layout(d_bad)
        self.assertFalse(rep_bad["passed"])
        q09_msgs = [e["message"] for e in rep_bad["errors"] if e["code"] == "PCB-Q09"]
        self.assertTrue(any("overhangs PCB outline" in m for m in q09_msgs), q09_msgs)
        self.assertTrue(any("RF antenna keep-out" in m for m in q09_msgs), q09_msgs)
        self.assertTrue(any("SW1" in m for m in q09_msgs), q09_msgs)
        self.assertTrue(any("mounting hole" in m for m in q09_msgs), q09_msgs)
        self.assertTrue(any("physically collide" in m for m in q09_msgs), q09_msgs)

    def test_cli_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_p = Path(tmp) / "pcb.json"
            out_p = Path(tmp) / "rep.json"
            in_p.write_text(json.dumps(_clean_pcb()), encoding="utf-8")
            rc = main(["--input", str(in_p), "--output", str(out_p)])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(out_p.read_text(encoding="utf-8"))["passed"])

    def test_q10_component_spacing_smt_hand_mounting_hole_and_board_edge(self) -> None:
        # 1. SMT mode: too-close SMD pair (< 0.30mm), IC-to-SMD (< 0.50mm), mounting hole keepout, board-edge SMD (< 0.50mm)
        d = _clean_pcb()
        d["assembly_mode"] = "discrete_smt"
        d["components"].extend([
            {"des": "R10", "x": 400, "y": 400, "width_mm": 2.0, "height_mm": 1.25},
            {"des": "R11", "x": 484, "y": 400, "width_mm": 2.0, "height_mm": 1.25},  # gap = 84 - 78.74 = 5.26mil = 0.13mm < 0.30mm -> ERROR
            {"des": "U2", "x": 1600, "y": 600, "width_mm": 6.0, "height_mm": 6.0},
            {"des": "C10", "x": 1765, "y": 600, "width_mm": 2.0, "height_mm": 1.25},  # gap = 165 - 157.48 = 7.5mil = 0.19mm < 0.50mm -> ERROR
            {"des": "C11", "x": 50, "y": 900, "width_mm": 2.0, "height_mm": 1.25},  # left edge = 10.6mil = 0.27mm < 0.50mm -> ERROR
            {"des": "R_BOT", "x": 400, "y": 400, "width_mm": 2.0, "height_mm": 1.25, "side": "bottom"},  # opposite side of R10 -> NO collision!
        ])
        d["mounting_holes"] = [{"ref": "H1", "x": 400, "y": 460, "keepout_radius_mil": 118.0}]  # collides with R10/R11!
        rep = check_pcb_layout(d)
        self.assertFalse(rep["passed"])
        q10_msgs = [e["message"] for e in rep["errors"] if e["code"] == "PCB-Q10"]
        self.assertTrue(any("R10" in m and "R11" in m for m in q10_msgs), q10_msgs)
        self.assertTrue(any("U2" in m and "C10" in m for m in q10_msgs), q10_msgs)
        self.assertTrue(any("mounting hole H1" in m for m in q10_msgs), q10_msgs)
        self.assertTrue(any("C11" in m and "board edge" in m for m in q10_msgs), q10_msgs)
        # Opposite-side R_BOT must NOT be flagged against top-side R10
        self.assertFalse(any("R_BOT" in m and "R10" in m for m in q10_msgs), q10_msgs)

        # 2. Hand-solder mode requires wider clearance (0.60mm passes SMT cleanly, but fails discrete_hand < 0.80mm!)
        d_hand = _clean_pcb()
        d_hand["assembly_mode"] = "discrete_hand"
        d_hand["components"].extend([
            {"des": "R20", "x": 400, "y": 800, "width_mm": 2.0, "height_mm": 1.25},
            {"des": "R21", "x": 502.4, "y": 800, "width_mm": 2.0, "height_mm": 1.25},  # gap = 23.6mil = 0.60mm
        ])
        rep_hand = check_pcb_layout(d_hand)
        self.assertFalse(rep_hand["passed"])
        self.assertTrue(
            any(e["code"] == "PCB-Q10" and "discrete_hand" in e["message"] for e in rep_hand["errors"]),
            rep_hand["errors"],
        )
        d_hand["assembly_mode"] = "discrete_smt"
        rep_smt = check_pcb_layout(d_hand)
        self.assertTrue(rep_smt["passed"], rep_smt)

        # 3. Undersized plastic-body width_mm MUST NOT mask real wide pad_bbox_mil / live pad collisions!
        d_real = _clean_pcb()
        d_real["assembly_mode"] = "discrete_smt"
        d_real["components"].extend([
            # Fake narrow height_mm=3.9 (153mil) on U3, but real SOP-16 pads span Y=60..300 (6.1mm wide)!
            {"des": "U3", "x": 1450, "y": 180, "width_mm": 10.3, "height_mm": 3.9, "pad_bbox_mil": [1250, 60, 1650, 300]},
            {"des": "Q1", "x": 1680, "y": 180, "width_mm": 2.9, "height_mm": 1.3, "pad_bbox_mil": [1635, 130, 1725, 230]},
        ])
        rep_real = check_pcb_layout(d_real)
        self.assertFalse(rep_real["passed"])
        self.assertTrue(
            any(e["code"] == "PCB-Q10" and "U3" in e["message"] and "Q1" in e["message"] for e in rep_real["errors"]),
            rep_real["errors"],
        )


if __name__ == "__main__":
    unittest.main()
