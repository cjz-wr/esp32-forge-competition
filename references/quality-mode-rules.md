# ESP32-Forge 质量优先模式全量工程细则（45 条确定性规则 + 视觉自愈 + 5 件套交付）

> **何时加载本文档**：仅在 **`🏆 quality`（质量优先 · 默认推荐）** 或 **`--mode quality-upgrade`（原地升级）** 时读取并全量执行。  
> 在 **`🚀 turbo`（极速直出）** 模式下 **MUST NOT** 加载本文档，以免增加长思维链模型的合规焦虑与多余轮次。

---

## 1. 选型、自动烧录与组装形态细则

1. **ESP32 家族与小白默认免按键自动烧录**：
   - 经典 `ESP32`（无原生 USB）：强制默认 `CH340C（基础库免晶振）+ 双 NPN 三极管（SS8050 `C2149`，严禁误选 PNP `C2150`）` DTR/RTS 自动下载电路（接 `UART0` + `EN` + `GPIO0`）；`CH340C` 优先 3.3V 共轨（`VCC`+`V3` 接 `+3V3`+100nF）。
   - `ESP32-C3 / S3 / C6`（自带原生 USB-JTAG）：默认启用原生 USB-JTAG 自动下载 + `EN` RC 延时（10kΩ+100nF）+ 物理 `BOOT/RST` 救砖按键，并向纯小白提供加配 `CH340C + DTR/RTS` 独立串口防假死选项（注意真实 BOOT 脚：**C3/C6 为 `GPIO9`，S3/经典 ESP32 为 `GPIO0`**）。
2. **四平台分流零幻觉选型与主动联网优先**：
   - **板上元器件（`discrete_smt` / `discrete_hand`）**：100% 源自嘉立创官方系统库（立创商城 LCSC），通过 `scripts/lcsc_lookup.py` + `eda_bridge.py search-parts`（底层 `eda.lib_Device.batchSearchDevices({ uid: 'lcsc' })`）锁死现货 `Cxxxxxx`；严禁编造 `C` 编号、严禁调 `eda.lib_Device.search()` 抓社区伪编号 `C99xxxxxxx`、严禁手画假器件符号。
   - **外接成品模块（`module_header` / `module_solder`）**：以淘宝、京东、拼多多为主检索渠道（立创商城作备选），PCB 上落为「立创标准排母/排针 + 实体模块 3D 投影占位框（`R017`/`PCB-Q09`）」。
   - **主动联网优先 & 严禁反复追问**：常规器件与公开常见模块（`ST7789`、`SSD1306`、`AHT20/DHT11`、`MH-Sensor`、`WS2812B`、`SG90` 等）MUST 优先联网检索 + `references/module_footprints.json` 自主核实并记入 `.workflow/decision.md`；仅冷门/定制模块查无准确线序或尺寸时才转 `WAIT_USER` 附商品链接请用户核实。
3. **五种组装形态**：`module_only`（纯模块插接/直焊）、`discrete_hand`（手焊 0805/SOP）、`discrete_smt`（嘉立创 SMT 基础库）、`hybrid`（逐块混搭）、`auto`（AI 推荐首选或多方案对比）。
4. **免费打样窗口（`R015`）**：默认优先 **`≤ 100×100mm`**（推荐 `≤ 99×99mm` 预留 1mm 公差）2 层板免费打样窗口；确需大板须经用户确认并设 `free_prototype_eligible: false`。

---

## 2. 原理图正规化硬规范（`SCH-L01 ~ SCH-L10`，0 Error / 0 Warning）

