# RK3566 6-Layer Card Computer (瑞芯微 RK3566 六层开源卡片电脑)

> **独立旗舰参考案例（v1.2）**（与主仓库 ESP32 核心 skill 零耦合，100% 在嘉立创 EDA 专业版中完成原理图设计、视觉分区优化、6 层布线、等长调谐、丝印排布并通过原生严格全局 `ERC = 0` & `DRC = 0` 验证）。  
> **板尺寸 `98.0 × 86.0 mm`（四角 `R = 3.81 mm` 与 M3 安装孔同心圆角）**（满足嘉立创 **6 层板 10×10cm 免费打样** 规范，默认 `JLC06161H-3313` 叠层 + 盘中孔免费工艺；全板 143 颗元件焊盘/槽孔距板边均 **`≥ 1.65 mm`**）。

![RK3566 6-Layer PCB 2D Soldermask Render](hardware/previews/pcb_2d_preview.png)

---

## 1. 核心硬件规格（与立创·泰山派 / 主线 Linux DTS 1:1 对齐）

| 子系统 | 核心器件 (LCSC 官方库) | 封装 | 关键工程特性 |
| --- | --- | --- | --- |
| **主控 SoC** | **RK3566** (`C2943786`) | FCCSP-565 (BGA 0.65mm) | 四核 Cortex-A55 1.8GHz + Mali-G52 + 0.8T NPU；全部 565 脚完整映射 |
| **电源管理 PMIC** | **RK809-5** (`C2939628`) + **RK860-0** (`C19188628`) | QFN-68 + WLCSP-20 | 5 路集成 Buck + 9 路 LDO + 独立 `VDD_CPU` 6A I2C 调压 + `TPS54302` (`C311983`) 3.3V 系统电源 + `SY8089` (`C78988`) `0.60V` LPDDR4X `VDDQ` |
| **高速内存** | **MT53E512M32D1ZW-046 AAT:B** (`C20451711`) | WFBGA-200 | **2GB 32-bit 双通道 LPDDR4X**（Ch A + Ch B 独立 CK/CA/DQS/DQ，45° 蛇形等长调谐） |
| **双启动存储** | **KLMAG1JETD-B041** (`C499919`) + **TF-01A** (`C91145`) | FBGA-153 + MicroSD | **16GB eMMC 5.1 + TF 卡槽双支持**（不焊 eMMC 亦可直接 TF 卡启动，兼容主流 Armbian / 泰山派镜像） |
| **千兆以太网** | **YT8531C** (`C5357044`) + **HR911130A** (`C54408`) | QFN-48 + RJ45 集成变压器 | RGMII 1000Mbps PHY，RGMII TX 组内偏差 `0.23 mm`，独立 25MHz 晶振与中心抽头退耦 |
| **USB 扩展与调试** | **SL2.1A** (`C192893`) + 2× **EAST-USB226X1021** + 2× **Type-C** (`C165948`) + **CH343P** (`C2846043`) | SOP-16 + 双层 USB-A + QFN-16 | 4× USB-A 2.0 + Type-C 5V/OTG0 烧录口 + Type-C 独立 **1.5Mbps UART2** 硬件串口调试 |
| **按键与指示** | `SW_PWR` / `SW_RST` / `SW_REC` + `LED_PWR` / `LED_RUN` | 贴片轻触 + 0603 LED | 独立 MaskROM / Recovery 刷机键、电源键与复位键 |
| **HDMI 2.0 输出 (板载)** | **HDMI-001** (`C138388`) + 2× **ESD5304D** (`C5350875`) + **B5819W** (`C8598`) | 19P Type-A + DFN2510P10 + SOD-123 | **原生 4K@60Hz HDMI 2.0 Type-A**；4 对 TMDS 100Ω 差分直通 8 通道超低容 ESD 防护 + `B5819W` 5V 防倒灌肖特基 + `2.2kΩ` DDC 上拉 + `10kΩ` HPD 下拉 + `1.62kΩ 0.1%` 精密 `HDMI_TX_REXT`；前排固定槽孔距上板边 **`1.77 mm` (`69.8 mil`)** 安全留边 |
| **无线通信 (板载)** | **AP6256** (`C5248079`) + **U.FL-R-SMT-1(80)** (`C88374`) | QFN-44 (12×12mm P0.90) + IPEX-1 | **双频 2.4G/5G Wi-Fi 5 (802.11ac) + 蓝牙 5.0**；SDIO 3.0 4-bit (1.8V `VCCIO4`) + 4 线 UART1 HCI + 32.768kHz 低功耗时钟 + 2.2µH 内置 Buck 电感 + 50Ω IPEX 外接天线；邮票孔与 AP6212A / BL-M8821CS1 / RTL8723DS 100% 互换 |
| **零冲突模块扩展** | `J_EXP1` (8-pin 2.54mm) + `J_EXP2` (8-pin 2.54mm) | 2.54mm 排针 | 同步引出蓝牙 `UART1`、`I2C2`、HDMI `DDC/CEC/HPD` 监视与电源测试口；MIPI DSI/CSI 全程零占用，方便后续自由扩展 |

