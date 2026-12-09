import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from validate_esp32_rules import validate_hardware


def make_valid_case01():
    arch = {
        "project_name": "esp32-weather-mini",
        "assembly_mode": "hybrid",
        "wifi_enabled": True,
        "mcu": {
            "family": "ESP32-C3",
            "model": "ESP32-C3-MINI-1-N4",
            "integration_type": "discrete_smt",
            "lcsc_part": "C2838502",
            "has_octal_psram": False,
        },
        "power": {
            "input_type": "usb_typec_5v",
            "input_voltage_v": 5.0,
            "typec_cc_pulldown_5k1": True,
            "rail_3v3_ldo_ma": 600,
            "onboard_ldo_count": 1,
            "ldo_part": "ME6217C33M5G",
        },
        "blocks": [
            {
                "id": "oled",
                "name": "0.96 OLED I2C Module",
                "integration_type": "module_header",
                "module_key": "OLED_096_I2C_4P",
                "voltage_v": 3.3,
                "max_current_ma": 25,
                "has_i2c_pullup": True,
                "pin_order_verified": True,
                "datasheet_verified": True,
                "product_url": "https://item.taobao.com/example-oled",
            },
            {
                "id": "aht20",
                "name": "AHT20 Sensor",
                "integration_type": "discrete_smt",
                "voltage_v": 3.3,
                "max_current_ma": 1,
                "datasheet_verified": True,
            },
        ],
    }
    pinmap = {
        "mcu_family": "ESP32-C3",
        "mcu_model": "ESP32-C3-MINI-1-N4",
        "i2c_board_pullups_enabled": False,
        "signals": [
            {"name": "I2C_SDA", "gpio": "GPIO6", "block_id": "oled", "direction": "bus", "bus_type": "i2c", "i2c_addr": "0x3C"},
            {"name": "I2C_SCL", "gpio": "GPIO7", "block_id": "oled", "direction": "bus", "bus_type": "i2c"},
            {"name": "I2C_SDA", "gpio": "GPIO6", "block_id": "aht20", "direction": "bus", "bus_type": "i2c", "i2c_addr": "0x38"},
            {"name": "I2C_SCL", "gpio": "GPIO7", "block_id": "aht20", "direction": "bus", "bus_type": "i2c"},
            {"name": "STATUS_LED", "gpio": "GPIO3", "block_id": "led", "direction": "output", "bus_type": "gpio"},
        ],
    }
    bom = {
        "currency": "CNY",
        "items": [
            {
                "ref": "U1",
                "name": "ESP32-C3-MINI-1-N4",
                "qty": 1,
                "integration_type": "discrete_smt",
                "source_platform": "lcsc",
                "lcsc_part": "C2838502",
                "unit_price": 9.8,
                "stock_status": "in_stock",
                "datasheet_verified": True,
            }
        ],
    }
    board = {
        "width_mm": 60,
        "height_mm": 45,
        "layers": 2,
        "solder_mask_color": "green",
        "color_silkscreen": False,
        "antenna_keepout_verified": True,
    }
    return arch, pinmap, bom, board


