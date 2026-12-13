# ESP32-P4 六层 3 信号层多媒体交互终端（全自动实机验证示范）

> 本示范工程由 `ESP32-Forge` 的 `forge_run.py --stage all --layers 6` 在 **嘉立创 EDA 专业版 CLI 全在线模式** 下从零坐标 `hardware/circuit.json` 一键端到端实机生成，**零手工干预**，全程耗时 **7 分 22 秒（`442.4s`）**，原生电气 **`ERC = 0`**、原生 **`DRC = 0`**，且 **360/360 过孔 100% 满足嘉立创 10×10cm 六层免费打样券工艺（`12/18 mil`，零 TG155/四线加价）**。

---

## 一、核心规格与实机验证指标

| 维度 | 实测数据 |
| :--- | :--- |
| **主控与无线** | `ESP32-P4-Module-32MB`（`C54946538`，88P 1.0mm 空心四边模组，内置 ESP32-C6 Wi-Fi/BT）+ `2450AT18A0100001E` 陶瓷天线 |
| **高速多媒体外设** | 40P 0.5mm `MIPI-DSI` 触控屏（`J1`）+ 24P 0.5mm `MIPI-CSI` 双排交错摄像头（`J2`）+ 0.4mm WQFN-20 `ES8311` 音频 Codec（`U3`）+ `NS4168` 功放（`U4`）+ MEMS 麦 + `TF-01A` 4-bit SDMMC（`J3`）+ 16P `Type-C` + `SY8089` 2A Buck + 6 按键 + `WS2812B` |
| **器件 / 网络规模** | **74 颗立创官方系统库器件** / **68 个网络** / **34 行 BOM** |
| **板框与层数** | **`98.0 × 62.0 mm` 6 层圆角板（四角 M2.5 定位孔）**，严格位于嘉立创 `10×10cm` 六层免费打样窗口内 |
| **6 层工业级叠构** | `L1 Top (信号)` / `L15 Inner1 (GND 完整平面)` / `L16 Inner2 (屏蔽内层信号高速通道)` / `L17 Inner3 (+3V3 完整电源平面)` / `L18 Inner4 (GND 完整平面)` / `L2 Bottom (信号)` |
| **原理图验证** | **5 页 A3 自动分页**，原生电气 **`ERC = 0`**（[live_sch_audit.json](hardware/reports/live_sch_audit.json)） |
| **PCB 原生 DRC** | **`drcPassed: true`，`drcCount: 0`**（1,396 段 45° 走线 / 265 处倒角 / 360 颗 `12/18 mil` 免费券过孔 / `gndPlaneViolations: []` / 74/74 位号丝印 0 重叠）（[live_pcb_audit.json](hardware/reports/live_pcb_audit.json)） |
| **全链路实测耗时** | **7 分 22 秒（`442.4s`）**：5 页原理图 `233.3s`（3 分 53 秒）+ 6 层 PCB 摆件/3 信号层布线/上板覆铜/原生 DRC `208.8s`（3 分 29 秒） |

---

## 二、实机渲染成果预览

| 6 层 3 信号层 2D 阻焊实物渲染（`98×62mm`，`DRC = 0`） | 原理图实机渲染（5 页 A3，原生 `ERC = 0`） |
| :---: | :---: |
| ![ESP32-P4 6L PCB 2D 渲染](hardware/reports/pcb_2d_preview.png) | ![ESP32-P4 原理图预览](hardware/reports/schematic_preview.png) |

---

## 三、端到端分步耗时明细

| 阶段 | 子步骤 | 耗时 | 结果 |
| :--- | :--- | :---: | :--- |
| **原理图阶段** | 零坐标编译 `netlist_to_board` + 自动分 5 页 | `0.7s` | 74 器件 / 5 页 A3 |
| | 5 页逐页摆件 + 防重叠重排 + 连线 + 画功能框 | `227.2s` | P1 `76.2s` / P2 `39.2s` / P3 `31.7s` / P4 `39.3s` / P5 `40.8s` |
| | 全局原生 ERC + 高清预览导出 | `5.4s` | **`ERC = 0`** |
| **6 层 PCB 阶段** | 同步网表导入 + `pcb_placer` 缩框 + `--skip-import` 刷新 | `19.3s` | 74/74 零撞件，`98×62mm` |
| | 6 层 3 信号层 45° A\* 自动布线（免费 `12/18mil` 过孔） | `136.2s` | **68/68 网络全通（0 断线）** |
| | 上板写铜（1,396 线 + 360 孔 + 5 层覆铜 + 自动丝印） | `26.7s` | 0 丝印重叠 |
| | 嘉立创原生 DRC + 2D 实物图 + 四象限放大图 | `26.7s` | **`DRC = 0`** |
| **合计** | **`forge_run.py --stage all --layers 6`** | **`442.4s`（7 分 22 秒）** | **原生 `ERC = 0` / `DRC = 0`** |

---

## 四、目录索引

- 零坐标设计源与蓝图：[`hardware/circuit.json`](hardware/circuit.json)、[`hardware/sch_blueprint.json`](hardware/sch_blueprint.json)、[`hardware/pcb_blueprint.json`](hardware/pcb_blueprint.json)、[`hardware/route_plan.json`](hardware/route_plan.json)
- 原生审计报告与预览：[`hardware/reports/live_sch_audit.json`](hardware/reports/live_sch_audit.json)、[`hardware/reports/live_pcb_audit.json`](hardware/reports/live_pcb_audit.json)、[`hardware/reports/pcb_2d_preview.png`](hardware/reports/pcb_2d_preview.png)
- 可直接投板制造包：[`hardware/manufacturing/`](hardware/manufacturing/)（`Gerber.zip`、`BOM_LCSC.csv`、`PickAndPlace.csv`、`ESP32P4_6L_Multimedia_Terminal.epro2`）
