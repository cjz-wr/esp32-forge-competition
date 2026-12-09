#!/usr/bin/env python3
"""Unit tests for weak-model guardrails: scripts/run_gate.py, smart free-GPIO fix_hints, and eda_bridge zero-JS builders."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.eda_bridge import (
    BUILTIN_AUDIT_PCB_JS,
    BUILTIN_AUDIT_SCH_JS,
    BUILTIN_SNAPSHOT_PCB_JS,
    BUILTIN_SNAPSHOT_SCH_JS,
)
from scripts.run_gate import run_stage_gate
from scripts.validate_esp32_rules import validate_hardware

ROOT = Path(__file__).resolve().parent.parent


class TestWeakModelGuards(unittest.TestCase):
    def test_builtin_zero_js_scripts_are_complete(self) -> None:
        self.assertIn("sch_PrimitiveComponent.getAll", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertIn("getState_LineType", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertIn("pcb_PrimitivePad.getAll", BUILTIN_SNAPSHOT_PCB_JS)
        self.assertIn("sch_Drc.check", BUILTIN_AUDIT_SCH_JS)
        self.assertIn("pcb_Drc.check", BUILTIN_AUDIT_PCB_JS)

    def test_free_gpio_fix_hint_excludes_already_used_pins(self) -> None:
        arch = {
            "project_name": "weak-test",
            "assembly_mode": "hybrid",
            "wifi_enabled": True,
            "mcu": {"family": "ESP32-S3", "model": "ESP32-S3-WROOM-1-N16R8", "integration_type": "discrete_smt", "has_octal_psram": True},
            "power": {"input_type": "usb_typec_5v", "input_voltage_v": 5.0, "typec_cc_pulldown_5k1": True, "rail_3v3_ldo_ma": 1000, "onboard_ldo_count": 1},
            "blocks": [],
        }
        pinmap = {
            "mcu_family": "ESP32-S3",
            "mcu_model": "ESP32-S3-WROOM-1-N16R8",
            "signals": [
                {"name": "USED1", "gpio": "GPIO4", "block_id": "b1", "direction": "output", "bus_type": "gpio"},
                {"name": "BAD_STRAP", "gpio": "GPIO45", "block_id": "b2", "direction": "output", "bus_type": "gpio"},
            ],
        }
        res = validate_hardware(arch, pinmap)
        self.assertFalse(res["passed"])
        r004 = [e for e in res["errors"] if e["code"] == "R004"]
        self.assertEqual(len(r004), 1)
        # GPIO4 is already used, so free-GPIO fix_hint must NOT suggest GPIO4!
        self.assertNotIn("GPIO4,", r004[0]["fix_hint"])
        self.assertIn("GPIO5", r004[0]["fix_hint"])

    def test_run_gate_pre_eda_and_post_sch_and_post_pcb_provide_fix_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            (proj / "spec").mkdir(parents=True)
            (proj / "hardware" / "reports").mkdir(parents=True)

            # 1. pre-eda fails when spec missing -> clear GATE-SPEC fix_hint
            g_missing = run_stage_gate("pre-eda", proj)
            self.assertFalse(g_missing["passed"])
            self.assertTrue(all(f.get("fix_hint") for f in g_missing["blocking_fixes"]))
            self.assertIn("blocking_fixes", g_missing["next_action"])

            # 2. post-sch fails on dashed box + fake GND -> enriched fix_hints
            sch_bad = {
                "sheet_count": 0,
                "sheet_bbox": [20, 20, 1140, 800],
                "rectangles": [{"x": 40, "y": 760, "width": 300, "height": 300, "lineType": 1}],
                "texts": [],
                "components": [
                    {"designator": "U1", "x": 120, "y": 600, "bbox": [80, 560, 160, 640], "pins": []},
                    {"designator": "R1", "x": 200, "y": 600, "bbox": [180, 580, 220, 620], "pins": []},
                    {"designator": "R2", "x": 260, "y": 600, "bbox": [240, 580, 280, 620], "pins": []},
                    {"designator": "R3", "x": 320, "y": 600, "bbox": [300, 580, 340, 620], "pins": []},
                ],
                "net_flags": [],
                "wires": [],
                "net_labels": [{"net": "GND", "x": 100, "y": 500}],
            }
            sch_p = proj / "hardware" / "reports" / "sch_snapshot.json"
            sch_p.write_text(json.dumps(sch_bad), encoding="utf-8")
            g_sch = run_stage_gate("post-sch", proj)
            self.assertFalse(g_sch["passed"])
            codes = {f["code"] for f in g_sch["blocking_fixes"]}
            self.assertTrue({"SCH-L03", "SCH-L05", "SCH-L09"}.issubset(codes), codes)
            self.assertTrue(all(f.get("fix_hint") for f in g_sch["blocking_fixes"]))

            # 3. post-pcb fails on too-close SMD pair -> dynamic delta mm fix_hint
            pcb_bad = {
                "board_w": 2362.0,
                "board_h": 1969.0,
                "antenna_keepout_y": 1650.0,
                "assembly_mode": "discrete_smt",
                "components": [
                    {"des": "R10", "x": 400, "y": 400, "width_mm": 2.0, "height_mm": 1.25},
                    {"des": "R11", "x": 484, "y": 400, "width_mm": 2.0, "height_mm": 1.25},
                ],
                "pads": [],
                "tracks": [],
                "vias": [],
            }
            pcb_p = proj / "hardware" / "reports" / "pcb_snapshot.json"
            pcb_p.write_text(json.dumps(pcb_bad), encoding="utf-8")
            g_pcb = run_stage_gate("post-pcb", proj)
            self.assertFalse(g_pcb["passed"])
            q10_fixes = [f for f in g_pcb["blocking_fixes"] if f["code"] == "PCB-Q10"]
            self.assertGreaterEqual(len(q10_fixes), 1)
            self.assertIn("Separate R10 and R11 by at least", q10_fixes[0]["fix_hint"])

    def test_run_gate_pre_delivery_passes_on_real_cybertank_demo(self) -> None:
        cyber_dir = ROOT / "examples" / "cybertank_antigravity"
        rep = run_stage_gate("pre-delivery", cyber_dir)
        self.assertTrue(rep["passed"], rep)
        self.assertEqual(rep["details"]["delivery_check"]["docs_present"], 5)
        self.assertTrue(rep["details"]["delivery_check"]["board_pins_h_exists"])
        self.assertGreaterEqual(rep["details"]["delivery_check"]["manufacturing_file_count"], 3)


if __name__ == "__main__":
    unittest.main()
