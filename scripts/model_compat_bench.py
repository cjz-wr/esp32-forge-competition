#!/usr/bin/env python3
"""Multi-Model Vendor Compatibility Benchmark Recorder & Matrix Renderer.

Strictly follows competition rules:
- Same project version (git commit) + same 3 test cases across different vendors
- One vendor counted once; only verified passing runs count toward total score
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
BENCH_DIR = ROOT / "benchmarks"
MATRIX_MD = ROOT / "COMPATIBILITY_MATRIX.md"


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "vendor"


def current_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT), stderr=subprocess.DEVNULL, text=True
        ).strip()
    except Exception:
        return "uncommitted"


def record_vendor_result(
    bench_dir: Path,
    vendor: str,
    model: str,
    command: str,
    case1_status: str,
    case2_status: str,
    case3_status: str,
    commit: str = "",
    notes: str = "",
) -> Dict[str, Any]:
    vslug = slugify(vendor)
    vdir = bench_dir / vslug
    vdir.mkdir(parents=True, exist_ok=True)
    commit_hash = commit or current_commit()
    overall = "PASS" if all(s == "pass" for s in (case1_status, case2_status, case3_status)) else "FAIL"
    now = datetime.now(timezone.utc).isoformat()

    data = {
        "vendor": vendor,
        "vendor_slug": vslug,
        "model": model,
        "commit": commit_hash,
        "command": command,
        "cases": {"case_01": case1_status, "case_02": case2_status, "case_03": case3_status},
        "overall": overall,
        "notes": notes,
        "recorded_at": now,
    }
    (vdir / "report.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = (
        f"# 模型厂商实测存证：{vendor} ({model})\n\n"
        f"- **作品 Commit**：`{commit_hash}`\n"
        f"- **运行命令**：`{command}`\n"
        f"- **Case 01**：`{case1_status}` | **Case 02**：`{case2_status}` | **Case 03**：`{case3_status}`\n"
        f"- **综合结果**：**{overall}**\n"
        f"- **记录时间**：`{now}`\n"
        f"- **备注**：{notes or '无'}\n"
    )
    (vdir / "report.md").write_text(md, encoding="utf-8")
    return data


def render_matrix(bench_dir: Path, out_md: Path) -> Dict[str, Any]:
    records: List[Dict[str, Any]] = []
    if bench_dir.exists():
        for rfile in sorted(bench_dir.glob("*/report.json")):
            records.append(json.loads(rfile.read_text(encoding="utf-8")))

    passed_vendors = [r for r in records if r.get("overall") == "PASS"]
    lines = [
        "# 多模型厂商兼容性实测矩阵",
        "",
        "> 严格遵循赛事计分规则：**使用同一作品版本（相同 Git Commit）和同一组测试样例（Case 01 ~ Case 03）实测不同模型厂商，同一厂商仅计一次，只统计实测通过的厂商。**",
        "",
        f"- **已录入厂商数**：`{len(records)}`",
        f"- **全量通过厂商数（计分有效）**：`{len(passed_vendors)}`",
        "",
        "| 序号 | 模型厂商 | 模型名称与版本 | 作品 Commit | Case 01 | Case 02 | Case 03 | 综合结论 | 运行记录 |",
        "| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    if not records:
        lines.append("| - | *(暂无实测记录，严禁预填假结果)* | - | - | - | - | - | - | - |")
    else:
        for i, r in enumerate(records, 1):
            c = r["cases"]
            rel_link = f"benchmarks/{r['vendor_slug']}/report.md"
            lines.append(
                f"| {i} | {r['vendor']} | `{r['model']}` | `{r['commit']}` | `{c['case_01']}` | `{c['case_02']}` | `{c['case_03']}` | **{r['overall']}** | [report.md]({rel_link}) |"
            )

    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"total_vendors": len(records), "passed_vendors": len(passed_vendors), "matrix_path": str(out_md)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Multi-Model Vendor Benchmark Recorder & Renderer")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_rec = sub.add_parser("record")
    p_rec.add_argument("--vendor", required=True)
    p_rec.add_argument("--model", required=True)
    p_rec.add_argument("--command", required=True)
    p_rec.add_argument("--case1-status", choices=["pass", "fail"], required=True)
    p_rec.add_argument("--case2-status", choices=["pass", "fail"], required=True)
    p_rec.add_argument("--case3-status", choices=["pass", "fail"], required=True)
    p_rec.add_argument("--commit", default="")
    p_rec.add_argument("--notes", default="")

    sub.add_parser("render")

    args = parser.parse_args()
    if args.cmd == "record":
        res = record_vendor_result(
            BENCH_DIR,
            args.vendor,
            args.model,
            args.command,
            args.case1_status,
            args.case2_status,
            args.case3_status,
            commit=args.commit,
            notes=args.notes,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "render":
        res = render_matrix(BENCH_DIR, MATRIX_MD)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
