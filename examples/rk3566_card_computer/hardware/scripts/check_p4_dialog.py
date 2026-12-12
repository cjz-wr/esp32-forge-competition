#!/usr/bin/env python3
"""Check if a modal dialog is open or if P4 can create a wire (0 tab switches!)."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const out = {};
try {
  const r = await eda.sch_PrimitiveWire.create([50, 50, 80, 50]);
  out.p4_create = r ? 'OK:' + r.getState_PrimitiveId() : 'null';
  if (r) await eda.sch_PrimitiveWire.delete(r.getState_PrimitiveId()).catch(()=>{});
} catch (e) { out.p4_create = 'ERR:' + String(e); }

// Check if any dialog/overlay is visible in DOM
if (typeof document !== 'undefined') {
  const dlgs = [...document.querySelectorAll('.modal, .dialog, .ant-modal, [role="dialog"], .el-dialog, .lceda-dialog, .popup')];
  out.domDialogs = dlgs.filter(el => el.offsetParent !== null).map(el => (el.innerText || '').slice(0, 120));
}
return out;
"""
raw = invoke_js_body(r6.SESSION, js, timeout_ms=15000)
print(json.dumps(raw.get("parsed", raw), indent=2, ensure_ascii=False))
