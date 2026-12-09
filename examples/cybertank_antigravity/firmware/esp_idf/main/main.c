// ESP32-Forge Official ESP-IDF Bring-up & Application Starter: cybertank_esp32s3
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "board_pins.h"

static const char *TAG = "cybertank_esp32s3";

void app_main(void) {
    ESP_LOGI(TAG, "=== ESP32-Forge ESP-IDF Bring-up: cybertank_esp32s3 (%s) ===", BOARD_MCU_MODEL);
    gpio_reset_pin(PIN_STATUS_LED_LED_STATUS);
    gpio_set_direction(PIN_STATUS_LED_LED_STATUS, GPIO_MODE_OUTPUT);
    int level = 0;
    while (1) {
        level = !level;
        gpio_set_level(PIN_STATUS_LED_LED_STATUS, level);
        ESP_LOGI(TAG, "[HEARTBEAT] Board alive | LED=%d", level);
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}
