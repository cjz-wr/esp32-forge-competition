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

    @unittest.skipUnless(shutil.which("node"), "Node required for generated editor JS")
    def test_draw_zones_avoids_wires_labels_and_neighbor_boxes(self):
        """Zone borders must wrap asymmetric local wire stubs + multi-vertex polylines + NetLabels,
        split neighboring zones inside the clean corridor (never blind midpoint), keep >=10 mil box
        clearance, allow genuine perpendicular cross-zone wires, and flag jammed collisions."""
        zones = [
            {"title": "SPI LCD 接口", "refs": ["J1"]},
            {"title": "I2S 音频功放", "refs": ["U2"]},
        ]
        js = sch_builder.build_draw_zones_js({"sheet_size": "A3", "zones": zones}, skip_erc=True)
        mock = """
const mkComp = (id, des, x, y, pins) => ({
  getState_PrimitiveId: () => id,
  getState_ComponentType: () => 'part',
  getState_Designator: () => des,
  getState_Name: () => des,
  getState_X: () => x,
  getState_Y: () => y,
  _pins: pins.map(([px, py]) => ({ getState_X: () => px, getState_Y: () => py })),
});
const comps = [
  mkComp('c1', 'J1', 200, 600, [[220, 620], [220, 600], [220, 580]]),
  mkComp('c2', 'U2', 430, 600, [[400, 620], [400, 600], [400, 580]]),
];
const wires = [
  // Multi-vertex polyline local stub sticking far right from J1 (+80 mil to x=300)
  { getState_PrimitiveId: () => 'w1', getState_Line: () => [220, 620, 260, 620, 300, 620] },
  // T-junction local branch off w1
  { getState_PrimitiveId: () => 'w2', getState_Line: () => [260, 620, 260, 650] },
  // Short stub on U2 left side (x=380..400)
  { getState_PrimitiveId: () => 'w3', getState_Line: () => [400, 600, 380, 600] },
  // Genuine cross-zone direct wire from J1(220,580) to U2(400,580)
  { getState_PrimitiveId: () => 'w4', getState_Line: () => [220, 580, 400, 580] },
];
const attrs = [
  // NetLabel at right end of J1 stub
  { getState_PrimitiveId: () => 'a1', getState_ParentPrimitiveId: () => '', getState_Key: () => 'Name',
    getState_Value: () => 'LCD_MOSI', getState_X: () => 300, getState_Y: () => 620, getState_Rotation: () => 0 },
];
const bboxes = {
  a1: { minX: 300, minY: 614, maxX: 342, maxY: 628 },
};
const eda = {
  sch_Primitive: { getPrimitivesBBox: async ([id]) => bboxes[id] || null },
  sch_PrimitiveComponent: {
    getAll: async () => comps,
    getAllPinsByPrimitiveId: async (id) => (comps.find(c => c.getState_PrimitiveId() === id) || {})._pins || [],
  },
  sch_PrimitiveWire: { getAll: async () => wires, getAllPrimitiveId: async () => wires.map(w => w.getState_PrimitiveId()), get: async () => null },
  sch_PrimitiveAttribute: { getAll: async () => attrs },
  sch_PrimitiveRectangle: { getAll: async () => [], create: async () => null, delete: async () => {} },
  sch_PrimitiveText: { getAll: async () => [], create: async () => null, delete: async () => {} },
  sch_Document: { save: async () => {} },
};
(async () => {
"""
        result = subprocess.run(["node", "-"], input=mock + js + "\n})().then(v=>console.log(JSON.stringify(v)))",
                                encoding="utf8", capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["wireBorderCrossings"], 0, data)
        self.assertEqual(data["zoneBoxOverlaps"], 0, data)
        self.assertEqual(data["zone_overflows"], [], data)
        z1, z2 = data["drawnZones"]
        z1_right = z1["x"] + z1["w"]
        z2_left = z2["x"]
        # J1's stub + LCD_MOSI label (up to x=342) must stay strictly inside z1, and z1 must stay clear of z2!
        self.assertGreaterEqual(z1_right, 344, data)
        self.assertLessEqual(z1_right + 10, z2_left, data)
        self.assertLessEqual(z2_left, 378, data)

    def test_shelf_packer_reserves_inter_zone_corridor_and_stub_margins(self):
        zones = [
            {"title": "Z1", "refs": ["U1"]},
            {"title": "Z2", "refs": ["U2"]},
            {"title": "Z3", "refs": ["U3"]},
        ]
        bp = {
            "sheet_size": "A3",
            "components": [{"ref": r, "x": 200, "y": 500} for r in ("U1", "U2", "U3")],
            "zones": zones,
        }
        pins_data = {
            "components": [
                {"ref": r, "x": 200, "y": 500, "pins": [
                    {"num": "1", "x": 160, "y": 520, "rot": 180},
                    {"num": "2", "x": 160, "y": 500, "rot": 180},
                    {"num": "3", "x": 240, "y": 520, "rot": 0},
                    {"num": "4", "x": 240, "y": 500, "rot": 0},
                ]}
                for r in ("U1", "U2", "U3")
            ]
        }
        extents = sch_placer._build_symbol_extents(bp, pins_data)
        # Multi-pin IC with left+right pins reserves >=36 mil beyond pin tips (40 + 36 = 76)
        self.assertGreaterEqual(extents["U1"][0], 76.0)
        self.assertGreaterEqual(extents["U1"][2], 76.0)
        packed = sch_placer._pack_zone_shelves(zones, extents, 40, 45)
        self.assertIsNotNone(packed)
        _, _, boxes = packed
        # Pairwise corridors between every pair of packed boxes must be >= 30 mil on at least one axis
        for i in range(len(boxes)):
            ax, ay, aw, ah = boxes[i]
            for j in range(i + 1, len(boxes)):
                bx, by, bw, bh = boxes[j]
                gx = max(bx - (ax + aw), ax - (bx + bw))
                gy = max((by - bh) - ay, (ay - ah) - by)
                self.assertGreaterEqual(max(gx, gy), 30.0, f"Boxes {i} and {j} too close: gx={gx}, gy={gy}")
