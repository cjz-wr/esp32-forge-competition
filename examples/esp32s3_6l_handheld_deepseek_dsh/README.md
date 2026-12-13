# ESP32-S3 手持多功能板（esp32s3-handheld v1.0）

嘉立创 EDA 专业版工程，`.eprj3` 在 `hardware/` 下（在线工程名 `esp32s3-handheld`）。
2.54 排针 + FPC 双接口 LCD、I2S 音频、六轴惯性、气压、湿度、microSD、锂电池/USB 双供电、原生触摸预留。

## 1. 板子规格

| 项目 | 参数 |
| :-- | :-- |
| 尺寸 | **63.0 × 72.0 mm**（嘉立创 10×10cm 免费打样范围内） |
| 层数 | **6 层**（Top / GND / Sig / +3V3 / GND / Bottom） |
| 板厚 / 工艺 | 1.6 mm，沉金或喷锡，免费券兼容过孔 12/18 mil |
| 元件 | 65 颗 / 36 种料，全部立创商城官方系统库料号 |
| 供电 | USB-C 5V 或 1S 锂电（PH2.0 座 + 拨动开关），VSYS 经 SS34 OR-ing |
| 3.3V | SY8089 2A 同步 Buck（VSYS → 3.3V，满载满足屏幕背光 + 音频同时拉流） |

## 2. 功能与器件

| 功能 | 器件 | LCSC |
| :-- | :-- | :-- |
| 主控 | ESP32-S3-WROOM-1-N16R8（16MB Flash / 8MB PSRAM） | C2913202 |
| LCD · FPC | 0.5 mm 24P 翻盖式 FPC 座（板左边缘，竖向） | C7430270 |
| LCD · 排针 | 2.54 mm 1×8P 母排（与 FPC 同一 SPI 总线并联） | C492405 |
| 背光 | AO3400A 低边 MOSFET PWM 调光 + 10k 下拉 | C20917 |
| 音频 | NS4168 I2S 3W D 类功放 + PH2.0 喇叭座 | C910588 |
| 惯性 | BMI323 六轴（加速度 + 陀螺，I2C 0x68，INT1→GPIO4） | C5368700 |
| 气压 | BMP390L（I2C 0x76，INT→GPIO21） | C2684802 |
| 湿度 | SHT40-AD1P（I2C 0x44，±1.8%RH） | C45924513 |
| 存储 | TF-01A microSD 自弹座（SPI 共用总线，CS=GPIO14） | C91145 |
| 充电 | TP4056 1A + DW01A/FS8205A 保护 + 双色状态灯 | C16581 / C14213 / C16052 |
| 电源路径 | 双 SS34 OR-ing（插 USB 无电池也能开机） | C8678 |
| 降压 | SY8089AAAC 2A + 4.7µH 屏蔽电感 | C78988 / C22463934 |
| 触摸 | 原生触摸预留：GPIO1 / GPIO2 引到 1×3P 排针（TOUCH1 / TOUCH2 / GND） | C492402 |

## 3. GPIO 分配（详见 `spec/pinmap.json`）

| 网络 | GPIO | 模组脚 | 说明 |
| :-- | :-- | :-- | :-- |
| TOUCH1 | GPIO1 | 39 | 原生触摸通道 1（后续触摸按钮） |
| TOUCH2 | GPIO2 | 38 | 原生触摸通道 2（备用） |
| IMU_INT | GPIO4 | 4 | BMI323 INT1 |
| I2C_SCL | GPIO5 | 5 | 传感器总线 SCL（4.7k 上拉） |
| I2C_SDA | GPIO6 | 6 | 传感器总线 SDA（4.7k 上拉） |
| AMP_CTRL | GPIO7 | 7 | NS4168 使能/静音 |
| I2S_BCLK | GPIO15 | 8 | I2S 位时钟 |
| I2S_LRCK | GPIO16 | 9 | I2S 左右时钟 |
| I2S_DOUT | GPIO17 | 10 | I2S 数据 |
| LCD_BL | GPIO18 | 11 | 背光 PWM（经 AO3400A） |
| LCD_RST | GPIO8 | 12 | 屏复位 |
| LCD_DC | GPIO9 | 17 | 屏数据/命令 |
| LCD_CS | GPIO10 | 18 | 屏片选 |
| SPI_MOSI | GPIO11 | 19 | 屏 + SD 共用 MOSI |
| SPI_SCK | GPIO12 | 20 | 屏 + SD 共用 SCK |
| SPI_MISO | GPIO13 | 21 | SD MISO |
| SD_CS | GPIO14 | 22 | SD 片选 |
| BARO_INT | GPIO21 | 23 | BMP390L 中断 |
| USB_DN / DP | GPIO19 / 20 | 13 / 14 | 原生 USB（与 USB-C 直连） |

> 已避开 strapping 脚（GPIO0/3/45/46）与 Octal PSRAM 占用脚（GPIO35~37）。

