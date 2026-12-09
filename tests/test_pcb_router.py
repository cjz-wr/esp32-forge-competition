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

    def test_dynamic_usb_typec_low_y_fanout_and_input_output_cli(self):
        import json, tempfile
        from pcb_router import main as router_main

        # Exact DeepSeek scenario: USB1 at y=190 -> signal pads at y=217.4 (< old hardcoded 240!)
        pads = [
            {"des": "USB1", "num": "A4B9", "net": "VBUS_5V", "x": 429.0, "y": 217.4, "layer": 1, "size": ["RECT", 12, 42, 0]},
            {"des": "USB1", "num": "A5", "net": "USB_CC1", "x": 455.0, "y": 217.4, "layer": 1, "size": ["RECT", 12, 42, 0]},
            {"des": "USB1", "num": "A6", "net": "USB_DP", "x": 495.0, "y": 217.4, "layer": 1, "size": ["RECT", 12, 42, 0]},
            {"des": "USB1", "num": "A7", "net": "USB_DM", "x": 515.0, "y": 217.4, "layer": 1, "size": ["RECT", 12, 42, 0]},
            {"des": "U2", "num": "3", "net": "VBUS_5V", "x": 900.0, "y": 500.0, "layer": 1, "size": ["RECT", 40, 40, 0]},
            {"des": "R1", "num": "1", "net": "USB_CC1", "x": 300.0, "y": 500.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "U3", "num": "5", "net": "USB_DP", "x": 900.0, "y": 700.0, "layer": 1, "size": ["RECT", 24, 40, 0]},
            {"des": "U3", "num": "6", "net": "USB_DM", "x": 950.0, "y": 700.0, "layer": 1, "size": ["RECT", 24, 40, 0]},
        ]
        plan = route_pcb_from_pads(pads, board_w=1400, board_h=1200, antenna_keepout_y=1050)
        self.assertTrue(plan["passed"], plan["failed_connections"])
        # Verify fine-pitch 5.5mil escape stems were dynamically generated at y=217.4!
        fine_stems = [t for t in plan["tracks"] if t["net"] in ("USB_DP", "USB_DM") and abs(t["width"] - 5.5) < 0.1]
        self.assertGreaterEqual(len(fine_stems), 2, plan["tracks"])

        with tempfile.TemporaryDirectory() as tmp:
            in_p = Path(tmp) / "pcb_pads.json"
            out_p = Path(tmp) / "route_plan.json"
            in_p.write_text(json.dumps({"board_w": 1400, "board_h": 1200, "antenna_keepout_y": 1050, "pads": pads}), encoding="utf-8")
            rc = router_main(["--input", str(in_p), "--output", str(out_p)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_p.exists())


if __name__ == "__main__":
    unittest.main()
