# ESP32-Forge 提速方案 · 2026-12-13

## 范围与顺序
1. 保存旧路由器作为离线对照。成功轮直接完成倒角和地过孔，失败轮继续按原策略重试，全部失败时仍精修最优候选。
2. 收缩入口，按需加载操作手册。保留硬件边界、档位选择、真实 ERC/DRC 与图像终审。
3. 在流水线结果中记录各步骤和总耗时，包括非零退出。提供显式恢复入口，只允许复用可校验的离线产物，实机审计始终重跑。
4. 支持从已有 circuit.json 复用整板输入，独立输出，避免覆盖。模板复用后重新编译和验证。

## 验收
同一解释器、同一焊盘数据比较完整路由字典与多次运行中位数。检查成功轮调用次数、失败诊断、缓存失效、模板覆盖保护，运行 unittest。离线结果不代表实机耗时。EDA 等待策略、跨会话恢复与原生加速留待实机采样后决定。

## 回退
按文件回退本轮差异即可。新输出字段为增量信息，默认不使用缓存。不要改动现有 Demo、子模块及用户安装目录。

## 实施与测量
- 2026-12-13，tests/test_pcb_router.py 首个双网络交叉样例，旧版和新版各运行 21 次，核心调用中位数 25.92 ms → 11.18 ms，最终路由字典相等。仅代表该小样例。
- fast_pipeline.py 和 netlist_to_board.py build 默认返回流水线及步骤 elapsed_s（秒，不含前置编译）。首次及后续均传 --resume 才缓存和复用，签名保存在 hardware/.pcb_route.sha256 和 hardware/.sch_autofix.sha256。相同项目请单写，建工程和 EDA 步骤仍会执行。
- 在仓库根目录执行 python scripts/netlist_to_board.py from-template --circuit examples/555-breath_Trae/hardware/circuit.json --project new-board --name new-board 即可离线生成新蓝图。只复制电路输入，需重新核对选型和验证。
- Windows 测试使用 python -X utf8 -m unittest discover -s tests，避免 GBK 无法输出档位图标。

## 第二轮 · 启动与失败恢复
1. Speed 的前置规则检查移到建工程之前，预演与执行使用同一计划。缺 pinmap 时交给门禁判断，禁止静默跳过。
2. 开工程后按目标 UUID 与板、图纸、PCB 状态判定就绪。首轮提前，失败退避，保持原九秒等待预算。查询失败不能被解释为空工程。
3. 对失败的只读审计提供独立重试命令，不自动重放建工程或写入步骤。原理图离线适配也纳入签名缓存。模拟会话验证，暂不缩短无法确认就绪的导入等待。

### 第二轮验收记录
- 124 项单元测试通过。模拟旧 UUID → 新 UUID 验证了退避和身份检查。首轮等待由 1.5 秒改为 0.25 秒，六次等待合计仍为 9 秒，不包含 CLI 执行时间。未测量真实 EDA 启动耗时。
- Speed 默认需要 spec/architecture.json 和 spec/pinmap.json。若缺失，前置检查会在创建工程前报告 GATE-SPEC。
- --resume 仅缓存 sch_autofix 和 pcb_route。传入工程名时仍执行建工程。若仅 audit_sch 或 audit_pcb 失败，先核对会话仍是同一工程，再按 retry_audit_argv 参数数组单独重试，无需重跑 build。单独审计成功后，后续尚未执行的步骤仍需完成。
## 第三轮 · 可检索整板模板
从仓库已跟踪的 examples 选不同用途的电路，按真实编译结果筛选。随 templates 安装，只携带设计输入。支持按关键词列出、按固定 ID 实例化、批量离线验收。禁止从模板 ID 拼接任意路径。通过编译不代表电气或制造认证。

### 第三轮验收与用法
126 项测试通过，包含临时安装后在仓库外检索、校验和实例化。11 份输入有 8 份通过离线检查，3 份触发 LED 极性报错，未纳入库。三个模板分别来自 examples 下 555-breath_Trae（23 件、2 层）、esp32-4p-hy4（66 件、4 层）、esp32p4_6l_multimedia_terminal（74 件、6 层）。仅首个符合 Turbo 的规模限制。

```powershell
python -X utf8 scripts/netlist_to_board.py templates --check
python -X utf8 scripts/netlist_to_board.py templates --filter "ESP32S3 RS485"
python -X utf8 scripts/netlist_to_board.py from-template --template s3-gateway --project gateway-new --name Gateway
```

