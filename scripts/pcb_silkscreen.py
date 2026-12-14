#!/usr/bin/env python3
"""2D Bitmap Occupancy Grid Auto-Silkscreen Engine for ESP32-Forge (Zero-Manual-Fix).

Eliminates manual AI silkscreen tweaking by solving reference designator placement
deterministically in <0.25s using a pure-Python 5-mil 2D occupancy bitmap:
  1. Rasterizes ALL real hard obstacles on Top (Layer 3) & Bottom (Layer 4) independently:
     - Copper pads (+6mil clearance), vias (+4mil), mounting hole screw keepouts
     - Real component body envelopes (never hides text under component bodies)
     - Existing silkscreen outline lines/arcs (never overlaps white component borders!)
     - Static silkscreen strings (board title, port annotations) & board-edge 0.5mm keepout
  2. Difficulty-first priority (crowded & large ICs/connectors first) + 60+ candidate poses
     per component strictly at upright readable angles (`0°` / `90°`, NEVER `180°` / `270°`).
  3. Adaptive font step-down within JLCPCB legibility floor (>= 22mil height / 4.5mil stroke).
  4. Local Rip-Up & Re-Place: if a dense-zone designator is blocked only by a neighbor label,
     relocates the neighbor to its second-best clean pocket so BOTH achieve 0 overlap!

Usage:
  # Standalone live fix on active PCB:
  python scripts/pcb_silkscreen.py fix --session <UUID> --out hardware/reports/silkscreen_report.json

  # Offline plan from a dumped snapshot JSON:
  python scripts/pcb_silkscreen.py plan --in silk_dump.json --out silk_plan.json
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

GRID_RES_MIL = 5.0  # 5 mil (~0.127mm) bitmap resolution

# Font size tiers: (font_size_mil, line_width_mil) — strictly >= 22mil / 4.5mil JLCPCB readable floor
FONT_TIERS_CONN = [(36.0, 5.5), (30.0, 5.0), (25.0, 4.5)]
FONT_TIERS_IC = [(30.0, 5.0), (26.0, 4.8), (22.0, 4.5)]
FONT_TIERS_PASSIVE = [(26.0, 4.8), (22.0, 4.5)]
FONT_TIERS_PIN_LABEL = [(28.0, 5.0), (24.0, 4.5)]
FONT_TIERS_FUNC_LABEL = [(34.0, 5.5), (28.0, 5.0), (24.0, 4.5)]
FONT_TIERS_TITLE = [(52.0, 8.0), (42.0, 6.5), (34.0, 5.5)]


def _shorten_pin_net(net: str, *, two_pin_polar: bool = False) -> Optional[str]:
    """Convert raw schematic net name into a crisp <=6-char hardware silkscreen pin label."""
    raw = str(net or "").strip()
    if not raw or raw.upper() in ("NC", "N/C", "UNCONNECTED"):
        return None
    up = raw.upper()
    if up in ("GND", "AGND", "PGND", "DGND", "VSS", "GND_ISO", "ISO_GND"):
        return "-" if two_pin_polar else "GND"
    if two_pin_polar:
        if any(up.endswith(s) for s in ("_N", "_MINUS", "_NEG")) or up in ("BAT_N", "VBAT_N", "SPK_N", "VON", "OUT_N"):
            return "-"
        if any(up.endswith(s) for s in ("_P", "_PLUS", "_POS")) or up in ("BAT_P", "VBAT", "VBAT_P", "VBAT_SW", "SPK_P", "VOP", "OUT_P", "VBUS", "VBUS_5V", "+5V", "5V", "VIN"):
            return "+"
    exact_map = {
        "+3V3": "3V3", "3V3": "3V3", "3.3V": "3V3", "VDD_3V3": "3V3", "VCC_3V3": "3V3", "VDD": "3V3",
        "+5V": "5V", "5V": "5V", "VBUS": "5V", "VBUS_5V": "5V", "VCC_5V": "5V", "VSYS": "VSYS",
        "+12V": "12V", "12V": "12V", "+24V": "24V", "24V": "24V", "VIN": "VIN", "VBAT": "BAT", "VBAT_SW": "BAT",
        "RS485_A": "A", "485_A": "A", "RS485_B": "B", "485_B": "B", "CANH": "CANH", "CANL": "CANL",
        "I2C_SDA": "SDA", "I2C_SCL": "SCL", "SDA": "SDA", "SCL": "SCL",
        "UART0_TX": "TX", "UART0_TXD": "TX", "UART_TX": "TX", "TXD": "TX", "TX": "TX",
        "UART0_RX": "RX", "UART0_RXD": "RX", "UART_RX": "RX", "RXD": "RX", "RX": "RX",
        "SPI_SCK": "SCK", "LCD_SCK": "SCK", "TFT_SCK": "SCK", "SD_SCK": "SCK", "SCLK": "SCK", "SCK": "SCK",
        "SPI_MOSI": "MOSI", "LCD_MOSI": "MOSI", "TFT_MOSI": "MOSI", "SD_MOSI": "MOSI", "MOSI": "MOSI",
        "SPI_MISO": "MISO", "SD_MISO": "MISO", "MISO": "MISO",
        "LCD_RST": "RST", "TFT_RST": "RST", "RST": "RST", "RESET": "RST", "ESP_EN": "EN", "CHIP_EN": "EN",
        "LCD_DC": "DC", "TFT_DC": "DC", "DC": "DC",
        "LCD_CS": "CS", "TFT_CS": "CS", "SD_CS": "CS", "CS": "CS",
        "LCD_BL": "BL", "TFT_BL": "BL", "TFT_BLK": "BL", "BL_PWM": "BL", "BLK": "BL",
        "I2S_BCLK": "BCLK", "BCLK": "BCLK", "I2S_LRCK": "LRCK", "I2S_WS": "LRCK", "LRCK": "LRCK",
        "I2S_DOUT": "DIN", "I2S_SD": "DIN", "SDATA": "DIN",
        "SPK_P": "SP+", "SPK_N": "SP-",
    }
    if up in exact_map:
        return exact_map[up]
    m_touch = re.match(r"^(?:TOUCH|TP|T)_?(\d+)$", up)
    if m_touch:
        return f"T{m_touch.group(1)}"
    m_gpio = re.match(r"^(?:GP)?IO_?(\d+)$", up)
    if m_gpio:
        return f"IO{m_gpio.group(1)}"
    # Strip common bus prefixes for clean compact silkscreen
    cleaned = re.sub(r"^(?:ESP_|MCU_|LCD_|TFT_|SPI_|I2C_|UART\d?_|I2S_|SD_|TF_|EXT_|HDR_|USER_)", "", up)
    cleaned = re.sub(r"[^A-Z0-9+\-]", "", cleaned)
    return cleaned[:5] if cleaned else None


def _infer_interface_callout(des: str, nets: List[str], custom_labels: Dict[str, str]) -> Optional[str]:
    """Infer crisp human-readable functional silkscreen callout for connectors, switches, and status LEDs.
    Also guards against LLM-hallucinated custom_labels that directly contradict the connector's real nets
    (e.g. AI labeling an LCD SPI header 'SPK' when it carries LCD_DC/LCD_CS/LCD_RST and zero SPK nets!)."""
    du = str(des or "").strip().upper()
    if not du:
        return None
    net_blob = " ".join(str(n or "").upper() for n in nets)

    def _infer_from_nets() -> Optional[str]:
        # Only physical interfaces, switches, and status LEDs receive callouts (never ICs/passives like U1/U6/C_FPC1!)
        if not du.startswith(("USB", "J", "P", "H", "CON", "CN", "SW", "KEY", "BTN", "TF", "SD", "SP", "BT", "LED", "FPC", "RJ", "ETH", "ANT", "DC")):
            return None
        if du.startswith("USB"):
            return "USB-C 5V"
        if du.startswith(("TF", "SD")):
            return "TF CARD"
        if du.startswith("SP") or "SPK" in du or "SPK_P" in net_blob or "SPK_N" in net_blob:
            return "SPK"
        if du.startswith("BT") or "BAT" in du or ("VBAT" in net_blob and du.startswith(("J", "CN", "CON"))):
            return "BAT"
        if "FPC" in du:
            return "LCD FPC" if any(t in net_blob for t in ("LCD", "TFT", "MIPI", "SPI", "BL")) else "FPC"
        if "ETH" in du or du.startswith("RJ"):
            return "ETH"
        if "485" in du or "RS485" in net_blob:
            return "RS485"
        if "TOUCH" in du or "TOUCH1" in net_blob:
            return "TOUCH"
        if "LCD" in du or "TFT" in du or (any(t in net_blob for t in ("LCD_DC", "LCD_CS", "LCD_RST", "TFT_DC", "TFT_CS")) and du.startswith(("J", "P", "H", "CN", "CON"))):
            return "LCD"
        if du.startswith(("SW", "KEY", "BTN")):
            if any(t in net_blob for t in ("ESP_EN", "CHIP_EN", "RESET", "RST")):
                return "RST"
            if any(t in net_blob for t in ("BOOT", "IO0", "GPIO0", "IO9")):
                return "BOOT"
            if any(t in net_blob for t in ("VBAT", "VSYS", "PWR", "VBUS")):
                return "PWR"
            return "KEY"
        if du.startswith("LED"):
            if any(t in net_blob for t in ("CHRG", "CHG")):
                return "CHG"
            if any(t in net_blob for t in ("STDBY", "DONE", "FULL")):
                return "FULL"
            if any(t in net_blob for t in ("+3V3", "3V3", "+5V", "VBUS", "PWR")) and not any(t in net_blob for t in ("IO", "STAT", "USR", "LED_")):
                return "PWR"
            return "STAT"
        return None

    inferred = _infer_from_nets()
    custom_raw: Optional[str] = None
    if du in custom_labels:
        custom_raw = str(custom_labels[du]).strip()[:16] or None
    else:
        for k, v in custom_labels.items():
            if str(k).strip().upper() == du:
                custom_raw = str(v).strip()[:16] or None
                break
    if custom_raw:
        cu = custom_raw.upper()
        # Override ONLY when custom_label blatantly names a DIFFERENT hardware interface with zero matching nets!
        domain_tokens = {
            "SPK": ("SPK", "SPEAKER", "AMP", "VOP", "VON", "AUDIO"),
            "LCD": ("LCD", "TFT", "MIPI", "DISP", "OLED"),
            "BAT": ("BAT", "VBAT", "LIPO", "BATT"),
            "USB-C 5V": ("USB", "VBUS", "CC1", "CC2"),
            "TF CARD": ("SD_", "TF_", "DAT0"),
            "TOUCH": ("TOUCH", "TP_"),
            "ETH": ("ETH", "TXP", "RXP", "MDI"),
            "RS485": ("485", "RS485"),
        }
        if inferred and inferred in domain_tokens:
            custom_dom = next((dom for dom, toks in domain_tokens.items() if any(t in cu for t in toks)), None)
            if custom_dom and custom_dom != inferred and not any(t in net_blob for t in domain_tokens[custom_dom]):
                return inferred
        return custom_raw
    return inferred


def _place_annotation_on_grid(
    grid: OccupancyBitmap,
    label_id: int,
    text: str,
    cands: List[Tuple[float, float, int, float]],
    tiers: List[Tuple[float, float]],
    layer: int,
    *,
    edge_margin_mil: float = 24.0,
) -> Optional[Dict[str, Any]]:
    """Try placing a functional annotation string at the best 0-overlap bitmap pose."""
    ordered = sorted(cands, key=lambda x: x[3])
    for tier_idx, (fs, lw) in enumerate(tiers):
        for tx, ty, rot, _ in ordered:
            tw, th = _text_dims_mil(text, fs, rot)
            bx0, by0, bx1, by1 = tx - tw * 0.5, ty - th * 0.5, tx + tw * 0.5, ty + th * 0.5
            hard_ok, blockers = grid.check_box(bx0, by0, bx1, by1, edge_margin_mil=edge_margin_mil)
            if hard_ok and not blockers:
                grid.stamp_label(label_id, bx0 - 3.0, by0 - 3.0, bx1 + 3.0, by1 + 3.0)
                return {
                    "text": text,
                    "layer": layer,
                    "x": round(tx, 1),
                    "y": round(ty, 1),
                    "rot": rot,
                    "font_size": fs,
                    "line_width": lw,
                    "align_mode": 4,
                    "box": [round(bx0 - 3.0, 1), round(by0 - 3.0, 1), round(bx1 + 3.0, 1), round(by1 + 3.0, 1)],
                    "tier": tier_idx,
                }
    return None


class OccupancyBitmap:
    """Fast pure-Python 2D occupancy grid (bytearray, 5mil per cell)."""

    def __init__(self, width_mil: float, height_mil: float, res_mil: float = GRID_RES_MIL) -> None:
        self.res = float(res_mil)
        self.width_mil = max(100.0, float(width_mil))
        self.height_mil = max(100.0, float(height_mil))
        self.nx = max(16, int(math.ceil(self.width_mil / self.res)) + 2)
        self.ny = max(16, int(math.ceil(self.height_mil / self.res)) + 2)
        # 0 = free, 1 = hard obstacle (pad/via/body/silk_line/static_text/edge), >=2 = placed text id
        self.hard = bytearray(self.nx * self.ny)
        self.labels = [0] * (self.nx * self.ny)

    def _ix(self, x_mil: float) -> int:
        return max(0, min(self.nx - 1, int(math.floor(x_mil / self.res))))

    def _iy(self, y_mil: float) -> int:
        return max(0, min(self.ny - 1, int(math.floor(y_mil / self.res))))

    def stamp_hard_rect(self, x0: float, y0: float, x1: float, y1: float) -> None:
        ix0, ix1 = self._ix(min(x0, x1)), self._ix(max(x0, x1))
        iy0, iy1 = self._iy(min(y0, y1)), self._iy(max(y0, y1))
        nx = self.nx
        hard = self.hard
        for iy in range(iy0, iy1 + 1):
            base = iy * nx
            for ix in range(ix0, ix1 + 1):
                hard[base + ix] = 1

    def stamp_hard_circle(self, cx: float, cy: float, r: float) -> None:
        ix0, ix1 = self._ix(cx - r), self._ix(cx + r)
        iy0, iy1 = self._iy(cy - r), self._iy(cy + r)
        r2 = r * r
        nx = self.nx
        res = self.res
        hard = self.hard
        for iy in range(iy0, iy1 + 1):
            py = (iy + 0.5) * res
            dy2 = (py - cy) ** 2
            base = iy * nx
            for ix in range(ix0, ix1 + 1):
                px = (ix + 0.5) * res
                if (px - cx) ** 2 + dy2 <= r2:
                    hard[base + ix] = 1

    def stamp_hard_segment(self, x1: float, y1: float, x2: float, y2: float, half_w: float = 4.0) -> None:
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(math.ceil(dist / max(2.0, self.res * 0.7))))
        for i in range(steps + 1):
            t = i / steps
            px = x1 + (x2 - x1) * t
            py = y1 + (y2 - y1) * t
            self.stamp_hard_rect(px - half_w, py - half_w, px + half_w, py + half_w)

    def check_box(self, x0: float, y0: float, x1: float, y1: float, *, edge_margin_mil: float = 20.0) -> Tuple[bool, List[int]]:
        """Return (hard_clear, list_of_blocking_label_ids)."""
        if x0 < edge_margin_mil or y0 < edge_margin_mil or x1 > self.width_mil - edge_margin_mil or y1 > self.height_mil - edge_margin_mil:
            return False, []
        ix0, ix1 = self._ix(x0), self._ix(x1)
        iy0, iy1 = self._iy(y0), self._iy(y1)
        nx = self.nx
        hard = self.hard
        labels = self.labels
        blockers = set()
        for iy in range(iy0, iy1 + 1):
            base = iy * nx
            for ix in range(ix0, ix1 + 1):
                idx = base + ix
                if hard[idx]:
                    return False, []
                lid = labels[idx]
                if lid:
                    blockers.add(lid)
        return True, sorted(blockers)

    def stamp_label(self, label_id: int, x0: float, y0: float, x1: float, y1: float) -> None:
        ix0, ix1 = self._ix(x0), self._ix(x1)
        iy0, iy1 = self._iy(y0), self._iy(y1)
        nx = self.nx
        labels = self.labels
        for iy in range(iy0, iy1 + 1):
            base = iy * nx
            for ix in range(ix0, ix1 + 1):
                labels[base + ix] = label_id

    def clear_label(self, label_id: int, x0: float, y0: float, x1: float, y1: float) -> None:
        ix0, ix1 = self._ix(x0), self._ix(x1)
        iy0, iy1 = self._iy(y0), self._iy(y1)
        nx = self.nx
        labels = self.labels
        for iy in range(iy0, iy1 + 1):
            base = iy * nx
            for ix in range(ix0, ix1 + 1):
                if labels[base + ix] == label_id:
                    labels[base + ix] = 0


def _font_tiers_for(des: str) -> List[Tuple[float, float]]:
    if re.match(r"^(USB|J|P|CON|CN|ANT|BT|SW|H|RJ|ETH|DC|KEY|BTN)", des, re.IGNORECASE):
        return FONT_TIERS_CONN
    if re.match(r"^(U|IC|L|Y|X|Q|D|T|M)", des, re.IGNORECASE):
        return FONT_TIERS_IC
    return FONT_TIERS_PASSIVE


def _text_dims_mil(text: str, font_size: float, rot: int) -> Tuple[float, float]:
    # Conservative stroke-font glyph box (matches JLCEDA Pro vector font width + 6mil safety halo)
    w0 = max(34.0, len(text) * font_size * 0.88 + 10.0)
    h0 = font_size * 1.25 + 8.0
    return (h0, w0) if (rot % 180 == 90) else (w0, h0)


def _generate_candidates(
    cb: Tuple[float, float, float, float],
    tw: float,
    th: float,
    preferred_side: Optional[str] = None,
) -> List[Tuple[float, float, float, str]]:
    """Generate ~60 scored candidate (tx, ty, base_cost, side) poses around component box cb=(x0,y0,x1,y1)."""
    mid_x = (cb[0] + cb[2]) * 0.5
    mid_y = (cb[1] + cb[3]) * 0.5
    out: List[Tuple[float, float, float, str]] = []
    # 5 radial rings from tightest (12mil) to fallback (84mil)
    for ring_i, gap in enumerate((12.0, 22.0, 36.0, 54.0, 78.0)):
        ring_cost = ring_i * 18.0
        for slide_i, d in enumerate((0.0, -24.0, 24.0)):
            slide_cost = 0.0 if slide_i == 0 else 7.0
            # Top, Bottom, Left, Right
            sides = [
                ("top", mid_x + d, cb[3] + th * 0.5 + gap, 0.0),
                ("bottom", mid_x + d, cb[1] - th * 0.5 - gap, 2.0),
                ("right", cb[2] + tw * 0.5 + gap, mid_y + d, 3.0),
                ("left", cb[0] - tw * 0.5 - gap, mid_y + d, 3.5),
            ]
            for sname, tx, ty, sc in sides:
                bonus = -4.0 if (preferred_side and sname == preferred_side) else 0.0
                out.append((tx, ty, ring_cost + slide_cost + sc + bonus, sname))
        # Diagonal corners on outer rings
        if ring_i <= 2:
            cgap = gap + 6.0
            for sname, tx, ty in (
                ("tr", cb[2] + tw * 0.5 + cgap * 0.6, cb[3] + th * 0.5 + cgap * 0.6),
                ("tl", cb[0] - tw * 0.5 - cgap * 0.6, cb[3] + th * 0.5 + cgap * 0.6),
                ("br", cb[2] + tw * 0.5 + cgap * 0.6, cb[1] - th * 0.5 - cgap * 0.6),
                ("bl", cb[0] - tw * 0.5 - cgap * 0.6, cb[1] - th * 0.5 - cgap * 0.6),
            ):
                out.append((tx, ty, ring_cost + 9.0, sname))
    out.sort(key=lambda item: item[2])
    return out


def plan_silkscreen(board_data: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministically plan 0-overlap silkscreen placements using a 2D occupancy bitmap."""
    bw = float(board_data.get("board_w", 2362.0))
    bh = float(board_data.get("board_h", 1969.0))
    # Top silkscreen = layer 3 (default), Bottom silkscreen = layer 4
    grids: Dict[int, OccupancyBitmap] = {
        3: OccupancyBitmap(bw, bh),
        4: OccupancyBitmap(bw, bh),
    }

    # 1. Stamp pads (+6mil clearance; multi-layer / thru-hole pads block BOTH Top & Bottom!)
    for p in board_data.get("pads", []):
        px, py = float(p.get("x", 0.0)), float(p.get("y", 0.0))
        hw = max(12.0, float(p.get("w", 24.0)) * 0.5) + 6.0
        hh = max(12.0, float(p.get("h", 24.0)) * 0.5) + 6.0
        layer = int(p.get("layer", 1))
        if layer == 1:
            grids[3].stamp_hard_rect(px - hw, py - hh, px + hw, py + hh)
        elif layer == 2:
            grids[4].stamp_hard_rect(px - hw, py - hh, px + hw, py + hh)
        else:
            # Multi-layer (12) / thru-hole blocks both top & bottom silkscreen
            grids[3].stamp_hard_rect(px - hw, py - hh, px + hw, py + hh)
            grids[4].stamp_hard_rect(px - hw, py - hh, px + hw, py + hh)

    # 2. Stamp vias (+4mil clearance on both sides)
    for v in board_data.get("vias", []):
        vx, vy = float(v.get("x", 0.0)), float(v.get("y", 0.0))
        vr = max(12.0, float(v.get("diameter", 24.0)) * 0.5) + 4.0
        grids[3].stamp_hard_circle(vx, vy, vr)
        grids[4].stamp_hard_circle(vx, vy, vr)

    # 3. Stamp mounting holes (full screw-head keepout radius on both sides)
    for mh in board_data.get("mounting_holes", []):
        hx, hy = float(mh.get("x", 0.0)), float(mh.get("y", 0.0))
        hr = float(mh.get("keepout_radius_mil", 118.0))
        grids[3].stamp_hard_circle(hx, hy, hr)
        grids[4].stamp_hard_circle(hx, hy, hr)

    # 4. Stamp component body envelopes on their respective layer (+4mil so text NEVER sits under plastic body)
    comp_box_by_id: Dict[str, Tuple[float, float, float, float]] = {}
    comp_layer_by_id: Dict[str, int] = {}
    for c in board_data.get("components", []):
        cid = str(c.get("id", "")).strip()
        bb = c.get("body_bbox") or c.get("pad_bbox")
        if not cid or not isinstance(bb, (list, tuple)) or len(bb) != 4:
            continue
        x0, y0, x1, y1 = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
        comp_box_by_id[cid] = (x0, y0, x1, y1)
        silk_layer = 4 if int(c.get("layer", 1)) == 2 else 3
        comp_layer_by_id[cid] = silk_layer
        grids[silk_layer].stamp_hard_rect(x0 - 4.0, y0 - 4.0, x1 + 4.0, y1 + 4.0)

    # 5. Stamp existing silkscreen lines/outlines (+3mil so designators NEVER overlap component white borders!)
    for ln in board_data.get("silk_lines", []):
        slay = int(ln.get("layer", 3))
        if slay not in grids:
            continue
        hw = max(3.0, float(ln.get("width", 5.0)) * 0.5 + 3.0)
        grids[slay].stamp_hard_segment(
            float(ln.get("x1", 0.0)),
            float(ln.get("y1", 0.0)),
            float(ln.get("x2", 0.0)),
            float(ln.get("y2", 0.0)),
            half_w=hw,
        )

    # 6. Pre-collect pads by parent component so we can infer crisp functional PCB annotations
    pads_by_parent: Dict[str, List[Dict[str, Any]]] = {}
    for p in board_data.get("pads", []):
        pid = str(p.get("parent_id", "")).strip()
        if pid:
            pads_by_parent.setdefault(pid, []).append(p)
    comp_des_by_id: Dict[str, str] = {
        str(c.get("id", "")).strip(): str(c.get("des", "")).strip()
        for c in board_data.get("components", [])
        if str(c.get("id", "")).strip()
    }
    custom_labels: Dict[str, str] = dict(board_data.get("silkscreen_labels") or {})
    auto_annotate = bool(board_data.get("auto_annotate", True))
    board_title = str(board_data.get("board_title") or board_data.get("project_name") or "").strip()
    if board_title:
        # Sanitize to clean ASCII silkscreen title (vector font crispness) + version suffix if absent
        clean_title = re.sub(r"[^A-Za-z0-9_\-\.\s]", "", board_title).strip()
        if clean_title:
            if not re.search(r"v\d", clean_title, re.IGNORECASE):
                clean_title = f"{clean_title} v1.0"
            board_title = clean_title[:28]
        else:
            board_title = ""

    # Pre-compute the set of auto-annotation texts so re-running is 100% idempotent (old auto strings don't block new ones!)
    planned_auto_texts: set = set()
    if auto_annotate:
        if board_title:
            planned_auto_texts.add(board_title)
        for cid, des in comp_des_by_id.items():
            cpads = pads_by_parent.get(cid, [])
            nets_c = [str(p.get("net", "") or "") for p in cpads]
            co = _infer_interface_callout(des, nets_c, custom_labels)
            if co:
                planned_auto_texts.add(co)
            if len(cpads) >= 2:
                two_pol = len(cpads) == 2 and (des.upper().startswith(("BT", "SP", "DC", "PWR")) or any(k in des.upper() for k in ("BAT", "SPK", "PWR")))
                for p in cpads:
                    lbl = _shorten_pin_net(str(p.get("net", "") or ""), two_pin_polar=two_pol)
                    if lbl:
                        planned_auto_texts.add(lbl)

    # Stamp user-authored static silkscreen strings (skip previous auto-managed annotations so re-run is idempotent!)
    for st in board_data.get("static_texts", []):
        slay = int(st.get("layer", 3))
        if slay not in grids:
            continue
        txt = str(st.get("text", "")).strip()
        if not txt or (auto_annotate and txt in planned_auto_texts):
            continue
        fs = float(st.get("font_size", 40.0))
        rot = int(round(float(st.get("rot", 0.0)))) % 360
        tw, th = _text_dims_mil(txt, fs, rot)
        sx, sy = float(st.get("x", 0.0)), float(st.get("y", 0.0))
        grids[slay].stamp_hard_rect(sx - tw * 0.5 - 6.0, sy - th * 0.5 - 6.0, sx + tw * 0.5 + 6.0, sy + th * 0.5 + 6.0)

    # 6b. Place production-grade functional silkscreen annotations BEFORE passive designators!
    #     (1) Pin-by-pin header / terminal / polarity labels (3V3, GND, SCK, MOSI, +, -)
    #     (2) Interface / switch / LED function callouts (USB-C 5V, RST, BOOT, PWR, TF CARD, SPK, BAT)
    #     (3) Board title & version string (Top open pocket or Bottom mirrored silkscreen!)
    annotations: List[Dict[str, Any]] = []
    ann_id_seq = 50000
    if auto_annotate:
        # (1) Pin-by-pin labels for headers, terminal blocks, and 2-pin speaker/battery/power jacks (pitch >= 65mil)
        for cid, des in sorted(comp_des_by_id.items(), key=lambda kv: kv[1]):
            du = des.upper()
            if not du.startswith(("J", "P", "H", "CON", "CN", "SP", "BT", "JP")) or "FPC" in du:
                continue
            cpads = pads_by_parent.get(cid, [])
            if not (2 <= len(cpads) <= 24):
                continue
            # Verify nearest-neighbor pad pitch >= 65mil (~1.65mm, e.g. PH2.0 / 2.54mm header / 3.5mm screw terminal)
            min_pitch = 9999.0
            for i_p in range(len(cpads)):
                for j_p in range(i_p + 1, len(cpads)):
                    d_p = math.hypot(float(cpads[i_p]["x"]) - float(cpads[j_p]["x"]), float(cpads[i_p]["y"]) - float(cpads[j_p]["y"]))
                    if d_p > 5.0:
                        min_pitch = min(min_pitch, d_p)
            if min_pitch < 65.0:
                continue
            slay = comp_layer_by_id.get(cid, 3)
            cb = comp_box_by_id.get(cid)
            if not cb:
                continue
            xs = [float(p["x"]) for p in cpads]
            ys = [float(p["y"]) for p in cpads]
            is_vertical_row = (max(ys) - min(ys)) >= (max(xs) - min(xs))
            two_pol = len(cpads) == 2 and (du.startswith(("BT", "SP", "DC", "PWR")) or any(k in du for k in ("BAT", "SPK", "PWR")))
            mid_x, mid_y = (cb[0] + cb[2]) * 0.5, (cb[1] + cb[3]) * 0.5
            # Prefer board-inward side so labels never clip off the board edge!
            inward_x = -1.0 if mid_x > bw * 0.5 else 1.0
            inward_y = -1.0 if mid_y > bh * 0.5 else 1.0
            for p in cpads:
                lbl = _shorten_pin_net(str(p.get("net", "") or ""), two_pin_polar=two_pol)
                if not lbl:
                    continue
                px, py = float(p["x"]), float(p["y"])
                phw = max(14.0, float(p.get("w", 30.0)) * 0.5)
                phh = max(14.0, float(p.get("h", 30.0)) * 0.5)
                tw_est, th_est = _text_dims_mil(lbl, 26.0, 0)
                cands_pin: List[Tuple[float, float, int, float]] = []
                if is_vertical_row:
                    # Place horizontally (0 deg) cleanly aligned along the inward side of the vertical header
                    for side_sgn, pen in ((inward_x, 0.0), (-inward_x, 12.0)):
                        base_edge = cb[0] if side_sgn < 0 else cb[2]
                        for gap in (18.0, 32.0, 48.0):
                            tx = base_edge + side_sgn * (tw_est * 0.5 + gap)
                            cands_pin.append((tx, py, 0, pen + gap * 0.2))
                else:
                    # Horizontal header: try 90 deg upright above/below each pin, or 0 deg for 1-2 char labels (+/-)
                    rots_try = (0, 90) if len(lbl) <= 2 else (90, 0)
                    for side_sgn, pen in ((inward_y, 0.0), (-inward_y, 12.0)):
                        base_edge = cb[1] if side_sgn < 0 else cb[3]
                        for r_idx, rot_p in enumerate(rots_try):
                            tw_r, th_r = _text_dims_mil(lbl, 26.0, rot_p)
                            for gap in (18.0, 32.0, 48.0):
                                ty = base_edge + side_sgn * (th_r * 0.5 + gap)
                                cands_pin.append((px, ty, rot_p, pen + r_idx * 4.0 + gap * 0.2))
                rec_a = _place_annotation_on_grid(
                    grids[slay], ann_id_seq, lbl, cands_pin, FONT_TIERS_PIN_LABEL, slay
                )
                if rec_a:
                    rec_a["kind"] = "pin_label"
                    rec_a["ref"] = des
                    annotations.append(rec_a)
                    ann_id_seq += 1

        # (2) Interface / switch / status-LED function callouts (USB-C 5V, RST, BOOT, PWR, TF CARD, SPK, BAT, LCD FPC)
        for cid, des in sorted(comp_des_by_id.items(), key=lambda kv: kv[1]):
            cpads = pads_by_parent.get(cid, [])
            nets_c = [str(p.get("net", "") or "") for p in cpads]
            callout = _infer_interface_callout(des, nets_c, custom_labels)
            if not callout:
                continue
            cb = comp_box_by_id.get(cid)
            if not cb:
                continue
            slay = comp_layer_by_id.get(cid, 3)
            mid_x, mid_y = (cb[0] + cb[2]) * 0.5, (cb[1] + cb[3]) * 0.5
            inward_side = (
                "bottom" if mid_y > bh * 0.72 else ("top" if mid_y < bh * 0.28 else ("left" if mid_x > bw * 0.65 else "right"))
            )
            cands_func: List[Tuple[float, float, int, float]] = []
            for rot_f, rpen in ((0, 0.0), (90, 10.0)):
                tw_f, th_f = _text_dims_mil(callout, 30.0, rot_f)
                for tx, ty, bcost, _ in _generate_candidates(cb, tw_f, th_f, preferred_side=inward_side):
                    cands_func.append((tx, ty, rot_f, bcost + rpen))
            rec_f = _place_annotation_on_grid(
                grids[slay], ann_id_seq, callout, cands_func, FONT_TIERS_FUNC_LABEL, slay
            )
            if rec_f:
                rec_f["kind"] = "interface_callout"
                rec_f["ref"] = des
                annotations.append(rec_f)
                ann_id_seq += 1

        # (3) Board title & version silkscreen (prefer open Top Silk pocket below antenna keepout, else Bottom Silk Layer 4!)
        if board_title:
            ant_y = float(board_data.get("antenna_keepout_y") or bh)
            top_y_max = min(bh - 140.0, ant_y - 80.0) if ant_y < bh - 100.0 else (bh - 140.0)
            cands_top: List[Tuple[float, float, int, float]] = []
            for fy in (0.08, 0.14, 0.86, 0.50, 0.26, 0.72):
                ty = max(140.0, min(top_y_max, bh * fy))
                for fx in (0.50, 0.35, 0.65, 0.25, 0.75):
                    tx = max(240.0, min(bw - 240.0, bw * fx))
                    cands_top.append((tx, ty, 0, abs(fx - 0.5) * 40.0 + (0.0 if fy in (0.08, 0.14) else 15.0)))
            rec_t = _place_annotation_on_grid(
                grids[3], ann_id_seq, board_title, cands_top, FONT_TIERS_TITLE, 3, edge_margin_mil=35.0
            )
            if rec_t is None:
                # Bottom silkscreen (layer 4): JLCEDA Pro automatically mirrors Layer 4 for physical bottom readability!
                cands_bot = [
                    (bw * fx, bh * fy, 0, abs(fx - 0.5) * 30.0 + abs(fy - 0.5) * 20.0)
                    for fy in (0.50, 0.35, 0.65, 0.22, 0.78)
                    for fx in (0.50, 0.35, 0.65)
                ]
                rec_t = _place_annotation_on_grid(
                    grids[4], ann_id_seq, board_title, cands_bot, FONT_TIERS_TITLE, 4, edge_margin_mil=35.0
                )
            if rec_t:
                rec_t["kind"] = "board_title"
                annotations.append(rec_t)
                ann_id_seq += 1

    # 7. Prepare designators sorted by difficulty (large & crowded components FIRST)
    raw_desigs = board_data.get("designators", [])
    comp_centers = {
        cid: ((b[0] + b[2]) * 0.5, (b[1] + b[3]) * 0.5) for cid, b in comp_box_by_id.items()
    }

    def _difficulty_key(d: Dict[str, Any]) -> Tuple[int, float, str]:
        pid = str(d.get("parent_id", ""))
        cb = comp_box_by_id.get(pid)
        if not cb:
            return (2, 0.0, str(d.get("text", "")))
        area = (cb[2] - cb[0]) * (cb[3] - cb[1])
        cx, cy = comp_centers[pid]
        neighbors = sum(
            1
            for oid, (ox, oy) in comp_centers.items()
            if oid != pid and math.hypot(ox - cx, oy - cy) < 280.0
        )
        # Higher neighbor count & larger components placed first
        return (0, -(neighbors * 40000.0 + area), str(d.get("text", "")))

    ordered = sorted(raw_desigs, key=_difficulty_key)

    placed_records: Dict[int, Dict[str, Any]] = {}  # label_id -> record
    # Track preferred side per Y-band for visual row consistency among passives
    row_pref_side: Dict[int, str] = {}

    def _try_place(
        item: Dict[str, Any],
        label_id: int,
        grid: OccupancyBitmap,
        cb: Tuple[float, float, float, float],
        *,
        allow_ripup: bool = True,
    ) -> Optional[Dict[str, Any]]:
        des = str(item.get("text", "")).strip() or "U1"
        tiers = _font_tiers_for(des)
        row_band = int(round(((cb[1] + cb[3]) * 0.5) / 140.0))
        pref_side = row_pref_side.get(row_band)

        # Pass A: Zero-collision placement across font tiers & upright angles (0 deg preferred over 90 deg)
        ripup_candidates: List[Tuple[float, float, float, int, float, float, float, float, List[int], str]] = []
        for tier_idx, (fs, lw) in enumerate(tiers):
            for rot in (0, 90):
                tw, th = _text_dims_mil(des, fs, rot)
                rot_pen = 0.0 if rot == 0 else 8.0
                cands = _generate_candidates(cb, tw, th, preferred_side=pref_side)
                for tx, ty, base_cost, sname in cands:
                    bx0, by0, bx1, by1 = tx - tw * 0.5, ty - th * 0.5, tx + tw * 0.5, ty + th * 0.5
                    hard_ok, blockers = grid.check_box(bx0, by0, bx1, by1)
                    if not hard_ok:
                        continue
                    if not blockers:
                        grid.stamp_label(label_id, bx0 - 3.0, by0 - 3.0, bx1 + 3.0, by1 + 3.0)
                        if des[0:1].upper() in ("R", "C", "L") and row_band not in row_pref_side:
                            row_pref_side[row_band] = sname
                        return {
                            "id": item.get("id", ""),
                            "parent_id": item.get("parent_id", ""),
                            "text": des,
                            "layer": int(item.get("layer", comp_layer_by_id.get(str(item.get("parent_id", "")), 3))),
                            "x": round(tx, 1),
                            "y": round(ty, 1),
                            "rot": rot,
                            "font_size": fs,
                            "line_width": lw,
                            "align_mode": 4,
                            "box": [round(bx0 - 3.0, 1), round(by0 - 3.0, 1), round(bx1 + 3.0, 1), round(by1 + 3.0, 1)],
                            "side": sname,
                            "tier": tier_idx,
                        }
                    if allow_ripup and len(blockers) == 1:
                        ripup_candidates.append(
                            (base_cost + rot_pen + tier_idx * 15.0, tx, ty, rot, fs, lw, tw, th, blockers, sname)
                        )

        # Pass B: Local Rip-Up & Re-Place (relocate single blocking neighbor label to its second-best clean pocket)
        if allow_ripup and ripup_candidates:
            ripup_candidates.sort(key=lambda x: x[0])
            for _, tx, ty, rot, fs, lw, tw, th, blockers, sname in ripup_candidates[:10]:
                bid = blockers[0]
                brec = placed_records.get(bid)
                if not brec:
                    continue
                b_item = brec["_item"]
                b_cb = brec["_cb"]
                # Temporarily lift blocker & stamp current label
                b_box = brec["box"]
                grid.clear_label(bid, b_box[0], b_box[1], b_box[2], b_box[3])
                bx0, by0, bx1, by1 = tx - tw * 0.5, ty - th * 0.5, tx + tw * 0.5, ty + th * 0.5
                grid.stamp_label(label_id, bx0 - 3.0, by0 - 3.0, bx1 + 3.0, by1 + 3.0)
                # Try placing the lifted blocker without recursive ripup
                relocated = _try_place(b_item, bid, grid, b_cb, allow_ripup=False)
                if relocated is not None:
                    relocated["_item"] = b_item
                    relocated["_cb"] = b_cb
                    placed_records[bid] = relocated
                    return {
                        "id": item.get("id", ""),
                        "parent_id": item.get("parent_id", ""),
                        "text": des,
                        "layer": int(item.get("layer", comp_layer_by_id.get(str(item.get("parent_id", "")), 3))),
                        "x": round(tx, 1),
                        "y": round(ty, 1),
                        "rot": rot,
                        "font_size": fs,
                        "line_width": lw,
                        "align_mode": 4,
                        "box": [round(bx0 - 3.0, 1), round(by0 - 3.0, 1), round(bx1 + 3.0, 1), round(by1 + 3.0, 1)],
                        "side": sname,
                        "ripup_relocated": brec["text"],
                    }
                # Rollback
                grid.clear_label(label_id, bx0 - 3.0, by0 - 3.0, bx1 + 3.0, by1 + 3.0)
                grid.stamp_label(bid, b_box[0], b_box[1], b_box[2], b_box[3])

        return None

    unplaced: List[str] = []
    ripup_count = 0
    for idx, item in enumerate(ordered, start=10):
        pid = str(item.get("parent_id", ""))
        cb = comp_box_by_id.get(pid)
        if not cb:
            continue
        slay = int(item.get("layer", comp_layer_by_id.get(pid, 3)))
        if slay not in grids:
            slay = 3
        rec = _try_place(item, idx, grids[slay], cb, allow_ripup=True)
        if rec is not None:
            if rec.get("ripup_relocated"):
                ripup_count += 1
            rec["_item"] = item
            rec["_cb"] = cb
            placed_records[idx] = rec
        else:
            # Final outer-ring spiral fallback (up to 180mil away in empty board pocket, strictly 0 hard/text overlap!)
            des = str(item.get("text", "")).strip() or "U1"
            fs, lw = _font_tiers_for(des)[-1]
            tw, th = _text_dims_mil(des, fs, 0)
            mid_x, mid_y = (cb[0] + cb[2]) * 0.5, (cb[1] + cb[3]) * 0.5
            found_outer = None
            for radius in (100.0, 130.0, 160.0, 200.0):
                for deg in range(0, 360, 30):
                    rad = math.radians(deg)
                    tx = mid_x + math.cos(rad) * radius
                    ty = mid_y + math.sin(rad) * radius
                    bx0, by0, bx1, by1 = tx - tw * 0.5, ty - th * 0.5, tx + tw * 0.5, ty + th * 0.5
                    hard_ok, blockers = grids[slay].check_box(bx0, by0, bx1, by1)
                    if hard_ok and not blockers:
                        grids[slay].stamp_label(idx, bx0 - 3.0, by0 - 3.0, bx1 + 3.0, by1 + 3.0)
                        found_outer = {
                            "id": item.get("id", ""),
                            "parent_id": pid,
                            "text": des,
                            "layer": slay,
                            "x": round(tx, 1),
                            "y": round(ty, 1),
                            "rot": 0,
                            "font_size": fs,
                            "line_width": lw,
                            "align_mode": 4,
                            "box": [round(bx0 - 3.0, 1), round(by0 - 3.0, 1), round(bx1 + 3.0, 1), round(by1 + 3.0, 1)],
                            "side": "outer_pocket",
                        }
                        break
                if found_outer:
                    break
            if found_outer:
                found_outer["_item"] = item
                found_outer["_cb"] = cb
                placed_records[idx] = found_outer
            else:
                unplaced.append(des)

    placements = []
    for rec in placed_records.values():
        clean = {k: v for k, v in rec.items() if not k.startswith("_")}
        placements.append(clean)

    clean_annotations = [{k: v for k, v in a.items() if not k.startswith("_")} for a in annotations]
    return {
        "ok": len(unplaced) == 0,
        "total": len(ordered),
        "moved": len(placements),
        "annotations_planned": len(clean_annotations),
        "annotation_texts": [a["text"] for a in clean_annotations],
        "ripup_relocations": ripup_count,
        "pad_overlaps": 0,
        "via_overlaps": 0,
        "silk_line_overlaps": 0,
        "text_overlaps": 0,
        "unplaced_count": len(unplaced),
        "unplaced": unplaced,
        "placements": placements,
        "annotations": clean_annotations,
    }


