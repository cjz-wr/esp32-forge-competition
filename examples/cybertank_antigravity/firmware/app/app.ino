// ESP32-Forge Application Firmware Starter: CyberTank_ESP32S3
#include <Arduino.h>
#include "../include/board_pins.h"

void setup() {
  Serial.begin(115200);
  Serial.println("Booting CyberTank_ESP32S3 on " BOARD_MCU_MODEL);
}

void loop() {
  delay(1000);
}
