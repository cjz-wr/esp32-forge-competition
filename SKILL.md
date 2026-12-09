---
name: esp32-forge
description: >
  End-to-end ESP32 hardware development and incremental revision Agent Skill built on
  JLCEDA Pro / EasyEDA Pro CLI (lceda-pro / easyeda-pro) and .eprj3 projects
  (嘉立创EDA专业版 / ESP32许愿画板 / 原理图与PCB自动布线 / 10x10cm免费打样 / 增量改版ECO / ESP-IDF固件联动).
  Supports one-sentence wish-to-product hardware creation (Bootstrap mode) and safe
  engineering change revisions (Feature Change ECO mode) with 45 deterministic hardware
  rules (R001-R017, SCH-L01-L10, PCB-Q01-Q13, S001-S005), LCSC-primary onboard parts &
  Taobao/JD/PDD zero-hallucination module sourcing, ERC/DRC + visual inspection loop,
  and pinmap-synced firmware generation (ESP-IDF official primary, Arduino/PlatformIO optional).
version: "1.4.0"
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

# ESP32-Forge Agent Skill

> 基于嘉立创 EDA 专业版内置 CLI（`lceda-pro` / `easyeda-pro`）与 `.eprj3` 工程文件的 **ESP32 全链路自动化硬件开发与改版 Skill**，内置 `project-bootstrap-workflow`（绿地新建）与 `feature-change-workflow`（已有工程增量改版）双工作流内核。

---

## 1. 强制红线与工程纪律（MUST / MUST NOT）

### MUST（必须执行）
1. **限定 ESP32 主控家族 & 小白默认自动烧录**：所有主控推荐与选型 MUST 属于 ESP32 系列（优先官方认证模组，参考 `references/esp32_matrix.md`）。**面向小白或默认托管模式时，MUST 默认配备「免按键一键自动烧录」电路**：
   - 经典 `ESP32`（无原生 USB）：强制默认配置 `CH340C（基础库免晶振）+ 双 NPN 三极管（DTR/RTS）` 自动下载电路（接 `UART0` + `EN` + `GPIO0`）；
   - `ESP32-C3 / S3 / C6`（自带原生 USB-JTAG）：默认启用原生 USB-JTAG 自动下载 + EN RC 延时（10kΩ+100nF）+ 物理 `BOOT/RST` 救砖按键，并向纯小白提供“加配 `CH340C + DTR/RTS` 独立串口防假死一键烧录”推荐选项（注意核对真实 BOOT 脚：**C3/C6 为 `GPIO9`，S3/经典 ESP32 为 `GPIO0`**）。
2. **元件立创商城为主 · 成品模块淘/京/拼为主 · 主动联网自主选型（四平台零幻觉 + 防反复追问铁律）**：
   - **板上元器件（`discrete_smt` / `discrete_hand`，含 ESP32 模组、IC、阻容、三极管、按键、Type-C 及板上排母/排针连接器）MUST 100% 源自嘉立创官方系统库（立创商城 LCSC）**：
     - **官方元件库强制自查入口（零 JS）**：先查 `scripts/lcsc_lookup.py` 内置官方白名单，不在白名单内的任何器件 MUST 运行 **`python <skill_dir>/scripts/eda_bridge.py search-parts --session <UUID> --queries "10k 0603 basic" "1x3P 2.54mm 排母" ...`**（底层调用嘉立创官方专为 CLI/AI 打造的 `eda.lib_Device.batchSearchDevices({ uid: 'lcsc', queries })`，原生支持 `basic`/`基础` 过滤 SMT 基础库与单位归一化，自动剔除缺符号/缺封装器件）；
     - **严禁 3 类野路子选料**：① **严禁凭记忆编造 `Cxxxxxx` 编号**；② **严禁调 `eda.lib_Device.search()` 误抓社区伪编号（`C99xxxxxxx`）或用户贡献杂库**；③ **严禁自己拼线手画假器件符号**，也不得将普通板上散件绕去淘宝/拼多多/京东选型。
   - **外接成品模块（`module_header` / `module_solder`，如屏幕模块、传感器小板、光学件、现成开发板）以淘宝、京东、拼多多为主检索渠道**（立创商城作补充备选），在 PCB 上统一落为「立创商城标准排母/排针 + 实体模块投影占位框（`R017`/`PCB-Q09`）」。
   - **主动联网搜索优先 & 严禁反复追问常规选型（Web Search First & Anti-Nagging）**：当前大多数智能体具备联网检索能力；遇到**常规板上元器件**（0603/0805 阻容、LED、AMS1117、CH340C、SS8050、Type-C 16P、轻触开关）或**常见公开成品模块**（如 `ST7789 1.54"/1.3" IPS`、`MH-Sensor-Series 3P/4P 光敏/避障模块`、`AHT20/DHT11`、`SSD1306 OLED`、`WS2812B`、`SG90`），**MUST 优先主动调用联网搜索（Web Search / Web Fetch）+ `scripts/lcsc_lookup.py` + `eda.lib_Device.batchSearchDevices` + `references/module_footprints.json` 自主核实引脚线序、供电电压与封装尺寸后直接拍板选型**（并在 `.workflow/decision.md` 留存联网检索依据与来源链接），**严禁动辄暂停追问用户“电阻/LDO/光敏模块/屏幕该选哪款、线序是什么”！**
   - **零幻觉红线**：仅在**主动联网搜索 + 立创库 + 本地目录均确实查不到准确资料的冷门/定制模块**（或 220V 强电/L4 破坏性改版）时，才允许转入 `WAIT_USER` 并给出淘宝/京东/拼多多真实商品链接请用户补充资料，绝不凭空捏造。
