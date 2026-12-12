#!/usr/bin/env python3
"""Stage B1: Non-destructive PCB ECO import & placement of AP6256 + U.FL IPEX + 8 support passives
in the wide-open left board-edge pocket (x=120..960, y=1750..2560), touching ZERO existing routes!
"""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

# First import ECO changes non-destructively and inspect U_WIFI + J_ANT real pad offsets!
js_import = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

const preLines = (await eda.pcb_PrimitiveLine.getAll()).length;
const preVias = (await eda.pcb_PrimitiveVia.getAll()).length;
const prePours = (await eda.pcb_PrimitivePour.getAll()).length;

// Non-destructive Update PCB from Schematic (autoConfirm = true)!
const imp = await eda.pcb_Document.importChanges(undefined, true).catch(e => ({ err: String(e) }));
await new Promise(r => setTimeout(r, 800));

const postLines = (await eda.pcb_PrimitiveLine.getAll()).length;
const postVias = (await eda.pcb_PrimitiveVia.getAll()).length;
const postPours = (await eda.pcb_PrimitivePour.getAll()).length;
const allComps = await eda.pcb_PrimitiveComponent.getAll();
const newRefs = new Set(['U_WIFI','J_ANT','R_WL_RF','L_WL','C_WL_LDO','C_WL_VBAT1','C_WL_VBAT2','C_WL_IO','R_WL_ON','R_BT_ON']);
const foundNew = [];
for (const c of allComps) {
  const d = String(c.getState_Designator ? c.getState_Designator() : '');
  if (newRefs.has(d)) {
    foundNew.push({ id: c.getState_PrimitiveId(), des: d, x: c.getState_X(), y: c.getState_Y(), rot: c.getState_Rotation() });
  }
}
await eda.pcb_Document.save();
return { imp, preLines, postLines, preVias, postVias, prePours, postPours, totalComps: allComps.length, foundNew };
"""
res = invoke_js_body(SESSION, js_import, timeout_ms=120000)["parsed"]["value"]
print(json.dumps(res, ensure_ascii=False, indent=2))
