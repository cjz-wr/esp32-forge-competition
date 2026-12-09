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
    BUILTIN_ENV_INFO_JS,
    BUILTIN_SNAPSHOT_PCB_JS,
    BUILTIN_SNAPSHOT_SCH_JS,
)
from scripts.lcsc_lookup import validate_bom
from scripts.run_gate import run_stage_gate
from scripts.schematic_layout_checker import check_schematic_layout
from scripts.validate_esp32_rules import validate_hardware

ROOT = Path(__file__).resolve().parent.parent


class TestWeakModelGuards(unittest.TestCase):
    def test_builtin_zero_js_scripts_are_complete(self) -> None:
        self.assertIn("isOnlineMode", BUILTIN_ENV_INFO_JS)
        self.assertIn("isHalfOfflineMode", BUILTIN_ENV_INFO_JS)
        self.assertIn("isOfflineMode", BUILTIN_ENV_INFO_JS)
        self.assertIn("sch_PrimitiveComponent.getAll", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertIn("getState_LineType", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertIn("sch_PrimitiveAttribute.getAll", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertNotIn("sch_PrimitiveNetLabel", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertIn("sheet_bbox", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertIn("title_block", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertIn("pcb_PrimitivePad.getAll", BUILTIN_SNAPSHOT_PCB_JS)
        self.assertIn("getState_Pads", BUILTIN_SNAPSHOT_PCB_JS)
        self.assertNotIn("getAllPadsByPrimitiveId", BUILTIN_SNAPSHOT_PCB_JS)
        self.assertIn("sch_Drc.check", BUILTIN_AUDIT_SCH_JS)
        self.assertIn("pcb_Drc.check", BUILTIN_AUDIT_PCB_JS)
        self.assertNotIn("getCurrentTab", BUILTIN_AUDIT_PCB_JS)
        self.assertIn("zoomToAllPrimitives", BUILTIN_AUDIT_PCB_JS)
        self.assertIn("openPcb2DPreview", BUILTIN_AUDIT_PCB_JS)
        self.assertIn("closeDocument", BUILTIN_AUDIT_PCB_JS)
        self.assertIn("activateDocument", BUILTIN_AUDIT_PCB_JS)
        self.assertIn("png2dBase64", BUILTIN_AUDIT_PCB_JS)

    def test_anti_deepseek_guards_block_pnp_c2150_floating_flags_and_5v_3v3_short(self) -> None:
        # 1. R016 + lcsc_lookup MUST block PNP C2150 (SS8550) in auto-download Q1/Q2
        arch = {
            "project_name": "pnp-guard",
            "assembly_mode": "hybrid",
            "wifi_enabled": True,
            "mcu": {"family": "ESP32-S3", "model": "ESP32-S3-WROOM-1-N16R8", "integration_type": "discrete_smt"},
            "power": {"input_type": "usb_typec_5v", "input_voltage_v": 5.0, "typec_cc_pulldown_5k1": True, "rail_3v3_ldo_ma": 1000, "onboard_ldo_count": 1},
            "blocks": [],
        }
        pinmap = {"mcu_family": "ESP32-S3", "mcu_model": "ESP32-S3-WROOM-1-N16R8", "signals": []}
        bad_bom = {
            "items": [
                {"ref": "Q1", "name": "SS8550 PNP", "lcsc_part": "C2150", "integration_type": "discrete_smt", "source_platform": "lcsc", "stock_status": "in_stock", "datasheet_verified": True},
                {"ref": "U3", "name": "CH340C", "lcsc_part": "C84681", "voltage_v": 5.0, "integration_type": "discrete_smt", "source_platform": "lcsc", "stock_status": "in_stock", "datasheet_verified": True},
            ]
        }
        val = validate_hardware(arch, pinmap, bad_bom)
        self.assertFalse(val["passed"])
        self.assertTrue(any(e["code"] == "R016" and "C2149" in e["fix_hint"] for e in val["errors"]), val["errors"])
        self.assertTrue(any(w["code"] == "R016" and "CH340C" in w["message"] for w in val["warnings"]), val["warnings"])
        bom_rep = validate_bom(bad_bom)
        self.assertFalse(bom_rep["passed"])
        self.assertTrue(any(s["to_part"] == "C2149" for s in bom_rep["suggested_substitutions"]))

        # 2. SCH-L10 blocks floating Power/GND NetFlags (no wire attached) + SCH-L09 blocks USB VBUS shorted to +3V3
        sch_short = {
            "sheet_count": 1,
            "sheet_bbox": [20, 20, 1140, 800],
            "rectangles": [
                {"x": 40, "y": 760, "width": 400, "height": 500, "lineType": 0},
                {"x": 480, "y": 760, "width": 400, "height": 500, "lineType": 0},
            ],
            "texts": [{"x": 50, "y": 740, "content": "Power"}, {"x": 490, "y": 740, "content": "MCU"}],
            "components": [
                {"designator": "USB1", "x": 120, "y": 600, "bbox": [80, 560, 160, 640], "pins": [{"num": "1", "name": "VBUS", "x": 160, "y": 620}]},
                {"designator": "U2", "x": 280, "y": 600, "bbox": [240, 560, 320, 640], "pins": [{"num": "1", "name": "VIN", "x": 240, "y": 620}]},
                {"designator": "R1", "x": 120, "y": 460, "bbox": [100, 440, 140, 480], "pins": [{"num": "1", "x": 120, "y": 480}]},
                {"designator": "R2", "x": 220, "y": 460, "bbox": [200, 440, 240, 480], "pins": [{"num": "1", "x": 220, "y": 480}]},
                {"designator": "U1", "x": 640, "y": 540, "bbox": [580, 440, 700, 640], "pins": [{"num": "1", "x": 580, "y": 540}]},
                {"designator": "C1", "x": 360, "y": 460, "bbox": [340, 440, 380, 480], "pins": [{"num": "1", "x": 360, "y": 480}]},
            ],
            "net_flags": [
                {"identification": "Power", "net": "+3V3", "x": 200, "y": 660, "rot": 0},  # tied to USB1.VBUS -> SHORT!
                {"identification": "Ground", "net": "GND", "x": 900, "y": 300, "rot": 0},  # floating with zero wire!
            ],
            "wires": [
                {"id": "W1", "net": "+3V3", "line": [160, 620, 200, 620, 200, 660]},
                {"id": "W2", "net": "+3V3", "line": [200, 620, 240, 620]},
            ],
            "net_labels": [],
        }
        rep = check_schematic_layout(sch_short)
        self.assertFalse(rep["passed"])
        self.assertTrue(any(e["code"] == "SCH-L09" and "CRITICAL POWER SHORT" in e["message"] for e in rep["errors"]), rep["errors"])
        self.assertTrue(any(e["code"] == "SCH-L10" and "floating Power/Ground NetFlag" in e["message"] for e in rep["errors"]), rep["errors"])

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
        if not cyber_dir.exists():
            cyber_dir = ROOT / "examples" / "cybertank_gemini_antigravity"
        rep = run_stage_gate("pre-delivery", cyber_dir)
        self.assertTrue(rep["passed"], rep)
        self.assertEqual(rep["details"]["delivery_check"]["docs_present"], 5)
        self.assertTrue(rep["details"]["delivery_check"]["board_pins_h_exists"])
        self.assertGreaterEqual(rep["details"]["delivery_check"]["manufacturing_file_count"], 3)


if __name__ == "__main__":
    unittest.main()
