#!/usr/bin/env python3
"""High-Level Declarative Board Composer for ESP32-Forge (v1.9.0).

Lets LLMs (especially slow reasoning models like DeepSeek / R1 / DSH) specify an entire
multi-peripheral ESP32 board in ~15 lines of declarative JSON (`intent.json`) instead of
hand-authoring 300+ lines of raw pin-level `circuit.json`:

  {
    "project_name": "ESP32S3-Env-Hub",
    "mcu": "esp32s3",
    "power": ["typec", "lipo", "buck_3v3"],
    "modules": ["spi_display", "audio_spk", "tf_card", "oled_i2c", "button*2", "led*2"],
    "layers": "auto"
  }

Python deterministically handles in ~0.05s:
  - Verified LCSC block selection (all 14 blocks in scripts/subcircuits.py + verified discrete modules)
  - Zero-conflict ESP32-S3 / ESP32-C3 physical-pin & GPIO allocation (automatically avoids Strapping,
    native USB, Octal PSRAM, and UART0 console pins; prefers ADC1 for analog signals)
  - Power-path rail stitching (Type-C + LiPo -> SS34 OR-ing -> VSYS -> 2A SY8089 + Class-D amp)
  - Single shared I2C pull-up guard (R004) + automatic 2/4/6-layer recommendation
  - Full escape hatch via `extra_parts`, `extra_nets`, `extra_gpio`, `nc_pins`, and `silkscreen_labels`
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


# Verified safe physical-pin -> GPIO pools (excluding Strapping, USB D+/D-, Octal PSRAM 35-37, UART0)
MCU_GPIO_POOLS: Dict[str, Dict[str, Any]] = {
    "esp32s3": {
        "core_block": "esp32s3_core",
        "lcsc": "C2913202",
        "safe_pins": [
            ("4", "GPIO4"), ("5", "GPIO5"), ("6", "GPIO6"), ("7", "GPIO7"),
            ("8", "GPIO15"), ("9", "GPIO16"), ("10", "GPIO17"), ("11", "GPIO18"),
            ("12", "GPIO8"), ("17", "GPIO9"), ("18", "GPIO10"), ("19", "GPIO11"),
            ("20", "GPIO12"), ("21", "GPIO13"), ("22", "GPIO14"), ("23", "GPIO21"),
            ("24", "GPIO47"), ("25", "GPIO48"), ("31", "GPIO38"), ("32", "GPIO39"),
            ("33", "GPIO40"), ("34", "GPIO41"), ("35", "GPIO42"), ("38", "GPIO2"),
            ("39", "GPIO1"),
        ],
        "uart_pins": [("37", "GPIO43"), ("36", "GPIO44")],
        "adc1_gpios": {"GPIO1", "GPIO2", "GPIO4", "GPIO5", "GPIO6", "GPIO7", "GPIO8", "GPIO9", "GPIO10"},
    },
    "esp32c3": {
        "core_block": "esp32c3_core",
        "lcsc": "C2934560",
        "safe_pins": [
            ("3", "GPIO4"), ("4", "GPIO5"), ("5", "GPIO6"), ("6", "GPIO7"),
            ("10", "GPIO10"), ("15", "GPIO3"), ("17", "GPIO1"), ("18", "GPIO0"),
        ],
        "uart_pins": [("12", "GPIO21"), ("11", "GPIO20")],
        "adc1_gpios": {"GPIO0", "GPIO1", "GPIO3", "GPIO4"},
    },
}

MODULE_CATALOG: Dict[str, str] = {
    "w5500": "WIZnet W5500 SPI Ethernet + HR911105A MagJack (6 GPIOs)",
    "rs485_iso": "Isolated RS485 B0505S + CA-IS3082WX + 3P Terminal (3 GPIOs)",
    "rs485": "Non-isolated SP3485EN RS485 + 3P Terminal (3 GPIOs)",
    "spi_display": "8-pin 2.54mm SPI TFT/LCD Display Header + BL MOSFET (6 GPIOs)",
    "audio_spk": "NS4168 3W I2S Class-D Audio Amp + PH2.0-2P Speaker Jack (4 GPIOs)",
    "tf_card": "TF-01A MicroSD SPI Card Slot + 10k CS Pull-up (4 GPIOs)",
    "oled_i2c": "4-pin 2.54mm I2C OLED Header (3V3/GND/SCL/SDA + shared 4.7k pull-ups, 2 GPIOs)",
    "i2c_hdr": "4-pin 2.54mm I2C Sensor Expansion Header (shares board I2C bus, 2 GPIOs)",
    "uart_hdr": "4-pin 2.54mm UART Debug/Expansion Header (3V3/GND/TX/RX, 2 GPIOs)",
    "buzzer": "MLT-5020 SMD Buzzer + S8050 NPN Low-Side Driver + 1k Base Resistor (1 GPIO)",
    "button": "Tactile Push Button + 10k Pull-up (supports button*N, 1 GPIO each)",
    "led": "0603 Green Status LED + 1k Resistor (supports led*N, 1 GPIO each)",
    "touch_hdr": "3-pin 2.54mm Capacitive Touch Pad Header (T1/T2/GND, 2 GPIOs)",
}

MODULE_ALIASES: Dict[str, str] = {
    "ethernet": "w5500",
    "eth": "w5500",
    "w5500_magjack": "w5500",
    "rs485_noniso": "rs485",
    "tft": "spi_display",
    "lcd": "spi_display",
    "spi_display_hdr": "spi_display",
    "speaker": "audio_spk",
    "ns4168": "audio_spk",
    "audio_ns4168_spk": "audio_spk",
    "microsd": "tf_card",
    "sd": "tf_card",
    "tf": "tf_card",
    "tf_card_spi": "tf_card",
    "oled": "oled_i2c",
    "oled_0.96": "oled_i2c",
    "i2c": "i2c_hdr",
    "uart": "uart_hdr",
    "key": "button",
    "btn": "button",
    "touch": "touch_hdr",
}

POWER_ALIASES: Dict[str, str] = {
    "usb": "typec",
    "usb_c": "typec",
    "type_c": "typec",
    "typec_5v_cc": "typec",
    "battery": "lipo",
    "tp4056": "lipo",
    "tp4056_dw01_lipo": "lipo",
    "24v": "buck_24v",
    "buck_24v_5v": "buck_24v",
    "sy8089": "buck_3v3",
    "buck_5v_3v3": "buck_3v3",
    "buck_5v_3v3_sy8089": "buck_3v3",
    "ldo": "ldo_3v3",
    "ams1117": "ldo_3v3",
    "ldo_5v_3v3": "ldo_3v3",
}


class _GpioAllocator:
    """Deterministic zero-conflict physical-pin & GPIO allocator for ESP32-S3 / ESP32-C3."""

    def __init__(self, mcu_key: str) -> None:
        meta = MCU_GPIO_POOLS[mcu_key]
        self.safe_pins: List[Tuple[str, str]] = list(meta["safe_pins"])
        self.uart_pins: List[Tuple[str, str]] = list(meta["uart_pins"])
        self.adc1_gpios: set = set(meta["adc1_gpios"])
        self.gpio_to_pin: Dict[str, str] = {g: p for p, g in self.safe_pins + self.uart_pins}
        self.pin_to_gpio: Dict[str, str] = {p: g for p, g in self.safe_pins + self.uart_pins}
        self.used_pins: set = set()
        self.pin_map: Dict[str, str] = {}  # physical_pin -> net_name
        self.net_map: Dict[str, Dict[str, str]] = {}  # net_name -> {pin, gpio}

    def reserve_explicit(self, net_name: str, gpio_or_pin: str) -> str:
        """Reserve an explicit GPIO (e.g. 'GPIO12' / 'IO12') or physical pin number for net_name."""
        tok = str(gpio_or_pin).strip().upper()
        if tok.startswith("IO") and tok[2:].isdigit():
            tok = f"GPIO{tok[2:]}"
        if tok in self.gpio_to_pin:
            pin = self.gpio_to_pin[tok]
            gpio = tok
        elif tok in self.pin_to_gpio:
            pin = tok
            gpio = self.pin_to_gpio[tok]
        else:
            raise ValueError(f"Requested GPIO/pin {gpio_or_pin!r} for net {net_name!r} is unavailable or reserved (Strapping/USB/PSRAM).")
        if pin in self.used_pins:
            raise ValueError(f"GPIO/pin collision: {gpio} (pin {pin}) already assigned to {self.pin_map[pin]!r}, cannot assign to {net_name!r}.")
        self.used_pins.add(pin)
        self.pin_map[pin] = net_name
        self.net_map[net_name] = {"pin": pin, "gpio": gpio}
        return pin

    def allocate(self, net_name: str, *, prefer_adc1: bool = False, prefer_uart: bool = False) -> str:
        """Allocate next free safe physical pin for net_name (reusing same pin if net_name already allocated)."""
        if net_name in self.net_map:
            return self.net_map[net_name]["pin"]
        pool: List[Tuple[str, str]] = []
        if prefer_uart:
            pool.extend(self.uart_pins)
        if prefer_adc1:
            pool.extend([pair for pair in self.safe_pins if pair[1] in self.adc1_gpios])
        pool.extend(self.safe_pins)
        if not prefer_uart:
            pool.extend(self.uart_pins)
        for pin, gpio in pool:
            if pin not in self.used_pins:
                self.used_pins.add(pin)
                self.pin_map[pin] = net_name
                self.net_map[net_name] = {"pin": pin, "gpio": gpio}
                return pin
        raise ValueError(f"Out of free safe GPIOs on MCU when allocating net {net_name!r} (already allocated {len(self.used_pins)} signals).")


ALLOWED_INTENT_KEYS = {
    "project_name",
    "board_title",
    "mcu",
    "power",
    "modules",
    "layers",
    "width_mm",
    "height_mm",
    "assembly_mode",
    "extra_parts",
    "extra_nets",
    "extra_groups",
    "extra_gpio",
    "nc_pins",
    "silkscreen_labels",
    "requirements",
}


def _parse_power_specs(raw_power: Any, normalizations: Optional[List[str]] = None) -> List[str]:
    if raw_power is None:
        return ["typec"]
    if isinstance(raw_power, str):
        items = [t.strip() for t in re.split(r"[,+\s]+", raw_power) if t.strip()]
        if normalizations is not None:
            normalizations.append(f"power {raw_power!r} -> {items}")
    elif isinstance(raw_power, list):
        items = list(raw_power)
    else:
        raise ValueError(f"Invalid 'power' type ({type(raw_power).__name__}); expected list or string like 'typec+lipo'.")
    out: List[str] = []
    valid_power = ("typec", "lipo", "buck_24v", "buck_3v3", "ldo_3v3")
    for it in items:
        norm = str(it).strip().lower().replace("-", "_")
        norm = POWER_ALIASES.get(norm, norm)
        if norm not in valid_power:
            close = difflib.get_close_matches(norm, list(valid_power) + list(POWER_ALIASES), n=2, cutoff=0.6)
            hint = f" Did you mean {close[0]!r}?" if close else ""
            raise ValueError(f"Unknown power option {it!r}.{hint} Supported: {', '.join(valid_power)}.")
        if norm not in out:
            out.append(norm)
    return out or ["typec"]


def _parse_module_specs(raw_modules: Any, normalizations: Optional[List[str]] = None) -> List[Tuple[str, int]]:
    if raw_modules is None:
        return []
    if isinstance(raw_modules, str):
        raw_list = [t.strip() for t in re.split(r"[,+]+", raw_modules) if t.strip()]
        if normalizations is not None:
            normalizations.append(f"modules {raw_modules!r} -> {raw_list}")
    elif isinstance(raw_modules, list):
        raw_list = list(raw_modules)
    else:
        raise ValueError(f"Invalid 'modules' type ({type(raw_modules).__name__}); expected list of module names.")
    out: List[Tuple[str, int]] = []
    all_known = sorted(set(MODULE_CATALOG) | set(MODULE_ALIASES))
    for raw in raw_list:
        s = str(raw).strip().lower().replace("-", "_")
        if not s:
            continue
        m = re.match(r"^([a-z0-9_.]+)\s*\*\s*(-?\d+)$", s)
        if m:
            base, count = m.group(1), int(m.group(2))
            if count < 1 or count > 16:
                raise ValueError(f"Invalid module count {count} in {raw!r}; count must be between 1 and 16.")
        else:
            base, count = s, 1
        norm = MODULE_ALIASES.get(base, base)
        if norm not in MODULE_CATALOG:
            close = difflib.get_close_matches(base, all_known, n=2, cutoff=0.6)
            close_hint = f" Did you mean {close[0]!r}?" if close else ""
            raise ValueError(
                f"Unknown built-in module {raw!r}.{close_hint} Available built-in modules: {sorted(MODULE_CATALOG)}. "
                f"For custom/unlisted ICs (e.g. sht30/bme280/mpu6050), inspect the real LCSC symbol via "
                f"`python scripts/eda_bridge.py inspect-parts --parts {base}` and attach it using "
                f"`extra_parts` + `extra_nets` + `extra_gpio` in intent.json!"
            )
        out.append((norm, count))
    return out


def _parse_layers_spec(raw_layers: Any, normalizations: Optional[List[str]] = None) -> Any:
    """Validate and safely coerce layers: returns 2, 4, 6, or 'auto'. Never silently downgrades invalid integers like 3!"""
    if raw_layers is None:
        return "auto"
    if isinstance(raw_layers, bool):
        raise ValueError(f"Invalid layers={raw_layers!r}; supported values are 2, 4, 6, or 'auto'.")
    if isinstance(raw_layers, int):
        if raw_layers in (2, 4, 6):
            return raw_layers
        raise ValueError(f"Invalid layers={raw_layers}; supported PCB copper layer counts are 2, 4, 6, or 'auto'.")
    if isinstance(raw_layers, str):
        s = raw_layers.strip().lower()
        if s in ("", "auto"):
            return "auto"
        m = re.match(r"^(\d+)\s*l?$", s)
        if m:
            val = int(m.group(1))
            if val in (2, 4, 6):
                if normalizations is not None:
                    normalizations.append(f"layers {raw_layers!r} -> {val}")
                return val
            raise ValueError(f"Invalid layers={raw_layers!r}; supported PCB copper layer counts are 2, 4, 6, or 'auto'.")
    raise ValueError(f"Invalid layers={raw_layers!r}; supported PCB copper layer counts are 2, 4, 6, or 'auto'.")


def _validate_intent_schema(intent: Dict[str, Any], normalizations: List[str]) -> Tuple[Optional[float], Optional[float]]:
    """Catch typos in top-level keys (e.g. 'moduels' instead of 'modules') and partial dimensions before composing!"""
    if not isinstance(intent, dict):
        raise ValueError(f"Intent must be a JSON object, got {type(intent).__name__}.")
    unknown_keys = [k for k in intent.keys() if k not in ALLOWED_INTENT_KEYS]
    if unknown_keys:
        hints = []
        for uk in unknown_keys:
            close = difflib.get_close_matches(str(uk), sorted(ALLOWED_INTENT_KEYS), n=1, cutoff=0.55)
            hints.append(f"{uk!r} (did you mean {close[0]!r}?)" if close else repr(uk))
        raise ValueError(
            f"Unknown intent.json field(s): {', '.join(hints)}. Allowed fields: {sorted(ALLOWED_INTENT_KEYS)}."
        )
    has_w = intent.get("width_mm") is not None
    has_h = intent.get("height_mm") is not None
    if has_w != has_h:
        raise ValueError(
            "Both 'width_mm' and 'height_mm' must be specified together (or omit both to let ESP32-Forge auto-size compactly)."
        )
    w_mm: Optional[float] = None
    h_mm: Optional[float] = None
    if has_w and has_h:
        try:
            w_mm = float(intent["width_mm"])
            h_mm = float(intent["height_mm"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid width_mm/height_mm: {exc}") from exc
        if isinstance(intent["width_mm"], str) or isinstance(intent["height_mm"], str):
            normalizations.append(f"dimensions -> {w_mm}x{h_mm}mm")
        if w_mm < 20.0 or h_mm < 20.0:
            raise ValueError(f"Board size {w_mm}x{h_mm}mm is too small (minimum 20x20mm).")
    return w_mm, h_mm


def compose_circuit_from_intent(intent: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Compile a ~15-line declarative board intent into a complete verified circuit.json + allocation report."""
    normalizations: List[str] = []
    w_mm, h_mm = _validate_intent_schema(intent, normalizations)
    project_name = str(intent.get("project_name") or "ESP32-Board").strip()
    mcu_raw = str(intent.get("mcu") or "esp32s3").strip().lower().replace("-", "").replace("_", "")
    if mcu_raw not in MCU_GPIO_POOLS:
        close = difflib.get_close_matches(mcu_raw, sorted(MCU_GPIO_POOLS), n=1, cutoff=0.5)
        hint = f" Did you mean {close[0]!r}?" if close else ""
        raise ValueError(f"Unsupported mcu {intent.get('mcu')!r}.{hint} Supported: {sorted(MCU_GPIO_POOLS)}")
    if intent.get("mcu") and str(intent.get("mcu")).strip() != mcu_raw:
        normalizations.append(f"mcu {intent.get('mcu')!r} -> {mcu_raw!r}")
    mcu_meta = MCU_GPIO_POOLS[mcu_raw]
    alloc = _GpioAllocator(mcu_raw)

    parsed_layers = _parse_layers_spec(intent.get("layers", "auto"), normalizations)
    power_list = _parse_power_specs(intent.get("power"), normalizations)
    mod_list = _parse_module_specs(intent.get("modules"), normalizations)
    mod_names = {m for m, _ in mod_list}

    # Reserve any user-pinned extra_gpio first so auto-allocation never collides with explicit requests
    extra_gpio_raw = intent.get("extra_gpio") or {}
    auto_extra_nets: List[str] = []
    if isinstance(extra_gpio_raw, dict):
        for net_n, spec in extra_gpio_raw.items():
            s_val = str(spec or "auto").strip()
            if s_val.lower() in ("auto", "adc", "uart"):
                auto_extra_nets.append((str(net_n).strip(), s_val.lower()))
            else:
                alloc.reserve_explicit(str(net_n).strip(), s_val)

    uses: List[Dict[str, Any]] = []
    parts: List[Dict[str, Any]] = []
    nets: Dict[str, List[List[str]]] = {}
    groups: Dict[str, str] = {"MCU": f"{mcu_raw.upper()} 主控核心"}
    silk_labels: Dict[str, str] = dict(intent.get("silkscreen_labels") or {})

    def _add_net(net_name: str, ref: str, pin: str) -> None:
        bucket = nets.setdefault(net_name, [])
        ep = [ref, str(pin)]
        if ep not in bucket:
            bucket.append(ep)

    # 1. Core MCU block (populated with alloc.pin_map at the end)
    mcu_use: Dict[str, Any] = {"block": mcu_meta["core_block"], "group": "MCU", "gpio": {}}
    uses.append(mcu_use)

    # 2. Power architecture stitching
    has_typec = "typec" in power_list
    has_lipo = "lipo" in power_list
    has_24v = "buck_24v" in power_list
    heavy_3v3_load = bool(mod_names & {"w5500", "spi_display", "audio_spk", "tf_card"})
    use_buck_3v3 = ("buck_3v3" in power_list) or (heavy_3v3_load and "ldo_3v3" not in power_list)

    if has_typec:
        uses.append({"block": "typec_5v_cc", "group": "USB"})
        groups["USB"] = "USB-C 供电与烧录"
    if has_lipo:
        uses.append({"block": "tp4056_dw01_lipo", "group": "CHARGE"})
        groups["CHARGE"] = "锂电充电与保护"
    if has_24v:
        uses.append({"block": "buck_24v_5v", "group": "PWR_24V"})
        groups["PWR_24V"] = "24V 转 5V 降压"

    # Determine primary 5V/VSYS bus feeding 3.3V regulator & 5V peripherals
    if has_typec and has_lipo:
        uses.append({"block": "power_path_or_5v", "group": "PWR_MUX"})
        groups["PWR_MUX"] = "电源路径自动切换"
        sys_rail = "VSYS"
    elif has_24v:
        sys_rail = "+5V"
    elif has_lipo:
        sys_rail = "VBAT_SW"
    else:
        sys_rail = "VBUS"

    if use_buck_3v3:
        uses.append({"block": "buck_5v_3v3_sy8089", "group": "PWR_3V3", "ports": {"VIN": sys_rail, "3V3": "+3V3"}})
        groups["PWR_3V3"] = "3.3V 2A 同步降压"
    else:
        uses.append({"block": "ldo_5v_3v3", "group": "PWR_3V3", "ports": {"VIN": sys_rail, "VOUT": "+3V3"}})
        groups["PWR_3V3"] = "3.3V 线性稳压"

    # 3. High-level peripheral modules & deterministic GPIO allocation
    i2c_pullups_added = False
    shared_spi_bus = ("spi_display" in mod_names and "tf_card" in mod_names and mcu_raw == "esp32c3")
    btn_idx = 0
    led_idx = 0
    hdr_idx = 0

    def _ensure_i2c_bus() -> None:
        nonlocal i2c_pullups_added
        alloc.allocate("I2C_SCL")
        alloc.allocate("I2C_SDA")
        if not i2c_pullups_added:
            groups.setdefault("I2C", "I2C 外设总线")
            parts.append({"ref": "R_I2C_SCL", "part": "4.7k_0603", "group": "I2C", "role": "pull_array"})
            parts.append({"ref": "R_I2C_SDA", "part": "4.7k_0603", "group": "I2C", "role": "pull_array"})
            _add_net("+3V3", "R_I2C_SCL", "1")
            _add_net("I2C_SCL", "R_I2C_SCL", "2")
            _add_net("+3V3", "R_I2C_SDA", "1")
            _add_net("I2C_SDA", "R_I2C_SDA", "2")
            i2c_pullups_added = True

    for mod, count in mod_list:
        if mod == "w5500":
            for sig in ("ETH_SCK", "ETH_MOSI", "ETH_MISO", "ETH_CS", "ETH_RST", "ETH_INT"):
                alloc.allocate(sig)
            uses.append({"block": "w5500_magjack", "group": "ETH"})
            groups["ETH"] = "W5500 百兆以太网"
        elif mod == "rs485_iso":
            for sig in ("RS485_RX", "RS485_TX", "RS485_DE"):
                alloc.allocate(sig)
            uses.append({"block": "rs485_iso", "group": "RS485", "ports": {"5V": sys_rail, "3V3": "+3V3"}})
            groups["RS485"] = "隔离 RS485 通信"
        elif mod == "rs485":
            for sig in ("RS485_RX", "RS485_TX", "RS485_DE"):
                alloc.allocate(sig)
            uses.append({"block": "rs485_noniso", "group": "RS485"})
            groups["RS485"] = "RS485 通信"
        elif mod == "spi_display":
            sck_n = "SPI_SCK" if shared_spi_bus else "LCD_SCK"
            mosi_n = "SPI_MOSI" if shared_spi_bus else "LCD_MOSI"
            for sig in (sck_n, mosi_n, "LCD_RST", "LCD_DC", "LCD_CS", "LCD_BL"):
                alloc.allocate(sig)
            uses.append({
                "block": "spi_display_hdr",
                "group": "DISPLAY",
                "ports": {"SCK": sck_n, "MOSI": mosi_n},
            })
            groups["DISPLAY"] = "SPI LCD 显示接口"
        elif mod == "audio_spk":
            for sig in ("I2S_BCLK", "I2S_LRCK", "I2S_DOUT", "AMP_CTRL"):
                alloc.allocate(sig)
            uses.append({"block": "audio_ns4168_spk", "group": "AUDIO", "ports": {"VDD": sys_rail}})
            groups["AUDIO"] = "I2S 3W 音频功放"
        elif mod == "tf_card":
            for sig in ("SPI_SCK", "SPI_MOSI", "SPI_MISO", "SD_CS"):
                alloc.allocate(sig)
            uses.append({"block": "tf_card_spi", "group": "STORAGE"})
            groups["STORAGE"] = "MicroSD 存储卡"
        elif mod in ("oled_i2c", "i2c_hdr"):
            _ensure_i2c_bus()
            for _ in range(count):
                hdr_idx += 1
                ref_h = "J_OLED" if (mod == "oled_i2c" and hdr_idx == 1) else f"J_I2C{hdr_idx}"
                parts.append({"ref": ref_h, "part": "hdr_1x4", "group": "I2C", "edge": "right", "role": "edge_conn"})
                _add_net("+3V3", ref_h, "1")
                _add_net("GND", ref_h, "2")
                _add_net("I2C_SCL", ref_h, "3")
                _add_net("I2C_SDA", ref_h, "4")
                silk_labels.setdefault(ref_h, "OLED I2C" if mod == "oled_i2c" else "I2C")
        elif mod == "uart_hdr":
            alloc.allocate("UART_TX", prefer_uart=True)
            alloc.allocate("UART_RX", prefer_uart=True)
            groups.setdefault("UART", "UART 调试接口")
            ref_u = "J_UART"
            parts.append({"ref": ref_u, "part": "hdr_1x4", "group": "UART", "edge": "left", "role": "edge_conn"})
            _add_net("+3V3", ref_u, "1")
            _add_net("GND", ref_u, "2")
            _add_net("UART_TX", ref_u, "3")
            _add_net("UART_RX", ref_u, "4")
            silk_labels.setdefault(ref_u, "UART")
        elif mod == "buzzer":
            alloc.allocate("BUZZER_PWM")
            groups.setdefault("AUDIO", "声光提示")
            parts.extend([
                {"ref": "BZ1", "part": "buzzer_smd", "group": "AUDIO"},
                {"ref": "Q_BZ", "part": "s8050", "group": "AUDIO", "near": "BZ1"},
                {"ref": "R_BZ", "part": "1k_0603", "group": "AUDIO", "near": "Q_BZ", "role": "series"},
            ])
            _add_net("+3V3", "BZ1", "1")
            _add_net("BZ_DRV", "BZ1", "2")
            _add_net("BZ_DRV", "Q_BZ", "3")
            _add_net("GND", "Q_BZ", "2")
            _add_net("BZ_BASE", "Q_BZ", "1")
            _add_net("BZ_BASE", "R_BZ", "2")
            _add_net("BUZZER_PWM", "R_BZ", "1")
        elif mod == "button":
            groups.setdefault("UI", "按键与指示灯")
            for _ in range(count):
                btn_idx += 1
                sig = f"KEY{btn_idx}"
                alloc.allocate(sig)
                sw_ref = f"SW_K{btn_idx}"
                r_ref = f"R_K{btn_idx}"
                parts.append({"ref": sw_ref, "part": "tact_sw", "group": "UI", "edge": "right", "role": "edge_conn"})
                parts.append({"ref": r_ref, "part": "10k_0603", "group": "UI", "near": sw_ref, "role": "pull_array"})
                _add_net("+3V3", r_ref, "1")
                _add_net(sig, r_ref, "2")
                _add_net(sig, sw_ref, "1")
                _add_net("GND", sw_ref, "3")
                silk_labels.setdefault(sw_ref, f"KEY{btn_idx}")
        elif mod == "led":
            groups.setdefault("UI", "按键与指示灯")
            for _ in range(count):
                led_idx += 1
                sig = f"LED_IO{led_idx}"
                alloc.allocate(sig)
                d_ref = f"LED_U{led_idx}"
                r_ref = f"R_LED_U{led_idx}"
                # Verified C72043 Green LED polarity: 1=C(Cathode -> GND), 2=A(Anode <- R <- GPIO)
                parts.append({"ref": d_ref, "part": "led_green_0603", "group": "UI"})
                parts.append({"ref": r_ref, "part": "1k_0603", "group": "UI", "near": d_ref, "role": "series"})
                _add_net(sig, r_ref, "1")
                _add_net(f"LED_A{led_idx}", r_ref, "2")
                _add_net(f"LED_A{led_idx}", d_ref, "2")
                _add_net("GND", d_ref, "1")
                silk_labels.setdefault(d_ref, f"L{led_idx}")
        elif mod == "touch_hdr":
            alloc.allocate("TOUCH1")
            alloc.allocate("TOUCH2")
            groups.setdefault("TOUCH", "触摸按键扩展")
            parts.append({"ref": "J_TOUCH", "part": "hdr_1x3", "group": "TOUCH", "edge": "left", "role": "edge_conn"})
            _add_net("TOUCH1", "J_TOUCH", "1")
            _add_net("TOUCH2", "J_TOUCH", "2")
            _add_net("GND", "J_TOUCH", "3")
            silk_labels.setdefault("J_TOUCH", "TOUCH")

    # 4. Auto-allocate any extra_gpio nets requested for custom user parts
    for net_n, mode_g in auto_extra_nets:
        alloc.allocate(net_n, prefer_adc1=(mode_g == "adc"), prefer_uart=(mode_g == "uart"))

    # Merge optional custom parts / nets / groups / nc_pins
    for gk, gv in (intent.get("extra_groups") or {}).items():
        groups[str(gk)] = str(gv)
    for ep in (intent.get("extra_parts") or []):
        parts.append(dict(ep))
    for enet, endpoints in (intent.get("extra_nets") or {}).items():
        for pair in (endpoints or []):
            if len(pair) >= 2:
                _add_net(str(enet), str(pair[0]), str(pair[1]))

    # Bind finalized physical-pin map onto MCU core block
    mcu_use["gpio"] = dict(alloc.pin_map)

    # Resolve layer count ("auto" vs validated 2/4/6)
    if isinstance(parsed_layers, int) and parsed_layers in (2, 4, 6):
        layers = parsed_layers
    else:
        from subcircuits import expand_circuit_blocks  # noqa: E402

        est_expanded = expand_circuit_blocks({"uses": uses, "parts": parts, "nets": nets})
        est_parts = len(est_expanded.get("parts") or [])
        est_nets = len(est_expanded.get("nets") or [])
        if est_parts >= 60 or est_nets >= 55:
            layers = 6
        elif est_parts >= 28 or est_nets >= 25 or bool(mod_names & {"w5500", "rs485_iso", "audio_spk", "spi_display"}):
            layers = 4
        else:
            layers = 2

    circuit: Dict[str, Any] = {
        "project_name": project_name,
        "board_title": str(intent.get("board_title") or project_name).strip(),
        "layers": layers,
        "assembly_mode": str(intent.get("assembly_mode") or "discrete_smt"),
        "groups": groups,
        "uses": uses,
        "parts": parts,
        "nets": nets,
        "silkscreen_labels": silk_labels,
    }
    if w_mm is not None and h_mm is not None:
        circuit["width_mm"] = w_mm
        circuit["height_mm"] = h_mm
    if intent.get("nc_pins"):
        circuit["nc_pins"] = list(intent["nc_pins"])

    report = {
        "project_name": project_name,
        "mcu": mcu_raw,
        "power_rail": sys_rail,
        "layers": layers,
        "selected_blocks": [u["block"] for u in uses],
        "gpio_count": len(alloc.net_map),
        "gpio_assignments": alloc.net_map,
        "normalizations": normalizations,
    }
    return circuit, report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="High-Level Declarative Board Composer (intent.json -> circuit.json)")
    parser.add_argument("--intent", help="Path to compact intent.json")
    parser.add_argument("--out", help="Output path for generated hardware/circuit.json")
    parser.add_argument("--list-modules", action="store_true", help="List all supported high-level modules and MCUs")
    args = parser.parse_args(argv)

    if args.list_modules:
        print(
            json.dumps(
                {
                    "ok": True,
                    "mcus": sorted(MCU_GPIO_POOLS),
                    "power_options": ["typec", "lipo", "buck_24v", "buck_3v3", "ldo_3v3"],
                    "modules": MODULE_CATALOG,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not args.intent:
        parser.error("--intent is required unless --list-modules is specified")
    intent = json.loads(Path(args.intent).read_text(encoding="utf-8-sig"))
    circuit, report = compose_circuit_from_intent(intent)
    if args.out:
        out_p = Path(args.out).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(circuit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["circuit_out"] = str(out_p)
    print(json.dumps({"ok": True, **report}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
