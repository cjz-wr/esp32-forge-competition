#!/usr/bin/env python3
"""Phase 2B: Engineered 6-Layer Floorplan Placement for RK3566-Card-Computer (98.0 x 85.0 mm).

Zero-crossing radial floorplan aligned to probed U1 (RK3566 BGA-565) physical pin banks:
  - Center:       U1 (RK3566, 1820, 1680)
  - Top-Center:   U_DRAM (MT53E512M32D1ZW, 1640, 2480, rot=0 -> ChA left, ChB right, 0 crossing!)
  - Top-Right:    U_EMMC (KLMAG1JETD-B041, 2480, 2440) + J_TF (TF-01A, flush top-right edge)
  - Left-Bottom:  U_PHY (YT8531C) + J_ETH (HR911130A flush left edge, facing U1 GMAC1m0!)
  - Left-Top:     U_BUCK0V6 (0.6V LPDDR4X VDDQ right next to U_DRAM!) + SW_PWR/SW_RST/SW_REC
  - Right:        U_HUB (SL2.1A) + USB_A1 & USB_A2 (4x USB-A flush right edge, facing U1 USB!)
  - Bottom:       USB_PWR1 (5V/OTG) + U_BUCK3V3 + U_PMIC (RK809-5) + U_CPU_BUCK (RK860-0)
                  + USB_DBG1 + U_UART (CH343P) + J_EXP1 & J_EXP2 (Bluetooth/HDMI expansion headers!)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
PROJ_DIR = Path(__file__).resolve().parents[2]
REP_DIR = PROJ_DIR / "hardware" / "reports"
PREV_DIR = PROJ_DIR / "hardware" / "previews"

BOARD_W = 3858.0  # 98.0 mm
BOARD_H = 3346.0  # 85.0 mm

# Explicit engineered anchor coordinates (x, y, rot) for all major ICs, connectors, crystals, inductors, switches
ANCHORS: Dict[str, Tuple[float, float, int]] = {
    # Core BGA cluster (center & top)
    "U1":         (1820, 1680, 0),
    "U_DRAM":     (1640, 2500, 0),
    "U_EMMC":     (2480, 2460, 0),

    # Flush edge connectors (all oriented outward off board edge!)
    "J_ETH":      (370,  1180, 90),   # Left edge, opening left
    "J_TF":       (3180, 3040, 180),  # Top-right edge, opening top
    "USB_A1":     (3520, 2080, 90),   # Right edge upper, opening right
    "USB_A2":     (3520, 1180, 90),   # Right edge lower, opening right
    "USB_PWR1":   (960,  210,  180),  # Bottom edge left-center, opening bottom
    "USB_DBG1":   (1500, 210,  180),  # Bottom edge center, opening bottom
    "J_EXP1":     (2240, 180,  0),    # Bottom edge right-center (BT UART1 + I2C2)
    "J_EXP2":     (3100, 180,  0),    # Bottom edge right (HDMI DDC/CEC/HPD + Wi-Fi, 210mil clear of MH2!)

    # Major peripheral ICs facing their exact U1 banks
    "U_PHY":      (1080, 1280, 0),    # Between U1 ETH bank (-186,-224) and J_ETH
    "U_HUB":      (2840, 1620, 0),    # Between U1 USB bank (+264,+30) and USB_A1/A2
    "U_PMIC":     (2220, 920,  0),    # Below-right of U1 (core power + PMU bank +253,-183)
    "U_CPU_BUCK": (1760, 1080, 0),    # Directly below U1 VDD_CPU balls!
    "U_BUCK3V3":  (1180, 620,  0),    # Directly above USB_PWR1
    "U_BUCK0V6":  (1020, 2460, 0),    # Directly left of U_DRAM (0.6V VDDQ!)
    "U_UART":     (1660, 560,  0),    # Directly above USB_DBG1

    # Power inductors (8x MWSA0402S-2R2MT ~175x170mil) hugging their bucks!
    "L_3V3":      (1380, 640,  0),
    "L_0V6":      (1020, 2240, 0),
    "L_CPU":      (1760, 880,  0),
    "L_LOG":      (1990, 1140, 0),
    "L_GPU":      (2220, 1180, 0),
    "L_DDR":      (2480, 1140, 0),
    "L_NPU":      (2500, 920,  0),
    "L_1V8":      (2500, 700,  0),
    "L_PHY":      (1080, 1520, 0),

    # Crystals hugging their exact clock pins
    "Y_24M":      (2240, 1460, 0),    # Right-bottom of U1 (XIN24M/XOUT24M)
    "Y_32K":      (2220, 660,  0),    # Right below U_PMIC
    "Y_ETH":      (1080, 1040, 0),    # Right below U_PHY

    # User Tactile Switches (top-left edge, easy thumb access!)
    "SW_PWR":     (460,  3020, 0),
    "SW_RST":     (820,  3020, 0),
    "SW_REC":     (1180, 3020, 0),

    # Status LEDs (top-left near switches)
    "LED_PWR":    (460,  2780, 0),
    "LED_RUN":    (660,  2780, 0),

    # Bulk 100uF 1206 caps hugging USB_A1 / USB_A2
    "C_USBA1":    (3060, 2260, 0),
    "C_USBA2":    (3060, 960,  0),
}

# Preferred local target (tx, ty) for every passive so each sits tight beside its parent IC!
PASSIVE_TARGETS: Dict[str, Tuple[float, float]] = {
    # USB_PWR1 & TPS54302 3.3V_SYS
    "R_CC1": (960, 380), "R_CC2": (1060, 380), "R_VBUS1": (1220, 380), "R_VBUS2": (1320, 380), "C_VBUS": (960, 500),
    "C_3V3_BT": (1280, 760), "R_3V3_EN": (1040, 620), "R_3V3_F1": (1280, 500), "R_3V3_F2": (1380, 500),
    "C_3V3_IN": (1040, 740), "C_3V3_O1": (1520, 740), "C_3V3_O2": (1520, 620),
    # SY8089 0.6V_DDR
    "R_0V6_FB": (880, 2460), "C_0V6_IN": (880, 2340), "C_0V6_O1": (1180, 2340), "C_0V6_O2": (1180, 2220),
    # RK809-5 PMIC passives
    "C_LOG": (1990, 1280), "C_GPU": (2220, 1320), "C_DDR_B": (2480, 1280), "C_NPU": (2680, 920), "C_1V8_B": (2680, 700),
    "R_DDR_F1": (2360, 1020), "R_DDR_F2": (2360, 940),
    "R_VDC1": (2000, 740), "R_VDC2": (2000, 660), "C_VDC": (2000, 580),
    "R_BAT1": (2100, 580), "R_BAT2": (2100, 500), "C_VREF": (2220, 540), "C_P18A": (2320, 540), "C_P18D": (2420, 540),
    "C_32K1": (2100, 660), "C_32K2": (2340, 660), "C_PMIN": (2000, 940),
    "C_LDO1": (2000, 840), "C_LDO2": (2100, 840), "C_LDO3": (2360, 780), "C_LDO6": (2360, 680), "C_LDO7": (2480, 560),
    "R_EXTEN": (1900, 920), "R_I2C0_S": (1900, 820), "R_I2C0_D": (1900, 740),
    # RK860-0 VDD_CPU
    "C_CPU_IN": (1620, 1060), "C_CPU_O1": (1620, 920), "C_CPU_O2": (1880, 1040),
    # CH343P UART2 & Switches
    "R_DCC1": (1500, 380), "R_DCC2": (1580, 380), "C_U3V3": (1800, 560),
    "R_RST": (820, 2860), "R_REC": (1180, 2860), "R_INT": (2080, 760), "R_SLP": (2080, 440),
    # 24MHz crystal caps
    "C_24M1": (2380, 1460), "C_24M2": (2380, 1380),
    # LPDDR4X ZQ & decoupling
    "R_ZQ_SOC": (1560, 2100), "R_ZQ_DR": (1720, 2100),
    "C_DR_1V8": (1320, 2600), "C_DR_1V1": (1320, 2480), "C_DR_0V6": (1320, 2360),
    "C_DR_A": (1500, 2820), "C_DR_B": (1660, 2820), "C_DR_C": (1820, 2820),
    # eMMC & TF passives
    "R_EM_CMD": (2320, 2740), "R_EM_RST": (2440, 2740), "R_EM_DS": (2560, 2740),
    "C_EM_VDI": (2680, 2620), "C_EM_1V8": (2680, 2500), "C_EM_3V3": (2680, 2380),
    "C_TF_V": (2860, 2940), "R_TF_DET": (2860, 2820),
    # YT8531C GbE PHY passives
    "C_PHY1V": (1240, 1520), "C_PHY3V": (1240, 1420), "C_E25_1": (940, 1040), "C_E25_2": (1220, 1040),
    "R_BIAS": (940, 1280), "R_MDIO": (1240, 1280), "R_CFGEXT": (940, 1160), "R_LDO0": (1240, 1160), "R_LDO1": (940, 1400),
    "C_ETH_CT": (820, 1280),
    # SL2.1A Hub passives
    "C_HUB18": (2840, 1860), "C_HUB33": (2980, 1860), "C_HUB5V": (2840, 1380),
    # HDMI_TX_REXT + Image caps + LED resistors
    "R_HDMI_RX": (2260, 1680), "C_IMG0V9": (2260, 1780), "C_IMG1V8": (2260, 1880),
    "R_LED_PWR": (460, 2660), "R_LED_RUN": (660, 2660),
}


def main() -> int:
    probe = json.loads((REP_DIR / "pcb_init_probe.json").read_text(encoding="utf-8"))
    size_by_des = {c["des"]: (max(c["w"], 60), max(c["h"], 40)) for c in probe["compList"]}

    # Build collision-free placements: anchors first, then every passive greedily nearest its target!
    occ: List[Tuple[float, float, float, float, str]] = []
    # 4 corner M3 mounting hole keepouts
    for mx, my in ((150, 150), (BOARD_W - 150, 150), (150, BOARD_H - 150), (BOARD_W - 150, BOARD_H - 150)):
        occ.append((mx - 125, my - 125, mx + 125, my + 125, "MH"))

    placements: Dict[str, Tuple[float, float, int]] = {}

    def add_box(des: str, cx: float, cy: float, rot: int, margin: float = 20.0) -> None:
        bw, bh = size_by_des.get(des, (80, 50))
        if rot % 180 == 90:
            bw, bh = bh, bw
        occ.append((cx - bw / 2 - margin, cy - bh / 2 - margin, cx + bw / 2 + margin, cy + bh / 2 + margin, des))
        placements[des] = (round(cx, 1), round(cy, 1), rot)

    def fits(cx: float, cy: float, bw: float, bh: float, margin: float = 18.0) -> bool:
        x0, y0, x1, y1 = cx - bw / 2 - margin, cy - bh / 2 - margin, cx + bw / 2 + margin, cy + bh / 2 + margin
        if x0 < 70 or x1 > BOARD_W - 70 or y0 < 70 or y1 > BOARD_H - 70:
            return False
        for bx0, by0, bx1, by1, _ in occ:
            if not (x1 <= bx0 or x0 >= bx1 or y1 <= by0 or y0 >= by1):
                return False
        return True

    for des, (ax, ay, arot) in ANCHORS.items():
        if des in size_by_des:
            m = 30.0 if des in ("U1", "U_DRAM", "U_EMMC") else 18.0
            add_box(des, ax, ay, arot, margin=m)

    # Place all remaining components (passives) strictly collision-free near their target!
    for c in probe["compList"]:
        des = c["des"]
        if des in placements:
            continue
        tx, ty = PASSIVE_TARGETS.get(des, (1820, 1200))
        bw, bh = size_by_des.get(des, (80, 50))
        chosen = None
        for ring in range(0, 40):
            cands = []
            for dx in range(-ring, ring + 1):
                for dy in range(-ring, ring + 1):
                    if max(abs(dx), abs(dy)) != ring:
                        continue
                    cx, cy = tx + dx * 32.0, ty + dy * 32.0
                    cands.append((math.hypot(cx - tx, cy - ty), cx, cy))
            cands.sort()
            for _, cx, cy in cands:
                for rot, (rw, rh) in ((0, (bw, bh)), (90, (bh, bw))):
                    if fits(cx, cy, rw, rh, margin=18.0):
                        chosen = (cx, cy, rot)
                        break
                if chosen:
                    break
            if chosen:
                break
        if not chosen:
            raise RuntimeError(f"Could not place {des} near ({tx},{ty})!")
        add_box(des, chosen[0], chosen[1], chosen[2], margin=16.0)

    # Apply placement + 4 corner M3 mounting holes + 6-layer JLC06161H-3313 DRC ruleset + dump exact pads!
    place_arr = [{"des": k, "x": v[0], "y": v[1], "rot": v[2]} for k, v in placements.items()]
    js = f"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});

// Configure JLCPCB 6-layer free-prototype BGA DRC rules (3.5mil track/space, 0.15mm/0.25mm via-in-pad!)
try {{
  if (eda.pcb_Drc && typeof eda.pcb_Drc.setRuleConfiguration === 'function') {{
    const cur = await eda.pcb_Drc.getCurrentRuleConfiguration().catch(()=>null);
    if (cur) {{
      const cfg = JSON.parse(JSON.stringify(cur));
      const setAll = (obj) => {{
        if (!obj || typeof obj !== 'object') return;
        for (const [k, v] of Object.entries(obj)) {{
          if (typeof v === 'number') {{
            if (/trackWidth|minTrackWidth/i.test(k) && v > 3.5) obj[k] = 3.5;
            if (/clearance|spacing/i.test(k) && !/board|outline|edge|hole|silk/i.test(k) && v > 3.5) obj[k] = 3.5;
            if (/viaDiameter|minViaOuter/i.test(k) && v > 10.0) obj[k] = 10.0;
            if (/viaHole|minViaDrill|holeDiameter/i.test(k) && v > 5.9) obj[k] = 5.9;
            if (/annularRing/i.test(k) && v > 2.0) obj[k] = 2.0;
          }} else if (typeof v === 'object') setAll(v);
        }}
      }};
      setAll(cfg);
      await eda.pcb_Drc.setRuleConfiguration(cfg).catch(()=>{{}});
    }}
  }}
}} catch (_) {{}}

// Move all 125 components
const pMap = {{}};
for (const p of {json.dumps(place_arr)}) pMap[p.des] = p;
const comps = await eda.pcb_PrimitiveComponent.getAll();
let moved = 0;
for (const c of comps) {{
  const des = String(c.getState_Designator() || '');
  const t = pMap[des];
  if (!t) continue;
  await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {{ x: t.x, y: t.y, rotation: t.rot }});
  moved++;
}}

// Add 4 corner M3 mounting holes (NPTH 3.2mm=126mil drill, 5.5mm=216mil pad) cleanly on Layer 12
const allPadsPre = await eda.pcb_PrimitivePad.getAll().catch(()=>[]);
const mhDel = (allPadsPre || []).filter(p => /^MH[1-4]$/.test(String(p.getState_PadNumber()||'')));
if (mhDel.length) await eda.pcb_PrimitivePad.delete(mhDel.map(p => p.getState_PrimitiveId())).catch(()=>{{}});
const mhCoords = [['MH1', 150, 150], ['MH2', {BOARD_W - 150}, 150], ['MH3', 150, {BOARD_H - 150}], ['MH4', {BOARD_W - 150}, {BOARD_H - 150}]];
for (const [mref, mx, my] of mhCoords) {{
  await eda.pcb_PrimitivePad.create(12, mref, mx, my, 0, ['ELLIPSE', 216, 216], '', ['ROUND', 126], 0, 0, 0, false).catch(()=>{{}});
}}

await eda.pcb_Document.save();

// Dump exact post-placement pads for our 6-layer BGA router!
const pads = await eda.pcb_PrimitivePad.getAll();
const padById = {{}};
for (const p of pads) {{
  padById[String(p.getState_PrimitiveId())] = {{
    id: String(p.getState_PrimitiveId()),
    x: Math.round(p.getState_X()*100)/100,
    y: Math.round(p.getState_Y()*100)/100,
    layer: p.getState_Layer(),
    net: String(p.getState_Net() || ''),
    num: String(p.getState_PadNumber() || ''),
    size: p.getState_Pad(),
    rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
  }};
}}
const padsOut = [];
const compsOut = [];
for (const c of comps) {{
  const des = String(c.getState_Designator() || '');
  const cid = String(c.getState_PrimitiveId());
  const plist = (c.getState_Pads ? c.getState_Pads() : []) || [];
  let x0=1e9, y0=1e9, x1=-1e9, y1=-1e9;
  for (const r of plist) {{
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    const g = padById[cid + sid] || padById[sid];
    if (!g) continue;
    g._used = true;
    let w = (Array.isArray(g.size) && g.size.length >= 3) ? (Number(g.size[1]) || 20) : 20;
    let h = (Array.isArray(g.size) && g.size.length >= 3) ? (Number(g.size[2]) || 20) : 20;
    if (Array.isArray(g.size) && String(g.size[0]).toUpperCase() !== 'POLYGON' && (Math.abs(g.rot) % 180 === 90)) {{ const tmp=w; w=h; h=tmp; }}
    x0 = Math.min(x0, g.x - w/2); y0 = Math.min(y0, g.y - h/2);
    x1 = Math.max(x1, g.x + w/2); y1 = Math.max(y1, g.y + h/2);
    padsOut.push({{ des, num: g.num, net: g.net, x: g.x, y: g.y, layer: g.layer, size: g.size, rot: g.rot }});
  }}
  compsOut.push({{ des, x: Math.round(c.getState_X()*10)/10, y: Math.round(c.getState_Y()*10)/10, rot: Math.round(c.getState_Rotation()||0), bbox: x0<1e8?[Math.round(x0),Math.round(y0),Math.round(x1),Math.round(y1)]:null }});
}}
return {{ moved, compCount: compsOut.length, padCount: padsOut.length, comps: compsOut, pads: padsOut }};
"""
    res = invoke_js_body(SESSION, js, timeout_ms=120000)["parsed"]["value"]
    (REP_DIR / "pcb_pads_placed.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    # Verify ZERO real pad-bbox collisions across all 125 placed components!
    overlaps = []
    cs = [c for c in res["comps"] if c["bbox"]]
    for i in range(len(cs)):
        a = cs[i]; ax0, ay0, ax1, ay1 = a["bbox"]
        for j in range(i + 1, len(cs)):
            b = cs[j]; bx0, by0, bx1, by1 = b["bbox"]
            if ax1 > bx0 and ax0 < bx1 and ay1 > by0 and ay0 < by1:
                overlaps.append((a["des"], b["des"]))
    print(f"Placed {res['moved']}/{res['compCount']} components ({res['padCount']} pads) | real bbox overlaps={len(overlaps)}: {overlaps[:10]}")
    return 0 if not overlaps else 1


if __name__ == "__main__":
    sys.exit(main())
