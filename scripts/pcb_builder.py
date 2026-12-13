#!/usr/bin/env python3
"""Fast Zero-JS PCB Builder for JLCEDA Pro (2-Command Complete PCB Compiler).

Compresses 20-30 slow PCB trial-and-error rounds into 2 deterministic CLI calls (< 30s):
  1. `layout`:      sync schematic changes (importChanges), draw rounded outline (<=100x100mm guard),
                    place all components, drill corner M2.5 mounting holes, draw Top Silkscreen module
                    courtyard brackets, save & dump exact pad coordinates for `scripts/pcb_router.py`.
  2. `apply-route`: write vias first, write all 45-degree chamfered tracks from `route_plan.json`,
                    pour antenna-safe Top & Bottom GND copper, rebuild pours, save & run native DRC.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from eda_bridge import invoke_js_body

MM_TO_MIL = 39.3701


def validate_pcb_blueprint(bp: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    w_mm = float(bp.get("width_mm", 0.0))
    h_mm = float(bp.get("height_mm", 0.0))
    free_proto = bool(bp.get("free_prototype_eligible", True))
    if w_mm <= 0 or h_mm <= 0:
        errors.append("PCB blueprint must specify positive width_mm and height_mm.")
    if free_proto and (w_mm > 100.0 or h_mm > 100.0):
        errors.append(
            f"PCB size {w_mm}x{h_mm}mm exceeds JLCPCB 100x100mm free-prototype window (keep <= 99x99mm or set free_prototype_eligible=false)."
        )
    if not bp.get("components"):
        errors.append("PCB blueprint must provide a 'components' placement map {ref: {x, y, rot}}.")
    holes = bp.get("mounting_holes") or []
    if len(holes) >= 3:
        xs = [float(h.get("x", 0.0)) for h in holes]
        ys = [float(h.get("y", 0.0)) for h in holes]
        if (max(xs) - min(xs) < 80.0) or (max(ys) - min(ys) < 80.0):
            errors.append(
                "Mounting holes are collinear (all share nearly identical X or Y); place 4 mounting holes near the 4 board corners instead of a straight line across the board."
            )
    return errors


def _build_6l_drc_rules_js(*, allow_microvia: bool = False) -> str:
    """JS snippet aligning JLCEDA Pro DRC rules with JLCPCB 6-layer capability:
    - Free 6L default: 4mil (0.102mm) Track/Pad/Via spacing, 0.09mm min track, 0.30/0.40mm free-coupon min via
    - Microvia mode:   0.15/0.28mm min via (when plan uses <0.30mm vias)
    Always preserves Board Outline clearance (>= 0.254mm) untouched."""
    min_hole_mm = "0.15" if allow_microvia else "0.3"
    min_od_mm = "0.28" if allow_microvia else "0.4"
    return f"""
