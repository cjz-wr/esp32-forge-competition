#!/usr/bin/env python3
"""Clean orphaned 0-via south stubs on the 6 unfinished TMDS nets, rebuild pours, verify 0 clearance errors."""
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
const targetNets = new Set(['HDMI_TX_CLKN','HDMI_TX_CLKP','HDMI_TX_D0N','HDMI_TX_D0P','HDMI_TX_D1N','HDMI_TX_D2P']);
const allLines = await eda.pcb_PrimitiveLine.getAll();
const delIds = [];
for (const l of allLines) {
  const net = String(l.getState_Net() || '');
  if (!targetNets.has(net)) continue;
  const y1 = l.getState_StartY(), y2 = l.getState_EndY();
  if (Math.max(y1, y2) < 2000) {
    delIds.push(l.getState_PrimitiveId());
  }
}
if (delIds.length > 0) {
  await eda.pcb_PrimitiveLine.delete(delIds);
}
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {};
const openNets = [];
for (const g of (drcRaw || [])) {
  if (g.name === 'Connection Error') {
    for (const s of (g.list || [])) openNets.push(String(s.name));
  } else {
    byType[g.name] = g.count !== undefined ? g.count : (g.list ? g.list.length : 1);
  }
}
return { deleted: delIds.length, byType, openNets };
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=120000)["parsed"]["value"]
print(json.dumps(res, indent=2))
