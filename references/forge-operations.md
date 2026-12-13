# 画板操作细则

## 1. 三条全局底线（所有档位必须遵守，仅此 3 条！）

1. **安全与零幻觉底线**：
   - **MUST NOT** 生成 220V 市电直连 / 非隔离强电高压电路；
   - **板上元件 MUST 100% 源自嘉立创官方系统库（立创商城 `uid:'lcsc'`）**：优先 **0.01 秒**查本机共享缓存 `scripts/parts_cache.py search` / 内置 130+ 字典 `netlist_to_board.py catalog` 与 **14 个已验证参数化积木块 `scripts/subcircuits.py list`**（含 `buck_5v_3v3_sy8089` / `power_path_or_5v` / `audio_ns4168_spk` / `tf_card_spi` 等高发模块）；遇到新/冷门芯片先跑 **`eda_bridge.py inspect-parts --parts <C号/别名>`**（直接从立创真实符号抽完整 `(pinNumber, pinName)` + 真实 `footprint_mm` + `needs_datasheet` 开关，**`needs_datasheet=false` 时禁止浪费时间全网搜 PDF/转图看引脚！**）；仅未命中本机缓存的关键字补跑 1 次 `eda_bridge.py search-parts`（**MUST 用「数值 + 耐压 + 封装 + basic」短词，严禁凭记忆编造 `C` 编号或调用社区伪编号 `C99xxxxxxx`**）。
2. **100% 纯 CLI + 禁用黑盒自动布线 + 禁探测螺旋**：
   - **MUST NOT** 使用 `computer-use` / 模拟键鼠点击操作 EDA（沙箱阻断时申请 unsandboxed 重跑 CLI）；
   - **MUST NOT** 调用嘉立创黑盒原生自动布线（`startAutoRouting`）——全程统一用自研确定性 **`scripts/pcb_router.py`**（45° 倒角 + 去耦短回路优先 + `20mil` 主电源 + 晶振 0 过孔 + `12mil` 自动降级）+ **`scripts/pcb_builder.py apply-route`**（含 `auto_silkscreen` 自动避焊盘位号）；
   - **MUST NOT** 编写 `tmp_*.js` / `probe_*` / `calibrate_*` 试探脚本反复探测 API 或坐标！
