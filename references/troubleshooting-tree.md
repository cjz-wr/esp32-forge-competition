# ESP32-Forge 实战故障与硬件避坑树型速查手册 (v1.7.4)

> **定位**：汇总嘉立创 EDA 专业版（JLCEDA Pro）官方文档/社区实操经验 + 工业 4 层板（ESP32 / W5500 / 隔离 RS485 / 24V Buck / Type-C）硬件工程师避坑清单 + 实机测试排雷沉淀。
> **秒查命令**：AI 遇到任何 ERC / DRC 报错或硬件疑问，**严禁手写 5~6 个试探脚本盲猜**，直接 0.05 秒查树：
> ```bash
> python <S>/scripts/troubleshoot_tree.py tree
> python <S>/scripts/troubleshoot_tree.py query --code SHOWDANDLING FLAGTONET
> python <S>/scripts/troubleshoot_tree.py diagnose --report hardware/reports/live_sch_audit.json
> ```

---

## 总索引树（5 大分支，按阶段秒定位）

```text
ESP32-Forge 决策树
├── [0] BOOT    启动 / 无头会话 / 建工程 / 立创选型
│   ├── BOOT-01  createProject returned undefined (无头会话刚启未就绪/重名)
│   ├── BOOT-02  Session hijacked / 串台写错用户的 GUI 工程
│   ├── BOOT-03  LCSC C 号缺失 / 搜到社区伪编号 C99xxxxxx
│   └── BOOT-04  查芯片引脚翻 PDF 太慢 / 引脚号与立创符号不符
├── [1] SCH-ERC 嘉立创专业版原理图 ERC 报错决策树
│   ├── SCH-ERC-01  SHOWDANDLING (导线端点悬空 / 匿名网络 $1Nxx / 移动后未刷新 pins)
│   ├── SCH-ERC-02  FLAGTONET (电源旗/地旗未挂到导线或引脚上)
│   ├── SCH-ERC-03  GLOBALNETSHORTED (跨网短路 / 导线穿芯片引脚列)
│   ├── SCH-ERC-04  OBJECTOUTSIDESHEET (器件/电源旗/导线越出红框)
│   ├── SCH-ERC-05  UNCONNECTED / SINGLE_PIN (悬空未接脚 / 单端孤立网)
│   ├── SCH-ERC-06  ATTRMATCHCODE (位号前缀与器件库属性提示 / 多页重号)
│   └── SCH-ERC-07  MULTISHEET_PNG_ZIP (多页原理图导出的其实是 ZIP)
├── [2] PCB-LAY PCB 摆件与紧凑缩板决策树
│   ├── PCB-LAY-01  BOARD_TOO_SPARSE (AI 把 PCB 画太大，元件占比 < 25%)
│   ├── PCB-LAY-02  body_overlaps != [] (器件真实外框撞件)
│   ├── PCB-LAY-03  USB-C / RJ45 / 开关缩进板内或开口朝内
│   ├── PCB-LAY-04  去耦电容/晶振/串联电阻离引脚太远导致反复微调
│   └── PCB-LAY-05  定位孔 MH1~MH4 撞件或被排成板中央一字线
├── [3] PCB-DRC 嘉立创专业版 PCB 布线与 DRC 决策树
│   ├── PCB-DRC-01  UNROUTED / 飞线残留 (细间距 W5500/Type-C 堵死)
│   ├── PCB-DRC-02  CLEARANCE / 导线或焊盘到覆铜/板边间距报错
│   ├── PCB-DRC-03  ANNULAR_RING / HOLE_TO_HOLE (过孔孔环过小/Type-C 槽孔)
│   ├── PCB-DRC-04  PAD_TO_INTERNAL_PLANE (4层内电层隔离/孤岛/割裂)
│   ├── PCB-DRC-05  SILK_TO_PAD / 丝印压焊盘/压白框/字符重叠/倒立字
│   └── PCB-DRC-06  NETLIST ERROR / 原理图与PCB元件 Unique ID 失配（弹窗移除/增加同名元件）
└── [4] HW-SIGN 投板前硬件电路“致命雷”速查树（实物一次性点亮把关）
    ├── HW-SIGN-01  24V→5V Buck (TPS54302/MP1584 浪涌/热回路/分压)
    ├── HW-SIGN-02  隔离 RS485 (B0505S + CA-IS3082WX 隔离带/终端/TVS)
    ├── HW-SIGN-03  W5500 + HR911105A 百兆以太网 (TOCAP/PMODE/晶振/差分)
    ├── HW-SIGN-04  ESP32-S3/C3 射频天线净空 / Strapping / 自动烧录 / 掉电重启
    └── HW-SIGN-05  锂电充保 & 555 (TP4056 + DW01A/FS8205A + 低压 TLC555)
```

