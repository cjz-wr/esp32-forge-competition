#!/usr/bin/env python3
"""Unit tests for weak-model helpers & official JLCEDA library guidance:
- scripts/eda_bridge.py (`build_search_parts_js`, `select_matching_session`)
- scripts/lcsc_lookup.py (expanded 40-part official catalog & C99xxxxxxx blocker)
- scripts/quick_scaffold.py (all 3 ESP32 presets pass R001-R017 + sch/pcb preflight)
- scripts/sch_autofix.py (live pin protrusion detection + --auto-fit zone expansion & A3 upgrade)
- scripts/quick_inspect.py (8-gate scorecard + --compare multi-model table)
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.eda_bridge import build_search_parts_js, select_matching_session
from scripts.lcsc_lookup import LCSC_CATALOG, validate_bom
from scripts.quick_inspect import _render_compare_markdown, inspect_project
from scripts.quick_scaffold import PRESETS, scaffold_project
from scripts.sch_autofix import autofit_blueprint, inspect_blueprint_geometry
from scripts.sch_builder import validate_sch_blueprint

ROOT = Path(__file__).resolve().parent.parent


class TestWeakModelHelpers(unittest.TestCase):
    def test_official_library_search_parts_js_and_session_bind(self) -> None:
        js = build_search_parts_js(["10k 0603", "1x3P 2.54mm 排母"], limit=4, basic_only=True)
        self.assertIn("uid: 'lcsc'", js)
        self.assertIn("eda.lib_Device.batchSearchDevices(", js)
        self.assertIn("10k 0603 basic", js)
        self.assertIn("d.symbol && d.footprint", js)
        self.assertIn("C99", js)
        self.assertIn("c.footprint !== '-'", js)
        self.assertIn("isExactC", js)

        sessions = [
            {"sessionId": "sid-1", "status": "alive", "title": "CyberTank-DeepSeek | JLCEDA", "path": None},
            {"sessionId": "sid-2", "status": "alive", "title": "SmartLamp-Codex | JLCEDA", "path": "H:/proj/smartlamp.eprj3"},
        ]
        hit = select_matching_session(sessions, "smartlamp")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["sessionId"], "sid-2")
        self.assertIsNone(select_matching_session(sessions, "nonexistent-project"))

    def test_lcsc_catalog_expanded_and_blocks_community_pseudo_ids(self) -> None:
        self.assertGreaterEqual(len(LCSC_CATALOG), 35)
        bad_bom = {
            "items": [
                {"ref": "J2", "name": "1x3P Header", "lcsc_part": "C9900016709", "stock_status": "in_stock"},
            ]
        }
        rep = validate_bom(bad_bom)
        self.assertFalse(rep["passed"])
        self.assertTrue(any("community pseudo-ID" in it["message"] for it in rep["issues"]), rep["issues"])

        bp_pseudo = {
            "components": [{"ref": "J2", "lcsc": "C9900016709", "x": 200, "y": 200}],
            "zones": [],
        }
        self.assertTrue(any("community pseudo-ID" in e for e in validate_sch_blueprint(bp_pseudo)))

    def test_quick_scaffold_all_presets_pass_rules_and_blueprints(self) -> None:
        for preset in PRESETS:
            with tempfile.TemporaryDirectory() as tmp:
                proj = Path(tmp) / f"demo_{preset}"
                res = scaffold_project(proj, preset)
                self.assertTrue(res["ok"], f"{preset} failed: {res}")
                self.assertEqual(res["precheck"]["rule_error_count"], 0)
                self.assertEqual(res["precheck"]["sch_blueprint_errors"], [])
                self.assertEqual(res["precheck"]["pcb_blueprint_errors"], [])
                self.assertTrue((proj / "spec" / "architecture.json").exists())
                self.assertTrue((proj / "hardware" / "sch_blueprint.json").exists())
                self.assertTrue((proj / "hardware" / "pcb_blueprint.json").exists())

    def test_sch_autofix_detects_protrusion_and_autofits_zones_and_a3(self) -> None:
        bp = {
            "sheet_size": "A4",
            "components": [
                {"ref": "U1", "lcsc": "C2913202", "x": 800, "y": 760},
                {"ref": "USB1", "lcsc": "C165948", "x": 200, "y": 500},
            ],
            "zones": [
                {"x": 80, "y": 650, "w": 300, "h": 300, "title": "1. Power"},
                {"x": 650, "y": 780, "w": 300, "h": 280, "title": "2. ESP32-S3"},
            ],
        }
        # U1 real pins protrude above zone top (y=780) and past A4 usable Y (795)!
        pins = {
            "sheet_size": "A4",
            "components": [
                {
                    "ref": "USB1",
                    "x": 200,
                    "y": 500,
                    "pins": [{"num": "1", "x": 180, "y": 460}, {"num": "2", "x": 220, "y": 540}],
                },
                {
                    "ref": "U1",
                    "x": 800,
                    "y": 760,
                    "pins": [{"num": "1", "x": 740, "y": 640}, {"num": "41", "x": 860, "y": 870}],
                },
            ],
        }
        before = inspect_blueprint_geometry(bp, pins)
        self.assertFalse(before["passed"])
        codes = {i["code"] for i in before["issues"]}
        self.assertIn("ZONE_PROTRUSION", codes)
        self.assertIn("SHEET_OVERFLOW", codes)

        fixed, actions = autofit_blueprint(bp, pins)
        self.assertGreaterEqual(len(actions), 2)
        self.assertEqual(fixed["sheet_size"], "A3")
        self.assertEqual(fixed["title_block"]["Size"], "A3")
        # Expanded zone provides generous >=70 top clearance (for zone titles & VBUS) and >=70 right clearance (for net labels)
        z_u1 = fixed["zones"][1]
        self.assertGreaterEqual(z_u1["y"] - 870.0, 70.0)
        self.assertGreaterEqual((z_u1["x"] + z_u1["w"]) - 860.0, 70.0)
        after = inspect_blueprint_geometry(fixed, pins)
        self.assertTrue(after["passed"], after)

    def test_quick_inspect_single_and_compare_table(self) -> None:
        cyber_dir = ROOT / "examples" / "cybertank_antigravity"
        if not cyber_dir.exists():
            cyber_dir = ROOT / "examples" / "cybertank_gemini_antigravity"
        antigrav = inspect_project(cyber_dir)
        self.assertGreaterEqual(antigrav["score"], 80, antigrav)

        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "fresh_board"
            scaffold_project(fresh, "esp32c3-oled-iot")
            fresh_rep = inspect_project(fresh)
            self.assertEqual(fresh_rep["gates"][0]["status"], "PASS")
            self.assertEqual(fresh_rep["gates"][1]["status"], "PASS")
            self.assertIn("snapshot-sch", fresh_rep["next_exact_command"])

            md = _render_compare_markdown([antigrav, fresh_rep])
            self.assertIn(cyber_dir.name, md)
            self.assertIn("fresh_board", md)


if __name__ == "__main__":
    unittest.main()
