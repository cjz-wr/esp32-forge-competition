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


if __name__ == "__main__":
    unittest.main()
