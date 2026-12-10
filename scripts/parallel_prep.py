#!/usr/bin/env python3
"""Universal Multi-Threaded Phase-1 Preparation Engine for ESP32-Forge (v1.7.0).

Runs all 3 independent Phase-1 startup tracks in parallel threads (so EVEN single-agent
platforms like DeepSeek Harness get full concurrent startup speedup in ONE command!):
  - Thread A: Launch isolated headless JLCEDA session & create/open blank project (`--new-session`)
  - Thread B: Resolve requested verified subcircuit blocks (`subcircuits.py`)
  - Thread C: Run 3-tier symbol pinout & real footprint_mm introspection (`parts_cache.py inspect`)
              for any extra / novel chips, flagging exact `needs_datasheet_parts`!

Usage:
  python scripts/parallel_prep.py --name "IGW-S3" --blocks esp32s3_core w5500_magjack rs485_iso buck_24v_5v ldo_5v_3v3 spi_display_hdr --parts C2686274 C911704 --out hardware/prep_report.json [--dry-run]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from eda_bridge import create_and_open_project  # noqa: E402
from parts_cache import inspect_parts  # noqa: E402
from subcircuits import VERIFIED_BLOCKS, list_blocks  # noqa: E402


def run_parallel_prep(
    project_name: str,
    *,
    blocks: Optional[List[str]] = None,
    extra_parts: Optional[List[str]] = None,
    session_id: Optional[str] = None,
    new_session: bool = True,
    skip_eda: bool = False,
    use_network: bool = True,
    db_path: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    t0 = time.time()
    req_blocks = [b.strip() for b in (blocks or []) if b.strip()]
    req_parts = [p.strip() for p in (extra_parts or []) if p.strip()]

    def _task_eda() -> Dict[str, Any]:
        if skip_eda:
            return {"ok": True, "skipped": True}
        return create_and_open_project(
            session_id,
            project_name,
            new_session=(new_session and not session_id),
            dry_run=dry_run,
        )

    def _task_blocks() -> Dict[str, Any]:
        matched = []
        unknown = []
        for b in req_blocks:
            if b in VERIFIED_BLOCKS:
                blk = VERIFIED_BLOCKS[b]
                matched.append(
                    {
                        "block": b,
                        "summary": blk["summary"],
                        "part_count": len(blk["parts"]),
                        "ports": blk["default_ports"],
                    }
                )
            else:
                unknown.append(b)
        return {
            "ok": len(unknown) == 0,
            "matched": matched,
            "unknown": unknown,
            "available_blocks": [x["name"] for x in list_blocks()],
        }

    def _task_inspect() -> Dict[str, Any]:
        if not req_parts:
            return {
                "ok": True,
                "count": 0,
                "cache_hits": 0,
                "needs_datasheet_parts": [],
                "skip_web_search_recommended": True,
                "parts": [],
            }
        return inspect_parts(
            req_parts,
            session_id=session_id if not new_session else None,
            use_network=use_network,
            db_path=db_path,
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_eda = pool.submit(_task_eda)
        f_blk = pool.submit(_task_blocks)
        f_ins = pool.submit(_task_inspect)
        eda_res = f_eda.result()
        blk_res = f_blk.result()
        ins_res = f_ins.result()

    # If we created a brand-new session AND any extra_parts were unresolved keywords, do a quick L3 pass on the new session
    new_sid = eda_res.get("sessionId") if isinstance(eda_res, dict) else None
    unresolved_kw = [
        p.get("query")
        for p in (ins_res.get("parts") or [])
        if p.get("query") and not p.get("found", True)
    ]
    if new_sid and unresolved_kw and not dry_run and not skip_eda:
        l3 = inspect_parts(unresolved_kw, session_id=str(new_sid), use_network=use_network, db_path=db_path)
        l3_by_q = {q: rec for q, rec in zip(unresolved_kw, l3.get("parts") or [])}
        merged = [l3_by_q.get(p.get("query"), p) if p.get("query") in l3_by_q else p for p in ins_res.get("parts") or []]
        ins_res["parts"] = merged
        ins_res["needs_datasheet_parts"] = [r.get("lcsc") or r.get("query") for r in merged if r.get("needs_datasheet")]
        ins_res["skip_web_search_recommended"] = len(ins_res["needs_datasheet_parts"]) == 0

    return {
        "ok": bool(eda_res.get("ok") and blk_res.get("ok") and ins_res.get("ok")),
        "elapsed_sec": round(time.time() - t0, 2),
        "project_name": project_name,
        "sessionId": new_sid or session_id,
        "eda": eda_res,
        "blocks": blk_res,
        "inspected_parts": ins_res,
        "needs_datasheet_parts": ins_res.get("needs_datasheet_parts", []),
        "skip_web_search_recommended": bool(ins_res.get("skip_web_search_recommended", True)),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ESP32-Forge Universal Multi-Threaded Phase-1 Prep")
    parser.add_argument("--name", required=True, help="Project friendly name")
    parser.add_argument("--blocks", nargs="*", default=[], help="Verified subcircuit blocks to load")
    parser.add_argument("--parts", nargs="*", default=[], help="Extra LCSC C-numbers / aliases / keywords to introspect")
    parser.add_argument("--session", help="Optional existing JLCEDA session UUID (if omitted, launches isolated --new-session)")
    parser.add_argument("--skip-eda", action="store_true", help="Skip EDA project creation (blocks + parts introspection only)")
    parser.add_argument("--no-net", action="store_true", help="Offline SQLite cache only")
    parser.add_argument("--db", help="Optional SQLite cache path override")
    parser.add_argument("--dry-run", action="store_true", help="Dry-run EDA project creation")
    parser.add_argument("--out", help="Optional output JSON report path (e.g. hardware/prep_report.json)")

    args = parser.parse_args(argv)
    rep = run_parallel_prep(
        args.name,
        blocks=args.blocks,
        extra_parts=args.parts,
        session_id=args.session,
        new_session=(not bool(args.session)),
        skip_eda=args.skip_eda,
        use_network=not args.no_net,
        db_path=args.db,
        dry_run=args.dry_run,
    )
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
