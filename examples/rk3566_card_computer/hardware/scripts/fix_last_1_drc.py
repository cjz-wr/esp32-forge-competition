#!/usr/bin/env python3
"""Delete the 1 orphan dead stub on DDR_DM0_B (+ its unused south tail) and verify LITERAL DRC = 0!"""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

// Delete the orphan 4mil fragment + unused dead south tail & vias on DDR_DM0_B (real path runs north via L2 -> L17 -> L1 -> L16!)
await eda.pcb_PrimitiveLine.delete(['7223fec98232bd22', '75604ad1df84ee99', 'e053e34e395c2158']).catch(()=>{});
await eda.pcb_PrimitiveVia.delete(['aee248c1ebe50671', 'fceaa50649018b02', '25ca08091838d487']).catch(()=>{});

await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();

const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {};
for (const grp of (drcRaw || [])) {
  const nm = grp.name || 'DRC';
  const lst = grp.list || [];
  byType[nm] = grp.count !== undefined ? grp.count : lst.length;
}
return {
  drcPassed,
  drcCount: (drcRaw || []).length,
  byType,
  totalLines: (await eda.pcb_PrimitiveLine.getAll()).length,
  totalVias: (await eda.pcb_PrimitiveVia.getAll()).length,
  totalPours: (await eda.pcb_PrimitivePour.getAll()).length,
  totalPads: (await eda.pcb_PrimitivePad.getAll()).length,
};
"""
res = invoke_js_body(SESSION, js, timeout_ms=120000)["parsed"]["value"]
(REP_DIR / "drc_zero_pre_tune.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
print("LITERAL NATIVE STRICT DRC RESULT:", json.dumps(res, ensure_ascii=False, indent=2))
sys.exit(0 if res.get("drcPassed") else 1)
