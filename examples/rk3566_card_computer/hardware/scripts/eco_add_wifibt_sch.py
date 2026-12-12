#!/usr/bin/env python3
"""Non-destructive Schematic ECO: Add AP6256 (C5248079) Wi-Fi 5 + Bluetooth 5.0 + U.FL IPEX (C88374)
to RK3566 Card Computer (Page 2 unlocks SDMMC1/UART1_RTS/CTS/WAKE; Page 4 adds AP6256 circuit).
Preserves ALL 125 existing component UniqueIds so Update-PCB-from-Schematic touches ZERO existing routes!
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"
PREV_DIR = Path(__file__).resolve().parents[1] / "previews"

P2_UNLOCK_MAP = {
    "GPIO2_A3_u": "SDMMC1_D0",
    "GPIO2_A4_u": "SDMMC1_D1",
    "GPIO2_A5_u": "SDMMC1_D2",
    "GPIO2_A6_u": "SDMMC1_D3",
    "GPIO2_A7_u": "SDMMC1_CMD",
    "GPIO2_B0_d": "SDMMC1_CLK",
    "GPIO2_B1_d": "WIFI_HOST_WAKE",
    "GPIO2_B5_u": "UART1_RTSn",
    "GPIO2_B6_u": "UART1_CTSn",
    "GPIO2_C0_d": "BT_WAKE_HOST",
    "GPIO2_C1_d": "BT_HOST_WAKE",
}

AP6256_PIN_NETS = {
    "1": "GND",
    "2": "WL_RF_IN",
    "3": "GND",
    "6": "BT_HOST_WAKE",
    "7": "BT_WAKE_HOST",
    "9": "VCC3V3_SYS",
    "12": "WIFI_REG_ON",
    "13": "WIFI_HOST_WAKE",
    "14": "SDMMC1_D2",
    "15": "SDMMC1_D3",
    "16": "SDMMC1_CMD",
    "17": "SDMMC1_CLK",
    "18": "SDMMC1_D0",
    "19": "SDMMC1_D1",
    "20": "GND",
    "21": "WL_LDO_SW",
    "22": "VCC_1V8",
    "23": "WL_LDO_IN",
    "24": "CLK32K_IN",
    "31": "GND",
    "33": "GND",
    "34": "BT_REG_ON",
    "36": "GND",
    "41": "UART1_CTSn",
    "42": "UART1_RX",
    "43": "UART1_TX",
    "44": "UART1_RTSn",
}

# 2-pin passives: (ref, lcsc, x, y, rot, p1_net, p1_kind, p2_net, p2_kind)
# For rot=90: upper pin=p1, lower pin=p2. For rot=0: left pin=p1, right pin=p2.
PASSIVES = [
    ("R_WL_RF",    "C21189", 1850, 1140, 0,  "WL_RF_ANT",   "Label", "WL_RF_IN",  "Label"),
    ("L_WL",       "C408335",1760,  540, 0,  "WL_LDO_SW",   "Label", "WL_LDO_IN", "Label"),
    ("C_WL_LDO",   "C19666", 1880,  540, 90, "WL_LDO_IN",   "Label", "GND",       "Ground"),
    ("C_WL_VBAT1", "C19702", 1740,  960, 90, "VCC3V3_SYS",  "Power", "GND",       "Ground"),
    ("C_WL_VBAT2", "C14663", 1820,  960, 90, "VCC3V3_SYS",  "Power", "GND",       "Ground"),
    ("C_WL_IO",    "C14663", 1820,  760, 90, "VCC_1V8",     "Power", "GND",       "Ground"),
    ("R_WL_ON",    "C25804", 2360,  960, 90, "WIFI_REG_ON", "Label", "GND",       "Ground"),
    ("R_BT_ON",    "C25804", 2440,  960, 90, "BT_REG_ON",   "Label", "GND",       "Ground"),
]


def main() -> int:
    js = f"""
const p2Unlock = {json.dumps(P2_UNLOCK_MAP)};
const apPinNets = {json.dumps(AP6256_PIN_NETS)};
const passives = {json.dumps(PASSIVES)};

const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const sysLib = await eda.lib_LibrariesList.getSystemLibraryUuid();

