"""Stack size for app_main (C2) and non-throwing model allocation (C4)."""
from pathlib import Path

# --- main task stack: 3584 B is not enough for v4l2/jpeg/LVGL init + locals ---
for name in ("sdkconfig", "sdkconfig.defaults"):
    p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf") / name
    if not p.exists():
        print("skip", name)
        continue
    t = p.read_text(encoding="utf-8", errors="replace")
    if name == "sdkconfig":
        if "CONFIG_ESP_MAIN_TASK_STACK_SIZE=8192" not in t:
            t = t.replace("CONFIG_ESP_MAIN_TASK_STACK_SIZE=3584",
                          "CONFIG_ESP_MAIN_TASK_STACK_SIZE=8192", 1)
    else:
        if "CONFIG_ESP_MAIN_TASK_STACK_SIZE" not in t:
            t += "\n# app_main does v4l2/jpeg/LVGL init on its own stack (was 3584, overflowed)\nCONFIG_ESP_MAIN_TASK_STACK_SIZE=8192\n"
    p.write_text(t, encoding="utf-8")
    print(name, "->", "CONFIG_ESP_MAIN_TASK_STACK_SIZE=8192" in t)

# --- ESP-DL model allocation must not throw std::bad_alloc (abort -> reboot) ---
p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\face_detect.cpp")
t = p.read_text(encoding="utf-8")
old = '''    // Model names are the .espdl file names as packed by the component.
    s_det = new human_face_detect::MSRMNP("human_face_detect_msr_s8_v1.espdl", 0.5f, 0.5f,
                                          "human_face_detect_mnp_s8_v1.espdl", 0.5f, 0.5f);
    return s_det != nullptr;'''
new = '''    // Model names are the .espdl file names as packed by the component.
    // The detector allocates its tensors at construction time; a failed allocation
    // would otherwise throw std::bad_alloc and abort (i.e. reboot the device).
    try {
        s_det = new (std::nothrow) human_face_detect::MSRMNP(
            "human_face_detect_msr_s8_v1.espdl", 0.5f, 0.5f,
            "human_face_detect_mnp_s8_v1.espdl", 0.5f, 0.5f);
    } catch (...) {
        s_det = nullptr;
        ESP_LOGE("fd", "detector construction failed (out of memory?)");
    }
    return s_det != nullptr;'''
if old in t:
    t = t.replace(old, new, 1)
    if "#include <new>" not in t:
        t = t.replace("#include <cstring>", "#include <cstring>\n#include <new>", 1)
    if '#include "esp_log.h"' not in t:
        t = t.replace("#include <new>", '#include <new>\n#include "esp_log.h"', 1)
    p.write_text(t, encoding="utf-8")
    print("face_detect: nothrow + try/catch ok")
else:
    print("face_detect: ANCHOR MISSED")
