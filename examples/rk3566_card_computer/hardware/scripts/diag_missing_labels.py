#!/usr/bin/env python3
"""Verify matching stretched wire IDs via sch_PrimitiveAttribute(key='Name') + component pins on Pages 1-3."""
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

for pname, uuid in [("P1", "fcb8236d4c82e9bb"), ("P2", "4e93af6363a0f9b3"), ("P3", "87207a2152d337a6")]:
    js = f"""
const tab = await eda.dmt_EditorControl.openDocument({json.dumps(uuid)});
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
const wIds = new Set(await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(()=>[]));
const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
const compIds = new Set(comps.map(c => String(c.getState_PrimitiveId())));
const attrs = await eda.sch_PrimitiveAttribute.getAll().catch(()=>[]);
const wireLbls = [];
for (const a of attrs) {{
  const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
  const key = String(a.getState_Key ? a.getState_Key() : '');
  const val = String(a.getState_Value ? a.getState_Value() : '').trim();
  if (key === 'Name' && val && !compIds.has(pid)) {{
    wireLbls.push({{ aid: String(a.getState_PrimitiveId()), pid, inWIds: wIds.has(pid), x: Math.round(Number(a.getState_X())), y: Math.round(Number(a.getState_Y())), val }});
  }}
}}
return {{ wIds: wIds.size, wireLblsCount: wireLbls.length, inWIdsCount: wireLbls.filter(x => x.inWIds).length, sample: wireLbls.slice(0, 8) }};
"""
    res = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]
    print(f"=== {pname} === wIds={res['wIds']} wireLbls={res['wireLblsCount']} inWIds={res['inWIdsCount']}")
    for s in res["sample"]: print(" ", s)
