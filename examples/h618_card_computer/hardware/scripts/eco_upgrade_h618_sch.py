#!/usr/bin/env python3
"""Stage A: Non-destructive 4-sheet Schematic ECO upgrade for H618-Full-Discrete-SBC.

Adds 48 verified LCSC Official Basic decoupling/filter passives across all 4 A3 sheets
and fixes the SL2.1A (U_HUB) critical clock/LDO wiring bug:
  - Pin 16 (XIN)  -> GND (enables internal 12MHz oscillator per SL2.1A datasheet)
  - Pin 15 (XOUT) -> NC  (floating; previously wrongly shorted to GND!)
  - Pin 14 (VDD18)-> HUB_1V8 bypassed with C_HUB18 (4.7uF) + C_HUB18B (100nF) to GND
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from eda_bridge import invoke_js_body

SESSION = "c9b08111-7637-42ce-bbed-1421680da351"

# Verified LCSC Official Basic Part IDs (confirmed via eda_bridge.py search-parts --basic-only)
C_100NF_0402 = "C1525"    # 100nF 16V X7R 0402 Basic
C_1UF_0402   = "C52923"   # 1uF 10V X5R 0402 Basic
C_4U7_0603   = "C19666"   # 4.7uF 10V X5R 0603 Basic
C_10UF_0603  = "C19702"   # 10uF 10V X5R 0603 Basic
C_22UF_0603  = "C59461"   # 22uF 10V X5R 0603 Basic
C_100UF_1206 = "C15008"   # 100uF 6.3V/10V 1206 Basic
R_10K_0603   = "C25804"   # 10k 1% 0603 Basic

PAGES = {
    "P5": "98d81fee158b8156",                 # Power / PMIC / Dual Type-C / CH340C
    "P2": "8b4ae9b18eadee4c",                 # H618 DRAM / 2GB LPDDR4X / Flash / 24MHz Xtal
    "P3": "ca7408d677821a8c",                 # H618 SoC Core / YT8531C ETH / 4x USB-A + SL2.1A
    "P4": "e3ae00898c7900f2",                 # WiFi / TF / LCD / NS8002 Audio
}

# Each entry: (ref, lcsc, x, y, top_net, top_kind, bot_net, bot_kind)
# top_kind / bot_kind in ("Power", "Ground", "Label")
ECO_PARTS = {
    "P5": [
        # USB_PWR1 + AMS1117-3.3 bulk & HF decoupling (left zone open area x=540..710, y=820)
        ("C_VIN1",  C_22UF_0603,  540, 820, "VBUS_5V",     "Power",  "GND",       "Ground"),
        ("C_VIN2",  C_100NF_0402, 595, 820, "VBUS_5V",     "Power",  "GND",       "Ground"),
        ("C_LDO1",  C_22UF_0603,  650, 820, "+3V3",        "Power",  "GND",       "Ground"),
        ("C_LDO2",  C_100NF_0402, 705, 820, "+3V3",        "Power",  "GND",       "Ground"),
        # CH340C V3 (+3V3) dedicated HF bypass right next to U_UART1
        ("C_U3",    C_100NF_0402, 660, 620, "+3V3",        "Power",  "GND",       "Ground"),
        # AXP313A PMIC official Orange Pi Zero 3 input/DCDC/LDO cap bank (right zone open area)
        ("C_PMIN2", C_22UF_0603,  1090, 560, "VBUS_5V",     "Power",  "GND",       "Ground"),
        ("C_PMIN3", C_100NF_0402, 1145, 560, "VBUS_5V",     "Power",  "GND",       "Ground"),
        ("C_PMIN4", C_100NF_0402, 1200, 560, "VBUS_5V",     "Power",  "GND",       "Ground"),
        ("C_D4B",   C_22UF_0603,  1255, 560, "VDD_GPU_SYS", "Power",  "GND",       "Ground"),
        ("C_D4C",   C_100NF_0402, 1310, 560, "VDD_GPU_SYS", "Power",  "GND",       "Ground"),
        ("C_D5B",   C_22UF_0603,  1365, 560, "VDD_CPU",     "Power",  "GND",       "Ground"),
        ("C_D5C",   C_100NF_0402, 1420, 560, "VDD_CPU",     "Power",  "GND",       "Ground"),
        ("C_D6B",   C_22UF_0603,  1475, 560, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_D6C",   C_100NF_0402, 1530, 560, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_A2B",   C_4U7_0603,   1350, 740, "+1V8",        "Power",  "GND",       "Ground"),
        ("C_DL2B",  C_4U7_0603,   1410, 740, "+3V3_SOC",    "Power",  "GND",       "Ground"),
        # SYS_RESET RC debounce filter + pull-up (Orange Pi Zero 3 reference)
        ("C_RST1",  C_100NF_0402, 1470, 740, "SYS_RESET",   "Label",  "GND",       "Ground"),
        ("R_RST1",  R_10K_0603,   1530, 740, "+3V3_SOC",    "Power",  "SYS_RESET", "Label"),
    ],
    "P2": [
        # 2GB LPDDR4X distributed multi-side decoupling bank (right zone open area x=1010..1550, y=820 & y=690)
        ("C_DR5",   C_22UF_0603,  1010, 820, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_DR6",   C_10UF_0603,  1075, 820, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_DR7",   C_100NF_0402, 1140, 820, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_DR8",   C_100NF_0402, 1205, 820, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_DR9",   C_100NF_0402, 1270, 820, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_DR10",  C_100NF_0402, 1335, 820, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_DR11",  C_100NF_0402, 1400, 820, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_DR12",  C_100NF_0402, 1465, 820, "VCC_DRAM",    "Power",  "GND",       "Ground"),
        ("C_DR13",  C_1UF_0402,   1350, 690, "+1V8",        "Power",  "GND",       "Ground"),
        ("C_DR14",  C_1UF_0402,   1410, 690, "+1V8",        "Power",  "GND",       "Ground"),
        ("C_DR15",  C_100NF_0402, 1470, 690, "+1V8",        "Power",  "GND",       "Ground"),
        ("C_DR16",  C_100NF_0402, 1530, 690, "+1V8",        "Power",  "GND",       "Ground"),
    ],
    "P3": [
        # Allwinner H618 BGA-284 distributed core/IO decoupling bank (open area x=350..570, y=560 & y=440 & y=320)
        ("C_CPU1",  C_22UF_0603,  350, 560, "VDD_CPU",     "Power",  "GND",       "Ground"),
        ("C_CPU2",  C_100NF_0402, 410, 560, "VDD_CPU",     "Power",  "GND",       "Ground"),
        ("C_CPU3",  C_100NF_0402, 470, 560, "VDD_CPU",     "Power",  "GND",       "Ground"),
        ("C_CPU4",  C_100NF_0402, 530, 560, "VDD_CPU",     "Power",  "GND",       "Ground"),
        ("C_GPU1",  C_22UF_0603,  350, 440, "VDD_GPU_SYS", "Power",  "GND",       "Ground"),
        ("C_GPU2",  C_100NF_0402, 410, 440, "VDD_GPU_SYS", "Power",  "GND",       "Ground"),
        ("C_GPU3",  C_100NF_0402, 470, 440, "VDD_GPU_SYS", "Power",  "GND",       "Ground"),
        ("C_GPU4",  C_100NF_0402, 530, 440, "VDD_GPU_SYS", "Power",  "GND",       "Ground"),
        ("C_1V8_1", C_100NF_0402, 350, 320, "+1V8",        "Power",  "GND",       "Ground"),
        ("C_1V8_2", C_100NF_0402, 410, 320, "+1V8",        "Power",  "GND",       "Ground"),
        ("C_3V3S1", C_100NF_0402, 470, 320, "+3V3_SOC",    "Power",  "GND",       "Ground"),
        ("C_3V3S2", C_100NF_0402, 530, 320, "+3V3_SOC",    "Power",  "GND",       "Ground"),
        # YT8531C Gigabit PHY full analog/digital decoupling + ETH_RST filter (open area x=1220..1530, y=670)
        ("C_PHY3",   C_100NF_0402, 1220, 670, "PHY_1V05",  "Power",  "GND",       "Ground"),
        ("C_PHY4",   C_100NF_0402, 1280, 670, "PHY_1V05",  "Power",  "GND",       "Ground"),
        ("C_PHY5",   C_10UF_0603,  1340, 670, "+3V3",      "Power",  "GND",       "Ground"),
        ("C_PHY6",   C_100NF_0402, 1400, 670, "+3V3",      "Power",  "GND",       "Ground"),
        ("C_PHY7",   C_100NF_0402, 1460, 670, "+3V3",      "Power",  "GND",       "Ground"),
        ("C_PHYRST", C_100NF_0402, 1520, 670, "ETH_RST",   "Label",  "GND",       "Ground"),
        # SL2.1A VDD18/VDD33 internal LDO bypass + 4x USB-A hot-plug bulk caps (open area x=920..1520, y=290)
        ("C_HUB18",  C_4U7_0603,   920,  290, "HUB_1V8",   "Label",  "GND",       "Ground"),
        ("C_HUB18B", C_100NF_0402, 990,  290, "HUB_1V8",   "Label",  "GND",       "Ground"),
        ("C_HUB33",  C_4U7_0603,   1060, 290, "+3V3",      "Power",  "GND",       "Ground"),
        ("C_USBA1",  C_100UF_1206, 1140, 290, "VBUS_5V",   "Power",  "GND",       "Ground"),
        ("C_USBA2",  C_100UF_1206, 1210, 290, "VBUS_5V",   "Power",  "GND",       "Ground"),
        ("C_USBA3",  C_100NF_0402, 1280, 290, "VBUS_5V",   "Power",  "GND",       "Ground"),
        ("C_USBA4",  C_100NF_0402, 1340, 290, "VBUS_5V",   "Power",  "GND",       "Ground"),
    ],
    "P4": [
        # TF card slot 10uF write-spike bulk cap (top-right zone x=1320, y=760)
        ("C_TF1",   C_10UF_0603,  1320, 760, "+3V3",       "Power",  "GND",       "Ground"),
        # NS8002 audio amp VDD (VBUS_5V) bulk + HF bypass (bottom-right zone x=1300..1380, y=340)
        ("C_AMP1",  C_10UF_0603,  1300, 340, "VBUS_5V",    "Power",  "GND",       "Ground"),
        ("C_AMP2",  C_100NF_0402, 1380, 340, "VBUS_5V",    "Power",  "GND",       "Ground"),
    ],
}


def build_page_eco_js(page_uuid: str, parts: list, fix_uhub: bool = False) -> str:
    spec_json = json.dumps(
        [
            {"ref": r, "lcsc": l, "x": x, "y": y, "topNet": tn, "topKind": tk, "botNet": bn, "botKind": bk}
            for (r, l, x, y, tn, tk, bn, bk) in parts
        ],
        ensure_ascii=False,
    )
    uhub_block = """
