import contextlib
import io
import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import fast_pipeline as fp
from scripts import netlist_to_board as boards


AUDIT_OK = json.dumps({"summary": {"electricalErcPassed": True, "electricalErcCount": 0,
                                     "drcPassed": True, "drcCount": 0}})


class PerformanceTests(unittest.TestCase):
    def test_resume_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            hw = project / "hardware"
            hw.mkdir()
            pads = hw / "pcb_pads.json"
            pads.write_text("a")
            plan = hw / "route_plan.json"
            def run(cmd, **kwargs):
                if "pcb_router.py" in cmd[1]:
                    plan.write_text("ok")
                return subprocess.CompletedProcess(cmd, 0, AUDIT_OK)
            def build():
                report = fp.run_pipeline(project, session="test", mode="turbo", resume=True)
                self.assertGreaterEqual(report["elapsed_s"], 0)
                self.assertEqual(report["results"][-1]["id"], "audit_pcb")
                return any(step.get("reused") for step in report["results"])
            with patch.object(fp.subprocess, "run", side_effect=run):
                self.assertFalse(build())
                self.assertTrue(build())
                pads.write_text("b")
                self.assertFalse(build())
                plan.write_text("modified")
                self.assertFalse(build())
            with patch.object(fp.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
                failure = fp.run_pipeline(project, session="test", mode="turbo")
                self.assertEqual(failure["failed_step"], "sch_place")
                self.assertGreaterEqual(failure["elapsed_s"], failure["results"][0]["elapsed_s"])

    def test_template(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            dest = Path(tmp) / "board"
            src = Path(__file__).resolve().parents[1] / "templates/boards/555-breath.json"
            args = ["from-template", "--project", str(dest), "--circuit", str(src), "--name", "new-board"]
            self.assertEqual(boards.main(args), 0)
            self.assertTrue((dest / "hardware/pcb_blueprint.json").exists())
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                boards.main(args)

    def test_project_switch_backoff(self):
        from scripts import eda_bridge as bridge
        def reply(uuid):
            return {"ok": True, "parsed": {"value": {"ready": True, "projectUuid": uuid}}}
        with patch.object(bridge, "invoke_js_body", side_effect=[
            reply("new"), {"ok": True}, reply("old"), reply("new")
        ]) as invoke, patch.object(bridge.time, "sleep") as sleep:
            result = bridge.create_and_open_project("session", "demo")
            self.assertEqual(result["init_attempts"], 2)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], [0.25, 0.75])
            js = invoke.call_args.args[1]
            self.assertIn('expectedUuid = "new"', js)
            self.assertLess(js.index("info.uuid !== expectedUuid"), js.index("createSchematic"))

    def test_gate_before_creation_and_audit_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            def run(cmd, **kwargs):
                return subprocess.CompletedProcess(cmd, int("audit-live" in cmd))
            with patch.object(fp.subprocess, "run", side_effect=run) as calls:
                result = fp.run_pipeline(project, session="s", project_name="demo")
                self.assertIn("pre-eda", calls.call_args_list[0].args[0])
                self.assertEqual(result["failed_step"], "audit_sch")
                self.assertEqual(result["retry_audit_argv"], calls.call_args.args[0])

    def test_schematic_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            hw = project / "hardware"
            hw.mkdir()
            for name in fp.OFFLINE_FILES["sch_autofix"][1:]:
                (hw / name).write_text("original")
            with patch.object(fp.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, AUDIT_OK)):
                def fit():
                    report = fp.run_pipeline(project, session="s", mode="turbo", resume=True)
                    return next(r for r in report["results"] if r["id"] == "sch_autofix")
                self.assertFalse(fit().get("reused"))
                self.assertTrue(fit()["reused"])
                (hw / "pins.json").write_text("changed")
                self.assertFalse(fit().get("reused"))

    def test_installed_templates(self):
        from scripts.install_skill import install_to_target
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "installed"
            install_to_target(Path(__file__).resolve().parents[1], dst, "codex")
            cmd = [sys.executable, "-X", "utf8", str(dst / "scripts/netlist_to_board.py")]
            result = subprocess.run(cmd + ["templates", "--check"], cwd=tmp, capture_output=True,
                                    encoding="utf-8", check=True)
            rows = json.loads(result.stdout)["boards"]
            self.assertEqual({r["id"] for r in rows}, set(boards.BOARD_TITLES))
            for row in rows:
                self.assertFalse(row["errors"])
                dest = Path(tmp) / row["id"]
                subprocess.run(cmd + ["from-template", "--template", row["id"], "--name", "offline",
                                      "--project", str(dest)], cwd=tmp, capture_output=True, check=True)
                circuit = json.loads((dest / "hardware/circuit.json").read_text(encoding="utf-8"))
                self.assertEqual(circuit["project_name"], "offline")

    def test_template_search(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(boards.main(["templates", "--filter", "esp32s3 RS485"]), 0)
        self.assertEqual([r["id"] for r in json.loads(out.getvalue())["boards"]], ["s3-gateway"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            boards.main(["from-template", "--template", "../x", "--project", "x", "--name", "x"])

    def test_timeout_retry_and_failed_drc(self):
        def run(cmd, **kwargs):
            if "audit-live" in cmd:
                return next(responses)
            return subprocess.CompletedProcess(cmd, 0)
        responses = iter([subprocess.CompletedProcess([], 1, '{"error":"CLI_TIMEOUT"}'),
                          subprocess.CompletedProcess([], 0, AUDIT_OK),
                          subprocess.CompletedProcess([], 0, '{"summary":{"drcPassed":false,"drcCount":2}}')])
        with tempfile.TemporaryDirectory() as tmp, patch.object(fp.subprocess, "run", side_effect=run):
            result = fp.run_pipeline(Path(tmp), session="s", mode="turbo")
            self.assertEqual(result["failed_step"], "audit_pcb")
            self.assertEqual(result["results"][-1]["error_count"], 2)
            self.assertEqual(next(r for r in result["results"] if r["id"] == "audit_sch")["attempts"], 2)

    def test_failed_route_not_applied(self):
        from scripts import forge_run
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            hw = project / "hardware"
            hw.mkdir()
            (hw / "pcb_pads.json").write_text("{}")
            hints = {"blocker_components": ["U1"], "recommended_action": "move_parts_locally",
                     "next_fix_cmd": "example", "fix_note": "blocked"}
            def run(name, cmd, **kwargs):
                self.assertNotEqual(name, "pcb_apply_route")
                if name == "pcb_route":
                    (hw / "route_plan.json").write_text('{"passed":false}')
                return {"ok": name != "pcb_route", "elapsed_s": 0, "parsed": {"passed": False, **hints}}
            with patch.object(forge_run, "_run_step", side_effect=run):
                result = forge_run.run_pcb_stage(project, "s", 2)
                self.assertEqual(result["failed_step"], "pcb_route")
                for key, value in hints.items():
                    self.assertEqual(result[key], value)
                    self.assertEqual(result["detail"]["parsed"][key], value)

    def test_repair_keeps_stackup(self):
        from scripts import pcb_router
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            src, dst = Path(tmp) / "in.json", Path(tmp) / "out.json"
            src.write_text('{"pads":[],"layers":4}')
            failed = dict(passed=False, grid_mil=12, failed_connections=["A:J1.1"])
            fixed = dict(passed=True, grid_mil=10, failed_connections=[])
            with patch.object(pcb_router, "route_pcb_from_pads", side_effect=[failed, fixed]) as route:
                self.assertEqual(pcb_router.main(["--input", str(src), "--out", str(dst), "--repair"]), 0)
                self.assertEqual(route.call_args.kwargs["layers"], 4)
                self.assertEqual(route.call_args.kwargs["max_retries"], 1)
                self.assertTrue(json.loads(dst.read_text())["passed"])
