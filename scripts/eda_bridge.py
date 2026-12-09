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
import json
import os
import platform
import shutil
import string
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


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
    det = detect_cli(probe_help=False)
    if not det["found"]:
        return {"ok": False, "error": "CLI_NOT_INSTALLED", "detail": det["message"]}
    cmd = [det["executable"], *args]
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
    return 1


if __name__ == "__main__":
    sys.exit(main())
