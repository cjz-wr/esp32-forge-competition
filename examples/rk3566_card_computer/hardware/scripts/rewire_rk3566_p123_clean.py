#!/usr/bin/env python3
"""Clean in-place re-wiring of Pages 1, 2, 3 at their new spacious batch-moved component positions!
- Uses exact build_rk3566_sch.py blueprints (build_p1, build_p2 + P2_UNLOCK_MAP for AP6256 Wi-Fi/BT, build_p3).
- NEVER deletes or recreates any real component -> 100% PCB UUID sync preserved!
- Safety-asserts compiled wire plan has >0 wires and 0 unresolved BEFORE clearing any wire.
- Clears all stretched wires / old NetFlags / NetLabels / NC markers, re-applies crisp sch_builder wiring!
- Verifies literal global strict ERC = 0 and re-renders schematic_page_1..3.png!
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import sch_builder
import route_rk3566_6l as r6
import build_rk3566_sch as bsch
import eco_add_wifibt_sch as eco_wf

SESSION = r6.SESSION
PREV_DIR = r6.PROJ_DIR / "hardware" / "previews"
REP_DIR = r6.REP_DIR

PAGE_UUIDS = {
    "P1_Power_PMIC_Debug":    ("fcb8236d4c82e9bb", "schematic_page_1.png"),
    "P2_RK3566_LPDDR4X_eMMC": ("4e93af6363a0f9b3", "schematic_page_2.png"),
    "P3_ETH_USB_Hub":         ("87207a2152d337a6", "schematic_page_3.png"),
}


def patch_p2_bp_for_wifibt(bp: Dict[str, Any], rk_banks: Dict[str, List[Dict[str, str]]]) -> Dict[str, Any]:
    """Apply the exact 11 AP6256 Wi-Fi/BT pin unlocks on U1.5 (SDMMC1 + UART1_RTS/CTS + WAKE) to P2 blueprint."""
    # Map U1.5 pinName -> pinNumber
    name_to_num = {str(p.get("name", "")): str(p.get("num") or p.get("number") or "") for p in rk_banks.get("RK3566.5", [])}
    unlocked_nums = set()
    cross = list(bp.get("cross_labels") or [])
    for pname, net in eco_wf.P2_UNLOCK_MAP.items():
        pnum = name_to_num.get(pname)
        if not pnum:
            raise RuntimeError(f"Could not find U1.5 pin {pname} in rk_banks!")
        unlocked_nums.add(pnum)
        # Add to cross_labels (merge if net already exists)
        found = False
        for item in cross:
            if item["net"] == net:
                if ["U1", pnum] not in item["pins"]:
                    item["pins"].append(["U1", pnum])
                found = True
                break
        if not found:
            cross.append({"net": net, "pins": [["U1", pnum]]})
    bp["cross_labels"] = cross
    # Remove those 11 pins from nc_pins["U1"]!
    nc_u1 = [n for n in (bp.get("nc_pins", {}).get("U1") or []) if str(n) not in unlocked_nums]
    bp["nc_pins"]["U1"] = nc_u1
    return bp


def main() -> int:
    rk_banks, ic_pins = bsch.load_pin_tables()
    _, bp1 = bsch.build_p1(rk_banks)
    _, bp2 = bsch.build_p2(rk_banks, ic_pins)
    bp2 = patch_p2_bp_for_wifibt(bp2, rk_banks)
    _, bp3 = bsch.build_p3(rk_banks)

    specs = [
        ("P1_Power_PMIC_Debug",    bp1),
        ("P2_RK3566_LPDDR4X_eMMC", bp2),
        ("P3_ETH_USB_Hub",         bp3),
    ]

    for pname, bp in specs:
        page_uuid, fname = PAGE_UUIDS[pname]
        print(f"\n=== Clean In-Place Re-Wire: {pname} ===", flush=True)

        # 1. Read exact live post-move component & pin coordinates
        dump_js = f"""
