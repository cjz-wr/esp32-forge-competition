#!/usr/bin/env python3
"""Rebuild all 13 copper pours after zero-diff netlist sync -> verify LITERAL STRICT 6-LAYER DRC = 0
on the expanded 98.0 x 86.0 mm board, save final_drc_zero_verified.json, AND audit all 143 components' edge margin!"""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

REP_DIR = Path(__file__).resolve().parents[1] / "reports"
PCB_TAB = "972a1657e5b3ab07@6e36fd7efb59471e8319127861aa6df3"

js = f"""
const cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(()=>null);
if (!cur || cur.tabId !== {json.dumps(PCB_TAB)}) {{
  await eda.dmt_EditorControl.activateDocument({json.dumps(PCB_TAB)});
  await new Promise(r => setTimeout(r, 600));
}}

await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();

const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {{}};
const samples = {{}};
for (const grp of (drcRaw || [])) {{
  const nm = grp.name || 'DRC';
  let cnt = 0;
  for (const sub of (grp.list || [])) {{
    const items = sub.list || [];
    cnt += items.length;
    if (!samples[nm] && items.length) samples[nm] = items.slice(0, 3);
  }}
  if (cnt > 0) byType[nm] = (byType[nm] || 0) + cnt;
}}

const comps = (await eda.pcb_PrimitiveComponent.getAll().catch(()=>[])) || [];
const totalLines = ((await eda.pcb_PrimitiveLine.getAll().catch(()=>[])) || []).length;
const totalVias  = ((await eda.pcb_PrimitiveVia.getAll().catch(()=>[])) || []).length;
const totalPours = ((await eda.pcb_PrimitivePour.getAll().catch(()=>[])) || []).length;

// Audit all 143 components' minimum pad-to-board-edge clearance against 3858 x 3386 mil (98.0 x 86.0 mm)!
const W = 3858.0, H = 3386.0;
const edgeRows = [];
for (const c of comps) {{
  const des = String(c.getState_Designator ? (c.getState_Designator()||'') : '');
  const pads = (c.getState_Pads ? c.getState_Pads() : []) || [];
  let minMarginMil = 99999;
  let worstEdge = '';
  for (const p of pads) {{
    const px = Number(p.getState_X ? p.getState_X() : (p.x || 0));
    const py = Number(p.getState_Y ? p.getState_Y() : (p.y || 0));
    const pad = p.getState_Pad ? p.getState_Pad() : (p.pad || []);
    let rx = 10, ry = 10;
    if (Array.isArray(pad) && pad.length >= 3) {{
      const a = Number(pad[1]) || 20, b = Number(pad[2]) || a;
      const rot = ((Number(p.getState_Rotation ? p.getState_Rotation() : (p.rotation || 0)) % 180) + 180) % 180;
      const swap = (rot > 45 && rot < 135);
      rx = (swap ? b : a) / 2.0;
      ry = (swap ? a : b) / 2.0;
    }}
    const margins = [
      ['LEFT', px - rx],
      ['RIGHT', W - (px + rx)],
      ['BOTTOM', py - ry],
      ['TOP', H - (py + ry)],
    ];
    for (const [edge, m] of margins) {{
      if (m < minMarginMil) {{ minMarginMil = m; worstEdge = edge; }}
    }}
  }}
  edgeRows.push({{ des, minMil: Math.round(minMarginMil * 10) / 10, minMm: Math.round(minMarginMil * 0.0254 * 100) / 100, edge: worstEdge }});
}}
edgeRows.sort((a, b) => a.minMil - b.minMil);

return {{
  drcPassed, byType, samples,
  boardMm: [98.0, 86.0],
  totalComps: comps.length, totalLines, totalVias, totalPours,
  tightest12: edgeRows.slice(0, 12),
  under150mmCount: edgeRows.filter(r => r.minMm < 1.50).length
}};
"""

res = invoke_js_body(r6.SESSION, js, timeout_ms=120000)["parsed"]["value"]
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
        "minPadToEdgeMm": res["tightest12"][0]["minMm"] if res["tightest12"] else None,
        "under150mmCount": res["under150mmCount"],
    }, indent=2), encoding="utf-8")
    print("\n*** LITERAL STRICT 6-LAYER DRC = 0 (98.0 x 86.0 mm) + EDGE AUDIT SAVED! ***", flush=True)
