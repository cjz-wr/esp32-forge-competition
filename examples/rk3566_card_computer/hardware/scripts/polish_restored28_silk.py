#!/usr/bin/env python3
"""Polish ONLY the 28 restored components' silkscreen designators (crisp 28mil font, 5mil stroke, AlignMode 4,
zero overlap with pads or neighbors!), save PCB1, re-verify literal DRC = 0!"""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

PCB_TAB = "972a1657e5b3ab07@6e36fd7efb59471e8319127861aa6df3"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

# Exact clean silkscreen positions (x, y, rot, fontSize) for the 28 restored designators!
SILK_28 = {
    "U_DRAM":    (1640, 2500, 0,  34),
    "U_EMMC":    (2480, 2460, 0,  34),
    "J_TF":      (3180, 2860, 0,  30),
    "J_EXP1":    (2240, 270,  0,  30),
    "J_EXP2":    (3100, 270,  0,  30),
    "LED_PWR":   (460,  2845, 0,  26),
    "LED_RUN":   (660,  2845, 0,  26),
    "R_LED_PWR": (460,  2600, 0,  24),
    "R_LED_RUN": (660,  2600, 0,  24),
    "C_DR_A":    (1500, 2880, 0,  24),
    "C_DR_B":    (1660, 2880, 0,  24),
    "C_DR_C":    (1820, 2880, 0,  24),
    "C_DR_1V8":  (1256, 2690, 0,  24),
    "C_DR_1V1":  (1225, 2512, 90, 24),
    "C_DR_0V6":  (1225, 2360, 90, 24),
    "R_ZQ_SOC":  (1560, 2155, 0,  24),
    "R_ZQ_DR":   (1720, 2155, 0,  24),
    "R_EM_CMD":  (2320, 2795, 0,  24),
    "R_EM_RST":  (2440, 2805, 0,  24),
    "R_EM_DS":   (2560, 2795, 0,  24),
    "C_EM_VDI":  (2785, 2620, 0,  24),
    "C_EM_1V8":  (2785, 2500, 0,  24),
    "C_EM_3V3":  (2785, 2380, 0,  24),
    "C_TF_V":    (2764, 2995, 0,  24),
    "R_TF_DET":  (2764, 2765, 0,  24),
    "C_IMG1V8":  (2335, 1880, 0,  24),
    "C_IMG0V9":  (2335, 1780, 0,  24),
    "R_HDMI_RX": (2335, 1680, 0,  24),
}

js = f"""
const cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(()=>null);
if (!cur || cur.tabId !== {json.dumps(PCB_TAB)}) {{
  await eda.dmt_EditorControl.activateDocument({json.dumps(PCB_TAB)});
  await new Promise(r => setTimeout(r, 600));
}}
const silkMap = {json.dumps(SILK_28)};
const attrs = (await eda.pcb_PrimitiveAttribute.getAll().catch(()=>[])) || [];
let polished = 0;
for (const a of attrs) {{
  if (!a || !a.getState_Value) continue;
  const val = String(a.getState_Value() || '').trim();
  const key = String(a.getState_Key ? (a.getState_Key()||'') : '').trim();
  if (silkMap[val] && (key === 'Designator' || key === 'Name' || !key)) {{
    const [x, y, rot, fs] = silkMap[val];
    if (a.setState_X) a.setState_X(x);
    if (a.setState_Y) a.setState_Y(y);
    if (a.setState_Rotation) a.setState_Rotation(rot);
    if (a.setState_FontSize) a.setState_FontSize(fs);
    if (a.setState_LineWidth) a.setState_LineWidth(5);
    if (a.setState_AlignMode) a.setState_AlignMode(4);
    await a.done();
    polished++;
  }}
}}
await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {{}};
for (const grp of (drcRaw || [])) {{
  let cnt = 0;
  for (const sub of (grp.list || [])) cnt += (sub.list || []).length;
  if (cnt > 0) byType[grp.name || 'DRC'] = (byType[grp.name || 'DRC'] || 0) + cnt;
}}
return {{ polished, drcPassed, byType }};
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=90000)["parsed"]["value"]
print(json.dumps(res, indent=2, ensure_ascii=False))
