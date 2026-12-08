"""Add the red NG screen (skill denied / not qualified) next to the green OK."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

t = t.replace('static const char *FW = "1.0";', 'static const char *FW = "1.1";', 1)
t = t.replace('"CoreS3 face access  v1.0"', '"CoreS3 face access  v1.1"', 1)

if "s_ng_obj" not in t:
    t = t.replace("static lv_obj_t *s_ok_obj;      // full-screen green OK",
                  "static lv_obj_t *s_ok_obj;      // full-screen green OK\n"
                  "static lv_obj_t *s_ng_obj;      // full-screen red NG (skill not allowed)", 1)

# build the NG overlay right after the OK overlay
anchor = """    lv_obj_t *ok = lv_label_create(s_ok_obj);
    lv_label_set_text(ok, "OK");
    lv_obj_set_style_text_font(ok, &font_ok, 0);
    lv_obj_set_style_text_color(ok, lv_color_hex(0xffffff), 0);
    lv_obj_center(ok);
    lv_obj_add_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);"""
add = anchor + """

    s_ng_obj = lv_obj_create(scr);
    lv_obj_set_size(s_ng_obj, BSP_LCD_H_RES, BSP_LCD_V_RES);
    lv_obj_center(s_ng_obj);
    lv_obj_set_style_bg_color(s_ng_obj, lv_color_hex(0xc62828), 0);
    lv_obj_set_style_bg_opa(s_ng_obj, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(s_ng_obj, 0, 0);
    lv_obj_set_style_radius(s_ng_obj, 0, 0);
    lv_obj_set_style_pad_all(s_ng_obj, 0, 0);
    lv_obj_clear_flag(s_ng_obj, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *ng = lv_label_create(s_ng_obj);
    lv_label_set_text(ng, "NG");
    lv_obj_set_style_text_font(ng, &font_ok, 0);
    lv_obj_set_style_text_color(ng, lv_color_hex(0xffffff), 0);
    lv_obj_center(ng);
    lv_obj_add_flag(s_ng_obj, LV_OBJ_FLAG_HIDDEN);"""
if anchor in t:
    t = t.replace(anchor, add, 1)
    print("NG overlay created")

old_toggle = """    if (s_ok_obj) {
        if (strcmp(line1, "PASS") == 0) lv_obj_remove_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);
    }"""
new_toggle = """    if (s_ok_obj) {
        if (strcmp(line1, "PASS") == 0) lv_obj_remove_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);
    }
    if (s_ng_obj) {
        if (strcmp(line1, "DENIED") == 0) lv_obj_remove_flag(s_ng_obj, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_ng_obj, LV_OBJ_FLAG_HIDDEN);
    }"""
if old_toggle in t:
    t = t.replace(old_toggle, new_toggle, 1)
    print("NG toggled on DENIED")

# denied also pauses for a few seconds so the person can read it
old_denied = """        } else if (strcmp(status, "denied") == 0) {
            snprintf(detail, sizeof(detail), "ID %ld", staff_id);
            set_status("DENIED", detail, 0xff5555);"""
new_denied = """        } else if (strcmp(status, "denied") == 0) {
            snprintf(detail, sizeof(detail), "ID %ld", staff_id);
            set_status("DENIED", detail, 0xff5555);
            vTaskDelay(pdMS_TO_TICKS(4000));   // keep the red NG readable"""
if old_denied in t:
    t = t.replace(old_denied, new_denied, 1)
    print("NG hold added")

p.write_text(t, encoding="utf-8")
print("FW 1.1:", 'FW = "1.1"' in t)