// Align 6-layer DRC rules with JLCPCB 6L process (4mil/0.102mm Track/Pad/Via spacing, {min_hole_mm}/{min_od_mm}mm min via)
let rulesUpdated6L = false;
if (eda.pcb_Drc && typeof eda.pcb_Drc.getCurrentRuleConfiguration === 'function' && typeof eda.pcb_Drc.overwriteCurrentRuleConfiguration === 'function') {{
  try {{
    const _curRule = await eda.pcb_Drc.getCurrentRuleConfiguration();
    const _cfg = _curRule && _curRule.config ? _curRule.config : null;
    if (_cfg && typeof _cfg === 'object') {{
      let _changed = false;
      const _sp = _cfg.Spacing && _cfg.Spacing['Safe Spacing'] && _cfg.Spacing['Safe Spacing'].copperThickness1oz;
      if (_sp && _sp.tables && Array.isArray(_sp.row) && Array.isArray(_sp.column)) {{
        const _k = String(_sp.unit || 'mm').toLowerCase() === 'mil' ? 39.3701 : 1.0;
        const _tight = new Set(['Track', 'SMD Pad', 'TH Pad', 'Via', 'Fill Region/Teardrop']);
        const _cap4 = Math.round(0.102 * _k * 1000) / 1000;
        const _cap5 = Math.round(0.127 * _k * 1000) / 1000;
        for (const _tb of Object.values(_sp.tables)) {{
          if (!_tb || !Array.isArray(_tb.content)) continue;
          for (let _r = 0; _r < _tb.content.length && _r < _sp.row.length; _r++) {{
            const _rn = String(_sp.row[_r] || '');
            const _rowArr = _tb.content[_r];
            if (!Array.isArray(_rowArr) || _rn === 'Board Outline') continue;
            for (let _c = 0; _c < _rowArr.length && _c < _sp.column.length; _c++) {{
              const _cn = String(_sp.column[_c] || '');
              if (_cn === 'Board Outline') continue;
              const _v = Number(_rowArr[_c]);
              if (!Number.isFinite(_v)) continue;
              if (_tight.has(_rn) && _tight.has(_cn) && _v > _cap4) {{
                _rowArr[_c] = _cap4;
                _changed = true;
              }} else if ((_rn === 'Copper/Plane Zone' || _cn === 'Copper/Plane Zone' || (_rn === 'Hole' && _tight.has(_cn))) && _v > _cap5) {{
                _rowArr[_c] = _cap5;
                _changed = true;
              }}
            }}
          }}
        }}
      }}
      const _tr = _cfg.Physics && _cfg.Physics.Track && _cfg.Physics.Track.copperThickness1oz;
      if (_tr && _tr.form && _tr.form.data) {{
        const _kT = String(_tr.unit || 'mm').toLowerCase() === 'mil' ? 39.3701 : 1.0;
        const _minW = Math.round(0.09 * _kT * 1000) / 1000;
        for (const _d of Object.values(_tr.form.data)) {{
          if (_d && Number(_d.minValue) > _minW) {{ _d.minValue = _minW; _changed = true; }}
        }}
      }}
      const _vs = _cfg.Physics && _cfg.Physics['Via Size'] && _cfg.Physics['Via Size'].viaSize;
      if (_vs && _vs.form) {{
        const _kV = String(_vs.unit || 'mm').toLowerCase() === 'mil' ? 39.3701 : 1.0;
        const _minHole = Math.round({min_hole_mm} * _kV * 1000) / 1000;
        const _minOd = Math.round({min_od_mm} * _kV * 1000) / 1000;
        if (Number(_vs.form.viaInnerdiameterMin) > _minHole) {{ _vs.form.viaInnerdiameterMin = _minHole; _changed = true; }}
        if (Number(_vs.form.viaOuterdiameterMin) > _minOd) {{ _vs.form.viaOuterdiameterMin = _minOd; _changed = true; }}
      }}
      if (_changed) {{
        rulesUpdated6L = Boolean(await eda.pcb_Drc.overwriteCurrentRuleConfiguration(_cfg).catch(() => false));
      }}
    }}
  }} catch (e) {{}}
}}
""".strip()


def build_layout_js(bp: Dict[str, Any], *, skip_import: bool = False, layers_override: Optional[int] = None) -> str:
    w_mil = round(float(bp["width_mm"]) * MM_TO_MIL, 1)
    h_mil = round(float(bp["height_mm"]) * MM_TO_MIL, 1)
    radius_mil = float(bp.get("corner_radius_mil", 118.0))
    layers = int(layers_override if layers_override is not None else bp.get("layers", 2))
    if layers not in (2, 4, 6):
        layers = 4 if layers > 2 else 2
    inner_power_net = str(bp.get("inner_power_net", "auto")).strip()
    layout_json = json.dumps(bp.get("components", {}), ensure_ascii=False)
    holes = bp.get(
        "mounting_holes",
        [
            {"ref": "MH1", "x": 140, "y": 140, "drill_mil": 98.4, "pad_mil": 110},
            {"ref": "MH2", "x": round(w_mil - 140, 1), "y": 140, "drill_mil": 98.4, "pad_mil": 110},
            {"ref": "MH3", "x": 140, "y": round(h_mil - 140, 1), "drill_mil": 98.4, "pad_mil": 110},
            {"ref": "MH4", "x": round(w_mil - 140, 1), "y": round(h_mil - 140, 1), "drill_mil": 98.4, "pad_mil": 110},
        ],
    )
    holes_json = json.dumps(holes, ensure_ascii=False)
    courtyards_json = json.dumps(bp.get("module_courtyards", []), ensure_ascii=False)
    rules_6l_js = _build_6l_drc_rules_js() if layers >= 6 else "const rulesUpdated6L = false;"
    return f"""
// Auto-generated by ESP32-Forge scripts/pcb_builder.py (layout)
const waitReadyBounded = (tid, ms = 1500) => Promise.race([
  eda.dmt_EditorControl.waitForDocumentReady(tid).catch(() => {{}}),
  new Promise(r => setTimeout(r, ms)),
]);
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const curDoc = eda.dmt_SelectControl && eda.dmt_SelectControl.getCurrentDocumentInfo
  ? await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null)
  : null;
if (!curDoc || curDoc.documentType !== 3) {{
  const tabPcb = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
  if (tabPcb) await waitReadyBounded(tabPcb, 1500);
  await new Promise(r => setTimeout(r, 350));
}}
if ({layers} >= 4 && eda.pcb_Layer && typeof eda.pcb_Layer.setTheNumberOfCopperLayers === 'function') {{
  await eda.pcb_Layer.setTheNumberOfCopperLayers({layers}).catch(() => {{}});
}}
{rules_6l_js}
if ({'false' if skip_import else 'true'}) {{
  // Guard against JLCEDA Pro `/` hierarchical page-name bug: any `/` or `\\` in a schematic page name
  // makes importChanges() assign `UNIQUE*` IDs on PCB that permanently trigger DRC `Netlist Error`!
  if (eda.dmt_Schematic && typeof eda.dmt_Schematic.getAllSchematicPagesInfo === 'function' && typeof eda.dmt_Schematic.modifySchematicPageName === 'function') {{
    const _schPgs = (await eda.dmt_Schematic.getAllSchematicPagesInfo().catch(() => []) || []).filter(Boolean);
    for (const _pg of _schPgs) {{
      const _nm = String(_pg.name || '');
      if (/[/\\\\]/.test(_nm) && _pg.uuid) {{
        const _cleanNm = _nm.replace(/[/\\\\]+/g, '_').replace(/^_+|_+$/g, '') || 'Sheet';
        await eda.dmt_Schematic.modifySchematicPageName(_pg.uuid, _cleanNm).catch(() => {{}});
      }}
    }}
  }}
  let importOk = false;
  for (let attempt = 0; attempt < 2 && !importOk; attempt++) {{
    try {{
      await eda.pcb_Document.importChanges(undefined, true);
      importOk = true;
    }} catch (e) {{
      if (attempt === 1) throw e;
      await new Promise(r => setTimeout(r, 1500));
    }}
  }}
  await new Promise(r => setTimeout(r, 1200));
}}

