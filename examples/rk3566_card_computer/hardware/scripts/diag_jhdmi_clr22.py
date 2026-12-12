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
  for (const s of (g.list || [])) {
    for (const o of (s.list || [])) {
      out.push({
        group: g.name, sub: s.name, net: o.net, type: o.errorObjType,
        obj1: o.obj1, obj2: o.obj2, objs: o.objs, pos: o.pos,
      });
    }
  }
}
return out;
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=90000)["parsed"]["value"]
for item in res:
    print(f"[{item['group']} / {item['sub']}] net={item.get('net')} objs={item.get('objs')} pos={item.get('pos')} o1={item.get('obj1')} o2={item.get('obj2')}")