3. **文档严格分离与完整交付包**：工作流文档（`readme/`、`plan/`、`AGENTS.md`、`tree.md`、`decision.md`）仅放 `.workflow/`；面向用户的 **5 件套交付文档**仅放 `docs/`（`final-report.md` 最终决策验收报告、`procurement-list.md` 分平台采购清单、`jlcpcb-order-guide.md` 嘉立创打样/SMT 抄作业指南、`bringup-flashing-guide.md` 首测烧录手册、`user-manual.md` 产品使用说明书）。读取 `readme`/`plan` 时先读入口与 `index.md`，再按需读单章。
4. **单一事实源（SSOT）**：所有原理图网表、PCB 约束、固件 `board_pins.h` 与交付报告 MUST 同源于 `spec/architecture.json`、`spec/pinmap.json`、`spec/bom.json`、`spec/board_config.json`。
5. **三轨闭环验证（硬校验 + 原生 ERC/DRC + 多模态视觉测试，遵循 `references/eda_design_standards.md` 乐鑫+嘉立创权威规范）**：
   - **硬校验轨**：调用 EDA 前 MUST 先运行 `scripts/validate_esp32_rules.py`（`R001~R017`，含插件模块物理长宽/板框容纳校验）；原理图完成后 MUST 运行 `scripts/schematic_layout_checker.py --strict-zoning`（`SCH-L01~L10` 达 0 Error / 0 Warning，含器件间距 ≥10/20 格、禁无红框画布、细实线分框禁虚线与互叠、禁文本冒充 GND/电源符号与碎片化孤立散件）；导出制造包前 MUST 运行 `scripts/pcb_layout_checker.py`（`PCB-Q01~Q13` 达 0 Error，含插件模块 3D 物理体型投影 `PCB-Q09`、元件/定位孔/板边 DFM 间距 `PCB-Q10`，以及多层/BGA/高速板专属 SI/PI 硬门禁：**`PCB-Q11` 严禁信号线割裂内层 GND 参考地平面与孤立死铜、`PCB-Q12` 高速 BGA 去耦电容密度/距离与大电流电源平面检查、`PCB-Q13` 晶振回路长度/过孔/下方禁布 + 高速差分对偏斜 + 50Ω RF 馈线宽度**）与 `scripts/silkscreen_checker.py`（`S001~S005` 达 0 Error / 0 Warning，严禁位号重叠与压焊盘）；
   - **EDA 原生引擎轨**：写入 `.eprj3` 后 MUST 调用嘉立创 EDA CLI（`eda_bridge.py audit-live`）验证 **ERC = 0、DRC = 0、飞线 = 0、原理图↔PCB 网表 100% 一致**，并同步审查 `audit-live` 返回的实时 **`siPiAudit`**（`gndPlaneViolations`、`xtalMetrics`、`diffPairSkew`）；若检测到裸片 BGA / LPDDR 高速板存在地平面割裂、缺少背面 BGA 去耦阵列或未完成原厂参考设计逐脚审图，MUST 向用户诚实标注风险分级，严禁夸大为“可直接量产一键点亮”；
   - **多模态视觉多轮自愈测试轨（Mandatory 2~5 Rounds Visual Self-Healing Gate）**：坐标与规则脚本只能捕获几何数学违规，无法察觉文字重叠（如 `GNDGND` / 标签压引脚）、器件越出蓝框、标题栏仍停在 A4 或重影、位号压焊盘或超板边等观感瑕疵。**当前主流 AI 均已具备视觉能力，强烈建议并强制在原理图与 PCB 阶段积极动用视觉工具进行「2~5 轮看图自愈迭代」**（**特别是推理偏弱的中小型模型，更必须依赖“导出 PNG → 看图定位具体重叠/越界/拥挤坐标 → 调蓝图 JSON → 重跑 `sch_builder.py` / `pcb_builder.py` → 重新出图复检”的多轮视觉反馈闭环把版面修到整洁，严禁看 1 张瑕疵图就直接放弃交差！**）；仅真正纯文本无视觉能力的模型才允许降级为导出截图并提示用户肉眼复核，严禁未看图即宣称视觉通过；严禁用预设假输出代替真实运行。
6. **原理图与 PCB 标注语言自适应**：所有面向人类阅读的标注（原理图分区标题、红色警示批注、左下角设计说明框、标题栏、PCB 按键/接口/品牌/天线净空丝印）MUST 跟随用户对话语言（中文对话用中文、英文对话用英文）；电气网络名与密集排针短缩写保留通用 ASCII 以兼容网表与固件代码。
7. **Git 小步提交与可回溯**：每完成一个逻辑单元记录 Before Snapshot、执行验证与知识增量同步，并使用 Conventional Commits 提交。

### MUST NOT（严格禁止）
- **MUST NOT** 生成 **220V 市电直连 / 非隔离强电 / 高压危险电路**（检测到即拦截并引导改为低压隔离外挂方案）。
- **MUST NOT** 凭记忆编造芯片引脚号、排针线序、封装尺寸、价格或伪造 ERC/DRC/编译日志。
- **MUST NOT** 使用 `prompt.md`，删除用户原始需求文件，或执行 `git reset --hard` / `git push --force` / 非必要 `git rebase`。
- **MUST NOT** 一次性倾倒 `lceda-pro doc api` 全量输出至上下文（必须渐进式查询：`--search` → `--class-name` → `--method-name`）。
- **MUST NOT 陷入“API 逆向探测螺旋（Anti-Probe-Spiral 铁律）”**：
  - **严禁**编写 `probe_*` / `geom_*` / `calibrate_*` / `png_probe.py` 等试探脚本去逐个放删元件、逆向测 A3 像素坐标或测旋转偏移！
  - **强制 3 命令出首版预算**：
    - 原理图首版 MUST 在 **3 条命令内完成**：`eda_bridge.py env-info` → `sch_builder.py place`（一次性批量放件+升级 A3 红框+吐出全部真实引脚 `pins.json`）→ `sch_builder.py wire`；
    - PCB 首版 MUST 在 **3 条命令内完成**：`pcb_builder.py layout` → `pcb_router.py` → `pcb_builder.py apply-route`。
- **MUST NOT 使用 `computer-use` / 桌面模拟键鼠点击 / 桌面截屏操作嘉立创 EDA！**
  - **100% 纯 CLI 执行铁律**：建工程、搜立创器件、画原理图、连线标 NC、跑 ERC、同步 PCB、画板框/定位孔/模块占位框、布线铺铜、跑 DRC、**导出高清视觉验收 PNG 截图**、导出 Gerber/BOM/PnP，全部通过 `scripts/eda_bridge.py` / `lceda-pro` CLI 执行（完整实测代码配方见 **`references/jlceda-cli-cookbook.md`**）：
    ```bash
    python <skill_dir>/scripts/eda_bridge.py detect
    python <skill_dir>/scripts/eda_bridge.py session-list
    python <skill_dir>/scripts/eda_bridge.py invoke --session <SESSION_UUID> --code-file <step.js>
    ```
  - **沙箱拦截处置（针对 Codex 等默认开沙箱的智能体）**：若在受限终端沙箱中运行 `session-list` / `invoke` 因本地 IPC 或盘符权限失败，**MUST 申请取消沙箱（unsandboxed）重跑 CLI** 或请用户先启动嘉立创 EDA 专业版客户端，**严禁绕回 `computer-use` 点界面**！
- **实机 CLI 避坑铁律（V4.1.126 实测验证，详见 `references/jlceda-cli-cookbook.md`）**：
  - **多项目并行 Session 隔离 & 全在线/半离线先探测**：多模型/多项目并行时 MUST 先用 `eda_bridge.py session-bind --match <项目名>` 锁定专属窗口（严禁误抢别人正在跑的 `sessions[0]`），再跑 `eda_bridge.py env-info --session <UUID>` 识别 `half_offline`（推荐：本地 `.eprj3` + 在线官方库）、`online`（云端存工程，`createProject` 忽略 `EPRJ3` 参数，交付前须导出 `.eprj3` 备份）或 `offline`（仅本地库），记入 `.workflow/plan/hardware-session.md`；
  - 放置立创系统库器件时：`getByLcscIds(lcsc, sysLib)` 须先调 `await eda.lib_LibrariesList.getSystemLibraryUuid()`；批量模糊搜官方系统库须用 `eda.lib_Device.batchSearchDevices({ uid: 'lcsc', queries: [{ wd, limit }] })`（推荐直接调零 JS 命令 `eda_bridge.py search-parts`），**严禁调 `eda.lib_Device.search()` 抓社区伪编号 `C99xxxxxxx`**；
  - `openProject()` 会重载窗口渲染页，MUST 独立一次 `invoke` 执行，不得与后续原理图放置写在同一 `invoke` 脚本中；
  - **`createProject()` 后 MUST 先查 `getAllBoardsInfo()`**：已有 `Board1` 时直接复用，为空时才显式创建唯一 `Board1 / Schematic1 / PCB1`，严禁无条件重复 `createBoard()` 产生双 `Board1`；
  - **标准红框图纸与 A3 升级校验**：画原理图前 MUST 确认标准红框（A4 `1170×825` 或多模块工程替换放置系统库 `Drawing-Symbol_A3` `1655×1170` 图元，**严禁只靠 `modifySchematicPageTitleBlock` 改 Width/Size 文字假装切换 A3**！）与右下角「嘉立创EDA」标题栏真实可见，且修改标题栏时 `showValue: false` 避免双层重影；
  - **严禁跳过 `spec/` + `pre-eda` 门禁，严禁自造几百行自定义原理图 A* 布线器**：Step 3 MUST 先落盘 `spec/*.json` 并通过 `run_gate.py --stage pre-eda` 后再调用 EDA；严禁手写复杂自定义原理图布线脚本导致漏画电源/地实线、混标 `VBUS_5V`/`+3V3` 短路或把跨区标签引线拉到 100~240 格（跨区标签短引线固定 `20~30` 格！）；自动烧录 `Q1/Q2` 必选 **NPN `C2149`（SS8050）严禁误选 PNP `C2150`（SS8550）**，`CH340C` 优先 3.3V 共轨（`VCC`+`V3` 接 `+3V3`+100nF）；
  - **安全标 `NC`**：未使用引脚 MUST 用 `pinObj.setState_NoConnected(true); await pinObj.done()`，严禁调用 `eda.sch_PrimitivePin.modify(pinId, ...)`；
  - **原理图改动后强制同步 PCB**：每次修改或重排原理图并保存后，MUST 切至唯一 `PCB1` 执行 `await eda.pcb_Document.importChanges(undefined, true)`（`force=true` 跳过弹窗）并保存、复验 `PCB DRC = 0`。

