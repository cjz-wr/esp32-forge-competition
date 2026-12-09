# 任务列表（CyberTank-ESP32S3 v1.1）

- [x] Step 0-1: 许愿需求与物理/组装约束初始化（`hybrid` 混合组装 + 60×50mm 免费打样窗口）
- [x] Step 2: ESP32-S3-WROOM-1-N16R8 选型、`CH340C + SS8050` 一键自动烧录与四平台零幻觉资料核验
- [x] Step 3: 锁定 SSOT（`architecture/pinmap/bom/board_config`）并通过 `validate_esp32_rules.py`（0 Error / 0 Warning）
- [x] Step 4: 实机生成标准红框 A3 中文原理图，通过 `SCH-L01~L08` + 原生 ERC=0 + 视觉测试闭环（`schematic_preview.png`）
- [x] Step 5-6: 完成 PCB 布局、45° 倒角布线、4× M2.5 定位孔、中文丝印防重叠、原生 DRC=0 + `PCB-Q01~Q08` + `S001~S005` + 视觉测试闭环（`pcb_preview.png`）并导出 `Gerber / BOM / PnP`
- [x] Step 7: 由 `spec/pinmap.json` 生成 `board_pins.h`、Bring-up 自检与业务固件
- [x] Step 8: 在 `docs/` 输出面向小白的三件套交付报告（`final-report.md`、`jlcpcb-order-guide.md`、`bringup-flashing-guide.md`）并同步 `.workflow/tree.md`
