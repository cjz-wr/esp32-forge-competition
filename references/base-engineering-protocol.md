# Base Engineering Protocol（v2.2 内嵌完整版 · 适配 ESP32-Forge）

> 本协议完整融合自 `project-bootstrap-workflow`（v2.2.0）共享基础工程协议，使 `esp32-forge` 在任意未安装其它工作流插件的 AI Agent 平台（Antigravity / Copilot / Codex / Claude Code / Cursor / 嘉立创 Agent）中均可 **100% 独立自包含运行**。

---

## 1. 规范关键词与角色纪律
- **MUST**：必须执行，违反即视为失败。
- **MUST NOT**：严格禁止。
- **SHOULD**：默认执行，例外须写入 `.workflow/decision.md`。
- **MAY**：按需可选执行。

---

## 2. 文档体系（`.workflow/` vs `docs/` 严格分离）

- **`.workflow/`**：仅存开发过程工作流文档（需求、计划、AI 规范、目录树、决策日志）。
- **`docs/`**：仅存面向最终用户的 5 件套产品交付文档（`final-report.md` 决策验收报告、`procurement-list.md` 分平台采购清单、`jlcpcb-order-guide.md` 嘉立创打样指南、`bringup-flashing-guide.md` 首测烧录手册、`user-manual.md` 产品使用说明书）。
- **严禁互混，严禁使用 `prompt.md`**；用户提供的原始需求文件（如根目录 `readme.md`）**MUST NOT 移动或删除**。

### 2.1 `.workflow/` 标准拆章结构（`index + kebab-case`）
```text
.workflow/
├── readme.md                    # 需求入口（简短总览 + 指向 readme/index.md）
├── readme/
│   ├── index.md                 # 章节索引（Agent 统一读取入口）
│   └── wish-and-constraints.md  # 原始许愿、供电与组装约束
├── plan.md                      # 计划入口（总体目标 + 当前 Agent State 标记）
├── plan/
│   ├── index.md                 # 章节索引
│   ├── task-list.md             # 任务清单（- [ ] / - [x]）
│   ├── agent-state.md           # 状态机转换记录
│   ├── before-snapshot.md       # 修改前快照（失败回溯）
│   ├── open-questions.md        # 模糊点 / 缺资料商品链接待确认项
│   ├── vector-backend-status.md # 知识库后端状态与 Commit 记录
│   ├── acceptance-criteria.md   # 可量化验收标准（Finalize 逐项勾验）
│   └── hardware-session.md      # 实机 EDA 工程 UUID 与会话记录
├── AGENTS.md                    # 本项目 AI 行为规范与验证命令
├── tree.md                      # 项目目录结构说明（不记 .git/.workflow/.venv/缓存）
└── decision.md                  # 关键工程决策日志（Decision Log）
```

> **渐进读取约定**：读 `readme` / `plan` 时 MUST 先读入口文件 + `index.md`，再按需读单章，MUST NOT 一次倾倒全部章节。

---

## 3. 行为约束与 Git Workflow

### 3.1 MUST NOT 禁止项
- 臆造需求或修改用户原始语义；修改任务范围外文件；删除用户源材料；读取/修改 `.env` 或提交密钥/Token；引入无必要第三方依赖；一次性倾倒提交全部改动。
- **破坏性 Git 操作**：严禁 `git reset --hard`、`git push --force`、非必要 `git rebase`。

### 3.2 分支与 Conventional Commits
- Phase 1–2 初始化可在 `main` 提交；Phase 3 起及所有改版 MUST 在 `feature/<简称>`（硬件改版为 `feature/rev-<简称>`）分支开发。
- 提交格式：`<type>(<scope>): <简短描述>`，支持 `feat` / `fix` / `docs` / `refactor` / `test` / `chore`。
- 任何修改前 MUST 执行 `git status` 与 `git diff` 检查工作区。

---

## 4. 9 态 Agent 状态机与中断恢复

```text
INIT → ANALYZE → PLAN_READY → PREPARE → IMPLEMENTING → VERIFYING → REVIEW → COMMITTING → DONE
```
- **异常状态**：
  - `WAIT_USER`：遇到需求模糊、强电红线、成品模块缺准确资料或 Git 冲突时进入，记录到 `.workflow/plan/open-questions.md` 并向用户明确提问，**严禁自行假设继续**。
  - `FAILED`：硬校验或实机 ERC/DRC 经自愈循环仍无法通过时进入，输出失败报告，**异常态下严禁 `git commit`**。
- **中断恢复协议**：每次状态切换 MUST 更新 `.workflow/plan.md` 与 `plan/agent-state.md`；新会话接手或中途中断后，先读 `.workflow/plan.md` + `plan/index.md` + `plan/task-list.md` 即可无损续跑。

---

## 5. 风险控制（L0–L4）、Before Snapshot 与 Decision Log

