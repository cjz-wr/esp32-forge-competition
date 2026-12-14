#!/usr/bin/env python3
"""Unit tests for fast zero-JS builders: scripts/sch_builder.py and scripts/pcb_builder.py."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.eda_bridge import (
    BUILTIN_AUDIT_PCB_JS,
    BUILTIN_AUDIT_SCH_JS,
    BUILTIN_SNAPSHOT_SCH_JS,
    _encode_png_rows,
    build_export_mfg_js,
    create_and_open_project,
    crop_pcb_quadrants,
    crop_schematic_zones,
)
from scripts.pcb_router import route_pcb_from_pads
from scripts.run_gate import run_stage_gate
from scripts.fast_pipeline import POST_SPEED_UPGRADE_PROMPT, POST_TURBO_UPGRADE_PROMPT, main as fast_pipeline_main, run_pipeline
from scripts.pcb_builder import build_apply_route_js, build_layout_js, main as pcb_main, validate_pcb_blueprint
from scripts.sch_autofix import autofit_blueprint
from scripts.sch_builder import (
    A3_SHEET_UUID,
    apply_blueprint_group_move,
    build_draw_zones_js,
    build_move_group_js,
    build_place_js,
    build_wire_js,
    compile_wire_plan,
    main as sch_main,
    parse_box_arg,
    shorten_sch_display_name,
    snap_sch_delta,
    validate_sch_blueprint,
)
from scripts.schematic_layout_checker import check_schematic_layout


def _sample_sch_bp() -> dict:
    return {
        "sheet_size": "A3",
        "components": [
            {"ref": "USB1", "lcsc": "C165948", "x": 180, "y": 940, "rot": 0, "mirror": True},
            {"ref": "U2", "lcsc": "C6186", "x": 340, "y": 940, "rot": 0},
            {"ref": "Q1", "lcsc": "C2149", "x": 340, "y": 600, "rot": 0},
            {"ref": "U1", "lcsc": "C2913202", "x": 820, "y": 880, "rot": 0},
            {"ref": "J1", "lcsc": "C492401", "x": 1400, "y": 880, "rot": 0},
        ],
        "zones": [
            {"x": 60, "y": 1120, "w": 460, "h": 850, "title": "1. USB-C 与 3.3V 供电"},
            {"x": 560, "y": 1120, "w": 500, "h": 850, "title": "2. ESP32-S3 主控"},
        ],
        "notes": ["1. 屏幕 3.3V 供电，严禁接 5V。"],
        "wires": [{"net": "USB_CC1", "pins": [["USB1", "CC1"], ["Q1", "B"]]}],
        "power_rails": [
            {"net": "VBUS_5V", "pins": [["USB1", "VBUS"], ["U2", "VIN"]]},
            {"net": "+3V3", "pins": [["U2", "VOUT"], ["U1", "3V3"]]},
        ],
        "gnd_pins": [["USB1", "GND"], ["U2", "GND"]],
        "cross_labels": [{"net": "TFT_SCK", "pins": [["U1", "IO12"], ["J1", "3"]]}],
        "nc_pins": {"U1": ["IO1"]},
    }


def _sample_pins() -> dict:
    return {
        "pageUuid": "page-uuid-1",
        "components": [
            {
                "ref": "USB1",
                "pins": [
                    {"num": "A4", "name": "VBUS", "x": 200, "y": 960, "rot": 0},
                    {"num": "A5", "name": "CC1", "x": 200, "y": 920, "rot": 0},
                    {"num": "A1", "name": "GND", "x": 200, "y": 880, "rot": 0},
                ],
            },
            {
                "ref": "U2",
                "pins": [
                    {"num": "3", "name": "VIN", "x": 300, "y": 960, "rot": 180},
                    {"num": "2", "name": "VOUT", "x": 380, "y": 960, "rot": 0},
                    {"num": "1", "name": "GND", "x": 340, "y": 900, "rot": 270},
                ],
            },
            {"ref": "Q1", "pins": [{"num": "1", "name": "B", "x": 300, "y": 600, "rot": 180}]},
            {
                "ref": "U1",
                "pins": [
                    {"num": "2", "name": "3V3", "x": 760, "y": 960, "rot": 180},
                    {"num": "20", "name": "IO12", "x": 880, "y": 880, "rot": 0},
                    {"num": "39", "name": "IO1", "x": 880, "y": 840, "rot": 0},
                ],
            },
            {"ref": "J1", "pins": [{"num": "3", "name": "3", "x": 1360, "y": 880, "rot": 180}]},
        ],
    }


class TestFastBuilders(unittest.TestCase):
    def test_sch_preflight_blocks_pnp_c2150_power_short_and_zone_overlap(self) -> None:
        bp = _sample_sch_bp()
        self.assertEqual(validate_sch_blueprint(bp), [])

        bp_bad = _sample_sch_bp()
        bp_bad["components"][2]["lcsc"] = "C2150"  # PNP SS8550!
        bp_bad["power_rails"][1]["pins"].append(["USB1", "VBUS"])  # 5V <-> 3.3V short!
        bp_bad["zones"].append({"x": 400, "y": 900, "w": 300, "h": 300, "title": "Overlap"})
        errs = validate_sch_blueprint(bp_bad)
        self.assertTrue(any("C2149" in e for e in errs), errs)
        self.assertTrue(any("POWER SHORT" in e for e in errs), errs)
        self.assertTrue(any("overlap" in e for e in errs), errs)

    def test_sch_builder_place_and_wire_dry_run(self) -> None:
        bp = _sample_sch_bp()
        place_js = build_place_js(bp)
        self.assertIn(A3_SHEET_UUID, place_js)
        self.assertIn("getSystemLibraryUuid", place_js)
        self.assertIn("getAllBoardsInfo", place_js)
        # Verify batch prefetch of unique LCSC IDs + per-component timeout guard (prevents online-mode 120s hangs!)
        self.assertIn("uniqueLcscs", place_js)
        self.assertIn("devCache", place_js)
        self.assertIn("batchSearchDevices", place_js)
        self.assertIn("withTimeout", place_js)
        # NEVER accept fuzzy non-exact hits from batchSearchDevices (corrupts 2-pin LEDs into 65-pin ICs!)
        self.assertIn("const valid = exact || null;", place_js)

        plan = compile_wire_plan(bp, _sample_pins())
        self.assertEqual(plan["unresolved"], [])
        self.assertGreaterEqual(len(plan["wires"]), 8)  # signal + power + GND + label stubs all wired!
        self.assertEqual(len(plan["flags"]), 6)  # 4 Power + 2 Ground
        self.assertEqual(len(plan["labels"]), 2)
        self.assertEqual(plan["title_block"]["Size"], "A3")

        # Verify horizontal side-pin Power/GND escape outward before turning vertically (no neighbor pin shorts!)
        usb_vbus_wires = [w["seg"] for w in plan["wires"] if w["net"] == "VBUS_5V" and w["seg"][0] == 200.0 and w["seg"][1] == 960.0]
        self.assertTrue(any(seg[2] > 200.0 and seg[3] == 960.0 for seg in usb_vbus_wires), usb_vbus_wires)

        wire_js = build_wire_js(plan)
        # MUST NOT call nonexistent eda.sch_PrimitiveNetLabel, MUST NOT mix SCH_SourcePrimitiveAttribute (async reload wipes Canvas wires!),
        # MUST scope component listing to current sheet (getAll(undefined, false)) for multi-sheet safety, and MUST NOT pass w.net to create()!
        self.assertNotIn("sch_PrimitiveNetLabel", wire_js)
        self.assertNotIn("sch_SourcePrimitiveAttribute", wire_js)
        self.assertIn("getAll(undefined, false)", wire_js)
        self.assertIn("oldNetLabels", wire_js)
        self.assertIn("eda.sch_PrimitiveWire.create(s);", wire_js)
        self.assertNotIn("eda.sch_PrimitiveWire.create([s]);", wire_js)
        self.assertIn("getAllPrimitiveId", wire_js)
        self.assertNotIn("eda.sch_PrimitiveWire.create([w.seg], w.net)", wire_js)
        self.assertIn("createNetFlag", wire_js)
        self.assertIn("setState_NoConnected(true)", wire_js)
        self.assertIn("1, 0, 'none'", wire_js)  # SOLID thin lineType=0!
        self.assertIn("showValue: false", wire_js)
        self.assertIn("modifySchematicPageTitleBlock(true, tbObj)", wire_js)
        self.assertIn("tbObj['Width']", wire_js)
        self.assertNotIn("modifySchematicPageTitleBlock(plan.pageUuid", wire_js)
        self.assertEqual(plan.get("collisions"), [])

        # Verify crowded bottom pins (rot=270, e.g., U1 bottom LCD bus) fan out cleanly with 20-unit row spacing & 0 collisions
        bot_bp = {
            "sheet_size": "A3",
            "components": [{"ref": "U1", "lcsc": "C2913202", "x": 650, "y": 800}],
            "cross_labels": [
                {"net": "LCD_DC", "pins": [["U1", "18"]]},
                {"net": "LCD_CS", "pins": [["U1", "19"]]},
                {"net": "LCD_MOSI", "pins": [["U1", "20"]]},
                {"net": "LCD_SCK", "pins": [["U1", "21"]]},
            ],
        }
        bot_pins = {
            "pageUuid": "p1",
            "components": [
                {
                    "ref": "U1",
                    "pins": [
                        {"num": "18", "name": "IO8", "x": 610, "y": 700, "rot": 270},
                        {"num": "19", "name": "IO10", "x": 620, "y": 700, "rot": 270},
                        {"num": "20", "name": "IO11", "x": 630, "y": 700, "rot": 270},
                        {"num": "21", "name": "IO12", "x": 640, "y": 700, "rot": 270},
                    ],
                }
            ],
        }
        bot_plan = compile_wire_plan(bot_bp, bot_pins)
        self.assertEqual(bot_plan["unresolved"], [])
        self.assertEqual(bot_plan["collisions"], [])
        # Left two fan left to x=580 (y=680, 660), right two fan right to x=670 (y=680, 660) -> zero overlapping labels!
        lbl_by_net = {l["net"]: (l["x"], l["y"]) for l in bot_plan["labels"]}
        self.assertEqual(lbl_by_net["LCD_DC"], (580.0, 680.0))
        self.assertEqual(lbl_by_net["LCD_CS"], (580.0, 660.0))
        self.assertEqual(lbl_by_net["LCD_SCK"], (670.0, 680.0))
        self.assertEqual(lbl_by_net["LCD_MOSI"], (670.0, 660.0))

        # Verify inverted header order (Pin 1 = GND at top, Pin 2 = +3V3 below) escapes without crossing!
        inv_bp = {
            "sheet_size": "A3",
            "components": [{"ref": "J1", "lcsc": "C492401", "x": 500, "y": 500}],
            "power_rails": [{"net": "+3V3", "pins": [["J1", "2"]]}],
            "gnd_pins": [["J1", "1"]],
            "cross_labels": [{"net": "LCD_SCL", "pins": [["J1", "3"]]}],
        }
        inv_pins = {
            "pageUuid": "p1",
            "components": [
                {
                    "ref": "J1",
                    "pins": [
                        {"num": "1", "name": "GND", "x": 460, "y": 300, "rot": 180},
                        {"num": "2", "name": "3V3", "x": 460, "y": 290, "rot": 180},
                        {"num": "3", "name": "SCL", "x": 460, "y": 280, "rot": 180},
                    ],
                }
            ],
        }
        inv_plan = compile_wire_plan(inv_bp, inv_pins)
        self.assertEqual(inv_plan["unresolved"], [])
        gnd_flag = next(f for f in inv_plan["flags"] if f["kind"] == "Ground")
        pwr_flag = next(f for f in inv_plan["flags"] if f["kind"] == "Power")
        # Top GND escapes at d=40 (x=420), Power escapes outside at d=80 (x=380) -> zero crossing even with multi-rail/GND lanes!
        self.assertEqual(gnd_flag["x"], 420.0)
        self.assertEqual(pwr_flag["x"], 380.0)
        self.assertGreater(gnd_flag["y"], 300.0)
        self.assertGreater(pwr_flag["y"], gnd_flag["y"])

        with tempfile.TemporaryDirectory() as tmp:
            bp_p = Path(tmp) / "bp.json"
            pins_p = Path(tmp) / "pins.json"
            out_pl = Path(tmp) / "place.js"
            out_wr = Path(tmp) / "wire.js"
            bp_p.write_text(json.dumps(bp), encoding="utf-8")
            pins_p.write_text(json.dumps(_sample_pins()), encoding="utf-8")
            self.assertEqual(sch_main(["place", "--blueprint", str(bp_p), "--dry-run", str(out_pl)]), 0)
            self.assertEqual(sch_main(["wire", "--blueprint", str(bp_p), "--pins", str(pins_p), "--dry-run", str(out_wr)]), 0)
            self.assertTrue(out_pl.exists() and out_wr.exists())

    def test_pcb_builder_layout_and_apply_route_dry_run(self) -> None:
        bp_bad = {"width_mm": 120, "height_mm": 80, "free_prototype_eligible": True, "components": {"U1": {"x": 500, "y": 500}}}
        self.assertTrue(any("100x100mm" in e for e in validate_pcb_blueprint(bp_bad)))

        bp_ok = {
            "width_mm": 84,
            "height_mm": 60,
            "components": {"U1": {"x": 1500, "y": 1710, "rot": 0}, "USB1": {"x": 500, "y": 165, "rot": 0}},
            "module_courtyards": [{"ref": "MOD1", "x1": 870, "y1": 202, "x2": 2130, "y2": 1934}],
        }
        self.assertEqual(validate_pcb_blueprint(bp_ok), [])
        lay_js = build_layout_js(bp_ok)
        self.assertIn("importChanges(undefined, true)", lay_js)
        self.assertIn("pcb_PrimitivePolyline.create('', 11", lay_js)
        self.assertIn("pcb_PrimitivePolyline.create('', 3", lay_js)
        self.assertIn("pcb_PrimitivePad.create(12", lay_js)
        # MUST NOT call nonexistent getAllPadsByPrimitiveId; MUST use getState_Pads() + pcb_PrimitivePad.getAll()
        self.assertNotIn("getAllPadsByPrimitiveId", lay_js)
        self.assertIn("getState_Pads", lay_js)
        # MUST protect component pads (e.g. BGA balls H1..H4) via compPadIds and default mounting holes to MH1..MH4
        self.assertIn("compPadIds.has(pid)", lay_js)
        self.assertIn('"MH1"', lay_js)
        self.assertIn("siPiAudit", BUILTIN_AUDIT_PCB_JS)
        self.assertIn("gndPlaneViolations", BUILTIN_AUDIT_PCB_JS)
        self.assertIn("compactDrc", BUILTIN_AUDIT_PCB_JS)
        self.assertIn("pad_bbox_mil", lay_js)
        self.assertIn("center_offset_mil", lay_js)
        self.assertIn("board_overflow", lay_js)
        self.assertIn("body_overlaps", lay_js)

        route_plan = {
            "vias": [{"net": "GND", "x": 1000, "y": 1000, "hole": 12, "diameter": 24}],
            "tracks": [{"net": "+3V3", "layer": 1, "x1": 500, "y1": 500, "x2": 800, "y2": 800, "width": 16}],
            "gnd_pour_rect": ["R", 15, 2000, 3277, 1985],
        }
        rt_js = build_apply_route_js(route_plan)
        self.assertIn("pcb_PrimitiveVia.create", rt_js)
        self.assertIn("pcb_PrimitiveLine.create", rt_js)
        self.assertIn("pcb_PrimitivePour.create('GND', 1", rt_js)
        self.assertIn("rebuildAllCopperRegions", rt_js)
        # Verify automatic pad/via/neighbor-component/edge-avoiding silkscreen designator cleanup is included!
        self.assertIn("auto_silkscreen", rt_js)
        self.assertIn("silkMoved", rt_js)
        self.assertIn("Designator", rt_js)
        self.assertIn("allCompBoxEntries", rt_js)

        with tempfile.TemporaryDirectory() as tmp:
            bp_p = Path(tmp) / "pcb_bp.json"
            rp_p = Path(tmp) / "route_plan.json"
            out_lay = Path(tmp) / "lay.js"
            out_rt = Path(tmp) / "rt.js"
            bp_p.write_text(json.dumps(bp_ok), encoding="utf-8")
            rp_p.write_text(json.dumps(route_plan), encoding="utf-8")
            self.assertEqual(pcb_main(["layout", "--blueprint", str(bp_p), "--dry-run", str(out_lay)]), 0)
            self.assertEqual(pcb_main(["apply-route", "--plan", str(rp_p), "--dry-run", str(out_rt)]), 0)
            self.assertTrue(out_lay.exists() and out_rt.exists())

    def test_fast_pipeline_speed_and_in_place_quality_upgrade_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "demo_proj"
            proj.mkdir()

            speed_plan = run_pipeline(proj, mode="speed", session="sess-123", dry_run=True)
            self.assertTrue(speed_plan["ok"])
            self.assertEqual(speed_plan["step_count"], 9)
            step_ids = [s["id"] for s in speed_plan["steps"]]
            self.assertEqual(
                step_ids,
                [
                    "pre_eda_gate",
                    "sch_place",
                    "sch_autofix",
                    "sch_wire",
                    "audit_sch",
                    "pcb_layout",
                    "pcb_route",
                    "pcb_apply",
                    "audit_pcb",
                ],
            )
            # Never invokes black-box native autorouter
            all_cmds = " ".join(" ".join(s["cmd"]) for s in speed_plan["steps"])
            self.assertNotIn("startAutoRouting", all_cmds)
            self.assertIn("pcb_router.py", all_cmds)
            self.assertEqual(speed_plan["post_delivery_upgrade_prompt"], POST_SPEED_UPGRADE_PROMPT)
            self.assertIn("--mode quality-upgrade", speed_plan["upgrade_command"])

            up_plan = run_pipeline(proj, mode="quality-upgrade", dry_run=True)
            self.assertTrue(up_plan["ok"])
            self.assertEqual(up_plan["step_count"], 4)
            self.assertEqual(
                [s["id"] for s in up_plan["steps"]],
                ["gate_pre_eda", "gate_post_sch", "gate_post_pcb", "gate_pre_delivery"],
            )
            self.assertGreaterEqual(len(up_plan["quality_polish_checklist"]), 4)

            # Verify CLI exits 0 on both speed & quality-upgrade dry-run
            self.assertEqual(fast_pipeline_main(["--project", str(proj), "--mode", "speed", "--dry-run"]), 0)
            self.assertEqual(fast_pipeline_main(["--project", str(proj), "--mode", "quality-upgrade", "--dry-run"]), 0)

            # Verify zero-paperwork speed mode with --project-name + --skip-pre-eda (e.g. pure analog 555 or rapid demo)
            fast_zero_doc = run_pipeline(
                proj,
                mode="speed",
                session="sess-123",
                project_name="555-Breath",
                skip_pre_eda=True,
                dry_run=True,
            )
            self.assertTrue(fast_zero_doc["ok"])
            z_ids = [s["id"] for s in fast_zero_doc["steps"]]
            self.assertEqual(z_ids[0], "create_project")
            self.assertNotIn("pre_eda_gate", z_ids)
            self.assertEqual(fast_zero_doc["step_count"], 9)

            # Verify turbo ultra-fast mode (3-6 min): auto-skips pre-eda, never calls schematic_layout_checker or black-box autorouter
            turbo_plan = run_pipeline(proj, mode="turbo", session="sess-123", dry_run=True)
            self.assertTrue(turbo_plan["ok"])
            self.assertEqual(turbo_plan["step_count"], 8)
            t_ids = [s["id"] for s in turbo_plan["steps"]]
            self.assertNotIn("pre_eda_gate", t_ids)
            t_cmds = " ".join(" ".join(s["cmd"]) for s in turbo_plan["steps"])
            self.assertNotIn("schematic_layout_checker", t_cmds)
            self.assertNotIn("startAutoRouting", t_cmds)
            self.assertEqual(turbo_plan["post_delivery_upgrade_prompt"], POST_TURBO_UPGRADE_PROMPT)
            self.assertEqual(fast_pipeline_main(["--project", str(proj), "--mode", "turbo", "--dry-run"]), 0)

            # Verify sch_autofix snaps off-grid .5 component coordinates to 10-unit grid
            bp_offgrid = _sample_sch_bp()
            bp_offgrid["components"][0]["x"] = 185.0
            bp_offgrid["components"][0]["y"] = 945.0
            fixed_bp, actions = autofit_blueprint(bp_offgrid, _sample_pins())
            self.assertEqual(fixed_bp["components"][0]["x"] % 10, 0)
            self.assertEqual(fixed_bp["components"][0]["y"] % 10, 0)
            self.assertTrue(any("Snapped" in a for a in actions), actions)

            # Verify one-shot create-project dry-run produces 3 reload-safe stages
            cp_plan = create_and_open_project(None, "555 呼吸灯", project_slug="555_breath_demo!", dry_run=True)
            self.assertTrue(cp_plan["ok"])
            self.assertEqual([st["stage"] for st in cp_plan["stages"]], ["1_create_project", "2_open_project", "3_init_board_and_open_sch"])
            self.assertIn("createProject", cp_plan["stages"][0]["js_preview"])
            self.assertIn("__safeBool", cp_plan["stages"][0]["js_preview"])
            self.assertNotIn("isOnlineMode().catch", cp_plan["stages"][0]["js_preview"])
            self.assertIn("openProject", cp_plan["stages"][1]["js_preview"])
            self.assertIn("waitForReady", cp_plan["stages"][2]["js_preview"])
            self.assertIn("getAllBoardsInfo", cp_plan["stages"][2]["js_preview"])

    def test_v156_schematic_polish_left_labels_sw_power_fanout_and_tp4056_tight_bus(self) -> None:
        # 1. Dynamic left-facing NetLabel stub (prevents 'NET_DISCH' text smashing resistor body!)
        # 2. Adjacent vertical Power pins on SW1 (pin2=VBAT, pin3=VCC -> fan outward >=60 apart, zero 'VBVCC' overlap!)
        # 3. TP4056 pin4(VCC) & pin8(CE) 30 units apart with NO foreign pin between -> stays tight at d=20 (NOT d=80!)
        bp = {
            "sheet_size": "A3",
            "components": [
                {"ref": "R7", "lcsc": "C25803", "x": 500, "y": 500},
                {"ref": "SW1", "lcsc": "C431540", "x": 200, "y": 300},
                {"ref": "U1", "lcsc": "C16581", "x": 500, "y": 900},
            ],
            "power_rails": [
                {"net": "VBAT", "pins": [["SW1", "2"]]},
                {"net": "VCC", "pins": [["SW1", "3"]]},
                {"net": "VBUS_5V", "pins": [["U1", "4"], ["U1", "8"]]},
            ],
            "cross_labels": [
                {"net": "NET_DISCH", "pins": [["R7", "1"]]},
                {"net": "NET_THR", "pins": [["R7", "2"]]},
            ],
        }
        pins = {
            "pageUuid": "p1",
            "components": [
                {
                    "ref": "R7",
                    "pins": [
                        {"num": "1", "x": 480, "y": 500, "rot": 180},
                        {"num": "2", "x": 520, "y": 500, "rot": 0},
                    ],
                },
                {
                    "ref": "SW1",
                    "pins": [
                        {"num": "2", "x": 200, "y": 320, "rot": 90},
                        {"num": "3", "x": 210, "y": 320, "rot": 90},
                    ],
                },
                {
                    "ref": "U1",
                    "pins": [
                        {"num": "4", "x": 460, "y": 960, "rot": 180},
                        {"num": "8", "x": 460, "y": 930, "rot": 180},
                        {"num": "7", "x": 460, "y": 900, "rot": 180},
                    ],
                },
            ],
        }
        plan = compile_wire_plan(bp, pins)
        self.assertEqual(plan["unresolved"], [])
        self.assertEqual(plan["collisions"], [])
        lbls = {l["net"]: l for l in plan["labels"]}
        # Left-facing 'NET_DISCH' (len=9) extends left by >=70 units (x <= 410), never overlapping R7 at x=480..520!
        self.assertLessEqual(lbls["NET_DISCH"]["x"], 410.0, lbls["NET_DISCH"])
        # Right-facing 'NET_THR' stays compact at +30 (x = 550)
        self.assertEqual(lbls["NET_THR"]["x"], 550.0, lbls["NET_THR"])
        # SW1 VBAT & VCC flags fanned cleanly outward >= 60 units apart (zero 'VBVCC' collision!)
        f_vbat = next(f for f in plan["flags"] if f["net"] == "VBAT")
        f_vcc = next(f for f in plan["flags"] if f["net"] == "VCC")
        self.assertGreaterEqual(abs(f_vcc["x"] - f_vbat["x"]), 60.0, (f_vbat, f_vcc))
        # TP4056 VBUS_5V stays tight at d=20 (x=440) because zero foreign pins sit between pin4 (y=960) and pin8 (y=930)!
        f_vbus = next(f for f in plan["flags"] if f["net"] == "VBUS_5V")
        self.assertEqual(f_vbus["x"], 440.0, f_vbus)

    def test_move_group_helpers_and_blueprint_sync(self) -> None:
        self.assertEqual(snap_sch_delta(14, -17), (10.0, -20.0))
        self.assertEqual(snap_sch_delta(14, -17, snap=False), (14.0, -17.0))
        self.assertEqual(parse_box_arg("500,600,100,200"), (100.0, 200.0, 500.0, 600.0))
        with self.assertRaises(ValueError):
            parse_box_arg("100,200,300")

        bp = _sample_sch_bp()
        # 1) --zone moves zone box + enclosed components (USB1, U2, Q1), leaving U1/J1 untouched
        bp_z, sum_z = apply_blueprint_group_move(bp, 80.0, -40.0, zone="USB-C")
        self.assertEqual(sorted(sum_z["moved_refs"]), ["Q1", "U2", "USB1"])
        self.assertEqual(len(sum_z["moved_zones"]), 1)
        comps_z = {c["ref"]: (c["x"], c["y"]) for c in bp_z["components"]}
        self.assertEqual(comps_z["USB1"], (260.0, 900.0))
        self.assertEqual(comps_z["U1"], (820, 880))
        self.assertEqual(bp_z["zones"][0]["x"], 140.0)
        self.assertEqual(bp_z["zones"][0]["y"], 1080.0)
        self.assertEqual(bp_z["zones"][1]["x"], 560)

        # 2) --refs moves only named components and leaves zone boxes untouched
        bp_r, sum_r = apply_blueprint_group_move(bp, 50.0, 30.0, refs=["U1", "J1"])
        self.assertEqual(sum_r["moved_refs"], ["U1", "J1"])
        self.assertEqual(sum_r["moved_zones"], [])
        comps_r = {c["ref"]: (c["x"], c["y"]) for c in bp_r["components"]}
        self.assertEqual(comps_r["U1"], (870.0, 910.0))
        self.assertEqual(comps_r["J1"], (1450.0, 910.0))
        self.assertEqual(comps_r["USB1"], (180, 940))

        # 3) --box moves components inside the box and any fully enclosed zone
        bp_b, sum_b = apply_blueprint_group_move(bp, -20.0, 10.0, box=(550.0, 200.0, 1100.0, 1150.0))
        self.assertEqual(sum_b["moved_refs"], ["U1"])
        self.assertEqual(len(sum_b["moved_zones"]), 1)
        self.assertEqual(bp_b["zones"][1]["x"], 540.0)

    def test_move_group_js_and_cli_dry_run(self) -> None:
        js = build_move_group_js(40.0, 20.0, zone="3.3V SPI", page_uuid="page-4")
        self.assertIn("sch_PrimitiveWire.delete", js)
        self.assertIn("sch_PrimitiveWire.create", js)
        self.assertIn("createNetLabel", js)
        self.assertIn("stretchedCrossWires", js)
        # Never call broken JLCEDA Pro sch_PrimitiveWire.setState_Line().done()
        self.assertNotIn("setState_Line", js)

        with tempfile.TemporaryDirectory() as td:
            bp_in = Path(td) / "sch_bp.json"
            bp_out = Path(td) / "sch_bp_moved.json"
            js_out = Path(td) / "move_group.js"
            bp_in.write_text(json.dumps(_sample_sch_bp(), ensure_ascii=False), encoding="utf-8")

            # Missing selector returns exit code 2
            self.assertEqual(sch_main(["move-group", "--dx", "40", "--dy", "0", "--dry-run", str(js_out)]), 2)

            # Valid dry-run with blueprint sync snaps dx=44->40, dy=-18->-20 and writes both files
            rc = sch_main([
                "move-group",
                "--zone", "USB-C",
                "--dx", "44",
                "--dy", "-18",
                "--blueprint", str(bp_in),
                "--out", str(bp_out),
                "--dry-run", str(js_out),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(js_out.exists())
            self.assertTrue(bp_out.exists())
            moved_bp = json.loads(bp_out.read_text(encoding="utf-8"))
            usb1 = next(c for c in moved_bp["components"] if c["ref"] == "USB1")
            self.assertEqual((usb1["x"], usb1["y"]), (220.0, 920.0))

    def test_visual_first_short_names_crops_and_pcb_guards(self) -> None:
        # 1) Verbose LCSC schematic display-name purification
        self.assertEqual(shorten_sch_display_name("S9015(RANGE:300-450)", "Q2"), "S9015")
        self.assertEqual(shorten_sch_display_name("SS8550 Y2(RANGE:200-350)", "Q2"), "SS8550")
        self.assertEqual(shorten_sch_display_name("S8050 J3Y(RANGE:200-350)", "Q3"), "S8050")
        self.assertEqual(shorten_sch_display_name("S2B-PH-SM4-TB(LF)(SN)", "J2"), "PH2.0-2P")
        self.assertEqual(shorten_sch_display_name("19-217/GHC-YR1S2/3T", "LED2"), "LED-19-217")
        self.assertEqual(shorten_sch_display_name("TP4056-42-ESOP8", "U1"), "TP4056-42")
        self.assertEqual(shorten_sch_display_name("10kΩ", "R1"), "10kΩ")
        self.assertEqual(shorten_sch_display_name("S2B-PH-SM4-TB(LF)(SN)", "J2", "BAT-PH2"), "BAT-PH2")
        place_js = build_place_js(_sample_sch_bp())
        self.assertIn("nameAttrByParent", place_js)
        self.assertIn("setState_Value", place_js)

        # 1b) Coordinate-based A3 auto-detection & one-shot export-mfg JS
        self.assertIn("maxX > 1160", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertIn("cx > 1160", BUILTIN_AUDIT_SCH_JS)
        mfg_js = build_export_mfg_js("BREATH-555")
        self.assertIn("getGerberFile", mfg_js)
        self.assertIn("getBomFile", mfg_js)
        self.assertIn("getPickAndPlaceFile", mfg_js)
        self.assertIn("getProjectFile", mfg_js)

        # 1c) Geometric fine-pitch Type-C fanout works for J1 (not just USB1!)
        j1_pads = {
            "board_w": 2677.2,
            "board_h": 1259.8,
            "antenna_keepout_y": 1240.0,
            "pads": [
                # Vertical left-edge 0.5mm-pitch Type-C J1 column (hw=16, hh=6 -> min=6 <= 8mil!)
                {"des": "J1", "num": "A5", "net": "CC1", "x": 240.0, "y": 540.0, "layer": 1, "size": ["RECT", 32, 12]},
                {"des": "J1", "num": "B5", "net": "CC2", "x": 240.0, "y": 580.0, "layer": 1, "size": ["RECT", 32, 12]},
                {"des": "J1", "num": "A4", "net": "VBUS", "x": 240.0, "y": 620.0, "layer": 1, "size": ["RECT", 32, 12]},
                {"des": "R1", "num": "1", "net": "CC1", "x": 520.0, "y": 480.0, "layer": 1, "size": ["RECT", 36, 36]},
                {"des": "R2", "num": "1", "net": "CC2", "x": 520.0, "y": 600.0, "layer": 1, "size": ["RECT", 36, 36]},
                {"des": "C1", "num": "1", "net": "VBUS", "x": 520.0, "y": 720.0, "layer": 1, "size": ["RECT", 36, 36]},
            ],
        }
        j1_res = route_pcb_from_pads(
            j1_pads["pads"],
            board_w=j1_pads["board_w"],
            board_h=j1_pads["board_h"],
            antenna_keepout_y=j1_pads["antenna_keepout_y"],
        )
        self.assertTrue(j1_res["passed"], j1_res)
        self.assertEqual(j1_res["failed_connections"], [])
        # Zero vias dropped onto J1's fine-pitch pad column (x in [210..270])!
        bad_vias = [v for v in j1_res["vias"] if 210.0 <= v["x"] <= 270.0 and 520.0 <= v["y"] <= 640.0]
        self.assertEqual(bad_vias, [], bad_vias)

        # 2) Pure-stdlib zero-dependency schematic zone cropper & PCB 4-quadrant cropper
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            # Synthetic 420x300 RGBA schematic PNG with red border at [10..410, 10..290]
            sw, sh = 420, 300
            rows = []
            for y in range(sh):
                row = bytearray([255, 255, 255, 255] * sw)
                if y in (10, 290):
                    for x in range(10, 411):
                        row[x * 4 : x * 4 + 4] = bytes([220, 20, 20, 255])
                elif 10 < y < 290:
                    for x in (10, 410):
                        row[x * 4 : x * 4 + 4] = bytes([220, 20, 20, 255])
                rows.append(bytes(row))
            sch_png = tdp / "schematic_preview.png"
            sch_png.write_bytes(_encode_png_rows(sw, sh, 4, rows))
            zc = crop_schematic_zones(
                sch_png,
                [
                    {"title": "Zone A", "x0": 40, "y0": 600, "x1": 780, "y1": 1120},
                    {"title": "Zone B", "x0": 820, "y0": 600, "x1": 1560, "y1": 1120},
                ],
                "A3",
                tdp,
            )
            self.assertEqual(len(zc), 2)
            for item in zc:
                p = Path(item["path"])
                self.assertTrue(p.exists())
                self.assertTrue(p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

            # Pre-border visual review fallback: when zones=[], crops 4 overlapping 2x2 sheet tiles
            tc = crop_schematic_zones(sch_png, [], "A3", tdp)
            self.assertEqual(len(tc), 4)
            for item in tc:
                self.assertTrue(Path(item["path"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

            # Deferred zone borders: wire --no-zones omits zones/notes, and draw-zones generates auto-fit JS
            wire_no_z = build_wire_js({"wires": [], "flags": [], "labels": [], "zones": [{"x": 40, "y": 1100, "w": 300, "h": 300, "title": "A"}], "notes": ["note1"]}, skip_zones=True)
            self.assertIn('"zones": []', wire_no_z)
            self.assertIn('"notes": []', wire_no_z)
            dz_js = build_draw_zones_js({"sheet_size": "A3", "zones": [{"title": "A. Power", "refs": ["USB1", "U2"]}], "notes": ["1. test"]})
            self.assertIn("sch_PrimitiveRectangle.create", dz_js)
            self.assertIn("topPad", dz_js)
            self.assertIn("tbLim", dz_js)
            dz_bp = tdp / "dz_bp.json"
            dz_out = tdp / "dz.js"
            dz_bp.write_text(json.dumps(_sample_sch_bp(), ensure_ascii=False), encoding="utf-8")
            self.assertEqual(sch_main(["draw-zones", "--blueprint", str(dz_bp), "--dry-run", str(dz_out)]), 0)
            self.assertTrue(dz_out.exists())

            # Synthetic 300x200 dark canvas PCB PNG with green board in the center [40..260, 30..170]
            pw, ph = 300, 200
            prows = []
            for y in range(ph):
                row = bytearray([15, 15, 20, 255] * pw)
                if 30 <= y <= 170:
                    for x in range(40, 261):
                        row[x * 4 : x * 4 + 4] = bytes([20, 120, 45, 255])
                prows.append(bytes(row))
            pcb_png = tdp / "pcb_2d_preview.png"
            pcb_png.write_bytes(_encode_png_rows(pw, ph, 4, prows))
            qc = crop_pcb_quadrants(pcb_png, tdp, prefix="pcb_layout_zoom")
            self.assertEqual(len(qc), 4)
            self.assertEqual({q["quadrant"] for q in qc}, {"Top-Left", "Top-Right", "Bottom-Left", "Bottom-Right"})
            for q in qc:
                self.assertTrue(Path(q["path"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

        # 3) SCH-L03 zone title top clearance + SCH-L06 overlong display_name warnings
        rep = check_schematic_layout(
            {
                "sheet_count": 1,
                "components": [
                    {"designator": "LED3", "display_name": "S2B-PH-SM4-TB(LF)(SN)", "x": 120, "y": 650, "bbox": [100, 640, 140, 660]},
                    {"designator": "R1", "display_name": "10kΩ", "x": 240, "y": 500, "bbox": [220, 490, 260, 510]},
                ],
                "rectangles": [{"x": 60, "y": 670, "width": 400, "height": 300, "lineType": 0}],
                "texts": [{"x": 70, "y": 650, "content": "D. LED"}],
                "wires": [],
                "net_flags": [],
                "net_labels": [],
            },
            require_zoning_min_comps=2,
        )
        warn_codes = [w["code"] for w in rep["warnings"]]
        self.assertIn("SCH-L03", warn_codes)
        self.assertIn("SCH-L06", warn_codes)

        # 4) PCB builder bounded waitForDocumentReady (no 60s hang!), importChanges retry & null guards
        lay_js = build_layout_js({"width_mm": 68, "height_mm": 32, "components": {"U1": {"x_mm": 30, "y_mm": 16, "rot": 0}}})
        rt_js = build_apply_route_js({"vias": [], "tracks": [], "gnd_pour_rect": None})
        self.assertIn("waitReadyBounded", lay_js)
        self.assertIn("filter(Boolean)", lay_js)
        self.assertIn("attempt < 2", lay_js)
        self.assertIn("waitReadyBounded", rt_js)
        self.assertIn("waitReadyBounded", BUILTIN_AUDIT_PCB_JS)
        self.assertIn("longNames", BUILTIN_AUDIT_SCH_JS)

    def test_four_layer_pcb_stackup_and_hardware_first_delivery_gate(self) -> None:
        # 1) 4-layer layout + router + apply-route auto-stackup (Inner1 L15=GND, Inner2 L16=+3V3, zero Inner1 carving!)
        lay4 = build_layout_js(
            {"width_mm": 75, "height_mm": 55, "layers": 4, "components": {"U1": {"x_mm": 35, "y_mm": 25, "rot": 0}}}
        )
        self.assertIn("setTheNumberOfCopperLayers(4)", lay4)
        self.assertIn("layers: 4", lay4)

        pads4 = [
            {"des": "U1", "num": "1", "net": "+3V3", "x": 800.0, "y": 800.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C1", "num": "1", "net": "+3V3", "x": 960.0, "y": 800.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U2", "num": "1", "net": "+3V3", "x": 1400.0, "y": 800.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C2", "num": "1", "net": "+3V3", "x": 1560.0, "y": 800.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U1", "num": "2", "net": "GND", "x": 800.0, "y": 680.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C1", "num": "2", "net": "GND", "x": 960.0, "y": 680.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U1", "num": "3", "net": "SPI_CLK", "x": 800.0, "y": 920.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U2", "num": "3", "net": "SPI_CLK", "x": 1400.0, "y": 920.0, "layer": 1, "size": ["RECT", 36, 36]},
        ]
        plan4 = route_pcb_from_pads(pads4, board_w=2952.8, board_h=2165.4, antenna_keepout_y=1800.0, layers=4)
        self.assertTrue(plan4["passed"], plan4)
        self.assertEqual(plan4["layers"], 4)
        self.assertEqual(plan4["inner_planes"], [{"layer": 15, "net": "GND"}, {"layer": 16, "net": "+3V3"}])
        # Zero signal traces on Inner1 (15) or Inner2 (16) -> PCB-Q11 guaranteed 0!
        self.assertTrue(all(t["layer"] in (1, 2) for t in plan4["tracks"]))
        apply4 = build_apply_route_js(plan4)
        self.assertIn("setTheNumberOfCopperLayers", apply4)
        self.assertIn("inner_planes", apply4)

        # 2) Hardware-first pre-delivery gate: passes WITHOUT firmware by default; enforces GATE-FW only when opted in
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "hw_only_4l"
            (proj / "docs").mkdir(parents=True)
            for doc in ("final-report.md", "procurement-list.md", "jlcpcb-order-guide.md", "bringup-flashing-guide.md", "user-manual.md"):
                (proj / "docs" / doc).write_text("# ok\n", encoding="utf-8")
            (proj / "hardware" / "manufacturing").mkdir(parents=True)
            for mf in ("Gerber.zip", "BOM_LCSC.csv", "PickAndPlace.csv"):
                (proj / "hardware" / "manufacturing" / mf).write_text("ok", encoding="utf-8")

            rep_hw = run_stage_gate("pre-delivery", proj)
            self.assertTrue(rep_hw["passed"], rep_hw)
            self.assertFalse(rep_hw["details"]["delivery_check"]["firmware_requested"])

            rep_fw = run_stage_gate("pre-delivery", proj, with_firmware=True)
            self.assertFalse(rep_fw["passed"])
            self.assertEqual([e["code"] for e in rep_fw["blocking_fixes"]], ["GATE-FW"])

    def test_6layer_dual_rail_inner_planes_and_fast_apply_batching(self) -> None:
        pads6 = [
            {"des": "U1", "num": "1", "net": "+3V3", "x": 700.0, "y": 800.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C1", "num": "1", "net": "+3V3", "x": 860.0, "y": 800.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U2", "num": "1", "net": "+3V3", "x": 1500.0, "y": 800.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C2", "num": "1", "net": "+3V3", "x": 1660.0, "y": 800.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U3", "num": "1", "net": "+5V", "x": 700.0, "y": 1100.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C3", "num": "1", "net": "+5V", "x": 860.0, "y": 1100.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U4", "num": "1", "net": "+5V", "x": 1500.0, "y": 1100.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U1", "num": "2", "net": "GND", "x": 700.0, "y": 660.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U3", "num": "2", "net": "GND", "x": 700.0, "y": 960.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U1", "num": "3", "net": "MIPI_CLK", "x": 700.0, "y": 900.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U2", "num": "3", "net": "MIPI_CLK", "x": 1500.0, "y": 900.0, "layer": 1, "size": ["RECT", 36, 36]},
        ]
        plan6 = route_pcb_from_pads(pads6, board_w=2952.8, board_h=2165.4, antenna_keepout_y=1800.0, layers=6)
        self.assertTrue(plan6["passed"], plan6)
        self.assertEqual(plan6["layers"], 6)
        self.assertEqual(plan6["signal_layers"], [1, 16, 2])
        self.assertEqual(plan6["inner_power_nets"], ["+3V3"])
        self.assertEqual(
            plan6["inner_planes"],
            [
                {"layer": 15, "net": "GND"},
                {"layer": 17, "net": "+3V3"},
                {"layer": 18, "net": "GND"},
            ],
        )
        via_nets = {v["net"] for v in plan6["vias"]}
        self.assertIn("+3V3", via_nets)
        self.assertIn("GND", via_nets)
        # Verify primary power rail (+3V3) was stitched via L17 inner plane rather than routed as a long 20mil surface bus!
        self.assertTrue(all(t["width"] < 15.0 for t in plan6["tracks"] if t["net"] == "+3V3"))

        # Multi-connector regression: separate fine-pitch connectors on bottom (USB1, J1) and right (J2) edges
        # MUST fan out per designator locally (never merge across the board into cross-board horizontal/vertical spears!)
        pads_multi_conn = [
            {"des": "USB1", "num": "A6", "net": "USB_DP", "x": 360.0, "y": 240.0, "layer": 1, "size": ["RECT", 11.8, 48.0]},
            {"des": "USB1", "num": "A7", "net": "USB_DN", "x": 380.0, "y": 240.0, "layer": 1, "size": ["RECT", 11.8, 48.0]},
            {"des": "J1", "num": "1", "net": "DSI_P", "x": 900.0, "y": 200.0, "layer": 1, "size": ["RECT", 11.8, 30.0]},
            {"des": "J1", "num": "2", "net": "DSI_N", "x": 920.0, "y": 200.0, "layer": 1, "size": ["RECT", 11.8, 30.0]},
            {"des": "J2", "num": "1", "net": "CSI_P", "x": 2700.0, "y": 500.0, "layer": 1, "size": ["RECT", 48.0, 11.8]},
            {"des": "J2", "num": "2", "net": "CSI_N", "x": 2700.0, "y": 520.0, "layer": 1, "size": ["RECT", 48.0, 11.8]},
            {"des": "U1", "num": "1", "net": "USB_DP", "x": 1400.0, "y": 1100.0, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "U1", "num": "2", "net": "USB_DN", "x": 1460.0, "y": 1100.0, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "U1", "num": "3", "net": "DSI_P", "x": 1520.0, "y": 1100.0, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "U1", "num": "4", "net": "DSI_N", "x": 1580.0, "y": 1100.0, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "U1", "num": "5", "net": "CSI_P", "x": 1640.0, "y": 1100.0, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "U1", "num": "6", "net": "CSI_N", "x": 1700.0, "y": 1100.0, "layer": 1, "size": ["RECT", 30, 30]},
        ]
        plan_mc = route_pcb_from_pads(pads_multi_conn, board_w=2952.8, board_h=2165.4, antenna_keepout_y=1900.0, layers=6)
        self.assertTrue(plan_mc["passed"], plan_mc["failed_connections"])
        # CSI_P and CSI_N on vertical J2 (x=2700) must fan out horizontally LEFT, never overlap vertically at x=2700!
        csi_segs = [t for t in plan_mc["tracks"] if t["net"] in ("CSI_P", "CSI_N") and t["layer"] == 1 and abs(t["x1"] - 2700.0) < 1.0 and abs(t["x2"] - 2700.0) < 1.0]
        self.assertEqual(csi_segs, [], f"Vertical J2 pins erroneously shot vertically along x=2700: {csi_segs}")
        # Zero duplicate coincident vias across 3-signal-layer 6L routing (prevents JLCEDA Hole-to-Hole DRC!)
        via_coords = [(round(v["x"], 1), round(v["y"], 1)) for v in plan_mc["vias"]]
        self.assertEqual(len(via_coords), len(set(via_coords)), f"Duplicate coincident vias detected: {via_coords}")

        lay6 = build_layout_js(
            {"width_mm": 75, "height_mm": 55, "layers": 6, "components": {"U1": {"x_mm": 35, "y_mm": 25, "rot": 0}}}
        )
        self.assertIn("getCurrentDocumentInfo", lay6)
        self.assertIn("setTheNumberOfCopperLayers(6)", lay6)
        apply6 = build_apply_route_js(plan6)
        self.assertIn("getCurrentDocumentInfo", apply6)
        self.assertIn("const BATCH = 8;", apply6)
        self.assertIn("Promise.all", apply6)

    def test_multipage_draw_zones_dominant_title_and_rf_edge_coupling(self) -> None:
        from sch_builder import build_draw_zones_js
        from sch_placer import split_schematic_pages
        from pcb_placer import auto_place_pcb

        # 1) draw-zones must resolve pageIndex from blueprint and verify active page via getCurrentSchematicPageInfo()
        dz_js = build_draw_zones_js(
            {"sheet_size": "A3", "page_index": 6, "components": [{"ref": "J4", "x": 100, "y": 900}], "zones": [{"title": "TF", "refs": ["J4"]}]}
        )
        self.assertIn('"pageIndex": 6', dz_js)
        self.assertIn("getCurrentSchematicPageInfo", dz_js)
        self.assertIn("openDocument(targetPageUuid)", dz_js)

        # 2) split-pages must name each page after its dominant cluster, never a 2-part spillover fragment
        comps = [{"ref": f"P{i}", "lcsc": "C14663", "x": 100, "y": 100} for i in range(1, 25)] + [
            {"ref": f"D{i}", "lcsc": "C14663", "x": 500, "y": 100} for i in range(1, 9)
        ]
        bp_multi = {
            "sheet_size": "A3",
            "components": comps,
            "zones": [
                {"title": "电源 Type-C 5V / 3V3", "refs": [f"P{i}" for i in range(1, 25)]},
                {"title": "15P MIPI-DSI 屏显接口", "refs": [f"D{i}" for i in range(1, 9)]},
            ],
            "wires": [],
            "cross_labels": [],
            "power_rails": [],
            "gnd_pins": [],
        }
        pages, _ = split_schematic_pages(bp_multi, max_per_page=22)
        self.assertEqual(len(pages), 2)
        # Page 2 has 2 spillover power parts + 8 MIPI parts -> title MUST be MIPI, not Power!
        self.assertIn("MIPI", pages[1]["page_name"])

        # 3) pcb_placer must keep `near`-coupled same-edge RF connector (J5) tightly adjacent to U8 (never 55mm apart!)
        pcb_bp = {
            "width_mm": 92.0,
            "height_mm": 88.0,
            "layers": 6,
            "components": {
                "U8": {"x_mm": 68.0, "y_mm": 78.0, "rot": 0, "edge": "top"},
                "J5": {"x_mm": 12.0, "y_mm": 84.0, "rot": 0, "edge": "top", "near": "U8"},
            },
        }
        placed_bp, _ = auto_place_pcb(pcb_bp, pads_data=None)
        u8_x = placed_bp["components"]["U8"]["x_mm"]
        j5_x = placed_bp["components"]["J5"]["x_mm"]
        self.assertLess(abs(u8_x - j5_x), 22.0, f"RF connector J5 blasted too far from U8: {j5_x} vs {u8_x}")

    def test_pcb_placer_fine_pitch_fanout_moat_and_connector_apron(self) -> None:
        import math
        from pcb_placer import auto_place_pcb, MM_TO_MIL

        # Build synthetic 0.40mm WQFN-20 IC (U5) + 15P 1.0mm FPC (J2) + close blocking passives (C1, C2)
        u5_x, u5_y = 40.0, 40.0
        pads = []
        # 5 pads per side at 0.40mm pitch (15.75mil) -> med_pitch = 0.40mm <= 0.43mm (ultra_fine_ics!)
        for k in range(5):
            off_mm = (k - 2) * 0.40
            pads.append({"des": "U5", "num": str(k + 1), "net": "+3V3" if k == 0 else f"S{k}", "x": (u5_x - 1.5) * MM_TO_MIL, "y": (u5_y + off_mm) * MM_TO_MIL, "layer": 1, "size": ["RECT", 18, 9]})
            pads.append({"des": "U5", "num": str(k + 6), "net": f"T{k}", "x": (u5_x + 1.5) * MM_TO_MIL, "y": (u5_y + off_mm) * MM_TO_MIL, "layer": 1, "size": ["RECT", 18, 9]})
            pads.append({"des": "U5", "num": str(k + 11), "net": f"B{k}", "x": (u5_x + off_mm) * MM_TO_MIL, "y": (u5_y - 1.5) * MM_TO_MIL, "layer": 1, "size": ["RECT", 9, 18]})
            pads.append({"des": "U5", "num": str(k + 16), "net": f"U{k}", "x": (u5_x + off_mm) * MM_TO_MIL, "y": (u5_y + 1.5) * MM_TO_MIL, "layer": 1, "size": ["RECT", 9, 18]})
        # 15P 1.0mm FPC connector on left edge
        j2_x, j2_y = 3.0, 40.0
        for k in range(15):
            pads.append({"des": "J2", "num": str(k + 1), "net": f"DSI_{k}", "x": (j2_x + 1.0) * MM_TO_MIL, "y": (j2_y + (k - 7) * 1.0) * MM_TO_MIL, "layer": 1, "size": ["RECT", 32, 16]})
        # Blocking passive right next to U5 and right in front of J2's inward right face
        pads.extend([
            {"des": "C1", "num": "1", "net": "+3V3", "x": (u5_x - 3.2) * MM_TO_MIL, "y": u5_y * MM_TO_MIL, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "C1", "num": "2", "net": "GND", "x": (u5_x - 4.6) * MM_TO_MIL, "y": u5_y * MM_TO_MIL, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "C2", "num": "1", "net": "DSI_0", "x": (j2_x + 4.0) * MM_TO_MIL, "y": j2_y * MM_TO_MIL, "layer": 1, "size": ["RECT", 30, 30]},
        ])
        pads_data = {
            "board_w": 80.0 * MM_TO_MIL,
            "board_h": 80.0 * MM_TO_MIL,
            "pads": pads,
            "components": [
                {"des": "U5", "x": u5_x * MM_TO_MIL, "y": u5_y * MM_TO_MIL, "pad_bbox_mil": [(u5_x - 1.8) * MM_TO_MIL, (u5_y - 1.8) * MM_TO_MIL, (u5_x + 1.8) * MM_TO_MIL, (u5_y + 1.8) * MM_TO_MIL]},
                {"des": "J2", "x": j2_x * MM_TO_MIL, "y": j2_y * MM_TO_MIL, "pad_bbox_mil": [(j2_x - 1.5) * MM_TO_MIL, (j2_y - 7.5) * MM_TO_MIL, (j2_x + 1.8) * MM_TO_MIL, (j2_y + 7.5) * MM_TO_MIL]},
                {"des": "C1", "x": (u5_x - 3.9) * MM_TO_MIL, "y": u5_y * MM_TO_MIL, "pad_bbox_mil": [(u5_x - 4.9) * MM_TO_MIL, (u5_y - 0.6) * MM_TO_MIL, (u5_x - 2.9) * MM_TO_MIL, (u5_y + 0.6) * MM_TO_MIL]},
                {"des": "C2", "x": (j2_x + 4.0) * MM_TO_MIL, "y": j2_y * MM_TO_MIL, "pad_bbox_mil": [(j2_x + 3.0) * MM_TO_MIL, (j2_y - 0.6) * MM_TO_MIL, (j2_x + 5.0) * MM_TO_MIL, (j2_y + 0.6) * MM_TO_MIL]},
            ],
        }
        bp_in = {
            "width_mm": 80.0,
            "height_mm": 80.0,
            "layers": 6,
            "components": {
                "U5": {"x_mm": u5_x, "y_mm": u5_y, "rot": 0},
                "J2": {"x_mm": j2_x, "y_mm": j2_y, "rot": 0, "edge": "left"},
                "C1": {"x_mm": u5_x - 3.9, "y_mm": u5_y, "rot": 0},
                "C2": {"x_mm": j2_x + 4.0, "y_mm": j2_y, "rot": 0},
            },
        }
        bp_out, _ = auto_place_pcb(bp_in, pads_data=pads_data)
        # C1 must be pushed outside U5's 3.6mm ultra-fine fanout moat (>= 1.8+0.25 + 1.0+0.25 + 3.6 = 6.9mm center-to-center)
        d_u5_c1 = math.hypot(bp_out["components"]["C1"]["x_mm"] - bp_out["components"]["U5"]["x_mm"], bp_out["components"]["C1"]["y_mm"] - bp_out["components"]["U5"]["y_mm"])
        self.assertGreaterEqual(d_u5_c1, 6.4, f"C1 still suffocating 0.40mm QFN U5: d={d_u5_c1:.2f}mm")
        # C2 must be pushed clear of J2's 3.6mm board-inward right fanout apron
        j2_right = bp_out["components"]["J2"]["x_mm"] + 2.05
        c2_left = bp_out["components"]["C2"]["x_mm"] - 1.25
        self.assertGreaterEqual(c2_left - j2_right, 3.4, f"C2 still blocking J2 inward fanout apron: gap={c2_left - j2_right:.2f}mm")

    def test_6layer_jlc_precision_vias_and_skip_erc_flags(self) -> None:
        from sch_builder import build_wire_js, build_draw_zones_js
        from eda_bridge import fetch_lcsc_datasheet_info

        # 1) 6L router emits 8/14mil (0.20/0.35mm) vias and 6/12mil Via-in-Pad on 0.40mm fine-pitch IC plane pads
        pads_6l = []
        # 16 fine-pitch pads (0.40mm = 15.75mil pitch) around U1 so fine_ic_groups & 6L VIP activate!
        for k in range(4):
            off = (k - 1.5) * 16.0
            pads_6l.append({"des": "U1", "num": str(k + 1), "net": "+3V3" if k == 0 else f"S{k}", "x": 1000.0 + off, "y": 900.0, "layer": 1, "size": ["RECT", 8, 22]})
            pads_6l.append({"des": "U1", "num": str(k + 5), "net": "GND" if k == 0 else f"T{k}", "x": 1000.0 + off, "y": 1020.0, "layer": 1, "size": ["RECT", 8, 22]})
            pads_6l.append({"des": "U1", "num": str(k + 9), "net": "+5V" if k == 0 else f"L{k}", "x": 940.0, "y": 960.0 + off, "layer": 1, "size": ["RECT", 22, 8]})
            pads_6l.append({"des": "U1", "num": str(k + 13), "net": f"R{k}", "x": 1060.0, "y": 960.0 + off, "layer": 1, "size": ["RECT", 22, 8]})
        # Destination pads for +3V3, +5V, GND, S1
        pads_6l.extend([
            {"des": "C1", "num": "1", "net": "+3V3", "x": 1400.0, "y": 900.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C2", "num": "1", "net": "+3V3", "x": 1520.0, "y": 900.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C3", "num": "1", "net": "+5V", "x": 1400.0, "y": 1040.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C4", "num": "1", "net": "+5V", "x": 1520.0, "y": 1040.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C5", "num": "1", "net": "+5V", "x": 1640.0, "y": 1040.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "R1", "num": "1", "net": "S1", "x": 1400.0, "y": 780.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "C1", "num": "2", "net": "GND", "x": 1400.0, "y": 820.0, "layer": 1, "size": ["RECT", 36, 36]},
        ])
        # 1) Default 6L router stays 100% JLCPCB 0-cost free-coupon compliant (hole >= 12mil / 0.30mm, OD >= 18mil / 0.45mm)!
        plan6_free = route_pcb_from_pads(pads_6l, board_w=2600.0, board_h=2000.0, antenna_keepout_y=1800.0, layers=6)
        self.assertTrue(plan6_free["passed"], plan6_free)
        self.assertTrue(all(v["hole"] >= 12 and v["diameter"] >= 18 for v in plan6_free["vias"]), plan6_free["vias"])

        # 1b) Explicit allow_microvia=True unlocks 6/12mil VIP & 8/14mil microvias for paid 0.35mm QFN / BGA boards
        plan6_uv = route_pcb_from_pads(pads_6l, board_w=2600.0, board_h=2000.0, antenna_keepout_y=1800.0, layers=6, allow_microvia=True)
        self.assertTrue(plan6_uv["passed"], plan6_uv)
        via_sizes_uv = {(v["hole"], v["diameter"]) for v in plan6_uv["vias"]}
        self.assertTrue((6, 12) in via_sizes_uv or (8, 14) in via_sizes_uv, f"Expected 6L microvias, got {via_sizes_uv}")

        # 2) Multi-sheet intermediate --skip-erc flags in wire & draw-zones
        w_js = build_wire_js({"wires": [], "flags": [], "labels": [], "zones": [], "notes": []}, skip_erc=True)
        self.assertIn('"skip_erc": true', w_js)
        self.assertIn("ercSkipped: true", w_js)
        dz_js = build_draw_zones_js({"sheet_size": "A3", "page_index": 2, "components": [], "zones": []}, skip_erc=True)
        self.assertIn('"skip_erc": true', dz_js)
        self.assertIn("ercSkipped: true", dz_js)

        # 3) Empty lcsc-info call returns clean structured dict without crashing
        empty_res = fetch_lcsc_datasheet_info([])
        self.assertEqual(empty_res["queried"], 0)
        self.assertEqual(empty_res["items"], [])

        # 4) 6-layer pcb_builder automatically syncs JLCEDA DRC Track/Pad/Via rules to 4mil (0.102mm) + 0.15/0.28mm min via;
        #    4-layer boards leave default rules untouched!
        lay6_js = build_layout_js({"width_mm": 80, "height_mm": 70, "layers": 6, "components": {"U1": {"x_mm": 40, "y_mm": 35, "rot": 0}}})
        lay4_js = build_layout_js({"width_mm": 80, "height_mm": 70, "layers": 4, "components": {"U1": {"x_mm": 40, "y_mm": 35, "rot": 0}}})
        ap6_js = build_apply_route_js({"layers": 6, "vias": [], "tracks": []})
        self.assertIn("overwriteCurrentRuleConfiguration", lay6_js)
        self.assertIn("0.102", lay6_js)
        self.assertIn("viaInnerdiameterMin", lay6_js)
        self.assertIn("overwriteCurrentRuleConfiguration", ap6_js)
        self.assertNotIn("overwriteCurrentRuleConfiguration", lay4_js)

    def test_pcb_q07_inner_power_plane_stitch_and_ordinary_ic_edge_guard(self) -> None:
        from pcb_layout_checker import check_pcb_layout
        from pcb_placer import auto_place_pcb

        # 1) 4-layer board with solid +3V3 inner plane (L16): a 110mil x 5.2mil sensor plane-stitch stub MUST pass PCB-Q07!
        base_pcb = {
            "board_w": 2400.0,
            "board_h": 2000.0,
            "antenna_keepout_y": 1800.0,
            "layer_count": 4,
            "tracks": [{"net": "+3V3", "layer": 1, "x1": 900.0, "y1": 900.0, "x2": 1010.0, "y2": 900.0, "width": 5.2}],
            "vias": [],
            "pads": [],
            "components": [],
        }
        res_4l = check_pcb_layout({**base_pcb, "pours": [{"net": "GND", "layer": 15}, {"net": "+3V3", "layer": 16}]})
        self.assertFalse(any(e["code"] == "PCB-Q07" for e in res_4l["errors"]), res_4l["errors"])
        # Same 110mil x 5.2mil +3V3 trace on a 2-layer board (NO inner power plane) MUST still fail PCB-Q07!
        res_2l = check_pcb_layout({**base_pcb, "layer_count": 2, "pours": []})
        self.assertTrue(any(e["code"] == "PCB-Q07" for e in res_2l["errors"]), res_2l["errors"])

        # 2) Ordinary IC (`role == "ic"` on U5) erroneously tagged with `edge: "bottom"` MUST stay inside the board!
        bp_ic = {
            "width_mm": 60.0,
            "height_mm": 60.0,
            "layers": 4,
            "components": {
                "U5": {"x_mm": 30.0, "y_mm": 30.0, "rot": 0, "role": "ic", "edge": "bottom"},
                "J1": {"x_mm": 15.0, "y_mm": 30.0, "rot": 0, "role": "edge_conn", "edge": "bottom"},
            },
        }
        out_ic, _ = auto_place_pcb(bp_ic, pads_data=None)
        self.assertNotIn("edge", out_ic["components"]["U5"])
        self.assertGreater(out_ic["components"]["U5"]["y_mm"], 8.0)
        self.assertEqual(out_ic["components"]["J1"].get("edge"), "bottom")

    def test_snapshot_pcb_outline_pours_and_multipage_sch_snapshot_isolation(self) -> None:
        from eda_bridge import BUILTIN_SNAPSHOT_PCB_JS, BUILTIN_SNAPSHOT_SCH_JS

        # 1) snapshot-sch queries active page only (allSchematicPages=false) so multi-page components never mix with active wires/zones
        self.assertIn("getAll(undefined, false)", BUILTIN_SNAPSHOT_SCH_JS)
        self.assertNotIn("getAll(undefined, true)", BUILTIN_SNAPSHOT_SCH_JS)
        # 2) snapshot-pcb exports pours, layer_count, board_w, board_h directly
        self.assertIn("pcb_PrimitivePour.getAll", BUILTIN_SNAPSHOT_PCB_JS)
        self.assertIn("board_w", BUILTIN_SNAPSHOT_PCB_JS)
        self.assertIn("layer_count", BUILTIN_SNAPSHOT_PCB_JS)

        # 3) Legacy mixed multi-page sch_snapshot (sheet_count=3 where inactive-page components have pins: [])
        #    MUST filter out inactive-page ghosts so SCH-L01/SCH-L03 never falsely collide Page 1 with Page 3!
        mixed_sch = {
            "sheet_count": 3,
            "sheet_bbox": [25, 25, 1630, 1145],
            "title_block_bbox": [1155, 25, 1630, 175],
            "components": [
                {"designator": "U1", "x": 200, "y": 900, "bbox": [180, 880, 220, 920], "pins": []},  # Page 1 ghost!
                {"designator": "U5", "x": 200, "y": 900, "bbox": [180, 880, 220, 920], "pins": [{"num": "1", "x": 180, "y": 900}]},  # Page 3 active!
            ],
            "rectangles": [{"x": 100, "y": 980, "width": 240, "height": 180, "lineType": 0}],
            "texts": [{"x": 115, "y": 960, "content": "音频功放"}],
            "wires": [{"id": "w1", "net": "SIG", "line": [140, 900, 180, 900]}],
            "net_flags": [],
            "net_labels": [],
        }
        rep = check_schematic_layout(mixed_sch)
        self.assertFalse(any(e["code"] in ("SCH-L01", "SCH-L03") for e in rep["errors"]), rep["errors"])

    def test_reasoning_model_optimizations_blocks_microqfn_rot_env_and_6l_hint(self) -> None:
        from netlist_to_board import compile_circuit_to_blueprints, recommend_layer_count
        from pcb_placer import _build_comp_envelopes_mm, _comp_box_mm, auto_place_pcb
        from pcb_router import route_pcb_from_pads
        from subcircuits import VERIFIED_BLOCKS, expand_circuit_blocks

        # 1) All 4 new high-spec verified blocks exist, expand cleanly, and compile with zero polarity/pin errors
        for blk_name in ("buck_5v_3v3_sy8089", "power_path_or_5v", "audio_ns4168_spk", "tf_card_spi"):
            self.assertIn(blk_name, VERIFIED_BLOCKS)
        rich_circuit = {
            "project_name": "TestHighSpecBlocks",
            "board": {"layers": 4},
            "uses": [
                {
                    "block": "esp32s3_core",
                    "gpio": {
                        "4": "I2S_WS",
                        "5": "I2S_SCK",
                        "6": "I2S_SD",
                        "15": "SD_CS",
                        "16": "SD_MOSI",
                        "17": "SD_SCK",
                        "18": "SD_MISO",
                    },
                },
                {"block": "typec_5v_cc", "ports": {"VBUS": "VBUS_5V"}},
                {"block": "power_path_or_5v", "ports": {"VBUS": "VBUS_5V", "VBAT_SW": "VBAT_SW", "VSYS": "VSYS"}},
                {"block": "buck_5v_3v3_sy8089", "ports": {"VIN": "VSYS", "VOUT": "+3V3"}},
                {"block": "audio_ns4168_spk", "ports": {"VDD": "VSYS", "LRCK": "I2S_WS", "BCLK": "I2S_SCK", "DOUT": "I2S_SD"}},
                {"block": "tf_card_spi", "ports": {"3V3": "+3V3", "CS": "SD_CS", "MOSI": "SD_MOSI", "SCK": "SD_SCK", "MISO": "SD_MISO"}},
            ],
            "parts": [
                {"ref": "J_BAT", "part": "ph2_2p", "group": "POWER", "edge": "left"},
            ],
            "nets": {
                "VBAT_SW": [["J_BAT", "1"]],
                "GND": [["J_BAT", "2"]],
            },
        }
        expanded = expand_circuit_blocks(rich_circuit)
        # Verify SS34 diode polarity: pin 1 = Cathode -> VSYS, pin 2 = Anode <- VBUS_5V / VBAT_SW
        pwr_refs = expanded["_block_ref_map"]["power_path_or_5v"]
        self.assertIn([pwr_refs["D_USB"], "1"], expanded["nets"]["VSYS"])
        self.assertIn([pwr_refs["D_USB"], "2"], expanded["nets"]["VBUS_5V"])
        self.assertIn([pwr_refs["D_BAT"], "1"], expanded["nets"]["VSYS"])
        self.assertIn([pwr_refs["D_BAT"], "2"], expanded["nets"]["VBAT_SW"])
        sch_bp, pcb_bp = compile_circuit_to_blueprints(rich_circuit)
        self.assertGreaterEqual(len(sch_bp["components"]), 30)
        self.assertIn("U1", pcb_bp["components"])

        # 2) Micro-QFN/LGA 16-pad 0.5mm sensor (LIS3DH-style: 12 GND/NC pads, only 4 non-GND signal pads)
        #    MUST escape cleanly outward (never self-trapping inside its 118x118mil pad cage)!
        u4_cx, u4_cy = 1000.0, 1000.0
        u4_pads = []
        # Bottom edge (y = cy - 52): pins 1..4
        for idx, (dx, net) in enumerate([(-30, "+3V3"), (-10, "GND"), (10, "GND"), (30, "I2C_SCL")], start=1):
            u4_pads.append({"des": "U4", "num": str(idx), "net": net, "x": u4_cx + dx, "y": u4_cy - 52, "layer": 1, "size": ["RECT", 11, 22]})
        # Right edge (x = cx + 52): pins 5..8
        for idx, (dy, net) in enumerate([(-30, "GND"), (-10, "I2C_SDA"), (10, "GND"), (30, "GND")], start=5):
            u4_pads.append({"des": "U4", "num": str(idx), "net": net, "x": u4_cx + 52, "y": u4_cy + dy, "layer": 1, "size": ["RECT", 22, 11]})
        # Top edge (y = cy + 52): pins 9..12 (pin 11 = IMU_INT1 surrounded by GND pads!)
        for idx, (dx, net) in enumerate([(30, "GND"), (10, "GND"), (-10, "IMU_INT1"), (-30, "GND")], start=9):
            u4_pads.append({"des": "U4", "num": str(idx), "net": net, "x": u4_cx + dx, "y": u4_cy + 52, "layer": 1, "size": ["RECT", 11, 22]})
        # Left edge (x = cx - 52): pins 13..16
        for idx, (dy, net) in enumerate([(30, "GND"), (10, "GND"), (-10, "GND"), (-30, "+3V3")], start=13):
            u4_pads.append({"des": "U4", "num": str(idx), "net": net, "x": u4_cx - 52, "y": u4_cy + dy, "layer": 1, "size": ["RECT", 22, 11]})
        # Destination MCU pads far away
        u4_pads.extend([
            {"des": "U1", "num": "1", "net": "IMU_INT1", "x": 1450.0, "y": 1150.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U1", "num": "2", "net": "I2C_SCL", "x": 1450.0, "y": 950.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U1", "num": "3", "net": "I2C_SDA", "x": 1450.0, "y": 1050.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U1", "num": "4", "net": "+3V3", "x": 1450.0, "y": 850.0, "layer": 1, "size": ["RECT", 36, 36]},
            {"des": "U1", "num": "5", "net": "GND", "x": 1450.0, "y": 750.0, "layer": 1, "size": ["RECT", 36, 36]},
        ])
        plan_qfn = route_pcb_from_pads(u4_pads, board_w=2200.0, board_h=2000.0, antenna_keepout_y=1850.0, layers=4)
        self.assertTrue(plan_qfn["passed"], plan_qfn)
        # Verify IMU_INT1 track starting at U4.11 (990, 1052) moves OUTWARD (+Y > 1052), NEVER inward (< 1045)!
        imu_tracks = [t for t in plan_qfn["tracks"] if t["net"] == "IMU_INT1"]
        self.assertTrue(imu_tracks)
        for t in imu_tracks:
            self.assertFalse(
                (u4_cx - 40 < t["x2"] < u4_cx + 40 and u4_cy - 40 < t["y2"] < u4_cy + 40),
                f"IMU_INT1 escaped inward into U4 cage: {t}",
            )

        # 3) pcb_placer.py rotated 1206 cap (0° -> 90°) MUST rotate its envelope BEFORE separation!
        bp_rot = {
            "width_mm": 60.0,
            "height_mm": 60.0,
            "layers": 4,
            "components": {
                "U6": {"x_mm": 30.0, "y_mm": 30.0, "rot": 0, "role": "ic"},
                "C_A1": {"x_mm": 30.0, "y_mm": 34.5, "rot": 90, "role": "decouple"},
            },
        }
        # In live pads_data, C_A1 was measured at rot=0 (wide along X: +-2.1mm, narrow along Y: +-0.9mm)
        pads_rot = {
            "board_w": 2362.2,
            "board_h": 2362.2,
            "components": [
                {"des": "U6", "x": 1181.1, "y": 1181.1, "rot": 0, "pad_bbox_mil": [1081.1, 1081.1, 1281.1, 1281.1]},
                {"des": "C_A1", "x": 1181.1, "y": 1358.3, "rot": 0, "pad_bbox_mil": [1098.4, 1322.8, 1263.8, 1393.8]},
            ],
            "pads": [
                {"des": "U6", "num": "5", "net": "+3V3", "x": 1181.1, "y": 1275.0, "layer": 1, "size": ["RECT", 24, 30]},
                {"des": "C_A1", "num": "1", "net": "+3V3", "x": 1120.0, "y": 1358.3, "layer": 1, "size": ["RECT", 40, 60]},
                {"des": "C_A1", "num": "2", "net": "GND", "x": 1242.0, "y": 1358.3, "layer": 1, "size": ["RECT", 40, 60]},
            ],
        }
        envs_rot = _build_comp_envelopes_mm(bp_rot, pads_rot)
        # When C_A1 is at rot=90 (base_rot=0), its Y half-extent must now be the long axis (~2.35mm), not 1.15mm!
        b_ca1 = _comp_box_mm(bp_rot["components"]["C_A1"], envs_rot["C_A1"])
        self.assertGreater(b_ca1[3] - b_ca1[1], 4.2, f"Rotated 1206 cap height should be >4.2mm, got {b_ca1}")
        out_rot, _ = auto_place_pcb(bp_rot, pads_data=pads_rot, min_gap_mm=0.5, pull_decoupling=False)
        # After separation with rotated envelope, C_A1 center must be pushed clear of U6 top (+2.79mm) + C_A1 half-height (~2.35mm) + gap (0.5mm)
        self.assertGreaterEqual(out_rot["components"]["C_A1"]["y_mm"] - out_rot["components"]["U6"]["y_mm"], 5.4)

        # 4) netlist_to_board.py recommend_layer_count suggests 6L on >=60-part dense 4L circuits
        fake_sch_65 = {"components": {f"R{i}": {} for i in range(65)}, "nets": {f"N{i}": [] for i in range(40)}}
        advice = recommend_layer_count({"parts": [{"part": "lis3dh", "desc": "LGA-16"}]}, fake_sch_65, {"layers": 4})
        self.assertEqual(advice["recommended_layers"], 6)
        self.assertIsNotNone(advice["layer_hint"])

    def test_pcb_silkscreen_functional_annotations_and_safegetall_fix(self) -> None:
        from pcb_silkscreen import build_apply_silk_js, plan_silkscreen

        scene = {
            "board_w": 2600.0,
            "board_h": 2200.0,
            "project_name": "ESP32-S3-Hub",
            "antenna_keepout_y": 1900.0,
            "components": [
                {"id": "c_j1", "des": "J1", "layer": 1, "pad_bbox": [2380, 900, 2460, 1260], "body_bbox": [2370, 880, 2470, 1280]},
                {"id": "c_sp1", "des": "SP1", "layer": 1, "pad_bbox": [1100, 120, 1220, 200], "body_bbox": [1080, 100, 1240, 240]},
                {"id": "c_usb1", "des": "USB1", "layer": 1, "pad_bbox": [520, 100, 840, 260], "body_bbox": [500, 80, 860, 280]},
                {"id": "c_sw1", "des": "SW1", "layer": 1, "pad_bbox": [200, 1400, 340, 1520], "body_bbox": [180, 1380, 360, 1540]},
                {"id": "c_sw2", "des": "SW2", "layer": 1, "pad_bbox": [200, 1050, 340, 1170], "body_bbox": [180, 1030, 360, 1190]},
                {"id": "c_tf1", "des": "TF1", "layer": 1, "pad_bbox": [1650, 100, 2050, 420], "body_bbox": [1630, 80, 2070, 440]},
            ],
            "pads": [
                {"parent_id": "c_j1", "x": 2420, "y": 950, "w": 60, "h": 60, "layer": 12, "net": "+3V3", "num": "1"},
                {"parent_id": "c_j1", "x": 2420, "y": 1050, "w": 60, "h": 60, "layer": 12, "net": "GND", "num": "2"},
                {"parent_id": "c_j1", "x": 2420, "y": 1150, "w": 60, "h": 60, "layer": 12, "net": "SPI_SCK", "num": "3"},
                {"parent_id": "c_j1", "x": 2420, "y": 1250, "w": 60, "h": 60, "layer": 12, "net": "SPI_MOSI", "num": "4"},
                {"parent_id": "c_sp1", "x": 1120, "y": 160, "w": 50, "h": 50, "layer": 12, "net": "SPK_P", "num": "1"},
                {"parent_id": "c_sp1", "x": 1200, "y": 160, "w": 50, "h": 50, "layer": 12, "net": "SPK_N", "num": "2"},
                {"parent_id": "c_usb1", "x": 600, "y": 180, "w": 30, "h": 50, "layer": 1, "net": "VBUS", "num": "A4"},
                {"parent_id": "c_sw1", "x": 240, "y": 1460, "w": 40, "h": 40, "layer": 1, "net": "ESP_EN", "num": "1"},
                {"parent_id": "c_sw2", "x": 240, "y": 1110, "w": 40, "h": 40, "layer": 1, "net": "ESP_BOOT", "num": "1"},
                {"parent_id": "c_tf1", "x": 1750, "y": 240, "w": 30, "h": 50, "layer": 1, "net": "SD_CS", "num": "2"},
            ],
            "vias": [],
            "mounting_holes": [],
            "silk_lines": [],
            "static_texts": [],
            "designators": [
                {"id": "d1", "parent_id": "c_j1", "text": "J1", "layer": 3},
                {"id": "d2", "parent_id": "c_sp1", "text": "SP1", "layer": 3},
                {"id": "d3", "parent_id": "c_usb1", "text": "USB1", "layer": 3},
                {"id": "d4", "parent_id": "c_sw1", "text": "SW1", "layer": 3},
                {"id": "d5", "parent_id": "c_sw2", "text": "SW2", "layer": 3},
                {"id": "d6", "parent_id": "c_tf1", "text": "TF1", "layer": 3},
            ],
        }
        plan = plan_silkscreen(scene)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["pad_overlaps"], 0)
        self.assertEqual(plan["text_overlaps"], 0)
        texts = set(plan["annotation_texts"])
        for expected in ("3V3", "GND", "SCK", "MOSI", "+", "-", "USB-C 5V", "RST", "BOOT", "TF CARD", "SPK", "ESP32-S3-Hub v1.0"):
            self.assertIn(expected, texts, f"Missing expected PCB silkscreen annotation {expected!r} in {sorted(texts)}")

        # Idempotent re-run when existing auto-annotations are already in static_texts
        scene_rerun = dict(scene)
        scene_rerun["static_texts"] = [
            {"layer": a["layer"], "text": a["text"], "x": a["x"], "y": a["y"], "rot": a["rot"], "font_size": a["font_size"]}
            for a in plan["annotations"]
        ]
        plan2 = plan_silkscreen(scene_rerun)
        self.assertTrue(plan2["ok"], plan2)
        self.assertEqual(set(plan2["annotation_texts"]), texts)

        # Generated apply JS MUST define safeGetAll (regression fix!) and emit pcb_PrimitiveString.create
        js = build_apply_silk_js(plan["placements"], plan["annotations"])
        self.assertIn("const safeGetAll =", js)
        self.assertIn("pcb_PrimitiveString.create", js)
        self.assertIn("replaceSet", js)
        # JLCEDA Pro auto-mirrors Layer 4 BottomSilkScreen; NEVER pass lay === 4 as mirror flag!
        self.assertNotIn("lay === 4", js)
        from pcb_silkscreen import DUMP_SILK_SCENE_JS, _infer_interface_callout
        self.assertIn("getState_Pads", DUMP_SILK_SCENE_JS)
        self.assertIn("pcb_PrimitivePolyline", DUMP_SILK_SCENE_JS)
        # Ordinary ICs / passives must NEVER get stray interface callouts
        self.assertIsNone(_infer_interface_callout("U1", ["TOUCH1", "SPK_P"], {}))
        self.assertIsNone(_infer_interface_callout("C_FPC1", ["LCD_DC"], {}))

    def test_pcb_perimeter_and_quadrant_decongestion_balance(self) -> None:
        from pcb_placer import auto_place_pcb

        # Reproduce the real overloaded-right-edge + empty-left-half scenario (6 connectors on right, 1 on left,
        # U1 shoved to top-right, and 14 interior parts crammed on the right half!)
        bp = {
            "width_mm": 75.0,
            "height_mm": 100.0,
            "layers": 4,
            "antenna_keepout_y": 3517.0,  # ~89.3 mm
            "components": {
                "U1": {"x_mm": 58.0, "y_mm": 89.0, "rot": 0, "edge": "top", "role": "mcu_core"},
                "USB1": {"x_mm": 15.0, "y_mm": 4.2, "rot": 0, "edge": "bottom", "role": "edge_conn"},
                "J_TOUCH": {"x_mm": 2.3, "y_mm": 12.0, "rot": 270, "edge": "left", "role": "edge_conn"},
                "J1": {"x_mm": 72.5, "y_mm": 70.0, "rot": 90, "edge": "right", "role": "edge_conn"},
                "J_FPC": {"x_mm": 71.0, "y_mm": 93.0, "rot": 90, "edge": "right", "role": "edge_conn"},
                "BT1": {"x_mm": 69.0, "y_mm": 52.0, "rot": 90, "edge": "right", "role": "edge_conn"},
                "SW1": {"x_mm": 71.0, "y_mm": 26.0, "rot": 90, "edge": "right", "role": "edge_sw"},
                "SW2": {"x_mm": 71.0, "y_mm": 38.0, "rot": 90, "edge": "right", "role": "edge_sw"},
                "J_I2C": {"x_mm": 72.5, "y_mm": 13.0, "rot": 90, "edge": "right", "role": "edge_conn"},
                # 3 interior IC clusters all jammed on the right half
                "U2": {"x_mm": 56.0, "y_mm": 54.0, "rot": 0, "group": "CHARGE", "role": "ic"},
                "C1": {"x_mm": 54.0, "y_mm": 52.0, "rot": 0, "group": "CHARGE", "near": "U2"},
                "C2": {"x_mm": 58.0, "y_mm": 52.0, "rot": 0, "group": "CHARGE", "near": "U2"},
                "R1": {"x_mm": 56.0, "y_mm": 50.0, "rot": 0, "group": "CHARGE", "near": "U2"},
                "U3": {"x_mm": 50.0, "y_mm": 64.0, "rot": 0, "group": "PWR_3V3", "role": "ic"},
                "C3": {"x_mm": 48.0, "y_mm": 62.0, "rot": 0, "group": "PWR_3V3", "near": "U3"},
                "C4": {"x_mm": 52.0, "y_mm": 62.0, "rot": 0, "group": "PWR_3V3", "near": "U3"},
                "L1": {"x_mm": 50.0, "y_mm": 60.0, "rot": 0, "group": "PWR_3V3", "near": "U3"},
                "R2": {"x_mm": 47.0, "y_mm": 64.0, "rot": 0, "group": "PWR_3V3", "near": "U3"},
                "U4": {"x_mm": 60.0, "y_mm": 34.0, "rot": 0, "group": "SENSOR", "role": "ic"},
                "C5": {"x_mm": 58.0, "y_mm": 32.0, "rot": 0, "group": "SENSOR", "near": "U4"},
                "R3": {"x_mm": 62.0, "y_mm": 32.0, "rot": 0, "group": "SENSOR", "near": "U4"},
                "R4": {"x_mm": 60.0, "y_mm": 30.0, "rot": 0, "group": "SENSOR", "near": "U4"},
            },
        }
        out, summary = auto_place_pcb(bp, pads_data=None)
        comps = out["components"]
        # 1) U1 must be recentered on top edge (x ~ 37.5 mm)
        self.assertAlmostEqual(comps["U1"]["x_mm"], 37.5, delta=1.5)
        # 2) Right-edge overload (6 parts) must rebalance around perimeter (<= 4 on any single side!)
        edge_counts = {"left": 0, "right": 0, "bottom": 0, "top": 0}
        for r, c in comps.items():
            if c.get("edge") in edge_counts:
                edge_counts[c["edge"]] += 1
        self.assertLessEqual(edge_counts["right"], 4, edge_counts)
        self.assertGreaterEqual(edge_counts["left"] + edge_counts["bottom"], 4, edge_counts)
        self.assertTrue(summary["perimeter_rebalanced"])
        # 3) Side connectors must stay strictly below antenna keepout (~89.3 mm)
        for r, c in comps.items():
            if c.get("edge") in ("left", "right"):
                self.assertLess(c["y_mm"], 88.0, f"{r} invaded top antenna keepout: {c}")
        # 4) Empty left half must receive cohesive IC cluster(s) so interior left/right stays balanced with 0 overlaps!
        self.assertTrue(summary["quadrant_spread"])
        int_left = sum(1 for r, c in comps.items() if not c.get("edge") and c["x_mm"] < 37.5)
        int_right = sum(1 for r, c in comps.items() if not c.get("edge") and c["x_mm"] >= 37.5)
        self.assertGreaterEqual(int_left, 4, f"Left interior still empty: L={int_left}, R={int_right}")
        self.assertEqual(summary["after_overlaps"], 0)

        # 5) Perpendicular corner edge connectors (e.g. PH2.0 BT1 on left edge vs SP1 on bottom edge)
        #    MUST slide along their own edges and NEVER push real copper mounting pads past the board outline!
        corner_bp = {
            "width_mm": 60.0,
            "height_mm": 70.0,
            "layers": 4,
            "components": {
                "BT1": {"x": 155.5, "y": 466.5, "rot": 270, "edge": "left", "role": "edge_conn"},
                "SP1": {"x": 520.0, "y": 210.0, "rot": 0, "edge": "bottom", "role": "edge_conn"},
            },
        }
        corner_pads = {
            "board_w": 2362.2,
            "board_h": 2755.9,
            "components": [
                {"des": "BT1", "x": 155.5, "y": 466.5, "rot": 270, "pad_bbox_mil": [-26.7, 305.1, 345.5, 627.9]},
                {"des": "SP1", "x": 520.0, "y": 210.0, "rot": 0, "pad_bbox_mil": [350.0, 20.0, 690.0, 390.0]},
            ],
            "pads": [],
        }
        out_c, sum_c = auto_place_pcb(corner_bp, pads_data=corner_pads)
        bt1_x_mm = out_c["components"]["BT1"]["x"] / 39.3700787
        # Real pad left overhang from origin is 182.2 mil = 4.63 mm; left pad edge MUST stay >= 0.45 mm inside outline!
        self.assertGreaterEqual(bt1_x_mm - 4.63, 0.45, out_c["components"]["BT1"])
        self.assertEqual(sum_c["after_overlaps"], 0)

    def test_polish_silkscreen_guard_sch_cross_label_extents_and_real_via_chamfer(self) -> None:
        import pcb_silkscreen
        import sch_placer
        import pcb_router

        # 1) AI-hallucinated custom silkscreen label ('SPK' on an LCD SPI header) MUST be overridden by real netlist!
        self.assertEqual(
            pcb_silkscreen._infer_interface_callout(
                "J22",
                ["GND", "+3V3", "SPI_SCK", "SPI_MOSI", "LCD_RST", "LCD_DC", "LCD_CS", "LCD_BL_K"],
                {"J22": "SPK"},
            ),
            "LCD",
        )
        # Non-contradicting custom label (e.g. 'DISP 2.0' on LCD header) is preserved
        self.assertEqual(
            pcb_silkscreen._infer_interface_callout(
                "J22", ["GND", "+3V3", "LCD_DC", "LCD_CS"], {"J22": "DISP 2.0"}
            ),
            "DISP 2.0",
        )

        # 2) 2-pin passives carrying long cross_labels (e.g. BUCK3V3_LX) reserve expanded left/right extent
        bp = {
            "components": [{"ref": "L1", "x": 200, "y": 500}],
            "cross_labels": [{"net": "BUCK3V3_LX", "pins": [["L1", "1"]]}],
        }
        pins_d = {
            "components": [
                {"ref": "L1", "x": 200, "y": 500, "pins": [
                    {"num": "1", "x": 180, "y": 500, "rot": 180},
                    {"num": "2", "x": 220, "y": 500, "rot": 0},
                ]}
            ]
        }
        ext = sch_placer._build_symbol_extents(bp, pins_d)
        self.assertGreaterEqual(ext["L1"][0], 70.0, ext)
        self.assertLessEqual(ext["L1"][2], 42.0, ext)

        # 3) _chamfer_right_angles uses real 20mil via radius (10mil, not hardcoded 12mil) so nearby clear vias allow chamfering
        tracks = [
            {"net": "I2S_DOUT", "layer": 2, "x1": 1510.0, "y1": 1300.0, "x2": 1510.0, "y2": 1320.0, "width": 5.8},
            {"net": "I2S_DOUT", "layer": 2, "x1": 1510.0, "y1": 1320.0, "x2": 1488.0, "y2": 1320.0, "width": 5.8},
        ]
        vias = [{"net": "GND", "x": 1500.0, "y": 1340.0, "hole": 12.0, "diameter": 20.0}]
        new_tracks, chamfer_cnt = pcb_router._chamfer_right_angles(tracks, vias, [])
        self.assertEqual(chamfer_cnt, 1, new_tracks)


if __name__ == "__main__":
    unittest.main()
