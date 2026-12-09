#!/usr/bin/env python3
"""Deterministic ESP32 & Module Hardware Rule Validator (Zero-Hallucination Guard).

Checks:
- R001: MCU must belong to ESP32 family
- R002: Hard-block 220V AC mains / >24V unsafe high voltage
- R003: Duplicate GPIO assignment across non-shared buses
- R004: ESP32 Strapping pin conflict
- R005: Flash / Octal PSRAM reserved pin conflict
- R006: ADC2 conflict when Wi-Fi is enabled
- R007: Input-only pin used for output/bus/pwm
- R008: USB Type-C 5V missing independent 5.1k CC1/CC2 pulldowns
- R009: 3.3V LDO current capacity vs MCU + peripheral load + Wi-Fi TX headroom
- R010: Double 3.3V LDO rail conflict (ready-made board outputting 3V3 + onboard LDO)
- R011: Duplicate I2C device address on the same bus
- R012: Duplicate I2C pull-up warning when onboard pullups and module pullups coexist
- R013: Zero-hallucination datasheet & module pin-order verification gate
- R014: BOM out-of-stock part detection
- R015: PCB antenna keepout & layer count checks
- R016: Beginner-friendly ESP32 auto-download circuit & exact BOOT pin verification
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
PIN_RULES_PATH = ROOT / "references" / "esp32_pin_constraints.json"
MODULE_FP_PATH = ROOT / "references" / "module_footprints.json"


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_hardware(
    arch: Dict[str, Any],
    pinmap: Dict[str, Any],
    bom: Optional[Dict[str, Any]] = None,
    board: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    pin_rules = load_json(PIN_RULES_PATH)["families"]
    module_db = load_json(MODULE_FP_PATH)["modules"]

    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    def add_err(code: str, message: str, fix_hint: str) -> None:
        errors.append({"code": code, "severity": "ERROR", "message": message, "fix_hint": fix_hint})

    def add_warn(code: str, message: str, fix_hint: str) -> None:
        warnings.append({"code": code, "severity": "WARNING", "message": message, "fix_hint": fix_hint})

    # R001: ESP32 family lock
    mcu = arch.get("mcu", {})
    family = mcu.get("family", "")
    if family not in pin_rules:
        add_err(
            "R001",
            f"Unsupported MCU family '{family}'. This skill exclusively supports ESP32 series.",
            f"Select one of: {', '.join(pin_rules.keys())}",
        )
        return {"passed": False, "error_count": len(errors), "warning_count": 0, "errors": errors, "warnings": warnings}

    if pinmap.get("mcu_family") != family:
        add_err(
            "R001",
            f"MCU family mismatch between architecture ({family}) and pinmap ({pinmap.get('mcu_family')}).",
            "Synchronize spec/architecture.json and spec/pinmap.json.",
        )

    fam_rule = pin_rules[family]

    # R002: High-voltage / 220V AC mains hard block
    power = arch.get("power", {})
    input_type = str(power.get("input_type", "")).lower()
    input_v = float(power.get("input_voltage_v", 0))
    if input_type == "ac_mains_220v" or input_v > 24.0:
        add_err(
            "R002",
            f"Unsafe high-voltage input detected ({input_type}, {input_v}V). Direct 220V AC / >24V circuits are strictly prohibited.",
            "Replace with isolated 5V/12V DC adapter or external certified smart relay module.",
        )

    for blk in arch.get("blocks", []):
        b_name = str(blk.get("name", ""))
        b_v = float(blk.get("voltage_v", 0))
        if b_v > 24.0 or "220v" in b_name.lower() or "市电" in b_name:
            add_err(
                "R002",
                f"Block '{blk.get('id')}' ({b_name}, {b_v}V) violates low-voltage safety boundary.",
                "Remove direct AC mains/high-voltage path and use isolated low-voltage control.",
            )

    # R008: USB Type-C CC pulldown check
    if input_type == "usb_typec_5v" and not power.get("typec_cc_pulldown_5k1", False):
        add_err(
            "R008",
            "USB Type-C 5V input is missing independent 5.1kΩ CC1/CC2 pulldown resistors.",
            "Add two separate 5.1kΩ resistors from CC1 and CC2 to GND so USB-C to USB-C cables supply 5V.",
        )

    # R009 & R010: Power budget & Double 3.3V LDO conflict
    blocks = arch.get("blocks", [])
    periph_3v3_ma = sum(float(b.get("max_current_ma", 0)) for b in blocks if float(b.get("voltage_v", 3.3)) <= 3.6)
    mcu_wifi_peak_ma = 350.0 if arch.get("wifi_enabled", True) else 150.0
    required_3v3_ma = max(float(fam_rule["min_ldo_current_ma"]), periph_3v3_ma + mcu_wifi_peak_ma)
    rail_ldo_ma = float(power.get("rail_3v3_ldo_ma", 0))
    if rail_ldo_ma < required_3v3_ma:
        add_err(
            "R009",
            f"3.3V power rail capacity ({rail_ldo_ma}mA) is below required peak budget ({required_3v3_ma:.0f}mA).",
            f"Upgrade LDO/DC-DC to >= {max(int(required_3v3_ma), fam_rule['recommended_ldo_current_ma'])}mA (e.g., ME6217/SY8089/RT9013/AMS1117-3.3).",
        )

    # Check double LDO conflict
    module_3v3_sources = []
    if mcu.get("integration_type") in {"module_header", "module_solder"}:
        # Ready-made ESP32 dev board plugged in? Check if it outputs 3.3V
        if mcu.get("outputs_3v3_rail", False) or "supermini" in str(mcu.get("model", "")).lower() or "devkit" in str(mcu.get("model", "")).lower():
            module_3v3_sources.append(mcu.get("model", "MCU devboard"))
    for b in blocks:
        mkey = b.get("module_key")
        mod_outputs_3v3 = bool(b.get("has_onboard_ldo_output_3v3", False))
        if mkey in module_db and module_db[mkey].get("outputs_3v3_rail", False):
            mod_outputs_3v3 = True
        if mod_outputs_3v3:
            module_3v3_sources.append(b.get("id", b.get("name", "module")))

    onboard_ldo_count = int(power.get("onboard_ldo_count", 1 if mcu.get("integration_type") in {"discrete_hand", "discrete_smt"} else 0))
    if module_3v3_sources and onboard_ldo_count > 0:
        add_err(
            "R010",
            f"Double 3.3V LDO rail conflict: onboard LDO(s)={onboard_ldo_count} coexist with module 3.3V output(s) {module_3v3_sources}.",
            "Remove duplicate onboard 3.3V LDO or isolate power rails with a diode/jumper.",
        )

    # PinMap checks: R003, R004, R005, R006, R007, R011
    signals = pinmap.get("signals", [])
    used_gpios = {s.get("gpio", "") for s in signals if s.get("gpio")}
    free_safe_gpios = [g for g in fam_rule["safe_gpio_pool"] if g not in used_gpios]
    safe_hint_list = ", ".join((free_safe_gpios or fam_rule["safe_gpio_pool"])[:6])
    gpio_map: Dict[str, List[Dict[str, Any]]] = {}
    i2c_addrs: Dict[str, List[str]] = {}
    has_octal_psram = bool(mcu.get("has_octal_psram", False))
    wifi_on = bool(arch.get("wifi_enabled", True))

    for sig in signals:
        gpio = sig.get("gpio", "")
        sname = sig.get("name", "")
        direction = sig.get("direction", "")
        bus_type = sig.get("bus_type", "")
        gpio_map.setdefault(gpio, []).append(sig)

        # R004: Strapping pin conflict
        if gpio in fam_rule["strapping_pins"] and bus_type != "usb" and not sig.get("allow_strapping_override", False):
            add_err(
                "R004",
                f"Signal '{sname}' ({sig.get('block_id')}) uses {family} strapping pin {gpio}, risking boot failure.",
                f"Reassign '{sname}' from {gpio} to a free safe GPIO: [{safe_hint_list}]",
            )

        # R005: Flash / PSRAM reserved pins
        if gpio in fam_rule["flash_reserved_pins"]:
            add_err(
                "R005",
                f"Signal '{sname}' uses internal SPI Flash reserved pin {gpio} on {family}.",
                f"Move '{sname}' off SPI Flash pin {gpio} to a free safe GPIO: [{safe_hint_list}]",
            )
        if has_octal_psram and gpio in fam_rule["psram_reserved_pins"]:
            add_err(
                "R005",
                f"Signal '{sname}' uses Octal PSRAM reserved pin {gpio} on {family}.",
                f"Move '{sname}' off Octal PSRAM pin {gpio} to a free safe GPIO: [{safe_hint_list}]",
            )

        # R006: ADC2 + Wi-Fi conflict
        if wifi_on and (direction == "adc" or bus_type == "adc") and gpio in fam_rule["adc2_pins"]:
            add_err(
                "R006",
                f"Analog signal '{sname}' uses ADC2 pin {gpio} while Wi-Fi is enabled (ADC2 unavailable during Wi-Fi).",
                "Move analog input to an ADC1-capable GPIO (e.g., GPIO1/GPIO2/GPIO4 on ESP32-S3 or GPIO0..4 on ESP32-C3).",
            )

        # R007: Input-only pin check
        if gpio in fam_rule["input_only_pins"] and direction in {"output", "pwm", "bidir", "bus"}:
            add_err(
                "R007",
                f"Signal '{sname}' drives input-only pin {gpio} on {family} as '{direction}'.",
                f"Reassign '{sname}' to an output-capable free safe GPIO: [{safe_hint_list}]",
            )

        # Collect I2C addresses
        if bus_type == "i2c" and sig.get("i2c_addr"):
            addr = str(sig["i2c_addr"]).lower()
            i2c_addrs.setdefault(addr, []).append(sig.get("block_id", sname))

    # R003: Duplicate GPIO conflicts (shared I2C SDA/SCL and SPI SCK/MOSI/MISO allowed)
    for gpio, sigs in gpio_map.items():
        if len(sigs) <= 1:
            continue
        bus_types = {s.get("bus_type") for s in sigs}
        # Allow shared I2C bus lines or shared SPI clock/data lines (not CS)
        is_shared_i2c = bus_types == {"i2c"} and all(any(k in s.get("name", "").upper() for k in ("SDA", "SCL")) for s in sigs)
        is_shared_spi = bus_types == {"spi"} and all(
            any(k in s.get("name", "").upper() for k in ("SCK", "CLK", "MOSI", "MISO")) and "CS" not in s.get("name", "").upper()
            for s in sigs
        )
        if not (is_shared_i2c or is_shared_spi):
            names = [f"{s.get('block_id')}:{s.get('name')}" for s in sigs]
            add_err(
                "R003",
                f"GPIO conflict on {gpio}: assigned to multiple incompatible signals {names}.",
                f"Keep one signal on {gpio} and reassign the other to a free safe GPIO: [{safe_hint_list}]",
            )

    # R011: Duplicate I2C addresses
    for addr, devs in i2c_addrs.items():
        unique_devs = sorted(set(devs))
        if len(unique_devs) > 1:
            add_err(
                "R011",
                f"I2C address collision at {addr} between blocks: {unique_devs}.",
                "Change I2C address jumper/pin or split onto a second I2C bus.",
            )

    # R012 & R013: Module pull-up check + Zero-hallucination datasheet & pin-order gate
    modules_with_pullup = []
    for blk in blocks:
        bid = blk.get("id", blk.get("name", "unknown"))
        itype = blk.get("integration_type", "")
        mkey = blk.get("module_key")

        if blk.get("datasheet_verified") is False:
            url = blk.get("product_url", "(未提供链接)")
            add_err(
                "R013",
                f"Block '{bid}' lacks verified technical documentation (datasheet_verified=false). Fabrication/guessing is prohibited.",
                f"Transition to WAIT_USER and provide product link ({url}) for the user to supply official datasheet/pinout.",
            )

        if itype in {"module_header", "module_solder"}:
            if blk.get("pin_order_verified") is False:
                add_err(
                    "R013",
                    f"Ready-made module '{bid}' ({itype}) has unverified pin order (pin_order_verified=false).",
                    "Verify exact pin order (e.g. GND-VCC-SCL-SDA vs VCC-GND-SCL-SDA) from seller documentation before drawing schematic.",
                )
            has_pu = bool(blk.get("has_i2c_pullup", False))
            if mkey in module_db and module_db[mkey].get("has_i2c_pullup", False):
                has_pu = True
            if has_pu:
                modules_with_pullup.append(bid)

    if pinmap.get("i2c_board_pullups_enabled", False) and modules_with_pullup:
        add_warn(
            "R012",
            f"Onboard I2C pull-ups enabled while module(s) {modules_with_pullup} already have internal pull-ups.",
            "Mark onboard I2C pull-up resistors as DNP (Do Not Populate) or verify parallel resistance >= 2.2kΩ.",
        )

    # R014: BOM stock, zero-hallucination & sourcing channel discipline (LCSC primary for onboard components)
    if bom:
        for item in bom.get("items", []):
            ref = item.get("ref", "?")
            itype = str(item.get("integration_type", ""))
            plat = str(item.get("source_platform", "")).lower()
            lcsc_part = str(item.get("lcsc_part", "")).strip()
            if item.get("stock_status") == "out_of_stock":
                add_err(
                    "R014",
                    f"BOM item {ref} ({item.get('name')}) is out_of_stock.",
                    "Replace with an in-stock LCSC part (prefer SMT Basic library) or verified alternative.",
                )
            if item.get("datasheet_verified") is False:
                add_err(
                    "R013",
                    f"BOM item {ref} ({item.get('name')}) lacks verified datasheet.",
                    f"Supply verified documentation via product link: {item.get('product_url', 'N/A')}",
                )
            if itype in {"discrete_smt", "discrete_hand"}:
                if plat and plat != "lcsc":
                    add_warn(
                        "R014",
                        f"Onboard component {ref} ({item.get('name')}) is sourced from '{plat}' instead of LCSC.",
                        "Source onboard discrete components primarily from LCSC with a verified Cxxxxxx part number so JLCEDA Pro provides standard symbol/footprint/3D/SMT directly.",
                    )
                elif not lcsc_part or not lcsc_part.upper().startswith("C"):
                    add_warn(
                        "R014",
                        f"Onboard component {ref} ({item.get('name')}) is missing an explicit LCSC Cxxxxxx part number.",
                        "Bind an in-stock LCSC Cxxxxxx part (prefer SMT Basic library) for seamless JLCEDA Pro schematic & PCB placement.",
                    )

    # R016: ESP32 Auto-Download circuit & exact BOOT pin verification (default ON for beginners)
    auto_dl = mcu.get("auto_download")
    beginner_mode = mcu.get("beginner_friendly", True)
    expected_boot_pin = fam_rule.get("boot_pin", "GPIO0")
    has_native_usb = bool(fam_rule.get("has_native_usb", False))

    if auto_dl is None:
        if not has_native_usb:
            add_warn(
                "R016",
                f"{family} lacks native USB and has no explicit auto_download circuit configured; beginners will struggle pressing BOOT+RST manually.",
                f"Enable auto_download with method='ch340c_dtr_rts' (CH340C + dual NPN DTR/RTS driving EN & {expected_boot_pin}).",
            )
    else:
        dl_enabled = bool(auto_dl.get("enabled", True))
        dl_method = str(auto_dl.get("method", fam_rule.get("auto_download_default", "native_usb_jtag")))
        dl_boot = auto_dl.get("boot_pin")
        if (not dl_enabled or dl_method == "manual_buttons_only") and beginner_mode:
            add_warn(
                "R016",
                f"Auto-download is disabled for beginner-friendly {family} design (manual BOOT+RST pressing required).",
                f"Enable auto_download (recommended default: '{fam_rule.get('auto_download_default')}' or 'ch340c_dtr_rts').",
            )
        if dl_enabled and dl_method in {"native_usb_jtag", "dual_usb_and_uart"} and not has_native_usb:
            add_err(
                "R016",
                f"{family} does NOT have native USB-JTAG; auto_download method '{dl_method}' is invalid.",
                f"Switch auto_download.method to 'ch340c_dtr_rts' (CH340C + DTR/RTS auto-reset circuit on UART0 + EN/{expected_boot_pin}).",
            )
        if dl_enabled and dl_boot and dl_boot != expected_boot_pin:
            add_err(
                "R016",
                f"Wrong auto-download BOOT pin '{dl_boot}' for {family}; true hardware BOOT pin is {expected_boot_pin}.",
                f"Connect auto-download BOOT transistor/button to {expected_boot_pin} (NOT {dl_boot}).",
            )
        if dl_enabled and auto_dl.get("en_rc_delay_verified") is False:
            add_err(
                "R016",
                f"Auto-download enabled on {family} without EN RC power-on delay (10kΩ + 100nF/1uF), risking unreliable auto-reset timing.",
                "Add 10kΩ pull-up + 100nF~1uF capacitor on CHIP_EN pin.",
            )

    # R016 BOM Guard: Hard-block PNP transistors (C2150 / SS8550 / S8550 / 2N3906) in auto-download Q1/Q2!
    if bom:
        pnp_parts = {"C2150", "SS8550", "S8550", "MMBT8550", "2N3906", "MMBT3906"}
        for item in bom.get("items", []):
            ref = str(item.get("ref", "")).upper()
            part = str(item.get("lcsc_part", "")).strip().upper()
            name_up = str(item.get("name", "")).upper()
            role_up = str(item.get("role", "")).upper()
            if ref.startswith("Q") and (
                part in pnp_parts
                or any(tok in name_up for tok in ("SS8550", "S8550", "MMBT8550", "2N3906", "PNP"))
            ):
                if "LOAD" not in role_up and "HIGH_SIDE" not in role_up and "PMOS" not in name_up:
                    add_err(
                        "R016",
                        f"Transistor {ref} uses PNP part '{part or name_up}' ({item.get('name')}); ESP32 DTR/RTS auto-download circuit REQUIRES NPN transistors!",
                        f"Replace {ref} with NPN SS8050-J3Y (LCSC C2149, SMT Basic) — do NOT confuse C2149 (SS8050 NPN) with C2150 (SS8550 PNP).",
                    )
            if part == "C84681" or "CH340C" in name_up:
                vcc_v = float(item.get("voltage_v", 3.3) or 3.3)
                if vcc_v >= 4.5:
                    add_warn(
                        "R016",
                        f"CH340C ({ref}) is configured at {vcc_v}V; 5V CH340C TXD drives 5V into 3.3V ESP32 RXD0 and requires a mandatory 100nF cap on V3 pin.",
                        "Prefer powering CH340C at 3.3V (tie both VCC and V3 to +3V3 with 100nF decoupling) for clean 3.3V logic levels with ESP32.",
                    )

    # R015: Board config & JLCPCB 10cm x 10cm free-prototype window checks
    if board:
        if not board.get("antenna_keepout_verified", False):
            add_err(
                "R015",
                "ESP32 RF antenna keep-out zone is not verified (copper pour/traces under antenna degrade Wi-Fi/BLE).",
                "Place ESP32 module antenna at board edge with full copper keep-out across all layers.",
            )
        if board.get("layers") not in {2, 4}:
            add_err(
                "R015",
                f"Unsupported board layer count: {board.get('layers')}.",
                "Use 2 layers (default/free-prototype eligible) or 4 layers for dense layouts.",
            )
        if board.get("color_silkscreen") and board.get("solder_mask_color") != "white":
            add_warn(
                "R015",
                "Color silkscreen enabled on non-white solder mask; JLCEDA color silkscreen looks best on white solder mask.",
                "Consider switching solder_mask_color to 'white' for optimal color fidelity.",
            )
        bw_check = float(board.get("width_mm", 0) or 0)
        bh_check = float(board.get("height_mm", 0) or 0)
        free_proto = bool(board.get("free_prototype_eligible", True))
        if bw_check > 0 and bh_check > 0:
            if free_proto and (bw_check > 100.0 or bh_check > 100.0):
                add_err(
                    "R015",
                    f"Board size ({bw_check}x{bh_check}mm) exceeds JLCPCB 100x100mm (10cmx10cm) free-prototype window while free_prototype_eligible=true.",
                    "Keep width_mm <= 100 and height_mm <= 100 (recommend <= 99mm tolerance margin), or explicitly set free_prototype_eligible=false after user confirms paid large-board pricing.",
                )
            elif free_proto and (bw_check > 99.0 or bh_check > 99.0):
                add_warn(
                    "R015",
                    f"Board size ({bw_check}x{bh_check}mm) is within 1mm of the 100x100mm JLCPCB free-prototype limit; outline tolerance may round above 100mm.",
                    "Trim target dimensions to <= 99x99mm to safely guarantee free-prototype eligibility.",
                )
            elif (not free_proto) and (bw_check > 100.0 or bh_check > 100.0):
                add_warn(
                    "R015",
                    f"Board size ({bw_check}x{bh_check}mm) exceeds 100x100mm (free_prototype_eligible=false); JLCPCB paid large-board pricing will apply.",
                    "Confirm large-board pricing is acceptable or optimize layout within 99x99mm.",
                )
        if free_proto and board.get("layers") == 4:
            add_warn(
                "R015",
                "4-layer PCB configured with free_prototype_eligible=true; standard JLCPCB free coupon applies primarily to 2-layer <=100x100mm boards.",
                "Verify 4-layer coupon eligibility or switch to 2 layers if routing density allows.",
            )

    # R017: Plug-in / soldered module physical body dimensions & board envelope sanity gate
    total_module_area_mm2 = 0.0
    bw_mm = float(board.get("width_mm", 0)) if board else 0.0
    bh_mm = float(board.get("height_mm", 0)) if board else 0.0
    for blk in blocks:
        itype = blk.get("integration_type", "")
        if itype not in {"module_header", "module_solder"}:
            continue
        bid = blk.get("id", blk.get("name", "unknown"))
        mkey = blk.get("module_key")
        mech = blk.get("mechanical_clearance_mm")
        if not mech and mkey in module_db:
            mech = module_db[mkey].get("mechanical_mm")
        if not mech or not mech.get("width") or not mech.get("height"):
            add_err(
                "R017",
                f"Plug-in module '{bid}' ({itype}) is missing physical body dimensions (width/height mm); cannot verify PCB mechanical clearance or prevent button/antenna collision.",
                "Provide exact module physical dimensions (width, height, clearance_z, pin_offset_from_edge_mm) in mechanical_clearance_mm or transition to WAIT_USER.",
            )
            continue
        mw = float(mech["width"])
        mh = float(mech["height"])
        total_module_area_mm2 += mw * mh
        if bw_mm > 0 and bh_mm > 0 and not blk.get("allow_overhang", False):
            # Allow 90-degree rotation when checking whether module fits inside PCB outline
            fits_normal = (mw <= bw_mm + 0.5) and (mh <= bh_mm + 0.5)
            fits_rotated = (mh <= bw_mm + 0.5) and (mw <= bh_mm + 0.5)
            if not (fits_normal or fits_rotated):
                add_err(
                    "R017",
                    f"Module '{bid}' physical body ({mw}x{mh}mm) exceeds PCB outline ({bw_mm}x{bh_mm}mm) without allow_overhang=true.",
                    "Expand PCB dimensions to accommodate the full module body (plus RF antenna & button margins) or explicitly set allow_overhang=true.",
                )

    if bw_mm > 0 and bh_mm > 0 and total_module_area_mm2 > 0:
        board_area_mm2 = bw_mm * bh_mm
        if total_module_area_mm2 > board_area_mm2 * 0.85:
            add_warn(
                "R017",
                f"Combined plug-in module body area ({round(total_module_area_mm2, 1)}mm²) exceeds 85% of PCB area ({round(board_area_mm2, 1)}mm²); high risk of mechanical interference with buttons, USB, mounting holes, or RF antenna.",
                "Verify 3D stacking clearance (header height vs tall components) and module courtyard outlines in PCB layout (PCB-Q09), or expand board dimensions.",
            )

    return {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "power_budget_summary": {
            "mcu_family": family,
            "mcu_peak_ma": mcu_wifi_peak_ma,
            "peripherals_3v3_ma": periph_3v3_ma,
            "required_3v3_ma": required_3v3_ma,
            "configured_ldo_ma": rail_ldo_ma,
        },
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate ESP32 architecture, pinmap, BOM, and board config")
    parser.add_argument("--arch", required=True, help="Path to architecture.json")
    parser.add_argument("--pinmap", required=True, help="Path to pinmap.json")
    parser.add_argument("--bom", help="Optional path to bom.json")
    parser.add_argument("--board", help="Optional path to board_config.json")
    args = parser.parse_args()

    arch = load_json(Path(args.arch))
    pinmap = load_json(Path(args.pinmap))
    bom = load_json(Path(args.bom)) if args.bom else None
    board = load_json(Path(args.board)) if args.board else None

    result = validate_hardware(arch, pinmap, bom, board)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
