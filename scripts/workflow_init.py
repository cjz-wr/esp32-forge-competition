#!/usr/bin/env python3
"""Bootstrap a user ESP32 hardware project workspace following Base Engineering Protocol v2.2."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict


def bootstrap_hardware_project(
    target_dir: Path,
    project_name: str,
    wish: str,
    mode: str = "gated",
    assembly_mode: str = "auto",
    execution_mode: str = "single",
    init_git: bool = True,
) -> Dict[str, object]:
    if mode not in {"auto", "gated", "expert"}:
        raise ValueError(f"Unsupported mode: {mode}")
    if assembly_mode not in {"module_only", "discrete_hand", "discrete_smt", "hybrid", "auto"}:
        raise ValueError(f"Unsupported assembly_mode: {assembly_mode}")
    if execution_mode not in {"single", "multi_agent"}:
        raise ValueError(f"Unsupported execution_mode: {execution_mode}")

    target_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    subdirs = [
        ".workflow/readme",
        ".workflow/plan",
        "spec",
        "datasheets/modules",
        "hardware/assets",
        "hardware/reports",
        "hardware/manufacturing",
        "firmware/include",
        "firmware/bringup_test",
        "firmware/app",
        "docs",
    ]
    for sd in subdirs:
        (target_dir / sd).mkdir(parents=True, exist_ok=True)

    files = {
        ".workflow/readme.md": (
            f"# {project_name} 需求入口\n\n"
            f"> 原始许愿需求：`{wish}`\n\n"
            "全部需求章节见 [`readme/index.md`](readme/index.md)。\n"
        ),
        ".workflow/readme/index.md": (
            "# readme 章节索引\n\n"
            "| 章节 | 文件 | 职责 |\n| :--- | :--- | :--- |\n"
            "| 原始许愿与约束 | [`wish-and-constraints.md`](wish-and-constraints.md) | 用户需求、供电与组装形态约束 |\n"
        ),
        ".workflow/readme/wish-and-constraints.md": (
            f"# 原始许愿与约束\n\n"
            f"- **项目名称**：{project_name}\n"
            f"- **原始想法**：{wish}\n"
            f"- **托管模式**：`{mode}`\n"
            f"- **执行模式**：`{execution_mode}`（`single` 单智能体顺序 / `multi_agent` 多子智能体协同并行 + EDA 单写锁）\n"
            f"- **板卡组装形态**：`{assembly_mode}`\n"
            f"- **主控限定**：ESP32 系列（优先官方认证模组）\n"
        ),
        ".workflow/plan.md": (
            f"# {project_name} Plan\n\n"
            f"## 总体目标\n\n{wish}\n\n"
            "## 当前状态\n\nAgent State: PLAN_READY\n\n"
            "> 全部章节见 [`plan/index.md`](plan/index.md)。\n"
        ),
        ".workflow/plan/index.md": (
            "# plan 章节索引\n\n"
            "| 章节 | 文件 | 职责 |\n| :--- | :--- | :--- |\n"
            "| 任务列表 | [`task-list.md`](task-list.md) | 硬件与固件任务清单 |\n"
            "| Agent State | [`agent-state.md`](agent-state.md) | 状态机转换记录 |\n"
            "| Before Snapshot | [`before-snapshot.md`](before-snapshot.md) | 修改前快照 |\n"
            "| 模糊点与待确认项 | [`open-questions.md`](open-questions.md) | 缺资料商品链接与待确认项 |\n"
            "| Vector Backend Status | [`vector-backend-status.md`](vector-backend-status.md) | 知识库状态 |\n"
            "| Acceptance Criteria | [`acceptance-criteria.md`](acceptance-criteria.md) | 验收标准 |\n"
            "| 硬件会话快照 | [`hardware-session.md`](hardware-session.md) | 托管模式、组装形态与 ERC/DRC 快照 |\n"
        ),
        ".workflow/plan/task-list.md": (
            "# 任务列表\n\n"
            "- [x] Step 0-1: 许愿需求与物理/组装约束初始化\n"
            "- [ ] Step 2: ESP32 选型与四平台零幻觉资料核验\n"
            "- [ ] Step 3: 锁定 SSOT（architecture/pinmap/bom）并通过 ESP32 规则硬校验\n"
            "- [ ] Step 4: 生成 `.eprj3` 原理图并通过 ERC=0 与异构审查\n"
            "- [ ] Step 5-6: 完成 PCB 工艺确认、布局布线、DRC=0 与制造包导出\n"
            "- [ ] Step 7: 由 pinmap.json 生成自检与业务固件并编译验证\n"
            "- [ ] Step 8: 输出面向小白的最终决策与打样报告\n"
        ),
        ".workflow/plan/agent-state.md": (
            "# Agent State\n\nCurrent: PLAN_READY\n\n"
            "| 时间 | 状态转换 | 说明 |\n| :--- | :--- | :--- |\n"
            f"| {now} | `INIT → ANALYZE → PLAN_READY` | 初始化 ESP32 硬件项目工作流与档案 |\n"
        ),
        ".workflow/plan/before-snapshot.md": (
            "# Before Snapshot\n\ncommit hash:   initial\nbranch:        main\n"
            "modified files: .workflow/*\nrisk level:    L0\n"
        ),
        ".workflow/plan/open-questions.md": "# 模糊点与待确认项\n\n- 暂无阻塞项。\n",
        ".workflow/plan/vector-backend-status.md": (
            "# Vector Backend Status\n\nBackend: pending\nStatus:  pending\n"
            "Environment: auto-detect\nIndex: pending\nInitialization: pending\nCommit: initial\n"
        ),
        ".workflow/plan/acceptance-criteria.md": (
            "# Acceptance Criteria\n\n"
            "- [ ] ESP32 硬件规则与模块防呆校验 0 Error\n"
            "- [ ] 嘉立创 EDA `.eprj3` 无损打开且 ERC = 0、DRC = 0、飞线 = 0\n"
            "- [ ] 所有模块/器件资料真实可溯源（零幻觉）\n"
            "- [ ] 固件 `board_pins.h` 与 `spec/pinmap.json` 100% 一致且编译通过\n"
        ),
        ".workflow/plan/hardware-session.md": (
            "# Hardware Session\n\n"
            f"- mode: `{mode}`\n"
            f"- assembly_mode: `{assembly_mode}`\n"
            "- active_variants: `default`\n"
            "- erc_errors: `pending`\n"
            "- drc_errors: `pending`\n"
            "- firmware_build: `pending`\n"
        ),
        ".workflow/AGENTS.md": (
            f"# {project_name} AI 开发规范\n\n"
            "- 仅允许 ESP32 系列主控，严禁 220V 市电直连电路。\n"
            "- 严禁凭空捏造引脚、线序、封装尺寸或价格；缺资料必须附商品链接转 `WAIT_USER`。\n"
            "- 任何硬件或固件修改 MUST 先更新 `spec/` 单一事实源再同步下游。\n"
            "- 工作流文档仅存 `.workflow/`，用户报告仅存 `docs/`。\n"
        ),
        ".workflow/tree.md": (
            "# 目录结构说明\n\n```text\n.\n"
            "├── spec/          # 单一事实源（architecture/pinmap/bom/board_config）\n"
            "├── datasheets/    # 官方 Datasheet 与用户补充模块资料摘要\n"
            "├── hardware/      # 嘉立创 .eprj3 工程、检查报告与制造包\n"
            "├── firmware/      # 自动生成的 board_pins.h、自检与业务固件\n"
            "└── docs/          # 最终决策对比报告、打样指南与烧录手册\n```\n"
        ),
        ".workflow/decision.md": (
            "# Decision Log\n\n"
            "## Decision\n"
            f"Date: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}\n\n"
            f"Context: 初始化硬件项目 `{project_name}`。\n\n"
            f"Decision: 启用托管模式 `{mode}` 与组装形态 `{assembly_mode}`。\n\n"
            "Reason: 遵循用户初始设置，兼顾开发效率与防呆安全性。\n\n"
            "Alternatives: 其他托管/组装模式。\n\n"
            "Rejected: 暂未选择，后续可在确认闸门动态调整。\n"
        ),
        ".gitignore": "__pycache__/\n.venv/\nbuild/\n.pio/\n*.log\n.env\n",
    }

    created = []
    for rel, content in files.items():
        p = target_dir / rel
        if not p.exists():
            p.write_text(content, encoding="utf-8")
            created.append(rel)

    git_initialized = False
    if init_git and not (target_dir / ".git").exists():
        subprocess.check_call(["git", "init", "-b", "main"], cwd=str(target_dir), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        git_initialized = True

    return {
        "project_dir": str(target_dir.resolve()),
        "project_name": project_name,
        "mode": mode,
        "assembly_mode": assembly_mode,
        "execution_mode": execution_mode,
        "created_files": created,
        "git_initialized": git_initialized,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap a new ESP32 hardware project workspace")
    parser.add_argument("--dir", required=True, help="Target project directory")
    parser.add_argument("--name", required=True, help="Hardware project name")
    parser.add_argument("--wish", required=True, help="User one-sentence wish")
    parser.add_argument("--mode", default="gated", choices=["auto", "gated", "expert"])
    parser.add_argument(
        "--assembly-mode",
        default="auto",
        choices=["module_only", "discrete_hand", "discrete_smt", "hybrid", "auto"],
    )
    parser.add_argument("--execution-mode", default="single", choices=["single", "multi_agent"])
    parser.add_argument("--no-git", action="store_true", help="Skip git init")
    args = parser.parse_args()

    res = bootstrap_hardware_project(
        target_dir=Path(args.dir),
        project_name=args.name,
        wish=args.wish,
        mode=args.mode,
        assembly_mode=args.assembly_mode,
        execution_mode=args.execution_mode,
        init_git=not args.no_git,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
