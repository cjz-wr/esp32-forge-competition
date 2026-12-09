# Feature Change Workflow（v2.2 差异层 + 硬件 ECO 改版 Override）

> 本文件完整融合自 `feature-change-workflow`（v2.2.0）差异层，并针对 ESP32 硬件工程（`.eprj3` + `spec/` + `firmware/`）扩展了软硬件联动 ECO 改版规则。基础纪律直接继承 [`base-engineering-protocol.md`](base-engineering-protocol.md)，此处只定义**已有工程增量改版**的差异行为。

---

## 1. 需求来源与修改边界
- **需求来源**：用户本次改版需求 + `.workflow/readme.md` + `.workflow/AGENTS.md` + 现有 `spec/`（`architecture.json`、`pinmap.json`、`bom.json`、`board_config.json`）与实机 `.eprj3` 现状。
- **修改边界（MUST NOT）**：
  - 不修改与本次改版无关的电路模块、锁定引脚（`locked_pins`）、锁定板框（`locked_outline`）与锁定接口位置（`locked_connectors`），除非用户明确要求升级为 `L4` 变更；
  - 不自动提交或覆盖用户的未提交改动；遇到 Git 冲突 MUST 立即停止并转 `WAIT_USER`。

---

## 2. 已有工作区保护（修改前强制执行）
1. 执行 `git status` 与 `git diff`，明确区分三类内容：**用户已有未提交修改 / 本次改版任务文件 / 是否存在冲突**；
2. 创建并切到隔离分支：`git checkout -b feature/rev-<改版简称>`（严禁直接在 `main` / `master` / `develop` 上改版）；
3. 写入 `.workflow/plan/before-snapshot.md`（记录当前 Commit Hash、分支、预判改动文件与 L0–L4 风险等级）；
4. 优先复用已有 Vector Backend（`python <skill_dir>/scripts/knowledge_index.py health`），严禁无故删除重建。

---

## 3. 硬件 ECO 影响分析（Blast Radius Override）
> 对应软件 `Code Graph impact`：L2（模块级）及以上硬件修改 **MUST** 运行 `scripts/hw_impact_graph.py`，L3 / L4 **MUST** 确认 Blast Radius 并在 L4 破坏锁定约束前征得用户同意！

```bash
python <skill_dir>/scripts/hw_impact_graph.py \
  --old-arch <old/architecture.json> --new-arch <new/architecture.json> \
  --old-pinmap <old/pinmap.json>     --new-pinmap <new/pinmap.json> \
  --old-bom <old/bom.json>           --new-bom <new/bom.json> \
  --old-board <old/board_config.json> --new-board <new/board_config.json>
```
必须输出并核对的 **ECO 变更单要素**：
- 增删改的功能模块与 BOM 料号变动；
- 电源电流预算增量与 LDO 余量是否仍满足 `R009`；
- 引脚分配变化、是否触碰 `locked_pins` 或引入 Strapping/ADC2/I2C 地址冲突；
- 板框/插件模块实体体型与间距变化是否破坏 `locked_outline` / `locked_connectors` 或 `R017`/`PCB-Q09`/`PCB-Q10`；
- 固件 `board_pins.h` 同步受影响的宏清单。

---

## 4. 已有工程增量改版 6 阶段流程

| Phase | 状态机 | 核心强制动作 |
| :--- | :--- | :--- |
| **1. Analyze** | `INIT → ANALYZE → PLAN_READY` | 读 `.workflow/readme.md`、`AGENTS.md` 与现有 `spec/`；运行 `hw_impact_graph.py` 算 Blast Radius 与风险等级（L0–L4）；更新 `.workflow/plan/task-list.md` 与 `.workflow/plan/acceptance-criteria.md` |
| **2. Prepare** | `PLAN_READY → PREPARE` | 执行 `git status`/`git diff` 工作区保护；切 `feature/rev-<简称>` 分支；写 `before-snapshot.md`；复用已有知识库（`knowledge_index.py health`） |
| **3. Implement** | `PREPARE → IMPLEMENTING` | 按逻辑单元推进：**更新 SSOT (`spec/`) → 跑 `validate_esp32_rules.py` → CLI 改原理图 & 跑 `SCH-L01~L10` + ERC=0 + 视觉检查 → `pcb_Document.importChanges(undefined, true)` 同步 PCB & 重布/改丝印 + `PCB-Q01~Q10` + `S001~S005` + DRC=0 + 视觉检查 → 同步生成固件 `firmware_gen.py` → `knowledge_index.py incremental-sync` → 小步提交** |
| **4. Validate** | `IMPLEMENTING → VERIFYING` | 跑齐三轨验证（硬校验 + 实机原生 ERC/DRC + 视觉验收）+ 逐项核验 `acceptance-criteria.md` + 改版前后网表/引脚零漂移 |
| **5. Review** | `VERIFYING → REVIEW` | 执行 `git diff` 审查与敏感信息检查；**仅按影响范围同步更新** `docs/`、`.workflow/tree.md`、`decision.md`（不无脑重写无关文档） |
| **6. Finalize** | `REVIEW → COMMITTING → DONE` | 勾选 `task-list.md` 与 `acceptance-criteria.md`，确认变更已提交至 `feature/rev-*` 分支，输出含 **Acceptance Criteria 逐项通过结果** 与 **改版前后对比** 的交付报告，状态置 `DONE` |
