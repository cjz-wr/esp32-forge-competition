# ESP32 系列选型知识矩阵（仅限官方认证模组优先）

> 本 Skill 严格限定主控为 **ESP32 系列**，并默认优先选用经过射频认证的官方模组（Module），避免 AI 直接绘制裸芯片（SoC）射频匹配网络导致通信异常。

| 系列与推荐模组 | 核心规格 | 无线能力 | 内置 USB-JTAG | 典型适用场景 | 选型硬避坑提示 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **ESP32-C3** (`ESP32-C3-MINI-1` / `WROOM-02`) | RISC-V 单核 160MHz，4MB Flash | Wi-Fi 4 + BLE 5.0 | 是（GPIO18/19，省串口芯片） | 低成本传感器节点、桌面小站、智能开关 | GPIO 数量较少；无经典蓝牙；无 PSRAM；注意 GPIO2/8/9 为 Strapping 脚 |
| **ESP32-S3** (`ESP32-S3-WROOM-1-N16R8`) | Xtensa 双核 240MHz + 向量指令，支持 Octal PSRAM | Wi-Fi 4 + BLE 5.0 | 是（GPIO19/20，支持 USB OTG） | 彩屏 HMI、AI 语音/轻量视觉、复杂多外设产品 | 峰值电流高（建议 3.3V ≥ 800mA~1A）；注意 GPIO0/3/45/46 Strapping；Octal PSRAM 版本禁用 GPIO35/36/37 |
| **ESP32-C6** (`ESP32-C6-WROOM-1`) | RISC-V 单核 160MHz + 低功耗核 | Wi-Fi 6 + BLE 5.3 + Zigbee/Thread | 是（GPIO12/13） | 智能家居 Matter / Zigbee 节点与网关 | 注意 GPIO4/5/8/9/15 Strapping 约束；确认 Arduino Core ≥ 3.x 或 ESP-IDF ≥ 5.1 |
| **经典 ESP32** (`ESP32-WROOM-32E`) | Xtensa 双核 240MHz，生态资料最海量 | Wi-Fi 4 + **经典蓝牙 BR/EDR** + BLE | 否（需外挂 CH340C/CP2102） | 蓝牙音频（A2DP）、双路 DAC、老工程兼容 | GPIO34~39 仅输入无内部上下拉；GPIO6~11 接内部 Flash 禁动；GPIO0/2/12/15 为 Strapping 脚 |

## 小白默认一键自动烧录策略（防烧录劝退）
- **经典 `ESP32`（无原生 USB）**：**默认必配** `CH340C`（立创基础库 `C84681`，免晶振）+ 双 NPN 三极管（如 `UMH3N` 或两颗基础库 `S8050`）DTR/RTS 自动复位下载电路，连接 `EN` 与 `GPIO0`；插线直接点“上传”即可，无需手按按键。
- **`ESP32-C3 / S3 / C6`（带原生 USB-JTAG）**：
  - 默认启用**原生 USB-JTAG 一键自动下载** + `EN` 脚 RC 延时电路（10kΩ + 100nF/1uF）+ 物理 `BOOT`/`RST` 救砖按键；
  - 若目标用户为纯小白或频繁开发调试，推荐同时提供「升级 `CH340C + DTR/RTS` 独立串口自动烧录」方案（彻底规避固件写死 USB 引脚或休眠导致串口失联的问题）；
  - **硬核防呆**：`ESP32-C3` / `ESP32-C6` 的自动下载 BOOT 脚是 **`GPIO9`**，`ESP32-S3` / 经典 `ESP32` 是 **`GPIO0`**，由 `validate_esp32_rules.py`（规则 `R016`）自动拦截错接。

## 选型快速决策树
1. **需要经典蓝牙音频（A2DP）或原生 DAC** → 选 `ESP32-WROOM-32E`（配 CH340C 自动下载）。
2. **需要彩色屏幕、摄像头、语音、大内存 PSRAM 或 >15 个可用 GPIO** → 选 `ESP32-S3-WROOM-1`（内置 USB，无需 CH340）。
3. **需要 Zigbee / Thread / Matter / Wi-Fi 6** → 选 `ESP32-C6-WROOM-1`。
4. **追求极致低成本、小型温湿度/OLED/IoT 节点（≤10 个 GPIO）** → 首选 `ESP32-C3-MINI-1` 或 `ESP32-C3-WROOM-02`。
