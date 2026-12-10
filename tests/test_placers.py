#!/usr/bin/env python3
"""Unit tests for deterministic schematic & PCB placement engines:
scripts/sch_placer.py (auto, align, distribute, score, split-pages)
and scripts/pcb_placer.py (auto, snap-edge, move-group, align, ring, score),
plus multi-sheet auto-page creation in scripts/sch_builder.py.
"""

from __future__ import annotations

import io
import json
import math
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.eda_bridge import _encode_png_rows, crop_schematic_zones, write_sch_png_or_zip
from scripts.pcb_placer import (
    align_pcb_components,
    auto_place_pcb,
    main as pcb_placer_main,
    move_pcb_group,
    ring_pcb_components,
    score_pcb_placement,
    snap_component_to_edge,
)
from scripts.sch_builder import (
    build_adjust_wire_js,
    build_move_group_js,
    build_place_js,
    compile_wire_plan,
    main as sch_builder_main,
    resolve_blueprint_group_refs,
    validate_sch_blueprint,
)
from scripts.sch_placer import (
    align_sch_components,
    auto_place_schematic,
    distribute_sch_components,
    main as sch_placer_main,
    score_sch_placement,
    split_schematic_pages,
)


class TestPlacers(unittest.TestCase):
    def test_sch_placer_auto_resolves_crowding_and_aligns_direct_pairs(self) -> None:
        bp = {
            "sheet_size": "A3",
            "components": [
                {"ref": "U1", "lcsc": "C16581", "x": 400, "y": 800},
                {"ref": "R4", "lcsc": "C21190", "x": 420, "y": 810},  # overlaps U1 & slightly off Y
                {"ref": "LED1", "lcsc": "C2286", "x": 580, "y": 824},  # nearly aligned with R4
                {"ref": "LED2", "lcsc": "C72043", "x": 580, "y": 800},  # crowded with LED1
            ],
            "wires": [
                {"net": "N_LED1", "pins": [["R4", "2"], ["LED1", "1"]]},
            ],
        }
        pins = {
            "components": [
                {"ref": "U1", "x": 400, "y": 800, "pins": [{"num": "1", "x": 360, "y": 760}, {"num": "8", "x": 440, "y": 840}]},
                {"ref": "R4", "x": 420, "y": 810, "pins": [{"num": "1", "x": 400, "y": 810}, {"num": "2", "x": 440, "y": 810}]},
                {"ref": "LED1", "x": 580, "y": 824, "pins": [{"num": "1", "x": 560, "y": 824}, {"num": "2", "x": 600, "y": 824}]},
                {"ref": "LED2", "x": 580, "y": 800, "pins": [{"num": "1", "x": 560, "y": 800}, {"num": "2", "x": 600, "y": 800}]},
            ]
        }
        before = score_sch_placement(bp, pins)
        self.assertGreater(before["crowded_pair_count"], 0)
        out_bp, summary = auto_place_schematic(bp, pins)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["after_crowded_pairs"], 0)
        self.assertTrue(summary["after_score"]["clean"])
        for c in out_bp["components"]:
            self.assertEqual(c["x"] % 10, 0)
            self.assertEqual(c["y"] % 10, 0)

    def test_sch_placer_align_and_distribute(self) -> None:
        bp = {
            "sheet_size": "A3",
            "components": [
                {"ref": "LED3", "lcsc": "C2286", "x": 800, "y": 900},
                {"ref": "LED4", "lcsc": "C2286", "x": 815, "y": 870},
                {"ref": "LED5", "lcsc": "C2286", "x": 790, "y": 840},
            ],
        }
        bp_d, sum_d = distribute_sch_components(bp, ["LED3", "LED4", "LED5"], axis="y", step=100)
        self.assertTrue(sum_d["ok"])
        ys = [c["y"] for c in bp_d["components"]]
        xs = [c["x"] for c in bp_d["components"]]
        self.assertEqual(ys, [900.0, 800.0, 700.0])
        self.assertEqual(xs, [800.0, 800.0, 800.0])

        bp_a, sum_a = align_sch_components(bp, ["LED3", "LED4"], axis="y")
        self.assertTrue(sum_a["ok"])
        self.assertEqual(bp_a["components"][1]["y"], 900.0)

    def test_sch_placer_auto_split_pages_and_multipage_builder(self) -> None:
        # 60 components across 2 zones (> 45 max_per_page) -> auto-splits into 2 clean A3 pages with cross-sheet NetLabel!
        comps = []
        z1_refs, z2_refs = [], []
        for i in range(1, 31):
            r = f"R{i}"
            comps.append({"ref": r, "lcsc": "C25804", "x": 100 + (i % 6) * 80, "y": 900 - (i // 6) * 80})
            z1_refs.append(r)
        for i in range(1, 31):
            r = f"C{i}"
            comps.append({"ref": r, "lcsc": "C14663", "x": 900 + (i % 6) * 80, "y": 900 - (i // 6) * 80})
            z2_refs.append(r)
        bp = {
            "sheet_size": "A3",
            "components": comps,
            "zones": [
                {"title": "1. Power & Resistors", "refs": z1_refs},
                {"title": "2. Filter Caps", "refs": z2_refs},
            ],
            "wires": [
                {"net": "INTRA_P1", "pins": [["R1", "2"], ["R2", "1"]]},
                {"net": "CROSS_BUS_SIG", "pins": [["R10", "2"], ["C10", "1"]]},
            ],
            "power_rails": [{"net": "+3V3", "pins": [["R1", "1"], ["C1", "1"]]}],
            "gnd_pins": [["R2", "2"], ["C2", "2"]],
        }
        sc = score_sch_placement(bp)
        self.assertTrue(sc["multi_sheet_recommended"])
        self.assertEqual(sc["recommended_pages"], 2)

        pages, summary = split_schematic_pages(bp, max_per_page=40)
        self.assertTrue(summary["split_performed"])
        self.assertEqual(len(pages), 2)
        self.assertEqual(summary["per_page_counts"], [30, 30])
        self.assertIn("CROSS_BUS_SIG", summary["cross_page_nets"])
        # Both pages carry matching cross_labels for CROSS_BUS_SIG!
        self.assertTrue(any(cl["net"] == "CROSS_BUS_SIG" for cl in pages[0]["cross_labels"]))
        self.assertTrue(any(cl["net"] == "CROSS_BUS_SIG" for cl in pages[1]["cross_labels"]))
        # Intra-page wire stays on Page 1
        self.assertTrue(any(w["net"] == "INTRA_P1" for w in pages[0]["wires"]))

        # Verify sch_builder.py place --page-index 2 emits createSchematicPage()!
        js_p2 = build_place_js(pages[1], page_index=2, page_name="2. Filter Caps")
        self.assertIn("createSchematicPage", js_p2)
        self.assertIn("targetPageIdx = 2", js_p2)

        # CLI split-pages smoke test
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            bp_f = tdp / "big_sch.json"
            bp_f.write_text(json.dumps(bp), encoding="utf-8")
            rc = sch_placer_main(["split-pages", "--blueprint", str(bp_f), "--out-dir", str(tdp / "pages"), "--max-per-page", "40"])
            self.assertEqual(rc, 0)
            self.assertTrue((tdp / "pages" / "page_1.json").exists())
            self.assertTrue((tdp / "pages" / "page_2.json").exists())

    def test_pcb_placer_auto_edge_ring_move_and_score(self) -> None:
        bp = {
            "width_mm": 68.0,
            "height_mm": 32.0,
            "antenna_keepout_y": 1260.0,
            "mounting_holes": [
                {"ref": "MH1", "x": 140, "y": 140, "keepout_radius_mil": 118},
                {"ref": "MH2", "x": 2537, "y": 140, "keepout_radius_mil": 118},
                {"ref": "MH3", "x": 140, "y": 1120, "keepout_radius_mil": 118},
                {"ref": "MH4", "x": 2537, "y": 1120, "keepout_radius_mil": 118},
            ],
            "components": {
                "J1": {"x_mm": 10.0, "y_mm": 16.0, "rot": 90, "edge": "left", "overhang_mm": 0.8},
                "U1": {"x_mm": 22.0, "y_mm": 16.0, "rot": 0},
                "C1": {"x_mm": 55.0, "y_mm": 16.0, "rot": 0},  # way too far (>12mm from U1!)
                "R1": {"x_mm": 22.5, "y_mm": 16.0, "rot": 0},  # overlaps U1!
                "LED3": {"x_mm": 40.0, "y_mm": 20.0, "rot": 0},
                "LED4": {"x_mm": 40.5, "y_mm": 20.0, "rot": 0},  # overlaps LED3!
                "LED5": {"x_mm": 41.0, "y_mm": 20.0, "rot": 0},
                "LED6": {"x_mm": 41.5, "y_mm": 20.0, "rot": 0},
            },
        }
        pads = {
            "board_w": 2677.2,
            "board_h": 1259.8,
            "pads": [
                {"des": "U1", "num": "4", "net": "VBUS_5V", "x": 866, "y": 630},
                {"des": "U1", "num": "3", "net": "GND", "x": 866, "y": 600},
                {"des": "C1", "num": "1", "net": "VBUS_5V", "x": 2165, "y": 630},
                {"des": "C1", "num": "2", "net": "GND", "x": 2165, "y": 600},
            ],
        }
        before = score_pcb_placement(bp, pads)
        self.assertGreater(before["overlap_count"], 0)
        self.assertGreater(before["max_decoupling_dist_mm"], 20.0)

        out_bp, summary = auto_place_pcb(bp, pads, min_gap_mm=0.50)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["after_overlaps"], 0)
        self.assertIn("J1", summary["snapped_edges"])
        self.assertIn("C1", summary["pulled_decoupling_caps"])
        self.assertLess(summary["after_score"]["max_decoupling_dist_mm"], 12.0)
        # J1 snapped cleanly toward left edge (x_mm = left_env - 0.8 = 3.8mm)
        self.assertAlmostEqual(out_bp["components"]["J1"]["x_mm"], 3.8, places=1)

        # Ring placement + move-group + align + snap-edge CLI smoke tests
        ring_bp, ring_sum = ring_pcb_components(
            out_bp, ["LED3", "LED4", "LED5", "LED6"], cx_mm=51.5, cy_mm=16.0, radius_mm=10.0, start_deg=90.0, step_deg=-90.0
        )
        self.assertTrue(ring_sum["ok"])
        self.assertAlmostEqual(ring_bp["components"]["LED3"]["x_mm"], 51.5, places=1)
        self.assertAlmostEqual(ring_bp["components"]["LED3"]["y_mm"], 26.0, places=1)
        self.assertAlmostEqual(ring_bp["components"]["LED4"]["x_mm"], 61.5, places=1)
        self.assertAlmostEqual(ring_bp["components"]["LED4"]["y_mm"], 16.0, places=1)

        mg_bp, mg_sum = move_pcb_group(ring_bp, ["U1", "R1"], dx_mm=2.0, dy_mm=-1.5)
        self.assertEqual(sorted(mg_sum["moved_refs"]), ["R1", "U1"])
        self.assertAlmostEqual(mg_bp["components"]["U1"]["x_mm"], ring_bp["components"]["U1"]["x_mm"] + 2.0, places=1)

        al_bp, al_sum = align_pcb_components(mg_bp, ["LED3", "LED4"], axis="y", step_mm=4.0)
        self.assertTrue(al_sum["ok"])
        self.assertEqual(al_bp["components"]["LED3"]["y_mm"], al_bp["components"]["LED4"]["y_mm"])

        se_bp, se_sum = snap_component_to_edge(al_bp, "J1", "left", overhang_mm=1.0, rot=90)
        self.assertTrue(se_sum["ok"])
        self.assertEqual(se_bp["components"]["J1"]["rot"], 90)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            f_bp = tdp / "pcb_bp.json"
            f_pads = tdp / "pcb_pads.json"
            f_out = tdp / "pcb_bp_out.json"
            f_bp.write_text(json.dumps(bp), encoding="utf-8")
            f_pads.write_text(json.dumps(pads), encoding="utf-8")
            rc = pcb_placer_main(["auto", "--blueprint", str(f_bp), "--pads", str(f_pads), "--out", str(f_out)])
            self.assertEqual(rc, 0)
            self.assertTrue(f_out.exists())

    def test_functional_group_move_and_adjustable_wire_lengths(self) -> None:
        # 1) Functional-group selection (--group) works BEFORE blue borders exist on BOTH schematic & PCB!
        sch_bp = {
            "sheet_size": "A3",
            "components": [
                {"ref": "J1", "lcsc": "C165948", "x": 180, "y": 900, "group": "charge"},
                {"ref": "U1", "lcsc": "C16581", "x": 360, "y": 900, "group": "charge"},
                {"ref": "U3", "lcsc": "C6987", "x": 900, "y": 500, "group": "breath_555"},
            ],
            "zones": [
                {"title": "1. Type-C 充电", "refs": ["J1", "U1"]},
                {"title": "2. 555 呼吸核心", "refs": ["U3"]},
            ],
        }
        self.assertEqual(resolve_blueprint_group_refs(sch_bp, "charge"), ["J1", "U1"])
        self.assertEqual(resolve_blueprint_group_refs(sch_bp, "充电"), ["J1", "U1"])
        self.assertEqual(resolve_blueprint_group_refs(sch_bp, "555"), ["U3"])

        mg_js = build_move_group_js(40, -20, refs=["J1", "U1"], dump_pins=True)
        self.assertIn("dumpPins", mg_js)
        self.assertIn("dumpedPins", mg_js)
        self.assertIn("ercSkipped", mg_js)

        # PCB functional-group batch move
        pcb_bp = {
            "width_mm": 68.0,
            "height_mm": 32.0,
            "components": {
                "U1": {"x_mm": 20.0, "y_mm": 18.0, "group": "charge"},
                "C1": {"x_mm": 15.0, "y_mm": 18.0, "group": "charge"},
                "U3": {"x_mm": 50.0, "y_mm": 16.0, "group": "breath_555"},
            },
        }
        pcb_moved, pcb_sum = move_pcb_group(pcb_bp, [], 5.0, -2.0, group="charge")
        self.assertEqual(sorted(pcb_sum["moved_refs"]), ["C1", "U1"])
        self.assertAlmostEqual(pcb_moved["components"]["U1"]["x_mm"], 25.0, places=1)
        self.assertAlmostEqual(pcb_moved["components"]["U3"]["x_mm"], 50.0, places=1)

        # 2) Adjustable wire / stub lengths (global --stub-len/--power-len/--gnd-len + per-entry `len` + live `adjust-wire`)
        wire_bp = {
            "sheet_size": "A3",
            "components": [{"ref": "R1", "lcsc": "C21190", "x": 500, "y": 500}],
            "power_rails": [{"net": "+3V3", "pins": [["R1", "3"]]}],
            "gnd_pins": [["R1", "4", 50]],
            "cross_labels": [
                {"net": "SIG_DEFAULT", "pins": [["R1", "2"]]},
                {"net": "SIG_CUSTOM", "pins": [["R1", "1"]], "len": 70},
            ],
        }
        pins = {
            "pageUuid": "p1",
            "components": [{
                "ref": "R1",
                "pins": [
                    {"num": "1", "x": 480, "y": 500, "rot": 180},
                    {"num": "2", "x": 520, "y": 500, "rot": 0},
                    {"num": "3", "x": 500, "y": 520, "rot": 90},
                    {"num": "4", "x": 500, "y": 480, "rot": 270},
                ],
            }],
        }
        plan = compile_wire_plan(wire_bp, pins, stub_len_override=50.0, power_len_override=40.0, gnd_len_override=30.0)
        lbls = {l["net"]: l for l in plan["labels"]}
        # Default right stub extended from 30 -> 50 (520 + 50 = 570)
        self.assertEqual(lbls["SIG_DEFAULT"]["x"], 570.0)
        # Per-entry custom `len: 70` overrides global stub_len (480 - 70 = 410)
        self.assertEqual(lbls["SIG_CUSTOM"]["x"], 410.0)
        # Global power_len_override=40 (520 + 40 = 560) & per-entry gnd len=50 (480 - 50 = 430)
        f_pwr = next(f for f in plan["flags"] if f["kind"] == "Power")
        f_gnd = next(f for f in plan["flags"] if f["kind"] == "Ground")
        self.assertEqual(f_pwr["y"], 560.0)
        self.assertEqual(f_gnd["y"], 430.0)

        # Live adjust-wire JS & CLI dry-run
        aw_js = build_adjust_wire_js("B_MINUS", 30.0, ref="U2")
        self.assertIn("sch_PrimitiveWire.delete", aw_js)
        self.assertIn("sch_PrimitiveWire.create", aw_js)
        self.assertIn("createNetLabel", aw_js)
        self.assertNotIn("setState_Line", aw_js)
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            aw_out = tdp / "aw.js"
            self.assertEqual(sch_builder_main(["adjust-wire", "--net", "B_MINUS", "--delta", "30", "--ref", "U2", "--dry-run", str(aw_out)]), 0)
            self.assertTrue(aw_out.exists())
            bp_f = tdp / "sch_bp.json"
            mg_out = tdp / "mg.js"
            bp_f.write_text(json.dumps(sch_bp, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(
                sch_builder_main([
                    "move-group", "--blueprint", str(bp_f), "--group", "充电",
                    "--dx", "60", "--dy", "0", "--pins-out", str(tdp / "pins.json"),
                    "--dry-run", str(mg_out),
                ]),
                0,
            )
            self.assertIn('"J1"', mg_out.read_text(encoding="utf-8"))

    def test_multipage_zip_unpack_split_validation_and_w5500_pin_escape(self) -> None:
        # 1) Deferred `{title, refs}` zones & split-pages output both pass validate_sch_blueprint with 0 errors!
        deferred_bp = {
            "sheet_size": "A3",
            "components": [{"ref": "R1", "lcsc": "C21190", "x": 200, "y": 800}],
            "zones": [{"title": "1. Power", "refs": ["R1"]}],
        }
        self.assertEqual(validate_sch_blueprint(deferred_bp), [])

        big_comps = [{"ref": f"R{i}", "lcsc": "C25804", "x": 100 + (i % 8) * 100, "y": 900 - (i // 8) * 100} for i in range(1, 56)]
        pages, _ = split_schematic_pages(
            {
                "sheet_size": "A3",
                "components": big_comps,
                "zones": [
                    {"title": "Z1", "refs": [f"R{i}" for i in range(1, 28)]},
                    {"title": "Z2", "refs": [f"R{i}" for i in range(28, 56)]},
                ],
            },
            max_per_page=35,
        )
        self.assertEqual(len(pages), 2)
        for pbp in pages:
            self.assertEqual(validate_sch_blueprint(pbp), [], pbp["zones"])

        # 2) Multi-page JLCEDA ZIP PNG export auto-unpacks into real per-page PNGs + valid primary PNG + crops!
        def _mk_png(r: int, g: int, b: int) -> bytes:
            rows = [bytes([r, g, b, 255] * 80) for _ in range(60)]
            return _encode_png_rows(80, 60, 4, rows)

        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("schematic_page_1.png", _mk_png(255, 255, 255))
            zf.writestr("schematic_page_2.png", _mk_png(240, 250, 255))
            zf.writestr("schematic_page_3.png", _mk_png(255, 240, 240))
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            primary, all_pages = write_sch_png_or_zip(
                zbuf.getvalue(), tdp, primary_name="schematic_preview.png", active_page_index=2
            )
            self.assertIsNotNone(primary)
            self.assertEqual(len(all_pages), 3)
            self.assertTrue(primary.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(primary.read_bytes(), Path(all_pages[1]).read_bytes())
            # Cropping on the unpacked real PNG succeeds cleanly (no ZIP choke!)
            tiles = crop_schematic_zones(primary, [], "A3", tdp)
            self.assertEqual(len(tiles), 4)

        # 3) Exact W5500 x=865 pin-column regression: ETH_ACT MUST NOT slice through U2.25 (LINKLED) or U2.26 (DUPLED NC)!
        w5500_bp = {
            "sheet_size": "A3",
            "components": [
                {"ref": "U2", "lcsc": "C32843", "x": 760, "y": 920},
                {"ref": "R1", "lcsc": "C21190", "x": 865, "y": 730},
            ],
            "wires": [
                {"net": "ETH_ACT", "pins": [["R1", "1"], ["U2", "27"]]},
            ],
            "nc_pins": {"U2": ["26"]},
        }
        w5500_pins = {
            "pageUuid": "p1",
            "components": [
                {
                    "ref": "U2",
                    "pins": [
                        {"num": "25", "name": "LINKLED", "x": 865, "y": 905, "rot": 0},
                        {"num": "26", "name": "DUPLED", "x": 865, "y": 915, "rot": 0},
                        {"num": "27", "name": "ACTLED", "x": 865, "y": 925, "rot": 0},
                        {"num": "28", "name": "VDD", "x": 865, "y": 935, "rot": 0},
                    ],
                },
                {
                    "ref": "R1",
                    "pins": [
                        {"num": "1", "x": 865, "y": 730, "rot": 90},
                        {"num": "2", "x": 865, "y": 690, "rot": 270},
                    ],
                },
            ],
        }
        wplan = compile_wire_plan(w5500_bp, w5500_pins)
        self.assertEqual(wplan["unresolved"], [])
        self.assertEqual(wplan["collisions"], [], wplan["collisions"])
        # Verify NO wire segment slices through U2.25 (865,905) or U2.26 NC (865,915)!
        for w in wplan["wires"]:
            s = w["seg"]
            for bad_y in (905.0, 915.0):
                if abs(s[0] - 865.0) < 0.6 and abs(s[2] - 865.0) < 0.6:
                    self.assertFalse(min(s[1], s[3]) <= bad_y <= max(s[1], s[3]), f"Wire {s} sliced foreign/NC pin y={bad_y}!")


if __name__ == "__main__":
    unittest.main()
