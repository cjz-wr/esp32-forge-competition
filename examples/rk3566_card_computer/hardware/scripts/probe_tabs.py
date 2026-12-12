#!/usr/bin/env python3
"""Check active tab & test activating P1 cleanly without hanging openDocument."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const tree = await eda.dmt_EditorControl.getSplitScreenTree().catch(e => String(e));
const cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(e => String(e));
const edMethods = Object.getOwnPropertyNames(Object.getPrototypeOf(eda.dmt_EditorControl)).filter(m => !m.startsWith('_'));
// Also check what wires exist at (1375, 645) and (1550, 300)!
const wAll = await eda.sch_PrimitiveWire.getAll().catch(e => String(e));
const near = Array.isArray(wAll) ? wAll.filter(w => {
  const f = (w.getState_Line() || []).flat();
  for (let i=0; i<f.length; i+=2) {
    if ((Math.abs(f[i]-1375)<=40 && Math.abs(f[i+1]-645)<=15) || (Math.abs(f[i]-1550)<=60 && Math.abs(f[i+1]-300)<=90)) return true;
  }
  return false;
}).map(w => ({ id: w.getState_PrimitiveId(), net: w.getState_Net(), line: w.getState_Line() })) : wAll;
return { cur, tree, edMethods, near };
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=20000)["parsed"]["value"], indent=2, ensure_ascii=False))
