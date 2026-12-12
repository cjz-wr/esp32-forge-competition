#!/usr/bin/env python3
"""Nudge U_ESD1/2 18mil south (2910->2892) for a 23.6mil clean J_HDMI->U_ESD fanout channel,
delete the 2 floating PMIC_PWRON stubs, rebuild pours, verify literal DRC = 0!"""
import json, math, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

DEL_IDS = [
    # 8 offending J_HDMI -> U_ESD segments (pins 3, 4, 9, 10)
    "915e3c5c7d33e02a", "515c1027a7793130",
    "347cdc0f291ad318", "371849a82c977a2d",
    "c3b91197893a21a3", "c9071ed8d18b57fd",
    "82685f7522578400", "152dccb55e66f9cd",
    # 2 floating PMIC_PWRON stubs
    "acf83b565762432c", "bccebaada40c05c3",
]

js = f"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});

// Delete offending 10 tracks + all local L1 tracks directly touching U_ESD1/2 (x=1700..1920, y=2875..2965)
await eda.pcb_PrimitiveLine.delete({json.dumps(DEL_IDS)}).catch(()=>{{}});
const allLines = await eda.pcb_PrimitiveLine.getAll();
const extraDel = [];
const tmds = new Set(['HDMI_TX_D2P','HDMI_TX_D2N','HDMI_TX_D1P','HDMI_TX_D1N','HDMI_TX_D0P','HDMI_TX_D0N','HDMI_TX_CLKP','HDMI_TX_CLKN','GND']);
for (const l of allLines) {{
  if (l.getState_Layer() !== 1) continue;
  const net = String(l.getState_Net() || '');
  if (!tmds.has(net)) continue;
  const x1 = l.getState_StartX(), y1 = l.getState_StartY(), x2 = l.getState_EndX(), y2 = l.getState_EndY();
  const mx = (x1 + x2) * 0.5, my = (y1 + y2) * 0.5;
  if (mx >= 1695 && mx <= 1925 && my >= 2880 && my <= 2998) {{
    extraDel.push(l.getState_PrimitiveId());
  }}
}}
if (extraDel.length) await eda.pcb_PrimitiveLine.delete(extraDel);

// Move U_ESD1 & U_ESD2 from y=2910 -> y=2892 (creates 23.6mil clear fanout channel!)
const comps = await eda.pcb_PrimitiveComponent.getAll();
for (const c of comps) {{
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  if (des === 'U_ESD1') await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {{ x: 1752, y: 2892, rotation: 0 }});
  if (des === 'U_ESD2') await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {{ x: 1870, y: 2892, rotation: 0 }});
}}

// Re-read exact pads of J_HDMI, U_ESD1, U_ESD2
const comps2 = await eda.pcb_PrimitiveComponent.getAll();
const padOwner = {{}};
for (const c of comps2) {{
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const cid = String(c.getState_PrimitiveId());
  for (const r of (c.getState_Pads ? c.getState_Pads() : []) || []) {{
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    padOwner[cid + sid] = des; padOwner[sid] = des;
  }}
}}
const pads = await eda.pcb_PrimitivePad.getAll();
const byKey = {{}};
for (const p of pads) {{
  const des = padOwner[String(p.getState_PrimitiveId())] || '';
  if (des === 'J_HDMI' || des === 'U_ESD1' || des === 'U_ESD2') {{
    byKey[des + ':' + String(p.getState_PadNumber())] = {{ x: p.getState_X(), y: p.getState_Y(), net: String(p.getState_Net() || '') }};
  }}
}}

// 1. Flow-through U_ESD1/2 internal straight links (1<->10, 2<->9, 4<->7, 5<->6)
for (const des of ['U_ESD1', 'U_ESD2']) {{
  for (const [pa, pb] of [['1','10'],['2','9'],['4','7'],['5','6']]) {{
    const a = byKey[des + ':' + pa], b = byKey[des + ':' + pb];
    await eda.pcb_PrimitiveLine.create(a.net, 1, a.x, a.y, b.x, b.y, 3.55);
  }}
}}

