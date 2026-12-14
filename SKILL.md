---
name: esp32-forge
description: >
  End-to-end ESP32 hardware development and incremental revision Agent Skill built on
  JLCEDA Pro / EasyEDA Pro CLI (lceda-pro / easyeda-pro) and .eprj3 projects
  (嘉立创EDA专业版 / ESP32许愿画板 / 原理图与PCB自动布线 / 10x10cm免费打样 / 增量改版ECO / ESP-IDF固件联动).
  Supports 3 progressive delivery tiers (Quality-First 45-rule default, Speed balanced,
  and Turbo 3-6 min ultra-fast direct 2D PCB with one-click in-place upgrade), safe
  Feature Change ECO mode, LCSC official system library sourcing, deterministic 45-deg
  A* router (zero black-box autorouter), auto-silkscreen, and ESP-IDF firmware sync.
version: "1.8.1"
license: MIT
metadata:
  competition: "#嘉立创EDA AI生态热身赛"
  track: "AI Agent 赛道"
  tags:
    - esp32
    - jlc-eda
    - easyeda-cli
    - eprj3
    - pcb
    - hardware-agent
    - embedded-firmware
---

# ESP32-Forge

## 选择路径
已有 .eprj3 或 .workflow/ 的改版任务优先走 ECO，保留原工程。
  - 读取 [`references/feature-change-layer.md`](references/feature-change-layer.md) 与 [`references/quality-mode-rules.md`](references/quality-mode-rules.md)，严格按 6 阶段 ECO 推进：`hw_impact_graph.py` 评估 L0–L4 Blast Radius → Git 保护与 `feature/rev-*` 分支 + Before Snapshot → 分单元改图 / `importChanges(undefined, true)` 同步 PCB / 同步固件 → 三轨全验 → 增量更新文档与 Conventional Commit。

新建项目若未指定档位，先展示下表并等待选择，期间不建文件、不运行 Python 或 EDA。一起确认托管方式（默认 gated，可选 auto / expert）、层数（默认两层）及固件（默认否，仅明确要求才生成或编译）。
| 档位 | 目标耗时 | 适用场景与交付物 | 规则加载策略 |
| :--- | :---: | :--- | :--- |
| **🏆 `quality`（质量优先 · 默认强烈推荐）** | 12~20 分钟 | 正式打板 / SMT 贴片（支持 2/4/6 层）：45 条全量规则 + 三阶段摆件视觉精修 + `Gerber/BOM/CPL` 制造包 + `docs/` 5 件套小白文档（**固件代码仅在用户确认需要时才生成**） | **MUST 读取 [`references/quality-mode-rules.md`](references/quality-mode-rules.md)** |
| **⚡ `speed`（均衡提速）** | 8~12 分钟 | 快速出整洁样板：保留 `R001~R017` + `ERC=0 / DRC=0` + 1 轮 2D 视觉复核 + Gerber；跳过 `.workflow/` 15 份文档、固件编译与 5 件套长文 | `fast_pipeline.py --mode speed` 加制造导出 |
| **🚀 `turbo`（极速直出 · 超短链路）** | **3~6 分钟** | 秒验创意 / DeepSeek 等模型快速出 2D 实物板：只守第 1 节 3 条底线，**硬限 ≤ 4 轮工具调用直出 2D PCB** | **严禁读取 `quality-mode-rules.md`**；按下文 3 步直出 |

