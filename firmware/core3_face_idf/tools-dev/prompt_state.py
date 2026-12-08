"""No-face state shows a '请看这里' prompt instead of the camera frame, and any
previous name banner is cleared as soon as a new attempt starts."""
from pathlib import Path

main = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = main.read_text(encoding="utf-8")

# 1) declare the second font
if "font_big" not in t:
    t = t.replace("LV_FONT_DECLARE(font_cn);",
                  "LV_FONT_DECLARE(font_cn);\nLV_FONT_DECLARE(font_big);", 1)

# 2) prompt object global
if "s_prompt" not in t:
    t = t.replace("static lv_obj_t *s_cam_obj;",
                  "static lv_obj_t *s_cam_obj;\nstatic lv_obj_t *s_prompt;   // 'please look here' shown when nobody is in view", 1)

# 3) toggle image / prompt / banner inside set_status
old = '''    if (!bsp_display_lock(0)) return;
    lv_label_set_text(s_status, cn);
    lv_obj_set_style_text_color(s_status, lv_color_hex(col), 0);
    bsp_display_unlock();
}'''
new = '''    bool no_face = strcmp(line1, "PASS") != 0 && strcmp(line1, "recognising") != 0;

    if (!bsp_display_lock(0)) return;
    lv_label_set_text(s_status, cn);
    lv_obj_set_style_text_color(s_status, lv_color_hex(col), 0);

    // Nobody in view: show the guidance prompt instead of a pointless dark picture.
    if (s_cam_obj) {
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
    }
    bsp_display_unlock();
}'''
if old in t:
    t = t.replace(old, new, 1)
    print("set_status toggles image/prompt/banner")
else:
    print("WARN: set_status body not matched")

# 4) create the prompt label in ui_ready
old_ui = """    s_detail = lv_label_create(scr);
    lv_obj_add_flag(s_detail, LV_OBJ_FLAG_HIDDEN);"""
new_ui = """    s_prompt = lv_label_create(scr);
    lv_label_set_text(s_prompt, "\\u8bf7\\n\\u770b\\n\\u8fd9\\n\\u91cc");   // 请看这里
    lv_obj_set_style_text_font(s_prompt, &font_big, 0);
    lv_obj_set_style_text_color(s_prompt, lv_color_hex(0xffffff), 0);
    lv_obj_set_style_text_align(s_prompt, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_center(s_prompt);

    s_detail = lv_label_create(scr);
    lv_obj_add_flag(s_detail, LV_OBJ_FLAG_HIDDEN);"""
if old_ui in t:
    t = t.replace(old_ui, new_ui, 1)
    print("prompt label created")
else:
    print("WARN: ui anchor not matched")

# 5) hold the PASS result long enough to read, then the next attempt clears it
old_pass = '''        if (strcmp(status, "authorized") == 0) {
            snprintf(detail, sizeof(detail), "ID %ld", staff_id);
            set_status("PASS", detail, 0x66ff88);'''
new_pass = '''        if (strcmp(status, "authorized") == 0) {
            snprintf(detail, sizeof(detail), "ID %ld", staff_id);
            set_status("PASS", detail, 0x66ff88);
            vTaskDelay(pdMS_TO_TICKS(2500));   // let the person read the name'''
if old_pass in t:
    t = t.replace(old_pass, new_pass, 1)
    print("pass hold added")
else:
    print("WARN: pass branch not matched")

main.write_text(t, encoding="utf-8")

cm = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\CMakeLists.txt")
c = cm.read_text(encoding="utf-8")
if "font_big.c" not in c:
    c = c.replace('"font_cn.c"', '"font_cn.c" "font_big.c"')
    cm.write_text(c, encoding="utf-8")
print("cmake:", "font_big.c" in cm.read_text(encoding="utf-8"))
