#!/usr/bin/env python3
"""Search LCSC for standard Type-A HDMI 19P SMD + HDMI 2.0 4-ch ESD + Schottky diode,
and inspect U1's exact HDMI_TX TMDS ball coordinates on the live 6L PCB!"""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

js = r"""
const queries = [
  'C138388', 'C111196', 'C2839784', 'C395099', 'HDMI-A',
  'ESD5304D', 'RCLAMP0524P', 'TPD4E05U06', 'C158800', 'C383211',
  '1N5819W', 'C8598', 'BAT54C'
];
const found = {};
for (const q of queries) {
  const items = await eda.lib_Device.search(q, undefined, undefined, undefined, 4, 1).catch(()=>[]);
  found[q] = (items || []).slice(0, 3).map(x => ({
    uuid: x.uuid, libUuid: x.libraryUuid, name: x.name, lcsc: x.supplierId || '',
    fp: x.footprintName || '', desc: (x.description || '').slice(0, 75)
  }));
}

// Inspect U1 Bank 7 HDMI pins on Schematic Page 4
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const tab4 = await eda.dmt_EditorControl.openDocument(pages[3].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab4).catch(()=>{});
const comps4 = await eda.sch_PrimitiveComponent.getAll();
const schHdmi = [];
for (const c of comps4) {
  if (String(c.getState_Designator ? c.getState_Designator() : '') === 'U1') {
    const ps = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
    for (const p of (ps || [])) {
      const nm = String(p.getState_PinName ? p.getState_PinName() : '');
      if (/HDMI/i.test(nm)) {
        schHdmi.push({ num: String(p.getState_PinNumber()), name: nm, x: p.getState_X(), y: p.getState_Y() });
      }
    }
  }
}

// Inspect U1 HDMI ball coordinates on live PCB!
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const ptab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(ptab).catch(()=>{});
const pcomps = await eda.pcb_PrimitiveComponent.getAll();
const ppads = await eda.pcb_PrimitivePad.getAll();
const u1 = pcomps.find(c => String(c.getState_Designator ? c.getState_Designator() : '') === 'U1');
const u1Id = u1 ? String(u1.getState_PrimitiveId()) : '';
const padMap = {};
for (const p of ppads) padMap[String(p.getState_PrimitiveId())] = p;
const hdmiNums = new Set(schHdmi.map(x => x.num));
const pcbHdmi = [];
if (u1) {
  for (const r of (u1.getState_Pads ? u1.getState_Pads() : []) || []) {
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    const p = padMap[u1Id + sid] || padMap[sid];
    if (!p) continue;
    const pnum = String(p.getState_PadNumber());
    if (hdmiNums.has(pnum)) {
      const s = schHdmi.find(x => x.num === pnum);
      pcbHdmi.push({ num: pnum, name: s ? s.name : '', net: String(p.getState_Net()||''), x: Math.round(p.getState_X()*10)/10, y: Math.round(p.getState_Y()*10)/10 });
    }
  }
}
return { found, schHdmi, pcbHdmi };
"""
res = invoke_js_body(SESSION, js, timeout_ms=90000)["parsed"]["value"]
print("SCH HDMI PINS:")
for x in res["schHdmi"]:
    print(" ", x)
print("\nPCB U1 HDMI BALLS:")
for x in sorted(res["pcbHdmi"], key=lambda z: (z["x"], z["y"])):
    print(" ", x)
print("\nLCSC MATCHES:")
for k, v in res["found"].items():
    if v:
        print(f"  {k}: {[(i['lcsc'], i['name'], i['fp']) for i in v]}")
