#!/usr/bin/env python3
"""Decision-Tree Troubleshooting Lookup & Auto-Diagnosis Engine for ESP32-Forge (v1.7.2).

Turns JLCEDA Pro's cryptic ERC/DRC codes (SHOWDANDLING, FLAGTONET, GLOBALNETSHORTED,
ATTRMATCHCODE, OBJECTOUTSIDESHEET, Clearance, AnnularRing, Unrouted, SilkToPad, etc.)
and hardware sign-off pitfalls into a 0.01s structured decision tree with exact 1-step fix commands!

Usage:
  python scripts/troubleshoot_tree.py tree
  python scripts/troubleshoot_tree.py query --code SHOWDANDLING FLAGTONET
  python scripts/troubleshoot_tree.py diagnose --report hardware/reports/live_sch_audit.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional


TROUBLESHOOT_NODES: List[Dict[str, Any]] = [
    # --- [0] BOOT ---
    {
        "id": "BOOT-01",
        "branch": "BOOT",
        "codes": ["CREATEPROJECT_UNDEFINED", "CREATEPROJECT", "HEADLESS_INIT"],
        "title": "createProject returned undefined on new headless session",
        "cause": "Freshly launched `lceda-pro open --headless true` needs ~2s for cloud auth/team warmup, or project name contains `_` / collides with an existing cloud project.",
        "fix_steps": [
            "Use `eda_bridge.py create-project --new-session --name \"<ASCII-Name>\"` (v1.7.1+ includes 2s warmup + 4x 1.5s backoff + hyphen sanitization).",
            "Do NOT manually inspect `lceda-pro --help` or reuse the user's active GUI session.",
        ],
        "fix_cmd": "python <S>/scripts/eda_bridge.py create-project --new-session --name \"MyBoard\"",
    },
    {
        "id": "BOOT-02",
        "branch": "BOOT",
        "codes": ["SESSION_HIJACK", "WRONG_PROJECT"],
        "title": "Wrong JLCEDA project modified (multi-window session hijack)",
        "cause": "Reused session-list[0] which belonged to another open GUI project.",
        "fix_steps": [
            "For new projects always pass `--new-session`.",
            "For existing projects bind strictly via `eda_bridge.py session-bind --match <project_name>`.",
        ],
        "fix_cmd": "python <S>/scripts/eda_bridge.py session-bind --match \"<ProjectName>\"",
    },
    {
        "id": "BOOT-03",
        "branch": "BOOT",
        "codes": ["LCSC_MISSING", "PSEUDO_C99", "DEVICE_NOT_FOUND"],
        "title": "Part missing from JLCEDA Official System Library or pseudo C99xxxxxx returned",
        "cause": "Part ID is unlisted/discontinued or searched via community library instead of `uid:'lcsc'`.",
        "fix_steps": [
            "Query local SQLite cache first (`parts_cache.py search`), or use `eda_bridge.py search-parts` with short parametric queries (`\"10uF 25V 0805 basic\"`).",
            "Replace missing specialty parts (e.g. C118193) with verified official-library alternatives (`hdr_1x2` C492401).",
        ],
        "fix_cmd": "python <S>/scripts/parts_cache.py search --q \"<value package>\" --basic-only",
    },
    # --- [1] SCH-ERC ---
    {
        "id": "SCH-ERC-01",
        "branch": "SCH-ERC",
        "codes": ["SHOWDANDLING", "DANGLING", "DANGLING_WIRE", "OPEN_WIRE"],
        "title": "SHOWDANDLING: Dangling wire / anonymous net ($1Nxx/$2Nxx) not touching pin",
        "cause": "1) Component was moved (`reposition`/`move-group`) but `wire` ran with a STALE `pins.json`; 2) Wrong pin number in circuit.json (e.g. Type-C C165948 shell pins are `1..4`, NOT `EH1..EH4`); 3) Off-grid stub.",
        "fix_steps": [
            "Refresh live pin coordinates FIRST via `sch_builder.py reposition --blueprint <page.json> --page-index N --pins-out pins_N.json` (takes ~3s, zero re-fetch).",
            "Check `unresolved` from `sch_builder.py wire` output and fix any mismatched pin numbers against `pins_N.json`.",
            "Re-run `sch_builder.py wire --blueprint <page.json> --pins pins_N.json --session <UUID> --no-zones --auto-nc`.",
        ],
        "fix_cmd": "python <S>/scripts/sch_builder.py reposition --blueprint <page.json> --session <UUID> --page-index N --pins-out pins_N.json",
    },
    {
        "id": "SCH-ERC-02",
        "branch": "SCH-ERC",
        "codes": ["FLAGTONET", "ORPHAN_FLAG", "NETFLAG_UNCONNECTED"],
        "title": "FLAGTONET: Power/GND NetFlag floating off wire or pin endpoint",
        "cause": "1) Multi-pin ICs (W5500/ESP32) stacking Ground flags vertically on same side (fixed in v1.7.4 via compact 20-mil NetLabels); 2) Stale NetFlags left after repositioning without clearing wires, or `wire` used stale `pins.json`.",
        "fix_steps": [
            "NEVER hand-write custom `compact_layout.py` scripts or re-split pages after wiring!",
            "For local visual adjustments use 3s batch move `sch_builder.py move-group --refs ... --dx/--dy --pins-out pins_N.json`.",
            "Or refresh pins via `sch_builder.py reposition --pins-out pins_N.json` (auto-clears stale wires/flags) and re-run `sch_builder.py wire --no-zones --auto-nc`.",
        ],
        "fix_cmd": "python <S>/scripts/sch_builder.py wire --blueprint <page.json> --pins pins_N.json --session <UUID> --no-zones --auto-nc",
    },
    {
        "id": "SCH-ERC-03",
        "branch": "SCH-ERC",
        "codes": ["GLOBALNETSHORTED", "NET_SHORT", "SHORT_CIRCUIT"],
        "title": "GLOBALNETSHORTED: Two distinct nets shorted together",
        "cause": "1) A pin in intent.json/circuit.json was mistakenly assigned to two conflicting power/signal nets (e.g. +3V3 and GND bridged on a sensor/LDO); 2) Direct wire sliced across an IC/connector pin column; 3) Two different net labels (e.g. GND + ISO_GND) placed on the same wire.",
        "fix_steps": [
            "Check `samples` in this diagnosis (or `erc_sample` in forge_run output) to see the EXACT shorted net pair & component pin — fix the net typo in `intent.json`/`circuit.json` FIRST (NEVER shrink `--max-per-page` or repaginate!).",
            "Use `sch_builder.py wire` (built-in `_safe_orthogonal_wire` detours around pin columns and auto-demotes risky spans to `cross_labels`).",
            "Verify isolated grounds (`GND` vs `ISO_GND`) are NEVER merged onto one net; bridge AGND/DGND only through a 0R resistor or bead.",
        ],
        "fix_cmd": "Inspect `samples` to fix the shorted pin net in intent.json/circuit.json, then re-run `forge_run.py --stage sch`.",
    },
    {
        "id": "SCH-ERC-04",
        "branch": "SCH-ERC",
        "codes": ["OBJECTOUTSIDESHEET", "OUT_OF_SHEET", "OUT_OF_BOUNDS"],
        "title": "OBJECTOUTSIDESHEET: Component, wire, or flag outside red sheet frame",
        "cause": "Component placed too close to sheet left/top border (multi-pin IC `x < 160`) or too many parts crammed onto an A4 sheet.",
        "fix_steps": [
            "Upgrade to A3 (`sheet_size: 'A3'`), run `sch_placer.py auto` (v1.7.4 enforces IC left margin >= 160), or shift locally with `sch_builder.py move-group --refs <U*> --dx 60 --dy 0 --pins-out pins.json`.",
        ],
        "fix_cmd": "python <S>/scripts/sch_placer.py auto --blueprint <page.json> --pins pins.json --out <page.json>",
    },
    {
        "id": "SCH-ERC-05",
        "branch": "SCH-ERC",
        "codes": ["UNCONNECTED", "UNCONNECTED_PIN", "SINGLE_PIN", "FLOATING_PIN", "SINGLE_CONNECTION"],
        "title": "Unconnected IC pin or single-pin isolated net",
        "cause": "Unused IC/connector pins lack No-Connect (NC) markers, or a cross-sheet net name has a typo between Page 1 and Page 2.",
        "fix_steps": [
            "Pass `--auto-nc` to `sch_builder.py wire` to auto-mark all genuinely unused multi-pin IC/connector pins as NC.",
            "Verify cross-sheet net names use identical ASCII spelling across pages (no Chinese characters or spaces).",
        ],
        "fix_cmd": "python <S>/scripts/sch_builder.py wire --blueprint <page.json> --pins pins_N.json --session <UUID> --no-zones --auto-nc",
    },
    {
        "id": "SCH-ERC-06",
        "branch": "SCH-ERC",
        "codes": ["ATTRMATCHCODE", "NETOBJECTONGRID", "DUPLICATEDESIGNATOR", "DUP_REF"],
        "title": "ATTRMATCHCODE / NETOBJECTONGRID / Duplicate Designator warning",
        "cause": "Component designator prefix differs from library attribute (ATTRMATCHCODE), or a 0603 LED/connector symbol pin sits on a half-grid (NETOBJECTONGRID), or duplicate refdes exists across sheets.",
        "fix_steps": [
            "If `electricalErcPassed: true` (warnings are strictly ATTRMATCHCODE / NETOBJECTONGRID), proceed directly to PCB — zero netlist impact!",
            "Use standard indexed designators (`J1`, `J2`, `LED1`, `U1`) unique across all pages rather than long underscore refdes like `J_UART`.",
        ],
        "fix_cmd": "Verify `electricalErcPassed: true` in live_sch_audit.json; if true, skip schematic rework and run `forge_run.py --stage pcb`.",
    },
    # --- [2] PCB-LAY ---
    {
        "id": "PCB-LAY-01",
        "branch": "PCB-LAY",
        "codes": ["BOARD_TOO_SPARSE", "OVERSIZED_PCB"],
        "title": "PCB board outline is oversized and mostly empty (<25% utilization)",
        "cause": "LLM guessed a huge fixed `width_mm`/`height_mm` (e.g. 95x75mm) instead of computing compact size from real footprint areas.",
        "fix_steps": [
            "Omit `width_mm`/`height_mm` in `circuit.json`, and run `pcb_placer.py auto --shrink-wrap` after first `layout` to auto-compact to 35-50% (2L) or 45-62% (4L).",
        ],
        "fix_cmd": "python <S>/scripts/pcb_placer.py auto --blueprint hardware/pcb_blueprint.json --pads hardware/pcb_pads.json --shrink-wrap --out hardware/pcb_blueprint.json",
    },
    {
        "id": "PCB-LAY-02",
        "branch": "PCB-LAY",
        "codes": ["BODY_OVERLAP", "COMPONENT_OVERLAP"],
        "title": "PCB component physical bodies or pad envelopes overlap",
        "cause": "Initial placement coordinates overlapped real LCSC footprint envelopes.",
        "fix_steps": [
            "Run `pcb_placer.py auto` (0.1s) and re-apply in 3s via `pcb_builder.py layout --skip-import`.",
        ],
        "fix_cmd": "python <S>/scripts/pcb_placer.py auto --blueprint hardware/pcb_blueprint.json --pads hardware/pcb_pads.json --out hardware/pcb_blueprint.json",
    },
    {
        "id": "PCB-LAY-03",
        "branch": "PCB-LAY",
        "codes": ["EDGE_RECESSED", "CONNECTOR_INWARD"],
        "title": "USB-C / RJ45 / switch recessed inside board or facing inward",
        "cause": "Connector not aligned to board edge using real `pad_bbox_mil`.",
        "fix_steps": [
            "Run `pcb_placer.py snap-edge --ref <J1> --edge <bottom|left|right|top> --overhang-mm 0.6`.",
        ],
        "fix_cmd": "python <S>/scripts/pcb_placer.py snap-edge --blueprint hardware/pcb_blueprint.json --pads hardware/pcb_pads.json --ref J1 --edge bottom --overhang-mm 0.6",
    },
    # --- [3] PCB-DRC ---
    {
        "id": "PCB-DRC-01",
        "branch": "PCB-DRC",
        "codes": ["UNROUTED", "RATLINE", "UNCONNECTED_NET", "INCOMPLETE_NET"],
        "title": "Unrouted ratlines remaining after PCB routing",
        "cause": "Fine-pitch IC (W5500 LQFP-48 / Type-C 16P) choked by tight neighbors, or 2-layer routing congestion.",
        "fix_steps": [
            "Switch complex/high-speed boards to 4 layers (`--layers 4`, solid Inner1 GND + Inner2 PWR).",
            "NEVER hand-write `_stitch*.py` scripts to patch `route_plan.json` in a loop! Instead, use `pcb_placer.py move-group` to nudge crowded Type-C neighbors (C4/D4) 3mm away OR rotate fine-pitch LQFP-48 IC (W5500) by 90° (`rot=90`), then re-run `layout --skip-import` + `pcb_router.py`.",
        ],
        "fix_cmd": "python <S>/scripts/pcb_router.py --pads hardware/pcb_pads.json --out hardware/route_plan.json --layers 4",
    },
    {
        "id": "PCB-DRC-02",
        "branch": "PCB-DRC",
        "codes": ["CLEARANCE", "COPPER_CLEARANCE", "OUTLINE_CLEARANCE", "TRACK_CLEARANCE"],
        "title": "Clearance violation (track/pad to pour or board outline)",
        "cause": "Copper sits <0.3mm from board edge, Type-C shell slot lacks keepout, or pours were not rebuilt after trace edits.",
        "fix_steps": [
            "Keep tracks >= 0.4mm inside board outline and re-run `pcb_builder.py apply-route` to rebuild pours cleanly.",
        ],
        "fix_cmd": "python <S>/scripts/pcb_builder.py apply-route --plan hardware/route_plan.json --session <UUID>",
    },
    {
        "id": "PCB-DRC-03",
        "branch": "PCB-DRC",
        "codes": ["ANNULAR_RING", "ANNULARRING", "HOLE_TO_HOLE", "DRILL_CLEARANCE"],
        "title": "Annular ring too narrow or hole-to-hole spacing violation",
        "cause": "Via outer/inner diameter below JLCPCB floor (24/12mil), or via placed too close to thru-hole / Type-C shell slot.",
        "fix_steps": [
            "Keep standard vias at 24mil outer / 12mil drill and enforce >= 12mil keepout around Type-C shell slot pads.",
        ],
        "fix_cmd": "python <S>/scripts/pcb_router.py --pads hardware/pcb_pads.json --out hardware/route_plan.json",
    },
    {
        "id": "PCB-DRC-04",
        "branch": "PCB-DRC",
        "codes": ["INTERNAL_PLANE", "PAD_TO_PLANE", "GND_CARVING", "PCB-Q11"],
        "title": "4-layer internal plane clearance / island / GND carving violation",
        "cause": "Signal traces routed on Inner1/Inner2 carved the solid GND/PWR plane.",
        "fix_steps": [
            "Route signals strictly on L1/L2 (`pcb_router.py --layers 4`) and keep Inner1(L15)=GND, Inner2(L16)=PWR solid.",
        ],
        "fix_cmd": "python <S>/scripts/pcb_router.py --pads hardware/pcb_pads.json --out hardware/route_plan.json --layers 4",
    },
    {
        "id": "PCB-DRC-05",
        "branch": "PCB-DRC",
        "codes": ["SILK_TO_PAD", "SILKSCREEN", "TEXT_OVERLAP", "SILK_OVERLAP"],
        "title": "Silkscreen overlaps pads, vias, component white outlines, or other text",
        "cause": "Default component designators landed on copper pads or white silk outlines.",
        "fix_steps": [
            "Run the deterministic 2D bitmap occupancy grid silkscreen engine (`pcb_silkscreen.py fix`) — NEVER tweak silkscreen by hand!",
        ],
        "fix_cmd": "python <S>/scripts/pcb_silkscreen.py fix --session <UUID> --out hardware/reports/silkscreen_report.json",
    },
    {
        "id": "PCB-DRC-06",
        "branch": "PCB-DRC",
        "codes": ["NETLIST ERROR", "NETLIST_ERROR", "NETLIST_MISMATCH", "UNIQUE_ID_MISMATCH", "IMPORT_CHANGES"],
        "title": "Netlist Error: Schematic<->PCB Unique ID mismatch (GUI prompts 'Remove Cxx / Add Cxx')",
        "cause": "1) Schematic page name contains `/` or `\\` (e.g. `P3_惯性/气压/湿度传感`), causing JLCEDA Pro `importChanges()` to treat `/` as a hierarchical sheet separator and synthesize `UNIQUE*` PCB IDs that never match schematic `gge*` IDs! 2) Or re-running `sch_builder.py place` recreated schematic Unique IDs while PCB refreshed with `--skip-import`.",
        "fix_steps": [
            "Do NOT click 'Apply Changes' blindly in the JLCEDA GUI (it drops recreated components off-board and breaks placement/tracks).",
            "Remove any `/` or `\\` from schematic page names (`sch_placer.py`/`sch_builder.py`/`pcb_builder.py` now auto-sanitize them to `_`).",
            "Run `forge_run.py --stage reroute --project . --session <UUID>` (auto-sanitizes page names, drops `--skip-import` to sync real `gge*` Unique IDs, restores exact `pcb_blueprint.json` coords without `pcb_placer auto`, then re-applies tracks & pours to DRC=0).",
        ],
        "fix_cmd": "python <S>/scripts/forge_run.py --stage reroute --project . --session <UUID>",
    },
    # --- [4] HW-SIGN ---
    {
        "id": "HW-SIGN-01",
        "branch": "HW-SIGN",
        "codes": ["BUCK_24V", "TPS54302", "MP1584"],
        "title": "24V->5V Industrial Buck sign-off checklist",
        "cause": "Industrial 24V rails have surge/reverse-polarity spikes and hot-loop EMI.",
        "fix_steps": [
            "Verify SMBJ24A TVS + SS54 reverse-polarity diode + 10uF/50V MLCC right on VIN/GND.",
            "Verify TPS54302 5V feedback divider is 100k + 13.3k (C25952 -> 5.08V, NOT 15k), and keep FB trace away from SW inductor.",
        ],
        "fix_cmd": "Use verified block `buck_24v_5v` from `scripts/subcircuits.py`.",
    },
    {
        "id": "HW-SIGN-02",
        "branch": "HW-SIGN",
        "codes": ["RS485_ISO", "CA-IS3082", "B0505S"],
        "title": "Isolated RS485 creepage & termination sign-off checklist",
        "cause": "Ground loops or missing galvanic gap destroy isolation.",
        "fix_steps": [
            "Maintain >= 2-4mm copper-free isolation moat between `GND` and `ISO_GND` across ALL 4 layers (only B0505S & CA-IS3082WX bridge the gap).",
            "Include switchable 120R terminator (`hdr_1x2` C492401) and asymmetric RS485 TVS `PSM712` (C2905652).",
        ],
        "fix_cmd": "Use verified block `rs485_iso` from `scripts/subcircuits.py`.",
    },
    {
        "id": "HW-SIGN-03",
        "branch": "HW-SIGN",
        "codes": ["W5500", "HR911105A", "ETHERNET"],
        "title": "W5500 + HR911105A 100M Ethernet sign-off checklist",
        "cause": "Wrong TOCAP/PMODE/EXRES1 wiring or long uncoupled TX/RX/25MHz traces break Ethernet link.",
        "fix_steps": [
            "Pin 20 (TOCAP) -> 4.7uF to GND (NEVER direct GND!); Pin 29 -> GND; Pin 43/44/45 (PMODE) -> 3V3; Pin 10 (EXRES1) -> 12.4k 1% (C22865) to GND.",
            "Place 4x 49.9R 1% (C160046) termination + 25MHz crystal immediately next to W5500 Pin 30/31; keep TX/RX diff pairs short & parallel.",
        ],
        "fix_cmd": "Use verified block `w5500_magjack` from `scripts/subcircuits.py`.",
    },
    {
        "id": "HW-SIGN-04",
        "branch": "HW-SIGN",
        "codes": ["ESP32", "ANTENNA", "STRAPPING", "BROWNOUT"],
        "title": "ESP32-S3/C3 RF keepout, strapping & brownout sign-off checklist",
        "cause": "Copper under PCB antenna kills Wi-Fi; weak 3.3V decouple triggers TX brownout reset; PNP C2150 breaks auto-flash.",
        "fix_steps": [
            "Keep ALL 4 layers copper-free under ESP32 antenna overhang.",
            "Place 10uF/22uF + 100nF right at 3V3 pin; verify auto-download transistors use NPN SS8050 (C2149).",
        ],
        "fix_cmd": "Use verified block `esp32s3_core` or `esp32c3_core` from `scripts/subcircuits.py`.",
    },
]


def query_tree(terms: List[str]) -> List[Dict[str, Any]]:
    """Fast 0.01s lookup of troubleshooting tree nodes by ERC/DRC code, node ID, or keyword."""
    matched: List[Dict[str, Any]] = []
    seen = set()
    for raw in terms:
        q = str(raw or "").strip().upper()
        if not q:
            continue
        for node in TROUBLESHOOT_NODES:
            if node["id"] in seen:
                continue
            codes_u = [c.upper() for c in node["codes"]]
            hay = " ".join([node["id"], node["branch"], node["title"], node["cause"], *codes_u]).upper()
            if q == node["id"].upper() or any(q in c or c in q for c in codes_u) or q in hay:
                seen.add(node["id"])
                matched.append(node)
    return matched


def _extract_rule_sample(item: Dict[str, Any]) -> str:
    """Build a compact human-readable sample (nets + objects) from a JLCEDA ERC/DRC detail item."""
    parts: List[str] = []
    net = item.get("net")
    if net:
        parts.append(f"net={net}")
    objs: List[str] = []
    for key in ("primitives", "objects", "items"):
        raw = item.get(key)
        if isinstance(raw, list):
            for p in raw[:4]:
                if isinstance(p, dict):
                    label = p.get("name") or p.get("designator") or p.get("net") or p.get("primitiveId")
                    if label:
                        objs.append(str(label))
                elif p:
                    objs.append(str(p))
            if objs:
                break
    if objs:
        parts.append(", ".join(objs))
    msg = item.get("message") or item.get("detail")
    if msg and not objs:
        parts.append(str(msg))
    text = " | ".join(parts).strip()
    return text[:140]


def diagnose_audit_report(report: Dict[str, Any]) -> Dict[str, Any]:
    """Automatically map a live JLCEDA `audit-live` JSON (sch ERC or pcb DRC) onto tree fixes."""
    kind = str(report.get("kind", "")).lower()
    rule_counts: Counter = Counter()
    rule_samples: Dict[str, List[str]] = {}

    def _add_sample(rule: str, sample: str) -> None:
        if not sample:
            return
        bucket = rule_samples.setdefault(rule, [])
        if sample not in bucket and len(bucket) < 4:
            bucket.append(sample)

    if kind == "sch" or "ercDetails" in report:
        for item in report.get("ercDetails") or []:
            if isinstance(item, dict):
                rule = str(item.get("rule") or item.get("type") or "UNKNOWN").upper()
                rule_counts[rule] += 1
                _add_sample(rule, _extract_rule_sample(item))
        ov_raw = report.get("overlaps")
        if isinstance(ov_raw, dict):
            # JLCEDA Pro checkComponentOverlaps() returns {pageUuid, checkedCount, overlaps: [], uncheckedComponents: []}.
            # NEVER count len(ov_raw) (which always equals 4 even when overlaps == []!).
            real_ov = ov_raw.get("overlaps") or []
            unchecked = ov_raw.get("uncheckedComponents") or []
            if isinstance(real_ov, list) and real_ov:
                rule_counts["OBJECTOUTSIDESHEET"] += len(real_ov)
                for x in real_ov[:4]:
                    _add_sample("OBJECTOUTSIDESHEET", str(x)[:120])
            if isinstance(unchecked, list) and unchecked:
                rule_counts["OBJECTOUTSIDESHEET"] += len(unchecked)
                for x in unchecked[:4]:
                    _add_sample("OBJECTOUTSIDESHEET", f"unchecked:{x}"[:120])
        elif isinstance(ov_raw, list) and ov_raw:
            rule_counts["OBJECTOUTSIDESHEET"] += len(ov_raw)
            for x in ov_raw[:4]:
                _add_sample("OBJECTOUTSIDESHEET", str(x)[:120])
    if kind == "pcb" or "drcDetails" in report:
        for item in report.get("drcDetails") or []:
            if isinstance(item, dict):
                rule = str(item.get("rule") or item.get("name") or item.get("type") or "UNKNOWN").upper()
                rule_counts[rule] += 1
                _add_sample(rule, _extract_rule_sample(item))
        si = report.get("siPiAudit") or {}
        if si.get("gndPlaneViolations"):
            rule_counts["GND_CARVING"] += len(si["gndPlaneViolations"])
            for x in (si["gndPlaneViolations"] or [])[:4]:
                _add_sample("GND_CARVING", str(x)[:120])

    diagnoses: List[Dict[str, Any]] = []
    seen_ids = set()
    for rule, cnt in rule_counts.most_common():
        hits = query_tree([rule])
        samples = rule_samples.get(rule) or []
        if hits:
            node = hits[0]
            if node["id"] not in seen_ids:
                seen_ids.add(node["id"])
                entry: Dict[str, Any] = {
                    "rule": rule,
                    "count": cnt,
                    "node_id": node["id"],
                    "title": node["title"],
                    "cause": node["cause"],
                    "fix_steps": node["fix_steps"],
                    "fix_cmd": node["fix_cmd"],
                }
                if samples:
                    entry["samples"] = samples
                diagnoses.append(entry)
        else:
            entry = {
                "rule": rule,
                "count": cnt,
                "node_id": "UNMAPPED",
                "title": f"Unmapped EDA rule: {rule}",
                "fix_steps": ["Inspect primitives in report and consult references/troubleshooting-tree.md."],
            }
            if samples:
                entry["samples"] = samples
            diagnoses.append(entry)

    return {
        "ok": True,
        "kind": kind or "unknown",
        "total_rules_detected": sum(rule_counts.values()),
        "rule_counts": dict(rule_counts),
        "diagnoses": diagnoses,
    }


def render_tree_text() -> str:
    branches: Dict[str, List[Dict[str, Any]]] = {}
    for n in TROUBLESHOOT_NODES:
        branches.setdefault(n["branch"], []).append(n)
    lines = ["ESP32-Forge Troubleshooting Decision Tree (v1.7.2)"]
    b_items = list(branches.items())
    for bi, (bname, nodes) in enumerate(b_items):
        b_conn = "└──" if bi == len(b_items) - 1 else "├──"
        lines.append(f"{b_conn} [{bname}] ({len(nodes)} nodes)")
        prefix = "    " if bi == len(b_items) - 1 else "│   "
        for ni, n in enumerate(nodes):
            n_conn = "└──" if ni == len(nodes) - 1 else "├──"
            codes = "/".join(n["codes"][:3])
            lines.append(f"{prefix}{n_conn} {n['id']} ({codes}): {n['title']}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ESP32-Forge Troubleshooting Tree & Auto-Diagnosis CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("tree", help="Print the compact full troubleshooting decision tree")

    p_q = sub.add_parser("query", help="Query exact root causes & 1-step fix commands by ERC/DRC code or keyword")
    p_q.add_argument("--code", nargs="+", required=True, help="One or more rule codes or keywords (e.g. SHOWDANDLING FLAGTONET)")

    p_d = sub.add_parser("diagnose", help="Auto-diagnose a live `audit-live` JSON report against the decision tree")
    p_d.add_argument("--report", required=True, help="Path to live_sch_audit.json or live_pcb_audit.json")

    args = parser.parse_args(argv)
    if args.cmd == "tree":
        print(render_tree_text())
        return 0
    if args.cmd == "query":
        hits = query_tree(args.code)
        print(json.dumps({"ok": bool(hits), "queries": args.code, "count": len(hits), "matches": hits}, ensure_ascii=False, indent=2))
        return 0 if hits else 1
    if args.cmd == "diagnose":
        raw = json.loads(Path(args.report).read_text(encoding="utf-8-sig"))
        # Also support raw invoke wrapper (`parsed.value.items`) like erc_full.json
        if "parsed" in raw and isinstance(raw["parsed"], dict) and isinstance(raw["parsed"].get("value"), dict):
            val = raw["parsed"]["value"]
            if "items" in val and "ercDetails" not in raw:
                raw = {"kind": "sch", "ercDetails": val["items"]}
        diag = diagnose_audit_report(raw)
        print(json.dumps(diag, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
