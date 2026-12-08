"""Right-side vertical Chinese status: 未识别到人脸 / 识别中 / 通过."""
from pathlib import Path

main = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = main.read_text(encoding="utf-8")

# 1) font declaration
if "LV_FONT_DECLARE(font_cn)" not in t:
    t = t.replace('static const char *TAG = "face3";',
                  'static const char *TAG = "face3";\n\n'
                  'LV_FONT_DECLARE(font_cn);   // only the glyphs used by the status column', 1)

# 2) status setter maps the internal states to three Chinese phrases
old_set = '''static void set_status(const char *line1, const char *line2, uint32_t color)
{
    if (!bsp_display_lock(0)) return;
    lv_label_set_text(s_status, line1);
    lv_label_set_text(s_detail, line2);
    lv_obj_set_style_text_color(s_status, lv_color_hex(color), 0);
    bsp_display_unlock();
}'''
new_set = '''static void set_status(const char *line1, const char *line2, uint32_t color)
{
    (void)line2;
    // Three states only, stacked vertically for the right-hand column.
    const char *cn = "\\u672a\\n\\u8bc6\\n\\u522b\\n\\u5230\\n\\u4eba\\n\\u8138";  // 未识别到人脸
    uint32_t col = 0xb8c4d0;
    if (strcmp(line1, "PASS") == 0) {
        cn = "\\u901a\\n\\u8fc7";                                               // 通过
        col = 0x66ff88;
    } else if (strcmp(line1, "recognising") == 0) {
        cn = "\\u8bc6\\n\\u522b\\n\\u4e2d";                                     // 识别中
        col = 0xffffff;
    }
    if (!bsp_display_lock(0)) return;
    lv_label_set_text(s_status, cn);
    lv_obj_set_style_text_color(s_status, lv_color_hex(col), 0);
    bsp_display_unlock();
}'''
if old_set in t:
    t = t.replace(old_set, new_set, 1)
    print("set_status -> Chinese")
else:
    print("WARN: set_status not matched")

# 3) UI: drop the English status/detail, add the right-hand vertical column
old_ui = '''    s_status = lv_label_create(scr);
    lv_label_set_text(s_status, "camera init...");
    lv_obj_set_style_text_color(s_status, lv_color_hex(0xffffff), 0);
    lv_obj_set_style_bg_color(s_status, lv_color_hex(0x000000), 0);
    lv_obj_set_style_bg_opa(s_status, LV_OPA_60, 0);
    lv_obj_set_style_pad_all(s_status, 4, 0);
    lv_obj_align(s_status, LV_ALIGN_TOP_MID, 0, 34);

    s_detail = lv_label_create(scr);
    lv_label_set_text(s_detail, "USB-CDC 921600");
    lv_obj_set_style_text_color(s_detail, lv_color_hex(0xffe08a), 0);
    lv_obj_set_style_bg_color(s_detail, lv_color_hex(0x000000), 0);
    lv_obj_set_style_bg_opa(s_detail, LV_OPA_60, 0);
    lv_obj_set_style_pad_all(s_detail, 3, 0);
    lv_obj_align(s_detail, LV_ALIGN_BOTTOM_MID, 0, -64);'''
new_ui = '''    // right-hand status column: large vertical Chinese characters
    lv_obj_t *col = lv_obj_create(scr);
    lv_obj_set_size(col, 52, 210);
    lv_obj_align(col, LV_ALIGN_RIGHT_MID, -4, 0);
    lv_obj_set_style_bg_color(col, lv_color_hex(0x000000), 0);
    lv_obj_set_style_bg_opa(col, LV_OPA_50, 0);
    lv_obj_set_style_border_width(col, 0, 0);
    lv_obj_set_style_radius(col, 6, 0);
    lv_obj_set_style_pad_all(col, 2, 0);
    lv_obj_clear_flag(col, LV_OBJ_FLAG_SCROLLABLE);

    s_status = lv_label_create(col);
    lv_label_set_text(s_status, "\\u672a\\n\\u8bc6\\n\\u522b\\n\\u5230\\n\\u4eba\\n\\u8138");
    lv_obj_set_style_text_font(s_status, &font_cn, 0);
    lv_obj_set_style_text_color(s_status, lv_color_hex(0xb8c4d0), 0);
    lv_obj_set_style_text_align(s_status, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_line_space(s_status, 0, 0);
    lv_obj_center(s_status);

    s_detail = lv_label_create(scr);
    lv_obj_add_flag(s_detail, LV_OBJ_FLAG_HIDDEN);'''
if old_ui in t:
    t = t.replace(old_ui, new_ui, 1)
    print("status column built")
else:
    print("WARN: ui block not matched")

main.write_text(t, encoding="utf-8")

# 4) compile the font
cm = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\CMakeLists.txt")
c = cm.read_text(encoding="utf-8")
if "font_cn.c" not in c:
    c = c.replace('SRCS "main.c" "face_detect.cpp"', 'SRCS "main.c" "face_detect.cpp" "font_cn.c"')
    cm.write_text(c, encoding="utf-8")
print("cmake has font:", "font_cn.c" in cm.read_text(encoding="utf-8"))
