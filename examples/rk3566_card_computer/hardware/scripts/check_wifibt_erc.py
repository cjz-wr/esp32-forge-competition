#!/usr/bin/env python3
"""Check exact global schematic ERC details after Wi-Fi/BT ECO."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"

js = r"""
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const tab4 = await eda.dmt_EditorControl.openDocument(pages[3].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab4).catch(()=>{});
const passed = await eda.sch_Drc.check(true, false, false);
const details = await eda.sch_Drc.check(true, false, true);
return { passed, details };
"""
res = invoke_js_body(SESSION, js, timeout_ms=60000)["parsed"]["value"]
print(json.dumps(res, ensure_ascii=False, indent=2))