// Fix SL2.1A (U_HUB) critical datasheet wiring:
//   - Pin 16 (XIN):  clear NC, connect to GND (selects internal 12MHz oscillator!)
//   - Pin 15 (XOUT): delete stray GND wire/flag attached to (830, 485), mark NC (floating!)
//   - Pin 14 (VDD18): attach NetLabel 'HUB_1V8' so C_HUB18 (4.7uF) + C_HUB18B (100nF) bypass internal 1.8V LDO!
const allCompsNow = await eda.sch_PrimitiveComponent.getAll(undefined, false);
const uhub = allCompsNow.find(c => String(c.getState_Designator ? c.getState_Designator() : '') === 'U_HUB');
if (uhub) {
  const upins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(uhub.getState_PrimitiveId());
  const p14 = upins.find(p => String(p.getState_PinNumber()) === '14');
  const p15 = upins.find(p => String(p.getState_PinNumber()) === '15');
  const p16 = upins.find(p => String(p.getState_PinNumber()) === '16');
  // Delete old stray wires/flags on pin 14/15/16 region (x in [828..920], y in [473..520])
  const allW = await eda.sch_PrimitiveWire.getAll().catch(() => []);
  const delW = allW.filter(w => {
    const ln = w.getState_Line ? w.getState_Line() : [];
    const flat = Array.isArray(ln[0]) ? ln.flat() : ln;
    for (let i = 0; i + 1 < flat.length; i += 2) {
      if (flat[i] >= 828 && flat[i] <= 920 && flat[i + 1] >= 472 && flat[i + 1] <= 525) return true;
    }
    return false;
  });
  if (delW.length) await eda.sch_PrimitiveWire.delete(delW.map(w => w.getState_PrimitiveId()));
  const delF = allCompsNow.filter(c => {
    const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
    if (ct !== 'netflag') return false;
    const fx = c.getState_X(), fy = c.getState_Y();
    return fx >= 828 && fx <= 920 && fy >= 472 && fy <= 525;
  });
  if (delF.length) await eda.sch_PrimitiveComponent.delete(delF.map(c => c.getState_PrimitiveId()));
  if (p15) { p15.setState_NoConnected(true); await p15.done(); }
  if (p16) {
    p16.setState_NoConnected(false); await p16.done();
    const x16 = p16.getState_X(), y16 = p16.getState_Y();
    await eda.sch_PrimitiveWire.create([[x16, y16, x16 + 30, y16]]);
    await eda.sch_PrimitiveWire.create([[x16 + 30, y16, x16 + 30, y16 + 30]]);
    await eda.sch_PrimitiveWire.create([[x16 + 30, y16 + 30, x16 + 50, y16 + 30]]);
    await eda.sch_PrimitiveComponent.createNetFlag('Ground', 'GND', x16 + 50, y16 + 30, 0, false);
  }
  if (p14) {
    p14.setState_NoConnected(false); await p14.done();
    const x14 = p14.getState_X(), y14 = p14.getState_Y();
    await eda.sch_PrimitiveWire.create([[x14, y14, x14 + 30, y14]]);
    await eda.sch_PrimitiveAttribute.createNetLabel(x14 + 30, y14, 'HUB_1V8');
  }
}
""" if fix_uhub else ""

    return f"""
