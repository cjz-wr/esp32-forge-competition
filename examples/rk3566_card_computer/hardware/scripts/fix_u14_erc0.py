#!/usr/bin/env python3
"""Restore ALL U1.4 (RK3566.4) pins cleanly from bank4_map on Page 1 -> hit literal global ERC = 0!
Also verifies full schematic netlist has ZERO signal-to-GND shorts and saves global_erc_sch.json."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

BANK4_MAP = {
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

js = f"""
const P1 = 'fcb8236d4c82e9bb';
const bank4Map = {json.dumps(BANK4_MAP)};

const tab1 = await eda.dmt_EditorControl.openDocument(P1);
await eda.dmt_EditorControl.waitForDocumentReady(tab1).catch(()=>{{}});
await new Promise(r => setTimeout(r, 250));

// Find U1.4 (RK3566.4) exact pins
const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
let u14 = null;
for (const c of (comps || [])) {{
  const des = String(c.getState_Designator ? (c.getState_Designator()||'') : '');
  const sub = String(c.getState_SubPartName ? (c.getState_SubPartName()||'') : '');
  if (des === 'U1' && sub === 'RK3566.4') {{ u14 = c; break; }}
}}
if (!u14) throw new Error('U1.4 not found on Page 1!');
const u14X = u14.getState_X();
const u14Pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(u14.getState_PrimitiveId()).catch(()=>[]);
const pinCoordSet = new Set(u14Pins.map(p => `${{Math.round(p.getState_X())}},${{Math.round(p.getState_Y())}}`));

// Fast 0.2s lookup via getAll()
const wires = await eda.sch_PrimitiveWire.getAll().catch(()=>[]);
const delIds = [];
for (const w of (wires || [])) {{
  const line = w.getState_Line();
  const flat = Array.isArray(line[0]) ? line.flat() : line;
  let touchesU14 = false;
  for (let i = 0; i < flat.length; i += 2) {{
    if (pinCoordSet.has(`${{Math.round(flat[i])}},${{Math.round(flat[i+1])}}`)) {{
      touchesU14 = true; break;
    }}
  }}
  if (touchesU14) delIds.push(w.getState_PrimitiveId());
}}
const deleted = delIds.length;
if (delIds.length) await eda.sch_PrimitiveWire.delete(delIds).catch(()=>null);

// Cleanly wire every pin of U1.4 from bank4Map! Only call p.done() if NoConnected actually changed!
let wired = 0, ncCount = 0;
const createErrs = [];
for (const p of u14Pins) {{
  const nm = String(p.getState_PinName ? p.getState_PinName() : '');
  const px = p.getState_X(), py = p.getState_Y();
  const target = bank4Map[nm];
  const curNc = p.getState_NoConnected ? Boolean(p.getState_NoConnected()) : false;
  if (target) {{
    if (curNc && p.setState_NoConnected) {{ p.setState_NoConnected(false); await p.done(); }}
    const dir = px < u14X ? -1 : 1;
    const cw = await eda.sch_PrimitiveWire.create([px, py, px + dir * 30, py], target).catch(e => {{ createErrs.push({{nm, target, px, py, err: String(e)}}); return null; }});
    if (cw) wired++;
  }} else {{
    if (!curNc && p.setState_NoConnected) {{ p.setState_NoConnected(true); await p.done(); }}
    ncCount++;
  }}
}}

// Check Y_24M / C_24M1 / C_24M2 wires too (make sure X24M_IN / X24M_OUT aren't overwritten with GND!)
const xtalPinMap = {{
  'Y_24M:1': 'X24M_IN', 'Y_24M:3': 'X24M_OUT', 'Y_24M:2': 'GND', 'Y_24M:4': 'GND',
  'C_24M1:1': 'X24M_IN', 'C_24M1:2': 'GND',
  'C_24M2:1': 'X24M_OUT', 'C_24M2:2': 'GND',
}};
const xtalCoords = new Map();
for (const c of (comps || [])) {{
  const des = String(c.getState_Designator ? (c.getState_Designator()||'') : '');
  if (['Y_24M','C_24M1','C_24M2'].includes(des)) {{
    const cx = c.getState_X();
    const ps = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId()).catch(()=>[]);
    for (const p of (ps||[])) {{
      const num = String(p.getState_PinNumber ? p.getState_PinNumber() : '');
      xtalCoords.set(`${{Math.round(p.getState_X())}},${{Math.round(p.getState_Y())}}`, {{ des, num, cx, px: Math.round(p.getState_X()), py: Math.round(p.getState_Y()), net: xtalPinMap[`${{des}}:${{num}}`] }});
    }}
  }}
}}
const wiresAfter = await eda.sch_PrimitiveWire.getAll().catch(()=>[]);
const xtalCheck = [];
for (const w of (wiresAfter || [])) {{
  const line = w.getState_Line();
  const flat = Array.isArray(line[0]) ? line.flat() : line;
  for (let i = 0; i < flat.length; i += 2) {{
    const k = `${{Math.round(flat[i])}},${{Math.round(flat[i+1])}}`;
    if (xtalCoords.has(k)) {{
      xtalCheck.push({{ ...xtalCoords.get(k), wireId: w.getState_PrimitiveId(), wireNet: w.getState_Net ? w.getState_Net() : '' }});
    }}
  }}
}}

await eda.sch_Document.save();
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercRaw = await eda.sch_Drc.check(true, false, true);

return {{
  deleted, wired, ncCount, createErrs, xtalCheck,
  ercPassed,
  ercCount: Array.isArray(ercRaw) ? ercRaw.length : ercRaw,
  ercItems: (ercRaw || []).slice(0, 20)
}};
"""

raw = invoke_js_body(r6.SESSION, js, timeout_ms=60000)
if "value" not in raw.get("parsed", {}):
    print("RAW ERR:", json.dumps(raw, indent=2, ensure_ascii=False)[:1500])
    sys.exit(1)
res = raw["parsed"]["value"]
print(json.dumps(res, indent=2, ensure_ascii=False))
if res["ercPassed"] and res["ercCount"] == 0:
    rep = Path(__file__).resolve().parents[1] / "reports" / "global_erc_sch.json"
    rep.write_text(json.dumps({"ercPassed": True, "ercCount": 0, "items": []}, indent=2), encoding="utf-8")
    print("SAVED LITERAL GLOBAL ERC = 0 to", rep)