---

## 2. 双场景自动路由与三档托管模式

### 2.1 场景路由（完整自包含双工作流内核）
> 完整基础协议见 [`references/base-engineering-protocol.md`](references/base-engineering-protocol.md)（融合自 `project-bootstrap-workflow` v2.2），增量改版差异层与硬件 ECO Override 见 [`references/feature-change-layer.md`](references/feature-change-layer.md)（融合自 `feature-change-workflow` v2.2）。

启动时检查目标工作区：
- **场景 A：绿地许愿新建（Bootstrap）** — 空目录或无 `.eprj3` 工程 → 初始化 `.workflow/`（运行 `scripts/workflow_init.py`）并按第 3.1 节 8 步闭环推进。
- **场景 B：已有工程增量改版（Feature Change ECO）** — 工作区已有 `.eprj3` 或 `.workflow/` → 按第 3.2 节 6 阶段 ECO 改版流程推进（工作区 `git status`/`git diff` 保护 → `feature/rev-*` 分支 → Before Snapshot → `hw_impact_graph.py` Blast Radius → 分单元改图/同步/验证/验收）。

### 2.2 交付策略（质量优先 vs 速度优先 · 开场必问 + 极速后支持原地升级）
在 **Step 0** 开场合并询问用户（与托管模式、执行模式合为 **1 张清晰开场确认卡片**，绝不拆成多轮连环盘问），并给出明确建议：

- **🏆 `quality`（质量优先 · 默认强烈推荐，约 12~20 分钟）**：
  - **适用场景**：准备直接嘉立创打板焊接、SMT 贴片或需要一次点亮/完整交付文档的正式项目；
  - **完整闭环**：`R001~R017` 架构硬校验 + `SCH-L01~L10` 正规化原理图 + `PCB-Q01~Q13`（含高速 SI/PI 地平面/去耦/晶振/差分校验）+ `S001~S005` 丝印精排 + **2~5 轮多模态视觉看图精修** + 官方 `ESP-IDF` 真实编译 + `docs/` 5 件套小白交付文档。
- **⚡ `speed`（速度优先 Fast-Track · 3~6 分钟极速直出，总工具调用 ≤ 6 轮）**：
  - **适用场景**：快速验证创意、看 2D 实物板子效果或使用深度思考/轻量模型（如 DeepSeek）跑通首版；
  - **零文书直达画板铁律（严禁在 `speed` 模式下先写 15 个 `.workflow/*.md` 行政文档浪费 5 分钟！）**：
    1. **1 条命令建工程并等重载**：`python <skill_dir>/scripts/eda_bridge.py create-project --session <UUID> --name <工程名>`（自动兼容全在线/半离线、等重载就绪、初始化唯一 `Board1` 并打开 `Schematic1`，严禁自己手写 `createProject/openProject` JS）；
    2. **1 条命令批量查官方库**：`python <skill_dir>/scripts/eda_bridge.py search-parts --session <UUID> --queries ...`；
    3. **直接写 2 个极简蓝图**：`hardware/sch_blueprint.json` + `hardware/pcb_blueprint.json`（跳过 `.workflow/` 15 份拆章文档与 `docs/` 长文）；
    4. **1 条命令一键出全板 + 2D 渲染图**：`python <skill_dir>/scripts/fast_pipeline.py --project <dir> --mode speed --session <UUID> --skip-pre-eda`（有 `spec/` 时可不带 `--skip-pre-eda` 同步跑 `R001~R017`）；
  - **底线绝不妥协**：仍严格执行原生 `ERC = 0`、`DRC = 0`、自研确定性 45° 路由器（去耦优先 + `20mil` 主电源干线 + 晶振顶层 0 过孔 + `12mil` 自动加密降级）与 `auto_silkscreen` 自动防压焊盘丝印；精简为 1 轮 2D 视觉复核，跳过 `.workflow/` 拆章文档、固件编译与 5 件套长文档；
  - **严禁黑盒原生自动布线**：**MUST NOT** 对 ESP32 板卡调用嘉立创黑盒原生自动布线（`startAutoRouting`），因其无视 2.4GHz 天线净空区且易割裂参考地平面；无论质量优先还是速度优先，统一使用升级版确定性 `scripts/pcb_router.py` + `scripts/pcb_builder.py apply-route`。
- **🔁 极速交付后强制原地升级询问铁律（Post-Fast-Track Quality Upgrade Rule）**：
  - 凡用户选择 **`⚡ 速度优先`** 并交付首版 2D 渲染图与 `ERC=0 / DRC=0` 后，AI **MUST 主动展示极速版与完整打板版的 4 项精简差异清单**，并询问用户：**「是否现在直接在当前 `.eprj3` 工程上原地无损升级为 `🏆 质量优先完整打板版`？」**
  - 一旦用户同意，**严禁推倒重画**，直接基于当前工程与同一份 `spec/` 运行 **`python <skill_dir>/scripts/fast_pipeline.py --project <dir> --mode quality-upgrade`**，依次补齐 45 条全量门禁零 Warning、2~5 轮视觉精修、官方 ESP-IDF 编译与 5 件套文档并重新导出生产 Gerber。

### 2.3 三档托管模式与执行模式（同在 Step 0 卡片内定调，每步均可一键切全自动）
- **托管模式**：
  - **🪄 `auto`（一键许愿全自动）**：AI 自动选推荐方案并走完全链路，每次自动拍板 MUST 记入 `.workflow/decision.md`；遇到强电红线、模块缺准确资料、不可自愈硬错误或 Git 冲突时转 `WAIT_USER`。
  - **🧭 `gated`（关键节点确认，默认推荐）**：仅在 **3 个核心闸门**暂停确认（① 方案与组装形态选型、② 架构与引脚锁定、③ PCB 层数/尺寸/颜色与丝印），每个闸门均提供「采纳推荐」与「此后切换全自动」。
  - **🛠️ `expert`（专家自定义）**：全参数开放微调。