// 2. Clean 45-deg J_HDMI -> U_ESD1/2 top-row links strictly inside y=2923..2944!
//    J_HDMI pins 1..12 bottom pad edge is y=2945.7; U_ESD1/2 top pad edge is y=2922.1.
//    Wait: drop straight down from J_HDMI pad center (y=2996.9) to y=2940.0 (5.7mil clear of neighbor J_HDMI pads!),
//    then 45-deg (dy=|dx|=9.8mil -> y=2930.2, 8.1mil clear of U_ESD1_8 at y=2922.1!), then straight down to pe.y!
for (const [jnum, edes, epin] of [
  ['1','U_ESD1','10'], ['3','U_ESD1','9'], ['4','U_ESD1','7'], ['6','U_ESD1','6'],
  ['7','U_ESD2','10'], ['9','U_ESD2','9'], ['10','U_ESD2','7'], ['12','U_ESD2','6'],
]) {{
  const pj = byKey['J_HDMI:' + jnum], pe = byKey[edes + ':' + epin];
  const ym = 2940.0;
  const dx = Math.abs(pe.x - pj.x);
  const y2 = ym - dx;
  await eda.pcb_PrimitiveLine.create(pj.net, 1, pj.x, pj.y, pj.x, ym, 3.55);
  await eda.pcb_PrimitiveLine.create(pj.net, 1, pj.x, ym, pe.x, y2, 3.55);
  await eda.pcb_PrimitiveLine.create(pj.net, 1, pe.x, y2, pe.x, pe.y, 3.55);
}}

// 3. Reconnect U_ESD1/2 bottom pins (1,2,4,5) vertically down to their existing L1 stubs/vias just below y=2880,
//    and connect U_ESD1/2 GND pins (3,8) to their nearest GND via!
const allVias = await eda.pcb_PrimitiveVia.getAll();
const linesNow = await eda.pcb_PrimitiveLine.getAll();
for (const des of ['U_ESD1', 'U_ESD2']) {{
  for (const gnum of ['3', '8']) {{
    const pg = byKey[des + ':' + gnum];
    // Find nearest GND via within 60mil
    let bestV = null, bestD = 999;
    for (const v of allVias) {{
      if (String(v.getState_Net()||'') !== 'GND') continue;
      const d = Math.hypot(v.getState_X() - pg.x, v.getState_Y() - pg.y);
      if (d < bestD) {{ bestD = d; bestV = v; }}
    }}
    if (bestV && bestD <= 65) {{
      await eda.pcb_PrimitiveLine.create('GND', 1, pg.x, pg.y, bestV.getState_X(), bestV.getState_Y(), 3.8);
    }}
  }}
  for (const pnum of ['1', '2', '4', '5']) {{
    const pp = byKey[des + ':' + pnum];
    // Find nearest L1 track endpoint or via of same net within 50mil
    let bestPt = null, bestD = 999;
    for (const l of linesNow) {{
      if (l.getState_Layer() !== 1 || String(l.getState_Net()||'') !== pp.net) continue;
      for (const [lx, ly] of [[l.getState_StartX(), l.getState_StartY()], [l.getState_EndX(), l.getState_EndY()]]) {{
        if (ly >= pp.y - 2) continue;
        const d = Math.hypot(lx - pp.x, ly - pp.y);
        if (d < bestD) {{ bestD = d; bestPt = [lx, ly]; }}
      }}
    }}
    for (const v of allVias) {{
      if (String(v.getState_Net()||'') !== pp.net) continue;
      const d = Math.hypot(v.getState_X() - pp.x, v.getState_Y() - pp.y);
      if (d < bestD) {{ bestD = d; bestPt = [v.getState_X(), v.getState_Y()]; }}
    }}
    if (bestPt && bestD <= 45) {{
      await eda.pcb_PrimitiveLine.create(pp.net, 1, pp.x, pp.y, bestPt[0], bestPt[1], 3.55);
    }}
  }}
}}

// Update U_ESD1/2 silkscreen y=2892
const allAttrs = (await eda.pcb_PrimitiveAttribute.getAll().catch(()=>[])) || [];
for (const a of allAttrs) {{
  if (String(a.getState_Key ? a.getState_Key() : '') !== 'Designator') continue;
  const val = String(a.getState_Value ? a.getState_Value() : '');
  if (val === 'U_ESD1' || val === 'U_ESD2') {{
    if (a.setState_Y) a.setState_Y(2892);
    if (a.done) await a.done();
  }}
}}

await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {{}};
const details = [];
for (const grp of (drcRaw || [])) {{
  byType[grp.name || 'DRC'] = grp.count !== undefined ? grp.count : (grp.list ? grp.list.length : 1);
  for (const s of (grp.list || [])) {{
    for (const o of (s.list || []).slice(0, 5)) details.push([grp.name, s.name, o.net, o.obj1, o.obj2]);
  }}
}}
return {{ extraDel: extraDel.length, drcPassed, byType, details: details.slice(0, 12) }};
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=120000)["parsed"]["value"]
print(json.dumps(res, indent=2))
sys.exit(0 if res.get("drcPassed") else 1)
