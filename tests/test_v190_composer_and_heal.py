#!/usr/bin/env python3
"""Regression tests for ESP32-Forge v1.9 optimizations:
1. L1 in-memory cache + auto-invalidation in scripts/parts_cache.py
2. High-level declarative board_composer.py + netlist_to_board.py compose CLI
3. forge_run.py --resume route cache, --stage silk fast path, and safe --auto-heal loop (both heal & rollback)
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


class TestV190Optimizations(unittest.TestCase):
    def test_l1_memory_cache_hits_and_invalidates_on_upsert(self) -> None:
        import parts_cache as pc

        with tempfile.TemporaryDirectory() as td:
            db_path = str(Path(td) / "parts.sqlite")
            conn = pc._open_db(db_path)
            try:
                pc.upsert_part(
                    conn,
                    {
                        "lcsc": "C999888",
                        "title": "TestSensor",
                        "footprint_mm": [3.5, 3.5],
                        "pins": [{"num": "1", "name": "VDD"}, {"num": "2", "name": "GND"}],
                    },
                )
            finally:
                conn.close()

            pc.clear_memory_cache()
            fp1 = pc.get_cached_footprint_mm("C999888", db_path=db_path)
            pins1 = pc.get_cached_pins("C999888", db_path=db_path)
            self.assertEqual(fp1, (3.5, 3.5))
            self.assertEqual(len(pins1 or []), 2)

            # Second call MUST hit L1 memory cache without calling sqlite3.connect!
            with mock.patch.object(pc.sqlite3, "connect", side_effect=AssertionError("L1 cache missed!")):
                self.assertEqual(pc.get_cached_footprint_mm("C999888", db_path=db_path), (3.5, 3.5))
                self.assertEqual(len(pc.get_cached_pins("C999888", db_path=db_path) or []), 2)

            # Upserting updated record MUST automatically invalidate L1 memory cache!
            conn2 = pc._open_db(db_path)
            try:
                pc.upsert_part(
                    conn2,
                    {
                        "lcsc": "C999888",
                        "title": "TestSensorV2",
                        "footprint_mm": [5.0, 4.0],
                        "pins": [
                            {"num": "1", "name": "VDD"},
                            {"num": "2", "name": "GND"},
                            {"num": "3", "name": "SDA"},
                        ],
                    },
                )
            finally:
                conn2.close()

            self.assertEqual(pc.get_cached_footprint_mm("C999888", db_path=db_path), (5.0, 4.0))
            self.assertEqual(len(pc.get_cached_pins("C999888", db_path=db_path) or []), 3)

    def test_board_composer_esp32s3_handheld_gateway_and_c3_zero_gpio_conflicts(self) -> None:
        from board_composer import compose_circuit_from_intent
        from netlist_to_board import (
            compile_circuit_to_blueprints,
            export_pinmap_from_circuit,
            main as ntb_main,
            validate_pcb_blueprint,
            validate_sch_blueprint,
        )

        # 1) ESP32-S3 rich handheld (Type-C + LiPo -> auto OR-ing + 2A SY8089 + display + audio + TF + OLED + buttons + LEDs + extra custom part)
        handheld_intent = {
            "project_name": "ESP32S3-Env-Handheld",
            "mcu": "esp32s3",
            "power": ["typec", "lipo", "buck_3v3"],
            "modules": ["spi_display", "audio_spk", "tf_card", "oled_i2c", "button*2", "led*2", "touch_hdr"],
            "layers": "auto",
            "extra_gpio": {"CUSTOM_IRQ": "auto", "BAT_ADC": "adc"},
            "extra_parts": [
                {"ref": "R_ADC1", "part": "100k_0603", "group": "MCU"},
                {"ref": "R_ADC2", "part": "100k_0603", "group": "MCU"},
            ],
            "extra_nets": {
                "VBAT_SW": [["R_ADC1", "1"]],
                "BAT_ADC": [["R_ADC1", "2"], ["R_ADC2", "1"]],
                "GND": [["R_ADC2", "2"]],
            },
        }
        circuit, rep = compose_circuit_from_intent(handheld_intent)
        self.assertEqual(rep["power_rail"], "VSYS")
        self.assertIn("power_path_or_5v", rep["selected_blocks"])
        self.assertIn("buck_5v_3v3_sy8089", rep["selected_blocks"])
        self.assertIn("audio_ns4168_spk", rep["selected_blocks"])
        self.assertIn("tf_card_spi", rep["selected_blocks"])
        # Zero duplicate physical pins and zero strapping/USB/PSRAM pins!
        assigned_pins = [v["pin"] for v in rep["gpio_assignments"].values()]
        assigned_gpios = {v["gpio"] for v in rep["gpio_assignments"].values()}
        self.assertEqual(len(assigned_pins), len(set(assigned_pins)))
        self.assertTrue(assigned_gpios.isdisjoint({"GPIO0", "GPIO3", "GPIO19", "GPIO20", "GPIO35", "GPIO36", "GPIO37", "GPIO45", "GPIO46"}))
        # BAT_ADC must be allocated on ADC1 (GPIO1..GPIO10)!
        self.assertIn(rep["gpio_assignments"]["BAT_ADC"]["gpio"], {"GPIO1", "GPIO2", "GPIO4", "GPIO5", "GPIO6", "GPIO7", "GPIO8", "GPIO9", "GPIO10"})
        # Must compile & validate cleanly with zero offline pinout/polarity errors!
        sch_bp, pcb_bp = compile_circuit_to_blueprints(circuit)
        self.assertEqual(validate_sch_blueprint(sch_bp), [])
        self.assertEqual(validate_pcb_blueprint(pcb_bp), [])
        self.assertGreaterEqual(len(sch_bp["components"]), 50)
        self.assertIn("board_title", pcb_bp)
        self.assertIn("SW_K1", pcb_bp["silkscreen_labels"])
        pm = export_pinmap_from_circuit(circuit)
        self.assertIsNotNone(pm)
        self.assertTrue(pm["i2c_board_pullups_enabled"])

        # 2) ESP32-C3 compact sensor node (typec + ldo + oled_i2c + buzzer + button + uart_hdr) via CLI `compose`
        with tempfile.TemporaryDirectory() as td:
            intent_p = Path(td) / "intent.json"
            proj_dir = Path(td) / "c3_node"
            intent_p.write_text(
                json.dumps(
                    {
                        "project_name": "ESP32C3-Mini-Node",
                        "mcu": "esp32c3",
                        "power": "typec+ldo_3v3",
                        "modules": ["oled_i2c", "i2c_hdr", "buzzer", "button*1", "uart_hdr"],
                        "layers": "auto",
                    }
                ),
                encoding="utf-8",
            )
            rc = ntb_main(["compose", "--intent", str(intent_p), "--project", str(proj_dir)])
            self.assertEqual(rc, 0)
            self.assertTrue((proj_dir / "hardware" / "circuit.json").exists())
            self.assertTrue((proj_dir / "hardware" / "sch_blueprint.json").exists())
            self.assertTrue((proj_dir / "hardware" / "pcb_blueprint.json").exists())
            comp_rep = json.loads((proj_dir / "hardware" / "compose_report.json").read_text(encoding="utf-8"))
            c3_gpios = {v["gpio"] for v in comp_rep["gpio_assignments"].values()}
            self.assertTrue(c3_gpios.isdisjoint({"GPIO2", "GPIO8", "GPIO9", "GPIO18", "GPIO19"}))
            # Shared single I2C pullup pair even when both oled_i2c and i2c_hdr are included
            c3_circuit = json.loads((proj_dir / "hardware" / "circuit.json").read_text(encoding="utf-8"))
            pullup_refs = [p["ref"] for p in c3_circuit["parts"] if p["ref"].startswith("R_I2C_")]
            self.assertEqual(len(pullup_refs), 2)

    def test_forge_run_resume_cache_silk_stage_and_auto_heal_success_and_rollback(self) -> None:
        import forge_run as fr

        # 1) --stage silk dry-run plan
        plan_silk = fr.build_stage_plan("silk", Path("."), None, "s1", 4)
        self.assertEqual([s["step"] for s in plan_silk["steps"]], ["pcb_silkscreen_fix", "audit_pcb"])

        # 2) --resume reuses valid cached route_plan.json when signature matches, skipping layout/placer/router!
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            hw = proj / "hardware"
            hw.mkdir(parents=True)
            bp_p = hw / "pcb_blueprint.json"
            pads_p = hw / "pcb_pads.json"
            route_p = hw / "route_plan.json"
            stamp_p = hw / ".forge_pcb_route.sha256"
            bp_p.write_text(json.dumps({"width_mm": 60, "height_mm": 50, "layers": 4, "components": {}}), encoding="utf-8")
            pads_p.write_text(json.dumps({"pads": [], "layers": 4}), encoding="utf-8")
            route_p.write_text(json.dumps({"passed": True, "layers": 4, "tracks": [], "vias": []}), encoding="utf-8")
            stamp_p.write_text(fr._forge_route_signature(pads_p, route_p, 4, session="sess1"), encoding="ascii")

            called_steps = []

            def fake_run_resume(name, cmd, timeout_s=240):
                called_steps.append(name)
                if name == "pcb_apply_route":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.2, "parsed": {"ok": True, "bitmap_silkscreen": {"ok": True, "applied": 10, "annotations_created": 4, "annotation_texts": ["USB-C 5V"]}}}
                if name == "audit_pcb":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.2, "parsed": {"summary": {"drcPassed": True, "drcCount": 0}}}
                raise AssertionError(f"Unexpected step {name} during cached --resume!")

            with mock.patch.object(fr, "_run_step", side_effect=fake_run_resume):
                res = fr.run_pcb_stage(proj, "sess1", layers=4, resume=True)
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["route_reused"])
            self.assertEqual(called_steps, ["pcb_apply_route", "audit_pcb"])

        # 3) --auto-heal succeeds on round 1 when moving blocker C5 resolves routing!
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            hw = proj / "hardware"
            hw.mkdir(parents=True)
            bp_p = hw / "pcb_blueprint.json"
            pads_p = hw / "pcb_pads.json"
            route_p = hw / "route_plan.json"
            bp_p.write_text(json.dumps({"width_mm": 60, "height_mm": 50, "layers": 4, "components": {"C5": {"x_mm": 20, "y_mm": 20}}}), encoding="utf-8")

            def fake_run_heal_ok(name, cmd, timeout_s=240):
                if name == "pcb_layout_import":
                    pads_p.write_text(json.dumps({"pads": [], "layers": 4}), encoding="utf-8")
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "body_overlaps": []}}
                if name == "pcb_placer_auto":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "after_score": {"board_mm": [60, 50], "board_utilization_pct": 45.0}}}
                if name in ("pcb_layout_refresh", "auto_heal_1_layout"):
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "body_overlaps": []}}
                if name == "pcb_route":
                    route_p.write_text(json.dumps({"passed": False, "failed_connections": ["S1: C5.1", "S2: C5.2"]}), encoding="utf-8")
                    return {"step": name, "ok": False, "returncode": 1, "elapsed_s": 0.5, "parsed": {"passed": False, "failed_connections": ["S1: C5.1", "S2: C5.2"], "blocker_components": ["C5"], "recommended_action": "move_parts_locally"}}
                if name == "auto_heal_1_move":
                    bp_p.write_text(json.dumps({"width_mm": 60, "height_mm": 50, "layers": 4, "components": {"C5": {"x_mm": 23, "y_mm": 22}}}), encoding="utf-8")
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.05, "parsed": {"ok": True}}
                if name == "auto_heal_1_route":
                    route_p.write_text(json.dumps({"passed": True, "failed_connections": []}), encoding="utf-8")
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.4, "parsed": {"passed": True, "failed_connections": []}}
                if name == "pcb_apply_route":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.2, "parsed": {"ok": True, "bitmap_silkscreen": {"ok": True, "applied": 5, "annotations_created": 2, "annotation_texts": ["USB-C 5V"]}}}
                if name == "audit_pcb":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.2, "parsed": {"summary": {"drcPassed": True, "drcCount": 0}}}
                raise AssertionError(f"Unexpected step {name}")

            with mock.patch.object(fr, "_run_step", side_effect=fake_run_heal_ok):
                res_heal = fr.run_pcb_stage(proj, "sess1", layers=4, auto_heal=True, max_heal_rounds=2)
            self.assertTrue(res_heal["ok"], res_heal)
            self.assertEqual(len(res_heal["auto_heal_history"]), 1)
            self.assertTrue(res_heal["auto_heal_history"][0]["accepted"])
            self.assertEqual(json.loads(bp_p.read_text(encoding="utf-8"))["components"]["C5"]["x_mm"], 23)

        # 4) --auto-heal strictly rolls back blueprint when nudge worsens failure count!
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            hw = proj / "hardware"
            hw.mkdir(parents=True)
            bp_p = hw / "pcb_blueprint.json"
            pads_p = hw / "pcb_pads.json"
            route_p = hw / "route_plan.json"
            orig_bp = json.dumps({"width_mm": 60, "height_mm": 50, "layers": 4, "components": {"C5": {"x_mm": 20, "y_mm": 20}}})
            bp_p.write_text(orig_bp, encoding="utf-8")

            def fake_run_heal_worse(name, cmd, timeout_s=240):
                if name == "pcb_layout_import":
                    pads_p.write_text(json.dumps({"pads": [], "layers": 4}), encoding="utf-8")
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "body_overlaps": []}}
                if name == "pcb_placer_auto":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True}}
                if name in ("pcb_layout_refresh", "auto_heal_1_layout", "auto_heal_1_rollback_layout"):
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "body_overlaps": []}}
                if name == "pcb_route":
                    route_p.write_text(json.dumps({"passed": False, "failed_connections": ["S1: C5.1"]}), encoding="utf-8")
                    return {"step": name, "ok": False, "returncode": 1, "elapsed_s": 0.5, "parsed": {"passed": False, "failed_connections": ["S1: C5.1"], "blocker_components": ["C5"], "recommended_action": "move_parts_locally"}}
                if name == "auto_heal_1_move":
                    bp_p.write_text(json.dumps({"width_mm": 60, "height_mm": 50, "layers": 4, "components": {"C5": {"x_mm": 23, "y_mm": 22}}}), encoding="utf-8")
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.05, "parsed": {"ok": True}}
                if name == "auto_heal_1_route":
                    route_p.write_text(json.dumps({"passed": False, "failed_connections": ["S1: C5.1", "S2: C5.2", "S3: C5.3"]}), encoding="utf-8")
                    return {"step": name, "ok": False, "returncode": 1, "elapsed_s": 0.4, "parsed": {"passed": False, "failed_connections": ["S1: C5.1", "S2: C5.2", "S3: C5.3"], "blocker_components": ["C5"], "recommended_action": "move_parts_locally"}}
                raise AssertionError(f"Unexpected step {name}")

            with mock.patch.object(fr, "_run_step", side_effect=fake_run_heal_worse):
                res_rb = fr.run_pcb_stage(proj, "sess1", layers=4, auto_heal=True, max_heal_rounds=1)
            self.assertFalse(res_rb["ok"])
            self.assertEqual(res_rb["auto_heal_history"][0]["reason"], "no_improvement_rollback")
            # Original blueprint MUST be cleanly restored!
            self.assertEqual(bp_p.read_text(encoding="utf-8"), orig_bp)


if __name__ == "__main__":
    unittest.main()
