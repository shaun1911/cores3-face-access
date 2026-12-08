"""Skip on-device detection while gating is off (it costs ~150ms/frame for nothing),
and pace the loop at roughly 1 fps when the PC answers quickly."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

old = """    if (s_fd_ok) {
        float score = 0;"""
new = """    if (s_fd_ok && s_fd_gate) {   // 150ms of inference we only pay when gating
        float score = 0;"""
if old in t:
    t = t.replace(old, new, 1)
    print("detection gated")
else:
    print("WARN: detection block not found")

# pace the loop: ~1 fps once the round trip is done
old_tail = """                       "not handled on site", 0x8899aa);
        }
    }
}"""
new_tail = """                       "not handled on site", 0x8899aa);
        }
        vTaskDelay(pdMS_TO_TICKS(LOOP_PAUSE_MS));
    }
}"""
if old_tail in t:
    t = t.replace(old_tail, new_tail, 1)
    print("loop paced")

if "LOOP_PAUSE_MS" not in t.split("static void usb_reader_task")[0]:
    t = t.replace("#define BUF_COUNT 2", "#define BUF_COUNT 2\n#define LOOP_PAUSE_MS 350   // keeps the cycle near 1 fps", 1)

p.write_text(t, encoding="utf-8")
print("pause define:", "LOOP_PAUSE_MS 350" in t)
