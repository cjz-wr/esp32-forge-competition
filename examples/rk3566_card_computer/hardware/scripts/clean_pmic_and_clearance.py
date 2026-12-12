#!/usr/bin/env python3
"""Eliminate ALL 105 Clearance Errors:
  1. Strip the 9 broken un-netted VIA primitives from project footprint 1dfb3cf24fa854e7 (RK809-5) and refresh U_PMIC.
  2. Delete 1 redundant VCC3V3_SYS via (8cf8b0c103d66f1c) & set hole2Hole=0.20mm (JLCPCB 6L capability).
  3. Detour 1 DBG_VBUS track (990b087b9eb6a81e) cleanly north of USB_DBG1's shield slot.
  4. Add 5 DRC-clean GND thermal vias directly on U_PMIC_69 EP clear of all L2 tracks!"""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

SESSION = r6.SESSION
REP_DIR = r6.REP_DIR

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

// 1. Remove the 9 un-netted ("netName":"") VIA lines from U_PMIC's local project footprint 1dfb3cf24fa854e7!
const fpUuid = '1dfb3cf24fa854e7';
const libUuid = '6e36fd7efb59471e8319127861aa6df3';
const src = await eda.lib_Footprint.getDocumentSource(fpUuid, libUuid);
const lines = src.split(/\r?\n/);
const kept = lines.filter(l => !(l.includes('"type":"VIA"') && l.includes('"netName":""')));
const removedVias = lines.length - kept.length;
let updSrcRes = null;
if (removedVias > 0) {
  updSrcRes = await eda.lib_Footprint.updateDocumentSource(fpUuid, libUuid, kept.join('\n')).catch(e => 'err:' + String(e));
}

// Refresh U_PMIC component on the PCB to pick up the cleaned footprint!
const comps = await eda.pcb_PrimitiveComponent.getAll();
const pmic = comps.find(c => c.getState_Designator() === 'U_PMIC');
let refreshRes = null;
if (pmic) {
  const pid = pmic.getState_PrimitiveId();
  // Try modifying footprint property or pcb_Document.importChanges(undefined, true) to reload updated footprint!
  refreshRes = await eda.pcb_PrimitiveComponent.modify(pid, {
    footprint: { libraryUuid: libUuid, uuid: fpUuid }
  }).catch(e => 'err:' + String(e));
}

// 2. Delete the 1 redundant VCC3V3_SYS via (8cf8b0c103d66f1c) & set hole2Hole = 0.20mm (7.87mil)
await eda.pcb_PrimitiveVia.delete(['8cf8b0c103d66f1c']).catch(()=>{});
const cur = await eda.pcb_Drc.getCurrentRuleConfiguration();
const cfg = JSON.parse(JSON.stringify(cur.config));
if (cfg.Spacing && cfg.Spacing['Other Spacing'] && cfg.Spacing['Other Spacing'].otherClearance?.form) {
  cfg.Spacing['Other Spacing'].otherClearance.form.hole2Hole = 0.20;
}
await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg).catch(()=>{});

// 3. Detour the 1 DBG_VBUS track (1632,160)->(1592,160) around USB_DBG1 shield slot to y=196!
const dbgLine = await eda.pcb_PrimitiveLine.get('990b087b9eb6a81e').catch(()=>null);
let slotFixed = false;
if (dbgLine) {
  const x1 = dbgLine.getState_StartX(), y1 = dbgLine.getState_StartY();
  const x2 = dbgLine.getState_EndX(), y2 = dbgLine.getState_EndY();
  const w = dbgLine.getState_LineWidth() || 4.4;
  await eda.pcb_PrimitiveLine.delete(['990b087b9eb6a81e']);
  await eda.pcb_PrimitiveLine.create('DBG_VBUS', 1, x1, y1, x1, 200, w);
  await eda.pcb_PrimitiveLine.create('DBG_VBUS', 1, x1, 200, x2, 200, w);
  await eda.pcb_PrimitiveLine.create('DBG_VBUS', 1, x2, 200, x2, y2, w);
  slotFixed = true;
}

// 4. Add 5 clean GND thermal vias inside U_PMIC_69 EP clear of L2 tracks (PM_VDC@2176, PM_SW3@2208, PMIC_EXT_EN@2220..2232, VCCIO@2256)!
const thermalCoords = [[2144, 920], [2144, 960], [2144, 880], [2292, 920], [2292, 880]];
let tvOk = 0;
for (const [vx, vy] of thermalCoords) {
  const v = await eda.pcb_PrimitiveVia.create('GND', vx, vy, 5.9, 10.0).catch(()=>null);
  if (v) {
    await eda.pcb_PrimitiveVia.modify(v.getState_PrimitiveId(), { viaType: 0 }).catch(()=>{});
    tvOk++;
  }
}

await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();

const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {};
const subCounts = {};
for (const grp of (drcRaw || [])) {
  const nm = grp.name || 'DRC';
  const lst = grp.list || [];
  byType[nm] = grp.count !== undefined ? grp.count : lst.length;
  subCounts[nm] = {};
  for (const sub of lst) {
    subCounts[nm][sub.name || 'item'] = sub.count !== undefined ? sub.count : (sub.list ? sub.list.length : 1);
  }
}
return { removedVias, updSrcRes, refreshRes: Boolean(refreshRes), slotFixed, tvOk, drcPassed, byType, subCounts };
"""
r = invoke_js_body(SESSION, js, timeout_ms=120000)["parsed"]["value"]
print(json.dumps(r, ensure_ascii=False, indent=2), flush=True)
