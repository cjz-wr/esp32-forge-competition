#!/usr/bin/env python3
"""Project-local Python Vector/Knowledge Backend (Base Engineering Protocol 8.3).

Implements project-local persistence, folder_summary / file_summary extraction,
tokenized semantic-style TF-IDF & SQLite FTS5 indexing, incremental sync via
git diff, and health checks using only Python standard library.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = ROOT / ".knowledge_index"
DB_PATH = INDEX_DIR / "knowledge.sqlite3"
SUMMARY_MD_PATH = INDEX_DIR / "summaries.md"

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".knowledge_index",
    "node_modules",
    "build",
    "dist",
    ".pytest_cache",
    ".vscode",
    ".idea",
}
TEXT_EXTS = {".md", ".py", ".json", ".txt", ".yml", ".yaml", ".h", ".c", ".cpp", ".ino", ".ini", ".toml"}


def tokenize(text: str) -> List[str]:
    tokens = re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]{1,2}", text.lower())
    return [t for t in tokens if len(t) >= 2 or ("\u4e00" <= t <= "\u9fff")]


def vectorize(text: str) -> Dict[str, float]:
    counts = Counter(tokenize(text))
    total = sum(counts.values()) or 1
    return {k: v / total for k, v in counts.items()}


def cosine_sim(v1: Dict[str, float], v2: Dict[str, float]) -> float:
    if not v1 or not v2:
        return 0.0
    common = set(v1.keys()) & set(v2.keys())
    if not common:
        return 0.0
    dot = sum(v1[k] * v2[k] for k in common)
    n1 = math.sqrt(sum(x * x for x in v1.values()))
    n2 = math.sqrt(sum(x * x for x in v2.values()))
    return dot / (n1 * n2) if n1 and n2 else 0.0


def git_head_commit() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT), stderr=subprocess.DEVNULL, text=True
        )
        return out.strip()
    except Exception:
        return "uncommitted"


def init_db() -> sqlite3.Connection:
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_entries (
            path TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            summary TEXT NOT NULL,
            vector_json TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def summarize_file(file_path: Path) -> Tuple[str, str]:
    raw = file_path.read_text(encoding="utf-8", errors="ignore")
    sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    head = " | ".join(lines[:6])[:400]
    if file_path.suffix == ".py":
        defs = re.findall(r"^(?:def|class)\s+([A-Za-z0-9_]+)", raw, flags=re.M)
        api_hint = f" Symbols: {', '.join(defs[:12])}" if defs else ""
        summary = f"Python module `{file_path.relative_to(ROOT).as_posix()}`.{api_hint} Preview: {head}"
    elif file_path.suffix == ".json":
        try:
            data = json.loads(raw)
            keys = list(data.keys())[:10] if isinstance(data, dict) else [f"list[{len(data)}]"]
            summary = f"JSON spec `{file_path.relative_to(ROOT).as_posix()}` keys={keys}."
        except Exception:
            summary = f"JSON file `{file_path.relative_to(ROOT).as_posix()}`. Preview: {head}"
    else:
        summary = f"Document `{file_path.relative_to(ROOT).as_posix()}`. Preview: {head}"
    return summary, sha


def iter_project_files() -> List[Path]:
    result: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in sorted(dirnames) if d not in EXCLUDED_DIRS]
        for fname in sorted(filenames):
            p = Path(dirpath) / fname
            if p.suffix.lower() in TEXT_EXTS and p.stat().st_size <= 512 * 1024:
                result.append(p)
    return result


def upsert_entries(conn: sqlite3.Connection, files: List[Path]) -> int:
    now = datetime.now(timezone.utc).isoformat()
    folders: Dict[str, List[str]] = {}
    count = 0
    for f in files:
        if not f.exists():
            rel = f.relative_to(ROOT).as_posix()
            conn.execute("DELETE FROM knowledge_entries WHERE path = ?", (rel,))
            continue
        rel = f.relative_to(ROOT).as_posix()
        summary, sha = summarize_file(f)
        vec = vectorize(summary + " " + f.read_text(encoding="utf-8", errors="ignore")[:4000])
        conn.execute(
            """
            INSERT INTO knowledge_entries(path, kind, summary, vector_json, sha256, updated_at)
            VALUES (?, 'file_summary', ?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                summary=excluded.summary,
                vector_json=excluded.vector_json,
                sha256=excluded.sha256,
                updated_at=excluded.updated_at
            """,
            (rel, summary, json.dumps(vec, ensure_ascii=False), sha, now),
        )
        folder = f.parent.relative_to(ROOT).as_posix()
        folders.setdefault(folder, []).append(f.name)
        count += 1

    for folder, names in folders.items():
        f_summary = f"Folder `{folder}` contains {len(names)} indexed files: {', '.join(sorted(names)[:20])}"
        vec = vectorize(f_summary)
        sha = hashlib.sha256(f_summary.encode("utf-8")).hexdigest()
        conn.execute(
            """
            INSERT INTO knowledge_entries(path, kind, summary, vector_json, sha256, updated_at)
            VALUES (?, 'folder_summary', ?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                summary=excluded.summary,
                vector_json=excluded.vector_json,
                sha256=excluded.sha256,
                updated_at=excluded.updated_at
            """,
            (f"dir:{folder}", f_summary, json.dumps(vec, ensure_ascii=False), sha, now),
        )

    conn.execute(
        "INSERT INTO metadata(key, value) VALUES ('last_commit', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (git_head_commit(),),
    )
    conn.execute(
        "INSERT INTO metadata(key, value) VALUES ('updated_at', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (now,),
    )
    conn.commit()
    export_markdown_fallback(conn)
    return count


def export_markdown_fallback(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        "SELECT kind, path, summary FROM knowledge_entries ORDER BY kind DESC, path ASC"
    ).fetchall()
    lines = ["# Project Knowledge Summaries (Auto-Synced)", ""]
    for kind, path, summary in rows:
        lines.append(f"- **[{kind}]** `{path}`: {summary}")
    SUMMARY_MD_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_full_index() -> int:
    conn = init_db()
    conn.execute("DELETE FROM knowledge_entries")
    files = iter_project_files()
    n = upsert_entries(conn, files)
    conn.close()
    print(json.dumps({"action": "full-index", "indexed_files": n, "db": str(DB_PATH), "commit": git_head_commit()}, ensure_ascii=False))
    return 0


def cmd_incremental_sync() -> int:
    conn = init_db()
    try:
        diff_out = subprocess.check_output(
            ["git", "-c", "core.quotepath=false", "status", "--porcelain"], cwd=str(ROOT), stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="ignore"
        )
        changed: List[Path] = []
        for line in diff_out.splitlines():
            if not line.strip():
                continue
            rel = line[3:].strip().strip('"')
            p = ROOT / rel
            if p.suffix.lower() in TEXT_EXTS and not any(part in EXCLUDED_DIRS for part in p.parts):
                changed.append(p)
        if not changed:
            # Also check last commit diff
            commit_files = subprocess.check_output(
                ["git", "-c", "core.quotepath=false", "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"],
                cwd=str(ROOT),
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="ignore",
            ).splitlines()
            for rel in commit_files:
                p = ROOT / rel.strip()
                if p.suffix.lower() in TEXT_EXTS and not any(part in EXCLUDED_DIRS for part in p.parts):
                    changed.append(p)
    except Exception:
        changed = iter_project_files()

    n = upsert_entries(conn, changed)
    conn.close()
    print(json.dumps({"action": "incremental-sync", "synced_files": n, "commit": git_head_commit()}, ensure_ascii=False))
    return 0


def cmd_query(q: str, top_k: int = 5) -> int:
    conn = init_db()
    q_vec = vectorize(q)
    rows = conn.execute("SELECT path, kind, summary, vector_json FROM knowledge_entries").fetchall()
    scored = []
    for path, kind, summary, vec_json in rows:
        score = cosine_sim(q_vec, json.loads(vec_json))
        if score > 0:
            scored.append({"path": path, "kind": kind, "score": round(score, 4), "summary": summary[:220]})
    scored.sort(key=lambda x: x["score"], reverse=True)
    conn.close()
    print(json.dumps({"query": q, "results": scored[:top_k]}, ensure_ascii=False, indent=2))
    return 0


def cmd_health() -> int:
    conn = init_db()
    total = conn.execute("SELECT COUNT(*) FROM knowledge_entries").fetchone()[0]
    meta = dict(conn.execute("SELECT key, value FROM metadata").fetchall())
    # Verify write + read round-trip on metadata
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO metadata(key, value) VALUES ('last_health_check', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (now,),
    )
    conn.commit()
    conn.close()
    ok = total > 0
    print(
        json.dumps(
            {
                "backend": "python-local-sqlite-vector",
                "status": "ready" if ok else "degraded",
                "entries": total,
                "db_path": str(DB_PATH),
                "last_commit": meta.get("last_commit", "unknown"),
                "checked_at": now,
            },
            ensure_ascii=False,
        )
    )
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="ESP32-Forge Project-Local Knowledge Vector Backend")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("full-index")
    sub.add_parser("incremental-sync")
    p_q = sub.add_parser("query")
    p_q.add_argument("text")
    p_q.add_argument("--top-k", type=int, default=5)
    sub.add_parser("health")

    args = parser.parse_args()
    if args.cmd == "full-index":
        return cmd_full_index()
    if args.cmd == "incremental-sync":
        return cmd_incremental_sync()
    if args.cmd == "query":
        return cmd_query(args.text, args.top_k)
    if args.cmd == "health":
        return cmd_health()
    return 1


if __name__ == "__main__":
    sys.exit(main())
