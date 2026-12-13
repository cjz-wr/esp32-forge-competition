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
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent


def _run_step(name: str, cmd: List[str], timeout_s: int = 240) -> Dict[str, Any]:
    t0 = time.time()
    child_env = os.environ.copy()
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=child_env,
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
    if stage == "reroute":
        plan["steps"].extend(
            [
                {"step": "pcb_layout_refresh", "cmd": [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(hw / "pcb_blueprint.json"), "--session", session or "<UUID>", "--layers", str(layers), "--skip-import", "--pads-out", str(hw / "pcb_pads.json")]},
                {"step": "pcb_route", "cmd": [py, str(SCRIPT_DIR / "pcb_router.py"), "--pads-json", str(hw / "pcb_pads.json"), "--out", str(hw / "route_plan.json"), "--layers", str(layers), "--repair"]},
                {"step": "pcb_apply_route", "cmd": [py, str(SCRIPT_DIR / "pcb_builder.py"), "apply-route", "--plan", str(hw / "route_plan.json"), "--session", session or "<UUID>"]},
                {"step": "audit_pcb", "cmd": [py, str(SCRIPT_DIR / "eda_bridge.py"), "audit-live", "--session", session or "<UUID>", "--kind", "pcb", "--out-dir", str(hw / "reports")]},
            ]
        )
    if stage == "silk":
        plan["steps"].extend(
            [
                {"step": "pcb_silkscreen_fix", "cmd": [py, str(SCRIPT_DIR / "pcb_silkscreen.py"), "fix", "--session", session or "<UUID>", "--out", str(hw / "reports" / "silkscreen_report.json")]},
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
    preview_hashes = set()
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
        r_wr = _run_step(f"p{idx}_wire", wire_cmd, timeout_s=180)
        if not r_wr["ok"] and r_wr.get("returncode") == 3:
            # Retry once on transient JLCEDA Pro IPC cold-start timeout (returncode 3)
            r_wr = _run_step(f"p{idx}_wire_retry", wire_cmd, timeout_s=180)
        if not r_wr["ok"]:
            return {"ok": False, "stage": "sch", "failed_step": f"p{idx}_wire", "detail": r_wr, "timings": timings}

        dz_cmd = [py, str(SCRIPT_DIR / "sch_builder.py"), "draw-zones", "--blueprint", str(bp_path), "--page-index", str(idx), "--session", session, "--out", str(bp_path)]
        dz_cmd.append("--skip-erc")  # one authoritative project audit below
        r_dz = _run_step(f"p{idx}_draw_zones", dz_cmd, timeout_s=90)
        if not r_dz["ok"]:
            return {"ok": False, "stage": "sch", "failed_step": f"p{idx}_draw_zones", "detail": r_dz, "timings": timings}

        # Single-round bounded auto-heal for zone_overflows carrying exact suggested_move_group hints (e.g. tall U1 poking above zone top)
        dz_parsed = r_dz.get("parsed") or {}
        ov_shifts: Dict[Tuple[float, float], List[str]] = {}
        for ov in (dz_parsed.get("zone_overflows") or []):
            if isinstance(ov, dict) and ov.get("ref") and isinstance(ov.get("suggested_move_group"), dict):
                smg = ov["suggested_move_group"]
                sdx, sdy = float(smg.get("dx", 0.0)), float(smg.get("dy", 0.0))
                if abs(sdx) >= 10.0 or abs(sdy) >= 10.0:
                    ov_shifts.setdefault((sdx, sdy), []).append(str(ov["ref"]))
        if ov_shifts:
            moved_any = False
            for (sdx, sdy), srefs in ov_shifts.items():
                r_smv = _run_step(
                    f"p{idx}_overflow_heal_move",
                    [py, str(SCRIPT_DIR / "sch_builder.py"), "move-group", "--blueprint", str(bp_path), "--refs", ",".join(srefs),
                     "--dx", str(int(round(sdx))), "--dy", str(int(round(sdy))), "--page-index", str(idx),
                     "--session", session, "--pins-out", str(pins_path), "--out", str(bp_path)],
                    timeout_s=90,
                )
                if r_smv["ok"]:
                    moved_any = True
            if moved_any:
                r_wr_h = _run_step(f"p{idx}_overflow_heal_wire", wire_cmd, timeout_s=180)
                if r_wr_h["ok"]:
                    r_wr = r_wr_h
                    r_dz_h = _run_step(f"p{idx}_overflow_heal_zones", dz_cmd, timeout_s=90)
                    if r_dz_h["ok"]:
                        r_dz = r_dz_h

        # Capture while this page is active. Intermediate captures use the
        # visual-only audit path to avoid running a project ERC for every page.
        last = idx == len(page_files)
        audit_cmd = [py, str(SCRIPT_DIR / "eda_bridge.py"), "audit-live", "--session", session,
                     "--kind", "sch", "--out-dir", str(reports_dir if last else reports_dir / f"page_{idx}")]
        if not last:
            audit_cmd.extend(["--stage", "place"])
        r_aud = _run_step("audit_sch" if last else f"p{idx}_preview", audit_cmd, timeout_s=120)
        timings[f"audit_page_{idx}_s"] = r_aud["elapsed_s"]
        aud_val = r_aud.get("parsed") or {}
        aud_sum = aud_val.get("summary") or {}
        dz = r_dz.get("parsed") or {}
        wr_val = r_wr.get("parsed") or {}
        issues = []
        for key in ("unresolved", "collisions"):
            if wr_val.get(key):
                issues.append(key)
        if dz.get("zone_overflows") is None:
            issues.append("missing_zone_report")
        elif dz["zone_overflows"]:
            issues.append("zone_overflows")
        geometry = aud_sum.get("overlaps")
        if not isinstance(geometry, dict) or "overlaps" not in geometry:
            issues.append("missing_overlap_report")
        elif geometry["overlaps"] or geometry.get("uncheckedComponents"):
            issues.append("component_overlaps_or_unchecked")
        preview = None
        if not r_aud["ok"] or aud_sum.get("activePageIndex") != idx:
            issues.append("wrong_or_missing_page")
        elif aud_val.get("preview"):
            source = Path(aud_val["preview"])
            if source.is_file():
                data = source.read_bytes()
                if data.startswith(b"\x89PNG\r\n\x1a\n"):
                    fingerprint = hashlib.sha256(data).digest()
                    if fingerprint in preview_hashes:
                        issues.append("duplicate_preview")
                    preview_hashes.add(fingerprint)
                    dest = reports_dir / f"schematic_page_{idx}.png"
                    dest.write_bytes(data)
                    preview = str(dest)
        if not preview:
            issues.append("missing_preview")
        p_sec = round(time.time() - tp0, 2)
        timings[f"page_{idx}_s"] = p_sec
        page_reports.append({
            "page": idx, "elapsed_s": p_sec, "preview": preview, "issues": issues,
            "zone_overflows": dz.get("zone_overflows", []), "overlaps": geometry,
            "unresolved": wr_val.get("unresolved", []), "collisions": wr_val.get("collisions", []),
            "electricalErcPassed": aud_sum.get("electricalErcPassed") if last else None,
        })

    timings["audit_sch_s"] = sum(timings[f"audit_page_{idx}_s"] for idx in range(1, len(page_files) + 1))
    visual_report = reports_dir / "schematic_visual_audit.json"
    failed_pages = [p["page"] for p in page_reports if p["issues"]]
    visual_report.write_text(json.dumps({"failed_pages": failed_pages, "pages": page_reports},
                                        ensure_ascii=False, indent=2), encoding="utf-8")
    timings["sch_total_s"] = round(time.time() - t_stage, 2)
    aud_val = r_aud.get("parsed") or {}
    aud_sum = aud_val.get("summary") or {}
    cmp_val = r_cmp.get("parsed") or {}
    rec_layers = int(cmp_val.get("recommended_layers") or cmp_val.get("layers") or 2)
    elec_ok = bool(aud_sum.get("electricalErcPassed", aud_sum.get("ercPassed", False)))
    erc_ok = bool(r_aud["ok"] and elec_ok and aud_sum.get("electricalErcCount", aud_sum.get("ercCount")) == 0)
    sch_ok = erc_ok and not failed_pages
    rep_file = aud_val.get("report") or str(reports_dir / "live_sch_audit.json")
    if sch_ok:
        sch_state = "SCH_VERIFIED"
        blocked_stages: List[str] = []
        next_act = f"Inspect schematic PNG(s) once; if clean, run: python scripts/forge_run.py --stage pcb --project {project_dir} --session {session} --layers {rec_layers} --resume --auto-heal"
    elif erc_ok:
        sch_state = "SCH_VISUAL_FAILED"
        blocked_stages = ["pcb", "manufacturing"]
        next_act = f"REVIEW_SCHEMATIC: pages {failed_pages}, see {visual_report}"
    else:
        sch_state = "SCH_ERC_FAILED"
        blocked_stages = ["pcb", "manufacturing"]
        next_act = f"REPAIR_ERC: python scripts/troubleshoot_tree.py diagnose --report {rep_file}"
    return {
        "ok": sch_ok,
        "state": sch_state,
        "can_continue": sch_ok,
        "blocked_stages": blocked_stages,
        "stage": "sch",
        "page_count": len(page_files),
        "pages": page_reports,
        "electricalErcPassed": elec_ok,
        "electricalErcCount": aud_sum.get("electricalErcCount", aud_sum.get("ercCount", 0)),
        "rawErcCount": aud_sum.get("ercCount", 0),
        "ready_for_pcb": sch_ok,
        "recommended_layers": rec_layers,
        "layer_hint": cmp_val.get("layer_hint"),
        "page_previews": [p["preview"] for p in page_reports if p["preview"]],
        "visual_report": str(visual_report),
        "failed_pages": failed_pages,
        "report": rep_file,
        "timings": timings,
        "next_action": next_act,
    }


def _route_hints(report: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("blocker_components", "recommended_action", "next_fix_cmd", "fix_note", "congestion_diagnosis", "surgical_patch")
    return {key: report[key] for key in keys if key in report}


def _nearest_movable_neighbors(
    pads_path: Path,
    failed_connections: List[str],
    edge_prefixes: Tuple[str, ...],
) -> List[str]:
    """When the blocked pad belongs to an immovable edge module (e.g. U1 ESP32-WROOM or FPC1),
    find the nearest 2 movable interior components (R*/C*/L*/Q*/D*/U2+) crowding that pad so
    --auto-heal opens a real fanout corridor instead of shoving U1 off the board edge!"""
    if not pads_path.exists() or not failed_connections:
        return []
    try:
        raw = json.loads(pads_path.read_text(encoding="utf-8"))
        payload = raw["parsed"]["value"] if "parsed" in raw and isinstance(raw["parsed"], dict) else raw
        pads = payload.get("pads") or []
    except Exception:
        return []
    pad_xy: Dict[str, Tuple[float, float]] = {}
    comp_pts: Dict[str, List[Tuple[float, float]]] = {}
    for p in pads:
        des = str(p.get("des") or "")
        num = str(p.get("num") or "")
        if not des:
            continue
        xy = (float(p.get("x", 0.0)), float(p.get("y", 0.0)))
        pad_xy[f"{des}.{num}"] = xy
        comp_pts.setdefault(des, []).append(xy)
    fail_pts: List[Tuple[float, float]] = []
    for fc in failed_connections[:4]:
        tag = fc.split(":", 1)[1].strip() if ":" in fc else ""
        if tag in pad_xy:
            fail_pts.append(pad_xy[tag])
    if not fail_pts:
        return []
    scored: List[Tuple[float, str]] = []
    for des, pts in comp_pts.items():
        du = des.upper()
        if du == "U1" or du.startswith(edge_prefixes) or du.startswith(("MH", "FPC", "LCD")):
            continue
        cx = sum(x for x, _ in pts) / len(pts)
        cy = sum(y for _, y in pts) / len(pts)
        min_d = min(((cx - fx) ** 2 + (cy - fy) ** 2) ** 0.5 for fx, fy in fail_pts)
        if min_d <= 550.0:  # within ~14mm of failing pad
            scored.append((min_d, des))
    scored.sort()
    return [des for _, des in scored[:2]]


def _needs_netlist_resync(hw: Path, pads_path: Path, reports_dir: Path) -> bool:
    """Detect when Schematic->PCB netlist/Unique-ID import MUST run even under --stage reroute (--keep-placement).
    Triggers when:
    1) pcb_pads.json does not exist yet;
    2) Any schematic artifact (sch_blueprint.json, pages/page_*.json, live_sch_audit.json) is newer than pcb_pads.json
       (re-running `sch_builder.py place` recreates component Unique IDs in JLCEDA Pro!);
    3) The previous live_pcb_audit.json reported a `Netlist Error` (Schematic<->PCB Unique ID mismatch).
    """
    if not pads_path.exists():
        return True
    try:
        pads_mtime = pads_path.stat().st_mtime
    except OSError:
        return True

    sch_candidates: List[Path] = [hw / "sch_blueprint.json", reports_dir / "live_sch_audit.json"]
    pages_dir = hw / "pages"
    if pages_dir.is_dir():
        sch_candidates.extend(sorted(pages_dir.glob("page_*.json")))
    for cand in sch_candidates:
        if cand.exists():
            try:
                if cand.stat().st_mtime > pads_mtime + 1e-6:
                    return True
            except OSError:
                continue

    pcb_audit = reports_dir / "live_pcb_audit.json"
    if pcb_audit.exists():
        try:
            raw = json.loads(pcb_audit.read_text(encoding="utf-8-sig"))
            details = raw.get("drcDetails") or (raw.get("summary") or {}).get("drcDetails") or []
            for item in details:
                if isinstance(item, dict):
                    hay = " ".join(str(item.get(k) or "") for k in ("name", "rule", "type", "message")).lower()
                    if "netlist" in hay:
                        return True
        except Exception:
            pass
    return False


def _forge_route_signature(pads_path: Path, route_path: Path, layers: int, *, session: str = "") -> str:
    """Full upstream dependency SHA-256 signature for --resume cache invalidation.
    Hashes router + ALL upstream design files (circuit.json, sch_blueprint.json, pcb_blueprint.json)
    plus pcb_pads.json, route_plan.json, layer count, and EDA session ID so ANY upstream edit
    immediately invalidates the cached route!"""
    hw = pads_path.parent
    digest = hashlib.sha256()
    digest.update(f"layers={layers}:session={session}:v1.9.1".encode("utf-8"))
    for opt_name in ("circuit.json", "sch_blueprint.json", "pcb_blueprint.json"):
        up = hw / opt_name
        if up.exists():
            digest.update(opt_name.encode("ascii"))
            digest.update(hashlib.sha256(up.read_bytes()).digest())
        else:
            digest.update(f"missing:{opt_name}".encode("ascii"))
    for p in (SCRIPT_DIR / "pcb_router.py", pads_path, route_path):
        digest.update(hashlib.sha256(p.read_bytes()).digest())
    return digest.hexdigest()


def summarize_brief(result: Dict[str, Any], full_report_path: Optional[Path] = None) -> Dict[str, Any]:
    """Compress verbose forge_run JSON to a <200-token decision summary for weak/lite models."""
    out: Dict[str, Any] = {
        "ok": bool(result.get("ok")),
        "stage": result.get("stage"),
        "state": result.get("state") or ("VERIFIED" if result.get("ok") else "FAILED"),
        "can_continue": bool(result.get("can_continue", result.get("ok"))),
    }
    if result.get("failed_pages"):
        out["failed_pages"] = result["failed_pages"]
        out["visual_report"] = result["visual_report"]
    if result.get("blocked_stages"):
        out["blocked_stages"] = result["blocked_stages"]
    if result.get("failed_step"):
        out["failed_step"] = result["failed_step"]
    if "layers" in result:
        out["layers"] = result["layers"]
    if "recommended_layers" in result:
        out["recommended_layers"] = result["recommended_layers"]
    if "electricalErcCount" in result:
        out["erc"] = result["electricalErcCount"]
    if "drcCount" in result:
        out["drc"] = result["drcCount"]
    if "failed_connections_count" in result:
        out["unrouted"] = result["failed_connections_count"]
    if result.get("route_reused"):
        out["route_reused"] = True
    if result.get("netlist_resynced"):
        out["netlist_resynced"] = True
    if result.get("silkscreen"):
        sk = result["silkscreen"]
        out["silk_annotations"] = sk.get("annotations_created", 0)
    if result.get("preview_2d"):
        out["preview"] = result["preview_2d"]
    elif result.get("page_previews"):
        out["preview"] = result["page_previews"][0]
        out["page_previews"] = result["page_previews"]
    for k in ("blocker_components", "recommended_action", "next_fix_cmd", "next_action"):
        if result.get(k):
            out[k] = result[k]
    if full_report_path:
        out["full_report"] = str(full_report_path)
    return out


def run_silk_stage(
    project_dir: Path,
    session: str,
    *,
    board_title: Optional[str] = None,
) -> Dict[str, Any]:
    """3-second fast path: refresh 2D bitmap designators + functional silkscreen annotations & re-audit PCB."""
    t_stage = time.time()
    hw = project_dir / "hardware"
    reports_dir = hw / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    bp_path = hw / "pcb_blueprint.json"
    silk_rep_path = reports_dir / "silkscreen_report.json"
    py = sys.executable
    timings: Dict[str, float] = {}

    effective_title = board_title
    if not effective_title and bp_path.exists():
        try:
            effective_title = json.loads(bp_path.read_text(encoding="utf-8")).get("board_title") or None
        except Exception:
            effective_title = None

    silk_cmd = [py, str(SCRIPT_DIR / "pcb_silkscreen.py"), "fix", "--session", session, "--out", str(silk_rep_path)]
    if effective_title:
        silk_cmd.extend(["--title", str(effective_title)])
    r_silk = _run_step("pcb_silkscreen_fix", silk_cmd, timeout_s=120)
    timings["pcb_silkscreen_s"] = r_silk["elapsed_s"]
    if not r_silk["ok"]:
        return {"ok": False, "stage": "silk", "failed_step": "pcb_silkscreen_fix", "detail": r_silk, "timings": timings}

    r_aud = _run_step(
        "audit_pcb",
        [py, str(SCRIPT_DIR / "eda_bridge.py"), "audit-live", "--session", session, "--kind", "pcb", "--out-dir", str(reports_dir)],
        timeout_s=150,
    )
    timings["audit_pcb_s"] = r_aud["elapsed_s"]
    timings["silk_total_s"] = round(time.time() - t_stage, 2)
    silk_val = r_silk.get("parsed") or {}
    aud_val = r_aud.get("parsed") or {}
    aud_sum = aud_val.get("summary") or {}
    return {
        "ok": bool(r_silk["ok"] and r_aud["ok"]),
        "stage": "silk",
        "silkscreen": {
            "ok": silk_val.get("ok"),
            "designators_applied": silk_val.get("applied", 0),
            "annotations_created": silk_val.get("annotations_created", 0),
            "annotation_texts": (silk_val.get("annotation_texts") or [])[:30],
        },
        "drcPassed": bool(aud_sum.get("drcPassed")),
        "drcCount": aud_sum.get("drcCount", 0),
        "preview_2d": aud_val.get("preview_2d"),
        "pcb_zoom_crops": [c.get("path") for c in (aud_val.get("pcb_zoom_crops") or [])],
        "report": aud_val.get("report"),
        "timings": timings,
    }


def run_pcb_stage(
    project_dir: Path,
    session: str,
    layers: int,
    skip_shrink_wrap: bool = False,
    *,
    resume: bool = False,
    auto_heal: bool = False,
    max_heal_rounds: int = 2,
    keep_placement: bool = False,
) -> Dict[str, Any]:
    t_stage = time.time()
    hw = project_dir / "hardware"
    reports_dir = hw / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    bp_path = hw / "pcb_blueprint.json"
    pads_path = hw / "pcb_pads.json"
    route_path = hw / "route_plan.json"
    route_stamp = hw / ".forge_pcb_route.sha256"
    py = sys.executable
    timings: Dict[str, float] = {}
    auto_val: Dict[str, Any] = {}
    route_reused = False
    needs_resync = _needs_netlist_resync(hw, pads_path, reports_dir)
    netlist_resynced = False
    heal_history: List[Dict[str, Any]] = []

    # Fast check: under --resume, reuse route_plan.json ONLY when ALL upstream inputs match AND no schematic netlist resync is pending!
    if resume and not needs_resync and pads_path.exists() and route_path.exists() and route_stamp.exists():
        try:
            if route_stamp.read_text(encoding="ascii").strip() == _forge_route_signature(pads_path, route_path, layers, session=session):
                cached_plan = json.loads(route_path.read_text(encoding="utf-8"))
                if isinstance(cached_plan, dict) and cached_plan.get("passed"):
                    route_reused = True
                    rt_val = {
                        "passed": True,
                        "layers": layers,
                        "failed_connections": [],
                        "reused": True,
                    }
                    r_rt = {"step": "pcb_route", "ok": True, "returncode": 0, "elapsed_s": 0.0, "parsed": rt_val, "reused": True}
                    timings["pcb_route_s"] = 0.0
        except (OSError, ValueError, UnicodeError):
            route_reused = False

    if not route_reused:
        if not keep_placement:
            # 1. Import netlist from schematic & place initial PCB parts
            r_lay1 = _run_step(
                "pcb_layout_import",
                [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(bp_path), "--session", session, "--layers", str(layers), "--pads-out", str(pads_path)],
                timeout_s=150,
            )
            timings["pcb_import_s"] = r_lay1["elapsed_s"]
            if not pads_path.exists() or not (r_lay1["ok"] or (r_lay1.get("parsed") or {}).get("body_overlaps")):
                return {"ok": False, "state": "PCB_LAYOUT_FAILED", "can_continue": False, "stage": "pcb", "failed_step": "pcb_layout_import", "detail": r_lay1, "timings": timings}

            # 2. Pin-Aware auto-placement + same-edge multi-connector slotting + shrink-wrap
            auto_cmd = [py, str(SCRIPT_DIR / "pcb_placer.py"), "auto", "--blueprint", str(bp_path), "--pads", str(pads_path), "--out", str(bp_path)]
            if not skip_shrink_wrap:
                auto_cmd.append("--shrink-wrap")
            r_auto = _run_step("pcb_placer_auto", auto_cmd, timeout_s=60)
            timings["pcb_placer_s"] = r_auto["elapsed_s"]
            if not r_auto["ok"]:
                return {"ok": False, "state": "PCB_PLACER_FAILED", "can_continue": False, "stage": "pcb", "failed_step": "pcb_placer_auto", "detail": r_auto, "timings": timings}
            auto_val = r_auto.get("parsed") or {}

        # 3. Refresh PCB placement & dump fresh pads.
        # Under keep_placement=True (--stage reroute): normally use fast 3s `--skip-import`,
        # EXCEPT when schematic files are newer than pcb_pads.json or live_pcb_audit reported a `Netlist Error`
        # (e.g. Unique ID recreated after `sch_builder.py place`): automatically omit `--skip-import` so
        # `importChanges()` syncs Unique IDs AND immediately repositions all parts back to exact pcb_blueprint.json coords!
        refresh_cmd = [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(bp_path), "--session", session, "--layers", str(layers)]
        if not keep_placement or not needs_resync:
            refresh_cmd.append("--skip-import")
        else:
            netlist_resynced = True
        refresh_cmd.extend(["--pads-out", str(pads_path)])
        r_lay2 = _run_step("pcb_layout_refresh", refresh_cmd, timeout_s=150 if netlist_resynced else 120)
        timings["pcb_refresh_s"] = r_lay2["elapsed_s"]
        if not keep_placement and not r_lay2["ok"] and (r_lay2.get("parsed") or {}).get("body_overlaps"):
            cleanup = _run_step(
                "pcb_placer_cleanup",
                [py, str(SCRIPT_DIR / "pcb_placer.py"), "auto", "--blueprint", str(bp_path), "--pads", str(pads_path), "--out", str(bp_path)],
                timeout_s=60,
            )
            if not cleanup["ok"]:
                return {"ok": False, "state": "PCB_PLACER_FAILED", "can_continue": False, "stage": "pcb", "failed_step": "pcb_placer_cleanup", "detail": cleanup, "timings": timings}
            r_lay2 = _run_step(
                "pcb_layout_refresh_2",
                [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(bp_path), "--session", session, "--layers", str(layers), "--skip-import", "--pads-out", str(pads_path)],
                timeout_s=120,
            )
            timings["pcb_refresh_retry_s"] = r_lay2["elapsed_s"]

        if not r_lay2["ok"] or (r_lay2.get("parsed") or {}).get("body_overlaps"):
            return {"ok": False, "state": "PCB_OVERLAP_FAILED", "can_continue": False, "stage": "pcb", "failed_step": "pcb_layout_refresh", "detail": r_lay2, "timings": timings}

        # 4. Deterministic 45-deg A* routing (re-check --resume against freshly dumped pads_path + full upstream signature)
        if resume and pads_path.exists() and route_path.exists() and route_stamp.exists():
            try:
                if route_stamp.read_text(encoding="ascii").strip() == _forge_route_signature(pads_path, route_path, layers, session=session):
                    cached_plan = json.loads(route_path.read_text(encoding="utf-8"))
                    if isinstance(cached_plan, dict) and cached_plan.get("passed"):
                        route_reused = True
                        rt_val = {"passed": True, "layers": layers, "failed_connections": [], "reused": True}
                        r_rt = {"step": "pcb_route", "ok": True, "returncode": 0, "elapsed_s": 0.0, "parsed": rt_val, "reused": True}
                        timings["pcb_route_s"] = 0.0
            except (OSError, ValueError, UnicodeError):
                route_reused = False

    if not route_reused:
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

        # 4b. Bounded Safe Auto-Heal Loop (--auto-heal):
        # Step 1: Try <2s AI-Guided Surgical Patch (--patch-plan --auto-rip) before moving any parts!
        if (
            auto_heal
            and not rt_val.get("passed")
            and route_path.exists()
            and 0 < len(rt_val.get("failed_connections") or []) <= 4
            and rt_val.get("recommended_action") == "surgical_patch"
        ):
            best_failed_sp = len(rt_val.get("failed_connections") or [])
            best_route_sp = route_path.read_bytes()
            r_sp = _run_step(
                "auto_heal_surgical_patch",
                [py, str(SCRIPT_DIR / "pcb_router.py"), "--pads-json", str(pads_path), "--patch-plan", str(route_path), "--auto-rip", "--out", str(route_path), "--layers", str(layers)],
                timeout_s=90,
            )
            timings["auto_heal_surgical_s"] = r_sp["elapsed_s"]
            sp_val = r_sp.get("parsed") if isinstance(r_sp.get("parsed"), dict) else {}
            sp_failed = len(sp_val.get("failed_connections") or []) if sp_val else 9999
            if sp_val.get("passed") or sp_failed < best_failed_sp:
                r_rt = r_sp
                rt_val = sp_val
                heal_history.append({"round": 0, "mode": "surgical_patch", "accepted": True, "failed_after": sp_failed, "passed": bool(sp_val.get("passed"))})
            else:
                route_path.write_bytes(best_route_sp)
                heal_history.append({"round": 0, "mode": "surgical_patch", "accepted": False, "failed_after": sp_failed, "reason": "no_improvement_rollback"})

        # Step 2: Bounded local blocker-neighbor nudge (never shoves U1 off board edge; rolls back if worse!)
        if (
            auto_heal
            and max_heal_rounds > 0
            and not rt_val.get("passed")
            and rt_val.get("recommended_action") in ("move_parts_locally", "surgical_patch")
            and 0 < len(rt_val.get("failed_connections") or []) <= 16
        ):
            best_failed = len(rt_val.get("failed_connections") or [])
            best_bp_bytes = bp_path.read_bytes() if bp_path.exists() else None
            best_pads_bytes = pads_path.read_bytes() if pads_path.exists() else None
            best_route_bytes = route_path.read_bytes() if route_path.exists() else None
            nudge_vectors: Tuple[Tuple[float, float], ...] = ((0.0, -3.5), (3.0, -2.5), (-3.5, -2.5))
            edge_prefixes = ("USB", "J", "ETH", "RJ", "TF", "SD", "SW", "BT", "SP")
            for h_idx, (dx_mm, dy_mm) in enumerate(nudge_vectors[:max_heal_rounds], 1):
                raw_blockers = list(rt_val.get("blocker_components") or [])
                movable = [d for d in raw_blockers if not str(d).upper().startswith(edge_prefixes) and str(d).upper() != "U1" and not str(d).upper().startswith(("FPC", "LCD"))]
                if not movable:
                    movable = _nearest_movable_neighbors(pads_path, list(rt_val.get("failed_connections") or []), edge_prefixes)
                if not movable:
                    break
                refs_arg = ",".join(movable[:2])
                r_mv = _run_step(
                    f"auto_heal_{h_idx}_move",
                    [py, str(SCRIPT_DIR / "pcb_placer.py"), "move-group", "--blueprint", str(bp_path), "--refs", refs_arg, "--dx-mm", str(dx_mm), "--dy-mm", str(dy_mm), "--out", str(bp_path)],
                    timeout_s=30,
                )
                if not r_mv["ok"]:
                    if best_bp_bytes is not None:
                        bp_path.write_bytes(best_bp_bytes)
                    heal_history.append({"round": h_idx, "refs": refs_arg, "dx_mm": dx_mm, "dy_mm": dy_mm, "accepted": False, "reason": "move_failed"})
                    continue
                r_hl = _run_step(
                    f"auto_heal_{h_idx}_layout",
                    [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(bp_path), "--session", session, "--layers", str(layers), "--skip-import", "--pads-out", str(pads_path)],
                    timeout_s=120,
                )
                if not r_hl["ok"] or (r_hl.get("parsed") or {}).get("body_overlaps"):
                    if best_bp_bytes is not None:
                        bp_path.write_bytes(best_bp_bytes)
                    if best_pads_bytes is not None:
                        pads_path.write_bytes(best_pads_bytes)
                    heal_history.append({"round": h_idx, "refs": refs_arg, "dx_mm": dx_mm, "dy_mm": dy_mm, "accepted": False, "reason": "layout_overlap_rollback"})
                    continue
                r_hr = _run_step(
                    f"auto_heal_{h_idx}_route",
                    [py, str(SCRIPT_DIR / "pcb_router.py"), "--pads-json", str(pads_path), "--out", str(route_path), "--layers", str(layers), "--repair"],
                    timeout_s=300,
                )
                timings[f"auto_heal_{h_idx}_s"] = round(r_mv["elapsed_s"] + r_hl["elapsed_s"] + r_hr["elapsed_s"], 2)
                hr_val = r_hr.get("parsed") if isinstance(r_hr.get("parsed"), dict) else {}
                new_failed = len(hr_val.get("failed_connections") or []) if hr_val else 9999
                improved = bool(hr_val.get("passed")) or (new_failed < best_failed)
                if improved:
                    best_failed = new_failed
                    best_bp_bytes = bp_path.read_bytes() if bp_path.exists() else best_bp_bytes
                    best_pads_bytes = pads_path.read_bytes() if pads_path.exists() else best_pads_bytes
                    best_route_bytes = route_path.read_bytes() if route_path.exists() else best_route_bytes
                    r_rt = r_hr
                    rt_val = hr_val
                    heal_history.append({"round": h_idx, "refs": refs_arg, "dx_mm": dx_mm, "dy_mm": dy_mm, "accepted": True, "failed_after": new_failed, "passed": bool(hr_val.get("passed"))})
                    if hr_val.get("passed"):
                        break
                else:
                    if best_bp_bytes is not None:
                        bp_path.write_bytes(best_bp_bytes)
                    if best_pads_bytes is not None:
                        pads_path.write_bytes(best_pads_bytes)
                    if best_route_bytes is not None:
                        route_path.write_bytes(best_route_bytes)
                    # Keep live PCB placement synchronized with rolled-back blueprint
                    _run_step(
                        f"auto_heal_{h_idx}_rollback_layout",
                        [py, str(SCRIPT_DIR / "pcb_builder.py"), "layout", "--blueprint", str(bp_path), "--session", session, "--layers", str(layers), "--skip-import", "--pads-out", str(pads_path)],
                        timeout_s=120,
                    )
                    heal_history.append({"round": h_idx, "refs": refs_arg, "dx_mm": dx_mm, "dy_mm": dy_mm, "accepted": False, "failed_after": new_failed, "reason": "no_improvement_rollback"})

        if not r_rt["ok"] or not route_path.exists() or not rt_val.get("passed"):
            fail_out: Dict[str, Any] = {
                "ok": False,
                "stage": "pcb",
                "failed_step": "pcb_route",
                "detail": r_rt,
                "timings": timings,
                **_route_hints(rt_val),
            }
            if heal_history:
                fail_out["auto_heal_history"] = heal_history
            return fail_out

        # Record full upstream dependency route signature for future --resume runs
        try:
            route_stamp.write_text(_forge_route_signature(pads_path, route_path, layers, session=session), encoding="ascii")
        except OSError:
            pass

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
    silk_val = ap_val.get("bitmap_silkscreen") or {}
    pcb_ok = bool(r_ap["ok"] and r_aud["ok"] and aud_sum.get("drcPassed") and aud_sum.get("drcCount") == 0 and rt_val.get("passed"))
    out_pcb: Dict[str, Any] = {
        "ok": pcb_ok,
        "state": "PCB_VERIFIED" if pcb_ok else "PCB_DRC_FAILED",
        "can_continue": pcb_ok,
        "blocked_stages": [] if pcb_ok else ["manufacturing"],
        "stage": "reroute" if keep_placement else "pcb",
        "layers": layers,
        "keep_placement": keep_placement,
        "netlist_resynced": netlist_resynced,
        "route_reused": route_reused,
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
        "next_action": (
            f"Inspect pcb_2d_preview.png & zoom crops; if clean, run: python scripts/eda_bridge.py export-mfg --session {session} --out-dir hardware/manufacturing --name <BoardName>"
            if pcb_ok
            else f"REPAIR_DRC: python scripts/troubleshoot_tree.py diagnose --report {aud_val.get('report') or (reports_dir / 'live_pcb_audit.json')}"
        ),
    }
    if heal_history:
        out_pcb["auto_heal_history"] = heal_history
    out_pcb.update(_route_hints(rt_val))
    return out_pcb


def _emit_result(proj: Path, res: Dict[str, Any], *, brief: bool = False) -> None:
    if brief:
        rep_p = proj / "hardware" / "reports" / "last_forge_run.json"
        rep_p.parent.mkdir(parents=True, exist_ok=True)
        rep_p.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summarize_brief(res, rep_p), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(res, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Single-Command Deterministic ESP32-Forge Runner (v1.9.1)")
    parser.add_argument("--stage", choices=["sch", "pcb", "reroute", "silk", "all"], required=True, help="Stage to execute: sch, pcb, reroute (keeps manual placement), silk (3s silkscreen-only), or all")
    parser.add_argument("--project", required=True, help="Target project directory (contains hardware/)")
    parser.add_argument("--circuit", help="Path to hardware/circuit.json (default: <project>/hardware/circuit.json)")
    parser.add_argument("--session", default="", help="Live JLCEDA session UUID (omit with --dry-run)")
    parser.add_argument("--layers", type=int, choices=[2, 4, 6], default=None, help="PCB copper layers (auto-read from circuit/pcb_blueprint if omitted)")
    parser.add_argument("--max-per-page", type=int, default=30, help="Max schematic visual weight per A3 page (default: 30)")
    parser.add_argument("--skip-shrink-wrap", action="store_true", help="Skip PCB auto-shrink-wrap")
    parser.add_argument("--keep-placement", action="store_true", help="Preserve manual PCB placement (skip netlist re-import and pcb_placer auto)")
    parser.add_argument("--resume", action="store_true", help="Reuse matching passed route_plan.json via full upstream dependency SHA-256 signature")
    parser.add_argument("--auto-heal", action="store_true", help="Automatically try up to 2 safe local blocker-nudge rounds on routing failure (rolls back if worse)")
    parser.add_argument("--max-heal-rounds", type=int, default=2, help="Max bounded local auto-heal rounds when --auto-heal is enabled (default: 2)")
    parser.add_argument("--title", help="Optional board title override for --stage silk")
    parser.add_argument("--brief", action="store_true", help="Emit compact <200-token JSON summary (saves full report to hardware/reports/last_forge_run.json)")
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
        _emit_result(proj, res, brief=args.brief)
        return 0 if res.get("ok") else 1

    if args.stage == "silk":
        res = run_silk_stage(proj, args.session, board_title=args.title)
        _emit_result(proj, res, brief=args.brief)
        return 0 if res.get("ok") else 1

    if args.stage in ("pcb", "reroute"):
        res = run_pcb_stage(
            proj,
            args.session,
            layers=layers,
            skip_shrink_wrap=args.skip_shrink_wrap,
            resume=args.resume,
            auto_heal=args.auto_heal,
            max_heal_rounds=args.max_heal_rounds,
            keep_placement=bool(args.keep_placement or args.stage == "reroute"),
        )
        _emit_result(proj, res, brief=args.brief)
        return 0 if res.get("ok") else 1

    # stage == "all"
    res_sch = run_sch_stage(proj, cpath, args.session, max_per_page=args.max_per_page)
    if not res_sch.get("ok"):
        out_fail = {
            "ok": False,
            "state": res_sch.get("state", "SCH_ERC_FAILED"),
            "can_continue": False,
            "blocked_stages": ["pcb", "manufacturing"],
            "stage": "all",
            "next_action": res_sch.get("next_action"),
            "failed_pages": res_sch.get("failed_pages", []),
            "visual_report": res_sch.get("visual_report"),
            "sch": res_sch,
        }
        _emit_result(proj, out_fail, brief=args.brief)
        return 1
    res_pcb = run_pcb_stage(
        proj,
        args.session,
        layers=layers,
        skip_shrink_wrap=args.skip_shrink_wrap,
        resume=args.resume,
        auto_heal=args.auto_heal,
        max_heal_rounds=args.max_heal_rounds,
        keep_placement=bool(args.keep_placement),
    )
    out = {
        "ok": bool(res_sch.get("ok") and res_pcb.get("ok")),
        "state": res_pcb.get("state"),
        "can_continue": bool(res_pcb.get("can_continue")),
        "stage": "all",
        "sch": res_sch,
        "pcb": res_pcb,
        **_route_hints(res_pcb),
    }
    _emit_result(proj, out, brief=args.brief)
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
