#!/usr/bin/env python3
"""Custom Silkscreen Image Validator & Pre-check (Stdlib-only, no PIL required).

Validates user-supplied custom silkscreen images (PNG / BMP / JPEG / SVG),
reads pixel dimensions, checks resolution guidance for JLCEDA color silkscreen,
and emits placement keepout checklist avoiding pads, mounting holes, and antenna zones.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


def read_image_dimensions(path: Path) -> Tuple[Optional[int], Optional[int], str]:
    ext = path.suffix.lower()
    data = path.read_bytes()

    if ext == ".png" and data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return w, h, "PNG"

    if ext == ".bmp" and data[:2] == b"BM" and len(data) >= 26:
        w, h = struct.unpack("<ii", data[18:26])
        return abs(w), abs(h), "BMP"

    if ext in {".jpg", ".jpeg"} and data[:2] == b"\xff\xd8":
        idx = 2
        while idx + 9 < len(data):
            if data[idx] != 0xFF:
                idx += 1
                continue
            marker = data[idx + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[idx + 5 : idx + 9])
                return w, h, "JPEG"
            seg_len = struct.unpack(">H", data[idx + 2 : idx + 4])[0]
            idx += 2 + max(seg_len, 2)
        return None, None, "JPEG"

    if ext == ".svg":
        txt = data.decode("utf-8", errors="ignore")
        mw = re.search(r'width=["\']([0-9.]+)', txt)
        mh = re.search(r'height=["\']([0-9.]+)', txt)
        w = int(float(mw.group(1))) if mw else None
        h = int(float(mh.group(1))) if mh else None
        return w, h, "SVG"

    return None, None, "UNSUPPORTED"


def validate_silkscreen_image(
    image_path: Path,
    color_silkscreen: bool = True,
    solder_mask_color: str = "white",
    layer: str = "top",
) -> Dict[str, Any]:
    errors = []
    warnings = []

    if not image_path.exists() or not image_path.is_file():
        return {"passed": False, "errors": [f"Image file not found: {image_path}"], "warnings": []}

    w, h, fmt = read_image_dimensions(image_path)
    if fmt == "UNSUPPORTED":
        errors.append(f"Unsupported image format '{image_path.suffix}'. Use PNG, SVG, JPG, or BMP.")
    elif fmt != "SVG" and (w is None or h is None):
        errors.append("Could not parse valid image dimensions; file may be corrupted.")

    if w is not None and h is not None and fmt != "SVG":
        if min(w, h) < 300:
            warnings.append(f"Image resolution ({w}x{h}) is low (<300px); recommend >= 600px for crisp JLCEDA silkscreen.")

    if color_silkscreen and solder_mask_color != "white":
        warnings.append(
            f"Color silkscreen on '{solder_mask_color}' solder mask reduces vibrancy; recommend 'white' solder mask."
        )

    return {
        "passed": len(errors) == 0,
        "file": str(image_path.resolve()),
        "format": fmt,
        "dimensions_px": {"width": w, "height": h},
        "target_layer": layer,
        "color_silkscreen": color_silkscreen,
        "keepout_rules": [
            "避让所有元器件焊盘与过孔（保持 ≥ 0.3mm 净距）",
            "避让四角安装定位孔及边缘 V-Cut/板边 ≥ 1.0mm",
            "严禁覆盖 ESP32 射频天线净空区",
        ],
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate custom silkscreen image for JLCEDA PCB")
    parser.add_argument("--image", required=True)
    parser.add_argument("--color", action="store_true", help="Enable JLCEDA color silkscreen check")
    parser.add_argument("--mask-color", default="white")
    parser.add_argument("--layer", choices=["top", "bottom"], default="top")
    args = parser.parse_args()

    res = validate_silkscreen_image(
        image_path=Path(args.image),
        color_silkscreen=args.color,
        solder_mask_color=args.mask_color,
        layer=args.layer,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
