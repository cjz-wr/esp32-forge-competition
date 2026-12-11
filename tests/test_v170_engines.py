#!/usr/bin/env python3
"""Comprehensive unit tests for ESP32-Forge v1.7.0 Speed & Precision Engines:
  1. parts_cache.py: SQLite cache (120+ seeds), parametric search, EasyEDA symbol pinout +
     footprint_mm parser, smart `needs_datasheet` gate, L1 cache persistence.
  2. eda_bridge.py: `create-project --new-session --dry-run` isolated headless launch &
     `inspect-parts --no-net` CLI integration.
  3. subcircuits.py & netlist_to_board.py: 10 verified subcircuit blocks, multi-instance
     expansion, 4-layer industrial gateway compilation with compact board sizing & semantic roles.
  4. parallel_prep.py: multi-threaded Phase-1 startup prep (offline dry-run).
  5. pcb_placer.py: Pin-Aware decoupling/series/pull_array snapping, board packing density
     metric (`BOARD_TOO_SPARSE`), and `--shrink-wrap` auto-trim with 0 overlaps.
  6. pcb_silkscreen.py: 2D bitmap occupancy grid avoiding pads, vias, mounting holes,
     component bodies, white silkscreen lines, static board title text, and Local Rip-Up!
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import eda_bridge  # noqa: E402
import netlist_to_board  # noqa: E402
import parallel_prep  # noqa: E402
import parts_cache  # noqa: E402
import pcb_builder  # noqa: E402
import pcb_placer  # noqa: E402
import pcb_silkscreen  # noqa: E402
import sch_builder  # noqa: E402
import subcircuits  # noqa: E402
import troubleshoot_tree  # noqa: E402


class TestV170PartsCacheAndIntrospection(unittest.TestCase):
    def test_seed_cache_and_parametric_search(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "cache.sqlite")
            hits = parts_cache.search_local_cache("10uF 25V 0805", basic_only=True, db_path=db)
            self.assertTrue(any(h["lcsc"] == "C15850" for h in hits))
            w_hits = parts_cache.search_local_cache("W5500", db_path=db)
            self.assertTrue(any(h["lcsc"] == "C32843" for h in w_hits))
            self.assertGreaterEqual(len(parts_cache.SEED_PARTS), 105)

    def test_parse_easyeda_symbol_pinout_and_smart_datasheet_gate(self) -> None:
        # Digital chip with complete clear pin names -> needs_datasheet = False
        mock_digital = {
            "easyeda_component_details": {
                "easyeda_json": {
                    "title": "CA-IS3082WX",
                    "description": "Isolated RS485",
                    "dataStr": {
                        "head": {
                            "c_para": {
                                "name": "CA-IS3082WX",
                                "package": "SOIC-16",
                                "Manufacturer": "Chipanalog",
                                "Manufacturer Part": "CA-IS3082WX",
                                "JLCPCB Part Class": "Extended Part",
                            }
                        },
                        "shape": [
                            "P~show~0~1~0~0~0~gge1^^0~0^^0~0~0~0~VDDA~0",
                            "P~show~0~2~0~10~0~gge2^^0~0^^0~0~0~0~GNDA~0",
                            "P~show~0~12~100~0~0~gge12^^0~0^^0~0~0~0~A~0",
                            "P~show~0~13~100~10~0~gge13^^0~0^^0~0~0~0~B~0",
                        ],
                    },
                    "packageDetail": {"dataStr": {"BBox": {"width": 41.6, "height": 44.8}}},
                    "lcsc": {"url": "https://lcsc.com/product-detail/C970942.html"},
                }
            }
        }
        rec = parts_cache.parse_easyeda_component_json("C970942", mock_digital)
        self.assertEqual(rec["pin_count"], 4)
        self.assertEqual(rec["pins"][0], {"num": "1", "name": "VDDA"})
        self.assertEqual(rec["pins"][2], {"num": "12", "name": "A"})
        self.assertAlmostEqual(rec["footprint_mm"][0], 10.57, places=1)
        self.assertFalse(rec["needs_datasheet"])

        # Analog Buck with FB pin -> needs_datasheet = True with analog_formula_pins reason
        needs_buck, reasons_buck = parts_cache.evaluate_datasheet_need(
            [{"num": "1", "name": "GND"}, {"num": "2", "name": "SW"}, {"num": "3", "name": "VIN"}, {"num": "4", "name": "FB"}, {"num": "5", "name": "EN"}]
        )
        self.assertTrue(needs_buck)
        self.assertTrue(any("analog_formula_pins" in r for r in reasons_buck))

        # MagJack with unnamed pins -> needs_datasheet = True with unnamed_pins reason
        needs_mj, reasons_mj = parts_cache.evaluate_datasheet_need(
            [{"num": "1", "name": "TD+"}, {"num": "4", "name": ""}, {"num": "5", "name": ""}]
        )
        self.assertTrue(needs_mj)
        self.assertTrue(any("unnamed_pins" in r for r in reasons_mj))

    def test_l1_upsert_and_offline_inspect_cache_hit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "cache.sqlite")
            conn = parts_cache._open_db(db)
            parts_cache.upsert_part(
                conn,
                {
                    "lcsc": "C32843",
                    "title": "W5500",
                    "package": "LQFP-48",
                    "footprint_mm": [9.5, 9.5],
                    "pins": [{"num": "1", "name": "TXN"}, {"num": "2", "name": "TXP"}],
                    "needs_datasheet": False,
                    "source": "jlcsearch",
                },
            )
            conn.close()
            res = parts_cache.inspect_parts(["w5500"], use_network=False, db_path=db)
            self.assertTrue(res["ok"])
            self.assertEqual(res["cache_hits"], 1)
            self.assertTrue(res["skip_web_search_recommended"])
            self.assertEqual(res["parts"][0]["pin_count"], 2)

    def test_eda_bridge_new_session_dry_run(self) -> None:
        res = eda_bridge.create_and_open_project(None, "IGW-S3", new_session=True, dry_run=True)
        self.assertTrue(res["ok"])
        self.assertTrue(res["new_session"])
        self.assertEqual(res["stages"][0]["stage"], "0_open_isolated_headless_session")


class TestV170SubcircuitsAndParallelPrep(unittest.TestCase):
    def test_expand_full_4layer_industrial_gateway_from_blocks(self) -> None:
        circuit = {
            "project_name": "IGW-S3-4L",
            "layers": 4,
            "uses": [
                {"block": "esp32s3_core"},
                {"block": "buck_24v_5v"},
                {"block": "ldo_5v_3v3"},
                {"block": "w5500_magjack"},
                {"block": "rs485_iso"},
                {"block": "spi_display_hdr"},
            ],
            "nets": {
                "ETH_SCK": [["U1", "18"]],
                "ETH_MOSI": [["U1", "19"]],
                "ETH_MISO": [["U1", "20"]],
                "ETH_CS": [["U1", "21"]],
            },
        }
        sch_bp, pcb_bp = netlist_to_board.compile_circuit_to_blueprints(circuit)
        self.assertEqual(sch_builder.validate_sch_blueprint(sch_bp), [])
        self.assertEqual(pcb_builder.validate_pcb_blueprint(pcb_bp), [])
        self.assertEqual(pcb_bp["layers"], 4)
        self.assertGreaterEqual(len(sch_bp["components"]), 55)
        # Compact 4-layer sizing stays comfortably under 100x100mm free-prototype limit!
        self.assertLessEqual(pcb_bp["width_mm"], 96.0)
        self.assertLessEqual(pcb_bp["height_mm"], 96.0)
        # Semantic roles & groups propagated into PCB components
        roles = {c.get("role") for c in pcb_bp["components"].values() if c.get("role")}
        self.assertIn("decouple", roles)
        self.assertIn("crystal", roles)
        self.assertIn("series", roles)

    def test_parallel_prep_dry_run_offline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "cache.sqlite")
            rep = parallel_prep.run_parallel_prep(
                "IGW-Test",
                blocks=["esp32s3_core", "w5500_magjack"],
                extra_parts=["C32843", "C9006"],
                use_network=False,
                db_path=db,
                dry_run=True,
            )
            self.assertTrue(rep["ok"])
            self.assertEqual(len(rep["blocks"]["matched"]), 2)
            self.assertEqual(rep["inspected_parts"]["count"], 2)


class TestV170PinAwarePlacerAndShrinkWrap(unittest.TestCase):
    def test_pin_aware_decouple_series_and_shrink_wrap(self) -> None:
        # Build an oversized 95x75mm board with poorly placed decoupling cap & series resistor
        bp = {
            "width_mm": 95.0,
            "height_mm": 75.0,
            "layers": 4,
            "mounting_holes": [
                {"ref": "MH1", "x": 140.0, "y": 140.0, "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
                {"ref": "MH2", "x": 3600.0, "y": 140.0, "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
                {"ref": "MH3", "x": 140.0, "y": 2810.0, "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
                {"ref": "MH4", "x": 3600.0, "y": 2810.0, "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
            ],
            "components": {
                "J1": {"x_mm": 12.0, "y_mm": 35.0, "rot": 270, "edge": "left"},
                "U1": {"x_mm": 45.0, "y_mm": 38.0, "rot": 0, "group": "CORE"},
                "C1": {"x_mm": 80.0, "y_mm": 62.0, "rot": 0, "group": "CORE", "near": "U1", "role": "decouple"},
                "R1": {"x_mm": 75.0, "y_mm": 15.0, "rot": 90, "group": "CORE", "role": "series"},
                "R2": {"x_mm": 55.0, "y_mm": 45.0, "rot": 0, "group": "CORE", "near": "U1", "role": "pull_array"},
                "R3": {"x_mm": 68.0, "y_mm": 22.0, "rot": 90, "group": "CORE", "near": "U1", "role": "pull_array"},
            },
        }
        MM = pcb_placer.MM_TO_MIL
        pads = {
            "board_w": 95.0 * MM,
            "board_h": 75.0 * MM,
            "components": [
                {"des": "J1", "x": 12.0 * MM, "y": 35.0 * MM, "pad_bbox_mil": [8.0 * MM, 31.0 * MM, 16.0 * MM, 39.0 * MM]},
                {"des": "U1", "x": 45.0 * MM, "y": 38.0 * MM, "pad_bbox_mil": [41.0 * MM, 34.0 * MM, 49.0 * MM, 42.0 * MM]},
                {"des": "C1", "x": 80.0 * MM, "y": 62.0 * MM, "pad_bbox_mil": [79.0 * MM, 61.3 * MM, 81.0 * MM, 62.7 * MM]},
                {"des": "R1", "x": 75.0 * MM, "y": 15.0 * MM, "pad_bbox_mil": [74.3 * MM, 14.0 * MM, 75.7 * MM, 16.0 * MM]},
                {"des": "R2", "x": 55.0 * MM, "y": 45.0 * MM, "pad_bbox_mil": [54.0 * MM, 44.3 * MM, 56.0 * MM, 45.7 * MM]},
                {"des": "R3", "x": 68.0 * MM, "y": 22.0 * MM, "pad_bbox_mil": [67.3 * MM, 21.0 * MM, 68.7 * MM, 23.0 * MM]},
            ],
            "pads": [
                # U1's +3V3 pad sits specifically on its EAST face (49, 38)
                {"des": "U1", "net": "+3V3", "x": 49.0 * MM, "y": 38.0 * MM},
                {"des": "U1", "net": "SIG_A", "x": 41.0 * MM, "y": 36.0 * MM},
                {"des": "J1", "net": "SIG_B", "x": 16.0 * MM, "y": 36.0 * MM},
                {"des": "C1", "net": "+3V3", "x": 79.2 * MM, "y": 62.0 * MM},
                {"des": "C1", "net": "GND", "x": 80.8 * MM, "y": 62.0 * MM},
                {"des": "R1", "net": "SIG_A", "x": 75.0 * MM, "y": 14.2 * MM},
                {"des": "R1", "net": "SIG_B", "x": 75.0 * MM, "y": 15.8 * MM},
            ],
        }
        before = pcb_placer.score_pcb_placement(bp, pads)
        self.assertEqual(before["density_status"], "BOARD_TOO_SPARSE")
        self.assertIsNotNone(before["suggested_compact_mm"])

        out_bp, summary = pcb_placer.auto_place_pcb(bp, pads, pin_aware=True, shrink_wrap=True)
        self.assertIn("C1", summary["pulled_decoupling_caps"])
        self.assertIn("R1", summary["series_aligned"])
        self.assertIn("R2", summary["arrays_aligned"])
        self.assertIn("R3", summary["arrays_aligned"])
        self.assertEqual(summary["after_overlaps"], 0)
        # C1 snapped immediately east of U1 (much closer than 42mm!)
        u1x, u1y = pcb_placer._get_xy_mm(out_bp["components"]["U1"])
        c1x, c1y = pcb_placer._get_xy_mm(out_bp["components"]["C1"])
        self.assertLess(math.hypot(c1x - u1x, c1y - u1y), 10.0)
        # R1 rotated horizontally (0 deg) inline between J1 and U1!
        self.assertEqual(out_bp["components"]["R1"]["rot"], 0)
        # Shrink-wrap significantly compacted the oversized 95x75mm board!
        self.assertLess(out_bp["width_mm"] * out_bp["height_mm"], 95.0 * 75.0 * 0.55)
        self.assertGreater(summary["shrink_wrap"]["area_saved_pct"], 45.0)


class TestV170BitmapSilkscreen(unittest.TestCase):
    def test_bitmap_avoids_pads_silk_lines_static_text_and_handles_dense_ripup(self) -> None:
        scene = {
            "board_w": 1600.0,
            "board_h": 1200.0,
            "components": [
                {"id": "c_u1", "des": "U1", "layer": 1, "pad_bbox": [600, 500, 820, 720], "body_bbox": [600, 500, 820, 720]},
                {"id": "c_r1", "des": "R1", "layer": 1, "pad_bbox": [860, 560, 940, 620], "body_bbox": [860, 560, 940, 620]},
                {"id": "c_r2", "des": "R2", "layer": 1, "pad_bbox": [860, 650, 940, 710], "body_bbox": [860, 650, 940, 710]},
                {"id": "c_c1", "des": "C1", "layer": 1, "pad_bbox": [500, 560, 570, 620], "body_bbox": [500, 560, 570, 620]},
            ],
            "pads": [
                {"x": 620, "y": 520, "w": 40, "h": 40, "layer": 1},
                {"x": 800, "y": 700, "w": 40, "h": 40, "layer": 1},
            ],
            "vias": [{"x": 710, "y": 755, "diameter": 24}],
            "mounting_holes": [{"x": 140, "y": 140, "keepout_radius_mil": 118}],
            # White silkscreen border sitting right above U1 -> designator must NOT overlap it!
            "silk_lines": [
                {"layer": 3, "x1": 595, "y1": 740, "x2": 825, "y2": 740, "width": 6},
            ],
            # Static board title sitting below U1
            "static_texts": [
                {"layer": 3, "text": "IGW-S3 V1.0", "x": 600, "y": 460, "rot": 0, "font_size": 40},
            ],
            "designators": [
                {"id": "a1", "parent_id": "c_u1", "text": "U1", "layer": 3, "x": 710, "y": 610, "rot": 180},
                {"id": "a2", "parent_id": "c_r1", "text": "R1", "layer": 3, "x": 900, "y": 590, "rot": 270},
                {"id": "a3", "parent_id": "c_r2", "text": "R2", "layer": 3, "x": 900, "y": 680, "rot": 0},
                {"id": "a4", "parent_id": "c_c1", "text": "C1", "layer": 3, "x": 535, "y": 590, "rot": 0},
            ],
        }
        plan = pcb_silkscreen.plan_silkscreen(scene)
        self.assertTrue(plan["ok"])
        self.assertEqual(plan["moved"], 4)
        self.assertEqual(plan["unplaced_count"], 0)
        self.assertEqual(plan["pad_overlaps"], 0)
        self.assertEqual(plan["silk_line_overlaps"], 0)
        self.assertEqual(plan["text_overlaps"], 0)
        # Verify ALL placements use strictly upright angles (0 or 90) and readable JLCPCB font >= 22mil
        boxes = []
        for p in plan["placements"]:
            self.assertIn(p["rot"], (0, 90))
            self.assertGreaterEqual(p["font_size"], 22.0)
            self.assertGreaterEqual(p["line_width"], 4.5)
            boxes.append(p["box"])
        # Verify ZERO pairwise overlap among placed designator boxes
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                overlaps = not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])
                self.assertFalse(overlaps, f"Designator boxes overlapped: {a} vs {b}")


class TestV171FieldBugFixes(unittest.TestCase):
    def test_v171_subcircuit_live_pin_fixes(self) -> None:
        # 1. typec_5v_cc uses real C165948 shell pins 1..4 (not EH1..EH4)
        tc = subcircuits.VERIFIED_BLOCKS["typec_5v_cc"]
        gnd_pins = [p for _, p in tc["nets"]["@GND"]]
        self.assertIn("1", gnd_pins)
        self.assertNotIn("EH1", gnd_pins)

        # 2. w5500_magjack connects Pin 20 -> ETH_TOCAP (not GND!), Pin 29 -> GND, PMODE 43/44/45 -> 3V3
        w = subcircuits.VERIFIED_BLOCKS["w5500_magjack"]
        w_gnd = [p for r, p in w["nets"]["@GND"] if r == "U_ETH"]
        w_3v3 = [p for r, p in w["nets"]["@3V3"] if r == "U_ETH"]
        self.assertNotIn("20", w_gnd)
        self.assertIn("29", w_gnd)
        self.assertIn("43", w_3v3)
        self.assertIn("44", w_3v3)
        self.assertIn("45", w_3v3)
        self.assertIn(["U_ETH", "20"], w["nets"]["ETH_TOCAP"])

        # 3. buck_24v_5v uses 13.3k_0603 (5.08V exact) and rs485_iso uses official hdr_1x2 (not missing C118193)
        self.assertTrue(any(p["part"] == "13.3k_0603" for p in subcircuits.VERIFIED_BLOCKS["buck_24v_5v"]["parts"]))
        self.assertTrue(any(p["part"] == "hdr_1x2" for p in subcircuits.VERIFIED_BLOCKS["rs485_iso"]["parts"]))

    def test_all_subcircuit_blocks_zero_double_net_pin_shorts(self) -> None:
        """Hard invariant: NO verified subcircuit block may ever assign the same (part, pin) to 2+ nets or to both net & NC!"""
        for bname, blk in subcircuits.VERIFIED_BLOCKS.items():
            pin_owner: dict = {}
            part_ids = {p["id"] for p in blk["parts"]}
            for p in blk["parts"]:
                self.assertIn(p["part"], netlist_to_board.COMMON_LCSC_PARTS, f"{bname}: unknown alias {p['part']}")
            for net_name, eps in blk["nets"].items():
                for lid, pnum in eps:
                    self.assertIn(lid, part_ids, f"{bname}.{net_name}: unknown local part id {lid}")
                    key = (lid, str(pnum))
                    if key in pin_owner:
                        self.fail(f"SHORT in block {bname}: {lid}.{pnum} assigned to both '{pin_owner[key]}' and '{net_name}'!")
                    pin_owner[key] = net_name
            for lid, pnum in blk.get("nc_pins") or []:
                key = (lid, str(pnum))
                self.assertNotIn(key, pin_owner, f"CONFLICT in block {bname}: {lid}.{pnum} is both wired to '{pin_owner.get(key)}' and NC!")

    def test_sch_builder_reposition_and_auto_nc(self) -> None:
        bp = {
            "sheet_size": "A3",
            "components": [
                {"ref": "U1", "lcsc": "C32843", "x": 300, "y": 800, "rot": 0},
                {"ref": "R1", "lcsc": "C25804", "x": 500, "y": 800, "rot": 0},
            ],
            "zones": [{"title": "ETH", "x": 150, "y": 950, "w": 500, "h": 300}],
            "wires": [{"net": "SIG1", "pins": [["U1", "1"], ["R1", "1"]]}],
            "power_rails": [],
            "gnd_pins": [["U1", "2"], ["R1", "2"]],
            "cross_labels": [],
            "nc_pins": {},
        }
        js = sch_builder.build_reposition_js(bp, page_index=2)
        self.assertIn("setState_X", js)
        self.assertNotIn("batchSearchDevices", js)
        # v1.7.4: reposition clears stale wires & old NetFlags ONLY (never real components!), scopes to current page (false), and settles 250ms
        self.assertIn("sch_PrimitiveWire", js)
        self.assertIn("ct === 'netflag' || ct === 'netport'", js)
        self.assertIn("getAll(undefined, false)", js)
        self.assertNotIn("getAll(undefined, true)", js)
        self.assertIn("setTimeout(r, 250)", js)
        js_keep = sch_builder.build_reposition_js(bp, page_index=2, clear_wires=False)
        self.assertIn('"clearWires": false', js_keep)

        pins_data = {
            "pageUuid": "pg-1",
            "components": [
                {
                    "ref": "U1",
                    "x": 300,
                    "y": 800,
                    "pins": [
                        {"num": "1", "name": "TXN", "x": 360, "y": 810, "rot": 0},
                        {"num": "2", "name": "GND", "x": 360, "y": 790, "rot": 0},
                        {"num": "12", "name": "NC", "x": 360, "y": 770, "rot": 0},
                        {"num": "13", "name": "NC", "x": 360, "y": 750, "rot": 0},
                    ],
                },
                {
                    "ref": "R1",
                    "x": 500,
                    "y": 800,
                    "pins": [
                        {"num": "1", "name": "1", "x": 480, "y": 810, "rot": 180},
                        {"num": "2", "name": "2", "x": 520, "y": 810, "rot": 0},
                    ],
                },
            ],
        }
        plan = sch_builder.compile_wire_plan(bp, pins_data, auto_nc=True)
        self.assertIn("12", plan["nc_pins"].get("U1", []))
        self.assertIn("13", plan["nc_pins"].get("U1", []))
        self.assertNotIn("1", plan["nc_pins"].get("U1", []))
        self.assertNotIn("2", plan["nc_pins"].get("U1", []))

    def test_v172_troubleshoot_tree_query_and_diagnose(self) -> None:
        tree_txt = troubleshoot_tree.render_tree_text()
        self.assertIn("[SCH-ERC]", tree_txt)
        self.assertIn("[PCB-DRC]", tree_txt)
        self.assertIn("[HW-SIGN]", tree_txt)

        hits = troubleshoot_tree.query_tree(["SHOWDANDLING", "FLAGTONET", "W5500"])
        ids = {h["id"] for h in hits}
        self.assertIn("SCH-ERC-01", ids)
        self.assertIn("SCH-ERC-02", ids)
        self.assertIn("HW-SIGN-03", ids)

        mock_audit = {
            "kind": "sch",
            "ercCount": 3,
            "ercDetails": [
                {"type": "warn", "rule": "SHOWDANDLING"},
                {"type": "warn", "rule": "FLAGTONET"},
                {"type": "warn", "rule": "ATTRMATCHCODE"},
            ],
        }
        diag = troubleshoot_tree.diagnose_audit_report(mock_audit)
        self.assertTrue(diag["ok"])
        self.assertEqual(diag["total_rules_detected"], 3)
        diag_ids = {d["node_id"] for d in diag["diagnoses"]}
        self.assertEqual(diag_ids, {"SCH-ERC-01", "SCH-ERC-02", "SCH-ERC-06"})

    def test_v174_multipin_ic_zero_flagtonet_and_out_of_sheet(self) -> None:
        """Regression test for W5500 / ESP32-S3 48-pin ICs near left border:
        MUST NEVER stack Ground flags 10mil apart (FLAGTONET) or push flags/wires to x < 40 (OBJECTOUTSIDESHEET)."""
        # Build a realistic 48-pin W5500-like symbol at x=160 with left pins at x=95 (rot=180)
        left_spec = [
            ("1", "TXN", "ETH_TXN"),
            ("2", "TXP", "ETH_TXP"),
            ("3", "AGND", "GND"),
            ("4", "AVDD", "+3V3"),
            ("5", "RXN", "ETH_RXN"),
            ("6", "RXP", "ETH_RXP"),
            ("7", "AGND", "GND"),
            ("8", "AVDD", "+3V3"),
            ("9", "AGND", "GND"),
            ("10", "EXRES1", "ETH_EXRES"),
            ("11", "AVDD", "+3V3"),
            ("12", "NC", None),
            ("14", "AGND", "GND"),
            ("15", "AVDD", "+3V3"),
            ("16", "AGND", "GND"),
            ("17", "AVDD", "+3V3"),
            ("20", "TOCAP", "ETH_TOCAP"),
            ("21", "AVDD", "+3V3"),
            ("28", "VDD", "+3V3"),
            ("29", "GND", "GND"),
        ]
        pins = []
        gnd_pins = []
        pwr_pins = []
        cross_labels = []
        y_top = 1005.0
        for idx, (pnum, pname, net) in enumerate(left_spec):
            py = y_top - idx * 15.0
            pins.append({"num": pnum, "name": pname, "x": 95.0, "y": py, "rot": 180})
            if net == "GND":
                gnd_pins.append(["U3", pnum])
            elif net == "+3V3":
                pwr_pins.append(["U3", pnum])
            elif net:
                cross_labels.append({"net": net, "pins": [["U3", pnum]]})
        # Add 20 right-side pins so total pin count reflects a 40+ pin IC
        for idx in range(20):
            pins.append({"num": str(30 + idx), "name": f"IO{idx}", "x": 225.0, "y": y_top - idx * 15.0, "rot": 0})

        bp = {
            "sheet_size": "A3",
            "components": [{"ref": "U3", "lcsc": "C32843", "x": 160.0, "y": 850.0, "rot": 0}],
            "wires": [],
            "power_rails": [{"net": "+3V3", "pins": pwr_pins}],
            "gnd_pins": gnd_pins,
            "cross_labels": cross_labels,
            "nc_pins": {},
        }
        pins_data = {"pageUuid": "pg-w5500", "components": [{"ref": "U3", "x": 160.0, "y": 850.0, "pins": pins}]}
        plan = sch_builder.compile_wire_plan(bp, pins_data, auto_nc=True)
        self.assertEqual(plan["unresolved"], [])
        self.assertEqual(plan["collisions"], [])

        # 1. ZERO out-of-sheet wires, flags, or labels (x >= 40, y <= 1130)
        for w in plan["wires"]:
            x1, y1, x2, y2 = w["seg"]
            self.assertGreaterEqual(min(x1, x2), 40.0, f"Wire escaped left edge: {w}")
            self.assertLessEqual(max(y1, y2), 1130.0, f"Wire escaped top edge: {w}")
        for f in plan["flags"]:
            self.assertGreaterEqual(f["x"], 40.0, f"Flag escaped left edge: {f}")
            self.assertLessEqual(f["y"], 1130.0, f"Flag escaped top edge: {f}")
        for l in plan["labels"]:
            self.assertGreaterEqual(l["x"], 40.0, f"Label escaped left edge: {l}")
            self.assertLessEqual(l["y"], 1130.0, f"Label escaped top edge: {l}")

        # 2. ZERO stacked colliding Ground flags (no two Ground flags within 25mil vertically on same X band)
        gnd_flags = [f for f in plan["flags"] if f["kind"] == "Ground"]
        for i in range(len(gnd_flags)):
            for j in range(i + 1, len(gnd_flags)):
                dx = abs(gnd_flags[i]["x"] - gnd_flags[j]["x"])
                dy = abs(gnd_flags[i]["y"] - gnd_flags[j]["y"])
                self.assertFalse(dx < 25.0 and dy < 25.0, f"Stacked Ground flags collide: {gnd_flags[i]} vs {gnd_flags[j]}")

        # 3. Mid-side GND & +3V3 pins cleanly converted to compact 20-mil NetLabels
        lbl_nets = {l["net"] for l in plan["labels"]}
        self.assertIn("GND", lbl_nets)
        self.assertIn("+3V3", lbl_nets)

    def test_v174_sch_placer_enforces_heavy_ic_left_margin(self) -> None:
        from scripts import sch_placer
        bp = {
            "sheet_size": "A3",
            "components": [
                {"ref": "U3", "lcsc": "C32843", "x": 80.0, "y": 800.0, "rot": 0},
                {"ref": "R1", "lcsc": "C25804", "x": 400.0, "y": 800.0, "rot": 0},
            ],
            "wires": [],
        }
        placed, _ = sch_placer.auto_place_schematic(bp)
        u3 = next(c for c in placed["components"] if c["ref"] == "U3")
        self.assertGreaterEqual(u3["x"], 160.0, f"Heavy IC U3 too close to left border: x={u3['x']}")

    def test_v175_mcu_u1_lock_and_gpio_shorthand(self) -> None:
        """Regardless of `uses` order, esp32s3_core MUST deterministically claim U1 (never drift to U3!)."""
        circuit = {
            "project_name": "Gateway-U1-Lock",
            "layers": 4,
            "uses": [
                {"block": "buck_24v_5v", "group": "PWR"},
                {"block": "ldo_5v_3v3", "group": "PWR3V3"},
                {
                    "block": "esp32s3_core",
                    "group": "MCU",
                    "gpio": {"20": "ETH_SCK", "19": "ETH_MOSI"},
                },
                {"block": "w5500_magjack", "group": "ETH"},
            ],
            "nets": {
                "ETH_CS": [["U1", "18"]],
            },
        }
        expanded = subcircuits.expand_circuit_blocks(circuit)
        bmap = expanded.get("_block_ref_map") or {}
        self.assertEqual(bmap["esp32s3_core"]["U"], "U1")
        self.assertEqual(bmap["buck_24v_5v"]["U_BUCK"], "U2")
        self.assertEqual(bmap["ldo_5v_3v3"]["U_LDO"], "U3")
        self.assertEqual(bmap["w5500_magjack"]["U_ETH"], "U4")
        self.assertIn(["U1", "20"], expanded["nets"]["ETH_SCK"])
        self.assertIn(["U1", "19"], expanded["nets"]["ETH_MOSI"])
        # Full compile must succeed with clear_existing_components defaulting to True
        sch_bp, _ = netlist_to_board.compile_circuit_to_blueprints(circuit)
        self.assertTrue(sch_bp["clear_existing_components"])

    def test_v175_offline_pin_check_catches_wrong_pin_instantly(self) -> None:
        """0.05s offline compile check MUST reject 6-pin TPS54302 wired to pin 20 or unknown ref U99."""
        bad_circuit = {
            "project_name": "Bad-Pin-Catch",
            "uses": [
                {"block": "buck_24v_5v", "group": "PWR"},
                {"block": "esp32s3_core", "group": "MCU"},
            ],
            "nets": {
                "ETH_SCK": [["U2", "20"]],  # U2 is 6-pin TPS54302!
                "BAD_NET": [["U99", "1"]],  # U99 does not exist!
            },
        }
        with self.assertRaises(ValueError) as ctx:
            netlist_to_board.compile_circuit_to_blueprints(bad_circuit)
        msg = str(ctx.exception)
        self.assertIn("Invalid pin U2.20", msg)
        self.assertIn("Unknown refdes 'U99'", msg)
        self.assertIn("block_ref_map", msg)

    def test_v175_place_idempotent_clear_by_default(self) -> None:
        bp = {
            "sheet_size": "A3",
            "components": [{"ref": "R1", "lcsc": "C25804", "x": 300, "y": 800}],
        }
        js_default = sch_builder.build_place_js(bp)
        self.assertIn("existingNonSheetIds", js_default)
        self.assertIn("if (true) {\n  // Idempotent clean-slate wipe", js_default)
        js_append = sch_builder.build_place_js(bp, append=True)
        self.assertIn("if (false) {\n  // Idempotent clean-slate wipe", js_append)

    def test_v176_weighted_split_pages_and_electrical_erc_gate(self) -> None:
        """Heavy-IC 4-layer gateway must auto-split into >= 3 spacious pages on try #1 (not cramped 2 pages!),
        and wire/audit-live JS must compute electricalErcPassed ignoring benign ATTRMATCHCODE hints."""
        from scripts import eda_bridge, sch_placer

        circuit = {
            "project_name": "Gateway-Weighted-Split",
            "layers": 4,
            "uses": [
                {"block": "buck_24v_5v", "group": "PWR_24V"},
                {"block": "ldo_5v_3v3", "group": "PWR_3V3"},
                {"block": "esp32s3_core", "group": "MCU"},
                {"block": "w5500_magjack", "group": "ETH"},
                {"block": "rs485_iso", "group": "RS485"},
                {"block": "spi_display_hdr", "group": "DISPLAY"},
                {"block": "typec_5v_cc", "group": "USB"},
            ],
        }
        sch_bp, _ = netlist_to_board.compile_circuit_to_blueprints(circuit)
        pages, meta = sch_placer.split_schematic_pages(sch_bp, max_per_page=45)
        self.assertTrue(meta["split_performed"])
        self.assertGreaterEqual(len(pages), 3, f"Expected >= 3 spacious pages for heavy-IC gateway, got {len(pages)}")
        # Check electricalErcPassed exists in both build_wire_js and BUILTIN_AUDIT_SCH_JS
        wjs = sch_builder.build_wire_js({"wires": [], "flags": [], "labels": [], "zones": [], "notes": []})
        self.assertIn("electricalErcPassed", wjs)
        self.assertIn("ATTRMATCHCODE", wjs)
        self.assertIn("electricalErcPassed", eda_bridge.BUILTIN_AUDIT_SCH_JS)
        self.assertIn("ATTRMATCHCODE", eda_bridge.BUILTIN_AUDIT_SCH_JS)

    def test_v180_same_edge_connector_slotting_and_forge_run_and_dsh_overlay(self) -> None:
        """v1.8.0 regression tests:
        1. Multiple bottom-edge connectors (USB1 + J1 + J3) auto-slot cleanly without overlapping.
        2. `forge_run.py --stage all --dry-run` emits complete sch+pcb plan.
        3. `install_skill.py` injects DSH fast-lane guardrail ONLY for `dsh` platform."""
        from scripts import forge_run, install_skill, pcb_placer

        bp = {
            "width_mm": 70.0,
            "height_mm": 62.0,
            "layers": 4,
            "components": {
                "USB1": {"x": 700.0, "y": 150.0, "rot": 0, "edge": "bottom"},
                "J1": {"x": 720.0, "y": 150.0, "rot": 0, "edge": "bottom"},
                "J3": {"x": 740.0, "y": 150.0, "rot": 0, "edge": "bottom"},
            },
        }
        placed, _ = pcb_placer.auto_place_pcb(bp)
        xs = sorted(placed["components"][r]["x"] for r in ("USB1", "J1", "J3"))
        # All 3 bottom connectors must be cleanly separated (> 400 mil = 10mm apart, never stacked!)
        self.assertGreater(xs[1] - xs[0], 350.0, f"Bottom connectors collided: {xs}")
        self.assertGreater(xs[2] - xs[1], 350.0, f"Bottom connectors collided: {xs}")

        # 2. forge_run.py dry-run plan includes both sch & pcb stages
        with tempfile.TemporaryDirectory() as td:
            plan = forge_run.build_stage_plan("all", Path(td), None, "sess-1", layers=4)
            step_names = [s["step"] for s in plan["steps"]]
            for req in ("compile", "split_pages", "audit_sch", "pcb_layout_import", "pcb_placer_auto", "pcb_route", "pcb_apply_route", "audit_pcb"):
                self.assertIn(req, step_names)

            # 3. install_skill DSH overlay injects fast-lane banner ONLY on `dsh`
            repo_root = Path(__file__).resolve().parent.parent
            dsh_dst = Path(td) / "dsh_skill"
            cop_dst = Path(td) / "cop_skill"
            install_skill.install_to_target(repo_root, dsh_dst, platform="dsh")
            install_skill.install_to_target(repo_root, cop_dst, platform="copilot")
            dsh_md = (dsh_dst / "SKILL.md").read_text(encoding="utf-8")
            cop_md = (cop_dst / "SKILL.md").read_text(encoding="utf-8")
            dsh_q = (dsh_dst / "references" / "quality-mode-rules.md").read_text(encoding="utf-8")
            cop_q = (cop_dst / "references" / "quality-mode-rules.md").read_text(encoding="utf-8")
            self.assertIn("DSH (DeepSeek Harness)", dsh_md)
            self.assertIn("DSH 严格走 5 步极速总控", dsh_md)
            self.assertIn("forge_run.py", dsh_md)
            self.assertIn("DSH (DeepSeek Harness)", dsh_q)
            self.assertIn("forge_run.py --stage sch", dsh_q)
            self.assertNotIn("DSH (DeepSeek Harness)", cop_md)
            self.assertNotIn("DSH (DeepSeek Harness)", cop_q)

            # 4. Fine-pitch 4-sided IC (W5500) pinched between J2 (left) & USB1 (bottom) shifts inward automatically
            pinched_bp = {
                "width_mm": 70.0,
                "height_mm": 64.0,
                "layers": 4,
                "components": {
                    "J2": {"x": 300.0, "y": 1100.0, "rot": 270, "edge": "left"},
                    "USB1": {"x": 600.0, "y": 200.0, "rot": 0, "edge": "bottom"},
                    "U4": {"x": 550.0, "y": 550.0, "rot": 0},
                },
            }
            fake_w5500_pads = {
                "pads": [
                    {"des": "U4", "num": str(i + 1), "x": 550.0, "y": 550.0, "layer": 1, "size": ["OVAL", 10.6, 59.1]}
                    for i in range(48)
                ],
                "components": [
                    {"des": "U4", "x": 550.0, "y": 550.0, "pad_bbox_mil": [400.0, 400.0, 700.0, 700.0]},
                    {"des": "J2", "x": 300.0, "y": 1100.0, "pad_bbox_mil": [50.0, 800.0, 600.0, 1400.0]},
                    {"des": "USB1", "x": 600.0, "y": 200.0, "pad_bbox_mil": [420.0, 80.0, 780.0, 340.0]},
                ],
            }
            unpinched, _ = pcb_placer.auto_place_pcb(pinched_bp, pads_data=fake_w5500_pads)
            self.assertGreater(unpinched["components"]["U4"]["x"], 800.0, "W5500 should shift right away from J2/USB1 corner!")

    def test_v182_body_bbox_edge_push_and_4l_drc0_router(self):
        from scripts import pcb_placer, pcb_router

        # 1. Physical body_bbox_mil separation pushes C22 cleanly outside U5 brick housing and C26 inward off right-edge J4
        bp = {
            "width_mm": 76.0,
            "height_mm": 66.0,
            "layers": 4,
            "components": {
                "J4": {"x": 2905.0, "y": 1000.0, "rot": 0, "edge": "right"},
                "C26": {"x": 2925.0, "y": 1000.0, "rot": 0},
                "U5": {"x": 1750.0, "y": 1005.0, "rot": 0},
                "C22": {"x": 1750.0, "y": 1120.0, "rot": 0},
            },
        }
        pads_data = {
            "pads": [],
            "components": [
                {"des": "J4", "x": 2905.0, "y": 1000.0, "pad_bbox_mil": [2870.0, 650.0, 2940.0, 1350.0], "body_bbox_mil": [2850.0, 620.0, 2960.0, 1380.0]},
                {"des": "C26", "x": 2925.0, "y": 1000.0, "pad_bbox_mil": [2905.0, 960.0, 2945.0, 1040.0], "body_bbox_mil": [2895.0, 950.0, 2955.0, 1050.0]},
                {"des": "U5", "x": 1750.0, "y": 1005.0, "pad_bbox_mil": [1580.0, 970.0, 1920.0, 1040.0], "body_bbox_mil": [1505.0, 905.0, 1989.0, 1201.0]},
                {"des": "C22", "x": 1750.0, "y": 1120.0, "pad_bbox_mil": [1690.0, 1090.0, 1810.0, 1150.0], "body_bbox_mil": [1680.0, 1080.0, 1820.0, 1160.0]},
            ],
        }
        cleaned, rep = pcb_placer.auto_place_pcb(bp, pads_data=pads_data, pull_decoupling=False, pin_aware=False)
        self.assertEqual(rep["after_overlaps"], 0, f"Expected 0 body_bbox overlaps, got {rep['after_score']}")
        self.assertLess(cleaned["components"]["C26"]["x"], 2840.0, "C26 must be pushed strictly INWARD away from right-edge J4!")

        # 1b. Fine-pitch USB-C connector keeps >= 2.6mm fanout corridor clear of nearby VBUS cap C4 on Round 1
        usb_bp = {
            "width_mm": 76.0,
            "height_mm": 66.0,
            "layers": 4,
            "components": {
                "USB1": {"x": 500.0, "y": 150.0, "rot": 0, "edge": "bottom"},
                "C4": {"x": 500.0, "y": 320.0, "rot": 0},
            },
        }
        usb_pads = {
            "pads": [],
            "components": [
                {"des": "USB1", "x": 500.0, "y": 150.0, "pad_bbox_mil": [320.0, 20.0, 680.0, 280.0], "body_bbox_mil": [305.0, -30.0, 695.0, 290.0]},
                {"des": "C4", "x": 500.0, "y": 320.0, "pad_bbox_mil": [440.0, 290.0, 560.0, 350.0], "body_bbox_mil": [430.0, 285.0, 570.0, 355.0]},
            ],
        }
        usb_cleaned, _ = pcb_placer.auto_place_pcb(usb_bp, pads_data=usb_pads, pull_decoupling=False, pin_aware=False)
        self.assertGreater(usb_cleaned["components"]["C4"]["y"], 400.0, "C4 must clear USB1 2.8mm inward fanout corridor!")

        # 2. 4L dense 10mil router keeps +3V3 strictly on Inner2 (zero surface bus clog), avoids NPTH slot hole, uses 20/12mil vias
        pads_4l = [
            {"des": "U1", "num": "1", "net": "+3V3", "x": 400.0, "y": 400.0, "layer": 1, "size": ["RECT", 24, 36, 0]},
            {"des": "C1", "num": "1", "net": "+3V3", "x": 900.0, "y": 400.0, "layer": 1, "size": ["RECT", 24, 36, 0]},
            {"des": "U1", "num": "2", "net": "GND", "x": 400.0, "y": 500.0, "layer": 1, "size": ["RECT", 24, 36, 0]},
            {"des": "C1", "num": "2", "net": "GND", "x": 900.0, "y": 500.0, "layer": 1, "size": ["RECT", 24, 36, 0]},
            {"des": "U1", "num": "3", "net": "SIG_A", "x": 300.0, "y": 700.0, "layer": 1, "size": ["RECT", 24, 36, 0]},
            {"des": "C1", "num": "3", "net": "SIG_A", "x": 900.0, "y": 700.0, "layer": 1, "size": ["RECT", 24, 36, 0]},
            {"des": "J2", "num": "NPTH", "net": "", "x": 600.0, "y": 700.0, "layer": 12, "size": ["RECT", 130, 130]},
        ]
        plan = pcb_router.route_pcb_from_pads(pads_4l, board_w=1400.0, board_h=1200.0, antenna_keepout_y=1100.0, grid_mil=10.0, layers=4)
        self.assertTrue(plan["passed"], f"4L router failed: {plan['failed_connections']}")
        # Verify SIG_A detoured cleanly around the NPTH cutout at (600, 700)
        for tr in plan["tracks"]:
            if tr["net"] == "SIG_A":
                d_npth = pcb_router.seg_dist_to_rect(tr["x1"], tr["y1"], tr["x2"], tr["y2"], 600.0, 700.0, 65.0, 65.0)
                self.assertGreaterEqual(d_npth, 12.0, f"SIG_A violated NPTH cutout clearance: {d_npth}mil on {tr}")
        # Verify +3V3 was via-stitched to Inner2 (NOT routed as a long 500mil surface bus!)
        v33_trks = [t for t in plan["tracks"] if t["net"] == "+3V3"]
        self.assertTrue(all(abs(t["x2"] - t["x1"]) + abs(t["y2"] - t["y1"]) < 200.0 for t in v33_trks))
        self.assertTrue(all(v["diameter"] == 20 and v["hole"] == 12 for v in plan["vias"]))


class TestV184QualityGateAndPinmap(unittest.TestCase):
    def test_post_sch_gate_honors_electrical_erc_passed(self) -> None:
        import run_gate

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            rep_dir = proj / "hardware" / "reports"
            rep_dir.mkdir(parents=True, exist_ok=True)
            # Minimal valid schematic snapshot
            (rep_dir / "sch_snapshot.json").write_text(
                json.dumps(
                    {
                        "sheet_count": 1,
                        "sheet_size": "A3",
                        "title_block": {"project_name": "Test", "version": "1.0", "page_size": "A3", "drawn_by": "AI"},
                        "components": [{"ref": "R1", "x": 300, "y": 800, "w": 40, "h": 20}],
                        "wires": [],
                        "zones": [{"x": 150, "y": 950, "w": 300, "h": 250, "lineType": 0, "title": "MAIN"}],
                        "net_flags": [],
                        "net_labels": [],
                    }
                ),
                encoding="utf-8",
            )
            # Benign ATTRMATCHCODE sets ercPassed=False while electricalErcPassed=True -> MUST PASS!
            (rep_dir / "live_sch_audit.json").write_text(
                json.dumps({"ercPassed": False, "electricalErcPassed": True, "electricalErcCount": 0}),
                encoding="utf-8",
            )
            res_ok = run_gate.run_stage_gate("post-sch", proj)
            self.assertTrue(res_ok["passed"], res_ok)
            self.assertTrue(res_ok["details"]["native_erc"]["passed"])
            self.assertTrue(res_ok["details"]["native_erc"]["electrical_erc_passed"])
            self.assertFalse(res_ok["details"]["native_erc"]["raw_erc_passed"])

            # True electrical ERC failure -> MUST STILL FAIL!
            (rep_dir / "live_sch_audit.json").write_text(
                json.dumps({"ercPassed": False, "electricalErcPassed": False, "electricalErcCount": 2}),
                encoding="utf-8",
            )
            res_fail = run_gate.run_stage_gate("post-sch", proj)
            self.assertFalse(res_fail["passed"])
            self.assertTrue(any(f["code"] == "GATE-ERC" for f in res_fail["blocking_fixes"]))

    def test_pcb_checker_v184_calibrations_q02_q06_q13(self) -> None:
        from check_jlcpcb_dfm import run_jlcpcb_dfm

        pcb_4l = {
            "board_w": 3149.6,
            "board_h": 2755.9,
            "antenna_keepout_y": 2335.9,
            "components": [
                {"des": "U1", "x": 1574.8, "y": 2346.9, "rot": 0},
                {"des": "Y1", "x": 1027.6, "y": 1707.5, "width_mm": 3.2, "height_mm": 2.5, "rot": 0},
            ],
            "pads": [
                {"des": "U1", "num": "1", "net": "GND", "x": 1230.3, "y": 2697.1, "layer": 1},
                {"des": "U1", "num": "3", "net": "ESP_EN", "x": 1230.3, "y": 2597.1, "layer": 1},
                {"des": "Y1", "num": "1", "net": "ETH_XI", "x": 984.3, "y": 1674.0, "layer": 1},
                {"des": "Y1", "num": "3", "net": "ETH_XO", "x": 1070.9, "y": 1741.0, "layer": 1},
            ],
            "tracks": [
                # 5.2mil fine-pitch escape stem -> valid on both 2L & 4L (no false PCB-Q06!)
                {"net": "USB_DN", "layer": 1, "x1": 500.0, "y1": 300.0, "x2": 580.0, "y2": 300.0, "width": 5.2},
                # Y1's own crystal nets ETH_XI / ETH_XO -> must NOT trigger foreign-under-crystal PCB-Q13!
                {"net": "ETH_XI", "layer": 1, "x1": 984.3, "y1": 1674.0, "x2": 1020.0, "y2": 1700.0, "width": 6.0},
                {"net": "ETH_XO", "layer": 1, "x1": 1070.9, "y1": 1741.0, "x2": 1030.0, "y2": 1710.0, "width": 6.0},
            ],
            "vias": [
                # Via serving U1 upper pad at y=2600 (< max_real_pad_y+25=2722.1) -> no false PCB-Q02!
                {"net": "ESP_EN", "x": 1350.0, "y": 2600.0, "hole": 12.0, "diameter": 20.0},
            ],
        }
        bc_4l = {"width_mm": 80.0, "height_mm": 70.0, "layers": 4, "free_prototype_eligible": False}
        rep = run_jlcpcb_dfm(pcb_data=pcb_4l, board_config=bc_4l)
        self.assertTrue(rep["passed"], f"Expected 0 false positives on calibrated 4L board, got: {rep['errors']}")

        # Truly thin 4.0mil track on 4L MUST still fail PCB-Q06, and foreign SPI trace under Y1 MUST still fail PCB-Q13!
        pcb_bad = json.loads(json.dumps(pcb_4l))
        pcb_bad["tracks"].append({"net": "SPI_SCK", "layer": 1, "x1": 1010.0, "y1": 1707.5, "x2": 1040.0, "y2": 1707.5, "width": 4.0})
        rep_bad = run_jlcpcb_dfm(pcb_data=pcb_bad, board_config=bc_4l)
        codes = {e["code"] for e in rep_bad["errors"]}
        self.assertIn("PCB-Q06", codes)
        self.assertIn("PCB-Q13", codes)

    def test_deterministic_export_pinmap_from_circuit_true_gpios(self) -> None:
        circuit = {
            "project_name": "ESP32-S3 Gateway Pinmap Test",
            "layers": 4,
            "uses": [
                {
                    "block": "esp32s3_core",
                    "group": "MCU",
                    "gpio": {
                        "4": "SPI_SCK",
                        "5": "SPI_MOSI",
                        "6": "ETH_MISO",
                        "7": "ETH_CS",
                        "8": "ETH_RST",
                        "9": "ETH_INT",
                        "12": "LCD_CS",
                        "17": "RS485_RX",
                        "18": "RS485_TX",
                        "19": "RS485_DE",
                    },
                },
                {"block": "typec_5v_cc", "group": "USB", "ports": {"VBUS": "+5V"}},
                {"block": "w5500_magjack", "group": "ETH", "ports": {"SCK": "SPI_SCK", "MOSI": "SPI_MOSI"}},
                {"block": "rs485_iso", "group": "RS485"},
            ],
        }
        pm = netlist_to_board.export_pinmap_from_circuit(circuit)
        self.assertIsNotNone(pm)
        assert pm is not None
        self.assertEqual(pm["mcu_family"], "ESP32-S3")
        self.assertEqual(sorted(pm["locked_pins"]), ["GPIO19", "GPIO20"])
        by_name = {s["name"]: s for s in pm["signals"]}
        # Physical Pin 8 -> GPIO15, Pin 12 -> GPIO8, Pin 19 -> GPIO11 (ZERO conflict with USB GPIO19/20!)
        self.assertEqual(by_name["ETH_RST"]["gpio"], "GPIO15")
        self.assertEqual(by_name["ETH_RST"]["physical_pin"], "8")
        self.assertEqual(by_name["ETH_INT"]["gpio"], "GPIO16")
        self.assertEqual(by_name["LCD_CS"]["gpio"], "GPIO8")
        self.assertEqual(by_name["RS485_RX"]["gpio"], "GPIO9")
        self.assertEqual(by_name["RS485_TX"]["gpio"], "GPIO10")
        self.assertEqual(by_name["RS485_DE"]["gpio"], "GPIO11")
        self.assertEqual(by_name["RS485_DE"]["physical_pin"], "19")
        self.assertEqual(by_name["USB_DN"]["gpio"], "GPIO19")
        self.assertEqual(by_name["USB_DP"]["gpio"], "GPIO20")
        # All GPIO assignments must be unique (no USB_DN vs RS485_DE collision!)
        gpios = [s["gpio"] for s in pm["signals"]]
        self.assertEqual(len(gpios), len(set(gpios)), f"Duplicate GPIOs found: {gpios}")

        # Verify CLI export-pinmap + compile auto-generates hardware/pinmap_auto.json
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            c_path = tp / "circuit.json"
            pm_path = tp / "spec" / "pinmap.json"
            c_path.write_text(json.dumps(circuit), encoding="utf-8")
            rc_pm = netlist_to_board.main(["export-pinmap", "--circuit", str(c_path), "--out", str(pm_path)])
            self.assertEqual(rc_pm, 0)
            self.assertTrue(pm_path.exists())
            rc_cmp = netlist_to_board.main(["compile", "--circuit", str(c_path), "--project", str(tp)])
            self.assertEqual(rc_cmp, 0)
            self.assertTrue((tp / "hardware" / "pinmap_auto.json").exists())

    def test_v185_half_offline_batch_warn_and_netobjectongrid_cosmetic_gate(self) -> None:
        from unittest import mock
        import eda_bridge

        # 1. Both sch_builder wire JS and eda_bridge audit JS must exempt non-error NETOBJECTONGRID + ATTRMATCHCODE
        self.assertIn("NETOBJECTONGRID", eda_bridge.BUILTIN_AUDIT_SCH_JS)
        self.assertIn("typ !== 'error'", eda_bridge.BUILTIN_AUDIT_SCH_JS)
        wire_js = sch_builder.build_wire_js(
            {"wires": [], "flags": [], "labels": [], "zones": [], "nc_pins": {}, "title_block": {}}
        )
        self.assertIn("NETOBJECTONGRID", wire_js)
        self.assertIn("typ !== 'error'", wire_js)

        # 2. sch_builder place treats half_offline 'batchSearchDevices warning:' as warning (rc=0) while real errors fail (rc=1)
        bp = {
            "sheet_size": "A3",
            "components": [{"ref": "R1", "lcsc": "C25804", "x": 300, "y": 800, "rot": 0}],
            "zones": [],
            "wires": [],
            "power_rails": [],
            "gnd_pins": [],
            "cross_labels": [],
            "nc_pins": {},
        }
        with tempfile.TemporaryDirectory() as tmp:
            bp_p = Path(tmp) / "bp.json"
            pins_p = Path(tmp) / "pins.json"
            bp_p.write_text(json.dumps(bp), encoding="utf-8")
            pins_p.write_text(json.dumps({"pageUuid": "pg1", "components": []}), encoding="utf-8")

            with mock.patch.object(
                sch_builder,
                "invoke_js_body",
                return_value={
                    "ok": True,
                    "parsed": {
                        "value": {
                            "pageUuid": "pg1",
                            "placed_count": 1,
                            "errors": ["batchSearchDevices warning: half_offline endpoint unavailable"],
                        }
                    },
                },
            ):
                rc_warn = sch_builder.main(["place", "--blueprint", str(bp_p), "--session", "s1"])
                self.assertEqual(rc_warn, 0)

            with mock.patch.object(
                sch_builder,
                "invoke_js_body",
                return_value={
                    "ok": True,
                    "parsed": {
                        "value": {
                            "pageUuid": "pg1",
                            "placed_count": 0,
                            "errors": ["Failed to place R1 (C25804): not found"],
                        }
                    },
                },
            ):
                rc_err = sch_builder.main(["place", "--blueprint", str(bp_p), "--session", "s1"])
                self.assertEqual(rc_err, 1)

            # 3. sch_builder wire: NETOBJECTONGRID warn passes final sheet, but SHOWDANDLING on final sheet MUST still fail!
            with mock.patch.object(
                sch_builder,
                "invoke_js_body",
                return_value={
                    "ok": True,
                    "parsed": {
                        "value": {
                            "ercPassed": False,
                            "electricalErcPassed": False,
                            "ercSample": [{"type": "warn", "rule": "NETOBJECTONGRID"}],
                        }
                    },
                },
            ):
                rc_grid = sch_builder.main(["wire", "--blueprint", str(bp_p), "--pins", str(pins_p), "--session", "s1"])
                self.assertEqual(rc_grid, 0)

            with mock.patch.object(
                sch_builder,
                "invoke_js_body",
                return_value={
                    "ok": True,
                    "parsed": {
                        "value": {
                            "ercPassed": False,
                            "electricalErcPassed": False,
                            "ercSample": [{"type": "warn", "rule": "SHOWDANDLING"}],
                        }
                    },
                },
            ):
                rc_dang = sch_builder.main(["wire", "--blueprint", str(bp_p), "--pins", str(pins_p), "--session", "s1"])
                self.assertEqual(rc_dang, 1)

        # 4. troubleshoot_tree recognizes NETOBJECTONGRID
        hits = troubleshoot_tree.query_tree(["NETOBJECTONGRID"])
        self.assertTrue(any(h["id"] == "SCH-ERC-06" for h in hits), hits)

    def test_v186_hollow_lqfp_staggered_cavity_and_usb_layer_split(self) -> None:
        import math
        import pcb_router

        # Build a realistic 0.5mm (19.7mil) pitch 4-sided hollow LQFP (like W5500) with alternating GND / +3V3
        # plus an ABAB interleaved USB-C 16P (B7-A6-A7-B6) on a 4-layer board -> MUST pass 100% with 0 failures!
        pads = []
        cx, cy, half = 1000.0, 900.0, 167.3
        # 4 sides x 8 fine-pitch pads = 32 pads (no center thermal pad -> hollow cavity!)
        for idx in range(8):
            off = -68.95 + idx * 19.7
            # Bottom side: alternating GND, +3V3, signals
            b_net = "GND" if idx in (1, 5) else ("+3V3" if idx in (2, 4) else f"SIG_B{idx}")
            pads.append({"des": "U4", "num": str(idx + 1), "net": b_net, "x": round(cx + off, 1), "y": round(cy - half, 1), "layer": 1, "size": ["OVAL", 10.6, 59.1]})
            # Right side: dense alternating GND / +3V3 (like W5500 pins 14/15/16/17!)
            r_net = "GND" if idx in (1, 3) else ("+3V3" if idx in (2, 4) else f"SIG_R{idx}")
            pads.append({"des": "U4", "num": str(idx + 9), "net": r_net, "x": round(cx + half, 1), "y": round(cy + off, 1), "layer": 1, "size": ["OVAL", 59.1, 10.6]})
            # Top side: adjacent +3V3 & GND (like W5500 pins 28 & 29!)
            t_net = "+3V3" if idx == 3 else ("GND" if idx == 4 else f"SIG_T{idx}")
            pads.append({"des": "U4", "num": str(idx + 17), "net": t_net, "x": round(cx - off, 1), "y": round(cy + half, 1), "layer": 1, "size": ["OVAL", 10.6, 59.1]})
            # Left side: 3 adjacent +3V3 + GND (like W5500 pins 43/44/45/48!)
            l_net = "+3V3" if idx in (2, 3, 4) else ("GND" if idx == 6 else f"SIG_L{idx}")
            pads.append({"des": "U4", "num": str(idx + 25), "net": l_net, "x": round(cx - half, 1), "y": round(cy - off, 1), "layer": 1, "size": ["OVAL", 59.1, 10.6]})
        # Connect one signal on each side to a destination pad
        pads.extend([
            {"des": "J1", "num": "1", "net": "SIG_B0", "x": 400.0, "y": 500.0, "layer": 1, "size": ["RECT", 32, 36, 0]},
            {"des": "J1", "num": "2", "net": "SIG_R0", "x": 1500.0, "y": 800.0, "layer": 1, "size": ["RECT", 32, 36, 0]},
            {"des": "J1", "num": "3", "net": "SIG_T0", "x": 1000.0, "y": 1400.0, "layer": 1, "size": ["RECT", 32, 36, 0]},
            {"des": "J1", "num": "4", "net": "SIG_L0", "x": 400.0, "y": 900.0, "layer": 1, "size": ["RECT", 32, 36, 0]},
            {"des": "C1", "num": "1", "net": "+3V3", "x": 600.0, "y": 600.0, "layer": 1, "size": ["RECT", 32, 36, 0]},
            {"des": "C1", "num": "2", "net": "GND", "x": 660.0, "y": 600.0, "layer": 1, "size": ["RECT", 32, 36, 0]},
        ])
        # ABAB interleaved USB-C 16P (B7-A6-A7-B6) at bottom edge + MCU targets
        pads.extend([
            {"des": "USB1", "num": "A4B9", "net": "+5V", "x": 404.7, "y": 263.5, "layer": 1, "size": ["RECT", 20.0, 51.2, 0]},
            {"des": "USB1", "num": "A5", "net": "CC1", "x": 450.0, "y": 263.5, "layer": 1, "size": ["RECT", 11.8, 51.2, 0]},
            {"des": "USB1", "num": "B7", "net": "USB_DN", "x": 469.7, "y": 263.5, "layer": 1, "size": ["RECT", 11.8, 51.2, 0]},
            {"des": "USB1", "num": "A6", "net": "USB_DP", "x": 489.4, "y": 263.5, "layer": 1, "size": ["RECT", 11.8, 51.2, 0]},
            {"des": "USB1", "num": "A7", "net": "USB_DN", "x": 509.0, "y": 263.5, "layer": 1, "size": ["RECT", 11.8, 51.2, 0]},
            {"des": "USB1", "num": "B6", "net": "USB_DP", "x": 528.7, "y": 263.5, "layer": 1, "size": ["RECT", 11.8, 51.2, 0]},
            {"des": "USB1", "num": "B5", "net": "CC2", "x": 568.1, "y": 263.5, "layer": 1, "size": ["RECT", 11.8, 51.2, 0]},
            {"des": "USB1", "num": "B4A9", "net": "+5V", "x": 593.7, "y": 263.5, "layer": 1, "size": ["RECT", 20.0, 51.2, 0]},
            {"des": "U1", "num": "13", "net": "USB_DN", "x": 900.0, "y": 1450.0, "layer": 1, "size": ["RECT", 35, 35, 0]},
            {"des": "U1", "num": "14", "net": "USB_DP", "x": 960.0, "y": 1450.0, "layer": 1, "size": ["RECT", 35, 35, 0]},
        ])
        plan = pcb_router.route_pcb_from_pads(
            pads, board_w=1800.0, board_h=1600.0, antenna_keepout_y=1520.0, grid_mil=10.0, layers=4, inner_power_net="+3V3"
        )
        self.assertTrue(plan["passed"], f"Hollow LQFP + USB-C 4L router failed: {plan['failed_connections']}")
        # Verify hollow cavity vias were placed inside U4's empty interior for both GND and +3V3!
        cavity_vias = [
            v for v in plan["vias"]
            if (cx - 135.0 <= v["x"] <= cx + 135.0 and cy - 135.0 <= v["y"] <= cy + 135.0)
        ]
        self.assertGreaterEqual(len([v for v in cavity_vias if v["net"] == "GND"]), 4)
        self.assertGreaterEqual(len([v for v in cavity_vias if v["net"] == "+3V3"]), 6)
        # Verify ALL foreign cavity vias maintain >= 26.0mil center-to-center spacing (20mil OD + >= 6mil DRC!)
        for i in range(len(cavity_vias)):
            for j in range(i + 1, len(cavity_vias)):
                if cavity_vias[i]["net"] != cavity_vias[j]["net"]:
                    d_vv = math.hypot(cavity_vias[i]["x"] - cavity_vias[j]["x"], cavity_vias[i]["y"] - cavity_vias[j]["y"])
                    self.assertGreaterEqual(d_vv, 26.0, f"Foreign cavity vias too close: {d_vv:.2f}mil")

    def test_v187_sch_zone_group_separation_and_draw_zones_real_bbox(self) -> None:
        import sch_placer

        # 1. sch_placer.auto_place_schematic separates overlapping functional zone groups so zones[] stay disjoint
        bp = {
            "sheet_size": "A3",
            "components": [
                {"ref": "U1", "lcsc": "C2913202", "x": 500, "y": 800, "rot": 0},
                {"ref": "SW1", "lcsc": "C318884", "x": 520, "y": 650, "rot": 0},
                {"ref": "U2", "lcsc": "C311983", "x": 560, "y": 620, "rot": 0},
                {"ref": "R1", "lcsc": "C25804", "x": 640, "y": 620, "rot": 0},
            ],
            "zones": [
                {"title": "主控 ESP32-S3", "x": 380, "y": 950, "w": 300, "h": 340, "refs": ["U1", "SW1"]},
                {"title": "24V 电源", "x": 420, "y": 720, "w": 320, "h": 220, "refs": ["U2", "R1"]},
            ],
            "wires": [],
            "power_rails": [],
            "gnd_pins": [],
            "cross_labels": [],
            "nc_pins": {},
        }
        placed, _ = sch_placer.auto_place_schematic(bp)
        # Resulting zone boxes MUST be strictly disjoint (validate_sch_blueprint passes with 0 overlap errors!)
        self.assertEqual(sch_builder.validate_sch_blueprint(placed), [])
        z0, z1 = placed["zones"][0], placed["zones"][1]
        r0 = (z0["x"], z0["y"] - z0["h"], z0["x"] + z0["w"], z0["y"])
        r1 = (z1["x"], z1["y"] - z1["h"], z1["x"] + z1["w"], z1["y"])
        self.assertTrue(r0[2] <= r1[0] or r1[2] <= r0[0] or r0[3] <= r1[1] or r1[3] <= r0[1], f"Zones still overlap: {r0} vs {r1}")

        # 2. draw-zones JS uses official getPrimitivesBBox, full BFS wire absorption, topPad=70, and emits zone_overflows
        dz_js = sch_builder.build_draw_zones_js(placed)
        self.assertIn("getPrimitivesBBox", dz_js)
        self.assertIn("bfsChanged", dz_js)
        self.assertIn('"topPad": 70.0', dz_js)
        self.assertIn("zone_overflows", dz_js)
        self.assertIn("suggested_move_group", dz_js)

    def test_v188_offgrid_cavity_via_exact_track_and_via_clearance(self) -> None:
        import math
        import pcb_router

        # Place an off-grid hollow LQFP-48 center (x=1004.7, y=903.3) so cavity pre-stitch vias sit maximally off-grid (~5mil),
        # AND route dense signal nets right across its perimeter — verify ZERO foreign Track-to-Via or Via-to-Via violations < 6.0mil!
        pads = []
        cx, cy, half = 1004.7, 903.3, 167.3
        for idx in range(8):
            off = -68.95 + idx * 19.7
            b_net = "GND" if idx in (1, 5) else ("+3V3" if idx in (2, 4) else f"SIG_B{idx}")
            pads.append({"des": "U4", "num": str(idx + 1), "net": b_net, "x": round(cx + off, 2), "y": round(cy - half, 2), "layer": 1, "size": ["OVAL", 10.6, 59.1]})
            r_net = "GND" if idx in (1, 3) else ("+3V3" if idx in (2, 4) else f"SIG_R{idx}")
            pads.append({"des": "U4", "num": str(idx + 9), "net": r_net, "x": round(cx + half, 2), "y": round(cy + off, 2), "layer": 1, "size": ["OVAL", 59.1, 10.6]})
            t_net = "+3V3" if idx == 3 else ("GND" if idx == 4 else f"SIG_T{idx}")
            pads.append({"des": "U4", "num": str(idx + 17), "net": t_net, "x": round(cx - off, 2), "y": round(cy + half, 2), "layer": 1, "size": ["OVAL", 10.6, 59.1]})
            l_net = "+3V3" if idx in (2, 3, 4) else ("GND" if idx == 6 else f"SIG_L{idx}")
            pads.append({"des": "U4", "num": str(idx + 25), "net": l_net, "x": round(cx - half, 2), "y": round(cy - off, 2), "layer": 1, "size": ["OVAL", 59.1, 10.6]})
        # Connect multiple right-side & bottom-side signals across the board (mimicking W5500 SCLK/MOSI/MISO/CS)
        for idx, sname in enumerate(["SIG_R0", "SIG_R5", "SIG_R6", "SIG_R7", "SIG_B0", "SIG_B3"]):
            pads.append({"des": "U1", "num": str(idx + 1), "net": sname, "x": 1450.0, "y": 500.0 + idx * 70.0, "layer": 1, "size": ["RECT", 32, 36, 0]})
        pads.extend([
            {"des": "C1", "num": "1", "net": "+3V3", "x": 600.0, "y": 600.0, "layer": 1, "size": ["RECT", 32, 36, 0]},
            {"des": "C1", "num": "2", "net": "GND", "x": 660.0, "y": 600.0, "layer": 1, "size": ["RECT", 32, 36, 0]},
        ])
        plan = pcb_router.route_pcb_from_pads(
            pads, board_w=1800.0, board_h=1600.0, antenna_keepout_y=1520.0, grid_mil=10.0, layers=4, inner_power_net="+3V3"
        )
        self.assertTrue(plan["passed"], f"Off-grid hollow LQFP failed: {plan['failed_connections']}")
        vias = plan["vias"]
        tracks = plan["tracks"]
        # Exhaustive geometric DRC check across ALL emitted vias & tracks (must have >= 6.0mil foreign clearance!)
        for i in range(len(vias)):
            vi = vias[i]
            ri = vi["diameter"] * 0.5
            for j in range(i + 1, len(vias)):
                vj = vias[j]
                if vi["net"] != vj["net"]:
                    gap = math.hypot(vi["x"] - vj["x"], vi["y"] - vj["y"]) - ri - vj["diameter"] * 0.5
                    self.assertGreaterEqual(gap, 6.0, f"Via-to-Via DRC violation ({gap:.2f}mil): {vi} vs {vj}")
            for tr in tracks:
                if tr["net"] == vi["net"]:
                    continue
                d_tv = pcb_router._point_to_seg_dist(vi["x"], vi["y"], tr["x1"], tr["y1"], tr["x2"], tr["y2"])
                gap = d_tv - ri - tr["width"] * 0.5
                self.assertGreaterEqual(gap, 6.0, f"Track-to-Via DRC violation ({gap:.2f}mil): via {vi} vs track {tr}")

    def test_v188_diode_and_led_polarity_guard(self) -> None:
        # 1. Reversed SS34 (C8678: 1=K, 2=A) with VBUS->1(K) and +5V->2(A) MUST fail compile!
        bad_ss34 = {
            "project_name": "Bad SS34 Polarity",
            "layers": 4,
            "groups": {"PWR": "电源"},
            "parts": [
                {"ref": "D1", "part": "ss34", "group": "PWR"},
                {"ref": "R1", "part": "10k_0603", "group": "PWR"},
            ],
            "nets": {
                "VBUS": [["D1", "1"]],
                "+5V": [["D1", "2"], ["R1", "1"]],
                "GND": [["R1", "2"]],
            },
        }
        with self.assertRaises(ValueError) as ctx:
            netlist_to_board.compile_circuit_to_blueprints(bad_ss34)
        self.assertIn("Reversed power diode polarity on D1 (C8678)", str(ctx.exception))

        # 2. Correct SS34 (VBUS->2(A), +5V->1(K)) MUST pass!
        good_ss34 = json.loads(json.dumps(bad_ss34))
        good_ss34["nets"]["VBUS"] = [["D1", "2"]]
        good_ss34["nets"]["+5V"] = [["D1", "1"], ["R1", "1"]]
        sch_bp, _ = netlist_to_board.compile_circuit_to_blueprints(good_ss34)
        self.assertEqual(len(sch_bp["components"]), 2)

        # 3. Shunt TVS (SMBJ24A C2448677: 1=C->VIN_24V, 2=A->GND) MUST NOT false-positive!
        good_tvs = {
            "project_name": "Good Shunt TVS",
            "layers": 2,
            "groups": {"PWR": "电源"},
            "parts": [{"ref": "D1", "lcsc": "C2448677", "group": "PWR"}],
            "nets": {"VIN_24V": [["D1", "1"]], "GND": [["D1", "2"]]},
        }
        sch_tvs, _ = netlist_to_board.compile_circuit_to_blueprints(good_tvs)
        self.assertEqual(len(sch_tvs["components"]), 1)

        # 4. Reversed LEDs: Green 0603 (C72043: 1=C, 2=A) with GND on pin 2 -> MUST fail!
        bad_led_grn = {
            "project_name": "Bad Green LED",
            "layers": 2,
            "groups": {"STATUS": "指示灯"},
            "parts": [
                {"ref": "LED1", "part": "led_green_0603", "group": "STATUS"},
                {"ref": "R1", "part": "1k_0603", "group": "STATUS"},
            ],
            "nets": {
                "+3V3": [["R1", "1"]],
                "LED_A": [["R1", "2"], ["LED1", "1"]],
                "GND": [["LED1", "2"]],
            },
        }
        with self.assertRaises(ValueError) as ctx_lg:
            netlist_to_board.compile_circuit_to_blueprints(bad_led_grn)
        self.assertIn("Reversed LED polarity on LED1 (C72043)", str(ctx_lg.exception))

        # 5. Reversed Red LED (C2286: 1=A, 2=K) with GND on pin 1 -> MUST fail!
        bad_led_red = json.loads(json.dumps(bad_led_grn))
        bad_led_red["parts"][0]["part"] = "led_red_0603"
        bad_led_red["nets"]["LED_A"] = [["R1", "2"], ["LED1", "2"]]
        bad_led_red["nets"]["GND"] = [["LED1", "1"]]
        with self.assertRaises(ValueError) as ctx_lr:
            netlist_to_board.compile_circuit_to_blueprints(bad_led_red)
        self.assertIn("Reversed LED polarity on LED1 (C2286)", str(ctx_lr.exception))


if __name__ == "__main__":
    unittest.main()