- **标准红框图纸、多页自动分图与标题栏避让（`SCH-L05`）**：MUST 使用嘉立创标准红色图框与右下角标题栏（单页 ≥10 颗器件升级标准 A3 `Drawing-Symbol_A3` `1655×1170`；**当器件总计 > 48 颗时严禁硬塞单页，MUST 先运行 `scripts/sch_placer.py split-pages --max-per-page 45` 自动按功能区切多页并生成跨页同名网络标，再用 `sch_builder.py place --page-index 1 / 2 / ...` 自动新建多张 A3 图纸**），`modifySchematicPageTitleBlock` 设 `showValue: false` 避重影；整体左→右信号流，避开右下角标题栏区。
- **模块化细实线分框严禁虚线与互叠（`SCH-L03`）**：≥4 颗器件时用 `SCH_PrimitiveRectangle`（细实线 `lineType=0`、`lineWidth=1`、透明填充 `'none'`，**严禁虚线框**）与标题文本分区，所有分框与左下角说明框严格互不重叠（留 ≥20~30 格走廊间隙）；关键接口旁标电压/线序警示。
- **反碎片化直连与电源/地符号铁律（`SCH-L04 / L09 / L10`）**：
  - 同组局部电路（LDO+电容、EN RC+按键、R+LED、排母+上拉、自动烧录三极管+基极电阻、USB+CC/ESD）MUST 用正交实线直接连通，严禁拆成满屏孤立短线头只靠网标隔空连接；跨区总线标签短引线固定 `20~30` 格；
  - `GND` 100% 禁止纯文本冒充，MUST 接朝下标准地符号（`createNetFlag('Ground', ...)`，`rot=0`）；电源接朝上标准电源符号（`rot=0`），严禁倒置（`rot=180`）。
- **10 格对齐、器件最小间距与禁 4 线十字（`SCH-L01 / L02 / L07 / L08`）**：
  - 器件对齐 10 格标准网格（可用 `scripts/sch_autofix.py --auto-fit` 自动吸附 10 格并撑大蓝框）；相邻器件本体净距硬底线 `≥ 10` 单位、推荐 `≥ 20` 单位；100% 正交导线、禁斜线、禁穿器件本体、禁 4 线 `+` 十字交叉（拆错位 T 型）；未用引脚用 `pinObj.setState_NoConnected(true); await pinObj.done()` 安全标 `NC`（严禁调 `sch_PrimitivePin.modify`）。
- **门禁脚本**：运行 `scripts/schematic_layout_checker.py --strict-zoning` 达 **0 Error / 0 Warning** + `eda.sch_Document.checkComponentOverlaps()` 为 `[]` + 原生 **ERC = 0**。

---

## 3. PCB 工程布局、间距与高速 SI/PI 硬门禁（`PCB-Q01 ~ PCB-Q13` + `S001 ~ S005`）

- **RF 天线净空与边界 GND 缝合（`PCB-Q02`）**：ESP32 板载天线伸出板边或置于无铜净空区（`Y > antenna_keepout_y`），禁器件/过孔/铺铜侵入；紧邻净空边界布 GND 缝合过孔阵。
- **45° 钝角走线、去耦优先与主电源加粗（`PCB-Q01 / Q03 / Q07 / Q08`）**：
  - 全板铜箔拐角 MUST 为 135°（45° 倒角）或圆弧，0 直角/锐角；去耦电容紧贴 IC 电源脚；主 5V/3.3V 干线宽 ≥15~20mil（`pcb_router.py` 默认 `20mil`）；导线与过孔距板边 ≥12mil（0.3mm）；贴片阻容 LED 优先 `0°/90°` 正放避 `180°` 倒置。
- **插件模块 3D 物理体型投影避让（`R017` + `PCB-Q09`）**：
  - 按真实机身长×宽×偏置×朝向×排母高度在顶层丝印标占位框；严禁 4 类撞件：① 机身无意超板框；② 遮盖 2.4GHz 天线净空区；③ 压住按键/Type-C/排母/定位孔/LED；④ 双模块互撞（留 ≥0.5mm 间隙）。8.5mm 排母抬高下方可放 ≤1.8mm 矮贴片，贴板直焊下方禁放任何器件。
- **PCB 元件间距 DFM 硬限制（`PCB-Q10`）**：
  - 同面封装零重叠（`gap < 0` 拦截）；
  - `SMD ↔ SMD`：SMT 硬底线 `≥ 0.30 mm`（推荐 `0.50 mm`），手焊硬底线 `≥ 0.80 mm`（推荐 `1.20 mm`）；
  - IC/模组/高大件/按键/接口周边：SMT `≥ 0.50 mm`（推荐 `1.00 mm`），手焊 `≥ 1.00 mm`（推荐 `1.50 mm`）；
  - M2.5 定位孔（`MH1~MH4`）周边半径 `≥ 3.0 mm`（`118 mil`）禁放器件；非靠边贴片距板边 `≥ 0.50 mm`（推荐 `1.00 mm`）。
