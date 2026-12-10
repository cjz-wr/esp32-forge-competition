#!/usr/bin/env python3
"""Unit tests for scripts/netlist_to_board.py (zero-coordinate netlist -> sch/pcb blueprint compiler)."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from scripts.netlist_to_board import COMMON_LCSC_PARTS, compile_circuit_to_blueprints, main as ntb_main
from scripts.pcb_builder import validate_pcb_blueprint
from scripts.sch_builder import validate_sch_blueprint


class TestNetlistToBoard(unittest.TestCase):
    def test_common_lcsc_catalog_valid_and_zero_pseudo_ids(self) -> None:
        self.assertGreaterEqual(len(COMMON_LCSC_PARTS), 60)
        for alias, info in COMMON_LCSC_PARTS.items():
            lcsc = info["lcsc"]
            self.assertRegex(lcsc, r"^C\d{4,9}$", f"Bad LCSC for {alias}: {lcsc}")
            self.assertIsNone(re.match(r"^C99\d{6,}$", lcsc), f"Pseudo community ID in catalog: {alias} -> {lcsc}")
        self.assertEqual(ntb_main(["catalog", "--filter", "0603"]), 0)

    def test_555_breathing_led_zero_coordinate_compile_and_build_dry_run(self) -> None:
        circuit = {
            "project_name": "555-Breath-Turbo",
            "width_mm": 60,
            "height_mm": 45,
            "assembly_mode": "discrete_smt",
            "groups": [
                {"id": "power", "title": "1. USB-C 与 TP4056 充电"},
                {"id": "core", "title": "2. TLC555 呼吸核心"},
                {"id": "led", "title": "3. MOSFET 与呼吸灯"},
            ],
            "parts": [
                {"ref": "USB1", "part": "type_c_16p", "group": "power", "edge": "left"},
                {"ref": "R1", "part": "5.1k_0603", "group": "power", "near": "USB1"},
                {"ref": "R2", "part": "5.1k_0603", "group": "power", "near": "USB1"},
                {"ref": "U2", "part": "tp4056", "group": "power"},
                {"ref": "R3", "part": "2.4k_0603", "group": "power", "near": "U2"},
                {"ref": "C1", "part": "10uf_0805", "group": "power", "near": "U2"},
                {"ref": "BT1", "part": "ph2_2p", "group": "power", "edge": "right"},
                {"ref": "SW1", "part": "slide_sw", "group": "core", "edge": "bottom"},
                {"ref": "U1", "part": "tlc555", "group": "core"},
                {"ref": "R4", "part": "47k_0603", "group": "core", "near": "U1"},
                {"ref": "C2", "part": "100nf_0603", "group": "core", "near": "U1"},
                {"ref": "C3", "part": "10uf_0805", "group": "core", "near": "U1"},
                {"ref": "R5", "part": "100k_0603", "group": "led", "near": "Q1"},
                {"ref": "C4", "part": "47uf_0805", "group": "led", "near": "Q1"},
                {"ref": "Q1", "part": "ao3400a", "group": "led"},
                {"ref": "R6", "part": "220r_0603", "group": "led", "near": "Q1"},
                {"ref": "D1", "part": "led_yellow_0805", "group": "led", "near": "Q1"},
            ],
            "nets": {
                "VBUS_5V": [["USB1", "A4B9"], ["USB1", "B4A9"], ["U2", "4"], ["C1", "1"]],
                "GND": [["USB1", "A1B12"], ["R1", "2"], ["R2", "2"], ["U2", "3"], ["R3", "2"], ["C1", "2"], ["BT1", "2"], ["U1", "1"], ["Q1", "2"]],
                "USB_CC1": [["USB1", "A5"], ["R1", "1"]],
                "USB_CC2": [["USB1", "B5"], ["R2", "1"]],
                "+VBAT": [["U2", "5"], ["BT1", "1"], ["SW1", "2"]],
                "+VSW": [["SW1", "3"], ["U1", "8"], ["U1", "4"], ["C2", "1"], ["R6", "1"]],
                "T555_OUT": [["U1", "3"], ["R5", "1"]],
                "GATE": [["R5", "2"], ["C4", "1"], ["Q1", "1"]],
                "LED_K": [["D1", "2"], ["Q1", "3"]],
                "LED_A": [["R6", "2"], ["D1", "1"]],
            },
            "nc_pins": {"USB1": ["B8", "B7", "A6", "A7", "B6", "A8"]},
        }

        sch_bp, pcb_bp = compile_circuit_to_blueprints(circuit)
        self.assertEqual(validate_sch_blueprint(sch_bp), [])
        self.assertEqual(validate_pcb_blueprint(pcb_bp), [])
        self.assertEqual(len(sch_bp["components"]), 17)
        self.assertEqual(len(pcb_bp["components"]), 17)
        self.assertTrue(pcb_bp["free_prototype_eligible"])
        # All schematic components snapped strictly to 10-unit grid
        for c in sch_bp["components"]:
            self.assertEqual(c["x"] % 10, 0, c)
            self.assertEqual(c["y"] % 10, 0, c)
        # Non-ESP32 board uses full-board GND pour (no large 420mil RF keepout cutout)
        self.assertGreater(pcb_bp["antenna_keepout_y"], 45 * 39.3701 - 60.0)
        # Verify universal 4-edge outward-facing rotation & flush edge coordinates!
        self.assertEqual(pcb_bp["components"]["USB1"]["rot"], 270)  # left edge -> mouth facing -X
        self.assertLessEqual(pcb_bp["components"]["USB1"]["x"], 210.0)  # truly flush with left edge
        self.assertEqual(pcb_bp["components"]["BT1"]["rot"], 90)  # right edge -> mouth facing +X
        self.assertGreaterEqual(pcb_bp["components"]["BT1"]["x"], 60 * 39.3701 - 210.0)
        self.assertEqual(pcb_bp["components"]["SW1"]["rot"], 0)  # bottom edge -> actuator facing -Y
        self.assertLessEqual(pcb_bp["components"]["SW1"]["y"], 200.0)
        # Verify CC resistors biased INWARD (+X from left-edge USB1), never trapped inside USB1 shell!
        self.assertGreater(pcb_bp["components"]["R1"]["x"], pcb_bp["components"]["USB1"]["x"] + 150.0)
        self.assertGreater(pcb_bp["components"]["R2"]["x"], pcb_bp["components"]["USB1"]["x"] + 150.0)

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "demo_555"
            proj.mkdir()
            c_path = proj / "circuit.json"
            c_path.write_text(json.dumps(circuit, ensure_ascii=False, indent=2), encoding="utf-8")
            self.assertEqual(ntb_main(["compile", "--circuit", str(c_path), "--project", str(proj)]), 0)
            self.assertTrue((proj / "hardware" / "sch_blueprint.json").exists())
            self.assertTrue((proj / "hardware" / "pcb_blueprint.json").exists())
            self.assertEqual(
                ntb_main(["build", "--circuit", str(c_path), "--project", str(proj), "--mode", "turbo", "--dry-run"]),
                0,
            )

    def test_esp32_circuit_auto_enables_rf_antenna_keepout(self) -> None:
        circuit = {
            "project_name": "ESP32-S3-Mini",
            "width_mm": 70,
            "height_mm": 55,
            "groups": [{"id": "pwr", "title": "1. Power"}, {"id": "mcu", "title": "2. ESP32-S3"}],
            "parts": [
                {"ref": "USB1", "part": "type_c_16p", "group": "pwr", "edge": "bottom"},
                {"ref": "U2", "part": "ams1117_3v3", "group": "pwr"},
                {"ref": "U1", "part": "esp32_s3", "group": "mcu"},
                {"ref": "C1", "part": "100nf_0603", "group": "mcu", "near": "U1"},
            ],
            "nets": {
                "VBUS_5V": [["USB1", "A4B9"], ["U2", "3"]],
                "+3V3": [["U2", "2"], ["U1", "2"], ["C1", "1"]],
                "GND": [["USB1", "A1B12"], ["U2", "1"], ["U1", "1"], ["C1", "2"]],
            },
        }
        sch_bp, pcb_bp = compile_circuit_to_blueprints(circuit)
        self.assertEqual(validate_sch_blueprint(sch_bp), [])
        self.assertEqual(validate_pcb_blueprint(pcb_bp), [])
        # ESP32 auto-enables 420mil top RF antenna keepout zone!
        self.assertLess(pcb_bp["antenna_keepout_y"], 55 * 39.3701 - 350.0)

    def test_auto_compact_sizing_and_ph2_socket_edge_and_x80_zone(self) -> None:
        circuit = {
            "project_name": "Compact-555",
            "clear_existing_components": True,
            "groups": [{"id": "pwr", "title": "1. Power"}, {"id": "core", "title": "2. Core"}],
            "parts": [
                {"ref": "J1", "part": "type_c_16p", "group": "pwr"},
                {"ref": "J2", "part": "ph2_2p", "group": "pwr"},
                {"ref": "SW1", "part": "slide_sw", "group": "pwr"},
                {"ref": "U1", "part": "tlc555", "group": "core"},
                {"ref": "R1", "part": "10k_0603", "group": "core"},
                {"ref": "C1", "part": "100nf_0603", "group": "core"},
            ],
            "nets": {
                "VBUS_5V": [["J1", "A4B9"], ["U1", "8"]],
                "GND": [["J1", "A1B12"], ["J2", "2"], ["U1", "1"], ["C1", "2"]],
            },
        }
        sch_bp, pcb_bp = compile_circuit_to_blueprints(circuit)
        self.assertEqual(validate_sch_blueprint(sch_bp), [])
        self.assertEqual(validate_pcb_blueprint(pcb_bp), [])
        self.assertTrue(sch_bp["clear_existing_components"])
        # Zones start at x>=80 so left-side power flags never escape outside A3 sheet
        self.assertGreaterEqual(min(z["x"] for z in sch_bp["zones"]), 80.0)
        # Auto-compact board sizing keeps a 6-part SMD board snug (well below bloated 65x50mm!)
        self.assertLessEqual(pcb_bp["width_mm"], 54.0)
        self.assertLessEqual(pcb_bp["height_mm"], 44.0)
        # Even when named J1/J2 (not USB1/BT1), package auto-detects outward edge rotation!
        self.assertEqual(pcb_bp["components"]["J1"]["rot"], 0)     # USB-C -> bottom edge facing -Y
        self.assertEqual(pcb_bp["components"]["J2"]["rot"], 90)    # PH2.0 -> right edge facing +X
        self.assertEqual(pcb_bp["components"]["SW1"]["rot"], 270)  # Slide switch -> left edge facing -X

        # Schematic components keep >=110 top clearance (for zone titles & USB-C) and >=90 right clearance (for labels)
        z_by_title = {z["title"]: z for z in sch_bp["zones"]}
        z_pwr = z_by_title["1. Power"]
        for c in sch_bp["components"]:
            if c["ref"] in ("J1", "J2", "SW1"):
                self.assertLessEqual(c["y"], z_pwr["y"] - 110.0, c)
                self.assertLessEqual(c["x"], z_pwr["x"] + z_pwr["w"] - 90.0, c)

    def test_validate_pcb_blueprint_blocks_collinear_mounting_holes(self) -> None:
        bad_bp = {
            "width_mm": 80,
            "height_mm": 50,
            "components": {"U1": {"x": 1000, "y": 1000, "rot": 0}},
            "mounting_holes": [
                {"ref": "MH1", "x": 700.0, "y": 1020.0},
                {"ref": "MH2", "x": 1600.0, "y": 1020.0},
                {"ref": "MH3", "x": 2500.0, "y": 1020.0},
                {"ref": "MH4", "x": 3400.0, "y": 1020.0},
            ],
        }
        errs = validate_pcb_blueprint(bad_bp)
        self.assertTrue(any("collinear" in e.lower() for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
