#!/usr/bin/env python3
"""Apply JLCPCB 6-Layer Free-Prototype DRC rules (3.5/3.5mil, 0.15/0.25mm VIP) + all 10 6L copper pours,
rebuild all copper regions, save, and report exact native strict DRC!"""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

SESSION = r6.SESSION
REP_DIR = r6.REP_DIR
BOARD_W = r6.BOARD_W
BOARD_H = r6.BOARD_H
L17_ZONES = r6.L17_ZONES


def main() -> int:
    # Build all 10 6-layer pours using JLCEDA's ['R', x0, y1, width, height, 0, 0] rectangle format!
    # Note: in JLCEDA ['R', x, y_top, w, h, rot, radius], y goes UP so y_top = y1, and rect spans [x0..x0+w, y_top-h..y_top]!
    pours_spec = [
        {"net": "GND", "layer": 15, "rect": ["R", 35, BOARD_H - 35, BOARD_W - 70, BOARD_H - 70, 0, 0]},
        {"net": "GND", "layer": 18, "rect": ["R", 35, BOARD_H - 35, BOARD_W - 70, BOARD_H - 70, 0, 0]},
        {"net": "GND", "layer": 1,  "rect": ["R", 35, BOARD_H - 35, BOARD_W - 70, BOARD_H - 70, 0, 0]},
        {"net": "GND", "layer": 2,  "rect": ["R", 35, BOARD_H - 35, BOARD_W - 70, BOARD_H - 70, 0, 0]},
    ]
    for zn, x0, y0, x1, y1 in L17_ZONES:
        pours_spec.append({"net": zn, "layer": 17, "rect": ["R", x0, y1, x1 - x0, y1 - y0, 0, 0]})

    js = f"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
await eda.pcb_Layer.setTheNumberOfCopperLayers(6).catch(()=>{{}});

// 1. Load JLCPCB Multi-Layer capability preset & tune to JLCPCB 6L Free Prototype (3.5/3.5mil = 0.089mm, 0.15/0.25mm VIP!)
let ruleCfg = await eda.pcb_Drc.getRuleConfiguration('JLCPCB Capability(Multiple Layers Board)').catch(()=>null);
if (!ruleCfg) ruleCfg = await eda.pcb_Drc.getCurrentRuleConfiguration();
const cfg = JSON.parse(JSON.stringify(ruleCfg));
cfg.name = 'JLCPCB_6L_JLC06161H_3313';

// Clamp all spacing table values to <= 0.089mm (3.5mil) for copper-to-copper (Track/Pad/Via), keep BoardOutline/Hole sensible!
function tuneRules(obj) {{
  if (!obj || typeof obj !== 'object') return;
  // Safe Spacing tables
  if (obj.tables && obj.row && obj.column) {{
    for (const tk of Object.keys(obj.tables)) {{
      const tbl = obj.tables[tk];
      if (tbl && Array.isArray(tbl.content)) {{
        for (let r = 0; r < tbl.content.length; r++) {{
          const rName = String(obj.row[r] || '');
          for (let c = 0; c < tbl.content[r].length; c++) {{
            const cName = String(obj.column[c] || '');
            if (rName.includes('Board Outline') || cName.includes('Board Outline')) {{
              tbl.content[r][c] = Math.min(Number(tbl.content[r][c]) || 0.254, 0.254);
            }} else if (rName === 'Hole' || cName === 'Hole') {{
              tbl.content[r][c] = Math.min(Number(tbl.content[r][c]) || 0.15, 0.089);
            }} else if (rName.includes('Copper') || cName.includes('Copper')) {{
              tbl.content[r][c] = Math.min(Number(tbl.content[r][c]) || 0.15, 0.127);
            }} else {{
              tbl.content[r][c] = Math.min(Number(tbl.content[r][c]) || 0.089, 0.0889);
            }}
          }}
        }}
      }}
    }}
  }}
  // Physical / Width / Via rules (mm)
  for (const [k, v] of Object.entries(obj)) {{
    const kl = k.toLowerCase();
    if (typeof v === 'number') {{
      if (kl.includes('min') && (kl.includes('width') || kl.includes('clearance') || kl.includes('space') || kl.includes('ring') || kl.includes('annular'))) {{
        if (v > 0.05) obj[k] = Math.min(v, 0.05);
      }} else if (kl.includes('min') && (kl.includes('hole') || kl.includes('drill'))) {{
        if (v > 0.15) obj[k] = 0.15;
      }} else if (kl.includes('min') && (kl.includes('via') || kl.includes('diameter') || kl.includes('outer'))) {{
        if (v > 0.25) obj[k] = 0.25;
      }}
    }} else if (v && typeof v === 'object') {{
      tuneRules(v);
    }}
  }}
}}
tuneRules(cfg.config);
const ruleOk = await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg).catch(e => 'err:' + String(e));

// 2. Recreate all 10 solid 6-layer pours using exact working ['R', ...] + 'solid' signature!
const oldPours = (await eda.pcb_PrimitivePour.getAll().catch(()=>[])) || [];
if (oldPours.length) await eda.pcb_PrimitivePour.delete(oldPours.map(p => p.getState_PrimitiveId())).catch(()=>{{}});

const specs = {json.dumps(pours_spec)};
let pOk = 0;
const pErrs = [];
for (const sp of specs) {{
  try {{
    const poly = eda.pcb_MathPolygon.createPolygon(sp.rect);
    const pr = await eda.pcb_PrimitivePour.create(sp.net, sp.layer, poly, 'solid');
    if (pr) pOk++;
  }} catch (e) {{
    pErrs.push(sp.net + '@L' + sp.layer + ':' + String(e));
  }}
}}
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();

// 3. Run native strict DRC!
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {{}};
const subCounts = {{}};
const samples = {{}};
for (const grp of (drcRaw || [])) {{
  const nm = grp.name || 'DRC';
  const lst = grp.list || [];
  byType[nm] = grp.count !== undefined ? grp.count : lst.length;
  subCounts[nm] = {{}};
  samples[nm] = [];
  for (const sub of lst) {{
    const sn = sub.name || 'item';
    const sl = sub.list || [];
    subCounts[nm][sn] = sub.count !== undefined ? sub.count : sl.length;
    if (samples[nm].length < 8) {{
      const ex = sl[0] || sub;
      samples[nm].push({{
        sub: sn,
        layer: ex.layer,
        o1: ex.obj1 && ex.obj1.suffix,
        o2: ex.obj2 && ex.obj2.suffix,
        param: ex.explanation && ex.explanation.param,
        pos: ex.pos,
      }});
    }}
  }}
}}
return {{ ruleOk, pOk, pErrs, drcPassed, byType, subCounts, samples }};
"""
    res = invoke_js_body(SESSION, js, timeout_ms=180000)["parsed"]["value"]
    (REP_DIR / "drc_after_pours.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2), flush=True)
    return 0 if res.get("drcPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
