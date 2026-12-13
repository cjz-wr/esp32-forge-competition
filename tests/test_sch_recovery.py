"""Regression for the eight-sheet DSH job that repeatedly rebuilt all pages."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import forge_run as fr, sch_recovery as recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        hw = self.root / "hardware"
        self.files = hw / "pages"
        self.files.mkdir(parents=True)
        self.out = hw / "reports"
        self.out.mkdir()
        self.circuit = hw / "circuit.json"
        self.circuit.write_text("{}")
        (hw / "sch_blueprint.json").write_text("{}")
        self.checkpoint = self.out / "sch_checkpoint.json"
        self.live = {"project": "test", "pages": [str(i) for i in range(1, 9)], "netlist": "a"}
        live = patch.object(recovery, "live_pages", return_value=self.live)
        live.start()
        self.addCleanup(live.stop)
        reports = []
        for i in range(1, 9):
            png = self.out / f"schematic_page_{i}.png"
            png.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([i]))
            (self.files / f"page_{i}.json").write_text('{"components":[{"ref":"J_FPC1","x":270,"y":820}]}')
            (self.files / f"pins_{i}.json").write_text(json.dumps({"pageUuid": str(i)}))
            reports.append({"page": i, "issues": ["zone_overflows"] if i == 6 else [],
                            "overlaps": {"pageUuid": str(i), "overlaps": []}, "preview": str(png)})
        recovery.save_checkpoint(self.checkpoint, self.circuit, "session", 12, reports, 6, 0, True)
        self.real = fr._run_step
        self.calls = []
        self.fault = None

    def step(self, name, cmd, **kwargs):
        self.calls.append(name)
        self.assertTrue(name.startswith("p6_") or name == "audit_sch", name)
        val = {"ok": True}
        if name == "p6_draw_zones":
            val["zone_overflows"] = [{"ref": "J_FPC1", "suggested_move_group": {"dx": 0, "dy": 10}}]
        elif name.endswith("_move"):
            self.assertNotIn("--session", cmd)
            return self.real(name, cmd, **kwargs)
        elif name.endswith("_reposition"):
            self.assertEqual(cmd[cmd.index("--page-uuid") + 1], "6")
            Path(cmd[cmd.index("--pins-out") + 1]).write_text('{"pageUuid":"6"}')
            val["pageUuid"] = "6"
        elif name.endswith("_zones"):
            val["zone_overflows"] = []
        elif name.endswith("_wire") and self.fault == "wire" and "rollback" not in name:
            return {"ok": False, "step": name}
        elif "audit" in name:
            clean = self.fault != "erc" or "rollback" in name
            val.update(preview=str(self.out / "schematic_page_6.png"),
                       summary={"activePageIndex": 6, "electricalErcCount": int(not clean),
                                "electricalErcPassed": clean, "overlaps": {"pageUuid": "6", "overlaps": []}})
        return {"ok": True, "elapsed_s": 0.1, "parsed": val}

    def repair(self, **kwargs):
        with patch.object(fr, "_run_step", side_effect=self.step):
            return fr.run_sch_stage(self.root, self.circuit, "session", **kwargs)

    def test_expansion_keeps_nc_designators(self):
        from scripts.subcircuits import expand_circuit_blocks
        result = expand_circuit_blocks({"uses": [{"block": "typec_5v_cc", "group": "power"}],
                                        "nc_pins": {"J_FPC1": ["12", "13"], "U2": [10]}})
        self.assertEqual(result["nc_pins"][:3], [["J_FPC1", "12"], ["J_FPC1", "13"], ["U2", "10"]])

    def test_resume_preserves_seven_pages(self):
        result = self.repair(resume=True, max_per_page=9)
        self.assertTrue(result["ready_for_pcb"], result)
        self.assertEqual(sum(bool(r.get("reused")) for r in result["pages"]), 7)
        self.assertEqual(json.loads(self.checkpoint.read_text())["limit"], 12)
        self.assertEqual(json.loads((self.files / "page_6.json").read_text())["components"][0]["y"], 830)
        self.assertEqual(self.calls.count("audit_sch"), 1)

    def test_no_repagination_or_foreign_page(self):
        self.assertFalse(self.repair(max_per_page=9)["ok"])
        self.assertFalse(self.repair(page=4)["ok"])
        self.live["netlist"] = "changed"
        self.assertFalse(self.repair(page=6)["ok"])
        self.assertEqual(self.calls, [])

    def test_local_change_invalidates_checkpoint(self):
        (self.files / "page_1.json").write_text("{}")
        self.assertFalse(self.repair(page=6)["ok"])
        self.assertEqual(self.calls, [])

    def test_rollback_and_budget(self):
        for fault in ("wire", "erc"):
            self.fault = fault
            result = self.repair(page=6)
            self.assertFalse(result["ok"])
            self.assertTrue(result["pages"][5]["repair_error"]["rollback_ok"])
            self.assertEqual(json.loads((self.files / "page_6.json").read_text())["components"][0]["y"], 820)
        self.assertIn("p6_rollback_audit", self.calls)
        self.calls.clear()
        self.assertIn("budget", self.repair(page=6)["next_action"])
        self.assertFalse(self.calls)
