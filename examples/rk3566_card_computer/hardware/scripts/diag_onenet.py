#!/usr/bin/env python3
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
const raw = await eda.sch_Drc.check(true, false, true);
return (raw || []).slice(0, 12);
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=60000)["parsed"]["value"], indent=2))

