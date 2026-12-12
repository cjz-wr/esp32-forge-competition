#!/usr/bin/env python3
"""Introspect exact real symbol pins of C138388 (HDMI-A 19P), C5350875 (ESD5304D), and C8598 (B5819W)."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"

js = r"""
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const tab4 = await eda.dmt_EditorControl.openDocument(pages[3].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab4).catch(()=>{});
const sysLib = await eda.lib_LibrariesList.getSystemLibraryUuid();

async function probe(lcsc) {
  let dev = await eda.lib_Device.getByLcscIds(lcsc, sysLib).catch(()=>null);
  if (Array.isArray(dev)) dev = dev[0];
  if (!dev) {
    const items = await eda.lib_Device.search(lcsc, undefined, undefined, undefined, 5, 1).catch(()=>[]);
    dev = (items || []).find(x => x.supplierId === lcsc) || (items || [])[0];
  }
  if (!dev) return { err: 'not found' };
  const c = await eda.sch_PrimitiveComponent.create(dev, 2200, 300, undefined, 0, false, false, false);
  const cid = c.getState_PrimitiveId();
  const ps = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid)) || [];
  const pins = ps.map(p => ({ num: String(p.getState_PinNumber()), name: String(p.getState_PinName()), x: p.getState_X(), y: p.getState_Y() }));
  await eda.sch_PrimitiveComponent.delete(cid).catch(()=>{});
  return { lcsc: dev.supplierId, name: dev.name, fp: dev.footprintName, pinCount: pins.length, pins };
}

return {
  hdmi: await probe('C138388'),
  esd: await probe('C5350875'),
  diode: await probe('C8598'),
};
"""
res = invoke_js_body(SESSION, js, timeout_ms=60000)["parsed"]["value"]
print(json.dumps(res, ensure_ascii=False, indent=2))
