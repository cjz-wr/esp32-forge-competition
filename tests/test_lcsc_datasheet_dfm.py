#!/usr/bin/env python3
"""Unit tests for scripts/lcsc_lookup.py, scripts/datasheet_extractor.py, and scripts/check_jlcpcb_dfm.py."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.check_jlcpcb_dfm import run_jlcpcb_dfm
from scripts.datasheet_extractor import extract_module_spec, render_module_markdown
from scripts.lcsc_lookup import lookup_by_part, search_catalog, validate_bom


class TestLcscDatasheetDfm(unittest.TestCase):
    def test_lcsc_lookup_search_and_bom_substitute(self) -> None:
        esp = lookup_by_part("C2913202")
        self.assertIsNotNone(esp)
        self.assertIn("ESP32-S3", esp["name"])

        basics = search_catalog("0603", basic_only=True)
        self.assertGreaterEqual(len(basics), 3)

        bom = {
            "items": [
                {"ref": "U1", "lcsc_part": "C2913202", "in_stock": True, "item_type": "onboard_component"},
                {"ref": "U2", "lcsc_part": "C999999", "name": "AMS1117-3.3 LDO", "category": "ldo", "in_stock": False, "item_type": "onboard_component"},
                {"ref": "MOD1", "item_type": "external_module", "source_platform": "taobao"},
            ]
        }
        rep = validate_bom(bom)
        self.assertFalse(rep["passed"])
        self.assertEqual(len(rep["issues"]), 1)
        self.assertEqual(len(rep["suggested_substitutions"]), 1)
        self.assertEqual(rep["suggested_substitutions"][0]["to_part"], "C6186")

    def test_datasheet_extractor_complete_and_wait_user_missing(self) -> None:
        raw_ok = (
            "1.54寸 ST7789 彩屏模块\n"
            "工作电压: 3.3V\n"
            "尺寸: 32x44mm，2.54mm 间距排针\n"
            "线序: GND, VCC, SCL, SDA, RES, DC, CS, BLK\n"
        )
        spec_ok = extract_module_spec(raw_ok, module_id="tft_154", source_platform="taobao", product_url="https://example.com/tft")
        self.assertTrue(spec_ok["verified"])
        self.assertEqual(spec_ok["agent_state"], "READY")
        self.assertEqual(spec_ok["dimensions_mm"], [32.0, 44.0])
        self.assertEqual(len(spec_ok["pins"]), 8)
        md = render_module_markdown(spec_ok)
        self.assertIn("VERIFIED", md)

        raw_missing = "某杂牌传感器小板，支持 3.3V，无尺寸和引脚表。"
        spec_bad = extract_module_spec(raw_missing, module_id="unknown_sensor", source_platform="pdd")
        self.assertFalse(spec_bad["verified"])
        self.assertEqual(spec_bad["agent_state"], "WAIT_USER")
        self.assertIn("dimensions_mm", spec_bad["missing_fields"])
        self.assertIn("pins", spec_bad["missing_fields"])

    def test_check_jlcpcb_dfm_aggregator(self) -> None:
        rep_ok = run_jlcpcb_dfm(
            board_config={"width_mm": 84, "height_mm": 60, "layers": 2, "free_prototype_eligible": True},
            pcb_data={
                "board_w": 3307,
                "board_h": 2362,
                "antenna_keepout_y": 2000,
                "components": [
                    {"des": "U1", "x": 1600, "y": 1400, "rot": 0},
                    {"des": "R1", "x": 800, "y": 600, "rot": 0},
                ],
                "pads": [],
                "tracks": [],
                "vias": [],
            },
        )
        self.assertTrue(rep_ok["passed"], rep_ok)

        rep_bad = run_jlcpcb_dfm(
            board_config={"width_mm": 120, "height_mm": 80, "layers": 2, "free_prototype_eligible": True}
        )
        self.assertFalse(rep_bad["passed"])
        self.assertEqual(rep_bad["errors"][0]["code"], "DFM-R015")


if __name__ == "__main__":
    unittest.main()
