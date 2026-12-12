#!/usr/bin/env python3
"""Check the 1 CHECKFLOATPIN item and exact global ERC status."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const tab = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const passed = await eda.sch_Drc.check(true, false, false);
const raw = await eda.sch_Drc.check(true, false, true);
const byRule = {};
const floatPins = [];
for (const e of (raw || [])) {
  const k = e.type + ':' + e.rule;
  byRule[k] = (byRule[k] || 0) + 1;
  if (e.rule !== 'ONENETNAME') floatPins.push(e);
}
return { passed, total: (raw || []).length, byRule, nonOneNet: floatPins.slice(0, 10) };
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=90000)["parsed"]["value"], indent=2))

