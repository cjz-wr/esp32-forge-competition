#!/usr/bin/env python3
"""Extend PCB1 BoardOutline + 4 full-board GND pours by +1.0mm (98.0 x 85.0 -> 98.0 x 86.0 mm, y=3346->3386),
nudge C_HDMI5V silkscreen to (2265, 3330), rebuild all 13 copper pours, save, and verify literal DRC = 0!
Runs directly on the active PCB1 tab (zero tab-switch risk)."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

REP_DIR = Path(__file__).resolve().parents[1] / "reports"

js = r"""
const W = 3858.0, H = 3386.0; // 98.0 x 86.0 mm (<= 100x100mm JLCPCB 6L free prototype!)
const out = {};

// 1. Delete any stale BoardOutline polylines/lines on Layer 11, then draw crisp 98.0 x 86.0 mm outline!
const oldBoPolys = ((await eda.pcb_PrimitivePolyline.getAll().catch(()=>[])) || []).filter(p => p && p.getState_Layer && p.getState_Layer() === 11);
if (oldBoPolys.length) await eda.pcb_PrimitivePolyline.delete(oldBoPolys.map(p => p.getState_PrimitiveId())).catch(()=>{});
const oldBoLines = ((await eda.pcb_PrimitiveLine.getAll().catch(()=>[])) || []).filter(l => l && l.getState_Layer && l.getState_Layer() === 11);
if (oldBoLines.length) await eda.pcb_PrimitiveLine.delete(oldBoLines.map(l => l.getState_PrimitiveId())).catch(()=>{});

// Use closed polyline path ['R', 0, H, W, H, 0, 20]!
let boPoly = eda.pcb_MathPolygon.createPolygon(['R', 0, H, W, H, 0, 20]);
out.boPolyType = boPoly ? typeof boPoly : 'null';
let boRes = null;
try {
  boRes = await eda.pcb_PrimitivePolyline.create('', 11, boPoly, 10, false);
} catch (e) {
  out.boErr1 = String(e);
  try {
    const p2 = eda.pcb_MathPolygon.createPolygon([0, 0, 'L', W, 0, W, H, 0, H, 0, 0]);
    boRes = await eda.pcb_PrimitivePolyline.create('', 11, p2, 10, false);
  } catch (e2) {
    out.boErr2 = String(e2);
  }
}
out.boardOutlineId = boRes && boRes.getState_PrimitiveId ? boRes.getState_PrimitiveId() : null;

// 2. Replace ONLY the 4 full-board GND pours (L1, L2, L15, L18) with expanded 98.0 x 86.0 mm (14mil pullback)
const oldGndPours = ((await eda.pcb_PrimitivePour.getAll().catch(()=>[])) || []).filter(
  p => p && p.getState_Net() === 'GND' && [1, 2, 15, 18].includes(p.getState_Layer())
);
out.deletedGndPours = oldGndPours.length;
if (oldGndPours.length) {
  await eda.pcb_PrimitivePour.delete(oldGndPours.map(p => p.getState_PrimitiveId())).catch(e => { out.delPourErr = String(e); });
}
const pourRect = ['R', 14, H - 14, W - 28, H - 28, 0, 0]; // x: 14..3844, y: 14..3372 (0.36mm pullback)
const createdPours = [];
for (const ly of [15, 18, 1, 2]) {
  try {
    const poly = eda.pcb_MathPolygon.createPolygon(pourRect);
    const pr = await eda.pcb_PrimitivePour.create('GND', ly, poly, 'solid');
    createdPours.push({ layer: ly, id: pr && pr.getState_PrimitiveId ? pr.getState_PrimitiveId() : null });
  } catch (e) {
    createdPours.push({ layer: ly, err: String(e) });
  }
}
out.createdPours = createdPours;

// 3. Move C_HDMI5V silkscreen designator to (2265, 3330) cleanly inside expanded top margin!
const attrs = await eda.pcb_PrimitiveAttribute.getAll().catch(()=>[]);
let silkMoved = false;
for (const a of (attrs || [])) {
  if (a && String(a.getState_Value ? a.getState_Value() : '') === 'C_HDMI5V') {
    a.setState_X(2265);
    a.setState_Y(3330);
    await a.done().catch(e => { out.silkErr = String(e); });
    silkMoved = true;
  }
}
out.cHdmi5vSilkMoved = silkMoved;

// 4. Rebuild all 13 copper pours and save PCB!
try { out.rebuild = await eda.pcb_PrimitivePour.rebuildAllCopperRegions(); } catch (e) { out.rebuildErr = String(e); }
try { out.saved = await eda.pcb_Document.save(); } catch (e) { out.saveErr = String(e); }

// 5. Run strict native DRC!
let drcPassed = false, drcRaw = [];
try {
  drcPassed = await eda.pcb_Drc.check(true, false, false);
  drcRaw = await eda.pcb_Drc.check(true, false, true);
} catch (e) { out.drcErr = String(e); }
const byType = {};
const samples = {};
for (const grp of (drcRaw || [])) {
  const nm = grp.name || 'DRC';
  let cnt = 0;
  for (const sub of (grp.list || [])) {
    const items = sub.list || [];
    cnt += items.length;
    if (!samples[nm] && items.length) samples[nm] = items.slice(0, 3);
  }
  if (cnt > 0) byType[nm] = (byType[nm] || 0) + cnt;
}

const totalComps = ((await eda.pcb_PrimitiveComponent.getAll().catch(()=>[])) || []).length;
const totalLines = ((await eda.pcb_PrimitiveLine.getAll().catch(()=>[])) || []).length;
const totalVias  = ((await eda.pcb_PrimitiveVia.getAll().catch(()=>[])) || []).length;
const totalPours = ((await eda.pcb_PrimitivePour.getAll().catch(()=>[])) || []).length;

out.drcPassed = drcPassed;
out.byType = byType;
out.samples = samples;
out.boardMm = [98.0, 86.0];
out.totalComps = totalComps;
out.totalLines = totalLines;
out.totalVias = totalVias;
out.totalPours = totalPours;
return out;
"""

raw = invoke_js_body(r6.SESSION, js, timeout_ms=120000)
if "value" not in raw.get("parsed", {}):
    print("RAW ERR:", json.dumps(raw, indent=2, ensure_ascii=False)[:1500])
    sys.exit(1)
res = raw["parsed"]["value"]
print(json.dumps(res, indent=2, ensure_ascii=False))

if res["drcPassed"] and not res["byType"]:
    rep = REP_DIR / "final_drc_zero_verified.json"
    rep.write_text(json.dumps({
        "drcPassed": True,
        "byType": {},
        "boardMm": [98.0, 86.0],
        "boardMil": [3858.0, 3386.0],
        "totalComps": res["totalComps"],
        "totalLines": res["totalLines"],
        "totalVias": res["totalVias"],
        "totalPours": res["totalPours"],
    }, indent=2), encoding="utf-8")
    print("\n*** LITERAL STRICT 6-LAYER DRC = 0 (98.0 x 86.0 mm) SAVED TO", rep, "***", flush=True)
