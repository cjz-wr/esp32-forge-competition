# 嘉立创 EDA 专业版 CLI 实机操作速查手册（V4.1.126 实测验证）

> **铁律（Anti-GUI / Anti-Computer-Use）**：  
> 凡是支持终端命令的 Agent（Codex / Copilot / Antigravity / Claude Code / Cursor），**100% 的嘉立创 EDA 操作（建工程、搜器件、画原理图、连线、标 NC、跑 ERC、同步 PCB、改板框、布线、铺铜、丝印、跑 DRC、导出 PNG 视觉截图、导出 Gerber/BOM/坐标）MUST 全部通过 `lceda-pro` / `easyeda-pro` CLI 执行！**  
> **MUST NOT 使用 `computer-use` / 模拟鼠标点击 / 桌面截屏去画板或截屏！**
>
> **沙箱拦截处置（针对 Codex 等默认开沙箱的智能体）**：  
> 如果在受限沙箱里运行 `eda_bridge.py session-list` 或 `lceda-pro.exe invoke` 时因本地 IPC 通信/盘符权限失败，**MUST 申请取消沙箱（unsandboxed）重新执行该 CLI 命令**，或提示用户先打开嘉立创 EDA 专业版客户端；**严禁绕回 `computer-use` 去点击界面！**

---

## 1. 极速零手写 JS 绘图 4 步总控（首选推荐 · 2 分钟画完原理图 + PCB）