async function getDev(lcsc) {{
  let dev = await eda.lib_Device.getByLcscIds(lcsc, sysLib).catch(()=>null);
  if (Array.isArray(dev)) dev = dev[0];
  if (!dev) {{
    const items = await eda.lib_Device.search(lcsc, undefined, undefined, undefined, 5, 1).catch(()=>[]);
    dev = (items || []).find(x => x.supplierId === lcsc) || (items || [])[0];
  }}
  return dev;
}}

// === 1. Page 2: Unlock 11 SDMMC1 / UART1_RTS/CTS / WAKE pins on U1 Bank 5 ===
const tab2 = await eda.dmt_EditorControl.openDocument(pages[1].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab2).catch(()=>{{}});
await new Promise(r => setTimeout(r, 300));
const comps2 = await eda.sch_PrimitiveComponent.getAll(undefined, false);
let p2Wired = 0;
for (const c of comps2) {{
  if (String(c.getState_Designator ? c.getState_Designator() : '') !== 'U1') continue;
  const ps = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
  for (const p of ps) {{
    const nm = String(p.getState_PinName ? p.getState_PinName() : '');
    const net = p2Unlock[nm];
    if (!net) continue;
    if (p.setState_NoConnected) p.setState_NoConnected(false);
    await p.done();
    const px = p.getState_X(), py = p.getState_Y();
    await eda.sch_PrimitiveWire.create([[px, py, px + 40, py]]);
    await eda.sch_PrimitiveAttribute.createNetLabel(px + 40, py, net);
    p2Wired++;
  }}
}}
await eda.sch_Document.save();
const ov2 = await eda.sch_Document.checkComponentOverlaps().catch(()=>({{}}));

// === 2. Page 4: Add AP6256 + U.FL IPEX + 8 support passives in clean right-hand zone ===
const tab4 = await eda.dmt_EditorControl.openDocument(pages[3].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab4).catch(()=>{{}});
await new Promise(r => setTimeout(r, 300));

const existing4 = await eda.sch_PrimitiveComponent.getAll(undefined, false);
const exDes = new Set(existing4.map(c => String(c.getState_Designator ? c.getState_Designator() : '')));

let added = 0;
const errs = [];

// 2a. U_WIFI (AP6256 C5248079) at (2080, 820)
if (!exDes.has('U_WIFI')) {{
  const devW = await getDev('C5248079');
  if (!devW) {{ errs.push('AP6256 C5248079 not found'); }}
  else {{
    const cw = await eda.sch_PrimitiveComponent.create(devW, 2080, 820, undefined, 0, false, true, true);
    cw.setState_Designator('U_WIFI');
    await cw.done();
    const wpins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cw.getState_PrimitiveId())) || [];
    for (const p of wpins) {{
      const pnum = String(p.getState_PinNumber ? p.getState_PinNumber() : '');
      const net = apPinNets[pnum];
      const px = p.getState_X(), py = p.getState_Y();
      if (!net) {{
        if (p.setState_NoConnected) p.setState_NoConnected(true);
        await p.done();
      }} else {{
        if (p.setState_NoConnected) p.setState_NoConnected(false);
        await p.done();
        const dir = px < 2080 ? -1 : 1;
        const ex = px + dir * 45;
        await eda.sch_PrimitiveWire.create([[px, py, ex, py]]);
        await eda.sch_PrimitiveAttribute.createNetLabel(ex, py, net);
      }}
    }}
    added++;
  }}
}}

// 2b. J_ANT (U.FL-R-SMT-1(80) C88374) at (1720, 1140)
if (!exDes.has('J_ANT')) {{
  const devA = await getDev('C88374');
  if (!devA) {{ errs.push('IPEX C88374 not found'); }}
  else {{
    const ca = await eda.sch_PrimitiveComponent.create(devA, 1720, 1140, undefined, 0, false, true, true);
    ca.setState_Designator('J_ANT');
    await ca.done();
    const apins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(ca.getState_PrimitiveId())) || [];
    for (const p of apins) {{
      const pnum = String(p.getState_PinNumber ? p.getState_PinNumber() : '');
      const px = p.getState_X(), py = p.getState_Y();
      if (pnum === '1') {{
        await eda.sch_PrimitiveWire.create([[px, py, px, py - 25]]);
        await eda.sch_PrimitiveAttribute.createNetLabel(px, py - 25, 'WL_RF_ANT');
      }} else {{
        const dir = px < 1720 ? -1 : 1;
        await eda.sch_PrimitiveWire.create([[px, py, px + dir * 25, py]]);
        await eda.sch_PrimitiveAttribute.createNetLabel(px + dir * 25, py, 'GND');
      }}
    }}
    added++;
  }}
}}

