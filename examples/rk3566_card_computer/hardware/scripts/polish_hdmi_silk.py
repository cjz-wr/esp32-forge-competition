#!/usr/bin/env python3
"""Polish silkscreen for all 8 new HDMI 2.0 components + relocate v1.2 board title to wide-open bottom-left pocket, verify DRC=0."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

SESSION = r6.SESSION

HDMI_SILK = {
    "J_HDMI":   {"x": 1465, "y": 3165, "rot": 0, "fs": 28, "lw": 5.0},
    "U_ESD1":   {"x": 1625, "y": 2970, "rot": 0, "fs": 22, "lw": 4.5},
    "U_ESD2":   {"x": 2005, "y": 2970, "rot": 0, "fs": 22, "lw": 4.5},
    "C_HDMI5V": {"x": 2230, "y": 3295, "rot": 0, "fs": 22, "lw": 4.5},
    "D_HDMI5V": {"x": 2435, "y": 3190, "rot": 0, "fs": 22, "lw": 4.5},
    "R_HD_HPD": {"x": 2435, "y": 3070, "rot": 0, "fs": 22, "lw": 4.5},
    "R_HD_SCL": {"x": 2435, "y": 3015, "rot": 0, "fs": 22, "lw": 4.5},
    "R_HD_SDA": {"x": 2435, "y": 2960, "rot": 0, "fs": 22, "lw": 4.5},
}

LEGENDS = [
    ("RK3566 CARD COMPUTER", 480, 645, 40, 6.2),
    ("v1.2 | 6L | LPDDR4X | eMMC", 480, 575, 28, 4.8),
    ("GbE | WiFi5/BT5 | HDMI 2.0", 480, 515, 28, 4.8),
    ("HDMI 2.0", 1465, 3230, 34, 5.5),
    ("AP6256 WiFi5/BT5", 560, 2065, 24, 4.5),
    ("ANT", 185, 2170, 26, 4.8),
    ("TF CARD", 3020, 2740, 38, 5.5),
    ("USB2.0 x4", 3150, 1550, 34, 5.2),
    ("EXP1: BT/SDIO/I2C", 2250, 305, 30, 4.8),
    ("EXP2: HDMI/GPIO", 3040, 305, 30, 4.8),
]

js = f"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});

const hdmiSilk = {json.dumps(HDMI_SILK)};
const legends = {json.dumps(LEGENDS)};

const allAttrs = (await eda.pcb_PrimitiveAttribute.getAll().catch(()=>[])) || [];
let applied = 0;
for (const a of allAttrs) {{
  if (String(a.getState_Key ? a.getState_Key() : '') !== 'Designator') continue;
  const val = String(a.getState_Value ? a.getState_Value() : '');
  const p = hdmiSilk[val];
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
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {{}};
for (const grp of (drcRaw || [])) {{
  byType[grp.name || 'DRC'] = grp.count !== undefined ? grp.count : (grp.list ? grp.list.length : 1);
}}
return {{
  applied, legendOk, drcPassed, byType,
  totalComps: (await eda.pcb_PrimitiveComponent.getAll()).length,
  totalLines: (await eda.pcb_PrimitiveLine.getAll()).length,
  totalVias: (await eda.pcb_PrimitiveVia.getAll()).length,
  totalPours: (await eda.pcb_PrimitivePour.getAll()).length,
}};
"""
res = invoke_js_body(SESSION, js, timeout_ms=90000)["parsed"]["value"]
(r6.REP_DIR / "final_drc_zero_verified.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(res, ensure_ascii=False, indent=2))
sys.exit(0 if res.get("drcPassed") else 1)
