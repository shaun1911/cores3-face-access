"""Make the standby transition force a UI redraw.

set_status() skips work when the (text, colour) pair is unchanged, which is what
stops the flicker. But after standby the prompt image objects must be re-shown even
though the text is identical, so clear the dedupe memory on enter/exit.
"""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")
ok, fail = [], []


def sub(old, new, tag):
    global t
    if old not in t:
        fail.append(tag)
        return
    t = t.replace(old, new, 1)
    ok.append(tag)


# file-scope dedupe state instead of function statics
sub("""    // Redrawing the same text every cycle is what made the screen flicker.
    static const char *last_cn;
    static uint32_t last_col;
    if (cn == last_cn && col == last_col) {
        return;
    }
    last_cn = cn;
    last_col = col;""",
    """    // Redrawing the same text every cycle is what made the screen flicker.
    if (!s_ui_dirty && cn == s_last_cn && col == s_last_col) {
        return;
    }
    s_last_cn = cn;
    s_last_col = col;
    s_ui_dirty = false;""",
    "dedupe-file-scope")

sub("static volatile bool s_resume_req;",
    "static volatile bool s_resume_req;\n"
    "static const char *s_last_cn;      // dedupe memory for set_status()\n"
    "static uint32_t s_last_col;\n"
    "static bool s_ui_dirty;            // force the next set_status() to redraw",
    "dedupe-globals")

# force a redraw when entering and leaving standby
sub("static void standby_enter(void)\n{\n    s_standby = true;",
    "static void standby_enter(void)\n{\n    s_standby = true;\n    s_ui_dirty = true;",
    "dirty-on-enter")
sub("static void standby_exit(void)\n{\n    s_standby = false;",
    "static void standby_exit(void)\n{\n    s_standby = false;\n    s_ui_dirty = true;",
    "dirty-on-exit")

p.write_text(t, encoding="utf-8")
print("ok:", ok)
print("missed:", fail)
