#!/usr/bin/env python3
"""Open isolated headless session on RK3566-Card-Computer, apply sleek concentric R=3.81mm (150mil) rounded corners
+ symmetrical M3 holes (MH3/MH4 at y=3236) + matching rounded GND pours (R_pour=136mil), verify literal DRC = 0,
and re-export fresh rounded-corner 2D previews + 6-layer Gerber/BOM/CPL!"""
import base64, json, subprocess, sys, time, zipfile
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import eda_bridge
from eda_bridge import invoke_js_body

PROJ_UUID = "6e36fd7efb59471e8319127861aa6df3"
HW_DIR = Path(__file__).resolve().parents[1]
REP_DIR = HW_DIR / "reports"
PREV_DIR = HW_DIR / "previews"
MFG_DIR = HW_DIR / "manufacturing"

# 1. Reuse existing session if any, else launch isolated headless session!
sess_list = eda_bridge.run_cli_command(["session", "list"])
sessions = (sess_list.get("parsed") or {}).get("value") or []
sid = None
if sessions:
    sid = sessions[0].get("sessionId") or sessions[0].get("id")
    print("Reusing live session:", sid, flush=True)
else:
    opened = eda_bridge.open_isolated_headless_session(timeout=45)
    if not opened.get("ok"):
        raise RuntimeError(f"Failed to launch headless session: {opened}")
    sid = opened["sessionId"]
    print("Launched isolated headless session:", sid, flush=True)

# 2. Open RK3566-Card-Computer project (if not already active)
cur_proj = invoke_js_body(sid, "const p = await eda.dmt_Project.getCurrentProjectInfo().catch(()=>null); return p ? p.uuid : null;", timeout_ms=20000)
cur_uuid = (cur_proj.get("parsed") or {}).get("value")
if cur_uuid != PROJ_UUID:
    print("Opening project", PROJ_UUID, "...", flush=True)
    invoke_js_body(sid, eda_bridge.build_open_project_js(PROJ_UUID), timeout_ms=25000)
    # Wait for project reload
    for _ in range(25):
        time.sleep(1.5)
        chk = invoke_js_body(sid, "const p = await eda.dmt_Project.getCurrentProjectInfo().catch(()=>null); return p ? p.uuid : null;", timeout_ms=15000)
        if (chk.get("parsed") or {}).get("value") == PROJ_UUID:
            print("Project loaded!", flush=True)
            break
    else:
        raise RuntimeError("Timed out waiting for RK3566-Card-Computer project to load!")

# 3. Open PCB1, apply concentric R=150mil (3.81mm) rounded corners + align MH3/MH4 + rounded GND pours + DRC = 0!
js = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(()=>null);
if (!cur || cur.documentType !== 3) {
  const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
  await Promise.race([eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{}), new Promise(r => setTimeout(r, 3000))]);
  await new Promise(r => setTimeout(r, 800));
}

const W = 3858.0, H = 3386.0, R = 150.0; // 98.0 x 86.0 mm, R = 3.81 mm (concentric with M3 holes!)
const out = {};

// 3a. Replace Layer 11 BoardOutline with concentric R=150mil (3.81mm) rounded rectangle!
const oldBo = ((await eda.pcb_PrimitivePolyline.getAll().catch(()=>[])) || []).filter(p => p && p.getState_Layer && p.getState_Layer() === 11);
if (oldBo.length) await eda.pcb_PrimitivePolyline.delete(oldBo.map(p => p.getState_PrimitiveId()));
const boPoly = eda.pcb_MathPolygon.createPolygon(['R', 0, H, W, H, 0, R]);
const boRes = await eda.pcb_PrimitivePolyline.create('', 11, boPoly, 10, false);
out.boardOutlineId = boRes ? boRes.getState_PrimitiveId() : null;

// 3b. Align MH3 & MH4 symmetrically to y = H - 150 = 3236 (concentric with top rounded corners!)
const pads = (await eda.pcb_PrimitivePad.getAll().catch(()=>[])) || [];
let mhMoved = 0;
for (const p of pads) {
  const num = String(p.getState_PadNumber ? (p.getState_PadNumber()||'') : '');
  if (num === 'MH3' || num === 'MH4') {
    p.setState_Y(H - 150.0);
    await p.done();
    mhMoved++;
  }
}
out.mhMoved = mhMoved;

