# 嘉立创 6 层 BGA 打板、双启动与模块化外设扩展指南（RK3566-Card-Computer）

## 1. 嘉立创（JLCPCB）6 层免费打样下单参数

直接上传 [Gerber_RK3566_Card_Computer.zip](../hardware/manufacturing/Gerber_RK3566_Card_Computer.zip)，按以下标准参数下单：

| 参数项 | 推荐选项 | 说明 |
|---|---|---|
| 板子尺寸 | **`98.0 × 85.0 mm`** | `≤ 10 × 10 cm`，符合嘉立创 6 层免费打样/特价尺寸要求 |
| PCB 层数 | **6 层板** | `L1(Sig+GND) / L2(GND) / L3(Sig) / L4(5 分区电源平面) / L5(GND) / L6(Sig+GND)` |
| 压合结构 | **`JLC06161H-3313`** | 板厚 1.6mm，外层 1oz / 内层 0.5oz；建议勾选阻抗控制（50Ω 单端 / 100Ω LPDDR4X 差分 / 90Ω USB 差分） |
| 最小线宽/线距 | **`≥ 3.5 mil (0.09 mm)`** | 本板实测最小线宽 `3.6 mil`，最小线距 `≥ 3.65 mil`，原生严格 `DRC = 0` |
| 最小过孔 | **`0.15 mm` 孔径 / `0.25 mm` 焊盘** | 嘉立创 6 层免费支持 0.15/0.25mm 盘中孔 |
| **过孔工艺（必选！）** | **盘中孔（树脂塞孔 + 电镀填平，POFV）** | 嘉立创 6 层默认免费升级，确保 `RK3566 (BGA-565)`、`LPDDR4X (WFBGA-200)`、`eMMC (FBGA-153)` 回流焊零漏锡 |
| 表面处理 | **沉金（ENIG，1U"）** | 0.40mm 间距 BGA-565 + 0.35mm QFN-68 必选沉金（6 层默认包含） |
| 贴片方式 | **全单面 Top 贴片** | Bottom 面无任何器件，一次过炉 BGA 良率最高 |

## 2. eMMC + TF 卡双启动 & 立创泰山派 / 主线 Linux 对齐

本板硬件引脚与电源树 1:1 对齐 **主线 Linux `rk3566-orangepi-3b.dtsi` 与立创·泰山派（TaiShanPi）核心定义**：
- **双启动支持**：
  - 板载 `U_EMMC`（16GB eMMC 5.1，HS200 1.8V on `VCCIO2`）+ `J_TF`（`TF-01A` on `SDMMC0 / VCCIO3`）。
  - 预算敏感时可**先不焊 `U_EMMC`**，直接烧录 Armbian / Debian / 立创泰山派镜像到 TF 卡插入 `J_TF` 即可启动。
  - 按住 `SW_REC`（将 `SARADC_VIN0` 拉低）再插入 `USB_PWR1`（OTG0）即可进入 Rockchip **Maskrom / Loader** 烧录模式，使用 `RKDevTool` 刷写 eMMC。
- **板载 1.5Mbps 调试串口**：
  - `USB_DBG1` 通过 `CH343P` 直连 `UART2`（`GPIO0_D0_u` RX / `GPIO0_D1_u` TX），插电脑开终端设置 **`1500000 8N1`** 即可实时查看 `RK3566 MiniLoader → U-Boot → Linux Kernel` 启动日志。

## 3. 首次上电 Bring-Up 检查表

1. **冷态对地阻值排查（万用表断电测）**：确认 `VBUS_5V`、`VCC3V3_SYS`、`VCC_3V3`、`VCC_1V8`、`VCC_DDR (1.1V)`、`VCC0V6_DDR (0.6V)`、`VDD_CPU`、`VDD_LOGIC`、`VDD_GPU`、`VDD_NPU`、`PHY_1V05` 无对地硬短路。
2. **限流 5V/1A 上电实测电压**：
   - `VCC3V3_SYS ≈ 3.305V`（TPS54302 `100k/22k` 分压）；
   - `VCC_DDR ≈ 1.096V`（RK809-5 `BUCK3` `10k/27k` 分压）；
   - `VCC0V6_DDR ≈ 0.600V`（SY8089AAAC，由 `PMIC_EXT_EN` 延迟使能，匹配 LPDDR4X `VDDQ` 规范）；
   - `VCC_1V8 ≈ 1.80V`、`VDD_CPU ≈ 0.90V`（RK860-0 @ I2C0 `0x40`）、`VDD_LOGIC/GPU/NPU ≈ 0.90V`、`PHY_1V05 ≈ 1.05V`。
3. **贴片 1 脚方向人工复核**：在嘉立创 SMT 3D 预览页对照丝印 1 脚标记确认 `U1 (RK3566)`、`U_DRAM`、`U_EMMC`、`U_PMIC (RK809-5)`、`U_CPU_BUCK (RK860-0)`、`U_PHY (YT8531C)`、`U_HUB (SL2.1A)`、`U_UART (CH343P)` 方向。

## 4. 零冲突模块化用户扩展指南（HDMI / 蓝牙 / Wi-Fi / MIPI）

本底板在设计之初即为后续增量改版（ECO）和子板扩展保留了 100% 无引脚冲突的完整接口：

| 扩展功能 | 已预留的无冲突 SoC 引脚 & 板载资源 | 用户后续扩展方式 |
|---|---|---|
| **HDMI 2.0 显示输出** | `HDMI_TX_D0..D2_P/N` + `HDMI_TX_CLKP/N` 全部空留；**`HDMI_TX_REXT` (`R_HDMI_RX = 1.62kΩ 0.1%`) 已板载预焊**；`HDMITX_SCL / SDA / CEC / HPD` 已引出至 `J_EXP2` | 增量改版直接放 1 颗 HDMI-A 座 + ESD，拉 4 对 100Ω 差分线接 `U1` 即可，无需改动任何既有网表 |
| **蓝牙 + Wi-Fi 模组** | `SDMMC1` (`GPIO2_A3..B0`) 100% 空留；`UART1_TX/RX` + `BT_REG_ON` + `CLK32K_IN` + `I2C2` 已引出至 `J_EXP1`；`WIFI_REG_ON` 已引出至 `J_EXP2` | 可直接插接蓝牙/Wi-Fi 扩展小板，或在增量改版中直接落位 AP6256 / RTL8821CS 模组 |
| **MIPI DSI 屏 / CSI 摄像头** | `MIPI_DSI_TX0/TX1` 与 `MIPI_CSI_RX` 全部差分通道 100% 空留，`VDDA0V9_IMAGE / VCCA1V8_IMAGE` 模拟电源已接入并退耦 | 增量改版直接加 22P/30P FPC 座即可驱动泰山派同款 MIPI 屏或 OV5695 摄像头 |
| **原生 USB 2.0/3.0 & PCIe** | `USB_HOST2 (V1/V2)`、`USB_HOST3 (Y1/Y2)`、`PCIE20 / SATA` SERDES 全部空留 | 可直接扩展 M.2 NVMe / SATA 或额外原生 USB 口 |