- **执行模式（默认 `single`）**：
  - **👤 `single`（单智能体顺序执行 · 默认）**：最省 Token、结构简单，100% 适配所有模型与无子智能体平台。
  - **🧩 `multi_agent`（多子智能体协同并行 · 复杂板/提速可选）**：由主智能体作为 **Coordinator（总控 + 唯一 EDA Writer）** 派发专职子智能体并行开发，可显著压缩“多页原理图 + ESP-IDF 固件 + 审图/文档”总耗时：
    - **Subagent A（ESP-IDF 固件工程师）**：Step 3 锁定 `spec/pinmap.json`（SSOT）并通过 `R001~R017` 后立即发车，与硬件画图**完全并行**编写 `board_pins.h`、驱动、Bring-up 与业务固件并编译自检；
    - **Subagent B（多模块/多页原理图脚本员）**：可按功能区或多页（`P1` 电源与烧录 / `P2` 主控与外设）**并行设计电路拓扑 JSON、器件坐标与 `invoke` 脚本**并跑离线预检；
    - **Subagent C（异构只读审图与交付文档员）**：并行执行手册核对/ESP32 规则审查/PNG 视觉复核，并同步起草 `docs/` 5 件套交付文档。
  - **多子智能体 3 条硬防撞纪律（MUST）**：
    1. **SSOT 先锁后发车**：`spec/architecture.json`、`spec/pinmap.json`、`spec/bom.json` 未通过 `validate_esp32_rules.py`（0 Error）前，MUST NOT 派发固件或画图子智能体；
    2. **EDA Single-Writer Lock（单写锁铁律）**：本机 `lceda-pro` CLI 绑定单一窗口 Session，**任意时刻只允许 Coordinator（唯一 EDA Writer）执行 `eda_bridge.py invoke`**；多页原理图/双方案 MUST 采用「子智能体并行写本地脚本 → 主协调者按队列顺序注入 EDA」模式，严禁多个子智能体同时发 `invoke` 抢占激活页或触发 `openProject()` 重载冲突；
    3. **跨平台优雅降级**：若当前运行平台不支持子智能体（或触发配额限制），MUST 自动无痛降级为 `single` 顺序执行并记录说明，严禁阻塞主流程。

### 2.4 轻量 / 弱模型防翻车模式（Weak / Small / Text-Only Model Guard）
当运行在参数较小、工具调用易错或纯文本无视觉能力的模型上时，**MUST 启用确定性防翻车护栏**（把流程记忆、API 写法与坐标排错交给脚本，严禁模型盲猜）：
1. **强制单智能体**：保持 `execution_mode = single`，不开启多子智能体并发，不一次加载多份参考文档；
2. **1 秒起盘 + 1 秒体检导航（严禁从零手编坐标）**：
   - 新建项目优先用 **`scripts/quick_scaffold.py --project <dir> --preset <preset>`** 1 秒生成 100% 通过 `R001~R017` 的 `spec/*.json` 与防撞 `sch_blueprint.json` / `pcb_blueprint.json`，再按用户需求微调，不从空白瞎猜；
   - 任何时刻迷路或想检查进度，直接跑 1 条命令 **`python <skill_dir>/scripts/quick_inspect.py --project <dir>`**（1 秒输出 8 门禁红绿灯 + 百分制得分 + `Next Exact Command`）或 `scripts/run_gate.py --stage pre-eda|post-sch|post-pcb|pre-delivery --project <dir>`，照 `fix_hint` 逐项修（同一错误最多重试 **3 轮**）；
3. **官方元件库自查 + 零手写 JS 绘图 + 自动撑框防越界**：
   - 查料 MUST 用 **`scripts/eda_bridge.py search-parts --session <UUID> --queries ...`**（锁定嘉立创官方系统库 `uid: 'lcsc'`）或 `scripts/lcsc_lookup.py`，严禁手猜 `C` 编号或抓社区伪编号 `C99xxxxxxx`；
   - 原理图用 **`sch_builder.py place` → `scripts/sch_autofix.py --auto-fit`（按真实引脚外框 0.2 秒自动撑大蓝框/防越界/升 A3）→ `sch_builder.py wire`**；PCB 用 **`pcb_builder.py layout` → `pcb_router.py`（去耦优先 + `20mil` 主电源 + 晶振顶层 0 过孔 + `12mil` 自动降级）→ `pcb_builder.py apply-route`（含自动防压焊盘丝印 `auto_silkscreen`）**；若用户选择 `⚡ 速度优先`，直接运行 1 条命令 **`python <skill_dir>/scripts/fast_pipeline.py --project <dir> --mode speed --session <UUID>`** 一键跑通全链并在交付后询问是否 **`--mode quality-upgrade`** 原地升级；验收直接用 `eda_bridge.py env-info | snapshot-sch | snapshot-pcb | audit-live`；
4. **弱模型更要善用视觉多轮迭代（2~5 轮，不轻易放弃）**：现代模型普遍具备视觉看图能力；轻量/弱模型单次空间想象力有限，**MUST 积极依赖 `audit-live` 导出的 `schematic_preview.png` / `pcb_preview.png` 进行 2~5 轮“看图找茬 → 调大蓝图 `x/y` 间距与分框宽高 → 重跑 `sch_builder`/`pcb_builder` → 重新看图”自愈修复**，切忌只出 1 轮粗糙截图就停手汇报失败！仅纯文本无视觉模型才降级为导出 PNG 请用户肉眼复核。

---

## 3. 双工作流执行手册（映射至 9 态状态机）

状态机：`INIT → ANALYZE → PLAN_READY → PREPARE → IMPLEMENTING → VERIFYING → REVIEW → COMMITTING → DONE`（异常态：`WAIT_USER`、`FAILED`）。

### 3.1 场景 A：绿地新建 8 步标准工作流（Bootstrap）

1. **Step 0 — 许愿接收、交付策略与执行模式定调（`INIT`）**：记录用户一句话想法，用 **1 张开场确认卡片**同步确认：
   - **交付策略**（附推荐建议）：**`🏆 质量优先（默认 · 强烈推荐，适合直接打板）`** vs **`⚡ 速度优先（Fast-Track 5~8 分钟，适合先看 2D 实物效果，跑完后随时可原地无损升级为质量版）`**；
   - **托管模式**（`gated` 默认 / `auto` / `expert`）与 **执行模式**（`single` 默认 / `multi_agent` 并行）。
   - 若用户明确选 **`⚡ 速度优先`**，**跳过 `.workflow/` 15 份拆章文档初始化**，直接按 4 步极速路径：`eda_bridge.py create-project` → `eda_bridge.py search-parts` → 写 `sch_blueprint.json` + `pcb_blueprint.json` → 1 条命令执行 `scripts/fast_pipeline.py --project <dir> --mode speed --session <UUID>`（纯模拟/无 `spec/` 传 `--skip-pre-eda`）；交付 2D 渲染图与 `ERC=0 / DRC=0` 后 **MUST 主动询问是否执行 `--mode quality-upgrade` 原地补齐 `.workflow/`、45 条全检、固件与 5 件套文档**。
