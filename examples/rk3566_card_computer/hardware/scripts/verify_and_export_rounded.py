#!/usr/bin/env python3
"""Warm schematic netlist cache on session 67c5d983..., verify literal DRC = 0 on concentric R=3.81mm rounded PCB,
and export fresh rounded-corner 2D previews + 6-layer Gerber/BOM/CPL!"""
import base64, json, subprocess, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SID = "67c5d983-2e89-49d0-9b59-7755f6b542cb"
HW_DIR = Path(__file__).resolve().parents[1]
REP_DIR = HW_DIR / "reports"
PREV_DIR = HW_DIR / "previews"
MFG_DIR = HW_DIR / "manufacturing"

js = r"""
// Warm schematic netlist cache (fresh headless session only opened PCB1 so far)
const schPages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const tabS = await eda.dmt_EditorControl.openDocument(schPages[0].uuid);
await Promise.race([eda.dmt_EditorControl.waitForDocumentReady(tabS).catch(()=>{}), new Promise(r => setTimeout(r, 2000))]);
await eda.sch_Netlist.getNetlist().catch(()=>'');

// Switch back to PCB1 and run strict native DRC!
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tabP = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await Promise.race([eda.dmt_EditorControl.waitForDocumentReady(tabP).catch(()=>{}), new Promise(r => setTimeout(r, 2000))]);
await new Promise(r => setTimeout(r, 500));

const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {};
for (const grp of (drcRaw || [])) {
  let cnt = 0;
  for (const sub of (grp.list || [])) cnt += (sub.list || []).length;
  if (cnt > 0) byType[grp.name || 'DRC'] = (byType[grp.name || 'DRC'] || 0) + cnt;
}
const totalComps = ((await eda.pcb_PrimitiveComponent.getAll().catch(()=>[])) || []).length;
const totalLines = ((await eda.pcb_PrimitiveLine.getAll().catch(()=>[])) || []).length;
const totalVias  = ((await eda.pcb_PrimitiveVia.getAll().catch(()=>[])) || []).length;
const totalPours = ((await eda.pcb_PrimitivePour.getAll().catch(()=>[])) || []).length;
return { drcPassed, byType, totalComps, totalLines, totalVias, totalPours };
"""

res = invoke_js_body(SID, js, timeout_ms=90000)["parsed"]["value"]
print("DRC result:", json.dumps(res, indent=2, ensure_ascii=False), flush=True)

if res["drcPassed"] and not res["byType"]:
    (REP_DIR / "final_drc_zero_verified.json").write_text(json.dumps({
        "drcPassed": True,
        "byType": {},
        "boardMm": [98.0, 86.0],
        "boardMil": [3858.0, 3386.0],
        "cornerRadiusMm": 3.81,
        "cornerRadiusMil": 150.0,
        "totalComps": res["totalComps"],
        "totalLines": res["totalLines"],
        "totalVias": res["totalVias"],
        "totalPours": res["totalPours"],
    }, indent=2), encoding="utf-8")
    print("*** LITERAL DRC = 0 VERIFIED & SAVED! ***", flush=True)

def export_one(label, expr, out_name):
    js_e = f"""
const f = await ({expr});
if (!f) return {{ ok: false }};
const buf = new Uint8Array(await f.arrayBuffer());
let bin = '';
for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
return {{ ok: true, size: buf.length, b64: btoa(bin) }};
"""
    r = invoke_js_body(SID, js_e, timeout_ms=120000)["parsed"]["value"]
    out_p = MFG_DIR / out_name
    out_p.write_bytes(base64.b64decode(r["b64"]))
    print(f"Exported {label}: {out_p.name} ({r['size']} bytes)", flush=True)

export_one("Gerber", "eda.pcb_ManufactureData.getGerberFile('Gerber_RK3566_Card_Computer')", "Gerber_RK3566_Card_Computer.zip")
export_one("BOM", "eda.pcb_ManufactureData.getBomFile('BOM_RK3566_Card_Computer', 'csv')", "BOM_RK3566_Card_Computer.csv")
export_one("CPL", "eda.pcb_ManufactureData.getPickAndPlaceFile('CPL_RK3566_Card_Computer', 'csv')", "CPL_RK3566_Card_Computer.csv")

r_prev = subprocess.run(
    [sys.executable, str(REPO_ROOT / "scripts" / "eda_bridge.py"), "audit-live", "--session", SID, "--kind", "pcb", "--out", str(PREV_DIR)],
    capture_output=True, text=True, check=False
)
print("2D preview export rc:", r_prev.returncode, flush=True)
if r_prev.returncode != 0:
    print(r_prev.stderr[-800:], flush=True)
