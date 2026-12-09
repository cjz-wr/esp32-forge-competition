// ESP32-Forge Auto-Generated Hardware Bring-up Self-Test Firmware
#include <Arduino.h>
#include "../include/board_pins.h"

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("=== ESP32-Forge Bring-up Self-Test ===");
  Serial.print("MCU: "); Serial.println(BOARD_MCU_MODEL);
  pinMode(PIN_STATUS_LED_LED_STATUS, OUTPUT);
}

void loop() {
  digitalWrite(PIN_STATUS_LED_LED_STATUS, HIGH);
  Serial.println("[HEARTBEAT] Board alive");
  delay(500);
  digitalWrite(PIN_STATUS_LED_LED_STATUS, LOW);
  delay(500);
}