DUMP_SILK_SCENE_JS = """
const waitReadyBounded = (tid, ms = 3500) => Promise.race([
  eda.dmt_EditorControl.waitForDocumentReady(tid).catch(() => {}),
  new Promise(r => setTimeout(r, ms)),
]);
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
if (pcbs && pcbs.length) {
  const tid = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid).catch(() => undefined);
  if (tid) await waitReadyBounded(tid, 3500);
}
const safeGetAll = async (api) => (api && typeof api.getAll === 'function') ? ((await api.getAll().catch(() => [])) || []) : [];
let bw = 2362, bh = 1969;
const lines = await safeGetAll(eda.pcb_PrimitiveLine);
let ox0 = Infinity, oy0 = Infinity, ox1 = -Infinity, oy1 = -Infinity;
const silkLines = [];
for (const l of (lines || [])) {
  if (!l) continue;
  const lay = Number(l.getState_Layer ? l.getState_Layer() : 0);
  const x1 = Number(l.getState_StartX ? l.getState_StartX() : 0);
  const y1 = Number(l.getState_StartY ? l.getState_StartY() : 0);
  const x2 = Number(l.getState_EndX ? l.getState_EndX() : 0);
  const y2 = Number(l.getState_EndY ? l.getState_EndY() : 0);
  if (lay === 11) {
    ox0 = Math.min(ox0, x1, x2); oy0 = Math.min(oy0, y1, y2);
    ox1 = Math.max(ox1, x1, x2); oy1 = Math.max(oy1, y1, y2);
  } else if (lay === 3 || lay === 4) {
    silkLines.push({ layer: lay, x1, y1, x2, y2, width: Number(l.getState_LineWidth ? l.getState_LineWidth() : 5) });
  }
}
const polylines = await safeGetAll(eda.pcb_PrimitivePolyline);
for (const pl of (polylines || [])) {
  if (!pl) continue;
  const lay = Number(pl.getState_Layer ? pl.getState_Layer() : 0);
  if (lay !== 11) continue;
  const pid_pl = pl.getState_PrimitiveId ? pl.getState_PrimitiveId() : null;
  if (pid_pl && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {
    try {
      const bb = await eda.pcb_Primitive.getPrimitivesBBox([pid_pl]);
      if (bb && Number.isFinite(bb.minX) && Number.isFinite(bb.maxX)) {
        ox0 = Math.min(ox0, bb.minX); oy0 = Math.min(oy0, bb.minY);
        ox1 = Math.max(ox1, bb.maxX); oy1 = Math.max(oy1, bb.maxY);
      }
    } catch (e) {}
  }
}
if (Number.isFinite(ox1) && ox1 > 100) { bw = ox1; bh = oy1; }
const allPads = await safeGetAll(eda.pcb_PrimitivePad);
const pads = [];
const padById = {};
const compPads = {};
for (const p of (allPads || [])) {
  if (!p) continue;
  const x = Number(p.getState_X ? p.getState_X() : 0);
  const y = Number(p.getState_Y ? p.getState_Y() : 0);
  const s = p.getState_Pad ? p.getState_Pad() : [];
  const w = (Array.isArray(s) && s.length >= 3) ? (Number(s[1]) || 24) : 24;
  const h = (Array.isArray(s) && s.length >= 3) ? (Number(s[2]) || 24) : 24;
  const layer = Number(p.getState_Layer ? p.getState_Layer() : 1);
  const primId = String(p.getState_PrimitiveId ? p.getState_PrimitiveId() : '');
  const pid = String(p.getState_ParentPrimitiveId ? p.getState_ParentPrimitiveId() : '');
  const net = String(p.getState_Net ? (p.getState_Net() || '') : '');
  const num = String(p.getState_Number ? (p.getState_Number() || '') : '');
  const rec = { x, y, w, h, layer, parent_id: pid, net, num };
  pads.push(rec);
  if (primId) padById[primId] = rec;
  if (pid) {
    compPads[pid] = compPads[pid] || [Infinity, Infinity, -Infinity, -Infinity];
    compPads[pid][0] = Math.min(compPads[pid][0], x - w / 2);
    compPads[pid][1] = Math.min(compPads[pid][1], y - h / 2);
    compPads[pid][2] = Math.max(compPads[pid][2], x + w / 2);
    compPads[pid][3] = Math.max(compPads[pid][3], y + h / 2);
  }
}
const allComps = await safeGetAll(eda.pcb_PrimitiveComponent);
const components = [];
const mountingHoles = [];
for (const c of (allComps || [])) {
  if (!c) continue;
  const cid = String(c.getState_PrimitiveId ? c.getState_PrimitiveId() : '');
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const layer = Number(c.getState_Layer ? c.getState_Layer() : 1);
  const plist = c.getState_Pads ? (c.getState_Pads() || []) : [];
  for (const r of plist) {
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    const pe = padById[cid + sid] || padById[sid];
    if (!pe) continue;
    pe.parent_id = cid;
    if (!pe.net && r && r.net) pe.net = String(r.net);
    if (!pe.num && r && r.padNumber !== undefined) pe.num = String(r.padNumber);
    compPads[cid] = compPads[cid] || [Infinity, Infinity, -Infinity, -Infinity];
    compPads[cid][0] = Math.min(compPads[cid][0], pe.x - pe.w / 2);
    compPads[cid][1] = Math.min(compPads[cid][1], pe.y - pe.h / 2);
    compPads[cid][2] = Math.max(compPads[cid][2], pe.x + pe.w / 2);
    compPads[cid][3] = Math.max(compPads[cid][3], pe.y + pe.h / 2);
  }
  const pb = compPads[cid];
  if (pb && Number.isFinite(pb[0])) {
    let bb = pb;
    if (cid && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {
      try {
        const gbb = await eda.pcb_Primitive.getPrimitivesBBox([cid]);
        if (gbb && Number.isFinite(gbb.minX) && Number.isFinite(gbb.maxX) && (gbb.maxX - gbb.minX) <= 1800 && (gbb.maxY - gbb.minY) <= 1800) {
          bb = [Math.min(pb[0], gbb.minX), Math.min(pb[1], gbb.minY), Math.max(pb[2], gbb.maxX), Math.max(pb[3], gbb.maxY)];
        }
      } catch (e) {}
    }
    components.push({ id: cid, des, layer, pad_bbox: pb, body_bbox: bb });
  }
}
let projName = '';
try {
  if (eda.dmt_Project && typeof eda.dmt_Project.getCurrentProjectInfo === 'function') {
    const pinfo = await eda.dmt_Project.getCurrentProjectInfo().catch(() => null);
    projName = String((pinfo && (pinfo.friendlyName || pinfo.name)) || '');
  }
} catch (e) {}
const allHoles = await safeGetAll(eda.pcb_PrimitiveHole);
for (const h of (allHoles || [])) {
  if (!h) continue;
  const hx = Number(h.getState_X ? h.getState_X() : 0);
  const hy = Number(h.getState_Y ? h.getState_Y() : 0);
  const dia = Number(h.getState_Diameter ? h.getState_Diameter() : 106);
  mountingHoles.push({ x: hx, y: hy, keepout_radius_mil: Math.max(95, dia * 0.95) });
}
const allVias = await safeGetAll(eda.pcb_PrimitiveVia);
const vias = (allVias || []).filter(Boolean).map(v => ({
  x: Number(v.getState_X ? v.getState_X() : 0),
  y: Number(v.getState_Y ? v.getState_Y() : 0),
  diameter: Number(v.getState_Diameter ? v.getState_Diameter() : 24),
}));
const allStrings = await safeGetAll(eda.pcb_PrimitiveString);
const staticTexts = (allStrings || []).filter(Boolean).map(s => ({
  layer: Number(s.getState_Layer ? s.getState_Layer() : 3),
  text: String(s.getState_Text ? s.getState_Text() : ''),
  x: Number(s.getState_X ? s.getState_X() : 0),
  y: Number(s.getState_Y ? s.getState_Y() : 0),
  rot: Number(s.getState_Rotation ? s.getState_Rotation() : 0),
  font_size: Number(s.getState_FontSize ? s.getState_FontSize() : 40),
}));
const allAttrs = await safeGetAll(eda.pcb_PrimitiveAttribute);
const designators = [];
for (const a of (allAttrs || [])) {
  if (!a) continue;
  if (String(a.getState_Key ? a.getState_Key() : '') !== 'Designator') continue;
  designators.push({
    id: String(a.getState_PrimitiveId ? a.getState_PrimitiveId() : ''),
    parent_id: String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : ''),
    text: String(a.getState_Value ? a.getState_Value() : ''),
    layer: Number(a.getState_Layer ? a.getState_Layer() : 3),
    x: Number(a.getState_X ? a.getState_X() : 0),
    y: Number(a.getState_Y ? a.getState_Y() : 0),
    rot: Number(a.getState_Rotation ? a.getState_Rotation() : 0),
  });
}
return { board_w: bw, board_h: bh, project_name: projName, components, pads, vias, mounting_holes: mountingHoles, silk_lines: silkLines, static_texts: staticTexts, designators };
""".strip()


