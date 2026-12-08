"""Diagnostic build: no capture at all, just the static UI. If it still flickers, the
display config is at fault rather than camera/PSRAM contention."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

t = t.replace('static const char *FW = "0.6";', 'static const char *FW = "0.7-diag";', 1)
t = t.replace('"CoreS3 face access  v0.6"', '"CoreS3 face access  v0.7-diag"', 1)

# right after the UI is up and before the camera starts, idle forever
if "DIAG_STATIC_ONLY" not in t:
    anchor = """    esp_err_t cam_err = camera_open();"""
    add = """#ifdef DIAG_STATIC_ONLY
    set_status("waiting", "static diag", 0x66dd88);
    while (true) {
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
#endif

    esp_err_t cam_err = camera_open();"""
    t = t.replace(anchor, add, 1)
    print("static diag hook added")

p.write_text(t, encoding="utf-8")

# enable it via the build flags
cm = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\CMakeLists.txt")
c = cm.read_text(encoding="utf-8")
if "DIAG_STATIC_ONLY" not in c:
    c = c.replace('idf_component_register(', 'add_compile_definitions(DIAG_STATIC_ONLY)\nidf_component_register(', 1)
    cm.write_text(c, encoding="utf-8")
print("diag enabled:", "DIAG_STATIC_ONLY" in cm.read_text(encoding="utf-8"))
