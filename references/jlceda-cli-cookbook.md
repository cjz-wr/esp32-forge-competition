# 嘉立创 EDA 专业版 CLI 实机操作速查手册（V4.1.126 实测验证）

> **铁律（Anti-GUI / Anti-Computer-Use）**：  
> 凡是支持终端命令的 Agent（Codex / Copilot / Antigravity / Claude Code / Cursor），**100% 的嘉立创 EDA 操作（建工程、搜器件、画原理图、连线、标 NC、跑 ERC、同步 PCB、改板框、布线、铺铜、丝印、跑 DRC、导出 PNG 视觉截图、导出 Gerber/BOM/坐标）MUST 全部通过 `lceda-pro` / `easyeda-pro` CLI 执行！**  
> **MUST NOT 使用 `computer-use` / 模拟鼠标点击 / 桌面截屏去画板或截屏！**
>
> **沙箱拦截处置（针对 Codex 等默认开沙箱的智能体）**：  
> 如果在受限沙箱里运行 `eda_bridge.py session-list` 或 `lceda-pro.exe invoke` 时因本地 IPC 通信/盘符权限失败，**MUST 申请取消沙箱（unsandboxed）重新执行该 CLI 命令**，或提示用户先打开嘉立创 EDA 专业版客户端；**严禁绕回 `computer-use` 去点击界面！**

---

## 1. 标准 3 步 CLI 调用模板（任何模型可直接照抄）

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

### 配方 A：新建工程并复用自动生成的 `Board1`（严禁重复 `createBoard`！）
```js
// 1. 新建工程（仅在独立 invoke 中调用 openProject，openProject 会重载渲染页！）
const info = await eda.dmt_Project.getCurrentProjectInfo();
// 复用默认生成的 Board1 -> Schematic1/P1 与 PCB1，严禁重复 createBoard/createSchematic 产生双 Board1！
const board = info.data.find(d => d.itemType === 'Board');
const schPageUuid = board.schematic.page[0].uuid;
const pcbUuid = board.pcb.uuid;
return { projectUuid: info.uuid, schPageUuid, pcbUuid };
```

### 配方 B：动态获取立创系统库 UUID 并实时检索现货料号（严禁写死 `'lcsc'`！）
```js
const sysLibUuid = await eda.lib_LibrariesList.getSystemLibraryUuid();
const hits = await eda.lib_Device.batchSearchDevices(['C2913202', 'C6186', 'C84681'], sysLibUuid);
return { sysLibUuid, hits };
```

### 配方 C：标准红框图纸（A3/A4）与标题栏设置（`showValue: false` 防重影！）
```js
const tabSch = await eda.dmt_EditorControl.openDocument(schPageUuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabSch).catch(() => {});
// 多模块工程（≥10 器件或 ≥3 功能区）自动升级系统库 Drawing-Symbol_A3 (1655x1170)
// 设置标题栏字段时 MUST 用 showValue: false（否则画布出现双层重叠重影文字！）
await eda.dmt_Schematic.modifySchematicPageTitleBlock(schPageUuid, {
  'Version':  { showTitle: false, showValue: false, value: 'V1.0' },
  'Drawed':   { showTitle: false, showValue: false, value: 'ESP32-Forge' },
  'Reviewed': { showTitle: false, showValue: false, value: '自动门禁通过' },
});
// 原理图功能分区框 & 说明框：MUST 用标准细实线（lineType = 0 / ESCH_PrimitiveLineType.SOLID，严禁虚线 lineType = 1！）
await eda.sch_PrimitiveRectangle.create(40, 1120, 420, 460, 0, 0, '#2563EB', 'none', 1, 0, 'none');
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

### 配方 I：纯 CLI 导出 Gerber / BOM / PickAndPlace 制造包
```js
const gerberFile = await eda.pcb_ManufactureData.getGerberFile('Gerber_Project');
const bomFile    = await eda.pcb_ManufactureData.getBomFile('BOM_Project');
const pnpFile    = await eda.pcb_ManufactureData.getPickAndPlaceFile('PickAndPlace_Project');
```
