#!/usr/bin/env python3
"""Deterministic End-to-End Hardware Pipeline for ESP32-Forge (Zero Black-Box Autorouter).

Supports three progressive delivery tiers sharing the same `.eprj3` project (in-place upgrade, never redraw!):
  1. `--mode turbo` (Ultra-Fast 3-6 min direct-to-2D-PCB, ideal for rapid demos & reasoning models like DeepSeek):
     Skips `.workflow/` paperwork, `pre-eda`, and `schematic_layout_checker` nitpicking; enforces native
     ERC=0, DRC=0, deterministic 45-deg A* router (v2 decoupling-first + 20mil power + 12mil fallback) +
     auto-silkscreen + 2D render, then proactively asks whether to upgrade in-place to `speed` or `quality`.
  2. `--mode speed` (Balanced Fast-Track, 8-12 min):
     Runs pre-eda -> sch_builder place -> sch_autofix -> sch_builder wire -> audit-live sch
     -> pcb_builder layout -> pcb_router v2 -> pcb_builder apply-route -> audit-live pcb (2D PNG + siPiAudit).
  3. `--mode quality` / `--mode quality-upgrade` (Production-Grade 45-Rule Full Suite):
     In-place upgrade on an existing Turbo or Speed project (never redraws from scratch!):
     runs full 45-rule gates (`pre-eda`, `post-sch`, `post-pcb`, `pre-delivery`) and emits exact checklist
     for 2-5 round visual polish, official ESP-IDF compilation, and 5-doc user delivery bundle.
"""

from __future__ import annotations

import argparse
import hashlib
import time
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_DIR / "scripts"


def build_speed_commands(
    project: Path,
    session: Optional[str],
    *,
    project_name: Optional[str] = None,
    skip_pre_eda: bool = False,
) -> List[Dict[str, Any]]:
    """Build the ordered deterministic Fast-Track command sequence."""
    py = sys.executable
    hw = project / "hardware"
    rep = hw / "reports"
    sch_bp = hw / "sch_blueprint.json"
    sch_bp_fixed = hw / "sch_blueprint_autofit.json"
    pins_json = hw / "pins.json"
    pcb_bp = hw / "pcb_blueprint.json"
    pads_json = hw / "pcb_pads.json"
    route_json = hw / "route_plan.json"

    sess_args = ["--session", session] if session else []
    steps: List[Dict[str, Any]] = []
    if not skip_pre_eda:
        steps.append(
            {
                "id": "pre_eda_gate",
                "title": "Run pre-eda 17-rule gate (R001-R017)",
                "cmd": [py, str(SCRIPTS_DIR / "run_gate.py"), "--stage", "pre-eda", "--project", str(project)],
            }
        )
    if project_name:
        steps.append(
            {
                "id": "create_project",
                "title": f"Create & open JLCEDA project '{project_name}' + init unique Board1",
                "cmd": [py, str(SCRIPTS_DIR / "eda_bridge.py"), "create-project", *sess_args, "--name", project_name],
            }
        )
    steps.extend(
        [
            {
                "id": "sch_place",
                "title": "Place schematic parts (batch LCSC prefetch + timeout guard) & dump exact pins",
                "cmd": [py, str(SCRIPTS_DIR / "sch_builder.py"), "place", "--blueprint", str(sch_bp), *sess_args, "--pins-out", str(pins_json)],
            },
            {
                "id": "sch_autofix",
                "title": "Auto-fit zone boxes & prevent label/pin collisions",
                "cmd": [py, str(SCRIPTS_DIR / "sch_autofix.py"), "--blueprint", str(sch_bp), "--pins", str(pins_json), "--auto-fit", "--out", str(sch_bp_fixed)],
            },
            {
                "id": "sch_wire",
                "title": "Wire schematic cleanly & check native ERC",
                "cmd": [py, str(SCRIPTS_DIR / "sch_builder.py"), "wire", "--blueprint", str(sch_bp_fixed), "--pins", str(pins_json), *sess_args],
            },
            {
                "id": "audit_sch",
                "title": "Run live schematic ERC + PNG preview",
                "cmd": [py, str(SCRIPTS_DIR / "eda_bridge.py"), "audit-live", *sess_args, "--kind", "sch", "--out-dir", str(rep)],
            },
            {
                "id": "pcb_layout",
                "title": "Sync netlist, place PCB parts & dump exact pads",
                "cmd": [py, str(SCRIPTS_DIR / "pcb_builder.py"), "layout", "--blueprint", str(pcb_bp), *sess_args, "--pads-out", str(pads_json)],
            },
            {
                "id": "pcb_route",
                "title": "Route PCB via deterministic 45-deg A* router (decoupling-first + 20mil power + rip-up)",
                "cmd": [py, str(SCRIPTS_DIR / "pcb_router.py"), "--pads-json", str(pads_json), "--out", str(route_json), "--repair"],
            },
            {
                "id": "pcb_apply",
                "title": "Apply 45-deg tracks, vias, GND pours & auto-silkscreen",
                "cmd": [py, str(SCRIPTS_DIR / "pcb_builder.py"), "apply-route", "--plan", str(route_json), *sess_args],
            },
            {
                "id": "audit_pcb",
                "title": "Run live PCB DRC + siPiAudit + 2D render preview",
                "cmd": [py, str(SCRIPTS_DIR / "eda_bridge.py"), "audit-live", *sess_args, "--kind", "pcb", "--out-dir", str(rep)],
            },
        ]
    )
    return steps