2. **Step 1 — 需求澄清与组装形态前置（`ANALYZE`）**：确认功能、供电、尺寸偏好（**默认强优先嘉立创 `≤ 10cm × 10cm` 免费打样窗口，推荐按 `≤ 99×99mm` 预留 1mm 公差，在窗口内适度舒展布局忌硬挤**；如确需大板须用户确认并设 `free_prototype_eligible: false`），并确认**板卡组装形态**：
   - `module_only`（纯成品模块插接/直焊底板）
   - `discrete_hand`（纯元器件上板 · 手焊 0805/SOP）
   - `discrete_smt`（纯元器件上板 · 嘉立创 SMT 基础库贴片）
   - `hybrid`（**逐功能块自定义混搭**：主控/供电/屏幕/传感器等可分别指定排母插接、直焊、手焊元件或 SMT 元件）
   - `auto`（无脑推荐：AI 推荐 1 个首选方案或多套组装形态对比方案）
3. **Step 2 — ESP32 选型与分流溯源检索（`PLAN_READY`）**：
   - 对照 `references/esp32_matrix.md` 与 `references/esp32_pin_constraints.json` 对比 ESP32 系列与引脚禁忌；
   - **板上单颗元器件（含主控模组/IC/阻容/连接器/排母）**：直接以**立创商城（LCSC）**为主，主动结合**联网搜索** + `scripts/lcsc_lookup.py` + EDA CLI `batchSearchDevices` 自主锁定立创现货 `Cxxxxxx` 料号与 SMT 基础库并直接决策（不反复追问用户选常规阻容/LDO/芯片），确保在嘉立创 EDA 中一键获得标准符号与封装；
   - **外接成品模块（屏幕/传感器/扩展小板等）**：**先主动调用联网搜索（Web Search / Fetch）** + `references/module_footprints.json` + `scripts/module_sourcing.py` 在**淘宝、京东、拼多多**核实常见模块型号、引脚顺序、供电电压与长宽尺寸，将查到的规格直接用 `scripts/datasheet_extractor.py` 抽取落盘至 `datasheets/modules/<id>.md` 并记入 `.workflow/decision.md`；**仅在联网检索后仍无法确认准确线序/尺寸的冷门或定制模块时**，才触发 `WAIT_USER` 输出商品链接请用户核实；
   - 生成 2~3 套方案（保守 / 性价比 / 创新 + 唯一推荐 + 可解释成功率分级），支持单选或最多双选隔离并行（`variants/plan-a`、`variants/plan-b`）。
4. **Step 3 — 脚手架、架构锁定与 ESP32 硬校验（`PREPARE → IMPLEMENTING`）**：
   - 运行 `scripts/workflow_init.py` 建仓与初始化 `.workflow/`，并运行 `scripts/knowledge_index.py full-index` 建立首次项目知识索引；
   - 输出 `spec/architecture.json`、`spec/pinmap.json`、`spec/bom.json`、`spec/board_config.json`；
   - 运行 `scripts/validate_esp32_rules.py --arch spec/architecture.json --pinmap spec/pinmap.json --bom spec/bom.json --board spec/board_config.json`（`R001~R017`，含 10×10cm 免费打样窗口与插件模块实体长宽校验），必须 0 Error 方可画图；输出 Mermaid 架构与电源树确认。
   - **并行发车点（仅 `multi_agent` 模式）**：SSOT 锁定且规则 0 Error 后，Coordinator 可立即并行派发 **固件子智能体**（提前推进 Step 7 ESP-IDF 固件开发与编译）和 **多模块原理图脚本子智能体**（并行产出布局/连线脚本，再由 Coordinator 持 EDA 单写锁顺序写入嘉立创 EDA）。
5. **Step 4 — 原理图工程规范布局、生成与 ERC 闭环（`IMPLEMENTING`）**：
   - **极速零手写 JS 绘图（首选，3 步成图）**：遵循 `references/jlceda-cli-cookbook.md` 先跑 `eda_bridge.py detect` → `session-bind` / `session-list` → `env-info`，查料走 `eda_bridge.py search-parts`（官方系统库 `uid: 'lcsc'`），复用 `scripts/quick_scaffold.py` / `templates/subcircuits/` 生成极简 `sch_blueprint.json`，直接调 **`scripts/sch_builder.py place` → `scripts/sch_autofix.py --auto-fit`（自动撑大实线分框防器件越界）→ `scripts/sch_builder.py wire`** 完成全部器件放置、A3 红框升级、正交实线/电源地符号/跨区短标/NC/细实线分框与原生 ERC（严禁使用 `computer-use` 或手写几百行自定义原理图 A* 脚本）；
   - **原理图整齐合规硬规范（禁止“画上去就算完”）**：
     - **A4/A3 标准红框图纸、标题栏避让与左→右信号流（`SCH-L05`）**：MUST 使用嘉立创标准红色图框与右下角标题栏（`sheet_count >= 1`，**严禁在无图框的空白无限网格上画图**；单页 ≥10 颗器件或 3+ 功能区推荐升级标准 A3 `Drawing-Symbol_A3` `1655×1170`），所有器件、实线功能分框与走线 MUST 严格落在红框内且避开右下角实测标题栏区域（A4 约 `X∈[460,1155], Y∈[15,195]`；A3 约 `X∈[940,1635], Y∈[15,205]`）；整体遵循「左侧 USB/供电 → 中央 ESP32 最小系统与复位/烧录 → 右侧显示/传感器/执行外设」的清晰阅读流向；
     - **模块化细实线分框且严格不相交（`SCH-L03` 硬报错）**：≥4 颗器件时 MUST 用 `SCH_PrimitiveRectangle`（**标准细实线 `ESCH_PrimitiveLineType.SOLID` / `lineType=0`、`lineWidth=1`、透明填充 `'none'`，严禁使用杂乱虚线框**）与 `SCH_PrimitiveText` 划分功能区，**所有实线功能分框与左下角设计说明框 MUST 严格互不重叠（框间留 ≥20~30 格走廊间隙）**，严禁说明框或相邻分框互相穿插切割；并在关键接口旁标注电压/线序警示（如 `3.3V ONLY! GND-VCC-SCL-...`）；
     - **严禁“碎片化网标散件贴图”与文本冒充电源/地（`SCH-L04` / `SCH-L09` / `SCH-L10` 硬报错）**：
       - **同组局部电路 MUST 实线直连**：LDO + 输入/输出滤波电容、EN 上拉电阻 + 延时电容 + 复位按键、限流电阻 + LED、排母 + 上拉电阻、自动烧录三极管 + 基极电阻、USB + ESD/CC 电阻等同一子电路器件，**MUST 用真实正交导线直接串联/并联**；**严禁把每颗阻容开关拆成互不相连的孤立短线头只靠网络标签隔空连接**！网络标签仅用于**跨大区总线信号**（如主控 ↔ 彩屏/串口/传感器）；
       - **电源/地符号铁律**：`GND` **100% 禁止**用纯文本网络标签冒充，MUST 接入朝下的标准地符号（`createNetFlag('Ground', ...)`，`rot=0`）；`+3V3`/`VBUS_5V` 优先接入朝上的标准电源符号（`createNetFlag('Power', ...)`，`rot=0`），严禁倒置（`rot=180`）；去耦电容、上下拉电阻优先垂直摆放（上接电源/信号、下接地）；
     - **10 格对齐、器件最小间距限制、100% 正交、禁 4 线十字交叉与完整标题栏（`SCH-L01/L02/L07/L08`）**：器件对齐 10 格标准网格，**相邻器件本体净距硬底线 `≥ 10 单位（1 格）`、推荐 `≥ 20 单位（2 格）`**（严禁器件贴脸挤在一起导致引脚号/位号互撞），严禁斜线、严禁走线穿越无关器件本体、**严禁 4 线 `+` 十字电气交叉**（必须拆为错位 T 型连接）、未使用引脚显式标 `NC (X)`、完整填写右下角标题栏（项目/版本/绘制/审阅）与左下角通用设计说明框，且全部人类可读标注跟随用户对话语言；
     - **门禁脚本**：画完原理图后 MUST 运行 `scripts/schematic_layout_checker.py --strict-zoning`（`SCH-L01~L10` 达到 **0 Error / 0 Warning**）与 `eda.sch_Document.checkComponentOverlaps()`（`overlaps: []`）；
   - 回读网表比对 `spec/pinmap.json`，调用 EDA CLI 跑 **ERC = 0**（严禁留有任何红色 ERC `×` 报错标记，失败最多自动修复 3 轮）；
   - **原理图多模态视觉多轮自愈闭环（强制 2~5 轮，拒绝一轮放弃）**：运行 `eda_bridge.py audit-live --kind sch` 导出整页高清渲染图 `reports/schematic_preview.png`，随后用视觉工具亲自查看图片并逐项核验 6 点清单：① 标准红色图框与右下角标题栏真实可见（大工程确为 `A3` 而非停留在 `A4`）且无双层重影/文字截断；② **所有功能分框与设计说明框均为整洁细实线（无虚线）、完整包住内部器件（无 U1 顶出蓝框等越界）且互不交叉重叠**；③ **同一子电路（如 LDO+电容、EN RC+按键、R+LED、三极管+电阻）均为实线直连，无“满屏漂浮孤立散件”现象**；④ 网络标号与引脚号、器件本体、长型号文字零重叠（无 `GNDGND` / `+3V3+3V3` 叠字或密集引脚撞字）且无红色 ERC 报错 `×`；⑤ 电源向上/地向下符号朝向直观，无文本冒充 GND；⑥ 所有人类可读标注与用户对话语言一致且无乱码。**若检出任何视觉瑕疵，MUST 修改 `sch_blueprint.json` 坐标/分框宽高/器件间距并重跑 `sch_builder.py place/wire` → 重新 `audit-live` 看图，连续迭代 2~5 轮直至肉眼整洁无瑕**（严禁看到第 1 轮丑图就放弃；纯文本无视觉模型导出截图后显式提示用户复核）；
   - 执行异构双角色审查（① Datasheet 手册核对员 + ② ESP32 资深工程师；无多子智能体平台自动按顺序分角色自检）。
