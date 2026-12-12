#!/usr/bin/env python3
"""Inspect exact geometry + labels/netflags of all 15 ERC items AND find exact PCB BoardOutline primitives."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const out = {};
const P1 = 'fcb8236d4c82e9bb';
const P4 = '0f8d63bb95f22e8b';

async function inspectSheet(sheetUuid, targetIds) {
  const tab = await eda.dmt_EditorControl.openDocument(sheetUuid);
  await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
  const attrs = await eda.sch_PrimitiveAttribute.getAll().catch(()=>[]);
  const allComps = await eda.sch_PrimitiveComponent.getAll(undefined, true).catch(()=>[]);
  const netflags = [];
  const realComps = [];
  for (const c of (allComps || [])) {
    const typ = String(c.getState_ComponentType ? (c.getState_ComponentType() || '') : '');
    const item = {
      id: c.getState_PrimitiveId(),
      typ,
      des: String(c.getState_Designator ? (c.getState_Designator() || '') : ''),
      net: String(c.getState_Net ? (c.getState_Net() || '') : ''),
      x: c.getState_X(), y: c.getState_Y()
    };
    if (typ === 'part' || typ === 'Part') realComps.push(item);
    else netflags.push(item);
  }

  const res = [];
  for (const id of targetIds) {
    const w = await eda.sch_PrimitiveWire.get(id).catch(()=>null);
    if (!w) { res.push({ id, missing: true }); continue; }
    const line = w.getState_Line();
    const flat = Array.isArray(line[0]) ? line.flat() : line;
    const xs = flat.filter((_,i)=>i%2===0), ys = flat.filter((_,i)=>i%2===1);
    const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    // Find attributes belonging to this wire or spatially on it
    const wAttrs = (attrs || []).filter(a => {
      const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
      const ax = Number(a.getState_X()), ay = Number(a.getState_Y());
      return pid === id || (ax >= minX - 15 && ax <= maxX + 15 && ay >= minY - 15 && ay <= maxY + 15);
    }).map(a => ({
      id: a.getState_PrimitiveId(),
      pid: a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '',
      key: a.getState_Key ? a.getState_Key() : '',
      val: a.getState_Value ? a.getState_Value() : '',
      x: a.getState_X(), y: a.getState_Y()
    }));
    // Find netflags spatially touching this wire
    const wFlags = netflags.filter(f => f.x >= minX - 10 && f.x <= maxX + 10 && f.y >= minY - 10 && f.y <= maxY + 10);
    res.push({ id, net: w.getState_Net ? w.getState_Net() : '', bbox: [minX, minY, maxX, maxY], segCount: flat.length/4, lineHead: flat.slice(0, 16), wAttrs, wFlags });
  }
  return { res, totalNetflags: netflags.length };
}

out.p1 = await inspectSheet(P1, [
  '2d14a0f35d2bd48f', '9367b41e90b69086', 'b42b827c6e65d28f', 'f057b24cb8cb26ab', 'ccc8ba29f6090794'
]);
out.p4 = await inspectSheet(P4, [
  '5a8a0c2aad34feb5', '19964c2e1133f4d8', '7026e312002fdacf',
  '6174ec1c80cd06ab', '73262c7c6b3977f7',
  'c0ac14b70c4f5673', '212030c345f82abb', 'fd4fea307a69bfbb', '81b756ad60a68e69', 'b6c4f9cef54c4cdb'
]);

// Also find ALL pcb_ APIs and inspect BoardOutline via getPrimitivesInRegion or pcb_Primitive*
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tabP = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabP).catch(()=>{});
const pcbApis = Object.keys(eda).filter(k => k.startsWith('pcb_')).sort();
const protoInfo = {};
for (const k of ['pcb_Document', 'pcb_PrimitiveLine', 'pcb_PrimitivePolyline', 'pcb_PrimitiveRegion']) {
  if (eda[k]) {
    protoInfo[k] = Object.getOwnPropertyNames(Object.getPrototypeOf(eda[k])).filter(m => !m.startsWith('_'));
  }
}
// Check getAllPrimitiveId on pcb_PrimitiveLine vs pcb_PrimitivePolyline vs pcb_PrimitiveArc!
const polyIds = await eda.pcb_PrimitivePolyline.getAllPrimitiveId().catch(e => String(e));
const regIds = await eda.pcb_PrimitiveRegion.getAllPrimitiveId().catch(e => String(e));
const lineIds11 = await eda.pcb_PrimitiveLine.getAllPrimitiveId(undefined, 11).catch(e => String(e));
// Check top-left corner (-20, 3330, 50, 3360) where NO copper tracks exist, ONLY BoardOutline!
const cornerPrims = await eda.pcb_Document.getPrimitivesInRegion(-20, 3330, 50, 3360, false).catch(e => String(e));
const cornerInfo = Array.isArray(cornerPrims) ? cornerPrims.map(p => ({
  id: p.getState_PrimitiveId ? p.getState_PrimitiveId() : '?',
  cls: p.constructor ? p.constructor.name : '?',
  type: p.getState_PrimitiveType ? p.getState_PrimitiveType() : '?',
  layer: p.getState_Layer ? p.getState_Layer() : '?',
  methods: Object.getOwnPropertyNames(Object.getPrototypeOf(p)).filter(m => m.startsWith('getState_')).slice(0, 15)
})) : cornerPrims;

// Also check eda.pcb_PrimitiveLine.getAll('', 11) with empty string net!
const linesEmptyNet11 = await eda.pcb_PrimitiveLine.getAll('', 11).catch(e => String(e));
out.pcb = {
  pcbApis, protoInfo,
  polyIds: Array.isArray(polyIds) ? polyIds.length : polyIds,
  regIds: Array.isArray(regIds) ? regIds.length : regIds,
  lineIds11: Array.isArray(lineIds11) ? lineIds11.slice(0, 10) : lineIds11,
  linesEmptyNet11: Array.isArray(linesEmptyNet11) ? linesEmptyNet11.map(l => ({id: l.getState_PrimitiveId(), x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY()})) : linesEmptyNet11,
  cornerInfo
};
return out;
"""

res = invoke_js_body(r6.SESSION, js, timeout_ms=120000)["parsed"]["value"]
out_path = Path(__file__).parent / "_inspect_erc15_exact.json"
out_path.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")

print("=== P1 (5 items) ===")
for x in res["p1"]["res"]:
    print(f"  {x['id']} net={x.get('net')} bbox={x.get('bbox')} segs={x.get('segCount')} attrs={[(a['id'],a['key'],a['val'],a['x'],a['y']) for a in x.get('wAttrs',[])]} flags={[(f['id'],f['net'],f['x'],f['y']) for f in x.get('wFlags',[])]}")

print("\n=== P4 (10 items) ===")
for x in res["p4"]["res"]:
    print(f"  {x['id']} net={x.get('net')} bbox={x.get('bbox')} segs={x.get('segCount')} attrs={[(a['id'],a['key'],a['val'],a['x'],a['y']) for a in x.get('wAttrs',[])]} flags={[(f['id'],f['net'],f['x'],f['y']) for f in x.get('wFlags',[])]}")

print("\n=== PCB ===")
print("pcbApis:", res["pcb"]["pcbApis"])
print("lineIds11:", res["pcb"]["lineIds11"])
print("linesEmptyNet11:", res["pcb"]["linesEmptyNet11"])
print("cornerInfo:", json.dumps(res["pcb"]["cornerInfo"], ensure_ascii=False))

