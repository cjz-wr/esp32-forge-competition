#!/usr/bin/env python3
"""Unified Runner for the 3 Competition Golden Test Cases (Case 01 / 02 / 03)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from eda_bridge import detect_cli
from firmware_gen import generate_firmware
from hw_impact_graph import analyze_revision_impact
from lcsc_lookup import validate_bom
from module_sourcing import evaluate_module_record
from pcb_layout_checker import check_pcb_layout
from pcb_router import route_pcb_from_pads
from silkscreen_checker import auto_place_labels, check_silkscreen
from validate_esp32_rules import validate_hardware
from workflow_init import bootstrap_hardware_project


def run_case_01() -> Dict[str, Any]:
    data = json.loads((ROOT / "tests" / "case_01_greenfield" / "spec.json").read_text(encoding="utf-8"))
    val = validate_hardware(data["architecture"], data["pinmap"], data["bom"], data["board_config"])
    with tempfile.TemporaryDirectory() as tmp:
        proj_dir = Path(tmp) / "case01_project"
        boot = bootstrap_hardware_project(proj_dir, data["architecture"]["project_name"], data["wish"], mode="gated", assembly_mode="hybrid", init_git=False)
        fw = generate_firmware(data["pinmap"], proj_dir / "firmware", project_name="esp32_weather_mini", framework="arduino")
        hdr_ok = "#define PIN_OLED_I2C_SDA 6" in (proj_dir / "firmware" / "include" / "board_pins.h").read_text(encoding="utf-8")
    passed = val["passed"] and hdr_ok and len(boot["created_files"]) >= 10
    return {
        "case": "case_01",
        "passed": passed,
        "rules_passed": val["passed"],
        "rule_errors": val["error_count"],
        "firmware_signals": fw["signal_count"],
        "pinmap_header_synced": hdr_ok,
        "eda_cli_detected": detect_cli(probe_help=False)["found"],
    }


def run_case_02() -> Dict[str, Any]:
    c1 = json.loads((ROOT / "tests" / "case_01_greenfield" / "spec.json").read_text(encoding="utf-8"))
    c2 = json.loads((ROOT / "tests" / "case_02_revision_eco" / "spec.json").read_text(encoding="utf-8"))

    val_new = validate_hardware(c2["revised_architecture"], c2["revised_pinmap"], c2["revised_bom"], c2["revised_board_config"])
    impact = analyze_revision_impact(
        c1["architecture"],
        c2["revised_architecture"],
        c1["pinmap"],
        c2["revised_pinmap"],
        c1["bom"],
        c2["revised_bom"],
        c1["board_config"],
        c2["revised_board_config"],
    )
    with tempfile.TemporaryDirectory() as tmp:
        proj_dir = Path(tmp) / "case02_eco_proj"
        bootstrap_hardware_project(proj_dir, c1["architecture"]["project_name"], c1["wish"], mode="gated", assembly_mode="hybrid", init_git=False)
        # Verify cold-start session resume artifacts exist (.workflow/plan.md + index.md + agent-state.md)
        resume_ok = (
            (proj_dir / ".workflow" / "plan.md").exists()
            and (proj_dir / ".workflow" / "plan" / "index.md").exists()
            and (proj_dir / ".workflow" / "plan" / "agent-state.md").exists()
        )
        fw = generate_firmware(c2["revised_pinmap"], proj_dir / "firmware", project_name="esp32_weather_v2", framework="arduino")
        hdr_txt = (proj_dir / "firmware" / "include" / "board_pins.h").read_text(encoding="utf-8")
        synced = "#define PIN_BUZZER_BUZZER_CTRL 0" in hdr_txt and "#define PIN_TFT_SPI_SPI_SCK 4" in hdr_txt

    passed = val_new["passed"] and impact["locked_constraints_preserved"] and synced and resume_ok
    return {
        "case": "case_02",
        "passed": passed,
        "revised_rules_passed": val_new["passed"],
        "risk_level": impact["risk_level"],
        "locked_constraints_preserved": impact["locked_constraints_preserved"],
        "session_resume_ready": resume_ok,
        "blocks_added": impact["blast_radius"]["blocks_added"],
        "blocks_removed": impact["blast_radius"]["blocks_removed"],
        "firmware_synced": synced,
    }


def run_case_03() -> Dict[str, Any]:
    c1 = json.loads((ROOT / "tests" / "case_01_greenfield" / "spec.json").read_text(encoding="utf-8"))
    c3 = json.loads((ROOT / "tests" / "case_03_exception_self_heal" / "spec.json").read_text(encoding="utf-8"))

    # Subtest A: 220V + Strapping + PSRAM + Low LDO
    a = c3["subtest_a_hazard_and_strapping"]
    res_a = validate_hardware(a["architecture"], a["pinmap"])
    codes_a = {e["code"] for e in res_a["errors"]}
    a_ok = {"R002", "R004", "R005", "R009"}.issubset(codes_a)

    # Subtest B: Missing module datasheet -> WAIT_USER with product links (zero hallucination)
    res_b = evaluate_module_record(c3["subtest_b_missing_module_datasheet"])
    b_ok = (not res_b["verified"]) and res_b["agent_state"] == "WAIT_USER" and res_b["fabrication_blocked"]

    # Subtest C: Out-of-stock BOM detection + automatic LCSC substitute self-heal
    res_c = validate_hardware(c1["architecture"], c1["pinmap"], c3["subtest_c_out_of_stock_bom"], c1["board_config"])
    c_detected = any(e["code"] == "R014" for e in res_c["errors"])
    bom_check = validate_bom(c3["subtest_c_out_of_stock_bom"])
    c_substituted = False
    if bom_check["suggested_substitutions"]:
        healed_bom = json.loads(json.dumps(c3["subtest_c_out_of_stock_bom"]))
        sub_map = {s["ref"]: s["to_part"] for s in bom_check["suggested_substitutions"]}
        for it in healed_bom.get("items", []):
            if it.get("ref") in sub_map:
                it["lcsc_part"] = sub_map[it["ref"]]
                it["in_stock"] = True
                it["stock_status"] = "in_stock"
        res_c_healed = validate_hardware(c1["architecture"], c1["pinmap"], healed_bom, c1["board_config"])
        c_substituted = res_c_healed["passed"]

    # Subtest D: Closed-loop PCB 90-degree bend + silkscreen pad-overlap auto-heal to 0 Error / 0 Warning
    bad_pads = [
        {"des": "U1", "num": "3", "net": "SIG1", "x": 800, "y": 1200, "layer": 1, "size": ["RECT", 30, 30, 0]},
        {"des": "R1", "num": "1", "net": "SIG1", "x": 1000, "y": 1000, "layer": 1, "size": ["RECT", 30, 30, 0]},
    ]
    bad_pcb = {
        "board_w": 2362.0,
        "board_h": 1969.0,
        "antenna_keepout_y": 1650.0,
        "components": [{"des": "U1", "x": 1180, "y": 1320, "rot": 0}, {"des": "R1", "x": 820, "y": 500, "rot": 0}],
        "pads": bad_pads,
        "tracks": [
            {"net": "SIG1", "layer": 1, "x1": 800, "y1": 1200, "x2": 1000, "y2": 1200, "width": 8.0},
            {"net": "SIG1", "layer": 1, "x1": 1000, "y1": 1200, "x2": 1000, "y2": 1000, "width": 8.0},
        ],
        "vias": [],
    }
    pcb_before = check_pcb_layout(bad_pcb)
    rerouted = route_pcb_from_pads(bad_pads, board_w=2362, board_h=1969, antenna_keepout_y=1650)
    healed_pcb = dict(bad_pcb)
    healed_pcb["tracks"] = rerouted["tracks"]
    healed_pcb["vias"] = rerouted.get("vias", [])
    pcb_after = check_pcb_layout(healed_pcb)

    bad_silk_pads = [{"des": "C3", "num": "1", "x": 640, "y": 500, "layer": 1, "size": ["RECT", 32, 36, 0]}]
    bad_labels = [
        {"layer": 3, "text": "RST", "x": 640, "y": 500, "size": 36, "lw": 6, "rot": 0, "align": 5},
        {"layer": 3, "text": "BOOT", "x": 640, "y": 500, "size": 36, "lw": 6, "rot": 0, "align": 5},
    ]
    silk_before = check_silkscreen(bad_labels, bad_silk_pads, board_w=2362, board_h=1969)
    silk_after = auto_place_labels(bad_labels, bad_silk_pads, board_w=2362, board_h=1969)
    d_healed = (not pcb_before["passed"]) and pcb_after["passed"] and (not silk_before["passed"]) and silk_after["passed"]

    return {
        "case": "case_03",
        "passed": a_ok and b_ok and c_detected and d_healed,
        "subtest_a_hazard_strapping_blocked": a_ok,
        "subtest_a_codes": sorted(codes_a),
        "subtest_b_zero_hallucination_wait_user": b_ok,
        "subtest_c_out_of_stock_detected": c_detected,
        "subtest_c_auto_substitute_healed": c_substituted,
        "subtest_d_pcb_and_silk_self_healed": d_healed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run ESP32-Forge competition test cases")
    parser.add_argument("--case", choices=["case_01", "case_02", "case_03", "all"], default="all")
    args = parser.parse_args()

    runners = {"case_01": run_case_01, "case_02": run_case_02, "case_03": run_case_03}
    selected = list(runners.keys()) if args.case == "all" else [args.case]
    results = [runners[k]() for k in selected]
    all_passed = all(r["passed"] for r in results)
    print(json.dumps({"all_passed": all_passed, "results": results}, ensure_ascii=False, indent=2))
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
