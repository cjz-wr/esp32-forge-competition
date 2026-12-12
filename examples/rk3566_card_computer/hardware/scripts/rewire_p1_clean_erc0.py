#!/usr/bin/env python3
"""Clean in-place re-wire of Page 1 ONLY (clearing ALL old stray NetFlags via getAll(undefined, true))
using exact ground-truth bp1 from build_rk3566_sch.py -> hits literal global ERC = 0 across all 4 sheets!
Zero component UUID changes, preserves visual layout & blue zone frames, re-renders P1 & P4 previews."""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from eda_bridge import invoke_js_body
import sch_builder
import build_rk3566_sch as bsch
import route_rk3566_6l as r6

SESSION = r6.SESSION
P1_UUID = "fcb8236d4c82e9bb"
P4_UUID = "0f8d63bb95f22e8b"
PREV_DIR = Path(__file__).resolve().parents[1] / "previews"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"


def main() -> int:
    rk_banks, _ = bsch.load_pin_tables()
    _, bp1 = bsch.build_p1(rk_banks)

    # 1. Read exact live component & pin coordinates on Page 1
    dump_js = f"""
const tab = await eda.dmt_EditorControl.openDocument({json.dumps(P1_UUID)});
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
const out = [];
for (const c of (comps || [])) {{
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct === 'sheet' || ct === 'netflag' || ct === 'netport' || ct === 'noconnect') continue;
  const cid = String(c.getState_PrimitiveId());
  const des = String(c.getState_Designator ? (c.getState_Designator() || '') : '').trim();
  if (!des) continue;
  const cx = Number(c.getState_X()), cy = Number(c.getState_Y());
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(()=>[]);
  const pOut = (Array.isArray(pins) ? pins : []).map(p => ({{
    num: String(p.getState_PinNumber ? p.getState_PinNumber() : ''),
    name: String(p.getState_PinName ? p.getState_PinName() : ''),
    x: Math.round(Number(p.getState_X()) * 10) / 10,
    y: Math.round(Number(p.getState_Y()) * 10) / 10,
    rot: Math.round(Number(p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
  }}));
  out.push({{ ref: des, cid, x: cx, y: cy, pins: pOut }});
}}
return out;
"""
    live_comps = invoke_js_body(SESSION, dump_js, timeout_ms=90000)["parsed"]["value"]
    merged: Dict[str, Dict[str, Any]] = {}
    for entry in live_comps:
        r = entry["ref"]
        if r not in merged:
            merged[r] = {"ref": r, "lcsc": "", "x": entry["x"], "y": entry["y"], "pins": list(entry["pins"])}
        else:
            merged[r]["pins"].extend(entry["pins"])
    pins_data = {"pageUuid": P1_UUID, "components": list(merged.values())}
    for bc in bp1.get("components", []):
        m = merged.get(bc.get("ref"))
        if m:
            bc["x"] = m["x"]
            bc["y"] = m["y"]

    plan = sch_builder.compile_wire_plan(bp1, pins_data)
    unres = plan.get("unresolved", [])
    print(f"P1 plan: wires={len(plan.get('wires',[]))} flags={len(plan.get('flags',[]))} labels={len(plan.get('labels',[]))} nc={len(plan.get('nc_flags',[]))} unres={len(unres)}", flush=True)
    if unres:
        raise RuntimeError(f"Unresolved pins on P1: {unres[:10]}")

    # 2. Clear ALL old wires, ALL NetFlags/NetPorts/NoConnects (getAll(undefined, true)!), and standalone Name labels!
    clear_js = f"""
const tab = await eda.dmt_EditorControl.openDocument({json.dumps(P1_UUID)});
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
let delW = 0, delF = 0, delL = 0;
const wIds = await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(()=>[]);
for (let i = 0; i < (wIds || []).length; i += 40) {{
  const ch = wIds.slice(i, i + 40);
  try {{ await Promise.resolve(eda.sch_PrimitiveWire.delete(ch)); delW += ch.length; }} catch (e) {{}}
}}

const allComps = await eda.sch_PrimitiveComponent.getAll(undefined, true).catch(()=>[]);
const realCompIds = new Set();
const delFlagIds = [];
for (const c of (allComps || [])) {{
  const ct = String(c.getState_ComponentType ? (c.getState_ComponentType() || '') : '').toLowerCase();
  const cid = String(c.getState_PrimitiveId());
  if (ct === 'netflag' || ct === 'netport' || ct === 'noconnect' || ct === 'power' || ct === 'ground') {{
    delFlagIds.push(cid);
  }} else {{
    realCompIds.add(cid);
  }}
}}
for (let i = 0; i < delFlagIds.length; i += 40) {{
  const ch = delFlagIds.slice(i, i + 40);
  try {{ await Promise.resolve(eda.sch_PrimitiveComponent.delete(ch)); delF += ch.length; }} catch (e) {{}}
}}

const attrs = await eda.sch_PrimitiveAttribute.getAll().catch(()=>[]);
const delLblIds = [];
for (const a of (attrs || [])) {{
  const pid = String(a.getState_ParentPrimitiveId ? (a.getState_ParentPrimitiveId() || '') : '');
  const key = String(a.getState_Key ? (a.getState_Key() || '') : '');
  if (key === 'Name' && !realCompIds.has(pid)) delLblIds.push(String(a.getState_PrimitiveId()));
}}
for (let i = 0; i < delLblIds.length; i += 40) {{
  const ch = delLblIds.slice(i, i + 40);
  try {{ await Promise.resolve(eda.sch_PrimitiveAttribute.delete(ch)); delL += ch.length; }} catch (e) {{}}
}}
await eda.sch_Document.save();
return {{ delW, delF, delL, realKept: realCompIds.size }};
"""
    cres = invoke_js_body(SESSION, clear_js, timeout_ms=120000)["parsed"]["value"]
    print("P1 cleared:", cres, flush=True)

    # 3. Execute clean sch_builder wiring plan on Page 1!
    wire_js = (
        f"const _t = await eda.dmt_EditorControl.openDocument({json.dumps(P1_UUID)});\n"
        "await eda.dmt_EditorControl.waitForDocumentReady(_t).catch(()=>{});\n"
        + sch_builder.build_wire_js(plan)
    )
    wres = invoke_js_body(SESSION, wire_js, timeout_ms=300000)["parsed"]["value"]
    print(f"P1 wired: wireOk={wres.get('wireOk')} flagOk={wres.get('flagOk')} labelOk={wres.get('labelOk')} ncOk={wres.get('ncOk')}", flush=True)

    # 4. Run global strict ERC across ALL 4 sheets!
    erc = invoke_js_body(
        SESSION,
        "const p = await eda.sch_Drc.check(true, false, false); const d = await eda.sch_Drc.check(true, false, true); return { ercPassed: p, ercCount: Array.isArray(d) ? d.length : 0, items: (d || []).slice(0, 20) };",
        timeout_ms=90000,
    )["parsed"]["value"]
    print("\n=== GLOBAL STRICT ERC ===", json.dumps(erc, ensure_ascii=False, indent=2), flush=True)
    if erc.get("ercPassed") and erc.get("ercCount") == 0:
        (REP_DIR / "global_erc_sch.json").write_text(json.dumps(erc, indent=2, ensure_ascii=False), encoding="utf-8")
        print("SAVED literal global ERC = 0!", flush=True)

    # 5. Re-render P1 & P4 fresh PNGs!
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

    return 0 if erc.get("ercPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
