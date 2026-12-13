import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import pcb_router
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
        with patch.object(pcb_router, "_route_pcb_single_pass", wraps=pcb_router._route_pcb_single_pass) as single:
            plan = route_pcb_from_pads(pads, board_w=1200, board_h=1200, antenna_keepout_y=1050)
        self.assertEqual(single.call_count, 1)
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
        # Verify fine-pitch 5.2-5.5mil escape stems were dynamically generated at y=217.4!
        fine_stems = [t for t in plan["tracks"] if t["net"] in ("USB_DP", "USB_DM") and 5.0 <= t["width"] <= 5.6]
        self.assertGreaterEqual(len(fine_stems), 2, plan["tracks"])

        with tempfile.TemporaryDirectory() as tmp:
            in_p = Path(tmp) / "pcb_pads.json"
            out_p = Path(tmp) / "route_plan.json"
            in_p.write_text(json.dumps({"board_w": 1400, "board_h": 1200, "antenna_keepout_y": 1050, "pads": pads}), encoding="utf-8")
            rc = router_main(["--input", str(in_p), "--output", str(out_p)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_p.exists())

    def test_v2_power_20mil_decoupling_priority_and_crystal_zero_via(self):
        pads = [
            # Crystal net on Top layer should stay single-layer (0 vias)
            {"des": "U1", "num": "10", "net": "XTAL_IN", "x": 400, "y": 500, "layer": 1, "size": ["RECT", 24, 24, 0]},
            {"des": "Y1", "num": "1", "net": "XTAL_IN", "x": 580, "y": 500, "layer": 1, "size": ["RECT", 24, 24, 0]},
            {"des": "U1", "num": "11", "net": "XTAL_OUT", "x": 400, "y": 580, "layer": 1, "size": ["RECT", 24, 24, 0]},
            {"des": "Y1", "num": "3", "net": "XTAL_OUT", "x": 580, "y": 580, "layer": 1, "size": ["RECT", 24, 24, 0]},
            # Power rail +3V3 with primary IC U1, local decoupling cap C1, and distant load J1
            {"des": "U1", "num": "2", "net": "+3V3", "x": 400, "y": 760, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "C1", "num": "1", "net": "+3V3", "x": 500, "y": 760, "layer": 1, "size": ["RECT", 28, 28, 0]},
            {"des": "J1", "num": "2", "net": "+3V3", "x": 960, "y": 760, "layer": 1, "size": ["ELLIPSE", 55, 55]},
        ]
        plan = route_pcb_from_pads(pads, board_w=1200, board_h=1200, antenna_keepout_y=1050)
        self.assertTrue(plan["passed"], plan["failed_connections"])
        self.assertEqual(plan["power_width_mil"], 20.0)
        pwr_tracks = [t for t in plan["tracks"] if t["net"] == "+3V3"]
        self.assertTrue(pwr_tracks)
        self.assertTrue(all(abs(t["width"] - 20.0) < 0.1 for t in pwr_tracks), pwr_tracks)
        # Crystal nets must be routed with 0 vias on Top layer
        xtal_vias = [v for v in plan["vias"] if v["net"] in ("XTAL_IN", "XTAL_OUT")]
        self.assertEqual(xtal_vias, [])
        xtal_tracks = [t for t in plan["tracks"] if t["net"] in ("XTAL_IN", "XTAL_OUT")]
        self.assertTrue(xtal_tracks and all(t["layer"] == 1 for t in xtal_tracks), xtal_tracks)

    def test_v2_finer_grid_12mil_routing_supported(self):
        pads = [
            {"des": "U1", "num": "1", "net": "SPI_SCK", "x": 240, "y": 300, "layer": 1, "size": ["RECT", 24, 24, 0]},
            {"des": "U2", "num": "1", "net": "SPI_SCK", "x": 720, "y": 420, "layer": 1, "size": ["RECT", 24, 24, 0]},
        ]
        plan = route_pcb_from_pads(pads, board_w=1000, board_h=1000, antenna_keepout_y=850, grid_mil=12.0)
        self.assertTrue(plan["passed"], plan["failed_connections"])
        self.assertEqual(plan["grid_mil"], 12.0)

    def test_polygon_usb_typec_pads_parsed_and_routed_without_blocking(self):
        from pcb_router import pad_half_extents

        poly_vbus = ["POLYGON", [486.3, 971.8, "L", 462.7, 971.8, 462.7, 1023.0, 486.3, 1023.0]]
        hw, hh = pad_half_extents(poly_vbus)
        self.assertAlmostEqual(hw, 11.8, places=1)
        self.assertAlmostEqual(hh, 25.6, places=1)

        pads = [
            {"des": "USB1", "num": "A4B9", "net": "VBUS_5V", "x": 285.5, "y": 997.4, "layer": 1, "size": ["POLYGON", [297.3, 971.8, "L", 273.7, 971.8, 273.7, 1023.0, 297.3, 1023.0]]},
            {"des": "USB1", "num": "B5", "net": "USB_CC2", "x": 448.9, "y": 997.4, "layer": 1, "size": ["RECT", 11.8, 51.2, 0]},
            {"des": "USB1", "num": "B4A9", "net": "VBUS_5V", "x": 474.5, "y": 997.4, "layer": 1, "size": poly_vbus},
            {"des": "USB1", "num": "B1A12", "net": "GND", "x": 506.0, "y": 997.4, "layer": 1, "size": ["POLYGON", [494.2, 971.8, "L", 517.8, 971.8, 517.8, 1023.0, 494.2, 1023.0]]},
            {"des": "U2", "num": "4", "net": "VBUS_5V", "x": 900.0, "y": 1050.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "R2", "num": "1", "net": "USB_CC2", "x": 700.0, "y": 1150.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
        ]
        plan = route_pcb_from_pads(pads, board_w=1400, board_h=1400, antenna_keepout_y=1350)
        self.assertTrue(plan["passed"], plan["failed_connections"])

    def test_vertical_left_edge_usb_typec_column_fanout(self):
        # USB1 rotated 270 deg on left edge: vertical column of fine-pitch pins at x=220, escaping +X inward
        pads = [
            {"des": "USB1", "num": "A4B9", "net": "VBUS_5V", "x": 220.0, "y": 500.0, "layer": 1, "size": ["RECT", 48, 12, 0]},
            {"des": "USB1", "num": "A5", "net": "USB_CC1", "x": 220.0, "y": 540.0, "layer": 1, "size": ["RECT", 48, 12, 0]},
            {"des": "USB1", "num": "B5", "net": "USB_CC2", "x": 220.0, "y": 600.0, "layer": 1, "size": ["RECT", 48, 12, 0]},
            {"des": "USB1", "num": "B4A9", "net": "VBUS_5V", "x": 220.0, "y": 640.0, "layer": 1, "size": ["RECT", 48, 12, 0]},
            {"des": "U2", "num": "4", "net": "VBUS_5V", "x": 760.0, "y": 580.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "R1", "num": "1", "net": "USB_CC1", "x": 520.0, "y": 460.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "R2", "num": "1", "net": "USB_CC2", "x": 520.0, "y": 700.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
        ]
        plan = route_pcb_from_pads(pads, board_w=1200, board_h=1200, antenna_keepout_y=1150)
        self.assertTrue(plan["passed"], plan["failed_connections"])
        # Confirm horizontal inward (+X) fine-pitch escape stems were emitted from x=220
        inward_stems = [t for t in plan["tracks"] if abs(t["x1"] - 220.0) < 0.5 and t["x2"] > 260.0]
        self.assertGreaterEqual(len(inward_stems), 2, plan["tracks"])

    def test_gnd_connected_usb_typec_oval_slots_block_gnd_tracks_and_shell_interior(self):
        from pcb_router import pad_half_extents, seg_dist_to_rect

        # Exact C165948 Type-C 16P geometry where all 4 OVAL shell tabs are connected to GND!
        # Previously, same-net GND stitch tracks from A1B12/B1A12 walked DOWN into the shell interior
        # across the two hidden NPTH plastic locator holes (causing JLCEDA 'Slot Region to Track (GND)' DRC!).
        pads = [
            {"des": "USB1", "num": "A1B12", "net": "GND", "x": 535.4, "y": 262.4, "layer": 1, "size": ["POLYGON", [547.2, 236.8, "L", 523.6, 236.8, 523.6, 288.0, 547.2, 288.0]]},
            {"des": "USB1", "num": "A4B9", "net": "VBUS_5V", "x": 566.9, "y": 262.4, "layer": 1, "size": ["POLYGON", [578.7, 236.8, "L", 555.1, 236.8, 555.1, 288.0, 578.7, 288.0]]},
            {"des": "USB1", "num": "A5", "net": "USB_CC1", "x": 612.2, "y": 262.4, "layer": 1, "size": ["RECT", 11.8, 51.2, 0]},
            {"des": "USB1", "num": "B5", "net": "USB_CC2", "x": 730.3, "y": 262.4, "layer": 1, "size": ["RECT", 11.8, 51.2, 0]},
            {"des": "USB1", "num": "B4A9", "net": "VBUS_5V", "x": 755.9, "y": 262.4, "layer": 1, "size": ["POLYGON", [767.7, 236.8, "L", 744.1, 236.8, 744.1, 288.0, 767.7, 288.0]]},
            {"des": "USB1", "num": "B1A12", "net": "GND", "x": 787.4, "y": 262.4, "layer": 1, "size": ["POLYGON", [799.2, 236.8, "L", 775.6, 236.8, 775.6, 288.0, 799.2, 288.0]]},
            {"des": "USB1", "num": "1", "net": "GND", "x": 831.7, "y": 232.2, "layer": 12, "size": ["OVAL", 47.2, 78.7]},
            {"des": "USB1", "num": "2", "net": "GND", "x": 831.7, "y": 67.6, "layer": 12, "size": ["OVAL", 47.2, 70.9]},
            {"des": "USB1", "num": "3", "net": "GND", "x": 491.1, "y": 67.6, "layer": 12, "size": ["OVAL", 47.2, 70.9]},
            {"des": "USB1", "num": "4", "net": "GND", "x": 491.1, "y": 232.2, "layer": 12, "size": ["OVAL", 47.2, 78.7]},
            {"des": "R1", "num": "1", "net": "USB_CC1", "x": 600.0, "y": 500.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "R2", "num": "1", "net": "USB_CC2", "x": 740.0, "y": 500.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "U1", "num": "4", "net": "VBUS_5V", "x": 960.0, "y": 600.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
        ]
        plan = route_pcb_from_pads(pads, board_w=1400, board_h=1000, antenna_keepout_y=950)
        self.assertTrue(plan["passed"], plan["failed_connections"])
        # Zero tracks (including same-net GND!) may enter the Type-C shell interior [491.1..831.7] x [67.6..232.2]
        shell_cx, shell_cy = (491.1 + 831.7) / 2.0, (67.6 + 232.2) / 2.0
        shell_hw, shell_hh = (831.7 - 491.1) / 2.0, (232.2 - 67.6) / 2.0
        for t in plan["tracks"]:
            d_shell = seg_dist_to_rect(t["x1"], t["y1"], t["x2"], t["y2"], shell_cx, shell_cy, shell_hw, shell_hh)
            self.assertGreaterEqual(d_shell, t["width"] / 2.0 + 13.5, f"Track entered USB1 shell interior: {t}")
        # Zero vias inside Type-C shell interior
        for v in plan["vias"]:
            d_via = seg_dist_to_rect(v["x"], v["y"], v["x"], v["y"], shell_cx, shell_cy, shell_hw, shell_hh)
            self.assertGreaterEqual(d_via, 17.5, f"Via placed inside USB1 shell interior: {v}")
        # Zero tracks violate any of the 4 OVAL slot pads
        for s in [p for p in pads if p["des"] == "USB1" and p["num"] in ("1", "2", "3", "4")]:
            shw, shh = pad_half_extents(s["size"])
            for t in plan["tracks"]:
                d_slot = seg_dist_to_rect(t["x1"], t["y1"], t["x2"], t["y2"], s["x"], s["y"], shw, shh)
                self.assertGreaterEqual(d_slot, t["width"] / 2.0 + 14.5, f"Track violated OVAL slot {s['num']}: {t}")

    def test_rotated_90_deg_ph2_pads_swap_extents_and_route_cleanly(self):
        from pcb_router import pad_half_extents

        hw0, hh0 = pad_half_extents(["RECT", 39.4, 149.6, 0], rot=0)
        hw90, hh90 = pad_half_extents(["RECT", 39.4, 149.6, 0], rot=90)
        self.assertAlmostEqual(hw0, 19.7, places=1)
        self.assertAlmostEqual(hh0, 74.8, places=1)
        self.assertAlmostEqual(hw90, 74.8, places=1)
        self.assertAlmostEqual(hh90, 19.7, places=1)

        # PH2.0 rotated 90 deg on right edge: BT1.1 (VBAT) and BT1.2 (GND) 78.8mil apart in Y;
        # without 90-deg extent swap, BT1.2's unrotated hh=74.8 sealed BT1.1 completely!
        pads = [
            {"des": "BT1", "num": "1", "net": "VBAT", "x": 1000.0, "y": 500.0, "rot": 90, "layer": 1, "size": ["RECT", 39.4, 149.6, 0]},
            {"des": "BT1", "num": "2", "net": "GND", "x": 1000.0, "y": 578.8, "rot": 90, "layer": 1, "size": ["RECT", 39.4, 149.6, 0]},
            {"des": "U1", "num": "5", "net": "VBAT", "x": 500.0, "y": 500.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
            {"des": "U1", "num": "3", "net": "GND", "x": 500.0, "y": 600.0, "layer": 1, "size": ["RECT", 30, 30, 0]},
        ]
        plan = route_pcb_from_pads(pads, board_w=1200, board_h=1000, antenna_keepout_y=950)
        self.assertTrue(plan["passed"], plan["failed_connections"])


if __name__ == "__main__":
    unittest.main()
