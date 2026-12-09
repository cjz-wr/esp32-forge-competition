#!/usr/bin/env python3
"""PinMap-Synced Firmware Generator & Compiler Bridge (ESP-IDF Primary / Arduino & PlatformIO Optional).

Reads spec/pinmap.json (Single Source of Truth) and generates:
- include/board_pins.h (100% synced with schematic netlist)
- ESP-IDF (乐鑫官方首选推荐): CMakeLists.txt + sdkconfig.defaults + main/main.c (Bring-up LED heartbeat & log) + main/board_pins.h
- Optional Arduino / PlatformIO: bringup_test/ + app/ + platformio.ini
- Optional real compiler invocation (`idf.py` / `pio` / `arduino-cli`) with zero faking
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

PIO_BOARD_MAP = {
    "ESP32-C3": "esp32-c3-devkitm-1",
    "ESP32-S3": "esp32-s3-devkitc-1",
    "ESP32-C6": "esp32-c6-devkitc-1",
    "ESP32": "esp32dev",
}


def gpio_num(gpio_str: str) -> int:
    m = re.search(r"(\d+)", str(gpio_str))
    if not m:
        raise ValueError(f"Invalid GPIO identifier: {gpio_str}")
    return int(m.group(1))


def macro_key(block_id: str, sig_name: str) -> str:
    raw = f"PIN_{block_id}_{sig_name}".upper()
    return re.sub(r"[^A-Z0-9_]", "_", raw)


def render_board_pins_header(pinmap: Dict[str, Any]) -> str:
    family = pinmap["mcu_family"]
    model = pinmap.get("mcu_model", family)
    lines = [
        "#pragma once",
        "// Auto-generated from spec/pinmap.json by ESP32-Forge (Single Source of Truth).",
        "// DO NOT EDIT MANUALLY — update spec/pinmap.json and regenerate.",
        f'#define BOARD_MCU_FAMILY "{family}"',
        f'#define BOARD_MCU_MODEL "{model}"',
        "",
    ]

    i2c_sda = None
    i2c_scl = None
    seen_macros = set()
    for sig in pinmap.get("signals", []):
        m = macro_key(sig["block_id"], sig["name"])
        gnum = gpio_num(sig["gpio"])
        if m not in seen_macros:
            lines.append(f"#define {m} {gnum} // {sig['gpio']} ({sig.get('bus_type', 'gpio')})")
            seen_macros.add(m)
        if sig.get("bus_type") == "i2c":
            up = sig["name"].upper()
            if "SDA" in up and i2c_sda is None:
                i2c_sda = gnum
            if "SCL" in up and i2c_scl is None:
                i2c_scl = gnum
            if sig.get("i2c_addr"):
                addr_macro = re.sub(r"[^A-Z0-9_]", "_", f"I2C_ADDR_{sig['block_id']}".upper())
                lines.append(f"#define {addr_macro} {sig['i2c_addr']}")

    if i2c_sda is not None and i2c_scl is not None:
        lines.extend(["", f"#define BOARD_I2C_SDA {i2c_sda}", f"#define BOARD_I2C_SCL {i2c_scl}"])

    return "\n".join(lines) + "\n"


def render_bringup_ino(pinmap: Dict[str, Any]) -> str:
    has_i2c = any(s.get("bus_type") == "i2c" for s in pinmap.get("signals", []))
    led_macro = None
    for s in pinmap.get("signals", []):
        if "LED" in s.get("name", "").upper() or "LED" in s.get("block_id", "").upper():
            led_macro = macro_key(s["block_id"], s["name"])
            break

    lines = [
        "// ESP32-Forge Auto-Generated Hardware Bring-up Self-Test Firmware",
        "#include <Arduino.h>",
        '#include "../include/board_pins.h"',
    ]
    if has_i2c:
        lines.append("#include <Wire.h>")

    lines.extend(
        [
            "",
            "void setup() {",
            "  Serial.begin(115200);",
            "  delay(500);",
            '  Serial.println("=== ESP32-Forge Bring-up Self-Test ===");',
            '  Serial.print("MCU: "); Serial.println(BOARD_MCU_MODEL);',
        ]
    )
    if led_macro:
        lines.append(f"  pinMode({led_macro}, OUTPUT);")
    if has_i2c:
        lines.extend(
            [
                "  Wire.begin(BOARD_I2C_SDA, BOARD_I2C_SCL);",
                '  Serial.println("Scanning I2C bus...");',
                "  int found = 0;",
                "  for (uint8_t addr = 1; addr < 127; addr++) {",
                "    Wire.beginTransmission(addr);",
                "    if (Wire.endTransmission() == 0) {",
                '      Serial.print("  [OK] I2C device found at 0x");',
                "      Serial.println(addr, HEX);",
                "      found++;",
                "    }",
                "  }",
                '  Serial.print("Total I2C devices: "); Serial.println(found);',
            ]
        )
    lines.extend(
        [
            "}",
            "",
            "void loop() {",
            f"  digitalWrite({led_macro}, HIGH);" if led_macro else "  // Heartbeat",
            '  Serial.println("[HEARTBEAT] Board alive");',
            "  delay(500);",
            f"  digitalWrite({led_macro}, LOW);" if led_macro else "",
            "  delay(500);",
            "}",
        ]
    )
    return "\n".join(line for line in lines if line is not None) + "\n"


def render_app_ino(project_name: str) -> str:
    return (
        f"// ESP32-Forge Application Firmware Starter: {project_name}\n"
        "#include <Arduino.h>\n"
        '#include "../include/board_pins.h"\n\n'
        "void setup() {\n"
        "  Serial.begin(115200);\n"
        f'  Serial.println("Booting {project_name} on " BOARD_MCU_MODEL);\n'
        "}\n\n"
        "void loop() {\n"
        "  delay(1000);\n"
        "}\n"
    )


IDF_TARGET_MAP = {
    "ESP32-C3": "esp32c3",
    "ESP32-S3": "esp32s3",
    "ESP32-C6": "esp32c6",
    "ESP32": "esp32",
}


def render_esp_idf_sdkconfig(pinmap: Dict[str, Any]) -> str:
    family = pinmap.get("mcu_family", "ESP32-S3")
    model = str(pinmap.get("mcu_model", "")).upper()
    target = IDF_TARGET_MAP.get(family, "esp32s3")
    lines = [
        "# Auto-generated by ESP32-Forge (Official ESP-IDF defaults)",
        f'CONFIG_IDF_TARGET="{target}"',
    ]
    if "N16" in model:
        lines.append("CONFIG_ESPTOOLPY_FLASHSIZE_16MB=y")
    elif "N8" in model:
        lines.append("CONFIG_ESPTOOLPY_FLASHSIZE_8MB=y")
    else:
        lines.append("CONFIG_ESPTOOLPY_FLASHSIZE_4MB=y")

    if "R8" in model:
        lines.extend(["CONFIG_SPIRAM=y", "CONFIG_SPIRAM_MODE_OCT=y"])
    elif "R2" in model:
        lines.extend(["CONFIG_SPIRAM=y", "CONFIG_SPIRAM_MODE_QUAD=y"])

    return "\n".join(lines) + "\n"


def render_esp_idf_main(pinmap: Dict[str, Any], project_name: str) -> str:
    led_macro = None
    for s in pinmap.get("signals", []):
        if "LED" in s.get("name", "").upper() or "LED" in s.get("block_id", "").upper():
            led_macro = macro_key(s["block_id"], s["name"])
            break

    lines = [
        f"// ESP32-Forge Official ESP-IDF Bring-up & Application Starter: {project_name}",
        "#include <stdio.h>",
        '#include "freertos/FreeRTOS.h"',
        '#include "freertos/task.h"',
        '#include "driver/gpio.h"',
        '#include "esp_log.h"',
        '#include "board_pins.h"',
        "",
        f'static const char *TAG = "{project_name}";',
        "",
        "void app_main(void) {",
        f'    ESP_LOGI(TAG, "=== ESP32-Forge ESP-IDF Bring-up: {project_name} (%s) ===", BOARD_MCU_MODEL);',
    ]
    if led_macro:
        lines.extend(
            [
                f"    gpio_reset_pin({led_macro});",
                f"    gpio_set_direction({led_macro}, GPIO_MODE_OUTPUT);",
                "    int level = 0;",
                "    while (1) {",
                "        level = !level;",
                f"        gpio_set_level({led_macro}, level);",
                '        ESP_LOGI(TAG, "[HEARTBEAT] Board alive | LED=%d", level);',
                "        vTaskDelay(pdMS_TO_TICKS(500));",
                "    }",
            ]
        )
    else:
        lines.extend(
            [
                "    while (1) {",
                '        ESP_LOGI(TAG, "[HEARTBEAT] Board alive");',
                "        vTaskDelay(pdMS_TO_TICKS(1000));",
                "    }",
            ]
        )
    lines.append("}")
    return "\n".join(lines) + "\n"


def generate_firmware(
    pinmap: Dict[str, Any],
    out_dir: Path,
    project_name: str = "esp32_product",
    framework: str = "esp-idf",
) -> Dict[str, Any]:
    if framework not in {"arduino", "esp-idf"}:
        raise ValueError(f"Unsupported framework: {framework}")

    out_dir.mkdir(parents=True, exist_ok=True)
    header = render_board_pins_header(pinmap)
    generated_files: List[str] = []

    inc_path = out_dir / "include" / "board_pins.h"
    inc_path.parent.mkdir(parents=True, exist_ok=True)
    inc_path.write_text(header, encoding="utf-8")
    generated_files.append(str(inc_path))

    if framework == "arduino":
        bu = out_dir / "bringup_test" / "bringup_test.ino"
        bu.parent.mkdir(parents=True, exist_ok=True)
        bu.write_text(render_bringup_ino(pinmap), encoding="utf-8")
        generated_files.append(str(bu))

        app = out_dir / "app" / "app.ino"
        app.parent.mkdir(parents=True, exist_ok=True)
        app.write_text(render_app_ino(project_name), encoding="utf-8")
        generated_files.append(str(app))

        pio_board = PIO_BOARD_MAP.get(pinmap["mcu_family"], "esp32dev")
        pio_ini = out_dir / "platformio.ini"
        pio_ini.write_text(
            f"[platformio]\nsrc_dir = bringup_test\n\n[env:{pio_board}]\nplatform = espressif32\nboard = {pio_board}\nframework = arduino\nmonitor_speed = 115200\n",
            encoding="utf-8",
        )
        generated_files.append(str(pio_ini))
    else:
        main_dir = out_dir / "main"
        main_dir.mkdir(parents=True, exist_ok=True)
        (main_dir / "board_pins.h").write_text(header, encoding="utf-8")
        (main_dir / "main.c").write_text(render_esp_idf_main(pinmap, project_name), encoding="utf-8")
        (main_dir / "CMakeLists.txt").write_text(
            'idf_component_register(SRCS "main.c" INCLUDE_DIRS "." REQUIRES driver)\n',
            encoding="utf-8",
        )
        (out_dir / "CMakeLists.txt").write_text(
            f"cmake_minimum_required(VERSION 3.16)\ninclude($ENV{{IDF_PATH}}/tools/cmake/project.cmake)\nproject({project_name})\n",
            encoding="utf-8",
        )
        sdkcfg = out_dir / "sdkconfig.defaults"
        sdkcfg.write_text(render_esp_idf_sdkconfig(pinmap), encoding="utf-8")
        generated_files.extend([str(main_dir / "board_pins.h"), str(main_dir / "main.c"), str(out_dir / "CMakeLists.txt"), str(sdkcfg)])

    return {
        "framework": framework,
        "mcu_family": pinmap["mcu_family"],
        "generated_files": generated_files,
        "signal_count": len(pinmap.get("signals", [])),
    }


def _find_pio_executable() -> str | None:
    found = shutil.which("pio")
    if found:
        return found
    repo_root = Path(__file__).resolve().parent.parent
    candidates = [
        Path(sys.executable).resolve().parent / "pio.exe",
        Path(sys.executable).resolve().parent / "pio",
        repo_root / ".venv" / "Scripts" / "pio.exe",
        repo_root / ".venv" / "bin" / "pio.exe",
        repo_root / ".venv" / "bin" / "pio",
    ]
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return None


def try_compile(out_dir: Path, framework: str) -> Dict[str, Any]:
    if framework == "arduino":
        pio = _find_pio_executable()
        if pio:
            proc = subprocess.run([pio, "run"], cwd=str(out_dir), capture_output=True, text=True, timeout=600, check=False)
            return {"compiled": proc.returncode == 0, "tool": pio, "returncode": proc.returncode, "output": (proc.stdout + proc.stderr)[-3000:]}
        acli = shutil.which("arduino-cli")
        if acli:
            return {"compiled": False, "tool": "arduino-cli", "status": "READY_NEED_FQBN", "message": "Detected arduino-cli; specify installed esp32 FQBN to compile."}
        return {"compiled": False, "tool": None, "status": "COMPILER_NOT_INSTALLED", "message": "未检测到 pio 或 arduino-cli，已生成标准源码工程，安装编译链后即可一键编译。"}

    idf = shutil.which("idf.py")
    if idf:
        proc = subprocess.run([idf, "build"], cwd=str(out_dir), capture_output=True, text=True, timeout=240, check=False)
        return {"compiled": proc.returncode == 0, "tool": "idf.py", "returncode": proc.returncode, "output": (proc.stdout + proc.stderr)[-2000:]}
    return {"compiled": False, "tool": None, "status": "COMPILER_NOT_INSTALLED", "message": "未检测到 idf.py，已生成标准 ESP-IDF 工程。"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate pinmap-synced ESP32 firmware")
    parser.add_argument("--pinmap", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--name", default="esp32_product")
    parser.add_argument("--framework", choices=["esp-idf", "arduino"], default="esp-idf")
    parser.add_argument("--compile", action="store_true")
    args = parser.parse_args()

    pinmap = json.loads(Path(args.pinmap).read_text(encoding="utf-8"))
    res = generate_firmware(pinmap, Path(args.out_dir), project_name=args.name, framework=args.framework)
    if args.compile:
        res["compile_result"] = try_compile(Path(args.out_dir), args.framework)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