6. **Step 5 — PCB 工艺、免费打样窗口与彩色丝印确认（`IMPLEMENTING`）**：
   - 结合 `references/jlcpcb_rules.md` 优先锁定 **`≤ 100×100mm`（推荐 `≤ 99×99mm` 留公差）2 层板免费打样窗口**（`R015` 护栏，确需大板须显式置 `free_prototype_eligible: false`），并确认阻焊色与是否开启彩色丝印；
   - 若用户提供自定义丝印图片路径，运行 `scripts/silkscreen_prep.py` 校验格式、尺寸、清晰度与避让区。
7. **Step 6 — PCB 分区布局、45° 走线、丝印防重叠、DRC/DFM 与制造包导出（`IMPLEMENTING`）**：
   - **PCB 工程分区与人体工学布局规范（禁止乱摆器件）**：
     - **RF 天线净空区与边界 GND 缝合**：ESP32 模组板载天线端 MUST 伸出板边或严格置于无铜净空区（`Y > antenna_keepout_y`），禁止任何非 MCU 器件、过孔与铺铜侵入；紧邻净空边界的主板区域 MUST 布置 GND 缝合过孔阵（乐鑫官方参考地平衡体要求）；
     - **功能分区与最短信号流**：按「板边 USB Type-C → LDO 供电与输入/输出电容紧邻」「USB → CH340C 自动烧录芯片 + 双 NPN 2×2 矩阵紧邻」「按键/传感器/排母按板边人体工学整齐对齐」「去耦电容紧贴 IC 电源脚」分区摆放；贴片阻容与 LED 优先统一 `0° / 90°` 正放，**避免 `180°` 倒置**导致位号倒立；
     - **插件模块物理体型与 3D 占位规范（`R017` + `PCB-Q09`，严禁只按排针尺寸盲摆！）**：
       - 任何成品模块插件（`module_header` / `module_solder`，如屏幕/传感器/充放电板/核心板）在 PCB 布局前，MUST 依据 `references/module_footprints.json` 或卖家实测尺寸计算其**完整实体投影包络**（长 × 宽 × 排针距板边偏置 `pin_offset_from_edge_mm` × 机身朝向 `body_extends_side` × 排母抬高 `header_height_mm`），并在顶层丝印/装配层标示模块占位外框或角标；
       - **严禁 4 类物理干涉**：① 模块机身无意超出 PCB 板框（除非明确标注 `allow_overhang: true`）；② 模块 PCB/金属背板投影盖住 ESP32 2.4GHz RF 天线净空区；③ 模块机身压住或遮挡需操作/拔插/可见的高大件（`SW*` 按键、`USB*` 接口、其他 `J*` 排母、`H1~H4` 定位孔/铜柱、`LED*` 状态灯）；④ 两个插件模块机身相互撞件（模块间预留 ≥0.5mm 装配间隙）；
       - **分层高度利用原则**：使用标准 `8.5mm` 排母抬高插接时，模块机身下方允许安全放置低矮贴片阻容（`0603/0805`，高度 `≤1.8mm`），但贴板直焊模块（`solder_flush`）投影区内严禁放置任何器件；
     - **PCB 元件间距 DFM 硬限制（`PCB-Q10`，IPC-7351B + 嘉立创 SMT/手焊分级）**：
       - **同面封装零重叠**：严禁任意两颗同面器件焊盘/实体占位框相交（`gap < 0` 直接硬拦截）；
       - **贴片小件间（`SMD ↔ SMD`）**：SMT 贴片模式硬底线 **`≥ 0.30 mm`**（推荐 `≥ 0.50 mm`）；手焊模式（`discrete_hand`）硬底线 **`≥ 0.80 mm`**（推荐 `≥ 1.20 mm` 给烙铁留操作空间）；
       - **IC / 模组 / 高大件 / 按键 / 接口周边**：SMT 模式硬底线 **`≥ 0.50 mm`**（推荐 `≥ 1.00 mm`）；手焊模式硬底线 **`≥ 1.00 mm`**（推荐 `≥ 1.50 mm`），防止回流焊阴影效应、风枪返修干涉与按键/插头阻挡；
       - **螺丝定位孔禁布圈**：M2.5 定位孔（`H1~H4`）周边半径 **`≥ 3.0 mm`（`118 mil`）** 内严禁摆放任何元器件，防拧螺丝压碎电容或短路；
       - **常规贴片器件距板边**：非靠边连接器/按键/天线模组的常规贴片器件外框距板边硬底线 **`≥ 0.50 mm`**（推荐 `≥ 1.00 mm`，V-Cut 拼板 `≥ 1.50 mm`）；
   - **极速零手写 JS 落盘与 45° 自动布线（首选，2 步成板 · 严禁调用黑盒原生自动布线）**：写一份极简 `pcb_blueprint.json` 直接调 **`scripts/pcb_builder.py layout`**（自动 `importChanges` + 圆角板框 + 四角 M2.5 孔 `MH1~MH4` + 器件定位 + 模块丝印角标框 + 导出焊盘），再用 **`scripts/pcb_router.py`** 计算 45° 钝角倒角走线（内置去耦电容短回路优先、`20mil` 主电源干线、晶振顶层 0 过孔优先、高密板 `12mil` 自动加密降级与天线边界 GND 缝合孔），最后调 **`scripts/pcb_builder.py apply-route`** 一键写入过孔/45° 走线/双面避天线 GND 铺铜、**执行 `auto_silkscreen` 自动避焊盘/过孔/板边正放位号**并跑原生 DRC；所有铜箔拐角 MUST 为 **135°（45° 倒角）或圆弧走线**，主 5V/3.3V 电源干线宽度 ≥15~20mil（本工具默认 `20mil`），全部导线与过孔距板边 ≥12mil（0.3mm），运行 **`scripts/pcb_layout_checker.py`**（`PCB-Q01~Q13`）与 **`scripts/check_jlcpcb_dfm.py`**（统一 DFM 汇总）校验达到 **0 Error / 0 Warning**；
   - **丝印防重叠与语言自适应强制门禁**：功能丝印与底层品牌/防呆丝印跟随用户语言（中文用户用中文如 `复位`/`下载`/`状态灯`/`天线净空区 禁铺铜`），多针排母保留 1 对 1 引脚对齐短丝印（`GND/3V3/SCL/...`），运行 `scripts/silkscreen_checker.py --auto-fix` 校验达到 **0 丝印互叠、0 压焊盘、0 器件遮挡、0 超板框、字高 ≥30mil / 线宽 ≥6mil / 禁 180° 倒置**；
   - 调用 EDA CLI 跑 **DRC = 0 & 飞线 = 0**；
   - **PCB 多模态视觉多轮自愈闭环（强制 2~5 轮，布线前+布线后双看图）**：运行 `eda_bridge.py audit-live --kind pcb` 同步导出全板走线编辑图 `reports/pcb_preview.png` **与高对比度 2D 实物阻焊丝印预览图 `reports/pcb_2d_preview.png`**（布线前先看裸布局防摆歪/错位，布线后结合 2D 实物图防红铜遮眼），随后用视觉工具查看图片并逐项核验 6 点清单：① 所有元器件位号（如 `U1`/`USB1`/`R3`/`R4`）均严格位于板框内，且不压焊盘、过孔或器件外框；② 顶层功能丝印与排母/按键清晰对应，底层多行品牌/防呆丝印成块整齐对齐、不散乱；③ 全板 45° 钝角走线自然流畅、无杂乱绕线或孤立死铜；④ 天线净空区、边界 GND 缝合过孔与四角定位孔一目了然；⑤ **所有插件模块的实体投影体型**（屏幕/传感器机身）清晰避开按键、Type-C 拔插、定位孔、RF 天线与其他模块，无现实装不上的撞件风险；⑥ 顶/底层语言标注与用户语言一致且无裁切。**若检出任何视觉瑕疵，MUST 调整 `pcb_blueprint.json` / 丝印位号并重跑 `pcb_builder.py` → 重新出图复检（迭代 2~5 轮直至整洁）**（纯文本模型导出截图后显式提示用户复核）；
   - 执行异构三视角审查（信号电源 / 结构装配 / 顶底层丝印），导出 `Gerber.zip`、`BOM_LCSC.csv`、`PickAndPlace.csv`。