def build_quality_upgrade_commands(project: Path) -> List[Dict[str, Any]]:
    """Build the ordered in-place Quality Upgrade verification sequence (never redraws from scratch)."""
    py = sys.executable
    return [
        {
            "id": "gate_pre_eda",
            "title": "Verify pre-eda gate (R001-R017)",
            "cmd": [py, str(SCRIPTS_DIR / "run_gate.py"), "--stage", "pre-eda", "--project", str(project)],
        },
        {
            "id": "gate_post_sch",
            "title": "Verify post-sch 10-rule gate (SCH-L01-L10)",
            "cmd": [py, str(SCRIPTS_DIR / "run_gate.py"), "--stage", "post-sch", "--project", str(project)],
        },
        {
            "id": "gate_post_pcb",
            "title": "Verify post-pcb 18-rule gate (PCB-Q01-Q13 + S001-S005)",
            "cmd": [py, str(SCRIPTS_DIR / "run_gate.py"), "--stage", "post-pcb", "--project", str(project)],
        },
        {
            "id": "gate_pre_delivery",
            "title": "Verify pre-delivery gate (DFM + 5-doc bundle + firmware pinmap sync)",
            "cmd": [py, str(SCRIPTS_DIR / "run_gate.py"), "--stage", "pre-delivery", "--project", str(project)],
        },
    ]


POST_TURBO_UPGRADE_PROMPT = (
    "🚀 极速直出版已交付（原生 ERC=0、DRC=0、45° 确定性走线、自动避焊盘丝印与 2D 实物渲染图已就绪）！"
    "当前极速版省略了：.workflow/ 工程档案、45 条规则零 Warning 全检（SCH-L01~L10 / PCB-Q01~Q13 高速 SI-PI / S001~S005）、"
    "2~5 轮视觉精修、官方 ESP-IDF 固件编译与 5 件套小白文档。"
    "是否现在直接在当前工程上【原地无损升级】为「⚡ 均衡提速版」或「🏆 质量优先完整打板版」？（不推倒重画）"
)

POST_SPEED_UPGRADE_PROMPT = (
    "⚡ 均衡提速版已交付（原生 ERC=0、DRC=0、2D 渲染图与基础制造文件已就绪）！"
    "当前提速版省略或精简了：2~5 轮多模态视觉精修、45 条规则零 Warning 全项复检（含 PCB-Q11~Q13 高速 SI/PI 与丝印精排）、"
    "ESP-IDF 固件真实编译以及 5 件套小白交付文档。"
    "是否现在直接在当前 .eprj3 工程上【原地无损升级】为「🏆 质量优先完整打板版」？（不推倒重画，只补精修、全检、固件与文档）"
)


OFFLINE_FILES = {
    "pcb_route": ("pcb_router.py", "pcb_pads.json", "route_plan.json"),
    "sch_autofix": ("sch_autofix.py", "sch_blueprint.json", "pins.json", "sch_blueprint_autofit.json"),
}