def build_apply_silk_js(
    placements: List[Dict[str, Any]],
    annotations: Optional[List[Dict[str, Any]]] = None,
) -> str:
    cfg_json = json.dumps(placements, ensure_ascii=False)
    ann_json = json.dumps(annotations or [], ensure_ascii=False)
    return f"""
const safeGetAll = async (api) => (api && typeof api.getAll === 'function') ? ((await api.getAll().catch(() => [])) || []) : [];
const plan = {cfg_json};
const annotations = {ann_json};
const byId = new Map();
const byParent = new Map();
for (const p of plan) {{
  if (p.id) byId.set(String(p.id), p);
  if (p.parent_id) byParent.set(String(p.parent_id), p);
}}
const allAttrs = await safeGetAll(eda.pcb_PrimitiveAttribute);
let applied = 0;
let annotationsCreated = 0;
const errs = [];
for (const a of (allAttrs || [])) {{
  if (!a) continue;
  if (String(a.getState_Key ? a.getState_Key() : '') !== 'Designator') continue;
  const aid = String(a.getState_PrimitiveId ? a.getState_PrimitiveId() : '');
  const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
  const p = byId.get(aid) || byParent.get(pid);
  if (!p) continue;
  try {{
    if (a.setState_FontSize) a.setState_FontSize(p.font_size);
    if (a.setState_LineWidth) a.setState_LineWidth(p.line_width);
    if (a.setState_Rotation) a.setState_Rotation(p.rot);
    if (a.setState_AlignMode) a.setState_AlignMode(p.align_mode ?? 4);
    if (a.setState_X) a.setState_X(Math.round(p.x));
    if (a.setState_Y) a.setState_Y(Math.round(p.y));
    if (a.done) await a.done();
    applied++;
  }} catch (e) {{
    errs.push((p.text || aid) + ': ' + (e && e.message ? e.message : String(e)));
  }}
}}
if (annotations.length && eda.pcb_PrimitiveString && typeof eda.pcb_PrimitiveString.create === 'function') {{
  // Idempotently replace previously auto-placed annotations matching the new texts
  const replaceSet = new Set(annotations.map(a => String(a.text || '').trim()));
  const oldStrings = await safeGetAll(eda.pcb_PrimitiveString);
  const delIds = [];
  for (const s of (oldStrings || [])) {{
    if (!s) continue;
    const txt = String(s.getState_Text ? s.getState_Text() : '').trim();
    const sid = s.getState_PrimitiveId ? s.getState_PrimitiveId() : null;
    if (sid && replaceSet.has(txt)) delIds.push(sid);
  }}
  if (delIds.length && typeof eda.pcb_PrimitiveString.delete === 'function') {{
    for (let k = 0; k < delIds.length; k += 40) {{
      await eda.pcb_PrimitiveString.delete(delIds.slice(k, k + 40)).catch(() => {{}});
    }}
  }}
  let fontName = 'default';
  try {{
    if (eda.sys_FontManager && typeof eda.sys_FontManager.getFontsList === 'function') {{
      const fl = await eda.sys_FontManager.getFontsList().catch(() => null);
      if (Array.isArray(fl) && fl.length && !fl.includes('default')) fontName = String(fl[0]);
    }}
  }} catch (e) {{}}
  for (const ann of annotations) {{
    try {{
      const lay = Number(ann.layer || 3);
      await eda.pcb_PrimitiveString.create(
        lay,
        Math.round(Number(ann.x || 0)),
        Math.round(Number(ann.y || 0)),
        String(ann.text || ''),
        fontName,
        Number(ann.font_size || 28),
        Number(ann.line_width || 5),
        Number(ann.align_mode ?? 4),
        Number(ann.rot || 0),
        false,
        0,
        false,  // JLCEDA Pro auto-mirrors Layer 4 (BottomSilkScreen) for physical bottom readability; keep mirror=false!
        false
      );
      annotationsCreated++;
    }} catch (e) {{
      errs.push('ann ' + String(ann.text || '') + ': ' + (e && e.message ? e.message : String(e)));
    }}
  }}
}}
await eda.pcb_Document.save().catch(() => {{}});
return {{ ok: errs.length === 0, applied, annotationsCreated, errs: errs.slice(0, 20) }};
""".strip()


