# ESP32-Forge：基于嘉立创 EDA CLI 的 ESP32 全链路硬件开发与增量改版 Agent Skill

[![ESP32-Forge CI](https://github.com/cjz-wr/esp32-forge-competition/actions/workflows/ci.yml/badge.svg)](https://github.com/cjz-wr/esp32-forge-competition/actions/workflows/ci.yml)

> `#嘉立创EDA AI生态热身赛`
>
> 参赛赛道：**AI Agent 赛道（Agent Skill / Workflow）**
>
> **一句话定位**：构建在 **嘉立创 EDA 专业版 CLI（`lceda-pro`）与 `.eprj3` 工程** 之上的 ESP32 垂直领域全生命周期硬件研发系统——覆盖「一句话许愿建板 → 四平台零幻觉选型 → 45 条确定性硬规则防呆（含高速/BGA SI-PI 门禁） → 三轨闭环验证（硬校验 + 原生 ERC/DRC + 多模态视觉看图） → 软硬件双图谱增量改版 ECO → PinMap 联动固件真实编译 → 5 件套小白交付文档」。

### ⚡ v2.0.0 实测核心指标速览

| 维度 | 实测战绩 | 实机证明 |
| :--- | :--- | :--- |
| **极致速度** | 4 层 60 件 PCB 全流程 **`100.8 秒`**（33.3s 45° A* 全通）；6 层 66 件复杂主板从零交付 **`7 分 06 秒`** | `examples/esp32s3_4l_compact_hmi_workbuddy/` · `examples/esp32s3_6l_handheld_deepseek_dsh/` |
| **极致经济** | DeepSeek 缓存命中率 **`98.7%`**，6 层复杂板闲时 **`¥0.30/板`** / 标准 **`¥0.61/板`**；WorkBuddy **`¥0` 免费模型**直出 4 层 `DRC=0` 制造包；严守嘉立创 **`10×10cm` 免费打样红线** | 真实账单与 `live_pcb_audit.json` (`drcCount: 0`) |
| **核心工程差异** | 零坐标编译 + 14 验证积木块；100% 确定性 45° A*（含局部细网格自愈）；原理图蓝框自动避导线/标签/他框；PCB 四边环绕均布 + 空象限自动舒展；2D 位图避让丝印 + AI 误标拦截 | 全套 **`162/162` 项自动化单元测试全绿**（~10 秒） |
| **全生态多平台** | 一键同步 **7 大主流 AI Agent 平台**（Antigravity / GitHub Copilot / OpenAI Codex / Claude Code / DeepSeek Harness / TRAE CN / WorkBuddy，64 文件/平台），为 DSH / WorkBuddy / TRAE CN 内置 5 步极速防超时护栏 | `python scripts/install_skill.py --platforms all` |

---

## 一、实机真跑视觉成果预览（CyberTank-ESP32S3 示范工程）

以下原理图与 PCB 均由本 Skill 通过 **嘉立创 EDA 专业版 CLI 实机驱动生成**（`84×60mm` 2 层板，位于嘉立创 `10×10cm` 免费打样窗口内；24 器件 + 4× M2.5 定位孔；495 条走线 / 168 处 45° 倒角 / 0 直角 / 81 过孔；**ERC = 0、DRC = 0、飞线 = 0、92/92 网表 100% 一致**；已真实导出 `Gerber.zip` / `BOM.csv` / `PickAndPlace.csv`）：

| 原理图高清实机渲染（A3 标准红框 + 中文分区标注） | PCB 高清实机渲染（84×60mm + 45° 倒角 + 模块占位框） |
| :---: | :---: |
| ![CyberTank 原理图预览](examples/cybertank_antigravity/hardware/reports/schematic_preview.png) | ![CyberTank PCB 预览](examples/cybertank_antigravity/hardware/reports/pcb_preview.png) |

> 完整实机示范产物见 [`examples/cybertank_antigravity/`](examples/cybertank_antigravity/)：含 [最终验收报告](examples/cybertank_antigravity/docs/final-report.md)、[分平台采购清单](examples/cybertank_antigravity/docs/procurement-list.md)、[嘉立创打样/SMT 指南](examples/cybertank_antigravity/docs/jlcpcb-order-guide.md)、[首测烧录手册](examples/cybertank_antigravity/docs/bringup-flashing-guide.md)、[产品使用说明书](examples/cybertank_antigravity/docs/user-manual.md) 与 [官方 ESP-IDF / PlatformIO 联动固件](examples/cybertank_antigravity/firmware/)。

### 旗舰复杂板实机压力测试（双 6 层 BGA 开源卡片电脑 · 嘉立创免费 6 层 10×10cm 工艺）

#### 1. 瑞芯微 RK3566 六层开源卡片电脑（`RK3566-Card-Computer` · v1.2 · 板载 HDMI 2.0 + Wi-Fi 5/蓝牙 5.0 + 同心圆角）

在嘉立创 EDA 专业版中端到端完成并与立创·泰山派 / 主线 Linux DTS 1:1 对齐的 **6 层高密 BGA 单板计算机**，并先后通过**两次无损增量改版（ECO）**原地加装板载 `AP6256` 双频 Wi-Fi 5/蓝牙 5.0 模组与原生 `4K@60Hz` `HDMI 2.0 Type-A` 接口，最后完成 4 页原理图视觉分区精修与全板板边 DFM 安全优化：
- **核心硬件（143 颗 LCSC 官方库器件 / 46 种实料）**：瑞芯微 `RK3566`（`FCCSP-565` 0.65mm BGA）+ 美光 2GB 32-bit `LPDDR4X`（`WFBGA-200`）+ 三星 16GB `eMMC 5.1`（`FBGA-153`）+ `TF` 双启动 + `RK809-5` & `RK860-0` 完整电源树 + `YT8531C` 千兆以太网 + `SL2.1A` 4×USB-A + `CH343P` 1.5Mbps 串口 + **板载 `AP6256` Wi-Fi 5/BT 5.0 + IPEX-1 射频座** + **板载 `HDMI-001` Type-A + 双 `ESD5304D` + `B5819W` 5V 防倒灌**。
- **双零原生验证 & DFM 全绿**：**4 页 A3 原理图视觉分区精修、原生全局 `ERC = 0`（1,549 脚与 PCB 100% 零差异对齐）且 114/114 逐脚真值断言全通过**；**`98.0 × 86.0 mm` 6 层 `JLC06161H-3313` 盘中孔 PCB（四角 `R = 3.81 mm` 与 4 颗沉金 M3 安装孔精确同心圆角、10,190 段走线、1,696 过孔、13 块含同心圆角 GND 实心覆铜、全板 143/143 颗元件焊盘与金属槽孔距板边均 `≥ 1.65 mm`，其中 `J_HDMI` 槽孔 `1.77 mm`）原生严格 `DRC = 0`（0 飞线）**，已导出完整 6 层 `Gerber.zip` / `BOM.csv` / `CPL.csv`。

| 6 层 BGA 2D 阻焊实物渲染（`98×86mm` · `R=3.81mm` 同心圆角） | Page 4 原理图视觉精修（Bank7 + Wi-Fi 5/BT 5.0 + HDMI 2.0 · `ERC=0`） |
| :---: | :---: |
| ![RK3566 2D 渲染图](examples/rk3566_card_computer/hardware/previews/pcb_2d_preview.png) | ![RK3566 原理图 Page 4](examples/rk3566_card_computer/hardware/previews/schematic_page_4.png) |

> 完整 4 张 A3 原理图、四象限 2D 放大图、原生 ERC/DRC 与等长报告、6 层 Gerber/BOM/CPL 制造包、采购清单与嘉立创免费 6 层打板指南见 [`examples/rk3566_card_computer/`](examples/rk3566_card_computer/)。

#### 2. 全志 H618 全分立 6 层 BGA 卡片电脑（`H618-Full-Discrete-SBC` · v4.0 投板前排雷验证版）

为验证本 Skill 在复杂高速多页工程、无损增量改版（ECO）与投板前工程审查上的上限，我们在嘉立创 EDA 专业版全在线模式下完成了一块 **零核心板 / 零外挂模块（仅保留 `RTL8189ES-M` Wi-Fi 模组）的全分立裸片单板计算机**：全志 `H618`（`BGA-284`）+ 美光 2GB 32-bit `LPDDR4X`（`WFBGA-200`，按主线 U-Boot `MAP_0` 精确位序映射 + `ODT_CA_A/B` 10kΩ 上拉 + `100Ω` CK 终端）+ `AXP313A`（QFN-20 PMIC + `PC9` 中断）+ `YT8531C` 千兆 PHY（补齐 `2.2uH` 片内 Buck 电感 `L_PHY` + `MDIO` 4.7kΩ 上拉 + 3.3V RGMII Strap）+ `HR911130A` RJ45 + `SL2.1A` 与 2× 双层堆叠 USB-A（共 4 口，带 `100uF` 热插拔储能）+ 双 Type-C + `W25Q128`（H618 Boot ROM 原生 `PC0~PC3`）+ TF + SPI 屏 + `NS8002` 功放喇叭。**4 张 A3 多页原理图原生全局 `ERC = 0` 且 71/71 项逐脚真值断言 100% 通过；`98×85mm` 6 层 `JLC06161H-3313` BGA 盘中孔 PCB（148 器件 / 986 焊盘 / 4,962 条走线 / 805 过孔 / 9 块实心覆铜 / `DDR_CK` 同层平行差分 Ch A 偏斜 `0.05 mm` / 全 7 组 USB 2.0 差分偏斜 `≤ 3.26 mm` / 148 件 `AlignMode(4)` 0 压焊盘丝印）原生严格 `DRC = 0`（0 飞线），已导出完整 6 层 `Gerber.zip` / 148 件 `BOM.csv` / `CPL.csv` 生产资料**：

| 6 层 BGA PCB 2D 阻焊实物渲染（98×85mm，含 DDR 蛇形等长） | 6 层走线、9 块覆铜与 45° 蛇形等长视图（原生 `DRC = 0`） |
| :---: | :---: |
| ![H618 2D 渲染图](examples/h618_card_computer/hardware/previews/pcb_2d_preview.png) | ![H618 PCB 走线图](examples/h618_card_computer/hardware/previews/pcb_preview.png) |

> 完整 4 张 A3 原理图、原生 ERC/DRC 报告、6 层 Gerber/BOM/CPL 制造包与嘉立创盘中孔打板指南见 [`examples/h618_card_computer/`](examples/h618_card_computer/)。

#### 3. ESP32-P4 六层 3 信号层多媒体交互终端（`ESP32P4-6L-Multimedia-Terminal` · **7 分 22 秒全自动一键成板 · 免费 `12/18 mil` 过孔**）

为验证本 Skill 对 **ESP32-P4 + 0.4mm 超细间距 QFN + 双高速 MIPI FPC** 复杂 6 层板的**零人工全自动一键闭环能力**，通过 `forge_run.py --stage all --layers 6` 从零坐标 `circuit.json` 实机直出完整 5 页原理图与 6 层 PCB（**全程仅 7 分 22 秒：`442.4s`**，零手工调整）：
- **核心硬件（74 颗 LCSC 官方库器件 / 68 网络 / `98×62mm` 圆角板）**：`ESP32-P4-Module-32MB`（88P 1.0mm 空心四边模组，自动启用奇数脚向内空腔打孔 + 偶数脚向外走顶层双向扇出）+ 40P 0.5mm `MIPI-DSI` 触控屏 + 24P 0.5mm 双排交错 `MIPI-CSI` 摄像头 + 0.4mm WQFN-20 `ES8311` 音频 Codec + `NS4168` 功放 + `TF-01A` 4-bit SDMMC + 16P Type-C + `SY8089` 2A Buck。
- **工业级 6 层 3 信号层叠构 & 零加价过孔**：`L1 Top / L15(GND) / L16(屏蔽内层信号) / L17(+3V3 电源) / L18(GND) / L2 Bottom`；**5 页 A3 原理图原生电气 `ERC = 0`；6 层 PCB（1,396 段 45° 走线、265 处倒角、360 颗 `12/18 mil` 嘉立创免费券合规过孔、74/74 位号丝印 0 重叠、`gndPlaneViolations = []`）原生严格 `DRC = 0`（0 断线 / 0 间距 / 0 孔距）**，已导出完整 `Gerber.zip` / `BOM_LCSC.csv` / `PickAndPlace.csv` / `.epro2`。

| 6 层 3 信号层 2D 实物渲染（`98×62mm` · 7 分 22 秒 · `DRC = 0`） | 5 页 A3 原理图实机渲染（原生电气 `ERC = 0`） |
| :---: | :---: |
| ![ESP32-P4 6L 2D 渲染图](examples/esp32p4_6l_multimedia_terminal/hardware/reports/pcb_2d_preview.png) | ![ESP32-P4 原理图预览](examples/esp32p4_6l_multimedia_terminal/hardware/reports/schematic_preview.png) |

> 完整 7 分 22 秒分步实测记录、零坐标 `circuit.json`、原生 ERC/DRC 报告与 6 层 Gerber/BOM/CPL 制造包见 [`examples/esp32p4_6l_multimedia_terminal/`](examples/esp32p4_6l_multimedia_terminal/)。

#### 4. ESP32-S3 六层手持多功能板（`ESP32-S3-Handheld v1.0` · DeepSeek Harness `dsh` 全自主实机成板 · **严格 `DRC = 0` + 25 条顶层功能丝印 0 重叠**）

在 **DeepSeek Harness (`dsh`)** 单代理宿主上，直接调用本 Skill 14 积木块与 `forge_run.py --stage sch/pcb --layers 6` + 2D 位图功能丝印引擎实机生成的 **6 层紧致手持终端板（`63.0 × 72.0 mm`，嘉立创 6 层 10×10cm 免费打样窗口内）**：
- **核心硬件（65 颗 LCSC 官方库器件 / 36 种实料）**：`ESP32-S3-WROOM-1-N16R8` + 24P 0.5mm LCD FPC 与 1×8P 2.54 排针双屏口（含 `AO3400A` PWM 背光）+ `NS4168` 3W I2S 功放 + `BMI323` 六轴 IMU + `BMP390L` 气压 + `SHT40` 温湿度 + `TF-01A` MicroSD + `TP4056 / DW01A / FS8205A` 锂电保护 + 双 `SS34` OR-ing 电源路径 + `SY8089` 2A Buck + 原生触摸 3P 扩展。
- **量产级丝印标注 & 原生双零**：**3 页 A3 原理图原生电气 `ERC = 0`；6 层 3 信号层 PCB（`Top / L15(GND) / L16(Sig) / L17(+3V3) / L18(GND) / Bottom`，`12/18 mil` 免费过孔）原生严格 `DRC = 0`（`drcPassed: true, drcCount: 0`：0 飞线 / 0 间距 / 0 网表差异）**；**65/65 位号 + 25 条功能丝印**（`esp32s3-handheld v1.0`、`TOUCH / T1 / T2 / GND`、`LCD FPC`、`LCD / GND / 3V3 / DC / CS / BLK`、`USB-C 5V`、`SPK / SP+ / SP-`、`BAT / BATP / BATN`、`TF CARD`、`PWR / RST / BOOT / CHG / FULL`）全部落在 Top Silk（Layer 3）且 **`pad / via / silk_line / text_overlaps = 0`**，已导出完整 `Gerber.zip` / `BOM_LCSC.csv` / `PickAndPlace.csv` / `.epro2`。

| 6 层手持板 2D 实物渲染（`63×72mm` · 严格 `DRC = 0` · 25 条功能丝印） | 3 页 A3 原理图实机渲染（原生电气 `ERC = 0`） |
| :---: | :---: |
| ![ESP32-S3 手持板 2D 渲染图](examples/esp32s3_6l_handheld_deepseek_dsh/hardware/reports/pcb_2d_preview.png) | ![ESP32-S3 手持板原理图预览](examples/esp32s3_6l_handheld_deepseek_dsh/hardware/reports/schematic_preview.png) |

> 完整设计说明、GPIO 映射表、零坐标 `circuit.json`、3 页原理图、原生 ERC/DRC 与丝印审计报告、6 层 Gerber/BOM/CPL/.epro2 制造包见 [`examples/esp32s3_6l_handheld_deepseek_dsh/`](examples/esp32s3_6l_handheld_deepseek_dsh/)。

#### 5. ESP32-S3 四层紧凑型交互主控（`ESP32S3-Compact-HMI` · **WorkBuddy 免费模型 · PCB 全流程 `100.8 秒` · `68×70mm` 四边均布 · 严格 `DRC = 0`**）

验证 **v2.0.0 免费轻量模型直出 + 四边环绕均衡摆件 + 4 层优先细网格自愈 + 原理图蓝框避导线** 的最新实机标杆工程：
- **核心硬件（60 颗 LCSC 官方库器件 / `68.0 × 70.0 mm` 4 层免费窗口板，空间利用率 `41.7%`）**：`ESP32-S3-WROOM-1-N16R8` + LCD FPC & 8P 排针双屏口（含 `AO3400A` PWM 背光）+ `NS4168` 3W I2S 功放 + `BME280` 气压温湿度 + `LIS2DH12` 三轴加速度计 + `TF-01A` MicroSD + `TP4056 / DW01+G / FS8205A` 锂电充保护 + 双 `SS34` 电源路径 + `SY8089` 2A 降压 + 4P 触摸扩展。
- **四边环绕均布 & 原生双零**：**2 页 A3 原理图原生电气 `ERC = 0`；4 层板（`Top / L15(GND) / L16(+3V3) / Bottom`）最小器件间距 `1.04 mm`，顶/左/下/右四边接口均衡排布且零天线区侵入，PCB 全流程仅耗时 `100.8 秒`（含 33.3s 45° A* 布线 + 29 项功能丝印），原生严格 `DRC = 0`（`drcPassed: true, drcCount: 0, unrouted: 0`）**，已导出完整 `Gerber.zip` / `BOM_LCSC.csv` / `PickAndPlace.csv` / `.epro2`。

| 4 层紧凑板 2D 实物渲染（`68×70mm` · `100.8s` · 严格 `DRC = 0`） | 2 页 A3 原理图实机渲染（Page 1 · 原生电气 `ERC = 0`） |
| :---: | :---: |
| ![ESP32S3-Compact-HMI 4L 2D 渲染图](examples/esp32s3_4l_compact_hmi_workbuddy/hardware/reports/pcb_2d_preview.png) | ![ESP32S3-Compact-HMI 原理图 Page 1](examples/esp32s3_4l_compact_hmi_workbuddy/hardware/reports/schematic_page_1.png) |

> 完整零坐标 `circuit.json`、2 页原理图、四象限高清丝印放大图、原生 `DRC=0` 审计 JSON 与 4 层 Gerber/BOM/CPL/.epro2 制造包见 [`examples/esp32s3_4l_compact_hmi_workbuddy/`](examples/esp32s3_4l_compact_hmi_workbuddy/)。官方样例 `BREATH-555-688164` 星芒呼吸灯复刻与性能基准指南见 [`docs/breath555-official-replication-guide.md`](docs/breath555-official-replication-guide.md)。

### 跨平台极速与 4 层复杂工业板实机范例（WorkBuddy `hy4flash` & DeepSeek Harness `dsh`）

为验证本 Skill 对**不同模型与不同 Agent 宿主**的零坐标一键成板与复杂 4 层工业板自主闭环能力，我们在 **Tencent WorkBuddy（`Hunyuan 4 Flash`）** 与 **DeepSeek Harness（`dsh`）** 上均独立实机跑通了 **4 层 66~73 器件工业网关** 与 **2 层 555 锂电呼吸灯** 全套工程（**零偷看、零手画、全部 `DRC=0` 导出可下单制造包**）：

| WorkBuddy (`hy4flash`) · **12 分 16 秒 4 层工业网关**（`80×70mm` / 66 器件 / 3 页 A3 `ERC=0` / 4L `DRC=0`） | DeepSeek Harness (`dsh`) · **4 层 73 器件工业网关**（`82×78mm` / SS34 防倒灌 + 3 状态灯 / 4L `DRC=0`） |
| :---: | :---: |
| ![WorkBuddy 4L 工业网关 2D 渲染](examples/esp32s3_4l_gateway_workbuddy_hy4flash/hardware/reports/pcb_2d_preview.png) | ![DeepSeek 4L 工业网关 2D 渲染](examples/esp32s3_4l_gateway_deepseek_dsh/hardware/reports/pcb_2d_preview.png) |

| WorkBuddy (`hy4flash`) · **1 分 58 秒 555 极速直出**（`50×40mm` / 24 器件 / `ERC=0, DRC=0`） | DeepSeek Harness (`dsh`) · **双 555 真 PWM + 锂电全保护**（`66×50mm` / 39 器件 / `ERC=0, DRC=0`） |
| :---: | :---: |
| ![WorkBuddy 555 2D 渲染](examples/555_breath_workbuddy_hy4flash/hardware/reports/pcb_2d_preview.png) | ![DeepSeek 555 2D 渲染](examples/555_breath_deepseek_dsh/docs/board_2d_top.png) |

> 完整零坐标 `circuit.json`、原理图/PCB 蓝图、原生 ERC/DRC 实测 JSON、Gerber/BOM/CPL 制造包与复现记录见：
> - **4 层工业网关 · WorkBuddy `hy4flash`（`ESP32-S3 + W5500 + 隔离 RS485 + SPI 屏 + 24V Buck`，12 分 16 秒全自主 `ERC=0, DRC=0`）**：[`examples/esp32s3_4l_gateway_workbuddy_hy4flash/`](examples/esp32s3_4l_gateway_workbuddy_hy4flash/)
> - **4 层工业网关 · DeepSeek Harness `dsh`（73 器件原创方案：新增 SS34 防倒灌 + 3 路状态指示灯 + `pinmap_auto.json`，4L `DRC=0` 零飞线）**：[`examples/esp32s3_4l_gateway_deepseek_dsh/`](examples/esp32s3_4l_gateway_deepseek_dsh/)（含 [完整设计说明](examples/esp32s3_4l_gateway_deepseek_dsh/hardware/README.md)）
> - **极速紧凑参考板（WorkBuddy `hy4flash`，98 秒出板）**：[`examples/555_breath_workbuddy_hy4flash/`](examples/555_breath_workbuddy_hy4flash/)
> - **完整保护参考板（DeepSeek Harness `dsh`，双 `TLC555` + `DW01A/FS8205A`）**：[`examples/555_breath_deepseek_dsh/`](examples/555_breath_deepseek_dsh/)（含 [工程说明与 BOM](examples/555_breath_deepseek_dsh/docs/README.md)）

---

## 二、相对官方 `easyeda-cli-skill` 的核心工程升级

| 维度 | 官方基础 `easyeda-cli-skill` | **ESP32-Forge（本项目）** |
| :--- | :--- | :--- |
| **确定性硬件规则引擎（45 条）** | 仅提供通用 CLI 原语 | **17 条 ESP32 & 供应链规则（`R001~R017`）+ 10 条原理图正规化规则（`SCH-L01~L10`）+ 13 条 PCB 工艺/模块 3D 避让/元件间距/高速 SI-PI 门禁（`PCB-Q01~Q13`，含地层禁走线、BGA 去耦与电源平面、晶振/差分/RF 校验）+ 5 条丝印防重叠规则（`S001~S005`）**，脚本级 100% 确定性拦截 |
| **三轨闭环验证 + 异常自愈** | 依赖人工检查或单次命令 | **确定性硬校验轨 + 嘉立创原生 ERC/DRC 轨 + 多模态视觉看图自愈轨**；内置 `renderRegion` 1.5 秒后台高清原理图直出、先删旧线（`getAllPrimitiveId()` 防幽灵线）再批量移/转后平铺重连、`3.0~3.81mm` 同心圆角与板边 PTH 安全距审计、缺货替代、90° 直角 A* 45° 重布与丝印冲突自动避让闭环 |
| **分流零幻觉选型 + 灵活组装** | 依赖模型记忆选器件 | **板上单颗元器件锚定立创商城（LCSC）现货 C 料号与 SMT 基础库**；**外接成品模块主查淘宝/京东/拼多多**；缺引脚/尺寸资料严禁捏造，附链接转 `WAIT_USER`；支持纯模块/纯元件/逐块混搭/AI 无脑推荐 |
| **双工作流防遗忘 & 改版 ECO** | 长流程易遗忘、改版易破坏旧板 | 内嵌完整绿地新建 + 增量改版双工作流协议（`.workflow/` 拆章状态机、中断恢复、Git 小步提交、**软硬件双图谱 Blast Radius + ECO 变更单**） |
| **软硬单一事实源（SSOT）** | 不涉及嵌入式固件 | `spec/pinmap.json` 同步驱动 `.eprj3` 网表与 `board_pins.h`，自动产出 **乐鑫官方 ESP-IDF（首选）+ Arduino/PlatformIO** 自检与业务固件并真实编译通过 |
| **三档渐进交付 + 无黑盒确定性路由** | 单一模式或黑盒原生自动布线 | 开场一键选择 **🏆 `quality`（默认 45 条全检）** / **⚡ `speed`（均衡提速）** / **🚀 `turbo`（3~6 分钟零文书直出 2D PCB）**，规则物理隔离消除推理模型合规焦虑，支持**原地无损升级**；全程禁黑盒原生自动布线，采用自研确定性 45° A* 路由器（支持 `POLYGON` Type-C 扇出、去耦优先、`20mil` 电源自动颈缩、晶振 0 过孔、`12mil` 自动降级）与 `auto_silkscreen` 自动避焊盘丝印 |
| **纯 CLI 防误操 & 多智能体并行** | 易被桌面代理误走 `computer-use` | 内置 Anti-`computer-use` 纯 CLI 铁律与 `references/jlceda-cli-cookbook.md`；开场可选单智能体或 **多子智能体协同并行（SSOT 锁 + EDA 单写锁）** |

---

## 三、5 分钟极速上手（安装、加载与验证）

### 1. 环境要求
- **Python 3.10+**（全部核心脚本仅依赖 Python 标准库，零重依赖开箱即用）
- **最新版嘉立创 EDA 专业版**（内置 `lceda-pro` / `easyeda-pro` CLI，用于实机建板与 ERC/DRC）
- 可选固件编译链：`ESP-IDF`（`idf.py`，官方首选）、`PlatformIO`（`pio`）或 `arduino-cli`

### 2. 克隆仓库并一键验证
```bash
git clone https://github.com/cjz-wr/esp32-forge-competition.git
cd esp32-forge-competition

# 1. 运行全量单元测试（162 项确定性规则、L1 内存缓存、高层声明式 board_composer + 自动零冲突 GPIO、蓝框避导线/标签/他框、PCB 四边环绕均布与空象限舒展、4/6 层细网格自愈确定性路由、2D 位图功能丝印与防 AI 误标、三档流水线、高速 SI/PI 与 DFM 基准测试）
python -m unittest discover -s tests -p "test_*.py" -v

# 2. 运行 3 个竞赛黄金测试案例（绿地新建 + 增量改版 ECO + 异常拦截与自愈）
python tests/run_cases.py --case all

# 3. 探测本机嘉立创 EDA 专业版 CLI（只读安全探测）
python scripts/eda_bridge.py detect
```

### 3. 一键安装到主流 AI Agent 平台
```bash
# 一键安装/同步至 Antigravity / GitHub Copilot / OpenAI Codex / Claude Code / DeepSeek Harness (dsh) / TRAE CN / WorkBuddy
python scripts/install_skill.py --platforms all
```
安装完成后，在任意支持的 Agent 对话中直接输入一句话许愿即可启动，例如：
> `用 esp32-forge 帮我做一个基于 ESP32-S3 的桌面赛博鱼缸迷你屏，Type-C 供电带自动烧录，1.54 寸彩屏和光敏模块插排母，板子控制在 10×10cm 嘉立创免费打样窗口内。`

---

## 四、三个可运行黄金测试案例与核验命令

| 案例 | 场景类型 | 一键运行命令 | 机器可核验预期结果 |
| :--- | :--- | :--- | :--- |
| **Case 01** | 绿地许愿新建（板上主控元件 + OLED 排母混搭） | `python tests/run_cases.py --case case_01` | `R001~R017` 0 Error、`.workflow/` 工程初始化完整、`board_pins.h` 与固件引脚 100% 同步、EDA CLI 探测就绪 |
| **Case 02** | 条件变化·增量改版 ECO（换 SPI 彩屏 + 加锂电充电与蜂鸣器） | `python tests/run_cases.py --case case_02` | 输出 `L3` 软硬件 Blast Radius & ECO 变更单、原锁定板框与既有引脚 0 破坏、`.workflow/plan.md` 中断恢复就绪、固件引脚自动同步 |
| **Case 03** | 异常拦截 + 零幻觉溯源 + 闭环自愈 | `python tests/run_cases.py --case case_03` | ① 100% 拦截 220V 强电与 Strapping/PSRAM/LDO 冲突；② 缺资料模块附链接转 `WAIT_USER` 绝不捏造；③ 缺货料自动查立创现货替代恢复 0 Error；④ 90° 直角走线经 A* 45° 重布 + 丝印压焊盘自动避让收敛至 0 Error |

---

## 五、立项目标验收表与多模型兼容性实测

- **逐条立项目标验收表 & 实机证据索引**：[`ACCEPTANCE_TABLE.md`](ACCEPTANCE_TABLE.md)
- **多模型厂商兼容性实测矩阵**：[`COMPATIBILITY_MATRIX.md`](COMPATIBILITY_MATRIX.md)
- **工业级原理图 / PCB / 间距与高速 SI-PI 绘制规范（45 条规则全集）**：[`references/eda_design_standards.md`](references/eda_design_standards.md)
- **树型故障速查手册（原理图 ERC / PCB 摆件 / 布线 DRC / 硬件排雷）**：[`references/troubleshooting-tree.md`](references/troubleshooting-tree.md)
- **嘉立创 EDA 专业版 CLI 实机操作速查手册**：[`references/jlceda-cli-cookbook.md`](references/jlceda-cli-cookbook.md)

---

## 六、许可证与赛事声明

本项目采用 [MIT License](LICENSE) 开源。

`#嘉立创EDA AI生态热身赛`
