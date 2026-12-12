#!/usr/bin/env python3
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
// 1. Inspect 3 SHOWDANDLING wires on P1
const tabS = await eda.dmt_EditorControl.openDocument('fcb8236d4c82e9bb');
await eda.dmt_EditorControl.waitForDocumentReady(tabS).catch(()=>{});
const w1 = await eda.sch_PrimitiveWire.get('7f752a2e0cef6b0d').catch(()=>null);
const w2 = await eda.sch_PrimitiveWire.get('44394c507a51e142').catch(()=>null);

// 2. Inspect PCB outline (where is the board outline stored? Check getAll on every primitive type WITHOUT layer filter!)
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tabP = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabP).catch(()=>{});
const allPolyIds = await eda.pcb_PrimitivePolyline.getAllPrimitiveId().catch(()=>[]);
const allLineIds = await eda.pcb_PrimitiveLine.getAllPrimitiveId().catch(()=>[]);
const l11 = await eda.pcb_PrimitiveLine.getAll(undefined, 11).catch(e => String(e));
const p11 = await eda.pcb_PrimitivePolyline.getAll(undefined, 11).catch(e => String(e));
const o11 = eda.pcb_PrimitiveObject ? await eda.pcb_PrimitiveObject.getAll().catch(e => String(e)) : 'no_obj';
const dInfo = await eda.pcb_Document.getAllPrimitiveId ? 'has_getAllPid' : 'no';
const boMethod = Object.getOwnPropertyNames(Object.getPrototypeOf(eda.pcb_Document || {})).filter(k => /board|outline|layer|region/i.test(k));
return {
  w1: w1 ? { net: w1.getState_Net(), line: w1.getState_Line() } : null,
  w2: w2 ? { net: w2.getState_Net(), line: w2.getState_Line() } : null,
  allPolyIds: Array.isArray(allPolyIds) ? allPolyIds.length : allPolyIds,
  allLineIds: Array.isArray(allLineIds) ? allLineIds.length : allLineIds,
  l11: Array.isArray(l11) ? l11.map(x => [x.getState_PrimitiveId(), x.getState_StartX(), x.getState_StartY(), x.getState_EndX(), x.getState_EndY()]) : l11,
  p11: Array.isArray(p11) ? p11.length : p11,
  boMethod,
};
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"], indent=2))

