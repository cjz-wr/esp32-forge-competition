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

DSH_FAST_LANE_BANNER = """
> [!IMPORTANT]
> ## ⚡ DSH (DeepSeek Harness) 专属极速 5 步铁律（目标总耗时 6~8 分钟，严禁超时！）
> 1. **绝对禁止在项目目录下手写任何一次性 `*.py` 辅助脚本、禁止写 PowerShell `foreach` 暴力穷举布线循环，且绝对禁止修改 `<S>/scripts/*.py` 技能源码**！
>    - 若 98% 已布通仅剩 **1~3 根飞线**：先看 `route_plan.json` 返回的 **`congestion_diagnosis`**（已直接列出挡路网络 `blocking_nets`、最近空过孔 `nearest_free_via_mil` 与 9×9 拥堵图），直接运行 **1 秒 AI 手术刀局部补线**（锁住 98% 已通走线、只拆重布挡路网并支持指定中转点/换层）：
>      `python <S>/scripts/pcb_router.py --pads-json hardware/pcb_pads.json --patch-plan hardware/route_plan.json --rip-nets <挡路网> --prioritize-nets <未通网> --waypoints "<未通网>:<x_mil>,<y_mil>,L2" --out hardware/route_plan.json`
>      通了之后直接 `pcb_builder.py apply-route`！
>    - 若仍需微调摆件：只用 `pcb_placer.py move-group` 挪开挡道小件或旋转细间距 IC `90°` 后跑 **`forge_run.py --stage reroute`** 保留手调坐标重布，严禁重跑 `--stage pcb` 覆盖摆件！
> 2. **全程严格折叠为 5 步，拒绝把命令拆碎成 25~40 轮思考**：
>    - **Step 1**：简短询问用户 1 次确认档位/层数/是否要固件（默认仅硬件）。
>    - **Step 2**：跑 1 条 `python <S>/scripts/parallel_prep.py --name "<ASCII名>" --blocks ... --out hardware/prep_report.json`（自动启独立无头会话建工程，绝不碰用户 GUI）。
>    - **Step 3**：写出 1 份零坐标 `hardware/circuit.json`（优先用 `"uses"` 积木块 + `"gpio"` 直连简写，主控自动锁死 `U1`）。
>    - **Step 4（1 条命令跑完原理图）**：运行 `python <S>/scripts/forge_run.py --stage sch --circuit hardware/circuit.json --project . --session <UUID>` → 核对 `page_previews` 中每张图。仅当 `ready_for_pcb: true` 且逐页确认无越框或重叠后进入 Step 5。若为 `SCH_VISUAL_FAILED`，先查 `schematic_visual_audit.json`，按 next_action 调用 `forge_run.py --stage sch-fix --page <失败页码> --project . --session <UUID> --brief`。禁止为局部越框反复改分页、单独执行 reposition 或跳过连线；达到修复上限就报告。
>    - **Step 5（1 条命令跑完 PCB + 导出交付）**：运行 `python <S>/scripts/forge_run.py --stage pcb --project . --session <UUID> --layers <2|4|6> --resume --auto-heal --brief` → 看 `pcb_2d_preview.png` 1 眼（如需微调最多 1 轮 `pcb_placer.py move-group` + 跑 **`forge_run.py --stage reroute`**，严禁再跑 `--stage pcb` 覆盖手调布局！）→ 运行 `eda_bridge.py export-mfg` 直接交付！
> 3. **止损铁律**：遇到任何报错先跑 0.01 秒 `troubleshoot_tree.py diagnose`，**严禁盲目切换板层数（如 4 层私自改 6 层）或反复重试超过 2 轮**。

"""