- **多层 / BGA / 高速板专属 SI/PI 硬门禁（`PCB-Q11 ~ PCB-Q13`）**：
  - **`PCB-Q11`**：严禁信号线割裂内层 GND 参考地平面（如 `Inner1`/`Inner4`）与大面积孤立死铜；
  - **`PCB-Q12`**：BGA/DDR 高速器件需审查去耦电容密度/距离及大电流电源平面/干线宽度；
  - **`PCB-Q13`**：晶振回路最短路径/0 过孔/下方禁布 + DDR/USB/ETH 高速差分对偏斜（≤0.25mm）+ 50Ω RF 微带线检查；同步审查 `eda_bridge.py audit-live` 返回的实时 `siPiAudit`，对裸片 BGA/LPDDR 未完成原厂逐脚审图时必须如实标注风险分级。
- **丝印防重叠与完整功能标注强制门禁（`S001 ~ S005` + 量产丝印标注标准）**：
  - **四类必标功能丝印（禁止只留冷冰冰的 `U1/J1/SW1` 位号！）**：① **板名与版本号**（如 `ESP32-S3-Hub v1.0`，顶层空位或底层丝印 Layer 4；注意嘉立创 EDA 对底层丝印会自动按底面正读排布，`mirror` 必须保持 `false`，严禁重复镜像）；② **全部排针/端子/电源/电池/喇叭座逐脚丝印**（`3V3/5V/GND/SCK/MOSI/TX/RX/+/-` 贴靠对应焊盘板内侧对齐，一眼可读防反插）；③ **对外接口/按键/拨动开关/状态灯功能丝印**（`USB-C 5V / RST / BOOT / PWR / TF CARD / LCD FPC / SPK / BAT / CHG / FULL`）；④ **清晰可辨的位号丝印**（可在 `circuit.json` 中通过 `"board_title"` 与 `"silkscreen_labels": {"SW1": "RST", ...}` 精确指定，缺省由 `scripts/pcb_silkscreen.py` 按真实网络自动推断并在 5mil 2D 位图上零重叠落位）。
  - **防重叠硬门禁（`S001 ~ S005`）**：经 `scripts/pcb_silkscreen.py` + `scripts/silkscreen_checker.py` 达成 0 丝印互叠、0 压焊盘/过孔/元件本体/白框、0 超板框、正放（0°/90°，禁 180° 倒置）、字高 ≥22mil（推荐 26~36mil）/ 线宽 ≥4.5mil（推荐 5~6mil）。
- **门禁脚本**：运行 `scripts/pcb_layout_checker.py` + `scripts/check_jlcpcb_dfm.py` + `scripts/silkscreen_checker.py` 达 **0 Error / 0 Warning**，原生 **DRC = 0 & 飞线 = 0**。

---

## 4. 👁️ 摆件优先 · 三阶段多模态视觉自愈闭环（Placement-First Visual Law）

> **最高原则：「七分摆件，三分连线」—— 视觉检查元件摆放才是画板最核心的一步！**  
> 只要原理图与 PCB 的**元件位置、朝向、间距、对齐、分组**在视觉上摆得像量产成品，后面的确定性布线几乎 100% 一次通；反之如果摆件凑合，再强的路由器也画不出好板。

