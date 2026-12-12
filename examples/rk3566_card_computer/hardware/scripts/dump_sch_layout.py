#!/usr/bin/env python3
"""Dump exact component, pin bbox, rectangle, and text coordinates across all 4 schematic pages."""
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const pages = [];
for (const s of (schs || [])) {
  for (const p of (s.page || [])) pages.push({ name: p.name, uuid: p.uuid });
}
const out = [];
for (const pg of pages) {
  const tab = await eda.dmt_EditorControl.openDocument(pg.uuid);
  await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
  const comps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(()=>[]);
  const rects = await eda.sch_PrimitiveRectangle.getAll().catch(()=>[]);
  const texts = await eda.sch_PrimitiveText.getAll().catch(()=>[]);
  const cList = [];
  for (const c of comps) {
    const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
    if (ct === 'sheet' || ct === 'netflag' || ct === 'netport') continue;
    const cid = String(c.getState_PrimitiveId());
    const des = String(c.getState_Designator ? c.getState_Designator() : '');
    const cx = Number(c.getState_X()), cy = Number(c.getState_Y());
    const rot = Number(c.getState_Rotation ? c.getState_Rotation() : 0);
    const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid).catch(()=>[]);
    let xmin = cx, xmax = cx, ymin = cy, ymax = cy;
    for (const p of (Array.isArray(pins) ? pins : [])) {
      const px = Number(p.getState_X()), py = Number(p.getState_Y());
      if (px < xmin) xmin = px; if (px > xmax) xmax = px;
      if (py < ymin) ymin = py; if (py > ymax) ymax = py;
    }
    cList.push({
      des, sub: String(c.getState_SubPartName ? c.getState_SubPartName() : ''),
      x: Math.round(cx), y: Math.round(cy), rot: Math.round(rot),
      bbox: [Math.round(xmin), Math.round(ymin), Math.round(xmax), Math.round(ymax)],
      nPins: Array.isArray(pins) ? pins.length : 0,
    });
  }
  const rList = rects.map(r => ({
    id: r.getState_PrimitiveId(),
    x: Math.round(Number(r.getState_TopLeftX())), y: Math.round(Number(r.getState_TopLeftY())),
    w: Math.round(Number(r.getState_Width())), h: Math.round(Number(r.getState_Height())),
  }));
  const tList = texts.map(t => ({
    id: t.getState_PrimitiveId(),
    x: Math.round(Number(t.getState_X())), y: Math.round(Number(t.getState_Y())),
    txt: String(t.getState_Content ? t.getState_Content() : '').slice(0, 60),
  }));
  out.push({ page: pg.name, uuid: pg.uuid, comps: cList, rects: rList, texts: tList });
}
return out;
"""
res = invoke_js_body(r6.SESSION, js, timeout_ms=120000)["parsed"]["value"]
out_path = r6.REP_DIR / "sch_layout_dump.json"
out_path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
for pg in res:
    print(f"\n=== {pg['page']} ({pg['uuid']}) | {len(pg['comps'])} comps, {len(pg['rects'])} rects, {len(pg['texts'])} texts ===")
    for c in sorted(pg["comps"], key=lambda k: (-k["nPins"], k["des"]))[:16]:
        print(f"  {c['des']:10s} {c['sub']:8s} ({c['x']:5d},{c['y']:5d}) rot={c['rot']:3d} pins={c['nPins']:3d} bbox={c['bbox']}")
    for r in pg["rects"]:
        print(f"  RECT x={r['x']} yTop={r['y']} w={r['w']} h={r['h']} -> X=[{r['x']}..{r['x']+r['w']}] Y=[{r['y']-r['h']}..{r['y']}]")
    for t in pg["texts"]:
        print(f"  TEXT ({t['x']},{t['y']}): {t['txt']}")
