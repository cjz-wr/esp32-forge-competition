// ESP32-Forge Arduino / PlatformIO Bring-up Starter Template
#include <Arduino.h>
#include "../include/board_pins.h"

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("=== ESP32-Forge Bring-up Self-Test ===");
  Serial.print("MCU: ");
  Serial.println(BOARD_MCU_MODEL);
}

void loop() {
  Serial.println("[HEARTBEAT] Board alive");
  delay(1000);
}
