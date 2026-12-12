#!/usr/bin/env python3
"""Modular 4-Sheet A3 Schematic Builder for RK3566-Card-Computer (6-Layer BGA + LPDDR4X + eMMC + TF + GbE + 4xUSB + HDMI/BT Expansion).

Zero-guess engineering:
  - 100% official JLCEDA Pro LCSC library components (C2943786 RK3566 8-bank multi-part U1,
    C2939628 RK809-5 PMIC, C19188628 RK860-0 VDD_CPU Buck, C20451711 MT53E512M32D1ZW 2GB LPDDR4X,
    C499919 KLMAG1JETD-B041 16GB eMMC 5.1, C5357044 YT8531C GbE PHY, C54408 HR911130A,
    C192893 SL2.1A 4-port USB Hub, C2846043 CH343P 1.5Mbps UART2 Debug, C91145 TF-01A).
  - Exact verbatim 30/30 Rockchip RK3566 AC0..AC29 -> LPDDR4X bijection + 0.6V VDDQL rail.
  - Exact mainline Linux (rk3566-orangepi-3b.dtsi / rk3568-pinctrl.dtsi) PMIC, IO-domain, eMMC, TF, GMAC1m0, UART2 mapping.
  - Modular zero-conflict pin reservation & dual 1x8P expansion headers for drop-in HDMI / Wi-Fi+BT / MIPI upgrades.
"""
from __future__ import annotations

import json
import sys
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from eda_bridge import invoke_js_body
import sch_builder

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
PROJ_DIR = Path(__file__).resolve().parents[2]
HW_DIR = PROJ_DIR / "hardware"
REP_DIR = HW_DIR / "reports"
PREV_DIR = HW_DIR / "previews"
SUBPARTS_CACHE = Path(r"C:\Users\CJZ\.gemini\antigravity\brain\7587dc4e-d941-4d0b-8beb-c283d742f4c8\scratch\rk3566_subparts.json")
PROBED_CACHE = Path(r"C:\Users\CJZ\.gemini\antigravity\brain\7587dc4e-d941-4d0b-8beb-c283d742f4c8\scratch\rk3566_probed_pins.json")

# Official LCSC Part Catalog (100% probed & verified in live JLCEDA Pro)
LCSC = {
    "RK3566": "C2943786",
    "RK809_5": "C2939628",
    "RK860_0": "C19188628",
    "TPS54302": "C311983",
    "SY8089": "C78988",
    "LPDDR4X": "C20451711",
    "EMMC16G": "C499919",
    "YT8531C": "C5357044",
    "HR911130A": "C54408",
    "SL2_1A": "C192893",
    "USB_A_DUAL": "C9900057346",
    "TYPE_C": "C165948",
    "CH343P": "C2846043",
    "TF_SLOT": "C91145",
    "HDR_1X8": "C49256",
    "TACT_SW": "C318884",
    "XTAL_24M": "C70590",
    "XTAL_25M": "C2914306",
    "XTAL_32K": "C280830",
    "IND_2U2": "C408335",
    "LED_GRN": "C72043",      # 1=C(Cathode), 2=A(Anode)
    # Basic Resistors (0603 1%)
    "R_100R": "C22775",
    "R_240R": "C23350",
    "R_1K": "C21190",
    "R_1K62": "C861734",
    "R_2K2": "C4190",
    "R_2K49": "C22908",
    "R_4K7": "C23162",
    "R_5K1": "C23186",
    "R_10K": "C25804",
    "R_20K": "C881184",
    "R_22K": "C31850",
    "R_27K": "C22967",
    "R_100K": "C25803",
    # Basic Capacitors
    "C_18P": "C1647",
    "C_100N_0603": "C14663",
    "C_100N_0402": "C1525",
    "C_1U_0603": "C15849",
    "C_4U7_0603": "C19666",
    "C_10U_0603": "C19702",
    "C_22U_0603": "C59461",
    "C_100U_1206": "C15008",
}

# Exact verbatim 30/30 Rockchip RK3566 AC0..AC29 -> LPDDR4X bijection (verified vs RK3566 Datasheet)
RK3566_AC_TO_LPDDR4X: Dict[str, str] = {
    "AC0":  "DDR_CK_P_B",
    "AC1":  "",  # Unused on LPDDR4X -> NC
    "AC2":  "DDR_CA1_A",
    "AC3":  "",  # CKE1_A unused on 1-rank -> NC
    "AC4":  "DDR_CA3_B",
    "AC5":  "DDR_CA5_B",
    "AC6":  "DDR_CA1_B",
    "AC7":  "DDR_ODT_CA_B",
    "AC8":  "DDR_ODT_CA_A",
    "AC9":  "DDR_CK_N_B",
    "AC10": "DDR_CKE0_B",
    "AC11": "DDR_CA0_A",
    "AC12": "DDR_CA3_A",
    "AC13": "DDR_CA0_B",
    "AC14": "DDR_CA4_A",
    "AC15": "DDR_CA2_A",
    "AC16": "DDR_CA5_A",
    "AC17": "",  # CKE1_B unused on 1-rank -> NC
    "AC18": "DDR_CA2_B",
    "AC19": "DDR_CA4_B",
    "AC20": "",  # ODT1_CA_B unused -> NC
    "AC21": "",  # ODT1_CA_A unused -> NC
    "AC22": "DDR_CKE0_A",
    "AC23": "DDR_CK_P_A",
    "AC24": "DDR_CK_N_A",
    "AC25": "DDR_CS0_A",
    "AC26": "",  # CS1n_A unused -> NC
    "AC27": "",  # CS1n_B unused -> NC
    "AC28": "DDR_CS0_B",
    "AC29": "DDR_RESET_N",
}

POWER_NETS = {
    "VBUS_5V", "DBG_VBUS", "VCC3V3_SYS", "VCC0V6_DDR",
    "VDD_LOGIC", "VDD_GPU", "VCC_DDR", "VDD_NPU", "VDD_CPU", "VCC_1V8",
    "VDDA0V9_IMAGE", "VDDA_0V9", "VDDA0V9_PMU",
    "VCCIO_ACODEC", "VCCIO_SD", "VCC3V3_PMU",
    "VCCA_1V8", "VCCA1V8_PMU", "VCCA1V8_IMAGE",
    "VCC_3V3", "VCC3V3_SD", "PHY_1V05", "CH343_V3",
}


def load_pin_tables() -> Tuple[Dict[str, List[Dict[str, str]]], Dict[str, List[Dict[str, str]]]]:
    sp = json.loads(SUBPARTS_CACHE.read_text(encoding="utf-8"))
    rk_banks = {s["subPartName"]: s["pins"] for s in sp["subParts"]}
    pr = json.loads(PROBED_CACHE.read_text(encoding="utf-8"))
    ic_pins = {k: v["pins"] for k, v in pr.items()}
    return rk_banks, ic_pins


def make_blueprint(
    title: str,
    comps: List[Dict[str, Any]],
    nets: Dict[str, List[List[str]]],
    nc_pins: Dict[str, List[str]],
    zones: List[Dict[str, Any]],
    notes: List[str],
) -> Dict[str, Any]:
    gnd_pins: List[List[str]] = []
    power_rails: List[Dict[str, Any]] = []
    cross_labels: List[Dict[str, Any]] = []
    for net, plist in nets.items():
        if not plist:
            continue
        if net == "GND":
            gnd_pins.extend(plist)
        elif net in POWER_NETS:
            power_rails.append({"net": net, "pins": plist})
        else:
            cross_labels.append({"net": net, "pins": plist})
    return {
        "sheet_size": "A3",
        "title_block": {
            "Title": title,
            "Version": "V1.0",
            "Size": "A3",
            "Drawed": "ESP32-Forge",
            "Reviewed": "RK3566-6L",
        },
        "components": comps,
        "zones": zones,
        "wires": [],
        "gnd_pins": gnd_pins,
        "power_rails": power_rails,
        "cross_labels": cross_labels,
        "nc_pins": nc_pins,
        "notes": notes,
        "notes_origin": [90, 145],
    }


def add_net(nets: Dict[str, List[List[str]]], name: str, ref: str, pin: str) -> None:
    nets[name].append([ref, str(pin)])


