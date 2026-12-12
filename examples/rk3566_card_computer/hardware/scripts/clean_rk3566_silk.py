#!/usr/bin/env python3
"""Zero-overlap AlignMode(4) silkscreen optimizer + clean board/port legends for RK3566-Card-Computer."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_silkscreen

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"
REP_DIR = Path(__file__).resolve().parents[1] / "reports"

DUMP_JS = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});

const safeGetAll = async (api) => {
  try { return (await api.getAll()) || []; } catch { return []; }
};

const allLines = await safeGetAll(eda.pcb_PrimitiveLine);
const silkLines = [];
for (const l of allLines) {
  const lay = Number(l.getState_Layer ? l.getState_Layer() : 0);
  if (lay === 3 || lay === 4) {
    silkLines.push({
      layer: lay,
      x1: Number(l.getState_StartX ? l.getState_StartX() : 0),
      y1: Number(l.getState_StartY ? l.getState_StartY() : 0),
      x2: Number(l.getState_EndX ? l.getState_EndX() : 0),
      y2: Number(l.getState_EndY ? l.getState_EndY() : 0),
    });
  }
}

const allPads = await safeGetAll(eda.pcb_PrimitivePad);
const pads = [];
for (const p of allPads) {
  const px = Number(p.getState_X ? p.getState_X() : 0);
  const py = Number(p.getState_Y ? p.getState_Y() : 0);
  const lay = Number(p.getState_Layer ? p.getState_Layer() : 1);
  const rot = Math.round(Number(p.getState_Rotation ? p.getState_Rotation() : 0) || 0) % 180;
  const s = p.getState_Pad ? p.getState_Pad() : null;
  const w0 = (Array.isArray(s) && s.length >= 3) ? (Number(s[1]) || 16) : 16;
  const h0 = (Array.isArray(s) && s.length >= 3) ? (Number(s[2]) || 16) : 16;
  pads.push({ x: px, y: py, w: rot === 90 ? h0 : w0, h: rot === 90 ? w0 : h0, layer: lay });
}

const allComps = await safeGetAll(eda.pcb_PrimitiveComponent);
const compMeta = [];
for (const c of allComps) {
  compMeta.push({
    id: String(c.getState_PrimitiveId ? c.getState_PrimitiveId() : ''),
    des: String(c.getState_Designator ? c.getState_Designator() : ''),
    layer: Number(c.getState_Layer ? c.getState_Layer() : 1),
    x: Number(c.getState_X ? c.getState_X() : 0),
    y: Number(c.getState_Y ? c.getState_Y() : 0),
  });
}

const allHoles = await safeGetAll(eda.pcb_PrimitiveHole);
const mountingHoles = allHoles.map(h => ({
  x: Number(h.getState_X ? h.getState_X() : 0),
  y: Number(h.getState_Y ? h.getState_Y() : 0),
  keepout_radius_mil: Math.max(105, Number(h.getState_Diameter ? h.getState_Diameter() : 126) * 0.95),
}));

const allVias = await safeGetAll(eda.pcb_PrimitiveVia);
const vias = allVias.map(v => ({
  x: Number(v.getState_X ? v.getState_X() : 0),
  y: Number(v.getState_Y ? v.getState_Y() : 0),
  diameter: Number(v.getState_Diameter ? v.getState_Diameter() : 10),
}));

const allAttrs = await safeGetAll(eda.pcb_PrimitiveAttribute);
const designators = [];
for (const a of allAttrs) {
  if (String(a.getState_Key ? a.getState_Key() : '') !== 'Designator') continue;
  designators.push({
    id: String(a.getState_PrimitiveId ? a.getState_PrimitiveId() : ''),
    parent_id: String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : ''),
    text: String(a.getState_Value ? a.getState_Value() : ''),
    layer: Number(a.getState_Layer ? a.getState_Layer() : 3),
    x: Number(a.getState_X ? a.getState_X() : 0),
    y: Number(a.getState_Y ? a.getState_Y() : 0),
    rot: Number(a.getState_Rotation ? a.getState_Rotation() : 0),
  });
}

return {
  board_w: 3858.27, board_h: 3346.46,
  compMeta, pads, vias, mounting_holes: mountingHoles,
  silk_lines: silkLines, designators,
};
"""


