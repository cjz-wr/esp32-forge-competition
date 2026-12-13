#!/usr/bin/env python3
"""Single-Command Stage Gate Runner for Weak / Lightweight AI Models.

Turns multi-script hardware verification into ONE deterministic command per stage:
  python scripts/run_gate.py --stage pre-eda|post-sch|post-pcb|pre-delivery --project <dir>

Always outputs a compact JSON report with:
- `passed`: bool
- `blocking_fixes`: exact list of errors, EVERY item guaranteed to include a concrete `fix_hint`
- `next_action`: unambiguous single-step instruction telling the model what to do next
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

from check_jlcpcb_dfm import run_jlcpcb_dfm
from lcsc_lookup import validate_bom
from schematic_layout_checker import check_schematic_layout
from validate_esp32_rules import validate_hardware

REQUIRED_DELIVERY_DOCS = (
    "final-report.md",
    "procurement-list.md",
    "jlcpcb-order-guide.md",
    "bringup-flashing-guide.md",
    "user-manual.md",
)

DEFAULT_FIX_HINTS: Dict[str, str] = {
    "SCH-L01": "Snap components to 10-unit grid and keep >= 20 units (2 grids) clearance between adjacent symbol bodies.",
    "SCH-L02": "Replace diagonal wires with orthogonal H/V segments and route wires around foreign component bodies.",
    "SCH-L03": "Use solid thin-line rectangles (ESCH_PrimitiveLineType.SOLID / lineType=0), keep >= 20 units corridor between boxes, and add a section title text for each box.",
    "SCH-L04": "Use createNetFlag('Power', ..., rot=0) pointing UP and createNetFlag('Ground', ..., rot=0) pointing DOWN; never rotate 180°.",
    "SCH-L05": "Load standard JLCEDA A4/A3 red sheet frame (sheet_count >= 1) and keep all parts inside frame while avoiding bottom-right title block.",
    "SCH-L06": "Separate overlapping NetLabels by >= 10 units in X or Y.",
    "SCH-L07": "Split every 4-way '+' wire cross into two staggered 3-way T-junctions offset by >= 10 units.",
    "SCH-L08": "Fill TitleBlock metadata (Project Name, Version, Page Size, Drawn By) with showValue=false.",
    "SCH-L09": "Delete plain-text GND/power NetLabels and wire pins to real standard Ground/Power NetFlag symbols.",
    "SCH-L10": "Directly wire local subcircuit parts (LDO+caps, EN RC+switch, R+LED, transistor+base resistor) with real SCH_PrimitiveWire copper wires instead of floating net-label islands.",
    "PCB-Q01": "Run scripts/pcb_router.py to re-route tracks with 45° chamfered (135° obtuse) corners; eliminate all 90°/acute bends.",
    "PCB-Q02": "Move all foreign tracks, vias, and components out of the ESP32 RF antenna keep-out zone (Y <= antenna_keepout_y).",
    "PCB-Q03": "Move decoupling capacitors closer to target IC/LDO power pins (<= 600mil).",
    "PCB-Q04": "Move component inside board outline (>= 40mil center margin) and place USB connector flush with board edge.",
    "PCB-Q05": "Rotate 180° passives/LEDs to 0° or 90° so silkscreen is upright.",
    "PCB-Q06": "Increase signal track width to >= 5mil (2L) / >= 4.5mil (4L/6L fine-pitch) and via size to >= 12/20mil (4L/6L) or 12/24mil (2L).",
    "PCB-Q07": "Widen 5V / 3.3V main power trunks to >= 16~20mil.",
    "PCB-Q08": "Pull copper tracks and vias at least >= 12mil (0.3mm) inside the PCB outline.",
    "PCB-Q09": "Reposition plug-in module header or enlarge PCB so module 3D body clears outline, RF antenna, buttons/USB/holes, and other modules.",
    "PCB-Q10": "Increase component-to-component gap (>= 0.30/0.50mm SMT or >= 0.80/1.00mm hand-solder), clear M2.5 mounting hole keepout (R >= 3.0mm), and keep regular SMD >= 0.50mm from board edge.",
    "DFM-R015": "Keep PCB <= 99x99mm for JLCPCB 10x10cm free prototype, or get user approval and set free_prototype_eligible=false.",
    "S001": "Run scripts/silkscreen_checker.py --auto-fix to resolve overlapping silkscreen labels.",
    "S002": "Move silkscreen text off pads/vias using scripts/silkscreen_checker.py --auto-fix.",
    "S003": "Pull silkscreen text inside the board outline.",
    "S004": "Set silkscreen height >= 30mil and line width >= 6mil.",
    "S005": "Rotate 180° silkscreen text to 0° or 90°.",
}


def _enrich_fix(err: Dict[str, Any]) -> Dict[str, Any]:
    code = str(err.get("code", "UNKNOWN"))
    hint = str(err.get("fix_hint", "")).strip()
    if not hint:
        if code == "PCB-Q10" and "gap_mm" in err and "min_mm" in err and "pair" in err:
            delta = max(0.2, round(float(err["min_mm"]) - float(err["gap_mm"]) + 0.1, 2))
            hint = f"Separate {err['pair'][0]} and {err['pair'][1]} by at least +{delta}mm along X or Y."
        else:
            hint = DEFAULT_FIX_HINTS.get(code, "Fix the reported violation and re-run run_gate.py.")
    return {
        "code": code,
        "message": str(err.get("message", "")),
        "fix_hint": hint,
    }


def _load_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def run_stage_gate(
    stage: str,
    project_dir: Path,
    *,
    sch_json: Optional[Path] = None,
    pcb_json: Optional[Path] = None,
    silk_json: Optional[Path] = None,
    with_firmware: bool = False,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    details: Dict[str, Any] = {}

    if stage == "pre-eda":
        spec_dir = project_dir / "spec"
        arch = _load_json(spec_dir / "architecture.json")
        pinmap = _load_json(spec_dir / "pinmap.json")
        bom = _load_json(spec_dir / "bom.json")
        board = _load_json(spec_dir / "board_config.json")
        for name, obj in (("architecture.json", arch), ("pinmap.json", pinmap)):
            if obj is None:
                errors.append({"code": "GATE-SPEC", "message": f"Missing required SSOT file: spec/{name}", "fix_hint": f"Create spec/{name} matching schemas/ before calling EDA."})
        if arch is not None and pinmap is not None:
            val = validate_hardware(arch, pinmap, bom, board)
            details["esp32_rules"] = {"passed": val["passed"], "error_count": val["error_count"], "warning_count": val["warning_count"]}
            errors.extend(val["errors"])
            warnings.extend(val["warnings"])
        if bom is not None:
            bval = validate_bom(bom)
            details["lcsc_bom"] = {"passed": bval["passed"], "smt_basic_ratio": bval["smt_basic_ratio"], "suggested_substitutions": bval["suggested_substitutions"]}
            for iss in bval["issues"]:
                sub_hint = "Use scripts/lcsc_lookup.py to pick an in-stock LCSC C-number."
                for s in bval["suggested_substitutions"]:
                    if s["ref"] == iss.get("ref"):
                        sub_hint = f"Replace {s['ref']} part {s['from_part']} with in-stock LCSC {s['to_part']} ({s['substitute_name']})."
                errors.append({"code": "R014", "message": iss["message"], "fix_hint": sub_hint})
        next_ok = "Proceed to Step 4 (Schematic in JLCEDA Pro CLI). Reuse templates/subcircuits/ and export snapshot via `eda_bridge.py snapshot-sch`."

    elif stage == "post-sch":
        snap_path = sch_json or (project_dir / "hardware" / "reports" / "sch_snapshot.json")
        snap = _load_json(snap_path)
        if snap is None:
            errors.append({
                "code": "GATE-SCH-SNAP",
                "message": f"Schematic snapshot not found at {snap_path}.",
                "fix_hint": f"Run `python scripts/eda_bridge.py snapshot-sch --session <UUID> --out {snap_path}` first.",
            })
        else:
            rep = check_schematic_layout(snap, strict_zoning=True)
            details["schematic_layout"] = rep["summary"]
            errors.extend(rep["errors"])
            warnings.extend(rep["warnings"])
        erc_rep = _load_json(project_dir / "hardware" / "reports" / "schematic_erc_report.json") or _load_json(project_dir / "hardware" / "reports" / "live_sch_audit.json")
        if erc_rep is not None:
            erc_ok = bool(erc_rep.get("electricalErcPassed", erc_rep.get("ercPassed", erc_rep.get("passed", True))))
            details["native_erc"] = {
                "passed": erc_ok,
                "electrical_erc_passed": erc_rep.get("electricalErcPassed"),
                "raw_erc_passed": erc_rep.get("ercPassed"),
            }
            if not erc_ok:
                errors.append({"code": "GATE-ERC", "message": "Native JLCEDA schematic ERC failed.", "fix_hint": "Fix floating pins (setState_NoConnected(true)) or wire disconnects and re-run `eda_bridge.py audit-live --kind sch`."})
        next_ok = "Run `eda_bridge.py audit-live --kind sch` (if not yet done), visually inspect schematic_preview.png (6-point check), then sync PCB via `pcb_Document.importChanges(undefined, true)`."

    elif stage == "post-pcb":
        pcb_path = pcb_json or (project_dir / "hardware" / "reports" / "pcb_snapshot.json")
        silk_path = silk_json or (project_dir / "hardware" / "reports" / "silk_snapshot.json")
        board = _load_json(project_dir / "spec" / "board_config.json")
        pcb_d = _load_json(pcb_path)
        silk_d = _load_json(silk_path) if silk_path.exists() else None
        drc_rep = _load_json(project_dir / "hardware" / "reports" / "pcb_drc_report.json") or _load_json(project_dir / "hardware" / "reports" / "live_pcb_audit.json")
        if pcb_d is None and board is None:
            errors.append({
                "code": "GATE-PCB-SNAP",
                "message": f"PCB snapshot not found at {pcb_path}.",
                "fix_hint": f"Run `python scripts/eda_bridge.py snapshot-pcb --session <UUID> --out {pcb_path}` first.",
            })
        else:
            if isinstance(pcb_d, dict):
                pcb_d = dict(pcb_d)
                pads_ref = _load_json(project_dir / "hardware" / "pcb_pads.json") or {}
                bp_ref = _load_json(project_dir / "hardware" / "pcb_blueprint.json") or {}
                if "board_w" not in pcb_d or not pcb_d.get("board_w"):
                    bw_val = pads_ref.get("board_w") or (float(bp_ref["width_mm"]) * 39.3701 if bp_ref.get("width_mm") else None) or (float(board["width_mm"]) * 39.3701 if isinstance(board, dict) and board.get("width_mm") else None)
                    if bw_val:
                        pcb_d["board_w"] = round(float(bw_val), 1)
                if "board_h" not in pcb_d or not pcb_d.get("board_h"):
                    bh_val = pads_ref.get("board_h") or (float(bp_ref["height_mm"]) * 39.3701 if bp_ref.get("height_mm") else None) or (float(board["height_mm"]) * 39.3701 if isinstance(board, dict) and board.get("height_mm") else None)
                    if bh_val:
                        pcb_d["board_h"] = round(float(bh_val), 1)
                if "antenna_keepout_y" not in pcb_d or not pcb_d.get("antenna_keepout_y"):
                    ak_val = pads_ref.get("antenna_keepout_y") or bp_ref.get("antenna_keepout_y")
                    if ak_val:
                        pcb_d["antenna_keepout_y"] = round(float(ak_val), 1)
                if "layer_count" not in pcb_d and isinstance(board, dict) and board.get("layers"):
                    pcb_d["layer_count"] = int(board["layers"])
                if not pcb_d.get("pours"):
                    live_planes = ((drc_rep or {}).get("siPiAudit") or {}).get("powerPlanes") or []
                    if live_planes:
                        pcb_d["pours"] = live_planes
                    else:
                        rp_d = _load_json(project_dir / "hardware" / "route_plan.json") or {}
                        if rp_d.get("inner_planes"):
                            pcb_d["pours"] = rp_d["inner_planes"]
            dfm = run_jlcpcb_dfm(pcb_data=pcb_d, silk_data=silk_d, board_config=board)
            details["jlcpcb_dfm"] = dfm["sections"]
            errors.extend(dfm["errors"])
            warnings.extend(dfm["warnings"])
        if drc_rep is not None:
            drc_ok = bool(drc_rep.get("drcPassed", drc_rep.get("passed", True)))
            details["native_drc"] = {"passed": drc_ok}
            if not drc_ok:
                errors.append({"code": "GATE-DRC", "message": "Native JLCEDA PCB DRC failed.", "fix_hint": "Inspect DRC errors, re-route conflicting traces with scripts/pcb_router.py, and re-run `eda_bridge.py audit-live --kind pcb`."})
        next_ok = "Visually inspect pcb_preview.png + pcb_2d_preview.png + 4 quadrant crops, export Gerber/BOM/PickAndPlace via `eda_bridge.py export-mfg`, then run `--stage pre-delivery` (only generate firmware if the user opted in)."

    elif stage == "pre-delivery":
        docs_dir = project_dir / "docs"
        missing_docs = [d for d in REQUIRED_DELIVERY_DOCS if not (docs_dir / d).exists()]
        for d in missing_docs:
            errors.append({
                "code": "GATE-DOC",
                "message": f"Missing required user delivery document: docs/{d}",
                "fix_hint": f"Generate docs/{d} in the user's conversation language before marking task DONE.",
            })
        board_cfg = _load_json(project_dir / "spec" / "board_config.json") or {}
        fw_requested = bool(with_firmware or board_cfg.get("include_firmware", False))
        pin_h = project_dir / "firmware" / "include" / "board_pins.h"
        if fw_requested and not pin_h.exists():
            errors.append({
                "code": "GATE-FW",
                "message": "Missing pinmap-synced firmware header: firmware/include/board_pins.h",
                "fix_hint": "Run `python scripts/firmware_gen.py --pinmap spec/pinmap.json --out-dir firmware --framework esp-idf`.",
            })
        mfg_dir = project_dir / "hardware" / "manufacturing"
        mfg_files = list(mfg_dir.glob("*")) if mfg_dir.exists() else []
        if len(mfg_files) < 3:
            errors.append({
                "code": "GATE-MFG",
                "message": f"Incomplete manufacturing package in hardware/manufacturing/ (found {len(mfg_files)} files; need Gerber zip + BOM csv + PickAndPlace csv).",
                "fix_hint": "Run `python scripts/eda_bridge.py export-mfg --session <UUID> --out-dir hardware/manufacturing --name <ProjectName>`.",
            })
        details["delivery_check"] = {
            "docs_present": len(REQUIRED_DELIVERY_DOCS) - len(missing_docs),
            "docs_required": len(REQUIRED_DELIVERY_DOCS),
            "firmware_requested": fw_requested,
            "board_pins_h_exists": pin_h.exists(),
            "manufacturing_file_count": len(mfg_files),
        }
        next_ok = "Hardware delivery bundle (docs + manufacturing Gerber/BOM/CPL) verified! Run knowledge_index.py incremental-sync, commit, and present the final Delivery Report (and offer optional firmware generation if not yet requested)."

    else:
        raise ValueError(f"Unsupported stage: {stage}")

    blocking_fixes = [_enrich_fix(e) for e in errors]
    passed = len(blocking_fixes) == 0
    return {
        "stage": stage,
        "passed": passed,
        "error_count": len(blocking_fixes),
        "warning_count": len(warnings),
        "blocking_fixes": blocking_fixes[:20],
        "warnings": warnings[:10],
        "details": details,
        "next_action": next_ok if passed else (
            "Apply each item in `blocking_fixes` following `fix_hint` (max 3 retry rounds; if still failing after 3 rounds, stop and transition to WAIT_USER), then re-run this exact stage gate."
        ),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Single-command ESP32-Forge stage gate runner (weak-model guardrail)")
    parser.add_argument("--stage", choices=["pre-eda", "post-sch", "post-pcb", "pre-delivery"], required=True)
    parser.add_argument("--project", required=True, help="Hardware project directory")
    parser.add_argument("--sch-json", help="Optional path to schematic geometry snapshot JSON")
    parser.add_argument("--pcb-json", help="Optional path to PCB geometry snapshot JSON")
    parser.add_argument("--silk-json", help="Optional path to silkscreen snapshot JSON")
    parser.add_argument("--with-firmware", action="store_true", help="Require firmware/include/board_pins.h in pre-delivery (hardware-first default: firmware is opt-in)")
    args = parser.parse_args(argv)

    rep = run_stage_gate(
        args.stage,
        Path(args.project),
        sch_json=Path(args.sch_json) if args.sch_json else None,
        pcb_json=Path(args.pcb_json) if args.pcb_json else None,
        silk_json=Path(args.silk_json) if args.silk_json else None,
        with_firmware=args.with_firmware,
    )
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
