#!/usr/bin/env python3
"""Safe test: close & reopen clean P4 tab (isUnSaved=false) and test wire create + check sessions."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import eda_bridge
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

# Test close+reopen P4

js = r"""
const out = {};
const P4_TAB = '0f8d63bb95f22e8b@6e36fd7efb59471e8319127861aa6df3';
out.closed = await eda.dmt_EditorControl.closeDocument(P4_TAB).catch(e => 'ERR:' + e);
await new Promise(r => setTimeout(r, 400));
const newTab = await eda.dmt_EditorControl.openDocument('0f8d63bb95f22e8b').catch(e => 'ERR:' + e);
out.reopened = newTab;
await new Promise(r => setTimeout(r, 800));
try {
  const r = await eda.sch_PrimitiveWire.create([50, 50, 80, 50]);
  out.p4_create_after = r ? 'OK:' + r.getState_PrimitiveId() : 'null';
  if (r) await eda.sch_PrimitiveWire.delete(r.getState_PrimitiveId()).catch(()=>{});
} catch (e) { out.p4_create_after = 'ERR:' + String(e); }
return out;
"""
raw = invoke_js_body(r6.SESSION, js, timeout_ms=25000)
print(json.dumps(raw.get("parsed", raw), indent=2, ensure_ascii=False))