def build_p1(rk_banks: Dict[str, List[Dict[str, str]]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """P1: Type-C 5V/OTG + TPS54302 3.3V_SYS + SY8089 0.6V_DDR + RK809-5 PMIC + RK860-0 VDD_CPU + CH343P UART2 + RK3566 Core/PMU."""
    comps: List[Dict[str, Any]] = [
        # Zone 1 (Top-Left): USB-C Power/OTG + 3.3V_SYS Buck + 0.6V_DDR Buck
        {"ref": "USB_PWR1", "lcsc": LCSC["TYPE_C"],   "x": 180, "y": 980, "rot": 0},
        {"ref": "R_CC1",    "lcsc": LCSC["R_5K1"],    "x": 310, "y": 1030, "rot": 0},
        {"ref": "R_CC2",    "lcsc": LCSC["R_5K1"],    "x": 310, "y": 950,  "rot": 0},
        {"ref": "R_VBUS1",  "lcsc": LCSC["R_10K"],    "x": 430, "y": 1030, "rot": 0},
        {"ref": "R_VBUS2",  "lcsc": LCSC["R_20K"],    "x": 430, "y": 950,  "rot": 0},
        {"ref": "C_VBUS",   "lcsc": LCSC["C_22U_0603"], "x": 310, "y": 870, "rot": 0},
        {"ref": "U_BUCK3V3","lcsc": LCSC["TPS54302"], "x": 200, "y": 760, "rot": 0},
        {"ref": "L_3V3",    "lcsc": LCSC["IND_2U2"],  "x": 340, "y": 760, "rot": 0},
        {"ref": "C_3V3_BT", "lcsc": LCSC["C_100N_0603"], "x": 340, "y": 815, "rot": 0},
        {"ref": "R_3V3_EN", "lcsc": LCSC["R_100K"],   "x": 180, "y": 690, "rot": 0},
        {"ref": "R_3V3_F1", "lcsc": LCSC["R_100K"],   "x": 320, "y": 690, "rot": 0},
        {"ref": "R_3V3_F2", "lcsc": LCSC["R_22K"],    "x": 440, "y": 690, "rot": 0},
        {"ref": "C_3V3_IN", "lcsc": LCSC["C_22U_0603"], "x": 180, "y": 620, "rot": 0},
        {"ref": "C_3V3_O1", "lcsc": LCSC["C_22U_0603"], "x": 320, "y": 620, "rot": 0},
        {"ref": "C_3V3_O2", "lcsc": LCSC["C_100N_0603"], "x": 440, "y": 620, "rot": 0},
        # 0.6V LPDDR4X VDDQ Buck (SY8089AAAC)
        {"ref": "U_BUCK0V6","lcsc": LCSC["SY8089"],   "x": 200, "y": 510, "rot": 0},
        {"ref": "L_0V6",    "lcsc": LCSC["IND_2U2"],  "x": 340, "y": 510, "rot": 0},
        {"ref": "R_0V6_FB", "lcsc": LCSC["R_10K"],    "x": 450, "y": 510, "rot": 0},
        {"ref": "C_0V6_IN", "lcsc": LCSC["C_10U_0603"], "x": 200, "y": 430, "rot": 0},
        {"ref": "C_0V6_O1", "lcsc": LCSC["C_22U_0603"], "x": 340, "y": 430, "rot": 0},
        {"ref": "C_0V6_O2", "lcsc": LCSC["C_100N_0603"], "x": 450, "y": 430, "rot": 0},

        # Zone 2 (Center): RK809-5 PMIC (x=730, y=760) + 5 Buck Inductors above (y=1080/1020) + RK860-0 VDD_CPU
        {"ref": "U_PMIC",   "lcsc": LCSC["RK809_5"],  "x": 730, "y": 760, "rot": 0},
        {"ref": "L_LOG",    "lcsc": LCSC["IND_2U2"],  "x": 580, "y": 1070, "rot": 0},
        {"ref": "L_GPU",    "lcsc": LCSC["IND_2U2"],  "x": 690, "y": 1070, "rot": 0},
        {"ref": "L_DDR",    "lcsc": LCSC["IND_2U2"],  "x": 800, "y": 1070, "rot": 0},
        {"ref": "L_NPU",    "lcsc": LCSC["IND_2U2"],  "x": 910, "y": 1070, "rot": 0},
        {"ref": "L_1V8",    "lcsc": LCSC["IND_2U2"],  "x": 1020,"y": 1070, "rot": 0},
        {"ref": "C_LOG",    "lcsc": LCSC["C_22U_0603"], "x": 580, "y": 1005, "rot": 0},
        {"ref": "C_GPU",    "lcsc": LCSC["C_22U_0603"], "x": 690, "y": 1005, "rot": 0},
        {"ref": "C_DDR_B",  "lcsc": LCSC["C_22U_0603"], "x": 800, "y": 1005, "rot": 0},
        {"ref": "C_NPU",    "lcsc": LCSC["C_22U_0603"], "x": 910, "y": 1005, "rot": 0},
        {"ref": "C_1V8_B",  "lcsc": LCSC["C_22U_0603"], "x": 1020,"y": 1005, "rot": 0},
        {"ref": "R_DDR_F1", "lcsc": LCSC["R_10K"],    "x": 950, "y": 910, "rot": 0},
        {"ref": "R_DDR_F2", "lcsc": LCSC["R_27K"],    "x": 1060,"y": 910, "rot": 0},
        {"ref": "R_VDC1",   "lcsc": LCSC["R_10K"],    "x": 950, "y": 840, "rot": 0},
        {"ref": "R_VDC2",   "lcsc": LCSC["R_10K"],    "x": 1060,"y": 840, "rot": 0},
        {"ref": "C_VDC",    "lcsc": LCSC["C_100N_0603"], "x": 950, "y": 770, "rot": 0},
        {"ref": "R_BAT1",   "lcsc": LCSC["R_10K"],    "x": 1060,"y": 770, "rot": 0},
        {"ref": "R_BAT2",   "lcsc": LCSC["R_10K"],    "x": 950, "y": 700, "rot": 0},
        {"ref": "C_VREF",   "lcsc": LCSC["C_1U_0603"], "x": 1060,"y": 700, "rot": 0},
        {"ref": "C_P18A",   "lcsc": LCSC["C_1U_0603"], "x": 950, "y": 630, "rot": 0},
        {"ref": "C_P18D",   "lcsc": LCSC["C_1U_0603"], "x": 1060,"y": 630, "rot": 0},
        {"ref": "Y_32K",    "lcsc": LCSC["XTAL_32K"], "x": 580, "y": 540, "rot": 0},
        {"ref": "C_32K1",   "lcsc": LCSC["C_18P"],    "x": 690, "y": 540, "rot": 0},
        {"ref": "C_32K2",   "lcsc": LCSC["C_18P"],    "x": 790, "y": 540, "rot": 0},
        {"ref": "C_PMIN",   "lcsc": LCSC["C_22U_0603"], "x": 890, "y": 540, "rot": 0},
        {"ref": "C_LDO1",   "lcsc": LCSC["C_1U_0603"], "x": 990, "y": 540, "rot": 0},
        {"ref": "C_LDO2",   "lcsc": LCSC["C_1U_0603"], "x": 1090,"y": 540, "rot": 0},
        {"ref": "C_LDO3",   "lcsc": LCSC["C_1U_0603"], "x": 890, "y": 470, "rot": 0},
        {"ref": "C_LDO6",   "lcsc": LCSC["C_4U7_0603"], "x": 990, "y": 470, "rot": 0},
        {"ref": "C_LDO7",   "lcsc": LCSC["C_1U_0603"], "x": 1090,"y": 470, "rot": 0},
        # RK860-0 External VDD_CPU Buck (I2C0 @ 0x40)
        {"ref": "U_CPU_BUCK","lcsc": LCSC["RK860_0"], "x": 610, "y": 410, "rot": 0},
        {"ref": "L_CPU",    "lcsc": LCSC["IND_2U2"],  "x": 760, "y": 430, "rot": 0},
        {"ref": "C_CPU_IN", "lcsc": LCSC["C_22U_0603"], "x": 760, "y": 360, "rot": 0},
        {"ref": "C_CPU_O1", "lcsc": LCSC["C_22U_0603"], "x": 890, "y": 400, "rot": 0},
        {"ref": "C_CPU_O2", "lcsc": LCSC["C_22U_0603"], "x": 990, "y": 400, "rot": 0},
        {"ref": "R_EXTEN",  "lcsc": LCSC["R_10K"],    "x": 1090,"y": 400, "rot": 0},
        {"ref": "R_I2C0_S", "lcsc": LCSC["R_2K2"],    "x": 990, "y": 330, "rot": 0},
        {"ref": "R_I2C0_D", "lcsc": LCSC["R_2K2"],    "x": 1090,"y": 330, "rot": 0},

        # Zone 3 (Bottom-Left): CH343P 1.5Mbps UART2 Debug + Keys
        {"ref": "USB_DBG1", "lcsc": LCSC["TYPE_C"],   "x": 180, "y": 300, "rot": 0},
        {"ref": "R_DCC1",   "lcsc": LCSC["R_5K1"],    "x": 310, "y": 330, "rot": 0},
        {"ref": "R_DCC2",   "lcsc": LCSC["R_5K1"],    "x": 310, "y": 260, "rot": 0},
        {"ref": "U_UART",   "lcsc": LCSC["CH343P"],   "x": 450, "y": 300, "rot": 0},
        {"ref": "C_U3V3",   "lcsc": LCSC["C_100N_0603"], "x": 450, "y": 220, "rot": 0},
        {"ref": "SW_PWR",   "lcsc": LCSC["TACT_SW"],  "x": 640, "y": 280, "rot": 0},
        {"ref": "SW_RST",   "lcsc": LCSC["TACT_SW"],  "x": 790, "y": 280, "rot": 0},
        {"ref": "SW_REC",   "lcsc": LCSC["TACT_SW"],  "x": 940, "y": 280, "rot": 0},
        {"ref": "R_RST",    "lcsc": LCSC["R_10K"],    "x": 790, "y": 210, "rot": 0},
        {"ref": "R_REC",    "lcsc": LCSC["R_10K"],    "x": 940, "y": 210, "rot": 0},
        {"ref": "R_INT",    "lcsc": LCSC["R_10K"],    "x": 1070,"y": 280, "rot": 0},
        {"ref": "R_SLP",    "lcsc": LCSC["R_10K"],    "x": 1070,"y": 210, "rot": 0},

        # Zone 4 (Right): RK3566.1 (Core Power), RK3566.4 (PMU + 24MHz + I2C0 + UART2) — cleanly separated from U1.2 (VSS)!
        {"ref": "U1", "subPart": "RK3566.1", "lcsc": LCSC["RK3566"], "x": 1280, "y": 930, "rot": 0},
        {"ref": "U1", "subPart": "RK3566.4", "lcsc": LCSC["RK3566"], "x": 1280, "y": 540, "rot": 0},
        {"ref": "Y_24M",    "lcsc": LCSC["XTAL_24M"], "x": 1360, "y": 310, "rot": 0},
        {"ref": "C_24M1",   "lcsc": LCSC["C_18P"],    "x": 1260, "y": 230, "rot": 0},
        {"ref": "C_24M2",   "lcsc": LCSC["C_18P"],    "x": 1390, "y": 230, "rot": 0},
        # RK3566.2 (184 VSS pins) cleanly tucked at x=1555, y=735 (5u vertical offset prevents horizontal-bus merge with U1.4!)
        {"ref": "U1", "subPart": "RK3566.2", "lcsc": LCSC["RK3566"], "x": 1555, "y": 735, "rot": 0},
    ]

    nets: Dict[str, List[List[str]]] = defaultdict(list)
    nc: Dict[str, List[str]] = defaultdict(list)

    # USB_PWR1 (5V input + OTG0)
    for p in ("A4B9", "B4A9"):
        add_net(nets, "VBUS_5V", "USB_PWR1", p)
    for p in ("A1B12", "B1A12", "1", "2", "3", "4"):
        add_net(nets, "GND", "USB_PWR1", p)
    add_net(nets, "PWR_CC1", "USB_PWR1", "A5"); add_net(nets, "PWR_CC1", "R_CC1", "1"); add_net(nets, "GND", "R_CC1", "2")
    add_net(nets, "PWR_CC2", "USB_PWR1", "B5"); add_net(nets, "PWR_CC2", "R_CC2", "1"); add_net(nets, "GND", "R_CC2", "2")
    add_net(nets, "USB_OTG0_DP", "USB_PWR1", "A6"); add_net(nets, "USB_OTG0_DP", "USB_PWR1", "B6")
    add_net(nets, "USB_OTG0_DM", "USB_PWR1", "A7"); add_net(nets, "USB_OTG0_DM", "USB_PWR1", "B7")
    nc["USB_PWR1"].extend(["A8", "B8"])
    add_net(nets, "VBUS_5V", "R_VBUS1", "1"); add_net(nets, "USB_OTG0_VBUSDET", "R_VBUS1", "2")
    add_net(nets, "USB_OTG0_VBUSDET", "R_VBUS2", "1"); add_net(nets, "GND", "R_VBUS2", "2")
    add_net(nets, "VBUS_5V", "C_VBUS", "1"); add_net(nets, "GND", "C_VBUS", "2")

    # U_BUCK3V3 (TPS54302DDCR: 1=GND, 2=SW, 3=VIN, 4=FB, 5=EN, 6=BOOT) -> VCC3V3_SYS (3.305V 3A)
    add_net(nets, "GND", "U_BUCK3V3", "1")
    add_net(nets, "SW_3V3", "U_BUCK3V3", "2"); add_net(nets, "SW_3V3", "L_3V3", "1"); add_net(nets, "SW_3V3", "C_3V3_BT", "2")
    add_net(nets, "VBUS_5V", "U_BUCK3V3", "3"); add_net(nets, "VBUS_5V", "R_3V3_EN", "1"); add_net(nets, "VBUS_5V", "C_3V3_IN", "1"); add_net(nets, "GND", "C_3V3_IN", "2")
    add_net(nets, "FB_3V3", "U_BUCK3V3", "4"); add_net(nets, "FB_3V3", "R_3V3_F1", "2"); add_net(nets, "FB_3V3", "R_3V3_F2", "1"); add_net(nets, "GND", "R_3V3_F2", "2")
    add_net(nets, "EN_3V3", "U_BUCK3V3", "5"); add_net(nets, "EN_3V3", "R_3V3_EN", "2")
    add_net(nets, "BT_3V3", "U_BUCK3V3", "6"); add_net(nets, "BT_3V3", "C_3V3_BT", "1")
    add_net(nets, "VCC3V3_SYS", "L_3V3", "2"); add_net(nets, "VCC3V3_SYS", "R_3V3_F1", "1")
    add_net(nets, "VCC3V3_SYS", "C_3V3_O1", "1"); add_net(nets, "GND", "C_3V3_O1", "2")
    add_net(nets, "VCC3V3_SYS", "C_3V3_O2", "1"); add_net(nets, "GND", "C_3V3_O2", "2")

    # U_BUCK0V6 (SY8089AAAC: 1=EN, 2=GND, 3=LX, 4=IN, 5=FB) -> VCC0V6_DDR (0.60V 2A for LPDDR4X VDDQ/VDDQL!)
    add_net(nets, "PMIC_EXT_EN", "U_BUCK0V6", "1")
    add_net(nets, "GND", "U_BUCK0V6", "2")
    add_net(nets, "LX_0V6", "U_BUCK0V6", "3"); add_net(nets, "LX_0V6", "L_0V6", "1")
    add_net(nets, "VCC3V3_SYS", "U_BUCK0V6", "4"); add_net(nets, "VCC3V3_SYS", "C_0V6_IN", "1"); add_net(nets, "GND", "C_0V6_IN", "2")
    add_net(nets, "FB_0V6", "U_BUCK0V6", "5"); add_net(nets, "FB_0V6", "R_0V6_FB", "2")
    add_net(nets, "VCC0V6_DDR", "L_0V6", "2"); add_net(nets, "VCC0V6_DDR", "R_0V6_FB", "1")
    add_net(nets, "VCC0V6_DDR", "C_0V6_O1", "1"); add_net(nets, "GND", "C_0V6_O1", "2")
    add_net(nets, "VCC0V6_DDR", "C_0V6_O2", "1"); add_net(nets, "GND", "C_0V6_O2", "2")

    # U_PMIC (RK809-5 C2939628 — 69 pins)
    add_net(nets, "I2C0_SCL", "U_PMIC", "1"); add_net(nets, "I2C0_SDA", "U_PMIC", "2")
    for vp in ("4", "10", "11", "22", "24", "30", "33", "45", "54", "57", "66"):
        add_net(nets, "VCC3V3_SYS", "U_PMIC", vp)
    add_net(nets, "VCC3V3_SYS", "C_PMIN", "1"); add_net(nets, "GND", "C_PMIN", "2")
    # 5 Bucks
    add_net(nets, "PM_SW1", "U_PMIC", "12"); add_net(nets, "PM_SW1", "L_LOG", "1")
    add_net(nets, "VDD_LOGIC", "L_LOG", "2"); add_net(nets, "VDD_LOGIC", "U_PMIC", "13"); add_net(nets, "VDD_LOGIC", "C_LOG", "1"); add_net(nets, "GND", "C_LOG", "2")
    add_net(nets, "PM_SW2", "U_PMIC", "9");  add_net(nets, "PM_SW2", "L_GPU", "1")
    add_net(nets, "VDD_GPU", "L_GPU", "2");   add_net(nets, "VDD_GPU", "U_PMIC", "8");   add_net(nets, "VDD_GPU", "C_GPU", "1");   add_net(nets, "GND", "C_GPU", "2")
    add_net(nets, "PM_SW3", "U_PMIC", "25"); add_net(nets, "PM_SW3", "L_DDR", "1")
    add_net(nets, "VCC_DDR", "L_DDR", "2");   add_net(nets, "VCC_DDR", "U_PMIC", "26");  add_net(nets, "VCC_DDR", "C_DDR_B", "1"); add_net(nets, "GND", "C_DDR_B", "2")
    # FB3 divider: 10k / 27k -> 0.8 * (1 + 10/27) = 1.096V (~1.10V!)
    add_net(nets, "VCC_DDR", "R_DDR_F1", "1"); add_net(nets, "PM_FB3", "R_DDR_F1", "2")
    add_net(nets, "PM_FB3", "U_PMIC", "27");   add_net(nets, "PM_FB3", "R_DDR_F2", "1"); add_net(nets, "GND", "R_DDR_F2", "2")
    add_net(nets, "PM_SW4", "U_PMIC", "65"); add_net(nets, "PM_SW4", "L_NPU", "1")
    add_net(nets, "VDD_NPU", "L_NPU", "2");   add_net(nets, "VDD_NPU", "U_PMIC", "64");  add_net(nets, "VDD_NPU", "C_NPU", "1");   add_net(nets, "GND", "C_NPU", "2")
    add_net(nets, "PM_SW5", "U_PMIC", "53"); add_net(nets, "PM_SW5", "L_1V8", "1")
    add_net(nets, "VCC_1V8", "L_1V8", "2");   add_net(nets, "VCC_1V8", "U_PMIC", "59");  add_net(nets, "VCC_1V8", "C_1V8_B", "1"); add_net(nets, "GND", "C_1V8_B", "2")
    # 9 LDOs + 2 Switches (1:1 mainline rk3566-orangepi-3b.dtsi)
    add_net(nets, "VDDA0V9_IMAGE", "U_PMIC", "23"); add_net(nets, "VDDA0V9_IMAGE", "C_LDO1", "1"); add_net(nets, "GND", "C_LDO1", "2")
    add_net(nets, "VDDA_0V9",      "U_PMIC", "21"); add_net(nets, "VDDA_0V9",      "C_LDO2", "1"); add_net(nets, "GND", "C_LDO2", "2")
    add_net(nets, "VDDA0V9_PMU",   "U_PMIC", "20"); add_net(nets, "VDDA0V9_PMU",   "C_LDO3", "1"); add_net(nets, "GND", "C_LDO3", "2")
    add_net(nets, "VCCIO_ACODEC",  "U_PMIC", "28")
    add_net(nets, "VCCIO_SD",      "U_PMIC", "29")
    add_net(nets, "VCC3V3_PMU",    "U_PMIC", "31"); add_net(nets, "VCC3V3_PMU",    "C_LDO6", "1"); add_net(nets, "GND", "C_LDO6", "2")
    add_net(nets, "VCCA_1V8",      "U_PMIC", "3");  add_net(nets, "VCCA_1V8",      "C_LDO7", "1"); add_net(nets, "GND", "C_LDO7", "2")
    add_net(nets, "VCCA1V8_PMU",   "U_PMIC", "5")
    add_net(nets, "VCCA1V8_IMAGE", "U_PMIC", "6")
    add_net(nets, "VCC_3V3",       "U_PMIC", "55")
    add_net(nets, "VCC3V3_SD",     "U_PMIC", "58")
    # RK809-5 control, RTC, no-battery startup
    add_net(nets, "PMIC_INT_L",  "U_PMIC", "7");  add_net(nets, "PMIC_INT_L",  "R_INT", "2"); add_net(nets, "VCC3V3_PMU", "R_INT", "1")
    add_net(nets, "PMIC_SLEEP",  "U_PMIC", "49"); add_net(nets, "PMIC_SLEEP",  "R_SLP", "1"); add_net(nets, "GND", "R_SLP", "2")
    add_net(nets, "PMIC_PWRON",  "U_PMIC", "52"); add_net(nets, "PMIC_PWRON",  "SW_PWR", "1"); add_net(nets, "GND", "SW_PWR", "3"); nc["SW_PWR"].extend(["2", "4"])
    add_net(nets, "SYS_RESETn",  "U_PMIC", "67"); add_net(nets, "SYS_RESETn",  "R_RST", "2"); add_net(nets, "VCC3V3_PMU", "R_RST", "1")
    add_net(nets, "SYS_RESETn",  "SW_RST", "1");  add_net(nets, "GND", "SW_RST", "3"); nc["SW_RST"].extend(["2", "4"])
    add_net(nets, "PMIC_EXT_EN", "U_PMIC", "60"); add_net(nets, "PMIC_EXT_EN", "R_EXTEN", "2"); add_net(nets, "VCC3V3_SYS", "R_EXTEN", "1")
    add_net(nets, "CLK32K_IN",   "U_PMIC", "68")
    add_net(nets, "PM_VDC",      "U_PMIC", "61"); add_net(nets, "VCC3V3_SYS", "R_VDC1", "1"); add_net(nets, "PM_VDC", "R_VDC1", "2"); add_net(nets, "PM_VDC", "R_VDC2", "1"); add_net(nets, "GND", "R_VDC2", "2"); add_net(nets, "PM_VDC", "C_VDC", "1"); add_net(nets, "GND", "C_VDC", "2")
    add_net(nets, "PM_BATDIV",   "U_PMIC", "56"); add_net(nets, "VCC3V3_SYS", "R_BAT1", "1"); add_net(nets, "PM_BATDIV", "R_BAT1", "2"); add_net(nets, "PM_BATDIV", "R_BAT2", "1"); add_net(nets, "GND", "R_BAT2", "2")
    add_net(nets, "PM_VREF",     "U_PMIC", "46"); add_net(nets, "PM_VREF", "C_VREF", "1"); add_net(nets, "GND", "C_VREF", "2")
    add_net(nets, "PM_1P8A",     "U_PMIC", "44"); add_net(nets, "PM_1P8A", "C_P18A", "1"); add_net(nets, "GND", "C_P18A", "2")
    add_net(nets, "PM_1P8D",     "U_PMIC", "48"); add_net(nets, "PM_1P8D", "C_P18D", "1"); add_net(nets, "GND", "C_P18D", "2")
    add_net(nets, "GND", "U_PMIC", "47"); add_net(nets, "GND", "U_PMIC", "62"); add_net(nets, "GND", "U_PMIC", "63"); add_net(nets, "GND", "U_PMIC", "69")
    add_net(nets, "X32K_IN",  "U_PMIC", "50"); add_net(nets, "X32K_IN",  "Y_32K", "1"); add_net(nets, "X32K_IN",  "C_32K1", "1"); add_net(nets, "GND", "C_32K1", "2")
    add_net(nets, "X32K_OUT", "U_PMIC", "51"); add_net(nets, "X32K_OUT", "Y_32K", "2"); add_net(nets, "X32K_OUT", "C_32K2", "1"); add_net(nets, "GND", "C_32K2", "2")
    # Unused RK809-5 internal audio codec pins (available if user later adds audio!)
    nc["U_PMIC"].extend(["14","15","16","17","18","19","32","34","35","36","37","38","39","40","41","42","43"])

    # U_CPU_BUCK (RK860-0 C19188628 — I2C0 @ 0x40)
    for vp in ("D1", "D2", "E1", "E2"):
        add_net(nets, "VCC3V3_SYS", "U_CPU_BUCK", vp)
    add_net(nets, "VCC3V3_SYS", "C_CPU_IN", "1"); add_net(nets, "GND", "C_CPU_IN", "2")
    for lp in ("D3", "D4", "E3", "E4"):
        add_net(nets, "CPU_LX", "U_CPU_BUCK", lp)
    add_net(nets, "CPU_LX", "L_CPU", "1")
    add_net(nets, "VDD_CPU", "L_CPU", "2"); add_net(nets, "VDD_CPU", "U_CPU_BUCK", "A4")
    add_net(nets, "VDD_CPU", "C_CPU_O1", "1"); add_net(nets, "GND", "C_CPU_O1", "2")
    add_net(nets, "VDD_CPU", "C_CPU_O2", "1"); add_net(nets, "GND", "C_CPU_O2", "2")
    add_net(nets, "PMIC_EXT_EN", "U_CPU_BUCK", "A2")
    add_net(nets, "GND", "U_CPU_BUCK", "A1")
    add_net(nets, "I2C0_SCL", "U_CPU_BUCK", "A3"); add_net(nets, "I2C0_SDA", "U_CPU_BUCK", "B1")
    for gp in ("B2", "B3", "B4", "C1", "C2", "C3", "C4"):
        add_net(nets, "GND", "U_CPU_BUCK", gp)
    add_net(nets, "VCC3V3_PMU", "R_I2C0_S", "1"); add_net(nets, "I2C0_SCL", "R_I2C0_S", "2")
    add_net(nets, "VCC3V3_PMU", "R_I2C0_D", "1"); add_net(nets, "I2C0_SDA", "R_I2C0_D", "2")

    # USB_DBG1 + CH343P UART2 1.5Mbps Debug Console
    for p in ("A4B9", "B4A9"):
        add_net(nets, "DBG_VBUS", "USB_DBG1", p)
    for p in ("A1B12", "B1A12", "1", "2", "3", "4"):
        add_net(nets, "GND", "USB_DBG1", p)
    add_net(nets, "DBG_CC1", "USB_DBG1", "A5"); add_net(nets, "DBG_CC1", "R_DCC1", "1"); add_net(nets, "GND", "R_DCC1", "2")
    add_net(nets, "DBG_CC2", "USB_DBG1", "B5"); add_net(nets, "DBG_CC2", "R_DCC2", "1"); add_net(nets, "GND", "R_DCC2", "2")
    add_net(nets, "DBG_DP", "USB_DBG1", "A6"); add_net(nets, "DBG_DP", "USB_DBG1", "B6")
    add_net(nets, "DBG_DM", "USB_DBG1", "A7"); add_net(nets, "DBG_DM", "USB_DBG1", "B7")
    nc["USB_DBG1"].extend(["A8", "B8"])
    add_net(nets, "DBG_VBUS", "U_UART", "3"); add_net(nets, "DBG_VBUS", "U_UART", "9")
    add_net(nets, "GND", "U_UART", "2"); add_net(nets, "GND", "U_UART", "17")
    add_net(nets, "CH343_V3", "U_UART", "1"); add_net(nets, "CH343_V3", "U_UART", "6"); add_net(nets, "CH343_V3", "C_U3V3", "1"); add_net(nets, "GND", "C_U3V3", "2")
    add_net(nets, "DBG_DP", "U_UART", "7"); add_net(nets, "DBG_DM", "U_UART", "8")
    # Verified crossover: CH343P TXD (pin 4) -> RK3566 UART2_RX (GPIO0_D0); CH343P RXD (pin 5) <- RK3566 UART2_TX (GPIO0_D1)
    add_net(nets, "UART2_RX", "U_UART", "4"); add_net(nets, "UART2_TX", "U_UART", "5")
    nc["U_UART"].extend(["10", "11", "12", "13", "14", "15", "16"])

    # Recovery Key on SARADC_VIN0
    add_net(nets, "VCCA_1V8", "R_REC", "1"); add_net(nets, "SARADC_VIN0", "R_REC", "2")
    add_net(nets, "SARADC_VIN0", "SW_REC", "1"); add_net(nets, "GND", "SW_REC", "3"); nc["SW_REC"].extend(["2", "4"])

    # U1 RK3566.1 (Core Power: 30 pins)
    for p in rk_banks["RK3566.1"]:
        nm = p["name"]
        if nm.startswith("VDD_CPU"): add_net(nets, "VDD_CPU", "U1", p["num"])
        elif nm.startswith("VDD_LOGIC"): add_net(nets, "VDD_LOGIC", "U1", p["num"])
        elif nm.startswith("VDD_GPU"): add_net(nets, "VDD_GPU", "U1", p["num"])
        elif nm.startswith("VDD_NPU"): add_net(nets, "VDD_NPU", "U1", p["num"])

    # U1 RK3566.2 (184 VSS pins -> GND)
    for p in rk_banks["RK3566.2"]:
        add_net(nets, "GND", "U1", p["num"])

    # U1 RK3566.4 (PMU / 24MHz / I2C0 / UART2 / GPIO0)
    bank4_map = {
        "SYSPLL_AVDD_1V8": "VCCA_1V8",
        "SYSPLL_AVDD_0V9": "VDDA_0V9",
        "SYSPLL_AVSS": "GND",
        "TVSS": "GND",
        "PMUPLL_AVSS": "GND",
        "PMUPLL_AVDD_1V8": "VCCA1V8_PMU",
        "PMUPLL_AVDD_0V9": "VDDA0V9_PMU",
        "PMU_VDD_LOGIC_0V9": "VDDA0V9_PMU",
        "PMUIO1": "VCC3V3_PMU",
        "PMUIO2": "VCC3V3_PMU",
        "XIN24M": "X24M_IN",
        "XOUT24M": "X24M_OUT",
        "nPOR_u": "SYS_RESETn",
        "GPIO0_A2_d": "PMIC_SLEEP",
        "GPIO0_A3_u": "PMIC_INT_L",
        "GPIO0_A4_u": "SDMMC0_DET",
        "GPIO0_B0_u": "CLK32K_IN",
        "GPIO0_B1_u": "I2C0_SCL",
        "GPIO0_B2_u": "I2C0_SDA",
        "GPIO0_B5_u": "I2C2_SCL",
        "GPIO0_B6_u": "I2C2_SDA",
        "GPIO0_C0_d": "LED_RUN_GPIO",
        "GPIO0_D0_u": "UART2_RX",
        "GPIO0_D1_u": "UART2_TX",
        "GPIO0_D3_d": "WIFI_REG_ON",
    }
    for p in rk_banks["RK3566.4"]:
        target = bank4_map.get(p["name"])
        if target:
            add_net(nets, target, "U1", p["num"])
        else:
            nc["U1"].append(p["num"])

    # 24MHz Main Crystal
    add_net(nets, "X24M_IN",  "Y_24M", "1"); add_net(nets, "X24M_IN",  "C_24M1", "1"); add_net(nets, "GND", "C_24M1", "2")
    add_net(nets, "X24M_OUT", "Y_24M", "3"); add_net(nets, "X24M_OUT", "C_24M2", "1"); add_net(nets, "GND", "C_24M2", "2")
    add_net(nets, "GND", "Y_24M", "2"); add_net(nets, "GND", "Y_24M", "4")

    zones = [
        {"title": "5V Type-C 供电/OTG + 3.3V_SYS & 0.6V_DDR Buck", "x": 90, "y": 1100, "w": 430, "h": 720,
         "refs": ["USB_PWR1","R_CC1","R_CC2","R_VBUS1","R_VBUS2","C_VBUS","U_BUCK3V3","L_3V3","C_3V3_BT","R_3V3_EN","R_3V3_F1","R_3V3_F2","C_3V3_IN","C_3V3_O1","C_3V3_O2","U_BUCK0V6","L_0V6","R_0V6_FB","C_0V6_IN","C_0V6_O1","C_0V6_O2"]},
        {"title": "RK809-5 PMIC (5 Buck + 9 LDO) + RK860-0 VDD_CPU", "x": 540, "y": 1100, "w": 680, "h": 760,
         "refs": ["U_PMIC","L_LOG","L_GPU","L_DDR","L_NPU","L_1V8","C_LOG","C_GPU","C_DDR_B","C_NPU","C_1V8_B","R_DDR_F1","R_DDR_F2","R_VDC1","R_VDC2","C_VDC","R_BAT1","R_BAT2","C_VREF","C_P18A","C_P18D","Y_32K","C_32K1","C_32K2","C_PMIN","C_LDO1","C_LDO2","C_LDO3","C_LDO6","C_LDO7","U_CPU_BUCK","L_CPU","C_CPU_IN","C_CPU_O1","C_CPU_O2","R_EXTEN","R_I2C0_S","R_I2C0_D"]},
        {"title": "CH343P 1.5Mbps UART2 调试串口 + 电源/复位/烧录键", "x": 90, "y": 360, "w": 1060, "h": 180,
         "refs": ["USB_DBG1","R_DCC1","R_DCC2","U_UART","C_U3V3","SW_PWR","SW_RST","SW_REC","R_RST","R_REC","R_INT","R_SLP"]},
        {"title": "RK3566 核心供电 (Bank1/2) + PMU / 24MHz 晶振 (Bank4)", "x": 1240, "y": 1100, "w": 360, "h": 880,
         "refs": ["U1","Y_24M","C_24M1","C_24M2"]},
    ]
    notes = [
        "P1: RK3566 6-Layer Card Computer Power Tree (1:1 Mainline Linux rk3566-orangepi-3b / TaiShanPi aligned).",
        "1. VBUS_5V -> TPS54302 -> VCC3V3_SYS (3.305V/3A) -> RK809-5 (5 Buck + 9 LDO + 2 SW) & RK860-0 (VDD_CPU @ I2C0 0x40).",
        "2. SY8089AAAC generates 0.60V VCC0V6_DDR for LPDDR4X VDDQ/DDR_VDDQL; RK809 BUCK3 FB3=10k/27k -> 1.096V VCC_DDR.",
        "3. CH343P provides native 1.5Mbps UART2 debug console (TXD->GPIO0_D0 RX, RXD<-GPIO0_D1 TX); SW_REC pulls SARADC_VIN0 low for Maskrom/Recovery.",
    ]
    return comps, make_blueprint("P1_Power_PMIC_Debug", comps, nets, nc, zones, notes)


def build_p2(rk_banks: Dict[str, List[Dict[str, str]]], ic_pins: Dict[str, List[Dict[str, str]]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """P2: RK3566.3 LPDDR4X + MT53E512M32D1ZW (2GB) + RK3566.5 eMMC/TF + KLMAG1JETD-B041 (16GB) + TF-01A."""
    comps: List[Dict[str, Any]] = [
        # Zone 1 (Left): RK3566.3 (x=250, y=760) <-> MT53E512M32D1ZW 2GB LPDDR4X (x=720, y=730 — tall 1011u symbol!)
        {"ref": "U1",      "subPart": "RK3566.3", "lcsc": LCSC["RK3566"],   "x": 250, "y": 760, "rot": 0},
        {"ref": "U_DRAM",  "lcsc": LCSC["LPDDR4X"],  "x": 720, "y": 730, "rot": 0},
        # Place ZQ & decoupling passives cleanly in the open corridor x=440..540 (far clear of U1 maxX=330 & U_DRAM minX=669!)
        {"ref": "R_ZQ_SOC","lcsc": LCSC["R_240R"],   "x": 450, "y": 1000, "rot": 0},
        {"ref": "R_ZQ_DR", "lcsc": LCSC["R_240R"],   "x": 450, "y": 920,  "rot": 0},
        {"ref": "C_DR_1V8","lcsc": LCSC["C_10U_0603"],"x": 450, "y": 460, "rot": 0},
        {"ref": "C_DR_1V1","lcsc": LCSC["C_10U_0603"],"x": 450, "y": 390, "rot": 0},
        {"ref": "C_DR_0V6","lcsc": LCSC["C_10U_0603"],"x": 450, "y": 320, "rot": 0},
        {"ref": "C_DR_A",  "lcsc": LCSC["C_100N_0603"],"x": 220, "y": 440, "rot": 0},
        {"ref": "C_DR_B",  "lcsc": LCSC["C_100N_0603"],"x": 220, "y": 370, "rot": 0},
        {"ref": "C_DR_C",  "lcsc": LCSC["C_100N_0603"],"x": 220, "y": 300, "rot": 0},

        # Zone 2 (Right): RK3566.5 (x=1010, y=760) + KLMAG1JETD-B041 16GB eMMC (x=1490, y=770 — tall 781u symbol!)
        {"ref": "U1",       "subPart": "RK3566.5", "lcsc": LCSC["RK3566"],  "x": 1010, "y": 760, "rot": 0},
        {"ref": "U_EMMC",   "lcsc": LCSC["EMMC16G"],  "x": 1490, "y": 770, "rot": 0},
        # Place eMMC resistors/caps & TF slot cleanly in open corridor x=1190..1300 (far clear of U1 maxX=1086 & U_EMMC minX=1434!)
        {"ref": "R_EM_CMD", "lcsc": LCSC["R_10K"],    "x": 1220, "y": 1030, "rot": 0},
        {"ref": "R_EM_RST", "lcsc": LCSC["R_10K"],    "x": 1220, "y": 960,  "rot": 0},
        {"ref": "R_EM_DS",  "lcsc": LCSC["R_10K"],    "x": 1220, "y": 890,  "rot": 0},
        {"ref": "C_EM_VDI", "lcsc": LCSC["C_1U_0603"],"x": 1220, "y": 810,  "rot": 0},
        {"ref": "C_EM_1V8", "lcsc": LCSC["C_100N_0603"],"x": 1220, "y": 730, "rot": 0},
        {"ref": "C_EM_3V3", "lcsc": LCSC["C_4U7_0603"],"x": 1220, "y": 650,  "rot": 0},
        {"ref": "J_TF",     "lcsc": LCSC["TF_SLOT"],  "x": 1230, "y": 420,  "rot": 0},
        {"ref": "C_TF_V",   "lcsc": LCSC["C_10U_0603"],"x": 1020, "y": 460,  "rot": 0},
        {"ref": "R_TF_DET", "lcsc": LCSC["R_10K"],    "x": 1020, "y": 380,  "rot": 0},
    ]

    nets: Dict[str, List[List[str]]] = defaultdict(list)
    nc: Dict[str, List[str]] = defaultdict(list)

    # RK3566.3 (90 LPDDR4X pins)
    for p in rk_banks["RK3566.3"]:
        nm = p["name"]
        num = p["num"]
        if nm in RK3566_AC_TO_LPDDR4X:
            net_t = RK3566_AC_TO_LPDDR4X[nm]
            if net_t:
                add_net(nets, net_t, "U1", num)
            else:
                nc["U1"].append(num)
        elif nm.startswith("DDR_VDDQL"):
            add_net(nets, "VCC0V6_DDR", "U1", num)
        elif nm.startswith("DDR_VDDQ"):
            add_net(nets, "VCC_DDR", "U1", num)
        elif nm == "DDR_AVSS":
            add_net(nets, "GND", "U1", num)
        elif nm == "DDR_RZQ":
            add_net(nets, "DDR_RZQ_SOC", "U1", num)
        elif nm == "DDR_VREFOUT":
            nc["U1"].append(num)  # Internal VREF used by LPDDR4X
        elif nm.startswith(("DDR_DQ", "DDR_DM", "DDR_DQS")):
            add_net(nets, nm, "U1", num)
        else:
            nc["U1"].append(num)

    # U_DRAM (MT53E512M32D1ZW-046 AAT:B — 200 pins)
    dram_ctrl_map = {
        "CK_t_A": "DDR_CK_P_A", "CK_c_A": "DDR_CK_N_A",
        "CK_t_B": "DDR_CK_P_B", "CK_c_B": "DDR_CK_N_B",
        "CKE0_A": "DDR_CKE0_A", "CKE0_B": "DDR_CKE0_B",
        "CS0_A":  "DDR_CS0_A",  "CS0_B":  "DDR_CS0_B",
        "ODT_CA_A": "DDR_ODT_CA_A", "ODT_CA_B": "DDR_ODT_CA_B",
        "RESET_n": "DDR_RESET_N",
        "ZQ0": "DDR_ZQ_DRAM",
        "DQS0_t_A": "DDR_DQS0P_A", "DQS0_c_A": "DDR_DQS0N_A",
        "DQS1_t_A": "DDR_DQS1P_A", "DQS1_c_A": "DDR_DQS1N_A",
        "DQS0_t_B": "DDR_DQS0P_B", "DQS0_c_B": "DDR_DQS0N_B",
        "DQS1_t_B": "DDR_DQS1P_B", "DQS1_c_B": "DDR_DQS1N_B",
        "DMI0_A": "DDR_DM0_A", "DMI1_A": "DDR_DM1_A",
        "DMI0_B": "DDR_DM0_B", "DMI1_B": "DDR_DM1_B",
    }
    for p in ic_pins[LCSC["LPDDR4X"]]:
        nm = p["name"]
        num = p["num"]
        if nm in dram_ctrl_map:
            add_net(nets, dram_ctrl_map[nm], "U_DRAM", num)
        elif nm.startswith("CA") and ("_A" in nm or "_B" in nm):
            add_net(nets, f"DDR_{nm}", "U_DRAM", num)
        elif nm.startswith("DQ") and ("_A" in nm or "_B" in nm):
            add_net(nets, f"DDR_{nm}", "U_DRAM", num)
        elif nm.startswith("VDD1"):
            add_net(nets, "VCC_1V8", "U_DRAM", num)
        elif nm.startswith("VDD2"):
            add_net(nets, "VCC_DDR", "U_DRAM", num)
        elif nm.startswith("VDDQ"):
            add_net(nets, "VCC0V6_DDR", "U_DRAM", num)
        elif nm.startswith("VSS"):
            add_net(nets, "GND", "U_DRAM", num)
        else:
            nc["U_DRAM"].append(num)

    # ZQ resistors & DRAM base decoupling
    add_net(nets, "DDR_RZQ_SOC", "R_ZQ_SOC", "1"); add_net(nets, "GND", "R_ZQ_SOC", "2")
    add_net(nets, "DDR_ZQ_DRAM", "R_ZQ_DR", "1");  add_net(nets, "VCC0V6_DDR", "R_ZQ_DR", "2")
    add_net(nets, "VCC_1V8",    "C_DR_1V8", "1");  add_net(nets, "GND", "C_DR_1V8", "2")
    add_net(nets, "VCC_DDR",    "C_DR_1V1", "1");  add_net(nets, "GND", "C_DR_1V1", "2")
    add_net(nets, "VCC0V6_DDR", "C_DR_0V6", "1");  add_net(nets, "GND", "C_DR_0V6", "2")
    add_net(nets, "VCC_DDR",    "C_DR_A",   "1");  add_net(nets, "GND", "C_DR_A",   "2")
    add_net(nets, "VCC0V6_DDR", "C_DR_B",   "1");  add_net(nets, "GND", "C_DR_B",   "2")
    add_net(nets, "VCC_1V8",    "C_DR_C",   "1");  add_net(nets, "GND", "C_DR_C",   "2")

    # RK3566.5 (59 pins: VCCIO1..4 + eMMC + SDMMC0 TF + Reserved Expansion UART1/BT)
    bank5_map = {
        "VCCIO1": "VCCIO_ACODEC",
        "VCCIO2": "VCC_1V8",
        "VCCIO3": "VCCIO_SD",
        "VCCIO4": "VCC_1V8",
        # eMMC 8-bit HS200 (sdhci)
        "GPIO1_B4_u": "EMMC_D0", "GPIO1_B5_u": "EMMC_D1", "GPIO1_B6_u": "EMMC_D2", "GPIO1_B7_u": "EMMC_D3",
        "GPIO1_C0_u": "EMMC_D4", "GPIO1_C1_u": "EMMC_D5", "GPIO1_C2_u": "EMMC_D6", "GPIO1_C3_u": "EMMC_D7",
        "GPIO1_C4_u": "EMMC_CMD", "GPIO1_C5_d": "EMMC_CLK", "GPIO1_C6_d": "EMMC_DS", "GPIO1_C7_d": "EMMC_RSTn",
        # TF Card 4-bit UHS (sdmmc0)
        "GPIO1_D5_u": "TF_D0", "GPIO1_D6_u": "TF_D1", "GPIO1_D7_u": "TF_D2",
        "GPIO2_A0_u": "TF_D3", "GPIO2_A1_u": "TF_CMD", "GPIO2_A2_d": "TF_CLK",
        # Reserved Bluetooth UART1m0 + BT_REG_ON (broken out to J_EXP1!)
        "GPIO2_B3_u": "UART1_RX",
        "GPIO2_B4_u": "UART1_TX",
        "GPIO2_B7_d": "BT_REG_ON",
    }
    for p in rk_banks["RK3566.5"]:
        target = bank5_map.get(p["name"])
        if target:
            add_net(nets, target, "U1", p["num"])
        else:
            nc["U1"].append(p["num"])

    # U_EMMC (KLMAG1JETD-B041 — 153 pins)
    emmc_map = {
        "DAT0": "EMMC_D0", "DAT1": "EMMC_D1", "DAT2": "EMMC_D2", "DAT3": "EMMC_D3",
        "DAT4": "EMMC_D4", "DAT5": "EMMC_D5", "DAT6": "EMMC_D6", "DAT7": "EMMC_D7",
        "CMD": "EMMC_CMD", "CLK": "EMMC_CLK", "DataStrobe": "EMMC_DS", "RSTN": "EMMC_RSTn",
        "VDDI": "EMMC_VDDI", "VDD": "VCC_1V8", "VDDF": "VCC_3V3", "VSS": "GND",
    }
    for p in ic_pins[LCSC["EMMC16G"]]:
        target = emmc_map.get(p["name"])
        if target:
            add_net(nets, target, "U_EMMC", p["num"])
        else:
            nc["U_EMMC"].append(p["num"])
    add_net(nets, "VCC_1V8", "R_EM_CMD", "1"); add_net(nets, "EMMC_CMD",  "R_EM_CMD", "2")
    add_net(nets, "VCC_1V8", "R_EM_RST", "1"); add_net(nets, "EMMC_RSTn", "R_EM_RST", "2")
    add_net(nets, "EMMC_DS", "R_EM_DS",  "1"); add_net(nets, "GND",       "R_EM_DS",  "2")
    add_net(nets, "EMMC_VDDI","C_EM_VDI","1"); add_net(nets, "GND",       "C_EM_VDI", "2")
    add_net(nets, "VCC_1V8", "C_EM_1V8", "1"); add_net(nets, "GND",       "C_EM_1V8", "2")
    add_net(nets, "VCC_3V3", "C_EM_3V3", "1"); add_net(nets, "GND",       "C_EM_3V3", "2")

    # J_TF (TF-01A C91145)
    add_net(nets, "TF_D2",      "J_TF", "1")
    add_net(nets, "TF_D3",      "J_TF", "2")
    add_net(nets, "TF_CMD",     "J_TF", "3")
    add_net(nets, "VCC3V3_SD",  "J_TF", "4"); add_net(nets, "VCC3V3_SD", "C_TF_V", "1"); add_net(nets, "GND", "C_TF_V", "2")
    add_net(nets, "TF_CLK",     "J_TF", "5")
    add_net(nets, "GND",        "J_TF", "6")
    add_net(nets, "TF_D0",      "J_TF", "7")
    add_net(nets, "TF_D1",      "J_TF", "8")
    add_net(nets, "SDMMC0_DET", "J_TF", "9"); add_net(nets, "VCC3V3_PMU", "R_TF_DET", "1"); add_net(nets, "SDMMC0_DET", "R_TF_DET", "2")
    for gp in ("10", "11", "12", "13"):
        add_net(nets, "GND", "J_TF", gp)

    zones = [
        {"title": "RK3566 DDR PHY (Bank3) <-> 2GB LPDDR4X (MT53E512M32D1ZW)", "x": 100, "y": 1100, "w": 740, "h": 880,
         "refs": ["U1","U_DRAM","R_ZQ_SOC","R_ZQ_DR","C_DR_1V8","C_DR_1V1","C_DR_0V6","C_DR_A","C_DR_B","C_DR_C"]},
        {"title": "RK3566 存储接口 (Bank5) + 16GB eMMC 5.1 + TF 卡槽 (双启动)", "x": 870, "y": 1100, "w": 710, "h": 880,
         "refs": ["U1","U_EMMC","R_EM_CMD","R_EM_RST","R_EM_DS","C_EM_VDI","C_EM_1V8","C_EM_3V3","J_TF","C_TF_V","R_TF_DET"]},
    ]
    notes = [
        "P2: LPDDR4X 32-bit Dual-Channel (exact 30/30 RK3566 AC0..AC29 bijection, VDD1=1.8V, VDD2=1.1V, VDDQ=0.6V).",
        "1. eMMC 5.1 (KLMAG1JETD-B041 16GB, HS200 1.8V on VCCIO2) + TF-01A (SDMMC0 on VCCIO3) -> 1:1 TaiShanPi dual-boot compatible.",
        "2. SDMMC1 (GPIO2_A3..B0) & UART1 (GPIO2_B3..B7) kept 100% free for drop-in Wi-Fi + Bluetooth expansion.",
    ]
    return comps, make_blueprint("P2_RK3566_LPDDR4X_eMMC", comps, nets, nc, zones, notes)


def build_p3(rk_banks: Dict[str, List[Dict[str, str]]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """P3: RK3566.6 (GMAC1/SARADC/GPIO3-4) + YT8531C GbE + HR911130A + RK3566.8 (USB) + SL2.1A 4x USB-A Hub."""
    comps: List[Dict[str, Any]] = [
        # Zone 1 (Left): RK3566.6 (x=230) + YT8531C (x=540) + HR911130A (x=820 — clean gap before U1.8 at x=1190!)
        {"ref": "U1",       "subPart": "RK3566.6", "lcsc": LCSC["RK3566"],   "x": 230, "y": 760, "rot": 0},
        {"ref": "U_PHY",    "lcsc": LCSC["YT8531C"],  "x": 540, "y": 820, "rot": 0},
        {"ref": "J_ETH",    "lcsc": LCSC["HR911130A"],"x": 820, "y": 820, "rot": 0},
        {"ref": "L_PHY",    "lcsc": LCSC["IND_2U2"],  "x": 500, "y": 530, "rot": 0},
        {"ref": "C_PHY1V",  "lcsc": LCSC["C_10U_0603"],"x": 620, "y": 530, "rot": 0},
        {"ref": "C_PHY3V",  "lcsc": LCSC["C_10U_0603"],"x": 730, "y": 530, "rot": 0},
        {"ref": "Y_ETH",    "lcsc": LCSC["XTAL_25M"], "x": 500, "y": 430, "rot": 0},
        {"ref": "C_E25_1",  "lcsc": LCSC["C_18P"],    "x": 620, "y": 430, "rot": 0},
        {"ref": "C_E25_2",  "lcsc": LCSC["C_18P"],    "x": 730, "y": 430, "rot": 0},
        {"ref": "R_BIAS",   "lcsc": LCSC["R_2K49"],   "x": 500, "y": 340, "rot": 0},
        {"ref": "R_MDIO",   "lcsc": LCSC["R_4K7"],    "x": 610, "y": 340, "rot": 0},
        {"ref": "R_CFGEXT", "lcsc": LCSC["R_4K7"],    "x": 720, "y": 340, "rot": 0},
        {"ref": "R_LDO0",   "lcsc": LCSC["R_4K7"],    "x": 830, "y": 340, "rot": 0},
        {"ref": "R_LDO1",   "lcsc": LCSC["R_4K7"],    "x": 830, "y": 430, "rot": 0},
        {"ref": "C_ETH_CT", "lcsc": LCSC["C_100N_0603"],"x": 830, "y": 530, "rot": 0},

        # Zone 2 (Right): RK3566.8 (USB, x=1190) + SL2.1A (x=1520 — wide 330u spacing, zero overlap with J_ETH!) + 2x Dual USB-A
        {"ref": "U1",       "subPart": "RK3566.8", "lcsc": LCSC["RK3566"],   "x": 1190, "y": 820, "rot": 0},
        {"ref": "U_HUB",    "lcsc": LCSC["SL2_1A"],   "x": 1520, "y": 860, "rot": 0},
        {"ref": "C_HUB18",  "lcsc": LCSC["C_4U7_0603"],"x": 1350, "y": 650, "rot": 0},
        {"ref": "C_HUB33",  "lcsc": LCSC["C_4U7_0603"],"x": 1460, "y": 650, "rot": 0},
        {"ref": "C_HUB5V",  "lcsc": LCSC["C_10U_0603"],"x": 1570, "y": 650, "rot": 0},
        {"ref": "USB_A1",   "lcsc": LCSC["USB_A_DUAL"],"x": 1190, "y": 400, "rot": 0},
        {"ref": "USB_A2",   "lcsc": LCSC["USB_A_DUAL"],"x": 1490, "y": 400, "rot": 0},
        {"ref": "C_USBA1",  "lcsc": LCSC["C_100U_1206"],"x": 1190, "y": 240, "rot": 0},
        {"ref": "C_USBA2",  "lcsc": LCSC["C_100U_1206"],"x": 1490, "y": 240, "rot": 0},
    ]

    nets: Dict[str, List[List[str]]] = defaultdict(list)
    nc: Dict[str, List[str]] = defaultdict(list)

    # RK3566.6 (68 pins: SARADC + VCCIO5/6/7 + GMAC1m0 + HDMI DDC/CEC)
    bank6_map = {
        "OTP_VCC18": "VCCA_1V8",
        "SARADC_AVDD_1V8": "VCCA_1V8",
        "SARADC_VIN0": "SARADC_VIN0",
        "VCCIO5_1": "VCC_3V3", "VCCIO5_2": "VCC_3V3",
        "VCCIO6_1": "VCC_3V3", "VCCIO6_2": "VCC_3V3",
        "VCCIO7": "VCC_3V3",
        # GMAC1m0 RGMII 3.3V (1:1 mainline rk3568-pinctrl.dtsi!)
        "GPIO3_A1_d": "ETH_RSTn",
        "GPIO3_A2_d": "ETH_TXD2", "GPIO3_A3_d": "ETH_TXD3",
        "GPIO3_A4_d": "ETH_RXD2", "GPIO3_A5_d": "ETH_RXD3",
        "GPIO3_A6_d": "ETH_TXCLK", "GPIO3_A7_d": "ETH_RXCLK",
        "GPIO3_B0_d": "ETH_INTn",
        "GPIO3_B1_d": "ETH_RXD0", "GPIO3_B2_d": "ETH_RXD1", "GPIO3_B3_d": "ETH_RXDV",
        "GPIO3_B5_d": "ETH_TXD0", "GPIO3_B6_d": "ETH_TXD1", "GPIO3_B7_d": "ETH_TXEN",
        "GPIO3_C0_d": "ETH_MCLKINOUT",
        "GPIO3_C4_d": "ETH_MDC", "GPIO3_C5_d": "ETH_MDIO",
        # Reserved HDMI DDC & CEC (broken out to J_EXP2!)
        "GPIO4_C7_u": "HDMITX_SCL",
        "GPIO4_D0_u": "HDMITX_SDA",
        "GPIO4_D1_u": "HDMITX_CEC",
    }
    for p in rk_banks["RK3566.6"]:
        target = bank6_map.get(p["name"])
        if target:
            add_net(nets, target, "U1", p["num"])
        else:
            nc["U1"].append(p["num"])

    # U_PHY (YT8531C C5357044 — exact H618 v4.0 proven Gigabit RGMII wiring!)
    add_net(nets, "ETH_MDI0_P", "U_PHY", "1");  add_net(nets, "ETH_MDI0_N", "U_PHY", "2")
    add_net(nets, "ETH_MDI1_P", "U_PHY", "4");  add_net(nets, "ETH_MDI1_N", "U_PHY", "5")
    add_net(nets, "ETH_MDI2_P", "U_PHY", "6");  add_net(nets, "ETH_MDI2_N", "U_PHY", "7")
    add_net(nets, "ETH_MDI3_P", "U_PHY", "9");  add_net(nets, "ETH_MDI3_N", "U_PHY", "10")
    for p in ("11", "28", "29", "40"):
        add_net(nets, "VCC_3V3", "U_PHY", p)
    add_net(nets, "VCC_3V3", "C_PHY3V", "1"); add_net(nets, "GND", "C_PHY3V", "2")
    add_net(nets, "PHY_LX", "U_PHY", "30"); add_net(nets, "PHY_LX", "L_PHY", "1"); add_net(nets, "PHY_1V05", "L_PHY", "2")
    for p in ("3", "8", "21", "38"):
        add_net(nets, "PHY_1V05", "U_PHY", p)
    add_net(nets, "PHY_1V05", "C_PHY1V", "1"); add_net(nets, "GND", "C_PHY1V", "2")
    add_net(nets, "ETH_RSTn", "U_PHY", "12")
    add_net(nets, "ETH_MDC",  "U_PHY", "13")
    add_net(nets, "ETH_MDIO", "U_PHY", "14"); add_net(nets, "VCC_3V3", "R_MDIO", "1"); add_net(nets, "ETH_MDIO", "R_MDIO", "2")
    add_net(nets, "ETH_TXD3", "U_PHY", "15"); add_net(nets, "ETH_TXD2", "U_PHY", "16")
    add_net(nets, "ETH_TXD1", "U_PHY", "17"); add_net(nets, "ETH_TXD0", "U_PHY", "18")
    add_net(nets, "ETH_TXEN", "U_PHY", "19"); add_net(nets, "ETH_TXCLK","U_PHY", "20")
    add_net(nets, "ETH_RXD3", "U_PHY", "22"); add_net(nets, "ETH_RXD2", "U_PHY", "23")
    add_net(nets, "ETH_RXD1", "U_PHY", "24"); add_net(nets, "ETH_RXD0", "U_PHY", "25")
    add_net(nets, "ETH_RXDV", "U_PHY", "26"); add_net(nets, "ETH_RXCLK","U_PHY", "27")
    add_net(nets, "ETH_INTn", "U_PHY", "31")
    # 3.3V RGMII Strap (CFG_EXT=1, CFG_LDO0=0, CFG_LDO1=0 -> 3.3V RGMII!) + LEDs
    add_net(nets, "ETH_LED0", "U_PHY", "32"); add_net(nets, "VCC_3V3", "R_CFGEXT", "1"); add_net(nets, "ETH_LED0", "R_CFGEXT", "2")
    add_net(nets, "ETH_LED1", "U_PHY", "33"); add_net(nets, "ETH_LED1", "R_LDO0", "1");  add_net(nets, "GND", "R_LDO0", "2")
    add_net(nets, "ETH_LED2", "U_PHY", "34"); add_net(nets, "ETH_LED2", "R_LDO1", "1");  add_net(nets, "GND", "R_LDO1", "2")
    add_net(nets, "ETH_MCLKINOUT", "U_PHY", "35")
    add_net(nets, "ETH_XIN",  "U_PHY", "36"); add_net(nets, "ETH_XIN",  "Y_ETH", "1"); add_net(nets, "ETH_XIN",  "C_E25_1", "1"); add_net(nets, "GND", "C_E25_1", "2")
    add_net(nets, "ETH_XOUT", "U_PHY", "37"); add_net(nets, "ETH_XOUT", "Y_ETH", "3"); add_net(nets, "ETH_XOUT", "C_E25_2", "1"); add_net(nets, "GND", "C_E25_2", "2")
    add_net(nets, "GND", "Y_ETH", "2"); add_net(nets, "GND", "Y_ETH", "4")
    add_net(nets, "PHY_RBIAS", "U_PHY", "39"); add_net(nets, "PHY_RBIAS", "R_BIAS", "1"); add_net(nets, "GND", "R_BIAS", "2")
    add_net(nets, "GND", "U_PHY", "41")

    # J_ETH (HR911130A C54408 — exact verified MDI1=P4/P7, MDI2=P5/P6!)
    add_net(nets, "ETH_CT",     "J_ETH", "P1"); add_net(nets, "ETH_CT", "C_ETH_CT", "1"); add_net(nets, "GND", "C_ETH_CT", "2")
    add_net(nets, "ETH_MDI0_P", "J_ETH", "P2"); add_net(nets, "ETH_MDI0_N", "J_ETH", "P3")
    add_net(nets, "ETH_MDI1_P", "J_ETH", "P4"); add_net(nets, "ETH_MDI1_N", "J_ETH", "P7")
    add_net(nets, "ETH_MDI2_P", "J_ETH", "P5"); add_net(nets, "ETH_MDI2_N", "J_ETH", "P6")
    add_net(nets, "ETH_MDI3_P", "J_ETH", "P8"); add_net(nets, "ETH_MDI3_N", "J_ETH", "P9")
    add_net(nets, "GND", "J_ETH", "P10"); add_net(nets, "GND", "J_ETH", "SHIELD0"); add_net(nets, "GND", "J_ETH", "SHIELD1")
    add_net(nets, "VCC_3V3", "J_ETH", "11"); add_net(nets, "ETH_LED0", "J_ETH", "12")
    add_net(nets, "VCC_3V3", "J_ETH", "13"); add_net(nets, "ETH_LED1", "J_ETH", "14")

    # RK3566.8 (40 pins: USB OTG0 + USB HOST1 + USB/MULTI_PHY/eDP analog power)
    bank8_map = {
        "USB_AVDD1_0V9": "VDDA_0V9", "USB_AVDD1_1V8": "VCCA_1V8", "USB_AVDD1_3V3": "VCC_3V3",
        "USB_AVDD2_0V9": "VDDA_0V9", "USB_AVDD2_1V8": "VCCA_1V8", "USB_AVDD2_3V3": "VCC_3V3",
        "MULTI_PHY_AVDD_0V9": "VDDA_0V9", "MULTI_PHY_AVDD_1V8": "VCCA_1V8",
        "EDP_TX_AVDD_0V9": "VDDA0V9_IMAGE", "EDP_TX_AVDD_1V8": "VCCA1V8_IMAGE",
        "USB_OTG0_DP": "USB_OTG0_DP", "USB_OTG0_DM": "USB_OTG0_DM",
        "USB_OTG0_VBUSDET": "USB_OTG0_VBUSDET",
        "USB_HOST1_DP": "USB_HOST_DP", "USB_HOST1_DM": "USB_HOST_DM",
    }
    for p in rk_banks["RK3566.8"]:
        target = bank8_map.get(p["name"])
        if target:
            add_net(nets, target, "U1", p["num"])
        else:
            nc["U1"].append(p["num"])

    # U_HUB (SL2.1A C192893 — exact H618 v4.0 proven wiring!)
    add_net(nets, "USB4_DM", "U_HUB", "1");  add_net(nets, "USB4_DP", "U_HUB", "2")
    add_net(nets, "USB3_DM", "U_HUB", "3");  add_net(nets, "USB3_DP", "U_HUB", "4")
    add_net(nets, "USB2_DM", "U_HUB", "5");  add_net(nets, "USB2_DP", "U_HUB", "6")
    add_net(nets, "USB1_DM", "U_HUB", "7");  add_net(nets, "USB1_DP", "U_HUB", "8")
    add_net(nets, "USB_HOST_DM", "U_HUB", "9"); add_net(nets, "USB_HOST_DP", "U_HUB", "10")
    add_net(nets, "VBUS_5V", "U_HUB", "11"); add_net(nets, "VBUS_5V", "C_HUB5V", "1"); add_net(nets, "GND", "C_HUB5V", "2")
    add_net(nets, "GND", "U_HUB", "12"); add_net(nets, "GND", "U_HUB", "16")  # XIN->GND selects internal 12MHz osc!
    add_net(nets, "HUB_3V3", "U_HUB", "13"); add_net(nets, "HUB_3V3", "C_HUB33", "1"); add_net(nets, "GND", "C_HUB33", "2")
    add_net(nets, "HUB_1V8", "U_HUB", "14"); add_net(nets, "HUB_1V8", "C_HUB18", "1"); add_net(nets, "GND", "C_HUB18", "2")
    nc["U_HUB"].append("15")  # XOUT->NC when using internal osc!

    # USB_A1 (Ports 1 & 2) and USB_A2 (Ports 3 & 4) — exact verified polarity (2/11=D-, 3/12=D+)
    for ref_u, p_a, p_b, cap_u in (("USB_A1", "USB1", "USB2", "C_USBA1"), ("USB_A2", "USB3", "USB4", "C_USBA2")):
        add_net(nets, "VBUS_5V", ref_u, "1"); add_net(nets, "VBUS_5V", ref_u, "10")
        add_net(nets, f"{p_a}_DM", ref_u, "2");  add_net(nets, f"{p_a}_DP", ref_u, "3")
        add_net(nets, f"{p_b}_DM", ref_u, "11"); add_net(nets, f"{p_b}_DP", ref_u, "12")
        for gp in ("4", "7", "13", "14"):
            add_net(nets, "GND", ref_u, gp)
        nc[ref_u].extend(["5", "6", "8", "9"])
        add_net(nets, "VBUS_5V", cap_u, "1"); add_net(nets, "GND", cap_u, "2")

    zones = [
        {"title": "RK3566 GMAC1m0 (Bank6) + YT8531C 千兆 PHY + HR911130A 网口", "x": 90, "y": 1100, "w": 920, "h": 880,
         "refs": ["U1","U_PHY","J_ETH","L_PHY","C_PHY1V","C_PHY3V","Y_ETH","C_E25_1","C_E25_2","R_BIAS","R_MDIO","R_CFGEXT","R_LDO0","R_LDO1","C_ETH_CT"]},
        {"title": "RK3566 USB (Bank8) + SL2.1A 四口 USB-A Hub", "x": 1030, "y": 1100, "w": 560, "h": 920,
         "refs": ["U1","U_HUB","C_HUB18","C_HUB33","C_HUB5V","USB_A1","USB_A2","C_USBA1","C_USBA2"]},
    ]
    notes = [
        "P3: Gigabit Ethernet (YT8531C RGMII 3.3V on GMAC1m0 + L_PHY 2.2uH + MDIO 4.7k pull-up + 3.3V Strap) & 4x USB-A Hub (SL2.1A).",
        "1. USB_HOST2 (V1/V2) & USB_HOST3 (Y1/Y2) + PCIe/SATA SERDES kept 100% free for future expansion.",
    ]
    # On P3, U1 (RK3566.6 & RK3566.8) has stacked 10-unit pitch power pins (USB_AVDD 3V3/1V8/0V9 right above each other!),
    # so emit U1's power pins as horizontal cross_labels (zero vertical stub collision!) while keeping global connectivity 100% identical!
    bp = make_blueprint("P3_ETH_USB_Hub", comps, nets, nc, zones, notes)
    new_pr = []
    for pr in bp["power_rails"]:
        u1_pins = [pair for pair in pr["pins"] if pair[0] == "U1"]
        other_pins = [pair for pair in pr["pins"] if pair[0] != "U1"]
        if other_pins:
            new_pr.append({"net": pr["net"], "pins": other_pins})
        if u1_pins:
            bp["cross_labels"].append({"net": pr["net"], "pins": u1_pins})
    bp["power_rails"] = new_pr
    return comps, bp


def build_p4(rk_banks: Dict[str, List[Dict[str, str]]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """P4: RK3566.7 (HDMI TX + MIPI DSI/CSI ready) + Expansion Headers J_EXP1 (BT UART1/I2C2) & J_EXP2 (HDMI DDC/CEC/Wi-Fi) + Status LEDs."""
    comps: List[Dict[str, Any]] = [
        {"ref": "U1",         "subPart": "RK3566.7", "lcsc": LCSC["RK3566"], "x": 380, "y": 720, "rot": 0},
        {"ref": "R_HDMI_RX",  "lcsc": LCSC["R_1K62"], "x": 660, "y": 950, "rot": 0},
        {"ref": "C_IMG0V9",   "lcsc": LCSC["C_100N_0603"], "x": 660, "y": 850, "rot": 0},
        {"ref": "C_IMG1V8",   "lcsc": LCSC["C_100N_0603"], "x": 660, "y": 760, "rot": 0},
        {"ref": "J_EXP1",     "lcsc": LCSC["HDR_1X8"], "x": 1030, "y": 880, "rot": 0},
        {"ref": "J_EXP2",     "lcsc": LCSC["HDR_1X8"], "x": 1360, "y": 880, "rot": 0},
        {"ref": "R_LED_RUN",  "lcsc": LCSC["R_1K"],    "x": 1000, "y": 480, "rot": 0},
        {"ref": "LED_RUN",    "lcsc": LCSC["LED_GRN"], "x": 1150, "y": 480, "rot": 0},
        {"ref": "R_LED_PWR",  "lcsc": LCSC["R_1K"],    "x": 1310, "y": 480, "rot": 0},
        {"ref": "LED_PWR",    "lcsc": LCSC["LED_GRN"], "x": 1460, "y": 480, "rot": 0},
    ]

    nets: Dict[str, List[List[str]]] = defaultdict(list)
    nc: Dict[str, List[str]] = defaultdict(list)

    # RK3566.7 (51 pins: HDMI TX + MIPI DSI0/1 + MIPI CSI analog power + HDMI_TX_REXT + HPDIN)
    for p in rk_banks["RK3566.7"]:
        nm = p["name"]
        num = p["num"]
        if nm.endswith("_0V9") or "_0V9_" in nm:
            add_net(nets, "VDDA0V9_IMAGE", "U1", num)
        elif nm.endswith("_1V8"):
            add_net(nets, "VCCA1V8_IMAGE", "U1", num)
        elif nm == "HDMI_TX_REXT":
            add_net(nets, "HDMI_TX_REXT", "U1", num)
        elif nm == "HDMI_TX_HPDIN":
            add_net(nets, "HDMI_TX_HPDIN", "U1", num)
        else:
            # High-speed HDMI TMDS & MIPI DSI/CSI lanes cleanly NC on base board, zero conflict for drop-in expansion!
            nc["U1"].append(num)

    add_net(nets, "HDMI_TX_REXT", "R_HDMI_RX", "1"); add_net(nets, "GND", "R_HDMI_RX", "2")
    add_net(nets, "VDDA0V9_IMAGE", "C_IMG0V9", "1"); add_net(nets, "GND", "C_IMG0V9", "2")
    add_net(nets, "VCCA1V8_IMAGE", "C_IMG1V8", "1"); add_net(nets, "GND", "C_IMG1V8", "2")

    # J_EXP1: Bluetooth UART1 + 32K + I2C2 + Power
    add_net(nets, "VCC_3V3",   "J_EXP1", "1")
    add_net(nets, "VCC_1V8",   "J_EXP1", "2")
    add_net(nets, "UART1_TX",  "J_EXP1", "3")
    add_net(nets, "UART1_RX",  "J_EXP1", "4")
    add_net(nets, "BT_REG_ON", "J_EXP1", "5")
    add_net(nets, "CLK32K_IN", "J_EXP1", "6")
    add_net(nets, "I2C2_SCL",  "J_EXP1", "7")
    add_net(nets, "GND",       "J_EXP1", "8")

    # J_EXP2: HDMI DDC/CEC/HPD + Wi-Fi REG_ON + I2C2_SDA + 5V
    add_net(nets, "VBUS_5V",       "J_EXP2", "1")
    add_net(nets, "HDMITX_SCL",    "J_EXP2", "2")
    add_net(nets, "HDMITX_SDA",    "J_EXP2", "3")
    add_net(nets, "HDMITX_CEC",    "J_EXP2", "4")
    add_net(nets, "HDMI_TX_HPDIN", "J_EXP2", "5")
    add_net(nets, "WIFI_REG_ON",   "J_EXP2", "6")
    add_net(nets, "I2C2_SDA",      "J_EXP2", "7")
    add_net(nets, "GND",           "J_EXP2", "8")

    # Status LEDs (C72043: 1=Cathode -> GND, 2=Anode <- Resistor — 100% verified!)
    add_net(nets, "LED_RUN_GPIO", "R_LED_RUN", "1"); add_net(nets, "LED_RUN_A", "R_LED_RUN", "2")
    add_net(nets, "LED_RUN_A",    "LED_RUN",   "2"); add_net(nets, "GND",       "LED_RUN",   "1")
    add_net(nets, "VCC_3V3",      "R_LED_PWR", "1"); add_net(nets, "LED_PWR_A", "R_LED_PWR", "2")
    add_net(nets, "LED_PWR_A",    "LED_PWR",   "2"); add_net(nets, "GND",       "LED_PWR",   "1")

    zones = [
        {"title": "RK3566 视频与扩展预留 (Bank7: HDMI TX / MIPI DSI & CSI 零冲突)", "x": 100, "y": 1100, "w": 680, "h": 820,
         "refs": ["U1","R_HDMI_RX","C_IMG0V9","C_IMG1V8"]},
        {"title": "用户扩展排针 (蓝牙 UART1 / HDMI DDC+CEC / I2C2 / 电源)", "x": 840, "y": 1100, "w": 720, "h": 450,
         "refs": ["J_EXP1","J_EXP2"]},
        {"title": "电源与心跳状态指示灯", "x": 840, "y": 600, "w": 720, "h": 240,
         "refs": ["R_LED_RUN","LED_RUN","R_LED_PWR","LED_PWR"]},
    ]
    notes = [
        "P4: Modular User Expansion Sheet — HDMI 2.0 TX, Wi-Fi/BT (SDMMC1+UART1+CLK32K), and MIPI DSI/CSI are 100% conflict-free!",
        "1. HDMI_TX_REXT=1.62k 0.1% pre-populated; add an HDMI-A connector to TMDS lanes + J_EXP2 (SCL/SDA/CEC/HPD) for drop-in HDMI.",
        "2. Plug a Bluetooth/Wi-Fi module onto J_EXP1 (UART1+BT_REG_ON+CLK32K) + SDMMC1 (P2) without changing any base SoC pins.",
    ]
    return comps, make_blueprint("P4_Expansion_HDMI_BT_MIPI", comps, nets, nc, zones, notes)


def ensure_4_pages() -> Dict[str, str]:
    js = r"""
const desired = [
  "P1_Power_PMIC_Debug",
  "P2_RK3566_LPDDR4X_eMMC",
  "P3_ETH_USB_Hub",
  "P4_Expansion_HDMI_BT_MIPI",
];
let pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const schUuid = (await eda.dmt_Schematic.getAllSchematicsInfo())[0].uuid;
while (pages.length < desired.length) {
  await eda.dmt_Schematic.createSchematicPage(schUuid);
  pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
}
const map = {};
for (let i = 0; i < desired.length; i++) {
  await eda.dmt_Schematic.modifySchematicPageName(pages[i].uuid, desired[i]).catch(() => {});
  map[desired[i]] = pages[i].uuid;
}
return map;
"""
    res = invoke_js_body(SESSION, js, timeout_ms=60000)
    return res["parsed"]["value"]


def place_and_wire_page(page_uuid: str, page_name: str, comps: List[Dict[str, Any]], bp: Dict[str, Any]) -> Dict[str, Any]:
    # Step 1: Place all components (supporting multi-part `subPart` on U1!) and collect exact pin coordinates
    place_js = f"""
const pageUuid = {json.dumps(page_uuid)};
const comps = {json.dumps(comps, ensure_ascii=False)};
const tab = await eda.dmt_EditorControl.openDocument(pageUuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
// Clear existing primitives cleanly
for (const api of [eda.sch_PrimitiveWire, eda.sch_PrimitiveNetFlag, eda.sch_PrimitiveNetPort, eda.sch_PrimitiveText, eda.sch_PrimitiveLine, eda.sch_PrimitivePolygon, eda.sch_PrimitiveComponent]) {{
  try {{
    const all = await api.getAll();
    if (all && all.length) await api.delete(all.map(x => x.getState_PrimitiveId())).catch(()=>{{}});
  }} catch (_) {{}}
}}
const devCache = {{}};
const uniqueLcsc = [...new Set(comps.map(c => c.lcsc))];
for (const lcsc of uniqueLcsc) {{
  const res = await eda.lib_Device.search(lcsc, undefined, undefined, undefined, 5, 1);
  devCache[lcsc] = (res || []).find(d => String(d.supplierId||'').toUpperCase() === lcsc.toUpperCase()) || (res || [])[0] || null;
}}
const placedPins = [];
const errors = [];
for (const c of comps) {{
  const dev = devCache[c.lcsc];
  if (!dev) {{ errors.push("Missing LCSC: " + c.ref + " " + c.lcsc); continue; }}
  try {{
    const comp = await eda.sch_PrimitiveComponent.create(dev, c.x, c.y, c.subPart || undefined, c.rot || 0, !!c.mirror, true, true);
    if (!comp) {{ errors.push("Create null: " + c.ref); continue; }}
    const pid = comp.getState_PrimitiveId();
    await eda.sch_PrimitiveComponent.modify(pid, {{ designator: c.ref }}).catch(()=>{{}});
    const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(pid).catch(()=>[]);
    const pOut = (pins || []).map(p => ({{
      num: String(p.getState_PinNumber ? p.getState_PinNumber() : ""),
      name: String(p.getState_PinName ? p.getState_PinName() : ""),
      x: Math.round((p.getState_X ? p.getState_X() : 0) * 10) / 10,
      y: Math.round((p.getState_Y ? p.getState_Y() : 0) * 10) / 10,
      rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
    }}));
    placedPins.push({{ ref: c.ref, subPart: c.subPart || "", lcsc: c.lcsc, pid, x: c.x, y: c.y, pins: pOut }});
  }} catch (e) {{
    errors.push("Place err " + c.ref + ": " + String(e));
  }}
}}
return {{ pageUuid, placed_count: placedPins.length, errors, components: placedPins }};
"""
    p_res = invoke_js_body(SESSION, place_js, timeout_ms=180000)["parsed"]["value"]
    if p_res.get("errors"):
        raise RuntimeError(f"[{page_name}] Place errors: {p_res['errors']}")

    # Merge multi-part U1 pins on the same page into one ref entry for sch_builder.plan_schematic_wiring!
    merged_by_ref: Dict[str, Dict[str, Any]] = {}
    for entry in p_res["components"]:
        r = entry["ref"]
        if r not in merged_by_ref:
            merged_by_ref[r] = {"ref": r, "lcsc": entry["lcsc"], "x": entry["x"], "y": entry["y"], "pins": list(entry["pins"])}
        else:
            merged_by_ref[r]["pins"].extend(entry["pins"])
    pins_data = {"pageUuid": page_uuid, "components": list(merged_by_ref.values())}

    plan = sch_builder.compile_wire_plan(bp, pins_data)
    wire_js = (
        f"const _t = await eda.dmt_EditorControl.openDocument({json.dumps(page_uuid)});\n"
        "await eda.dmt_EditorControl.waitForDocumentReady(_t).catch(()=>{});\n"
        + sch_builder.build_wire_js(plan)
    )
    w_res = invoke_js_body(SESSION, wire_js, timeout_ms=180000)["parsed"]["value"]

    # Draw visual zone frames with real symbol bboxes!
    dz_js = (
        f"const _t = await eda.dmt_EditorControl.openDocument({json.dumps(page_uuid)});\n"
        "await eda.dmt_EditorControl.waitForDocumentReady(_t).catch(()=>{});\n"
        + sch_builder.build_draw_zones_js(bp)
    )
    dz_res = invoke_js_body(SESSION, dz_js, timeout_ms=60000)["parsed"]["value"]
    return {
        "page": page_name,
        "placed_count": p_res["placed_count"],
        "wires": w_res.get("wireOk"),
        "flags": w_res.get("flagOk"),
        "labels": w_res.get("labelOk"),
        "nc": w_res.get("ncOk"),
        "unresolved": plan.get("unresolved", []),
        "collisions": plan.get("collisions", []),
        "zone_overflows": dz_res.get("zone_overflows", []),
    }


def main() -> int:
    REP_DIR.mkdir(parents=True, exist_ok=True)
    PREV_DIR.mkdir(parents=True, exist_ok=True)
    rk_banks, ic_pins = load_pin_tables()
    page_map = ensure_4_pages()

    pages_spec = [
        ("P1_Power_PMIC_Debug",      *build_p1(rk_banks)),
        ("P2_RK3566_LPDDR4X_eMMC",   *build_p2(rk_banks, ic_pins)),
        ("P3_ETH_USB_Hub",           *build_p3(rk_banks)),
        ("P4_Expansion_HDMI_BT_MIPI",*build_p4(rk_banks)),
    ]

    only_pages = set(sys.argv[1:]) if len(sys.argv) > 1 else None
    summary: Dict[str, Any] = {"session": SESSION, "pages": {}}
    for pname, comps, bp in pages_spec:
        if only_pages and pname not in only_pages:
            continue
        print(f"=== Building {pname} ({len(comps)} symbols) ===", flush=True)
        res = place_and_wire_page(page_map[pname], pname, comps, bp)
        summary["pages"][pname] = res
        print(f"  done: placed={res['placed_count']} wires={res['wires']} flags={res['flags']} labels={res['labels']} nc={res['nc']} unresolved={len(res['unresolved'])}", flush=True)
        if res["unresolved"]:
            print("  UNRESOLVED:", res["unresolved"][:10], flush=True)

    # Global strict ERC + full netlist dump + PNG export!
    erc_js = r"""
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const tab = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const nlStr = await eda.sch_Netlist.getNetlist('JLCEDA');
const nl = JSON.parse(nlStr);
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercRaw = await eda.sch_Drc.check(true, false, true);
const compSummary = {};
for (const [uid, v] of Object.entries(nl.components || {})) {
  const des = v?.props?.Designator || uid;
  compSummary[des] = {
    part: v?.props?.['Manufacturer Part'] || v?.props?.Name || '',
    lcsc: v?.props?.['Supplier Part'] || '',
    pinCount: Object.keys(v.pinInfoMap || {}).length,
  };
}
return {
  ercPassed,
  ercCount: (ercRaw || []).length,
  ercSample: (ercRaw || []).slice(0, 25),
  totalComponents: Object.keys(compSummary).length,
  u1PinCount: compSummary.U1 ? compSummary.U1.pinCount : 0,
  compSummary,
};
"""
    erc = invoke_js_body(SESSION, erc_js, timeout_ms=120000)["parsed"]["value"]
    summary["global_erc"] = {k: v for k, v in erc.items() if k != "compSummary"}
    (REP_DIR / "global_erc_sch.json").write_text(json.dumps(erc, ensure_ascii=False, indent=2), encoding="utf-8")
    (REP_DIR / "sch_build_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== GLOBAL ERC SUMMARY ===", flush=True)
    print(json.dumps(summary["global_erc"], ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