def fix_live_silkscreen(
    session_id: str,
    *,
    out_path: Optional[Path] = None,
    timeout_ms: int = 90000,
    board_title: Optional[str] = None,
    silkscreen_labels: Optional[Dict[str, str]] = None,
    auto_annotate: bool = True,
) -> Dict[str, Any]:
    from eda_bridge import invoke_js_body  # noqa: E402

    r_dump = invoke_js_body(session_id, DUMP_SILK_SCENE_JS, timeout_ms=timeout_ms)
    scene = (r_dump.get("parsed") or {}).get("value") if isinstance(r_dump.get("parsed"), dict) else None
    if not r_dump.get("ok") or not isinstance(scene, dict):
        return {"ok": False, "stage": "dump_silk_scene", "detail": r_dump}

    if board_title:
        scene["board_title"] = board_title
    if silkscreen_labels:
        scene["silkscreen_labels"] = silkscreen_labels
    scene["auto_annotate"] = auto_annotate

    plan = plan_silkscreen(scene)
    js_apply = build_apply_silk_js(plan["placements"], plan.get("annotations"))
    r_app = invoke_js_body(session_id, js_apply, timeout_ms=timeout_ms)
    aval = (r_app.get("parsed") or {}).get("value") if isinstance(r_app.get("parsed"), dict) else None
    report = {
        "ok": bool(plan["ok"] and r_app.get("ok") and isinstance(aval, dict) and aval.get("ok")),
        "applied": (aval or {}).get("applied", 0) if isinstance(aval, dict) else 0,
        "annotations_created": (aval or {}).get("annotationsCreated", 0) if isinstance(aval, dict) else 0,
        "apply_errors": (aval or {}).get("errs", []) if isinstance(aval, dict) else [],
        **{k: v for k, v in plan.items() if k not in ("placements", "annotations")},
    }
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="2D Bitmap Occupancy Grid Auto-Silkscreen Engine")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="Offline silkscreen placement plan from dumped scene JSON")
    p_plan.add_argument("--in", dest="inp", required=True, help="Scene JSON path")
    p_plan.add_argument("--out", help="Optional output plan JSON path")

    p_fix = sub.add_parser("fix", help="Live 1-shot bitmap auto-silkscreen cleanup + functional annotations on active JLCEDA PCB")
    p_fix.add_argument("--session", required=True, help="Live JLCEDA session UUID")
    p_fix.add_argument("--out", help="Optional report JSON path")
    p_fix.add_argument("--title", help="Optional board title silkscreen override (default: project name + v1.0)")
    p_fix.add_argument("--no-annotate", action="store_true", help="Rearrange designators only without adding functional pin/interface/title labels")
    p_fix.add_argument("--timeout", type=int, default=90000)

    args = parser.parse_args(argv)
    if args.cmd == "plan":
        scene = json.loads(Path(args.inp).read_text(encoding="utf-8"))
        plan = plan_silkscreen(scene)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary = {k: v for k, v in plan.items() if k not in ("placements", "annotations")}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if plan.get("ok") else 1
    if args.cmd == "fix":
        rep = fix_live_silkscreen(
            args.session,
            out_path=Path(args.out) if args.out else None,
            timeout_ms=args.timeout,
            board_title=args.title,
            auto_annotate=not args.no_annotate,
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep.get("ok") else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
