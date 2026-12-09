# CyberTank-ESP32S3（v1.2）首测通电验板与免按键一键烧录手册

> 拿到刚做好的 PCB 后，**请严格按本手册的“先裸板上电自检 → 再断电插屏点亮”两步法操作**，可将新手烧屏、反插排母或驱动装错的风险降到 **0**。

---

## 1. 上电前 30 秒外观体检
1. 检查 **`U1`（ESP32-S3）**、**`U2`（AMS1117-3.3）**、**`U3`（CH340C）**、**`USB1`（Type-C）** 引脚无肉眼可见连锡或虚焊；
2. 若自行手焊 **`J1`（8P 彩屏排母）** 与 **`J2`（3P 光敏排母）**，确认排母焊在**顶层（有元件的一面）**且底部相邻焊盘无连锡；
3. **此时先不要插 1.54 寸彩屏和光敏模块！**

---

## 2. 电脑端准备（仅首次需要，约 1 分钟）

### 2.1 安装 CH340 串口驱动
本板采用免晶振 `CH340C`（`C84681`）实现稳定一键自动烧录：
- **Windows 10/11**：插上 Type-C **数据线**（注意不要用“仅充电线”）后，系统通常会自动联网安装驱动；若「设备管理器 → 端口 (COM 和 LPT)」未出现 `USB-SERIAL CH340 (COMx)`，请前往沁恒官网下载安装 `CH341SER.EXE`。
- **macOS / Linux**：系统大多已原生内置驱动，插线后终端输入 `ls /dev/tty.*`（macOS）或 `ls /dev/ttyUSB*`（Linux）应可见串口设备。

### 2.2 准备开发环境（优先推荐乐鑫官方 ESP-IDF）
- **ESP-IDF（乐鑫官方首选推荐 · VS Code ESP-IDF 插件 / 命令行 `idf.py`）**：
  - 官方原生支持最佳、对 **ESP32-S3 16MB Flash + 8MB Octal PSRAM** 与 Wi-Fi/LVGL/SPI DMA 稳定性与性能最完整；
  - 本工程已为你自动生成完整 ESP-IDF 工程目录：[examples/cybertank_antigravity/firmware/esp_idf/](../firmware/esp_idf/CMakeLists.txt)（已预配 [sdkconfig.defaults](../firmware/esp_idf/sdkconfig.defaults)：自动锁定 `CONFIG_IDF_TARGET="esp32s3"`、`16MB Flash` 与 `OPI PSRAM`）；
  - 在 VS Code 安装官方 **Espressif IDF** 插件，打开 `examples/cybertank_antigravity/firmware/esp_idf`，选择串口后直接点击底部「编译 → 烧录 → 监视器」，或在 ESP-IDF 终端一行运行：
    ```bash
    idf.py set-target esp32s3
    idf.py build flash monitor
    ```
- **备选 1 — PlatformIO（VS Code，可选）**：若习惯 PlatformIO 生态，可直接打开 [examples/cybertank_antigravity/firmware/platformio.ini](../firmware/platformio.ini)（已配置 `esp32-s3-devkitc-1`，支持切换 `framework = espidf` 或 `arduino`）。
- **备选 2 — Arduino IDE（可选轻量入门）**：若仅想快速刷现成 Arduino 生态示例，可在「开发板管理器」安装 `esp32 by Espressif Systems`，开发板选 `ESP32S3 Dev Module`，PSRAM 选 `OPI PSRAM`，Flash Size 选 `16MB (128Mb)`。

---

## 3. 第一步：安全裸板上电 & 刷入 Bring-up 自检固件

1. **连接电脑**：用带数据传输功能的 Type-C 线插入 `USB1`；
2. **摸温度 / 测电压（如有万用表）**：
   - 用手轻触 `U2`（AMS1117-3.3）应无明显烫手；
   - 如有万用表，测 `J1` 丝印 **`3V3`** 与 **`GND`** 之间电压，正常应为 **`3.25V ~ 3.35V`**；