---

## [0] BOOT 启动与选型排查

| 节点 | 报错特征 / 症状 | 根因 | 确定性 1 步修法 |
| :--- | :--- | :--- | :--- |
| **BOOT-01** | `createProject returned undefined` | 新启 `--headless true` 窗口 2 秒内云端登录态尚未就绪，或工程名含 `_` / 与云端重名 | 直接用 `eda_bridge.py create-project --new-session --name "<ASCII名>"`（已内置 2s 预热 + 4 轮 1.5s 退避 + 自动去重） |
| **BOOT-02** | 改到用户正在 GUI 查看的其他工程 | 直接复用了 `session-list` 第 0 个 GUI 会话 | 绿地新建一律加 `--new-session`；改旧工程用 `eda_bridge.py session-bind --match "<项目名>"` |
| **BOOT-03** | 器件放置失败 / 抓到 `C99xxxxxxx` | `eda.lib_Device.search()` 返回了社区伪库或已下架料号 | 优先 `parts_cache.py search` / `netlist_to_board.py catalog`；新料走 `eda_bridge.py search-parts`（强制 `uid:'lcsc'` + 短词 `"数值 耐压 封装 basic"`） |
| **BOOT-04** | 上网搜 PDF 耗时 2~3 分钟 / 脚号对不上 | 不同厂商 PDF 引脚编号与立创实际符号常差 1 位 | 先跑 `eda_bridge.py inspect-parts --parts <C号>` 1.3 秒直抽立创真实 `(pinNumber, pinName)` + `footprint_mm`；`needs_datasheet=false` 时直接跳过搜 PDF |

---

## [1] SCH-ERC 嘉立创专业版原理图 ERC 决策树