已知 ID 可直接执行第三条。目标目录须不存在。输出为 circuit.json 和两份蓝图，未连接 EDA。调整后重新编译，按档位完成原生审计。

## 第四轮 · 全链路优化与回归
- A* 先排除无法改善代价的邻居，过孔判定按位置复用，保持搜索顺序与几何约束。与第三轮脚本比较真实焊盘输出。
- 失败时仅对可恢复的离线布线尝试一次备选网格。禁止把失败布局或不完整路线写入 EDA。实机恢复限于可核验状态。
- 测试已安装 CLI 可用性，区分离线与实机结果。仅在旧安装文件与仓库基线一致时增量同步并备份。

### 第四轮验收记录
当前对照为第三轮路由器，计时包含 Python 启动和 JSON 读写，未包含 EDA 或模型耗时。所有对照使用相同焊盘与层数，输出 SHA-256 一致。

|样板|第三轮|第四轮|耗时降低|样本|
|---|---:|---:|---:|---|
|555-breath_Trae 双层|1.112 s|0.761 s|31.6%|各 5 次中位数|
|esp32-4p-hy4 四层|60.153 s|27.801 s|53.8%|各 1 次，受系统负载影响|

运行 python -X utf8 benchmarks/route_benchmark.py --case 555 --repeat 5。case 也可选 s3 或 p4，--baseline 可指定可信旧版脚本。未对六层板给出性能结论。

- 快速链和 forge_run 均启用 --repair。仅剩 1 至 12 个失败连接且最佳网格大于 10 mil 时，追加一轮 10 mil 尝试，保留失败连接更少的方案。不会自动换层、改网或移动接口。失败仍需复核。
- 快速链审计仅遇 CLI_TIMEOUT 自动重试一次，同时要求检查通过且对应错误计数为零。原理图沿用工程的 electricalErc 口径，仍须查看原生告警和视觉输出。forge_run 阻止失败的布局、布线继续写板。
- 129 项单元测试通过。本机 CLI 会话查询成功，既有工程未改动。未创建云工程，未跑实机全链路。仅支持离线签名复用和单步审计恢复，未实现任意跨会话断点续写。未引入原生编译依赖。
- 本机 Codex 增量同步 10 个文件并逐个核对哈希，安装态 3 个模板均通过离线检查。原文件备份在用户目录 .codex/backups/esp32-forge-20261213-r4。回退时还原六个原文件并移出新增的 references/forge-operations.md 和 templates/boards 下的三个 JSON。
## 评审补充
首页恢复三条高频入口。pcb 路由早停和 all 聚合结果保留四项顶层修复提示。DSH 安装说明支持六层参数。比赛仓库与开发仓库样例目录不同，基准报告输出 fixture，跨版本比较须使用同一份输入。
## DSH 原理图重试修复

复现条件为八页图纸电气检查通过，第六页 J_FPC1 底边余量差 3，建议上移 10。原总控传入 move-group 不支持的 --page-index 并忽略错误。本轮先尝试在图纸、标题栏和邻框允许范围内调整边框，仍需移动时对副本使用离线 move-group，再按页面 UUID 重定位、重连、重画框。保留旧版蓝图与引脚，遇到回归时重建旧页并报告恢复结果。

视觉失败后的重试只处理失败页。复用前验证会话、页面 UUID 顺序、输入和逐页文件。限制重复尝试，显式重建才允许更改分页。最终仍检查全局 ERC。测试使用临时工程与模拟会话，禁止改写用户现场。

### 使用与边界
- 新版运行原理图阶段后写入 hardware/reports/sch_checkpoint.json。电气通过、视觉失败时执行 python scripts/forge.py run --project . --stage sch-fix --page 6 --brief，页码以 failed_pages 为准。未使用统一入口时执行 python scripts/forge_run.py --project . --stage sch-fix --page 6 --session <UUID> --brief。
- --stage sch --resume 在可复用时选择第一个失败页。逐页文件、预览、网表摘要、页面顺序、工程和会话须匹配，不检测仅改变外观且不影响网表的外部编辑。手工改图后应先核对现场。没有有效检查点的旧工程不能直接使用 sch-fix。
- 同一检查点最多两次修复。修复失败或回退失败看 schematic_visual_audit.json 的 repair_error。电气未通过时先查 ERC；确认必须全量重建时才使用 --stage sch --rebuild-sch，会重置分页及修复预算。
- 仅对脚本生成页进行重建式回退，不提供 EDA 数据库事务或任意手绘图元恢复。按照原始图纸备份策略保留工程副本。
