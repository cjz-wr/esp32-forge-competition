# 555 锂电池呼吸灯板（Type-C 充电）· 555-LiBreath-TypeC

单节 3.7V 锂电池供电、Type-C 口 5V 充电、双 555 架构做真实 PWM 呼吸的纯分立小板。
**嘉立创 EDA 专业版工程内实测：原生 ERC = 0，原生 DRC = 0（飞线 0）。**

| 项目 | 参数 |
| :--- | :--- |
| 板框 | 66 × 50 mm，2 层，1.6mm，圆角 R3 |
| 供电 | 1S 锂电 3.0 ~ 4.2V（PH2.0 电池座） |
| 充电 | Type-C 5V 输入 → TP4056，PROG = 1.2kΩ → 恒流 ≈ 1A |
| 保护 | DW01A + FS8205A：过充 4.25V / 过放 2.5V / 过流 3A 级 |
| 呼吸周期 | ≈ 1.7 s（0.58 Hz） |
| 调光 | 二次 PWM ≈ 0.7 ~ 1.4 kHz，占空比 8% ~ 77% |
| 呼吸灯电流 | ≈ 15 mA 峰值 @3.7V（100Ω + 绿色 0805） |
| 待机 | 关机拨到 OFF 后整板断电；开机静态电流由 2×TLC555 决定（µA 级） |
| 元件 | 39 个，100% 立创官方系统库（见 BOM.csv） |

![2D 实物](board_2d_top.png)

## 1. 电路怎么工作

```
Type-C 5V ──► TP4056（1A 恒流/恒压）──► B+ ──► 电芯
                │                        │
                ├─ CHRG#/STDBY# ─► LED2 红（充电中）/ LED3 绿（充满）
                │                        │
                └──────────────►  DW01A + FS8205A（B-/P- 串联双 MOS 保护）
                                          │
                          P+ ──► SW1 电源开关 ──► VCC_555（3.0~4.2V）
                                                      │
   U1 TLC555 慢速三角波 0.58Hz ──► RC 平滑 ──► Q1 射随 ──► U2 pin5（控制电压）
                                                      │
   U2 TLC555 PWM（占空比随 pin5 电压扫动）──► Q2 AO3400A 低边 ──► LED1 呼吸
```

**关键点（为什么是两颗 555）**

- 单颗 555 直接驱动 LED 只能得到"闪"，要"呼吸"必须让占空比连续变化。
- `U1` 接成 0.58Hz 方波（R1 47k + R2 100k + C1 10µF），输出经 `R3 100k + C2 4.7µF`（τ≈0.47s）平滑成三角波，
  再由 `Q1 MMBT3904` 射极跟随器低阻输出到 `U2` 的 CONT(pin5)。
- `U2` 是 ~1kHz 的 PWM（R15/R16 4.7k + C3 100nF）。TLC555 的上比较阈值等于 pin5 电压、下阈值等于 pin5/2，
  所以 pin5 一摆动，充放电时间比就跟着变：占空比从 ≈8% 扫到 ≈77%，肉眼看就是平滑呼吸（PWM ≥700Hz 无频闪）。
- LED 由 `Q2 AO3400A` 低边开关驱动，不用 555 输出直接拉电流（TLC555 输出能力只有十几 mA）。

**充电部分**：`R13/R14 = 5.1kΩ` 是 Type-C 的 CC1/CC2 下拉（声明自己是 5V/1.5A 的 Sink，否则 C-to-C 线不出电）；
`U3 TEMP` 接地 = 关闭 NTC 检测；`C8 10µF + C9 100nF` 是输入去耦，`C10 100nF` 是 DW01A 的电源滤波。

## 2. 上电与使用

1. 电池插 `J2`（PH2.0，注意红黑极性：pin1 = B+，pin2 = B-）。
2. Type-C 插 5V：`LED2` 红亮 = 正在充电；`LED3` 绿亮 = 充满（TP4056 判满后自动停充）。
3. `SW1` 侧拨到 ON：`LED1` 开始呼吸；拨到 OFF 整板断电。
4. 首次上电建议：先不插电池，只插 Type-C，用万用表量 `B+` 对 `GND` 应有 ≈4.2V（充电电压），确认充电链路 OK 再插电池。

> 若发现拨到 ON 后不亮、拨到 OFF 反而亮：说明 `SW1` 公共端与常开端与丝印方向相反，把开关拨到另一档即可（MSK12C02 为 1/2/3 三端 SPDT，本版把 2 脚当公共端）。

## 3. 工程文件