3. **一键自动烧录（无需按任何按键！）**：
   - **ESP-IDF 首选流程**：打开 [firmware/esp_idf/main/main.c](../firmware/esp_idf/main/main.c)（自动引用统一引脚表 [board_pins.h](../firmware/esp_idf/main/board_pins.h)），选好 `CH340` 串口后执行 `idf.py flash monitor`（或点 VS Code 插件一键烧录）；
   - （可选 Arduino 流程：打开 [bringup_test.ino](../firmware/bringup_test/bringup_test.ino)，选中 `CH340` 串口直接点「上传 / Upload」）；
   - 板上 `CH340C + Q1/Q2 (SS8050)` 会通过 `DTR/RTS` 自动拉低 `EN` 与 `GPIO0` 进入下载模式，刷写完成后自动复位运行，**全程零按键操作**！
4. **验收现象（两项全绿即说明主板 100% 完好）**：
   - 打开串口监视器，波特率设为 **`115200`**，应每秒看到心跳日志输出；
   - 板上右上角绿色 **`状态灯`（`LED1`，`GPIO2`）** 开始按固定节奏闪烁！

> **物理救砖按键说明（备用）**：如果极端情况下需要强制手动进入下载模式，按住左侧丝印 **`下载`（`SW2`，`GPIO0`）** 不放 → 点按一下 **`复位`（`SW1`，`EN`）** → 松开 **`下载`**，再点上传即可。

---

## 4. 第二步：断电插屏 & 点亮全息赛博鱼缸

1. **务必先拔掉 Type-C 线完全断电！**（严禁带电热插拔屏幕）；
2. **核对丝印防反插与实体占位框**：将 1.54 寸 ST7789 彩屏插到 **`J1`（丝印 `1.54寸彩屏 3.3V (32x44mm)`）**，屏幕机身朝上落入顶层丝印四角占位框内（完全避开顶部 ESP32 天线、左侧按键/Type-C、右侧状态灯与光敏模块），并**逐针核对屏幕背面引脚与 PCB 顶层丝印 100% 对齐**：

| J1 针脚 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **PCB 丝印** | `GND` | `3V3` | `SCL` | `SDA` | `RES` | `DC` | `CS` | `BLK` |
| **ESP32-S3 连接** | `GND` | `+3.3V` | `GPIO12` | `GPIO11` | `GPIO10` | `GPIO9` | `GPIO8` | `GPIO7`（默认上拉亮屏） |

3. 重新插上 Type-C 线，打开 [app.ino](../firmware/app/app.ino)（或刷入你喜欢的原版 CyberTank Pro 鱼缸固件，**本板 SPI 引脚与原版方案 1 完全一致：`SCK=12, MOSI=11, RST=10, DC=9, CS=8, BLK=7`**），点击「上传」一键烧录；
4. 屏幕正常亮起动画后，把 `30×30×30mm` 全息分光棱镜摆在 1.54 寸彩屏正上方，即可看到悬浮在空中的赛博全息小鱼！
5. 如需安装外壳，使用 4 颗 **M2.5 螺丝/铜柱**穿过板子四角的 **`H1 ~ H4`** 定位孔固定即可。

---

## 5. 常见问题排错速查（FAQ）

| 现象 | 最可能原因 | 1 分钟排查方法 |
| :--- | :--- | :--- |
| **插上 Type-C 电脑无任何反应 / 无 COM 口** | 用了“仅充电线”，或未装 CH340 驱动 | ① 换一根确认能传手机数据的 Type-C 线；② 检查设备管理器是否缺少 `CH341SER` 驱动 |
| **上传卡在 `Connecting..._____...`** | 串口被其他串口助手占用，或 `Q1/Q2` 虚焊 | ① 关闭其他占串口软件重试；② 尝试手动救砖：按住 `下载(SW2)` 点按 `复位(SW1)` 后松手再上传 |
| **主板心跳正常，但插上屏幕后全黑不亮** | 排母插反了一端，或背光引脚未拉高 | ① 立即断电核对 `GND/3V3` 与屏幕背面丝印是否对齐；② 确认 `J1` 焊盘无虚焊（板载 `R4` 已默认拉高 `BLK`） |
| **屏幕亮背光但花屏/颜色反转** | ST7789 驱动库未开启颜色反色或镜像模式 | 在 `TFT_eSPI` / `LovyanGFX` 配置中开启 `invertDisplay(true)`，全息棱镜反射需开启水平/垂直镜像 |
| **Wi-Fi 配网时板子反复重启** | 电脑 USB 口供电电流太弱或线缆压降过大 | 换插电脑主板后置 USB 3.0 接口或 5V/1A 以上手机充电头供电测试 |
