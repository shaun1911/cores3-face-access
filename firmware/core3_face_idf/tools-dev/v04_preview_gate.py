"""v0.4: bump the version (so we can prove which build runs) and stop refreshing the
preview while the prompt is on screen."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

# 1) version
t = t.replace('#define FW "0.2"', '#define FW "0.4"', 1)
t = t.replace('"CoreS3 face access  v0.3"', '"CoreS3 face access  v0.4"', 1)

# 2) which states show the camera image
if "s_preview_on" not in t:
    t = t.replace("static lv_obj_t *s_prompt;",
                  "static lv_obj_t *s_prompt;\nstatic bool s_preview_on;   // only refresh the picture while somebody is in view", 1)

# 3) set_status decides preview vs prompt from the actual PC verdict
old_map = '''    bool no_face = strcmp(line1, "PASS") != 0 && strcmp(line1, "recognising") != 0;'''
new_map = '''    // Prompt-only states: nobody in view (or the PC saw no face / did not answer).
    bool prompt_only = strcmp(line1, "PASS") != 0 &&
                       strcmp(line1, "recognising") != 0 &&
                       strcmp(line1, "DENIED") != 0 &&
                       strcmp(line1, "unknown") != 0;
    s_preview_on = !prompt_only;'''
if old_map in t:
    t = t.replace(old_map, new_map, 1)
    print("state mapping updated")
else:
    print("WARN: state mapping not found")

t = t.replace("""    if (s_cam_obj) {
        if (no_face) lv_obj_add_flag(s_cam_obj, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_remove_flag(s_cam_obj, LV_OBJ_FLAG_HIDDEN);
    }
    if (s_prompt) {
        if (no_face) lv_obj_remove_flag(s_prompt, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_prompt, LV_OBJ_FLAG_HIDDEN);
    }
    // A previous person's name must not linger once a new attempt starts.
    if (s_banner_obj && no_face) {
        lv_obj_add_flag(s_banner_obj, LV_OBJ_FLAG_HIDDEN);
    } else if (s_banner_obj && strcmp(line1, "recognising") == 0) {
        lv_obj_add_flag(s_banner_obj, LV_OBJ_FLAG_HIDDEN);
    }""",
"""    if (s_cam_obj) {
        if (prompt_only) lv_obj_add_flag(s_cam_obj, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_remove_flag(s_cam_obj, LV_OBJ_FLAG_HIDDEN);
    }
    if (s_prompt) {
        if (prompt_only) lv_obj_remove_flag(s_prompt, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_prompt, LV_OBJ_FLAG_HIDDEN);
    }
    // A previous person's name must not linger once a new attempt starts.
    if (s_banner_obj && (prompt_only || strcmp(line1, "recognising") == 0)) {
        lv_obj_add_flag(s_banner_obj, LV_OBJ_FLAG_HIDDEN);
    }""", 1)

# 4) skip the preview work entirely while the prompt is shown
old_grab = '''    if (s_shot) {
        uint32_t t_copy0 = now_ms();'''
new_grab = '''    if (s_shot && s_preview_on) {
        uint32_t t_copy0 = now_ms();'''
if old_grab in t:
    t = t.replace(old_grab, new_grab, 1)
    print("preview gated on state")
else:
    print("WARN: preview block not found")

# 5) start in prompt state
t = t.replace('set_status("camera ready", "waiting for a face", 0x66dd88);',
              'set_status("waiting", "stand in front", 0x66dd88);', 1)

p.write_text(t, encoding="utf-8")
print("FW 0.4:", '#define FW "0.4"' in t)
print("preview gated:", "if (s_shot && s_preview_on)" in t)
