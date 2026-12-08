"""Measure how long the trailing vTaskDelay really takes (LVGL flush steals the loop)."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

old = """        ESP_LOGI(TAG, "cycle %lu ms", (unsigned long)(now_ms() - t_cycle));
        vTaskDelay(pdMS_TO_TICKS(LOOP_PAUSE_MS));"""
new = """        ESP_LOGI(TAG, "cycle %lu ms", (unsigned long)(now_ms() - t_cycle));
        uint32_t t_pause = now_ms();
        vTaskDelay(pdMS_TO_TICKS(LOOP_PAUSE_MS));
        ESP_LOGI(TAG, "pause asked %d ms, took %lu ms", LOOP_PAUSE_MS,
                 (unsigned long)(now_ms() - t_pause));"""
if old in t:
    t = t.replace(old, new, 1)
    print("pause instrumentation added")
else:
    print("WARN: pause block not found")

p.write_text(t, encoding="utf-8")
