#!/usr/bin/env python3
"""Polish silkscreen for the 10 new Wi-Fi/BT parts + relocate board title cleanly to open top-center pocket, verify DRC=0."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"

# Clean explicit AlignMode(4) placements for all 10 new Wi-Fi/BT components!
WIFI_SILK = {
    "U_WIFI":     {"x": 560, "y": 2120, "rot": 0, "fs": 34, "lw": 5.5},
    "J_ANT":      {"x": 185, "y": 2345, "rot": 0, "fs": 26, "lw": 4.8},
    "R_WL_RF":    {"x": 260, "y": 2205, "rot": 0, "fs": 22, "lw": 4.5},
    "C_WL_VBAT1": {"x": 145, "y": 2004, "rot": 0, "fs": 22, "lw": 4.5},
    "C_WL_VBAT2": {"x": 145, "y": 1890, "rot": 0, "fs": 22, "lw": 4.5},
    "R_WL_ON":    {"x": 380, "y": 1730, "rot": 0, "fs": 22, "lw": 4.5},
    "C_WL_IO":    {"x": 510, "y": 1735, "rot": 0, "fs": 22, "lw": 4.5},
    "L_WL":       {"x": 690, "y": 1640, "rot": 0, "fs": 24, "lw": 4.5},
    "C_WL_LDO":   {"x": 770, "y": 1855, "rot": 0, "fs": 22, "lw": 4.5},
    "R_BT_ON":    {"x": 737, "y": 2490, "rot": 0, "fs": 22, "lw": 4.5},
}

# Crisp static Top Silkscreen legends in 100% open blue pockets!
LEGENDS = [
    ("RK3566 CARD COMPUTER v1.1", 1980, 3190, 48, 7.0),
    ("6L | 2GB LPDDR4X | 16GB eMMC | WiFi5+BT5", 1980, 3110, 30, 4.8),
    ("AP6256 WiFi5/BT5", 560, 2065, 24, 4.5),
    ("ANT", 185, 2170, 26, 4.8),
    ("TF CARD", 3020, 2740, 38, 5.5),
    ("USB2.0 x4", 3420, 1550, 38, 5.5),
    ("EXP1: BT/SDIO/I2C", 2250, 305, 30, 4.8),
    ("EXP2: HDMI/GPIO", 3040, 305, 30, 4.8),
]

js = f"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});

const wifiSilk = {json.dumps(WIFI_SILK)};
const legends = {json.dumps(LEGENDS)};

const allAttrs = (await eda.pcb_PrimitiveAttribute.getAll().catch(()=>[])) || [];
let applied = 0;
for (const a of allAttrs) {{
  if (String(a.getState_Key ? a.getState_Key() : '') !== 'Designator') continue;
  const val = String(a.getState_Value ? a.getState_Value() : '');
  const p = wifiSilk[val];
  if (!p) continue;
  if (a.setState_ValueVisible) a.setState_ValueVisible(true);
  if (a.setState_FontSize) a.setState_FontSize(p.fs);
  if (a.setState_LineWidth) a.setState_LineWidth(p.lw);
  if (a.setState_Rotation) a.setState_Rotation(p.rot);
  if (a.setState_AlignMode) a.setState_AlignMode(4);
  if (a.setState_X) a.setState_X(p.x);
  if (a.setState_Y) a.setState_Y(p.y);
  if (a.done) await a.done();
  applied++;
}}

const oldStrs = (await eda.pcb_PrimitiveString.getAll().catch(()=>[])) || [];
if (oldStrs.length) {{
  await eda.pcb_PrimitiveString.delete(oldStrs.map(s => s.getState_PrimitiveId())).catch(()=>{{}});
}}
let legendOk = 0;
for (const [txt, lx, ly, fs, lw] of legends) {{
  const r = await eda.pcb_PrimitiveString.create(3, lx, ly, txt, '', fs, lw, 4, 0).catch(()=>null);
  if (r) legendOk++;
}}

await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
return {{ applied, legendOk, drcPassed }};
"""
res = invoke_js_body(SESSION, js, timeout_ms=90000)["parsed"]["value"]
print(json.dumps(res, ensure_ascii=False, indent=2))
