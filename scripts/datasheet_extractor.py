#!/usr/bin/env python3
"""Zero-Hallucination Datasheet & User-Supplied Module Spec Extractor.

Parses verified datasheet excerpts or user-supplied vendor specifications (Markdown/Text)
into structured JSON + standardized `datasheets/modules/<module_id>.md` records.
Never guesses missing fields: explicitly reports missing required items so the agent
transitions to `WAIT_USER` instead of fabricating pinouts or dimensions.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REQUIRED_FIELDS = ("voltage_v", "dimensions_mm", "pins")


def extract_module_spec(
    raw_text: str,
    *,
    module_id: str,
    source_platform: str = "user_supplied",
    product_url: str = "",
    verified_by: str = "user_supplied",
) -> Dict[str, Any]:
    text = raw_text.strip()

    # Voltage (e.g. 3.3V, 3.3V-5V, 5V)
    volt_matches = re.findall(r"(\d+(?:\.\d+)?)\s*V\b", text, flags=re.IGNORECASE)
    voltages = sorted({float(v) for v in volt_matches})
    voltage_v = voltages[0] if voltages else None

    # Dimensions (e.g. 32x44mm, 32.0 × 44.0 mm, 27.3mm * 27.8mm)
    dim_m = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*[x×*]\s*(\d+(?:\.\d+)?)\s*mm", text, flags=re.IGNORECASE)
    dimensions_mm = [float(dim_m.group(1)), float(dim_m.group(2))] if dim_m else None

    # Header pitch (e.g. 2.54mm)
    pitch_m = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*(?:间距|pitch|排针|排母)", text, flags=re.IGNORECASE)
    pitch_mm = float(pitch_m.group(1)) if pitch_m else (2.54 if "2.54" in text else None)

    # Pin order line (e.g., Pinout: GND, VCC, SCL, SDA  or  1:GND 2:3V3 3:SCL ...)
    pins: List[str] = []
    pin_line_m = re.search(r"(?:pin(?:out|\s*order)?|线序|引脚(?:顺序)?)\s*[:：]\s*([^\r\n]+)", text, flags=re.IGNORECASE)
    if pin_line_m:
        raw_pins = pin_line_m.group(1)
        tokens = re.split(r"[,，/|→\-\s]+", raw_pins.strip())
        for tok in tokens:
            cleaned = re.sub(r"^\d+[:.]", "", tok).strip()
            if cleaned and re.match(r"^[A-Za-z0-9_+]+$", cleaned):
                pins.append(cleaned.upper())
    else:
        # Fallback: numbered list lines like "1. GND", "2. VCC"
        for m in re.finditer(r"(?:^|\n)\s*\d+\s*[\.、:：-]\s*([A-Za-z0-9_+]{2,16})\b", text):
            pins.append(m.group(1).upper())

    has_onboard_ldo = bool(re.search(r"(?:内置|自带|onboard)\s*(?:3\.3V\s*)?LDO|XC6206|AMS1117|ME6211", text, flags=re.IGNORECASE))
    has_i2c_pullup = bool(re.search(r"(?:内置|自带|onboard)\s*(?:I2C\s*)?上拉|pull-?up", text, flags=re.IGNORECASE))

    result: Dict[str, Any] = {
        "module_id": module_id,
        "source_platform": source_platform,
        "product_url": product_url,
        "verified_by": verified_by,
        "voltage_v": voltage_v,
        "voltage_range_v": voltages,
        "dimensions_mm": dimensions_mm,
        "header_pitch_mm": pitch_mm,
        "pins": pins,
        "has_onboard_ldo": has_onboard_ldo,
        "has_i2c_pullup": has_i2c_pullup,
    }

    missing = []
    if result["voltage_v"] is None:
        missing.append("voltage_v")
    if result["dimensions_mm"] is None:
        missing.append("dimensions_mm")
    if len(result["pins"]) < 2:
        missing.append("pins")

    result["missing_fields"] = missing
    result["verified"] = len(missing) == 0
    result["agent_state"] = "READY" if result["verified"] else "WAIT_USER"
    return result


def render_module_markdown(spec: Dict[str, Any]) -> str:
    dims = f"{spec['dimensions_mm'][0]} × {spec['dimensions_mm'][1]} mm" if spec.get("dimensions_mm") else "MISSING (WAIT_USER)"
    pins_str = " - ".join(spec["pins"]) if spec.get("pins") else "MISSING (WAIT_USER)"
    lines = [
        f"# Module Spec: `{spec['module_id']}`",
        "",
        f"- **Source Platform**: `{spec.get('source_platform', 'unknown')}`",
        f"- **Product URL**: {spec.get('product_url') or 'N/A'}",
        f"- **Verified By**: `{spec.get('verified_by', 'user_supplied')}`",
        f"- **Verification Status**: `{'VERIFIED' if spec['verified'] else 'INCOMPLETE_WAIT_USER'}`",
        "",
        "## Extracted Electrical & Mechanical Parameters",
        f"- **Operating Voltage**: `{spec.get('voltage_v')} V` (all detected: `{spec.get('voltage_range_v', [])}`)",
        f"- **Physical Dimensions**: `{dims}`",
        f"- **Header Pitch**: `{spec.get('header_pitch_mm') or 'N/A'} mm`",
        f"- **Pin Order**: `{pins_str}`",
        f"- **Onboard LDO**: `{spec.get('has_onboard_ldo')}`",
        f"- **Onboard I2C Pull-ups**: `{spec.get('has_i2c_pullup')}`",
    ]
    if spec.get("missing_fields"):
        lines.extend(["", "## Missing Required Fields (Action: WAIT_USER)", f"- `{', '.join(spec['missing_fields'])}`"])
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Extract structured zero-hallucination module spec from datasheet/vendor text")
    parser.add_argument("--input", "-i", required=True, help="Input text/markdown datasheet excerpt")
    parser.add_argument("--module-id", required=True, help="Module identifier (e.g. tft_154)")
    parser.add_argument("--platform", default="user_supplied", help="Source platform (taobao/jd/pdd/lcsc/user_supplied)")
    parser.add_argument("--url", default="", help="Verified product URL")
    parser.add_argument("--out-md", help="Optional path to write standardized datasheets/modules/<id>.md")
    parser.add_argument("--out-json", help="Optional path to write JSON summary")
    args = parser.parse_args(argv)

    raw = Path(args.input).read_text(encoding="utf-8")
    spec = extract_module_spec(raw, module_id=args.module_id, source_platform=args.platform, product_url=args.url)

    if args.out_md:
        p = Path(args.out_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_module_markdown(spec), encoding="utf-8")
    if args.out_json:
        p = Path(args.out_json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(spec, ensure_ascii=False, indent=2))
    return 0 if spec["verified"] else 2


if __name__ == "__main__":
    sys.exit(main())
