#!/usr/bin/env python3
"""Clean up 6 minor overlaps + restore U_HUB.12 GND & C7.1 +3V3 on P3, then verify global strict ERC=0."""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "c9b08111-7637-42ce-bbed-1421680da351"

JS = r"""
async function moveAndRewire(pageUuid, specs) {
  await eda.dmt_EditorControl.openDocument(pageUuid);
  await new Promise(r => setTimeout(r, 350));
  const allC = await eda.sch_PrimitiveComponent.getAll(undefined, false);
  const allW = await eda.sch_PrimitiveWire.getAll().catch(() => []);
  const allA = await eda.sch_PrimitiveAttribute.getAll().catch(() => []);
  const compIds = new Set(allC.map(c => String(c.getState_PrimitiveId())));
  const delW = new Set(), delF = new Set(), delA = new Set();

  for (const s of specs) {
    const c = allC.find(x => String(x.getState_Designator ? x.getState_Designator() : '') === s.ref);
    if (!c) continue;
    const ox = c.getState_X(), oy = c.getState_Y();
    for (const w of allW) {
      const ln = w.getState_Line ? w.getState_Line() : [];
      const fl = Array.isArray(ln[0]) ? ln.flat() : ln;
      if (fl.length >= 4 && Math.abs(fl[0] - ox) <= 5 && Math.abs(fl[2] - ox) <= 5 && Math.min(fl[1], fl[3]) >= oy - 55 && Math.max(fl[1], fl[3]) <= oy + 55) {
        delW.add(w.getState_PrimitiveId());
      }
    }
    for (const f of allC) {
      const ct = String(f.getState_ComponentType ? f.getState_ComponentType() : '').toLowerCase();
      if (ct === 'netflag' && Math.abs(f.getState_X() - ox) <= 5 && Math.abs(f.getState_Y() - oy) <= 55) {
        delF.add(f.getState_PrimitiveId());
      }
    }
    for (const a of allA) {
      const p = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
      const k = String(a.getState_Key ? a.getState_Key() : '');
      if (k === 'Name' && (!p || !compIds.has(p)) && Math.abs(a.getState_X() - ox) <= 5 && Math.abs(a.getState_Y() - oy) <= 55) {
        delA.add(a.getState_PrimitiveId());
      }
    }
    c.setState_X(s.x);
    c.setState_Y(s.y);
    await c.done();
  }
  if (delW.size) await eda.sch_PrimitiveWire.delete([...delW]);
  if (delF.size) await eda.sch_PrimitiveComponent.delete([...delF]);
  if (delA.size) await eda.sch_PrimitiveAttribute.delete([...delA]);

  for (const s of specs) {
    const c = allC.find(x => String(x.getState_Designator ? x.getState_Designator() : '') === s.ref);
    if (!c) continue;
    const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
    const sorted = [...pins].sort((a, b) => b.getState_Y() - a.getState_Y());
    const tx = sorted[0].getState_X(), ty = sorted[0].getState_Y();
    const bx = sorted[sorted.length - 1].getState_X(), by = sorted[sorted.length - 1].getState_Y();
    await eda.sch_PrimitiveWire.create([[tx, ty, tx, ty + 20]]);
    if (s.tk === 'Power') await eda.sch_PrimitiveComponent.createNetFlag('Power', s.tn, tx, ty + 20, 0, false);
    else await eda.sch_PrimitiveAttribute.createNetLabel(tx, ty + 20, s.tn);
    await eda.sch_PrimitiveWire.create([[bx, by, bx, by - 20]]);
    if (s.bk === 'Ground') await eda.sch_PrimitiveComponent.createNetFlag('Ground', s.bn, bx, by - 20, 0, false);
    else await eda.sch_PrimitiveAttribute.createNetLabel(bx, by - 20, s.bn);
  }
  await eda.sch_Document.save();
  const ov = await eda.sch_Document.checkComponentOverlaps().catch(() => ({}));
  return (ov && ov.overlaps) ? ov.overlaps.length : -1;
}

const rP5 = await moveAndRewire('98d81fee158b8156', [
  { ref: 'C_D6B',  x: 1365, y: 455, tn: 'VCC_DRAM',  tk: 'Power', bn: 'GND',       bk: 'Ground' },
  { ref: 'C_D6C',  x: 1425, y: 455, tn: 'VCC_DRAM',  tk: 'Power', bn: 'GND',       bk: 'Ground' },
  { ref: 'C_RST1', x: 1210, y: 740, tn: 'SYS_RESET', tk: 'Label', bn: 'GND',       bk: 'Ground' },
  { ref: 'R_RST1', x: 1280, y: 740, tn: '+3V3_SOC',  tk: 'Power', bn: 'SYS_RESET', bk: 'Label' },
]);

const rP2 = await moveAndRewire('8b4ae9b18eadee4c', [
  { ref: 'C_DR13', x: 1010, y: 690, tn: '+1V8', tk: 'Power', bn: 'GND', bk: 'Ground' },
  { ref: 'C_DR14', x: 1070, y: 690, tn: '+1V8', tk: 'Power', bn: 'GND', bk: 'Ground' },
  { ref: 'C_DR15', x: 1130, y: 690, tn: '+1V8', tk: 'Power', bn: 'GND', bk: 'Ground' },
  { ref: 'C_DR16', x: 1190, y: 690, tn: '+1V8', tk: 'Power', bn: 'GND', bk: 'Ground' },
]);

const rP3 = await moveAndRewire('ca7408d677821a8c', [
  { ref: 'C_CPU3', x: 470, y: 615, tn: 'VDD_CPU', tk: 'Power', bn: 'GND', bk: 'Ground' },
]);

// Fix U_HUB.12 (GND) & C7.1 (+3V3) on P3
await eda.dmt_EditorControl.openDocument('ca7408d677821a8c');
await new Promise(r => setTimeout(r, 300));
await eda.sch_PrimitiveWire.create([[830, 455, 860, 455]]);
await eda.sch_PrimitiveWire.create([[860, 455, 860, 435]]);
await eda.sch_PrimitiveComponent.createNetFlag('Ground', 'GND', 860, 435, 0, false);
await eda.sch_PrimitiveWire.create([[790, 320, 790, 340]]);
await eda.sch_PrimitiveComponent.createNetFlag('Power', '+3V3', 790, 340, 0, false);
await eda.sch_Document.save();

await eda.sch_Netlist.getNetlist().catch(() => '');
await new Promise(r => setTimeout(r, 1200));
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercDetails = await eda.sch_Drc.check(true, false, true);
return { overlaps: { P5: rP5, P2: rP2, P3: rP3 }, ercPassed, ercCount: (ercDetails || []).length, ercSample: (ercDetails || []).slice(0, 5) };
"""

res = invoke_js_body(SESSION, JS, timeout_ms=90000)
print(json.dumps(res.get("parsed", {}).get("value", res), ensure_ascii=False, indent=2))
sys.exit(0 if ((res.get("parsed") or {}).get("value") or {}).get("ercPassed") else 1)
