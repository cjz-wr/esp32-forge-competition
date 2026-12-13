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
import io
import json
import os
import platform
import re
import shutil
import string
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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
// Query ONLY the active schematic page (allSchematicPages=false) so components, pins, net_flags, wires,
// rectangles, and texts stay 100% page-consistent (never mix Page 1..N components with active-page wires/zones!).
const rawComps = await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => []);
let totalProjectSheets = 0;
try {
  const allSchInfo = await eda.dmt_Schematic.getAllSchematicsInfo().catch(() => []);
  for (const si of (allSchInfo || [])) {
    totalProjectSheets += Array.isArray(si && si.page) ? si.page.length : 1;
  }
} catch (e) {}
const components = [];
const net_flags = [];
let sheet_count = totalProjectSheets;
let detected_sheet_size = 'A4';
for (const c of rawComps) {
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '');
  const ctLow = ct.toLowerCase();
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const cname = String(c.getState_Name ? c.getState_Name() : '');
  if (ctLow === 'sheet' || ctLow.includes('sheet') || des.startsWith('Drawing-')) {
    if (!totalProjectSheets) sheet_count++;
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
  const op = c.getState_OtherProperty ? (c.getState_OtherProperty() || {}) : {};
  let dispName = cname;
  if (dispName === '={Manufacturer Part}') {
    dispName = String((c.getState_ManufacturerId ? c.getState_ManufacturerId() : '') || op['Manufacturer Part'] || '');
  } else if (dispName === '={Value}') {
    dispName = String(op['Value'] || op['Resistance'] || op['Capacitance'] || '');
  }
  components.push({
    designator: des,
    display_name: dispName.trim(),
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
// Coordinate-based A3 auto-detection: if any component/pin/rect sits beyond A4 (1170x827), it is definitely A3!
if (detected_sheet_size !== 'A3') {
  const maxX = Math.max(
    0,
    ...components.map(c => Number(c.bbox ? c.bbox[2] : c.x) || 0),
    ...rectangles.map(r => (Number(r.x) || 0) + (Number(r.width) || 0))
  );
  const maxY = Math.max(
    0,
    ...components.map(c => Number(c.bbox ? c.bbox[3] : c.y) || 0),
    ...rectangles.map(r => Number(r.y) || 0)
  );
  if (maxX > 1160 || maxY > 830) detected_sheet_size = 'A3';
}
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
const rawPours = await eda.pcb_PrimitivePour.getAll().catch(() => []);
const pours = (rawPours || []).map(pr => ({
  net: String(pr.getState_Net ? pr.getState_Net() : ''),
  layer: pr.getState_Layer ? pr.getState_Layer() : 0,
})).filter(pr => pr.layer);
let layer_count = 2;
const allLayerNums = [...pours.map(p => Number(p.layer)), ...tracks.map(t => Number(t.layer))];
if (allLayerNums.some(l => l === 17 || l === 18)) layer_count = 6;
else if (allLayerNums.some(l => l === 15 || l === 16)) layer_count = 4;
let maxBx = 0, maxBy = 0;
try {
  const polys = await eda.pcb_PrimitivePolyline.getAll().catch(() => []);
  for (const pl of (polys || [])) {
    if (pl && pl.getState_Layer && pl.getState_Layer() === 11) {
      const poly = pl.getState_Polygon ? pl.getState_Polygon() : null;
      const arr = Array.isArray(poly) ? poly : (poly && Array.isArray(poly.polygon) ? poly.polygon : []);
      if (arr[0] === 'R' && arr.length >= 5) {
        maxBx = Math.max(maxBx, Number(arr[1]) + Number(arr[3]));
        maxBy = Math.max(maxBy, Number(arr[2]));
      }
    }
  }
} catch (e) {}
if (maxBx < 400 || maxBy < 400) {
  for (const t of tracks) {
    if (Number(t.layer) === 11) {
      maxBx = Math.max(maxBx, Number(t.x1) || 0, Number(t.x2) || 0);
      maxBy = Math.max(maxBy, Number(t.y1) || 0, Number(t.y2) || 0);
    }
  }
}
const board_w = maxBx >= 400 ? Math.round(maxBx * 10) / 10 : undefined;
const board_h = maxBy >= 400 ? Math.round(maxBy * 10) / 10 : undefined;
return { components, pads, tracks, vias, pours, layer_count, ...(board_w ? { board_w } : {}), ...(board_h ? { board_h } : {}) };
""".strip()

BUILTIN_AUDIT_SCH_JS = """
await eda.sch_Netlist.getNetlist().catch(() => {});
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercDetails = await eda.sch_Drc.check(true, false, true);
const overlaps = await eda.sch_Document.checkComponentOverlaps();
let sheetSize = 'A4';
const longNames = [];
const allComps = await eda.sch_PrimitiveComponent.getAll(undefined, true).catch(() => []);
for (const c of (allComps || [])) {
  if (!c) continue;
  const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
  const des = String(c.getState_Designator ? c.getState_Designator() : '');
  const cname = String(c.getState_Name ? c.getState_Name() : '');
  if (ct.includes('sheet') || des.startsWith('Drawing-')) {
    if ((des + ' ' + cname).toUpperCase().includes('A3')) sheetSize = 'A3';
    continue;
  }
  if (ct === 'netflag' || ct === 'netport') continue;
  const op = c.getState_OtherProperty ? (c.getState_OtherProperty() || {}) : {};
  let disp = cname;
  if (disp === '={Manufacturer Part}') disp = String((c.getState_ManufacturerId ? c.getState_ManufacturerId() : '') || op['Manufacturer Part'] || '');
  else if (disp === '={Value}') disp = String(op['Value'] || op['Resistance'] || op['Capacitance'] || '');
  disp = disp.trim();
  if (disp.length > 14) longNames.push({ ref: des, display_name: disp, len: disp.length });
}
let activePageIdx = 1;
let activeSchName = 'Schematic1';
let activePageName = '';
try {
  const pi = await eda.dmt_Schematic.getCurrentSchematicPageInfo();
  const sz = pi && pi.titleBlock && pi.titleBlock.Size;
  const szTxt = typeof sz === 'object' ? String((sz && sz.value) || '') : String(sz || '');
  if (szTxt.toUpperCase().includes('A3')) sheetSize = 'A3';
  if (pi && pi.name) activePageName = String(pi.name);
  const boards = (await eda.dmt_Board.getAllBoardsInfo().catch(() => [])) || [];
  if (boards[0] && boards[0].schematic && boards[0].schematic.name) activeSchName = String(boards[0].schematic.name);
  const pages = (boards[0] && boards[0].schematic && Array.isArray(boards[0].schematic.page)) ? boards[0].schematic.page : [];
  if (pi && pi.uuid && pages.length) {
    const found = pages.findIndex(p => p && p.uuid === pi.uuid);
    if (found >= 0) {
      activePageIdx = found + 1;
      if (!activePageName && pages[found] && pages[found].name) activePageName = String(pages[found].name);
    }
  }
} catch (e) {}
const rawRects = await eda.sch_PrimitiveRectangle.getAll().catch(() => []);
const rawTexts = await eda.sch_PrimitiveText.getAll().catch(() => []);
const zones = [];
for (const r of (rawRects || [])) {
  if (!r) continue;
  const x0 = Number(r.getState_TopLeftX ? r.getState_TopLeftX() : 0);
  const yTop = Number(r.getState_TopLeftY ? r.getState_TopLeftY() : 0);
  const w = Number(r.getState_Width ? r.getState_Width() : 0);
  const h = Number(r.getState_Height ? r.getState_Height() : 0);
  if (w < 80 || h < 80) continue;
  const zb = [Math.min(x0, x0 + w), Math.min(yTop, yTop - h), Math.max(x0, x0 + w), Math.max(yTop, yTop - h)];
  let title = '';
  for (const t of (rawTexts || [])) {
    if (!t) continue;
    const tx = Number(t.getState_X ? t.getState_X() : 0);
    const ty = Number(t.getState_Y ? t.getState_Y() : 0);
    if (tx >= zb[0] - 10 && tx <= zb[2] + 10 && ty >= zb[3] - 45 && ty <= zb[3] + 25) {
      title = String(t.getState_Content ? t.getState_Content() : '').trim();
      break;
    }
  }
  zones.push({ title, x0: zb[0], y0: zb[1], x1: zb[2], y1: zb[3] });
  if (zb[2] > 1160 || zb[3] > 830) sheetSize = 'A3';
}
if (sheetSize !== 'A3') {
  for (const c of (allComps || [])) {
    if (!c) continue;
    const cx = Number(c.getState_X ? c.getState_X() : 0);
    const cy = Number(c.getState_Y ? c.getState_Y() : 0);
    if (cx > 1160 || cy > 830) { sheetSize = 'A3'; break; }
  }
}
let pngBuf = null;
// Prefer fast background-safe vector->PNG eda.sch_Document.renderRegion(..., format:'png') when available!
try {
  if (activePageName && eda.sch_Document && typeof eda.sch_Document.renderRegion === 'function') {
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const z of zones) {
      minX = Math.min(minX, z.x0); minY = Math.min(minY, z.y0);
      maxX = Math.max(maxX, z.x1); maxY = Math.max(maxY, z.y1);
    }
    const pageComps = (await eda.sch_PrimitiveComponent.getAll(undefined, false).catch(() => [])) || [];
    for (const c of pageComps) {
      if (!c) continue;
      const ct = String(c.getState_ComponentType ? c.getState_ComponentType() : '').toLowerCase();
      if (ct.includes('sheet')) continue;
      const cx = Number(c.getState_X ? c.getState_X() : 0);
      const cy = Number(c.getState_Y ? c.getState_Y() : 0);
      minX = Math.min(minX, cx - 120); minY = Math.min(minY, cy - 120);
      maxX = Math.max(maxX, cx + 120); maxY = Math.max(maxY, cy + 120);
    }
    if (!Number.isFinite(minX) || maxX <= minX) {
      minX = -40; minY = -40;
      maxX = sheetSize === 'A3' ? 1680 : 1200;
      maxY = sheetSize === 'A3' ? 1200 : 860;
    } else {
      minX = Math.floor(minX - 60); minY = Math.floor(minY - 60);
      maxX = Math.ceil(maxX + 60); maxY = Math.ceil(maxY + 60);
    }
    const rr = await eda.sch_Document.renderRegion({
      schematicName: activeSchName,
      pageName: activePageName,
      region: { minX, minY, maxX, maxY },
      width: 2400,
      height: 1500,
      format: 'png',
    }).catch(() => null);
    const val = rr && (rr.value || (rr.data && rr.data.value) || rr);
    if (val && typeof val.arrayBuffer === 'function') {
      const b = new Uint8Array(await val.arrayBuffer());
      if (b.length > 15000 && b[0] === 0x89 && b[1] === 0x50) pngBuf = b;
    }
  }
} catch (e) {}
if (!pngBuf) {
  const img = await eda.sch_ManufactureData.getPngFile('schematic_preview.png');
  pngBuf = new Uint8Array(await img.arrayBuffer());
}
let bin = '';
for (let i = 0; i < pngBuf.length; i += 0x8000) bin += String.fromCharCode(...pngBuf.subarray(i, i + 0x8000));
const nonCosmeticErc = (ercDetails || []).filter(g => {
  const rule = String((g && g.rule) || '').toUpperCase();
  const typ = String((g && g.type) || '').toLowerCase();
  if ((rule === 'ATTRMATCHCODE' || rule === 'NETOBJECTONGRID') && typ !== 'error' && typ !== 'fatal') return false;
  return true;
});
return {
  kind: 'sch',
  sheetSize,
  activePageIndex: activePageIdx,
  zones,
  longNames: longNames.slice(0, 30),
  ercPassed,
  electricalErcPassed: nonCosmeticErc.length === 0,
  ercCount: (ercDetails || []).length,
  electricalErcCount: nonCosmeticErc.length,
  ercDetails: (ercDetails || []).slice(0, 20),
  overlaps: overlaps || [],
  pngBase64: btoa(bin),
};
""".strip()

BUILTIN_AUDIT_PCB_JS = """
const waitReadyBounded = (tid, ms = 1800) => Promise.race([
  eda.dmt_EditorControl.waitForDocumentReady(tid).catch(() => {}),
  new Promise(r => setTimeout(r, ms)),
]);
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
const curDoc = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(() => null);
let tabId = (curDoc && curDoc.documentType === 3) ? curDoc.tabId : undefined;
if (!tabId && pcbs && pcbs.length) {
  tabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid).catch(() => undefined);
  if (tabId) await waitReadyBounded(tabId, 2000);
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
    await waitReadyBounded(tab2d, 4000);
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
const cleanBase = friendlyName.replace(/[^a-zA-Z0-9\u4e00-\u9fa5-]+/g, '-').replace(/^-+|-+$/g, '') || 'ESP32-Forge';
let slug = {slug_json} || undefined;
const desc = {desc_json};
let projectUuid;
const attempts = [
  [friendlyName, slug],
  [cleanBase, slug],
  [cleanBase + '-' + String(Date.now()).slice(-6), slug ? (slug + '-' + String(Date.now()).slice(-6)) : undefined],
  [cleanBase + '-' + String(Date.now() + 7).slice(-6), undefined],
];
for (let i = 0; i < attempts.length; i++) {{
  if (i > 0) await new Promise(r => setTimeout(r, 1500));
  const [tryName, trySlug] = attempts[i];
  projectUuid = await eda.dmt_Project.createProject(tryName, trySlug, undefined, undefined, desc).catch(() => undefined);
  if (projectUuid) {{
    slug = trySlug;
    break;
  }}
}}
if (!projectUuid) {{
  throw new Error('createProject returned undefined after 4 retries for: ' + friendlyName);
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


def build_init_board_js(expected_uuid: str) -> str:
    """Wait for project tree ready, ensure unique Board1/Schematic1/PCB1 exist, and open Schematic1."""
    return "const expectedUuid = " + json.dumps(expected_uuid) + ";\n" + """
if (eda.dmt_Project && eda.dmt_Project.waitForReady) {
  await eda.dmt_Project.waitForReady().catch(() => {});
}
const info = await eda.dmt_Project.getCurrentProjectInfo().catch(() => null);
if (!info || !info.uuid) {
  return { ready: false, reason: 'project_not_loaded_yet' };
}
if (info.uuid !== expectedUuid) return { ready: false, reason: 'project_switch_pending' };
let boards = await eda.dmt_Board.getAllBoardsInfo().catch(() => null);
if (!Array.isArray(boards)) return { ready: false, reason: 'board_list_pending' };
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
if (refreshed.uuid !== expectedUuid || boards.length !== 1) return { ready: false, reason: 'board_pending' };
const board = (refreshed && refreshed.data ? refreshed.data.find(d => d.itemType === 'Board') : null) || boards[0];
const schPageUuid = board && board.schematic && board.schematic.page && board.schematic.page[0] ? board.schematic.page[0].uuid : null;
const pcbUuid = board && board.pcb ? board.pcb.uuid : null;
if (!schPageUuid || !pcbUuid) return { ready: false, reason: 'documents_pending' };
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


def open_isolated_headless_session(timeout: int = 35) -> Dict[str, Any]:
    """Launch a brand-new isolated headless JLCEDA Pro session without touching existing GUI windows."""
    res = run_cli_command(["open", "--headless", "true"], timeout=timeout)
    val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
    sid = None
    if isinstance(val, dict):
        sid = val.get("sessionId") or val.get("id")
    elif isinstance(val, str) and len(val) >= 16:
        sid = val.strip()
    if not sid:
        # Fallback: parse UUID from stdout if CLI prints plain text
        m = re.search(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", str(res.get("stdout") or ""))
        if m:
            sid = m.group(0)
    if res.get("ok") and sid:
        return {"ok": True, "sessionId": sid, "opened_new": True}
    return {"ok": False, "stage": "open_headless_session", "detail": res}


def create_and_open_project(
    session: Optional[str],
    friendly_name: str,
    *,
    project_slug: Optional[str] = None,
    description: str = "",
    new_session: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """One-shot zero-JS project creation + reload-safe open + unique Board1 init.
    Pass `new_session=True` (or omit `session` with `--new-session`) to automatically launch an
    isolated headless JLCEDA session so the user's open GUI projects are NEVER hijacked!"""
    create_js = build_create_project_js(friendly_name, project_slug=project_slug, description=description)
    init_js = build_init_board_js("<PROJECT_UUID>")
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "new_session": bool(new_session),
            "friendly_name": friendly_name,
            "project_slug": project_slug,
            "stages": [
                *(
                    [{"stage": "0_open_isolated_headless_session", "cli": ["open", "--headless", "true"]}]
                    if new_session
                    else []
                ),
                {"stage": "1_create_project", "js_preview": create_js},
                {"stage": "2_open_project", "js_preview": build_open_project_js("<PROJECT_UUID>")},
                {"stage": "3_init_board_and_open_sch", "js_preview": init_js},
            ],
        }
    opened_new = False
    if new_session or not session:
        if not new_session and not session:
            return {"ok": False, "error": "Provide --session <UUID> or pass --new-session to launch an isolated headless session"}
        opened = open_isolated_headless_session()
        if not opened.get("ok"):
            return opened
        session = str(opened["sessionId"])
        opened_new = True
        # Give freshly spawned headless Electron renderer 2.0s to finish cloud account & team warmup
        time.sleep(2.0)

    r_create = invoke_js_body(session, create_js, timeout_ms=30000)
    cval = (r_create.get("parsed") or {}).get("value") if isinstance(r_create.get("parsed"), dict) else None
    if not r_create.get("ok") or not isinstance(cval, dict) or not cval.get("projectUuid"):
        return {"ok": False, "stage": "create_project", "sessionId": session, "opened_new_session": opened_new, "detail": r_create}

    project_uuid = str(cval["projectUuid"])
    mode = cval.get("mode", "unknown")

    # Isolated openProject invoke: renderer reload may legitimately drop or delay the reply
    open_js = build_open_project_js(project_uuid)
    r_open = invoke_js_body(session, open_js, timeout_ms=25000)
    open_note = "ok" if r_open.get("ok") else (r_open.get("error") or "reload_expected")

    # Poll until the reloaded session responds with the opened project & unique Board1
    last_init: Dict[str, Any] = {}
    init_js = build_init_board_js(project_uuid)
    for attempt, delay in enumerate((0.25, 0.75, 1.5, 2.0, 2.0, 2.5), 1):
        time.sleep(delay)
        r_init = invoke_js_body(session, init_js, timeout_ms=30000)
        ival = (r_init.get("parsed") or {}).get("value") if isinstance(r_init.get("parsed"), dict) else None
        if r_init.get("ok") and isinstance(ival, dict) and ival.get("ready") and ival.get("projectUuid") == project_uuid:
            return {
                "ok": True,
                "sessionId": session,
                "opened_new_session": opened_new,
                "mode": mode,
                "open_status": open_note,
                "init_attempts": attempt,
                **ival,
            }
        last_init = r_init
    return {
        "ok": False,
        "stage": "init_board_after_open",
        "sessionId": session,
        "opened_new_session": opened_new,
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


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _decode_png_rgba(png_bytes: bytes) -> Optional[Tuple[int, int, int, List[bytearray]]]:
    """Zero-dependency pure-stdlib 8-bit RGB/RGBA PNG decoder (returns (w, h, bpp, rows))."""
    if len(png_bytes) < 24 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    w = h = color_type = bit_depth = interlace = 0
    idat_parts: List[bytes] = []
    while pos + 8 <= len(png_bytes):
        ln, ctype = struct.unpack(">I4s", png_bytes[pos : pos + 8])
        pos += 8
        chunk = png_bytes[pos : pos + ln]
        pos += ln + 4
        if ctype == b"IHDR" and len(chunk) >= 13:
            w, h, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", chunk[:13])
        elif ctype == b"IDAT":
            idat_parts.append(chunk)
        elif ctype == b"IEND":
            break
    if bit_depth != 8 or interlace != 0 or color_type not in (2, 6) or w <= 0 or h <= 0:
        return None
    bpp = 3 if color_type == 2 else 4
    raw = zlib.decompress(b"".join(idat_parts))
    stride = w * bpp
    if len(raw) < h * (stride + 1):
        return None
    rows: List[bytearray] = []
    prev = bytearray(stride)
    idx = 0
    for _ in range(h):
        ftype = raw[idx]
        idx += 1
        cur = bytearray(raw[idx : idx + stride])
        idx += stride
        if ftype == 1:  # Sub
            for i in range(bpp, stride):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(stride):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + _paeth(a, b, c)) & 0xFF
        rows.append(cur)
        prev = cur
    return w, h, bpp, rows


def _encode_png_rows(w: int, h: int, bpp: int, rows: List[bytes]) -> bytes:
    """Zero-dependency pure-stdlib 8-bit RGB/RGBA PNG encoder."""
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    color_type = 2 if bpp == 3 else 6
    ihdr = struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0)
    raw = b"".join(b"\x00" + r for r in rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw, level=6))
        + _chunk(b"IEND", b"")
    )