| 等级 | 变更范围 | 强制处理要求 |
| :---: | :--- | :--- |
| `L0` | 文档、注释、格式 | 常规流程 |
| `L1` | 单文件代码/参数微调 | 常规流程 |
| `L2` | 模块级修改（增减外设、调丝印/走线） | **MUST 执行影响分析** |
| `L3` | 跨模块逻辑/硬件联动修改（改引脚/电源/总线/BOM+固件） | **MUST 运行 `scripts/hw_impact_graph.py` 确认 Blast Radius** |
| `L4` | 架构/板框/核心主控/锁定接口破坏性变更 | **MUST 用户确认 + 回滚方案 + 迁移计划** |

- **Before Snapshot（每次逻辑单元修改前写入 `.workflow/plan/before-snapshot.md`）**：
  ```text
  commit hash:    <当前 HEAD 短哈希>
  branch:         <当前分支>
  modified files: <预判修改文件列表>
  risk level:     <L0 - L4>
  ```
- **Decision Log（技术选型/新增依赖/自动拍板/架构调整时追加 `.workflow/decision.md`）**：含 `Date / Context / Decision / Reason / Alternatives / Rejected` 六要素。

---

## 6. 知识系统与 Vector Backend 生命周期

- **查询优先级**：`P1 本地源码 + 依赖图谱` → `P2 知识索引（folder_summary / file_summary）` → `P3 当前上下文` → `P4 外部检索`。
- **Backend 三级降级选择**：`1. 可用 MCP Vector Backend` → `2. 项目本地 Python Vector Backend（scripts/knowledge_index.py，SQLite 零重依赖）` → `3. Markdown fallback`。
- **强制生命周期**：
  1. Phase 2 脚手架初始化后执行首次全量索引：`python <skill_dir>/scripts/knowledge_index.py full-index`；
  2. 每完成一个逻辑单元后执行增量同步：`python <skill_dir>/scripts/knowledge_index.py incremental-sync`；
  3. 检索前/同步前执行健康检查：`python <skill_dir>/scripts/knowledge_index.py health`；
  4. 状态写入 `.workflow/plan/vector-backend-status.md`（严禁记录任何 Secret/Token）。

---

## 7. Progressive Discovery（L1 → L2 → L3）与 Token 效率
- 代码与工程定位遵循 **`L1（.workflow/tree.md）→ L2（file_summary / knowledge_index.py query）→ L3（源码片段）`**；若用户已明确指定路径/符号允许直达 L3。
- 按需读取、增量局部编辑、命令只保留关键摘要，严禁全量倾倒 `lceda-pro doc api` 或整仓文件。

---

## 8. Validation 流水线与提交前自检
- **软硬件统一验证顺序**：`语法/Schema → 硬件硬校验（R001~R017 / SCH-L01~L08 / PCB-Q01~Q09 / S001~S005）→ 实机原生 ERC=0 / DRC=0 / 网表一致 → 多模态视觉测试自检 → 单元测试 / 固件编译`。
- **每次 `git commit` 前自检**：构建/校验全绿、`.workflow/tree.md` 与 `plan/` 已同步、无死代码与调试残留、无敏感信息、不误提无关文件。

---

## 9. 标准交付报告（Delivery Report）
完成任务置 `DONE` 前，MUST 确认 `docs/` 5 件套交付文档（`final-report.md`、`procurement-list.md`、`jlcpcb-order-guide.md`、`bringup-flashing-guide.md`、`user-manual.md`）齐备且与最新 `spec/`、`hardware/`、`firmware/` 一致，随后向用户输出包含以下要点的简洁交付总结：
1. 完成的核心目标与变更摘要（附可点击 `file:///` 路径链接）；
2. 三轨验证与测试实测结果（硬校验 / 原生 ERC-DRC / 视觉测试 / 单测或编译）；
3. Git 分支与提交记录（及未推送说明，如有）；
4. 下一步操作指引或仍需用户确认的开放问题。

---

## 10. Multi-Agent 可选协同与 EDA 单写锁（对应 Base Protocol §7.1）
- Multi-Agent 为开场可选能力（`execution_mode: single | multi_agent`，默认 `single`），简单板卡保持单 Agent 顺序执行；无子智能体能力的平台自动退化为 `single`，不得阻塞。
- 启用 `multi_agent` 时 MUST 遵守 3 条防撞锁：
  1. **SSOT 先锁后发车**：仅在 `spec/` 通过 `validate_esp32_rules.py`（0 Error）后并行派发固件、多模块原理图脚本、审图与文档子智能体；
  2. **EDA Single-Writer Lock**：任何时刻仅 Coordinator 独占 `eda_bridge.py invoke` 写锁；多个子智能体可并行编写各自图页/模块脚本文件，但由 Coordinator 串行注入嘉立创 EDA 并统一跑全局 ERC/DRC；
  3. **文件边界隔离**：每个子智能体拥有互不重叠的写入目录（如 `firmware/` vs `hardware/scripts/sheet_p1.js` vs `docs/`），禁止两智能体并发修改同一文件。
