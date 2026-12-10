#!/usr/bin/env python3
"""Cross-platform JLCEDA Pro / EasyEDA Pro CLI Bridge & .eprj3 Inspector.

Strictly real-execution only:
- Dynamically detects `lceda-pro` (mainland JLCEDA Pro) or `easyeda-pro` (overseas)
  across PATH, common install paths, Windows drive roots, and Windows registry
- Runs real CLI commands (`doctor`, `session list`, `open`, `invoke`, `doc`, `format validate`)
- Inspects `.eprj3` directory-based project files offline without fabricating CLI results
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import re
import shutil
import string
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

_CACHED_CLI_EXE: Optional[str] = None


BUILTIN_ENV_INFO_JS = """
const isOnline = await eda.sys_Environment.isOnlineMode();
const isHalfOffline = await eda.sys_Environment.isHalfOfflineMode();
const isOffline = await eda.sys_Environment.isOfflineMode();
const version = await eda.sys_Environment.getEditorCurrentVersion();
let project = null;
let boards = [];
try { project = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) {}
try { boards = (await eda.dmt_Board.getAllBoardsInfo()) || []; } catch (e) {}
const mode = isHalfOffline ? 'half_offline' : (isOffline ? 'offline' : (isOnline ? 'online' : 'unknown'));
return {
  mode,
  isOnline,
  isHalfOffline,
  isOffline,
  version,
  eprj3_local_supported: !isOnline,
  lcsc_online_search_supported: !isOffline,
  project_uuid: project ? project.uuid : null,
  project_name: project ? (project.friendlyName || project.name) : null,
  board_count: boards.length,
  boards: boards.map(b => ({ name: b.name, schematic: b.schematic?.uuid, pcb: b.pcb?.uuid })),
  recommended_workflow: mode === 'half_offline'
    ? 'Half-offline mode (ideal): local .eprj3 folder + online LCSC search; reuse existing Board1 if board_count > 0.'
    : (mode === 'online'
      ? 'Full-online cloud mode: createProject ignores EPRJ3 param; reuse existing Board1 if board_count > 0 and export .eprj3 backup before final delivery.'
      : 'Full-offline mode: local .eprj3 only; switch to half-offline or online mode for live LCSC catalog search.')
};
""".strip()

BUILTIN_SNAPSHOT_SCH_JS = """
const rawComps = await eda.sch_PrimitiveComponent.getAll(undefined, true).catch(() => []);
const components = [];
const net_flags = [];
let sheet_count = 0;
let detected_sheet_size = 'A4';
for (const c of rawComps) {
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '');
  const ctLow = ct.toLowerCase();
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const cname = String(c.getState_Name ? c.getState_Name() : '');
  if (ctLow === 'sheet' || ctLow.includes('sheet') || des.startsWith('Drawing-')) {
    sheet_count++;
    if ((des + ' ' + cname).toUpperCase().includes('A3')) detected_sheet_size = 'A3';
    continue;
  }
  if (ctLow === 'netflag' || ctLow === 'netport') {
    const netVal = String((c.getState_Net ? c.getState_Net() : '') || cname || '');
    net_flags.push({
      identification: ct || 'NetFlag',
      net: netVal,
      x: c.getState_X ? c.getState_X() : 0,
      y: c.getState_Y ? c.getState_Y() : 0,
      rot: (c.getState_Rotation ? c.getState_Rotation() : 0) || 0,
    });
    continue;
  }
  const pid = c.getState_PrimitiveId ? c.getState_PrimitiveId() : null;
  const rawPins = pid ? (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(pid).catch(() => [])) : [];
  const pins = (rawPins || []).map(p => ({
    num: String(p.getState_PinNumber ? p.getState_PinNumber() : ''),
    name: String(p.getState_PinName ? p.getState_PinName() : ''),
    x: p.getState_X ? p.getState_X() : 0,
    y: p.getState_Y ? p.getState_Y() : 0,
  }));
  const cx = c.getState_X ? c.getState_X() : 0;
  const cy = c.getState_Y ? c.getState_Y() : 0;
  const xs = pins.length ? pins.map(p => p.x) : [cx];
  const ys = pins.length ? pins.map(p => p.y) : [cy];
  components.push({
    designator: des,
    x: cx,
    y: cy,
    bbox: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)],
    pins,
  });
}
const wires = (await eda.sch_PrimitiveWire.getAll().catch(() => [])).map(w => ({
  id: w.getState_PrimitiveId ? w.getState_PrimitiveId() : '',
  net: (w.getState_Net ? w.getState_Net() : '') || '',
  line: w.getState_Line ? w.getState_Line() : [],
}));
const rectangles = (await eda.sch_PrimitiveRectangle.getAll().catch(() => [])).map(r => ({
  x: r.getState_TopLeftX ? r.getState_TopLeftX() : 0,
  y: r.getState_TopLeftY ? r.getState_TopLeftY() : 0,
  width: r.getState_Width ? r.getState_Width() : 0,
  height: r.getState_Height ? r.getState_Height() : 0,
  lineType: r.getState_LineType ? r.getState_LineType() : 0,
}));
const texts = (await eda.sch_PrimitiveText.getAll().catch(() => [])).map(t => ({
  x: t.getState_X ? t.getState_X() : 0,
  y: t.getState_Y ? t.getState_Y() : 0,
  content: t.getState_Content ? t.getState_Content() : '',
}));
const rawAttrs = await eda.sch_PrimitiveAttribute.getAll().catch(() => []);
const net_labels = [];
for (const a of (rawAttrs || [])) {
  const pt = String(a.getState_PrimitiveType ? a.getState_PrimitiveType() : '').toLowerCase();
  const key = String(a.getState_Key ? a.getState_Key() : '');
  const val = String(a.getState_Value ? a.getState_Value() : '');
  const parentId = a.getState_ParentPrimitiveId ? a.getState_ParentPrimitiveId() : null;
  if ((pt.includes('netlabel') || (!parentId && (key === 'Net' || key === 'Name' || key === ''))) && val) {
    net_labels.push({
      net: val,
      x: a.getState_X ? a.getState_X() : 0,
      y: a.getState_Y ? a.getState_Y() : 0,
    });
  }
}
let projInfo = null;
let pageInfo = null;
try { projInfo = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) {}
try { pageInfo = await eda.dmt_Schematic.getCurrentSchematicPageInfo(); } catch (e) {}
const tbMap = (pageInfo && pageInfo.titleBlock) || {};
const tbGet = (k) => {
  const item = tbMap[k];
  if (item === undefined || item === null) return '';
  return typeof item === 'object' ? String(item.value || '') : String(item);
};
const sizeFromTb = tbGet('Size').toUpperCase();
if (sizeFromTb.includes('A3')) detected_sheet_size = 'A3';
const isA3 = detected_sheet_size === 'A3';
const sheet_bbox = isA3 ? [25, 25, 1630, 1145] : [25, 25, 1145, 800];
const title_block_bbox = isA3 ? [1155, 25, 1630, 175] : [670, 25, 1145, 175];
const title_block = {
  project_name: tbGet('Title') || (projInfo ? (projInfo.friendlyName || projInfo.name || '') : ''),
  version: tbGet('Version') || 'V1.0',
  page_size: detected_sheet_size,
  drawn_by: tbGet('Drawed') || tbGet('DrawnBy') || 'ESP32-Forge',
};
return {
  wire_format: 'segments',
  sheet_count,
  sheet_size: detected_sheet_size,
  sheet_bbox,
  title_block_bbox,
  title_block,
  components,
  net_flags,
  wires,
  rectangles,
  texts,
  net_labels,
};
""".strip()

BUILTIN_SNAPSHOT_PCB_JS = """
const rawComps = await eda.pcb_PrimitiveComponent.getAll().catch(() => []);
const rawPads = await eda.pcb_PrimitivePad.getAll().catch(() => []);
const padGeo = {};
for (const p of rawPads) {
  padGeo[String(p.getState_PrimitiveId())] = {
    x: Math.round(p.getState_X() * 10) / 10,
    y: Math.round(p.getState_Y() * 10) / 10,
    layer: p.getState_Layer(),
    size: p.getState_Pad(),
    net: String(p.getState_Net() || ''),
    num: String(p.getState_PadNumber()),
    used: false,
  };
}
const components = [];
const pads = [];
for (const c of rawComps) {
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const cid = String(c.getState_PrimitiveId ? c.getState_PrimitiveId() : '');
  components.push({
    des,
    x: c.getState_X(),
    y: c.getState_Y(),
    rot: c.getState_Rotation() || 0,
    layer: c.getState_Layer(),
  });
  let plist = [];
  try { plist = c.getState_Pads ? (c.getState_Pads() || []) : []; } catch (e) { plist = []; }
  for (const ref of plist) {
    const shortId = String(ref && ref.primitiveId !== undefined ? ref.primitiveId : ref);
    const g = padGeo[cid + shortId] || padGeo[shortId];
    if (!g) continue;
    g.used = true;
    pads.push({
      des,
      num: String(ref && ref.padNumber !== undefined ? ref.padNumber : g.num),
      net: g.net,
      x: g.x,
      y: g.y,
      layer: g.layer,
      size: g.size,
    });
  }
}
for (const g of Object.values(padGeo)) {
  if (!g.used) {
    pads.push({ des: '', num: g.num, net: g.net, x: g.x, y: g.y, layer: g.layer, size: g.size });
  }
}
const tracks = (await eda.pcb_PrimitiveLine.getAll().catch(() => [])).map(t => ({
  net: t.getState_Net() || '',
  layer: t.getState_Layer(),
  x1: t.getState_StartX(),
  y1: t.getState_StartY(),
  x2: t.getState_EndX(),
  y2: t.getState_EndY(),
  width: t.getState_LineWidth(),
}));
const vias = (await eda.pcb_PrimitiveVia.getAll().catch(() => [])).map(v => ({
  net: v.getState_Net() || '',
  x: v.getState_X(),
  y: v.getState_Y(),
  hole: v.getState_HoleDiameter(),
  diameter: v.getState_Diameter(),
}));
return { components, pads, tracks, vias };
""".strip()

BUILTIN_AUDIT_SCH_JS = """
await eda.sch_Netlist.getNetlist().catch(() => {});
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercDetails = await eda.sch_Drc.check(true, false, true);
const overlaps = await eda.sch_Document.checkComponentOverlaps();
const img = await eda.sch_ManufactureData.getPngFile('schematic_preview.png');
const buf = new Uint8Array(await img.arrayBuffer());
let bin = '';
for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
return { kind: 'sch', ercPassed, ercCount: (ercDetails || []).length, ercDetails: (ercDetails || []).slice(0, 20), overlaps: overlaps || [], pngBase64: btoa(bin) };
""".strip()

BUILTIN_AUDIT_PCB_JS = """
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
let tabId;
if (pcbs && pcbs.length) {
  tabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid).catch(() => undefined);
  if (tabId) await eda.dmt_EditorControl.waitForDocumentReady(tabId).catch(() => {});
}
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcDetails = await eda.pcb_Drc.check(true, false, true);
await eda.dmt_EditorControl.zoomToAllPrimitives(tabId).catch(() => {});
await new Promise(r => setTimeout(r, 300));
const toB64 = async (img) => {
  if (!img) return '';
  const buf = new Uint8Array(await img.arrayBuffer());
  let bin = '';
  for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return btoa(bin);
};
const pngBase64 = await toB64(await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId).catch(() => null));
let png2dBase64 = '';
try {
  const tab2d = await eda.dmt_EditorControl.openPcb2DPreview(tabId);
  if (tab2d) {
    await eda.dmt_EditorControl.waitForDocumentReady(tab2d).catch(() => {});
    await eda.dmt_EditorControl.zoomToAllPrimitives(tab2d).catch(() => {});
    await new Promise(r => setTimeout(r, 500));
    png2dBase64 = await toB64(await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab2d).catch(() => null));
    await eda.dmt_EditorControl.closeDocument(tab2d).catch(() => {});
    if (tabId) await eda.dmt_EditorControl.activateDocument(tabId).catch(() => {});
  }
} catch (e) {}
// Live SI/PI guardrail telemetry (PCB-Q11..Q13): GND-plane carving, crystal length/vias, diff-pair skew
const siPiAudit = { gndPlaneViolations: [], xtalMetrics: {}, diffPairSkew: {}, powerPlanes: [] };
try {
  const allL = await eda.pcb_PrimitiveLine.getAll().catch(() => []);
  const allV = await eda.pcb_PrimitiveVia.getAll().catch(() => []);
  const allPours = await eda.pcb_PrimitivePour.getAll().catch(() => []);
  const gndInnerLayers = new Set();
  for (const pr of allPours) {
    const pnet = String(pr.getState_Net ? pr.getState_Net() : '').toUpperCase();
    const play = pr.getState_Layer ? pr.getState_Layer() : 0;
    siPiAudit.powerPlanes.push({ net: pnet, layer: play });
    if (pnet === 'GND' && play >= 15 && play <= 18) gndInnerLayers.add(play);
  }
  const carved = {};
  const netLen = {};
  const netVias = {};
  for (const l of allL) {
    const ln = String(l.getState_Net ? l.getState_Net() : '');
    const ly = l.getState_Layer ? l.getState_Layer() : 1;
    const mm = Math.hypot(l.getState_EndX() - l.getState_StartX(), l.getState_EndY() - l.getState_StartY()) * 0.0254;
    if (ln) netLen[ln] = (netLen[ln] || 0) + mm;
    if (gndInnerLayers.has(ly) && ln && !['GND', 'PGND', 'AGND'].includes(ln.toUpperCase())) {
      carved[ly] = carved[ly] || new Set();
      carved[ly].add(ln);
    }
  }
  for (const v of allV) {
    const vn = String(v.getState_Net ? v.getState_Net() : '');
    if (vn) netVias[vn] = (netVias[vn] || 0) + 1;
  }
  for (const [ly, nset] of Object.entries(carved)) {
    siPiAudit.gndPlaneViolations.push({ layer: Number(ly), count: nset.size, nets: [...nset].slice(0, 12) });
  }
  for (const [n, mm] of Object.entries(netLen)) {
    const up = n.toUpperCase();
    if (up.includes('XTAL') || up.includes('OSC_IN') || up.includes('OSC_OUT')) {
      siPiAudit.xtalMetrics[n] = { len_mm: Math.round(mm * 100) / 100, vias: netVias[n] || 0 };
    }
    if (up.endsWith('_P') && netLen[n.slice(0, -2) + '_N'] !== undefined) {
      const m = n.slice(0, -2) + '_N';
      siPiAudit.diffPairSkew[n + '/' + m] = Math.round(Math.abs(mm - netLen[m]) * 100) / 100;
    } else if (up.endsWith('_DP') && netLen[n.slice(0, -3) + '_DM'] !== undefined) {
      const m = n.slice(0, -3) + '_DM';
      siPiAudit.diffPairSkew[n + '/' + m] = Math.round(Math.abs(mm - netLen[m]) * 100) / 100;
    }
  }
} catch (e) {}
const compactDrc = (raw) => {
  if (!Array.isArray(raw)) return [];
  const out = [];
  for (const grp of raw.slice(0, 10)) {
    const subList = Array.isArray(grp && grp.list) ? grp.list : [];
    const samples = [];
    let totalItems = 0;
    for (const sub of subList) {
      const items = Array.isArray(sub && sub.list) ? sub.list : [sub];
      totalItems += items.length;
      for (const it of items) {
        if (samples.length < 8) {
          samples.push({
            net: (sub && sub.name) || (it && it.net) || '',
            type: (it && it.errorType) || (grp && grp.name) || '',
            obj1: (it && it.obj1 && (it.obj1.suffix || it.obj1.typeName)) || '',
            obj2: (it && it.obj2 && (it.obj2.suffix || it.obj2.typeName)) || '',
          });
        }
      }
    }
    out.push({ name: (grp && grp.name) || 'DRC', count: totalItems || subList.length, samples });
  }
  return out;
};
const drcSummary = compactDrc(drcDetails);
const totalDrcItems = drcSummary.reduce((acc, g) => acc + (g.count || 0), 0);
return { kind: 'pcb', drcPassed, drcCount: totalDrcItems || (drcDetails || []).length, drcDetails: drcSummary, siPiAudit, pngBase64, png2dBase64 };
""".strip()


def build_search_parts_js(queries: List[str], *, limit: int = 5, basic_only: bool = False) -> str:
    """Build zero-JS official JLCEDA System Library (uid='lcsc') batchSearchDevices query."""
    norm_queries = []
    for raw in queries[:100]:
        wd = str(raw).strip()
        if not wd:
            continue
        if basic_only and ("basic" not in wd.lower() and "基础" not in wd):
            wd = f"{wd} basic"
        norm_queries.append({"wd": wd, "limit": max(1, min(20, int(limit)))})
    q_json = json.dumps(norm_queries, ensure_ascii=False)
    return f"""