> **强烈建议所有模型（尤其是 DeepSeek / Qwen / GLM 等）优先使用内置快速编译器**，全程 **0 行手写嘉立创 JS**，只需生成极简 JSON 蓝图：
>
> **⛔ 反探测螺旋铁律**：严禁写 `probe_*` / `geom_*` / `calibrate_*` / `png_probe` 等脚本去反复放删器件测坐标！`sch_builder.py place` 会一次性放完所有器件并吐出精确 `pins.json`，**原理图首版 ≤ 3 条命令、PCB 首版 ≤ 3 条命令必须出图**！
```bash
# 0. 探测 CLI、绑定专属 Session、一键新建并打开工程（兼容全在线/半离线，自动等窗口重载 + 建唯一 Board1！）
python <skill_dir>/scripts/eda_bridge.py detect
python <skill_dir>/scripts/eda_bridge.py session-list
python <skill_dir>/scripts/eda_bridge.py create-project --session <SESSION_UUID> --name <工程名>
python <skill_dir>/scripts/eda_bridge.py env-info --session <SESSION_UUID>
# （已有工程直接绑定：eda_bridge.py session-bind --match <项目名> --open-path <proj.eprj3>）

# 0.5 查嘉立创官方系统库（uid='lcsc' ONLY，自带 SMT basic 过滤与符号/封装完整性校验，严禁手猜 C 编号！）
python <skill_dir>/scripts/eda_bridge.py search-parts --session <SESSION_UUID> --queries "10k 0603 basic" "1x3P 2.54mm 排母" "CH340C"

# 1. 原理图极速成图 + 👁️ 先放元件按功能批量调好（无导线！）-> 再连线/调线长 -> 最后自动画边框！
#    ⚠️ 若器件 > 48 颗，先自动按功能区拆多张 A3 图纸（跨页连线自动转同名网络标），再逐页加 --page-index 1 / 2 / ...（自动新建图纸！）：
#    python <skill_dir>/scripts/sch_placer.py split-pages --blueprint sch_blueprint.json --out-dir hardware/pages --max-per-page 45
python <skill_dir>/scripts/sch_builder.py place --blueprint sch_blueprint.json --page-index 1 --session <SESSION_UUID> --pins-out pins.json
#    🚀 弱模型零心算自动清理拥挤 & 拉直直连引脚对（用真实 pins.json，0.1 秒完成！）：
python <skill_dir>/scripts/sch_placer.py auto  --blueprint sch_blueprint.json --pins pins.json --out sch_blueprint.json
python <skill_dir>/scripts/sch_builder.py place --blueprint sch_blueprint.json --page-index 1 --session <SESSION_UUID> --pins-out pins.json
# 👁️ 【连线前纯摆件视觉闸门】（自动跳过 ERC 防误报，只看元件位置/朝向/功能分组！）：
python <skill_dir>/scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind sch --stage place --out-dir hardware/reports
#    按功能分组直接批量整块平移并顺手刷新 pins.json（零扯线、不用重跑 place！）：
python <skill_dir>/scripts/sch_builder.py move-group --session <SESSION_UUID> --blueprint sch_blueprint.json --group "充电" --dx 80 --dy -40 --pins-out pins.json
# ✅ 元件位置视觉完全满意后，再一口气连线（可自定义 --stub-len / --power-len / --gnd-len 或单条 len 覆盖）：
python <skill_dir>/scripts/sch_builder.py wire  --blueprint sch_blueprint.json --pins pins.json --no-zones --stub-len 30 --session <SESSION_UUID>
python <skill_dir>/scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind sch --out-dir hardware/reports
#    若视觉发现某根引线太短（文字压器件）或太长（戳隔壁），直接实时伸缩导线长短（自动同步挪网络标/电源旗并复查 ERC）：
python <skill_dir>/scripts/sch_builder.py adjust-wire --session <SESSION_UUID> --net B_MINUS --ref U2 --delta 30
# ✅ 连线视觉全部满意后，最后一步再按真实边界自动画细实线蓝框与标题（顶部自动留 55 格标题净空，零压件零互叠）：
python <skill_dir>/scripts/sch_builder.py draw-zones --blueprint sch_blueprint.json --session <SESSION_UUID> --out sch_blueprint.json
python <skill_dir>/scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind sch --out-dir hardware/reports
# 👁️ 最终逐张核对 sch_zone_1.png, sch_zone_2.png... 确认边框严丝合缝后再切 PCB！

# 2. PCB 👁️ 先用 pcb_placer.py + 视觉把器件摆好，再连线！（布线前摆件视觉闸门 -> 2/4/6 层 A* 布线 -> 布线后终审）
#    （4 层板只需在 pcb_blueprint.json 加 "layers": 4，或命令行传 --layers 4，自动切 4 层叠构 + Inner1 整面 GND + Inner2 主电源平面！）
python <skill_dir>/scripts/pcb_builder.py layout --blueprint pcb_blueprint.json --session <SESSION_UUID> --pads-out pcb_pads.json
#    🚀 弱模型一键消碰/贴边/拉近去耦电容（0.1 秒用真实 pad_bbox_mil，再 3 秒 --skip-import 回写！）：
python <skill_dir>/scripts/pcb_placer.py auto   --blueprint pcb_blueprint.json --pads pcb_pads.json --out pcb_blueprint.json
python <skill_dir>/scripts/pcb_builder.py layout --blueprint pcb_blueprint.json --session <SESSION_UUID> --skip-import --pads-out pcb_pads.json
python <skill_dir>/scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind pcb --stage layout --out-dir hardware/reports
# 👁️ 【布线前摆件视觉闸门】：查看 pcb_layout_2d.png + 4 张 pcb_layout_zoom_tl/tr/bl/br.png！
#    需要局部微调直接用 pcb_placer.py snap-edge / move-group / align / ring，再 3 秒 --skip-import 重拍，摆满意后再布线！
python <skill_dir>/scripts/pcb_router.py --input pcb_pads.json --output route_plan.json
python <skill_dir>/scripts/pcb_builder.py apply-route --plan route_plan.json --session <SESSION_UUID>
python <skill_dir>/scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind pcb --stage routed --out-dir hardware/reports
# 👁️ 【布线后视觉闸门】：查看 pcb_preview.png + pcb_2d_preview.png + 4 张 pcb_2d_zoom_tl/tr/bl/br.png（确认丝印零压焊盘、45° 走线整洁、极性/铺铜无误）！
# 📦 一键导出 Gerber / BOM / 坐标 / .epro2 备份（零手写 JS）：
python <skill_dir>/scripts/eda_bridge.py export-mfg --session <SESSION_UUID> --out-dir hardware/manufacturing --name <ProjectName>

# 3. 1 秒全项目体检与进度导航
python <skill_dir>/scripts/quick_inspect.py --project <project_dir>
```

