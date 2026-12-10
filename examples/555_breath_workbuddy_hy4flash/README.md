# 555 锂电池呼吸灯（`🚀 turbo` 1 分 58 秒极速直出范例 · WorkBuddy `hy4flash`）

本工程由 **WorkBuddy + 混元 4 Flash (`hy4flash`)** 在嘉立创 EDA 专业版全在线模式下，通过 `esp32-forge` 的 **`🚀 turbo` 零坐标网表流水线（`scripts/netlist_to_board.py build`）** 一次性端到端自动生成，**总耗时仅 1 分 58 秒（从 `circuit.json` 到原理图 `ERC=0` + PCB `DRC=0` + 2D 实物图仅 98 秒，45° A* 确定性布线仅 4 秒）**。

| 指标 | 实测结果 |
| :--- | :--- |
| **宿主与模型** | Tencent WorkBuddy · `Hunyuan 4 Flash (hy4flash)` |
| **端到端耗时** | **1 分 58 秒**（出板 98 秒，确定性布线 4 秒，0 返工） |
| **板框与层数** | **`50 × 40 mm`** 紧凑 2 层板（圆角 + 4 角 M2.5 定位孔，位于 10×10cm 免费打样窗口内） |
| **器件数量** | 24 颗全贴片（100% 立创官方系统库） |
| **原生 ERC / DRC** | **`ERC = 0`** · **`DRC = 0`（0 飞线）** |
| **布线统计** | `17 / 17` 网络 100% 连通 · `364` 条走线 · `87` 处 45° 倒角 · `61` 过孔 · `0` 失败连接 |

---

## 一、实机渲染预览

| 2D 阻焊实物渲染（50×40mm，USB-C 左贴边 + PH2.0 底贴边） | A3 标准原理图实机渲染（原生 `ERC = 0`） |
| :---: | :---: |
| ![2D 实物渲染](hardware/reports/pcb_2d_preview.png) | ![原理图预览](hardware/reports/schematic_preview.png) |

---

## 二、电路结构说明（64 行零坐标 [`hardware/circuit.json`](hardware/circuit.json) 直出）

- **Type-C 供电与锂电充电**：`USB1`（16P Type-C，`edge: "left"` 开口朝外）配 `R1/R2 = 5.1kΩ` CC 下拉 → `U2`（`TP4056`）+ `R3 = 1.2kΩ`（~1A 充电）+ `D1/D2` 红绿充电指示灯 → `BT1`（`PH2.0` 贴片电池座，`edge: "bottom"` 开口朝外）。
- **555 呼吸核心与输出**：`U1`（低压 CMOS `TLC555`，适配单节 3.0~4.2V 锂电）经 `R7/R8/C5` 振荡，`R9/C6` RC 积分平滑后驱动 `Q1`（`MMBT3904`）控制 `D3`（0805 蓝色 LED）呼吸渐亮渐暗。
- **已知取舍（详见 `circuit.json` 注释）**：本板为 `🚀 turbo` 极速演示样板，未集成 `DW01A` 锂电过放保护与电源开关；若需正式打板保护方案，请参考同仓库的 [`../555_breath_deepseek_dsh/`](../555_breath_deepseek_dsh/)（双 555 真 PWM + `DW01A/FS8205A` 全保护）。

---

## 三、原始实测报告与一键复现

- 原理图原生审计：[`hardware/reports/live_sch_audit.json`](hardware/reports/live_sch_audit.json)（`ercPassed: true, ercCount: 0`）
- PCB 原生审计：[`hardware/reports/live_pcb_audit.json`](hardware/reports/live_pcb_audit.json)（`drcPassed: true, drcCount: 0`）
- 零坐标源网表：[`hardware/circuit.json`](hardware/circuit.json)（仅 64 行，零手动 `(x, y)` 坐标）

```bash
# 在嘉立创 EDA 专业版已启动的情况下，一条命令原地复现全链路：
python <skill_dir>/scripts/netlist_to_board.py build \
  --circuit hardware/circuit.json \
  --project . \
  --session <JLCEDA_SESSION_UUID> \
  --mode turbo
```
