"""Instrument: count UI updates and preview refreshes, so we can tell whether the
flicker comes from our code or from the panel/LVGL task itself."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

t = t.replace('static const char *FW = "0.5";', 'static const char *FW = "0.6";', 1)
t = t.replace('"CoreS3 face access  v0.5"', '"CoreS3 face access  v0.6"', 1)

# counters
if "s_ui_updates" not in t:
    t = t.replace("static bool s_preview_on;",
                  "static bool s_preview_on;\n"
                  "static uint32_t s_ui_updates;      // real LVGL state changes\n"
                  "static uint32_t s_preview_draws;   // full-frame picture refreshes", 1)

# count a real update
anchor = """    last_cn = cn;
    last_col = col;"""
if anchor in t and "s_ui_updates++" not in t:
    t = t.replace(anchor, anchor + "\n    s_ui_updates++;   // this call will touch LVGL", 1)
    print("ui counter added")

# count preview draws
anchor2 = """        uint32_t copy_ms = now_ms() - t_copy0;
        preview_update();"""
if anchor2 in t and "s_preview_draws++" not in t:
    t = t.replace(anchor2, """        uint32_t copy_ms = now_ms() - t_copy0;
        preview_update();
        s_preview_draws++;""", 1)
    print("preview counter added")

# report every 5 s from the main loop
old_sleep = "        vTaskDelay(pdMS_TO_TICKS(LOOP_PAUSE_MS));"
new_sleep = """        static uint32_t last_report;
        if (now_ms() - last_report > 5000) {
            last_report = now_ms();
            ESP_LOGI(TAG, "ui updates=%lu preview draws=%lu",
                     (unsigned long)s_ui_updates, (unsigned long)s_preview_draws);
        }
        vTaskDelay(pdMS_TO_TICKS(LOOP_PAUSE_MS));"""
if old_sleep in t and "ui updates=" not in t:
    t = t.replace(old_sleep, new_sleep, 1)
    print("periodic report added")

p.write_text(t, encoding="utf-8")
print("FW 0.6:", 'FW = "0.6"' in t)