## 4. FPC 24P 定义（板左边缘，J_FPC1）

| 脚 | 网络 | 脚 | 网络 |
| :-- | :-- | :-- | :-- |
| 1, 2 | GND | 13~19 | NC |
| 3, 4 | +3V3 (VCC / IOVCC) | 20 | LEDA（经 0R 到 +3V3） |
| 5 | LCD_CS | 21~24 | LEDK（接背光 MOSFET 漏极） |
| 6 | LCD_DC | 25, 26 | GND（固定焊耳） |
| 7 | SPI_SCK | | |
| 8 | SPI_MOSI | | |
| 9 | LCD_RST | | |
| 10~12 | NC | | |

**注意**：这是市面常见的 SPI-24P 屏通用顺序。不同屏厂 24P 排列差异较大（尤其背光脚位），
打板前请拿实际屏的 datasheet 核对；若不同，改 `hardware/circuit.json` 中 `J_FPC1` 的网络表后重跑 ECO 即可，
也可以用 2.54 排针（J1）接成品屏模块绕开 FPC。

## 5. 电源架构

```
USB-C 5V ─┬─ SRV05-4 ESD
          └─ SS34 ─┐
                   ├─ VSYS ─┬─ SY8089 Buck ─→ +3V3（MCU/屏/传感器/SD）
TP4056 ─→ BAT+ ─→ DW01A+FS8205A ─→ SW(MSK12C02) ─→ SS34 ─┘
                                                          └─ NS4168 功放（直取 VSYS）
```

- 只插 USB 不接电池也能正常工作（OR-ing 二极管自动选择）。
- 音频功放直接吃 VSYS，避免 3.3V 被大电流拉跌。

## 6. 交互与接口位置

| 位置 | 器件 |
| :-- | :-- |
| 左边缘上→下 | J_TOUCH(1×3P) / J_FPC1(24P FPC) / J1(1×8P 排针) / SW3(电源拨动) |
| 底边 | USB1(Type-C) / SP1(喇叭 PH2.0) |
| 右边缘 | BT1(电池 PH2.0) / SW2(复位) / SW1(BOOT) |
| 右上 | TF1(microSD，插口朝右) |
| 顶部 | U1（ESP32-S3 模组，天线端朝板外） |

**结构注意**：ESP32-S3 模组天线端悬出板边约 6 mm（RF 净空的常规做法），做外壳时请在该侧留出 8~10 mm 空腔，且不要放金属件。

## 7. 丝印（26 条功能标注，全部在顶层，零遮挡）

| 位置 | 丝印内容 |
| :-- | :-- |
| 板中下方（Top） | `ESP32-S3 HANDHELD v1.0` 板名 + 版本 |
| 左上 J_TOUCH | `TOUCH` / `T1` / `T2` / `GND`（逐脚） |
| 左中 J_FPC1 | `LCD FPC`，脚标 `GND` `3V3` `DC` `CS` `BLK` |
| 左下 J1 | `LCD`，脚标 `GND` `3V3` `DC` `CS` `BLK` |
| 底边 | `USB-C 5V`（USB1）、`SPK` + `SP+` / `SP-` 极性（SP1）、`PWR`（SW3） |
| 右侧 | `BAT` + `BATP` / `BATN` 极性（BT1）、`TF CARD`（TF1，插口侧竖排） |
| 右下 | `BOOT`（SW2）、`RST`（SW1） |
| 中区指示灯 | `CHG`（充电中）、`FULL`（充满） |

> 所有功能丝印均置于 **Top Silk（layer 3）**，无镜像文字；底层不放假丝印。
> 校验：`pad_overlaps = 0`、`via_overlaps = 0`、`silk_line_overlaps = 0`、`text_overlaps = 0`。

## 8. 制造包（`hardware/manufacturing/`）

- `Gerber.zip` — 打板文件（6 层，63×72mm）
- `BOM_LCSC.csv` — 36 种料，全部立创料号
- `PickAndPlace.csv` — SMT 坐标
- `esp32s3-handheld.epro2` — 工程备份

设计检查结果见 `hardware/reports/`：
- 原理图 ERC = **0**（3 页，65 元件）
- PCB 布线：飞线 = **0**，间距/短路错误 = **0**
- 剩余 1 项 `Netlist Error`：原理图与 PCB 网表的比对提示（板上有 30 个引脚做了 NC 标记导致），不影响打板与生产。

## 9. 后续可选增强

- 触摸按钮：直接把弹簧/铜箔电极焊到 J_TOUCH 的 TOUCH1 脚，固件读 GPIO1 的 touch 通道；要独立 IC 就换成 TTP223 贴片位。
- 音频：需要更大音量时把 NS4168 换成 MAX98357A（引脚兼容 I2S 三线）。
- 传感器：BMP390L 已有中断脚，可做低功耗高度变化唤醒。
