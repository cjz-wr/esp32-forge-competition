# 目录结构说明（CyberTank-ESP32S3 v1.1）

```text
examples/cybertank_antigravity/
├── spec/                           # 单一事实源（architecture / pinmap / bom / board_config）
├── datasheets/
│   └── modules/tft_154.md          # 1.54寸 ST7789 8P 彩屏实拍核对规格摘要
├── hardware/
│   ├── manufacturing/              # 嘉立创实机导出一键生产包
│   │   ├── Gerber_CyberTank_ESP32S3.zip
│   │   ├── BOM_CyberTank_ESP32S3.csv
│   │   └── PickAndPlace_CyberTank_ESP32S3.csv
│   └── reports/                    # 三轨闭环验证完整实机凭证
│       ├── esp32_rules_report.json
│       ├── schematic_erc_report.json
│       ├── schematic_layout_report.json
│       ├── schematic_netlist.json
│       ├── schematic_preview.png   # 视觉测试终版高清原理图
│       ├── pcb_sync_report.json
│       ├── pcb_drc_report.json
│       ├── pcb_layout_report.json
│       ├── silkscreen_check_report.json
│       └── pcb_preview.png         # 视觉测试终版高清 PCB 图
├── firmware/                       # 与 pinmap.json 同步的固件工程（官方 ESP-IDF 首选 + Arduino 备选）
│   ├── esp_idf/                    # 乐鑫官方 ESP-IDF 工程（首选推荐）
│   │   ├── CMakeLists.txt
│   │   ├── sdkconfig.defaults      # 自动锁定 esp32s3 + 16MB Flash + OPI PSRAM
│   │   └── main/
│   │       ├── CMakeLists.txt
│   │       ├── board_pins.h
│   │       └── main.c              # ESP-IDF 上电心跳与 LED 自检入口
│   ├── platformio.ini
│   ├── include/board_pins.h
│   ├── bringup_test/bringup_test.ino
│   └── app/app.ino
└── docs/                           # 面向用户的 5 件套产品交付文档（SKILL Step 7 & 8）
    ├── final-report.md             # 最终决策对比与三轨全验收报告（含视觉预览图与 BOM）
    ├── procurement-list.md         # 完整分平台采购清单（立创商城元件 + 淘/京/拼模块）
    ├── jlcpcb-order-guide.md       # 嘉立创一键打样与 SMT 贴片下单抄作业指南
    ├── bringup-flashing-guide.md   # 首测通电验板与免按键一键烧录手册（ESP-IDF 首选）
    └── user-manual.md              # 产品使用说明书（外观丝印/装配/开机/安全/参数）
```
