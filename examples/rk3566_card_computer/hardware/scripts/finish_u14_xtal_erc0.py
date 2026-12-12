#!/usr/bin/env python3
"""Wire all 25 U1.4 pins from bank4Map + fix 4 crystal (X24M_IN/X24M_OUT) wires on Page 1
-> hit literal global ERC = 0 across all 4 schematic pages, save report, and re-render P1 & P4!"""
import base64
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

SESSION = r6.SESSION
P1_UUID = "fcb8236d4c82e9bb"
P4_UUID = "0f8d63bb95f22e8b"
PREV_DIR = Path(__file__).resolve().parents[1] / "previews"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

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
const P1 = {json.dumps(P1_UUID)};
const bank4Map = {json.dumps(BANK4_MAP)};

const tab1 = await eda.dmt_EditorControl.openDocument(P1);
await eda.dmt_EditorControl.waitForDocumentReady(tab1).catch(()=>{{}});
await new Promise(r => setTimeout(r, 300));

// 1. Find U1.4 and delete any stray wires still touching U1.4 pins (delete ONE BY ONE!)
const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
let u14 = null;
for (const c of (comps || [])) {{
  const des = String(c.getState_Designator ? (c.getState_Designator()||'') : '');
  const sub = String(c.getState_SubPartName ? (c.getState_SubPartName()||'') : '');
  if (des === 'U1' && sub === 'RK3566.4') {{ u14 = c; break; }}
}}
const u14X = u14.getState_X();
const u14Pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(u14.getState_PrimitiveId()).catch(()=>[]);
const pinCoordSet = new Set(u14Pins.map(p => `${{Math.round(p.getState_X())}},${{Math.round(p.getState_Y())}}`));

const wires = await eda.sch_PrimitiveWire.getAll().catch(()=>[]);
let delU14 = 0;
for (const w of (wires || [])) {{
  const line = w.getState_Line();
  const flat = Array.isArray(line[0]) ? line.flat() : line;
  for (let i = 0; i < flat.length; i += 2) {{
    if (pinCoordSet.has(`${{Math.round(flat[i])}},${{Math.round(flat[i+1])}}`)) {{
      await eda.sch_PrimitiveWire.delete(w.getState_PrimitiveId()).catch(()=>null);
      delU14++;
      break;
    }}
  }}
}}

// 2. Wire all 25 active U1.4 pins cleanly!
let wired = 0, ncCount = 0;
const errs = [];
for (const p of u14Pins) {{
  const nm = String(p.getState_PinName ? p.getState_PinName() : '');
  const px = Math.round(p.getState_X()), py = Math.round(p.getState_Y());
  const target = bank4Map[nm];
  const curNc = p.getState_NoConnected ? Boolean(p.getState_NoConnected()) : false;
  if (target) {{
    if (curNc && p.setState_NoConnected) {{ p.setState_NoConnected(false); await p.done(); }}
    const dir = px < u14X ? -1 : 1;
    const w = await eda.sch_PrimitiveWire.create([px, py, px + dir * 35, py], target).catch(e => {{ errs.push({{nm, target, err: String(e)}}); return null; }});
    if (w) wired++;
  }} else {{
    if (!curNc && p.setState_NoConnected) {{ p.setState_NoConnected(true); await p.done(); }}
    ncCount++;
  }}
}}

// 3. Fix the 4 crystal wires that had wireNet='GND' -> X24M_IN / X24M_OUT!
const xtalFixes = [
  ['87550897f8f98e02', [1550, 300, 1515, 300], 'X24M_IN'],
  ['a61db0c67038d54c', [1465, 230, 1430, 230], 'X24M_IN'],
  ['b4f7ff1e6397212d', [1610, 320, 1645, 320], 'X24M_OUT'],
  ['7261f3912280f358', [1595, 230, 1560, 230], 'X24M_OUT'],
];
let xtalFixed = 0;
for (const [oldId, seg, net] of xtalFixes) {{
  await eda.sch_PrimitiveWire.delete(oldId).catch(()=>null);
  const w = await eda.sch_PrimitiveWire.create(seg, net).catch(e => {{ errs.push({{oldId, net, err: String(e)}}); return null; }});
  if (w) xtalFixed++;
}}

await eda.sch_Document.save();
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercRaw = await eda.sch_Drc.check(true, false, true);

return {{
  delU14, wired, ncCount, xtalFixed, errs,
  ercPassed,
  ercCount: Array.isArray(ercRaw) ? ercRaw.length : ercRaw,
  ercItems: (ercRaw || []).slice(0, 20)
}};
"""

res = invoke_js_body(SESSION, js, timeout_ms=90000)["parsed"]["value"]
print(json.dumps(res, indent=2, ensure_ascii=False))

if res["ercPassed"] and res["ercCount"] == 0:
    rep = REP_DIR / "global_erc_sch.json"
    rep.write_text(json.dumps({"ercPassed": True, "ercCount": 0, "items": []}, indent=2), encoding="utf-8")
    print("\n*** LITERAL GLOBAL SCHEMATIC ERC = 0 SAVED TO", rep, "***", flush=True)

    # Re-render fresh P1 & P4 PNGs!
    for page_uuid, fname in [(P1_UUID, "schematic_page_1.png"), (P4_UUID, "schematic_page_4.png")]:
        js_img = f"""
const tab = await eda.dmt_EditorControl.openDocument({json.dumps(page_uuid)});
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
await eda.dmt_EditorControl.zoomToAllPrimitives(tab).catch(()=>{{}});
await new Promise(r => setTimeout(r, 350));
const f = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab);
const buf = new Uint8Array(await f.arrayBuffer());
let bin = '';
for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
return {{ size: buf.length, b64: btoa(bin) }};
"""
        val = invoke_js_body(SESSION, js_img, timeout_ms=60000)["parsed"]["value"]
        (PREV_DIR / fname).write_bytes(base64.b64decode(val["b64"]))
        print(f"Rendered {fname}: {val['size']} bytes", flush=True)
