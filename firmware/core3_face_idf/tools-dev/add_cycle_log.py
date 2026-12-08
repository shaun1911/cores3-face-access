"""Log the full capture cycle so we can see where the 2s between frames goes."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

if "t_cycle" not in t:
    t = t.replace("        static int idle_count;",
                  "        uint32_t t_cycle = now_ms();\n        static int idle_count;", 1)
    t = t.replace("        vTaskDelay(pdMS_TO_TICKS(LOOP_PAUSE_MS));",
                  "        ESP_LOGI(TAG, \"cycle %lu ms\", (unsigned long)(now_ms() - t_cycle));\n"
                  "        vTaskDelay(pdMS_TO_TICKS(LOOP_PAUSE_MS));", 1)

p.write_text(t, encoding="utf-8")
print("cycle log:", "cycle %lu ms" in t)
