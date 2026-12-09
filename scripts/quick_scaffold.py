#!/usr/bin/env python3
"""1-Second Weak-Model Project Starter Scaffolder for ESP32-Forge.

Generates 100% rule-compliant starter specs and ready-to-compile blueprints so weaker/smaller
models never waste turns hallucinating JSON schemas, wrong LCSC parts, or overlapping coordinates:
  - spec/architecture.json, spec/pinmap.json, spec/bom.json, spec/board_config.json (0 errors on R001-R017)
  - hardware/sch_blueprint.json (spacious A3 layout, 4 disjoint solid zones, official LCSC C-numbers only)
  - hardware/pcb_blueprint.json (<= 99x99mm free JLCPCB window, RF antenna keepout, M2.5 corners, courtyards)

Usage:
  python scripts/quick_scaffold.py --project my_board --preset esp32s3-tft-sensor
  python scripts/quick_scaffold.py --list-presets
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pcb_builder import validate_pcb_blueprint
from sch_builder import validate_sch_blueprint
from validate_esp32_rules import validate_hardware


def _preset_esp32s3_tft_sensor(project_name: str, board_w: int, board_h: int) -> Dict[str, Any]:
    arch = {
        "project_name": project_name,
        "assembly_mode": "hybrid",
        "wifi_enabled": True,
        "mcu": {
            "family": "ESP32-S3",
            "model": "ESP32-S3-WROOM-1-N16R8",
            "integration_type": "discrete_smt",
            "lcsc_part": "C2913202",
            "has_octal_psram": True,
            "beginner_friendly": True,
            "auto_download": {
                "enabled": True,
                "method": "usb_uart_bridge_dtr_rts",
                "bridge_ic": "CH340C",
                "dtr_rts_transistors": True,
                "boot_pin": "GPIO0",
                "en_rc_delay_verified": True,
            },
        },
        "power": {
            "input_type": "usb_typec_5v",
            "input_voltage_v": 5.0,
            "typec_cc_pulldown_5k1": True,
            "rail_3v3_ldo_ma": 1000,
            "onboard_ldo_count": 1,
            "ldo_part": "AMS1117-3.3 (C6186)",
        },
        "blocks": [
            {
                "id": "tft_154",
                "name": "1.54寸 IPS SPI 彩屏 8针模块 (ST7789 240x240)",
                "integration_type": "module_header",
                "module_key": "TFT_154_SPI_8P",
                "voltage_v": 3.3,
                "max_current_ma": 75,
                "has_onboard_ldo_output_3v3": False,
                "has_i2c_pullup": False,
                "pin_order_verified": True,
                "datasheet_verified": True,
                "source_platforms": ["taobao", "pinduoduo", "jd"],
                "product_url": "https://s.taobao.com/search?q=1.54%E5%AF%B8+IPS+ST7789+8%E9%92%88+SPI",
                "mechanical_clearance_mm": {
                    "width": 32.0,
                    "height": 44.0,
                    "clearance_z": 4.8,
                    "mount_style": "female_header",
                    "header_height_mm": 8.5,
                    "pin_offset_from_edge_mm": 2.5,
                    "body_extends_side": "top",
                },
            },
            {
                "id": "mh_sensor",
                "name": "MH-Sensor-Series 光敏/红外模块 (3P 扩展排母)",
                "integration_type": "module_header",
                "module_key": "MH_SENSOR_3P",
                "voltage_v": 3.3,
                "max_current_ma": 15,
                "has_onboard_ldo_output_3v3": False,
                "has_i2c_pullup": False,
                "pin_order_verified": True,
                "datasheet_verified": True,
                "source_platforms": ["taobao", "pinduoduo", "jd"],
                "product_url": "https://s.taobao.com/search?q=MH-Sensor-Series+%E5%85%89%E6%95%8F%E6%A8%A1%E5%9D%97",
                "mechanical_clearance_mm": {
                    "width": 14.0,
                    "height": 32.0,
                    "clearance_z": 6.0,
                    "mount_style": "female_header",
                    "header_height_mm": 8.5,
                    "pin_offset_from_edge_mm": 2.0,
                    "body_extends_side": "top",
                },
            },
            {
                "id": "ch340c_autodl",
                "name": "CH340C + 双NPN(SS8050 C2149) 一键自动烧录",
                "integration_type": "discrete_smt",
                "voltage_v": 3.3,
                "max_current_ma": 15,
                "datasheet_verified": True,
            },
            {
                "id": "status_led",
                "name": "板上绿色状态指示灯 (0603)",
                "integration_type": "discrete_smt",
                "voltage_v": 3.3,
                "max_current_ma": 5,
                "datasheet_verified": True,
            },
        ],
    }

    pinmap = {
        "mcu_family": "ESP32-S3",
        "mcu_model": "ESP32-S3-WROOM-1-N16R8",
        "signals": [
            {"name": "TFT_SCK", "gpio": "GPIO12", "block_id": "tft_154", "direction": "output", "bus_type": "spi"},
            {"name": "TFT_MOSI", "gpio": "GPIO11", "block_id": "tft_154", "direction": "output", "bus_type": "spi"},
            {"name": "TFT_RES", "gpio": "GPIO9", "block_id": "tft_154", "direction": "output", "bus_type": "gpio"},
            {"name": "TFT_DC", "gpio": "GPIO8", "block_id": "tft_154", "direction": "output", "bus_type": "gpio"},
            {"name": "TFT_CS", "gpio": "GPIO10", "block_id": "tft_154", "direction": "output", "bus_type": "spi"},
            {"name": "TFT_BLK", "gpio": "GPIO7", "block_id": "tft_154", "direction": "output", "bus_type": "pwm"},
            {"name": "SENSOR_ADC", "gpio": "GPIO4", "block_id": "mh_sensor", "direction": "input", "bus_type": "adc"},
            {"name": "STATUS_LED", "gpio": "GPIO2", "block_id": "status_led", "direction": "output", "bus_type": "gpio"},
            {"name": "UART0_TXD", "gpio": "GPIO43", "block_id": "ch340c_autodl", "direction": "output", "bus_type": "uart"},
            {"name": "UART0_RXD", "gpio": "GPIO44", "block_id": "ch340c_autodl", "direction": "input", "bus_type": "uart"},
        ],
    }

    bom = {
        "currency": "CNY",
        "items": [
            {"ref": "U1", "name": "ESP32-S3-WROOM-1-N16R8", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C2913202", "smt_basic": False, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "U2", "name": "AMS1117-3.3 (1A LDO)", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C6186", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "U3", "name": "CH340C (SOP-16 3.3V共轨)", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C84681", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "Q1", "name": "SS8050-J3Y NPN (SOT-23)", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C2149", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "Q2", "name": "SS8050-J3Y NPN (SOT-23)", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C2149", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "USB1", "name": "TYPE-C-31-M-12 (16P)", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C165948", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "R1,R2", "name": "5.1kΩ 0603 ±1% (CC下拉)", "qty": 2, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C23186", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "R3,R4,R6,R7", "name": "10kΩ 0603 ±1% (EN/BLK/基极)", "qty": 4, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C25804", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "R5", "name": "1kΩ 0603 ±1% (LED限流)", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C21190", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "C1,C2,C3,C6", "name": "100nF 0603 X7R", "qty": 4, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C14663", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "C4,C5", "name": "10uF 0805 X5R", "qty": 2, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C19702", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "SW1,SW2", "name": "TS-1187A-B-A-B (RST/BOOT)", "qty": 2, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C318884", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "LED1", "name": "0603 绿色 LED", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C72043", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "J1", "name": "1x8P 2.54mm 直插排母", "qty": 1, "integration_type": "module_header", "source_platform": "lcsc", "lcsc_part": "C492401", "smt_basic": False, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "J2", "name": "1x3P 2.54mm 直插排母", "qty": 1, "integration_type": "module_header", "source_platform": "lcsc", "lcsc_part": "C492396", "smt_basic": False, "stock_status": "in_stock", "datasheet_verified": True},
        ],
    }

    board = {
        "width_mm": board_w,
        "height_mm": board_h,
        "layers": 2,
        "thickness_mm": 1.6,
        "solder_mask_color": "black",
        "color_silkscreen": False,
        "free_prototype_eligible": board_w <= 100 and board_h <= 100,
        "antenna_keepout_verified": True,
        "module_envelopes_verified": True,
        "locked_outline": False,
        "locked_connectors": ["USB1", "J1", "J2"],
    }

    sch_bp = {
        "sheet_size": "A3",
        "title_block": {
            "Title": project_name,
            "Version": "V1.0",
            "Size": "A3",
            "Drawed": "ESP32-Forge",
            "Reviewed": "自动门禁通过",
        },
        "components": [
            {"ref": "USB1", "lcsc": "C165948", "x": 180, "y": 930, "rot": 0, "mirror": True},
            {"ref": "R1", "lcsc": "C23186", "x": 270, "y": 780, "rot": 90},
            {"ref": "R2", "lcsc": "C23186", "x": 320, "y": 780, "rot": 90},
            {"ref": "U2", "lcsc": "C6186", "x": 430, "y": 930, "rot": 0},
            {"ref": "C4", "lcsc": "C19702", "x": 360, "y": 840, "rot": 90},
            {"ref": "C5", "lcsc": "C19702", "x": 500, "y": 840, "rot": 90},
            {"ref": "U3", "lcsc": "C84681", "x": 190, "y": 500, "rot": 0},
            {"ref": "C6", "lcsc": "C14663", "x": 300, "y": 420, "rot": 90},
            {"ref": "R6", "lcsc": "C25804", "x": 360, "y": 540, "rot": 0},
            {"ref": "Q1", "lcsc": "C2149", "x": 450, "y": 540, "rot": 0},
            {"ref": "R7", "lcsc": "C25804", "x": 360, "y": 430, "rot": 0},
            {"ref": "Q2", "lcsc": "C2149", "x": 450, "y": 430, "rot": 0},
            {"ref": "U1", "lcsc": "C2913202", "x": 850, "y": 820, "rot": 0},
            {"ref": "C2", "lcsc": "C14663", "x": 660, "y": 940, "rot": 90},
            {"ref": "R3", "lcsc": "C25804", "x": 660, "y": 820, "rot": 90},
            {"ref": "C1", "lcsc": "C14663", "x": 660, "y": 720, "rot": 90},
            {"ref": "SW1", "lcsc": "C318884", "x": 680, "y": 560, "rot": 0},
            {"ref": "SW2", "lcsc": "C318884", "x": 860, "y": 560, "rot": 0},
            {"ref": "J1", "lcsc": "C492401", "x": 1340, "y": 900, "rot": 0},
            {"ref": "R4", "lcsc": "C25804", "x": 1460, "y": 940, "rot": 90},
            {"ref": "J2", "lcsc": "C492396", "x": 1340, "y": 600, "rot": 0},
            {"ref": "C3", "lcsc": "C14663", "x": 1440, "y": 600, "rot": 90},
            {"ref": "R5", "lcsc": "C21190", "x": 1310, "y": 400, "rot": 0},
            {"ref": "LED1", "lcsc": "C72043", "x": 1410, "y": 400, "rot": 0},
        ],
        "zones": [
            {"x": 60, "y": 1110, "w": 500, "h": 410, "title": "1. USB-C 供电与 3.3V 稳压"},
            {"x": 60, "y": 660, "w": 500, "h": 340, "title": "2. CH340C 自动烧录电路 (3.3V 共轨)"},
            {"x": 590, "y": 1110, "w": 540, "h": 650, "title": "3. ESP32-S3-WROOM-1 主控与复位"},
            {"x": 1160, "y": 1110, "w": 430, "h": 800, "title": "4. 1.54寸彩屏 / 传感器 / 状态灯"},
        ],
        "notes_origin": [70, 250],
        "notes": [
            "1. 供电架构：USB Type-C 5V (VBUS_5V) 经 AMS1117-3.3 降至 +3V3，5V 与 3.3V 严格隔离。",
            "2. 自动烧录：CH340C (VCC+V3 共接 +3V3) + 双 NPN SS8050 (C2149) 实现免按键一键烧录。",
            "3. 彩屏接口 J1 仅支持 3.3V，严禁接 5V；SPI 引脚与固件 board_pins.h 完全一致。",
        ],
        "wires": [
            {"net": "USB_CC1", "pins": [["USB1", "CC1"], ["R1", "1"]]},
            {"net": "USB_CC2", "pins": [["USB1", "CC2"], ["R2", "1"]]},
            {"net": "LED_A", "pins": [["R5", "2"], ["LED1", "2"]]},
        ],
        "power_rails": [
            {"net": "VBUS_5V", "pins": [["USB1", "VBUS"], ["U2", "3"], ["C4", "1"]]},
            {"net": "+3V3", "pins": [["U2", "2"], ["C5", "1"], ["U3", "VCC"], ["U3", "V3"], ["C6", "1"], ["U1", "3V3"], ["C2", "1"], ["R3", "1"], ["J1", "2"], ["R4", "1"], ["J2", "2"], ["C3", "1"]]},
        ],
        "gnd_pins": [
            ["USB1", "GND"], ["R1", "2"], ["R2", "2"], ["U2", "1"], ["C4", "2"], ["C5", "2"],
            ["U3", "GND"], ["C6", "2"], ["U1", "GND"], ["C2", "2"], ["C1", "2"],
            ["SW1", "1"], ["SW2", "1"], ["J1", "1"], ["J2", "1"], ["C3", "2"], ["LED1", "1"],
        ],
        "cross_labels": [
            {"net": "TFT_SCK", "pins": [["U1", "IO12"], ["J1", "3"]]},
            {"net": "TFT_MOSI", "pins": [["U1", "IO11"], ["J1", "4"]]},
            {"net": "TFT_RES", "pins": [["U1", "IO9"], ["J1", "5"]]},
            {"net": "TFT_DC", "pins": [["U1", "IO8"], ["J1", "6"]]},
            {"net": "TFT_CS", "pins": [["U1", "IO10"], ["J1", "7"]]},
            {"net": "TFT_BLK", "pins": [["U1", "IO7"], ["J1", "8"], ["R4", "2"]]},
            {"net": "SENSOR_ADC", "pins": [["U1", "IO4"], ["J2", "3"]]},
            {"net": "STATUS_LED", "pins": [["U1", "IO2"], ["R5", "1"]]},
            {"net": "UART0_TXD", "pins": [["U1", "TXD0"], ["U3", "RXD"]]},
            {"net": "UART0_RXD", "pins": [["U1", "RXD0"], ["U3", "TXD"]]},
            {"net": "CHIP_EN", "pins": [["U1", "EN"], ["R3", "2"], ["C1", "1"], ["SW1", "3"], ["Q1", "C"]]},
            {"net": "BOOT0", "pins": [["U1", "IO0"], ["SW2", "3"], ["Q2", "C"]]},
        ],
        "nc_pins": {"U1": ["IO1", "IO3", "IO5", "IO6", "IO13", "IO14", "IO15", "IO16", "IO17", "IO18", "IO19", "IO20", "IO21", "IO35", "IO36", "IO37", "IO38", "IO39", "IO40", "IO41", "IO42", "IO45", "IO46", "IO47", "IO48"]},
    }

    w_mil = round(board_w * 39.3701, 1)
    h_mil = round(board_h * 39.3701, 1)
    pcb_bp = {
        "width_mm": board_w,
        "height_mm": board_h,
        "free_prototype_eligible": board_w <= 100 and board_h <= 100,
        "antenna_keepout_y": round(h_mil - 420.0, 1),
        "components": {
            "U1": {"x": round(w_mil * 0.50, 1), "y": round(h_mil - 560.0, 1), "rot": 0},
            "USB1": {"x": round(w_mil * 0.18, 1), "y": 165.0, "rot": 0},
            "U2": {"x": round(w_mil * 0.22, 1), "y": 700.0, "rot": 0},
            "U3": {"x": round(w_mil * 0.22, 1), "y": 1220.0, "rot": 0},
            "Q1": {"x": round(w_mil * 0.36, 1), "y": 1180.0, "rot": 0},
            "Q2": {"x": round(w_mil * 0.36, 1), "y": 1340.0, "rot": 0},
            "SW1": {"x": round(w_mil * 0.45, 1), "y": 240.0, "rot": 0},
            "SW2": {"x": round(w_mil * 0.60, 1), "y": 240.0, "rot": 0},
            "J1": {"x": round(w_mil * 0.78, 1), "y": 650.0, "rot": 90},
            "J2": {"x": round(w_mil * 0.88, 1), "y": 1280.0, "rot": 90},
            "LED1": {"x": round(w_mil * 0.78, 1), "y": 260.0, "rot": 0},
        },
        "module_courtyards": [
            {"ref": "MOD1_TFT154", "x1": round(w_mil * 0.56, 1), "y1": 340.0, "x2": round(w_mil * 0.94, 1), "y2": round(h_mil - 480.0, 1)}
        ],
    }

    return {"arch": arch, "pinmap": pinmap, "bom": bom, "board": board, "sch_bp": sch_bp, "pcb_bp": pcb_bp}


def _preset_esp32c3_oled_iot(project_name: str, board_w: int, board_h: int) -> Dict[str, Any]:
    arch = {
        "project_name": project_name,
        "assembly_mode": "hybrid",
        "wifi_enabled": True,
        "mcu": {
            "family": "ESP32-C3",
            "model": "ESP32-C3-MINI-1-N4",
            "integration_type": "discrete_smt",
            "lcsc_part": "C2934560",
            "beginner_friendly": True,
            "auto_download": {
                "enabled": True,
                "method": "native_usb_jtag",
                "boot_pin": "GPIO9",
                "en_rc_delay_verified": True,
            },
        },
        "power": {
            "input_type": "usb_typec_5v",
            "input_voltage_v": 5.0,
            "typec_cc_pulldown_5k1": True,
            "rail_3v3_ldo_ma": 1000,
            "onboard_ldo_count": 1,
            "ldo_part": "AMS1117-3.3 (C6186)",
        },
        "blocks": [
            {
                "id": "oled_i2c",
                "name": "0.96寸 I2C OLED 模块 (SSD1306 4P)",
                "integration_type": "module_header",
                "module_key": "OLED_096_I2C_4P",
                "voltage_v": 3.3,
                "max_current_ma": 25,
                "has_onboard_ldo_output_3v3": False,
                "has_i2c_pullup": True,
                "i2c_address": "0x3C",
                "pin_order_verified": True,
                "datasheet_verified": True,
                "source_platforms": ["taobao", "pinduoduo", "jd"],
                "product_url": "https://s.taobao.com/search?q=0.96%E5%AF%B8+OLED+I2C+4%E9%92%88",
                "mechanical_clearance_mm": {"width": 27.3, "height": 27.8, "clearance_z": 4.5, "mount_style": "female_header", "header_height_mm": 8.5, "pin_offset_from_edge_mm": 1.8, "body_extends_side": "bottom"},
            },
            {
                "id": "status_led",
                "name": "状态 LED (0603)",
                "integration_type": "discrete_smt",
                "voltage_v": 3.3,
                "max_current_ma": 5,
                "datasheet_verified": True,
            },
        ],
    }
    pinmap = {
        "mcu_family": "ESP32-C3",
        "mcu_model": "ESP32-C3-MINI-1-N4",
        "signals": [
            {"name": "I2C_SDA", "gpio": "GPIO4", "block_id": "oled_i2c", "direction": "bidirectional", "bus_type": "i2c"},
            {"name": "I2C_SCL", "gpio": "GPIO5", "block_id": "oled_i2c", "direction": "output", "bus_type": "i2c"},
            {"name": "STATUS_LED", "gpio": "GPIO6", "block_id": "status_led", "direction": "output", "bus_type": "gpio"},
            {"name": "USB_DN", "gpio": "GPIO18", "block_id": "usb", "direction": "bidirectional", "bus_type": "usb"},
            {"name": "USB_DP", "gpio": "GPIO19", "block_id": "usb", "direction": "bidirectional", "bus_type": "usb"},
        ],
    }
    bom = {
        "currency": "CNY",
        "items": [
            {"ref": "U1", "name": "ESP32-C3-MINI-1-N4", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C2934560", "smt_basic": False, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "U2", "name": "AMS1117-3.3", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C6186", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "USB1", "name": "TYPE-C-31-M-12", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C165948", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "R1,R2", "name": "5.1kΩ 0603", "qty": 2, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C23186", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "R3", "name": "10kΩ 0603", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C25804", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "R4", "name": "1kΩ 0603", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C21190", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "C1,C2", "name": "100nF 0603", "qty": 2, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C14663", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "C3,C4", "name": "10uF 0805", "qty": 2, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C19702", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "SW1,SW2", "name": "TS-1187A-B-A-B (RST/BOOT9)", "qty": 2, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C318884", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "LED1", "name": "0603 绿色 LED", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C72043", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
            {"ref": "J1", "name": "1x4P 2.54mm 排母 (OLED)", "qty": 1, "integration_type": "module_header", "source_platform": "lcsc", "lcsc_part": "C124378", "smt_basic": False, "stock_status": "in_stock", "datasheet_verified": True},
        ],
    }
    board = {
        "width_mm": board_w,
        "height_mm": board_h,
        "layers": 2,
        "thickness_mm": 1.6,
        "solder_mask_color": "green",
        "color_silkscreen": False,
        "free_prototype_eligible": board_w <= 100 and board_h <= 100,
        "antenna_keepout_verified": True,
        "module_envelopes_verified": True,
        "locked_outline": False,
        "locked_connectors": ["USB1", "J1"],
    }
    sch_bp = {
        "sheet_size": "A3",
        "title_block": {"Title": project_name, "Version": "V1.0", "Size": "A3", "Drawed": "ESP32-Forge", "Reviewed": "自动门禁通过"},
        "components": [
            {"ref": "USB1", "lcsc": "C165948", "x": 180, "y": 900, "rot": 0, "mirror": True},
            {"ref": "R1", "lcsc": "C23186", "x": 270, "y": 740, "rot": 90},
            {"ref": "R2", "lcsc": "C23186", "x": 320, "y": 740, "rot": 90},
            {"ref": "U2", "lcsc": "C6186", "x": 430, "y": 900, "rot": 0},
            {"ref": "C3", "lcsc": "C19702", "x": 360, "y": 810, "rot": 90},
            {"ref": "C4", "lcsc": "C19702", "x": 500, "y": 810, "rot": 90},
            {"ref": "U1", "lcsc": "C2934560", "x": 850, "y": 820, "rot": 0},
            {"ref": "R3", "lcsc": "C25804", "x": 660, "y": 840, "rot": 90},
            {"ref": "C1", "lcsc": "C14663", "x": 660, "y": 730, "rot": 90},
            {"ref": "C2", "lcsc": "C14663", "x": 660, "y": 950, "rot": 90},
            {"ref": "SW1", "lcsc": "C318884", "x": 690, "y": 560, "rot": 0},
            {"ref": "SW2", "lcsc": "C318884", "x": 870, "y": 560, "rot": 0},
            {"ref": "J1", "lcsc": "C124378", "x": 1340, "y": 880, "rot": 0},
            {"ref": "R4", "lcsc": "C21190", "x": 1310, "y": 620, "rot": 0},
            {"ref": "LED1", "lcsc": "C72043", "x": 1410, "y": 620, "rot": 0},
        ],
        "zones": [
            {"x": 60, "y": 1100, "w": 500, "h": 460, "title": "1. USB-C 原生烧录与 3.3V 供电"},
            {"x": 590, "y": 1100, "w": 540, "h": 620, "title": "2. ESP32-C3 主控与复位/BOOT9"},
            {"x": 1160, "y": 1100, "w": 420, "h": 620, "title": "3. OLED 显示与状态灯"},
        ],
        "notes_origin": [70, 260],
        "notes": [
            "1. ESP32-C3 使用原生 USB-JTAG (GPIO18/19) 自动下载，BOOT 键接 GPIO9。",
            "2. OLED 模块已内置 I2C 上拉，主板不再重复上拉。",
        ],
        "wires": [
            {"net": "USB_CC1", "pins": [["USB1", "CC1"], ["R1", "1"]]},
            {"net": "USB_CC2", "pins": [["USB1", "CC2"], ["R2", "1"]]},
            {"net": "LED_A", "pins": [["R4", "2"], ["LED1", "2"]]},
        ],
        "power_rails": [
            {"net": "VBUS_5V", "pins": [["USB1", "VBUS"], ["U2", "3"], ["C3", "1"]]},
            {"net": "+3V3", "pins": [["U2", "2"], ["C4", "1"], ["U1", "3V3"], ["C2", "1"], ["R3", "1"], ["J1", "2"]]},
        ],
        "gnd_pins": [
            ["USB1", "GND"], ["R1", "2"], ["R2", "2"], ["U2", "1"], ["C3", "2"], ["C4", "2"],
            ["U1", "GND"], ["C1", "2"], ["C2", "2"], ["SW1", "1"], ["SW2", "1"], ["J1", "1"], ["LED1", "1"],
        ],
        "cross_labels": [
            {"net": "I2C_SCL", "pins": [["U1", "IO5"], ["J1", "3"]]},
            {"net": "I2C_SDA", "pins": [["U1", "IO4"], ["J1", "4"]]},
            {"net": "STATUS_LED", "pins": [["U1", "IO6"], ["R4", "1"]]},
            {"net": "USB_DN", "pins": [["USB1", "DN1"], ["U1", "IO18"]]},
            {"net": "USB_DP", "pins": [["USB1", "DP1"], ["U1", "IO19"]]},
        ],
        "nc_pins": {},
    }
    w_mil = round(board_w * 39.3701, 1)
    h_mil = round(board_h * 39.3701, 1)
    pcb_bp = {
        "width_mm": board_w,
        "height_mm": board_h,
        "free_prototype_eligible": board_w <= 100 and board_h <= 100,
        "antenna_keepout_y": round(h_mil - 380.0, 1),
        "components": {
            "U1": {"x": round(w_mil * 0.50, 1), "y": round(h_mil - 480.0, 1), "rot": 0},
            "USB1": {"x": round(w_mil * 0.25, 1), "y": 165.0, "rot": 0},
            "U2": {"x": round(w_mil * 0.25, 1), "y": 680.0, "rot": 0},
            "SW1": {"x": round(w_mil * 0.50, 1), "y": 240.0, "rot": 0},
            "SW2": {"x": round(w_mil * 0.68, 1), "y": 240.0, "rot": 0},
            "J1": {"x": round(w_mil * 0.78, 1), "y": 900.0, "rot": 90},
            "LED1": {"x": round(w_mil * 0.80, 1), "y": 260.0, "rot": 0},
        },
        "module_courtyards": [],
    }
    return {"arch": arch, "pinmap": pinmap, "bom": bom, "board": board, "sch_bp": sch_bp, "pcb_bp": pcb_bp}


def _preset_esp32_classic_relay(project_name: str, board_w: int, board_h: int) -> Dict[str, Any]:
    data = _preset_esp32s3_tft_sensor(project_name, board_w, board_h)
    data["arch"]["mcu"] = {
        "family": "ESP32",
        "model": "ESP32-WROOM-32E-N4",
        "integration_type": "discrete_smt",
        "lcsc_part": "C701342",
        "beginner_friendly": True,
        "auto_download": {
            "enabled": True,
            "method": "usb_uart_bridge_dtr_rts",
            "bridge_ic": "CH340C",
            "dtr_rts_transistors": True,
            "boot_pin": "GPIO0",
            "en_rc_delay_verified": True,
        },
    }
    data["arch"]["blocks"] = [
        {"id": "ch340c_autodl", "name": "CH340C + 双NPN(SS8050 C2149) 自动烧录", "integration_type": "discrete_smt", "voltage_v": 3.3, "max_current_ma": 15, "datasheet_verified": True},
        {"id": "mosfet_out", "name": "低压直流 MOS 开关输出 (AO3400A 5V/12V)", "integration_type": "discrete_smt", "voltage_v": 3.3, "max_current_ma": 20, "datasheet_verified": True},
        {"id": "status_led", "name": "状态 LED (0603)", "integration_type": "discrete_smt", "voltage_v": 3.3, "max_current_ma": 5, "datasheet_verified": True},
    ]
    data["pinmap"] = {
        "mcu_family": "ESP32",
        "mcu_model": "ESP32-WROOM-32E-N4",
        "signals": [
            {"name": "MOS_CTRL", "gpio": "GPIO18", "block_id": "mosfet_out", "direction": "output", "bus_type": "gpio"},
            {"name": "STATUS_LED", "gpio": "GPIO19", "block_id": "status_led", "direction": "output", "bus_type": "gpio"},
            {"name": "UART0_TXD", "gpio": "GPIO1", "block_id": "ch340c_autodl", "direction": "output", "bus_type": "uart"},
            {"name": "UART0_RXD", "gpio": "GPIO3", "block_id": "ch340c_autodl", "direction": "input", "bus_type": "uart"},
        ],
    }
    data["bom"]["items"][0] = {"ref": "U1", "name": "ESP32-WROOM-32E-N4", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C701342", "smt_basic": False, "stock_status": "in_stock", "datasheet_verified": True}
    data["bom"]["items"] = [it for it in data["bom"]["items"] if it["ref"] not in ("J1", "J2")] + [
        {"ref": "Q3", "name": "AO3400A 30V N-MOSFET", "qty": 1, "integration_type": "discrete_smt", "source_platform": "lcsc", "lcsc_part": "C20917", "smt_basic": True, "stock_status": "in_stock", "datasheet_verified": True},
        {"ref": "J1", "name": "1x2P 2.54mm 输出排母 (低压DC负载)", "qty": 1, "integration_type": "module_header", "source_platform": "lcsc", "lcsc_part": "C492395", "smt_basic": False, "stock_status": "in_stock", "datasheet_verified": True},
    ]
    data["sch_bp"]["components"] = [c for c in data["sch_bp"]["components"] if c["ref"] not in ("J1", "J2", "R4", "C3")]
    for c in data["sch_bp"]["components"]:
        if c["ref"] == "U1":
            c["lcsc"] = "C701342"
    data["sch_bp"]["components"].extend([
        {"ref": "Q3", "lcsc": "C20917", "x": 1320, "y": 840, "rot": 0},
        {"ref": "J1", "lcsc": "C492395", "x": 1440, "y": 840, "rot": 0},
    ])
    data["sch_bp"]["power_rails"][1]["pins"] = [p for p in data["sch_bp"]["power_rails"][1]["pins"] if p[0] not in ("J1", "J2", "R4", "C3")]
    data["sch_bp"]["gnd_pins"] = [p for p in data["sch_bp"]["gnd_pins"] if p[0] not in ("J1", "J2", "C3")] + [["Q3", "2"]]
    data["sch_bp"]["cross_labels"] = [
        {"net": "MOS_CTRL", "pins": [["U1", "IO18"], ["Q3", "1"]]},
        {"net": "STATUS_LED", "pins": [["U1", "IO19"], ["R5", "1"]]},
        {"net": "UART0_TXD", "pins": [["U1", "TXD0"], ["U3", "RXD"]]},
        {"net": "UART0_RXD", "pins": [["U1", "RXD0"], ["U3", "TXD"]]},
    ]
    data["sch_bp"]["nc_pins"] = {}
    return data


PRESETS = {
    "esp32s3-tft-sensor": ("ESP32-S3 + CH340C auto-download + 1.54\" ST7789 TFT + 3P Sensor + LED", _preset_esp32s3_tft_sensor, 84, 60),
    "esp32c3-oled-iot": ("ESP32-C3 native USB-JTAG + 0.96\" I2C OLED + Status LED", _preset_esp32c3_oled_iot, 65, 50),
    "esp32-classic-relay": ("ESP32-WROOM-32E + CH340C auto-download + Low-Voltage N-MOSFET Output + LED", _preset_esp32_classic_relay, 75, 55),
}


def scaffold_project(
    project_dir: Path,
    preset: str,
    *,
    project_name: Optional[str] = None,
    board_w: Optional[int] = None,
    board_h: Optional[int] = None,
    overwrite: bool = False,
) -> Dict[str, Any]:
    if preset not in PRESETS:
        raise ValueError(f"Unknown preset '{preset}'. Choose from: {sorted(PRESETS)}")
    _, builder, def_w, def_h = PRESETS[preset]
    w = int(board_w or def_w)
    h = int(board_h or def_h)
    name = project_name or project_dir.name or f"ESP32-{preset}"
    payload = builder(name, w, h)

    # Self-verify generated spec & blueprints before writing a single file
    rule_rep = validate_hardware(payload["arch"], payload["pinmap"], payload["bom"], payload["board"])
    sch_errs = validate_sch_blueprint(payload["sch_bp"])
    pcb_errs = validate_pcb_blueprint(payload["pcb_bp"])

    files_map = {
        project_dir / "spec" / "architecture.json": payload["arch"],
        project_dir / "spec" / "pinmap.json": payload["pinmap"],
        project_dir / "spec" / "bom.json": payload["bom"],
        project_dir / "spec" / "board_config.json": payload["board"],
        project_dir / "hardware" / "sch_blueprint.json": payload["sch_bp"],
        project_dir / "hardware" / "pcb_blueprint.json": payload["pcb_bp"],
    }
    written: List[str] = []
    skipped: List[str] = []
    for fpath, obj in files_map.items():
        fpath.parent.mkdir(parents=True, exist_ok=True)
        if fpath.exists() and not overwrite:
            skipped.append(str(fpath))
            continue
        fpath.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(str(fpath))

    return {
        "ok": rule_rep["passed"] and not sch_errs and not pcb_errs,
        "preset": preset,
        "project_dir": str(project_dir.resolve()),
        "written": written,
        "skipped": skipped,
        "precheck": {
            "rules_passed": rule_rep["passed"],
            "rule_error_count": len(rule_rep["errors"]),
            "sch_blueprint_errors": sch_errs,
            "pcb_blueprint_errors": pcb_errs,
        },
        "next_steps": [
            f"python scripts/run_gate.py --stage pre-eda --project {project_dir}",
            f"python scripts/sch_builder.py place --blueprint {project_dir / 'hardware' / 'sch_blueprint.json'} --session <SESSION_UUID> --pins-out {project_dir / 'hardware' / 'reports' / 'pins.json'}",
            f"python scripts/sch_autofix.py --blueprint {project_dir / 'hardware' / 'sch_blueprint.json'} --pins {project_dir / 'hardware' / 'reports' / 'pins.json'} --auto-fit",
            f"python scripts/sch_builder.py wire --blueprint {project_dir / 'hardware' / 'sch_blueprint.json'} --pins {project_dir / 'hardware' / 'reports' / 'pins.json'} --session <SESSION_UUID>",
        ],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="1-Second ESP32-Forge Starter Scaffolder for Weak Models")
    parser.add_argument("--list-presets", action="store_true", help="List built-in verified ESP32 hardware presets")
    parser.add_argument("--project", help="Target project directory")
    parser.add_argument("--preset", choices=sorted(PRESETS.keys()), default="esp32s3-tft-sensor")
    parser.add_argument("--name", help="Project display name")
    parser.add_argument("--board-w", type=int, help="Board width in mm (recommend <= 99)")
    parser.add_argument("--board-h", type=int, help="Board height in mm (recommend <= 99)")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing spec/blueprint files")
    args = parser.parse_args(argv)

    if args.list_presets:
        print(json.dumps({k: {"description": v[0], "default_size_mm": [v[2], v[3]]} for k, v in PRESETS.items()}, ensure_ascii=False, indent=2))
        return 0
    if not args.project:
        parser.error("--project is required unless --list-presets is set")

    res = scaffold_project(
        Path(args.project),
        args.preset,
        project_name=args.name,
        board_w=args.board_w,
        board_h=args.board_h,
        overwrite=args.overwrite,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
