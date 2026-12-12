# 瑞芯微 RK3566 卡片电脑 v1.2 立创商城实料采购清单（143 颗板载器件 / 46 种 LCSC 实料）

> 所有器件 100% 来自嘉立创 EDA 专业版官方系统库并经实时引脚自省核验，全部支持嘉立创 SMT 贴片（Top 单面贴片，Bottom 无器件）。

## 1. 核心芯片与功能器件

| 立创编号 | 型号 / 规格 | 数量 | 位号 | 角色说明 |
|---|---|---:|---|---|
| `C2943786` | **RK3566** (`BGA-565`) | 1 | `U1` | 瑞芯微四核 A55 64-bit SoC（1.8GHz + Mali-G52 + 0.8T NPU + 4K VPU） |
| `C20451711` | **MT53E512M32D1ZW-046 AAT:B** (`WFBGA-200`) | 1 | `U_DRAM` | 美光 2GB 32-bit 双通道 LPDDR4X（1.8V / 1.1V / 0.6V，30/30 AC0..AC29 对齐） |
| `C499919` | **KLMAG1JETD-B041** (`FBGA-153`) | 1 | `U_EMMC` | 三星 16GB eMMC 5.1（HS200 1.8V，支持与 TF 双启动，可不焊改 TF 启动） |
| `C2939628` | **RK809-5** (`QFN-68`) | 1 | `U_PMIC` | 瑞芯微原厂 PMIC（5× Buck + 9× LDO + 2× Switch + RTC + 音频 Codec） |
| `C19188628` | **RK860-0** (`WLCSP-20`) | 1 | `U_CPU_BUCK` | 外置大电流 `VDD_CPU` Buck（I2C0 `0x40`，支持 DVFS 动态调频调压） |
| `C311983` | **TPS54302DDCR** (`SOT-23-6`) | 1 | `U_BUCK3V3` | 5V → `VCC3V3_SYS`（3.305V / 3A 主系统电源） |
| `C78988` | **SY8089AAAC** (`SOT-23-5`) | 1 | `U_BUCK0V6` | 3.3V → `VCC0V6_DDR`（0.60V LPDDR4X 专用 `VDDQ` 电源，由 `PMIC_EXT_EN` 时序使能） |
| `C5357044` | **YT8531C** (`QFN-40`) | 1 | `U_PHY` | 裕太微千兆以太网 RGMII PHY（配 2.2uH 片内 Buck 电感 + 3.3V Strap） |
| `C54408` | **HR911130A** | 1 | `J_ETH` | 汉仁千兆带网络变压器 RJ45（内置指示灯） |
| `C192893` | **SL2.1A** (`SOP-16`) | 1 | `U_HUB` | 4 口高速 USB 2.0 Hub（内置 12MHz 晶振与 3.3V/1.8V LDO） |
| `C2846043` | **CH343P** (`QFN-16`) | 1 | `U_UART` | 沁恒 1.5Mbps 高速 USB 转 `UART2` 调试串口（原生适配 RK3566 `1500000 8N1`） |
| `C5248079` | **AP6256** (`QFN-44 12×12mm P0.90`) | 1 | `U_WIFI` | 正基 BCM43456 双频 2.4G/5G Wi-Fi 5 + 蓝牙 5.0 模组（邮票孔平替 AP6212A `C5289091` / BL-M8821CS1 `C49363616` / RTL8723DS `C2920724`） |
| `C5350875` | **ESD5304D** (`DFN2510P10`) | 2 | `U_ESD1, U_ESD2` | 4 通道超低电容 (`0.4pF`) 直通型高速 ESD 防护阵列（覆盖 HDMI 2.0 全部 4 对 TMDS 差分线） |
| `C8598` | **B5819W** (`SOD-123`) | 1 | `D_HDMI5V` | 1A/40V 肖特基防倒灌二极管（`VBUS_5V` → `HDMI_5V` 隔离保护） |

## 2. 接口、晶振、按键与指示灯

| 立创编号 | 型号 / 规格 | 数量 | 位号 | 角色说明 |
|---|---|---:|---|---|
| `C165948` | `TYPE-C-31-M-12` (16P) | 2 | `USB_PWR1, USB_DBG1` | 5V 供电/OTG0 刷机口 + CH343P 调试口 |
| `C9900057346` | `EAST-USB226X1021` (双层堆叠 USB-A) | 2 | `USB_A1, USB_A2` | 4 口 USB-A 下行输出 |
| `C138388` | `HDMI-001` (19P Type-A 标准母座) | 1 | `J_HDMI` | 板载 HDMI 2.0 4K@60Hz 视频输出母座（前排固定槽孔距上板边 `1.77 mm` 安全留边） |
| `C91145` | `TF-01A` | 1 | `J_TF` | 自弹式 MicroSD / TF 卡槽（SDMMC0 启动/扩展） |
| `C88374` | `U.FL-R-SMT-1(80)` (IPEX-1 50Ω) | 1 | `J_ANT` | 6GHz 50Ω IPEX-1 射频天线座（配双频 2.4G/5G FPC 或棒状天线） |
| `C49256` | `直排针 2.54mm 1×8P` | 2 | `J_EXP1, J_EXP2` | 模块化用户扩展排针（预留 Bluetooth `UART1` / `I2C2` / `HDMI DDC+CEC+HPD` / `WIFI_REG_ON`） |
| `C70590` | `X322524MOB4SI` (24MHz) | 1 | `Y_24M` | RK3566 主时钟 24MHz 晶振 |
| `C280830` | `NX3215SA-32.768kHz` | 1 | `Y_32K` | RK809-5 RTC 32.768kHz 晶振 |
| `C2914306` | `25MHz` (3225 4P) | 1 | `Y_ETH` | YT8531C 千兆 PHY 25MHz 晶振 |
| `C318884` | `TS-1187A-B-A-B` | 3 | `SW_PWR, SW_RST, SW_REC` | 电源键 / 复位键 / Maskrom-Recovery 烧录键 |
| `C72043` | `19-217/GHC-YR1S2/3T` (0603 绿 LED) | 2 | `LED_PWR, LED_RUN` | 电源指示灯 + 系统心跳灯（`GPIO0_C0`） |

