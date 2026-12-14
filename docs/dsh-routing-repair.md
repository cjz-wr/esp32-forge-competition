# DSH 四层布线、原理图与视觉修复交接

## 先复现

样本为 ESP32-S3-SENSE，76 × 72 mm，66 件，298 焊盘。用户要求尽可能小，未指定层数。DSH 已在 circuit.json 写入 6。现有六层方案 1086 段、253 孔，信号层 ID 1/16/2。原生 DRC 零错误，另有 DFM 343 项和原理图验收冲突，不能宣称生产就绪。

固定原焊盘快照，用 pcb_router.py --pads-json hardware/pcb_pads.json --layers 4 --out scratch/route_plan.json 离线复现。首次缺 SPI_MOSI → TF1.3、LCD_DC → J3.6/U1.32、GND → C5.2。原 auto-rip 增至 5 个，严禁差解覆盖好解。所有实验使用独立目录，不回写原工程。

## 改动顺序与验收

1. netlist_to_board.py 与 forge_run.py 共用选层逻辑。明确层数优先，普通 S3 模组先试四层，保留复杂高速板策略。未通过时给诊断，禁止偷偷换层或写入失败走线。
2. sch_placer.py 与 forge_run.py 按功能组试排。原权重 30 得 30/23/13，40 得 33/33。检查分区、引脚、标签、跨页网络和边框，禁止仅凭页数判断通过。
3. 从 route_plan.json、pcb_pads.json 导出同坐标各层预览、拼图、局部障碍与机器可读索引。底层保持顶视方向。电源平面仅为定义，最终铺铜以 Gerber 和钻孔文件为准。
4. pcb_router.py 局部尝试不同拆线集合和优先级。限制次数，保留最优，禁止漏网、误删、修改 GPIO 或放宽规则。失败时为小模型提供可直接使用的局部诊断。
5. 回归四层、六层、显式层数、分页、缺图形依赖、失败回滚。运行 python -m unittest discover -s tests。记录实际结果与未完成项。

## 交付边界

离线布通后须重新在目标 EDA 工程执行网表比对、ERC、DRC、DFM、逐页及逐层复核。改变层数必须重新生成叠层、覆铜与制造文件。不得沿用六层报告签核四层。

## 已实现与验收结果

- 未指定层数的 ESP32-S3-WROOM 模组板，在不含 BGA、DDR、MIPI 等高密度特征、器件不超过 85 和网络少于 65 时先试四层。规则属于启发式筛选，不保证任意板都能布通。原样本显式写了 6，须在副本中删掉该字段或明确选 4。显式 2/4/6 保留，禁用失败直接升六层的指令。
- forge_run 默认每页权重 40。两页各 33 件。引脚包围盒发生拥挤时尝试双行分区装箱，给标题留空间。原 pins_3 的 U2 已旋转 90°，原蓝图为 0°。修复了 U2.5 的电源折返线触碰 U2.7 GND，复核两个角度均无脚本碰撞。离线重排按原点旋转并平移引脚，不能替代 EDA 重新取脚。
- 四层保持 76 × 72 mm 和原有 298 个焊盘。首轮 4 个未通，局部在 6、6、5 mil 搜索网格上依次剩 2、1、0。网格是搜索步长，不是工艺线宽。修复细网格下过孔避让半径，末轮重查倒角。最终 1286 段、260 孔、0 直角，PCB 布局检查 0 错误、1 警告。SW1 距 U1 为 0.73 mm，建议 1 mm，须按开关安装和操作空间复核，未擅改边缘开关位置。
- 单独用 Shapely 比较上下层走线、过孔及焊盘矩形包围框，未发现涉及走线或过孔的异网间距小于 6 mil。按 GND 和 +3V3 平面连续的假设复核 44 个网络的焊盘连通性，未发现分离组。该次检查不证明覆铜连续或阻抗合格。
- 路由失败不能下发走线。自动比较只接受未通数下降的结果。forge_run 在原生 DRC 外增加 route_layout_check.json 检查，布局错误阻止 PCB_VERIFIED。局部策略为确定性脚本，未接入外部视觉模型，未自动更改 GPIO。DSH 可按 vision_index.json 的网络和局部坐标继续决策。
- 157 项单测通过。原先把 WROOM 加 60 个电阻断言为六层的测试改为四层，另保留高密度 BGA 和显式六层测试。检查命令为 python -X utf8 -m unittest discover -s tests。

## 复现命令

在仓库根目录运行以下 PowerShell。所有输出写到 build，原项目只读。逐层 SVG 使用标准库，拼图 PNG 需 Pillow。Gerber 独立脚本使用 gerbonara 1.5.0，测试中使用安装在临时目录的副本。选择具备该依赖的 Python 环境执行最后一行。

```powershell
$p = Join-Path $HOME 'Desktop/esp32s3-cb-deepseekv4.1flash-dsh'
$o = 'build/dsh-sense-replay'
New-Item -ItemType Directory -Force $o | Out-Null
python -X utf8 scripts/pcb_router.py --pads-json "$p/hardware/pcb_pads.json" --layers 4 --repair --out "$o/route_plan_4L.json"
python -X utf8 benchmarks/review_dsh_case.py $p "$o/route_plan_4L.json" --out $o
python -X utf8 scripts/pcb_vision.py --project $p --plan "$o/route_plan_4L.json" --out "$o/vision" --all-layers
python -X utf8 scripts/pcb_vision.py --project $p --plan "$o/route_plan_4L.json" --out "$o/LCD_DC" --net LCD_DC --png
python -X utf8 scripts/pcb_gerber_views.py "$p/hardware/manufacturing/Gerber.zip" --out "$o/gerber6"
```

## 文件位置与限制

本机 build/dsh-sense-review/ 包含四层候选 route_plan_4L.json、review.json、page_1/2.json、wire_1/2.json、vision/comparison.png、before_repair/ 的失败局部图、original6/ 的原六层计划和 gerber6/ 的实际六层铜图。build 不随 Git 提交，可执行上面命令重新生成候选。

所有图统一顶视。计划 SVG 用矩形估算焊盘，内层仅画孔位并标出平面名称。实际铜图取自原工程嘉立创 Gerber，支持本例的通孔、NPTH 和 G85 长槽，拒绝未知钻孔层。解析器对钻孔文件头后的 G90 有语法警告，六份 SVG 已解析并核对相同 viewBox。没有四层 Gerber。旧 EDA 工程仍是三页六层，切勿以本离线结果签核旧工程或直接下单。