---

## 2. 端到端原生验证成绩单（实测落盘）

### 原理图验证（4 页 A3 视觉分区优化）
- **原生全局 ERC**：**`0` 错误 / `0` 警告**（`ercPassed: true`, `ercCount: 0`, 1,549 脚与 PCB 100% 零差异对齐，见 [`global_erc_sch.json`](hardware/reports/global_erc_sch.json)）
- **视觉分区精修**：4 页全部完成原子集群排布、就地无损重连线与自适应非重叠蓝色功能框，零元件重叠、零边框裁切器件、零拉扯飞线
- **真值断言审计**：**`114 / 114` 全部通过**（含 RK3566 全部 565 引脚校验、LPDDR4X Ch A/B 映射、RK809-5 I2C0 供电链、eMMC/TF/RGMII/USB/UART2/HDMI REXT 关键约束，见 [`sch_truth_audit.json`](hardware/reports/sch_truth_audit.json)）
- **器件总数**：**`143` 颗 LCSC 官方库真实封装器件 / `46` 种实料**（含板载 AP6256 双频 Wi-Fi 5 / 蓝牙 5.0 + 板载 HDMI 2.0 Type-A 与双 ESD5304D 防护）

### 6 层 PCB 验证（嘉立创免费 6 层 `JLC06161H-3313` 工艺 · `98.0 × 86.0 mm`）
- **原生严格 DRC**：**`drcPassed: true` · `0` 错误**（Physical=0 / Clearance=0 / Hole-to-Hole=0 / Connection=0 / Netlist=0，见 [`final_drc_zero_verified.json`](hardware/reports/final_drc_zero_verified.json)）
- **全板板边 DFM 安全审计**：143 / 143 颗元件焊盘与金属槽孔距板边全部 **`≥ 1.65 mm`**（`J_ETH` `1.65 mm`、`J_HDMI` 前排固定槽孔 `1.77 mm`、`USB_PWR1/DBG1` `2.21 mm`、`J_TF` `2.51 mm`、`D_HDMI5V` `2.68 mm`），大幅优于嘉立创 `≥ 0.50 mm` PTH 推荐规范，同时 HDMI 与 TF 接口金属口平滑探出板边便于插拔
- **叠层与布线规模**：
  - 6 层结构：`L1 Top (信号+GND)` / `L15 Inner1 (完整 GND 参考层)` / `L16 Inner2 (高速信号层)` / `L17 Inner3 (5 分区电源层 + 高速空闲走线区)` / `L18 Inner4 (完整 GND 参考层)` / `L2 Bottom (信号+GND)`
  - 走线总数：**`10,190` 段**（含 `2,328` 段 45° 蛇形等长走线 + AP6256 SDIO 3.0 / 4 线 UART1 / 50Ω RF 微带线 + HDMI 2.0 4 对 TMDS 差分直通扇出）
  - 过孔总数：**`1,696` 颗**（`0.15 / 0.25 mm` 盘中孔 + 信号换层孔 + RF/HDMI/GND 回流缝合孔，孔壁间距 `≥ 0.20 mm`）
  - 实心覆铜：**`13` 块**（`L1/L2/L15/L18` 全板 `98.0 × 86.0 mm` 0.36mm 内缩 GND + `L17` 9 块分区电源铜皮）
- **高速等长调谐实测**（见 [`ddr_length_tuning_report.json`](hardware/reports/ddr_length_tuning_report.json)）：
  - **7 组 USB 2.0 差分对**：`USB_HOST` `0.00 mm`、`USB_DBG` `0.01 mm`、`USB1` `0.00 mm`、`USB2` `0.00 mm`、`USB3` `0.00 mm`、`USB4` `0.00 mm`、`USB_OTG0` `0.12 mm`（全部 `≤ 0.12 mm`！）
  - **千兆网口 RGMII TX**：`3.64 mm → 0.23 mm`
  - **LPDDR4X 原生等长组**：已在 JLCEDA Pro 内注册 `8` 组原生 `EqualLengthNetGroups`（`DDR_CK_A/B`, `DDR_BYTE0/1_A/B`, `DDR_CA_A/B`），其中 `DDR_CK_B` 差分偏差收敛至 `1.02 mm`
