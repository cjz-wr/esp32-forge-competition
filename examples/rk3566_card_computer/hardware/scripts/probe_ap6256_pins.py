#!/usr/bin/env python3
"""Introspect exact real symbol pins of AP6256 (C5248079), IPEX-1 connector, and RK3566.5 GPIO2_A3..B7."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"

js = r"""
const ipexCodes = ['C88374', 'C5116535', 'C2906423', 'C496548', 'C2828695', 'C9900290445'];
const ipexFound = {};
for (const c of ipexCodes) {
  const items = await eda.lib_Device.search(c, undefined, undefined, undefined, 3, 1).catch(()=>[]);
  ipexFound[c] = (items || []).slice(0, 2).map(x => ({
    uuid: x.uuid, libUuid: x.libraryUuid, name: x.name, lcsc: x.supplierId || '', fp: x.footprintName || '', desc: (x.description || '').slice(0, 80)
  }));
}

const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const p4 = pages[pages.length - 1];
const tab = await eda.dmt_EditorControl.openDocument(p4.uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

async function probePart(lcsc) {
  const items = await eda.lib_Device.search(lcsc, undefined, undefined, undefined, 5, 1);
  const dev = (items || []).find(x => x.supplierId === lcsc) || (items || [])[0];
  if (!dev) return { err: 'not found' };
  const comp = await eda.sch_PrimitiveComponent.create(
    { libraryUuid: dev.libraryUuid, uuid: dev.uuid }, 2200, 1200, undefined, 0, false, false, false
  );
  if (!comp) return { err: 'create failed' };
  const cid = comp.getState_PrimitiveId();
  const pins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid)) || [];
  const pinList = pins.map(p => ({
    num: String(p.getState_PinNumber ? p.getState_PinNumber() : ''),
    name: String(p.getState_PinName ? p.getState_PinName() : ''),
    x: p.getState_X ? p.getState_X() : 0,
    y: p.getState_Y ? p.getState_Y() : 0,
  }));
  await eda.sch_PrimitiveComponent.delete(cid).catch(()=>{});
  return {
    lcsc: dev.supplierId, name: dev.name, fp: dev.footprintName, uuid: dev.uuid, libUuid: dev.libraryUuid,
    pinCount: pinList.length, pins: pinList
  };
}

const ap6256 = await probePart('C5248079');
let ipex = null;
for (const c of ['C88374', 'C5116535', 'C2906423', 'C496548', 'C9900290445']) {
  if ((ipexFound[c] || []).length) {
    ipex = await probePart(c);
    if (ipex && !ipex.err) break;
  }
}

// Also list all RK3566.5 pins from Page 2 so we verify GPIO2_A3..C2 exact pin names & numbers!
const p2 = pages[1];
const tab2 = await eda.dmt_EditorControl.openDocument(p2.uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab2).catch(()=>{});
const comps2 = await eda.sch_PrimitiveComponent.getAll();
const rk5 = [];
for (const c of comps2) {
  if (String(c.getState_Designator ? c.getState_Designator() : '') === 'U1') {
    const ps = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
    for (const p of (ps || [])) {
      const nm = String(p.getState_PinName ? p.getState_PinName() : '');
      if (/GPIO2_|VCCIO/.test(nm)) rk5.push({ num: String(p.getState_PinNumber()), name: nm });
    }
  }
}
return { ipexFound, ap6256, ipex, rk5 };
"""
r = invoke_js_body(SESSION, js, timeout_ms=90000)
if not r.get("ok"):
    print("ERR:", r)
    sys.exit(1)
res = r["parsed"]["value"]
print(json.dumps(res, ensure_ascii=False, indent=2))
