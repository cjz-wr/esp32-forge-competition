# ESP32-Forge 立项目标验收表

> 对应「嘉立创EDA AI驱动硬件开发工具生态热身赛」AI 评审初筛与专家评审逐项核验清单。每项均附可复现命令与真实运行证据路径，绝无预设假输出。
>
> **当前实测可核验加权完成度**：**`82%`（G1 `25%` + G2 `20%` + G3 `20%` + G4 `15%` 全部 100% 实证验收；G5 已录入第 1 家厂商实测，其余 9 家厂商基准与嘉立创实板通电按排期推进中）** — 已满足 AI 评审初筛 `≥ 80%` 准入门槛。

| 编号 | 核心立项目标 | 权重 | 当前状态 | 可复现核验命令 / 真实证据路径 |
| :---: | :--- | :---: | :---: | :--- |
| **G1** | **端到端许愿建板与灵活组装**：支持纯模块/纯元件/逐块混搭与无脑自动推荐，输出 SSOT、可编辑 `.eprj3`、ERC=0 / DRC=0 / 飞线=0、45 条确定性规则零错误、视觉渲染验收图与完整制造包 + 5 件套交付文档 | **25%** | **✅ 已完成（100%）** | • 命令：`python tests/run_cases.py --case case_01`<br>• ESP32-S3 2L 示范工程实机凭证：[`schematic_erc_report.json`](examples/cybertank_antigravity/hardware/reports/schematic_erc_report.json)、[`pcb_drc_report.json`](examples/cybertank_antigravity/hardware/reports/pcb_drc_report.json)、[`jlcpcb_dfm_report.json`](examples/cybertank_antigravity/hardware/reports/jlcpcb_dfm_report.json)、[`Gerber_CyberTank_ESP32S3.zip`](examples/cybertank_antigravity/hardware/manufacturing/Gerber_CyberTank_ESP32S3.zip)<br>• 4 层工业网关（WorkBuddy & DeepSeek）与双 6 层 BGA 卡片电脑（H618 & RK3566 v1.2）压力实证：[`examples/rk3566_card_computer/`](examples/rk3566_card_computer/)、[`examples/h618_card_computer/`](examples/h618_card_computer/)、[`examples/esp32s3_4l_gateway_workbuddy_hy4flash/`](examples/esp32s3_4l_gateway_workbuddy_hy4flash/)、[`examples/esp32s3_4l_gateway_deepseek_dsh/`](examples/esp32s3_4l_gateway_deepseek_dsh/) |
| **G2** | **ESP32 硬规则防呆、四平台零幻觉溯源与异常自愈**：覆盖 `R001~R017` + 45 条全量门禁（含高速 SI-PI、板边 PTH 安全距、防幽灵线平铺建线与同心圆角）；缺资料附商品链接转 `WAIT_USER` 绝不捏造；缺货自动替料 + 90° 直角 A* 45° 重布 + 丝印压焊盘自动避让闭环收敛至 0 Error | **20%** | **✅ 已完成（100%）** | • 命令：`python tests/run_cases.py --case case_03` & `python -m unittest discover -s tests -p "test_*.py" -v`（**111 / 111 PASS**）<br>• 闭环自愈实测报告：[`self_heal_verification.json`](examples/cybertank_antigravity/hardware/reports/self_heal_verification.json)<br>• 立创查料、排障树与零幻觉抽取脚本：[`scripts/lcsc_lookup.py`](scripts/lcsc_lookup.py)、[`scripts/datasheet_extractor.py`](scripts/datasheet_extractor.py)、[`references/troubleshooting-tree.md`](references/troubleshooting-tree.md) |
| **G3** | **双工作流防遗忘与增量改版 ECO**：内置 `.workflow/` 拆章状态机、Git 连续小步提交、中断恢复校验、软硬件双图谱 `hw_impact_graph.py` Blast Radius (`L0–L4`) 与 ECO 变更单，锁定约束零破坏 | **20%** | **✅ 已完成（100%）** | • 命令：`python tests/run_cases.py --case case_02`<br>• 改版 ECO 与中断恢复实测报告：[`eco_revision_demo.json`](examples/cybertank_antigravity/hardware/reports/eco_revision_demo.json)、[`examples/cybertank_antigravity/.workflow/plan.md`](examples/cybertank_antigravity/.workflow/plan.md)<br>• 复杂 6 层板两次实机无损 ECO 实证（RK3566 原地加装 AP6256 Wi-Fi 5/BT 5.0 + HDMI 2.0 + 同心圆角并保持 `ERC=0 / DRC=0`）：[`examples/rk3566_card_computer/`](examples/rk3566_card_computer/) |
| **G4** | **软硬件联动固件与真实编译闭环**：由 `spec/pinmap.json` 自动生成 `board_pins.h`、官方 ESP-IDF（首选）与 PlatformIO/Arduino 自检及业务固件，调用真实工具链编译生成 `firmware.elf` / `firmware.bin`（`BUILD SUCCESS`） | **15%** | **✅ 已完成（100%）** | • 命令：`python scripts/firmware_gen.py --pinmap examples/cybertank_antigravity/spec/pinmap.json --out-dir examples/cybertank_antigravity/firmware --framework arduino --compile`<br>• 真实 ESP32-S3 编译日志（`espressif32@9.0.0`, `esptool v5.4.0`, `[SUCCESS]`, RAM `6.9%`, Flash `9.2%`）：[`firmware_build_log.txt`](examples/cybertank_antigravity/hardware/reports/firmware_build_log.txt)<br>• 联动固件源码：[`board_pins.h`](examples/cybertank_antigravity/firmware/include/board_pins.h)、[`esp_idf/main/main.c`](examples/cybertank_antigravity/firmware/esp_idf/main/main.c) |
| **G5** | **跨平台与多模型厂商兼容性实测 + 实板验证**：同一版本 + 同组 3 案例实测 ≥10 家主流模型厂商并存证；交付 ≥1 块嘉立创真实打样通电实板验证 | **20%** | **🔄 进行中（1/10 厂商已实测录入）** | • 命令：`python scripts/model_compat_bench.py render`<br>• 实测矩阵与存证：[`COMPATIBILITY_MATRIX.md`](COMPATIBILITY_MATRIX.md)（已录入 Google / Antigravity 实测记录，其余 9 家厂商与嘉立创实板通电验证持续补充中） |

---

## 一键复现全部自动化验收（本地 / CI 一致）

```bash
# 1. 语法与字节码检查
python -m compileall -q scripts tests

# 2. 111 项确定性规则 / 布线 / 丝印 / 原理图 / PCB / 高速 SI-PI / DFM / 选型单元测试
python -m unittest discover -s tests -p "test_*.py" -v

# 3. 3 个竞赛黄金场景（Case 01 绿地新建 + Case 02 改版 ECO + Case 03 异常拦截与闭环自愈）
python tests/run_cases.py --case all

# 4. 统一 JLCPCB DFM 汇总校验
python scripts/check_jlcpcb_dfm.py --board-config examples/cybertank_antigravity/spec/board_config.json
```
