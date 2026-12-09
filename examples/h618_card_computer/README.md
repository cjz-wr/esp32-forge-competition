# 全志 H618 全分立裸片卡片电脑（H618-Full-Discrete-SBC）

> **零核心板 / 零外挂模块（仅保留 1 颗 `RTL8189ES-M` Wi-Fi 模组）｜4 张 A3 多页原理图原生全局 `ERC = 0`｜6 层 `98 × 85 mm` BGA 高速 PCB 原生 `DRC = 0`｜已导出完整 Gerber / BOM / CPL 生产资料**

本案例是 **ESP32-Forge / JLCEDA Pro CLI** 复杂硬件全自动设计能力的旗舰压力测试范例：从一句话需求出发，在嘉立创 EDA 专业版（全在线模式）中完成了一块 **全志 H618 裸片（BGA-284）+ 2GB 32-bit LPDDR4X 裸片（WFBGA-200）+ AXP313A 专用 PMIC（QFN-20）+ YT8531C 千兆 PHY（QFN-40）** 的完整 6 层高速单板计算机，并优化至 **原生 0 ERC、0 DRC、可直接嘉立创打板贴片**。

---

## 1. 核心硬件规格与验证结果

| 项目 | 实测规格 / 验证结果 |
|---|---|
| 主控芯片 | 全志 **Allwinner H618**（`BGA-284`, 0.65mm 间距, LCSC: `C9900058061`） |
| 内存 | 美光 **MT53E512M32D1ZW-046 AAT:B** 2GB 32-bit LPDDR4X（`WFBGA-200`, LCSC: `C20451711`） |
| 电源管理 | 芯智汇 **AXP313A**（`QFN-20`, LCSC: `C5365290`）3 路 Buck DCDC（VDD_CPU / VDD_GPU_SYS / VCC_DRAM 1.1V）+ ALDO1 1.8V + DLDO1 `+3V3_SOC` + `AMS1117-3.3` 外设供电 |
| 启动存储 | 华邦 **W25Q128JVSIQ** 16MB SPI0 Nor Flash（`C113767`）+ **TF-01A** TF 卡槽（`C91145`） |
| 千兆网口 | 裕太微 **YT8531C** RGMII 千兆 PHY（`QFN-40`, `C5357044`）+ **HR911130A** 带网络变压器千兆 RJ45（`C54408`） |
| 4× USB-A 口 | **SL2.1A** 4 口 USB Hub（`C192893`）+ 2× **EAST-USB226X1021** 双层堆叠 USB-A（`C9900057346`，共 4 口） |
| 双 Type-C 口 | `USB_PWR1`（5V/3A 供电 + H618 `USB0` OTG/FEL 刷机）+ `USB_DBG1`（`CH340C` `C84681` 板载 `UART0` 调试串口） |
| 无线 / 显示 / 音频 | **RTL8189ES-M** SDIO Wi-Fi 模组 + `IPX20279-001E` IPEX 天线座；1×8P SPI TFT 屏接口 `J_LCD`；**NS8002** 3W 功放 + `PH-2AW` 喇叭接口 |
| 板框与层数 | **`98 × 85 mm`**（`≤ 10 × 10 cm`），**6 层高密 BGA 板**（Top / Inner1 GND / Inner2 Sig / **Inner3 5 分区大电流电源平面**：`VBUS_5V` 3A 环带 + `VDD_CPU` + `VDD_GPU_SYS` + `VCC_DRAM` 1.1V + `+3V3` / Inner4 GND / Bottom GND） |
| 器件 / 焊盘 / 网络 | **82 颗器件**（31 种立创实料）、**854 个焊盘**、**179 条网络**（含 67 条完整 LPDDR4X 总线） |
| 布线与覆铜 | **4,116 条 45° 走线**（含 **1,400+ 条 45° 倒角 LPDDR4X 蛇形等长波**）、**651 颗过孔**（含 0.15/0.30mm 盘中孔 + 30 颗大电流并联电源过孔 + 6 颗双晶振 GND 包地过孔）、**9 块实心覆铜平面** |
| 高速 LPDDR4X 等长（v3.0） | 已建 **6 个嘉立创原生等长规则组**；**全部 5 组高速差分对满足 JEDEC `≤ 0.25 mm` 规范**：`DQS0 = 0.00 mm`、`DQS1 = 0.00 mm`、`DQS2 = 0.10 mm`、`DQS3 = 0.01 mm`、`CK = 0.23 mm`（[ddr_length_tuning_report.json](hardware/reports/ddr_length_tuning_report.json)） |
| 原理图 ERC（原生严格） | **`0` Errors**（[global_erc_final.json](hardware/reports/global_erc_final.json)） |
| PCB DRC（原生严格） | **`drcPassed: true` — `0` Clearance Errors / `0` Connection Errors（179/179 全连通）**（[live_pcb_audit.json](hardware/reports/live_pcb_audit.json)） |

---

## 2. 视觉验收预览

### 2.1 PCB 2D 实物渲染图 & 六层布线视图

| 2D 阻焊实物渲染（Top） | 6 层走线与覆铜视图 |
|---|---|
| ![PCB 2D 渲染图](hardware/previews/pcb_2d_preview.png) | ![PCB 走线预览](hardware/previews/pcb_preview.png) |

### 2.2 四张 A3 多页原理图（原生全局 `ERC = 0`）

| P1：双 Type-C、AXP313A PMIC 与电源树 | P2：全志 H618 SoC + 2GB LPDDR4X + 16MB SPI Flash |
|---|---|
| ![P1 原理图](hardware/previews/P1_Power_PMIC_TypeC.png) | ![P2 原理图](hardware/previews/P2_H618_SoC_LPDDR4.png) |

| P3：H618 外设 + YT8531C 千兆网口 + SL2.1A 四口双层 USB-A | P4：RTL8189ES-M Wi-Fi + TF 卡 + SPI 屏 + NS8002 喇叭功放 |
|---|---|
| ![P3 原理图](hardware/previews/P3_H618_IO_USB_ETH.png) | ![P4 原理图](hardware/previews/P4_WiFi_TF_LCD_Audio.png) |

---

## 3. 生产制造资料（已从嘉立创 EDA 专业版原生导出）

- **Gerber 制造包（6 层完整铜层 + 阻焊/丝印/钢网 + 钻孔）**：[Gerber_H618_Full_Discrete_SBC.zip](hardware/manufacturing/Gerber_H618_Full_Discrete_SBC.zip)（525 KB，含 19 个标准制造文件）
- **立创 SMT BOM 表**：[BOM_H618_Full_Discrete_SBC.csv](hardware/manufacturing/BOM_H618_Full_Discrete_SBC.csv)（31 种物料 / 82 颗实料）
- **贴片坐标文件（CPL）**：[CPL_H618_Full_Discrete_SBC.csv](hardware/manufacturing/CPL_H618_Full_Discrete_SBC.csv)
- **采购清单与打板指引**：
  - [采购清单（立创商城板载料 + 淘宝/京东外设配件）](docs/procurement-list.md)
  - [嘉立创 6 层 BGA 打板与盘中孔下单参数指南](docs/jlcpcb-order-guide.md)