// Clear old outline, tracks, vias, pours, free silkscreen strings, and mounting holes (chunked for speed)
for (const api of [eda.pcb_PrimitivePolyline, eda.pcb_PrimitiveLine, eda.pcb_PrimitiveVia, eda.pcb_PrimitivePour, eda.pcb_PrimitiveString]) {{
  try {{
    const items = (await api.getAll().catch(() => []) || []).filter(Boolean);
    const ids = items.map(i => (i && i.getState_PrimitiveId ? i.getState_PrimitiveId() : null)).filter(Boolean);
    for (let k = 0; k < ids.length; k += 40) {{
      await api.delete(ids.slice(k, k + 40)).catch(() => {{}});
    }}
  }} catch (e) {{}}
}}
const holesSpec = {holes_json};
const holeRefs = new Set(holesSpec.map(h => String(h.ref)));
const compPadIds = new Set();
for (const c of ((await eda.pcb_PrimitiveComponent.getAll().catch(() => []) || []).filter(Boolean))) {{
  const cid = String(c.getState_PrimitiveId ? c.getState_PrimitiveId() : '');
  for (const r of ((c.getState_Pads ? (c.getState_Pads() || []) : []).filter(Boolean))) {{
    const sid = String(r && typeof r === 'object' && r.primitiveId !== undefined ? r.primitiveId : r);
    compPadIds.add(cid + sid);
    compPadIds.add(sid);
  }}
}}
const allPadsBefore = (await eda.pcb_PrimitivePad.getAll().catch(() => []) || []).filter(Boolean);
// NEVER delete component BGA balls named H1..H4! Only delete standalone mounting-hole pads NOT owned by any component!
const oldHoles = allPadsBefore.filter(p => {{
  const pid = String(p.getState_PrimitiveId ? p.getState_PrimitiveId() : '');
  if (!pid || compPadIds.has(pid)) return false;
  return p.getState_Layer() === 12 && holeRefs.has(String(p.getState_PadNumber ? p.getState_PadNumber() : ''));
}});
if (oldHoles.length) await eda.pcb_PrimitivePad.delete(oldHoles.map(p => p.getState_PrimitiveId()).filter(Boolean));

// 1. Draw rounded board outline on Layer 11 (BoardOutline)
const outlinePoly = eda.pcb_MathPolygon.createPolygon(['R', 0, {h_mil}, {w_mil}, {h_mil}, 0, {radius_mil}]);
await eda.pcb_PrimitivePolyline.create('', 11, outlinePoly, 10, false);

// 2. Place all components at exact target coordinates
const layout = {layout_json};
const comps = (await eda.pcb_PrimitiveComponent.getAll().catch(() => []) || []).filter(Boolean);
const placed = [];
for (const c of comps) {{
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  if (layout[des]) {{
    c.setState_X(layout[des].x);
    c.setState_Y(layout[des].y);
    c.setState_Rotation(layout[des].rot || 0);
    await c.done();
  }}
  placed.push({{ des, x: Math.round(c.getState_X() * 10) / 10, y: Math.round(c.getState_Y() * 10) / 10, rot: Math.round(c.getState_Rotation() || 0) }});
}}

// 3. Create NPTH mounting holes on Layer 12 (MultiLayer)
for (const h of holesSpec) {{
  const pd = h.pad_mil || 110;
  const dr = h.drill_mil || 98.4;
  await eda.pcb_PrimitivePad.create(12, String(h.ref), h.x, h.y, 0, ['ELLIPSE', pd, pd], '', ['ROUND', dr], 0, 0, 0, false);
}}

// 4. Draw Top Silkscreen (Layer 3) corner brackets for plug-in module physical courtyards (PCB-Q09)
const courtyards = {courtyards_json};
for (const m of courtyards) {{
  const L = 80;
  const corners = [
    [m.x1 + L, m.y1, 'L', m.x1, m.y1, 'L', m.x1, m.y1 + L],
    [m.x2 - L, m.y1, 'L', m.x2, m.y1, 'L', m.x2, m.y1 + L],
    [m.x1 + L, m.y2, 'L', m.x1, m.y2, 'L', m.x1, m.y2 - L],
    [m.x2 - L, m.y2, 'L', m.x2, m.y2, 'L', m.x2, m.y2 - L],
  ];
  for (const pts of corners) {{
    const poly = eda.pcb_MathPolygon.createPolygon(pts);
    await eda.pcb_PrimitivePolyline.create('', 3, poly, 6, false);
  }}
}}

await eda.pcb_Document.save();