### 底层自定义 3 步 CLI 调用模板（仅需高级定制时使用）

```bash
# 第 1 步：自动探测本机 lceda-pro / easyeda-pro 路径（严禁手猜路径）
python <skill_dir>/scripts/eda_bridge.py detect

# 第 2 步：获取当前运行中嘉立创 EDA 的实时 Session UUID
python <skill_dir>/scripts/eda_bridge.py session-list

# 第 3 步：把单步 JS 脚本写入临时文件并通过 --code-file 注入执行（避免 Windows PowerShell 引号转义地狱！）
python <skill_dir>/scripts/eda_bridge.py invoke --session <SESSION_UUID> --code-file <step.js>
```

> **渐进式 API 查文档（严禁全量倾倒上下文）**：
> ```bash
> python <skill_dir>/scripts/eda_bridge.py doc-search --keyword <关键词>
> # 查单类/单方法详情直接用底层 CLI：
> lceda-pro doc api --class-name <类名> --method-name <方法名>
> ```

---

## 2. 全链路实测 JS 代码配方（V4.1.126 避坑版）

### 配方 0：先探测全在线 / 半离线 / 全离线模式（零手写 JS，连上 Session 第一步必跑！）
```bash
python <skill_dir>/scripts/eda_bridge.py env-info --session <SESSION_UUID>
```
| 模式 | 工程存储 | 立创在线搜料 | 注意事项 |
| :--- | :--- | :---: | :--- |
| **`half_offline`（半离线 · 推荐）** | 本地 `.eprj3` 文件夹（Git 友好，支持 `format validate`） | ✅ 支持 | 默认直接落盘 `.eprj3`，最适合赛事与 Git 追踪 |
| **`online`（全在线）** | 云端托管（`createProject` 会忽略 `EPRJ3` 参数） | ✅ 支持 | 正常云端画板，交付前务必导出 `.eprj3` 归档至 `hardware/` |
| **`offline`（全离线）** | 本地 `.eprj3`/`.eprj2` | ❌ 不可在线搜 | 提示用户切半离线/在线模式，或使用本地已缓存库 |

### 配方 A：新建或打开工程并安全初始化唯一 `Board1`（兼容全在线 & 半离线！）
```js
// 1. 仅在独立 invoke 中调用 openProject（openProject 会重载渲染页！）
// 2. 查当前工程的板卡列表：已有 Board1 直接复用；为空时再显式创建（严禁盲目重复 createBoard 产生双 Board1！）
const info = await eda.dmt_Project.getCurrentProjectInfo();
let boards = (await eda.dmt_Board.getAllBoardsInfo()) || [];
if (boards.length === 0) {
  const schUuid = await eda.dmt_Schematic.createSchematic('Schematic1');
  const pcbUuid = await eda.dmt_Pcb.createPcb('PCB1');
  await eda.dmt_Board.createBoard(schUuid, pcbUuid);
  boards = (await eda.dmt_Board.getAllBoardsInfo()) || [];
}
const board = info.data.find(d => d.itemType === 'Board') || boards[0];
const schPageUuid = board.schematic.page[0].uuid;
const pcbUuid = board.pcb.uuid;
return { projectUuid: info.uuid, schPageUuid, pcbUuid, boardCount: boards.length };
```

