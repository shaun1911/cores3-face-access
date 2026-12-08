"""face_detect: no exceptions (they are disabled), just nothrow + a heap pre-check."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\face_detect.cpp")
t = p.read_text(encoding="utf-8")

start = t.index("    // Model names are the .espdl file names as packed by the component.")
end = t.index("    return s_det != nullptr;")

new = '''    // Model names are the .espdl file names as packed by the component.
    // C++ exceptions are disabled on this target, so a failed allocation would
    // abort the device. Check the heap first and use nothrow as a second guard.
    const size_t internal_free = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    if (internal_free < FD_MIN_INTERNAL_FREE) {
        ESP_LOGW("fd", "skip detector: only %u bytes of internal RAM", (unsigned)internal_free);
        return false;
    }
    s_det = new (std::nothrow) human_face_detect::MSRMNP(
        "human_face_detect_msr_s8_v1.espdl", 0.5f, 0.5f,
        "human_face_detect_mnp_s8_v1.espdl", 0.5f, 0.5f);
    if (!s_det) {
        ESP_LOGW("fd", "detector construction failed (out of memory)");
        return false;
    }
'''
t = t[:start] + new + t[end:]

if "FD_MIN_INTERNAL_FREE" not in t.split("extern \"C\" bool fd_init")[0]:
    t = t.replace("namespace {",
                  "#define FD_MIN_INTERNAL_FREE (96 * 1024)   // detector needs a few tens of KB\n\nnamespace {", 1)

p.write_text(t, encoding="utf-8")
print("try/catch removed:", "try {" not in t)
print("heap pre-check:", "FD_MIN_INTERNAL_FREE" in t)