| 节点 | 原生 ERC 规则码 / 症状 | 精确根因（嘉立创专业版实测） | 确定性 1 步修法 |
| :--- | :--- | :--- | :--- |
| **SCH-ERC-01** | **`SHOWDANDLING`**（匿名网 `$1Nxx`/`$2Nxx` 悬空） | ① 用 `reposition`/`move-group` 挪动元件后**未用最新 `--pins-out` 的 `pins.json` 重连**，导致导线端点落在旧坐标上；② 某器件引脚名/脚号在 `circuit.json` 写错（如 `C165948` 壳体脚实为 `1..4` 非 `EH1..EH4`）；③ 两点线未吸附到 10-mil 格 | 1) 跑 `sch_builder.py reposition --blueprint <page.json> --page-index N --pins-out pins_N.json` 同步最新实时引脚坐标；<br>2) 检查 `wire` 输出的 `unresolved` 列表并修正脚号；<br>3) 用最新 `pins_N.json` 重跑 `sch_builder.py wire --no-zones --auto-nc` |
| **SCH-ERC-02** | **`FLAGTONET`**（`GND($2I44)` / `+3V3($2I77)`） | ① 多脚大芯片（如 48 脚 `W5500` / `ESP32-S3`）同侧多个分散 GND/电源簇堆叠 `Ground` 符号互相碰线（`v1.7.4` `sch_builder.py` 已改用短 20-mil `NetLabel` 彻底根治）；② 挪件后未清旧线或用了过期的 `pins.json` 导致电源旗/地旗落空 | 直接用最新 `pins_N.json` 重跑 `sch_builder.py wire --no-zones --auto-nc`；若已连线后需微调位置，**严禁手写 `compact_layout.py` 或重拆页**，改用 3 秒视觉批量移件 `sch_builder.py move-group --refs ... --dx/--dy --pins-out pins_N.json` |
| **SCH-ERC-03** | **`GLOBALNETSHORTED`**（两不同网络短接） | ① 直线连线直接横穿了 IC/接插件的一整列引脚（把中间 `NC` 或其它信号脚串连短路）；② 同一根导线上贴了 2 个不同网络名（如 `AGND` 和 `DGND` 混贴，应用 0Ω 电阻或短接符隔离） | 禁止手绘跨越 IC 引脚列的直线；使用 `sch_builder.py wire`（内置 `_safe_orthogonal_wire` 避引脚列绕线 + 危险直连自动降级 `cross_labels`） |
| **SCH-ERC-04** | **`OBJECTOUTSIDESHEET`** | 器件靠图纸左边过近（大芯片 `x < 160`）导致左侧引线或电源旗出红框，或 A4 图硬塞过多器件 | 升级 A3 + `sch_placer.py auto`（`v1.7.4` 自动保留大芯片左侧 `x >= 160` 净空），若局部偏边用 `sch_builder.py move-group --refs <U*> --dx 60 --dy 0 --pins-out pins.json` 3 秒右移 |
| **SCH-ERC-05** | **`UNCONNECTED`** / 单端网络 | ① 芯片闲置引脚未标非连接标志（No Connect）；② 多页原理图跨页网络名拼写不一致（如 `ETH_RST` vs `W5500_RST`）；③ 网络名含中文/空格（专业版仅允许 ASCII 字母/数字/下划线） | 闲置脚跑 `sch_builder.py wire --auto-nc` 一键标 `NC`；跨页网核对 ASCII 精确一致 |
| **SCH-ERC-06** | **`ATTRMATCHCODE`** / **`NETOBJECTONGRID`** | ① 位号前缀与器件库默认属性不同（`ATTRMATCHCODE`）；② 0603 LED 等立创符号引脚自带半格点坐标触发 `NETOBJECTONGRID` 提示；③ 跨页位号重复 | 只要 `electricalErcPassed: true`（仅剩 `ATTRMATCHCODE` / `NETOBJECTONGRID` 提示且无 error），**直接放行进 PCB 严禁返工**；新建器件保持标准短位号（`U/R/C/L/D/LED/J/JP/SW/Y`） |
| **SCH-ERC-07** | 原理图 PNG 打不开 / 报非图片 | 多页原理图（≥2 页）下 `getPngFile()` 返回的是 ZIP 压缩包（`PK\x03\x04`） | 始终用 `eda_bridge.py audit-live --kind sch`（已自动识别 ZIP 并解出 `schematic_page_1..N.png`） |
| **SCH-ERC-08** | 移动原理图元件后导线拉扯短路 / 幽灵线删不干净 | ① 嵌套数组 `create([[x1,y1,x2,y2]])` 会生成 `getAll()` 查不到的幽灵线；② 带线移件会触发橡皮筋拉扯并遗留旧 `NetFlag` | **先删后移再连**：用 `sch_builder.py`（`v1.8.9+` 已内置 `getAllPrimitiveId()` 全清 + 一维平铺 `create([x1,y1,x2,y2])` + 同页防卡死）；整页精修走 `reposition --clear-wires`（先删线→批移/转→一次性 `wire` 重连→`draw-zones`），3~10 秒零短路收工 |
| **SCH-ERC-09** | `openDocument` / `waitForDocumentReady` 卡死超时，或截图 10KB 白屏 | 对已激活标签页重复 `openDocument` / 无上限 `waitForDocumentReady` 会永久挂起；后台窗口 `getCurrentRenderedAreaImage()` 易出白屏 | 切页前先判 `getCurrentDocumentInfo()` 同页跳过 + `1.5s` `Promise.race` 限流；原理图截图优先调用 `eda.sch_Document.renderRegion({ schematicName, pageName, region, width: 2400, height: 1500, format: 'png' })`（`eda_bridge.py` 已内置，1.5s 直出高清 PNG） |

---

## [2] PCB-LAY PCB 摆件与紧凑缩板决策树

| 节点 | 症状 / 指标 | 根因 | 确定性 1 步修法 |
| :--- | :--- | :--- | :--- |
| **PCB-LAY-01** | **`BOARD_TOO_SPARSE`**（占地率 `<25%`，板子又大又空） | AI 开局拍脑袋写死 `90×70mm` / `100×80mm` 大板框，未按器件实际面积反算 | 省略 `width_mm/height_mm`；`layout` 拿到真实 `pcb_pads.json` 后跑 **`pcb_placer.py auto --shrink-wrap`**（自动缩到 2 层 `35~50%`、4 层 `45~62%` 紧凑比例） |
| **PCB-LAY-02** | `body_overlaps != []` | 估算封装与立创真实焊盘外框有偏差 | 跑 `pcb_placer.py auto --blueprint pcb_blueprint.json --pads pcb_pads.json` + `pcb_builder.py layout --skip-import`（3 秒刷新） |
| **PCB-LAY-03** | 接口缩进板内 / 开口朝板内 | 未用真实 `pad_bbox_mil` 贴齐板边或旋转角未朝外 | `pcb_placer.py snap-edge --ref J1 --edge bottom --overhang-mm 0.6 --rot 0` |
| **PCB-LAY-04** | 电容离电源脚太远 / 电阻散乱导致微调 4~5 轮 | 大模型手算毫米坐标而非输出语义角色 | 在 `circuit.json` 标 `role`（`decouple/crystal/series/guard/pull_array/power_loop`）+ 跑 **`pcb_placer.py auto`**（Pin-Aware 读真实焊盘一步吸附） |
| **PCB-LAY-05** | 定位孔 `MH1~MH4` 排成一字或挡件 | 手工覆写了 `mounting_holes` | 信任自动生成的 4 角 `mh_inset=140mil` 定位孔；`pcb_placer.py auto` 自动避开螺丝帽禁区 |
| **PCB-LAY-06** | 连接器 PTH 固定槽孔贴板边（`< 0.5mm` 破孔风险）或改板框无效 | ① 未在布线前检查焊盘/槽孔到板边距离；② 误用 `pcb_PrimitiveLine` 画 Layer 11 板框；③ `importChanges` 将未匹配 UUID 的元件踢到板外 | ① **布线前**审计全板焊盘/槽孔距板边推荐 `≥ 1.0 mm`（严禁 `< 0.5 mm`，仅接口金属前唇探出）；② Layer 11 板框必须用 `eda.pcb_PrimitivePolyline.create('', 11, polygon, 10, false)`；③ `importChanges` 前先快照元件坐标与丝印，若被踢出立即自动归位 |

