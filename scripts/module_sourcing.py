#!/usr/bin/env python3
"""Component & Module Sourcing Gatekeeper (LCSC-Primary for Components; Taobao/JD/PDD-Primary for Modules).

- Onboard discrete components (ICs, ESP32 modules, passives, connectors/headers): LCSC (`lcsc`) primary
  so JLCEDA Pro CLI directly resolves standard symbols, footprints, 3D models, and SMT Basic library parts.
- External plug-in finished modules (screens, sensor breakouts, optics): Taobao, JD, Pinduoduo primary
  (LCSC optional fallback), with mandatory 5-field technical spec verification & WAIT_USER zero-hallucination gate.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

SUPPORTED_PLATFORMS = ("taobao", "jd", "pinduoduo", "lcsc")
MODULE_PRIMARY_PLATFORMS = ("taobao", "jd", "pinduoduo")
COMPONENT_PRIMARY_PLATFORMS = ("lcsc",)
REQUIRED_SPEC_FIELDS = ("pinout", "pin_order", "voltage_v", "pitch_mm", "mechanical_mm")


def build_four_platform_links(keyword: str, kind: str = "module") -> Dict[str, str]:
    q = urllib.parse.quote(keyword.strip())
    if kind == "component":
        return {
            "lcsc": f"https://so.szlcsc.com/global.html?k={q}",
        }
    return {
        "taobao": f"https://s.taobao.com/search?q={q}",
        "jd": f"https://search.jd.com/Search?keyword={q}",
        "pinduoduo": f"https://mobile.yangkeduo.com/search_result.html?search_key={q}",
        "lcsc": f"https://so.szlcsc.com/global.html?k={q}",
    }


def evaluate_module_record(record: Dict[str, Any]) -> Dict[str, Any]:
    name = record.get("name", "未命名模块")
    platform = record.get("source_platform", "")
    product_url = record.get("product_url", "")
    searched_platforms = set(record.get("searched_platforms", []))
    if platform:
        searched_platforms.add(platform)

    missing_platforms = [p for p in SUPPORTED_PLATFORMS if p not in searched_platforms]
    specs = record.get("specs", {}) or {}
    missing_specs = [f for f in REQUIRED_SPEC_FIELDS if not specs.get(f)]

    fallback_links = build_four_platform_links(name)
    display_links = record.get("platform_links") or fallback_links
    if product_url and platform in SUPPORTED_PLATFORMS:
        display_links = dict(display_links)
        display_links[platform] = product_url

    if missing_specs:
        wait_prompt = (
            f"模块「{name}」缺少以下关键技术资料，严禁凭空捏造：{', '.join(missing_specs)}。\n"
            "请通过以下商品链接查看并补充真实资料（卖家规格书 PDF / 详情页引脚与尺寸截图 / 卖家确认的引脚线序文本），"
            "或回复「切换立创标准替代件」：\n"
            + "\n".join(f"- {k.upper()}: {v}" for k, v in display_links.items())
        )
        return {
            "verified": False,
            "agent_state": "WAIT_USER",
            "fabrication_blocked": True,
            "module_name": name,
            "missing_spec_fields": missing_specs,
            "missing_platforms": missing_platforms,
            "product_links": display_links,
            "user_prompt": wait_prompt,
        }

    return {
        "verified": True,
        "agent_state": "READY",
        "fabrication_blocked": False,
        "module_name": name,
        "missing_spec_fields": [],
        "missing_platforms": missing_platforms,
        "product_links": display_links,
    }


def ingest_user_module_spec(
    out_dir: Path,
    module_id: str,
    name: str,
    source_platform: str,
    product_url: str,
    specs: Dict[str, Any],
) -> Path:
    if source_platform not in SUPPORTED_PLATFORMS:
        raise ValueError(f"source_platform must be one of {SUPPORTED_PLATFORMS}")
    missing = [f for f in REQUIRED_SPEC_FIELDS if not specs.get(f)]
    if missing:
        raise ValueError(f"Cannot ingest incomplete module spec, missing: {missing}")

    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{module_id}.md"
    now = datetime.now(timezone.utc).isoformat()
    content = (
        f"# 模块实测/用户提供资料档案：{name}\n\n"
        f"- **module_id**: `{module_id}`\n"
        f"- **source_platform**: `{source_platform}`\n"
        f"- **product_url**: {product_url}\n"
        f"- **verified_by**: `user_supplied`\n"
        f"- **ingested_at**: `{now}`\n\n"
        "## 核验技术参数（SSOT 依据）\n\n"
        "```json\n"
        f"{json.dumps(specs, ensure_ascii=False, indent=2)}\n"
        "```\n"
    )
    target.write_text(content, encoding="utf-8")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="4-Platform Module Sourcing & Zero-Hallucination Gate")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_links = sub.add_parser("links", help="Generate compliant search links (LCSC for components; Taobao/JD/PDD primary for modules)")
    p_links.add_argument("--keyword", required=True)
    p_links.add_argument("--kind", choices=["module", "component"], default="module")

    p_ver = sub.add_parser("verify", help="Verify module record completeness; emit WAIT_USER prompt if missing")
    p_ver.add_argument("--record", required=True, help="Path to module sourcing JSON record")

    p_ing = sub.add_parser("ingest", help="Ingest verified user-supplied module documentation")
    p_ing.add_argument("--out-dir", required=True)
    p_ing.add_argument("--module-id", required=True)
    p_ing.add_argument("--record", required=True)

    args = parser.parse_args()
    if args.cmd == "links":
        print(json.dumps(build_four_platform_links(args.keyword, kind=args.kind), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "verify":
        rec = json.loads(Path(args.record).read_text(encoding="utf-8"))
        res = evaluate_module_record(rec)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["verified"] else 3
    if args.cmd == "ingest":
        rec = json.loads(Path(args.record).read_text(encoding="utf-8"))
        path = ingest_user_module_spec(
            out_dir=Path(args.out_dir),
            module_id=args.module_id,
            name=rec["name"],
            source_platform=rec["source_platform"],
            product_url=rec.get("product_url", ""),
            specs=rec.get("specs", {}),
        )
        print(json.dumps({"ingested": str(path)}, ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