1. **阶段 A · 原理图「先放元件按功能批量调好 → 再连线/调线长 → 最后自动画边框」（切 PCB 前必过！）**：
   - **Step A1（纯放件 + 零导线摆件视觉校验 + 按功能批量移动）**：先跑 `sch_builder.py place`（自动精简超长立创型号字）→ `sch_placer.py auto`（按真实 `pins.json` 消碰对齐）→ **`eda_bridge.py audit-live --kind sch --stage place`**（自动跳过 ERC 防弱模型惊慌，导出 4 张高清区域图 `sch_tile_*.png`）：
     - ① 逐区检查各**功能分组**（供电/充电/保护/主控/外设）的相对位置、左→右信号流、器件对齐与疏密；
     - ② 发现某功能区偏了/挤了，直接用 **`sch_builder.py move-group --blueprint sch_blueprint.json --group "<功能名>" --dx ... --dy ... --pins-out pins.json`** 秒级整块平移并顺手刷新 `pins.json`（无导线 0 扯线、快 3 倍！）；
   - **Step A2（定稿连线 + 导线长短可调）**：摆件视觉完全满意后，执行 **`sch_builder.py wire --no-zones`**（支持 `--stub-len` / `--power-len` / `--gnd-len` 与单条 `len` 覆盖）并跑 `audit-live --kind sch` 确认 `ERC=0`；若某根引线过短（文字压器件）或过长（戳隔壁），用 **`sch_builder.py adjust-wire --net <网名> --delta <+/-mil>`** 实时伸缩导线并同步挪动网络标/电源旗！
   - **Step A3（最后严丝合缝自动画边框 + 视觉零越框批量移件闭环）**：执行 **`sch_builder.py draw-zones --blueprint sch_blueprint.json --session <UUID>`**（内置嘉立创官方 `getPrimitivesBBox()` 真实外壳包围盒 + 全连通 BFS 追线 + `70` 格顶部标题净空），然后跑 `audit-live --kind sch` **逐页视觉审查 `schematic_page_1..N.png` 与 `zone_overflows` 诊断**：
     - ① 核查是否有任何元件本体、多段导线或 GND/电源旗标超出蓝色分区框；
     - ② 核查是否有左上角 `+3V3`/`+5V` 电源旗标压住蓝色中文分区标题；
     - ③ **一旦视觉发现任何越框或压标题（或 `zone_overflows != []`），严禁推倒重画原理图！** 直接执行 1 轮 3 秒原子批量移件（连同导线与旗标整体平移、保持 `ERC=0`）并重套蓝框：
       `python <S>/scripts/sch_builder.py move-group --blueprint hardware/pages/page_N.json --zone "<分区名>"`（或 `--refs <U1,SW1,...>`）`--dx <X> --dy <Y> --session <UUID> --pins-out hardware/pages/pins_N.json` → `python <S>/scripts/sch_builder.py draw-zones --blueprint hardware/pages/page_N.json --session <UUID>`（最多 1 轮，约 +25~35 秒），确认零越框后再切 PCB！
2. **阶段 B · PCB 布线前摆件视觉硬闸门（连线前 MUST 先把件摆好！）**：
   - 运行 `pcb_builder.py layout` 后、**调用 `pcb_router.py` 之前**，MUST 先跑 `eda_bridge.py audit-live --kind pcb --stage layout` 生成 `pcb_layout_preview.png` + `pcb_layout_2d.png` + **4 张高清象限放大图 `pcb_layout_zoom_tl/tr/bl/br.png`**，**逐象限盯紧每一颗元件的摆放**：
   - ① **物理接口与人机朝向**：USB-C / 电池座 / 开关 / 按键 / 排母 / SD 卡等 100% 贴齐板边且插口/拨柄朝向板外，严禁开口对着板内或被旁件挡手；
   - ② **实体零碰撞与安全留白**：严禁阻容塞进连接器/开关金属壳体内，严禁焊盘/器件外框相碰，M2.5 定位孔（`MH1~MH4`）周边 ≥3mm 无器件；
   - ③ **电气就近与飞线顺直**：去耦电容紧贴 IC 电源脚、晶振紧贴主控、限流电阻紧贴 LED、功率链单向顺流、飞线短直不长距离乱交叉；
   - ④ **阵列表现与板框紧凑**：LED/阻容阵列行列对齐、极性方向一致、板框饱满无超大死空白、天线净空区干净无器件。
   - **3 秒快调闭环**：只要有任何一颗元件看着别扭（含隔离副边混放、接口偏位或拥堵），立刻用 `pcb_placer.py move-group` / 改 `pcb_blueprint.json` 并直接跑 **`pcb_builder.py layout --skip-import`**（跳过网表重导，仅需 ~3 秒，**严禁在手动微调后再跑 `pcb_placer.py auto` 把刚调好的坐标吸回覆盖！**）+ 重拍 `--stage layout`，**迭代 1~3 轮直到摆件视觉无可挑剔，才允许运行 `pcb_router.py` 连线！**