3. **视觉优先三闸门、原生双零底线、通用 PCB 摆放常识 & 标注跟随语言**：
   - **👁️ 摆件优先 · 三阶段视觉硬闸门（Placement-First Visual Law：「七分摆件，三分连线」，质量优先/均衡模式严禁跳过！）**：`ERC=0 / DRC=0` 只是底线，**视觉检查元件摆放才是画板最核心的一步**！
     1. **原理图「先只放元件 + 按功能批量移动视觉调好 → 再连线/调线长 → 最后自动画边框」（切 PCB 前必过）**：
        - **多页原理图铁律（`> 48` 颗器件自动新建图纸！）**：单张 A3 图纸严禁硬塞 >48 颗器件！先跑 `sch_placer.py split-pages --blueprint sch_blueprint.json --out-dir hardware/pages --max-per-page 45` 自动按功能区切多页并把跨页连线转为同名跨页网络标，再用 `sch_builder.py place --page-index 1 / 2 / ...` **自动新建图纸并逐页画图**；
        - **先摆件（无导线！）+ 视觉校验 + 按功能批量移动**：`sch_builder.py place` 放件后，先跑 `sch_placer.py auto` 自动推开拥挤件、拉直直连引脚对，再跑 **`eda_bridge.py audit-live --kind sch --stage place`**（自动跳过 ERC 防误报，切 4 张高清图 `sch_tile_*.png`）看纯元件摆放！发现某功能区偏了/挤了直接 **`sch_builder.py move-group --blueprint sch_blueprint.json --group "<功能名>" --dx ... --dy ... --pins-out pins.json`** 按功能整块批量移动并顺手刷新 `pins.json`（零扯线、速度快 3 倍！）；
        - **再连线 & 按需微调导线长短 → 最后画边框**：摆件视觉无瑕后再跑 `sch_builder.py wire --no-zones`（支持全局 `--stub-len/--power-len/--gnd-len` 与单条 `len` 覆盖；连线后看图若某根引线过长/过短直接用 **`sch_builder.py adjust-wire --net <网名> --delta <+/-mil>`** 实时伸缩导线并同步挪动网络标/电源旗！），全部干净后再 `sch_builder.py draw-zones` 自动包蓝框与标题并看 `sch_zone_*.png` 终审！
     2. **PCB「大模型定语义 + 引脚级落位 + 自动紧缩裁板」硬闸门（先摆好再连线，微调 3~5 轮 → 0~1 轮！）**：大模型不猜毫米坐标，只需在 `circuit.json` 标宏观分区、贴边 `edge` 与语义角色（`decouple/crystal/series/guard/pull_array/power_loop`）；跑 `pcb_builder.py layout` 拿到真实 `pcb_pads.json` 后、**调用 `pcb_router.py` 之前**，运行 **`pcb_placer.py auto --blueprint hardware/pcb_blueprint.json --pads hardware/pcb_pads.json --shrink-wrap`**（自动完成 **Pin-Aware 引脚级吸附**——电容直贴对应电源脚旋正、晶振贴 XI/XO、串联电阻居中顺向、上拉电阻列队——+ **Shrink-Wrap 自动紧缩裁板** 消除大空板，2 层目标占地 `35~50%`，4 层 `45~62%`）→ `pcb_builder.py layout --skip-import`（**3 秒快调**）→ `eda_bridge.py audit-live --kind pcb --stage layout` 看 2D + 4 象限放大图，**摆件像量产成品一样舒服后再连线！**
     3. **PCB 布线后「2D 位图自动丝印 + 功能丝印完整标注 + 双图视觉终审」（AI 零手调丝印！）**：跑完 `pcb_router.py` + `pcb_builder.py apply-route`（已自动内置调用 **`scripts/pcb_silkscreen.py`** 2D 位图占用栅格引擎：不仅重排全部位号达 `pad/via/silk/text_overlaps = 0`，还自动在顶/底层空白安全区生成 **板名版本号丝印 + 排针/端子逐脚引脚功能标 `3V3/GND/SCK/MOSI/+/-` + 接口/按键/电源/LED 功能标识 `USB-C 5V / RST / BOOT / PWR / TF CARD / SPK / BAT / LCD FPC`**；亦可在 `circuit.json` 通过 `"board_title"` / `"silkscreen_labels"` 显式定制！）后，MUST 跑 `eda_bridge.py audit-live --kind pcb --stage routed` 查看 `pcb_2d_preview.png` + 4 张 `pcb_2d_zoom_*.png` 确认 **位号零重叠且全部接口/排针/按键/极性/板名丝印清晰齐全** 后交付！
   - 任何档位交付前 MUST 实机验证嘉立创原生 **`ERC = 0`** 与 **`DRC = 0`（飞线 = 0）**，同时落盘留档 `hardware/reports/live_sch_audit.json`、`schematic_preview.png`、`live_pcb_audit.json` 与 `pcb_2d_preview.png`，严禁跳过原理图留档或伪造日志；
   - **8 条通用 PCB 摆放常识（所有板子通用）**：① 所有对外物理接口（`USB / DC / TF / 网口 / 音频 / 电池座 / 按键 / 拨动开关 / 排母`）**MUST 贴齐板边且插口/拨柄朝向板外**，严禁开口对着板内芯片；② 按「供电输入 → 稳压/充电 → 主控 → 负载/显示」单向能量与信号流分区铺开；③ 去耦电容贴 IC 电源脚、晶振贴 MCU、CC/ESD 贴接口引脚侧外面（**绝不塞进金属壳体内**）、限流电阻贴 LED；④ 按键/开关靠板边易操作区、指示灯成排对齐、大电流发热件远离热敏传感器；⑤ `discrete_smt` 贴片板 IC 优先贴片封装（SOIC/QFN/SOT-23），避免混入大体积直插 DIP；⑥ 信任 `netlist_to_board.py` 生成的 4 角定位孔（**严禁手工把 `MH1~MH4` 排成板中央一字线**），调整坐标后 MUST 确认 `pcb_builder.py layout` 返回 `body_overlaps == []`（零器件外框撞件）再布线；⑦ **隔离带与高低压分区铁律**：凡含电气隔离（如隔离 RS485 `B0505S + CA-IS3082WX` / 光耦 / 隔离 CAN），副边器件（`ISO_GND` / `ISO_5V` / 总线 TVS / 终端电阻 / 端子）MUST 与非隔离区物理分居两侧（留 ≥2~4mm 隔离带），严禁交叉混放或铺铜跨接；⑧ **微调后严禁重跑 `pcb_placer.py auto` 覆盖**：一旦用 `pcb_placer.py move-group` 或改 `pcb_blueprint.json` 挪件/旋转（如 `W5500 rot=90`、挪开 `C4/D4`），下一步 MUST 直接跑 `pcb_builder.py layout --skip-import` + `pcb_router.py`，严禁再跑 `pcb_placer.py auto` 把刚腾出的通道吸回原位；
   - **禁止套娃子目录**：直接在当前工作区根目录下创建 `hardware/`（不要在工作区内再多套一层项目同名子目录）；面向人类阅读的分区标题、说明与功能丝印跟随用户对话语言（中文对话用中文，电气网名保持 ASCII）。


