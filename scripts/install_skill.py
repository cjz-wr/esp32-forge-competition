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
> ## ⚡ {label} 专属极速 5 步铁律（目标总耗时 5~8 分钟，严禁超时！）
> 1. **绝对禁止翻读 `<S>/scripts/*.py` 源码、禁止对脚本跑 `--help` 试探参数、禁止调用旧版 `fast_pipeline.py`、禁止手写任何一次性 `*.py` 辅助脚本或修改技能源码**！所有必用命令都在下方 5 步里直接给出，照抄即可！
>    - 未指定层数时禁止预填 layers，普通 S3-WROOM 优先四层。布线失败先看 vision_index 里的局部 SVG、blocking_nets 和坐标，缺少视觉能力时看 JSON。
>      `python <S>/scripts/pcb_vision.py --project . --net <未通网>`
>      局部补线由 --repair 自动执行。禁止仅凭路由通过或 DRC 零错误宣称制造就绪。
>    - 若仍需微调摆件：只用 `pcb_placer.py move-group` 挪开挡道小件或旋转细间距 IC `90°` 后跑 **`forge_run.py --stage reroute`** 保留手调坐标重布，严禁重跑 `--stage pcb` 覆盖摆件！
> 2. **全程严格折叠为 5 步，拒绝把命令拆碎成 25~40 轮思考**：
>    - **Step 1**：简短询问用户 1 次确认档位/层数/是否要固件（默认仅硬件；若用户首句已明确需求与硬件交付，直接进入 Step 2）。
>    - **Step 2**：跑 1 条 `python <S>/scripts/parallel_prep.py --name "<ASCII名>" --blocks ... --out hardware/prep_report.json`（自动启独立无头会话建工程，绝不碰用户 GUI）。如需查不在积木库里的冷门传感器/FPC 料号，合并在 1 条 `eda_bridge.py search-parts --session <UUID> --queries ...` + 1 条 `inspect-parts` 查完。
>    - **Step 3**：写出 1 份零坐标 `hardware/circuit.json`（优先用 `"uses"` 积木块 + `"gpio"` 直连简写，主控自动锁死 `U1`；未强要求大板尺寸时不要硬写过大的 `width_mm`/`height_mm`，让编译器紧凑定尺）。
>    - **Step 4（1 条命令跑完原理图）**：运行 `python <S>/scripts/forge_run.py --stage sch --circuit hardware/circuit.json --project . --session <UUID> --brief` → 核对 `page_previews` 中每张图。仅当 `ready_for_pcb: true` 且逐页确认无越框或重叠后进入 Step 5。若为 `SCH_VISUAL_FAILED`，先查 `schematic_visual_audit.json`，按 next_action 调用 `forge_run.py --stage sch-fix --page <失败页码> --project . --session <UUID> --brief`。禁止为局部越框反复改分页、单独执行 reposition 或跳过连线；达到修复上限就报告。
>    - **Step 5（1 条命令跑完 PCB + 导出交付）**：运行 `python <S>/scripts/forge_run.py --stage pcb --project . --session <UUID> --resume --auto-heal --brief` → 看 `pcb_2d_preview.png` 1 眼（如需微调最多 1 轮 `pcb_placer.py move-group` + 跑 **`forge_run.py --stage reroute`**，严禁再跑 `--stage pcb` 覆盖手调布局！）→ PCB_VERIFIED 且检查通过再运行 `eda_bridge.py export-mfg`。
> 3. **止损铁律**：遇到任何报错先跑 0.01 秒 `troubleshoot_tree.py diagnose`，**严禁盲目切换板层数（如 4 层私自改 6 层）或反复重试超过 2 轮**。

"""


DSH_QUALITY_RULES_OVERRIDE = """
> [!IMPORTANT]
> ## ⚡ {label} 质量模式执行覆盖规则（必读！）
> 1. **禁止拆碎跑 15 条零散命令、禁止调用 `fast_pipeline.py`**：原理图阶段直接运行 **`python <S>/scripts/forge_run.py --stage sch --circuit hardware/circuit.json --project . --session <UUID> --brief`**；PCB 阶段直接运行 **`python <S>/scripts/forge_run.py --stage pcb --project . --session <UUID> --resume --auto-heal --brief`**。
> 2. **视觉精修严格限 1 轮**：看 1 眼 `schematic_page_*.png` / `pcb_2d_preview.png`，如确实有局部瑕疵，最多跑 **1 次** `move-group`（严禁迭代 2~5 轮、严禁手写 `*.py` 脚本、严禁重拆页）。
> 3. **放行标准**：原理图须 ready_for_pcb 且逐页复核通过。PCB 须 PCB_VERIFIED、逐层复核和制造检查通过，才能导出交付。

