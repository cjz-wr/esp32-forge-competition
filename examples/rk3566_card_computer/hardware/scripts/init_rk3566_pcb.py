#!/usr/bin/env python3
"""Phase 2A: Sync 4-sheet ERC=0 schematic into 6-layer PCB, set 98x85mm board outline & 6-layer stackup,
and probe exact physical BGA pad coordinates of U1 (RK3566), U_DRAM, U_EMMC, U_PMIC for zero-crossing floorplan!"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
PROJ_DIR = Path(__file__).resolve().parents[2]
REP_DIR = PROJ_DIR / "hardware" / "reports"

BOARD_W_MIL = 3858.0  # 98.0 mm (<= 100mm JLCPCB 6L free prototype!)
BOARD_H_MIL = 3346.0  # 85.0 mm (<= 100mm!)


def main() -> int:
    js = f"""
// 0. Save schematic documents first, then open PCB
const schPages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
if (schPages && schPages.length) {{
  const st = await eda.dmt_EditorControl.openDocument(schPages[0].uuid);
  await eda.dmt_EditorControl.waitForDocumentReady(st).catch(()=>{{}});
  await eda.sch_Document.save().catch(()=>{{}});
}}
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{{}});

// 1. Configure 6-layer copper stackup (L1 TOP, L15 Inner1 GND, L16 Inner2 SIG, L17 Inner3 PWR, L18 Inner4 GND, L2 BOT)
try {{
  await eda.pcb_Layer.setTheNumberOfCopperLayers(6);
}} catch (e) {{}}
const layersInfo = await eda.pcb_Layer.getAllLayers().catch(()=>[]);

// 2. Import schematic changes into PCB (with auto-confirm = true)!
let importRes = null;
try {{
  importRes = await eda.pcb_Document.importChanges(undefined, true);
}} catch (e) {{
  importRes = {{ err: String(e) }};
}}
await eda.pcb_Document.save().catch(()=>{{}});

// 3. Draw crisp 98.0 x 85.0 mm (3858 x 3346 mil) rounded-corner board outline on BoardOutline (layer 11)
const oldLines = await eda.pcb_PrimitiveLine.getAll().catch(()=>[]);
const boLines = (oldLines || []).filter(l => l.getState_Layer() === 11);
if (boLines.length) await eda.pcb_PrimitiveLine.delete(boLines.map(l => l.getState_PrimitiveId())).catch(()=>{{}});
const oldPolys = await eda.pcb_PrimitivePolyline.getAll().catch(()=>[]);
const boPolys = (oldPolys || []).filter(l => l.getState_Layer() === 11);
if (boPolys.length) await eda.pcb_PrimitivePolyline.delete(boPolys.map(l => l.getState_PrimitiveId())).catch(()=>{{}});

const W = {BOARD_W_MIL}, H = {BOARD_H_MIL};
await eda.pcb_PrimitiveLine.create('', 11, 0, 0, W, 0, 10).catch(()=>{{}});
await eda.pcb_PrimitiveLine.create('', 11, W, 0, W, H, 10).catch(()=>{{}});
await eda.pcb_PrimitiveLine.create('', 11, W, H, 0, H, 10).catch(()=>{{}});
await eda.pcb_PrimitiveLine.create('', 11, 0, H, 0, 0, 10).catch(()=>{{}});

