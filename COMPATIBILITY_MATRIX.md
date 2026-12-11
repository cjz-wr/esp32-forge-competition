# 多模型厂商兼容性实测矩阵

> 严格遵循赛事计分规则：**使用同一作品版本（相同 Git Commit）和同一组测试样例（Case 01 ~ Case 03）实测不同模型厂商，同一厂商仅计一次，只统计实测通过的厂商。**

- **已录入厂商数**：`1`
- **全量通过厂商数（计分有效）**：`1`

| 序号 | 模型厂商 | 模型名称与版本 | 作品 Commit | Case 01 | Case 02 | Case 03 | 综合结论 | 运行记录 |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| 1 | Google | `Antigravity (Gemini)` | `518e4fd` | `pass` | `pass` | `pass` | **PASS** | [report.md](benchmarks/google/report.md) |

---

## 附：跨平台真实实机端到端验证（4 层工业网关 & 555 呼吸灯 · 嘉立创 EDA 专业版全在线实测）

> 说明：以下为不同 Agent 宿主与轻/重模型在真实嘉立创 EDA 专业版 CLI 上跑通本 Skill 零坐标流水线的端到端实测数据（独立于上方赛事官方 Case 01~03 计分表，用于验证本 Skill 的跨平台迁移、复杂 4 层板与弱模型兜底能力）。

| 平台 / 宿主 | 模型 | 测试工程与档位 | 端到端耗时 | 器件规模与板框 | 原生 ERC | 原生 DRC（飞线） | 参考样例与实测亮点 |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **WorkBuddy** | `Hunyuan 4 Flash (hy4flash)` | **ESP32-S3 4 层工业网关**（`⚡ speed` · `v1.8.2`） | **12 分 16 秒**（3 页原理图 3m15s，4L 终轮布线 38s） | **66 颗 · 4 层 `80 × 70 mm`**（`W5500` + 隔离 RS485 + 24V Buck + SPI 屏） | `0`（电气） | **`0`（0 飞线）** | [examples/esp32s3_4l_gateway_workbuddy_hy4flash](examples/esp32s3_4l_gateway_workbuddy_hy4flash/) · 自主移开 `C4` + 旋转 `W5500` 90° 后 1 遍 100% 连通，完整导出 4L Gerber/BOM/CPL/`.epro2` |
| **DeepSeek Harness (`dsh`)** | `DeepSeek` | **ESP32-S3 4 层工业网关**（`⚡ speed` · `v1.8.4`） | **30 分**（首版 4L 出图 8 分 22 秒，自主收敛至 DRC=0） | **73 颗 · 4 层 `82 × 78 mm`**（原创增配 `SS34` 防倒灌 + 3 颗状态 LED + 314 焊盘） | `0`（error） | **`0`（0 飞线）** | [examples/esp32s3_4l_gateway_deepseek_dsh](examples/esp32s3_4l_gateway_deepseek_dsh/) · 100% 零参考独立原创，导出完整 4L Gerber/BOM/CPL/`.epro2` + `pinmap_auto.json` + [设计说明](examples/esp32s3_4l_gateway_deepseek_dsh/hardware/README.md) |
| **WorkBuddy** | `Hunyuan 4 Flash (hy4flash)` | `555 锂电呼吸灯`（`🚀 turbo` · `v1.5.3`） | **1 分 58 秒**（出板 98 秒，布线 4 秒） | 24 颗全贴片 · `50 × 40 mm` | `0` | `0`（0 飞线） | [examples/555_breath_workbuddy_hy4flash](examples/555_breath_workbuddy_hy4flash/) · 零重画一次过，USB-C / PH2.0 外向贴边，4 角定位孔 |
| **DeepSeek Harness (`dsh`)** | `DeepSeek` | `555 锂电呼吸灯`（`🚀 turbo` · `v1.5.3`） | **2 分 14 秒**（纯构建耗时） | 39 颗全贴片 · `66 × 50 mm` | `0` | `0`（0 飞线） | [examples/555_breath_deepseek_dsh](examples/555_breath_deepseek_dsh/) · 双 `TLC555` 真 PWM + `DW01A/FS8205A` 完整锂电保护 + 齐全 BOM/文档 |
| **TRAE CN** | TRAE CN 默认模型 | `555 锂电呼吸灯` | 32 分钟 | 22 颗 · 含 18650 电池座 | — | `0`（0 飞线） | 14 网络一次布通，USB-C / SW1 外向贴边（已据此新增共线定位孔硬校验） |