- **托管模式**：`gated`（默认，3 个关键闸门确认）/ `auto`（全自动）/ `expert`（全开放）。
- **板层数**：默认 `2` 层；高速接口（以太网 / USB HUB / 音频混合信号 / STM32 / 多电源轨）优先推荐 **`4` 层**（嘉立创 10×10cm 免费打样券同样适用：`pcb_blueprint.json` 设 `"layers": 4` 或命令加 `--layers 4`，自动切 4 层叠构 + `Inner1(L15)` 整面完整 `GND` + `Inner2(L16)` 主电源平面）。
- **💻 固件代码按需询问铁律（Hardware-First！）**：本 Skill **以硬件画板为核心**！开场卡片 **MUST 询问用户是否需要附带固件代码（默认：`否，仅专注硬件原理图 + PCB + 制造包`）**；**严禁在用户未明确要求时擅自生成/编译固件或伪造 `firmware/include/board_pins.h`！** 若用户在开场或硬件交付后表示需要，再调用 `scripts/firmware_gen.py`（ESP-IDF / Arduino / PlatformIO）生成对应引脚固件。
- **⚡ Phase 1 并行备料与单写锁铁律（把冷启动从 4.6 分钟压到 20~45 秒！）**：
  - **支持多子代理平台（Codex / Claude / Antigravity / TRAE）**：确认档位后，**Phase 1 备料建盘默认并发派发 2~3 个只读子代理**——① 线 A 调 `eda_bridge.py create-project --new-session --name <名>` 自动启独立无头 EDA 会话建空工程（绝不碰用户 GUI，禁跑 `--help` 试探！）；② 线 B 查 `subcircuits.py list` 命中积木块 + `eda_bridge.py inspect-parts` 批量抽冷门芯片真实符号引脚与尺寸；③ 线 C **仅对 `needs_datasheet_parts` 非空的 1~2 颗料**点射查手册公式！**进入原理图/PCB 写入后，严格回归主代理独占单写锁！**
  - **单代理平台（DSH 等）**：直接 1 条命令跑 **`scripts/parallel_prep.py --name <名> --blocks ... --parts ... --out hardware/prep_report.json`**，Python 多线程同时干完 ①+②+③！
- **紧凑板框原则**：用户未指定板子尺寸时，**严禁拍脑袋写大 `width_mm / height_mm`**！省略尺寸让 `netlist_to_board.py` 用真实 `footprint_mm` 自动算紧凑初板，布局后再用 `pcb_placer.py auto --shrink-wrap` 自动裁板。