// Official JLCEDA Pro System Library batch search (uid='lcsc' ONLY; rejects user/community pseudo-IDs)
const sysLibUuid = await eda.lib_LibrariesList.getSystemLibraryUuid();
const groups = await eda.lib_Device.batchSearchDevices({{
  uid: 'lcsc',
  queries: {q_json},
}});
const extractLcsc = (dev) => {{
  const attrs = Object.assign({{}}, (dev && dev.otherProperty) || {{}}, (dev && dev.attributes) || {{}});
  const raw = String(
    attrs['Supplier Part'] || attrs['LCSC Part'] || dev.supplierId || dev.supplierPart || ''
  ).trim().toUpperCase();
  if (/^C\\d+$/.test(raw)) return raw;
  const m = String(dev.displayTitle || dev.name || '').toUpperCase().match(/\\b(C\\d{{4,9}})\\b/);
  return m ? m[1] : '';
}};
const results = (groups || []).map(g => {{
  const wdUpper = String(g.wd || '').trim().toUpperCase();
  const isExactC = /^C\\d{{4,10}}$/.test(wdUpper);
  const cands = (g.devices || [])
    .filter(d => d && d.symbol && d.footprint)
    .map(d => {{
      const lcsc = extractLcsc(d);
      const isPseudo = /^C99\\d{{6,}}$/.test(lcsc);
      const attrs = Object.assign({{}}, d.otherProperty || {{}}, d.attributes || {{}});
      const partClass = String(attrs['JLCPCB Part Class'] || '');
      const fp = String(attrs['Supplier Footprint'] || (d.footprint ? (d.footprint.displayTitle || d.footprint.name || '') : '')).trim();
      return {{
        lcsc,
        title: d.displayTitle || d.name || '',
        footprint: fp || null,
        smt_basic: /basic|基础/i.test(partClass + ' ' + (d.displayTitle || '')),
        part_class: partClass || undefined,
        is_pseudo: isPseudo,
      }};
    }})
    .filter(c => !c.is_pseudo && c.footprint && c.footprint !== '-')
    .sort((a, b) => {{
      if (isExactC) {{
        const am = a.lcsc === wdUpper ? 1 : 0;
        const bm = b.lcsc === wdUpper ? 1 : 0;
        if (am !== bm) return bm - am;
      }}
      return (b.smt_basic ? 1 : 0) - (a.smt_basic ? 1 : 0);
    }})
    .map(({{ is_pseudo, ...rest }}) => rest);
  return {{ wd: g.wd, total: g.total || 0, candidates: cands }};
}});
return {{ source: 'lcsc_official_system_library', sysLibUuid, groups: results }};
""".strip()


def build_create_project_js(
    friendly_name: str,
    project_slug: Optional[str] = None,
    description: str = "",
) -> str:
    """Build JS to create a new JLCEDA project cleanly across online / half-offline modes."""
    fn_json = json.dumps(friendly_name.strip(), ensure_ascii=False)
    raw_slug = re.sub(r"[^a-zA-Z0-9-]+", "-", (project_slug or "").strip()).strip("-")
    slug_json = json.dumps(raw_slug if raw_slug else None, ensure_ascii=False)
    desc_json = json.dumps(description.strip() or f"Created by ESP32-Forge: {friendly_name.strip()}", ensure_ascii=False)
    return f"""
