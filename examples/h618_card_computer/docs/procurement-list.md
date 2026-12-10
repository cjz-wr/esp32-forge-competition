# 采购清单（H618-Full-Discrete-SBC · v4.0 148 件投板版）

> **采购原则**：全部板载元器件 100% 采用**立创商城（LCSC）实料编号**（与 [BOM_H618_Full_Discrete_SBC.csv](../hardware/manufacturing/BOM_H618_Full_Discrete_SBC.csv) 逐项一致），零核心板；v3.0/v4.0 新增的全部 66 颗无源件均选用**立创 SMT 基础库**（`C1525`, `C52923`, `C19666`, `C19702`, `C59461`, `C15008`, `C25804`, `C23162`, `C22775`, `C408335`）；**投板前务必向立创/卖家核对 `AXP313A`（`C5365290`）默认 OTP 型号版本为 H618/LPDDR4 版（DCDC3 上电默认 1.1V，而非 1.35V/1.5V DDR3 版）**。

## 1. 板载元器件清单（立创商城 LCSC，共 38 项 / 148 颗）

| 序号 | 数量 | 位号 | 型号 / 规格 | 封装 | 立创编号（LCSC） |
|---:|---:|---|---|---|---|
| 1 | 1 | `U1` | Allwinner H618 SoC | `BGA-284_L14.0-W12.0-P0.65-TL` | `C9900058061` |
| 2 | 1 | `U_DRAM` | MT53E512M32D1ZW-046 AAT:B（2GB LPDDR4X） | `WFBGA-200_L14.5-W10.0-BL` | `C20451711` |
| 3 | 1 | `U_PMIC1` | AXP313A（3×Buck + 2×LDO PMIC，核对 1.1V LPDDR4 OTP） | `QFN-20_L3.0-W3.0-P0.40-BL-EP1.7` | `C5365290` |
| 4 | 1 | `U_PHY` | YT8531C（千兆 RGMII PHY） | `QFN-40_L5.0-W5.0-P0.40-BL-EP3.7` | `C5357044` |
| 5 | 1 | `U_FLASH` | W25Q128JVSIQ（16MB SPI Nor Flash） | `SOIC-8` | `C113767` |
| 6 | 1 | `U_HUB` | SL2.1A（4 端口 USB 2.0 Hub） | `SOP-16` | `C192893` |
| 7 | 1 | `U_UART1` | CH340C（免晶振 USB 转串口） | `SOP-16` | `C84681` |
| 8 | 1 | `U_LDO1` | AMS1117-3.3（外设 3.3V 稳压） | `SOT-223-3` | `C6186` |
| 9 | 1 | `U_AMP` | NS8002（3W AB 类音频功放） | `SOP-8` | `C189960` |
| 10 | 1 | `U_WIFI` | RTL8189ES-M（SDIO Wi-Fi 模组） | `WIFI-SMD_13P_L14.0-W12.5` | `C9900015156` |
| 11 | 1 | `ANT1` | IPX20279-001E（1 代 IPEX 座） | `ANT-SMD_KH-IPEX-K501-29` | `C9900014079` |
| 12 | 1 | `J_ETH` | HR911130A（带变压器千兆 RJ45） | `RJ45-TH_HR911130A` | `C54408` |
| 13 | 2 | `USB_A1,USB_A2` | EAST-USB226X1021（双层堆叠 USB-A，共 4 口） | `USB-TH_EAST-USB226X1021B` | `C9900057346` |
| 14 | 2 | `USB_PWR1,USB_DBG1` | TYPE-C-31-M-12（16P Type-C 母座） | `USB-C_SMD-TYPE-C-31-M-12_1` | `C165948` |
| 15 | 1 | `J_TF` | TF-01A（自弹式 MicroSD 卡座） | `TF-SMD_TF-01A` | `C91145` |
| 16 | 1 | `J_LCD` | 2.54mm 1×8P 直排针 | `HDR-TH_8P-P2.54-V-M` | `C49256` |
| 17 | 1 | `J_SPK` | PH-2AW（2.0mm 2P 喇叭座） | `CONN-TH_2P-P2.00` | `C2904958` |
| 18 | 4 | `L4,L5,L6,L_PHY` | MWSA0402S-2R2MT（2.2uH 功率电感，含 `YT8531C REG_O` 电感） | `IND-SMD_L4.4-W4.2` | `C408335` |
| 19 | 1 | `Y1` | X322524MOB4SI（24MHz 主晶振） | `CRYSTAL-SMD_3225` | `C70590` |
| 20 | 1 | `Y2` | 25MHz（以太网 PHY 晶振） | `CRYSTAL-SMD_3225` | `C2914306` |
| 21 | 1 | `LED2` | 19-217/GHC-YR1S2/3T（绿色指示灯） | `LED0603` | `C72043` |
| 22 | 36 | `C_1V8_1..2,C_3V3S1..2,C_AMP2,C_CPU2..4,C_D4C..6C,C_DR7..12,C_DR15..16,C_GPU2..4,C_HUB18B,C_LDO2,C_PHY3..4,C_PHY6..7,C_PHYRST,C_PMIN3..4,C_RST1,C_U3,C_USBA3..4,C_VIN2` | 100nF 16V X7R 高频贴身去耦（CL05B104KO5NNNC，基础库） | `C0402` | `C1525` |
| 23 | 14 | `C1,C7,C8,C10..13,C_DR2..3,C_FL1,C_PHY2,C_SOC1..3` | 100nF 50V X7R 陶瓷电容（CC0603KRX7R9BB104） | `C0603` | `C14663` |
| 24 | 2 | `C_DR13,C_DR14` | 1uF 10V X5R 陶瓷电容（CL05A105KA5NQNC，基础库） | `C0402` | `C52923` |
| 25 | 8 | `C_A2,C_DL2,C_DR4,C_DXLDO,C_RTC1,C_VRA1..2,C_VREF1` | 1uF 16V X7R 陶瓷电容（CL10A105KB8NNNC） | `C0603` | `C15849` |
| 26 | 4 | `C_A2B,C_DL2B,C_HUB18,C_HUB33` | 4.7uF 10V X5R 陶瓷电容（CL10A475KO8NNNC，基础库） | `C0603` | `C19666` |
| 27 | 15 | `C3,C4,C6,C9,C14,C_AMP1,C_D4..6,C_DR1,C_DR6,C_PHY1,C_PHY5,C_PMIN1,C_TF1` | 10uF 10V X5R 陶瓷电容（CL10A106KP8NNNC，基础库） | `C0603` | `C19702` |
| 28 | 9 | `C_CPU1,C_D4B..6B,C_DR5,C_GPU1,C_LDO1,C_PMIN2,C_VIN1` | 22uF 10V X5R 大容量滤波（CL10A226MQ8NRNC，基础库） | `C0603` | `C59461` |
| 29 | 2 | `C_USBA1,C_USBA2` | 100uF 10V USB-A 热插拔储能（CL31A107MQHNNNE，基础库） | `C1206` | `C15008` |
| 30 | 4 | `C_P1,C_P2,C_X1,C_X2` | 18pF 晶振匹配电容（CL10C180JB8NNNC） | `C0603` | `C1647` |
| 31 | 3 | `R2,R5,R6` | 1kΩ 1% 电阻 | `R0603` | `C21190` |
| 32 | 10 | `R7..10,R_FEL,R_IRQ1,R_ODT1,R_ODT2,R_PON1,R_RST1` | 10kΩ 1% 电阻（含 LPDDR4 `ODT_CA_A/B` 上拉与 `SYS_RESET` 上拉） | `R0603` | `C25804` |
| 33 | 4 | `R_CFGEXT,R_LDO0,R_LDO1,R_MDIO` | 4.7kΩ 1% 电阻（`YT8531C` MDIO 上拉 + 3.3V RGMII Strap，基础库） | `R0603` | `C23162` |
| 34 | 4 | `R1,R3,R4,R12` | 5.1kΩ 1% 电阻（Type-C CC 下拉） | `R0603` | `C23186` |
| 35 | 1 | `R_BIAS` | 2.49kΩ 1% 电阻（YT8531C 偏置） | `R0603` | `C22908` |
| 36 | 3 | `R_REXT,R_SCL1,R_SDA1` | 2.2kΩ 1% 电阻 | `R0603` | `C4190` |
| 37 | 2 | `R_ZQ1,R_ZQ2` | 240Ω 1% 电阻（LPDDR4X ZQ 校准） | `R0603` | `C23350` |
| 38 | 1 | `R_CKTERM` | 100Ω 1% 电阻（LPDDR4 `DDR_CK_P/N` 差分终端，基础库） | `R0603` | `C22775` |

## 2. 板外配套件（淘宝 / 京东 / 拼多多通用件）

| 配件 | 规格要求 | 接口对接 |
|---|---|---|
| 2.4GHz Wi-Fi 天线 | 1 代 IPEX 端子（FPC 贴片或外置棒状天线） | `ANT1` |
| 1.54"~2.4" SPI TFT 屏幕 | 3.3V 供电，引脚序 `GND-VCC-SCK-MOSI-RES-DC-CS-BLK` | `J_LCD`（务必核对实物丝印线序后再通电） |
| 腔体小喇叭 | 8Ω 1W~2W，带 PH2.0 2P 端子 | `J_SPK` |
| MicroSD (TF) 卡 | ≥ 16GB Class10/U1（烧录 **Orange Pi Zero 3 主线 U-Boot / Armbian Linux 镜像**） | `J_TF` |
| 电源适配器 | 5V / 3A Type-C 供电头（或支持 5V 输出的 PD 电源） | `USB_PWR1` |
| 调试数据线 | USB-A/C 转 Type-C 数据线（接 `CH340C` 串口 `115200 8N1`） | `USB_DBG1` |
