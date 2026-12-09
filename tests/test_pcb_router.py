import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from pcb_router import route_pcb_from_pads


class TestPcbRouter(unittest.TestCase):
    def test_routes_two_crossing_nets_and_gnd_stitch_cleanly(self):
        pads = [
            {"des": "U1", "num": "1", "net": "NET_A", "x": 300, "y": 500, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "U2", "num": "1", "net": "NET_A", "x": 900, "y": 500, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "U1", "num": "2", "net": "NET_B", "x": 600, "y": 300, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "U2", "num": "2", "net": "NET_B", "x": 600, "y": 800, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "U1", "num": "3", "net": "GND", "x": 300, "y": 800, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "J1", "num": "1", "net": "GND", "x": 900, "y": 800, "layer": 12, "size": ["ELLIPSE", 55, 55]},
        ]
        plan = route_pcb_from_pads(pads, board_w=1200, board_h=1200, antenna_keepout_y=1050)
        self.assertTrue(plan["passed"], plan["failed_connections"])
        self.assertEqual(plan["routed_nets"], 2)
        self.assertGreater(plan["track_count"], 0)
        self.assertGreaterEqual(plan["gnd_stitch_vias"], 1)
        # Crossing nets must use at least one via to switch layers
        self.assertGreaterEqual(plan["via_count"], 2)

    def test_chamfers_90_degree_elbows_to_45_degree_bends(self):
        # L-shaped net that forces a corner bend
        pads = [
            {"des": "U1", "num": "1", "net": "SIG_L", "x": 300, "y": 300, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "U2", "num": "1", "net": "SIG_L", "x": 700, "y": 600, "layer": 1, "size": ["RECT", 30, 30, 0]},
        ]
        plan = route_pcb_from_pads(pads, board_w=1200, board_h=1200, antenna_keepout_y=1050)
        self.assertTrue(plan["passed"])
        self.assertGreaterEqual(plan["chamfered_corners"], 1)
        # Verify at least one 45-degree diagonal segment was emitted
        has_45 = any(
            abs(abs(t["x2"] - t["x1"]) - abs(t["y2"] - t["y1"])) < 0.5 and abs(t["x2"] - t["x1"]) > 3.0
            for t in plan["tracks"]
        )
        self.assertTrue(has_45, plan["tracks"])


if __name__ == "__main__":
    unittest.main()