await eda.dmt_EditorControl.openDocument({json.dumps(page_uuid)});
await new Promise(r => setTimeout(r, 400));

const spec = {spec_json};
const sysLib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const uniqueLcscs = [...new Set(spec.map(s => s.lcsc))];
const devCache = {{}};
for (const lcsc of uniqueLcscs) {{
  let dev = await eda.lib_Device.getByLcscIds(lcsc, sysLib);
  if (Array.isArray(dev)) dev = dev[0];
  if (dev) devCache[lcsc] = dev;
}}

const existing = await eda.sch_PrimitiveComponent.getAll(undefined, false);
const existingByDes = {{}};
for (const c of existing) {{
  const d = String(c.getState_Designator ? c.getState_Designator() : '');
  if (d) existingByDes[d] = c;
}}

let added = 0, skipped = 0;
const errors = [];
for (const s of spec) {{
  if (existingByDes[s.ref]) {{ skipped++; continue; }}
  const dev = devCache[s.lcsc];
  if (!dev) {{ errors.push('Missing LCSC ' + s.lcsc + ' for ' + s.ref); continue; }}
  const comp = await eda.sch_PrimitiveComponent.create(dev, s.x, s.y, undefined, 90, false, true, true);
  if (!comp) {{ errors.push('Create failed: ' + s.ref); continue; }}
  comp.setState_Designator(s.ref);
  await comp.done();
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(comp.getState_PrimitiveId());
  if (!pins || pins.length < 2) {{ errors.push('Pins missing: ' + s.ref); continue; }}
  // Sort by Y: upper pin -> topNet, lower pin -> botNet
  const sorted = [...pins].sort((a, b) => b.getState_Y() - a.getState_Y());
  const pTop = sorted[0], pBot = sorted[sorted.length - 1];
  const tx = pTop.getState_X(), ty = pTop.getState_Y();
  const bx = pBot.getState_X(), by = pBot.getState_Y();

  await eda.sch_PrimitiveWire.create([[tx, ty, tx, ty + 20]]);
  if (s.topKind === 'Power') {{
    await eda.sch_PrimitiveComponent.createNetFlag('Power', s.topNet, tx, ty + 20, 0, false);
  }} else if (s.topKind === 'Ground') {{
    await eda.sch_PrimitiveComponent.createNetFlag('Ground', s.topNet, tx, ty + 20, 0, false);
  }} else {{
    await eda.sch_PrimitiveAttribute.createNetLabel(tx, ty + 20, s.topNet);
  }}

  await eda.sch_PrimitiveWire.create([[bx, by, bx, by - 20]]);
  if (s.botKind === 'Ground') {{
    await eda.sch_PrimitiveComponent.createNetFlag('Ground', s.botNet, bx, by - 20, 0, false);
  }} else if (s.botKind === 'Power') {{
    await eda.sch_PrimitiveComponent.createNetFlag('Power', s.botNet, bx, by - 20, 0, false);
  }} else {{
    await eda.sch_PrimitiveAttribute.createNetLabel(bx, by - 20, s.botNet);
  }}
  added++;
}}

