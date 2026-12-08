"""v1.0: yellow prompt, full-screen green OK after a pass, and a configurable
'pause recognition after pass' policy (default 30 min) pushed by the PC."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

t = t.replace('static const char *FW = "0.8";', 'static const char *FW = "1.0";', 1)
t = t.replace('"CoreS3 face access  v0.8"', '"CoreS3 face access  v1.0"', 1)
t = t.replace("LV_FONT_DECLARE(font_big);", "LV_FONT_DECLARE(font_big);\nLV_FONT_DECLARE(font_ok);", 1)

# globals
if "s_ok_obj" not in t:
    t = t.replace("static bool s_preview_on;",
                  "static bool s_preview_on;\n"
                  "static lv_obj_t *s_ok_obj;      // full-screen green OK\n"
                  "static uint32_t s_pause_min = 30;   // minutes to pause after a pass\n"
                  "static volatile bool s_resume_req;", 1)

# prompt colour -> yellow
t = t.replace('lv_obj_set_style_text_color(s_prompt, lv_color_hex(0xffffff), 0);',
              'lv_obj_set_style_text_color(s_prompt, lv_color_hex(0xffd200), 0);', 1)

# create the OK overlay in ui_ready (after the prompt label is created)
old_ui = """    s_detail = lv_label_create(scr);
    lv_obj_add_flag(s_detail, LV_OBJ_FLAG_HIDDEN);"""
new_ui = """    // full-screen green 'OK' shown when the door is unlocked
    s_ok_obj = lv_obj_create(scr);
    lv_obj_set_size(s_ok_obj, BSP_LCD_H_RES, BSP_LCD_V_RES);
    lv_obj_center(s_ok_obj);
    lv_obj_set_style_bg_color(s_ok_obj, lv_color_hex(0x00c853), 0);
    lv_obj_set_style_bg_opa(s_ok_obj, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(s_ok_obj, 0, 0);
    lv_obj_set_style_radius(s_ok_obj, 0, 0);
    lv_obj_set_style_pad_all(s_ok_obj, 0, 0);
    lv_obj_clear_flag(s_ok_obj, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *ok = lv_label_create(s_ok_obj);
    lv_label_set_text(ok, "OK");
    lv_obj_set_style_text_font(ok, &font_ok, 0);
    lv_obj_set_style_text_color(ok, lv_color_hex(0xffffff), 0);
    lv_obj_center(ok);
    lv_obj_add_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);

    s_detail = lv_label_create(scr);
    lv_obj_add_flag(s_detail, LV_OBJ_FLAG_HIDDEN);"""
if old_ui in t:
    t = t.replace(old_ui, new_ui, 1)
    print("OK overlay created")

# set_status: PASS shows the overlay, everything else hides it
anchor = """    if (s_prompt) {
        if (prompt_only) lv_obj_remove_flag(s_prompt, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_prompt, LV_OBJ_FLAG_HIDDEN);
    }"""
add = anchor + """
    if (s_ok_obj) {
        if (strcmp(line1, "PASS") == 0) lv_obj_remove_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);
    }"""
if anchor in t and "s_ok_obj) {" not in t:
    t = t.replace(anchor, add, 1)
    print("set_status toggles OK overlay")

# policy command + resume command
old_cmd = """    } else if (strstr(line, "\\"cmd\\":\\"gate\\"")) {"""
new_cmd = """    } else if (strstr(line, "\\"cmd\\":\\"policy\\"")) {
        long m = 30;
        if (json_number(line, "pause_min", &m)) {
            if (m < 0) m = 0;
            if (m > 1440) m = 1440;
            s_pause_min = (uint32_t)m;
        }
        char ack[64];
        snprintf(ack, sizeof(ack), "{\\"ev\\":\\"policy\\",\\"pause_min\\":%lu}", (unsigned long)s_pause_min);
        send_line(ack);
        ESP_LOGI(TAG, "policy: pause %lu min after pass", (unsigned long)s_pause_min);
    } else if (strstr(line, "\\"cmd\\":\\"resume\\"")) {
        s_resume_req = true;
    } else if (strstr(line, "\\"cmd\\":\\"gate\\"")) {"""
if old_cmd in t and "cmd\\\":\\\"policy" not in t:
    t = t.replace(old_cmd, new_cmd, 1)
    print("policy/resume commands added")

# the pass branch: hold the OK screen for the configured pause, then resume
old_pass = """            set_status("PASS", detail, 0x66ff88);
            vTaskDelay(pdMS_TO_TICKS(2500));   // let the person read the name"""
new_pass = """            set_status("PASS", detail, 0x66ff88);
            // Stop scanning for the configured pause: the door is already open and
            // the camera is the thing that disturbs the display.
            uint32_t pause_ms = s_pause_min * 60000UL;
            if (pause_ms < 3000) pause_ms = 3000;      // always show OK for 3 s
            s_resume_req = false;
            for (uint32_t waited = 0; waited < pause_ms && !s_resume_req;
                 waited += 500) {
                vTaskDelay(pdMS_TO_TICKS(500));
            }
            s_resume_req = false;
            set_status("waiting", "pause over", 0x66dd88);   // back to 请看这里"""
if old_pass in t:
    t = t.replace(old_pass, new_pass, 1)
    print("pass pause implemented")

p.write_text(t, encoding="utf-8")

cm = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\CMakeLists.txt")
c = cm.read_text(encoding="utf-8")
if "font_ok.c" not in c:
    c = c.replace('"font_big.c"', '"font_big.c" "font_ok.c"')
    cm.write_text(c, encoding="utf-8")
print("cmake:", "font_ok.c" in cm.read_text(encoding="utf-8"))
