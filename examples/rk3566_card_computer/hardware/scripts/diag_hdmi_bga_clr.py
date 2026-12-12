#!/usr/bin/env python3
import json, math, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

SESSION = r6.SESSION

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const clrList = [];
for (const g of (drcRaw || [])) {
  if (g.name !== 'Connection Error') {
    for (const s of (g.list || []).slice(0, 20)) {
      clrList.push({ g: g.name, name: s.name, objs: (s.list || []).slice(0, 3).map(o => ({ desc: o.errorObjDescription || o.description || o.msg || o.name || String(o) })) });
    }
  }
}
const allLines = await eda.pcb_PrimitiveLine.getAll();
const allVias = await eda.pcb_PrimitiveVia.getAll();
const nearTracks = allLines.filter(l => {
  const lay = l.getState_Layer();
  if (![1,2,16,17].includes(lay)) return false;
  const x1 = l.getState_StartX(), y1 = l.getState_StartY(), x2 = l.getState_EndX(), y2 = l.getState_EndY();
  return Math.max(x1,x2) >= 1940 && Math.min(x1,x2) <= 2140 && Math.max(y1,y2) >= 1340 && Math.min(y1,y2) <= 1560;
}).map(l => ({
  id: l.getState_PrimitiveId(), net: String(l.getState_Net() || ''), lay: l.getState_Layer(),
  x1: Math.round(l.getState_StartX()*10)/10, y1: Math.round(l.getState_StartY()*10)/10,
  x2: Math.round(l.getState_EndX()*10)/10, y2: Math.round(l.getState_EndY()*10)/10,
  w: Math.round((l.getState_LineWidth()||3.8)*100)/100
}));
const nearVias = allVias.filter(v => {
  const x = v.getState_X(), y = v.getState_Y();
  return x >= 1940 && x <= 2140 && y >= 1340 && y <= 1560;
}).map(v => ({
  id: v.getState_PrimitiveId(), net: String(v.getState_Net() || ''),
  x: Math.round(v.getState_X()*10)/10, y: Math.round(v.getState_Y()*10)/10
}));
return { clrCount: clrList.length, clrSample: clrList.slice(0, 12), nearTracks, nearVias };
"""
res = invoke_js_body(SESSION, js, timeout_ms=90000)["parsed"]["value"]
print("=== CLEARANCE SAMPLE (first 12) ===")
for c in res["clrSample"]:
    print(" ", c)

print("\n=== TRACKS NEAR HDMI BGA BALLS (1940..2140, 1340..1560) ===")
by_lay = {}
for t in res["nearTracks"]:
    by_lay.setdefault(t["lay"], []).append(t)
for lay in sorted(by_lay):
    print(f"--- Layer {lay} ({len(by_lay[lay])} segs) ---")
    for t in by_lay[lay]:
        # Print tracks near AP32..36 (y in 1390..1460) or belonging to HDMI / PMIC_INT_L / UART2_RX
        if (min(t["y1"], t["y2"]) <= 1465 and max(t["y1"], t["y2"]) >= 1370) or t["net"] in ("PMIC_INT_L", "UART2_RX", "HDMI_TX_CLKP", "HDMI_TX_CLKN", "HDMI_TX_D0P", "HDMI_TX_D0N", "HDMI_TX_D1N", "HDMI_TX_D2P"):
            print(f"  {t['id']} {t['net']:18s} ({t['x1']},{t['y1']})->({t['x2']},{t['y2']}) w={t['w']}")

print(f"\n=== VIAS NEAR HDMI BGA BALLS ({len(res['nearVias'])}) ===")
for v in res["nearVias"]:
    if v["y"] <= 1470 or v["net"] in ("PMIC_INT_L", "UART2_RX") or "HDMI" in v["net"]:
        print(f"  {v['id']} {v['net']:18s} ({v['x']},{v['y']})")
