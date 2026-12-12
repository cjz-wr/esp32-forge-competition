#!/usr/bin/env python3
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const drcOut = [];
for (const g of (drcRaw || [])) {
  for (const s of (g.list || [])) {
    drcOut.push({
      net: s.name,
      count: s.count,
      sample: (s.list || []).slice(0, 4).map(o => {
        const k = {};
        for (const key of Object.keys(o || {})) {
          const val = o[key];
          if (typeof val !== 'object' || val === null) k[key] = val;
          else k[key] = JSON.stringify(val).slice(0, 140);
        }
        return k;
      }),
    });
  }
}
const allLines = await eda.pcb_PrimitiveLine.getAll();
const allVias = await eda.pcb_PrimitiveVia.getAll();
const h5_t = allLines.filter(l => String(l.getState_Net()||'') === 'HDMI_5V').map(l => ({
  id: l.getState_PrimitiveId(), lay: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(), w: l.getState_LineWidth()
}));
const h5_v = allVias.filter(v => String(v.getState_Net()||'') === 'HDMI_5V').map(v => ({
  id: v.getState_PrimitiveId(), x: v.getState_X(), y: v.getState_Y(),
  type: v.getState_ViaType ? v.getState_ViaType() : '?',
  hole: v.getState_HoleDiameter(), dia: v.getState_Diameter()
}));
return { drcOut, h5_t, h5_v };
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]
print("=== HDMI_5V TRACKS ===")
for t in res["h5_t"]: print(" ", t)
print("=== HDMI_5V VIAS ===")
for v in res["h5_v"]: print(" ", v)
print("\n=== DRC DETAILS ===")
for d in res["drcOut"]:
    print(f"NET {d['net']} (count={d['count']}):")
    for s in d["sample"]:
        print(" ", s)
