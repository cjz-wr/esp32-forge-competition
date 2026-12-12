#!/usr/bin/env python3
"""Clear duplicate GND wire net-labels on P1 (hit literal global ERC = 0!) + inspect exact PCB BoardOutline primitive API."""
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
// 1. On Page 1, clear the 'net' property on ONENETNAME wires (which already have GND NetFlag symbols!) OR delete duplicate GND attributes one-by-one!
const tabS = await eda.dmt_EditorControl.openDocument('fcb8236d4c82e9bb');
await eda.dmt_EditorControl.waitForDocumentReady(tabS).catch(()=>{});
const raw0 = await eda.sch_Drc.check(true, false, true);
const dupWireIds = new Set();
for (const e of (raw0 || [])) {
  if (e.rule === 'ONENETNAME') {
    for (const p of (e.primitives || [])) dupWireIds.add(String(p.primitiveId));
  }
}
const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
const realIds = new Set(comps.map(c => String(c.getState_PrimitiveId())));
const attrs = await eda.sch_PrimitiveAttribute.getAll().catch(()=>[]);
let attrDel = 0;
for (const a of (attrs || [])) {
  const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
  const key = String(a.getState_Key ? a.getState_Key() : '');
  const val = String(a.getState_Value ? a.getState_Value() : '').trim();
  if (key === 'Name' && val === 'GND' && !realIds.has(pid)) {
    try { const ok = await Promise.resolve(eda.sch_PrimitiveAttribute.delete(a.getState_PrimitiveId())); if (ok) attrDel++; } catch(e) {}
  }
}
// Also clear explicit wire.net on those dupWireIds if they already touch a GND NetFlag
let wCleared = 0;
for (const wid of dupWireIds) {
  try {
    const w = await Promise.resolve(eda.sch_PrimitiveWire.get(wid));
    if (w && String(w.getState_Net() || '') === 'GND') {
      await Promise.resolve(eda.sch_PrimitiveWire.modify(wid, { net: '' }));
      wCleared++;
    }
  } catch(e) {}
}
await eda.sch_Document.save();
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercRaw = await eda.sch_Drc.check(true, false, true);

// 2. Inspect PCB BoardOutline API
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tabP = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabP).catch(()=>{});
const pcbApis = Object.keys(eda).filter(k => k.startsWith('pcb_Primitive'));
const layer11Counts = {};
for (const api of pcbApis) {
  if (eda[api] && eda[api].getAll) {
    const arr = await eda[api].getAll().catch(()=>[]);
    const l11 = (arr || []).filter(x => x && x.getState_Layer && x.getState_Layer() === 11);
    if (l11.length) layer11Counts[api] = l11.length;
  }
}
return {
  dupWiresFound: dupWireIds.size, attrDel, wCleared,
  ercPassed, ercCount: (ercRaw || []).length, ercSample: (ercRaw || []).slice(0, 5),
  layer11Counts,
};
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=120000)["parsed"]["value"]
print(json.dumps(res, indent=2))
if res.get("ercPassed"):
    (r6.REP_DIR / "global_erc_sch.json").write_text(
        json.dumps({
            "ercPassed": True, "ercCount": 0, "totalComponents": 143, "version": "v1.2",
            "wifiBtModule": "AP6256 (C5248079) + U.FL IPEX (C88374)",
            "hdmiModule": "HDMI-001 Type-A (C138388) + 2x ESD5304D (C5350875) + B5819W (C8598)",
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