// 5. Dump exact post-placement pads using getState_Pads() + pcb_PrimitivePad.getAll() (V4.1.126 verified real API)
const allPadsAfter = (await eda.pcb_PrimitivePad.getAll().catch(() => []) || []).filter(Boolean);
const padGeo = {{}};
for (const p of allPadsAfter) {{
  const pid = p && p.getState_PrimitiveId ? String(p.getState_PrimitiveId()) : '';
  if (!pid) continue;
  padGeo[pid] = {{
    x: Math.round(p.getState_X() * 10) / 10,
    y: Math.round(p.getState_Y() * 10) / 10,
    rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
    layer: p.getState_Layer(),
    size: p.getState_Pad(),
    net: String(p.getState_Net() || ''),
    num: String(p.getState_PadNumber()),
    used: false,
  }};
}}
const padsOut = [];
const compPadBoxes = {{}};
for (const c of comps) {{
  if (!c) continue;
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const cid = String(c.getState_PrimitiveId ? c.getState_PrimitiveId() : '');
  let plist = [];
  try {{ plist = (c.getState_Pads ? (c.getState_Pads() || []) : []).filter(Boolean); }} catch (e) {{ plist = []; }}
  let xMin = Infinity, yMin = Infinity, xMax = -Infinity, yMax = -Infinity;
  let pin1 = null;
  for (const ref of plist) {{
    const shortId = String(ref && typeof ref === 'object' && ref.primitiveId !== undefined ? ref.primitiveId : ref);
    const g = padGeo[cid + shortId] || padGeo[shortId];
    if (!g) continue;
    g.used = true;
    const pnum = String(ref && typeof ref === 'object' && ref.padNumber !== undefined ? ref.padNumber : g.num);
    let rawW = (Array.isArray(g.size) && g.size.length >= 3) ? (Number(g.size[1]) || 36) : 36;
    let rawH = (Array.isArray(g.size) && g.size.length >= 3) ? (Number(g.size[2]) || 36) : 36;
    const effRot = Math.round((g.rot !== undefined ? g.rot : (c.getState_Rotation ? c.getState_Rotation() : 0)) || 0);
    const isPoly = Array.isArray(g.size) && String(g.size[0]).toUpperCase() === 'POLYGON';
    if (!isPoly && (Math.abs(effRot) % 180 === 90)) {{ const tmp = rawW; rawW = rawH; rawH = tmp; }}
    const hw = rawW / 2;
    const hh = rawH / 2;
    xMin = Math.min(xMin, g.x - hw);
    yMin = Math.min(yMin, g.y - hh);
    xMax = Math.max(xMax, g.x + hw);
    yMax = Math.max(yMax, g.y + hh);
    if (!pin1 && (pnum === '1' || pnum === 'A1' || pnum === 'A1B12')) pin1 = [g.x, g.y];
    padsOut.push({{
      des,
      num: pnum,
      net: g.net,
      x: g.x,
      y: g.y,
      rot: effRot,
      layer: g.layer,
      size: g.size,
    }});
  }}
  let bodyBox = null;
  if (cid && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {{
    try {{
      const bb = await eda.pcb_Primitive.getPrimitivesBBox([cid]);
      if (bb && Number.isFinite(bb.minX) && Number.isFinite(bb.minY) && Number.isFinite(bb.maxX) && Number.isFinite(bb.maxY)) {{
        // Guard against stray far-away designator text inflating bbox (> 1800mil width/height)
        if ((bb.maxX - bb.minX) <= 1800 && (bb.maxY - bb.minY) <= 1800) {{
          bodyBox = [Math.round(bb.minX * 10) / 10, Math.round(bb.minY * 10) / 10, Math.round(bb.maxX * 10) / 10, Math.round(bb.maxY * 10) / 10];
        }}
      }}
    }} catch (e) {{}}
  }}
  if (Number.isFinite(xMin)) {{
    const pbb = [Math.round(xMin * 10) / 10, Math.round(yMin * 10) / 10, Math.round(xMax * 10) / 10, Math.round(yMax * 10) / 10];
    const ubb = bodyBox ? [
      Math.min(pbb[0], bodyBox[0]),
      Math.min(pbb[1], bodyBox[1]),
      Math.max(pbb[2], bodyBox[2]),
      Math.max(pbb[3], bodyBox[3]),
    ] : pbb;
    compPadBoxes[des] = {{
      pad_bbox_mil: pbb,
      body_bbox_mil: ubb,
      pin1_xy: pin1,
    }};
  }}
}}
for (const pc of placed) {{
  const info = compPadBoxes[pc.des];
  if (info) {{
    const bb = info.pad_bbox_mil;
    pc.pad_bbox_mil = bb;
    pc.body_bbox_mil = info.body_bbox_mil || bb;
    pc.pin1_xy = info.pin1_xy;
    pc.center_offset_mil = [Math.round(((bb[0] + bb[2]) / 2 - pc.x) * 10) / 10, Math.round(((bb[1] + bb[3]) / 2 - pc.y) * 10) / 10];
    pc.board_overflow = (bb[0] < 0 || bb[1] < 0 || bb[2] > {w_mil} || bb[3] > {h_mil});
  }}
}}
// Hard physical body-envelope collision check across ALL same-side components (uses real silkscreen/body_bbox_mil to catch C22 inside U5 or D1 inside J1!)
const bodyOverlaps = [];
for (let i = 0; i < placed.length; i++) {{
  const a = placed[i];
  const ab = a.body_bbox_mil || a.pad_bbox_mil;
  if (!ab) continue;
  for (let j = i + 1; j < placed.length; j++) {{
    const b = placed[j];
    const bb = b.body_bbox_mil || b.pad_bbox_mil;
    if (!bb) continue;
    // Detect AABB overlap (with 4mil minimum manufacturing clearance between component physical bodies)
    if (!(ab[2] + 4 <= bb[0] || bb[2] + 4 <= ab[0] || ab[3] + 4 <= bb[1] || bb[3] + 4 <= ab[1])) {{
      bodyOverlaps.push({{ a: a.des, b: b.des, a_bbox: ab, b_bbox: bb }});
    }}
  }}
}}
for (const g of Object.values(padGeo)) {{
  if (!g.used) {{
    padsOut.push({{ des: '', num: g.num, net: g.net, x: g.x, y: g.y, layer: g.layer, size: g.size }});
  }}
}}
// Also dump standalone NPTH / slot holes AND footprint-internal Multi-Layer NPTH/Slot cutouts (e.g. RJ45 MagJack J2 locator holes!)
if (eda.pcb_PrimitiveHole && typeof eda.pcb_PrimitiveHole.getAll === 'function') {{
  const allHoles = await eda.pcb_PrimitiveHole.getAll().catch(() => []);
  for (const h of (allHoles || [])) {{
    try {{
      const hx = Math.round(Number(h.getState_X ? h.getState_X() : 0) * 10) / 10;
      const hy = Math.round(Number(h.getState_Y ? h.getState_Y() : 0) * 10) / 10;
      const hd = Math.max(24, Number(h.getState_Diameter ? h.getState_Diameter() : 36) || 36);
      padsOut.push({{ des: '', num: 'NPTH', net: '', x: hx, y: hy, layer: 12, size: ['ELLIPSE', hd, hd] }});
    }} catch (e) {{}}
  }}
}}
if (eda.pcb_Primitive && typeof eda.pcb_Primitive.findPrimitives === 'function') {{
  try {{
    let cursor = undefined;
    for (let page = 0; page < 8; page++) {{
      const q = {{ layers: [12], types: ['Fill', 'Region'] }};
      if (cursor) q.cursor = cursor;
      const res = await eda.pcb_Primitive.findPrimitives(q).catch(() => null);
      const items = (res && Array.isArray(res.items)) ? res.items : (Array.isArray(res) ? res : []);
      for (const it of items) {{
        if (!it || it.net || !it.bbox) continue;
        const bw_i = Number(it.bbox.right) - Number(it.bbox.left);
        const bh_i = Number(it.bbox.top) - Number(it.bbox.bottom);
        if (bw_i >= 10 && bw_i <= 600 && bh_i >= 10 && bh_i <= 600) {{
          padsOut.push({{
            des: String(it.designator || ''),
            num: 'NPTH',
            net: '',
            x: Math.round(((Number(it.bbox.left) + Number(it.bbox.right)) / 2) * 10) / 10,
            y: Math.round(((Number(it.bbox.bottom) + Number(it.bbox.top)) / 2) * 10) / 10,
            layer: 12,
            size: ['RECT', Math.round(bw_i * 10) / 10, Math.round(bh_i * 10) / 10],
          }});
        }}
      }}
      if (!res || !res.hasMore || !res.nextCursor) break;
      cursor = res.nextCursor;
    }}
  }} catch (e) {{}}
}}
return {{
  board_w: {w_mil},
  board_h: {h_mil},
  layers: {layers},
  inner_power_net: {json.dumps(inner_power_net)},
  antenna_keepout_y: {json.dumps(bp.get("antenna_keepout_y", round(h_mil - 420.0, 1)))},
  assembly_mode: {json.dumps(bp.get("assembly_mode", "discrete_smt"))},
  mounting_holes: holesSpec.map(h => ({{ ref: h.ref, x: h.x, y: h.y, keepout_radius_mil: h.keepout_radius_mil || 118.0 }})),
  module_envelopes: {json.dumps(bp.get("module_envelopes", []), ensure_ascii=False)},
  component_count: placed.length,
  pad_count: padsOut.length,
  body_overlaps: bodyOverlaps,
  components: placed,
  pads: padsOut,
}};
""".strip()


def build_apply_route_js(plan: Dict[str, Any]) -> str:
    layers = int(plan.get("layers", 2))
    compact_plan = {
        "layers": layers,
        "vias": plan.get("vias", []),
        "tracks": plan.get("tracks", []),
        "gnd_pour_rect": plan.get("gnd_pour_rect"),
        "inner_planes": plan.get("inner_planes", []),
        "board_w": plan.get("board_w"),
        "board_h": plan.get("board_h"),
        "auto_silkscreen": plan.get("auto_silkscreen", True),
    }
    plan_json = json.dumps(compact_plan, ensure_ascii=False)
    has_microvia = any(float(v.get("hole", 12)) < 11.5 or float(v.get("diameter", 18)) < 15.5 for v in compact_plan.get("vias", []))
    rules_6l_js = _build_6l_drc_rules_js(allow_microvia=has_microvia) if layers >= 6 else "const rulesUpdated6L = false;"
    return f"""
// Auto-generated by ESP32-Forge scripts/pcb_builder.py (apply-route, {layers}L)
const plan = {plan_json};
const waitReadyBounded = (tid, ms = 1500) => Promise.race([
  eda.dmt_EditorControl.waitForDocumentReady(tid).catch(() => {{}}),
  new Promise(r => setTimeout(r, ms)),
]);
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const curDoc = eda.dmt_SelectControl && eda.dmt_SelectControl.getCurrentDocumentInfo
  ? await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null)
  : null;
