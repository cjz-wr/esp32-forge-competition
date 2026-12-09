import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from silkscreen_checker import auto_place_labels, check_silkscreen


class TestSilkscreenChecker(unittest.TestCase):
    def test_detects_overlap_pad_and_edge_overflow(self):
        pads = [{"des": "C3", "num": "1", "x": 640, "y": 500, "layer": 1, "size": ["RECT", 32, 36, 0]}]
        labels = [
            {"layer": 3, "text": "LONG TEXT HITTING C3 PAD", "x": 640, "y": 500, "size": 36, "lw": 6, "rot": 0, "align": 5},
            {"layer": 3, "text": "OVERLAPPING TEXT", "x": 660, "y": 505, "size": 36, "lw": 6, "rot": 0, "align": 5},
            {"layer": 3, "text": "EDGE", "x": 10, "y": 10, "size": 36, "lw": 6, "rot": 0, "align": 5},
        ]
        res = check_silkscreen(labels, pads, board_w=2362, board_h=1969)
        self.assertFalse(res["passed"])
        codes = {e["code"] for e in res["errors"]}
        self.assertIn("S001", codes)
        self.assertIn("S002", codes)
        self.assertIn("S003", codes)

    def test_auto_place_resolves_silkscreen_collisions(self):
        pads = [{"des": "C3", "num": "1", "x": 640, "y": 500, "layer": 1, "size": ["RECT", 32, 36, 0]}]
        labels = [
            {"layer": 3, "text": "RST", "x": 640, "y": 500, "size": 36, "lw": 6, "rot": 0, "align": 5},
            {"layer": 3, "text": "BOOT", "x": 640, "y": 500, "size": 36, "lw": 6, "rot": 0, "align": 5},
        ]
        res = auto_place_labels(labels, pads, board_w=2362, board_h=1969)
        self.assertTrue(res["passed"], res)
        self.assertGreaterEqual(len(res["relocated"]), 2)


if __name__ == "__main__":
    unittest.main()
