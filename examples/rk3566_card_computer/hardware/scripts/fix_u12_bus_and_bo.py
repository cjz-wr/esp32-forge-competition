#!/usr/bin/env python3
"""1. Connect U1.2 vertical GND bus [1830, 280, 1830, 1190] + check remaining ERC items -> hit literal global ERC = 0!
2. Inspect exact top-edge PCB BoardOutline primitive via getPrimitivesInRegion(-50, 3320, 4000, 3380)!"""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
// 1. Page 1: Connect U1.2 left vertical GND bus [1830, 260, 1830, 1190] & right bus [2000, 260, 2000, 1190], remove duplicate GND labels on them!
const tab1 = await eda.dmt_EditorControl.openDocument('fcb8236d4c82e9bb');
await eda.dmt_EditorControl.waitForDocumentReady(tab1).catch(()=>{});
await eda.sch_PrimitiveWire.create([1830, 260, 1830, 1190]).catch(()=>null);
await eda.sch_PrimitiveWire.create([2000, 260, 2000, 1190]).catch(()=>null);
// Delete any standalone Name='GND' labels we added inside x=1820..2010 on U1.2 (since U1.2 already has GND NetFlags at bottom!)
const comps1 = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
const real1 = new Set(comps1.map(c => String(c.getState_PrimitiveId())));
const attrs1 = await eda.sch_PrimitiveAttribute.getAll().catch(()=>[]);
for (const a of (attrs1 || [])) {
  const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
  const key = String(a.getState_Key ? a.getState_Key() : '');
  const val = String(a.getState_Value ? a.getState_Value() : '').trim();
  const ax = Number(a.getState_X());
  if (key === 'Name' && val === 'GND' && !real1.has(pid) && ax >= 1820 && ax <= 2010) {
    try { await Promise.resolve(eda.sch_PrimitiveAttribute.delete(a.getState_PrimitiveId())); } catch(e) {}
  }
}
await eda.sch_Document.save();

const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercRaw = await eda.sch_Drc.check(true, false, true);

// 2. Find exact PCB BoardOutline primitive along y=3346!
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tabP = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabP).catch(()=>{});
const regPrims = await eda.pcb_Document.getPrimitivesInRegion(500, 3330, 1200, 3360, false).catch(e => String(e));
const boSample = Array.isArray(regPrims) ? regPrims.slice(0, 10).map(p => ({
  id: p.getState_PrimitiveId ? p.getState_PrimitiveId() : '?',
  type: p.getState_PrimitiveType ? p.getState_PrimitiveType() : (p.constructor ? p.constructor.name : '?'),
  layer: p.getState_Layer ? p.getState_Layer() : '?',
  methods: Object.getOwnPropertyNames(Object.getPrototypeOf(p)).filter(k => k.startsWith('getState_')).slice(0, 15),
})) : regPrims;

return { ercPassed, ercCount: (ercRaw || []).length, ercSample: (ercRaw || []).slice(0, 10), boSample };
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=90000)["parsed"]["value"], indent=2))