class TestValidateEsp32Rules(unittest.TestCase):
    def test_valid_case01_passes(self):
        arch, pinmap, bom, board = make_valid_case01()
        res = validate_hardware(arch, pinmap, bom, board)
        self.assertTrue(res["passed"], res)
        self.assertEqual(res["error_count"], 0)

    def test_blocks_non_esp32_mcu(self):
        arch, pinmap, bom, board = make_valid_case01()
        arch["mcu"]["family"] = "STM32F103"
        res = validate_hardware(arch, pinmap, bom, board)
        self.assertFalse(res["passed"])
        self.assertTrue(any(e["code"] == "R001" for e in res["errors"]))

    def test_blocks_220v_mains_safety(self):
        arch, pinmap, bom, board = make_valid_case01()
        arch["blocks"].append(
            {
                "id": "relay",
                "name": "220V 市电直连继电器",
                "integration_type": "discrete_hand",
                "voltage_v": 220,
                "max_current_ma": 50,
                "datasheet_verified": True,
            }
        )
        res = validate_hardware(arch, pinmap, bom, board)
        self.assertFalse(res["passed"])
        self.assertTrue(any(e["code"] == "R002" for e in res["errors"]))

    def test_blocks_strapping_and_adc2_wifi(self):
        arch, pinmap, bom, board = make_valid_case01()
        pinmap["signals"].append(
            {"name": "BUZZER", "gpio": "GPIO9", "block_id": "bz", "direction": "output", "bus_type": "gpio"}
        )
        pinmap["signals"].append(
            {"name": "BAT_ADC", "gpio": "GPIO5", "block_id": "bat", "direction": "adc", "bus_type": "adc"}
        )
        res = validate_hardware(arch, pinmap, bom, board)
        codes = {e["code"] for e in res["errors"]}
        self.assertIn("R004", codes)
        self.assertIn("R006", codes)

    def test_blocks_double_ldo_and_missing_cc_and_missing_datasheet(self):
        arch, pinmap, bom, board = make_valid_case01()
        arch["mcu"]["integration_type"] = "module_header"
        arch["mcu"]["model"] = "ESP32-C3-SuperMini"
        arch["power"]["typec_cc_pulldown_5k1"] = False
        arch["blocks"][0]["datasheet_verified"] = False
        arch["blocks"][0]["pin_order_verified"] = False
        res = validate_hardware(arch, pinmap, bom, board)
        codes = {e["code"] for e in res["errors"]}
        self.assertIn("R008", codes)
        self.assertIn("R010", codes)
        self.assertIn("R013", codes)

    def test_warns_duplicate_i2c_pullup_and_blocks_i2c_collision(self):
        arch, pinmap, bom, board = make_valid_case01()
        pinmap["i2c_board_pullups_enabled"] = True
        pinmap["signals"][2]["i2c_addr"] = "0x3C"  # Collides with OLED 0x3C
        res = validate_hardware(arch, pinmap, bom, board)
        self.assertTrue(any(e["code"] == "R011" for e in res["errors"]))
        self.assertTrue(any(w["code"] == "R012" for w in res["warnings"]))

    def test_auto_download_r016_classic_esp32_and_wrong_boot_pin(self):
        # 1. ESP32-C3 wrong boot pin (GPIO0 instead of GPIO9) must be rejected
        arch, pinmap, bom, board = make_valid_case01()
        arch["mcu"]["auto_download"] = {
            "enabled": True,
            "method": "ch340c_dtr_rts",
            "boot_pin": "GPIO0",
            "en_rc_delay_verified": True,
        }
        res = validate_hardware(arch, pinmap, bom, board)
        self.assertFalse(res["passed"])
        self.assertTrue(any(e["code"] == "R016" for e in res["errors"]))

        # 2. Classic ESP32 cannot use native_usb_jtag
        arch2, pinmap2, bom2, board2 = make_valid_case01()
        arch2["mcu"]["family"] = "ESP32"
        arch2["mcu"]["model"] = "ESP32-WROOM-32E-N4"
        arch2["mcu"]["auto_download"] = {"enabled": True, "method": "native_usb_jtag", "boot_pin": "GPIO0"}
        pinmap2["mcu_family"] = "ESP32"
        pinmap2["signals"] = [
            {"name": "I2C_SDA", "gpio": "GPIO21", "block_id": "oled", "direction": "bus", "bus_type": "i2c", "i2c_addr": "0x3C"},
            {"name": "I2C_SCL", "gpio": "GPIO22", "block_id": "oled", "direction": "bus", "bus_type": "i2c"},
        ]
        res2 = validate_hardware(arch2, pinmap2, bom2, board2)
        self.assertFalse(res2["passed"])
        self.assertTrue(any(e["code"] == "R016" for e in res2["errors"]))

        # 3. Beginner mode with auto-download disabled triggers R016 warning
        arch3, pinmap3, bom3, board3 = make_valid_case01()
        arch3["mcu"]["beginner_friendly"] = True
        arch3["mcu"]["auto_download"] = {"enabled": False, "method": "manual_buttons_only"}
        res3 = validate_hardware(arch3, pinmap3, bom3, board3)
        self.assertTrue(res3["passed"])
        self.assertTrue(any(w["code"] == "R016" for w in res3["warnings"]))

    def test_module_body_r017_missing_dimensions_and_board_fit(self):
        # 1. Unknown module without mechanical_clearance_mm must be blocked by R017
        arch, pinmap, bom, board = make_valid_case01()
        arch["blocks"].append(
            {
                "id": "mystery_mod",
                "name": "Custom Display Module",
                "integration_type": "module_header",
                "max_current_ma": 20,
                "datasheet_verified": True,
                "pin_order_verified": True,
            }
        )
        res = validate_hardware(arch, pinmap, bom, board)
        self.assertFalse(res["passed"])
        self.assertTrue(any(e["code"] == "R017" for e in res["errors"]))

        # 2. Oversize module body exceeding PCB outline without allow_overhang=true must be blocked by R017
        arch2, pinmap2, bom2, board2 = make_valid_case01()
        board2["width_mm"] = 30
        board2["height_mm"] = 30
        arch2["blocks"].append(
            {
                "id": "big_tft",
                "name": "Big TFT Module",
                "integration_type": "module_header",
                "max_current_ma": 50,
                "datasheet_verified": True,
                "pin_order_verified": True,
                "mechanical_clearance_mm": {"width": 35.0, "height": 50.0, "clearance_z": 5.0},
            }
        )
        res2 = validate_hardware(arch2, pinmap2, bom2, board2)
        self.assertFalse(res2["passed"])
        self.assertTrue(any(e["code"] == "R017" for e in res2["errors"]))

        # 3. Same oversize module with explicit allow_overhang=true passes R017 error gate
        arch2["blocks"][-1]["allow_overhang"] = True
        res3 = validate_hardware(arch2, pinmap2, bom2, board2)
        self.assertFalse(any(e["code"] == "R017" for e in res3["errors"]))

    def test_jlcpcb_free_prototype_r015_100x100_guard(self):
        # 1. Exceeding 100x100mm with free_prototype_eligible=True must be rejected by R015
        arch, pinmap, bom, board = make_valid_case01()
        board["width_mm"] = 105
        board["height_mm"] = 80
        board["free_prototype_eligible"] = True
        res = validate_hardware(arch, pinmap, bom, board)
        self.assertFalse(res["passed"])
        self.assertTrue(any(e["code"] == "R015" for e in res["errors"]))

        # 2. Borderline 99.6x80mm triggers R015 margin warning (still passes)
        board["width_mm"] = 99.6
        res_warn = validate_hardware(arch, pinmap, bom, board)
        self.assertTrue(res_warn["passed"])
        self.assertTrue(any(w["code"] == "R015" for w in res_warn["warnings"]))

        # 3. Explicit paid large board (free_prototype_eligible=False) passes with R015 warning
        board["width_mm"] = 120
        board["free_prototype_eligible"] = False
        res_large = validate_hardware(arch, pinmap, bom, board)
        self.assertTrue(res_large["passed"])
        self.assertTrue(any(w["code"] == "R015" for w in res_large["warnings"]))

    def test_sourcing_discipline_r014_lcsc_primary_for_onboard_components(self):
        arch, pinmap, bom, board = make_valid_case01()
        bom["items"][0]["source_platform"] = "taobao"  # Onboard discrete_smt should be LCSC primary
        res = validate_hardware(arch, pinmap, bom, board)
        self.assertTrue(res["passed"])
        self.assertTrue(any(w["code"] == "R014" and "instead of LCSC" in w["message"] for w in res["warnings"]))


if __name__ == "__main__":
    unittest.main()