if (!curDoc || curDoc.documentType !== 3) {{
  const tabPcb = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
  if (tabPcb) await waitReadyBounded(tabPcb, 1500);
}}
if (plan.layers >= 4 && eda.pcb_Layer && typeof eda.pcb_Layer.setTheNumberOfCopperLayers === 'function') {{
  await eda.pcb_Layer.setTheNumberOfCopperLayers(plan.layers).catch(() => {{}});
}}
{rules_6l_js}

for (const api of [eda.pcb_PrimitiveLine, eda.pcb_PrimitiveVia, eda.pcb_PrimitivePour]) {{
  const items = (await api.getAll().catch(() => []) || []).filter(Boolean);
  const ids = items.map(i => (i && i.getState_PrimitiveId ? i.getState_PrimitiveId() : null)).filter(Boolean);
  for (let k = 0; k < ids.length; k += 40) {{
    await api.delete(ids.slice(k, k + 40)).catch(() => {{}});
  }}
}}

let viaOk = 0, trackOk = 0;
const errs = [];
const BATCH = 8;
// Create vias FIRST in safe bounded parallel chunks (with per-item sequential fallback) so multi-layer tracks attach cleanly
for (let i = 0; i < plan.vias.length; i += BATCH) {{
  const chunk = plan.vias.slice(i, i + BATCH);
  const res = await Promise.all(chunk.map(v =>
    eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, v.hole || 12, v.diameter || 24, 0, null)
      .then(() => ({{ ok: true }}))
      .catch(e => ({{ ok: false, v, msg: e && e.message ? e.message : String(e) }}))
  ));
  for (const r of res) {{
    if (r.ok) {{
      viaOk++;
    }} else {{
      try {{
        await eda.pcb_PrimitiveVia.create(r.v.net, r.v.x, r.v.y, r.v.hole || 12, r.v.diameter || 24, 0, null);
        viaOk++;
      }} catch (e2) {{
        errs.push(`via ${{r.v.net}}: ${{e2 && e2.message ? e2.message : r.msg}}`);
      }}
    }}
  }}
}}
for (let i = 0; i < plan.tracks.length; i += BATCH) {{
  const chunk = plan.tracks.slice(i, i + BATCH);
  const res = await Promise.all(chunk.map(t =>
    eda.pcb_PrimitiveLine.create(t.net, t.layer, t.x1, t.y1, t.x2, t.y2, t.width || 8, false)
      .then(() => ({{ ok: true }}))
      .catch(e => ({{ ok: false, t, msg: e && e.message ? e.message : String(e) }}))
  ));
  for (const r of res) {{
    if (r.ok) {{
      trackOk++;
    }} else {{
      try {{
        await eda.pcb_PrimitiveLine.create(r.t.net, r.t.layer, r.t.x1, r.t.y1, r.t.x2, r.t.y2, r.t.width || 8, false);
        trackOk++;
      }} catch (e2) {{
        errs.push(`track ${{r.t.net}}: ${{e2 && e2.message ? e2.message : r.msg}}`);
      }}
    }}
  }}
}}

