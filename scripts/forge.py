#!/usr/bin/env python3
"""Unified Lightweight Entry & Persistent State Machine for ESP32-Forge (v2.0).

Designed specifically for weak / lite / reasoning agents (DeepSeek, DSH, small-context models):
  ONE entry script (`scripts/forge.py`), ONE persistent state file (`.forge/state.json`),
  and ONE unambiguous `next_cmd` at every step — zero need to memorize 15+ underlying scripts!

Subcommands:
  forge.py new     --project . --name "<BoardName>"                    # Create isolated headless EDA project
  forge.py compose --project . --intent hardware/intent.json           # 15-line intent -> circuit.json + blueprints
  forge.py run     --project . [--stage sch|pcb|all] [--brief]         # Execute gated sch/pcb pipeline (auto-loads session/layers)
  forge.py reroute --project . [--refs C5 --dx-mm 3 --dy-mm 2]         # Optional nudge + reroute preserving manual placement
  forge.py silk    --project . [--title "Board v1.0"] [--brief]        # 3s bitmap designator + functional silkscreen refresh
  forge.py export  --project . [--name "<BoardName>"]                  # Export Gerber/BOM/CPL/.epro2 (requires PCB_VERIFIED)
  forge.py status  --project .                                         # Instant <150-token status + exact next_cmd recovery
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


def _state_path(project_dir: Path) -> Path:
    return project_dir / ".forge" / "state.json"


def load_state(project_dir: Path) -> Dict[str, Any]:
    sp = _state_path(project_dir)
    if sp.exists():
        try:
            data = json.loads(sp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
    return {
        "project_name": project_dir.name,
        "session_id": "",
        "state": "NEW",
        "layers": None,
        "recommended_layers": None,
        "erc": None,
        "drc": None,
        "can_continue": True,
        "blocked_stages": [],
        "updated_at": None,
    }


def save_state(project_dir: Path, state: Dict[str, Any]) -> Path:
    sp = _state_path(project_dir)
    sp.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = round(time.time(), 1)
    sp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return sp


def _invoke_script(cmd: List[str], timeout_s: int = 360) -> Dict[str, Any]:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
    )
    stdout = (proc.stdout or "").strip()
    parsed: Any = None
    if stdout:
        for idx in (stdout.rfind("\n{"), 0):
            if idx < 0:
                continue
            try:
                parsed = json.loads(stdout[idx:].strip())
                break
            except Exception:
                pass
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "parsed": parsed,
        "stdout": stdout[-600:] if parsed is None else "",
        "stderr": (proc.stderr or "").strip()[-400:] if proc.returncode != 0 else "",
    }


def compute_next_cmd(project_dir: Path, st: Dict[str, Any]) -> str:
    cur = str(st.get("state") or "NEW")
    sess = str(st.get("session_id") or "").strip()
    layers = st.get("recommended_layers") or st.get("layers") or 4
    if not sess:
        return f"python scripts/forge.py new --project {project_dir} --name {st.get('project_name') or 'ESP32-Board'}"
    if cur in ("NEW", "PROJECT_READY"):
        if (project_dir / "hardware" / "circuit.json").exists():
            return f"python scripts/forge.py run --project {project_dir} --stage sch --brief"
        return f"python scripts/forge.py compose --project {project_dir} --intent hardware/intent.json"
    if cur == "COMPOSED":
        return f"python scripts/forge.py run --project {project_dir} --stage sch --brief"
    if cur == "SCH_VISUAL_FAILED":
        return st.get("last_next_action") or f"Review {project_dir / 'hardware/reports/schematic_visual_audit.json'}"
    if cur == "SCH_ERC_FAILED":
        return f"python scripts/troubleshoot_tree.py diagnose --report {project_dir / 'hardware' / 'reports' / 'live_sch_audit.json'}"
    if cur == "SCH_VERIFIED":
        return f"python scripts/forge.py run --project {project_dir} --stage pcb --layers {layers} --brief"
    if cur in ("PCB_ROUTE_FAILED", "PCB_DRC_FAILED", "PCB_OVERLAP_FAILED"):
        return st.get("last_next_action") or f"python scripts/forge.py reroute --project {project_dir} --brief"
    if cur == "PCB_VERIFIED":
        return f"python scripts/forge.py export --project {project_dir}"
    if cur == "EXPORTED":
        return "DONE: Deliver manufacturing package & previews to user."
    return f"python scripts/forge.py status --project {project_dir}"


def build_status_summary(project_dir: Path) -> Dict[str, Any]:
    st = load_state(project_dir)
    return {
        "ok": True,
        "project_name": st.get("project_name"),
        "session_id": st.get("session_id") or None,
        "state": st.get("state"),
        "layers": st.get("layers"),
        "recommended_layers": st.get("recommended_layers"),
        "erc": st.get("erc"),
        "drc": st.get("drc"),
        "can_continue": bool(st.get("can_continue", True)),
        "blocked_stages": st.get("blocked_stages") or [],
        "next_cmd": compute_next_cmd(project_dir, st),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ESP32-Forge Unified Entry & State Machine (v2.0)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="Create isolated headless JLCEDA project and record session in .forge/state.json")
    p_new.add_argument("--project", required=True)
    p_new.add_argument("--name", required=True)

    p_cmp = sub.add_parser("compose", help="Compile 15-line intent.json -> hardware/circuit.json + validated blueprints")
    p_cmp.add_argument("--project", required=True)
    p_cmp.add_argument("--intent", required=True)

    p_run = sub.add_parser("run", help="Run gated schematic/PCB stage using saved session & layers")
    p_run.add_argument("--project", required=True)
    p_run.add_argument("--stage", choices=["sch", "sch-fix", "pcb", "all"], default="all")
    p_run.add_argument("--session", default="")
    p_run.add_argument("--layers", type=int, choices=[2, 4, 6], default=None)
    p_run.add_argument("--brief", action="store_true")
    p_run.add_argument("--page", type=int)
    p_run.add_argument("--rebuild-sch", action="store_true")
    p_run.add_argument("--force", action="store_true", help="Override stage gate block")

    p_rr = sub.add_parser("reroute", help="Optional move-group nudge + reroute preserving manual placement")
    p_rr.add_argument("--project", required=True)
    p_rr.add_argument("--session", default="")
    p_rr.add_argument("--layers", type=int, choices=[2, 4, 6], default=None)
    p_rr.add_argument("--refs", default="", help="Optional comma-separated refs to nudge before rerouting")
    p_rr.add_argument("--dx-mm", type=float, default=0.0)
    p_rr.add_argument("--dy-mm", type=float, default=0.0)
    p_rr.add_argument("--brief", action="store_true")

    p_silk = sub.add_parser("silk", help="3-second bitmap designator + functional silkscreen refresh")
    p_silk.add_argument("--project", required=True)
    p_silk.add_argument("--session", default="")
    p_silk.add_argument("--title", default="")
    p_silk.add_argument("--brief", action="store_true")

    p_exp = sub.add_parser("export", help="Export Gerber/BOM/CPL/.epro2 (requires PCB_VERIFIED)")
    p_exp.add_argument("--project", required=True)
    p_exp.add_argument("--session", default="")
    p_exp.add_argument("--name", default="")
    p_exp.add_argument("--force", action="store_true")

    p_st = sub.add_parser("status", help="Show compact <150-token project state and exact next_cmd")
    p_st.add_argument("--project", required=True)

    args = parser.parse_args(argv)
    proj = Path(args.project).resolve()
    py = sys.executable

    if args.cmd == "status":
        print(json.dumps(build_status_summary(proj), ensure_ascii=False, indent=2))
        return 0

    st = load_state(proj)

    if args.cmd == "new":
        r = _invoke_script([py, str(SCRIPT_DIR / "eda_bridge.py"), "create-project", "--new-session", "--name", args.name], timeout_s=120)
        val = r.get("parsed") if isinstance(r.get("parsed"), dict) else {}
        if not r["ok"] or not val.get("sessionId"):
            print(json.dumps({"ok": False, "state": "NEW_FAILED", "error": val or r.get("stderr") or r.get("stdout")}, ensure_ascii=False, indent=2))
            return 1
        st.update(
            project_name=args.name,
            session_id=str(val["sessionId"]),
            project_uuid=val.get("projectUuid"),
            state="PROJECT_READY",
            can_continue=True,
            blocked_stages=[],
        )
        save_state(proj, st)
        print(json.dumps(build_status_summary(proj), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "compose":
        r = _invoke_script([py, str(SCRIPT_DIR / "netlist_to_board.py"), "compose", "--intent", str(Path(args.intent).resolve()), "--project", str(proj)], timeout_s=60)
        val = r.get("parsed") if isinstance(r.get("parsed"), dict) else {}
        if not r["ok"] or not val.get("ok"):
            print(json.dumps({"ok": False, "state": "COMPOSE_FAILED", "detail": val or r.get("stderr")}, ensure_ascii=False, indent=2))
            return 1
        st.update(
            state="COMPOSED",
            layers=val.get("layers"),
            recommended_layers=val.get("recommended_layers"),
            component_count=val.get("component_count"),
            can_continue=True,
            blocked_stages=[],
        )
        save_state(proj, st)
        out = build_status_summary(proj)
        out["component_count"] = val.get("component_count")
        out["layer_hint"] = val.get("layer_hint")
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    session = str(getattr(args, "session", "") or st.get("session_id") or "").strip()
    if not session:
        print(json.dumps({"ok": False, "error": "No active session_id in .forge/state.json. Run `forge.py new` first or pass --session <UUID>."}))
        return 2
    if session != st.get("session_id"):
        st["session_id"] = session

    if st.get("state") == "SCH_VISUAL_FAILED" and (
        args.cmd == "reroute" or (args.cmd == "run" and args.stage == "pcb" and not args.force)
    ):
        print(json.dumps({"ok": False, "state": "SCH_VISUAL_FAILED", "can_continue": False,
                          "blocked_stages": ["pcb", "manufacturing"], "next_cmd": compute_next_cmd(proj, st)}))
        return 1
    if args.cmd == "run":
        if args.stage == "pcb" and st.get("state") == "SCH_ERC_FAILED" and not args.force:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "state": "SCH_ERC_FAILED",
                        "can_continue": False,
                        "blocked_stages": ["pcb", "manufacturing"],
                        "error": "Blocked: Schematic ERC failed. Fix schematic ERC before running PCB (or pass --force).",
                        "next_cmd": compute_next_cmd(proj, st),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1
        eff_layers = args.layers or st.get("recommended_layers") or st.get("layers")
        cmd = [py, str(SCRIPT_DIR / "forge_run.py"), "--stage", args.stage, "--project", str(proj), "--session", session, "--resume", "--auto-heal"]
        if args.page is not None:
            cmd.extend(["--page", str(args.page)])
        if args.rebuild_sch:
            cmd.append("--rebuild-sch")
        if eff_layers in (2, 4, 6):
            cmd.extend(["--layers", str(eff_layers)])
        if args.brief:
            cmd.append("--brief")
        r = _invoke_script(cmd, timeout_s=600)
        val = r.get("parsed") if isinstance(r.get("parsed"), dict) else {}
        if val:
            if val.get("failed_pages") and "--stage sch-fix" in val.get("next_action", ""):
                val["next_action"] = (f'python scripts/forge.py run --project "{proj}" --stage sch-fix '
                                      f'--page {val["failed_pages"][0]} --brief')
            st["state"] = val.get("state") or ("PCB_VERIFIED" if (val.get("ok") and args.stage in ("pcb", "all")) else ("SCH_VERIFIED" if val.get("ok") else "FAILED"))
            st["can_continue"] = bool(val.get("can_continue", val.get("ok")))
            st["blocked_stages"] = val.get("blocked_stages") or []
            if "recommended_layers" in val:
                st["recommended_layers"] = val["recommended_layers"]
            if "layers" in val:
                st["layers"] = val["layers"]
            if "erc" in val or "electricalErcCount" in val:
                st["erc"] = val.get("erc", val.get("electricalErcCount"))
            if "drc" in val or "drcCount" in val:
                st["drc"] = val.get("drc", val.get("drcCount"))
            if val.get("next_fix_cmd") or val.get("next_action"):
                st["last_next_action"] = val.get("next_fix_cmd") or val.get("next_action")
            save_state(proj, st)
            val["next_cmd"] = compute_next_cmd(proj, st)
            print(json.dumps(val, ensure_ascii=False, indent=2))
        else:
            print(json.dumps({"ok": False, "error": r.get("stderr") or r.get("stdout")}, ensure_ascii=False, indent=2))
        return 0 if r["ok"] else 1

    if args.cmd == "reroute":
        bp = proj / "hardware" / "pcb_blueprint.json"
        if args.refs.strip() and (args.dx_mm != 0.0 or args.dy_mm != 0.0):
            rm = _invoke_script(
                [py, str(SCRIPT_DIR / "pcb_placer.py"), "move-group", "--blueprint", str(bp), "--refs", args.refs, "--dx-mm", str(args.dx_mm), "--dy-mm", str(args.dy_mm), "--out", str(bp)],
                timeout_s=30,
            )
            if not rm["ok"]:
                print(json.dumps({"ok": False, "failed_step": "move_group", "detail": rm}, ensure_ascii=False, indent=2))
                return 1
        eff_layers = args.layers or st.get("layers") or st.get("recommended_layers")
        cmd = [py, str(SCRIPT_DIR / "forge_run.py"), "--stage", "reroute", "--project", str(proj), "--session", session, "--auto-heal"]
        if eff_layers in (2, 4, 6):
            cmd.extend(["--layers", str(eff_layers)])
        if args.brief:
            cmd.append("--brief")
        r = _invoke_script(cmd, timeout_s=600)
        val = r.get("parsed") if isinstance(r.get("parsed"), dict) else {}
        if val:
            st["state"] = val.get("state") or ("PCB_VERIFIED" if val.get("ok") else "PCB_DRC_FAILED")
            st["can_continue"] = bool(val.get("can_continue", val.get("ok")))
            st["blocked_stages"] = val.get("blocked_stages") or []
            if "drc" in val or "drcCount" in val:
                st["drc"] = val.get("drc", val.get("drcCount"))
            save_state(proj, st)
            val["next_cmd"] = compute_next_cmd(proj, st)
            print(json.dumps(val, ensure_ascii=False, indent=2))
        else:
            print(json.dumps({"ok": False, "error": r.get("stderr") or r.get("stdout")}, ensure_ascii=False, indent=2))
        return 0 if r["ok"] else 1

    if args.cmd == "silk":
        cmd = [py, str(SCRIPT_DIR / "forge_run.py"), "--stage", "silk", "--project", str(proj), "--session", session]
        if args.title:
            cmd.extend(["--title", args.title])
        if args.brief:
            cmd.append("--brief")
        r = _invoke_script(cmd, timeout_s=180)
        val = r.get("parsed") if isinstance(r.get("parsed"), dict) else {}
        print(json.dumps(val or {"ok": False, "error": r.get("stderr") or r.get("stdout")}, ensure_ascii=False, indent=2))
        return 0 if r["ok"] else 1

    if args.cmd == "export":
        if st.get("state") not in ("PCB_VERIFIED", "EXPORTED") and not args.force:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "state": st.get("state"),
                        "can_continue": False,
                        "blocked_stages": ["manufacturing"],
                        "error": f"Blocked: current state is {st.get('state')!r}, not 'PCB_VERIFIED'. Pass DRC=0 first (or use --force).",
                        "next_cmd": compute_next_cmd(proj, st),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1
        name = args.name or st.get("project_name") or proj.name
        r = _invoke_script([py, str(SCRIPT_DIR / "eda_bridge.py"), "export-mfg", "--session", session, "--out-dir", str(proj / "hardware" / "manufacturing"), "--name", name], timeout_s=180)
        val = r.get("parsed") if isinstance(r.get("parsed"), dict) else {}
        if r["ok"]:
            st["state"] = "EXPORTED"
            save_state(proj, st)
        print(json.dumps(val or {"ok": r["ok"], "error": r.get("stderr") or r.get("stdout")}, ensure_ascii=False, indent=2))
        return 0 if r["ok"] else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
