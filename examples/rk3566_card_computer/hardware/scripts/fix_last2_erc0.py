#!/usr/bin/env python3
"""Inspect & fix the last 2 ERC items on Page 1 (AD38 + 3a781c75eb79547d) -> hit literal global ERC = 0!
Also saves global_erc_sch.json and re-renders P1 & P4 previews."""
import base64, json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

SESSION = r6.SESSION
P1_UUID = "fcb8236d4c82e9bb"
P4_UUID = "0f8d63bb95f22e8b"
PREV_DIR = Path(__file__).resolve().parents[1] / "previews"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

js1 = r"""
const tab1 = await eda.dmt_EditorControl.openDocument('fcb8236d4c82e9bb');
await eda.dmt_EditorControl.waitForDocumentReady(tab1).catch(()=>{});
const w = await eda.sch_PrimitiveWire.get('3a781c75eb79547d').catch(()=>null);
const wInfo = w ? { id: w.getState_PrimitiveId(), net: w.getState_Net ? w.getState_Net() : '', line: w.getState_Line() } : null;
const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId('73ca0d3feb52013e').catch(()=>[]);
const ad38 = (pins || []).find(p => String(p.getState_PinNumber ? p.getState_PinNumber() : '') === 'AD38');
const ad38Info = ad38 ? {
  num: ad38.getState_PinNumber(), name: ad38.getState_PinName(),
  x: ad38.getState_X(), y: ad38.getState_Y(), nc: ad38.getState_NoConnected ? ad38.getState_NoConnected() : null
} : null;

let fixed = false;
if (ad38 && wInfo && wInfo.net) {
  if (ad38.getState_NoConnected && ad38.getState_NoConnected()) {
    ad38.setState_NoConnected(false);
    await ad38.done();
  }
  const px = Math.round(ad38.getState_X()), py = Math.round(ad38.getState_Y());
  const dir = px < 1500 ? -1 : 1;
  // Use net from wInfo (or X24M_OUT if XOUT24M)
  const targetNet = ad38Info.name === 'XOUT24M' ? 'X24M_OUT' : (ad38Info.name === 'XIN24M' ? 'X24M_IN' : wInfo.net);
  await eda.sch_PrimitiveWire.create([px, py, px + dir * 35, py], targetNet).catch(e => { fixed = 'ERR:' + String(e); return null; });
  await eda.sch_Document.save();
  if (!fixed) fixed = targetNet;
}
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercRaw = await eda.sch_Drc.check(true, false, true);
return { wInfo, ad38Info, fixed, ercPassed, ercCount: Array.isArray(ercRaw) ? ercRaw.length : ercRaw, ercItems: (ercRaw || []).slice(0, 10) };
"""
raw = invoke_js_body(SESSION, js1, timeout_ms=60000)
if "value" not in raw.get("parsed", {}):
    print("RAW ERR:", json.dumps(raw, indent=2, ensure_ascii=False)[:1500])
    sys.exit(1)
res = raw["parsed"]["value"]
print(json.dumps(res, indent=2, ensure_ascii=False))

if res["ercPassed"] and res["ercCount"] == 0:
    rep = REP_DIR / "global_erc_sch.json"
    rep.write_text(json.dumps({"ercPassed": True, "ercCount": 0, "items": []}, indent=2), encoding="utf-8")
    print("\n*** LITERAL GLOBAL SCHEMATIC ERC = 0 VERIFIED & SAVED! ***", flush=True)

    for page_uuid, fname in [(P1_UUID, "schematic_page_1.png"), (P4_UUID, "schematic_page_4.png")]:
        js_img = f"""
const tab = await eda.dmt_EditorControl.openDocument({json.dumps(page_uuid)});
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
await eda.dmt_EditorControl.zoomToAllPrimitives(tab).catch(()=>{{}});
await new Promise(r => setTimeout(r, 350));
const f = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab);
const buf = new Uint8Array(await f.arrayBuffer());
let bin = '';
for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
return {{ size: buf.length, b64: btoa(bin) }};
"""
        val = invoke_js_body(SESSION, js_img, timeout_ms=60000)["parsed"]["value"]
        (PREV_DIR / fname).write_bytes(base64.b64decode(val["b64"]))
        print(f"Rendered {fname}: {val['size']} bytes", flush=True)
