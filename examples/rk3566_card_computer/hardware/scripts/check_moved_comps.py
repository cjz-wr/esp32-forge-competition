#!/usr/bin/env python3
"""Check which PCB components are outside [0..3858, 0..3386] after importChanges!"""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const comps = (await eda.pcb_PrimitiveComponent.getAll().catch(()=>[])) || [];
const outside = [];
const inside = [];
for (const c of comps) {
  const des = String(c.getState_Designator ? (c.getState_Designator()||'') : '');
  const x = c.getState_X(), y = c.getState_Y(), rot = c.getState_Rotation();
  if (x < 0 || x > 3858 || y < 0 || y > 3386) outside.push({ des, x, y, rot });
  else inside.push({ des, x, y, rot });
}
return { total: comps.length, insideCount: inside.length, outsideCount: outside.length, outside: outside.slice(0, 40) };
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=20000)["parsed"]["value"], indent=2, ensure_ascii=False))
