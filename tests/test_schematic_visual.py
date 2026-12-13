"""Offline regressions for the handheld's cropped headings and stacked TF grounds."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import forge_run, sch_builder, sch_placer


class SchematicVisualTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node required for generated editor JS")
    def test_render_narrow_zone_titles(self):
        zones = [
            {"title": "交互：预留电容触摸按钮（GPIO4 / T4，2P 排针 + 电极焊位）",
             "x": 30, "y": 680, "w": 180, "h": 190},
            {"title": "电源：USB-C 5V 充电 + 锂电池保护 + 双肖特基路径 + SY8089 3.3V/2A (2)",
             "x": 80, "y": 1100, "w": 140, "h": 150},
        ]
        js = sch_builder.build_draw_zones_js({"sheet_size": "A3", "zones": zones}, skip_erc=True)
        mock = """
const api = {getAll: async () => [], create: async () => null};
const eda = {sch_PrimitiveComponent: api, sch_PrimitiveWire: api, sch_PrimitiveAttribute: api,
  sch_PrimitiveRectangle: api, sch_PrimitiveText: api, sch_Document: {save: async () => {}}};
(async () => {
"""
        result = subprocess.run(["node", "-"], input=mock + js + "\n})().then(v=>console.log(JSON.stringify(v)))",
                                encoding="utf8", capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["zone_overflows"], [])
        self.assertEqual([z["displayTitle"] for z in data["drawnZones"]], ["触摸按键接口", "电源 (2)"])
        self.assertEqual([z["title"] for z in data["drawnZones"]], [z["title"] for z in zones])

    def test_pagination_orphan(self):
        refs = [f"C{i}" for i in range(31)]
        bp = {"components": [{"ref": r} for r in refs], "zones": [{"title": "电源", "refs": refs}]}
        pages, _ = sch_placer.split_schematic_pages(bp, max_per_page=30)
        self.assertEqual([len(p["components"]) for p in pages], [29, 2])
        self.assertCountEqual([c["ref"] for p in pages for c in p["components"]], refs)

    def test_tf_ground_pairs(self):
        pins = [{"num": str(i), "name": "GND", "x": x, "y": y, "rot": rot}
                for i, x, y, rot in [(10, 225, 590, 270), (11, 235, 590, 270),
                                     (12, 235, 730, 90), (13, 225, 730, 90)]]
        bp = {"gnd_pins": [["TF1", p["num"]] for p in pins]}
        plan = sch_builder.compile_wire_plan(bp, {"components": [{"ref": "TF1", "pins": pins}]})
        self.assertEqual(len(plan["flags"]), 2)
        self.assertFalse(plan["unresolved"] or plan["collisions"])
        for pin in pins:
            self.assertTrue(any(w["seg"][:2] == [pin["x"], pin["y"]] for w in plan["wires"]))

    def test_visual_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def run(name, cmd, **kwargs):
                val = {"ok": True, "zone_overflows": []}
                if name == "split_pages":
                    val["page_files"] = ["one.json", "two.json"]
                if name == "p1_draw_zones" and fault == "overflow":
                    val["zone_overflows"] = [{"ref": "J2"}]
                if name in ("p1_preview", "audit_sch"):
                    idx = 1 if name == "p1_preview" else 2
                    png = root / f"{idx}.png"
                    png.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([idx if fault != "duplicate" else 1]))
                    val = {"preview": None if idx == 1 and fault == "missing" else str(png),
                           "summary": {"activePageIndex": idx, "electricalErcPassed": True,
                                       "electricalErcCount": 0, "overlaps": {"overlaps": []}}}
                return {"ok": True, "parsed": val, "elapsed_s": 0}
            with patch.object(forge_run, "_run_step", side_effect=run):
                for fault in ("none", "overflow", "duplicate", "missing"):
                    result = forge_run.run_sch_stage(root, root / "circuit.json", "session")
                    self.assertEqual(result["ready_for_pcb"], fault == "none")
                    if fault != "none":
                        self.assertEqual(result["state"], "SCH_VISUAL_FAILED")
                        self.assertNotIn("--stage pcb", result["next_action"])
                    else:
                        self.assertEqual(len(result["page_previews"]), 2)
