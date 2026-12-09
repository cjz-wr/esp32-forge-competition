// ESP32-Forge Official ESP-IDF Bring-up Template
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "board_pins.h"

static const char *TAG = "esp32_forge";

void app_main(void) {
    ESP_LOGI(TAG, "=== ESP32-Forge Official ESP-IDF Bring-up (%s) ===", BOARD_MCU_MODEL);
    while (1) {
        ESP_LOGI(TAG, "[HEARTBEAT] Board alive");
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}