def _crop_decoded_png(
    decoded: Tuple[int, int, int, List[bytearray]],
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    out_path: Path,
) -> Optional[Dict[str, Any]]:
    w, h, bpp, rows = decoded
    cx0 = max(0, min(w - 1, int(x0)))
    cy0 = max(0, min(h - 1, int(y0)))
    cx1 = max(cx0 + 1, min(w, int(x1)))
    cy1 = max(cy0 + 1, min(h, int(y1)))
    cw, ch = cx1 - cx0, cy1 - cy0
    if cw < 16 or ch < 16:
        return None
    sub_rows = [bytes(rows[y][cx0 * bpp : cx1 * bpp]) for y in range(cy0, cy1)]
    out_path.write_bytes(_encode_png_rows(cw, ch, bpp, sub_rows))
    return {"path": str(out_path), "width": cw, "height": ch, "px_box": [cx0, cy0, cx1, cy1]}


def flatten_png_to_white(raw_bytes: bytes, *, auto_trim_pad: int = 0) -> bytes:
    """Composite any transparent RGBA schematic PNG onto a pure white (#FFFFFF) opaque RGB canvas
    so schematics stay 100% legible in GitHub Dark Mode and every Markdown viewer (zero external deps)."""
    if not raw_bytes or raw_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        return raw_bytes
    decoded = _decode_png_rgba(raw_bytes)
    if not decoded:
        return raw_bytes
    w, h, bpp, rows = decoded
    if bpp != 4:
        return raw_bytes
    # Fast check: see if any pixel is transparent (alpha < 255)
    has_alpha = any(rows[y][x * 4 + 3] < 255 for y in range(0, h, max(1, h // 64)) for x in range(0, w, max(1, w // 64)))
    if not has_alpha and auto_trim_pad <= 0:
        return raw_bytes
    rgb_rows: List[bytes] = []
    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(h):
        src = rows[y]
        dst = bytearray(w * 3)
        for x in range(w):
            si = x * 4
            a = src[si + 3]
            if a == 0:
                di = x * 3
                dst[di] = 255
                dst[di + 1] = 255
                dst[di + 2] = 255
            elif a == 255:
                r, g, b = src[si], src[si + 1], src[si + 2]
                di = x * 3
                dst[di] = r
                dst[di + 1] = g
                dst[di + 2] = b
                if auto_trim_pad > 0 and (r < 250 or g < 250 or b < 250):
                    if x < min_x: min_x = x
                    if x > max_x: max_x = x
                    if y < min_y: min_y = y
                    if y > max_y: max_y = y
            else:
                inv = 255 - a
                r = (src[si] * a + 255 * inv + 127) // 255
                g = (src[si + 1] * a + 255 * inv + 127) // 255
                b = (src[si + 2] * a + 255 * inv + 127) // 255
                di = x * 3
                dst[di] = r
                dst[di + 1] = g
                dst[di + 2] = b
                if auto_trim_pad > 0 and (r < 250 or g < 250 or b < 250):
                    if x < min_x: min_x = x
                    if x > max_x: max_x = x
                    if y < min_y: min_y = y
                    if y > max_y: max_y = y
        rgb_rows.append(bytes(dst))
    if auto_trim_pad > 0 and max_x > min_x and max_y > min_y:
        cx0 = max(0, min_x - auto_trim_pad)
        cy0 = max(0, min_y - auto_trim_pad)
        cx1 = min(w, max_x + 1 + auto_trim_pad)
        cy1 = min(h, max_y + 1 + auto_trim_pad)
        cw, ch = cx1 - cx0, cy1 - cy0
        if cw >= 64 and ch >= 64:
            rgb_rows = [rgb_rows[y][cx0 * 3 : cx1 * 3] for y in range(cy0, cy1)]
            w, h = cw, ch
    return _encode_png_rows(w, h, 3, rgb_rows)


def write_sch_png_or_zip(
    raw_bytes: bytes,
    out_dir: Path,
    primary_name: str = "schematic_preview.png",
    *,
    page_prefix: str = "schematic_page",
    active_page_index: int = 1,
) -> Tuple[Optional[Path], List[str]]:
    """Save JLCEDA schematic PNG export safely.
    On multi-page schematics (>= 2 pages), `sch_ManufactureData.getPngFile()` returns a ZIP
    archive containing per-page PNGs instead of a single PNG! This helper detects ZIP (`PK\\x03\\x04`),
    extracts every page as `<page_prefix>_1.png, <page_prefix>_2.png, ...`, and writes the active
    page as a true PNG to `out_dir / primary_name` so vision tools & zone croppers NEVER choke!"""
    if not raw_bytes:
        return None, []
    out_dir.mkdir(parents=True, exist_ok=True)
    primary_path = out_dir / primary_name
    if raw_bytes[:4] == b"PK\x03\x04":
        page_paths: List[Path] = []
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            png_names = sorted(
                [n for n in zf.namelist() if n.lower().endswith(".png") and not n.endswith("/")],
                key=lambda s: [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", s)],
            )
            for idx, name in enumerate(png_names, 1):
                data = flatten_png_to_white(zf.read(name))
                pp = out_dir / f"{page_prefix}_{idx}.png"
                pp.write_bytes(data)
                page_paths.append(pp)
        if not page_paths:
            return None, []
        chosen_idx = max(0, min(len(page_paths) - 1, int(active_page_index or 1) - 1))
        primary_path.write_bytes(page_paths[chosen_idx].read_bytes())
        return primary_path, [str(p) for p in page_paths]
    primary_path.write_bytes(flatten_png_to_white(raw_bytes))
    return primary_path, [str(primary_path)]


def crop_schematic_zones(
    png_path: Path,
    zones: List[Dict[str, Any]],
    sheet_size: str,
    out_dir: Path,
    pad_units: float = 28.0,
) -> List[Dict[str, Any]]:
    """Auto-crop high-resolution per-zone PNG close-ups from schematic_preview.png (zero-dependency).
    When no blue zone borders exist yet (pre-border visual review after `wire --no-zones`),
    falls back to 4 overlapping 2x2 high-res sheet tiles (`sch_tile_tl/tr/bl/br.png`)!"""
    if not png_path.exists():
        return []
    decoded = _decode_png_rgba(png_path.read_bytes())
    if not decoded:
        return []
    w, h, bpp, rows = decoded
    sw, sh = (1655.0, 1170.0) if str(sheet_size).upper() == "A3" else (1170.0, 827.0)
    # Detect outermost maroon/red sheet border pixels (JLCEDA Pro uses #A00000 = RGB(160,0,0))
    rx0, ry0, rx1, ry1 = w, h, 0, 0
    for y in range(0, h, 2):
        row = rows[y]
        for x in range(0, w, 2):
            off = x * bpp
            r, g, b = row[off], row[off + 1], row[off + 2]
            if r > 120 and (r - max(g, b)) > 80:
                if x < rx0:
                    rx0 = x
                if x > rx1:
                    rx1 = x
                if y < ry0:
                    ry0 = y
                if y > ry1:
                    ry1 = y
    if rx1 - rx0 < w * 0.5 or ry1 - ry0 < h * 0.5:
        rx0, ry0, rx1, ry1 = 10, 10, w - 10, h - 10
    sx = (rx1 - rx0) / sw
    sy = (ry1 - ry0) / sh

    crops: List[Dict[str, Any]] = []
    if not zones:
        # Pre-border visual review stage: crop 4 overlapping 2x2 high-res tiles across the sheet interior
        iw, ih = rx1 - rx0, ry1 - ry0
        qx, qy = int(iw * 0.55), int(ih * 0.55)
        tiles = [
            ("tl", "Sheet Top-Left", rx0, ry0, rx0 + qx, ry0 + qy),
            ("tr", "Sheet Top-Right", rx1 - qx, ry0, rx1, ry0 + qy),
            ("bl", "Sheet Bottom-Left", rx0, ry1 - qy, rx0 + qx, ry1),
            ("br", "Sheet Bottom-Right", rx1 - qx, ry1 - qy, rx1, ry1),
        ]
        for key, label, px0, py0, px1, py1 in tiles:
            info = _crop_decoded_png(decoded, px0, py0, px1, py1, out_dir / f"sch_tile_{key}.png")
            if info:
                info["tile"] = label
                crops.append(info)
        return crops

    for idx, z in enumerate(zones[:8], 1):
        zx0 = max(0.0, float(z.get("x0", 0)) - pad_units)
        zy0 = max(0.0, float(z.get("y0", 0)) - pad_units)
        zx1 = min(sw, float(z.get("x1", sw)) + pad_units)
        zy1 = min(sh, float(z.get("y1", sh)) + pad_units)
        px0 = int(round(rx0 + zx0 * sx))
        px1 = int(round(rx0 + zx1 * sx))
        # Schematic +Y is UP; image +Y is DOWN
        py0 = int(round(ry1 - zy1 * sy))
        py1 = int(round(ry1 - zy0 * sy))
        info = _crop_decoded_png(decoded, px0, py0, px1, py1, out_dir / f"sch_zone_{idx}.png")
        if info:
            info["zone_index"] = idx
            info["title"] = str(z.get("title", f"Zone {idx}"))
            crops.append(info)
    return crops


def crop_pcb_quadrants(
    png_path: Path,
    out_dir: Path,
    prefix: str = "pcb_2d_zoom",
) -> List[Dict[str, Any]]:
    """Auto-detect the board region in a PCB PNG and crop 4 overlapping high-res 2x2 quadrants."""
    if not png_path.exists():
        return []
    decoded = _decode_png_rgba(png_path.read_bytes())
    if not decoded:
        return []
    w, h, bpp, rows = decoded
    # Sample top-left corner as canvas background color and find tight board bounding box
    bg_r, bg_g, bg_b = rows[0][0], rows[0][1], rows[0][2]
    bx0, by0, bx1, by1 = w, h, 0, 0
    for y in range(0, h, 3):
        row = rows[y]
        for x in range(0, w, 3):
            off = x * bpp
            if (
                abs(row[off] - bg_r) + abs(row[off + 1] - bg_g) + abs(row[off + 2] - bg_b) > 35
            ):
                if x < bx0:
                    bx0 = x
                if x > bx1:
                    bx1 = x
                if y < by0:
                    by0 = y
                if y > by1:
                    by1 = y
    if bx1 - bx0 < 80 or by1 - by0 < 80:
        bx0, by0, bx1, by1 = 0, 0, w, h
    else:
        pad_x = max(16, int((bx1 - bx0) * 0.04))
        pad_y = max(16, int((by1 - by0) * 0.04))
        bx0, by0 = max(0, bx0 - pad_x), max(0, by0 - pad_y)
        bx1, by1 = min(w, bx1 + pad_x), min(h, by1 + pad_y)

    bw, bh = bx1 - bx0, by1 - by0
    # 55% span per quadrant gives a 10% center overlap so central chips/labels are never sliced in half
    qx = int(bw * 0.55)
    qy = int(bh * 0.55)
    tiles = [
        ("tl", "Top-Left", bx0, by0, bx0 + qx, by0 + qy),
        ("tr", "Top-Right", bx1 - qx, by0, bx1, by0 + qy),
        ("bl", "Bottom-Left", bx0, by1 - qy, bx0 + qx, by1),
        ("br", "Bottom-Right", bx1 - qx, by1 - qy, bx1, by1),
    ]
    crops: List[Dict[str, Any]] = []
    for key, label, x0, y0, x1, y1 in tiles:
        info = _crop_decoded_png(decoded, x0, y0, x1, y1, out_dir / f"{prefix}_{key}.png")
        if info:
            info["quadrant"] = label
            crops.append(info)
    return crops


def build_export_mfg_js(project_name: str = "Project", include_project_file: bool = True) -> str:
    """Build JLCEDA Pro JS to export Gerber.zip, BOM_LCSC.csv, PickAndPlace.csv, and optional .epro2 backup in one call."""
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(project_name or "Project")).strip("_") or "Project"
    cfg_json = json.dumps({"name": safe_name, "includeProject": bool(include_project_file)}, ensure_ascii=False)
    return f"""
// Auto-generated by ESP32-Forge scripts/eda_bridge.py (export-mfg)
const cfg = {cfg_json};
const waitReadyBounded = (tid, ms = 3500) => Promise.race([
  eda.dmt_EditorControl.waitForDocumentReady(tid).catch(() => {{}}),
  new Promise(r => setTimeout(r, ms)),
]);
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
if (pcbs && pcbs.length) {{
  const tabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid).catch(() => undefined);
  if (tabId) await waitReadyBounded(tabId, 3500);
}}
const fileToB64 = async (f) => {{
  if (!f || typeof f.arrayBuffer !== 'function') return '';
  const buf = new Uint8Array(await f.arrayBuffer());
  let bin = '';
  for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return btoa(bin);
}};
const errors = [];
let bomCsv = '';
let pnpCsv = '';
let gerberB64 = '';
let projB64 = '';
let projExt = '.epro2';
try {{
  const f = await eda.pcb_ManufactureData.getBomFile(cfg.name + '-BOM', 'csv');
  if (f && typeof f.text === 'function') bomCsv = await f.text();
  else if (typeof f === 'string') bomCsv = f;
}} catch (e) {{ errors.push('BOM: ' + (e && e.message ? e.message : String(e))); }}
try {{
  const f = await eda.pcb_ManufactureData.getPickAndPlaceFile(cfg.name + '-PnP', 'csv');
  if (f && typeof f.text === 'function') pnpCsv = await f.text();
  else if (typeof f === 'string') pnpCsv = f;
}} catch (e) {{ errors.push('PnP: ' + (e && e.message ? e.message : String(e))); }}
try {{
  const f = await eda.pcb_ManufactureData.getGerberFile(cfg.name + '-Gerber');
  gerberB64 = await fileToB64(f);
}} catch (e) {{ errors.push('Gerber: ' + (e && e.message ? e.message : String(e))); }}
if (cfg.includeProject) {{
  try {{
    const f = await eda.sys_FileManager.getProjectFile();
    if (f) {{
      if (f.name && f.name.includes('.')) projExt = '.' + f.name.split('.').pop();
      projB64 = await fileToB64(f);
    }}
  }} catch (e) {{ errors.push('ProjectFile: ' + (e && e.message ? e.message : String(e))); }}
}}
return {{ ok: Boolean(gerberB64 || bomCsv || pnpCsv), name: cfg.name, bomCsv, pnpCsv, gerberB64, projB64, projExt, errors }};
""".strip()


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


def fetch_lcsc_datasheet_info(lcsc_ids: List[str], timeout: int = 10) -> Dict[str, Any]:
    """Zero-dependency parallel 0.5s LCSC datasheet & electrical parameter lookup via wmsc.lcsc.com."""
    import concurrent.futures
    import urllib.request

    cleaned: List[str] = []
    for raw in lcsc_ids:
        for tok in str(raw or "").replace(",", " ").split():
            c = tok.strip().upper()
            if c and c not in cleaned:
                cleaned.append(c)

    def _fetch_one(code: str) -> Dict[str, Any]:
        url = f"https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={code}"
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ESP32-Forge/1.9"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            r = data.get("result")
            if not isinstance(r, dict) or not r.get("productCode"):
                return {
                    "lcsc": code,
                    "found": False,
                    "error": "Not indexed on LCSC global API (may be CN-only szlcsc part); use `eda_bridge.py search-parts` + `inspect-parts`.",
                }
            params: Dict[str, str] = {}
            for pv in (r.get("paramVOList") or []):
                if isinstance(pv, dict):
                    k = str(pv.get("paramNameEn") or pv.get("paramName") or "").strip()
                    v = str(pv.get("paramValueEn") or pv.get("paramValue") or "").strip()
                    if k and v:
                        params[k] = v
            pkg = str(r.get("encapStandard") or "").strip()
            model = str(r.get("productModel") or "").strip()
            warnings: List[str] = []
            pkg_u = pkg.upper()
            if any(tok in pkg_u for tok in ("0.35", "0.4", "QFN-104", "BGA", "WLCSP", "CSP")):
                warnings.append(
                    f"Ultra-fine package '{pkg}': use 6-layer JLCPCB process (4mil trace / 8-14mil Via-in-Pad) or prefer 1.27mm module."
                )
            if "ESP32-P4" in model.upper():
                warnings.append(
                    "ESP32-P4 bare chip: VDD_HP requires external ~1.15V DCDC (via EN_DCDC/FB_DCDC) and VDD_MIPI_DPHY requires 2.25-2.75V (typ 2.5V); NEVER tie either to +3V3!"
                )
            return {
                "lcsc": str(r.get("productCode") or code),
                "found": True,
                "model": model,
                "brand": str(r.get("brandNameEn") or r.get("brandName") or "").strip(),
                "package": pkg,
                "stock": r.get("stockNumber"),
                "datasheet_pdf": str(r.get("pdfUrl") or "").strip(),
                "product_url": f"https://www.lcsc.com/product-detail/{code}.html",
                "description": str(r.get("productIntroEn") or r.get("productDescEn") or "").strip()[:280],
                "params": params,
                "warnings": warnings,
            }
        except Exception as exc:
            return {"lcsc": code, "found": False, "error": str(exc)}

    results: List[Dict[str, Any]] = []
    if cleaned:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(cleaned))) as ex:
            results = list(ex.map(_fetch_one, cleaned))
    found_cnt = sum(1 for item in results if item.get("found"))
    return {
        "ok": found_cnt > 0,
        "queried": len(cleaned),
        "found_count": found_cnt,
        "items": results,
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

    p_audit = sub.add_parser("audit-live", help="Zero-JS built-in native ERC/DRC check + PNG preview & high-res zone/quadrant crops")
    p_audit.add_argument("--session", required=True)
    p_audit.add_argument("--kind", choices=["sch", "pcb"], required=True)
    p_audit.add_argument("--stage", choices=["auto", "place", "layout", "routed"], default="auto", help="Visual audit stage: sch 'place' (pre-wire visual gate, skips ERC), pcb 'layout' (pre-route visual gate), or 'routed'")
    p_audit.add_argument("--out-dir", required=True, help="Directory to save JSON report, full PNG preview and high-res zoomed crops")

    p_sp = sub.add_parser("search-parts", help="Zero-JS batch search in JLCEDA Official System Library (uid='lcsc' ONLY)")
    p_sp.add_argument("--session", required=True)
    p_sp.add_argument("--queries", nargs="+", required=True, help="One or more part keywords or C-numbers (up to 100)")
    p_sp.add_argument("--limit", type=int, default=3, help="Max candidates per query (default: 3)")
    p_sp.add_argument("--basic-only", action="store_true", help="Filter for JLCPCB SMT Basic library parts")

    p_ip = sub.add_parser("inspect-parts", help="Fast 3-tier LCSC symbol pinout + real footprint_mm introspection (SQLite L1 -> parallel jlcsearch L2 -> optional EDA L3)")
    p_ip.add_argument("--parts", nargs="+", required=True, help="LCSC C-numbers, catalog aliases, or keywords")
    p_ip.add_argument("--session", help="Optional live JLCEDA session UUID to resolve unknown keywords via official library")
    p_ip.add_argument("--no-net", action="store_true", help="Offline mode (local SQLite cache only)")
    p_ip.add_argument("--refresh", action="store_true", help="Force refresh from network even if cached")
    p_ip.add_argument("--db", help="Optional override SQLite cache path")

    p_li = sub.add_parser("lcsc-info", help="Fast ~0.5s parallel LCSC datasheet PDF URL + electrical parameters lookup (no API key, no EDA session needed)")
    p_li.add_argument("--lcsc", nargs="+", required=True, help="One or more LCSC C-numbers (e.g. C2913202 C311983 C962342)")
    p_li.add_argument("--timeout", type=int, default=10, help="Per-request HTTP timeout in seconds (default: 10)")

    p_sb = sub.add_parser("session-bind", help="Safely bind to a dedicated EDA session by project name/path (prevents multi-project session hijacking)")
    p_sb.add_argument("--match", required=True, help="Substring of target project title or .eprj3 path")
    p_sb.add_argument("--open-path", help="Optional .eprj3 path to open in a dedicated window if no session matches")
    p_sb.add_argument("--headless", action="store_true", help="Open dedicated window in headless mode when using --open-path")

    p_cp = sub.add_parser("create-project", help="One-shot zero-JS project creation + reload-safe open + unique Board1 & Schematic1 init (online & half-offline)")
    p_cp.add_argument("--session", help="Live JLCEDA session UUID (omit when using --new-session or --dry-run)")
    p_cp.add_argument("--new-session", action="store_true", help="Automatically launch an isolated headless JLCEDA session without touching existing GUI windows")
    p_cp.add_argument("--name", required=True, help="Project friendly name (e.g. 'ESP32-CyberTank')")
    p_cp.add_argument("--slug", help="Optional ASCII slug (a-zA-Z0-9-)")
    p_cp.add_argument("--description", default="", help="Optional project description")
    p_cp.add_argument("--dry-run", action="store_true", help="Print the JS plan without invoking EDA")

    p_em = sub.add_parser("export-mfg", help="Zero-JS 1-command export of Gerber.zip, BOM_LCSC.csv, PickAndPlace.csv, and .epro2 project backup")
    p_em.add_argument("--session", help="Live JLCEDA session UUID (omit with --dry-run)")
    p_em.add_argument("--out-dir", required=True, help="Directory to save manufacturing files (e.g. hardware/manufacturing)")
    p_em.add_argument("--name", default="Project", help="Base project name for exported archive filenames")
    p_em.add_argument("--skip-project-file", action="store_true", help="Skip exporting .epro2 project archive")
    p_em.add_argument("--timeout", type=int, default=300000, help="Invoke timeout in ms (default: 300000)")
    p_em.add_argument("--dry-run", help="Write generated JS to this path without invoking EDA")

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
        stage = getattr(args, "stage", "auto")
        if args.kind == "sch" and stage == "place":
            # Pre-wire placement visual gate: skip ERC so weak models never panic before wires are drawn!
            js = BUILTIN_AUDIT_SCH_JS.replace(
                "const ercPassed = await eda.sch_Drc.check(true, false, false);\nconst ercDetails = await eda.sch_Drc.check(true, false, true);",
                "const ercPassed = true;\nconst ercDetails = [];",
            )
        else:
            js = BUILTIN_AUDIT_SCH_JS if args.kind == "sch" else BUILTIN_AUDIT_PCB_JS
        audit_timeout = 120000 if args.kind == "pcb" else 90000
        res = invoke_js_body(args.session, js, timeout_ms=audit_timeout)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            out_dir = Path(args.out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            png_b64 = val.pop("pngBase64", "")
            png2d_b64 = val.pop("png2dBase64", "")
            if args.kind == "sch" and stage == "place":
                val["stage"] = "place"
                val["ercSkipped"] = True
                png_name = "sch_layout_preview.png"
                rep_name = "live_sch_place_audit.json"
            elif args.kind == "sch":
                png_name = "schematic_preview.png"
                rep_name = "live_sch_audit.json"
            elif stage == "layout":
                png_name = "pcb_layout_preview.png"
                rep_name = "live_pcb_layout_audit.json"
            else:
                png_name = "pcb_preview.png"
                rep_name = "live_pcb_audit.json"
            png_path = out_dir / png_name
            page_previews: List[str] = []
            if png_b64:
                raw_png = base64.b64decode(png_b64)
                if args.kind == "sch":
                    pg_prefix = "sch_layout_page" if stage == "place" else "schematic_page"
                    saved_primary, page_previews = write_sch_png_or_zip(
                        raw_png,
                        out_dir,
                        primary_name=png_name,
                        page_prefix=pg_prefix,
                        active_page_index=int(val.get("activePageIndex") or 1),
                    )
                    if saved_primary is not None:
                        png_path = saved_primary
                else:
                    png_path.write_bytes(raw_png)
            preview_2d = None
            p2d_path = None
            if png2d_b64 and args.kind == "pcb":
                p2d_name = "pcb_layout_2d.png" if stage == "layout" else "pcb_2d_preview.png"
                p2d_path = out_dir / p2d_name
                p2d_path.write_bytes(base64.b64decode(png2d_b64))
                preview_2d = str(p2d_path)
            zone_crops: List[Dict[str, Any]] = []
            pcb_zoom_crops: List[Dict[str, Any]] = []
            if args.kind == "sch" and png_b64:
                zone_crops = crop_schematic_zones(
                    png_path,
                    val.get("zones") or [],
                    str(val.get("sheetSize") or "A4"),
                    out_dir,
                )
            elif args.kind == "pcb":
                crop_src = p2d_path if (p2d_path and p2d_path.exists()) else (png_path if png_b64 else None)
                if crop_src is not None:
                    crop_prefix = "pcb_layout_zoom" if stage == "layout" else "pcb_2d_zoom"
                    pcb_zoom_crops = crop_pcb_quadrants(crop_src, out_dir, prefix=crop_prefix)
            (out_dir / rep_name).write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            out_obj: Dict[str, Any] = {
                "ok": True,
                "report": str(out_dir / rep_name),
                "preview": str(png_path) if png_b64 else None,
                "visual_review_required": True,
                "summary": val,
            }
            if preview_2d:
                out_obj["preview_2d"] = preview_2d
            if len(page_previews) > 1:
                out_obj["page_previews"] = page_previews
            if zone_crops:
                out_obj["zone_crops"] = zone_crops
            if pcb_zoom_crops:
                out_obj["pcb_zoom_crops"] = pcb_zoom_crops
            # Auto-attach decision-tree diagnosis whenever native electrical ERC/DRC reports any real issue (0.01s, eliminates blind debugging!)
            sch_elec_err = int(val.get("electricalErcCount", val.get("ercCount") or 0))
            if args.kind == "sch" and val.get("electricalErcPassed") and int(val.get("ercCount") or 0) > 0:
                out_obj["ready_for_pcb"] = True
                out_obj["erc_note"] = "Electrical ERC = 0 (only benign JLCEDA ATTRMATCHCODE / NETOBJECTONGRID hints remain). Proceed straight to PCB without reworking schematic!"
            if (args.kind == "sch" and sch_elec_err > 0) or (
                args.kind == "pcb" and int(val.get("drcCount") or 0) > 0
            ):
                try:
                    from troubleshoot_tree import diagnose_audit_report as _diag_report  # noqa: E402

                    out_obj["auto_diagnosis"] = _diag_report(val)
                except Exception:
                    pass
            if args.kind == "sch":
                if stage == "place":
                    out_obj["pre_wire_visual_gate"] = True
                    out_obj["visual_checklist"] = [
                        "1. PRE-WIRE PLACEMENT VISUAL GATE: inspect sch_layout_preview.png AND all 4 sch_tile_*.png BEFORE drawing any wires!",
                        "2. Check functional grouping, left->right signal flow, pin alignment (R->LED straight lines) and generous spacing between parts.",
                        "3. Batch-move any functional group cleanly with `sch_builder.py move-group --blueprint sch_blueprint.json --group <name> --dx ... --dy ... --pins-out pins.json` (or `sch_placer.py align/distribute`).",
                        "4. Verify ZERO overlong part display names collide with neighbors.",
                        "5. ONLY AFTER component placement is spotless, run `sch_builder.py wire --no-zones`, adjust any stub wire lengths (`--stub-len` / `adjust-wire`), and finish with `draw-zones`!",
                    ]
                elif not (val.get("zones") or []):
                    out_obj["pre_border_visual_gate"] = True
                    out_obj["visual_checklist"] = [
                        "1. PRE-BORDER VISUAL GATE: inspect schematic_preview.png AND all 4 sch_tile_*.png close-ups BEFORE drawing blue zone borders!",
                        "2. Check wire/label cleanliness; if any stub is too short or too long, resize it with `sch_builder.py adjust-wire --net <NET> --delta <+/-mil>`.",
                        "3. If any functional block is crowded or misaligned, batch-move it with `sch_builder.py move-group --blueprint sch_blueprint.json --group <name> --dx ... --dy ...`.",
                        "4. Verify Power/GND flags and NetLabels have clean breathing room (no text on wires).",
                        "5. ONLY AFTER visual layout & wiring are spotless, run `sch_builder.py draw-zones --blueprint sch_blueprint.json --session <UUID>` to auto-fit crisp blue borders + titles!",
                    ]
                else:
                    out_obj["visual_checklist"] = [
                        "1. Open schematic_preview.png AND every sch_zone_*.png close-up before moving to PCB.",
                        "2. Verify ZERO overlong part names/values collide with neighbor parts, pins, or wires.",
                        "3. Verify ZERO components/designators/flags collide with blue zone borders or section titles.",
                        "4. Verify Power/GND flags and NetLabels have clean breathing room (use `sch_builder.py adjust-wire` if any stub needs extending/shortening).",
                        "5. If any zone looks crowded or uneven, batch-move with `sch_builder.py move-group` and refresh borders via `sch_builder.py draw-zones`.",
                    ]
            elif stage == "layout":
                out_obj["visual_checklist"] = [
                    "1. PRE-ROUTE VISUAL GATE: inspect pcb_layout_preview.png, pcb_layout_2d.png & all 4 pcb_layout_zoom_*.png BEFORE running pcb_router.py!",
                    "2. Verify connectors/switches (USB-C, PH2.0, slide switch) sit on board edges facing outward with ZERO parts inside shells (fix via `pcb_placer.py snap-edge`).",
                    "3. Verify decoupling caps sit immediately next to IC power pins, crystals next to MCU, and ratlines flow cleanly without long crossovers (auto-clean via `pcb_placer.py auto`).",
                    "4. Verify board outline is compact, arrays/rings align cleanly (`pcb_placer.py align` / `ring` / `move-group`), with clean M2.5 mounting-hole & antenna keepout margins.",
                    "5. Re-apply any placement tweak in ~3s via `pcb_builder.py layout --skip-import` and re-check visually BEFORE routing!",
                ]
            else:
                out_obj["visual_checklist"] = [
                    "1. POST-ROUTE VISUAL GATE: inspect pcb_preview.png, pcb_2d_preview.png & all 4 pcb_2d_zoom_*.png before delivery!",
                    "2. Verify ZERO silkscreen designators overlap pads, vias, component bodies, or board edge.",
                    "3. Verify 45-deg tracks, power width, solid pours, zero acute angles, and clean antenna keepout.",
                    "4. Verify polarity dots/cathode markers & connector overhangs match real physical assembly.",
                    "5. Fix any visual flaw before exporting Gerber/BOM/CPL or claiming completion.",
                ]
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
    if args.cmd == "inspect-parts":
        from parts_cache import inspect_parts as _inspect_parts  # noqa: E402

        res = _inspect_parts(
            args.parts,
            session_id=args.session,
            use_network=not args.no_net,
            refresh=args.refresh,
            db_path=args.db,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "lcsc-info":
        res = fetch_lcsc_datasheet_info(args.lcsc, timeout=args.timeout)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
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
    if args.cmd == "export-mfg":
        js = build_export_mfg_js(args.name, include_project_file=not args.skip_project_file)
        if args.dry_run:
            Path(args.dry_run).write_text(js + "\n", encoding="utf-8")
            print(json.dumps({"ok": True, "dry_run": args.dry_run, "name": args.name}, ensure_ascii=False, indent=2))
            return 0
        if not args.session:
            print(json.dumps({"ok": False, "error": "--session is required unless --dry-run is set"}))
            return 2
        res = invoke_js_body(args.session, js, timeout_ms=args.timeout)
        val = (res.get("parsed") or {}).get("value") if isinstance(res.get("parsed"), dict) else None
        if res.get("ok") and isinstance(val, dict):
            out_dir = Path(args.out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            written: Dict[str, Any] = {}
            bom_csv = val.get("bomCsv") or ""
            pnp_csv = val.get("pnpCsv") or ""
            gerber_b64 = val.get("gerberB64") or ""
            proj_b64 = val.get("projB64") or ""
            if bom_csv:
                p = out_dir / "BOM_LCSC.csv"
                p.write_text(bom_csv, encoding="utf-8-sig")
                written["bom"] = {"path": str(p), "bytes": p.stat().st_size}
            if pnp_csv:
                p = out_dir / "PickAndPlace.csv"
                p.write_text(pnp_csv, encoding="utf-8-sig")
                written["pnp"] = {"path": str(p), "bytes": p.stat().st_size}
            if gerber_b64:
                p = out_dir / "Gerber.zip"
                p.write_bytes(base64.b64decode(gerber_b64))
                written["gerber"] = {"path": str(p), "bytes": p.stat().st_size}
            if proj_b64:
                ext = str(val.get("projExt") or ".epro2")
                p = out_dir / f"{val.get('name', args.name)}{ext}"
                p.write_bytes(base64.b64decode(proj_b64))
                written["project_backup"] = {"path": str(p), "bytes": p.stat().st_size}
            ok_exp = bool(written.get("gerber") and written.get("bom") and written.get("pnp"))
            print(json.dumps({"ok": ok_exp, "out_dir": str(out_dir), "files": written, "errors": val.get("errors", [])}, ensure_ascii=False, indent=2))
            return 0 if ok_exp else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1
    if args.cmd == "create-project":
        res = create_and_open_project(
            args.session,
            args.name,
            project_slug=args.slug,
            description=args.description,
            new_session=bool(args.new_session),
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