const __safeBool = async (fn) => {{ try {{ return !!(await fn()); }} catch (e) {{ return false; }} }};
const isOnline = await __safeBool(() => eda.sys_Environment.isOnlineMode());
const isHalfOffline = await __safeBool(() => eda.sys_Environment.isHalfOfflineMode());
const mode = isHalfOffline ? 'half_offline' : (isOnline ? 'online' : 'offline');
const friendlyName = {fn_json};
let slug = {slug_json} || undefined;
const desc = {desc_json};
let projectUuid = await eda.dmt_Project.createProject(friendlyName, slug, undefined, undefined, desc).catch(() => undefined);
if (!projectUuid) {{
  const suffix = String(Date.now()).slice(-6);
  const uniqueName = friendlyName + '-' + suffix;
  const uniqueSlug = slug ? (slug + '-' + suffix) : undefined;
  projectUuid = await eda.dmt_Project.createProject(uniqueName, uniqueSlug, undefined, undefined, desc).catch(() => undefined);
  slug = uniqueSlug;
}}
if (!projectUuid) {{
  throw new Error('createProject returned undefined for: ' + friendlyName);
}}
await new Promise(r => setTimeout(r, 1200));
return {{ ok: true, mode, projectUuid, friendlyName, slug: slug || null }};
""".strip()


def build_open_project_js(project_uuid: str) -> str:
    """Build isolated JS that ONLY opens the target project (handles renderer reload cleanly)."""
    pu_json = json.dumps(project_uuid, ensure_ascii=False)
    return f"""