## 3. 电感、电容与电阻（立创基础库优先）

| 立创编号 | 型号 / 规格 | 数量 | 位号 | 用途说明 |
|---|---|---:|---|---|
| `C408335` | `MWSA0402S-2R2MT` (2.2uH 4×4mm) | 10 | `L_3V3, L_0V6, L_LOG, L_GPU, L_DDR, L_NPU, L_1V8, L_CPU, L_PHY, L_WL` | 全部 8 路电源 Buck + YT8531C + AP6256 片内 Buck 电感 |
| `C59461` | `22uF 0603 X5R` | 13 | `C_VBUS, C_3V3_*, C_0V6_O1, C_LOG/GPU/DDR_B/NPU/1V8_B, C_PMIN, C_CPU_*` | Buck 输入/输出主储能电容 |
| `C14663` | `100nF 0603 X7R` | 15 | `C_3V3_BT/O2, C_0V6_O2, C_VDC, C_U3V3, C_DR_A/B/C, C_EM_1V8, C_ETH_CT, C_IMG*, C_WL_VBAT2, C_WL_IO, C_HDMI5V` | 高频退耦与自举电容（含 `HDMI_5V` 输出滤波） |
| `C15849` | `1uF 0603 X5R` | 8 | `C_VREF, C_P18A, C_P18D, C_LDO1/2/3/7, C_EM_VDI` | PMIC LDO 与 eMMC VDDI 滤波 |
| `C19702` | `10uF 0603 X5R` | 9 | `C_0V6_IN, C_DR_1V8/1V1/0V6, C_TF_V, C_PHY1V/3V, C_HUB5V, C_WL_VBAT1` | 芯片级储能退耦 |
| `C1647` | `18pF 0603 C0G` | 6 | `C_24M1/2, C_32K1/2, C_E25_1/2` | 3 颗晶振匹配负载电容 |
| `C19666` | `4.7uF 0603 X5R` | 5 | `C_LDO6, C_EM_3V3, C_HUB18, C_HUB33, C_WL_LDO` | LDO / Hub / eMMC / AP6256 VIN_LDO 滤波 |
| `C15008` | `100uF 1206 X5R` | 2 | `C_USBA1, C_USBA2` | USB-A 口热插拔防掉电大电容 |
| `C25804` | `10kΩ 0603 1%` | 19 | `R_VBUS1, R_0V6_FB, R_DDR_F1, R_VDC1/2, R_BAT1/2, R_EXTEN, R_RST/REC/INT/SLP, R_EM_*, R_TF_DET, R_WL_ON, R_BT_ON, R_HD_HPD` | 反馈、上拉与使能/HPD 下拉配置电阻 |
| `C21189` | `0Ω 0603 1%` | 1 | `R_WL_RF` | AP6256 ↔ IPEX-1 50Ω 射频串联匹配跳线电阻 |
| `C23162` | `4.7kΩ 0603 1%` | 4 | `R_MDIO, R_CFGEXT, R_LDO0, R_LDO1` | YT8531C MDIO 上拉与 3.3V RGMII Strap |
| `C23186` | `5.1kΩ 0603 1%` | 4 | `R_CC1, R_CC2, R_DCC1, R_DCC2` | 双 Type-C CC 下拉识别 5V 供电 |
| `C25803` | `100kΩ 0603 1%` | 2 | `R_3V3_EN, R_3V3_F1` | TPS54302 使能与反馈上电阻 |
| `C23350` | `240Ω 0603 1%` | 2 | `R_ZQ_SOC, R_ZQ_DR` | LPDDR4X SoC & DRAM ZQ 校准电阻 |
| `C4190` | `2.2kΩ 0603 1%` | 4 | `R_I2C0_S, R_I2C0_D, R_HD_SCL, R_HD_SDA` | I2C0（RK809-5 + RK860-0）及 HDMI 2.0 DDC（SCL/SDA）总线强上拉 |
| `C21190` | `1kΩ 0603 1%` | 2 | `R_LED_PWR, R_LED_RUN` | 状态 LED 限流电阻 |
| `C881184` | `20kΩ 0603 1%` | 1 | `R_VBUS2` | `USB_OTG0_VBUSDET` 5V→3.3V 分压电阻 |
| `C31850` | `22kΩ 0603 1%` | 1 | `R_3V3_F2` | TPS54302 `VCC3V3_SYS` 反馈下电阻（`0.596*(1+100/22)=3.305V`） |
| `C22967` | `27kΩ 0603 1%` | 1 | `R_DDR_F2` | RK809-5 `BUCK3` 反馈下电阻（`0.8*(1+10/27)=1.096V VCC_DDR`） |
| `C22908` | `2.49kΩ 0603 1%` | 1 | `R_BIAS` | YT8531C `RBIAS` 精密参考电阻 |
| `C861734` | `1.62kΩ 0603 0.1%` | 1 | `R_HDMI_RX` | RK3566 `HDMI_TX_REXT` 精密参考电阻（板载 HDMI 2.0 PHY 校准） |