// 2c. 8 support passives
for (const [ref, lcsc, x, y, rot, n1, k1, n2, k2] of passives) {{
  if (exDes.has(ref)) continue;
  const dev = await getDev(lcsc);
  if (!dev) {{ errs.push('Missing ' + lcsc + ' for ' + ref); continue; }}
  const comp = await eda.sch_PrimitiveComponent.create(dev, x, y, undefined, rot, false, true, true);
  comp.setState_Designator(ref);
  await comp.done();
  const pins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(comp.getState_PrimitiveId())) || [];
  if (rot === 90) {{
    const s = [...pins].sort((a, b) => b.getState_Y() - a.getState_Y());
    const pTop = s[0], pBot = s[s.length - 1];
    const tx = pTop.getState_X(), ty = pTop.getState_Y();
    const bx = pBot.getState_X(), by = pBot.getState_Y();
    await eda.sch_PrimitiveWire.create([[tx, ty, tx, ty + 20]]);
    if (k1 === 'Power') await eda.sch_PrimitiveComponent.createNetFlag('Power', n1, tx, ty + 20, 0, false);
    else if (k1 === 'Ground') await eda.sch_PrimitiveComponent.createNetFlag('Ground', n1, tx, ty + 20, 0, false);
    else await eda.sch_PrimitiveAttribute.createNetLabel(tx, ty + 20, n1);

    await eda.sch_PrimitiveWire.create([[bx, by, bx, by - 20]]);
    if (k2 === 'Ground') await eda.sch_PrimitiveComponent.createNetFlag('Ground', n2, bx, by - 20, 0, false);
    else if (k2 === 'Power') await eda.sch_PrimitiveComponent.createNetFlag('Power', n2, bx, by - 20, 0, false);
    else await eda.sch_PrimitiveAttribute.createNetLabel(bx, by - 20, n2);
  }} else {{
    const s = [...pins].sort((a, b) => a.getState_X() - b.getState_X());
    const pL = s[0], pR = s[s.length - 1];
    const lx = pL.getState_X(), ly = pL.getState_Y();
    const rx = pR.getState_X(), ry = pR.getState_Y();
    await eda.sch_PrimitiveWire.create([[lx, ly, lx - 25, ly]]);
    await eda.sch_PrimitiveAttribute.createNetLabel(lx - 25, ly, n1);
    await eda.sch_PrimitiveWire.create([[rx, ry, rx + 25, ry]]);
    await eda.sch_PrimitiveAttribute.createNetLabel(rx + 25, ry, n2);
  }}
  added++;
}}

// 2d. Functional zone box & title around Wi-Fi/BT block on Page 4
await eda.sch_PrimitiveRectangle.create(1620, 1240, 930, 820, 0, 0, 0).catch(()=>{{}});
await eda.sch_PrimitiveText.create(1640, 1220, '板载双频 Wi-Fi 5 + 蓝牙 5.0 模组 (AP6256 + IPEX 50Ω RF)', 0, undefined, 16).catch(()=>{{}});

await eda.sch_Document.save();
const ov4 = await eda.sch_Document.checkComponentOverlaps().catch(()=>({{}}));

// === 3. Global Schematic ERC Check ===
const ercPassed = await eda.sch_Drc.check(true, false);
const ercDetails = await eda.sch_Drc.check(true, true);
return {{
  p2Wired, added, errs,
  ov2: (ov2 && ov2.overlaps ? ov2.overlaps.length : 0),
  ov4: (ov4 && ov4.overlaps ? ov4.overlaps.length : 0),
  ercPassed,
  ercDetails: Array.isArray(ercDetails) ? ercDetails.slice(0, 15) : ercDetails,
}};
"""
    r = invoke_js_body(SESSION, js, timeout_ms=120000)
    if not r.get("ok"):
        print("JS ERROR:", r)
        return 1
    res = r["parsed"]["value"]
    (REP_DIR / "eco_wifibt_sch_erc.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ercPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