const opened = await eda.dmt_Project.openProject({pu_json});
return {{ ok: !!opened, projectUuid: {pu_json} }};
""".strip()


def build_init_board_js() -> str:
    """Wait for project tree ready, ensure unique Board1/Schematic1/PCB1 exist, and open Schematic1."""
    return """
if (eda.dmt_Project && eda.dmt_Project.waitForReady) {
  await eda.dmt_Project.waitForReady().catch(() => {});
}
const info = await eda.dmt_Project.getCurrentProjectInfo().catch(() => null);
if (!info || !info.uuid) {
  return { ready: false, reason: 'project_not_loaded_yet' };
}
let boards = (await eda.dmt_Board.getAllBoardsInfo().catch(() => [])) || [];
if (boards.length === 0) {
  const schUuid = await eda.dmt_Schematic.createSchematic('Schematic1');
  const pcbUuid = await eda.dmt_Pcb.createPcb('PCB1');
  await eda.dmt_Board.createBoard(schUuid, pcbUuid);
  if (eda.dmt_Project && eda.dmt_Project.waitForReady) {
    await eda.dmt_Project.waitForReady().catch(() => {});
  }
  boards = (await eda.dmt_Board.getAllBoardsInfo().catch(() => [])) || [];
}
const refreshed = (await eda.dmt_Project.getCurrentProjectInfo().catch(() => null)) || info;
const board = (refreshed && refreshed.data ? refreshed.data.find(d => d.itemType === 'Board') : null) || boards[0];
const schPageUuid = board && board.schematic && board.schematic.page && board.schematic.page[0] ? board.schematic.page[0].uuid : null;
const pcbUuid = board && board.pcb ? board.pcb.uuid : null;
if (schPageUuid) {
  const tabSch = await eda.dmt_EditorControl.openDocument(schPageUuid).catch(() => undefined);
  if (tabSch && eda.dmt_EditorControl.waitForDocumentReady) {
    await eda.dmt_EditorControl.waitForDocumentReady(tabSch).catch(() => {});
  }
}
return {
  ready: true,
  projectUuid: refreshed.uuid,
  projectName: refreshed.friendlyName || refreshed.name || '',
  boardCount: boards.length,
  schPageUuid,
  pcbUuid,
};
""".strip()


def create_and_open_project(
    session: Optional[str],
    friendly_name: str,
    *,
    project_slug: Optional[str] = None,
    description: str = "",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """One-shot zero-JS project creation + reload-safe open + unique Board1 init."""
    create_js = build_create_project_js(friendly_name, project_slug=project_slug, description=description)
    init_js = build_init_board_js()
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "friendly_name": friendly_name,
            "project_slug": project_slug,
            "stages": [
                {"stage": "1_create_project", "js_preview": create_js},
                {"stage": "2_open_project", "js_preview": build_open_project_js("<PROJECT_UUID>")},
                {"stage": "3_init_board_and_open_sch", "js_preview": init_js},
            ],
        }
    if not session:
        return {"ok": False, "error": "--session is required unless --dry-run is set"}

    r_create = invoke_js_body(session, create_js, timeout_ms=30000)
    cval = (r_create.get("parsed") or {}).get("value") if isinstance(r_create.get("parsed"), dict) else None
    if not r_create.get("ok") or not isinstance(cval, dict) or not cval.get("projectUuid"):
        return {"ok": False, "stage": "create_project", "detail": r_create}

    project_uuid = str(cval["projectUuid"])
    mode = cval.get("mode", "unknown")

    # Isolated openProject invoke: renderer reload may legitimately drop or delay the reply
    open_js = build_open_project_js(project_uuid)
    r_open = invoke_js_body(session, open_js, timeout_ms=25000)
    open_note = "ok" if r_open.get("ok") else (r_open.get("error") or "reload_expected")

    # Poll until the reloaded session responds with the opened project & unique Board1
    last_init: Dict[str, Any] = {}
    for attempt in range(1, 7):
        time.sleep(1.5)
        r_init = invoke_js_body(session, init_js, timeout_ms=30000)
        ival = (r_init.get("parsed") or {}).get("value") if isinstance(r_init.get("parsed"), dict) else None
        if r_init.get("ok") and isinstance(ival, dict) and ival.get("ready"):
            return {
                "ok": True,
                "sessionId": session,
                "mode": mode,
                "open_status": open_note,
                "init_attempts": attempt,
                **ival,
            }
        last_init = r_init
    return {
        "ok": False,
        "stage": "init_board_after_open",
        "projectUuid": project_uuid,
        "mode": mode,
        "open_status": open_note,
        "detail": last_init,
    }


def select_matching_session(sessions: List[Dict[str, Any]], match: str) -> Optional[Dict[str, Any]]:
    """Return the first alive session matching project title or path (case-insensitive)."""
    needle = match.strip().lower()
    if not needle:
        return None
    for s in sessions:
        if str(s.get("status", "")).lower() not in ("alive", ""):
            continue
        hay = f"{s.get('title') or ''} {s.get('path') or ''}".lower()
        if needle in hay:
            return s
    return None


def invoke_js_body(session: str, js_body: str, *, ext_uuid: str = "eda", timeout_ms: int = 60000) -> Dict[str, Any]:
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
        tf.write(js_body)
        tmp_path = Path(tf.name)
    try:
        cli_args = [
            "invoke",
            "--session",
            session,
            "--ext-uuid",
            ext_uuid,
            "--timeout",
            str(timeout_ms),
            "--code-file",
            str(tmp_path),
        ]
        return run_cli_command(cli_args, timeout=max(30, timeout_ms // 1000 + 10))
    finally:
        tmp_path.unlink(missing_ok=True)


def _windows_registry_candidates() -> List[Path]:
    found: List[Path] = []
    if platform.system().lower() != "windows":
        return found
    try:
        import winreg  # type: ignore

        reg_paths = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for root_key, subkey_path in reg_paths:
            try:
                with winreg.OpenKey(root_key, subkey_path) as key:
                    count = winreg.QueryInfoKey(key)[0]
                    for i in range(count):
                        try:
                            sk_name = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, sk_name) as sk:
                                disp = ""
                                loc = ""
                                icon = ""
                                try:
                                    disp = str(winreg.QueryValueEx(sk, "DisplayName")[0])
                                except OSError:
                                    pass
                                if not any(k in disp.lower() for k in ("lceda", "easyeda", "立创")):
                                    continue
                                try:
                                    loc = str(winreg.QueryValueEx(sk, "InstallLocation")[0]).strip('"')
                                except OSError:
                                    pass
                                try:
                                    icon = str(winreg.QueryValueEx(sk, "DisplayIcon")[0]).split(",")[0].strip('"')
                                except OSError:
                                    pass
                                for cand in (
                                    Path(loc) / "lceda-pro.exe" if loc else None,
                                    Path(loc) / "easyeda-pro.exe" if loc else None,
                                    Path(icon) if icon else None,
                                ):
                                    if cand and cand.exists() and cand.name.lower() in {"lceda-pro.exe", "easyeda-pro.exe"}:
                                        found.append(cand)
                        except OSError:
                            continue
            except OSError:
                continue
    except Exception:
        pass
    return found


def candidate_cli_paths() -> List[Path]:
    paths: List[Path] = []
    for name in ("lceda-pro", "easyeda-pro"):
        found = shutil.which(name)
        if found:
            paths.append(Path(found))

    sys_name = platform.system().lower()
    if sys_name == "windows":
        paths.extend(_windows_registry_candidates())
        env_dirs = [
            os.environ.get("LOCALAPPDATA", ""),
            os.environ.get("PROGRAMFILES", ""),
            os.environ.get("PROGRAMFILES(X86)", ""),
        ]
        # Scan existing drive roots (C:\ .. Z:\) for common install folders
        drive_roots = [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
        subpaths = [
            "lceda-pro/lceda-pro.exe",
            "JLCEDA-Pro/lceda-pro.exe",
            "LCEDA-Pro/lceda-pro.exe",
            "Programs/lceda-pro/lceda-pro.exe",
            "Programs/JLCEDA-Pro/lceda-pro.exe",
            "easyeda-pro/easyeda-pro.exe",
            "EasyEDA-Pro/easyeda-pro.exe",
            "Programs/EasyEDA-Pro/easyeda-pro.exe",
        ]
        for base in [*env_dirs, *drive_roots]:
            if not base:
                continue
            for sp in subpaths:
                p = Path(base) / sp
                if p.exists() and p.is_file():
                    paths.append(p)
    elif sys_name == "darwin":
        for p in (
            Path("/Applications/JLCEDA-Pro.app/Contents/MacOS/lceda-pro"),
            Path("/Applications/EasyEDA-Pro.app/Contents/MacOS/easyeda-pro"),
        ):
            if p.exists():
                paths.append(p)
    else:
        for p in (
            Path("/opt/lceda-pro/lceda-pro"),
            Path("/opt/easyeda-pro/easyeda-pro"),
            Path("/usr/local/bin/lceda-pro"),
            Path("/usr/local/bin/easyeda-pro"),
        ):
            if p.exists():
                paths.append(p)

    seen = set()
    unique: List[Path] = []
    for p in paths:
        key = str(p.resolve()).lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _parse_json_output(raw: str) -> Optional[Any]:
    txt = raw.strip()
    if not txt:
        return None
    try:
        return json.loads(txt)
    except Exception:
        return None


def detect_cli(probe_help: bool = True, timeout: int = 20) -> Dict[str, Any]:
    candidates = candidate_cli_paths()
    if not candidates:
        return {
            "found": False,
            "edition": None,
            "executable": None,
            "version": None,
            "help_ok": False,
            "message": "未检测到已安装的嘉立创 EDA 专业版 (lceda-pro / easyeda-pro) CLI。请先安装最新版嘉立创 EDA 专业版。",
        }

    exe = candidates[0]
    edition = "lceda-pro" if "lceda" in exe.name.lower() else "easyeda-pro"
    version_file = exe.parent / "resources" / "app" / "version.txt"
    version_str = version_file.read_text(encoding="utf-8", errors="ignore").strip() if version_file.exists() else None

    help_ok = False
    help_preview = ""
    if probe_help:
        try:
            proc = subprocess.run(
                [str(exe), "--help"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
            help_ok = proc.returncode == 0 and bool((proc.stdout or "").strip())
            help_preview = (proc.stdout or proc.stderr)[:400].strip()
        except Exception as exc:
            help_preview = f"probe_error: {exc}"

    return {
        "found": True,
        "edition": edition,
        "executable": str(exe),
        "version": version_str,
        "all_candidates": [str(c) for c in candidates],
        "help_ok": help_ok,
        "help_preview": help_preview,
    }


def run_cli_command(args: List[str], timeout: int = 45) -> Dict[str, Any]:
    global _CACHED_CLI_EXE
    if _CACHED_CLI_EXE and Path(_CACHED_CLI_EXE).exists():
        exe_path = _CACHED_CLI_EXE
    else:
        det = detect_cli(probe_help=False)
        if not det["found"]:
            return {"ok": False, "error": "CLI_NOT_INSTALLED", "detail": det["message"]}
        exe_path = str(det["executable"])
        _CACHED_CLI_EXE = exe_path
    cmd = [exe_path, *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        parsed = _parse_json_output(proc.stdout)
        return {
            "ok": proc.returncode == 0 and (parsed.get("ok", True) if isinstance(parsed, dict) else True),
            "returncode": proc.returncode,
            "command": cmd,
            "parsed": parsed,
            "stdout": proc.stdout[:8000] if parsed is None else "",
            "stderr": proc.stderr[:4000],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "CLI_TIMEOUT", "command": cmd}
    except Exception as exc:
        return {"ok": False, "error": "CLI_EXEC_FAILED", "detail": str(exc), "command": cmd}


def inspect_eprj3(project_path: Path) -> Dict[str, Any]:
    if not project_path.exists():
        return {"valid": False, "error": f"Path not found: {project_path}"}
    if not project_path.is_dir():
        return {"valid": False, "error": ".eprj3 must be a directory-based EasyEDA Pro project"}

    esch_files = sorted(str(p.relative_to(project_path).as_posix()) for p in project_path.rglob("*.esch2"))
    epcb_files = sorted(str(p.relative_to(project_path).as_posix()) for p in project_path.rglob("*.epcb2"))
    json_files = sorted(str(p.relative_to(project_path).as_posix()) for p in project_path.rglob("*.json"))

    has_manifest = any(Path(f).name in {"project.json", "manifest.json"} for f in json_files)
    valid = has_manifest or bool(esch_files) or bool(epcb_files)
    return {
        "valid": valid,
        "project_path": str(project_path.resolve()),
        "has_manifest": has_manifest,
        "schematic_files": esch_files,
        "pcb_files": epcb_files,
        "json_files": json_files[:30],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="JLCEDA Pro / EasyEDA Pro CLI Bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_det = sub.add_parser("detect", help="Detect installed lceda-pro / easyeda-pro CLI")
    p_det.add_argument("--no-probe", action="store_true")

    sub.add_parser("doctor", help="Run CLI doctor bridge check")
    sub.add_parser("session-list", help="List live editor sessions")

    p_open = sub.add_parser("open", help="Open a .eprj3 project in editor")
    p_open.add_argument("--path", required=True)
    p_open.add_argument("--headless", action="store_true")

    p_val = sub.add_parser("format-validate", help="Run official `format validate` on a .esch2/.epcb2 file")
    p_val.add_argument("--file", required=True)
    p_val.add_argument("--lenient", action="store_true")

    p_doc = sub.add_parser("doc-search", help="Progressive CLI doc search (--search)")
    p_doc.add_argument("--kind", choices=["api", "format"], default="api")
    p_doc.add_argument("--keyword", required=True)

    p_inv = sub.add_parser("invoke", help="Invoke JS code inside a live editor session")
    p_inv.add_argument("--session", required=True)
    p_inv.add_argument("--code", help="Inline async JS body")
    p_inv.add_argument("--code-file", help="Path to JS file containing async function body")
    p_inv.add_argument("--args", help="JSON object string exposed as __CLI__.args")
    p_inv.add_argument("--ext-uuid", default="eda")
    p_inv.add_argument("--timeout", type=int, default=60000)

    p_ins = sub.add_parser("inspect-eprj3", help="Inspect a .eprj3 directory structure")
    p_ins.add_argument("--path", required=True)

    p_env = sub.add_parser("env-info", help="Zero-JS detection of JLCEDA mode (online / half_offline / offline), project & boards")
    p_env.add_argument("--session", required=True)

    p_snap_sch = sub.add_parser("snapshot-sch", help="Zero-JS built-in export of schematic geometry JSON for schematic_layout_checker.py")
    p_snap_sch.add_argument("--session", required=True)
    p_snap_sch.add_argument("--out", required=True, help="Output JSON file path")

    p_snap_pcb = sub.add_parser("snapshot-pcb", help="Zero-JS built-in export of PCB geometry JSON for pcb_router.py & pcb_layout_checker.py")
    p_snap_pcb.add_argument("--session", required=True)
    p_snap_pcb.add_argument("--out", required=True, help="Output JSON file path")

    p_audit = sub.add_parser("audit-live", help="Zero-JS built-in native ERC/DRC check + PNG preview export")
    p_audit.add_argument("--session", required=True)
    p_audit.add_argument("--kind", choices=["sch", "pcb"], required=True)
    p_audit.add_argument("--out-dir", required=True, help="Directory to save JSON report and PNG preview")

    p_sp = sub.add_parser("search-parts", help="Zero-JS batch search in JLCEDA Official System Library (uid='lcsc' ONLY)")
    p_sp.add_argument("--session", required=True)
    p_sp.add_argument("--queries", nargs="+", required=True, help="One or more part keywords or C-numbers (up to 100)")
    p_sp.add_argument("--limit", type=int, default=3, help="Max candidates per query (default: 3)")
    p_sp.add_argument("--basic-only", action="store_true", help="Filter for JLCPCB SMT Basic library parts")

    p_sb = sub.add_parser("session-bind", help="Safely bind to a dedicated EDA session by project name/path (prevents multi-project session hijacking)")
    p_sb.add_argument("--match", required=True, help="Substring of target project title or .eprj3 path")
    p_sb.add_argument("--open-path", help="Optional .eprj3 path to open in a dedicated window if no session matches")
    p_sb.add_argument("--headless", action="store_true", help="Open dedicated window in headless mode when using --open-path")

    p_cp = sub.add_parser("create-project", help="One-shot zero-JS project creation + reload-safe open + unique Board1 & Schematic1 init (online & half-offline)")
    p_cp.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_cp.add_argument("--name", required=True, help="Project friendly name (e.g. 'ESP32-CyberTank')")
    p_cp.add_argument("--slug", help="Optional ASCII slug (a-zA-Z0-9-)")
    p_cp.add_argument("--description", default="", help="Optional project description")
    p_cp.add_argument("--dry-run", action="store_true", help="Print the 3-stage JS plan without invoking EDA")

    args = parser.parse_args()
    if args.cmd == "detect":
        res = detect_cli(probe_help=not args.no_probe)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "doctor":
        res = run_cli_command(["doctor"])
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "session-list":
        res = run_cli_command(["session", "list"])
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "open":
        cli_args = ["open", "--path", str(Path(args.path).resolve())]
        if args.headless:
            cli_args.extend(["--headless", "true"])
        res = run_cli_command(cli_args)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "format-validate":
        cli_args = ["format", "validate", "--file", str(Path(args.file).resolve())]
        if args.lenient:
            cli_args.extend(["--lenient", "true"])
        res = run_cli_command(cli_args)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "doc-search":
        res = run_cli_command(["doc", args.kind, "--search", args.keyword])
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "invoke":
        cli_args = ["invoke", "--session", args.session, "--ext-uuid", args.ext_uuid, "--timeout", str(args.timeout)]
        if args.code_file:
            cli_args.extend(["--code-file", str(Path(args.code_file).resolve())])
        elif args.code:
            cli_args.extend(["--code", args.code])
        else:
            print(json.dumps({"ok": False, "error": "Either --code or --code-file is required"}))
            return 2
        if args.args:
            cli_args.extend(["--args", args.args])
        res = run_cli_command(cli_args, timeout=max(30, args.timeout // 1000 + 10))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "inspect-eprj3":
        res = inspect_eprj3(Path(args.path))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("valid") else 1
    if args.cmd == "env-info":
        res = invoke_js_body(args.session, BUILTIN_ENV_INFO_JS)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            print(json.dumps({"ok": True, **val}, ensure_ascii=False, indent=2))
            return 0
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1
    if args.cmd == "snapshot-sch":
        res = invoke_js_body(args.session, BUILTIN_SNAPSHOT_SCH_JS)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "out": str(out_p), "component_count": len(val.get("components", [])), "wire_count": len(val.get("wires", [])), "sheet_count": val.get("sheet_count", 0)}, ensure_ascii=False, indent=2))
            return 0
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1
    if args.cmd == "snapshot-pcb":
        res = invoke_js_body(args.session, BUILTIN_SNAPSHOT_PCB_JS)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "out": str(out_p), "component_count": len(val.get("components", [])), "pad_count": len(val.get("pads", [])), "track_count": len(val.get("tracks", []))}, ensure_ascii=False, indent=2))
            return 0
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1
    if args.cmd == "audit-live":
        js = BUILTIN_AUDIT_SCH_JS if args.kind == "sch" else BUILTIN_AUDIT_PCB_JS
        res = invoke_js_body(args.session, js)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            out_dir = Path(args.out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            png_b64 = val.pop("pngBase64", "")
            png2d_b64 = val.pop("png2dBase64", "")
            png_name = "schematic_preview.png" if args.kind == "sch" else "pcb_preview.png"
            rep_name = "live_sch_audit.json" if args.kind == "sch" else "live_pcb_audit.json"
            if png_b64:
                (out_dir / png_name).write_bytes(base64.b64decode(png_b64))
            preview_2d = None
            if png2d_b64 and args.kind == "pcb":
                p2d = out_dir / "pcb_2d_preview.png"
                p2d.write_bytes(base64.b64decode(png2d_b64))
                preview_2d = str(p2d)
            (out_dir / rep_name).write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            out_obj: Dict[str, Any] = {
                "ok": True,
                "report": str(out_dir / rep_name),
                "preview": str(out_dir / png_name) if png_b64 else None,
                "summary": val,
            }
            if preview_2d:
                out_obj["preview_2d"] = preview_2d
            print(json.dumps(out_obj, ensure_ascii=False, indent=2))
            return 0
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1
    if args.cmd == "search-parts":
        js = build_search_parts_js(args.queries, limit=args.limit, basic_only=args.basic_only)
        res = invoke_js_body(args.session, js)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            print(json.dumps({"ok": True, **val}, ensure_ascii=False, indent=2))
            return 0
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1
    if args.cmd == "session-bind":
        sl = run_cli_command(["session", "list"])
        sessions = (sl.get("parsed") or {}).get("value") if isinstance(sl.get("parsed"), dict) else []
        if not isinstance(sessions, list):
            sessions = []
        hit = select_matching_session(sessions, args.match)
        if hit:
            print(json.dumps({"ok": True, "matched": True, "opened_new": False, "sessionId": hit.get("sessionId"), "title": hit.get("title"), "path": hit.get("path")}, ensure_ascii=False, indent=2))
            return 0
        if args.open_path:
            cli_args = ["open", "--path", str(Path(args.open_path).resolve())]
            if args.headless:
                cli_args.extend(["--headless", "true"])
            opened = run_cli_command(cli_args)
            val = (opened.get("parsed") or {}).get("value") if isinstance(opened.get("parsed"), dict) else None
            sid = val.get("sessionId") if isinstance(val, dict) else (val if isinstance(val, str) else None)
            if opened.get("ok") and sid:
                print(json.dumps({"ok": True, "matched": False, "opened_new": True, "sessionId": sid, "path": str(Path(args.open_path).resolve())}, ensure_ascii=False, indent=2))
                return 0
            print(json.dumps(opened, ensure_ascii=False, indent=2))
            return 1
        print(json.dumps({
            "ok": False,
            "matched": False,
            "match": args.match,
            "available_sessions": [{"sessionId": s.get("sessionId"), "title": s.get("title"), "path": s.get("path")} for s in sessions],
            "hint": "No alive JLCEDA session matches your project. Refusing to hijack another project's session! Pass --open-path <your.eprj3> to open an isolated window.",
        }, ensure_ascii=False, indent=2))
        return 1
    if args.cmd == "create-project":
        res = create_and_open_project(
            args.session,
            args.name,
            project_slug=args.slug,
            description=args.description,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