---

## [3] PCB-DRC 嘉立创专业版 PCB 布线与 DRC 决策树

| 节点 | DRC 报错 / 症状 | 精确根因 | 确定性 1 步修法 |
| :--- | :--- | :--- | :--- |
| **PCB-DRC-01** | **`UNROUTED`** / 飞线残留 | 细间距器件（如 0.5mm LQFP-48 `W5500` 或 16P Type-C）或大模组（ESP32-WROOM）底排引脚被 Top 层横线封死；或 2 层板通道不足 | **严禁手写 `_stitch*.py` 或 PowerShell `foreach` 循环暴力穷举！** ① 若 98% 已通仅剩 **1~4 根飞线**，直接看 `congestion_diagnosis` 的 `blocking_nets` 与 `nearest_free_via_mil`，跑 **1 秒 AI 手术刀局部补线**：`pcb_router.py --pads-json hardware/pcb_pads.json --patch-plan hardware/route_plan.json --rip-nets <挡路网> --prioritize-nets <未通网> --waypoints "<未通网>:<x_mil>,<y_mil>,L2" --out hardware/route_plan.json`（保留 98% 已通铜皮，只拆重布局部并 100% 过 DRC 碰撞检测）；② 若仍拥堵则用 `pcb_placer.py move-group` 挪开挡路小件 3mm + `forge_run.py --stage reroute`（或复杂板升级 4/6 层） |
| **PCB-DRC-02** | **`CLEARANCE`**（导线/焊盘到覆铜或板边间距） | 走线距板边 `< 0.3mm`；或修改走线后未重建覆铜；或 Type-C 壳体槽孔未留 Keepout | ① 走线离板边 ≥ 0.4mm；② 重新跑 `apply-route`（自动重建覆铜）；③ Type-C 槽孔保留 Keepout 禁布区 |
| **PCB-DRC-03** | **`ANNULAR_RING`** / **`HOLE_TO_HOLE`** | 过孔孔环 `< 6mil`（0.15mm）或过孔贴通孔太近（`< 0.2mm`）；Type-C 槽孔环宽天然偏窄 | 统一用安全过孔 `外径 24mil / 内径 12mil`（0.6/0.3mm），避开 Type-C 壳体槽孔区 |
| **PCB-DRC-04** | **`PAD_TO_INTERNAL_PLANE`** / 内电层孤岛（4层板） | 信号线误打入内层切割了 `Inner1(GND)`，或通孔太密切出孤岛 | 严禁在内层 `L15/L16` 走普通信号线；保持 `Inner1=整面 GND`、`Inner2=整面主电源`，修改后重建内电层 |
| **PCB-DRC-05** | **`SILK_TO_PAD`** / 丝印压焊盘/白框/重叠/倒立 | 默认丝印盖在焊盘/器件白框下，或字号太大放不下原地摆烂 | 直接运行 **`python scripts/pcb_silkscreen.py fix --session <UUID>`**（2D 5mil 位图避全部焊盘/过孔/安装孔/本体/白色丝印框/大字 + 仅 `0°/90°` + 阶梯缩字号 + 局部拆移重排，`apply-route` 已自动内置） |
| **PCB-DRC-06** | **`NETLIST ERROR`** / DRC 弹窗提示“移除元件 Cxx / 增加元件 Cxx” | ① **多页原理图页名含斜杠 `/`**（如 `P3_惯性/气压/湿度传感`），嘉立创专业版 `importChanges()` 会误把 `/` 当作层次化子图分隔符，给 PCB 端生成 `UNIQUE*` 假 ID，与原理图 `gge*` 永久失配（即使刚导入也会报 `Netlist Error`！）；② 或重跑 `sch_builder.py place` 重建 Unique ID 后 PCB 仍用 `--skip-import`；**切勿在 GUI 里直接点“应用修改”** | 去掉原理图页名里的 `/`（`sch_placer.py`/`sch_builder.py`/`pcb_builder.py` 已内置自动清洗为 `_`），然后跑 **`python scripts/forge_run.py --stage reroute --project . --session <UUID>`**（自动同步真实 `gge*` Unique ID 并按 `pcb_blueprint.json` 精准归位，不重跑自动摆件，一次清零 `DRC = 0`） |

