#!/usr/bin/env python3
"""Single-Command Deterministic End-to-End Hardware Runner for ESP32-Forge (v1.8.0).

Eliminates multi-step LLM decision drift, excessive reasoning turns, and ad-hoc helper scripts
(`reframe_zones.py`, `grid_relayout.py`, `find_free_spot.py`, `carve_escape.py`) — especially
tuned for DeepSeek Harness (DSH) and other single-agent reasoning models!

Usage:
  # 1. Complete Schematic Phase (compile -> weighted split-pages -> place -> auto -> reposition -> wire -> draw-zones -> audit-live)
  python scripts/forge_run.py --stage sch --circuit hardware/circuit.json --project . --session <UUID>

  # 2. Complete PCB Phase (layout -> auto+shrink-wrap -> skip-import -> 45-deg A* route -> apply-route+silkscreen -> audit-live)
  python scripts/forge_run.py --stage pcb --project . --session <UUID> --layers 4

  # 3. Full End-to-End (sch + pcb in one shot)
  python scripts/forge_run.py --stage all --circuit hardware/circuit.json --project . --session <UUID> --layers 4
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent


def _run_step(name: str, cmd: List[str], timeout_s: int = 240) -> Dict[str, Any]:
    t0 = time.time()
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
    )
    elapsed = round(time.time() - t0, 2)
    stdout = (proc.stdout or "").strip()
    parsed: Any = None
    if stdout:
        # Try parsing last JSON object printed on stdout
        for start_idx in (stdout.rfind("\n{"), 0):
            if start_idx < 0:
                continue
            cand = stdout[start_idx:].strip()
            try:
                parsed = json.loads(cand)
                break
            except Exception:
                pass
    return {
        "step": name,
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "elapsed_s": elapsed,
        "parsed": parsed,
        "stderr": (proc.stderr or "").strip()[-400:] if proc.returncode != 0 else "",
    }


def build_stage_plan(
    stage: str,
    project_dir: Path,
    circuit_path: Optional[Path],
    session: str,
    layers: int,
    max_per_page: int = 30,
    skip_shrink_wrap: bool = False,
) -> Dict[str, Any]:
    hw = project_dir / "hardware"
    py = sys.executable
    plan: Dict[str, Any] = {
        "ok": True,
        "dry_run": True,
        "stage": stage,
        "project": str(project_dir),
        "layers": layers,
        "steps": [],
    }
    if stage in ("sch", "all"):
        cpath = circuit_path or (hw / "circuit.json")
        plan["steps"].extend(
            [
                {"step": "compile", "cmd": [py, str(SCRIPT_DIR / "netlist_to_board.py"), "compile", "--circuit", str(cpath), "--project", str(project_dir)]},
                {"step": "split_pages", "cmd": [py, str(SCRIPT_DIR / "sch_placer.py"), "split-pages", "--blueprint", str(hw / "sch_blueprint.json"), "--out-dir", str(hw / "pages"), "--max-per-page", str(max_per_page)]},
                {"step": "per_page_build", "note": "For each page 1..N: place -> sch_placer auto -> reposition -> wire --no-zones --auto-nc -> draw-zones"},
                {"step": "audit_sch", "cmd": [py, str(SCRIPT_DIR / "eda_bridge.py"), "audit-live", "--session", session or "<UUID>", "--kind", "sch", "--out-dir", str(hw / "reports")]},
            ]
        )
    if stage in ("pcb", "all"):
        auto_cmd = [py, str(SCRIPT_DIR / "pcb_placer.py"), "auto", "--blueprint", str(hw / "pcb_blueprint.json"), "--pads", str(hw / "pcb_pads.json"), "--out", str(hw / "pcb_blueprint.json")]
        if not skip_shrink_wrap:
            auto_cmd.append("--shrink-wrap")
        plan["steps"].extend(
            [
                {"step": "pcb_layout_import", "cmd": [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(hw / "pcb_blueprint.json"), "--session", session or "<UUID>", "--layers", str(layers), "--pads-out", str(hw / "pcb_pads.json")]},
                {"step": "pcb_placer_auto", "cmd": auto_cmd},
                {"step": "pcb_layout_refresh", "cmd": [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(hw / "pcb_blueprint.json"), "--session", session or "<UUID>", "--layers", str(layers), "--skip-import", "--pads-out", str(hw / "pcb_pads.json")]},
                {"step": "pcb_route", "cmd": [py, str(SCRIPT_DIR / "pcb_router.py"), "--pads-json", str(hw / "pcb_pads.json"), "--out", str(hw / "route_plan.json"), "--layers", str(layers)]},
                {"step": "pcb_apply_route", "cmd": [py, str(SCRIPT_DIR / "pcb_builder.py"), "apply-route", "--plan", str(hw / "route_plan.json"), "--session", session or "<UUID>"]},
                {"step": "audit_pcb", "cmd": [py, str(SCRIPT_DIR / "eda_bridge.py"), "audit-live", "--session", session or "<UUID>", "--kind", "pcb", "--out-dir", str(hw / "reports")]},
            ]
        )
    return plan


def run_sch_stage(
    project_dir: Path,
    circuit_path: Path,
    session: str,
    max_per_page: int = 30,
) -> Dict[str, Any]:
    t_stage = time.time()
    hw = project_dir / "hardware"
    pages_dir = hw / "pages"
    reports_dir = hw / "reports"
    pages_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    timings: Dict[str, float] = {}

    # 1. Compile circuit.json (0.05s offline pin check + U1 MCU lock!)
    r_cmp = _run_step(
        "compile",
        [py, str(SCRIPT_DIR / "netlist_to_board.py"), "compile", "--circuit", str(circuit_path), "--project", str(project_dir)],
        timeout_s=60,
    )
    timings["compile_s"] = r_cmp["elapsed_s"]
    if not r_cmp["ok"]:
        return {"ok": False, "stage": "sch", "failed_step": "compile", "detail": r_cmp, "timings": timings}

    # 2. Weighted heavy-IC multi-page split
    r_sp = _run_step(
        "split_pages",
        [
            py,
            str(SCRIPT_DIR / "sch_placer.py"),
            "split-pages",
            "--blueprint",
            str(hw / "sch_blueprint.json"),
            "--out-dir",
            str(pages_dir),
            "--max-per-page",
            str(max_per_page),
        ],
        timeout_s=60,
    )
    timings["split_pages_s"] = r_sp["elapsed_s"]
    if not r_sp["ok"]:
        return {"ok": False, "stage": "sch", "failed_step": "split_pages", "detail": r_sp, "timings": timings}

    sp_parsed = r_sp.get("parsed") or {}
    page_files = sp_parsed.get("page_files") or [str(hw / "sch_blueprint.json")]

    # 3. Deterministic per-page build: place -> auto -> reposition -> wire --no-zones --auto-nc -> draw-zones
    page_reports: List[Dict[str, Any]] = []
    for idx, pf in enumerate(page_files, 1):
        bp_path = Path(pf)
        pins_path = pages_dir / f"pins_{idx}.json"
        tp0 = time.time()

        r_pl = _run_step(
            f"p{idx}_place",
            [py, str(SCRIPT_DIR / "sch_builder.py"), "place", "--blueprint", str(bp_path), "--page-index", str(idx), "--session", session, "--pins-out", str(pins_path)],
            timeout_s=150,
        )
        if not r_pl["ok"]:
            # Auto-retry once on transient JLCEDA cloud batchSearchDevices hiccup (place is idempotent!)
            r_pl = _run_step(
                f"p{idx}_place_retry",
                [py, str(SCRIPT_DIR / "sch_builder.py"), "place", "--blueprint", str(bp_path), "--page-index", str(idx), "--session", session, "--pins-out", str(pins_path)],
                timeout_s=150,
            )
        if not r_pl["ok"]:
            return {"ok": False, "stage": "sch", "failed_step": f"p{idx}_place", "detail": r_pl, "timings": timings}

        r_au = _run_step(
            f"p{idx}_auto",
            [py, str(SCRIPT_DIR / "sch_placer.py"), "auto", "--blueprint", str(bp_path), "--pins", str(pins_path), "--out", str(bp_path)],
            timeout_s=60,
        )
        if not r_au["ok"]:
            return {"ok": False, "stage": "sch", "failed_step": f"p{idx}_auto", "detail": r_au, "timings": timings}

        r_rp = _run_step(
            f"p{idx}_reposition",
            [py, str(SCRIPT_DIR / "sch_builder.py"), "reposition", "--blueprint", str(bp_path), "--page-index", str(idx), "--session", session, "--pins-out", str(pins_path)],
            timeout_s=90,
        )
        if not r_rp["ok"]:
            return {"ok": False, "stage": "sch", "failed_step": f"p{idx}_reposition", "detail": r_rp, "timings": timings}

        # Skip redundant full-project ERC on intermediate pages 1..N-1 (step 4 `audit-live` runs authoritative global ERC!)
        wire_cmd = [py, str(SCRIPT_DIR / "sch_builder.py"), "wire", "--blueprint", str(bp_path), "--pins", str(pins_path), "--session", session, "--no-zones", "--auto-nc", "--skip-erc"]
        r_wr = _run_step(f"p{idx}_wire", wire_cmd, timeout_s=150)
        if not r_wr["ok"]:
            return {"ok": False, "stage": "sch", "failed_step": f"p{idx}_wire", "detail": r_wr, "timings": timings}

        dz_cmd = [py, str(SCRIPT_DIR / "sch_builder.py"), "draw-zones", "--blueprint", str(bp_path), "--page-index", str(idx), "--session", session, "--out", str(bp_path)]
        if idx < len(page_files):
            dz_cmd.append("--skip-erc")
        r_dz = _run_step(f"p{idx}_draw_zones", dz_cmd, timeout_s=90)
        if not r_dz["ok"]:
            return {"ok": False, "stage": "sch", "failed_step": f"p{idx}_draw_zones", "detail": r_dz, "timings": timings}

        p_sec = round(time.time() - tp0, 2)
        timings[f"page_{idx}_s"] = p_sec
        wr_val = r_wr.get("parsed") or {}
        page_reports.append(
            {
                "page": idx,
                "elapsed_s": p_sec,
                "unresolved": wr_val.get("unresolved", []),
                "collisions": wr_val.get("collisions", []),
                "electricalErcPassed": wr_val.get("electricalErcPassed"),
            }
        )

    # 4. Final live schematic ERC + PNG export
    r_aud = _run_step(
        "audit_sch",
        [py, str(SCRIPT_DIR / "eda_bridge.py"), "audit-live", "--session", session, "--kind", "sch", "--out-dir", str(reports_dir)],
        timeout_s=120,
    )
    timings["audit_sch_s"] = r_aud["elapsed_s"]
    timings["sch_total_s"] = round(time.time() - t_stage, 2)
    aud_val = r_aud.get("parsed") or {}
    aud_sum = aud_val.get("summary") or {}
    cmp_val = r_cmp.get("parsed") or {}
    rec_layers = int(cmp_val.get("recommended_layers") or cmp_val.get("layers") or 2)
    elec_ok = bool(aud_sum.get("electricalErcPassed", aud_sum.get("ercPassed", False)))
    return {
        "ok": r_aud["ok"] and elec_ok,
        "stage": "sch",
        "page_count": len(page_files),
        "pages": page_reports,
        "electricalErcPassed": elec_ok,
        "electricalErcCount": aud_sum.get("electricalErcCount", aud_sum.get("ercCount", 0)),
        "rawErcCount": aud_sum.get("ercCount", 0),
        "ready_for_pcb": elec_ok,
        "recommended_layers": rec_layers,
        "layer_hint": cmp_val.get("layer_hint"),
        "page_previews": aud_val.get("page_previews") or ([aud_val["preview"]] if aud_val.get("preview") else []),
        "report": aud_val.get("report"),
        "timings": timings,
        "next_action": f"Inspect schematic PNG(s) once; if clean, run: python scripts/forge_run.py --stage pcb --project {project_dir} --session {session} --layers {rec_layers}",
    }


def _route_hints(report: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("blocker_components", "recommended_action", "next_fix_cmd", "fix_note")
    return {key: report[key] for key in keys if key in report}


def run_pcb_stage(
    project_dir: Path,
    session: str,
    layers: int,
    skip_shrink_wrap: bool = False,
) -> Dict[str, Any]:
    t_stage = time.time()
    hw = project_dir / "hardware"
    reports_dir = hw / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    bp_path = hw / "pcb_blueprint.json"
    pads_path = hw / "pcb_pads.json"
    route_path = hw / "route_plan.json"
    py = sys.executable
    timings: Dict[str, float] = {}

    # 1. Import netlist from schematic & place initial PCB parts
    r_lay1 = _run_step(
        "pcb_layout_import",
        [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(bp_path), "--session", session, "--layers", str(layers), "--pads-out", str(pads_path)],
        timeout_s=150,
    )
    timings["pcb_import_s"] = r_lay1["elapsed_s"]
    if not pads_path.exists() or not (r_lay1["ok"] or (r_lay1.get("parsed") or {}).get("body_overlaps")):
        return {"ok": False, "stage": "pcb", "failed_step": "pcb_layout_import", "detail": r_lay1, "timings": timings}

    # 2. Pin-Aware auto-placement + same-edge multi-connector slotting + shrink-wrap
    auto_cmd = [py, str(SCRIPT_DIR / "pcb_placer.py"), "auto", "--blueprint", str(bp_path), "--pads", str(pads_path), "--out", str(bp_path)]
    if not skip_shrink_wrap:
        auto_cmd.append("--shrink-wrap")
    r_auto = _run_step("pcb_placer_auto", auto_cmd, timeout_s=60)
    timings["pcb_placer_s"] = r_auto["elapsed_s"]
    if not r_auto["ok"]:
        return {"ok": False, "stage": "pcb", "failed_step": "pcb_placer_auto", "detail": r_auto, "timings": timings}

    # 3. Fast 3s skip-import refresh (with up to 1 automatic overlap cleanup pass if body_overlaps remain)
    r_lay2 = _run_step(
        "pcb_layout_refresh",
        [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(bp_path), "--session", session, "--layers", str(layers), "--skip-import", "--pads-out", str(pads_path)],
        timeout_s=120,
    )
    timings["pcb_refresh_s"] = r_lay2["elapsed_s"]
    if not r_lay2["ok"] and (r_lay2.get("parsed") or {}).get("body_overlaps"):
        # One automatic non-shrink separation retry to resolve any post-shrink micro-overlap
        cleanup = _run_step(
            "pcb_placer_cleanup",
            [py, str(SCRIPT_DIR / "pcb_placer.py"), "auto", "--blueprint", str(bp_path), "--pads", str(pads_path), "--out", str(bp_path)],
            timeout_s=60,
        )
        if not cleanup["ok"]:
            return {"ok": False, "stage": "pcb", "failed_step": "pcb_placer_cleanup", "detail": cleanup, "timings": timings}
        r_lay2 = _run_step(
            "pcb_layout_refresh_2",
            [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(bp_path), "--session", session, "--layers", str(layers), "--skip-import", "--pads-out", str(pads_path)],
            timeout_s=120,
        )
        timings["pcb_refresh_retry_s"] = r_lay2["elapsed_s"]

    if not r_lay2["ok"] or (r_lay2.get("parsed") or {}).get("body_overlaps"):
        return {"ok": False, "stage": "pcb", "failed_step": "pcb_layout_refresh", "detail": r_lay2, "timings": timings}

    # 4. Deterministic 45-deg A* routing (with fine-pitch LQFP-48 odd/even fanout & 4L Inner1/Inner2 via stitching)
    if route_path.exists():
        route_path.unlink()
    r_rt = _run_step(
        "pcb_route",
        [py, str(SCRIPT_DIR / "pcb_router.py"), "--pads-json", str(pads_path), "--out", str(route_path), "--layers", str(layers), "--repair"],
        timeout_s=300,
    )
    timings["pcb_route_s"] = r_rt["elapsed_s"]
    rt_val = r_rt.get("parsed")
    if not isinstance(rt_val, dict):
        rt_val = {}
    if not r_rt["ok"] or not route_path.exists() or not rt_val.get("passed"):
        return {"ok": False, "stage": "pcb", "failed_step": "pcb_route", "detail": r_rt,
                "timings": timings, **_route_hints(rt_val)}

    # 5. Apply tracks, vias, multi-layer copper pours, and 2D bitmap auto-silkscreen
    # (Always proceed to step 6 `audit-live` even if drcCount > 0 so the user & AI get the 2D render + exact DRC details!)
    r_ap = _run_step(
        "pcb_apply_route",
        [py, str(SCRIPT_DIR / "pcb_builder.py"), "apply-route", "--plan", str(route_path), "--session", session],
        timeout_s=300,
    )
    timings["pcb_apply_silk_s"] = r_ap["elapsed_s"]
    if not isinstance(r_ap.get("parsed"), dict):
        return {"ok": False, "stage": "pcb", "failed_step": "pcb_apply_route", "detail": r_ap, "timings": timings}

    # 6. Live native DRC + 2D render + 4-quadrant zoom crops
    r_aud = _run_step(
        "audit_pcb",
        [py, str(SCRIPT_DIR / "eda_bridge.py"), "audit-live", "--session", session, "--kind", "pcb", "--out-dir", str(reports_dir)],
        timeout_s=150,
    )
    timings["audit_pcb_s"] = r_aud["elapsed_s"]
    timings["pcb_total_s"] = round(time.time() - t_stage, 2)

    ap_val = r_ap.get("parsed") or {}
    aud_val = r_aud.get("parsed") or {}
    aud_sum = aud_val.get("summary") or {}
    auto_val = r_auto.get("parsed") or {}
    silk_val = ap_val.get("bitmap_silkscreen") or {}
    out_pcb: Dict[str, Any] = {
        "ok": bool(r_ap["ok"] and r_aud["ok"] and aud_sum.get("drcPassed") and aud_sum.get("drcCount") == 0 and rt_val.get("passed")),
        "stage": "pcb",
        "layers": layers,
        "board_mm": (auto_val.get("after_score") or {}).get("board_mm"),
        "board_utilization_pct": (auto_val.get("after_score") or {}).get("board_utilization_pct"),
        "route_passed": bool(rt_val.get("passed")),
        "failed_connections_count": len(rt_val.get("failed_connections") or []),
        "failed_connections_sample": (rt_val.get("failed_connections") or [])[:12],
        "silkscreen": {
            "ok": silk_val.get("ok"),
            "designators_applied": silk_val.get("applied", 0),
            "annotations_created": silk_val.get("annotations_created", 0),
            "annotation_texts": (silk_val.get("annotation_texts") or [])[:30],
        },
        "drcPassed": bool(aud_sum.get("drcPassed")),
        "drcCount": aud_sum.get("drcCount", 0),
        "drcDetails": (aud_sum.get("drcDetails") or [])[:5],
        "preview_2d": aud_val.get("preview_2d"),
        "pcb_zoom_crops": [c.get("path") for c in (aud_val.get("pcb_zoom_crops") or [])],
        "report": aud_val.get("report"),
        "timings": timings,
    }
    out_pcb.update(_route_hints(rt_val))
    return out_pcb


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Single-Command Deterministic ESP32-Forge Runner (v1.8.0)")
    parser.add_argument("--stage", choices=["sch", "pcb", "all"], required=True, help="Stage to execute: sch, pcb, or all")
    parser.add_argument("--project", required=True, help="Target project directory (contains hardware/)")
    parser.add_argument("--circuit", help="Path to hardware/circuit.json (default: <project>/hardware/circuit.json)")
    parser.add_argument("--session", default="", help="Live JLCEDA session UUID (omit with --dry-run)")
    parser.add_argument("--layers", type=int, choices=[2, 4, 6], default=None, help="PCB copper layers (auto-read from circuit/pcb_blueprint if omitted)")
    parser.add_argument("--max-per-page", type=int, default=30, help="Max schematic visual weight per A3 page (default: 30)")
    parser.add_argument("--skip-shrink-wrap", action="store_true", help="Skip PCB auto-shrink-wrap")
    parser.add_argument("--dry-run", action="store_true", help="Print execution plan JSON without invoking JLCEDA")
    args = parser.parse_args(argv)

    proj = Path(args.project).resolve()
    cpath = Path(args.circuit).resolve() if args.circuit else (proj / "hardware" / "circuit.json")
    layers = args.layers
    if layers is None:
        for cand in (proj / "hardware" / "pcb_blueprint.json", cpath):
            if cand.exists():
                try:
                    layers = int(json.loads(cand.read_text(encoding="utf-8")).get("layers", 2) or 2)
                    break
                except Exception:
                    pass
    layers = layers if layers in (2, 4, 6) else 2

    if args.dry_run:
        plan = build_stage_plan(
            args.stage,
            proj,
            cpath,
            args.session,
            layers,
            max_per_page=args.max_per_page,
            skip_shrink_wrap=args.skip_shrink_wrap,
        )
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0

    if not args.session:
        print(json.dumps({"ok": False, "error": "--session is required unless --dry-run is set"}))
        return 2

    if args.stage == "sch":
        res = run_sch_stage(proj, cpath, args.session, max_per_page=args.max_per_page)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.stage == "pcb":
        res = run_pcb_stage(proj, args.session, layers=layers, skip_shrink_wrap=args.skip_shrink_wrap)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    # stage == "all"
    res_sch = run_sch_stage(proj, cpath, args.session, max_per_page=args.max_per_page)
    if not res_sch.get("ok"):
        print(json.dumps({"ok": False, "stage": "all", "sch": res_sch}, ensure_ascii=False, indent=2))
        return 1
    res_pcb = run_pcb_stage(proj, args.session, layers=layers, skip_shrink_wrap=args.skip_shrink_wrap)
    out = {"ok": bool(res_sch.get("ok") and res_pcb.get("ok")), "stage": "all", "sch": res_sch, "pcb": res_pcb, **_route_hints(res_pcb)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