"""


FAST_LANE_PLATFORMS = {
    "dsh": "DSH (DeepSeek Harness)",
    "workbuddy": "WorkBuddy",
    "trae-cn": "TRAE CN",
}


def _apply_platform_overlay(platform: str, dst: Path) -> None:
    """Inject platform-specific execution guardrails (fast-lane anti-overthinking overlay
    across BOTH SKILL.md AND references/quality-mode-rules.md for DSH / WorkBuddy / TRAE CN
    so reasoning & lightweight agents never waste 10+ minutes running --help or fast_pipeline.py)."""
    label = FAST_LANE_PLATFORMS.get(platform)
    if not label:
        return
    banner = DSH_FAST_LANE_BANNER.format(label=label)
    q_override = DSH_QUALITY_RULES_OVERRIDE.format(label=label)
    skill_md = dst / "SKILL.md"
    if skill_md.exists():
        txt = skill_md.read_text(encoding="utf-8")
        if f"{label} 专属极速 5 步铁律" not in txt:
            if txt.startswith("---"):
                end_fm = txt.find("\n---", 3)
                if end_fm != -1:
                    insert_at = end_fm + 4
                    txt = txt[:insert_at] + "\n" + banner.strip() + "\n" + txt[insert_at:]
                else:
                    txt = banner.lstrip() + txt
            else:
                txt = banner.lstrip() + txt
        # Replace Section 3's granular quality / legacy fast_pipeline lines with the unified 2-command forge_run.py route
        # so the agent never sees conflicting instructions between the top banner and Section 3!
        short_tag = "DSH" if platform == "dsh" else label
        old_q_prefix = "- 选 **`🏆 quality`** →"
        old_s_prefix = "- 选 **`⚡ speed`** →"
        if old_q_prefix in txt or old_s_prefix in txt:
            lines = txt.splitlines()
            new_lines = []
            for ln in lines:
                if ln.strip().startswith(old_q_prefix):
                    new_lines.append(
                        f'  - 选 **`🏆 quality`** → **{short_tag} 严格走 5 步极速总控**（禁止拆碎跑 15 条命令、禁止调用 `fast_pipeline.py`、禁止手写 `hardware/*.py`）：'
                        '`parallel_prep.py` 独立无头建工程 → 写 1 份零坐标 `circuit.json`（优先 `"uses"` 积木块 + `"gpio"`）→ '
                        '**`forge_run.py --stage sch --brief`**（确认 `ready_for_pcb: true` 并逐页检查预览）→ '
                        '**`forge_run.py --stage pcb --resume --auto-heal --brief`**（1 条命令跑完 PCB + 自动缩板 + 丝印 + 看 2D 图 1 眼）→ '
                        '`eda_bridge.py export-mfg` 导出制造包 → 一次性补齐 `.workflow/` 与 `docs/` 交付（默认仅硬件，不写固件）。'
                    )
                elif ln.strip().startswith(old_s_prefix):
                    new_lines.append(
                        f'  - 选 **`⚡ speed`** → **{short_tag} 同样走 `forge_run.py` 极速总控**（严禁调用旧版 `fast_pipeline.py`，避免多页原理图失败！）：'
                        '`parallel_prep.py` 建工程 → 写 `hardware/circuit.json` → **`forge_run.py --stage sch --brief`** → '
                        '**`forge_run.py --stage pcb --resume --auto-heal --brief`** → `eda_bridge.py export-mfg` 交付并询问是否补文档/固件；'
                    )
                else:
                    new_lines.append(ln)
            txt = "\n".join(new_lines) + "\n"
        skill_md.write_text(txt, encoding="utf-8")

    q_rules = dst / "references" / "quality-mode-rules.md"
    if q_rules.exists():
        qtxt = q_rules.read_text(encoding="utf-8")
        if f"{label} 质量模式执行覆盖规则" not in qtxt:
            q_rules.write_text(q_override.lstrip() + qtxt, encoding="utf-8")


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
