#!/usr/bin/env python3
"""LCSC (立创商城) Component Lookup, Basic-Parts Advisor & BOM Stock Validator.

Zero external dependencies (Python 3.10+ stdlib). Provides:
1. Curated verified ESP32 / JLCPCB SMT Basic-Parts local catalog (offline-safe & deterministic).
2. LCSC C-number format & BOM availability validation with in-stock substitute recommendations.
3. Optional live JLCEDA Pro system library lookup bridge via scripts/eda_bridge.py.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

LCSC_CATALOG: List[Dict[str, Any]] = [
    {
        "lcsc_part": "C2913202",
        "name": "ESP32-S3-WROOM-1-N16R8",
        "category": "mcu",
        "package": "SMD-41P (18x25.5mm)",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 26.5,
        "keywords": ["esp32-s3", "wroom", "n16r8", "wifi", "ble", "psram", "mcu"],
    },
    {
        "lcsc_part": "C2934560",
        "name": "ESP32-C3-MINI-1-N4",
        "category": "mcu",
        "package": "SMD-53P (13.2x16.6mm)",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 10.8,
        "keywords": ["esp32-c3", "mini", "n4", "riscv", "wifi", "ble", "mcu"],
    },
    {
        "lcsc_part": "C5362285",
        "name": "ESP32-C6-WROOM-1-N4",
        "category": "mcu",
        "package": "SMD-41P (18x25.5mm)",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 16.5,
        "keywords": ["esp32-c6", "wifi6", "zigbee", "thread", "matter", "mcu"],
    },
    {
        "lcsc_part": "C6186",
        "name": "AMS1117-3.3",
        "category": "ldo",
        "package": "SOT-223",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.35,
        "keywords": ["ldo", "3.3v", "ams1117", "1a", "regulator", "power"],
    },
    {
        "lcsc_part": "C84681",
        "name": "CH340C",
        "category": "usb_uart",
        "package": "SOP-16",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 2.40,
        "keywords": ["ch340", "ch340c", "uart", "usb", "auto-download", "烧录"],
    },
    {
        "lcsc_part": "C165948",
        "name": "TYPE-C-31-M-12 (16P)",
        "category": "connector",
        "package": "USB-C-SMD-16P",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.65,
        "keywords": ["type-c", "usb-c", "usb", "16p", "connector"],
    },
    {
        "lcsc_part": "C23186",
        "name": "5.1kΩ ±1% 0603",
        "category": "resistor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.01,
        "keywords": ["5.1k", "cc", "resistor", "0603", "type-c"],
    },
    {
        "lcsc_part": "C25804",
        "name": "10kΩ ±1% 0603",
        "category": "resistor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.01,
        "keywords": ["10k", "pullup", "en", "resistor", "0603"],
    },
    {
        "lcsc_part": "C21190",
        "name": "1kΩ ±1% 0603",
        "category": "resistor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.01,
        "keywords": ["1k", "led", "resistor", "0603"],
    },
    {
        "lcsc_part": "C14663",
        "name": "100nF (0.1uF) 50V X7R 0603",
        "category": "capacitor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.02,
        "keywords": ["100nf", "0.1uf", "decoupling", "capacitor", "0603"],
    },
    {
        "lcsc_part": "C19702",
        "name": "10uF 16V X5R 0805",
        "category": "capacitor",
        "package": "0805",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.06,
        "keywords": ["10uf", "bulk", "ldo", "capacitor", "0805"],
    },
    {
        "lcsc_part": "C2149",
        "name": "SS8050-J3Y NPN",
        "category": "transistor",
        "package": "SOT-23",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.08,
        "keywords": ["ss8050", "npn", "sot-23", "auto-download", "transistor"],
    },
    {
        "lcsc_part": "C318884",
        "name": "TS-1187A-B-A-B Tactile Switch",
        "category": "switch",
        "package": "SMD-4P (5.1x5.1mm)",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.15,
        "keywords": ["switch", "button", "reset", "boot", "tactile", "按键"],
    },
    {
        "lcsc_part": "C72043",
        "name": "LED Emerald Green 0603",
        "category": "led",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.04,
        "keywords": ["led", "green", "status", "0603", "指示灯"],
    },
    {
        "lcsc_part": "C492401",
        "name": "1x8P 2.54mm Female Header",
        "category": "header",
        "package": "HDR-F-2.54_1x8",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 0.30,
        "keywords": ["header", "female", "1x8", "2.54mm", "排母", "tft"],
    },
    {
        "lcsc_part": "C492396",
        "name": "1x3P 2.54mm Female Header",
        "category": "header",
        "package": "HDR-F-2.54_1x3",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 0.18,
        "keywords": ["header", "female", "1x3", "2.54mm", "排母", "sensor"],
    },
    {
        "lcsc_part": "C124378",
        "name": "1x4P 2.54mm Female Header",
        "category": "header",
        "package": "HDR-F-2.54_1x4",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 0.20,
        "keywords": ["header", "female", "1x4", "2.54mm", "排母", "oled", "i2c"],
    },
    {
        "lcsc_part": "C701342",
        "name": "ESP32-WROOM-32E-N4",
        "category": "mcu",
        "package": "SMD-38P (18x25.5mm)",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 13.5,
        "keywords": ["esp32", "esp32-wroom-32e", "classic", "wifi", "bt", "mcu"],
    },
    {
        "lcsc_part": "C23162",
        "name": "4.7kΩ ±1% 0603",
        "category": "resistor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.01,
        "keywords": ["4.7k", "i2c", "pullup", "resistor", "0603"],
    },
    {
        "lcsc_part": "C23345",
        "name": "22Ω ±1% 0603",
        "category": "resistor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.01,
        "keywords": ["22r", "22ohm", "usb", "series", "resistor", "0603"],
    },
    {
        "lcsc_part": "C22775",
        "name": "100Ω ±1% 0603",
        "category": "resistor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.01,
        "keywords": ["100r", "100ohm", "resistor", "0603"],
    },
    {
        "lcsc_part": "C22975",
        "name": "2.2kΩ ±1% 0603",
        "category": "resistor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.01,
        "keywords": ["2.2k", "i2c", "pullup", "resistor", "0603"],
    },
    {
        "lcsc_part": "C25803",
        "name": "100kΩ ±1% 0603",
        "category": "resistor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.01,
        "keywords": ["100k", "pulldown", "resistor", "0603"],
    },
    {
        "lcsc_part": "C19666",
        "name": "4.7uF 16V X5R 0603",
        "category": "capacitor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.04,
        "keywords": ["4.7uf", "decoupling", "ldo", "capacitor", "0603"],
    },
    {
        "lcsc_part": "C45783",
        "name": "22uF 16V X5R 0805",
        "category": "capacitor",
        "package": "0805",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.09,
        "keywords": ["22uf", "bulk", "ldo", "wifi", "capacitor", "0805"],
    },
    {
        "lcsc_part": "C15849",
        "name": "1uF 16V X5R 0603",
        "category": "capacitor",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.02,
        "keywords": ["1uf", "decoupling", "en", "capacitor", "0603"],
    },
    {
        "lcsc_part": "C7519",
        "name": "USBLC6-2SC6 USB ESD Protection",
        "category": "esd",
        "package": "SOT-23-6",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.45,
        "keywords": ["esd", "tvs", "usb", "usblc6", "protection", "sot-23-6"],
    },
    {
        "lcsc_part": "C20917",
        "name": "AO3400A 30V 5.7A N-MOSFET",
        "category": "mosfet",
        "package": "SOT-23",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.14,
        "keywords": ["mosfet", "nmos", "ao3400", "switch", "relay", "pwm", "sot-23"],
    },
    {
        "lcsc_part": "C8678",
        "name": "SS34 40V 3A Schottky Diode",
        "category": "diode",
        "package": "SMA",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.12,
        "keywords": ["diode", "schottky", "ss34", "flyback", "power", "sma"],
    },
    {
        "lcsc_part": "C81598",
        "name": "1N4148WS Fast Switching Diode",
        "category": "diode",
        "package": "SOD-323",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.05,
        "keywords": ["diode", "1n4148", "flyback", "signal", "sod-323"],
    },
    {
        "lcsc_part": "C2286",
        "name": "LED Red 0603",
        "category": "led",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.04,
        "keywords": ["led", "red", "power", "0603", "指示灯"],
    },
    {
        "lcsc_part": "C72041",
        "name": "LED Blue 0603",
        "category": "led",
        "package": "0603",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.04,
        "keywords": ["led", "blue", "status", "0603", "指示灯"],
    },
    {
        "lcsc_part": "C2761795",
        "name": "WS2812B-2020 Addressable RGB LED",
        "category": "led",
        "package": "SMD-2020",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 0.40,
        "keywords": ["ws2812", "rgb", "neopixel", "led", "灯珠"],
    },
    {
        "lcsc_part": "C23659",
        "name": "ME6211C33M5G-N 3.3V 500mA LDO",
        "category": "ldo",
        "package": "SOT-23-5",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.28,
        "keywords": ["ldo", "3.3v", "me6211", "low-dropout", "battery", "power"],
    },
    {
        "lcsc_part": "C78989",
        "name": "SY8089AAAC 2A Sync Buck Converter",
        "category": "dcdc",
        "package": "SOT-23-5",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.65,
        "keywords": ["buck", "dcdc", "sy8089", "3.3v", "2a", "power"],
    },
    {
        "lcsc_part": "C16581",
        "name": "TP4056 1A Li-Ion Battery Charger",
        "category": "charger",
        "package": "SOP-8-EP",
        "smt_basic": True,
        "in_stock": True,
        "unit_price_cny": 0.45,
        "keywords": ["tp4056", "charger", "lipo", "battery", "锂电池", "充电"],
    },
    {
        "lcsc_part": "C295747",
        "name": "PH2.0-2P Horizontal Battery Connector",
        "category": "connector",
        "package": "CONN-TH_2P-P2.00",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 0.15,
        "keywords": ["jst", "ph2.0", "battery", "2p", "connector", "锂电池座"],
    },
    {
        "lcsc_part": "C492395",
        "name": "1x2P 2.54mm Female Header",
        "category": "header",
        "package": "HDR-F-2.54_1x2",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 0.14,
        "keywords": ["header", "female", "1x2", "2.54mm", "排母"],
    },
    {
        "lcsc_part": "C492399",
        "name": "1x6P 2.54mm Female Header",
        "category": "header",
        "package": "HDR-F-2.54_1x6",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 0.25,
        "keywords": ["header", "female", "1x6", "2.54mm", "排母"],
    },
    {
        "lcsc_part": "C96552",
        "name": "SMD Passive Buzzer 5x5mm",
        "category": "buzzer",
        "package": "BUZZER-SMD_5x5",
        "smt_basic": False,
        "in_stock": True,
        "unit_price_cny": 1.20,
        "keywords": ["buzzer", "beeper", "audio", "蜂鸣器"],
    },
]

_LCSC_RE = re.compile(r"^C\d{3,10}$", re.IGNORECASE)


def lookup_by_part(lcsc_part: str) -> Optional[Dict[str, Any]]:
    norm = lcsc_part.strip().upper()
    for item in LCSC_CATALOG:
        if item["lcsc_part"].upper() == norm:
            return dict(item)
    return None


def search_catalog(query: str, *, basic_only: bool = False) -> List[Dict[str, Any]]:
    q = query.strip().lower()
    hits: List[Dict[str, Any]] = []
    for item in LCSC_CATALOG:
        if basic_only and not item["smt_basic"]:
            continue
        haystack = " ".join([item["lcsc_part"], item["name"], item["category"], item["package"], *item["keywords"]]).lower()
        if all(tok in haystack for tok in q.split()):
            hits.append(dict(item))
    return hits


def suggest_substitute(category_or_name: str, *, exclude_part: str = "") -> Optional[Dict[str, Any]]:
    q = category_or_name.lower()
    ex = exclude_part.strip().upper()
    # Prefer basic in-stock match in same category or keyword overlap
    candidates = [it for it in LCSC_CATALOG if it["in_stock"] and it["lcsc_part"].upper() != ex]
    scored = []
    for it in candidates:
        score = 0
        if it["category"].lower() in q:
            score += 5
        for kw in it["keywords"]:
            if kw in q:
                score += 2
        if it["smt_basic"]:
            score += 1
        if score > 0:
            scored.append((score, it))
    if not scored:
        return None
    scored.sort(key=lambda x: (-x[0], x[1]["unit_price_cny"]))
    return dict(scored[0][1])


def validate_bom(bom: Dict[str, Any]) -> Dict[str, Any]:
    items = bom.get("items", [])
    issues: List[Dict[str, Any]] = []
    substitutions: List[Dict[str, Any]] = []
    onboard_total = 0
    basic_count = 0

    for it in items:
        ref = str(it.get("ref", it.get("designator", "UNKNOWN")))
        item_type = str(it.get("item_type", "onboard_component")).lower()
        src_plat = str(it.get("source_platform", "lcsc")).lower()
        if item_type == "external_module" or src_plat in ("taobao", "pinduoduo", "jd"):
            continue
        onboard_total += 1
        part = str(it.get("lcsc_part", "")).strip()
        if not part or not _LCSC_RE.match(part):
            issues.append(
                {
                    "ref": ref,
                    "severity": "error",
                    "message": f"Onboard component {ref} missing valid LCSC C-number (got '{part}').",
                }
            )
            continue

        if part.upper().startswith("C99") and len(part) >= 9 and part[1:].isdigit():
            issues.append(
                {
                    "ref": ref,
                    "severity": "error",
                    "lcsc_part": part,
                    "message": (
                        f"Component {ref} uses community pseudo-ID '{part}'; MUST select from JLCEDA Official "
                        "System Library via `eda_bridge.py search-parts --session <UUID> --queries ...`!"
                    ),
                }
            )
            continue

        known = lookup_by_part(part)
        if it.get("smt_basic") or (known and known["smt_basic"]):
            basic_count += 1

        if ref.upper().startswith("Q") and part.upper() == "C2150":
            issues.append(
                {
                    "ref": ref,
                    "severity": "error",
                    "lcsc_part": part,
                    "message": f"Component {ref} uses C2150 (SS8550 PNP); ESP32 auto-download requires NPN SS8050 (C2149)!",
                }
            )
            substitutions.append({"ref": ref, "from_part": part, "to_part": "C2149", "substitute_name": "SS8050-J3Y NPN"})

        if it.get("in_stock") is False or str(it.get("stock_status", "")).lower() in ("out_of_stock", "oos", "eol"):
            sub = suggest_substitute(f"{it.get('name', '')} {it.get('category', '')} {it.get('package', '')}", exclude_part=part)
            issues.append(
                {
                    "ref": ref,
                    "severity": "error",
                    "lcsc_part": part,
                    "message": f"Component {ref} ({part}) is out of stock on LCSC.",
                }
            )
            if sub:
                substitutions.append({"ref": ref, "from_part": part, "to_part": sub["lcsc_part"], "substitute_name": sub["name"]})

    return {
        "passed": len(issues) == 0,
        "onboard_component_count": onboard_total,
        "smt_basic_count": basic_count,
        "smt_basic_ratio": round(basic_count / onboard_total, 2) if onboard_total else 1.0,
        "issues": issues,
        "suggested_substitutions": substitutions,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="LCSC (立创商城) part lookup & BOM stock validator")
    parser.add_argument("--query", help="Search local verified LCSC ESP32/Basic catalog by keywords")
    parser.add_argument("--part", help="Exact LCSC C-number lookup (e.g. C2913202)")
    parser.add_argument("--basic-only", action="store_true", help="Filter to JLCPCB SMT Basic Parts only")
    parser.add_argument("--validate-bom", help="Path to spec/bom.json to validate LCSC stock & Basic Parts")
    args = parser.parse_args(argv)

    if args.part:
        hit = lookup_by_part(args.part)
        out: Dict[str, Any] = {"found": hit is not None, "part": hit}
        if not hit:
            out["live_search_hint"] = (
                f"Part '{args.part}' is not in the offline quick catalog; query JLCEDA Official System Library live via: "
                f"python scripts/eda_bridge.py search-parts --session <SESSION_UUID> --queries \"{args.part}\""
            )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if hit else 1

    if args.query:
        hits = search_catalog(args.query, basic_only=args.basic_only)
        out = {"query": args.query, "count": len(hits), "matches": hits}
        if not hits:
            out["live_search_hint"] = (
                f"No offline quick-catalog hit for '{args.query}'; query JLCEDA Official System Library live via: "
                f"python scripts/eda_bridge.py search-parts --session <SESSION_UUID> --queries \"{args.query}\""
            )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if hits else 1

    if args.validate_bom:
        bom = json.loads(Path(args.validate_bom).read_text(encoding="utf-8"))
        rep = validate_bom(bom)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["passed"] else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
