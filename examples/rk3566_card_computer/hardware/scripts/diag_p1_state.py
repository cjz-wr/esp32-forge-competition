#!/usr/bin/env python3
"""Check exact wire count on P1 and test why sch_PrimitiveWire.create failed or timed out."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const P1 = 'fcb8236d4c82e9bb';
const tab = await eda.dmt_EditorControl.openDocument(P1);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const wIds = await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(()=>[]);
const wAll = await eda.sch_PrimitiveWire.getAll().catch(()=>[]);
const comps = await eda.sch_PrimitiveComponent.getAll(undefined, true).catch(()=>[]);
let flags = 0, parts = 0;
for (const c of (comps||[])) {
  const ct = String(c.getState_ComponentType ? (c.getState_ComponentType()||'') : '').toLowerCase();
  if (ct === 'netflag' || ct === 'netport' || ct === 'noconnect') flags++;
  else parts++;
}
// Check if 7c206712763fe5ed still exists on P1
const w7c = await eda.sch_PrimitiveWire.get('7c206712763fe5ed').catch(()=>null);
// Test creating 1 wire with [[x1,y1,x2,y2]] vs [x1,y1,x2,y2] on U1.4 pin XOUT24M (1375, 645)
let t1 = null, t2 = null;
try {
  const r1 = await eda.sch_PrimitiveWire.create([[1375, 645, 1345, 645]]);
  t1 = r1 ? r1.getState_PrimitiveId() : 'null';
  if (r1) await eda.sch_PrimitiveWire.delete(r1.getState_PrimitiveId()).catch(()=>{});
} catch (e) { t1 = 'ERR: ' + String(e); }
try {
  const r2 = await eda.sch_PrimitiveWire.create([1375, 645, 1345, 645], 'X24M_OUT');
  t2 = r2 ? r2.getState_PrimitiveId() : 'null';
  if (r2) await eda.sch_PrimitiveWire.delete(r2.getState_PrimitiveId()).catch(()=>{});
} catch (e) { t2 = 'ERR: ' + String(e); }
return { wIdsLen: (wIds||[]).length, wAllLen: (wAll||[]).length, flags, parts, w7cExists: !!w7c, t1, t2 };
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=45000)["parsed"]["value"], indent=2))
