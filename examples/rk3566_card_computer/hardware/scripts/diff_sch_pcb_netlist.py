#!/usr/bin/env python3
"""Diff Schematic netlist vs PCB pad netlist to find the exact 1-item Netlist Error!"""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
// 1. Get PCB pad -> net map on active PCB1 tab (use c.getState_Pads()!)
const comps = (await eda.pcb_PrimitiveComponent.getAll().catch(()=>[])) || [];
const pcbMap = {}; // "REF.PIN" -> net
for (const c of comps) {
  const des = String(c.getState_Designator ? (c.getState_Designator()||'') : '').trim();
  if (!des) continue;
  const pads = (c.getState_Pads ? c.getState_Pads() : []) || [];
  for (const p of pads) {
    const num = String(p.getState_PadNumber ? p.getState_PadNumber() : (p.padNumber || '')).trim();
    const net = String(p.getState_Net ? (p.getState_Net()||'') : (p.net || '')).trim();
    if (num) pcbMap[`${des}.${num}`] = net;
  }
}

// 2. Switch to P1 briefly to fetch Schematic JLCEDA netlist, then switch right back to PCB1!
const P1_TAB = 'fcb8236d4c82e9bb@6e36fd7efb59471e8319127861aa6df3';
const PCB_TAB = '972a1657e5b3ab07@6e36fd7efb59471e8319127861aa6df3';
await eda.dmt_EditorControl.activateDocument(P1_TAB);
await new Promise(r => setTimeout(r, 400));
const schNl = await eda.sch_Netlist.getNetlist('JLCEDA').catch(e => 'ERR:' + String(e));
await eda.dmt_EditorControl.activateDocument(PCB_TAB);
await new Promise(r => setTimeout(r, 400));
return { pcbPinCount: Object.keys(pcbMap).length, pcbMap, schNlType: typeof schNl, schNlLen: typeof schNl === 'string' ? schNl.length : 0, schNl };
"""
raw = invoke_js_body(r6.SESSION, js, timeout_ms=60000)
if "value" not in raw.get("parsed", {}):
    print("ERR:", json.dumps(raw, indent=2, ensure_ascii=False)[:1500])
    sys.exit(1)
v = raw["parsed"]["value"]
print("pcbPinCount:", v["pcbPinCount"], "schNlLen:", v["schNlLen"])

sch_raw = v["schNl"]
if isinstance(sch_raw, str) and sch_raw.startswith("{"):
    sch = json.loads(sch_raw)
else:
    print("schNl head:", str(sch_raw)[:500])
    sys.exit(0)

# Parse JLCEDA JSON netlist -> "REF.PIN" -> net
sch_map = {}
comps_dict = sch.get("components") or {}
if isinstance(comps_dict, dict):
    for comp_id, cobj in comps_dict.items():
        if not isinstance(cobj, dict):
            continue
        props = cobj.get("props") or {}
        des = str(props.get("Designator") or cobj.get("designator") or "").strip()
        if not des:
            continue
        pin_info = cobj.get("pinInfoMap") or cobj.get("pins") or {}
        if isinstance(pin_info, dict):
            for pnum, pinfo in pin_info.items():
                net = str(pinfo.get("net") or "").strip() if isinstance(pinfo, dict) else str(pinfo or "").strip()
                sch_map[f"{des}.{pnum}"] = net

pcb_map = v["pcbMap"]
all_keys = sorted(set(pcb_map.keys()) | set(sch_map.keys()))
diffs = []
for k in all_keys:
    pn = pcb_map.get(k, "<MISSING_PCB>")
    sn = sch_map.get(k, "<MISSING_SCH>")
    if pn != sn:
        diffs.append((k, sn, pn))

print(f"\nTotal diffs: {len(diffs)}")
for k, sn, pn in diffs[:60]:
    print(f"  {k:22s}  SCH={sn:25s}  PCB={pn}")
