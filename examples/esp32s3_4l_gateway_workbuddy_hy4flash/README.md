# ESP32-S3 4 层工业网关（WorkBuddy · `Hunyuan 4 Flash` 实机全自主成板范例）

> 本工程由 **Tencent WorkBuddy（`Hunyuan 4 Flash` 轻量快模型）** 挂载 `esp32-forge v1.8.2` Skill，在真实 **嘉立创 EDA 专业版 CLI（`V4.1.126`，全在线立创系统库）** 上**全程零人工干预、12 分 16 秒一次性闭环完成**（含自主排查首轮 14 个 DRC 并收敛至 `0` 错），并已导出可直接下单打样的完整 4 层制造包。

---

## 一、实机成品视觉预览

| 4 层 PCB 2D 实物渲染（`80×70mm` · 原生 `DRC = 0`） | 原理图第 1 页（A3 · `ESP32-S3` + `24V Buck` + `3.3V LDO` + `USB-C`） |
| :---: | :---: |
| ![PCB 2D 渲染](hardware/reports/pcb_2d_preview.png) | ![原理图第 1 页](hardware/reports/schematic_page_1.png) |

| 原理图第 2 页（`W5500` 以太网 + `B0505S/CA-IS3082WX` 隔离 RS485） | 原理图第 3 页（`SPI` 屏显接口 + 背光 MOS） |
| :---: | :---: |
| ![原理图第 2 页](hardware/reports/schematic_page_2.png) | ![原理图第 3 页](hardware/reports/schematic_page_3.png) |

---

## 二、核心实测指标

| 指标项 | 实测结果 | 证据文件 |
| :--- | :--- | :--- |
| **宿主与模型** | WorkBuddy + `Hunyuan 4 Flash (hy4flash)`（`⚡ speed` 档 · 仅硬件） | — |
| **全链路耗时** | **12 分 16 秒**（`11:42:11 → 11:54:27`；其中 3 页原理图仅 `3 分 15 秒`，最终 4 层布线仅 `38 秒`） | — |
| **硬件架构与器件数** | **66 颗器件 / 300 焊盘 / 7 大积木块**：`ESP32-S3-WROOM-1-N16R8` + `W5500` + `HR911105A` 百兆网口 + `B0505S-1WR3` & `CA-IS3082WX` 隔离 RS485 + `TPS54302` 24V→5V Buck + `AMS1117-3.3` + `USB-C 16P` + `SPI TFT` 排针 | [hardware/circuit.json](hardware/circuit.json) |
| **板框与 4 层叠层** | `80 × 70 mm`（嘉立创 `10×10cm` 免费打样窗口内）；`Top` + `Inner1 (GND)` + `Inner2 (+3V3)` + `Bottom` | [hardware/pcb_blueprint.json](hardware/pcb_blueprint.json) |
| **原理图原生 ERC** | **`electricalErcPassed: true`（0 电气错）**，自动分 3 页 A3，0 元件重叠 | [hardware/reports/live_sch_audit.json](hardware/reports/live_sch_audit.json) |
| **真实外壳防碰撞** | **`body_overlaps: 0`**（含 `B0505S`、`KF301`、`HR911105A`、`USB-C` 真实物理外形与 NPTH 机械定位孔避让） | [hardware/pcb_pads.json](hardware/pcb_pads.json) |
| **4 层布线结果** | **`passed: true`（48/48 网络 100% 连通，0 飞线）**；1,286 段 45° 走线 / 285 处倒角 / 264 过孔 / 74 个 GND 缝合孔 | [hardware/route_plan.json](hardware/route_plan.json) |
| **嘉立创原生 DRC** | **`drcPassed: true`，`drcCount: 0`**（0 间距错、0 断路、0 槽孔碰撞、`gndPlaneViolations: []`） | [hardware/reports/live_pcb_audit.json](hardware/reports/live_pcb_audit.json) |
| **完整打板制造包** | `Gerber.zip`（333 KB）· `BOM_LCSC.csv`（3.47 KB）· `PickAndPlace.csv`（14.4 KB）· `ESP32-S3-Industrial-Gateway.epro2`（784 KB） | [hardware/manufacturing/](hardware/manufacturing/) |

---

## 三、AI 自主排障闭环亮点

1. **首轮 4 分 49 秒即出 4 层全板图（仅 14 个 DRC）**：`v1.8.2` 真实外壳包围盒与 NPTH 槽孔导出机制让首轮实现 `0` 外壳重叠与 `0` 槽孔违规。
2. **自主定位并修复两类典型工程瓶颈**：
   - 发现 `USB1` 旁路电容 `C4` 阻挡 Type-C `A7/B5` 扇出 → 自主调用 `pcb_placer.py move-group --refs C4 --dx-mm -7 --dy-mm 2` 挪开（现已固化到 `v1.8.3` 自动 `2.8mm` USB 扇出净空规则中）；
   - 发现 48 脚 `W5500`（`U4`）有 2 颗中间引脚受引脚方向交叉制约 → 自主将 **`U4` 旋转 `90°`（`rot=90`）** 对齐网口方向，随后 **38 秒一次布通且原生 `DRC = 0`**！