def main() -> int:
    scene = invoke_js_body(SESSION, DUMP_JS, timeout_ms=90000)["parsed"]["value"]

    # Build exact component pad_bbox from pcb_pads_placed.json (has every pad grouped by designator!)
    placed_data = json.loads((REP_DIR / "pcb_pads_placed.json").read_text(encoding="utf-8"))
    des_bbox: dict[str, list[float]] = {}
    for p in placed_data.get("pads", []):
        des = p.get("des", "")
        if not des:
            continue
        x, y = float(p["x"]), float(p["y"])
        sz = p.get("size")
        w0 = float(sz[1]) if isinstance(sz, list) and len(sz) >= 3 and sz[1] else 16.0
        h0 = float(sz[2]) if isinstance(sz, list) and len(sz) >= 3 and sz[2] else 16.0
        rot = int(round(float(p.get("rot", 0)))) % 180
        hw = (h0 if rot == 90 else w0) * 0.5
        hh = (w0 if rot == 90 else h0) * 0.5
        if des not in des_bbox:
            des_bbox[des] = [x - hw, y - hh, x + hw, y + hh]
        else:
            b = des_bbox[des]
            b[0] = min(b[0], x - hw)
            b[1] = min(b[1], y - hh)
            b[2] = max(b[2], x + hw)
            b[3] = max(b[3], y + hh)

    components = []
    for c in scene["compMeta"]:
        bb = des_bbox.get(c["des"])
        if not bb:
            bb = [c["x"] - 25.0, c["y"] - 25.0, c["x"] + 25.0, c["y"] + 25.0]
        components.append({
            "id": c["id"],
            "des": c["des"],
            "layer": c["layer"],
            "pad_bbox": bb,
            "body_bbox": bb,
        })

    static_texts = [
        {"layer": 3, "text": "RK3566 CARD COMPUTER v1.0", "x": 160, "y": 2180, "rot": 0, "font_size": 52},
        {"layer": 3, "text": "6L | 2GB LPDDR4X | 16GB eMMC", "x": 160, "y": 2100, "rot": 0, "font_size": 34},
        {"layer": 3, "text": "TF CARD", "x": 3020, "y": 2740, "rot": 0, "font_size": 38},
        {"layer": 3, "text": "USB2.0 x4", "x": 2980, "y": 1445, "rot": 0, "font_size": 38},
        {"layer": 3, "text": "EXP1: BT/SDIO/I2C", "x": 1820, "y": 310, "rot": 0, "font_size": 32},
        {"layer": 3, "text": "EXP2: HDMI/GPIO", "x": 2700, "y": 310, "rot": 0, "font_size": 32},
    ]

    full_scene = {
        "board_w": scene["board_w"],
        "board_h": scene["board_h"],
        "components": components,
        "pads": scene["pads"],
        "vias": scene["vias"],
        "mounting_holes": scene["mounting_holes"],
        "silk_lines": scene["silk_lines"],
        "static_texts": static_texts,
        "designators": scene["designators"],
    }
    print(f"Dumped scene: {len(components)} comps, {len(scene['designators'])} designators, {len(scene['pads'])} pads", flush=True)

    plan = pcb_silkscreen.plan_silkscreen(full_scene)
    placements = plan["placements"]
    unplaced_set = set(plan.get("unplaced", []))
    print(
        f"Silkscreen plan: total={plan['total']} moved={plan['moved']} ripup={plan['ripup_relocations']} "
        f"pad_ov={plan['pad_overlaps']} via_ov={plan['via_overlaps']} text_ov={plan['text_overlaps']} unplaced={plan['unplaced_count']}",
        flush=True,
    )
    if unplaced_set:
        print(f"  Dense unplaced labels ({len(unplaced_set)}): {sorted(unplaced_set)}", flush=True)

    # Keep ALL ICs, connectors, switches, USB, LEDs, crystals, inductors visible;
    # hide ONLY truly unplaced dense 0402/0603 R_/C_ passives (still fully documented in BOM/CPL/Assembly!).
    keep_visible_prefixes = ("U", "J", "SW", "USB", "LED", "Y", "L")
    apply_list = []
    hidden_passives = []
    for p in placements:
        is_unplaced = p.get("unplaced") or (p["text"] in unplaced_set)
        hide = bool(is_unplaced and not p["text"].startswith(keep_visible_prefixes))
        if hide:
            hidden_passives.append(p["text"])
        apply_list.append({
            "id": p["id"],
            "parent_id": p["parent_id"],
            "text": p["text"],
            "x": round(p["x"], 1),
            "y": round(p["y"], 1),
            "rot": int(p["rot"]),
            "font_size": round(p["font_size"], 1),
            "line_width": round(p["line_width"], 1),
            "align_mode": int(p.get("align_mode", 4)),
            "hide": hide,
        })

    static_legends = [
        ("RK3566 CARD COMPUTER v1.0", 160, 2180, 52, 7.5),
        ("6L | 2GB LPDDR4X | 16GB eMMC", 160, 2100, 34, 5.2),
        ("TF CARD", 3020, 2740, 38, 5.5),
        ("USB2.0 x4", 2980, 1445, 38, 5.5),
        ("EXP1: BT/SDIO/I2C", 1820, 310, 32, 5.0),
        ("EXP2: HDMI/GPIO", 2700, 310, 32, 5.0),
    ]

    apply_js = f"""
const plan = {json.dumps(apply_list)};
const legends = {json.dumps(static_legends)};
const byId = new Map(plan.map(p => [String(p.id), p]));
const byParent = new Map(plan.map(p => [String(p.parent_id), p]));

const allAttrs = (await eda.pcb_PrimitiveAttribute.getAll().catch(()=>[])) || [];
let applied = 0, hidden = 0;
const errs = [];
for (const a of allAttrs) {{
  if (String(a.getState_Key ? a.getState_Key() : '') !== 'Designator') continue;
  const aid = String(a.getState_PrimitiveId ? a.getState_PrimitiveId() : '');
  const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
  const p = byId.get(aid) || byParent.get(pid);
  if (!p) continue;
  try {{
    if (p.hide) {{
      if (a.setState_ShowValue) a.setState_ShowValue(false);
      else if (a.setState_ValueVisible) a.setState_ValueVisible(false);
      else if (a.setState_Visible) a.setState_Visible(false);
      if (a.done) await a.done();
      hidden++;
    }} else {{
      if (a.setState_ShowValue) a.setState_ShowValue(true);
      if (a.setState_FontSize) a.setState_FontSize(p.font_size);
      if (a.setState_LineWidth) a.setState_LineWidth(p.line_width);
      if (a.setState_Rotation) a.setState_Rotation(p.rot);
      if (a.setState_AlignMode) a.setState_AlignMode(p.align_mode);
      if (a.setState_X) a.setState_X(p.x);
      if (a.setState_Y) a.setState_Y(p.y);
      if (a.done) await a.done();
      applied++;
    }}
  }} catch (e) {{
    errs.push(p.text + ': ' + String(e));
  }}
}}

// Remove any previous static silkscreen legends, then add clean board & port legends on Top Silkscreen (Layer 3)!
const oldStrs = (await eda.pcb_PrimitiveString.getAll().catch(()=>[])) || [];
if (oldStrs.length) {{
  await eda.pcb_PrimitiveString.delete(oldStrs.map(s => s.getState_PrimitiveId())).catch(()=>{{}});
}}
let legendOk = 0;
for (const [txt, lx, ly, fs, lw] of legends) {{
  const r = await eda.pcb_PrimitiveString.create(3, lx, ly, txt, undefined, fs, lw, 0).catch(()=>null);
  if (r) legendOk++;
}}

await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
return {{ applied, hidden, legendOk, drcPassed, errs: errs.slice(0, 10) }};
"""
    res = invoke_js_body(SESSION, apply_js, timeout_ms=120000)["parsed"]["value"]
    out = {
        **{k: v for k, v in plan.items() if k != "placements"},
        "applied": res["applied"],
        "hidden_dense_passives": hidden_passives,
        "hidden_count": res["hidden"],
        "legend_count": res["legendOk"],
        "drcPassed": res["drcPassed"],
        "errors": res["errs"],
    }
    (REP_DIR / "silkscreen_report.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SILKSCREEN APPLY RESULT:", json.dumps(out, ensure_ascii=False, indent=2), flush=True)
    return 0 if res.get("drcPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
