#!/usr/bin/env python3
"""Unit tests for scripts/schematic_layout_checker.py."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.schematic_layout_checker import check_schematic_layout, main


def _clean_sample_schematic() -> dict:
    return {
        "sheet_bbox": [20, 20, 1140, 800],
        "title_block_bbox": [780, 20, 1140, 140],
        "rectangles": [
            {"x": 40, "y": 760, "width": 320, "height": 540, "lineType": 0},
            {"x": 400, "y": 760, "width": 360, "height": 540, "lineType": 0},
            {"x": 800, "y": 760, "width": 310, "height": 540, "lineType": 0},
        ],
        "texts": [
            {"x": 55, "y": 745, "content": "[1] USB & 3.3V Power"},
            {"x": 415, "y": 745, "content": "[2] ESP32-S3 Minimal System"},
            {"x": 815, "y": 745, "content": "[3] SPI Display & Sensor"},
        ],
        "components": [
            {
                "designator": "USB1",
                "x": 120,
                "y": 600,
                "bbox": [80, 560, 160, 640],
                "pins": [{"x": 160, "y": 620}],
            },
            {
                "designator": "U2",
                "x": 240,
                "y": 420,
                "bbox": [200, 380, 280, 460],
                "pins": [{"x": 200, "y": 420}, {"x": 280, "y": 420}],
            },
            {
                "designator": "U1",
                "x": 580,
                "y": 500,
                "bbox": [500, 380, 660, 620],
                "pins": [{"x": 500, "y": 500}, {"x": 660, "y": 500}],
            },
            {
                "designator": "J1",
                "x": 940,
                "y": 520,
                "bbox": [900, 460, 980, 580],
                "pins": [{"x": 900, "y": 520}],
            },
        ],
        "net_flags": [
            {"identification": "Power", "net": "+3V3", "x": 280, "y": 470, "rot": 0},
            {"identification": "Ground", "net": "GND", "x": 240, "y": 340, "rot": 0},
        ],
        "wires": [
            {"id": "W1", "net": "VBUS_5V", "line": [160, 620, 180, 620, 180, 420, 200, 420]},
            {"id": "W2", "net": "+3V3", "line": [280, 420, 280, 470]},
            {"id": "W3", "net": "TFT_SCK", "line": [860, 520, 900, 520]},
        ],
        "net_labels": [
            {"net": "TFT_SCK", "x": 860, "y": 520},
            {"net": "TFT_MOSI", "x": 860, "y": 500},
        ],
    }


class TestSchematicLayoutChecker(unittest.TestCase):
    def test_clean_schematic_passes_with_zero_issues(self) -> None:
        report = check_schematic_layout(_clean_sample_schematic(), strict_zoning=True)
        self.assertTrue(report["passed"], report)
        self.assertEqual(report["summary"]["error_count"], 0)
        self.assertEqual(report["summary"]["warning_count"], 0)

    def test_sch_l01_detects_component_overlap_and_off_grid(self) -> None:
        data = _clean_sample_schematic()
        data["components"][1]["bbox"] = [140, 580, 220, 660]  # overlaps USB1 [80, 560, 160, 640]
        data["components"][1]["x"] = 181.3  # off half-grid
        report = check_schematic_layout(data)
        self.assertFalse(report["passed"])
        codes = [e["code"] for e in report["errors"]]
        self.assertIn("SCH-L01", codes)
        self.assertTrue(any("overlap" in e["message"].lower() for e in report["errors"]))
        self.assertTrue(any("half-grid" in e["message"].lower() for e in report["errors"]))

        # Tight squeeze (gap = 5 units < 10 hard minimum) -> HARD ERROR
        data_tight = _clean_sample_schematic()
        data_tight["components"][1]["bbox"] = [165, 560, 245, 640]  # 5 units from USB1 right edge 160
        rep_tight = check_schematic_layout(data_tight)
        self.assertFalse(rep_tight["passed"])
        self.assertTrue(
            any(e["code"] == "SCH-L01" and "hard minimum" in e["message"] for e in rep_tight["errors"]),
            rep_tight["errors"],
        )

        # Slightly crowded (gap = 15 units, between 10 hard min and 20 recommended) -> WARNING (passes)
        data_warn = _clean_sample_schematic()
        data_warn["components"].append(
            {"designator": "R_NEAR", "x": 120, "y": 500, "bbox": [80, 465, 160, 545], "pins": []}
        )  # 15 units below USB1 bottom edge 560, clear of W1
        rep_warn = check_schematic_layout(data_warn)
        self.assertTrue(rep_warn["passed"], rep_warn)
        self.assertTrue(
            any(w["code"] == "SCH-L01" and "recommended" in w["message"] for w in rep_warn["warnings"]),
            rep_warn["warnings"],
        )

    def test_sch_l02_detects_diagonal_wire_and_wire_through_body(self) -> None:
        data = _clean_sample_schematic()
        data["wires"].append({"id": "W_DIAG", "net": "BAD_DIAG", "line": [100, 100, 150, 140]})
        # Horizontal wire cutting right through U1 [500, 380, 660, 620] without touching U1 pins
        data["wires"].append({"id": "W_CUT", "net": "BAD_CUT", "line": [450, 450, 700, 450]})
        report = check_schematic_layout(data)
        self.assertFalse(report["passed"])
        l02_msgs = [e["message"] for e in report["errors"] if e["code"] == "SCH-L02"]
        self.assertEqual(len(l02_msgs), 2, l02_msgs)
        self.assertTrue(any("Diagonal" in m for m in l02_msgs))
        self.assertTrue(any("cuts through foreign component U1" in m for m in l02_msgs))

    def test_sch_l03_requires_modular_zones_and_titles(self) -> None:
        data = _clean_sample_schematic()
        data["rectangles"] = []
        data["texts"] = []
        report = check_schematic_layout(data)
        self.assertFalse(report["passed"])
        l03_errors = [e for e in report["errors"] if e["code"] == "SCH-L03"]
        self.assertGreaterEqual(len(l03_errors), 2)

    def test_sch_l04_detects_upside_down_and_missing_power_ground_flags(self) -> None:
        data = _clean_sample_schematic()
        data["net_flags"][0]["rot"] = 180  # Power pointing down -> error
        data["net_flags"][1]["rot"] = 180  # Ground pointing up -> error
        report = check_schematic_layout(data)
        self.assertFalse(report["passed"])
        l04_errors = [e for e in report["errors"] if e["code"] == "SCH-L04"]
        self.assertEqual(len(l04_errors), 2)

        data2 = _clean_sample_schematic()
        data2["net_flags"] = []
        report2 = check_schematic_layout(data2)
        self.assertFalse(report2["passed"])
        self.assertEqual(len([e for e in report2["errors"] if e["code"] == "SCH-L04"]), 2)

    def test_sch_l05_detects_sheet_overflow_and_title_block_collision(self) -> None:
        data = _clean_sample_schematic()
        data["components"][3]["bbox"] = [900, 50, 980, 120]  # inside title block [780, 20, 1140, 140]
        data["components"][0]["bbox"] = [-20, 560, 60, 640]  # overflows left sheet border
        report = check_schematic_layout(data)
        self.assertFalse(report["passed"])
        l05_errors = [e for e in report["errors"] if e["code"] == "SCH-L05"]
        self.assertEqual(len(l05_errors), 2)

    def test_sch_l06_detects_overlapping_net_labels(self) -> None:
        data = _clean_sample_schematic()
        data["net_labels"].append({"net": "TFT_DC", "x": 863, "y": 522})
        report = check_schematic_layout(data)
        self.assertFalse(report["passed"])
        self.assertIn("SCH-L06", [e["code"] for e in report["errors"]])

    def test_cli_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_file = Path(tmp) / "sch.json"
            out_file = Path(tmp) / "report.json"
            in_file.write_text(json.dumps(_clean_sample_schematic()), encoding="utf-8")
            rc = main(["--input", str(in_file), "--output", str(out_file), "--strict-zoning"])
            self.assertEqual(rc, 0)
            rep = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertTrue(rep["passed"])

    def test_jlceda_flat_four_tuple_segments_format(self) -> None:
        data = _clean_sample_schematic()
        data["wire_format"] = "segments"
        # Flat 4-tuple segments returned by JLCEDA Pro SCH_PrimitiveWire.getState_Line()
        data["wires"] = [
            {"id": "W_SEG1", "net": "VBUS_5V", "line": [160, 620, 180, 620, 180, 420, 180, 620, 200, 420, 180, 420]},
            {"id": "W_SEG2", "net": "+3V3", "line": [280, 420, 280, 470]},
        ]
        report = check_schematic_layout(data, strict_zoning=True)
        self.assertTrue(report["passed"], report)
        self.assertEqual(report["summary"]["wire_segment_count"], 4)

    def test_sch_l07_detects_four_way_wire_cross_and_l08_title_block(self) -> None:
        data = _clean_sample_schematic()
        # Add a 4-way '+' cross at (300, 300)
        data["wires"].extend([
            {"id": "W_X1", "net": "N1", "line": [250, 300, 300, 300]},
            {"id": "W_X2", "net": "N1", "line": [300, 300, 350, 300]},
            {"id": "W_X3", "net": "N1", "line": [300, 250, 300, 300]},
            {"id": "W_X4", "net": "N1", "line": [300, 300, 300, 350]},
        ])
        data["title_block"] = {"project_name": "TestProj", "version": "", "page_size": "A3", "drawn_by": ""}
        report = check_schematic_layout(data)
        self.assertFalse(report["passed"])
        self.assertEqual(report["summary"]["four_way_cross_count"], 1)
        self.assertIn("SCH-L07", [e["code"] for e in report["errors"]])
        self.assertIn("SCH-L08", [e["code"] for e in report["errors"]])
        self.assertIn("SCH-L08", [w["code"] for w in report["warnings"]])

    def test_sch_l03_l05_l09_l10_blocks_fragmented_no_frame_fake_gnd_and_box_overlap(self) -> None:
        data = _clean_sample_schematic()
        # SCH-L05: missing standard A4/A3 sheet border
        data["sheet_count"] = 0
        # SCH-L03: overlapping zone / notes boxes AND dashed lineType (1) must be HARD ERRORS
        data["rectangles"].append({"x": 300, "y": 500, "width": 300, "height": 200, "lineType": 1})
        # SCH-L09: fake plain-text GND + excessive plain-text power labels instead of real net flags
        data["net_labels"].extend([
            {"net": "GND", "x": 120, "y": 400},
            {"net": "3V3", "x": 140, "y": 400},
            {"net": "+3V3", "x": 160, "y": 400},
            {"net": "VBUS", "x": 180, "y": 400},
        ])
        # SCH-L10: fragmented disconnected 2-pin islands (isolated LED + 5 isolated local parts)
        data["components"].extend([
            {"designator": "LED1", "x": 460, "y": 300, "bbox": [450, 290, 470, 310], "pins": [{"x": 460, "y": 310}, {"x": 460, "y": 290}]},
            {"designator": "R7", "x": 500, "y": 300, "bbox": [490, 290, 510, 310], "pins": [{"x": 500, "y": 310}, {"x": 500, "y": 290}]},
            {"designator": "R5", "x": 540, "y": 300, "bbox": [530, 290, 550, 310], "pins": [{"x": 540, "y": 310}, {"x": 540, "y": 290}]},
            {"designator": "R6", "x": 580, "y": 300, "bbox": [570, 290, 590, 310], "pins": [{"x": 580, "y": 310}, {"x": 580, "y": 290}]},
            {"designator": "SW1", "x": 620, "y": 300, "bbox": [610, 290, 630, 310], "pins": [{"x": 610, "y": 300}, {"x": 630, "y": 300}]},
            {"designator": "SW2", "x": 660, "y": 300, "bbox": [650, 290, 670, 310], "pins": [{"x": 650, "y": 300}, {"x": 670, "y": 300}]},
        ])
        report = check_schematic_layout(data)
        self.assertFalse(report["passed"])
        error_codes = [e["code"] for e in report["errors"]]
        self.assertIn("SCH-L03", error_codes)
        self.assertTrue(
            any(e["code"] == "SCH-L03" and "non-solid" in e["message"] for e in report["errors"]),
            report["errors"],
        )
        self.assertTrue(
            any(e["code"] == "SCH-L03" and "overlap" in e["message"] for e in report["errors"]),
            report["errors"],
        )
        self.assertIn("SCH-L05", error_codes)
        self.assertIn("SCH-L09", error_codes)
        self.assertIn("SCH-L10", error_codes)
        self.assertGreaterEqual(report["summary"]["gnd_text_label_count"], 1)
        self.assertGreaterEqual(report["summary"]["pwr_text_label_count"], 3)
        self.assertGreaterEqual(report["summary"]["isolated_local_part_count"], 5)


if __name__ == "__main__":
    unittest.main()
