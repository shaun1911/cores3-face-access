"""Firmware v0.3 UI: show the captured frame on screen + timing, 1s cycle, exposure lock.

ASCII-only edits.
"""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

# 1) preview buffer + image object
if "s_shot" not in t:
    t = t.replace("static lv_obj_t *s_banner_obj;",
                  "static lv_obj_t *s_banner_obj;\n\n"
                  "// live preview: the camera frame is copied (and byte-swapped) into this\n"
                  "// buffer so the DMA write and the display read never fight over memory\n"
                  "static uint8_t *s_shot;\n"
                  "static lv_image_dsc_t s_shot_dsc;\n"
                  "static lv_obj_t *s_cam_obj;", 1)

# 2) preview_update() after set_status
if "preview_update" not in t:
    t = t.replace("static void ui_ready(void)", '''static void preview_update(void)
{
    if (!s_cam_obj) {
        return;
    }
    if (!bsp_display_lock(0)) {
        return;
    }
    lv_obj_invalidate(s_cam_obj);
    bsp_display_unlock();
}

static void ui_ready(void)''', 1)

# 3) build the preview object in ui_ready, and make the labels readable over it
old_ui = '''    lv_obj_t *title = lv_label_create(scr);
    lv_label_set_text(title, "CoreS3 face access  v0.2");
    lv_obj_set_style_text_color(title, lv_color_hex(0x7fd4ff), 0);
    lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 16);

    s_status = lv_label_create(scr);
    lv_label_set_text(s_status, "camera init...");
    lv_obj_set_style_text_color(s_status, lv_color_hex(0xffffff), 0);
    lv_obj_align(s_status, LV_ALIGN_CENTER, 0, -14);

    s_detail = lv_label_create(scr);
    lv_label_set_text(s_detail, "USB-CDC 921600 / FIMG frames");
    lv_obj_set_style_text_color(s_detail, lv_color_hex(0x8899aa), 0);
    lv_obj_align(s_detail, LV_ALIGN_CENTER, 0, 18);
'''
new_ui = '''    // full-screen live preview (320x240 RGB565)
    s_shot = heap_caps_calloc(1, CAM_W * CAM_H * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (s_shot) {
        memset(&s_shot_dsc, 0, sizeof(s_shot_dsc));
        s_shot_dsc.header.magic = LV_IMAGE_HEADER_MAGIC;
        s_shot_dsc.header.cf = LV_COLOR_FORMAT_RGB565;
        s_shot_dsc.header.w = CAM_W;
        s_shot_dsc.header.h = CAM_H;
        s_shot_dsc.header.stride = CAM_W * 2;
        s_shot_dsc.data = s_shot;
        s_shot_dsc.data_size = CAM_W * CAM_H * 2;

        s_cam_obj = lv_image_create(scr);
        lv_image_set_src(s_cam_obj, &s_shot_dsc);
        lv_obj_align(s_cam_obj, LV_ALIGN_CENTER, 0, 0);
    }

    lv_obj_t *title = lv_label_create(scr);
    lv_label_set_text(title, "CoreS3 face access  v0.3");
    lv_obj_set_style_text_color(title, lv_color_hex(0x7fd4ff), 0);
    lv_obj_set_style_bg_color(title, lv_color_hex(0x000000), 0);
    lv_obj_set_style_bg_opa(title, LV_OPA_50, 0);
    lv_obj_set_style_pad_all(title, 3, 0);
    lv_obj_align(title, LV_ALIGN_TOP_LEFT, 4, 4);

    s_status = lv_label_create(scr);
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
    lv_obj_align(s_detail, LV_ALIGN_BOTTOM_MID, 0, -64);
'''
if old_ui in t:
    t = t.replace(old_ui, new_ui, 1)
else:
    print("WARN: ui_ready body not matched")

# 4) camera_grab: copy the frame to the preview buffer before encoding
old_grab = """    int out_len = 0;"""
new_grab = """    // preview first (cheap, and it is the frame we are about to judge)
    if (s_shot) {
        uint32_t t_copy0 = now_ms();
        const uint16_t *src = (const uint16_t *)s_buf[buf.index];
        uint16_t *dst = (uint16_t *)s_shot;
        const size_t px = (size_t)CAM_W * CAM_H;
        for (size_t i = 0; i < px; i++) {
            uint16_t v = src[i];
            dst[i] = (uint16_t)((v >> 8) | (v << 8));
        }
        uint32_t copy_ms = now_ms() - t_copy0;
        preview_update();
        ESP_LOGI(TAG, "preview copy %lu ms", (unsigned long)copy_ms);
    }

    int out_len = 0;"""
if old_grab in t:
    t = t.replace(old_grab, new_grab, 1)
else:
    print("WARN: grab anchor not matched")

# 5) 1s cycle instead of 2s
t = t.replace("vTaskDelay(pdMS_TO_TICKS(300));\n            continue;",
              "vTaskDelay(pdMS_TO_TICKS(120));\n            continue;", 1)

# 6) friendlier status texts
t = t.replace('set_status("camera ready", "waiting for a face", 0x66dd88);',
              'set_status("waiting", "stand in front", 0x66dd88);', 1)
t = t.replace('set_status("waiting", "no face in view", 0x8899aa);',
              'set_status("waiting", "stand in front", 0x8899aa);', 1)
t = t.replace('set_status(line1, "waiting PC...", 0xffffff);',
              'set_status("recognising", line1, 0xffffff);', 1)

p.write_text(t, encoding="utf-8")
print("shot buffer:", "s_shot" in t)
print("preview update:", "preview_update" in t)