const tab = await eda.dmt_EditorControl.openDocument({json.dumps(page_uuid)});
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
const out = [];
for (const c of comps) {{
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  if (ct === 'sheet' || ct === 'netflag' || ct === 'netport' || ct === 'noconnect') continue;
  const cid = String(c.getState_PrimitiveId());
  const des = String(c.getState_Designator ? c.getState_Designator() : '').trim();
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
        pins_data = {"pageUuid": page_uuid, "components": list(merged.values())}

        # Update bp["components"] x/y to exact live positions so compile_wire_plan knows real symbol bboxes!
        for bc in bp.get("components", []):
            m = merged.get(bc.get("ref"))
            if m:
                bc["x"] = m["x"]; bc["y"] = m["y"]

        plan = sch_builder.compile_wire_plan(bp, pins_data)
        n_w = len(plan.get("wires", []))
        n_f = len(plan.get("flags", []))
        n_l = len(plan.get("labels", []))
        n_nc = len(plan.get("nc_flags", []))
        unres = plan.get("unresolved", [])
        print(f"  compiled plan: wires={n_w} flags={n_f} labels={n_l} nc={n_nc} unresolved={len(unres)}", flush=True)
        if unres:
            print("  UNRESOLVED:", unres[:10], flush=True)
            raise RuntimeError(f"Safety abort: {len(unres)} unresolved pins on {pname}!")
        if n_w < 10:
            raise RuntimeError(f"Safety abort: compiled plan for {pname} has only {n_w} wires! Keys={list(plan.keys())}")

        # 2. Clear ONLY old wires, NetFlags/NetPorts/NoConnects, and standalone Name labels in safe chunks of 40!
        clear_js = f"""
const tab = await eda.dmt_EditorControl.openDocument({json.dumps(page_uuid)});
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});
let delW = 0, delF = 0, delL = 0;
const wIds = await eda.sch_PrimitiveWire.getAllPrimitiveId().catch(()=>[]);
for (let i = 0; i < (wIds || []).length; i += 40) {{
  const ch = wIds.slice(i, i + 40);
  try {{ await Promise.resolve(eda.sch_PrimitiveWire.delete(ch)); delW += ch.length; }} catch (e) {{}}
}}

const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
const realCompIds = new Set();
const delFlagIds = [];
for (const c of (comps || [])) {{
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  const cid = String(c.getState_PrimitiveId());
  if (ct === 'netflag' || ct === 'netport' || ct === 'noconnect') delFlagIds.push(cid);
  else realCompIds.add(cid);
}}
for (let i = 0; i < delFlagIds.length; i += 40) {{
  const ch = delFlagIds.slice(i, i + 40);
  try {{ await Promise.resolve(eda.sch_PrimitiveComponent.delete(ch)); delF += ch.length; }} catch (e) {{}}
}}

const attrs = await eda.sch_PrimitiveAttribute.getAll().catch(()=>[]);
const delLblIds = [];
for (const a of (attrs || [])) {{
  const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
  const key = String(a.getState_Key ? a.getState_Key() : '');
  if (key === 'Name' && !realCompIds.has(pid)) delLblIds.push(String(a.getState_PrimitiveId()));
}}
for (let i = 0; i < delLblIds.length; i += 40) {{
  const ch = delLblIds.slice(i, i + 40);
  try {{ await Promise.resolve(eda.sch_PrimitiveAttribute.delete(ch)); delL += ch.length; }} catch (e) {{}}
}}
await eda.sch_Document.save();
return {{ delW, delF, delL }};
"""
        raw_c = invoke_js_body(SESSION, clear_js, timeout_ms=120000)
        cres = raw_c.get("parsed", {}).get("value", raw_c)
        print(f"  cleared: {cres}", flush=True)

        # 3. Execute clean sch_builder wiring plan!
        wire_js = (
            f"const _t = await eda.dmt_EditorControl.openDocument({json.dumps(page_uuid)});\n"
            "await eda.dmt_EditorControl.waitForDocumentReady(_t).catch(()=>{});\n"
            + sch_builder.build_wire_js(plan)
        )
        raw_w = invoke_js_body(SESSION, wire_js, timeout_ms=300000)
        wres = raw_w.get("parsed", {}).get("value", raw_w)
        print(f"  wired: wireOk={wres.get('wireOk')} flagOk={wres.get('flagOk')} labelOk={wres.get('labelOk')} ncOk={wres.get('ncOk')}", flush=True)

    # 4. Run global strict ERC & render all 3 fresh PNGs!
    erc = invoke_js_body(
        SESSION,
        "const p = await eda.sch_Drc.check(true, false, false); const d = await eda.sch_Drc.check(true, false, true); return { ercPassed: p, ercCount: Array.isArray(d) ? d.length : 0, sample: (d || []).slice(0, 10) };",
        timeout_ms=120000,
    )["parsed"]["value"]
    print("\n=== GLOBAL STRICT ERC AFTER CLEAN RE-WIRE ===", json.dumps(erc, ensure_ascii=False, indent=2), flush=True)

    for pname, _ in specs:
        page_uuid, fname = PAGE_UUIDS[pname]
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
