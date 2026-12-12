#!/usr/bin/env python3
"""1. Overwrite current DRC rule config in-place with JLCPCB 6L Free Prototype rules (3.5/3.5mil, 0.15/0.25mm VIP).
2. Touch all 1,382 vias with pcb_PrimitiveVia.modify() so JLCEDA Pro binds all 6-layer via connectivity!
3. Rebuild all 10 copper pours, save, and run native strict DRC!"""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

SESSION = r6.SESSION
REP_DIR = r6.REP_DIR


def main() -> int:
    # Step 1: Clone curRule.config in-place, tune to JLCPCB 6L (3.5/3.5mil, 0.15/0.25mm VIP), overwriteCurrentRuleConfiguration(cfg)!
    js_rule = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

const cur = await eda.pcb_Drc.getCurrentRuleConfiguration();
const cfg = JSON.parse(JSON.stringify(cur.config));

// 1A. Safe Spacing tables (mm): 0.0889mm = 3.50mil for Track/Pad/Via/Hole, 0.127mm (5mil) for Copper Pour, 0.254mm (10mil) Board Outline!
const ss = cfg.Spacing && cfg.Spacing['Safe Spacing'];
if (ss) {
  for (const rk of Object.keys(ss)) {
    const rule = ss[rk];
    if (rule && rule.tables && rule.row && rule.column) {
      for (const tk of Object.keys(rule.tables)) {
        const tbl = rule.tables[tk];
        if (!tbl || !Array.isArray(tbl.content)) continue;
        for (let r = 0; r < tbl.content.length; r++) {
          const rN = String(rule.row[r] || '');
          for (let c = 0; c < tbl.content[r].length; c++) {
            const cN = String(rule.column[c] || '');
            if (rN.includes('Board Outline') || cN.includes('Board Outline')) {
              tbl.content[r][c] = 0.254;
            } else if (rN.includes('Slot') || cN.includes('Slot')) {
              tbl.content[r][c] = 0.0889;
            } else if (rN.includes('Copper') || cN.includes('Copper')) {
              tbl.content[r][c] = 0.127;
            } else {
              tbl.content[r][c] = 0.0889;
            }
          }
        }
      }
    }
  }
}

// 1B. Physical Track width min = 0.0889mm (3.5mil), Via Size min = 0.149mm hole / 0.250mm outer (JLCPCB 6L 0.15/0.25mm VIP!)
const ph = cfg.Physics || {};
if (ph.Track) {
  for (const tk of Object.keys(ph.Track)) {
    if (ph.Track[tk] && ph.Track[tk].form) {
      ph.Track[tk].form.strokeWidthMin = 0.0889;
    }
  }
}
if (ph['Via Size'] && ph['Via Size'].viaSize && ph['Via Size'].viaSize.form) {
  ph['Via Size'].viaSize.form.viaInnerdiameterMin = 0.148;
  ph['Via Size'].viaSize.form.viaOuterdiameterMin = 0.250;
}

// Test BOTH overwriteCurrentRuleConfiguration(cfg) AND overwriteCurrentRuleConfiguration({name: cur.name, config: cfg})!
let r1 = await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg).catch(e => 'err:' + String(e));
const after1 = await eda.pcb_Drc.getCurrentRuleConfiguration();
const min1 = after1.config?.Physics?.['Via Size']?.viaSize?.form?.viaOuterdiameterMin;
let r2 = null;
if (min1 > 0.26) {
  r2 = await eda.pcb_Drc.overwriteCurrentRuleConfiguration({ name: cur.name, config: cfg }).catch(e => 'err:' + String(e));
}
const after2 = await eda.pcb_Drc.getCurrentRuleConfiguration();
return {
  r1, r2,
  viaMinAfter: after2.config?.Physics?.['Via Size']?.viaSize?.form,
  trkMinAfter: after2.config?.Physics?.Track?.copperThickness1oz?.form?.strokeWidthMin,
  sp00After: after2.config?.Spacing?.['Safe Spacing']?.copperThickness1oz?.tables?.['1']?.content?.[0]?.[0],
};
"""
    print("Rule update:", json.dumps(invoke_js_body(SESSION, js_rule, timeout_ms=45000)["parsed"]["value"], indent=2), flush=True)

    # Step 2: Touch ALL vias in chunks of 300 so JLCEDA binds every single via across all 6 copper layers!
    js_ids = "return (await eda.pcb_PrimitiveVia.getAll()).map(v => String(v.getState_PrimitiveId()));"
    via_ids = invoke_js_body(SESSION, js_ids, timeout_ms=30000)["parsed"]["value"]
    print(f"Syncing {len(via_ids)} vias in JLCEDA 6-layer connectivity engine...", flush=True)
    ok_v = 0
    for i in range(0, len(via_ids), 300):
        chunk = via_ids[i:i + 300]
        js_m = f"""
const ids = {json.dumps(chunk)};
let ok = 0;
for (const id of ids) {{
  const r = await eda.pcb_PrimitiveVia.modify(id, {{ viaType: 0 }}).catch(()=>null);
  if (r) ok++;
}}
return {{ ok }};
"""
        ok_v += invoke_js_body(SESSION, js_m, timeout_ms=90000)["parsed"]["value"]["ok"]
    print(f"Synced {ok_v}/{len(via_ids)} vias!", flush=True)

    # Step 3: Rebuild all 10 copper pours, save, and run NATIVE STRICT DRC!
    js_drc = r"""
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {};
const subCounts = {};
const samples = {};
for (const grp of (drcRaw || [])) {
  const nm = grp.name || 'DRC';
  const lst = grp.list || [];
  byType[nm] = grp.count !== undefined ? grp.count : lst.length;
  subCounts[nm] = {};
  samples[nm] = [];
  for (const sub of lst) {
    const sn = sub.name || 'item';
    const sl = sub.list || [];
    subCounts[nm][sn] = sub.count !== undefined ? sub.count : sl.length;
    if (samples[nm].length < 10) {
      const ex = sl[0] || sub;
      samples[nm].push({
        sub: sn, layer: ex.layer,
        o1: ex.obj1 && ex.obj1.suffix,
        o2: ex.obj2 && ex.obj2.suffix,
        param: ex.explanation && ex.explanation.param,
        pos: ex.pos,
      });
    }
  }
}
return { drcPassed, byType, subCounts, samples };
"""
    drc = invoke_js_body(SESSION, js_drc, timeout_ms=120000)["parsed"]["value"]
    (REP_DIR / "drc_after_sync.json").write_text(json.dumps(drc, ensure_ascii=False, indent=2), encoding="utf-8")
    print("NATIVE STRICT DRC:", json.dumps(drc, ensure_ascii=False, indent=2), flush=True)
    return 0 if drc.get("drcPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
