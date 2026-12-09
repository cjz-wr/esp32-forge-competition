import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from eda_bridge import detect_cli, inspect_eprj3
from firmware_gen import generate_firmware
from model_compat_bench import record_vendor_result, render_matrix
from module_sourcing import build_four_platform_links, evaluate_module_record, ingest_user_module_spec
from silkscreen_prep import validate_silkscreen_image


def write_minimal_png(path: Path, width: int = 800, height: int = 600) -> None:
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + b"\x00\x00\x00\x00"
    path.write_bytes(sig + ihdr)


class TestToolsSuite(unittest.TestCase):
    def test_module_sourcing_four_platforms_and_wait_user(self):
        links = build_four_platform_links("0.96 OLED I2C")
        self.assertEqual(set(links.keys()), {"lcsc", "taobao", "pinduoduo", "jd"})

        incomplete = {
            "name": "杂牌 0.96 OLED 模块",
            "source_platform": "taobao",
            "product_url": "https://item.taobao.com/item.htm?id=12345",
            "searched_platforms": ["taobao", "pinduoduo", "jd", "lcsc"],
            "specs": {"voltage_v": 3.3},
        }
        res = evaluate_module_record(incomplete)
        self.assertFalse(res["verified"])
        self.assertEqual(res["agent_state"], "WAIT_USER")
        self.assertTrue(res["fabrication_blocked"])
        self.assertIn("https://item.taobao.com/item.htm?id=12345", res["user_prompt"])

        with tempfile.TemporaryDirectory() as tmp:
            full_specs = {
                "pinout": ["GND", "VCC", "SCL", "SDA"],
                "pin_order": "GND-VCC-SCL-SDA",
                "voltage_v": [3.3, 5.0],
                "pitch_mm": 2.54,
                "mechanical_mm": {"width": 27.3, "height": 27.8, "clearance_z": 4.2},
            }
            p = ingest_user_module_spec(
                Path(tmp), "oled_096", "0.96 OLED", "taobao", "https://item.taobao.com/item.htm?id=12345", full_specs
            )
            self.assertTrue(p.exists())
            self.assertIn("user_supplied", p.read_text(encoding="utf-8"))

    def test_eda_bridge_detect_and_eprj3_inspector(self):
        det = detect_cli(probe_help=False)
        self.assertIn("found", det)
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "demo.eprj3"
            proj.mkdir()
            (proj / "project.json").write_text('{"name":"demo"}', encoding="utf-8")
            (proj / "main.esch2").write_text("{}", encoding="utf-8")
            ins = inspect_eprj3(proj)
            self.assertTrue(ins["valid"])
            self.assertEqual(ins["schematic_files"], ["main.esch2"])

    def test_silkscreen_prep_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "logo.png"
            write_minimal_png(img, 800, 600)
            res = validate_silkscreen_image(img, color_silkscreen=True, solder_mask_color="white")
            self.assertTrue(res["passed"])
            self.assertEqual(res["dimensions_px"], {"width": 800, "height": 600})
            self.assertEqual(len(res["warnings"]), 0)

    def test_firmware_gen_arduino_and_espidf(self):
        pinmap = {
            "mcu_family": "ESP32-C3",
            "mcu_model": "ESP32-C3-MINI-1-N4",
            "signals": [
                {"name": "SDA", "gpio": "GPIO6", "block_id": "oled", "direction": "bus", "bus_type": "i2c", "i2c_addr": "0x3C"},
                {"name": "SCL", "gpio": "GPIO7", "block_id": "oled", "direction": "bus", "bus_type": "i2c"},
                {"name": "STATUS_LED", "gpio": "GPIO3", "block_id": "led", "direction": "output", "bus_type": "gpio"},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            res_a = generate_firmware(pinmap, Path(tmp) / "fw_ard", project_name="weather", framework="arduino")
            self.assertEqual(res_a["signal_count"], 3)
            hdr = (Path(tmp) / "fw_ard" / "include" / "board_pins.h").read_text(encoding="utf-8")
            self.assertIn("#define PIN_OLED_SDA 6", hdr)
            self.assertIn("#define I2C_ADDR_OLED 0x3C", hdr)
            self.assertTrue((Path(tmp) / "fw_ard" / "bringup_test" / "bringup_test.ino").exists())

            res_idf = generate_firmware(pinmap, Path(tmp) / "fw_idf", project_name="weather")
            self.assertEqual(res_idf["framework"], "esp-idf")
            self.assertTrue((Path(tmp) / "fw_idf" / "main" / "main.c").exists())
            self.assertTrue((Path(tmp) / "fw_idf" / "sdkconfig.defaults").exists())
            self.assertIn('CONFIG_IDF_TARGET="esp32c3"', (Path(tmp) / "fw_idf" / "sdkconfig.defaults").read_text(encoding="utf-8"))

    def test_model_compat_bench_record_and_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "benchmarks"
            out_md = Path(tmp) / "COMPATIBILITY_MATRIX.md"
            record_vendor_result(bdir, "DeepSeek", "deepseek-chat-v3", "python tests/run_cases.py --case all", "pass", "pass", "pass", commit="abc1234")
            record_vendor_result(bdir, "Qwen", "qwen-max", "python tests/run_cases.py --case all", "pass", "fail", "pass", commit="abc1234")
            summary = render_matrix(bdir, out_md)
            self.assertEqual(summary["total_vendors"], 2)
            self.assertEqual(summary["passed_vendors"], 1)
            txt = out_md.read_text(encoding="utf-8")
            self.assertIn("DeepSeek", txt)
            self.assertIn("PASS", txt)


if __name__ == "__main__":
    unittest.main()