### 配方 B：查询嘉立创官方系统库（官方 CLI 首推 `batchSearchDevices({ uid: 'lcsc' })`，严禁调 `search()` 抓社区伪编号 `C99xxxxxxx`！）
> **🚀 零手写 JS 一键搜官方系统库（最推荐）**：
> ```bash
> python <skill_dir>/scripts/eda_bridge.py search-parts --session <SESSION_UUID> --queries "10k 0603 basic" "1x3P 2.54mm 排母" "AMS1117-3.3"
> ```
```js
// 1. 批量选型首选（V4.1.103+ 官方专门为 CLI / AI 自动选型打造的接口，一次最多 100 词）：
//    uid: 'lcsc' 严格锁死立创官方系统库；'basic'/'基础' 自动触发 SMT 基础库过滤；symbol/footprint 为 null 说明器件残缺应丢弃！
const groups = await eda.lib_Device.batchSearchDevices({
  uid: 'lcsc',
  queries: [
    { wd: 'ESP32-S3-WROOM-1-N16R8', limit: 3 },
    { wd: '10k 0603 basic', limit: 3 },
    { wd: '1x3P 2.54mm 排母', limit: 3 },
  ],
});
// 2. 已知准确立创 C 编号时精确读取（必须先调 getSystemLibraryUuid()）：
const sysLibUuid = await eda.lib_LibrariesList.getSystemLibraryUuid();
const exactDev = await eda.lib_Device.getByLcscIds('C2913202', sysLibUuid);
return { sysLibUuid, groups, exactDev };
```

### 配方 C：标准红框图纸（A3/A4）、细实线分框与标题栏设置（避坑必读！）
```js
const tabSch = await eda.dmt_EditorControl.openDocument(schPageUuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabSch).catch(() => {});
// ⚠️ 升级 A3 图框（1655x1170）MUST 通过系统库搜索/替换 Drawing-Symbol_A3 图元；
//    严禁只靠 modifySchematicPageTitleBlock 改 Width/Size 文字假装切换 A3！
// ⚠️ V4.1.126 签名：第 1 参数为 boolean showTitleBlock（不是 pageUuid！），且 showValue: false 防止双层重影文字！
await eda.dmt_Schematic.modifySchematicPageTitleBlock(true, {
  'Size':     { showTitle: false, showValue: false, value: 'A3' },
  'Version':  { showTitle: false, showValue: false, value: 'V1.0' },
  'Drawed':   { showTitle: false, showValue: false, value: 'ESP32-Forge' },
  'Reviewed': { showTitle: false, showValue: false, value: '自动门禁通过' },
});
// 原理图功能分区框 & 说明框：MUST 用标准细实线（lineType = 0 / ESCH_PrimitiveLineType.SOLID，严禁虚线 lineType = 1！）
await eda.sch_PrimitiveRectangle.create(40, 1120, 420, 460, 0, 0, '#2563EB', 'none', 1, 0, 'none');
// ⚠️ 画线防翻车 4 条铁律：
// 1) 电源与地网络同样 MUST 用 sch_PrimitiveWire.create() 画真实导线连到 Power/Ground 符号，严禁只放悬浮 NetFlag 不画线！
// 2) 5V 侧明确标 'VBUS_5V'，3.3V 侧明确标 '+3V3'，严禁默认回落把 VBUS 错标成 '+3V3' 烧板！
// 3) 跨区网络标签短引线固定 20~30 格，严禁写成 20 + 20*k 递增拉长横穿芯片！
// 4) 自动烧录双三极管 Q1/Q2 必用 NPN C2149 (SS8050)，严禁误用 PNP C2150 (SS8550)！
await eda.sch_Document.save();
```

### 配方 D：未使用引脚安全标 `NC`（严禁调用 `sch_PrimitivePin.modify`！）
```js
// ⚠️ 血泪避坑：eda.sch_PrimitivePin.modify(pinId, ...) 会把全局坐标覆盖进局部坐标导致引脚飞出图纸！
// ✅ 唯一安全写法：先拿到引脚对象，调用 setState_NoConnected(true) + await done()
const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(compPid);
for (const pin of pins) {
  if (unusedPinNumbers.includes(String(pin.getState_PinNumber()))) {
    pin.setState_NoConnected(true);
    await pin.done();
  }
}
```

### 配方 E：原理图 ERC、重叠检查与网表回读
```js
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercDetails = await eda.sch_Drc.check(true, false, true);
const overlaps = await eda.sch_Document.checkComponentOverlaps();
const netlistStr = await eda.sch_Netlist.getNetlist();
return { ercPassed, ercCount: ercDetails.length, overlaps, netlistLen: netlistStr.length };
```

