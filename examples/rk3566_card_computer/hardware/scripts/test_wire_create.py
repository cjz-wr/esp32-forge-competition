#!/usr/bin/env python3
"""Test wire create formats on P1 with strict 3s Promise.race guards -> never hangs!"""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const race = (p, ms, tag) => Promise.race([p, new Promise(r => setTimeout(() => r('TIMEOUT:' + tag), ms))]);
const out = {};
// Test WITHOUT openDocument/activateDocument first: try [[...]] vs [...] with and without net
const tests = [
  ['flat_net', () => eda.sch_PrimitiveWire.create([1375, 645, 1345, 645], 'X24M_OUT')],
  ['nest_net', () => eda.sch_PrimitiveWire.create([[1375, 645, 1345, 645]], 'X24M_OUT')],
  ['flat_nonet', () => eda.sch_PrimitiveWire.create([1375, 645, 1345, 645])],
  ['nest_nonet', () => eda.sch_PrimitiveWire.create([[1375, 645, 1345, 645]])],
];
for (const [k, fn] of tests) {
  try {
    const r = await race(fn(), 3000, k);
    out[k] = r && r.getState_PrimitiveId ? 'OK:' + r.getState_PrimitiveId() : String(r);
    if (r && r.getState_PrimitiveId) await eda.sch_PrimitiveWire.delete(r.getState_PrimitiveId()).catch(()=>{});
  } catch (e) {
    out[k] = 'ERR:' + String(e);
  }
}
// Also test if switching to P4 then back to P1 unlocks it
out.actP4 = await race(eda.dmt_EditorControl.activateDocument('0f8d63bb95f22e8b@6e36fd7efb59471e8319127861aa6df3').then(()=>'OK').catch(e=>'ERR:'+e), 3000, 'actP4');
out.actP1 = await race(eda.dmt_EditorControl.activateDocument('fcb8236d4c82e9bb@6e36fd7efb59471e8319127861aa6df3').then(()=>'OK').catch(e=>'ERR:'+e), 3000, 'actP1');
try {
  const r = await race(eda.sch_PrimitiveWire.create([1375, 645, 1345, 645], 'X24M_OUT'), 3000, 'afterAct');
  out.afterAct = r && r.getState_PrimitiveId ? 'OK:' + r.getState_PrimitiveId() : String(r);
} catch (e) { out.afterAct = 'ERR:' + String(e); }
return out;
"""
print(json.dumps(invoke_js_body(r6.SESSION, js, timeout_ms=25000)["parsed"]["value"], indent=2))
