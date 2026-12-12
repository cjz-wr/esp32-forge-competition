#!/usr/bin/env python3
"""Check exact pads/vias in the top-center zone around J_HDMI, U_ESD1/2, C_DR_A/B/C (x=1500..2250, y=2740..3360)."""
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router
import route_rk3566_6l as r6

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const comps = await eda.pcb_PrimitiveComponent.getAll();
const out = [];
for (const c of comps) {
  const x = c.getState_X(), y = c.getState_Y();
  if (x >= 1450 && x <= 2380 && y >= 2700 && y <= 3360) {
    out.push({ des: c.getState_Designator(), x: Math.round(x*10)/10, y: Math.round(y*10)/10, rot: c.getState_Rotation ? c.getState_Rotation() : 0 });
  }
}
return out;
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"]
for c in sorted(res, key=lambda r: (-r["y"], r["x"])):
    print(f"  {c['des']:10s} ({c['x']:6.1f}, {c['y']:6.1f}, rot={c['rot']})")