if (plan.gnd_pour_rect) {{
  const pourPoly = eda.pcb_MathPolygon.createPolygon(plan.gnd_pour_rect);
  await eda.pcb_PrimitivePour.create('GND', 1, pourPoly, 'solid');
  await eda.pcb_PrimitivePour.create('GND', 2, pourPoly, 'solid');
  // 4-Layer / 6-Layer inner reference planes (Inner1=Layer 15 solid GND, Inner2=Layer 16 PWR/GND; RF antenna keepout honored!)
  const innerList = (Array.isArray(plan.inner_planes) && plan.inner_planes.length)
    ? plan.inner_planes
    : (plan.layers >= 4 ? [{{ layer: 15, net: 'GND' }}, {{ layer: 16, net: 'GND' }}] : []);
  for (const ip of innerList) {{
    try {{
      const ipPoly = ip.rect ? eda.pcb_MathPolygon.createPolygon(ip.rect) : pourPoly;
      await eda.pcb_PrimitivePour.create(String(ip.net || 'GND'), Number(ip.layer), ipPoly, 'solid');
    }} catch (e) {{
      errs.push(`inner_plane L${{ip.layer}}(${{ip.net}}): ${{e.message || e}}`);
    }}
  }}
  await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
}}

// Auto-place component designator silkscreens cleanly outside pads/vias/board edges with upright 0/90-deg orientation (S001-S005)
let silkMoved = 0;
if (plan.auto_silkscreen !== false) {{
  try {{
    const allComps = await eda.pcb_PrimitiveComponent.getAll().catch(() => []);
    const allPadsNow = await eda.pcb_PrimitivePad.getAll().catch(() => []);
    const allViasNow = await eda.pcb_PrimitiveVia.getAll().catch(() => []);
    const allAttrs = await eda.pcb_PrimitiveAttribute.getAll().catch(() => []);
    const padBoxes = allPadsNow.map(p => {{
      const s = p.getState_Pad ? p.getState_Pad() : null;
      const hw = (Array.isArray(s) && s.length >= 3) ? (Number(s[1]) || 24) / 2 : 16;
      const hh = (Array.isArray(s) && s.length >= 3) ? (Number(s[2]) || 24) / 2 : 16;
      return [p.getState_X() - hw - 8, p.getState_Y() - hh - 8, p.getState_X() + hw + 8, p.getState_Y() + hh + 8];
    }});
    const viaPts = allViasNow.map(v => [v.getState_X(), v.getState_Y(), (v.getState_Diameter ? v.getState_Diameter() : 24) / 2 + 8]);
    const bw = Number(plan.board_w || (plan.gnd_pour_rect ? plan.gnd_pour_rect[3] + 40 : 3300));
    const bh = Number(plan.board_h || (plan.gnd_pour_rect ? plan.gnd_pour_rect[2] + 420 : 2360));
    const placedTextBoxes = [];
    const compBoxById = {{}};
    const padGeoById = {{}};
    for (const p of allPadsNow) {{
      padGeoById[String(p.getState_PrimitiveId())] = p;
    }}
    for (const c of allComps) {{
      const cid = String(c.getState_PrimitiveId ? c.getState_PrimitiveId() : '');
      const plist = c.getState_Pads ? (c.getState_Pads() || []) : [];
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const r of plist) {{
        const sid = String(r && r.primitiveId !== undefined ? r.primitiveId : r);
        const p = padGeoById[cid + sid] || padGeoById[sid];
        if (!p) continue;
        const s = p.getState_Pad ? p.getState_Pad() : null;
        const hw = (Array.isArray(s) && s.length >= 3) ? (Number(s[1]) || 24) / 2 : 16;
        const hh = (Array.isArray(s) && s.length >= 3) ? (Number(s[2]) || 24) / 2 : 16;
        x0 = Math.min(x0, p.getState_X() - hw);
        y0 = Math.min(y0, p.getState_Y() - hh);
        x1 = Math.max(x1, p.getState_X() + hw);
        y1 = Math.max(y1, p.getState_Y() + hh);
      }}
      if (Number.isFinite(x0)) {{
        let bx0 = x0, by0 = y0, bx1 = x1, by1 = y1;
        if (cid && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {{
          try {{
            const bb = await eda.pcb_Primitive.getPrimitivesBBox([cid]);
            if (bb && Number.isFinite(bb.minX) && Number.isFinite(bb.maxX) && (bb.maxX - bb.minX) <= 1800 && (bb.maxY - bb.minY) <= 1800) {{
              bx0 = Math.min(bx0, bb.minX);
              by0 = Math.min(by0, bb.minY);
              bx1 = Math.max(bx1, bb.maxX);
              by1 = Math.max(by1, bb.maxY);
            }}
          }} catch (e) {{}}
        }}
        // Add 8mil silkscreen courtyard buffer around full mechanical+silkscreen footprint bbox
        compBoxById[cid] = [bx0 - 8, by0 - 8, bx1 + 8, by1 + 8];
      }}
    }}
    const overlapBox = (a, b) => !(a[2] <= b[0] || b[2] <= a[0] || a[3] <= b[1] || b[3] <= a[1]);
    const allCompBoxEntries = Object.entries(compBoxById).map(([id, b]) => [id, [b[0] - 4, b[1] - 4, b[2] + 4, b[3] + 4]]);
    const textClear = (cx, cy, tw, th, selfPid) => {{
      const tb = [cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2];
      if (tb[0] < 24 || tb[1] < 24 || tb[2] > bw - 24 || tb[3] > bh - 24) return false;
      for (const pb of padBoxes) if (overlapBox(tb, pb)) return false;
      for (const [cid, obox] of allCompBoxEntries) {{
        if (overlapBox(tb, obox)) return false;
      }}
      for (const vp of viaPts) {{
        if (cx + tw / 2 > vp[0] - vp[2] && cx - tw / 2 < vp[0] + vp[2] && cy + th / 2 > vp[1] - vp[2] && cy - th / 2 < vp[1] + vp[2]) return false;
      }}
      for (const ob of placedTextBoxes) if (overlapBox(tb, ob)) return false;
      return true;
    }};
    for (const a of allAttrs) {{
      const k = String(a.getState_Key ? a.getState_Key() : '');
      if (k !== 'Designator') continue;
      const pid = String(a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : '');
      const cb = compBoxById[pid];
      if (!cb) continue;
      const val = String(a.getState_Value ? a.getState_Value() : 'U1');
      // Tiered font size: connectors 36mil, ICs/inductors/crystals 30mil, dense passives 24mil (always upright 0/90 + Center-Center AlignMode=4!)
      const isConn = /^(USB|J|P|CON|ANT|BT|SW|H)/i.test(val);
      const isIC = /^(U|IC|L|Y|X|Q|D)/i.test(val);
      const fs = isConn ? 36 : (isIC ? 30 : 24);
      const lw = isConn ? 5.5 : (isIC ? 5.0 : 4.5);
      const midX = (cb[0] + cb[2]) / 2;
      const midY = (cb[1] + cb[3]) / 2;
      let placed = false;
      for (const rot of [0, 90]) {{
        const w0 = Math.max(36, val.length * fs * 0.92 + 10);
        const h0 = fs * 1.22 + 8;
        const tw = rot === 90 ? h0 : w0;
        const th = rot === 90 ? w0 : h0;
        const cands = [];
        for (const gap of [10, 22, 36, 52, 74, 100]) {{
          for (const d of [0, -28, 28]) {{
            cands.push([midX + d, cb[3] + th / 2 + gap]);
            cands.push([midX + d, cb[1] - th / 2 - gap]);
            cands.push([cb[0] - tw / 2 - gap, midY + d]);
            cands.push([cb[2] + tw / 2 + gap, midY + d]);
          }}
        }}
        for (const [tx, ty] of cands) {{
          if (textClear(tx, ty, tw, th, pid)) {{
            if (a.setState_X) a.setState_X(Math.round(tx));
            if (a.setState_Y) a.setState_Y(Math.round(ty));
            if (a.setState_Rotation) a.setState_Rotation(rot);
            if (a.setState_FontSize) a.setState_FontSize(fs);
            if (a.setState_LineWidth) a.setState_LineWidth(lw);
            if (a.setState_AlignMode) a.setState_AlignMode(4);
            if (a.done) await a.done();
            placedTextBoxes.push([tx - tw / 2 - 4, ty - th / 2 - 4, tx + tw / 2 + 4, ty + th / 2 + 4]);
            silkMoved++;
            placed = true;
            break;
          }}
        }}
        if (placed) break;
      }}
    }}
  }} catch (e) {{}}
}}

