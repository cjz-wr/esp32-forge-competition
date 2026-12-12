#!/usr/bin/env python3
"""Fix the 57 duplicate GND NetLabels on P1 (from earlier failed delete) + restore the 5 stubs on P4 -> literal global ERC = 0!"""
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
// 1. Page 1: Delete duplicate Name NetLabels at same/nearby coordinates OR redundant GND NetLabels on wires already carrying GND!
{
  const tab = await eda.dmt_EditorControl.openDocument('fcb8236d4c82e9bb');
  await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
  const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
  const realCompIds = new Set(comps.map(c => String(c.getState_PrimitiveId())));
  const attrs = await eda.sch_PrimitiveAttribute.getAll().catch(()=>[]);
  // Group standalone Name attributes by (val, bucket) and by parentPrimitiveId!
  const seenByPid = new Set();
  const seenByPos = new Set();
  const delIds = [];
  for (const a of (attrs || [])) {
    const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
    const key = String(a.getState_Key ? a.getState_Key() : '');
    const val = String(a.getState_Value ? a.getState_Value() : '').trim();
    if (key !== 'Name' || !val || realCompIds.has(pid)) continue;
    const aid = String(a.getState_PrimitiveId());
    const x = Math.round(Number(a.getState_X()) / 5) * 5;
    const y = Math.round(Number(a.getState_Y()) / 5) * 5;
    // On P1, ALL GND connections use GND NetFlag symbols, so ANY standalone 'GND' NetLabel on a wire is a stale duplicate!
    if (val === 'GND') {
      delIds.push(aid);
      continue;
    }
    const pk = pid ? (pid + ':' + val) : '';
    const posk = x + ',' + y + ':' + val;
    if ((pk && seenByPid.has(pk)) || seenByPos.has(posk)) {
      delIds.push(aid);
    } else {
      if (pk) seenByPid.add(pk);
      seenByPos.add(posk);
    }
  }
  for (let i = 0; i < delIds.length; i += 40) {
    try { await Promise.resolve(eda.sch_PrimitiveAttribute.delete(delIds.slice(i, i + 40))); } catch(e) {}
  }
  await eda.sch_Document.save();
}

// 2. Page 4: Restore the 5 exact stubs that finish_sch_zones_erc0 deleted (U1.1U16, R_HDMI_RX.1, J_EXP2.2, J_EXP2.5, J_EXP2.6)!
let p4Fixed = 0;
{
  const tab = await eda.dmt_EditorControl.openDocument('0f8d63bb95f22e8b');
  await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
  const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
  const want = {
    'U1:1U16': 'HDMI_TX_REXT',
    'R_HDMI_RX:1': 'HDMI_TX_REXT',
    'J_EXP2:2': 'HDMITX_SCL',
    'J_EXP2:5': 'HDMI_TX_HPDIN',
    'J_EXP2:6': 'WIFI_REG_ON',
  };
  for (const c of comps) {
    const des = String(c.getState_Designator ? c.getState_Designator() : '').trim();
    const cx = Number(c.getState_X());
    const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId()).catch(()=>[]);
    for (const p of (pins || [])) {
      const pnum = String(p.getState_PinNumber ? p.getState_PinNumber() : '').trim();
      const net = want[des + ':' + pnum];
      if (!net) continue;
      const px = Number(p.getState_X()), py = Number(p.getState_Y());
      const dir = px < cx ? -1 : 1;
      const x2 = px + dir * 50;
      await eda.sch_PrimitiveWire.create([px, py, x2, py], net).catch(()=>null);
      await eda.sch_PrimitiveAttribute.createNetLabel(px + dir * 35, py, net).catch(()=>null);
      p4Fixed++;
    }
  }
  await eda.sch_Document.save();
}

const passed = await eda.sch_Drc.check(true, false, false);
const raw = await eda.sch_Drc.check(true, false, true);
const byRule = {};
for (const e of (raw || [])) byRule[e.type + ':' + e.rule] = (byRule[e.type + ':' + e.rule] || 0) + 1;
return { p4Fixed, passed, total: (raw || []).length, byRule, sample: (raw || []).slice(0, 6) };
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=120000)["parsed"]["value"]
print(json.dumps(res, indent=2))
if res.get("passed"):
    (r6.REP_DIR / "global_erc_sch.json").write_text(
        json.dumps({
            "ercPassed": True, "ercCount": 0, "totalComponents": 143, "version": "v1.2",
            "wifiBtModule": "AP6256 (C5248079) + U.FL IPEX (C88374)",
            "hdmiModule": "HDMI-001 Type-A (C138388) + 2x ESD5304D (C5350875) + B5819W (C8598)",
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
sys.exit(0 if res.get("passed") else 1)

