#!/usr/bin/env python3
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const tab = await eda.dmt_EditorControl.openDocument('87207a2152d337a6');
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const wIds = await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(()=>[]);
const ws = await eda.sch_PrimitiveWire.getAll().catch(()=>[]);
const gotSet = new Set(ws.map(w => w.getState_PrimitiveId()));
const missing = wIds.filter(id => !gotSet.has(id));
const p3 = await eda.sch_PrimitiveWire.getAll('ETH_MDI0_P').catch(e => String(e));
const p4 = await eda.sch_PrimitiveWire.getAll('USB_OTG0_DP').catch(e => String(e));
const p5 = await eda.sch_Primitive.getPrimitiveByPrimitiveId ? await eda.sch_Primitive.getPrimitiveByPrimitiveId(missing[0]).catch(e => String(e)) : 'no_fn';
const primKeys = Object.keys(eda.sch_Primitive || {});
const wireKeys = Object.keys(eda.sch_PrimitiveWire || {});
return {
  p3Len: Array.isArray(p3) ? p3.length : p3,
  p3Line: Array.isArray(p3) && p3[0] ? p3[0].getState_Line() : null,
  p4Len: Array.isArray(p4) ? p4.length : p4,
  p4Line: Array.isArray(p4) && p4[0] ? p4[0].getState_Line() : null,
  p5Type: p5 ? typeof p5 : null,
  primKeys, wireKeys,
};
"""
print(json.dumps(invoke_js_body(r6.SESSION, js)["parsed"]["value"], indent=2))
