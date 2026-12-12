#!/usr/bin/env python3
"""Check project info, undo/redo/readonly state, and whether sch_PrimitiveText.create or PCB works."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const out = {};
out.proj = await eda.dmt_Project.getCurrentProjectInfo().catch(e => String(e));
out.readyP4 = await eda.dmt_EditorControl.getDocumentReadyState('0f8d63bb95f22e8b@6e36fd7efb59471e8319127861aa6df3').catch(e => String(e));
out.readyP1 = await eda.dmt_EditorControl.getDocumentReadyState('fcb8236d4c82e9bb@6e36fd7efb59471e8319127861aa6df3').catch(e => String(e));
out.readyPCB = await eda.dmt_EditorControl.getDocumentReadyState('972a1657e5b3ab07@6e36fd7efb59471e8319127861aa6df3').catch(e => String(e));
try {
  const t = await eda.sch_PrimitiveText.create(50, 50, 'TEST', 0, '#000000', null, 10, false, false, false, 0);
  out.textCreate = t ? 'OK:' + t.getState_PrimitiveId() : 'null';
  if (t) await eda.sch_PrimitiveText.delete(t.getState_PrimitiveId()).catch(()=>{});
} catch (e) { out.textCreate = 'ERR:' + String(e); }
// Check sch_Document methods
out.schDocMethods = Object.getOwnPropertyNames(Object.getPrototypeOf(eda.sch_Document)).filter(m => !m.startsWith('_'));
return out;
"""
raw = invoke_js_body(r6.SESSION, js, timeout_ms=15000)
print(json.dumps(raw.get("parsed", raw), indent=2, ensure_ascii=False))