await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcDetails = await eda.pcb_Drc.check(true, false, true);
return {{ viaOk, trackOk, silkMoved, errs: errs.slice(0, 20), drcPassed, drcCount: (drcDetails || []).length }};
""".strip()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Zero-JS Fast PCB Builder for JLCEDA Pro")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_lay = sub.add_parser("layout", help="Import schematic changes, draw outline/holes/courtyards, place parts & dump pads")
    p_lay.add_argument("--blueprint", required=True, help="Path to pcb_blueprint.json")
    p_lay.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_lay.add_argument("--pads-out", help="Path to save live dumped pads JSON for pcb_router.py")
    p_lay.add_argument("--skip-import", action="store_true", help="Skip importChanges() if already synced")
    p_lay.add_argument("--layers", type=int, choices=[2, 4, 6], default=None, help="Override copper layer count (2, 4, or 6; auto-reads blueprint `layers`)")
    p_lay.add_argument("--allow-overlap", action="store_true", help="Do not fail exit code if body_overlaps are detected")
    p_lay.add_argument("--timeout", type=int, default=180000, help="CLI invoke timeout in ms (default: 180000)")
    p_lay.add_argument("--dry-run", help="Write generated JS to this path without invoking EDA")

    p_rt = sub.add_parser("apply-route", help="Apply route_plan.json (vias + 45-deg tracks + GND pours), run 2D bitmap auto-silkscreen & native DRC")
    p_rt.add_argument("--plan", required=True, help="Path to route_plan.json from scripts/pcb_router.py")
    p_rt.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_rt.add_argument("--skip-bitmap-silkscreen", action="store_true", help="Skip post-route 2D bitmap auto-silkscreen pass")
    p_rt.add_argument("--timeout", type=int, default=180000, help="CLI invoke timeout in ms (default: 180000)")
    p_rt.add_argument("--dry-run", help="Write generated JS to this path without invoking EDA")

    args = parser.parse_args(argv)

    if args.cmd == "layout":
        bp = json.loads(Path(args.blueprint).read_text(encoding="utf-8"))
        pre_errs = validate_pcb_blueprint(bp)
        if pre_errs:
            print(json.dumps({"ok": False, "stage": "pre_flight", "errors": pre_errs}, ensure_ascii=False, indent=2))
            return 1
        js = build_layout_js(bp, skip_import=args.skip_import, layers_override=args.layers)
        if args.dry_run:
            Path(args.dry_run).write_text(js + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "dry_run": args.dry_run, "component_count": len(bp.get("components", {}))}, ensure_ascii=False, indent=2))
            return 0
        if not args.session:
            print(json.dumps({"ok": False, "error": "--session is required unless --dry-run is set"}))
            return 2
        res = invoke_js_body(args.session, js, timeout_ms=args.timeout)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            if args.pads_out:
                out_p = Path(args.pads_out)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            overlaps = val.get("body_overlaps") or []
            ok_layout = (len(overlaps) == 0) or args.allow_overlap
            out_payload: Dict[str, Any] = {
                "ok": ok_layout,
                "component_count": val.get("component_count", 0),
                "pad_count": val.get("pad_count", 0),
                "body_overlaps": overlaps,
                "pads_out": args.pads_out,
                "pre_route_visual_gate": True,
                "auto_place_fix": (
                    f"python scripts/pcb_placer.py auto --blueprint {args.blueprint} "
                    f"--pads {args.pads_out or 'hardware/pcb_pads.json'} --out {args.blueprint}"
                ),
                "next_visual_check": f"python scripts/eda_bridge.py audit-live --session {args.session} --kind pcb --stage layout --out-dir hardware/reports",
            }
            if overlaps:
                out_payload["fix_hint"] = (
                    "Component body/pad envelopes overlap! Run `auto_place_fix` above (pcb_placer.py auto) "
                    "to separate all colliding parts automatically in 0.1s, then re-run `pcb_builder.py layout --skip-import`!"
                )
            print(json.dumps(out_payload, ensure_ascii=False, indent=2))
            return 0 if ok_layout else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1

    if args.cmd == "apply-route":
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        js = build_apply_route_js(plan)
        if args.dry_run:
            Path(args.dry_run).write_text(js + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "dry_run": args.dry_run, "via_count": len(plan.get("vias", [])), "track_count": len(plan.get("tracks", []))}, ensure_ascii=False, indent=2))
            return 0
        if not args.session:
            print(json.dumps({"ok": False, "error": "--session is required unless --dry-run is set"}))
            return 2
        res = invoke_js_body(args.session, js, timeout_ms=args.timeout)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            silk_report = None
            if not args.skip_bitmap_silkscreen:
                try:
                    from pcb_silkscreen import fix_live_silkscreen  # noqa: E402

                    bp_board_title = None
                    bp_silk_labels = None
                    sib_bp = Path(args.plan).resolve().parent / "pcb_blueprint.json"
                    if sib_bp.exists():
                        try:
                            bp_meta = json.loads(sib_bp.read_text(encoding="utf-8"))
                            bp_board_title = bp_meta.get("board_title") or None
                            bp_silk_labels = bp_meta.get("silkscreen_labels") or None
                        except Exception:
                            pass
                    silk_report = fix_live_silkscreen(
                        args.session,
                        timeout_ms=min(args.timeout, 90000),
                        board_title=bp_board_title,
                        silkscreen_labels=bp_silk_labels,
                    )
                except Exception as exc:
                    silk_report = {"ok": False, "error": str(exc)}
            payload = {
                "ok": True,
                "post_route_visual_gate": True,
                "next_visual_check": f"python scripts/eda_bridge.py audit-live --session {args.session} --kind pcb --stage routed --out-dir hardware/reports",
                **val,
            }
            if silk_report is not None:
                payload["bitmap_silkscreen"] = silk_report
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0 if val.get("drcPassed") and not val.get("errs") else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
