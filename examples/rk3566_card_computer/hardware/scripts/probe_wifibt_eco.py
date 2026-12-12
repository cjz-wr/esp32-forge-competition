#!/usr/bin/env python3
"""Inspect live Schematic P2 (U1 Bank5 pins) & P4 (empty space) + live PCB U1 SDMMC1/UART1 ball positions."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

# Check PCB U1 coordinates for the 11 new pins + existing UART1/BT/WIFI pins
placed = json.loads((REP_DIR / "pcb_pads_placed.json").read_text(encoding="utf-8"))
want_nums = {"1C19", "1E18", "1D18", "1A20", "B35", "B37", "A35", "1C20", "F38", "F37", "G37", "D38", "A37", "B36"}
u1_balls = [p for p in placed["pads"] if p["des"] == "U1" and p["num"] in want_nums]
print("PCB U1 Wi-Fi/BT ball coordinates:")
for b in sorted(u1_balls, key=lambda x: (x["x"], x["y"])):
    print(f"  U1.{b['num']:5s} ({b.get('net',''):12s}) @ ({b['x']:.1f}, {b['y']:.1f})")

js = r"""
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
// Page 2: inspect U1 Bank5 pin positions and NC flags on those 11 pins
const tab2 = await eda.dmt_EditorControl.openDocument(pages[1].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab2).catch(()=>{});
const comps2 = await eda.sch_PrimitiveComponent.getAll();
const targetNames = new Set([
  'GPIO2_A3_u','GPIO2_A4_u','GPIO2_A5_u','GPIO2_A6_u','GPIO2_A7_u','GPIO2_B0_d',
  'GPIO2_B1_d','GPIO2_B5_u','GPIO2_B6_u','GPIO2_C0_d','GPIO2_C1_d'
]);
const p2Pins = [];
for (const c of comps2) {
  if (String(c.getState_Designator ? c.getState_Designator() : '') === 'U1') {
    const ps = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
    for (const p of (ps || [])) {
      const nm = String(p.getState_PinName ? p.getState_PinName() : '');
      if (targetNames.has(nm)) {
        p2Pins.push({
          num: String(p.getState_PinNumber()), name: nm,
          x: p.getState_X(), y: p.getState_Y(), rot: p.getState_Rotation ? p.getState_Rotation() : 0
        });
      }
    }
  }
}

// Page 4: check bounding box of existing components
const tab4 = await eda.dmt_EditorControl.openDocument(pages[3].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab4).catch(()=>{});
const comps4 = await eda.sch_PrimitiveComponent.getAll();
const p4Comps = comps4.map(c => ({
  des: c.getState_Designator ? c.getState_Designator() : '',
  x: c.getState_X ? c.getState_X() : 0,
  y: c.getState_Y ? c.getState_Y() : 0,
}));
return { p2Pins, p4Comps };
"""
res = invoke_js_body(SESSION, js, timeout_ms=60000)["parsed"]["value"]
print("\nSCH P2 target pins:")
for p in res["p2Pins"]:
    print(" ", p)
print("\nSCH P4 existing components:")
for c in res["p4Comps"]:
    print(" ", c)
