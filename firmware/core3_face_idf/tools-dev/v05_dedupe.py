"""v0.5: only touch the UI when the state actually changes (stops the flicker while
idle) and let the 'verifying' verdict show the live picture with 识别中."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

# version
t = t.replace('static const char *FW = "0.4";', 'static const char *FW = "0.5";', 1)
t = t.replace('"CoreS3 face access  v0.4"', '"CoreS3 face access  v0.5"', 1)

# map verifying -> 识别中 on the device
old_tail = '''        } else {
            set_status(strcmp(status, "unknown") == 0 ? "unknown" : "no face",
                       "not handled on site", 0x8899aa);'''
new_tail = '''        } else if (strcmp(status, "verifying") == 0) {
            set_status("recognising", "confirming", 0xffffff);
        } else {
            set_status(strcmp(status, "unknown") == 0 ? "unknown" : "no face",
                       "not handled on site", 0x8899aa);'''
if old_tail in t:
    t = t.replace(old_tail, new_tail, 1)
    print("verifying maps to 识别中")

# dedupe inside set_status
old_head = '''static void set_status(const char *line1, const char *line2, uint32_t color)
{
    (void)line2;'''
new_head = '''static void set_status(const char *line1, const char *line2, uint32_t color)
{
    (void)line2;'''
if old_head not in t:
    print("WARN: set_status head not found")

# insert the early-out right after the mapping is computed
anchor = '''    s_preview_on = !prompt_only;'''
add = '''    s_preview_on = !prompt_only;

    // Redrawing the same text every cycle is what made the screen flicker.
    static const char *last_cn;
    static uint32_t last_col;
    if (cn == last_cn && col == last_col) {
        return;
    }
    last_cn = cn;
    last_col = col;'''
if anchor in t and "last_cn" not in t:
    t = t.replace(anchor, add, 1)
    print("state dedupe added")

p.write_text(t, encoding="utf-8")
print("FW 0.5:", 'FW = "0.5"' in t)