---

## [4] HW-SIGN 投板前硬件电路“致命雷”速查树

| 节点 | 模块 | 必查红线（漏 1 条就可能炸板或不通！） |
| :--- | :--- | :--- |
| **HW-SIGN-01** | **24V→5V Buck (`TPS54302`/`MP1584`)** | ① 输入端必配 TVS（`SMBJ24A`）+ 防反接（`SS54`）+ `10uF/50V` 耐压电容；② `TPS54302` 5V 分压必须 `100k + 13.3k`（`C25952`，精准 `5.08V`，禁止用 15k）；③ VIN 瓷片紧贴芯片脚、SW 铜皮尽量小、FB 走线远离电感 |
| **HW-SIGN-02** | **隔离 RS485 (`B0505S`+`CA-IS3082WX`)** | ① `GND` 与 `ISO_GND` 之间物理隔离带 ≥ 2~4mm，**绝对零铜皮/信号跨接**；② 终端 120Ω 用官方库实测 2P 排针（`C492401`）跳线帽投切；③ 总线 A/B 入口配非对称 TVS `PSM712 (C2905652)`；④ 隔离 5V 侧预留去耦 `10uF+100nF` |
| **HW-SIGN-03** | **W5500 + HR911105A 百兆网** | ① `Pin 20 (TOCAP)` 接 **`4.7uF` 到 GND**（严禁直短 GND！）；② `Pin 29` 必接 `GND`；③ `PMODE[2:0] (Pin 43/44/45)` 上拉 `3V3` 开全双工自协商；④ `Pin 10 (EXRES1)` 接 `12.4k 1%`（`C22865`）到 GND；⑤ TX/RX 4 颗 `49.9Ω 1%`（`C160046`）；⑥ 25MHz 晶振紧贴 `Pin 30/31`，TX/RX 差分短直并行 |
| **HW-SIGN-04** | **ESP32-S3 / C3 核心** | ① 天线区全层（Top/Inner1/Inner2/Bottom）彻底禁铜净空；② `3V3` 入口紧贴 `10uF/22uF + 100nF` 防 Wi-Fi 发射瞬间掉电重启；③ Strapping 脚（S3: `GPIO0/3/45/46`；C3: `GPIO2/8/9`）不被外设误拉；④ 自动烧录三极管必选 NPN `SS8050 (C2149)`（禁选 PNP `C2150`） |
| **HW-SIGN-05** | **锂电充保 + 555 呼吸灯** | ① `TP4056` `PROG=1.2k`（1A）；② `DW01A + FS8205A` `B-/P-` 串联共漏双 MOS；③ 锂电 3.0~4.2V 必须用 CMOS 低压 `TLC555 (C6987)`（`NE555` 最低 4.5V 必失效）；④ `USB-C 16P (C165948)` 双 `5.1k` 下拉 CC1/CC2，壳体屏蔽脚真实脚号是 `1..4` |
| **HW-SIGN-06** | **ESP32-P4 裸片电源域与 0.35mm 封装禁令** | ① **优先选 1.27mm 邮票孔模组**（如 `ESP32-P4-Module`），避免直接裸画 **0.35mm 间距 QFN-104 裸片**（13.8mil 焊盘距超出 10mil 自动布线栅格）；② 若必须画 ESP32-P4 裸片：`VDD_HP_0/2/3` 为 **~1.15V 内核供电**（由 `EN_DCDC`/`FB_DCDC` 控外部 DCDC），**严禁直接接 `+3V3`（上电烧芯）**；`VDD_MIPI_DPHY` 额定 **2.25~2.75V（典型 2.5V）**，亦严禁直接接 `+3V3`；③ 4G 模块（Air780E 等）的 `U.FL` 天线座必须标注 `"near": "U8"` 且与模组同边紧贴（射频线 ≤ 10mm） |