### 配方 F：原理图改动后强制同步至唯一 `PCB1`
```js
const tabPcb = await eda.dmt_EditorControl.openDocument(pcbUuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabPcb).catch(() => {});
// force = true 跳过弹窗静默同步网表与器件变更
await eda.pcb_Document.importChanges(undefined, true);
await eda.pcb_Document.save();
```

### 配方 G：绘制圆角板框、四角 M2.5 定位孔、插件模块丝印占位框与 45° 布线
```js
// 1. 圆角板框（Layer 11 BoardOutline，单位 mil：1mm = 39.3701mil，默认 ≤ 100x100mm 免费打样窗口）
const outlinePoly = eda.pcb_MathPolygon.createPolygon(['R', 0, boardH, boardW, boardH, 0, 118]);
await eda.pcb_PrimitivePolyline.create('', 11, outlinePoly, 10, false);

// 2. 四角 M2.5 非金属化定位孔（98.4mil = 2.5mm，Layer 12 MultiLayer，metallization = false）
await eda.pcb_PrimitivePad.create(12, 'H1', 140, 140, 0, ['ELLIPSE', 110, 110], '', ['ROUND', 98.4], 0, 0, 0, false);

// 3. 顶层丝印模块实体占位角标框（MUST 用 pcb_PrimitivePolyline 放 Layer 3，不能用 pcb_PrimitiveLine！）
const cornerPoly = eda.pcb_MathPolygon.createPolygon([x1 + 80, y1, 'L', x1, y1, 'L', x1, y1 + 80]);
await eda.pcb_PrimitivePolyline.create('', 3, cornerPoly, 6, false);

// 4. 走线（由 scripts/pcb_router.py 生成 45° 倒角计划后写入）、过孔与天线净空双面 GND 铺铜
// 先建过孔再建走线；铺铜矩阵 Y_max <= antenna_keepout_y 严禁侵入天线区
const pourPoly = eda.pcb_MathPolygon.createPolygon(plan.gnd_pour_rect);
await eda.pcb_PrimitivePour.create('GND', 1, pourPoly, 'solid');
await eda.pcb_PrimitivePour.create('GND', 2, pourPoly, 'solid');
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
```

### 配方 H：纯 CLI 导出高清 PNG 视觉验收图（严禁桌面截屏！）
```js
// 原理图高清整页渲染（含标准红框与标题栏）
const schPng = await eda.sch_ManufactureData.getPngFile('schematic_preview.png');
const schBytes = new Uint8Array(await schPng.arrayBuffer());

// PCB 高清渲染视口导出（先 zoomToAllPrimitives 居中全板）
await eda.dmt_EditorControl.zoomToAllPrimitives(tabPcb).catch(() => {});
await new Promise(r => setTimeout(r, 300));
const pcbPng = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabPcb);
const pcbBytes = new Uint8Array(await pcbPng.arrayBuffer());
// 转为 Base64 返回给 Python 脚本落盘为 reports/schematic_preview.png 与 reports/pcb_preview.png，再由多模态视觉查看！
```

### 配方 I：零手写 JS 一键导出 Gerber / BOM / PickAndPlace / `.epro2` 制造包
```bash
# 🚀 强烈推荐：一条命令直接导出全部制造包与工程归档（无需手写导出脚本！）
python <skill_dir>/scripts/eda_bridge.py export-mfg --session <SESSION_UUID> --out-dir hardware/manufacturing --name <ProjectName>
```
```js
// 底层调用的真实 V4.1.126 API（均已封装进 eda_bridge.py export-mfg）：
const gerberFile = await eda.pcb_ManufactureData.getGerberFile('Gerber_Project');
const bomFile    = await eda.pcb_ManufactureData.getBomFile('BOM_Project', 'csv');
const pnpFile    = await eda.pcb_ManufactureData.getPickAndPlaceFile('PickAndPlace_Project', 'csv');
const projFile   = await eda.sys_FileManager.getProjectFile();
```

