#!/usr/bin/env python3
"""One-command cross-platform installer/syncer for the ESP32-Forge Agent Skill.

Installs a clean, self-contained copy of `esp32-forge` (`SKILL.md`, `README.md`,
`references/`, `schemas/`, `scripts/`, `templates/`) into Antigravity, GitHub Copilot,
OpenAI Codex, Claude Code, DeepSeek Harness (`dsh`), TRAE CN, and/or WorkBuddy global skill directories.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Dict, List

SKILL_NAME = "esp32-forge"
COPY_FILES = ("SKILL.md", "README.md")
COPY_DIRS = ("references", "schemas", "scripts", "templates")


def default_targets(home: Path) -> Dict[str, Path]:
    return {
        "antigravity": home / ".gemini" / "config" / "skills" / SKILL_NAME,
        "copilot": home / ".copilot" / "skills" / SKILL_NAME,
        "codex": home / ".codex" / "skills" / SKILL_NAME,
        "claude": home / ".claude" / "skills" / SKILL_NAME,
        "dsh": home / ".dsh" / "skills" / SKILL_NAME,
        "trae-cn": home / ".trae-cn" / "skills" / SKILL_NAME,
        "workbuddy": home / ".workbuddy" / "skills" / SKILL_NAME,
    }


EXCLUDED_SCRIPTS = {"sync_competition_repo.py"}


def _ignore_junk(dirpath: str, names: List[str]) -> List[str]:
    dp = Path(dirpath)
    return [
        n
        for n in names
        if n == "__pycache__"
        or n.endswith(".pyc")
        or n.endswith(".pyo")
        or (dp.name == "scripts" and n in EXCLUDED_SCRIPTS)
    ]


def install_to_target(repo_root: Path, dst: Path) -> int:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for fname in COPY_FILES:
        src_f = repo_root / fname
        if src_f.exists():
            shutil.copy2(src_f, dst / fname)
    for dname in COPY_DIRS:
        src_d = repo_root / dname
        if src_d.exists():
            shutil.copytree(src_d, dst / dname, ignore=_ignore_junk)
    return sum(1 for p in dst.rglob("*") if p.is_file())


def main(argv: List[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parent.parent
    home = Path.home()
    all_targets = default_targets(home)

    parser = argparse.ArgumentParser(description="Install/sync ESP32-Forge skill to local AI Agent platforms.")
    parser.add_argument(
        "--platforms",
        nargs="+",
        choices=list(all_targets.keys()) + ["all"],
        default=["antigravity", "copilot", "codex"],
        help="Target platforms (default: antigravity copilot codex).",
    )
    args = parser.parse_args(argv)

    selected = list(all_targets.keys()) if "all" in args.platforms else args.platforms
    results = []
    for plat in selected:
        dst = all_targets[plat]
        count = install_to_target(repo_root, dst)
        results.append({"platform": plat, "path": str(dst), "files": count})

    print(json.dumps({"skill": SKILL_NAME, "installed": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
