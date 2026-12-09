import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from hw_impact_graph import analyze_revision_impact, render_eco_markdown
from test_validate_esp32_rules import make_valid_case01


class TestHwImpactGraph(unittest.TestCase):
    def test_incremental_revision_preserves_locked_constraints(self):
        old_arch, old_pinmap, old_bom, old_board = make_valid_case01()
        old_pinmap["locked_pins"] = ["GPIO6", "GPIO7"]
        old_board["locked_outline"] = True
        old_board["locked_connectors"] = ["USB_TYPEC"]

        new_arch, new_pinmap, new_bom, new_board = make_valid_case01()
        new_pinmap["locked_pins"] = ["GPIO6", "GPIO7"]
        new_board["locked_outline"] = True
        new_board["locked_connectors"] = ["USB_TYPEC"]

        # Replace OLED with SPI TFT + add buzzer
        new_arch["blocks"] = [b for b in new_arch["blocks"] if b["id"] != "oled"] + [
            {"id": "tft_spi", "name": "1.3 SPI TFT", "integration_type": "module_header", "voltage_v": 3.3, "max_current_ma": 60, "datasheet_verified": True, "pin_order_verified": True},
            {"id": "buzzer", "name": "Active Buzzer", "integration_type": "discrete_hand", "voltage_v": 3.3, "max_current_ma": 30, "datasheet_verified": True},
        ]
        # Keep AHT20 on locked GPIO6/GPIO7, remove OLED signals, add SPI + buzzer
        new_pinmap["signals"] = [s for s in new_pinmap["signals"] if s["block_id"] != "oled"] + [
            {"name": "SPI_SCK", "gpio": "GPIO4", "block_id": "tft_spi", "direction": "bus", "bus_type": "spi"},
            {"name": "SPI_CS", "gpio": "GPIO10", "block_id": "tft_spi", "direction": "output", "bus_type": "spi"},
            {"name": "CTRL", "gpio": "GPIO1", "block_id": "buzzer", "direction": "output", "bus_type": "gpio"},
        ]

        # Wait: OLED also used locked GPIO6/GPIO7; in Case 02 AHT20 stays locked, only AHT20 signals are marked locked
        old_pinmap["locked_pins"] = []
        for s in old_pinmap["signals"]:
            if s["block_id"] == "aht20":
                s["locked"] = True

        impact = analyze_revision_impact(old_arch, new_arch, old_pinmap, new_pinmap, old_bom, new_bom, old_board, new_board)
        self.assertTrue(impact["locked_constraints_preserved"], impact)
        self.assertEqual(impact["risk_level"], "L3")
        self.assertIn("tft_spi", impact["blast_radius"]["blocks_added"])
        self.assertIn("oled", impact["blast_radius"]["blocks_removed"])
        self.assertIn("PIN_BUZZER_CTRL", impact["blast_radius"]["firmware_macros_impacted"])
        md = render_eco_markdown(impact)
        self.assertIn("ECO 变更单", md)

    def test_detects_locked_outline_violation_as_L4(self):
        old_arch, old_pinmap, old_bom, old_board = make_valid_case01()
        old_board["locked_outline"] = True
        new_arch, new_pinmap, new_bom, new_board = make_valid_case01()
        new_board["width_mm"] = 90
        impact = analyze_revision_impact(old_arch, new_arch, old_pinmap, new_pinmap, old_bom, new_bom, old_board, new_board)
        self.assertEqual(impact["risk_level"], "L4")
        self.assertFalse(impact["locked_constraints_preserved"])


if __name__ == "__main__":
    unittest.main()
