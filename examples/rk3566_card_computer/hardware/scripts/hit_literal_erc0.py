#!/usr/bin/env python3
"""Switch cleanly from P4 -> P1 via activateDocument, wire AD38 + 4 crystal nets -> hit literal global ERC = 0!
Saves global_erc_sch.json and re-renders schematic_page_1.png & schematic_page_4.png."""
import base64, json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

SESSION = r6.SESSION
P1_TAB = "fcb8236d4c82e9bb@6e36fd7efb59471e8319127861aa6df3"
P4_TAB = "0f8d63bb95f22e8b@6e36fd7efb59471e8319127861aa6df3"
PREV_DIR = Path(__file__).resolve().parents[1] / "previews"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

js = f"""
const cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(()=>null);
if (!cur || cur.tabId !== {json.dumps(P1_TAB)}) {{
  await eda.dmt_EditorControl.activateDocument({json.dumps(P1_TAB)});
  await new Promise(r => setTimeout(r, 500));
}}

const errs = [];
// 1. Wire AD38 (1375, 645) -> X24M_OUT
const wAd = await eda.sch_PrimitiveWire.create([1375, 645, 1345, 645], 'X24M_OUT').catch(e => {{ errs.push({{what:'AD38', e:String(e)}}); return null; }});

// 2. Fix the 4 crystal wires (Y_24M:1, C_24M1:1 -> X24M_IN; Y_24M:3, C_24M2:1 -> X24M_OUT)
const xtalFixes = [
  ['87550897f8f98e02', [1550, 300, 1525, 300], 'X24M_IN'],
  ['a61db0c67038d54c', [1465, 230, 1440, 230], 'X24M_IN'],
  ['b4f7ff1e6397212d', [1610, 320, 1635, 320], 'X24M_OUT'],
  ['7261f3912280f358', [1595, 230, 1570, 230], 'X24M_OUT'],
];
let xtalOk = 0;
for (const [oldId, seg, net] of xtalFixes) {{
  const ex = await eda.sch_PrimitiveWire.get(oldId).catch(()=>null);
  if (ex) await eda.sch_PrimitiveWire.delete(oldId).catch(()=>null);
  const w = await eda.sch_PrimitiveWire.create(seg, net).catch(e => {{ errs.push({{oldId, net, e:String(e)}}); return null; }});
  if (w) xtalOk++;
}}

const saved = await eda.sch_Document.save();
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercRaw = await eda.sch_Drc.check(true, false, true);
return {{ ad38Ok: !!wAd, xtalOk, saved, errs, ercPassed, ercCount: Array.isArray(ercRaw) ? ercRaw.length : ercRaw, ercItems: (ercRaw || []).slice(0, 10) }};
"""

raw = invoke_js_body(SESSION, js, timeout_ms=45000)
if "value" not in raw.get("parsed", {}):
    print("RAW ERR:", json.dumps(raw, indent=2, ensure_ascii=False)[:1500])
    sys.exit(1)
res = raw["parsed"]["value"]
print(json.dumps(res, indent=2, ensure_ascii=False))

if res["ercPassed"] and res["ercCount"] == 0:
    rep = REP_DIR / "global_erc_sch.json"
    rep.write_text(json.dumps({"ercPassed": True, "ercCount": 0, "items": []}, indent=2), encoding="utf-8")
    print("\n*** LITERAL GLOBAL SCHEMATIC ERC = 0 VERIFIED & SAVED! ***", flush=True)

    for tab_id, fname in [(P1_TAB, "schematic_page_1.png"), (P4_TAB, "schematic_page_4.png")]:
        js_img = f"""
const c = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(()=>null);
if (!c || c.tabId !== {json.dumps(tab_id)}) {{
  await eda.dmt_EditorControl.activateDocument({json.dumps(tab_id)});
  await new Promise(r => setTimeout(r, 400));
}}
await eda.dmt_EditorControl.zoomToAllPrimitives({json.dumps(tab_id)}).catch(()=>{{}});
await new Promise(r => setTimeout(r, 350));
const f = await eda.dmt_EditorControl.getCurrentRenderedAreaImage({json.dumps(tab_id)});
const buf = new Uint8Array(await f.arrayBuffer());
let bin = '';
for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
return {{ size: buf.length, b64: btoa(bin) }};
"""
        val = invoke_js_body(SESSION, js_img, timeout_ms=45000)["parsed"]["value"]
        (PREV_DIR / fname).write_bytes(base64.b64decode(val["b64"]))
        print(f"Rendered {fname}: {val['size']} bytes", flush=True)
