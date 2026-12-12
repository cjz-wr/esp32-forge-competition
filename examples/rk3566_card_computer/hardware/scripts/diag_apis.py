#!/usr/bin/env python3
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
// 1. Check sch_PrimitiveAttribute methods & check which sheets have ONENETNAME
const tabS = await eda.dmt_EditorControl.openDocument('fcb8236d4c82e9bb');
await eda.dmt_EditorControl.waitForDocumentReady(tabS).catch(()=>{});
const raw = await eda.sch_Drc.check(true, false, true);
const bySheet = {};
for (const e of (raw || [])) {
  for (const p of (e.primitives || [])) bySheet[p.sheet] = (bySheet[p.sheet] || 0) + 1;
}
const attrProt = Object.getOwnPropertyNames(Object.getPrototypeOf(eda.sch_PrimitiveAttribute || {}));
const attrs = await eda.sch_PrimitiveAttribute.getAll().catch(()=>[]);
const gndSample = (attrs || []).filter(a => String(a.getState_Key ? a.getState_Key() : '') === 'Name' && String(a.getState_Value ? a.getState_Value() : '') === 'GND').slice(0, 3);
const gndInfo = gndSample.map(a => ({ id: a.getState_PrimitiveId(), pid: a.getState_ParentPrimitiveId(), x: a.getState_X(), y: a.getState_Y(), methods: Object.getOwnPropertyNames(Object.getPrototypeOf(a)) }));

// 2. Check ALL layers present on PCB lines/arcs/polylines/regions/objects
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tabP = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabP).catch(()=>{});
const lines = await eda.pcb_PrimitiveLine.getAll().catch(()=>[]);
const lineLayers = {};
for (const l of lines) { const ly = l.getState_Layer(); lineLayers[ly] = (lineLayers[ly] || 0) + 1; }
const polys = await eda.pcb_PrimitivePolyline.getAll().catch(()=>[]);
const polyLayers = {};
for (const p of polys) { const ly = p.getState_Layer(); polyLayers[ly] = (polyLayers[ly] || 0) + 1; }
const arcs = await eda.pcb_PrimitiveArc.getAll().catch(()=>[]);
const arcLayers = {};
for (const a of arcs) { const ly = a.getState_Layer(); arcLayers[ly] = (arcLayers[ly] || 0) + 1; }
const regs = await eda.pcb_PrimitiveRegion.getAll().catch(()=>[]);
const regLayers = {};
for (const r of regs) { const ly = r.getState_Layer(); regLayers[ly] = (regLayers[ly] || 0) + 1; }
return { bySheet, attrProt: attrProt.slice(0, 20), gndInfo, lineLayers, polyLayers, arcLayers, regLayers };
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=90000)["parsed"]["value"], indent=2))

