#!/usr/bin/env python3
"""Quickly probe which PCB primitive class + layer ID holds the BoardOutline (0..3858, 0..3346)."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tabP = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabP).catch(()=>{});

const layers = await eda.pcb_Layer.getAllLayers().catch(()=>[]);
const apis = Object.keys(eda).filter(k => k.startsWith('pcb_')).sort();
const found = {};
for (const api of apis) {
  if (!api.startsWith('pcb_Primitive')) continue;
  if (api === 'pcb_PrimitiveLine' || api === 'pcb_PrimitiveVia' || api === 'pcb_PrimitivePad' || api === 'pcb_PrimitiveComponent') continue;
  if (typeof eda[api].getAll === 'function') {
    try {
      const items = await eda[api].getAll();
      const byLayer = {};
      const samples = [];
      for (const it of (items || [])) {
        const ly = it.getState_Layer ? it.getState_Layer() : 'none';
        byLayer[ly] = (byLayer[ly] || 0) + 1;
        if (ly === 11 || String(ly).toLowerCase().includes('board') || ly === 10 || ly === 12 || ly === 13) {
          samples.push({
            id: it.getState_PrimitiveId ? it.getState_PrimitiveId() : '?',
            layer: ly,
            keys: Object.getOwnPropertyNames(Object.getPrototypeOf(it)).filter(k => k.startsWith('getState_')).slice(0, 12),
            poly: it.getState_Polygon ? it.getState_Polygon() : (it.getState_Line ? it.getState_Line() : null)
          });
        }
      }
      found[api] = { total: (items||[]).length, byLayer, samples: samples.slice(0, 6) };
    } catch (e) {
      found[api] = { err: String(e) };
    }
  }
}
// Also check all layers present in pcb_PrimitiveLine!
const allLines = await eda.pcb_PrimitiveLine.getAll().catch(()=>[]);
const lineLayers = {};
for (const l of (allLines||[])) {
  const ly = l.getState_Layer();
  lineLayers[ly] = (lineLayers[ly]||0) + 1;
}
// Also check pcb_PrimitiveObject or pcb_Document methods
const docMethods = Object.keys(eda.pcb_Document || {});
return { layers: (layers||[]).filter(l => l.id >= 9 && l.id <= 15 || String(l.name||'').toLowerCase().includes('out') || String(l.name||'').includes('边框')), lineLayers, found, docMethods };
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=90000)["parsed"]["value"]
print(json.dumps(res, indent=2, ensure_ascii=False))

