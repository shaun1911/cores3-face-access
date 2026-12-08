"""Preview only every 2nd capture: full-res image costs camera bandwidth."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

old = """    // preview first (cheap, and it is the frame we are about to judge)
    if (s_shot) {"""
new = """    // preview first, but only every 2nd frame: a full-screen 153KB update starves
    // the camera DMA and drops the capture rate to ~1 fps
    static int s_prev_n;
    if (s_shot && (++s_prev_n & 1) == 0) {"""
if old in t:
    t = t.replace(old, new, 1)
    print("preview throttled to every 2nd frame")
else:
    print("WARN: preview block not found")

p.write_text(t, encoding="utf-8")