def offline_signature(project: Path, step: str) -> str:
    script, *files = OFFLINE_FILES[step]
    hw = project / "hardware"
    digest = hashlib.sha256()
    for path in (SCRIPTS_DIR / script, Path(__file__), *(hw / name for name in files)):
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def run_pipeline(
    project: Path,
    *,
    mode: str = "speed",
    session: Optional[str] = None,
    project_name: Optional[str] = None,
    skip_pre_eda: bool = False,
    dry_run: bool = False,
    resume: bool = False,
) -> Dict[str, Any]:
    is_fast_track = mode in ("turbo", "speed")
    effective_skip_pre_eda = skip_pre_eda or mode == "turbo"
    steps = (
        build_speed_commands(project, session, project_name=project_name, skip_pre_eda=effective_skip_pre_eda)
        if is_fast_track
        else build_quality_upgrade_commands(project)
    )
    upgrade_prompt = POST_TURBO_UPGRADE_PROMPT if mode == "turbo" else POST_SPEED_UPGRADE_PROMPT
    if dry_run:
        result: Dict[str, Any] = {
            "ok": True,
            "mode": mode,
            "dry_run": True,
            "project": str(project),
            "step_count": len(steps),
            "steps": [{"id": s["id"], "title": s["title"], "cmd": s["cmd"]} for s in steps],
        }
        if is_fast_track:
            result["post_delivery_upgrade_prompt"] = upgrade_prompt
            result["upgrade_command"] = f"python {SCRIPTS_DIR / 'fast_pipeline.py'} --project {project} --mode quality-upgrade"
        else:
            result["quality_polish_checklist"] = [
                f"Generate true-GPIO spec/pinmap.json deterministically via `python {SCRIPTS_DIR / 'netlist_to_board.py'} export-pinmap --circuit {project / 'hardware' / 'circuit.json'} --out {project / 'spec' / 'pinmap.json'}` (NEVER copy physical pin numbers as GPIO numbers!)",
                "Load references/quality-mode-rules.md and run 2-5 rounds of multimodal visual inspection on schematic_preview.png + pcb_2d_preview.png",
                "Resolve all SCH-L01~L10, PCB-Q01~Q13 (including GND plane integrity & decoupling proximity) and S001~S005 silkscreen warnings",
                "Compile official ESP-IDF firmware synced with spec/pinmap.json (only if user opted in for firmware)",
                "Complete all 5 user delivery docs in docs/ (final-report, procurement-list, jlcpcb-order-guide, bringup-flashing-guide, user-manual)",
                "Re-export final Gerber ZIP, BOM CSV, and CPL CSV",
            ]
        return result

    if is_fast_track and not session:
        return {"ok": False, "error": f"--session is required for live --mode {mode} execution (or pass --dry-run)"}

    results = []
    started = time.perf_counter()
    for s in steps:
        tick = time.perf_counter()
        step = s["id"]
        cacheable = resume and step in OFFLINE_FILES
        stamp = project / "hardware" / f".{step}.sha256"
        if cacheable:
            try:
                if stamp.read_text("ascii") == offline_signature(project, step):
                    results.append({"id": s["id"], "title": s["title"], "ok": True,
                                    "returncode": 0, "reused": True, "elapsed_s": time.perf_counter() - tick})
                    continue
            except (OSError, UnicodeError):
                pass
        audit = step in ("audit_sch", "audit_pcb")
        for attempt in range(2):
            proc = subprocess.run(s["cmd"], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env={**os.environ, "PYTHONUTF8": "1"})
            if not audit:
                break
            try:
                payload = json.loads(proc.stdout or "{}")
            except ValueError:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            if payload.get("error") != "CLI_TIMEOUT":
                break
        entry = {
            "id": s["id"],
            "title": s["title"],
            "returncode": proc.returncode,
            "ok": proc.returncode == 0,
            "stdout_tail": (proc.stdout or "")[-600:],
            "stderr_tail": (proc.stderr or "")[-400:],
        }
        if audit:
            summary = payload.get("summary") or {}
            if step == "audit_sch":
                passed = summary.get("electricalErcPassed", summary.get("ercPassed"))
                count = summary.get("electricalErcCount", summary.get("ercCount"))
            else:
                passed = summary.get("drcPassed")
                count = summary.get("drcCount")
            entry.update(attempts=attempt + 1, audit_passed=passed, error_count=count)
            entry["ok"] = entry["ok"] and passed is True and count == 0
        if cacheable and entry["ok"]:
            try:
                stamp.write_text(offline_signature(project, step), encoding="ascii")
            except OSError as exc:
                entry["cache_warning"] = str(exc)
        entry["elapsed_s"] = time.perf_counter() - tick
        results.append(entry)
        if not entry["ok"]:
            return {
                "ok": False,
                "mode": mode,
                "failed_step": step,
                **({"retry_audit_argv": s["cmd"]} if step in ("audit_sch", "audit_pcb") else {}),
                "elapsed_s": time.perf_counter() - started,
                "results": results,
            }

    out: Dict[str, Any] = {"ok": True, "mode": mode, "results": results, "elapsed_s": time.perf_counter() - started}
    if is_fast_track:
        out["post_delivery_upgrade_prompt"] = upgrade_prompt
        out["upgrade_command"] = f"python {SCRIPTS_DIR / 'fast_pipeline.py'} --project {project} --mode quality-upgrade"
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ESP32-Forge 3-Tier (Turbo / Speed / Quality-Upgrade) Pipeline")
    parser.add_argument("--project", required=True, help="Target hardware project directory")
    parser.add_argument(
        "--mode",
        choices=["turbo", "speed", "quality", "quality-upgrade"],
        default="speed",
        help="Execution tier: 'turbo' (3-6 min zero-paperwork), 'speed' (8-12 min balanced), or 'quality-upgrade' (in-place full 45-rule upgrade)",
    )
    parser.add_argument("--session", help="Live JLCEDA Pro session UUID (required for live --mode turbo/speed)")
    parser.add_argument("--project-name", help="Optional JLCEDA project name to auto-create & open before placing parts")
    parser.add_argument("--skip-pre-eda", action="store_true", help="Skip ESP32 pre-eda spec gate (auto-enabled in --mode turbo)")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved pipeline plan without running commands")
    parser.add_argument("--resume", action="store_true", help="Cache/reuse matching offline schematic fit and PCB route. Live steps still run.")
    args = parser.parse_args(argv)

    norm_mode = args.mode if args.mode in ("turbo", "speed") else "quality-upgrade"
    report = run_pipeline(
        Path(args.project).resolve(),
        mode=norm_mode,
        session=args.session,
        project_name=args.project_name,
        skip_pre_eda=args.skip_pre_eda,
        dry_run=args.dry_run,
        resume=args.resume,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