3. **阶段 C · PCB 布线后双图 + 4 象限视觉终审（交付前必过！）**：
   - 跑完 `pcb_router.py` + `pcb_builder.py apply-route` 后，MUST 跑 `eda_bridge.py audit-live --kind pcb --stage routed` 查看 `pcb_preview.png` + `pcb_2d_preview.png` + **4 张 `pcb_2d_zoom_tl/tr/bl/br.png`**：
   - ① **位号与功能丝印双清零检查**：所有位号与功能标注在板框内、正放（禁 180° 倒置）、零压焊盘/过孔/器件外框/互叠；
   - ② 全板 45° 走线流畅无锐角/死铜孤岛，电源线加粗，天线净空与边界 GND 缝合孔清晰；
   - ③ **功能标注齐全核验**：逐一确认板名版本号、全部排针/端子逐脚引脚名（`3V3/GND/SCK/...`）、电源/电池/喇叭极性（`+/-`）、接口与按键功能标（`USB-C 5V / RST / BOOT / PWR / TF CARD`）清晰无遗漏、无裁切；如发现漏标或局部遮挡，直接补写 `pcb_blueprint.json` 的 `silkscreen_labels` 后跑 3 秒 `python <S>/scripts/pcb_silkscreen.py fix --session <UUID>` 即刻修复。
   - 检出瑕疵即改 `pcb_blueprint.json` 并重跑直至整洁（纯文本无视觉模型导出截图后提示用户复核）。

---

## 5. 文档严格分离、按需固件代码与 5 件套硬件交付包

- **工作流文档仅放 `.workflow/`**：`readme/`、`plan/`、`AGENTS.md`、`tree.md`、`decision.md`；Bootstrap 初始化运行 `scripts/workflow_init.py` + `scripts/knowledge_index.py full-index`，每逻辑单元提交前运行 `incremental-sync` 并做 Conventional Commit。
- **💻 固件代码按需询问（Hardware-First · 默认不自动生成！）**：
  - 本 Skill 以**高质量硬件画板**为核心，**严禁在用户未要求代码时擅自写固件或伪造 `firmware/include/board_pins.h`**；
  - 仅当用户在开场或硬件交付后明确表示需要代码时，才运行 `scripts/firmware_gen.py` 从 `spec/pinmap.json` 生成 `board_pins.h`、Bring-up 自检与业务工程（官方 `ESP-IDF` 首选，`Arduino IDE` / `PlatformIO` 可选），并在 `run_gate.py --stage pre-delivery` 时加 `--with-firmware` 校验。
- **面向用户的 5 件套交付文档仅放 `docs/`（跟随用户语言）**：
  1. `docs/final-report.md` — 最终决策对比、Mermaid 架构与供电树、三轨验收凭证与引脚总表；
  2. `docs/procurement-list.md` — 分平台采购清单（立创商城 `Cxxxxxx` 板上件 + 淘宝/京东/拼多多成品模块/辅材 + 总预算）；
  3. `docs/jlcpcb-order-guide.md` — 嘉立创 10×10cm 免费打样（2 层 / 4 层）与 SMT 基础库下单抄作业指南；
  4. `docs/bringup-flashing-guide.md` — 首测分段通电验板（及如选配固件时的烧录排错）手册；
  5. `docs/user-manual.md` — 产品使用说明书（丝印对照、装配指南、开机操作、安全注意事项与规格总表）。
- **制造包一键导出**：运行 `python scripts/eda_bridge.py export-mfg --session <UUID> --out-dir hardware/manufacturing --name <ProjectName>` 一步导出 `Gerber.zip`、`BOM_LCSC.csv`、`PickAndPlace.csv` 与 `.epro2` 工程备份。
