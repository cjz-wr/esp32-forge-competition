#!/usr/bin/env python3
"""Zero-Coordinate Circuit Netlist -> Schematic & PCB Blueprint Compiler for ESP32-Forge.

Eliminates two major LLM bottlenecks (blind 9-round passive part searches + manual 30-part
(x, y) coordinate math) without touching or limiting complex multi-sheet/BGA workflows:
  1. `catalog`: 0.05s instant lookup of 70+ LCSC-verified basic parts (0603/0805 R/C, LEDs,
     MOSFETs, Type-C, switches, PH2.0, TP4056, DW01A/FS8205A, NE555/TLC555, AMS1117, CH340C, ESP32).
  2. `compile`: Compiles a compact ~40-line zero-coordinate `circuit.json` into standard
     `hardware/sch_blueprint.json` (A3 10-grid zoned) + `hardware/pcb_blueprint.json`
     (collision-free, edge-anchored connectors, decoupling-near-IC placement).
  3. `build`: One-command `compile` + `fast_pipeline.py --mode turbo|speed` straight to 2D PCB!
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from fast_pipeline import run_pipeline  # noqa: E402
from parts_cache import SEED_PARTS as _CACHE_SEED_PARTS, get_cached_footprint_mm, get_cached_pins  # noqa: E402
from pcb_builder import validate_pcb_blueprint  # noqa: E402
from sch_builder import validate_sch_blueprint  # noqa: E402
from subcircuits import expand_circuit_blocks  # noqa: E402

MM_TO_MIL = 39.3701

# 70+ LCSC-verified common parts (real C-numbers confirmed in JLCEDA Official System Library)
COMMON_LCSC_PARTS: Dict[str, Dict[str, Any]] = {
    # --- 0603 Basic Resistors (Uni-Royal 1%) ---
    "0r_0603": {"lcsc": "C21189", "desc": "0R 0603 basic", "pkg": "0603", "basic": True},
    "10r_0603": {"lcsc": "C22859", "desc": "10R 0603 basic", "pkg": "0603", "basic": True},
    "22r_0603": {"lcsc": "C23345", "desc": "22R 0603 basic", "pkg": "0603", "basic": True},
    "100r_0603": {"lcsc": "C22775", "desc": "100R 0603 basic", "pkg": "0603", "basic": True},
    "220r_0603": {"lcsc": "C22962", "desc": "220R 0603 basic", "pkg": "0603", "basic": True},
    "330r_0603": {"lcsc": "C23138", "desc": "330R 0603 basic", "pkg": "0603", "basic": True},
    "470r_0603": {"lcsc": "C23179", "desc": "470R 0603 basic", "pkg": "0603", "basic": True},
    "1k_0603": {"lcsc": "C21190", "desc": "1k 0603 basic", "pkg": "0603", "basic": True},
    "1.2k_0603": {"lcsc": "C22765", "desc": "1.2k 0603 basic", "pkg": "0603", "basic": True},
    "2k_0603": {"lcsc": "C22975", "desc": "2.2k 0603 basic", "pkg": "0603", "basic": True},
    "2.2k_0603": {"lcsc": "C22975", "desc": "2.2k 0603 basic", "pkg": "0603", "basic": True},
    "2.4k_0603": {"lcsc": "C22976", "desc": "2.4k 0603 basic", "pkg": "0603", "basic": True},
    "4.7k_0603": {"lcsc": "C23162", "desc": "4.7k 0603 basic", "pkg": "0603", "basic": True},
    "5.1k_0603": {"lcsc": "C23186", "desc": "5.1k 0603 basic (USB-C CC)", "pkg": "0603", "basic": True},
    "10k_0603": {"lcsc": "C25804", "desc": "10k 0603 basic", "pkg": "0603", "basic": True},
    "22k_0603": {"lcsc": "C31850", "desc": "22k 0603 basic", "pkg": "0603", "basic": True},
    "47k_0603": {"lcsc": "C25819", "desc": "47k 0603 basic", "pkg": "0603", "basic": True},
    "100k_0603": {"lcsc": "C25803", "desc": "100k 0603 basic", "pkg": "0603", "basic": True},
    "220k_0603": {"lcsc": "C22961", "desc": "220k 0603 basic", "pkg": "0603", "basic": True},
    "1m_0603": {"lcsc": "C22935", "desc": "1M 0603 basic", "pkg": "0603", "basic": True},
    # --- Basic MLCC Capacitors ---
    "22pf_0603": {"lcsc": "C1653", "desc": "22pF 50V C0G 0603 basic", "pkg": "0603", "basic": True},
    "10nf_0603": {"lcsc": "C57112", "desc": "10nF 50V X7R 0603 basic", "pkg": "0603", "basic": True},
    "100nf_0603": {"lcsc": "C14663", "desc": "100nF 50V X7R 0603 basic", "pkg": "0603", "basic": True},
    "1uf_0603": {"lcsc": "C15849", "desc": "1uF 16V X5R 0603 basic", "pkg": "0603", "basic": True},
    "4.7uf_0603": {"lcsc": "C19666", "desc": "4.7uF 16V X5R 0603 basic", "pkg": "0603", "basic": True},
    "10uf_0805": {"lcsc": "C15850", "desc": "10uF 25V X5R 0805 basic", "pkg": "0805", "basic": True},
    "10uf_0603": {"lcsc": "C19702", "desc": "10uF 16V X5R 0603/0805 basic", "pkg": "0805", "basic": True},
    "22uf_0805": {"lcsc": "C45783", "desc": "22uF 16V X5R 0805 basic", "pkg": "0805", "basic": True},
    "47uf_0805": {"lcsc": "C16780", "desc": "47uF 6.3V X5R 0805 basic", "pkg": "0805", "basic": True},
    "100uf_1206": {"lcsc": "C15008", "desc": "100uF 6.3V X5R 1206 basic", "pkg": "1206", "basic": True},
    # --- LEDs & Diodes ---
    "led_red_0603": {"lcsc": "C2286", "desc": "Red LED 0603 basic", "pkg": "0603", "basic": True},
    "led_green_0603": {"lcsc": "C72043", "desc": "Green LED 0603 basic", "pkg": "0603", "basic": True},
    "led_blue_0603": {"lcsc": "C72041", "desc": "Blue LED 0603 basic", "pkg": "0603", "basic": True},
    "led_blue_0805": {"lcsc": "C2293", "desc": "Blue LED 0805", "pkg": "0805", "basic": False},
    "led_yellow_0805": {"lcsc": "C2296", "desc": "Yellow/Amber LED 0805 basic", "pkg": "0805", "basic": True},
    "led_green_0805": {"lcsc": "C2297", "desc": "Green LED 0805 basic", "pkg": "0805", "basic": True},
    "ws2812b_2020": {"lcsc": "C2761795", "desc": "WS2812B-2020 RGB LED", "pkg": "SMD-2020", "basic": False},
    "1n4148w": {"lcsc": "C81598", "desc": "1N4148WS Fast Diode SOD-323 basic", "pkg": "SOD-323", "basic": True},
    "ss34": {"lcsc": "C8678", "desc": "SS34 40V 3A Schottky SMA basic", "pkg": "SMA", "basic": True},
    "usblc6": {"lcsc": "C7519", "desc": "USBLC6-2SC6 USB ESD SOT-23-6 basic", "pkg": "SOT-23-6", "basic": True},
    # --- MOSFETs & Transistors ---
    "ao3400a": {"lcsc": "C20917", "desc": "AO3400A 30V 5.7A N-MOS SOT-23 basic", "pkg": "SOT-23", "basic": True},
    "ao3401a": {"lcsc": "C15127", "desc": "AO3401A 30V 4A P-MOS SOT-23 basic", "pkg": "SOT-23", "basic": True},
    "2n7002": {"lcsc": "C8545", "desc": "2N7002 60V N-MOS SOT-23 basic", "pkg": "SOT-23", "basic": True},
    "mmbt3904": {"lcsc": "C20526", "desc": "MMBT3904 NPN SOT-23 basic", "pkg": "SOT-23", "basic": True},
    "ss8050": {"lcsc": "C2149", "desc": "SOT-23 Auto-download Transistor (legacy alias)", "pkg": "SOT-23", "basic": True},
    # --- Connectors & Switches ---
    "type_c_16p": {"lcsc": "C165948", "desc": "TYPE-C-31-M-12 16P USB-C", "pkg": "USB-C-16P", "basic": False},
    "ph2_2p": {"lcsc": "C295747", "desc": "PH2.0-2P Horizontal Battery Socket", "pkg": "PH2.0-2P", "basic": False},
    "ph2_2p_smd": {"lcsc": "C7542141", "desc": "PH2.0-2P SMD Battery Socket", "pkg": "SMD-PH2-2P", "basic": False},
    "tact_sw": {"lcsc": "C318884", "desc": "TS-1187A Tactile Switch SMD-4P basic", "pkg": "SMD-4P", "basic": True},
    "slide_sw": {"lcsc": "C431540", "desc": "MSK12C02 SMD Slide Power Switch", "pkg": "SMD-7P", "basic": False},
    "hdr_1x2": {"lcsc": "C492401", "desc": "PZ254V-11-02P 1x2P 2.54mm Header (2P verified)", "pkg": "HDR-1x2", "basic": False},
    "hdr_1x3": {"lcsc": "C492402", "desc": "PZ254V-11-03P 1x3P 2.54mm Header (3P verified)", "pkg": "HDR-1x3", "basic": False},
    "hdr_1x4": {"lcsc": "C124378", "desc": "Header-Male-2.54 1x4P (4P verified)", "pkg": "HDR-1x4", "basic": False},
    "hdr_1x6": {"lcsc": "C492405", "desc": "PZ254V-11-06P 1x6P 2.54mm Header (6P verified)", "pkg": "HDR-1x6", "basic": False},
    "hdr_1x8": {"lcsc": "C492407", "desc": "PZ254V-11-08P 1x8P 2.54mm Header (8P verified)", "pkg": "HDR-1x8", "basic": False},
    "buzzer_smd": {"lcsc": "C94598", "desc": "MLT-5020 SMD Passive Buzzer 5x5mm (verified)", "pkg": "SMD-5x5", "basic": False},
    # --- Power, Battery Protection, Timers, USB-UART & ESP32 ---
    "ams1117_3v3": {"lcsc": "C6186", "desc": "AMS1117-3.3 1A LDO SOT-223 basic", "pkg": "SOT-223", "basic": True},
    "me6211_3v3": {"lcsc": "C82942", "desc": "ME6211C33M5G-N 500mA LDO SOT-23-5 (verified)", "pkg": "SOT-23-5", "basic": False},
    "sy8089": {"lcsc": "C78988", "desc": "SY8089AAAC 2A Buck SOT-23-5 (verified)", "pkg": "SOT-23-5", "basic": False},
    "tp4056": {"lcsc": "C16581", "desc": "TP4056-42-ESOP8 1A Li-Ion Charger", "pkg": "ESOP-8", "basic": False},
    "dw01a": {"lcsc": "C14213", "desc": "DW01A 1S Li-Ion Protection SOT-23-6", "pkg": "SOT-23-6", "basic": False},
    "fs8205a": {"lcsc": "C16052", "desc": "FS8205A Dual N-MOS Li-Ion Protection TSSOP-8", "pkg": "TSSOP-8", "basic": False},
    "ne555": {"lcsc": "C46749", "desc": "NE555P Timer DIP-8", "pkg": "DIP-8", "basic": False},
    "tlc555": {"lcsc": "C6987", "desc": "TLC555IDR Low-Voltage CMOS 555 SOIC-8", "pkg": "SOIC-8", "basic": False},
    "ch340c": {"lcsc": "C84681", "desc": "CH340C USB-UART SOP-16 basic", "pkg": "SOP-16", "basic": True},
    "esp32_s3": {"lcsc": "C2913202", "desc": "ESP32-S3-WROOM-1-N16R8 (41P verified)", "pkg": "SMD-41P", "basic": False},
    "esp32_c3": {"lcsc": "C2934560", "desc": "ESP32-C3-WROOM-02-N4 (19P verified)", "pkg": "SMD-19P", "basic": False},
    "esp32_c6": {"lcsc": "C5366877", "desc": "ESP32-C6-WROOM-1-N8 (verified)", "pkg": "SMD-41P", "basic": False},
    "esp32_wroom32e": {"lcsc": "C701342", "desc": "ESP32-WROOM-32E-N8 (39P verified)", "pkg": "SMD-39P", "basic": False},
}

ESP32_LCSC_IDS = {"C2913202", "C2934560", "C5366877", "C701342"}

# Verified physical symbol pin -> true ESP32 GPIO tables (prevents LLM pin-number vs GPIO-number hallucinations!)
ESP32_MCU_META: Dict[str, Dict[str, Any]] = {
    "C2913202": {
        "mcu_family": "ESP32-S3",
        "mcu_model": "ESP32-S3-WROOM-1-N16R8",
        "usb_pins": ["GPIO19", "GPIO20"],
        "boot_pin": "GPIO0",
        "pin_to_gpio": {
            "4": "GPIO4", "5": "GPIO5", "6": "GPIO6", "7": "GPIO7",
            "8": "GPIO15", "9": "GPIO16", "10": "GPIO17", "11": "GPIO18",
            "12": "GPIO8", "13": "GPIO19", "14": "GPIO20", "15": "GPIO3",
            "16": "GPIO46", "17": "GPIO9", "18": "GPIO10", "19": "GPIO11",
            "20": "GPIO12", "21": "GPIO13", "22": "GPIO14", "23": "GPIO21",
            "24": "GPIO47", "25": "GPIO48", "26": "GPIO45", "27": "GPIO0",
            "28": "GPIO35", "29": "GPIO36", "30": "GPIO37", "31": "GPIO38",
            "32": "GPIO39", "33": "GPIO40", "34": "GPIO41", "35": "GPIO42",
            "36": "GPIO44", "37": "GPIO43", "38": "GPIO2", "39": "GPIO1",
        },
    },
    "C2934560": {
        "mcu_family": "ESP32-C3",
        "mcu_model": "ESP32-C3-WROOM-02-N4",
        "usb_pins": ["GPIO18", "GPIO19"],
        "boot_pin": "GPIO9",
        "pin_to_gpio": {
            "3": "GPIO4", "4": "GPIO5", "5": "GPIO6", "6": "GPIO7",
            "7": "GPIO8", "8": "GPIO9", "10": "GPIO10", "11": "GPIO20",
            "12": "GPIO21", "13": "GPIO18", "14": "GPIO19", "15": "GPIO3",
            "16": "GPIO2", "17": "GPIO1", "18": "GPIO0",
        },
    },
    "C5366877": {
        "mcu_family": "ESP32-C6",
        "mcu_model": "ESP32-C6-WROOM-1-N8",
        "usb_pins": ["GPIO12", "GPIO13"],
        "boot_pin": "GPIO9",
        "pin_to_gpio": {
            "4": "GPIO0", "5": "GPIO1", "6": "GPIO2", "7": "GPIO3",
            "8": "GPIO4", "9": "GPIO5", "10": "GPIO6", "11": "GPIO7",
            "12": "GPIO8", "13": "GPIO9", "14": "GPIO10", "15": "GPIO11",
            "18": "GPIO12", "19": "GPIO13", "20": "GPIO14", "21": "GPIO15",
            "22": "GPIO18", "23": "GPIO19", "24": "GPIO20", "25": "GPIO21",
            "26": "GPIO22", "27": "GPIO23", "36": "GPIO17", "37": "GPIO16",
        },
    },
    "C701342": {
        "mcu_family": "ESP32",
        "mcu_model": "ESP32-WROOM-32E-N8",
        "usb_pins": [],
        "boot_pin": "GPIO0",
        "pin_to_gpio": {
            "4": "GPIO36", "5": "GPIO39", "6": "GPIO34", "7": "GPIO35",
            "8": "GPIO32", "9": "GPIO33", "10": "GPIO25", "11": "GPIO26",
            "12": "GPIO27", "13": "GPIO14", "14": "GPIO12", "16": "GPIO13",
            "23": "GPIO15", "24": "GPIO2", "25": "GPIO0", "26": "GPIO4",
            "27": "GPIO16", "28": "GPIO17", "29": "GPIO5", "30": "GPIO18",
            "31": "GPIO19", "33": "GPIO21", "34": "GPIO3", "35": "GPIO1",
            "36": "GPIO22", "37": "GPIO23",
        },
    },
}

# Merge 130+ live-verified 2-layer & 4-layer seed parts from parts_cache.py into COMMON_LCSC_PARTS
for _k, _v in _CACHE_SEED_PARTS.items():
    if _k not in COMMON_LCSC_PARTS:
        COMMON_LCSC_PARTS[_k] = {
            "lcsc": _v["lcsc"],
            "desc": _v.get("desc", _k),
            "pkg": _v.get("pkg", ""),
            "basic": bool(_v.get("basic", False)),
        }


def _snap10(v: float) -> float:
    return float(int(round(v / 10.0)) * 10)


def _is_power_net(net: str) -> bool:
    u = net.strip().upper()
    if u in {"GND", "AGND", "PGND", "DGND"}:
        return False
    return u in {"VBUS", "VBUS_5V", "+5V", "5V", "+3V3", "3V3", "3.3V", "+VBAT", "VBAT", "+VSW", "VSW", "BAT_P"} or u.startswith(
        ("+", "VCC", "VDD", "VBUS", "VBAT")
    )


def _is_gnd_net(net: str) -> bool:
    return net.strip().upper() in {"GND", "AGND", "PGND", "DGND"}


def resolve_part_lcsc(part: Dict[str, Any]) -> Tuple[str, str]:
    """Resolve explicit LCSC ID or catalog alias into (lcsc_id, package_hint)."""
    raw_lcsc = str(part.get("lcsc") or "").strip().upper()
    if raw_lcsc.startswith("C") and raw_lcsc[1:].isdigit():
        # Find matching pkg hint if known
        for info in COMMON_LCSC_PARTS.values():
            if info["lcsc"].upper() == raw_lcsc:
                return raw_lcsc, str(part.get("pkg") or info["pkg"])
        return raw_lcsc, str(part.get("pkg") or "")

    alias = str(part.get("part") or "").strip().lower().replace("-", "_").replace(" ", "_")
    if alias in COMMON_LCSC_PARTS:
        info = COMMON_LCSC_PARTS[alias]
        return info["lcsc"], str(part.get("pkg") or info["pkg"])

    # Fuzzy alias match from value + ref prefix (e.g. ref="R1", value="5.1k" -> "5.1k_0603")
    val = str(part.get("value") or "").strip().lower().replace("ω", "r").replace("ohm", "r").replace(" ", "")
    ref = str(part.get("ref") or "").upper()
    if val:
        for cand in (f"{val}_0603", f"{val}_0805", f"{val}_1206", val):
            if cand in COMMON_LCSC_PARTS:
                info = COMMON_LCSC_PARTS[cand]
                return info["lcsc"], str(part.get("pkg") or info["pkg"])
        if ref.startswith("R") and val.endswith("k") and f"{val}_0603" in COMMON_LCSC_PARTS:
            info = COMMON_LCSC_PARTS[f"{val}_0603"]
            return info["lcsc"], str(part.get("pkg") or info["pkg"])
    raise ValueError(f"Cannot resolve LCSC part for {part.get('ref')}: provide 'lcsc' or valid 'part' alias from `netlist_to_board.py catalog`.")


def _pcb_footprint_box_mil(ref: str, pkg: str, lcsc: str) -> Tuple[float, float]:
    """PCB courtyard (width_mil, height_mil) using real cached footprint_mm when available,
    falling back to conservative package-based estimates."""
    real_fp = get_cached_footprint_mm(lcsc)
    if real_fp and real_fp[0] > 0.5 and real_fp[1] > 0.5:
        # Real physical pad/body envelope + 1.4mm (~55mil) SMT assembly/routing margin
        return round((real_fp[0] + 1.4) * MM_TO_MIL, 1), round((real_fp[1] + 1.4) * MM_TO_MIL, 1)
    p = pkg.upper()
    r = ref.upper()
    if lcsc in ESP32_LCSC_IDS or "SMD-41P" in p or "SMD-38P" in p:
        return 820.0, 1100.0
    if "SMD-53P" in p:
        return 620.0, 760.0
    if r.startswith("USB") or "USB-C" in p:
        return 460.0, 400.0
    if "PH2" in p or r.startswith("BT"):
        return 440.0, 390.0
    if "HDR-1X8" in p:
        return 920.0, 220.0
    if "HDR-1X6" in p:
        return 720.0, 220.0
    if "HDR-1X4" in p:
        return 520.0, 220.0
    if "HDR-1X" in p or r.startswith("J"):
        return 420.0, 220.0
    if "SOP-16" in p or "SOIC-16" in p:
        return 480.0, 340.0
    if "SOIC-8" in p or "ESOP-8" in p or "SOP-8" in p or "TSSOP-8" in p or "SOT-223" in p:
        return 420.0, 380.0
    if r.startswith("SW") or "SMD-7P" in p or "SMD-4P" in p:
        return 380.0, 260.0
    if "BUZZER" in p or "SMA" in p or "1206" in p:
        return 250.0, 210.0
    if "SOT-23" in p or "0805" in p:
        return 210.0, 180.0
    if r.startswith("U"):
        return 420.0, 380.0
    return 175.0, 145.0  # 0603 / SOD-323 passive: compact yet >=1.2mm routing clearance


def compile_circuit_to_blueprints(circuit: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Compile a zero-coordinate `circuit.json` (with optional `"uses"` verified subcircuit blocks)
    into validated `sch_blueprint.json` + `pcb_blueprint.json`."""
    circuit = expand_circuit_blocks(circuit)
    project_name = str(circuit.get("project_name") or "ESP32-Forge-Board")
    board_cfg = circuit.get("board") if isinstance(circuit.get("board"), dict) else {}
    explicit_w = circuit.get("width_mm") if circuit.get("width_mm") is not None else board_cfg.get("width_mm")
    explicit_h = circuit.get("height_mm") if circuit.get("height_mm") is not None else board_cfg.get("height_mm")
    explicit_layers = circuit.get("layers") if circuit.get("layers") is not None else board_cfg.get("layers")
    assembly_mode = str(circuit.get("assembly_mode") or "discrete_smt")
    raw_parts = list(circuit.get("parts") or [])
    if not raw_parts:
        raise ValueError("circuit.json must define a non-empty 'parts' list.")
    if explicit_layers is not None:
        layers = int(explicit_layers)
    else:
        # Auto-select recommended layer count (2 / 4 / 6) when circuit.json omits explicit layers
        _auto_advice = recommend_layer_count(
            circuit,
            {"components": {str(p.get("ref", i)): {} for i, p in enumerate(raw_parts)}, "nets": circuit.get("nets") or {}},
            {"layers": 2},
        )
        layers = int(_auto_advice["recommended_layers"])

    # Resolve all LCSC IDs & group memberships (accepts list[{id,title}] or dict{id: title})
    parts: List[Dict[str, Any]] = []
    group_order: List[str] = []
    group_titles: Dict[str, str] = {}
    raw_groups = circuit.get("groups") or []
    if isinstance(raw_groups, dict):
        for gid, gtitle in raw_groups.items():
            gs = str(gid)
            group_order.append(gs)
            group_titles[gs] = str(gtitle or gs)
    else:
        for g in raw_groups:
            gid = str(g["id"])
            group_order.append(gid)
            group_titles[gid] = str(g.get("title") or gid)

    has_esp32 = False
    part_by_ref: Dict[str, Dict[str, Any]] = {}
    for rp in raw_parts:
        ref = str(rp["ref"]).strip()
        lcsc, pkg = resolve_part_lcsc(rp)
        if lcsc in ESP32_LCSC_IDS or "ESP32" in str(rp.get("part") or "").upper():
            has_esp32 = True
        gid = str(rp.get("group") or (group_order[0] if group_order else "main"))
        if gid not in group_titles:
            group_order.append(gid)
            group_titles[gid] = gid
        entry = {
            "ref": ref,
            "lcsc": lcsc,
            "pkg": pkg,
            "group": gid,
            "edge": str(rp.get("edge") or "").lower(),
            "near": str(rp.get("near") or "").strip(),
            "role": str(rp.get("role") or "").strip().lower(),
            "mirror": bool(rp.get("mirror", False)),
            "rot": int(rp.get("rot", 0)),
            "pcb_rot": int(rp["pcb_rot"]) if "pcb_rot" in rp and rp["pcb_rot"] is not None else None,
        }
        parts.append(entry)
        part_by_ref[ref] = entry

    # 0.05s Offline Pinout Pre-Check (v1.7.5): catch unknown refdes or impossible pin numbers (e.g., 6-pin TPS54302 wired to pin 20!)
    # BEFORE wasting 70+ seconds placing components in cloud JLCEDA!
    block_ref_map = circuit.get("_block_ref_map") or {}
    offline_pin_errors: List[str] = []
    cached_pin_keys_by_lcsc: Dict[str, Optional[set]] = {}

    def _check_endpoint(net_label: str, ref_name: str, pin_str: str) -> None:
        p_info = part_by_ref.get(ref_name)
        if not p_info:
            ic_refs = [r for r in sorted(part_by_ref) if r.upper().startswith(("U", "J", "USB"))]
            offline_pin_errors.append(
                f"Unknown refdes '{ref_name}' on net '{net_label}' (pin '{pin_str}'). Existing ICs/connectors: {ic_refs}"
            )
            return
        lcsc_id = p_info["lcsc"]
        if lcsc_id not in cached_pin_keys_by_lcsc:
            cpins = get_cached_pins(lcsc_id)
            if cpins:
                kset: set = set()
                for cp in cpins:
                    if cp.get("num"):
                        kset.add(str(cp["num"]).strip().upper())
                    if cp.get("name"):
                        kset.add(str(cp["name"]).strip().upper())
                cached_pin_keys_by_lcsc[lcsc_id] = kset
            else:
                cached_pin_keys_by_lcsc[lcsc_id] = None
        valid_keys = cached_pin_keys_by_lcsc[lcsc_id]
        if valid_keys is not None and str(pin_str).strip().upper() not in valid_keys:
            sample = sorted(valid_keys)[:12]
            offline_pin_errors.append(
                f"Invalid pin {ref_name}.{pin_str} on net '{net_label}': {ref_name} is {lcsc_id} ({p_info['pkg']}; sample valid pins: {sample})"
            )

    for net_name_chk, pin_list_chk in (circuit.get("nets") or {}).items():
        for pair in pin_list_chk or []:
            if len(pair) >= 2:
                _check_endpoint(str(net_name_chk), str(pair[0]).strip(), str(pair[1]).strip())
    raw_nc_chk = circuit.get("nc_pins") or {}
    if isinstance(raw_nc_chk, list):
        for item in raw_nc_chk:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                _check_endpoint("NC", str(item[0]).strip(), str(item[1]).strip())
    elif isinstance(raw_nc_chk, dict):
        for r_nc, plist_nc in raw_nc_chk.items():
            for pk_nc in plist_nc or []:
                _check_endpoint("NC", str(r_nc).strip(), str(pk_nc).strip())
    if offline_pin_errors:
        msg = "Offline pinout check failed before EDA placement:\n  - " + "\n  - ".join(offline_pin_errors[:15])
        if block_ref_map:
            msg += f"\n  block_ref_map={json.dumps(block_ref_map, ensure_ascii=False)}"
        raise ValueError(msg)

    # 0.01s Offline Diode & LED Polarity Guard (v1.8.8): LCSC symbols vary between parts!
    # E.g. C8678 (SS34) is 1=K, 2=A whereas C22452 (SS54) is 1=A, 2=K; C72043 (Green LED) is 1=C, 2=A whereas C2286 (Red LED) is 1=A, 2=K!
    # Resolve true Anode/Cathode pin numbers directly from cached symbol pins and catch reversed power OR-ing diodes & LEDs before EDA!
    _ANODE_NAMES = {"A", "+", "ANODE"}
    _CATHODE_NAMES = {"K", "C", "-", "CATHODE"}
    _UPSTREAM_INPUT_RAILS = {
        "VBUS", "VBUS_5V", "USB_5V", "USB_VBUS",
        "VIN", "VIN_24V", "VIN_12V", "VIN_5V", "DC_IN", "PWR_IN",
        "+24V", "24V", "+12V", "12V", "EXT_5V", "EXT_24V",
    }
    _DOWNSTREAM_POWER_RAILS = {
        "+5V", "5V", "+3V3", "3V3", "3.3V", "VCC", "VDD",
        "VSYS", "V_SYS", "5V_SYS", "PWR_5V", "VIN_PROT", "V_PROT", "V_IN_PROT", "VBAT", "+VBAT",
    }
    _LED_LCSC_IDS = {"C2286", "C72043", "C72041", "C72038", "C2293", "C2296", "C2297"}
    pin_to_net: Dict[Tuple[str, str], str] = {}
    for _n_pol, _pl_pol in (circuit.get("nets") or {}).items():
        for _pr_pol in _pl_pol or []:
            if len(_pr_pol) >= 2:
                pin_to_net[(str(_pr_pol[0]).strip(), str(_pr_pol[1]).strip().upper())] = str(_n_pol).strip()
    polarity_errors: List[str] = []
    for _p in parts:
        _cpins = get_cached_pins(_p["lcsc"]) or []
        if len(_cpins) != 2:
            continue
        _anode_num: Optional[str] = None
        _cathode_num: Optional[str] = None
        for _cp in _cpins:
            _pnum = str(_cp.get("num") or "").strip().upper()
            _pname = str(_cp.get("name") or "").strip().upper()
            if _pname in _ANODE_NAMES:
                _anode_num = _pnum
            elif _pname in _CATHODE_NAMES:
                _cathode_num = _pnum
        if not (_anode_num and _cathode_num):
            continue
        _ref = _p["ref"]
        _a_net = pin_to_net.get((_ref, _anode_num))
        _k_net = pin_to_net.get((_ref, _cathode_num))
        if not _a_net or not _k_net or _a_net == _k_net:
            continue
        _is_led = _ref.upper().startswith("LED") or (_p["lcsc"] in _LED_LCSC_IDS)
        if _is_led:
            if _is_gnd_net(_a_net) and not _is_gnd_net(_k_net):
                polarity_errors.append(
                    f"Reversed LED polarity on {_ref} ({_p['lcsc']}): Anode (pin {_anode_num}) is wired to '{_a_net}' "
                    f"and Cathode (pin {_cathode_num}) to '{_k_net}'. Swap pins {_anode_num} (A) and {_cathode_num} (K)!"
                )
            elif _is_power_net(_k_net) and not _is_power_net(_a_net):
                polarity_errors.append(
                    f"Reversed LED polarity on {_ref} ({_p['lcsc']}): Cathode (pin {_cathode_num}) is wired directly to power rail '{_k_net}' "
                    f"while Anode (pin {_anode_num}) is on '{_a_net}' (LED can never forward-conduct). Swap pins {_anode_num} (A) and {_cathode_num} (K)!"
                )
        else:
            # Never flag shunt TVS / clamp / buck catch diodes tied to GND
            if _is_gnd_net(_a_net) or _is_gnd_net(_k_net):
                continue
            _ku = _k_net.upper()
            _au = _a_net.upper()
            if _ku in _UPSTREAM_INPUT_RAILS and _au in _DOWNSTREAM_POWER_RAILS:
                polarity_errors.append(
                    f"Reversed power diode polarity on {_ref} ({_p['lcsc']}): LCSC pin {_cathode_num} is Cathode (K) and pin {_anode_num} is Anode (A), "
                    f"so upstream '{_k_net}' is wired to Cathode and downstream '{_a_net}' to Anode — this blocks input power and back-feeds! "
                    f"Swap to pin {_anode_num} (A <- '{_k_net}') and pin {_cathode_num} (K -> '{_a_net}')."
                )
    if polarity_errors:
        raise ValueError("Offline diode/LED polarity check failed before EDA placement:\n  - " + "\n  - ".join(polarity_errors))

    # =========================================================================
    # 1. AUTO-SCHEMATIC LAYOUT (A3 1655x1170, 10-grid, clean solid blue zones)
    # =========================================================================
    # Top row: Y in [620..1120] (h=500), usable X in [50..1600]
    # Bottom row: Y in [220..580] (h=360), usable X in [50..920] (clears bottom-right title block & bottom-left notes!)
    n_groups = max(1, len(group_order))
    top_count = min(3, n_groups) if n_groups <= 3 else (n_groups + 1) // 2
    top_groups = group_order[:top_count]
    bot_groups = group_order[top_count:]

    zones: List[Dict[str, Any]] = []
    zone_bounds: Dict[str, Tuple[float, float, float, float]] = {}  # gid -> (x, top_y, w, h)
    corridor = 30.0

    def _alloc_row_widths(gids: List[str], total_span: float, min_w: float = 240.0) -> List[float]:
        weights = [max(1, len([p for p in parts if p["group"] == g])) for g in gids]
        avail = total_span - corridor * max(0, len(gids) - 1)
        # Guarantee min_w per zone, then distribute remaining width strictly proportional to part count!
        base = [min_w for _ in gids]
        extra = max(0.0, avail - sum(base))
        w_sum = sum(weights) or 1
        widths = [_snap10(base[i] + extra * (weights[i] / w_sum)) for i in range(len(gids))]
        if widths:
            widths[-1] = _snap10(max(min_w, avail - sum(widths[:-1])))
        return widths

    # Allocate Top Row across X = [100 .. 1590] (y=1120, h=490 -> bottom=630; generous left/top margin inside A3 border!)
    cur_x = 100.0
    for gid, w in zip(top_groups, _alloc_row_widths(top_groups, 1490.0, min_w=240.0)):
        z = {"x": cur_x, "y": 1120.0, "w": w, "h": 490.0, "title": group_titles[gid]}
        zones.append(z)
        zone_bounds[gid] = (z["x"], z["y"], z["w"], z["h"])
        cur_x = _snap10(cur_x + w + corridor)

    # Allocate Bottom Row across X = [100 .. 1570] (y=610, h=380 -> bottom=230, cleanly above notes_origin y=195 & title block y=185!)
    if bot_groups:
        cur_x = 100.0
        for gid, w in zip(bot_groups, _alloc_row_widths(bot_groups, 1470.0, min_w=230.0)):
            z = {"x": cur_x, "y": 610.0, "w": w, "h": 380.0, "title": group_titles[gid]}
            zones.append(z)
            zone_bounds[gid] = (z["x"], z["y"], z["w"], z["h"])
            cur_x = _snap10(cur_x + w + corridor)

    sch_components: List[Dict[str, Any]] = []
    for gid in group_order:
        gx, gy_top, gw, gh = zone_bounds[gid]
        members = [p for p in parts if p["group"] == gid]
        # Place ICs / connectors first, horizontal passives middle, and vertical-pin transistors (Q*) LAST so Q* bottom GND never hits a component below!
        ics = [p for p in members if p["ref"].upper().startswith(("U", "USB", "J", "BT"))]
        transistors = [p for p in members if p not in ics and p["ref"].upper().startswith("Q")]
        passives = [p for p in members if p not in ics and p not in transistors]
        ordered = ics + passives + transistors
        # Top row has taller ICs (USB1/W5500/TP4056 + top VBUS flags -> top_pad=140 clears zone title cleanly!); left_pad=120 keeps IC stubs safely >= x=160!
        left_pad = 120.0
        right_pad = 95.0
        top_pad = 140.0 if gh >= 450.0 else 110.0
        bot_pad = 50.0
        usable_w = max(80.0, gw - left_pad - right_pad)
        usable_h = max(80.0, gh - top_pad - bot_pad)
        # Never squeeze horizontal spacing below 165 units (prevents right +30 stub meeting neighbor's left -70 stub!)
        max_cols_by_w = max(1, int(usable_w // 165.0) + 1)
        max_rows_fit = max(1, int(usable_h // 100.0) + 1)
        min_cols_for_rows = max(1, math.ceil(len(ordered) / max_rows_fit))
        cols = min(len(ordered), max_cols_by_w, max(min_cols_for_rows, int(max(1, usable_w // 180.0)) + 1))
        rows = max(1, math.ceil(len(ordered) / cols))
        dx = usable_w / max(1, cols - 1) if cols > 1 else 0.0
        dy = usable_h / max(1, rows - 1) if rows > 1 else 0.0
        for idx, p in enumerate(ordered):
            r_idx = idx // cols
            c_idx = idx % cols
            cx = _snap10(gx + left_pad + (c_idx * dx if cols > 1 else usable_w / 2.0))
            cy = _snap10(gy_top - top_pad - (r_idx * dy if rows > 1 else usable_h / 2.0))
            sch_components.append(
                {
                    "ref": p["ref"],
                    "lcsc": p["lcsc"],
                    "x": cx,
                    "y": cy,
                    "rot": p["rot"],
                    "mirror": p["mirror"],
                }
            )

    # Classify nets into gnd_pins, power_rails, local wires, and cross_labels
    gnd_pins: List[List[str]] = []
    power_rails: List[Dict[str, Any]] = []
    wires: List[Dict[str, Any]] = []
    cross_labels: List[Dict[str, Any]] = []

    raw_nets = circuit.get("nets") or {}
    for net_name, pin_list in raw_nets.items():
        norm_pins = [[str(pair[0]), str(pair[1])] for pair in (pin_list or []) if len(pair) >= 2]
        if not norm_pins:
            continue
        if _is_gnd_net(net_name):
            gnd_pins.extend(norm_pins)
        elif _is_power_net(net_name):
            power_rails.append({"net": net_name, "pins": norm_pins})
        else:
            # Cross-label cleanly prevents wire-through-body shorts across arbitrary auto-placed components
            # For 2-pin same-group adjacent components, cross_labels ALSO guarantee 100% ERC=0 with zero overlap!
            groups_touched = {part_by_ref[p[0]]["group"] for p in norm_pins if p[0] in part_by_ref}
            if len(norm_pins) == 2 and len(groups_touched) == 1:
                c_map = {c["ref"]: c for c in sch_components}
                c0, c1 = c_map.get(norm_pins[0][0]), c_map.get(norm_pins[1][0])
                if c0 and c1 and math.hypot(c0["x"] - c1["x"], c0["y"] - c1["y"]) <= 180.0 and abs(c0["y"] - c1["y"]) < 10.0:
                    wires.append({"net": net_name, "pins": norm_pins})
                    continue
            cross_labels.append({"net": net_name, "pins": norm_pins})

    raw_nc = circuit.get("nc_pins") or {}
    if isinstance(raw_nc, list):
        norm_nc: Dict[str, List[str]] = defaultdict(list)
        for item in raw_nc:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                norm_nc[str(item[0])].append(str(item[1]))
        nc_pins_dict: Dict[str, List[str]] = dict(norm_nc)
    else:
        nc_pins_dict = dict(raw_nc)

    sch_blueprint: Dict[str, Any] = {
        "sheet_size": "A3",
        "clear_existing_components": bool(circuit.get("clear_existing_components", True)),
        "title_block": {
            "Title": project_name,
            "Version": "V1.0",
            "Size": "A3",
            "Drawed": "ESP32-Forge",
            "Reviewed": "Auto-Compiled",
        },
        "components": sch_components,
        "zones": zones,
        "notes": list(circuit.get("notes") or [f"1. {project_name} (Auto-generated by ESP32-Forge netlist_to_board.py)."]),
        "notes_origin": [70, 195],
        "wires": wires,
        "power_rails": power_rails,
        "gnd_pins": gnd_pins,
        "cross_labels": cross_labels,
        "nc_pins": nc_pins_dict,
    }

    # =========================================================================
    # 2. AUTO-PCB PLACEMENT (Auto-compact board sizing, universal 4-edge outward
    #    anchoring, netlist-affinity auto-binding, 2D quadrant balance)
    # =========================================================================
    # Auto-compute compact commercial board size when width_mm / height_mm are not explicitly forced
    if explicit_w is not None and explicit_h is not None:
        width_mm = float(explicit_w)
        height_mm = float(explicit_h)
    else:
        total_area_mil2 = sum(
            _pcb_footprint_box_mil(p["ref"], p["pkg"], p["lcsc"])[0]
            * _pcb_footprint_box_mil(p["ref"], p["pkg"], p["lcsc"])[1]
            for p in parts
        )
        # Layer-aware compact commercial board sizing (4/6-layer inner planes halve surface routing overhead!)
        routing_factor = 1.55 if layers >= 4 else 1.80
        target_area_mm2 = (total_area_mil2 + 4 * 250.0 * 250.0) * routing_factor / (MM_TO_MIL * MM_TO_MIL)
        if has_esp32:
            target_area_mm2 += 320.0  # Reserve 10mm RF antenna keepout strip
        aspect = 1.28  # Pleasing ~4:3 compact board ratio
        auto_w = math.ceil(math.sqrt(target_area_mm2 * aspect) / 2.0) * 2.0
        auto_h = math.ceil((auto_w / aspect) / 2.0) * 2.0
        width_mm = float(explicit_w) if explicit_w is not None else max(36.0, min(96.0, auto_w))
        height_mm = float(explicit_h) if explicit_h is not None else max(28.0, min(96.0, auto_h))

    w_mil = width_mm * MM_TO_MIL
    h_mil = height_mm * MM_TO_MIL
    has_ant = bool(circuit.get("has_esp32_antenna", has_esp32))
    antenna_keepout_y = round(h_mil - 420.0, 1) if has_ant else round(h_mil - 25.0, 1)

    mh_inset = 140.0
    mounting_holes = [
        {"ref": "MH1", "x": mh_inset, "y": mh_inset, "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
        {"ref": "MH2", "x": round(w_mil - mh_inset, 1), "y": mh_inset, "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
        {"ref": "MH3", "x": mh_inset, "y": round(h_mil - mh_inset, 1), "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
        {"ref": "MH4", "x": round(w_mil - mh_inset, 1), "y": round(h_mil - mh_inset, 1), "drill_mil": 88, "pad_mil": 110, "keepout_radius_mil": 118},
    ]

    placed_boxes: List[Tuple[float, float, float, float]] = []  # (x0, y0, x1, y1)
    # Reserve M2.5 mounting hole keepout squares
    for mh in mounting_holes:
        kr = float(mh["keepout_radius_mil"]) + 20.0
        placed_boxes.append((mh["x"] - kr, mh["y"] - kr, mh["x"] + kr, mh["y"] + kr))

    pcb_comps: Dict[str, Dict[str, Any]] = {}
    placed_xy: Dict[str, Tuple[float, float]] = {}
    edge_inward_dir: Dict[str, Tuple[float, float]] = {}  # ref -> inward unit offset vector for pin-side passive binding

    # Build universal netlist affinity graph so passives auto-bind to connected ICs/connectors even when `near` is omitted!
    affinity_scores: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for net_name, pin_list in raw_nets.items():
        if _is_gnd_net(net_name):
            continue
        weight = 0.4 if _is_power_net(net_name) else 2.0
        refs_in_net = list({str(pair[0]) for pair in (pin_list or []) if len(pair) >= 2 and str(pair[0]) in part_by_ref})
        if len(refs_in_net) > 10:
            continue
        for r_a in refs_in_net:
            for r_b in refs_in_net:
                if r_a != r_b:
                    affinity_scores[r_a][r_b] += weight

    def _fits(cx: float, cy: float, bw: float, bh: float, allow_edge: bool = False) -> bool:
        edge_m = -45.0 if allow_edge else 95.0
        x0, y0, x1, y1 = cx - bw / 2.0, cy - bh / 2.0, cx + bw / 2.0, cy + bh / 2.0
        if x0 < edge_m or x1 > w_mil - edge_m or y0 < edge_m or y1 > (h_mil - edge_m if allow_edge else antenna_keepout_y - 30.0):
            return False
        for bx0, by0, bx1, by1 in placed_boxes:
            if not (x1 <= bx0 or x0 >= bx1 or y1 <= by0 or y0 >= by1):
                return False
        return True

    def _place_near(ref: str, tx: float, ty: float, bw: float, bh: float, rot: int = 0, allow_edge: bool = False) -> None:
        step = 60.0
        max_ring = max(14, int(max(w_mil, h_mil) / step))
        for ring in range(0, max_ring):
            cands: List[Tuple[float, float, float]] = []
            for dx in range(-ring, ring + 1):
                for dy in range(-ring, ring + 1):
                    if max(abs(dx), abs(dy)) != ring:
                        continue
                    cx = round(tx + dx * step, 1)
                    cy = round(ty + dy * step, 1)
                    cands.append((math.hypot(cx - tx, cy - ty), cx, cy))
            cands.sort()
            for _, cx, cy in cands:
                if _fits(cx, cy, bw, bh, allow_edge=allow_edge):
                    pcb_comps[ref] = {"x": cx, "y": cy, "rot": rot}
                    placed_xy[ref] = (cx, cy)
                    placed_boxes.append((cx - bw / 2.0, cy - bh / 2.0, cx + bw / 2.0, cy + bh / 2.0))
                    return
        # Guaranteed fallback inside board center
        cx, cy = round(max(bw / 2 + 50, min(w_mil - bw / 2 - 50, tx)), 1), round(max(bh / 2 + 50, min(h_mil - bh / 2 - 50, ty)), 1)
        pcb_comps[ref] = {"x": cx, "y": cy, "rot": rot}
        placed_xy[ref] = (cx, cy)
        placed_boxes.append((cx - bw / 2.0, cy - bh / 2.0, cx + bw / 2.0, cy + bh / 2.0))

    # Area-weighted 2D quadrant/grid group centers (eliminates "empty top-left, crowded right" on ANY board!)
    group_centers: Dict[str, Tuple[float, float]] = {}
    usable_x0, usable_x1 = 420.0, max(560.0, w_mil - 420.0)
    usable_y0, usable_y1 = 360.0, max(500.0, min(h_mil - 320.0, antenna_keepout_y - 240.0))
    if n_groups == 1:
        group_centers[group_order[0]] = ((usable_x0 + usable_x1) / 2.0, (usable_y0 + usable_y1) / 2.0)
    elif n_groups == 2:
        group_centers[group_order[0]] = (usable_x0 + (usable_x1 - usable_x0) * 0.25, (usable_y0 + usable_y1) / 2.0)
        group_centers[group_order[1]] = (usable_x0 + (usable_x1 - usable_x0) * 0.75, (usable_y0 + usable_y1) / 2.0)
    elif n_groups == 3:
        # Balanced 2D triangle: top-left/mid-left, center-top, center-right/bottom-right so entire board stays balanced
        group_centers[group_order[0]] = (usable_x0 + (usable_x1 - usable_x0) * 0.22, usable_y0 + (usable_y1 - usable_y0) * 0.65)
        group_centers[group_order[1]] = (usable_x0 + (usable_x1 - usable_x0) * 0.55, usable_y0 + (usable_y1 - usable_y0) * 0.30)
        group_centers[group_order[2]] = (usable_x0 + (usable_x1 - usable_x0) * 0.80, usable_y0 + (usable_y1 - usable_y0) * 0.72)
    else:
        g_cols = math.ceil(n_groups / 2.0)
        for idx, gid in enumerate(group_order):
            row_i = idx // g_cols
            col_i = idx % g_cols
            fx = 0.5 if g_cols == 1 else col_i / (g_cols - 1)
            fy = 0.72 if row_i == 0 else 0.28
            group_centers[gid] = (
                usable_x0 + fx * (usable_x1 - usable_x0),
                usable_y0 + fy * (usable_y1 - usable_y0),
            )

    # Resolve effective perimeter edges for all edge-mounted parts and rebalance overloaded edges
    # around the board perimeter (left / bottom / right, keeping top clear for ESP32 RF antenna!)
    EDGE_PREFIXES = ("USB", "SW", "KEY", "BTN", "BT", "BAT", "DC", "TF", "SD", "RJ", "ETH", "AUDIO", "HDMI", "J")
    OUTWARD_ROT_BY_EDGE = {"bottom": 0, "right": 90, "top": 180, "left": 270}
    INWARD_VEC_BY_EDGE = {"bottom": (0.0, 1.0), "right": (-1.0, 0.0), "top": (0.0, -1.0), "left": (1.0, 0.0)}

    resolved_edge: Dict[str, str] = {}
    edge_parts_by_side: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in parts:
        ref = p["ref"]
        ru = ref.upper()
        if p["lcsc"] in ESP32_LCSC_IDS:
            resolved_edge[ref] = "top"
            continue
        edge = p["edge"]
        pkg_u = p["pkg"].upper()
        if not edge and ru.startswith(EDGE_PREFIXES):
            if ru.startswith(("USB", "DC")) or "USB-C" in pkg_u:
                edge = "bottom"
            elif ru.startswith(("SW", "KEY", "BTN", "BT", "BAT")) or "SMD-7P" in pkg_u:
                edge = "left"
            elif ru.startswith(("TF", "SD", "RJ", "ETH", "AUDIO", "HDMI")) or "PH2" in pkg_u:
                edge = "right"
        if edge in OUTWARD_ROT_BY_EDGE:
            resolved_edge[ref] = edge
            edge_parts_by_side[edge].append(p)

    # Rebalance perimeter when one edge piles up (>= 4 parts or >72% usable span) while other perimeter edges sit empty!
    avail_edges = ["left", "bottom", "right"] if has_ant else ["left", "bottom", "right", "top"]
    usable_edge_span = {
        "left": max(400.0, (antenna_keepout_y - 100.0 if has_ant else h_mil - 280.0) - 300.0),
        "right": max(400.0, (antenna_keepout_y - 100.0 if has_ant else h_mil - 280.0) - 300.0),
        "bottom": max(400.0, w_mil - 600.0),
        "top": 0.0 if has_ant else max(400.0, w_mil - 600.0),
    }

    def _part_span_on_edge(p_item: Dict[str, Any], ed: str) -> float:
        bw0, bh0 = _pcb_footprint_box_mil(p_item["ref"], p_item["pkg"], p_item["lcsc"])
        rot0 = OUTWARD_ROT_BY_EDGE[ed]
        rbw0, rbh0 = (bh0, bw0) if (rot0 % 180 == 90) else (bw0, bh0)
        return (rbw0 if ed in ("bottom", "top") else rbh0) + 120.0

    moved_perim_refs: set = set()
    for _rb_iter in range(8):
        loads = {e: sum(_part_span_on_edge(pi, e) for pi in edge_parts_by_side[e]) for e in avail_edges}
        counts = {e: len(edge_parts_by_side[e]) for e in avail_edges}
        ratios = {e: loads[e] / max(1.0, usable_edge_span[e]) for e in avail_edges}
        overloaded = [
            e for e in avail_edges
            if (counts[e] >= 4 and min(counts.values()) <= counts[e] - 2)
            or (counts[e] >= 3 and ratios[e] > 0.85)
        ]
        if not overloaded:
            break
        src_e = max(overloaded, key=lambda e: (counts[e], ratios[e]))
        # Choose movable candidate (never move USB/DC, already-moved, or explicitly locked parts; prefer switches/headers)
        movables = [
            pi for pi in edge_parts_by_side[src_e]
            if pi["ref"] not in moved_perim_refs and not pi.get("edge_locked") and not pi["ref"].upper().startswith(("USB", "DC"))
        ]
        if not movables:
            break
        movables.sort(key=lambda pi: (0 if pi["ref"].upper().startswith(("SW", "KEY", "BTN")) else (1 if pi["ref"].upper().startswith("J") else 2), _part_span_on_edge(pi, src_e), pi["ref"]))
        cand_p = movables[0]
        dst_e = min(
            (e for e in avail_edges if e != src_e),
            key=lambda e: (counts[e], ratios[e]),
        )
        new_dst_ratio = (loads[dst_e] + _part_span_on_edge(cand_p, dst_e)) / max(1.0, usable_edge_span[dst_e])
        if counts[dst_e] + 1 > counts[src_e] - 1 and new_dst_ratio >= ratios[src_e] - 0.12:
            break
        edge_parts_by_side[src_e].remove(cand_p)
        edge_parts_by_side[dst_e].append(cand_p)
        moved_perim_refs.add(cand_p["ref"])
        resolved_edge[cand_p["ref"]] = dst_e
        cand_p["edge"] = dst_e
        # Reset rotation to follow the newly assigned outward edge unless explicitly set for that edge
        cand_p["pcb_rot"] = None

    def _pcb_priority(p: Dict[str, Any]) -> Tuple[int, str]:
        ru = p["ref"].upper()
        if p["lcsc"] in ESP32_LCSC_IDS:
            return (0, p["ref"])
        if p["ref"] in resolved_edge or p["edge"] or ru.startswith(EDGE_PREFIXES):
            return (1, p["ref"])
        if ru.startswith("U"):
            return (2, p["ref"])
        if ru.startswith(("Q", "LED")):
            return (3, p["ref"])
        return (4, p["ref"])

    # Track per-edge slot offsets so multiple connectors on the same edge spread evenly around the perimeter
    edge_slot_count: Dict[str, int] = defaultdict(int)
    edge_total_count: Dict[str, int] = {e: len(v) for e, v in edge_parts_by_side.items()}
    led_row_count = 0
    group_edge_anchors: Dict[str, List[Tuple[float, float]]] = defaultdict(list)

    for p in sorted(parts, key=_pcb_priority):
        ref = p["ref"]
        ru = ref.upper()
        bw, bh = _pcb_footprint_box_mil(ref, p["pkg"], p["lcsc"])
        if p["lcsc"] in ESP32_LCSC_IDS:
            _place_near(ref, w_mil * 0.5, h_mil - bh / 2.0 - 40.0, bw, bh, rot=0, allow_edge=True)
            edge_inward_dir[ref] = (0.0, -1.0)
            continue

        edge = resolved_edge.get(ref, p["edge"])
        pkg_u = p["pkg"].upper()
        if edge in OUTWARD_ROT_BY_EDGE:
            rot = p["pcb_rot"] if p["pcb_rot"] is not None else OUTWARD_ROT_BY_EDGE[edge]
            rbw, rbh = (bh, bw) if (rot % 180 == 90) else (bw, bh)
            slot_i = edge_slot_count[edge]
            edge_slot_count[edge] += 1
            n_slots = max(1, edge_total_count.get(edge, 1))
            # Flush inset so physical plugs/switches align cleanly with board edge (never recessed 6mm inside,
            # while PH2.0 SMD front anchor pads extending 182mil from origin stay safely >=20mil inside board outline!)
            is_ph2_like = ("PH2" in pkg_u) or ru.startswith(("BT", "BAT"))
            flush_x = 205.0 if is_ph2_like else max(135.0, min(rbw / 2.0, 175.0))
            flush_y = 205.0 if is_ph2_like else max(125.0, min(rbh / 2.0, 165.0))
            # Even slot distribution across the ENTIRE usable edge (clear of corner holes AND RF antenna keepout!)
            frac = 0.50 if n_slots == 1 else (slot_i + 0.5) / float(n_slots)
            side_y_lo = 340.0
            side_y_hi = max(side_y_lo + 120.0, min(h_mil - 340.0, (antenna_keepout_y - rbh / 2.0 - 80.0) if has_ant else h_mil - 340.0))
            horiz_x_lo = 360.0
            horiz_x_hi = max(horiz_x_lo + 120.0, w_mil - 360.0)
            if edge == "left":
                tx, ty = flush_x, side_y_lo + frac * (side_y_hi - side_y_lo)
            elif edge == "right":
                tx, ty = w_mil - flush_x, side_y_lo + frac * (side_y_hi - side_y_lo)
            elif edge == "bottom":
                bx_frac = 0.25 if (ru.startswith(("USB", "DC")) and n_slots <= 2) else frac
                tx, ty = horiz_x_lo + bx_frac * (horiz_x_hi - horiz_x_lo), flush_y
            else:  # top
                tx, ty = horiz_x_lo + frac * (horiz_x_hi - horiz_x_lo), min(h_mil - flush_y, antenna_keepout_y - rbh / 2.0 - 20.0)
            _place_near(ref, tx, ty, rbw, rbh, rot=rot, allow_edge=True)
            edge_inward_dir[ref] = INWARD_VEC_BY_EDGE[edge]
            px_e, py_e = placed_xy[ref]
            ix_e, iy_e = INWARD_VEC_BY_EDGE[edge]
            group_edge_anchors[p["group"]].append((px_e + ix_e * 360.0, py_e + iy_e * 360.0))
            continue

        # Align indicator/breathing LEDs neatly in a clean visible row near upper-center when >= 2 LEDs exist
        if ru.startswith("LED") and not p["near"]:
            led_x = usable_x0 + 180.0 + (led_row_count % 5) * 200.0
            led_y = usable_y1 - 60.0 - (led_row_count // 5) * 180.0
            led_row_count += 1
            _place_near(ref, min(usable_x1, led_x), max(usable_y0, led_y), bw, bh, rot=p["pcb_rot"] or 0, allow_edge=False)
            continue

        # Functional ICs (U* without explicit `near`) stay balanced across the 2D `group_centers` grid
        # (blended gently with their own group's perimeter connectors) instead of snowballing onto one side!
        if ru.startswith("U") and not p["near"]:
            gx, gy = group_centers[p["group"]]
            anchors = group_edge_anchors.get(p["group"])
            if anchors:
                ax = sum(pt[0] for pt in anchors) / len(anchors)
                ay = sum(pt[1] for pt in anchors) / len(anchors)
                tx_ic = max(usable_x0, min(usable_x1, gx * 0.55 + ax * 0.45))
                ty_ic = max(usable_y0, min(usable_y1, gy * 0.55 + ay * 0.45))
            else:
                tx_ic, ty_ic = gx, gy
            _place_near(ref, tx_ic, ty_ic, bw, bh, rot=p["pcb_rot"] or 0, allow_edge=False)
            continue

        # Resolve target parent for passives & explicitly paired parts:
        # explicit `near` first -> same-group placed IC/connector -> highest-affinity placed part!
        parent_ref = p["near"] if (p["near"] and p["near"] in placed_xy) else ""
        if not parent_ref and affinity_scores.get(ref):
            ranked = sorted(
                (
                    (
                        1 if part_by_ref.get(other, {}).get("group") == p["group"] else 0,
                        sc,
                        other,
                    )
                    for other, sc in affinity_scores[ref].items()
                    if other in placed_xy
                ),
                key=lambda item: (-item[0], -item[1], item[2]),
            )
            if ranked:
                parent_ref = ranked[0][2]

        if parent_ref and parent_ref in placed_xy:
            px, py = placed_xy[parent_ref]
            # If binding near an edge connector (e.g. USB CC resistors), bias target INWARD toward the pin side (never behind/inside shell!)
            ix, iy = edge_inward_dir.get(parent_ref, (0.0, 0.0))
            _place_near(ref, px + ix * 240.0, py + iy * 240.0, bw, bh, rot=p["pcb_rot"] or 0, allow_edge=False)
        else:
            gx, gy = group_centers[p["group"]]
            _place_near(ref, gx, gy, bw, bh, rot=p["pcb_rot"] or 0, allow_edge=False)

    # Propagate semantic metadata (group, edge, near, role) into pcb_comps for Pin-Aware pcb_placer.py!
    for p in parts:
        ref = p["ref"]
        if ref in pcb_comps:
            pcb_comps[ref]["group"] = p["group"]
            if p["edge"]:
                pcb_comps[ref]["edge"] = p["edge"]
            if p["near"]:
                pcb_comps[ref]["near"] = p["near"]
            if p["role"]:
                pcb_comps[ref]["role"] = p["role"]

    pcb_blueprint: Dict[str, Any] = {
        "board_title": str(circuit.get("board_title") or circuit.get("project_name") or "").strip(),
        "width_mm": width_mm,
        "height_mm": height_mm,
        "layers": layers,
        "corner_radius_mil": 118.0,
        "free_prototype_eligible": width_mm <= 100.0 and height_mm <= 100.0,
        "assembly_mode": assembly_mode,
        "antenna_keepout_y": antenna_keepout_y,
        "mounting_holes": mounting_holes,
        "module_courtyards": list(circuit.get("module_courtyards") or []),
        "silkscreen_labels": dict(circuit.get("silkscreen_labels") or {}),
        "components": pcb_comps,
    }

    return sch_blueprint, pcb_blueprint


def _infer_signal_bus_and_dir(net_name: str, gpio: str, usb_pins: List[str]) -> Tuple[str, str]:
    up = net_name.strip().upper()
    if gpio in usb_pins or up in {"USB_DN", "USB_DP", "USB_DM", "D_N", "D_P"} or up.startswith("USB_D"):
        return "usb", "bidir"
    if any(tok in up for tok in ("_SDA", "I2C_SDA")):
        return "i2c", "bidir"
    if any(tok in up for tok in ("_SCL", "I2C_SCL")):
        return "i2c", "output"
    if any(tok in up for tok in ("_MISO", "SPI_MISO")):
        return "spi", "input"
    if any(tok in up for tok in ("_SCK", "_SCLK", "_MOSI", "_CS", "_NSS", "SPI_")):
        return "spi", "output"
    if any(tok in up for tok in ("_RX", "RXD", "UART_RX")):
        return "uart", "input"
    if any(tok in up for tok in ("_TX", "TXD", "UART_TX")):
        return "uart", "output"
    if any(tok in up for tok in ("_PWM", "_BL", "BACKLIGHT", "BUZZ", "SERVO", "MOTOR")):
        return "pwm", "pwm"
    if any(tok in up for tok in ("_ADC", "_AIN", "_SENSE", "VBAT_DIV", "NTC")):
        return "adc", "adc"
    if any(tok in up for tok in ("_INT", "_IRQ", "_BTN", "_KEY", "_SW", "_DET", "_CD", "_STAT")):
        return "gpio", "input"
    return "gpio", "output"


def export_pinmap_from_circuit(
    circuit: Dict[str, Any],
    *,
    out_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Deterministically derive schema-valid spec/pinmap.json from circuit.json.

    Translates ESP32 physical symbol pin numbers (e.g. ESP32-S3 Pin 8 -> GPIO15, Pin 19 -> GPIO11)
    via verified LCSC symbol pin tables so LLMs NEVER confuse physical pin indices with GPIO numbers!
    Returns None if the circuit does not contain an ESP32 MCU (e.g. pure 555 analog board).
    """
    expanded = expand_circuit_blocks(circuit)
    raw_parts = expanded.get("parts") or []
    raw_nets = expanded.get("nets") or {}

    part_group: Dict[str, str] = {}
    mcu_ref: Optional[str] = None
    mcu_lcsc: Optional[str] = None
    for rp in raw_parts:
        ref = str(rp.get("ref", "")).strip()
        if not ref:
            continue
        lcsc, _ = resolve_part_lcsc(rp)
        part_group[ref] = str(rp.get("group") or "MAIN").strip()
        if lcsc in ESP32_MCU_META and mcu_ref is None:
            mcu_ref = ref
            mcu_lcsc = lcsc

    if not mcu_ref or not mcu_lcsc:
        return None

    meta = ESP32_MCU_META[mcu_lcsc]
    pin_to_gpio: Dict[str, str] = dict(meta["pin_to_gpio"])
    # Overlay cached LCSC symbol pin names when available (only standard IO<n> / GPIO<n> names)
    for cp in get_cached_pins(mcu_lcsc):
        pnum = str(cp.get("num", "")).strip()
        pname = str(cp.get("name", "")).strip().upper()
        m_io = re.match(r"^(?:GP)?IO(\d+)$", pname)
        if pnum and m_io:
            pin_to_gpio[pnum] = f"GPIO{m_io.group(1)}"

    usb_pins = list(meta.get("usb_pins") or [])
    boot_pin = str(meta.get("boot_pin") or "GPIO0")
    locked_pins: List[str] = []
    signals: List[Dict[str, Any]] = []
    has_i2c_pullup = False

    def _pin_sort(item: Tuple[str, str, List[List[str]]]) -> Tuple[int, str]:
        pnum = item[0]
        return (int(pnum) if pnum.isdigit() else 999, pnum)

    mcu_connections: List[Tuple[str, str, List[List[str]]]] = []
    for net_name, pin_list in raw_nets.items():
        norm_pins = [[str(pair[0]).strip(), str(pair[1]).strip()] for pair in (pin_list or []) if len(pair) >= 2]
        if _is_gnd_net(net_name) or _is_power_net(net_name):
            continue
        for pref, pnum in norm_pins:
            if pref == mcu_ref:
                mcu_connections.append((pnum, str(net_name).strip(), norm_pins))

    for pnum, net_name, norm_pins in sorted(mcu_connections, key=_pin_sort):
        gpio = pin_to_gpio.get(pnum)
        if not gpio:
            continue
        other_refs = [pref for pref, _ in norm_pins if pref != mcu_ref]
        # Skip dedicated hardware BOOT button net on strapping boot_pin (handled by auto_download, not peripheral signal)
        if gpio == boot_pin and other_refs and all(r.upper().startswith(("SW", "R", "C", "Q")) for r in other_refs):
            continue
        bus_type, direction = _infer_signal_bus_and_dir(net_name, gpio, usb_pins)
        if bus_type == "i2c" and any(r.upper().startswith("R") for r in other_refs):
            has_i2c_pullup = True
        # Pick block_id from first peripheral component's group (prefer non-MCU group)
        block_id = ""
        for oref in other_refs:
            grp = part_group.get(oref, "")
            if grp and grp.upper() != "MCU":
                block_id = grp
                break
        if not block_id:
            block_id = net_name.split("_")[0] if "_" in net_name else "MCU"
        entry: Dict[str, Any] = {
            "name": net_name,
            "gpio": gpio,
            "physical_pin": pnum,
            "block_id": block_id,
            "direction": direction,
            "bus_type": bus_type,
        }
        if bus_type == "usb":
            entry["locked"] = True
            if gpio not in locked_pins:
                locked_pins.append(gpio)
        signals.append(entry)

    # Ensure native USB pins appear in locked_pins when USB block is present
    if any(s["bus_type"] == "usb" for s in signals):
        for upin in usb_pins:
            if upin not in locked_pins:
                locked_pins.append(upin)

    pinmap: Dict[str, Any] = {
        "mcu_family": meta["mcu_family"],
        "mcu_model": meta["mcu_model"],
        "mcu_lcsc": mcu_lcsc,
        "mcu_ref": mcu_ref,
        "locked_pins": locked_pins,
        "i2c_board_pullups_enabled": has_i2c_pullup,
        "signals": signals,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(pinmap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return pinmap


def recommend_layer_count(
    expanded_circuit: Dict[str, Any],
    sch_bp: Dict[str, Any],
    pcb_bp: Dict[str, Any],
) -> Dict[str, Any]:
    """Recommend optimal PCB layer count (2 / 4 / 6) based on part count, net count, and fine-pitch IC density."""
    comp_count = len(sch_bp.get("components") or {})
    net_count = len(expanded_circuit.get("nets") or sch_bp.get("nets") or {})
    actual_layers = int(pcb_bp.get("layers", 2) or 2)
    fine_tokens = (
        "qfn", "lga", "bga", "fpc", "lqfp", "wqfn", "mipi", "esp32p4", "esp32-p4",
        "lis3dh", "bme280", "es8311", "ns4168", "rk3566", "h618", "w5500", "yt8531",
    )
    fine_pitch_count = 0
    for p in (expanded_circuit.get("parts") or []):
        blob = " ".join(
            str(p.get(k, "") or "") for k in ("part", "desc", "name", "footprint", "package", "lcsc")
        ).lower()
        if any(tok in blob for tok in fine_tokens):
            fine_pitch_count += 1
    # A module contains its own flash/RAM routing. Passive count alone is
    # a poor proxy for external escape density. Never downgrade a bare BGA.
    parts = expanded_circuit.get("parts") or []
    module = any(str(p.get("part", "")).lower() == "esp32_s3" or
                 str(p.get("lcsc", "")).upper() == "C2913202" or
                 "esp32-s3-wroom" in str(p).lower() for p in parts)
    demanding = any(token in str(parts).lower() for token in
                    ("bga", "lpddr", "ddr3", "ddr4", "mipi", "rk3566", "h618", "esp32-p4"))
    if module and not demanding and comp_count <= 85 and net_count < 65:
        rec = 4
    elif comp_count >= 60 or (comp_count >= 48 and fine_pitch_count >= 2) or net_count >= 55:
        rec = 6
    elif comp_count >= 28 or net_count >= 25 or fine_pitch_count >= 1:
        rec = 4
    else:
        rec = 2
    hint: Optional[str] = None
    if actual_layers < rec and rec == 6:
        hint = (
            f"Dense board ({comp_count} parts, {net_count} nets, {fine_pitch_count} fine-pitch parts): "
            f"strongly recommend board.layers=6 (free JLCPCB 6L <=10x10cm) for first-pass DRC=0 routing."
        )
    elif actual_layers < rec and rec == 4:
        hint = (
            f"Medium-density board ({comp_count} parts, {net_count} nets): "
            f"recommend board.layers=4 for cleaner GND/power planes and faster routing."
        )
    return {
        "layers": actual_layers,
        "recommended_layers": rec,
        "fine_pitch_count": fine_pitch_count,
        "net_count": net_count,
        "layer_hint": hint,
    }


BOARD_DIR = Path(__file__).resolve().parents[1] / "templates" / "boards"
BOARD_TITLES = {
    "555-breath": "TLC555 呼吸灯 LED Type-C TP4056",
    "s3-gateway": "ESP32-S3 工业网关 W5500 以太网 RS485 SPI",
    "p4-media": "ESP32-P4 多媒体终端 MIPI 显示 摄像 音频 TF"
}


def list_boards(query: str, check: bool) -> int:
    rows = []
    for key, title in BOARD_TITLES.items():
        text = (key + " " + title).casefold().replace("-", "")
        if not all(word.replace("-", "") in text for word in query.casefold().split()):
            continue
        row = {"id": key, "title": title}
        rows.append(row)
        if check:
            try:
                data = json.loads((BOARD_DIR / f"{key}.json").read_text(encoding="utf-8"))
                sch, pcb = compile_circuit_to_blueprints(data)
                errors = validate_sch_blueprint(sch) + validate_pcb_blueprint(pcb)
                advice = recommend_layer_count(expand_circuit_blocks(data), sch, pcb)
                row.update(components=len(sch["components"]), layers=advice["layers"], errors=errors)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                row["errors"] = [str(exc)]
    ok = bool(rows) and not any(row.get("errors") for row in rows)
    print(json.dumps({"ok": ok, "checked": check, "boards": rows}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Zero-Coordinate Circuit Netlist -> Schematic & PCB Blueprint Compiler")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cat = sub.add_parser("catalog", help="Print 70+ LCSC-verified basic part aliases (0.05s, zero blind searches)")
    p_cat.add_argument("--filter", default="", help="Optional substring filter (e.g. '0603', 'esp32', '555', 'led')")

    p_cmp = sub.add_parser("compile", help="Compile zero-coordinate circuit.json into validated sch_blueprint.json + pcb_blueprint.json")
    p_cmp.add_argument("--circuit", required=True, help="Path to compact circuit.json")
    p_cmp.add_argument("--project", required=True, help="Target project directory (writes hardware/sch_blueprint.json & pcb_blueprint.json)")
    p_cmp.add_argument("--pinmap-out", help="Optional path to also export deterministic true-GPIO spec/pinmap.json")

    p_comp = sub.add_parser("compose", help="Compile a ~15-line high-level intent.json -> hardware/circuit.json + validated blueprints (auto GPIO + power stitching!)")
    p_comp.add_argument("--intent", help="Path to compact intent.json")
    p_comp.add_argument("--project", help="Target project directory (writes hardware/circuit.json, sch/pcb_blueprint.json & pinmap_auto.json)")
    p_comp.add_argument("--list-modules", action="store_true", help="List supported high-level modules, MCUs, and power options")

    p_pm = sub.add_parser("export-pinmap", help="Deterministically export true-GPIO spec/pinmap.json from circuit.json (zero pin-vs-GPIO hallucination)")
    p_pm.add_argument("--circuit", required=True, help="Path to compact circuit.json")
    p_pm.add_argument("--out", required=True, help="Output path for schema-valid spec/pinmap.json")

    p_bld = sub.add_parser("build", help="One-command compile + run fast_pipeline (--mode turbo or speed) straight to 2D PCB")
    p_bld.add_argument("--circuit", required=True, help="Path to compact circuit.json")
    p_bld.add_argument("--project", required=True, help="Target project directory")
    p_bld.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_bld.add_argument("--project-name", help="Optional JLCEDA project name to auto-create & open first")
    p_bld.add_argument("--mode", choices=["turbo", "speed"], default="turbo", help="Fast pipeline mode (default: turbo)")
    p_bld.add_argument("--resume", action="store_true", help="Cache/reuse matching offline schematic fit and PCB route")
    clone = sub.add_parser("from-template", help="Copy circuit inputs into a new project and compile offline")
    library = sub.add_parser("templates", help="Search bundled circuit templates")
    library.add_argument("--filter", default="")
    library.add_argument("--check", action="store_true", help="Compile and validate selected blueprints offline")
    origin = clone.add_mutually_exclusive_group(required=True)
    origin.add_argument("--circuit")
    origin.add_argument("--template", choices=sorted(BOARD_TITLES))
    clone.add_argument("--project", required=True)
    clone.add_argument("--name", required=True)
    p_bld.add_argument("--dry-run", action="store_true", help="Compile blueprints & print pipeline plan without invoking EDA")

    args = parser.parse_args(argv)

    if args.cmd == "templates":
        return list_boards(args.filter, args.check)

    if args.cmd == "compose":
        from board_composer import MODULE_CATALOG, MCU_GPIO_POOLS, compose_circuit_from_intent  # noqa: E402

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
        if not args.intent or not args.project:
            parser.error("compose requires --intent and --project (or --list-modules)")
        try:
            intent_obj = json.loads(Path(args.intent).read_text(encoding="utf-8-sig"))
            circuit_obj, compose_report = compose_circuit_from_intent(intent_obj)
        except (OSError, ValueError) as exc:
            print(json.dumps({"ok": False, "stage": "intent_validation", "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        proj = Path(args.project).resolve()
        hw = proj / "hardware"
        hw.mkdir(parents=True, exist_ok=True)
        circuit_path = hw / "circuit.json"
        circuit_path.write_text(json.dumps(circuit_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        rc = main(["compile", "--circuit", str(circuit_path), "--project", str(proj)])
        if rc == 0:
            compose_report_path = hw / "compose_report.json"
            compose_report_path.write_text(json.dumps(compose_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return rc

    if args.cmd == "from-template":
        path = BOARD_DIR / f"{args.template}.json" if args.template else Path(args.circuit)
        try:
            source = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        if not isinstance(source, dict) or not args.name.strip():
            parser.error("Expected a circuit object and a non-empty name")
        source["project_name"] = args.name
        project = Path(args.project)
        if project.exists():
            parser.error("Template destination must be a new directory")
        project.mkdir(parents=True)
        target = project / "hardware" / "circuit.json"
        target.parent.mkdir()
        target.write_text(json.dumps(source, ensure_ascii=False, indent=2), encoding="utf-8")
        return main(["compile", "--circuit", str(target), "--project", str(project)])

    if args.cmd == "catalog":
        flt = args.filter.strip().lower()
        out = {
            k: f"{v['lcsc']} | {v['desc']}"
            for k, v in COMMON_LCSC_PARTS.items()
            if not flt or flt in k or flt in v["lcsc"].lower() or flt in v["desc"].lower()
        }
        print(json.dumps({"count": len(out), "parts": out}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "export-pinmap":
        circuit = json.loads(Path(args.circuit).read_text(encoding="utf-8"))
        out_p = Path(args.out).resolve()
        pinmap = export_pinmap_from_circuit(circuit, out_path=out_p)
        if pinmap is None:
            print(json.dumps({"ok": False, "error": "No ESP32 MCU found in circuit.json."}, ensure_ascii=False, indent=2))
            return 1
        print(
            json.dumps(
                {
                    "ok": True,
                    "out": str(out_p),
                    "mcu_family": pinmap["mcu_family"],
                    "mcu_model": pinmap["mcu_model"],
                    "signal_count": len(pinmap["signals"]),
                    "locked_pins": pinmap["locked_pins"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.cmd in ("compile", "build"):
        circuit = json.loads(Path(args.circuit).read_text(encoding="utf-8"))
        expanded_preview = expand_circuit_blocks(circuit)
        block_ref_map_out = expanded_preview.get("_block_ref_map") or {}
        try:
            sch_bp, pcb_bp = compile_circuit_to_blueprints(circuit)
        except ValueError as exc:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "stage": "offline_pin_check",
                        "error": str(exc),
                        "block_ref_map": block_ref_map_out,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1
        sch_errs = validate_sch_blueprint(sch_bp)
        pcb_errs = validate_pcb_blueprint(pcb_bp)
        proj = Path(args.project).resolve()
        hw = proj / "hardware"
        hw.mkdir(parents=True, exist_ok=True)
        sch_out = hw / "sch_blueprint.json"
        pcb_out = hw / "pcb_blueprint.json"
        sch_out.write_text(json.dumps(sch_bp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pcb_out.write_text(json.dumps(pcb_bp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pinmap_auto_out = hw / "pinmap_auto.json"
        pinmap_obj = export_pinmap_from_circuit(circuit, out_path=pinmap_auto_out)
        explicit_pinmap = getattr(args, "pinmap_out", None)
        if explicit_pinmap and pinmap_obj is not None:
            ep = Path(explicit_pinmap).resolve()
            ep.parent.mkdir(parents=True, exist_ok=True)
            ep.write_text(json.dumps(pinmap_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        layer_advice = recommend_layer_count(expanded_preview, sch_bp, pcb_bp)
        summary: Dict[str, Any] = {
            "ok": not sch_errs and not pcb_errs,
            "sch_blueprint": str(sch_out),
            "pcb_blueprint": str(pcb_out),
            "pinmap_auto": str(pinmap_auto_out) if pinmap_obj is not None else None,
            "component_count": len(sch_bp["components"]),
            "net_count": layer_advice["net_count"],
            "zone_count": len(sch_bp["zones"]),
            "layers": layer_advice["layers"],
            "recommended_layers": layer_advice["recommended_layers"],
            "layer_hint": layer_advice["layer_hint"],
            "block_ref_map": block_ref_map_out,
            "sch_errors": sch_errs,
            "pcb_errors": pcb_errs,
        }
        if args.cmd == "compile" or not summary["ok"]:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0 if summary["ok"] else 1

        pipe_res = run_pipeline(
            proj,
            mode=args.mode,
            session=args.session,
            project_name=args.project_name or circuit.get("project_name"),
            skip_pre_eda=(args.mode == "turbo"),
            dry_run=args.dry_run,
            resume=args.resume,
        )
        print(json.dumps({"compile": summary, "pipeline": pipe_res}, ensure_ascii=False, indent=2))
        return 0 if pipe_res.get("ok") else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
