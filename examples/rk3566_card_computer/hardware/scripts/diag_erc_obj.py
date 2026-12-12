#!/usr/bin/env python3
"""Check what primitive 2d14a0f35d2bd48f is on P1 AND what CHECKFLOATPIN is now."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const tab = await eda.dmt_EditorControl.openDocument('fcb8236d4c82e9bb');
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const w = await eda.sch_PrimitiveWire.get('2d14a0f35d2bd48f').catch(()=>null);
const a = await eda.sch_PrimitiveAttribute.get('2d14a0f35d2bd48f').catch(()=>null);
const c = await eda.sch_PrimitiveComponent.get('2d14a0f35d2bd48f').catch(()=>null);
const attrs = await eda.sch_PrimitiveAttribute.getAll().catch(()=>[]);
const gndAttrs = attrs.filter(x => String(x.getState_Value ? x.getState_Value() : '') === 'GND' && String(x.getState_Key ? x.getState_Key() : '') === 'Name').length;
const raw = await eda.sch_Drc.check(true, false, true);
const fp = (raw || []).filter(e => e.rule === 'CHECKFLOATPIN');
return {
  w: w ? { net: w.getState_Net(), line: w.getState_Line() } : null,
  a: a ? { key: a.getState_Key(), val: a.getState_Value(), pid: a.getState_ParentPrimitiveId() } : null,
  c: c ? { type: c.getState_ComponentType ? c.getState_ComponentType() : '?' } : null,
  gndAttrs, fp,
};
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"], indent=2))