### 3.1 弱模型 / 实机 CLI 避坑速查（详见 [`references/jlceda-cli-cookbook.md`](jlceda-cli-cookbook.md)）
- **1 秒起盘 / 1 秒体检**：ESP32 绿地项目可用 `scripts/quick_scaffold.py` 1 秒生成合规骨架；任何时刻迷路跑 `scripts/quick_inspect.py --project <dir>` 看红绿灯与精确下一步命令；
- **全在线 / 半离线先探测**：多项目并行先用 `eda_bridge.py session-bind --match <项目名>` 防串台，再用 `eda_bridge.py env-info` 查模式（全在线模式交付前须导出 `.eprj3` 备份）；
- **安全 API、电源预算与防误标铁律**：`openProject()` 必须独立一次 `invoke`（直接用 `eda_bridge.py create-project` 自动处理重载）；标 `NC` 只能用 `pinObj.setState_NoConnected(true); await pinObj.done()`；自动烧录三极管必选 NPN `C2149`（SS8050），严禁误选 PNP `C2150`；**ESP32 + D 类功放/LCD 背光等重载方案 3.3V 电源必选 ≥1A 稳压（如 `buck_5v_3v3_sy8089` / `AMS1117-3.3`），严禁只用 500mA `ME6211` 拖功放（`audio_ns4168_spk` 默认接 `VSYS`/`5V`）**；**普通 IC（`role: "ic"`）严禁写 `"edge"` 贴死板边，且严禁手动改 `route_plan.json` 硬加粗细间距传感器的内层电源打孔引线**；**原理图摆件/连线完成后，严禁再把多页二次重拆或手写 `reframe_zones.py` / `compact_layout.py` 盲改坐标**，遇到局部拥挤/偏边直接用 3 秒 `sch_builder.py move-group --group/--refs --dx/--dy --pins-out pins.json`；**只要原理图 `electricalErcPassed: true`（仅剩嘉立创无害前缀提醒 `ATTRMATCHCODE`），严禁返工原理图，立刻进入 PCB！**
- **⚡ 慢思考/推理模型抗返工铁律（DeepSeek / DSH / R1 提速 4 倍关键！）**：① 全程用 2 条宏观命令 `forge_run.py --stage sch` 与 `forge_run.py --stage pcb` 收口（避免 15~25 轮碎片命令，每轮白耗 60 秒推理！）；② 当 `netlist_to_board.py compile` 输出 **`recommended_layers: 6`**（器件 `≥60` 颗或含多颗细间距 QFN/LGA/FPC）时，**第一步就直接传 `--layers 6`**（嘉立创 6 层 ≤10×10cm 免费打样），严禁先赌 4 层失败再返工；③ 若 `pcb_router.py` 报未连通，**直接执行它输出的 `next_fix_cmd`**（3 秒 `pcb_placer.py move-group` + `layout --skip-import` + 重布或升 6 层），**严禁因为局部 PCB 布线拥挤去重写 `circuit.json` 或重跑原理图！**

### 3.2 高频命令精确参数速查（免跑 `--help` / `rg`，拿来即用！）
```bash
# 1. Phase 1 并行备料 + 0.5 秒立创数据手册快查 + 自动启独立无头 EDA 工程（绝不碰用户 GUI）
python <S>/scripts/parallel_prep.py --name "<板名>" --blocks esp32s3_core w5500_magjack rs485_iso --parts C2686274 --out hardware/prep_report.json
#    遇到陌生主控/电源/编解码/4G 芯片，先 0.5 秒批量查立创官方电压域、封装与 PDF 手册直链（严禁凭记忆猜电压！）：
python <S>/scripts/eda_bridge.py lcsc-info --lcsc C311983 C962342
# 2. 【推荐极速 2 条命令全链路（防多轮碎片思考，严禁手写任何 hardware/*.py 辅助脚本！）】
python <S>/scripts/forge_run.py --stage sch --circuit hardware/circuit.json --project . --session <UUID>
python <S>/scripts/forge_run.py --stage pcb --project . --session <UUID> --layers 4  # 6 层板传 --layers 6（自动启用 3 信号层 Top/L16/Bot + L15/L18 双地 + L17 电源 + 4mil 走线与 12/18mil 免费券过孔）
# 3. 仅当视觉检查发现局部微调需要时，使用 3 秒单步微调命令（无需重跑全链路）：
python <S>/scripts/sch_builder.py move-group --blueprint hardware/pages/page_1.json --session <UUID> --group "<功能>" --dx 40 --dy 0 --pins-out hardware/pages/pins_1.json
python <S>/scripts/pcb_placer.py move-group --blueprint hardware/pcb_blueprint.json --refs U4,C20 --dx-mm 4 --dy-mm 0 --out hardware/pcb_blueprint.json
python <S>/scripts/eda_bridge.py export-mfg --session <UUID> --out-dir hardware/manufacturing --name "<板名>"
# 4. 遇到任何 ERC / DRC 报错 0.01 秒按树型手册查精确病因与修复命令（严禁手写试探脚本盲查！）
python <S>/scripts/troubleshoot_tree.py diagnose --report hardware/reports/live_sch_audit.json
python <S>/scripts/troubleshoot_tree.py query --code SHOWDANDLING FLAGTONET
```

---

## 4. 工具脚本速查表