### 配方 J：导出原理图几何快照 JSON（直接喂给 `scripts/schematic_layout_checker.py`）
> **🚀 零手写 JS 快捷命令（强烈推荐所有模型直接使用，内置 `sheet_bbox` / `title_block` / 安全 NetLabel 解析）**：
> ```bash
> python <skill_dir>/scripts/eda_bridge.py snapshot-sch --session <SESSION_UUID> --out hardware/reports/sch_snapshot.json
> python <skill_dir>/scripts/eda_bridge.py audit-live --session <SESSION_UUID> --kind sch --out-dir hardware/reports
> python <skill_dir>/scripts/run_gate.py --stage post-sch --project <project_dir>
> ```
> **⚠️ V4.1.126 API 避坑（已内建于 `eda_bridge.py` 与 `sch_builder.py`）**：
> - JLCEDA Pro **不存在** `eda.sch_PrimitiveNetLabel` 类！查询或清理网络标签必须用 `eda.sch_PrimitiveAttribute.getAll()` 过滤独立 `NetLabel` 属性，创建网络标签用 `eda.sch_PrimitiveAttribute.createNetLabel(x, y, net)`；
> - 调用 `eda.sch_PrimitiveWire.create([seg])` 时 **MUST 省略第 2 参数 `net`**（让导线自动从所连 `NetFlag`/`NetLabel` 继承网络），否则每段导线都会叠出可见网络字导致 `GNDGND`/`+3V3+3V3` 重影并触发几十条 ERC 命名警告！
> - **整块平移原理图导线避坑**：`sch_PrimitiveWire.setState_Line(...).done()` 在 JLCEDA Pro V4.1.x 中固定抛 `"Error: modify failed!"`；正确做法是先在移动器件前快照导线线段与附着 `NetLabel` → `sch_PrimitiveWire.delete()` 删旧线 → 平移器件/电源旗/矩形框/标题文字 → `sch_PrimitiveWire.create([seg])` 重建平移或正交 L 折跨界导线并 `createNetLabel` 恢复网络标（已封装进 `scripts/sch_builder.py move-group`，直接调用即可）。
```js
// 如需自定义提取，务必使用 eda.sch_PrimitiveAttribute.getAll()（切勿调用不存在的 sch_PrimitiveNetLabel）：
const rawAttrs = await eda.sch_PrimitiveAttribute.getAll().catch(() => []);
const net_labels = (rawAttrs || [])
  .filter(a => {
    const pt = String(a.getState_PrimitiveType?.() || '').toLowerCase();
    const pid = a.getState_ParentPrimitiveId?.() || null;
    const key = String(a.getState_Key?.() || '');
    return (pt.includes('netlabel') || (!pid && (key === 'Net' || key === 'Name' || key === ''))) && a.getState_Value?.();
  })
  .map(a => ({ net: String(a.getState_Value()), x: a.getState_X(), y: a.getState_Y() }));
```

### 配方 K：导出 PCB 焊盘/器件/走线/过孔快照 JSON（供 `pcb_router.py` & `pcb_layout_checker.py` 使用）
```js
// 在已打开的 PCB1 上执行，返回 JSON 落盘后直接传给 pcb_router.py / pcb_layout_checker.py
const components = (await eda.pcb_PrimitiveComponent.getAll()).map(c => ({
  des: c.getState_Designator(), x: c.getState_X(), y: c.getState_Y(), rot: c.getState_Rotation() || 0, layer: c.getState_Layer()
}));
const pads = (await eda.pcb_PrimitivePad.getAll()).map(p => ({
  des: p.getState_ComponentDesignator?.() || '', num: p.getState_PadNumber(), net: p.getState_Net() || '',
  x: p.getState_X(), y: p.getState_Y(), layer: p.getState_Layer(), size: p.getState_Pad()
}));
const tracks = (await eda.pcb_PrimitiveLine.getAll()).map(t => ({
  net: t.getState_Net() || '', layer: t.getState_Layer(),
  x1: t.getState_StartX(), y1: t.getState_StartY(), x2: t.getState_EndX(), y2: t.getState_EndY(), width: t.getState_LineWidth()
}));
const vias = (await eda.pcb_PrimitiveVia.getAll()).map(v => ({
  net: v.getState_Net() || '', x: v.getState_X(), y: v.getState_Y(), hole: v.getState_HoleDiameter(), diameter: v.getState_Diameter()
}));
return { components, pads, tracks, vias };
```
