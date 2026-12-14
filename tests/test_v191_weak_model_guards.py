#!/usr/bin/env python3
"""Regression tests for ESP32-Forge v1.9.1 + v2.0 Weak-Model & P0 Reliability Guards:
1. board_composer.py strict schema/typo detection, safe type coercion & actionable errors (all 7 malformed cases)
2. forge_run.py strict ERC failure state gating (never tells weak models to run PCB when ERC failed!)
3. forge_run.py --resume full upstream dependency invalidation (editing pcb_blueprint.json or circuit.json invalidates cache!)
4. forge_run.py --stage reroute / --keep-placement skips pcb_placer auto so manual tweaks are preserved + DSH banner fix
5. forge_run.py --brief compact output mode + full report file saving
6. scripts/forge.py unified CLI + .forge/state.json state machine + ERC/DRC stage blocking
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


class TestV191WeakModelGuards(unittest.TestCase):
    def test_board_composer_malformed_inputs_and_safe_coercion(self) -> None:
        from board_composer import compose_circuit_from_intent

        # 1) Typo top-level key ("moduels") MUST fail with exact spelling suggestion (NEVER silently drop!)
        with self.assertRaises(ValueError) as ctx:
            compose_circuit_from_intent({"project_name": "Bad", "mcu": "esp32s3", "moduels": ["button"]})
        self.assertIn("modules", str(ctx.exception))

        # 2) Numeric string "layers": "4" safely coerces to int 4 (NOT silently 2!)
        c4, r4 = compose_circuit_from_intent({"project_name": "StrLayer", "mcu": "ESP32-S3", "layers": "4", "modules": "button"})
        self.assertEqual(c4["layers"], 4)
        self.assertEqual(r4["layers"], 4)
        self.assertIn("KEY1", r4["gpio_assignments"])
        self.assertTrue(any("layers" in n for n in r4["normalizations"]))
        self.assertTrue(any("modules" in n for n in r4["normalizations"]))

        # 3) Unsupported layer count (3) MUST raise explicit error (NEVER silently fall back to 2!)
        with self.assertRaises(ValueError) as ctx3:
            compose_circuit_from_intent({"project_name": "BadLayer", "layers": 3})
        self.assertIn("2, 4, 6", str(ctx3.exception))

        # 4) Invalid module multiplier "button*0" MUST raise explicit error!
        with self.assertRaises(ValueError) as ctx0:
            compose_circuit_from_intent({"project_name": "ZeroBtn", "modules": ["button*0"]})
        self.assertIn("0", str(ctx0.exception))

        # 5) Partial board dimension (width_mm without height_mm) MUST raise explicit error!
        with self.assertRaises(ValueError) as ctxw:
            compose_circuit_from_intent({"project_name": "HalfDim", "width_mm": 40})
        self.assertIn("height_mm", str(ctxw.exception))

        # 6) Unlisted IC ("sht30") MUST return actionable inspect-parts + extra_parts guidance!
        with self.assertRaises(ValueError) as ctxs:
            compose_circuit_from_intent({"project_name": "CustomIC", "modules": ["sht30"]})
        self.assertIn("inspect-parts", str(ctxs.exception))
        self.assertIn("extra_parts", str(ctxs.exception))

    def test_forge_run_sch_erc_failure_blocks_pcb_and_never_suggests_pcb(self) -> None:
        import forge_run as fr

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            hw = proj / "hardware"
            hw.mkdir(parents=True)
            cpath = hw / "circuit.json"
            cpath.write_text("{}", encoding="utf-8")
            (hw / "sch_blueprint.json").write_text("{}", encoding="utf-8")

            def fake_step(name, cmd, timeout_s=240):
                if name == "compile":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "layers": 4, "recommended_layers": 6}}
                if name == "split_pages":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"page_files": [str(hw / "sch_blueprint.json")]}}
                if name == "audit_sch":
                    return {
                        "step": name,
                        "ok": False,
                        "returncode": 1,
                        "elapsed_s": 0.2,
                        "parsed": {
                            "report": str(hw / "reports" / "live_sch_audit.json"),
                            "summary": {"ercPassed": False, "electricalErcPassed": False, "ercCount": 3, "electricalErcCount": 2},
                        },
                    }
                return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True}}

            with mock.patch.object(fr, "_run_step", side_effect=fake_step):
                res = fr.run_sch_stage(proj, cpath, "sess1")
            self.assertFalse(res["ok"])
            self.assertEqual(res["state"], "SCH_ERC_FAILED")
            self.assertFalse(res["can_continue"])
            self.assertEqual(res["blocked_stages"], ["pcb", "manufacturing"])
            self.assertIn("REPAIR_ERC", res["next_action"])
            self.assertNotIn("--stage pcb", res["next_action"])

    def test_forge_run_resume_invalidates_on_upstream_blueprint_or_circuit_edit(self) -> None:
        import forge_run as fr

        with tempfile.TemporaryDirectory() as td:
            hw = Path(td) / "hardware"
            hw.mkdir(parents=True)
            bp = hw / "pcb_blueprint.json"
            circ = hw / "circuit.json"
            pads = hw / "pcb_pads.json"
            route = hw / "route_plan.json"
            bp.write_text(json.dumps({"width_mm": 60, "height_mm": 50, "components": {"USB1": {"edge": "left"}}}), encoding="utf-8")
            circ.write_text(json.dumps({"project_name": "Demo"}), encoding="utf-8")
            pads.write_text(json.dumps({"pads": []}), encoding="utf-8")
            route.write_text(json.dumps({"passed": True}), encoding="utf-8")

            sig1 = fr._forge_route_signature(pads, route, 4, session="s1")
            # Moving USB1 in pcb_blueprint.json (without touching pads!) MUST invalidate signature!
            bp.write_text(json.dumps({"width_mm": 60, "height_mm": 50, "components": {"USB1": {"edge": "right"}}}), encoding="utf-8")
            sig2 = fr._forge_route_signature(pads, route, 4, session="s1")
            self.assertNotEqual(sig1, sig2)

            # Editing circuit.json MUST also invalidate signature!
            circ.write_text(json.dumps({"project_name": "DemoV2"}), encoding="utf-8")
            sig3 = fr._forge_route_signature(pads, route, 4, session="s1")
            self.assertNotEqual(sig2, sig3)

            # Switching EDA session MUST invalidate signature!
            sig4 = fr._forge_route_signature(pads, route, 4, session="s2")
            self.assertNotEqual(sig3, sig4)

    def test_forge_run_reroute_preserves_placement_brief_output_and_dsh_banner_fixed(self) -> None:
        import forge_run as fr
        import install_skill as isk

        # 1) DSH banner MUST instruct `--stage reroute` after move-group (never `--stage pcb` overwrite!)
        self.assertIn("--stage reroute", isk.DSH_FAST_LANE_BANNER)

        # 2) --stage reroute dry-run plan skips pcb_layout_import & pcb_placer_auto!
        plan_rr = fr.build_stage_plan("reroute", Path("."), None, "s1", 4)
        step_names = [s["step"] for s in plan_rr["steps"]]
        self.assertEqual(step_names, ["pcb_layout_refresh", "pcb_route", "pcb_apply_route", "audit_pcb"])
        self.assertNotIn("pcb_placer_auto", step_names)

        # 3) run_pcb_stage(keep_placement=True) skips pcb_layout_import & pcb_placer_auto and emits compact brief summary
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            hw = proj / "hardware"
            hw.mkdir(parents=True)
            (hw / "pcb_blueprint.json").write_text(json.dumps({"width_mm": 60, "height_mm": 50, "layers": 4, "components": {}}), encoding="utf-8")
            pads_p = hw / "pcb_pads.json"
            route_p = hw / "route_plan.json"
            called = []

            def fake_rr(name, cmd, timeout_s=240):
                called.append(name)
                if name == "pcb_layout_refresh":
                    pads_p.write_text(json.dumps({"pads": []}), encoding="utf-8")
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "body_overlaps": []}}
                if name == "pcb_route":
                    route_p.write_text(json.dumps({"passed": True, "failed_connections": []}), encoding="utf-8")
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.2, "parsed": {"passed": True, "failed_connections": []}}
                if name == "pcb_apply_route":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.2, "parsed": {"ok": True, "bitmap_silkscreen": {"ok": True, "applied": 12, "annotations_created": 8, "annotation_texts": ["USB-C 5V"]}}}
                if name == "audit_pcb":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.2, "parsed": {"preview_2d": "hardware/reports/pcb_2d_preview.png", "summary": {"drcPassed": True, "drcCount": 0}}}
                raise AssertionError(f"Unexpected step {name}")

            with mock.patch.object(fr, "_run_step", side_effect=fake_rr):
                res = fr.run_pcb_stage(proj, "s1", layers=4, keep_placement=True)
            self.assertTrue(res["ok"], res)
            self.assertEqual(called, ["pcb_layout_refresh", "pcb_route", "pcb_apply_route", "audit_pcb"])
            brief = fr.summarize_brief(res, hw / "reports" / "last_forge_run.json")
            self.assertEqual(brief["state"], "PCB_VERIFIED")
            self.assertEqual(brief["drc"], 0)
            self.assertEqual(brief["silk_annotations"], 8)
            self.assertLess(len(json.dumps(brief)), 600)

    def test_unified_forge_cli_state_machine_and_stage_gating(self) -> None:
        import forge as fg

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            # Initial status points to `forge.py new`
            st0 = fg.build_status_summary(proj)
            self.assertEqual(st0["state"], "NEW")
            self.assertIn("forge.py new", st0["next_cmd"])

            # Simulate SCH_ERC_FAILED in .forge/state.json -> `forge.py run --stage pcb` MUST be blocked!
            fg.save_state(proj, {"project_name": "Demo", "session_id": "s1", "state": "SCH_ERC_FAILED", "can_continue": False, "blocked_stages": ["pcb", "manufacturing"]})
            rc_blocked_pcb = fg.main(["run", "--project", str(proj), "--stage", "pcb"])
            self.assertEqual(rc_blocked_pcb, 1)

            # `forge.py export` MUST be blocked until state == PCB_VERIFIED!
            rc_blocked_exp = fg.main(["export", "--project", str(proj)])
            self.assertEqual(rc_blocked_exp, 1)

            # When PCB_VERIFIED -> status next_cmd points directly to `forge.py export`
            fg.save_state(proj, {"project_name": "Demo", "session_id": "s1", "state": "PCB_VERIFIED", "layers": 6, "erc": 0, "drc": 0, "can_continue": True, "blocked_stages": []})
            st_ok = fg.build_status_summary(proj)
            self.assertEqual(st_ok["state"], "PCB_VERIFIED")
            self.assertIn("forge.py export", st_ok["next_cmd"])

    def test_reroute_auto_resyncs_netlist_on_stale_sch_or_netlist_error_and_troubleshoot_maps_it(self) -> None:
        import os
        import forge_run as fr
        import troubleshoot_tree as tt

        # 1) troubleshoot_tree MUST map "NETLIST ERROR" to PCB-DRC-06 (never UNMAPPED)
        diag = tt.diagnose_audit_report({"kind": "pcb", "drcDetails": [{"name": "Netlist Error", "count": 1}]})
        self.assertEqual(diag["diagnoses"][0]["node_id"], "PCB-DRC-06")
        self.assertIn("--stage reroute", diag["diagnoses"][0]["fix_cmd"])

        # 2) run_pcb_stage(keep_placement=True):
        #    (a) When pcb_pads.json is newer than sch_blueprint.json and no Netlist Error -> keeps --skip-import
        #    (b) When sch_blueprint.json is newer than pcb_pads.json -> omits --skip-import & sets netlist_resynced=True
        #    (c) When live_pcb_audit.json has Netlist Error (even with --resume!) -> omits --skip-import & sets netlist_resynced=True
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            hw = proj / "hardware"
            rep = hw / "reports"
            rep.mkdir(parents=True)
            sch_p = hw / "sch_blueprint.json"
            bp_p = hw / "pcb_blueprint.json"
            pads_p = hw / "pcb_pads.json"
            route_p = hw / "route_plan.json"
            sch_p.write_text("{}", encoding="utf-8")
            bp_p.write_text(json.dumps({"width_mm": 60, "height_mm": 50, "layers": 6, "components": {}}), encoding="utf-8")
            pads_p.write_text(json.dumps({"pads": []}), encoding="utf-8")
            route_p.write_text(json.dumps({"passed": True, "failed_connections": []}), encoding="utf-8")
            os.utime(sch_p, (1000.0, 1000.0))
            os.utime(pads_p, (2000.0, 2000.0))

            seen_cmds = []

            def fake_step(name, cmd, timeout_s=240):
                seen_cmds.append((name, list(cmd)))
                if name == "pcb_layout_refresh":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "body_overlaps": []}}
                if name == "pcb_route":
                    route_p.write_text(json.dumps({"passed": True, "failed_connections": []}), encoding="utf-8")
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"passed": True, "failed_connections": []}}
                if name == "pcb_apply_route":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "bitmap_silkscreen": {"ok": True, "applied": 10, "annotations_created": 5}}}
                if name == "audit_pcb":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"summary": {"drcPassed": True, "drcCount": 0}}}
                raise AssertionError(f"Unexpected step {name}")

            # Case (a): fresh pads, clean audit -> fast --skip-import
            with mock.patch.object(fr, "_run_step", side_effect=fake_step):
                res_a = fr.run_pcb_stage(proj, "s1", layers=6, keep_placement=True)
            self.assertTrue(res_a["ok"])
            self.assertFalse(res_a["netlist_resynced"])
            self.assertIn("--skip-import", seen_cmds[0][1])

            # Case (b): sch_blueprint.json newer than pcb_pads.json -> auto drop --skip-import, still skip pcb_placer_auto!
            seen_cmds.clear()
            os.utime(sch_p, (3000.0, 3000.0))
            with mock.patch.object(fr, "_run_step", side_effect=fake_step):
                res_b = fr.run_pcb_stage(proj, "s1", layers=6, keep_placement=True)
            self.assertTrue(res_b["ok"])
            self.assertTrue(res_b["netlist_resynced"])
            self.assertEqual([n for n, _ in seen_cmds], ["pcb_layout_refresh", "pcb_route", "pcb_apply_route", "audit_pcb"])
            self.assertNotIn("--skip-import", seen_cmds[0][1])

            # Case (c): live_pcb_audit.json reports Netlist Error -> auto drop --skip-import even under --resume!
            seen_cmds.clear()
            os.utime(sch_p, (1000.0, 1000.0))
            os.utime(pads_p, (2000.0, 2000.0))
            (hw / ".forge_pcb_route.sha256").write_text(fr._forge_route_signature(pads_p, route_p, 6, session="s1"), encoding="ascii")
            (rep / "live_pcb_audit.json").write_text(json.dumps({"kind": "pcb", "drcPassed": False, "drcCount": 1, "drcDetails": [{"name": "Netlist Error", "count": 1}]}), encoding="utf-8")
            with mock.patch.object(fr, "_run_step", side_effect=fake_step):
                res_c = fr.run_pcb_stage(proj, "s1", layers=6, keep_placement=True, resume=True)
            self.assertTrue(res_c["ok"])
            self.assertTrue(res_c["netlist_resynced"])
            self.assertEqual(seen_cmds[0][0], "pcb_layout_refresh")
            self.assertNotIn("--skip-import", seen_cmds[0][1])

    def test_schematic_page_name_slash_sanitization_prevents_jlceda_netlist_error(self) -> None:
        import pcb_builder as pb
        import sch_builder as sb

        # 1) sch_builder.build_place_js strips `/` and `\` from page_name so JLCEDA Pro never mangles PCB Unique IDs!
        js_sch = sb.build_place_js({"components": [], "page_name": "P3_惯性/气压/湿度传感"}, page_index=3)
        self.assertIn("P3_惯性_气压_湿度传感", js_sch)
        self.assertNotIn("P3_惯性/气压/湿度传感", js_sch)

        # 2) pcb_builder.build_layout_js (skip_import=False) auto-sanitizes existing `/` schematic page names before importChanges()!
        js_pcb = pb.build_layout_js({"width_mm": 60, "height_mm": 50, "layers": 6, "components": {}}, skip_import=False)
        self.assertIn("modifySchematicPageName", js_pcb)
        self.assertIn("importChanges", js_pcb)

    def test_surgical_patch_waypoints_and_smart_auto_heal_neighbors(self) -> None:
        import forge_run as fr
        import pcb_router as pr

        # 1) parse_waypoints_spec parses compact CLI syntax & JSON syntax cleanly
        wps = pr.parse_waypoints_spec("SPI_SCK:1320,2240,L2->1720,620,L16;AMP_CTRL:1200,2180")
        self.assertEqual(wps["SPI_SCK"], [(1320.0, 2240.0, pr.BOT), (1720.0, 620.0, pr.IN2)])
        self.assertEqual(wps["AMP_CTRL"], [(1200.0, 2180.0, None)])

        # 2) surgical_patch_route_plan locks untouched nets verbatim and routes failed net through AI waypoint!
        pads = [
            {"des": "R1", "num": "1", "net": "NET_LOCK", "x": 200.0, "y": 200.0, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "R2", "num": "1", "net": "NET_LOCK", "x": 800.0, "y": 200.0, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "R3", "num": "1", "net": "NET_FIX", "x": 200.0, "y": 500.0, "layer": 1, "size": ["RECT", 30, 30]},
            {"des": "R4", "num": "1", "net": "NET_FIX", "x": 800.0, "y": 500.0, "layer": 1, "size": ["RECT", 30, 30]},
        ]
        # Simulate a base_plan where NET_LOCK is already routed and NET_FIX failed
        base_plan = {
            "passed": False,
            "layers": 2,
            "grid_mil": 20.0,
            "power_width_mil": 20.0,
            "failed_connections": ["NET_FIX: R4.1"],
            "tracks": [{"net": "NET_LOCK", "layer": 1, "x1": 200.0, "y1": 200.0, "x2": 800.0, "y2": 200.0, "width": 8.0}],
            "vias": [],
        }
        patched = pr.surgical_patch_route_plan(
            pads,
            base_plan,
            board_w=1000.0,
            board_h=900.0,
            antenna_keepout_y=850.0,
            prioritize_nets=["NET_FIX"],
            net_waypoints={"NET_FIX": [(640.0, 680.0, pr.BOT), (360.0, 680.0, pr.BOT)]},
        )
        self.assertTrue(patched["passed"], patched)
        self.assertEqual(patched["surgical_patch"]["failed_after"], 0)
        # Untouched NET_LOCK track MUST remain intact verbatim!
        lock_tracks = [t for t in patched["tracks"] if t["net"] == "NET_LOCK"]
        self.assertEqual(len(lock_tracks), 1)
        self.assertEqual((lock_tracks[0]["x1"], lock_tracks[0]["y1"], lock_tracks[0]["x2"], lock_tracks[0]["y2"]), (200.0, 200.0, 800.0, 200.0))
        # NET_FIX MUST have routed through Bottom layer (layer=2) near the AI waypoint (y ~ 680)!
        fix_bot = [t for t in patched["tracks"] if t["net"] == "NET_FIX" and t["layer"] == 2]
        self.assertTrue(len(fix_bot) >= 1, patched["tracks"])

        # 3) _nearest_movable_neighbors skips immovable U1/FPC/USB and picks closest movable small parts!
        with tempfile.TemporaryDirectory() as td:
            pp = Path(td) / "pcb_pads.json"
            pp.write_text(json.dumps({"pads": [
                {"des": "U1", "num": "20", "x": 1200.0, "y": 2400.0},
                {"des": "USB1", "num": "1", "x": 1210.0, "y": 2380.0},
                {"des": "C5", "num": "1", "x": 1220.0, "y": 2300.0},
                {"des": "U11", "num": "1", "x": 1250.0, "y": 2150.0},
                {"des": "R99", "num": "1", "x": 300.0, "y": 300.0},
            ]}), encoding="utf-8")
            nbrs = fr._nearest_movable_neighbors(pp, ["SPI_SCK: U1.20"], ("USB", "J", "ETH", "RJ", "TF", "SD", "SW", "BT", "SP"))
            self.assertEqual(nbrs, ["C5", "U11"])

    def test_sch_placer_tall_module_headroom_and_zone_overflow_auto_heal(self) -> None:
        import forge_run as fr
        import sch_placer as sp

        # 1) Tall >=24-pin RF module (ESP32-S3-WROOM-1) MUST reserve >= 95 mil top headroom above highest pin!
        pins_u1 = [{"num": str(i), "x": 1000.0 + (i % 2) * 100.0, "y": 900.0 + (i // 2) * 10.0} for i in range(1, 42)]
        bp = {"sheet_size": "A3", "components": [{"ref": "U1", "x": 1050.0, "y": 1000.0}]}
        ext = sp._build_symbol_extents(bp, {"components": [{"ref": "U1", "x": 1050.0, "y": 1000.0, "pins": pins_u1}]})
        # Highest pin dy = +100.0 -> top extent MUST be >= 195.0 (100 + 95)
        self.assertGreaterEqual(ext["U1"][3], 195.0)
        sp._clamp_to_sheet(bp["components"][0], ext["U1"], "A3")
        # Clamped U1 y + top_extent MUST stay <= 1080 (well below A3 1140 top frame!)
        self.assertLessEqual(bp["components"][0]["y"] + ext["U1"][3], 1085.0)

        # 2) forge_run.run_sch_stage auto-heals zone_overflows carrying suggested_move_group!
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / "hardware").mkdir(parents=True)
            seen = []
            (proj / "hardware" / "pages").mkdir()
            (proj / "hardware/p1.json").write_text('{"components":[{"ref":"U1","x":100,"y":500}]}')
            (proj / "hardware/pages/pins_1.json").write_text('{"pageUuid":"page1"}')

            def fake_sch(name, cmd, timeout_s=240):
                seen.append(name)
                if name == "p1_overflow_heal_move":
                    # Use the real CLI parser and offline blueprint update.
                    return real_step(name, cmd, timeout_s)
                if name.endswith("reposition"):
                    Path(cmd[cmd.index("--pins-out")+1]).write_text('{"pageUuid":"page1"}')
                    return {"ok": True, "parsed": {"pageUuid": "page1"}, "elapsed_s": 0.1}
                if name == "split_pages":
                    return {"ok": True, "parsed": {"page_files": [str(proj / "hardware" / "p1.json")]}, "elapsed_s": 0.1}
                if name == "p1_draw_zones":
                    return {"ok": True, "parsed": {"zone_overflows": [{"ref": "U1", "suggested_move_group": {"dx": 0, "dy": -50}}]}, "elapsed_s": 0.1}
                if name == "p1_overflow_heal_zones":
                    return {"ok": True, "parsed": {"zone_overflows": []}, "elapsed_s": 0.1}
                if name == "audit_sch":
                    png = proj / "hardware" / "p1.png"
                    png.write_bytes(b"\x89PNG\r\n\x1a\n1")
                    return {"ok": True, "parsed": {"preview": str(png), "summary": {"activePageIndex": 1, "electricalErcPassed": True, "electricalErcCount": 0, "overlaps": {"overlaps": [], "pageUuid": "page1"}}}, "elapsed_s": 0.1}
                return {"ok": True, "parsed": {"ok": True}, "elapsed_s": 0.1}

            real_step = fr._run_step
            with mock.patch.object(fr, "_run_step", side_effect=fake_sch):
                res = fr.run_sch_stage(proj, proj / "hardware" / "circuit.json", "s1")
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["state"], "SCH_VERIFIED")
            self.assertIn("p1_overflow_heal_move", seen)
            self.assertIn("p1_overflow_heal_zones", seen)

    def test_troubleshoot_empty_overlaps_dict_erc_samples_max_per_page_clamp_and_10pin_fpc(self) -> None:
        import forge_run as fr
        import pcb_router as pr
        import troubleshoot_tree as tt

        # 1) Empty JLCEDA Pro overlaps dict MUST NOT produce phantom OBJECTOUTSIDESHEET: 4,
        #    and GLOBALNETSHORTED MUST carry exact failing primitives in `samples`!
        live_sch = {
            "kind": "sch",
            "ercPassed": False,
            "electricalErcPassed": False,
            "ercCount": 2,
            "electricalErcCount": 1,
            "ercDetails": [
                {"type": "warn", "rule": "ATTRMATCHCODE", "primitives": [{"name": "U2($1I2)"}]},
                {"type": "error", "rule": "GLOBALNETSHORTED", "primitives": [{"name": "+3V3,GND [$9N1]"}]},
            ],
            "overlaps": {
                "pageUuid": "dadc804d30fe69a1",
                "checkedCount": 18,
                "overlaps": [],
                "uncheckedComponents": [],
            },
        }
        diag = tt.diagnose_audit_report(live_sch)
        self.assertNotIn("OBJECTOUTSIDESHEET", diag["rule_counts"])
        self.assertEqual(diag["rule_counts"].get("GLOBALNETSHORTED"), 1)
        short_diag = next(d for d in diag["diagnoses"] if d["rule"] == "GLOBALNETSHORTED")
        self.assertIn("+3V3,GND [$9N1]", short_diag.get("samples", []))

        # Real non-empty overlap list inside overlaps dict IS still caught as count=1
        live_sch_ov = dict(live_sch, overlaps={"pageUuid": "p1", "checkedCount": 2, "overlaps": [{"a": "U1", "b": "U2"}], "uncheckedComponents": []})
        diag_ov = tt.diagnose_audit_report(live_sch_ov)
        self.assertEqual(diag_ov["rule_counts"].get("OBJECTOUTSIDESHEET"), 1)

        # 2) forge_run clamps max_per_page >= 20 AND exposes non-cosmetic `erc_sample` in full & --brief output!
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            hw = proj / "hardware"
            hw.mkdir(parents=True)
            cpath = hw / "circuit.json"
            cpath.write_text("{}", encoding="utf-8")
            (hw / "sch_blueprint.json").write_text("{}", encoding="utf-8")
            seen_split_cmd = []

            def fake_step(name, cmd, timeout_s=240):
                if name == "compile":
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "layers": 6, "recommended_layers": 6}}
                if name == "split_pages":
                    seen_split_cmd.extend(cmd)
                    return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"page_files": [str(hw / "sch_blueprint.json")]}}
                if name == "audit_sch":
                    return {
                        "step": name,
                        "ok": False,
                        "returncode": 1,
                        "elapsed_s": 0.2,
                        "parsed": {
                            "report": str(hw / "reports" / "live_sch_audit.json"),
                            "summary": {
                                "activePageIndex": 1,
                                "ercPassed": False,
                                "electricalErcPassed": False,
                                "ercCount": 2,
                                "electricalErcCount": 1,
                                "ercDetails": live_sch["ercDetails"],
                                "overlaps": live_sch["overlaps"],
                            },
                        },
                    }
                return {"step": name, "ok": True, "returncode": 0, "elapsed_s": 0.1, "parsed": {"ok": True, "zone_overflows": []}}

            with mock.patch.object(fr, "_run_step", side_effect=fake_step):
                res = fr.run_sch_stage(proj, cpath, "sess1", max_per_page=9)
            self.assertEqual(res["max_per_page"], 20)
            self.assertEqual(seen_split_cmd[seen_split_cmd.index("--max-per-page") + 1], "20")
            self.assertEqual(res["state"], "SCH_ERC_FAILED")
            self.assertEqual(len(res["erc_sample"]), 1)
            self.assertEqual(res["erc_sample"][0]["rule"], "GLOBALNETSHORTED")
            self.assertIn("+3V3,GND [$9N1]", res["erc_sample"][0]["objects"])
            brief = fr.summarize_brief(res)
            self.assertEqual(brief["erc_sample"], res["erc_sample"])

        # 3) 10-pin 0.5mm J_FPC with 7 signal pads near right board edge MUST use straight-out FPC fanout (zero edge crash!)
        pads = []
        # Horizontal 10-pin 0.5mm (19.685 mil) pitch J_FPC near right edge of 2362x1575 mil board (x=2110..2287, y=140)
        fpc_nets = ["GND", "LCD_CS", "LCD_SCK", "LCD_MOSI", "LCD_DC", "LCD_RST", "LCD_BL", "TP_INT", "GND", "GND"]
        for i, net in enumerate(fpc_nets, 1):
            pads.append({
                "des": "J_FPC",
                "num": str(i),
                "net": net,
                "x": 2110.0 + (i - 1) * 19.685,
                "y": 140.0,
                "layer": 1,
                "size": ["RECT", 11.8, 35.4],
            })
        # Destination MCU pins spread across board interior
        sig_nets = [n for n in fpc_nets if n != "GND"]
        for idx_s, net in enumerate(sig_nets):
            pads.append({
                "des": "U1",
                "num": str(idx_s + 1),
                "net": net,
                "x": 1200.0 + idx_s * 60.0,
                "y": 800.0,
                "layer": 1,
                "size": ["RECT", 32.0, 32.0],
            })
        plan = pr.route_pcb_from_pads(pads, board_w=2362.0, board_h=1575.0, layers=6, antenna_keepout_y=1450.0)
        self.assertTrue(plan["passed"], plan.get("failed_connections"))
        self.assertEqual(plan["failed_connections"], [])

    def test_sch_vertical_power_gnd_guard_auto_6l_layers_and_wroom_corridor_via_guard(self) -> None:
        import netlist_to_board as ntb
        import pcb_router as pr
        import sch_builder as sb

        # 1) sch_builder MUST NEVER short stacked/inverted vertical Power & GND pins (e.g. U2.7 GND at y=870 rot=270 & U2.8 +3V3 at y=860 rot=90)
        pins_data = {
            "components": [
                {
                    "ref": "U2",
                    "x": 920.0,
                    "y": 865.0,
                    "pins": [
                        {"num": "7", "name": "GND", "x": 930.0, "y": 870.0, "rot": 270},
                        {"num": "8", "name": "VDD", "x": 930.0, "y": 860.0, "rot": 90},
                        {"num": "1", "name": "SDA", "x": 860.0, "y": 865.0, "rot": 180},
                    ],
                }
            ]
        }
        sch_bp = {
            "sheet_size": "A3",
            "power_rails": [{"net": "+3V3", "pins": [["U2", "8"]]}],
            "gnd_pins": [["U2", "7"]],
            "direct_wires": [],
            "cross_labels": [],
        }
        wplan = sb.compile_wire_plan(sch_bp, pins_data)
        self.assertEqual(wplan["collisions"], [], wplan["collisions"])

        # 2) A WROOM plus passives tries four layers. Retain dense BGA and explicit stackups.
        dense_parts = [{"ref": "U1", "lcsc": "C2913202", "group": "mcu"}]
        for i in range(1, 61):
            dense_parts.append({"ref": f"R{i}", "part": "10k_0603", "group": "misc"})
        _, pcb_module = ntb.compile_circuit_to_blueprints({"project_name": "DenseAuto", "parts": dense_parts, "nets": {}})
        self.assertEqual(pcb_module["layers"], 4)
        dense_bga = [dict(dense_parts[0], lcsc="C123456", package="BGA-284")] + dense_parts[1:]
        _, pcb_auto6 = ntb.compile_circuit_to_blueprints({"project_name": "DenseAuto", "parts": dense_bga, "nets": {}})
        self.assertEqual(pcb_auto6["layers"], 6)
        _, pcb_exp6 = ntb.compile_circuit_to_blueprints({"project_name": "Six", "layers": 6, "parts": dense_parts, "nets": {}})
        self.assertEqual(pcb_exp6["layers"], 6)
        _, pcb_board4 = ntb.compile_circuit_to_blueprints({"project_name": "BoardCfg4", "board": {"layers": 4}, "parts": dense_parts[:10], "nets": {}})
        self.assertEqual(pcb_board4["layers"], 4)
        _, pcb_exp2 = ntb.compile_circuit_to_blueprints({"project_name": "Explicit2", "layers": 2, "parts": dense_parts, "nets": {}})
        self.assertEqual(pcb_exp2["layers"], 2)

        # 3) Large >=20-pad module bottom row (ESP32-S3-WROOM-1 style): neighbor LCD_BL MUST NOT drop a via inside U1.21's escape throat!
        wroom_pads = []
        # 12 bottom-row pins at 50 mil pitch (y=2075, rot=90 -> hw=17.7, hh=29.55), plus 12 side pins so len >= 20
        bot_nets = {17: "LCD_CS", 18: "SPI_SCK", 19: "SPI_MOSI", 21: "SPI_MISO", 24: "LCD_BL"}
        for idx_p in range(15, 27):
            wroom_pads.append({
                "des": "U1", "num": str(idx_p), "net": bot_nets.get(idx_p, ""),
                "x": 2038.0 + (idx_p - 15) * 50.0, "y": 2075.0, "rot": 90, "layer": 1, "size": ["RECT", 59.1, 35.4, 0],
            })
        for idx_s in range(1, 13):
            wroom_pads.append({
                "des": "U1", "num": str(idx_s), "net": "",
                "x": 1968.5, "y": 2125.0 + idx_s * 50.0, "rot": 0, "layer": 1, "size": ["RECT", 59.1, 35.4, 0],
            })
        # Destinations intentionally cross left/right below U1 so LCD_BL wants to head left past U1.21
        dests = [
            ("J1", "1", "LCD_BL", 1700.0, 1400.0),
            ("J1", "2", "SPI_MISO", 2400.0, 1100.0),
            ("J1", "3", "SPI_MOSI", 2250.0, 1100.0),
            ("J1", "4", "SPI_SCK", 2150.0, 1100.0),
            ("J1", "5", "LCD_CS", 2050.0, 1100.0),
        ]
        for des, num, net, x, y in dests:
            wroom_pads.append({"des": des, "num": num, "net": net, "x": x, "y": y, "rot": 0, "layer": 1, "size": ["RECT", 32.0, 32.0]})
        wplan_pcb = pr.route_pcb_from_pads(wroom_pads, board_w=2992.0, board_h=2834.0, layers=6, antenna_keepout_y=2750.0)
        self.assertTrue(wplan_pcb["passed"], wplan_pcb.get("failed_connections"))
        self.assertEqual(wplan_pcb["failed_connections"], [])

    def test_6l_free_via_layout_checker_and_single_zone_schematic_compaction(self) -> None:
        import pcb_layout_checker as plc
        import sch_placer as sp

        # 1) 6-layer JLCPCB free-coupon vias (12/18 mil) & 4.0 mil fine stems MUST pass PCB-Q06 on 6L,
        #    while STILL failing PCB-Q06 on 4L/2L boards!
        base = {
            "board_w": 2362.0,
            "board_h": 1969.0,
            "antenna_keepout_y": 1650.0,
            "components": [],
            "pads": [],
            "tracks": [{"net": "SIG1", "layer": 1, "x1": 400.0, "y1": 400.0, "x2": 600.0, "y2": 400.0, "width": 4.0}],
            "vias": [{"net": "SIG1", "x": 600.0, "y": 400.0, "hole": 12.0, "diameter": 18.0}],
        }
        rep_6l = plc.check_pcb_layout({**base, "layers": 6})
        q06_6l = [e for e in rep_6l["errors"] if e["code"] == "PCB-Q06"]
        self.assertEqual(q06_6l, [], q06_6l)

        rep_4l = plc.check_pcb_layout({**base, "layers": 4})
        q06_4l = [e for e in rep_4l["errors"] if e["code"] == "PCB-Q06"]
        self.assertGreaterEqual(len(q06_4l), 2, rep_4l["errors"])

        # 2) Single-zone overly sparse A3 schematic page MUST compact tightly with zero crowding!
        comps = []
        pins = []
        refs = []
        for idx in range(20):
            ref = f"R{idx + 1}"
            refs.append(ref)
            # Deliberately sparse 240x160 grid across A3
            x = 150.0 + (idx % 5) * 260.0
            y = 980.0 - (idx // 5) * 180.0
            comps.append({"ref": ref, "x": x, "y": y, "rot": 0})
            pins.append({"ref": ref, "x": x, "y": y, "pins": [{"num": "1", "x": x - 20.0, "y": y}, {"num": "2", "x": x + 20.0, "y": y}]})
        bp = {
            "sheet_size": "A3",
            "components": comps,
            "zones": [{"title": "Power", "x": 90.0, "y": 1080.0, "w": 1400.0, "h": 780.0, "refs": refs}],
            "wires": [],
        }
        area_before = (max(c["x"] for c in comps) - min(c["x"] for c in comps) + 120.0) * (max(c["y"] for c in comps) - min(c["y"] for c in comps) + 120.0)
        out_bp, summary = sp.auto_place_schematic(bp, {"components": pins})
        oc = out_bp["components"]
        area_after = (max(c["x"] for c in oc) - min(c["x"] for c in oc) + 120.0) * (max(c["y"] for c in oc) - min(c["y"] for c in oc) + 120.0)
        self.assertEqual(summary["after_crowded_pairs"], 0)
        self.assertLess(area_after, area_before * 0.75)


if __name__ == "__main__":
    unittest.main()
