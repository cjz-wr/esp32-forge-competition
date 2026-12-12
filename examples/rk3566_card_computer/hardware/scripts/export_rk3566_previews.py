#!/usr/bin/env python3
"""Export high-resolution 2D soldermask preview, routing layer view, and 4 quadrant zooms for RK3566-Card-Computer."""
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
PREV_DIR = Path(__file__).resolve().parents[1] / "previews"
PREV_DIR.mkdir(parents=True, exist_ok=True)
SESSION = "50dc02e9-03f1-48bf-9a16-dd7c7210f101"


def main() -> int:
    cmd = [
        sys.executable,
        str(REPO_ROOT / "scripts" / "eda_bridge.py"),
        "audit-live",
        "--session", SESSION,
        "--kind", "pcb",
        "--out", str(PREV_DIR),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, check=False)
    print(r.stdout[-3000:] if r.stdout else "")
    if r.stderr:
        print("STDERR:", r.stderr[-1000:])
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
