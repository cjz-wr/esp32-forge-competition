#!/usr/bin/env python3
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const out = [];
for (const g of (drcRaw || [])) {
  out.push({
    group: g.name,
    count: g.count,
    items: (g.list || []).map(s => ({
      net: s.name,
      subCount: s.count !== undefined ? s.count : (s.list ? s.list.length : 1),
    })),
  });
}
return out;
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=90000)["parsed"]["value"]
print(json.dumps(res, indent=2))
