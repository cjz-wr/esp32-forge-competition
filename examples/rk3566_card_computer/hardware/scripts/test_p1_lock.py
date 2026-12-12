#!/usr/bin/env python3
"""Safe tab switch + test wire creation on P1 (empty spot AND AD38) and P1 save."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const race = (p, ms, tag) => Promise.race([p, new Promise(r => setTimeout(() => r('TIMEOUT:' + tag), ms))]);
const out = {};
const cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(e => ({err: String(e)}));
out.curStart = cur;

// Only activate P1 if not already active!
const P1_TAB = 'fcb8236d4c82e9bb@6e36fd7efb59471e8319127861aa6df3';
if (!cur || cur.tabId !== P1_TAB) {
  out.actP1 = await race(eda.dmt_EditorControl.activateDocument(P1_TAB).then(()=>'OK'), 3000, 'actP1');
  await new Promise(r => setTimeout(r, 400));
}

// Check if any primitives exist at (1375, 645) or (50, 50)
try {
  const r = await race(eda.sch_PrimitiveWire.create([50, 50, 80, 50]), 3000, 'p1_empty');
  out.p1_empty = r && r.getState_PrimitiveId ? 'OK:' + r.getState_PrimitiveId() : String(r);
  if (r && r.getState_PrimitiveId) await eda.sch_PrimitiveWire.delete(r.getState_PrimitiveId()).catch(()=>{});
} catch (e) { out.p1_empty = 'ERR:' + String(e); }

try {
  const r = await race(eda.sch_PrimitiveWire.create([1375, 645, 1345, 645], 'X24M_OUT'), 3000, 'ad38');
  out.ad38 = r && r.getState_PrimitiveId ? 'OK:' + r.getState_PrimitiveId() : String(r);
} catch (e) { out.ad38 = 'ERR:' + String(e); }

// Check if save works
out.save = await race(eda.sch_Document.save().then(v => 'SAVED:' + v).catch(e => 'ERR:' + e), 5000, 'save');
return out;
"""
raw = invoke_js_body(r6.SESSION, js, timeout_ms=25000)
print(json.dumps(raw.get("parsed", raw), indent=2, ensure_ascii=False))