## 所有档位的底线
- 禁止市电直连和非隔离高压设计。只用立创官方 lcsc 元件，先查本地缓存和积木，陌生件用 inspect-parts 核实引脚及封装，按需核对手册，禁止猜料号。
- 只用专业版 CLI，独立工程单写，禁止 GUI、试探脚本及黑盒布线。用 pcb_router.py 和 pcb_builder.py apply-route。直接在项目根目录下建 hardware/，标注跟随用户语言。
- 备料优先 parallel_prep.py。摆件、隔离、多页、丝印和局部返工按[操作细则](references/forge-operations.md)执行。接口朝板外、去耦靠近电源脚、隔离区禁止跨接。超过 48 件先分页。微调后用 layout --skip-import，禁止重新 auto 覆盖，碰撞清零再布线。
- 交付前实机核实 ERC、DRC、飞线均为零，保存 hardware/reports 下的 live_sch_audit.json、schematic_preview.png、live_pcb_audit.json、pcb_2d_preview.png。检查原理图、PCB 总图和四张局部图。未经验证不得宣称通过。

## 执行
- 原理图 ERC 通过但视觉失败时遵循 next_action，使用 `forge.py run --project . --stage sch-fix --page <失败页码> --brief` 修复单页。不要反复改分页或单独调用 reposition（会清线）。若提示检查点不匹配或重试用尽，停止并检查报告。
- 原理图阶段核对 `page_previews` 全部页面。若返回 `SCH_VISUAL_FAILED`，先查 `hardware/reports/schematic_visual_audit.json` 中的失败页和越框对象。仅在 `ready_for_pcb: true` 且逐页目检通过后进入 PCB。
- **推荐统一唯一入口（弱模型/推理模型必选！）**：用 `scripts/forge.py`（自带 `.forge/state.json` 持久状态机 + 强制 ERC/DRC 门控 + `--brief` 极简返回）：`forge.py new --project . --name <板名>` → 写 15 行 `hardware/intent.json` 跑 `forge.py compose --project . --intent hardware/intent.json` → `forge.py run --project . --stage sch --brief` → `forge.py run --project . --stage pcb --brief` → `forge.py export --project .`（上下文丢失时一条 `forge.py status --project .` 立刻拿唯一 `next_cmd`；手调摆件后只跑 `forge.py reroute` 保留坐标重布，仅改丝印跑 3 秒 `forge.py silk`）。
- 可用 `netlist_to_board.py compose` / `subcircuits.py list`（14 积木块）。用户未指定层数时省略 layers，S3-WROOM 常规外设优先四层，禁止仅因器件多就指定六层。原理图默认每页权重 40，逐页复核。
- `forge_run.py --stage pcb --resume --auto-heal --brief` 自动尝试局部补线，查看 `vision_index` 的逐层 SVG 和失败区域，或运行 `pcb_vision.py --project . --net LCD_DC`。平面定义不能代替 Gerber 实际铺铜。仅在 PCB_VERIFIED、原理图和制造检查通过后交付。
- PCB 丝印功能标注验收看 `silkscreen.annotations_created`、`annotation_texts` 和四象限图，核对板名、接口、引脚及极性，确认无遗漏、遮挡或重叠。
  - 选 **`⚡ speed`** → 落盘 `spec/*.json` + `sch/pcb_blueprint.json` → 跑 `fast_pipeline.py --mode speed` → 看 2D 图交付并询问升级；
  - 选 **`🏆 quality`** → 读取 [`references/quality-mode-rules.md`](references/quality-mode-rules.md) 与 [`references/base-engineering-protocol.md`](references/base-engineering-protocol.md)，**先并行备料画图、收尾再补 `.workflow/` 文档**（杜绝开场花 2 分钟建空模板！）：**Phase 1 并行备料**（`create-project --new-session` ∥ `subcircuits.py` 积木块 ∥ `inspect-parts` 符号自省，单代理用 `parallel_prep.py`）→ `circuit.json`（支持 `"uses"` 展开积木块 + 语义角色）→ `netlist_to_board.py compile`（>48 件自动 `sch_placer.py split-pages` 多页）→ 原理图先摆件看 `sch_tile_*.png` + `move-group` → `wire --no-zones` + `adjust-wire` → `draw-zones`（官方 `getPrimitivesBBox`）+ `ERC=0` + **第一档专属视觉零越框精修**（若 `schematic_page_*.png` 或 `zone_overflows` 见元件/电源旗越框或压标题，最多 1 轮 `move-group --zone/--refs` + `draw-zones` 3 秒收紧）→ `pcb_builder.py layout`（4 层加 `--layers 4`）→ **`pcb_placer.py auto --shrink-wrap`**（引脚级吸附 + 自动紧缩裁板）+ `layout --skip-import` + 看 4 象限摆件图 → `pcb_router.py` → `pcb_builder.py apply-route`（自动内置 2D 位图丝印重排）+ `DRC=0` + 看布线终审 4 象限图 → `eda_bridge.py export-mfg` 导出 `Gerber/BOM/CPL/.epro2` → **收尾一次性补齐 `workflow_init.py` + `docs/` 文档**（仅在用户明确要固件时才跑 `firmware_gen.py`）。