DSH_QUALITY_RULES_OVERRIDE = """
> [!IMPORTANT]
> ## ⚡ DSH (DeepSeek Harness) 质量模式执行覆盖规则（必读！）
> 1. **禁止拆碎跑 15 条零散命令**：原理图阶段直接运行 **`python <S>/scripts/forge_run.py --stage sch --circuit hardware/circuit.json --project . --session <UUID>`**；PCB 阶段直接运行 **`python <S>/scripts/forge_run.py --stage pcb --project . --session <UUID> --layers <2|4|6>`**。
> 2. **视觉精修严格限 1 轮**：看 1 眼 `schematic_page_*.png` / `pcb_2d_preview.png`，如确实有局部瑕疵，最多跑 **1 次** `move-group`（严禁迭代 2~5 轮、严禁手写 `*.py` 脚本、严禁重拆页）。
> 3. **放行标准**：原理图须 `ready_for_pcb: true` 且逐页视觉复核通过才能进入 PCB；PCB 跑完 `forge_run.py --stage pcb` 后立刻 `export-mfg` 并收尾补文档交付。

"""


def _apply_platform_overlay(platform: str, dst: Path) -> None:
    """Inject platform-specific execution guardrails (e.g. DSH fast-lane anti-overthinking overlay
    across BOTH SKILL.md AND references/quality-mode-rules.md so zero conflicting rules remain)."""
    if platform != "dsh":
        return
    skill_md = dst / "SKILL.md"
    if skill_md.exists():
        txt = skill_md.read_text(encoding="utf-8")
        if "DSH (DeepSeek Harness)" not in txt:
            if txt.startswith("---"):
                end_fm = txt.find("\n---", 3)
                if end_fm != -1:
                    insert_at = end_fm + 4
                    txt = txt[:insert_at] + "\n" + DSH_FAST_LANE_BANNER.strip() + "\n" + txt[insert_at:]
                else:
                    txt = DSH_FAST_LANE_BANNER.lstrip() + txt
            else:
                txt = DSH_FAST_LANE_BANNER.lstrip() + txt
        # Replace Section 3's granular 15-step quality chain with DSH's 2-command forge_run.py route
        # so DSH never sees conflicting instructions between the top banner and Section 3!
        old_q_prefix = "- 选 **`🏆 quality`** →"
        if old_q_prefix in txt:
            lines = txt.splitlines()
            new_lines = []
            for ln in lines:
                if ln.strip().startswith(old_q_prefix):
                    new_lines.append(
                        '  - 选 **`🏆 quality`** → **DSH 严格走 5 步极速总控**（禁止拆碎跑 15 条命令、禁止手写 `hardware/*.py`）：'
                        '`parallel_prep.py` 独立无头建工程 → 写 1 份零坐标 `circuit.json`（优先 `"uses"` 积木块 + `"gpio"`）→ '
                        '**`forge_run.py --stage sch`**（确认 `ready_for_pcb: true` 并逐页检查预览）→ '
                        '**`forge_run.py --stage pcb --layers <2|4|6>`**（1 条命令跑完 PCB + 自动缩板 + 丝印 + 看 2D 图 1 眼）→ '
                        '`eda_bridge.py export-mfg` 导出制造包 → 一次性补齐 `.workflow/` 与 `docs/` 交付（默认仅硬件，不写固件）。'
                    )
                else:
                    new_lines.append(ln)
            txt = "\n".join(new_lines) + "\n"
        skill_md.write_text(txt, encoding="utf-8")

    q_rules = dst / "references" / "quality-mode-rules.md"
    if q_rules.exists():
        qtxt = q_rules.read_text(encoding="utf-8")
        if "DSH (DeepSeek Harness)" not in qtxt:
            q_rules.write_text(DSH_QUALITY_RULES_OVERRIDE.lstrip() + qtxt, encoding="utf-8")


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


def install_to_target(repo_root: Path, dst: Path, platform: str = "") -> int:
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
    if platform:
        _apply_platform_overlay(platform, dst)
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
        count = install_to_target(repo_root, dst, platform=plat)
        results.append({"platform": plat, "path": str(dst), "files": count})

    print(json.dumps({"skill": SKILL_NAME, "installed": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
