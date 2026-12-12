#!/usr/bin/env python3
"""Polish the final 18 dense silkscreen labels + add crisp Top Silkscreen board & port legends, verify DRC=0."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

HIDE_PASSIVES = [
    "C_32K1", "C_3V3_O2", "C_IMG0V9", "C_LDO1", "C_LDO2", "C_LOG", "C_PMIN",
    "R_DDR_F1", "R_EXTEN", "R_I2C0_D", "R_INT", "R_VDC1", "R_ZQ_DR", "R_ZQ_SOC",
]

# Clean explicit placements for the 4 key components (U_PMIC, U_CPU_BUCK, L_GPU, Y_24M)
EXPLICIT_4 = {
    "U_PMIC":     {"x": 2220, "y": 920,  "rot": 0, "fs": 26, "lw": 4.8},
    "U_CPU_BUCK": {"x": 1680, "y": 1150, "rot": 0, "fs": 22, "lw": 4.5},
    "L_GPU":      {"x": 2120, "y": 1355, "rot": 0, "fs": 22, "lw": 4.5},
    "Y_24M":      {"x": 2365, "y": 1520, "rot": 0, "fs": 24, "lw": 4.5},
}

LEGENDS = [
    ("RK3566 CARD COMPUTER v1.0", 520, 2220, 48, 7.0),
    ("6L | 2GB LPDDR4X | 16GB eMMC", 520, 2135, 32, 5.0),
    ("TF CARD", 3020, 2740, 38, 5.5),
    ("USB2.0 x4", 3420, 1550, 38, 5.5),
    ("EXP1: BT/SDIO/I2C", 2250, 305, 30, 4.8),
    ("EXP2: HDMI/GPIO", 3040, 305, 30, 4.8),
]

js = f"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});

const hideSet = new Set({json.dumps(HIDE_PASSIVES)});
const explicit = {json.dumps(EXPLICIT_4)};
const legends = {json.dumps(LEGENDS)};

const allAttrs = (await eda.pcb_PrimitiveAttribute.getAll().catch(()=>[])) || [];
let hidden = 0, placed4 = 0;
let attrMethods = [];
for (const a of allAttrs) {{
  if (String(a.getState_Key ? a.getState_Key() : '') !== 'Designator') continue;
  const val = String(a.getState_Value ? a.getState_Value() : '');
  if (!attrMethods.length) {{
    attrMethods = Object.getOwnPropertyNames(Object.getPrototypeOf(a)).filter(k => /show|vis|val|hide|layer|font/i.test(k));
  }}
  if (hideSet.has(val)) {{
    if (a.setState_ShowValue) a.setState_ShowValue(false);
    else if (a.setState_ValueVisible) a.setState_ValueVisible(false);
    else if (a.setState_Visible) a.setState_Visible(false);
    else if (a.setState_ShowKeyAndValue) a.setState_ShowKeyAndValue(false, false);
    if (a.done) await a.done();
    hidden++;
  }} else if (explicit[val]) {{
    const p = explicit[val];
    if (a.setState_FontSize) a.setState_FontSize(p.fs);
    if (a.setState_LineWidth) a.setState_LineWidth(p.lw);
    if (a.setState_Rotation) a.setState_Rotation(p.rot);
    if (a.setState_AlignMode) a.setState_AlignMode(4);
    if (a.setState_X) a.setState_X(p.x);
    if (a.setState_Y) a.setState_Y(p.y);
    if (a.done) await a.done();
    placed4++;
  }}
}}

// Check pcb_PrimitiveString.create signature: (layer, x, y, text, fontName?, fontSize?, lineWidth?, alignMode?, rotation?, ...)
const oldStrs = (await eda.pcb_PrimitiveString.getAll().catch(()=>[])) || [];
if (oldStrs.length) {{
  await eda.pcb_PrimitiveString.delete(oldStrs.map(s => s.getState_PrimitiveId())).catch(()=>{{}});
}}
let legendOk = 0;
const strErrs = [];
for (const [txt, lx, ly, fs, lw] of legends) {{
  try {{
    const r = await eda.pcb_PrimitiveString.create(3, lx, ly, txt, '', fs, lw, 4, 0);
    if (r) legendOk++;
  }} catch (e) {{
    try {{
      const r2 = await eda.pcb_PrimitiveString.create(3, lx, ly, txt);
      if (r2) {{
        if (r2.setState_FontSize) r2.setState_FontSize(fs);
        if (r2.setState_LineWidth) r2.setState_LineWidth(lw);
        if (r2.done) await r2.done();
        legendOk++;
      }}
    }} catch (e2) {{
      strErrs.push(String(e2));
    }}
  }}
}}

await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
return {{ hidden, placed4, legendOk, drcPassed, attrMethods, strErrs }};
"""
res = invoke_js_body(SESSION, js, timeout_ms=90000)["parsed"]["value"]
print(json.dumps(res, ensure_ascii=False, indent=2))