- Speed 先确认 spec/architecture.json 和 spec/pinmap.json 存在，检查前置门禁实际执行，另用 eda_bridge.py export-mfg 补齐 Gerber。
- Turbo 仅用于 ≤50 件的常规两层板，不读质量手册，按下列三步执行，正常路径最多四轮调用。只处理影响交付的错误，避免反复审美调整。
1. **0.05 秒先查内置 70+ 立创常用基础件字典（严禁对常用阻容/LED/开关/555/TP4056/ESP32 反复盲搜 `parts1..9`！）**：
   ```bash
   python <skill_dir>/scripts/eda_bridge.py session-list
   python <skill_dir>/scripts/netlist_to_board.py catalog
   ```
   - 仅当存在字典之外的特殊/冷门芯片时，补跑 **1 次** `eda_bridge.py search-parts --session <UUID> --queries ...` 查齐。
2. **只写 1 份 ~40 行的零坐标极简 `hardware/circuit.json`**（只写 `project_name`、`width_mm`、`height_mm`、`groups`、`parts[{ref, part|lcsc, group, edge?, near?}]`、`nets{网名: [[ref, pin], ...]}`、`nc_pins` —— **AI 零 `(x, y)` 坐标心算，不建 `.workflow/`、不建 `spec/*.json`、不写任何 `tmp_*.js`！**）。
3. **1 条命令直出建工程 + 原理图 + PCB + 2D 实物渲染图**：
   ```bash
   python <skill_dir>/scripts/netlist_to_board.py build --circuit hardware/circuit.json --project <dir> --session <UUID> --mode turbo
   ```

整板 ID 可直接选用 555-breath（呼吸灯）、s3-gateway（工业网关）、p4-media（多媒体终端）。不确定时用 `netlist_to_board.py templates --filter <关键词>` 检索。命中后用 `from-template --template <ID> --project <新目录> --name <新名>` 离线编译并核对实际需求。模板仅为示例，仍须实机验证。复用自有整板可用 netlist_to_board.py from-template --circuit <源文件> --project <新目录> --name <新名> 离线编译。需要重复布线时首次及后续均加 --resume，只复用匹配的原理图适配和路由，不跳过实机步骤。耗时见 elapsed_s。
### 2.2 🔁 极速 / 提速交付后强制「原地无损升级」询问铁律
凡 **`🚀 turbo`** 或 **`⚡ speed`** 交付 2D 实物渲染图与 `ERC=0 / DRC=0` 后，AI **MUST 展示 1 句话差距清单并主动询问**：
> 「当前工程已跑通原生 `ERC=0 / DRC=0` 并产出 2D 实物渲染图！是否现在直接在当前工程上 **原地无损升级** 为 **`🏆 质量优先完整打板版`**（不推倒重画，只补 45 条全量门禁、视觉精修、官方 ESP-IDF 编译与 5 件套文档）？」

用户同意后直接读取 `references/quality-mode-rules.md` 并运行 **`python <skill_dir>/scripts/fast_pipeline.py --project <dir> --mode quality-upgrade`** 补齐剩余项。
