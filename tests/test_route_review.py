import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree

from scripts import pcb_vision as vision, pcb_router as router, sch_placer as placer
from scripts import sch_builder


class TestRoutingReview(TestCase):
    def test_power_return_leg_cannot_hit_ground(self):
        data = {"components": [{"ref": "U2", "x": 860, "y": 510, "pins": [
            {"num": "5", "name": "VDDIO", "x": 850, "y": 450, "rot": 270},
            {"num": "6", "name": "GND", "x": 860, "y": 450, "rot": 270},
            {"num": "7", "name": "GND", "x": 870, "y": 450, "rot": 270},
        ]}]}
        bp = {"power_rails": [{"net": "+3V3", "pins": [["U2", "5"]]}],
              "gnd_pins": [["U2", "6"], ["U2", "7"]]}
        result = sch_builder.compile_wire_plan(bp, data)
        self.assertEqual(result["collisions"], [])
        self.assertTrue(any(w["net"] == "+3V3" for w in result["wires"]))

    def test_only_strict_improvements_survive(self):
        def plan(n):
            return dict(layers=4, passed=n == 0, failed_connections=["S: U1.1"]*n)
        with patch.object(router, "surgical_patch_route_plan", side_effect=[plan(3), plan(1), plan(2)]) as run:
            result = router.refine_local_routes([], plan(2))
        self.assertEqual(len(result["failed_connections"]), 1)
        self.assertEqual([v["accepted"] for v in result["repair_history"]], [False, True, False])
        self.assertEqual(run.call_count, 3)
        self.assertEqual(run.call_args_list[-1].args[1]["grid_mil"], 5)

    def test_stop_on_success_and_preserve_stack(self):
        success = dict(layers=4, passed=True, failed_connections=[])
        with patch.object(router, "surgical_patch_route_plan", return_value=success) as run:
            out = router.refine_local_routes([], dict(layers=4, failed_connections=["D: J1.2"]))
            self.assertTrue(out["passed"])
            run.assert_called_once()
        with self.assertRaises(ValueError):
            router.surgical_patch_route_plan([], success, layers=6)

    def test_layer_index_and_crop(self):
        self.assertEqual(vision.clip_segment(dict(x1=0, y1=0, x2=100, y2=100), [20, 30, 90, 80]),
                         [(30, 30), (80, 80)])
        with TemporaryDirectory() as root:
            out = Path(root)
            pads = out / "pads.json"
            plan = out / "plan.json"
            pads.write_text(json.dumps(dict(board_w=1000, board_h=900, pads=[])))
            plan.write_text(json.dumps(dict(layers=6, vias=[], inner_planes=[dict(layer=15, net="GND")],
                tracks=[dict(x1=10, y1=20, x2=200, y2=300, width=6, layer=16, net="X&Y")],
                congestion_diagnosis=[dict(net="X&Y", pos_mil=[100, 300], blocking_nets=["B"])])))
            index = json.loads(vision.export_views(pads, plan, out).read_text())
            self.assertEqual([m["tracks"] for m in index["layers"]], [0, 0, 1, 0, 0, 0])
            self.assertFalse(index["plane_fill_rendered"])
            self.assertEqual(index["failures"][0]["blockers"], ["B"])
            self.assertEqual(len(list(out.rglob("*.svg"))), 12)
            for file in out.rglob("*.svg"):
                ElementTree.parse(file)

    def test_pack_complete_groups_only(self):
        zones = [dict(refs=["U", "R"]), dict(refs=["J"])]
        sizes = {"U": (100, 162, 100, 155), "J": (45, 117, 25, 132), "R": (35, 25, 35, 32)}
        _, points, boxes = placer._pack_zone_shelves(zones, sizes, 40, 45)
        for zone, (x, y, w, h) in zip(zones, boxes):
            for ref in zone["refs"]:
                cx, cy = points[ref]
                l, b, r, top = sizes[ref]
                self.assertTrue(x <= cx-l <= cx+r <= x+w)
                self.assertTrue(y-h <= cy-b <= cy+top <= y)
        self.assertIsNone(placer._pack_zone_shelves(zones, dict(sizes, orphan=sizes["R"]), 40, 45))
