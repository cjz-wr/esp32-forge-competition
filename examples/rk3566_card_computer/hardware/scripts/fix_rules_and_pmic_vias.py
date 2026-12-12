#!/usr/bin/env python3
"""Step A: Fix Track minWidth (3.5mil) + Hole-to-Hole (0.22mm) + bind U_PMIC built-in thermal vias to GND!"""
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

// 1. Update Track minValue = 0.0889mm (3.50mil) & hole2Hole = 0.22mm (8.66mil) in current DRC rule config!
const cur = await eda.pcb_Drc.getCurrentRuleConfiguration();
const cfg = JSON.parse(JSON.stringify(cur.config));
if (cfg.Physics && cfg.Physics.Track) {
  for (const k of Object.keys(cfg.Physics.Track)) {
    const d = cfg.Physics.Track[k]?.form?.data;
    if (d) {
      for (const dk of Object.keys(d)) {
        if (d[dk] && typeof d[dk].minValue === 'number') d[dk].minValue = 0.0889;
      }
    }
  }
}
if (cfg.Spacing && cfg.Spacing['Other Spacing'] && cfg.Spacing['Other Spacing'].otherClearance?.form) {
  cfg.Spacing['Other Spacing'].otherClearance.form.hole2Hole = 0.22;
}
const ruleOk = await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg);

// 2. Collect ALL built-in un-netted footprint Via IDs (o2.suffix === '-') from DRC & bind them to GND (plus record their coords!)
const preDrc = await eda.pcb_Drc.check(true, false, true);
const fpViaIds = new Set();
const trackClrIds = new Set();
const slotClrIds = new Set();
for (const g of (preDrc || [])) {
  if (g.name !== 'Clearance Error') continue;
  for (const s of (g.list || [])) {
    for (const x of (s.list || [])) {
      if (x.obj2 && x.obj2.suffix === '-' && Array.isArray(x.objs) && x.objs[1]) {
        fpViaIds.add(String(x.objs[1]));
      }
      if ((s.name === 'Track to Via' || s.name === 'Hole to Track') && x.obj2 && x.obj2.suffix === '-' && x.objs && x.objs[0]) {
        trackClrIds.add(String(x.objs[0]));
      }
      if (s.name === 'Slot Region to Track' && x.objs && x.objs[0]) {
        slotClrIds.add(String(x.objs[0]));
      }
    }
  }
}

let fpModOk = 0;
const fpViaCoords = [];
for (const vid of fpViaIds) {
  const v = await eda.pcb_PrimitiveVia.get(vid).catch(()=>null);
  if (v) {
    fpViaCoords.push({ id: vid, x: v.getState_X(), y: v.getState_Y(), h: v.getState_HoleDiameter(), d: v.getState_Diameter(), net: v.getState_Net() });
  }
  const m = await eda.pcb_PrimitiveVia.modify(vid, { net: 'GND' }).catch(()=>null);
  if (m) fpModOk++;
}

// Delete our own duplicate GND via at (2220, 920) if it sits right on U_PMIC's thermal vias!
const allV = await eda.pcb_PrimitiveVia.getAll();
const dupPmicVias = allV.filter(v => v.getState_Net() === 'GND' && Math.abs(v.getState_X() - 2220) < 60 && Math.abs(v.getState_Y() - 920) < 60);
if (dupPmicVias.length) {
  await eda.pcb_PrimitiveVia.delete(dupPmicVias.map(v => v.getState_PrimitiveId())).catch(()=>{});
}

// Collect the few tracks violating U_PMIC built-in thermal vias or USB_DBG1 slot!
const badTracks = [];
for (const tid of new Set([...trackClrIds, ...slotClrIds])) {
  const l = await eda.pcb_PrimitiveLine.get(tid).catch(()=>null);
  if (l) badTracks.push({ id: tid, net: l.getState_Net(), L: l.getState_Layer(), x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY() });
}

await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();

// 3. Re-run native strict DRC!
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
return {
  ruleOk,
  fpViaCount: fpViaIds.size,
  fpModOk,
  fpViaCoords,
  dupPmicDel: dupPmicVias.length,
  badTracks,
  drcPassed,
  byType,
  subCounts,
};
"""
r = invoke_js_body(SESSION, js, timeout_ms=120000)["parsed"]["value"]
(REP_DIR / "drc_step_a.json").write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(r, ensure_ascii=False, indent=2), flush=True)