- **丝印零重叠**：全部 143 颗元件位号采用 `AlignMode(4)` 居中清晰丝印（含 `HDMI 2.0` / `TF CARD` / `ANT` / `USB2.0 x4` / `EXP1 & EXP2` 与左下角 `v1.2` 板标）。

---

## 3. 视觉预览图

### 4 页 A3 原理图
| Page 1: RK3566 SoC 核心与供电 | Page 2: LPDDR4X 2GB + eMMC 16GB + TF |
| --- | --- |
| ![Schematic Page 1](hardware/previews/schematic_page_1.png) | ![Schematic Page 2](hardware/previews/schematic_page_2.png) |

| Page 3: RK809-5 PMIC + 电源树 | Page 4: 千兆网口 + 4×USB-A + Type-C/UART2 + 扩展座 |
| --- | --- |
| ![Schematic Page 3](hardware/previews/schematic_page_3.png) | ![Schematic Page 4](hardware/previews/schematic_page_4.png) |

### 6 层 PCB 走线全景与四象限 2D 实物放大图
![PCB Routing Overview](hardware/previews/pcb_preview.png)

| 左上象限 (按键 / LED / LPDDR4X / 0.6V Buck) | 右上象限 (eMMC FBGA-153 / TF 卡槽 / USB-A1) |
| --- | --- |
| ![Zoom TL](hardware/previews/pcb_2d_zoom_tl.png) | ![Zoom TR](hardware/previews/pcb_2d_zoom_tr.png) |

| 左下象限 (RJ45 千兆网口 / YT8531C / 双 Type-C) | 右下象限 (RK809-5 PMIC / SL2.1A Hub / EXP1 & EXP2) |
| --- | --- |
| ![Zoom BL](hardware/previews/pcb_2d_zoom_bl.png) | ![Zoom BR](hardware/previews/pcb_2d_zoom_br.png) |

---

## 4. 生产制造包与采购下单指南

所有打板与 SMT 贴片文件已直接从嘉立创 EDA 专业版导出至 [`hardware/manufacturing/`](hardware/manufacturing/)：

- **6 层 Gerber 生产压缩包**：[`Gerber_RK3566_Card_Computer.zip`](hardware/manufacturing/Gerber_RK3566_Card_Computer.zip)（含完整 6 层铜皮 `GTL / G1 / G2 / G3 / G4 / GBL`、丝印、阻焊、钢网、板框、PTH/NPTH/Via 钻孔与飞针测试文件）
- **立创商城标准 BOM**：[`BOM_RK3566_Card_Computer.csv`](hardware/manufacturing/BOM_RK3566_Card_Computer.csv)
- **SMT 坐标文件 (CPL)**：[`CPL_RK3566_Card_Computer.csv`](hardware/manufacturing/CPL_RK3566_Card_Computer.csv)
- **器件采购清单与替代料**：[`docs/procurement-list.md`](docs/procurement-list.md)
- **嘉立创 6 层免费打样下单教程**：[`docs/jlcpcb-order-guide.md`](docs/jlcpcb-order-guide.md)

---

## 5. 零冲突模块化后续扩展说明（HDMI 2.0 / Wi-Fi+BT / MIPI）

本主板在引脚分配阶段即与 RK3566 独立高速控制器完全解耦，用户后续如需扩展以下外设，**无需改动现有核心电路**，可直接基于当前工程执行增量 ECO 加装或通过 `J_EXP1` / `J_EXP2` 外接子板：

1. **板载 HDMI 2.0 4K@60Hz 输出（v1.2 已完成板载）**：
   - 本板已直接集成 **HDMI-001 Type-A** (`C138388`) + 2× **ESD5304D** (`C5350875`) 4 路超低容 ESD 阵列 + **B5819W** (`C8598`) 5V 防倒灌肖特基 + DDC 上拉与 HPD 下拉，并保留 `J_EXP2` 监视测试点。
2. **板载 Wi-Fi 5 + 蓝牙 5.0 模组（已完成板载，兼容 4 款主流模组免改板互换）**：
   - 本板已直接集成 **AP6256** (`C5248079`) + **U.FL IPEX-1** (`C88374`) 完整射频与电源电路，采用标准 `12×12mm P0.90 44-pin` 邮票孔，可直接免改板平替贴装 **AP6212A** (`C5289091`)、**BL-M8821CS1** (`C49363616`) 或 **RTL8723DS** (`C2920724`)。
3. **MIPI DSI 显示屏 & MIPI CSI 摄像头**：
   - RK3566 的 `MIPI_DSI_TX0/1` 与 `MIPI_CSI_RX` 专用高速 Bank 全部零占用，可直接引出 FPC 座适配立创·泰山派 3.1"/10.1" MIPI 屏或 OV5695/IMX219 摄像头。
