#!/usr/bin/env python3
"""Check where the 5 new wires landed + current ERC!"""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(()=>null);
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercRaw = await eda.sch_Drc.check(true, false, true);
const wAll = await eda.sch_PrimitiveWire.getAll().catch(()=>[]);
const hits = (wAll || []).filter(w => {
  const n = w.getState_Net ? w.getState_Net() : '';
  return n === 'X24M_IN' || n === 'X24M_OUT';
}).map(w => ({ id: w.getState_PrimitiveId(), net: w.getState_Net(), line: w.getState_Line() }));
return { cur, ercPassed, ercCount: (ercRaw||[]).length, ercItems: (ercRaw||[]).slice(0, 10), hits };
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=20000)["parsed"]["value"], indent=2, ensure_ascii=False))
