# 嘉立创 6 层 BGA 打板、SMT 与 Linux 启动指南（H618-Full-Discrete-SBC · v4.0）

## 1. 嘉立创（JLCPCB）6 层板下单参数

直接上传 [Gerber_H618_Full_Discrete_SBC.zip](../hardware/manufacturing/Gerber_H618_Full_Discrete_SBC.zip)，按以下参数下单：

| 参数项 | 推荐选项 | 说明 |
|---|---|---|
| 板子尺寸 | **`98.0 × 85.0 mm`** | `≤ 10 × 10 cm`，6 层板紧凑尺寸 |
| PCB 层数 | **6 层板** | `Top(Sig+GND) / L2(GND) / L3(Sig) / L4(5 分区电源平面) / L5(GND) / Bottom(Sig+GND)` |
| 压合结构 | **`JLC06161H-3313`**（标准 6 层阻抗控制叠层） | 板厚 1.6mm，外层 1oz / 内层 0.5oz；建议勾选阻抗控制（50Ω 单端 / 100Ω DDR 差分 / 90Ω USB 差分） |
| 最小线宽/线距 | **`≥ 3.5 mil (0.09 mm)`** | 本板实测最小线宽 `3.55 mil`，最小间距 `≥ 3.55 mil`，原生严格 DRC = 0 |
| 最小过孔 | **`0.15 mm` 孔径 / `0.30 mm` 焊盘** | 嘉立创 6 层免费支持 |
| **过孔工艺（必选！）** | **盘中孔（树脂塞孔 + 电镀填平，POFV）** | 嘉立创 6 层默认免费升级，确保 `H618` 与 `LPDDR4X` BGA 盘中孔回流焊不漏锡 |
| 表面处理 | **沉金（ENIG，1U"）** | BGA-284 + WFBGA-200 + 0.40mm QFN-40 必选沉金（6 层默认包含） |
| 阻焊颜色 | 蓝色 / 绿色 / 哑黑均可 | 2D 效果图以蓝色阻焊 + 沉金渲染 |

## 2. SMT 贴片与投板前两项人工核验

- 直接在嘉立创 SMT 页面上传 [BOM_H618_Full_Discrete_SBC.csv](../hardware/manufacturing/BOM_H618_Full_Discrete_SBC.csv)（38 项 / 148 颗）与 [CPL_H618_Full_Discrete_SBC.csv](../hardware/manufacturing/CPL_H618_Full_Discrete_SBC.csv)。
- 本板为 **全单面贴片（Top 面 100% 器件，Bottom 面无器件）**，单面回流焊 BGA 良率更高。
- **⚠️ 投板前必须人工确认的 2 件事**：
  1. **`AXP313A` OTP 电压版本确认**：向立创商城客服或供货商核对 `C5365290` 的出厂 OTP 默认配置为 **全志 H618 + LPDDR4 版（DCDC3 默认 1.1V）**；若买到 DDR3 版本（DCDC3 默认 1.35V/1.5V），首次上电可能过压击穿 1.1V LPDDR4X！
  2. **嘉立创 SMT 贴片预览页复核 1 脚方向**：在立创 SMT 网页 3D 确认页，对照丝印圆点再次核验 `U1 (H618)`、`U_DRAM (MT53E512M32D1ZW)`、`U_PMIC1 (AXP313A)`、`U_PHY (YT8531C)`、`U_HUB (SL2.1A)`、`U_UART1 (CH340C)`、`U_WIFI (RTL8189ES-M)` 的 1 脚旋转角（必要时在 SMT 预览页一键旋转修正）。

## 3. 首次上电 Bring-Up 与 Linux 系统启动指南

1. **冷测对地阻值（断电万用表欧姆档）**：
   - 检查 `VBUS_5V`、`+3V3`、`+3V3_SOC`、`+1V8`、`VCC_DRAM (1.1V)`、`VDD_CPU`、`VDD_GPU_SYS`、`PHY_1V05` 对 `GND` 无直接短路（`VDD_CPU / VDD_GPU_SYS / VCC_DRAM` 正常静态冷态阻值通常为几十至几百欧姆）。
2. **限流上电测电压（5V / 限流 1.0A）**：
   - 接入 `USB_PWR1`，确认 `LED2`（3.3V 指示灯）亮起；
   - 实测各轨电压：`+3V3 ≈ 3.30V`、`+1V8 ≈ 1.80V`、`VCC_DRAM ≈ 1.10V`、`VDD_CPU ≈ 0.90~1.05V`、`VDD_GPU_SYS ≈ 0.90~0.95V`、`PHY_1V05 ≈ 1.05V`。
3. **烧录镜像与串口观察启动**：
   - 本板引脚定义（`AXP313A` I2C/PMIC_IRQ `PC9` + LPDDR4 `MAP_0` + `YT8531C` RGMII `PI0~PI16` + `SDC0` `PF0~PF6` + `UART0` `PH0/PH1` + `SPI0` `PC0~PC3`）**高度对齐 Orange Pi Zero 3 主线硬件定义**；
   - 推荐直接下载 **Armbian for Orange Pi Zero 3（2GB LPDDR4 版）** 镜像烧录至 TF 卡插入 `J_TF`；
   - 将 `USB_DBG1` 接电脑打开串口终端（`115200 8N1`），上电即可看到 `U-Boot SPL` → `DRAM: 2048 MiB` → `Linux Kernel` 启动日志；
   - 如需首测保守频率排查 DDR，可在主线 U-Boot 编译 `orangepi_zero3_defconfig` 时将 `CONFIG_DRAM_CLK` 设为 `672` 或 `720` MHz 先跑通，再提至 `792` MHz 并用 `memtester` 烤机；
   - 如需通过 `USB_PWR1` 进入全志原生 FEL 刷机模式，上电前短接 `R_FEL` 测试点对地即可。