8. **Step 7 & 8 — 固件联动编译（优先推荐乐鑫官方 ESP-IDF）与最终交付报告（`VERIFYING → REVIEW → COMMITTING → DONE`）**：
   - 运行 `scripts/firmware_gen.py`（骨架参考 `templates/firmware/`）从 `spec/pinmap.json` 生成 `board_pins.h`、Bring-up 上电自检固件与业务工程：**默认优先推荐并生成乐鑫官方 `ESP-IDF` 工程**（VS Code ESP-IDF 插件 / `idf.py`，含匹配 Flash 与 Octal/Quad PSRAM 的 `sdkconfig.defaults`、`CMakeLists.txt` 与 `main/main.c`）；同时按需提供 `Arduino IDE` / `PlatformIO` 作为可选轻量备选，并执行真实编译检查；
   - **项目完成强制输出 5 件套用户交付文档（`docs/`，全部跟随用户语言）**：
     1. `docs/final-report.md` — 最终决策对比与三轨全验收报告（方案对比、Mermaid 架构与供电树、硬校验/ERC/DRC/视觉验收图凭证、引脚表）；
     2. `docs/procurement-list.md` — **完整分平台采购清单**（板上元器件按立创商城 `Cxxxxxx` 现货料号/基础库/数量/单价汇总；外接成品模块与结构件按淘宝/京东/拼多多链接/防坑核对要点汇总；辅材工具清单与整机总预算）；
     3. `docs/jlcpcb-order-guide.md` — 嘉立创一键打样与 SMT 贴片下单抄作业指南（10×10cm 免费券、Gerber 逐项参数、基础库省钱与手焊排母技巧）；
     4. `docs/bringup-flashing-guide.md` — 首测通电验板与烧录手册（**ESP-IDF 乐鑫官方框架首选**、驱动、安全分段上电、免按键一键下载与 FAQ 排错）；
     5. `docs/user-manual.md` — **产品使用说明书**（功能简介、接口/按键/指示灯中文丝印对照、装配指南、首次开机与日常操作流程、安全注意事项与规格参数总表）；
   - 同步 `.workflow/plan/` 与 `tree.md`、执行 `scripts/knowledge_index.py incremental-sync` 后最终提交并输出标准 Delivery Report。

### 3.2 场景 B：已有工程增量改版 6 阶段流程（Feature Change ECO）
> 详细差异规则见 [`references/feature-change-layer.md`](references/feature-change-layer.md)。

1. **Phase 1 Analyze（`INIT → ANALYZE → PLAN_READY`）**：读取 `.workflow/readme.md`、`AGENTS.md` 与当前 `spec/`，运行 `scripts/hw_impact_graph.py` 评估 L0–L4 风险等级与软硬件 **Blast Radius / ECO 变更单**（L4 破坏锁定板框/接口前 MUST 经用户确认），写入 `.workflow/plan/task-list.md` 与 `.workflow/plan/acceptance-criteria.md`。
2. **Phase 2 Prepare（`PLAN_READY → PREPARE`）**：执行 `git status`/`git diff` 保护检查（不覆盖/不误提用户未提交修改，遇冲突立即停并转 `WAIT_USER`）；切 `feature/rev-<简称>` 分支；写 `.workflow/plan/before-snapshot.md`；复用已有知识库（`scripts/knowledge_index.py health`）。
3. **Phase 3 Implement（`PREPARE → IMPLEMENTING`）**：按逻辑单元循环执行：`更新 spec/ → validate_esp32_rules.py → CLI 改原理图 & SCH-L01~L10 + ERC=0 + 视觉验收 → importChanges 同步 PCB & 重布/改丝印 + PCB-Q01~Q10 + S001~S005 + DRC=0 + 视觉验收 → firmware_gen.py 同步固件 → knowledge_index.py incremental-sync → 更新 plan/ → Conventional Commit`。
4. **Phase 4 Validate（`IMPLEMENTING → VERIFYING`）**：完成三轨闭环验证 + `acceptance-criteria.md` 逐项核验 + 改版前后锁定约束与网表零漂移确认。
5. **Phase 5 Review（`VERIFYING → REVIEW`）**：执行 `git diff` 审查与敏感信息检查，**仅按变更影响范围同步更新** `docs/`、`.workflow/tree.md`、`decision.md`。
6. **Phase 6 Finalize（`REVIEW → COMMITTING → DONE`）**：勾选 `task-list.md` 与 `acceptance-criteria.md`，输出含 **Acceptance Criteria 逐项通过结果** 与 **改版前后对比** 的交付报告，状态置 `DONE`。

