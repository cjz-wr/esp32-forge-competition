# 嘉立创 6 层 BGA 打板与上电调试指南（H618-Full-Discrete-SBC）

## 1. 嘉立创（JLCPCB）6 层板下单参数

直接上传 [Gerber_H618_Full_Discrete_SBC.zip](../hardware/manufacturing/Gerber_H618_Full_Discrete_SBC.zip)，按以下标准参数下单（均在嘉立创 6 层常规能力范围内，无超工艺加价项）：

| 参数项 | 推荐选项 | 说明 |
|---|---|---|
| 板子尺寸 | **`98.0 × 85.0 mm`** | `≤ 10 × 10 cm`，满足 6 层高密板紧凑尺寸与优惠门槛 |
| PCB 层数 | **6 层板** | 叠层：`Top(Sig+GND) / L2(GND) / L3(Sig/DDR) / L4(5 分区大电流实心电源平面：VBUS_5V + VDD_CPU + VDD_GPU_SYS + VCC_DRAM + +3V3) / L5(GND) / Bottom(Sig+GND)`（共 9 块实心覆铜平面） |
| 压合结构 | **`JLC06161H-3313`**（标准 6 层阻抗叠层） | 板厚 1.6mm，外层 1oz / 内层 0.5oz |
| 最小线宽/线距 | **`≥ 3.5 mil (0.09 mm)`** | 本板实测最小线宽 `3.55 mil`，最小间距 `≥ 3.54 mil`，原生 DRC = 0 |
| 最小过孔 | **`0.15 mm` 孔径 / `0.30 mm` 焊盘** | 嘉立创 6 层免费支持 0.15/0.30mm 盘中孔 |
| **过孔工艺（关键！）** | **盘中孔（树脂塞孔 + 电镀填平，Via-in-Pad POFV）** | **必选！** 嘉立创 6~20 层板默认免费升级树脂塞孔电镀填平，保障 `H618` 与 `LPDDR4X` BGA 盘中孔回流焊不漏锡 |
| 表面处理 | **沉金（ENIG，1U"）** | BGA-284 + WFBGA-200 + 0.40mm QFN-40 强烈建议沉金（嘉立创 6 层默认含沉金） |
| 阻焊颜色 | 蓝色 / 绿色 / 哑黑均可 | 2D 效果图以蓝色阻焊 + 沉金渲染 |

## 2. SMT 贴片下单说明

- 直接在嘉立创 SMT 页面上传 [BOM_H618_Full_Discrete_SBC.csv](../hardware/manufacturing/BOM_H618_Full_Discrete_SBC.csv) 与 [CPL_H618_Full_Discrete_SBC.csv](../hardware/manufacturing/CPL_H618_Full_Discrete_SBC.csv)。
- 本板为 **全单面贴片（Top 面 100% 器件，Bottom 面无器件）**，单面回流焊成本低、BGA 良率高。
- `U1`（Allwinner H618）、`U_DRAM`（LPDDR4X）、`U_PMIC1`（AXP313A）、`U_PHY`（YT8531C）建议务必走嘉立创 SMT 机贴 + X-Ray 抽检，插件接口（`J_ETH`、`USB_A1/A2`、`J_LCD`、`J_SPK`）可按需选机贴波峰焊或自行手焊。

## 3. 首次上电 Bring-Up 检查清单

1. **冷测对地阻值（断电万用表蜂鸣档/欧姆档）**：
   - 检查 `VBUS_5V`、`+3V3`、`+3V3_SOC`、`+1V8`、`VCC_DRAM`（1.1V）、`VDD_CPU`、`VDD_GPU_SYS` 对 `GND` 均无短路。
2. **首次接入 5V 限流电源（建议限流 1.0A）**：
   - 接入 `USB_PWR1`，确认 `LED2`（3.3V 电源灯）点亮；
   - 测量各路电源轨：`+3V3 ≈ 3.30V`、`+1V8 ≈ 1.80V`、`VCC_DRAM ≈ 1.10V`、`VDD_CPU ≈ 0.90~1.05V`、`VDD_GPU_SYS ≈ 0.90V`。
3. **串口与刷机测试**：
   - 将 `USB_DBG1` 连接电脑，打开串口终端（`115200 8N1`）；
   - 将烧录好 H618 Linux / Armbian 镜像的 TF 卡插入 `J_TF`，重新上电观察 U-Boot / Kernel 启动日志；
   - 如需通过 `USB_PWR1` 进入全志 FEL 刷机模式，可在上电前短接 `R_FEL` 测试点至地。
