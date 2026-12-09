#!/usr/bin/env python3
"""1-Second Full-Project Inspection Dashboard & Multi-Model Benchmark Comparator.

Gives BOTH humans (comparing AI models side-by-side) AND weak models (needing the exact single
next command to advance) an instant 8-gate scorecard (0-100 points) in < 1 second:
  1. Spec & ESP32 Rules (R001-R017)           [15 pts]
  2. Official LCSC BOM Hygiene                [10 pts]
  3. Schematic Layout (SCH-L01-L10)           [15 pts]
  4. Live Schematic ERC + Preview PNG         [10 pts]
  5. PCB Layout & DFM (PCB-Q01-Q10 + R015)    [15 pts]
  6. Silkscreen (S001-S005)                   [10 pts]
  7. Live PCB DRC + Preview PNG               [10 pts]
  8. Firmware + 5-Piece Docs + Mfg Pack       [15 pts]

Usage:
  python scripts/quick_inspect.py --project examples/cybertank_antigravity
  python scripts/quick_inspect.py --compare examples/cybertank_antigravity examples/cybertank_deepseek_copilot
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

from lcsc_lookup import validate_bom
from pcb_layout_checker import check_pcb_layout
from schematic_layout_checker import check_schematic_layout
from silkscreen_checker import check_silkscreen
from validate_esp32_rules import validate_hardware

REQUIRED_DOCS = [
    "final-report.md",
    "procurement-list.md",
    "jlcpcb-order-guide.md",
    "bringup-flashing-guide.md",
    "user-manual.md",
]


def _load_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _find_first(project: Path, candidates: List[str]) -> Optional[Path]:
    for rel in candidates:
        p = project / rel
        if p.exists():
            return p
    return None


def inspect_project(project_dir: Path) -> Dict[str, Any]:
    proj = project_dir.resolve()
    gates: List[Dict[str, Any]] = []
    blockers: List[str] = []
    next_cmd: Optional[str] = None

    def _add_gate(key: str, label: str, max_pts: int, pts: int, status: str, detail: str, cmd_if_blocked: Optional[str] = None) -> None:
        nonlocal next_cmd
        gates.append({"key": key, "label": label, "points": pts, "max_points": max_pts, "status": status, "detail": detail})
        if status != "PASS":
            blockers.append(f"[{label}] {detail}")
            if next_cmd is None and cmd_if_blocked:
                next_cmd = cmd_if_blocked

    # Gate 1: Spec & ESP32 Rules (15 pts)
    arch = _load_json(proj / "spec" / "architecture.json")
    pinmap = _load_json(proj / "spec" / "pinmap.json")
    bom = _load_json(proj / "spec" / "bom.json")
    board = _load_json(proj / "spec" / "board_config.json")
    if arch and pinmap:
        rep = validate_hardware(arch, pinmap, bom, board)
        if rep["passed"]:
            _add_gate("spec_rules", "Spec & ESP32 Rules (R001-R017)", 15, 15, "PASS", f"0 errors, {len(rep['warnings'])} warnings")
        else:
            top = rep["errors"][0]
            _add_gate(
                "spec_rules", "Spec & ESP32 Rules (R001-R017)", 15, 5, "FAIL",
                f"{len(rep['errors'])} errors (e.g. {top.get('code')}: {top.get('message', '')[:70]})",
                f"python scripts/run_gate.py --stage pre-eda --project \"{proj}\"",
            )
    else:
        _add_gate(
            "spec_rules", "Spec & ESP32 Rules (R001-R017)", 15, 0, "MISSING",
            "spec/architecture.json or spec/pinmap.json missing",
            f"python scripts/quick_scaffold.py --project \"{proj}\" --preset esp32s3-tft-sensor",
        )

    # Gate 2: Official LCSC BOM Hygiene (10 pts)
    if bom:
        bom_rep = validate_bom(bom)
        if bom_rep["passed"]:
            _add_gate("lcsc_bom", "Official LCSC BOM Hygiene", 10, 10, "PASS", f"{bom_rep['onboard_component_count']} onboard parts, basic ratio {bom_rep['smt_basic_ratio']}")
        else:
            _add_gate(
                "lcsc_bom", "Official LCSC BOM Hygiene", 10, 4, "FAIL",
                f"{len(bom_rep['issues'])} BOM issue(s): {bom_rep['issues'][0].get('message', '')[:70]}",
                f"python scripts/lcsc_lookup.py --validate-bom \"{proj / 'spec' / 'bom.json'}\"",
            )
    else:
        _add_gate("lcsc_bom", "Official LCSC BOM Hygiene", 10, 0, "MISSING", "spec/bom.json missing", f"python scripts/quick_scaffold.py --project \"{proj}\" --preset esp32s3-tft-sensor")

    # Gate 3: Schematic Layout (SCH-L01-L10) (15 pts)
    sch_snap_p = _find_first(proj, ["hardware/reports/sch_snapshot.json", "reports/sch_snapshot.json"])
    sch_rep_p = _find_first(proj, ["hardware/reports/schematic_layout_report.json", "reports/schematic_layout_report.json"])
    sch_snap = _load_json(sch_snap_p) if sch_snap_p else None
    if sch_snap:
        srep = check_schematic_layout(sch_snap, strict_zoning=True)
        if srep["passed"]:
            _add_gate("sch_layout", "Schematic Layout (SCH-L01-L10)", 15, 15, "PASS", f"0 errors, {srep['summary']['warning_count']} warnings")
        else:
            e0 = srep["errors"][0]
            _add_gate(
                "sch_layout", "Schematic Layout (SCH-L01-L10)", 15, 5, "FAIL",
                f"{len(srep['errors'])} errors (e.g. {e0.get('code')}: {e0.get('message', '')[:65]})",
                f"python scripts/run_gate.py --stage post-sch --project \"{proj}\"",
            )
    elif sch_rep_p and (_load_json(sch_rep_p) or {}).get("passed"):
        _add_gate("sch_layout", "Schematic Layout (SCH-L01-L10)", 15, 15, "PASS", "verified via schematic_layout_report.json")
    else:
        _add_gate(
            "sch_layout", "Schematic Layout (SCH-L01-L10)", 15, 0, "MISSING",
            "sch_snapshot.json missing",
            f"python scripts/eda_bridge.py snapshot-sch --session <SESSION_UUID> --out \"{proj / 'hardware' / 'reports' / 'sch_snapshot.json'}\"",
        )

    # Gate 4: Live Schematic ERC + Preview PNG (10 pts)
    sch_audit_p = _find_first(proj, [
        "hardware/reports/live_sch_audit.json",
        "reports/live_sch_audit.json",
        "hardware/reports/schematic_erc_report.json",
        "reports/schematic_erc_report.json",
    ])
    sch_png_p = _find_first(proj, ["hardware/reports/schematic_preview.png", "reports/schematic_preview.png", "docs/schematic_preview.png"])
    sch_audit = _load_json(sch_audit_p) if sch_audit_p else None
    sch_erc_ok = bool(sch_audit and (sch_audit.get("ercPassed") or sch_audit.get("erc_passed") or sch_audit.get("drcBool") or sch_audit.get("passed") or (sch_audit.get("errors") == 0 and sch_audit.get("ercCount", 0) == 0)))
    if sch_erc_ok and sch_png_p:
        _add_gate("sch_live", "Live Schematic ERC & PNG", 10, 10, "PASS", f"ERC passed (ercCount={sch_audit.get('ercCount', sch_audit.get('drcErrorCount', sch_audit.get('errors', 0)))}), preview PNG present")
    elif sch_png_p:
        erc_c = sch_audit.get("ercCount", "?") if sch_audit else "unrecorded"
        pts = 7 if (sch_audit is None and sch_rep_p) else 4
        st = "WARN" if (sch_audit is None and sch_rep_p) else "FAIL"
        _add_gate(
            "sch_live", "Live Schematic ERC & PNG", 10, pts, st,
            f"PNG exists, live ERC status={erc_c}",
            f"python scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind sch --out-dir \"{proj / 'hardware' / 'reports'}\"",
        )
    else:
        _add_gate(
            "sch_live", "Live Schematic ERC & PNG", 10, 0, "MISSING",
            "live_sch_audit.json / schematic_preview.png missing",
            f"python scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind sch --out-dir \"{proj / 'hardware' / 'reports'}\"",
        )

    # Gate 5: PCB Layout & DFM (PCB-Q01-Q10) (15 pts)
    pcb_snap_p = _find_first(proj, ["hardware/reports/pcb_snapshot.json", "reports/pcb_snapshot.json"])
    pcb_rep_p = _find_first(proj, ["hardware/reports/pcb_layout_report.json", "reports/pcb_layout_report.json"])
    pcb_snap = _load_json(pcb_snap_p) if pcb_snap_p else None
    if pcb_snap:
        prep = check_pcb_layout(pcb_snap)
        if prep["passed"]:
            _add_gate("pcb_layout", "PCB Layout & DFM (PCB-Q01-Q10)", 15, 15, "PASS", f"0 errors, {prep['summary']['warning_count']} warnings")
        else:
            e0 = prep["errors"][0]
            _add_gate(
                "pcb_layout", "PCB Layout & DFM (PCB-Q01-Q10)", 15, 5, "FAIL",
                f"{len(prep['errors'])} errors (e.g. {e0.get('code')}: {e0.get('message', '')[:65]})",
                f"python scripts/run_gate.py --stage post-pcb --project \"{proj}\"",
            )
    elif pcb_rep_p and (_load_json(pcb_rep_p) or {}).get("passed"):
        _add_gate("pcb_layout", "PCB Layout & DFM (PCB-Q01-Q10)", 15, 15, "PASS", "verified via pcb_layout_report.json")
    else:
        _add_gate(
            "pcb_layout", "PCB Layout & DFM (PCB-Q01-Q10)", 15, 0, "MISSING",
            "pcb_snapshot.json / pcb_layout_report.json missing",
            f"python scripts/pcb_builder.py layout --blueprint \"{proj / 'hardware' / 'pcb_blueprint.json'}\" --session <SESSION_UUID> --pads-out \"{proj / 'hardware' / 'reports' / 'pcb_pads.json'}\"",
        )

    # Gate 6: Silkscreen (S001-S005) (10 pts)
    silk_snap_p = _find_first(proj, ["hardware/reports/silk_snapshot.json", "reports/silk_snapshot.json"])
    silk_rep_p = _find_first(proj, [
        "hardware/reports/silkscreen_report.json",
        "reports/silkscreen_report.json",
        "hardware/reports/silkscreen_check_report.json",
        "reports/silkscreen_check_report.json",
    ])
    if silk_snap_p and _load_json(silk_snap_p):
        skrep = check_silkscreen(_load_json(silk_snap_p) or {})
        if skrep["passed"]:
            _add_gate("silkscreen", "Silkscreen (S001-S005)", 10, 10, "PASS", "0 silkscreen violations")
        else:
            _add_gate("silkscreen", "Silkscreen (S001-S005)", 10, 3, "FAIL", f"{len(skrep['errors'])} silkscreen errors", f"python scripts/silkscreen_checker.py -i \"{silk_snap_p}\" --auto-fix")
    elif silk_rep_p and (_load_json(silk_rep_p) or {}).get("passed"):
        _add_gate("silkscreen", "Silkscreen (S001-S005)", 10, 10, "PASS", f"verified via {silk_rep_p.name}")
    else:
        _add_gate("silkscreen", "Silkscreen (S001-S005)", 10, 0, "MISSING", "silkscreen report missing", f"python scripts/silkscreen_checker.py -i \"{proj / 'hardware' / 'reports' / 'silk_snapshot.json'}\" --auto-fix")

    # Gate 7: Live PCB DRC + Preview PNG (10 pts)
    pcb_audit_p = _find_first(proj, [
        "hardware/reports/live_pcb_audit.json",
        "reports/live_pcb_audit.json",
        "hardware/reports/pcb_drc_report.json",
        "reports/pcb_drc_report.json",
    ])
    pcb_png_p = _find_first(proj, ["hardware/reports/pcb_preview.png", "reports/pcb_preview.png", "docs/pcb_preview.png"])
    pcb_audit = _load_json(pcb_audit_p) if pcb_audit_p else None
    pcb_drc_ok = bool(pcb_audit and (pcb_audit.get("drcPassed") or pcb_audit.get("drc_passed") or pcb_audit.get("drcBool") or pcb_audit.get("passed") or (pcb_audit.get("errors") == 0 and pcb_audit.get("drcCount", 0) == 0)))
    if pcb_drc_ok and pcb_png_p:
        _add_gate("pcb_live", "Live PCB DRC & PNG", 10, 10, "PASS", f"DRC passed (drcCount={pcb_audit.get('drcCount', pcb_audit.get('drcErrorCount', pcb_audit.get('errors', 0)))}), preview PNG present")
    elif pcb_png_p:
        pts = 7 if (pcb_audit is None and pcb_rep_p) else 4
        st = "WARN" if (pcb_audit is None and pcb_rep_p) else "FAIL"
        _add_gate("pcb_live", "Live PCB DRC & PNG", 10, pts, st, "PCB PNG exists; live DRC audit not confirmed PASS", f"python scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind pcb --out-dir \"{proj / 'hardware' / 'reports'}\"")
    else:
        _add_gate("pcb_live", "Live PCB DRC & PNG", 10, 0, "MISSING", "live_pcb_audit.json / pcb_preview.png missing", f"python scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind pcb --out-dir \"{proj / 'hardware' / 'reports'}\"")

    # Gate 8: Firmware + 5-Piece Docs + Manufacturing Pack (15 pts)
    has_pins_h = any((proj / "firmware").rglob("board_pins.h")) if (proj / "firmware").exists() else False
    has_build_log = _find_first(proj, ["hardware/reports/firmware_build_log.txt", "reports/firmware_build_log.txt", "firmware/build_log.txt"]) is not None
    docs_ok = sum(1 for d in REQUIRED_DOCS if (proj / "docs" / d).exists())
    mfg_dir = proj / "hardware" / "manufacturing"
    mfg_count = sum(1 for _ in mfg_dir.rglob("*") if _.is_file()) if mfg_dir.exists() else 0

    g8_pts = (3 if has_pins_h else 0) + (3 if has_build_log else 0) + min(5, docs_ok) + (4 if mfg_count >= 3 else (2 if mfg_count >= 1 else 0))
    if g8_pts >= 15:
        _add_gate("delivery", "Firmware + 5 Docs + Mfg Pack", 15, 15, "PASS", f"board_pins.h+build_log, {docs_ok}/5 docs, {mfg_count} mfg files")
    else:
        _add_gate(
            "delivery", "Firmware + 5 Docs + Mfg Pack", 15, g8_pts, "FAIL" if g8_pts > 0 else "MISSING",
            f"board_pins.h={has_pins_h}, build_log={has_build_log}, docs={docs_ok}/5, mfg_files={mfg_count}",
            f"python scripts/run_gate.py --stage pre-delivery --project \"{proj}\"",
        )

    total = sum(g["points"] for g in gates)
    if next_cmd is None:
        next_cmd = f"DONE! All 8 gates passed ({total}/100)."

    return {
        "project": proj.name,
        "project_dir": str(proj),
        "score": total,
        "max_score": 100,
        "passed_gates": sum(1 for g in gates if g["status"] == "PASS"),
        "total_gates": len(gates),
        "gates": gates,
        "top_blockers": blockers[:5],
        "next_exact_command": next_cmd,
    }


def _render_single_markdown(rep: Dict[str, Any]) -> str:
    icon = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌", "MISSING": "⬜"}
    lines = [
        f"## ESP32-Forge Quick Inspect — `{rep['project']}` (**{rep['score']} / 100**, {rep['passed_gates']}/{rep['total_gates']} Gates PASS)",
        "",
        "| Gate | Status | Score | Detail |",
        "| :--- | :---: | :---: | :--- |",
    ]
    for g in rep["gates"]:
        lines.append(f"| {g['label']} | {icon.get(g['status'], '?')} {g['status']} | {g['points']}/{g['max_points']} | {g['detail']} |")
    lines.append("")
    lines.append(f"**Next Exact Command**: `{rep['next_exact_command']}`")
    return "\n".join(lines)


def _render_compare_markdown(reports: List[Dict[str, Any]]) -> str:
    icon = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌", "MISSING": "⬜"}
    headers = ["Gate"] + [f"{r['project']} ({r['score']}/100)" for r in reports]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| :--- | " + " | ".join([":---:" for _ in reports]) + " |",
    ]
    if reports:
        for idx, g in enumerate(reports[0]["gates"]):
            row = [g["label"]]
            for r in reports:
                rg = r["gates"][idx]
                row.append(f"{icon.get(rg['status'], '?')} {rg['points']}/{rg['max_points']}")
            lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="1-Second ESP32-Forge Project Inspector & Multi-Model Comparator")
    parser.add_argument("--project", help="Single project directory to inspect")
    parser.add_argument("--compare", nargs="+", help="Two or more project directories to compare side-by-side")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = parser.parse_args(argv)

    if args.compare:
        reports = [inspect_project(Path(p)) for p in args.compare]
        if args.json:
            print(json.dumps({"reports": reports}, ensure_ascii=False, indent=2))
        else:
            print(_render_compare_markdown(reports))
        return 0

    if not args.project:
        parser.error("Provide --project <dir> or --compare <dir1> <dir2> ...")

    rep = inspect_project(Path(args.project))
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(_render_single_markdown(rep))
    return 0 if rep["score"] >= 85 else 1


if __name__ == "__main__":
    sys.exit(main())