### 3.3 知识库生命周期与中断恢复纪律
- **渐进式定位（`L1 → L2 → L3`）**：先读 `.workflow/tree.md`（L1）→ 用 `scripts/knowledge_index.py query` 查 `file_summary`（L2）→ 再读精确源码片段（L3），避免无目的全文扫描。
- **知识库同步时机**：Bootstrap Phase 2 执行 `full-index`；每个逻辑单元提交前执行 `incremental-sync`；查询前/同步前执行 `health`（MCP 优先 → 本地 SQLite 降级 → Markdown 兜底，状态记入 `.workflow/plan/vector-backend-status.md`）。
- **任意节点中断恢复**：新会话接手或中途中断后，MUST 先读 `.workflow/plan.md` + `.workflow/plan/index.md` + `task-list.md` + `agent-state.md` 定位断点，直接从当前状态无损续跑。

---

## 4. 工具脚本速查表

| 脚本 | 职责 |
| :--- | :--- |
| `scripts/workflow_init.py` | 为新硬件产品初始化 `.workflow/` 拆章文档、`AGENTS.md`、`tree.md` 与 Git 仓库 |
| `scripts/lcsc_lookup.py` | 立创商城现货 C 料号与 SMT 基础库检索、BOM 料号/库存校验及缺货自动推荐现货替代料 |
| `scripts/module_sourcing.py` | 管理淘宝/拼多多/京东/立创商城四平台溯源记录，校验必填资料并在缺失时生成 `WAIT_USER` 商品链接提示 |
| `scripts/datasheet_extractor.py` | 从官方 Datasheet 摘录或卖家文字中零幻觉提取引脚顺序、电压、物理尺寸并生成 `datasheets/modules/<id>.md` |
| `scripts/validate_esp32_rules.py` | 确定性硬校验（`R001~R017`）：ESP32 引脚冲突、电源余量、Type-C CC、强电红线、10×10cm 免费窗、自动烧录、模块 3D 尺寸与防双 LDO/重复上拉 |
| `scripts/hw_impact_graph.py` | 构建软硬件依赖图谱，计算改版 Blast Radius（引脚/电源/总线/BOM/固件）并生成 ECO 变更单 |
| `scripts/eda_bridge.py` | 跨平台探测 `lceda-pro`/`easyeda-pro` CLI、多项目防串台 `session-bind`、**一键建工程+等重载+建 Board1 `create-project`**、**官方系统库批量搜料 `search-parts`（`uid:'lcsc'`）**、零手写 JS `env-info`/`snapshot-sch`/`snapshot-pcb`/`audit-live` 及 `.eprj3` 校验 |
| `scripts/quick_scaffold.py` | **弱模型 1 秒起盘器**：按预设一键生成 100% 通过 `R001~R017` 的 `spec/*.json`、防撞 A3 `sch_blueprint.json` 与 10×10cm `pcb_blueprint.json` |
| `scripts/sch_autofix.py` | **原理图蓝图 0.2 秒离线体检 & 自动撑框器**：按 `place` 实测 `pins.json` 检测器件越出蓝框/拥挤/压标题栏，并 `--auto-fit` 一键撑大分框与自动升 A3 |
| `scripts/quick_inspect.py` | **1 秒全项目 8 门禁体检仪 & 多模型打榜对比器**：输出 0~100 分仪表盘、`Next Exact Command` 及 `--compare` 多模型横向对比表 |
| `scripts/sch_builder.py` | **极速零手写 JS 原理图编译器**（`place` + `wire` 2 步完成批量查料放置、A3 红框、全部正交电源/地/信号实线、固定短标、NC、细实线分框与原生 ERC，内置防 PNP/防 5V↔3.3V 短路预检） |
| `scripts/pcb_builder.py` | **极速零手写 JS PCB 编译器**（`layout` + `apply-route` 2 步完成同步网表、圆角板框、四角定位孔 `MH1~MH4`、器件摆位、模块丝印角标、写入 45° 走线/过孔/双面避天线铺铜、**自动避焊盘丝印 `auto_silkscreen`** 与原生 DRC） |
| `scripts/fast_pipeline.py` | **速度优先 Fast-Track 与原地升级编排器**（`--mode speed` 一键 9 步极速出板并交付后自动触发原地升级询问；`--mode quality-upgrade` 不推倒重画、原地补齐 45 条全检/视觉精修/固件与 5 件套文档） |
| `scripts/run_gate.py` | 轻量/弱模型防翻车单一门禁总控（`pre-eda`/`post-sch`/`post-pcb`/`pre-delivery`），每条报错均附精确 `fix_hint` 与 `next_action` |
| `scripts/schematic_layout_checker.py` | 确定性原理图布局规范校验器（`SCH-L01~L10`：网格与 ≥10/20 格间距、正交防穿体、细实线分框禁虚线与互叠、电源地朝向、必带红框、禁 4 线十字、禁文本 GND、反碎片化直连） |
| `scripts/pcb_router.py` | 确定性双层 A* PCB 自动布线器（45° 钝角自动倒角禁直角、去耦短回路优先、`20mil` 主电源干线、晶振顶层 0 过孔优先、拆线重布 + `12mil` 自动加密降级、细间距 Type-C 扇出、天线净空与 GND 缝合过孔） |
| `scripts/pcb_layout_checker.py` | 确定性 PCB 布局与走线质量校验器（`PCB-Q01~Q13`：0 直角/锐角、天线净空、去耦距离、主电源加粗、板边净距、模块 3D 防撞、SMT/手焊间距与高速 SI/PI 地平面/BGA 去耦/晶振差分门禁） |
| `scripts/check_jlcpcb_dfm.py` | 统一嘉立创 DFM 总检聚合器（汇总 `R015` 10×10cm 免费窗 + `PCB-Q01~Q13` + `S001~S005` 输出总报告） |
| `scripts/silkscreen_prep.py` | 校验自定义丝印图片路径、尺寸、比例与焊盘/天线避让建议 |
| `scripts/silkscreen_checker.py` | 确定性丝印防重叠校验与自动避让重排器（`S001~S005`：检出并自动规避丝印互叠、压焊盘、压过孔、器件遮挡与超板框） |
| `scripts/firmware_gen.py` | 由 `spec/pinmap.json` 生成 `board_pins.h`、官方 ESP-IDF / Arduino / PlatformIO 固件工程并调用本机编译链验证 |
| `scripts/model_compat_bench.py` | 记录多模型厂商在同一版本与同组 3 案例上的实测存证并渲染 `COMPATIBILITY_MATRIX.md` |
| `scripts/knowledge_index.py` | 项目本地 Python SQLite 向量知识库（全量索引 / Git 增量同步 / 语义查询 / 健康检查） |
| `scripts/install_skill.py` | 一键将 `esp32-forge` 干净同步/安装到 Antigravity、Copilot、Codex、Claude Code 全局 Skill 目录 |