| 文件 | 说明 |
| :--- | :--- |
| [`circuit.json`](../hardware/circuit.json) | 唯一真源：零坐标网表（分组 + 位号 + 网表 + NC） |
| [`sch_blueprint.json`](../hardware/sch_blueprint.json) / [`pcb_blueprint.json`](../hardware/pcb_blueprint.json) | 编译器生成的原理图 / PCB 蓝图 |
| [`sch_blueprint_fixed.json`](../hardware/sch_blueprint_fixed.json) | 经 `sch_autofix --auto-fit` 分区扩框后的原理图蓝图 |
| [`BOM.csv`](BOM.csv) | 39 个位号 + 立创编号，可直接上传嘉立创下单 |
| [`board_2d_top.png`](board_2d_top.png) / [`board_copper.png`](board_copper.png) | 2D 实物渲染图 / 铜箔+丝印图 |
| [`schematic.png`](schematic.png) | 原理图 A3 全幅预览 |
| `../hardware/reports/*.json` | ERC、DRC、引脚/焊盘、走线计划的原始实测数据 |

## 4. 本板实测数据（非伪造，来自嘉立创 EDA 原生检查）

```json
// hardware/reports/live_sch_audit.json
{"kind":"sch","ercPassed":true,"ercCount":0}

// hardware/reports/live_pcb_audit.json
{"kind":"pcb","drcPassed":true,"drcCount":0}

// hardware/reports/route_plan.json
{"passed":true,"routed_nets":28,"track_count":617,"via_count":88,
 "chamfered_corners":144,"gnd_stitch_vias":29,"failed_connections":[]}
```

## 5. 设计取舍 / 已知约束（打板前请看一眼）

1. **USB-C 金属外壳**：`J1` 的 4 个壳体焊盘在该 16P 封装里是 **SLOT（长圆孔）**，环形焊盘只有 ≈7.9 mil。
   EDA 原生 DRC 对"槽孔到走线"的间距规则比环宽更严，因此布线阶段把槽孔焊盘加大了 keepout，
   壳体经覆铜与焊盘铜直接搭接接地（未额外拉线），这是本板能做到 DRC=0 的关键。
2. **TP4056 是线性充电**，1A 时发热明显（ESOP-8 底部散热焊盘已接地铺铜）。要长时间 1A 充电建议把 `R12` 换成 2.4kΩ（≈500mA）。
3. **没有 Type-C 的 D+/D-**：本板不需要 USB 数据，`DP1/DP2/DN1/DN2/SBU1/SBU2` 全部 NC，只取 VBUS + CC。
4. **没有电量计**：靠 DW01A 做过放保护（2.5V 截止），没有低电提示。
5. 丝印只保留位号 + 分区标题，无彩色丝印（本版未走 `silkscreen_prep`）。

## 6. 复现命令（本工程的实际执行顺序）

```bash
S=<JLCEDA session uuid>
python <skill>/scripts/netlist_to_board.py compile --circuit hardware/circuit.json --project .
python <skill>/scripts/sch_builder.py place --blueprint hardware/sch_blueprint.json --session $S --pins-out hardware/reports/sch_pins.json
python <skill>/scripts/sch_autofix.py --blueprint hardware/sch_blueprint.json --pins hardware/reports/sch_pins.json --auto-fit --out hardware/sch_blueprint_fixed.json
python <skill>/scripts/sch_builder.py wire  --blueprint hardware/sch_blueprint_fixed.json --pins hardware/reports/sch_pins.json --session $S
python <skill>/scripts/eda_bridge.py audit-live --session $S --kind sch --out-dir hardware/reports
python <skill>/scripts/pcb_builder.py layout --blueprint hardware/pcb_blueprint.json --session $S --pads-out hardware/reports/pcb_pads.json
python <skill>/scripts/pcb_router.py --pads-json hardware/reports/pcb_pads.json --out hardware/reports/route_plan.json
python <skill>/scripts/pcb_builder.py apply-route --plan hardware/reports/route_plan.json --session $S
python <skill>/scripts/eda_bridge.py audit-live --session $S --kind pcb --out-dir hardware/reports
```

## 7. 本次为跑通这块板修掉的 3 个 skill 缺陷

1. `eda_bridge.py` `create-project`：`eda.sys_Environment.isOnlineMode(...).catch is not a function`
   —— 该 API 返回布尔而非 Promise，改成 `__safeBool()` 包裹（否则在线模式完全建不了工程）。
2. `sch_builder.py` 批量选型：`batchSearchDevices` 查不到精确 LCSC 时会**接受模糊结果**，
   导致 `C2286/C2297/C295747/C25819` 被放成完全无关的大芯片符号（53/65 脚）。
   改为**只接受 supplierId 精确命中**、未命中回落到 `getByLcscIds` 精确查询。
3. `netlist_to_board.py`：① `clear_existing_components` 未透传到蓝图（无法清空重放）；
   ② 分区起点 x=50 会让电源轨逃逸到 x=5 / x=-10，触发 ERC `OBJECTOUTSIDESHEET`，改为 x=80；
   ③ SOIC-8 外框 340×300 太紧，相邻 555 的焊盘 halo 会互相封死 A* 起点（永远布不通），
   放大到 420×400 后一次布通。