| 脚本 | 职责 |
| :--- | :--- |
| `scripts/forge.py` | **🧭 统一轻量唯一入口与状态机（v2.0，专为弱模型/小上下文设计）**：`new / compose / run / reroute / silk / export / status`，自动维护 `.forge/state.json` 持久状态与会话 ID，强制 ERC/DRC 门控防跳过，配合 `--brief` 仅输出 `<200 Token` 摘要与唯一 `next_cmd` |
| `scripts/board_composer.py` | **🚀 高层声明式一键整板组合器（v1.9.1，含严格字段拼写校验与安全类型归一化）**：把 15 行 `intent.json`（`mcu/power/modules/extra_parts`）在 0.05s 自动编排为 14 积木块 + 零冲突 ESP32-S3/C3 物理引脚与 GPIO 分配（自动避开 Strapping/USB/PSRAM）+ 电源路径拼接 + `circuit.json` 与双蓝图（亦可通过 `netlist_to_board.py compose` 调用） |
| `scripts/forge_run.py` | **⚡ 单命令端到端确定性总控引擎（v1.9.1：全上游依赖 `--resume` 缓存 / `--stage reroute` 保留手调摆件重布 / `--auto-heal` 安全自愈 / `--stage silk` 3 秒丝印快刷 / `--brief` 极简返回）**：严格门控 ERC 失败阻断 PCB，全链路确定性执行 |
| `scripts/troubleshoot_tree.py` | **🌳 树型故障诊断与硬件避坑速查引擎（配套 [`references/troubleshooting-tree.md`](troubleshooting-tree.md)）**：`tree`/`query`/`diagnose` 0.01s 把嘉立创 ERC/DRC 代码（`SHOWDANDLING`/`FLAGTONET`/`GLOBALNETSHORTED`/`Clearance`/`SilkToPad` 等）映射成精确根因与 1 条修复命令（已自动内嵌于 `audit-live` 报错输出） |
| `scripts/parts_cache.py` | **跨平台共享 SQLite 零件缓存（130+ 2/4 层种子 + 越用越快）& 三级符号自省引擎**：`search`（0.01s 本地参数搜）、`inspect`（并发抽真实 `(pinNumber, pinName)` + `footprint_mm` + `needs_datasheet` 智能门控） |
| `scripts/subcircuits.py` | **14 个已实测参数化积木块引擎**：`esp32s3_core / esp32c3_core / typec_5v_cc / tp4056_dw01_lipo / buck_24v_5v / buck_5v_3v3_sy8089 / power_path_or_5v / ldo_5v_3v3 / w5500_magjack / rs485_iso / rs485_noniso / spi_display_hdr / audio_ns4168_spk / tf_card_spi`，支持 `"uses"` 一行展开、**主控永远确定性锁定 `U1`**、`gpio` 直连简写与 PCB 语义角色 |
| `scripts/parallel_prep.py` | **全平台多线程 Phase 1 并发预热**：1 条命令同时跑通独立无头建工程 + 积木块校验 + `inspect-parts` 符号自省（单代理平台如 DSH 同样享并发提速） |
| `scripts/pcb_silkscreen.py` | **2D 位图占用栅格自动丝印重排 + 功能标注生成引擎（AI 零手调丝印）**：顶/底层独立 5mil 位图避焊盘/过孔/安装孔/元件本体/白色丝印框 + 阶梯缩字号 + 局部拆移重排，并自动生成 **排针/端子逐脚引脚标（`3V3/GND/SCK/MOSI/+/-`）、接口/按键/LED 功能标（`USB-C 5V/RST/BOOT/PWR/TF CARD/SPK/BAT`）与板名版本号丝印**（支持 `circuit.json` 自定义 `board_title` / `silkscreen_labels`，已内嵌于 `apply-route`） |
| `scripts/eda_bridge.py` | CLI 探测、`session-bind`、**`lcsc-info`（0.5 秒免 Key 批量查立创型号/电压/封装/官方 PDF 数据手册直链）**、**`create-project --new-session` 自动启独立无头会话建工程**、**`inspect-parts` 符号引脚自省**、`search-parts`、`export-mfg`、`env-info`/`snapshot-*`/`audit-live` |
| `scripts/netlist_to_board.py` | **零坐标网表一键编译器**：内置 130+ 立创实测件字典（`catalog`）+ 自动展开 `uses` 积木块 + **0.05 秒离线引脚硬校验（杜绝接错位号/脚号浪费云端摆件时间）** + 用真实 `footprint_mm` 按层数算紧致初板，输出 `block_ref_map` 与 `sch/pcb_blueprint.json` |
| `scripts/pcb_placer.py` | **Pin-Aware 引脚级 PCB 摆件 + `--shrink-wrap` 自动紧缩裁板引擎**：读真实焊盘做电容贴电源脚旋正/晶振贴 XI-XO/串联电阻居中顺向/上拉电阻列队 + 自动裁掉大空板 + `snap-edge`/`move-group`/`align`/`ring` + 面积利用率红绿灯 `score` |
| `scripts/fast_pipeline.py` | **三速渐进编排器**：`--mode turbo`（3~6 分钟零文书直出 2D PCB）、`--mode speed`（均衡提速）、`--mode quality-upgrade`（原地无损升级 45 条全检/视觉/固件/5 件套） |
| `scripts/sch_builder.py` | 零手写 JS 原理图编译器（`place --page-index N` 批量预取立创库 + **多页自动新建图纸** + 超长型号短名净化 + A3 红框；`wire --no-zones --stub-len/--power-len/--gnd-len` 正交实线/可调线长/电源地/短标/NC + 原生 ERC；**`move-group --group/--refs/--pins-out` 按功能区整块批量平移并刷新引脚坐标**；**`adjust-wire` 实时伸缩指定网络引线长短并联动标签/电源旗**；**`draw-zones` 视觉确认后自动画蓝框与标题**） |
| `scripts/sch_placer.py` | **弱模型防心算原理图摆件与自动分页引擎**：`auto` 按真实 `pins.json` 符号外框自动推开拥挤件+引脚对齐+10 格吸附；`align`/`distribute` 对齐/等距分布；**`split-pages` 在器件 `>48` 颗时自动按功能区拆多张 A3 图纸并生成跨页同名网络标** |
| `scripts/sch_autofix.py` | 0.2 秒原理图离线体检与自动修复（`--auto-fit` 自动把器件吸附 10 格、撑大蓝框防越界、自动升 A3） |
| `scripts/pcb_builder.py` | 零手写 JS PCB 编译器（`layout` 同步网表/板框/定位孔 `MH1~MH4`/摆件/模块角标，支持 **`--layers 4/6`** 自动切换多层叠构；`apply-route` 写入走线/过孔/表层与 **`Inner1(L15)=GND` + `Inner2(L16)=PWR` 内电层避天线覆铜** + **`auto_silkscreen` 自动避焊盘位号** + 原生 DRC） |
| `scripts/pcb_router.py` | 确定性 **2/4/6 层** 45° A* 路由器（去耦短回路优先、晶振顶层 0 过孔、按器件独立连接器扇出、微间距 QFN/LGA 强制向外扇出防内陷、空心模组内外双向扇出、拆线重布 + 失败自动输出 `blocker_components` 与确定性 `next_fix_cmd` 修复命令；**6 层模式自动启用工业级 3 信号层叠构 `Top / L15(GND) / L16(内层信号) / L17(+3V3电源) / L18(GND) / Bottom` + 嘉立创免费 `4 mil` 线宽与 `12/18 mil` 免费券过孔**，可选 `--microvia` 解锁 `8/14 mil` 微孔与 `6/12 mil` 盘中孔） |
| `scripts/quick_scaffold.py` / `quick_inspect.py` / `run_gate.py` | 1 秒 ESP32 脚手架起盘 / 1 秒 8 门禁体检导航 / 分阶段门禁总控（`pre-eda` / `post-sch` / `post-pcb` / `pre-delivery`） |
| `scripts/validate_esp32_rules.py` | ESP32 17 条硬规则校验（`R001~R017`：引脚/电源/CC/强电/10×10cm/自动烧录/模块 3D 尺寸） |
| `scripts/schematic_layout_checker.py` / `pcb_layout_checker.py` / `silkscreen_checker.py` / `check_jlcpcb_dfm.py` | 质量优先模式全量确定性检查器（`SCH-L01~L10`、`PCB-Q01~Q13` 含高速 SI/PI、`S001~S005` 丝印自动避让、嘉立创 DFM 总检） |
| `scripts/workflow_init.py` / `hw_impact_graph.py` / `knowledge_index.py` | `.workflow/` 初始化 / 改版 Blast Radius & ECO 图谱 / 本地 SQLite 知识索引 |
| `scripts/lcsc_lookup.py` / `module_sourcing.py` / `datasheet_extractor.py` / `silkscreen_prep.py` | 立创白名单与缺货替代 / 四平台模块溯源 / Datasheet 零幻觉抽取 / 彩色丝印预处理 |
| `scripts/firmware_gen.py` / `model_compat_bench.py` / `install_skill.py` | 官方 ESP-IDF / Arduino / PlatformIO 固件生成与编译 / 多模型实测打榜 / 一键同步 7 大 AI 平台（Antigravity/Copilot/Codex/Claude/DSH/TRAE CN/WorkBuddy） |
