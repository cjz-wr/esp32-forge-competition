#!/usr/bin/env python3
"""3-second check of why PMIC_INT_L, UART2_RX, and HDMI_TX_CLKN ok_s exited in <1.8s."""
from __future__ import annotations
import json, math, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const lines = (await eda.pcb_PrimitiveLine.getAll()).filter(l => ['PMIC_INT_L', 'UART2_RX', 'HDMI_TX_CLKP'].includes(String(l.getState_Net()||''))).map(l => ({
  id: l.getState_PrimitiveId(), net: l.getState_Net(), L: l.getState_Layer(),
  x1: Math.round(l.getState_StartX()*10)/10, y1: Math.round(l.getState_StartY()*10)/10,
  x2: Math.round(l.getState_EndX()*10)/10, y2: Math.round(l.getState_EndY()*10)/10
}));
const vias = (await eda.pcb_PrimitiveVia.getAll()).filter(v => ['PMIC_INT_L', 'UART2_RX', 'HDMI_TX_CLKP'].includes(String(v.getState_Net()||''))).map(v => ({
  net: v.getState_Net(), x: Math.round(v.getState_X()*10)/10, y: Math.round(v.getState_Y()*10)/10
}));
const pads = (await eda.pcb_PrimitivePad.getAll()).filter(p => ['PMIC_INT_L', 'UART2_RX', 'HDMI_TX_CLKP'].includes(String(p.getState_Net()||''))).map(p => ({
  net: p.getState_Net(), num: p.getState_PadNumber(), x: Math.round(p.getState_X()*10)/10, y: Math.round(p.getState_Y()*10)/10
}));
// Check all tracks near (2150..2350, 1440..1540) on L16/L17/L2
const allL = (await eda.pcb_PrimitiveLine.getAll()).filter(l => [1,2,16,17].includes(l.getState_Layer()));
const l2OpenX = [];
for (let x = 2850; x <= 3460; x += 12) {
  let ok = true;
  for (const l of allL) {
    if (l.getState_Layer() !== 2) continue;
    const x1 = l.getState_StartX(), y1 = l.getState_StartY(), x2 = l.getState_EndX(), y2 = l.getState_EndY();
    if (Math.max(y1,y2) < 1510 || Math.min(y1,y2) > 2890) continue;
    if (Math.min(x1,x2) - 10 <= x && x <= Math.max(x1,x2) + 10) { ok = false; break; }
  }
  if (ok) l2OpenX.push(x);
}
return { lines, vias, pads, l2OpenX };
"""
r = invoke_js_body(SESSION, js, timeout_ms=60000)["parsed"]["value"]
print("L2 fully open X columns (y=1510..2890):", r["l2OpenX"])
print("PADS:", r["pads"])
print("VIAS:", r["vias"])
for net in ("PMIC_INT_L", "UART2_RX"):
    ls = [l for l in r["lines"] if l["net"] == net]
    print(f"\n{net} lines ({len(ls)}):")
    for l in ls:
        if 1950 <= l["x1"] <= 2120 or 1950 <= l["x2"] <= 2120:
            print(" ", l)
