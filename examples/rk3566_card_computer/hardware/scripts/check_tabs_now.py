#!/usr/bin/env python3
"""Quick 3s check: what tab is active now, and can we create a wire on P4?"""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const out = {};
out.cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(e => String(e));
const tree = await eda.dmt_EditorControl.getSplitScreenTree().catch(()=>null);
out.tabs = tree && tree.tabs ? tree.tabs.map(t => ({ tabId: t.tabId, title: t.title, isUnSaved: t.isUnSaved, isHighLight: t.isHighLight })) : null;
return out;
"""
raw = invoke_js_body(r6.SESSION, js, timeout_ms=15000)
print(json.dumps(raw.get("parsed", raw), indent=2, ensure_ascii=False))