// 3c. Replace the 4 full-board GND pours (L1, L2, L15, L18) with matching rounded corners R_pour = 136mil!
const oldGndPours = ((await eda.pcb_PrimitivePour.getAll().catch(()=>[])) || []).filter(
  p => p && p.getState_Net() === 'GND' && [1, 2, 15, 18].includes(p.getState_Layer())
);
if (oldGndPours.length) await eda.pcb_PrimitivePour.delete(oldGndPours.map(p => p.getState_PrimitiveId()));
const pourRect = ['R', 14, H - 14, W - 28, H - 28, 0, R - 14];
const createdPours = [];
for (const ly of [15, 18, 1, 2]) {
  const poly = eda.pcb_MathPolygon.createPolygon(pourRect);
  const pr = await eda.pcb_PrimitivePour.create('GND', ly, poly, 'solid');
  createdPours.push({ layer: ly, id: pr ? pr.getState_PrimitiveId() : null });
}
out.createdPours = createdPours;

// 3d. Rebuild all 13 copper pours & save!
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();

// 3e. Run strict native DRC!
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {};
const samples = {};
for (const grp of (drcRaw || [])) {
  const nm = grp.name || 'DRC';
  let cnt = 0;
  for (const sub of (grp.list || [])) {
    const items = sub.list || [];
    cnt += items.length;
    if (!samples[nm] && items.length) samples[nm] = items.slice(0, 3);
  }
  if (cnt > 0) byType[nm] = (byType[nm] || 0) + cnt;
}

out.drcPassed = drcPassed;
out.byType = byType;
out.samples = samples;
out.boardMm = [98.0, 86.0];
out.cornerRadiusMm = 3.81;
out.totalComps = ((await eda.pcb_PrimitiveComponent.getAll().catch(()=>[])) || []).length;
out.totalLines = ((await eda.pcb_PrimitiveLine.getAll().catch(()=>[])) || []).length;
out.totalVias  = ((await eda.pcb_PrimitiveVia.getAll().catch(()=>[])) || []).length;
out.totalPours = ((await eda.pcb_PrimitivePour.getAll().catch(()=>[])) || []).length;
return out;
"""

raw = invoke_js_body(sid, js, timeout_ms=120000)
if "value" not in raw.get("parsed", {}):
    print("RAW ERR:", json.dumps(raw, indent=2, ensure_ascii=False)[:1500])
    sys.exit(1)
res = raw["parsed"]["value"]
print(json.dumps(res, indent=2, ensure_ascii=False), flush=True)

if not (res["drcPassed"] and not res["byType"]):
    sys.exit(1)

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
print("*** LITERAL DRC = 0 WITH CONCENTRIC R=3.81mm ROUNDED CORNERS VERIFIED! ***", flush=True)

# 4. Re-export Gerber ZIP, BOM, CPL directly on this session!
def export_one(label, expr, out_name):
    js_e = f"""
const f = await ({expr});
if (!f) return {{ ok: false }};
const buf = new Uint8Array(await f.arrayBuffer());
let bin = '';
for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
return {{ ok: true, size: buf.length, b64: btoa(bin) }};
"""
    r = invoke_js_body(sid, js_e, timeout_ms=120000)["parsed"]["value"]
    out_p = MFG_DIR / out_name
    out_p.write_bytes(base64.b64decode(r["b64"]))
    print(f"Exported {label}: {out_p.name} ({r['size']} bytes)", flush=True)

export_one("Gerber", "eda.pcb_ManufactureData.getGerberFile('Gerber_RK3566_Card_Computer')", "Gerber_RK3566_Card_Computer.zip")
export_one("BOM", "eda.pcb_ManufactureData.getBomFile('BOM_RK3566_Card_Computer', 'csv')", "BOM_RK3566_Card_Computer.csv")
export_one("CPL", "eda.pcb_ManufactureData.getPickAndPlaceFile('CPL_RK3566_Card_Computer', 'csv')", "CPL_RK3566_Card_Computer.csv")

# 5. Re-export high-res 2D previews + 4 quadrant zooms!
r_prev = subprocess.run(
    [sys.executable, str(REPO_ROOT / "scripts" / "eda_bridge.py"), "audit-live", "--session", sid, "--kind", "pcb", "--out", str(PREV_DIR)],
    capture_output=True, text=True, check=False
)
print("2D preview export rc:", r_prev.returncode, flush=True)
if r_prev.returncode != 0:
    print(r_prev.stderr[-800:], flush=True)