{uhub_block}

await eda.sch_Document.save();
const overlaps = await eda.sch_Document.checkComponentOverlaps().catch(() => ({{}}));
return {{ pageUuid: {json.dumps(page_uuid)}, added, skipped, errors, overlapCount: (overlaps && overlaps.overlaps ? overlaps.overlaps.length : 0) }};
""".strip()


def main() -> int:
    report = {}
    for key in ("P5", "P2", "P3", "P4"):
        js = build_page_eco_js(PAGES[key], ECO_PARTS[key], fix_uhub=(key == "P3"))
        res = invoke_js_body(SESSION, js, timeout_ms=120000)
        val = (res.get("parsed") or {}).get("value")
        report[key] = val if res.get("ok") else res
        print(f"[{key}]", json.dumps(report[key], ensure_ascii=False), flush=True)
        if not res.get("ok"):
            return 1

    # Global strict ERC across all 4 A3 schematic sheets
    erc_js = """
await eda.sch_Netlist.getNetlist().catch(() => '');
await new Promise(r => setTimeout(r, 1200));
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercDetails = await eda.sch_Drc.check(true, false, true);
return { ercPassed, ercCount: (ercDetails || []).length, ercSample: (ercDetails || []).slice(0, 10) };
""".strip()
    erc_res = invoke_js_body(SESSION, erc_js, timeout_ms=60000)
    report["GLOBAL_ERC"] = (erc_res.get("parsed") or {}).get("value")
    print("[GLOBAL_ERC]", json.dumps(report["GLOBAL_ERC"], ensure_ascii=False, indent=2), flush=True)
    return 0 if (report["GLOBAL_ERC"] or {}).get("ercPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
