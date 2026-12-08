"""Final hygiene: drop the dead s_detail and the always-false s_force_send."""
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


sub("static lv_obj_t *s_status;\nstatic lv_obj_t *s_detail;\n", "static lv_obj_t *s_status;\n", "drop-detail-var")
sub("static bool s_force_send;  // debug: send even when no face was detected\n", "", "drop-force-var")
sub("        if (s_fd_gate && s_faces <= 0 && !s_force_send) {",
    "        if (s_faces <= 0) {", "drop-force-check")
sub('''        ESP_LOGI(TAG, "face %d score=%.2f w=%d%s", s_faces, score, fw,
                 s_force_send ? " (debug frame)" : "");''',
    '''        ESP_LOGD(TAG, "face %d score=%.2f w=%d", s_faces, score, fw);''',
    "drop-force-log")
sub("        s_force_send = false;   // the gate means what it says: no face, no frame\n", "", "drop-force-assign")

p.write_text(t, encoding="utf-8")
print("ok:", ok)
print("missed:", fail)
print("remaining refs:", t.count("s_force_send"), t.count("s_detail"))