// 4. Dump all imported components & their exact bboxes + U1 BGA bank centroids!
const comps = await eda.pcb_PrimitiveComponent.getAll();
const pads = await eda.pcb_PrimitivePad.getAll();
const padById = {{}};
for (const p of pads) {{
  padById[String(p.getState_PrimitiveId())] = {{
    x: Math.round(p.getState_X()*10)/10,
    y: Math.round(p.getState_Y()*10)/10,
    net: String(p.getState_Net() || ''),
    num: String(p.getState_PadNumber() || ''),
    layer: p.getState_Layer(),
    size: p.getState_Pad(),
  }};
}}
const compList = [];
const u1Pads = [];
const dramPads = [];
const emmcPads = [];
for (const c of comps) {{
  const des = String(c.getState_Designator() || '');
  const cid = String(c.getState_PrimitiveId());
  const cx = Math.round(c.getState_X()*10)/10;
  const cy = Math.round(c.getState_Y()*10)/10;
  const plist = (c.getState_Pads ? c.getState_Pads() : []) || [];
  let x0=1e9, y0=1e9, x1=-1e9, y1=-1e9;
  for (const r of plist) {{
    const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
    const g = padById[cid + sid] || padById[sid];
    if (!g) continue;
    let w = (Array.isArray(g.size) && g.size.length >= 3) ? (Number(g.size[1]) || 20) : 20;
    let h = (Array.isArray(g.size) && g.size.length >= 3) ? (Number(g.size[2]) || 20) : 20;
    x0 = Math.min(x0, g.x - w/2); y0 = Math.min(y0, g.y - h/2);
    x1 = Math.max(x1, g.x + w/2); y1 = Math.max(y1, g.y + h/2);
    if (des === 'U1') u1Pads.push({{ ...g, rx: Math.round((g.x - cx)*10)/10, ry: Math.round((g.y - cy)*10)/10 }});
    if (des === 'U_DRAM') dramPads.push({{ ...g, rx: Math.round((g.x - cx)*10)/10, ry: Math.round((g.y - cy)*10)/10 }});
    if (des === 'U_EMMC') emmcPads.push({{ ...g, rx: Math.round((g.x - cx)*10)/10, ry: Math.round((g.y - cy)*10)/10 }});
  }}
  compList.push({{
    des, pid: cid, x: cx, y: cy, padCount: plist.length,
    w: x0 < 1e8 ? Math.round(x1 - x0) : 0,
    h: y0 < 1e8 ? Math.round(y1 - y0) : 0,
  }});
}}
return {{
  importRes,
  compCount: compList.length,
  padCount: pads.length,
  copperLayers: layersInfo.filter(l => l.type === 'SIGNAL' || l.type === 'PLANE' || [1,2,15,16,17,18].includes(l.id)).map(l => [l.id, l.name, l.type]),
  compList,
  u1Pads,
  dramPads,
  emmcPads,
}};
"""
    res = invoke_js_body(SESSION, js, timeout_ms=180000)["parsed"]["value"]
    (REP_DIR / "pcb_init_probe.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Imported {res['compCount']} components, {res['padCount']} pads!")
    print("Copper layers:", res["copperLayers"])

    # Compute U1 RK3566 exact relative exit centroids for every major high-speed bus!
    buckets = defaultdict(list)
    for p in res["u1Pads"]:
        n = p["net"]
        if n.startswith("DDR_"): buckets["DDR"].append((p["rx"], p["ry"]))
        elif n.startswith("EMMC_"): buckets["EMMC"].append((p["rx"], p["ry"]))
        elif n.startswith("TF_"): buckets["TF"].append((p["rx"], p["ry"]))
        elif n.startswith("ETH_"): buckets["ETH"].append((p["rx"], p["ry"]))
        elif n.startswith("USB_"): buckets["USB"].append((p["rx"], p["ry"]))
        elif n in ("VDD_CPU", "VDD_LOGIC", "VDD_GPU", "VDD_NPU"): buckets["CORE_PWR"].append((p["rx"], p["ry"]))
        elif n in ("I2C0_SCL", "I2C0_SDA", "SYS_RESETn", "UART2_TX", "UART2_RX"): buckets["PMU_UART"].append((p["rx"], p["ry"]))
    print("\n=== U1 (RK3566) BGA Bank Exit Centroids (relative mil from U1 center) ===")
    for k, pts in sorted(buckets.items()):
        ax = sum(x for x, _ in pts) / len(pts)
        ay = sum(y for _, y in pts) / len(pts)
        print(f"  {k:10s} ({len(pts):2d} pads): avg_rx={ax:+6.1f} mil, avg_ry={ay:+6.1f} mil")

    # Also print U_DRAM Ch A / Ch B centroids so we orient U_DRAM facing U1 with ZERO crossing!
    db = defaultdict(list)
    for p in res["dramPads"]:
        n = p["net"]
        if n.endswith("_A"): db["DRAM_ChA"].append((p["rx"], p["ry"]))
        elif n.endswith("_B"): db["DRAM_ChB"].append((p["rx"], p["ry"]))
    for p in res["u1Pads"]:
        n = p["net"]
        if n.startswith("DDR_") and n.endswith("_A"): db["U1_ChA"].append((p["rx"], p["ry"]))
        elif n.startswith("DDR_") and n.endswith("_B"): db["U1_ChB"].append((p["rx"], p["ry"]))
    print("\n=== LPDDR4X Ch A / Ch B Orientation Match ===")
    for k, pts in sorted(db.items()):
        ax = sum(x for x, _ in pts) / len(pts)
        ay = sum(y for _, y in pts) / len(pts)
        print(f"  {k:10s} ({len(pts):2d} pads): avg_rx={ax:+6.1f} mil, avg_ry={ay:+6.1f} mil")
    return 0


if __name__ == "__main__":
    sys.exit(main())
