#!/usr/bin/env python3
"""Check P4 & PCB1 write capability + check why P1 save() returned false."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const race = (p, ms, tag) => Promise.race([p, new Promise(r => setTimeout(() => r('TIMEOUT:' + tag), ms))]);
const out = {};

// 1. Check P4 write capability
const P4_TAB = '0f8d63bb95f22e8b@6e36fd7efb59471e8319127861aa6df3';
await race(eda.dmt_EditorControl.activateDocument(P4_TAB), 3000, 'actP4');
await new Promise(r => setTimeout(r, 300));
try {
  const r = await race(eda.sch_PrimitiveWire.create([50, 50, 80, 50]), 3000, 'p4_w');
  out.p4_create = r && r.getState_PrimitiveId ? 'OK:' + r.getState_PrimitiveId() : String(r);
  if (r && r.getState_PrimitiveId) await eda.sch_PrimitiveWire.delete(r.getState_PrimitiveId()).catch(()=>{});
} catch (e) { out.p4_create = 'ERR:' + String(e); }

// 2. Check PCB1 write capability (create + delete a test silk line on layer 3 or check save)
const PCB_TAB = '972a1657e5b3ab07@6e36fd7efb59471e8319127861aa6df3';
await race(eda.dmt_EditorControl.activateDocument(PCB_TAB), 3000, 'actPCB');
await new Promise(r => setTimeout(r, 300));
try {
  const poly = eda.pcb_MathPolygon.createPolygon(['R', 0, 3386, 3858, 3386, 0, 0]);
  out.polyOk = !!poly;
  const r = await race(eda.pcb_PrimitivePolyline.create('', 11, poly, 10, false), 3000, 'pcb_bo');
  out.pcb_bo = r && r.getState_PrimitiveId ? 'OK:' + r.getState_PrimitiveId() : String(r);
  // Keep it if it succeeded? No, delete for now until we inspect!
  if (r && r.getState_PrimitiveId) await eda.pcb_PrimitivePolyline.delete(r.getState_PrimitiveId()).catch(()=>{});
} catch (e) { out.pcb_bo = 'ERR:' + String(e); }

// 3. Re-activate P1 and test again after switching from PCB!
const P1_TAB = 'fcb8236d4c82e9bb@6e36fd7efb59471e8319127861aa6df3';
await race(eda.dmt_EditorControl.activateDocument(P1_TAB), 3000, 'actP1');
await new Promise(r => setTimeout(r, 400));
try {
  const r = await race(eda.sch_PrimitiveWire.create([50, 50, 80, 50]), 3000, 'p1_after_pcb');
  out.p1_after_pcb = r && r.getState_PrimitiveId ? 'OK:' + r.getState_PrimitiveId() : String(r);
  if (r && r.getState_PrimitiveId) await eda.sch_PrimitiveWire.delete(r.getState_PrimitiveId()).catch(()=>{});
} catch (e) { out.p1_after_pcb = 'ERR:' + String(e); }

return out;
"""
raw = invoke_js_body(r6.SESSION, js, timeout_ms=25000)
print(json.dumps(raw.get("parsed", raw), indent=2, ensure_ascii=False))
