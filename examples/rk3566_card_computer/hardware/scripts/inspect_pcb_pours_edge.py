#!/usr/bin/env python3
"""Inspect PCB1 pours, C_HDMI5V silk attribute, and MH1..MH4 on already-active PCB1 tab (0 tab switches!)."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const pours = await eda.pcb_PrimitivePour.getAll().catch(()=>[]);
const pourInfo = (pours || []).map(p => ({
  id: p.getState_PrimitiveId(),
  net: p.getState_Net(),
  layer: p.getState_Layer(),
  fill: p.getState_FillMethod ? p.getState_FillMethod() : null,
  poly: p.getState_Polygon ? p.getState_Polygon() : null,
}));
const attrs = await eda.pcb_PrimitiveAttribute.getAll().catch(()=>[]);
const chdmiAttrs = (attrs || []).filter(a => String(a.getState_Value ? a.getState_Value() : '') === 'C_HDMI5V').map(a => ({
  id: a.getState_PrimitiveId(),
  key: a.getState_Key ? a.getState_Key() : '',
  val: a.getState_Value ? a.getState_Value() : '',
  x: a.getState_X(), y: a.getState_Y(), rot: a.getState_Rotation ? a.getState_Rotation() : 0
}));
// Also test drawing the new 98.0 x 86.0 mm BoardOutline polyline on Layer 11 right now? No, let's check existing polylines on layer 11 first!
const boPolys = (await eda.pcb_PrimitivePolyline.getAll().catch(()=>[])).filter(p => p.getState_Layer() === 11);
const boLines = (await eda.pcb_PrimitiveLine.getAll().catch(()=>[])).filter(l => l.getState_Layer() === 11);
return { pourCount: pourInfo.length, pours: pourInfo.filter(p => [1,2,15,18].includes(p.layer)), chdmiAttrs, boPolys: boPolys.length, boLines: boLines.length };
"""
raw = invoke_js_body(r6.SESSION, js, timeout_ms=25000)
print(json.dumps(raw.get("parsed", raw), indent=2, ensure_ascii=False))
