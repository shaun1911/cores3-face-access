// CoreS3 access-control terminal (device side).
//
//   capture (GC0308 RGB565) -> JPEG -> "FIMG" frame -> USB-CDC -> PC
//   PC verdict  -> display (green OK / red NG / vertical status) + buzzer
//
// Protocol (see docs/PROTOCOL.md):
//   device -> PC : "FIMG" | u32 len | u16 seq | jpeg | u32 crc32   (little endian)
//   PC -> device : {"ev":"result","seq":7,"status":"authorized","staff_id":10001,...}\n
//                  {"cmd":"policy"|"resume"|"gate"|"log"|"capture"|"ping"|"reboot",...}\n
//   device -> PC : {"ev":"ready"|"battery"|"batt"|"camera"|"wake"|...}\n
//
// Standby: the admin tool pings every 3 s. If nothing is received for
// LINK_TIMEOUT_MS the camera is stopped, the panel is dimmed and the device
// shows STANDBY until the next inbound byte wakes it up again.

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/param.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/usb_serial_jtag.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_heap_caps.h"
#include "bsp/esp-bsp.h"
#include "battery.h"
#include "bsp/m5stack_core_s3.h"
#include "esp_video_device.h"
#include "esp_video_init.h"
#include "linux/videodev2.h"
#include "esp_jpeg_enc.h"
#include "lvgl.h"

static const char *FW = "2.0";
static const char *TAG = "face3";

LV_FONT_DECLARE(font_cn);
LV_FONT_DECLARE(font_big);
LV_FONT_DECLARE(font_ok);   // "OK" / "NG" glyphs for the full-screen verdict

#define CAM_W 320
#define CAM_H 240
#define BUF_COUNT 2
#define LOOP_PAUSE_MS 0     // camera is the bottleneck; do not add latency
#define CAPTURE_INTERVAL_MS 2000
#define RESULT_TIMEOUT_MS 4000
#define LINK_TIMEOUT_MS 8000      // no inbound traffic -> PC is gone -> standby
#define IDLE_YIELD_MS 1           // vTaskDelay(0) does not yield on FreeRTOS

static int s_vfd = -1;
static uint8_t *s_buf[BUF_COUNT];
static uint32_t s_buf_len[BUF_COUNT];
static jpeg_enc_handle_t s_enc;
static uint8_t *s_jpg;
static uint32_t s_jpg_cap;
static uint32_t s_pixfmt;

static lv_obj_t *s_status;
static uint16_t s_seq;
static uint32_t s_last_capture;

// Name banner: the PC renders the Chinese name into RGB565 and pushes it as an
// FNAM frame, so the device needs no CJK font at all.
#define BANNER_W 300
#define BANNER_H 56
#define BANNER_BYTES (BANNER_W * BANNER_H * 2)
// ESP-DL face detection (implemented in face_detect.cpp)
extern bool fd_init(int width, int height);
extern int fd_detect(const uint8_t *rgb565_be, int w, int h,
                     float *out_score, int *out_w, int *out_h, int *out_cx, int *out_cy);
static bool s_fd_ok;
static int s_faces;        // faces seen in the latest frame
static int s_face_w;       // widest face in the latest frame
static bool s_fd_gate;     // true = only transmit when the on-device detector sees a face

static uint8_t *s_banner;
static lv_image_dsc_t s_banner_dsc;
static lv_obj_t *s_banner_obj;

// live preview: the camera frame is copied (and byte-swapped) into this
// buffer so the DMA write and the display read never fight over memory
static uint8_t *s_shot;
static lv_image_dsc_t s_shot_dsc;
static lv_obj_t *s_cam_obj;
static lv_obj_t *s_prompt;
static bool s_preview_on;
static lv_obj_t *s_ok_obj;      // full-screen green OK
static lv_obj_t *s_ng_obj;      // full-screen red NG (skill not allowed)
static uint32_t s_pause_min = 30;   // minutes to pause after a pass
static volatile bool s_resume_req;
static const char *s_last_cn;      // dedupe memory for set_status()
static uint32_t s_last_col;
static bool s_ui_dirty;            // force the next set_status() to redraw
static uint32_t s_ui_updates;      // real LVGL state changes
static uint32_t s_preview_draws;   // full-frame picture refreshes
static lv_obj_t *s_standby_obj;    // "STANDBY" screen shown when the PC is away
static bool s_standby;
static SemaphoreHandle_t s_tx_lock;      // serialises every write to the PC (C1)
static volatile uint32_t s_last_rx_ms;   // last inbound byte from the PC
static volatile bool s_resume_req;

typedef struct {
    SemaphoreHandle_t sem;
    uint16_t seq;
    char status[32];
    long staff_id;
} result_slot_t;

static result_slot_t s_result;

static uint32_t now_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

// ------------------------------------------------------------------ helpers
static uint32_t crc32_buf(const uint8_t *data, size_t len)
{
    static uint32_t table[256];
    static bool init;
    if (!init) {
        for (uint32_t i = 0; i < 256; i++) {
            uint32_t c = i;
            for (int k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
            table[i] = c;
        }
        init = true;
    }
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; i++) crc = table[(crc ^ data[i]) & 0xFF] ^ (crc >> 8);
    return crc ^ 0xFFFFFFFFu;
}

// Every byte the device sends goes through s_tx_lock: header/payload/tail of a
// frame must never be interleaved with a JSON reply from the reader task.
static void tx_begin(void)
{
    if (s_tx_lock) xSemaphoreTake(s_tx_lock, portMAX_DELAY);
}

static void tx_end(void)
{
    if (s_tx_lock) xSemaphoreGive(s_tx_lock);
}

static void send_line(const char *text)
{
    tx_begin();
    usb_serial_jtag_write_bytes((const uint8_t *)text, strlen(text), pdMS_TO_TICKS(200));
    usb_serial_jtag_write_bytes((const uint8_t *)"\n", 1, pdMS_TO_TICKS(200));
    tx_end();
}

static void set_status(const char *line1, const char *line2, uint32_t color)
{
    (void)line2;
    if (!s_status) {
        return;   // UI never came up (display lock failed at boot): stay silent
    }
    // Three states only, stacked vertically for the right-hand column.
    const char *cn = "\u672a\n\u8bc6\n\u522b\n\u5230\n\u4eba\n\u8138";  // 未识别到人脸
    uint32_t col = 0xb8c4d0;
    if (strcmp(line1, "PASS") == 0) {
        cn = "\u901a\n\u8fc7";                                               // 通过
        col = 0x66ff88;
    } else if (strcmp(line1, "recognising") == 0) {
        cn = "\u8bc6\n\u522b\n\u4e2d";                                     // 识别中
        col = 0xffffff;
    }
    // Prompt-only states: nobody in view (or the PC saw no face / did not answer).
    bool prompt_only = strcmp(line1, "PASS") != 0 &&
                       strcmp(line1, "recognising") != 0 &&
                       strcmp(line1, "DENIED") != 0 &&
                       strcmp(line1, "unknown") != 0;
    s_preview_on = !prompt_only;

    // Redrawing the same text every cycle is what made the screen flicker.
    if (!s_ui_dirty && cn == s_last_cn && col == s_last_col) {
        return;
    }
    s_last_cn = cn;
    s_last_col = col;
    s_ui_dirty = false;
    s_ui_updates++;   // this call will touch LVGL

    if (!bsp_display_lock(0)) {
        static uint32_t lock_fail;
        if ((lock_fail++ % 20) == 0) ESP_LOGW(TAG, "set_status: lock failed (%lu)", (unsigned long)lock_fail);
        return;
    }
    lv_label_set_text(s_status, cn);
    lv_obj_set_style_text_color(s_status, lv_color_hex(col), 0);

    // Nobody in view: show the guidance prompt instead of a pointless dark picture.
    if (s_cam_obj) {
        if (prompt_only) lv_obj_add_flag(s_cam_obj, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_remove_flag(s_cam_obj, LV_OBJ_FLAG_HIDDEN);
    }
    if (s_prompt) {
        if (prompt_only) lv_obj_remove_flag(s_prompt, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_prompt, LV_OBJ_FLAG_HIDDEN);
    }
    if (s_ok_obj) {
        if (strcmp(line1, "PASS") == 0) lv_obj_remove_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);
    }
    if (s_ng_obj) {
        if (strcmp(line1, "DENIED") == 0) lv_obj_remove_flag(s_ng_obj, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_add_flag(s_ng_obj, LV_OBJ_FLAG_HIDDEN);
    }
    // A previous person's name must not linger once a new attempt starts.
    if (s_banner_obj && (prompt_only || strcmp(line1, "recognising") == 0)) {
        lv_obj_add_flag(s_banner_obj, LV_OBJ_FLAG_HIDDEN);
    }
    bsp_display_unlock();
}

static void preview_update(void)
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

static void ui_ready(void)
{
    if (!bsp_display_lock(0)) {
        ESP_LOGE(TAG, "ui_ready: display lock FAILED");
        return;
    }
    ESP_LOGI(TAG, "ui_ready: lock ok");
    lv_obj_t *scr = lv_screen_active();
    lv_obj_set_style_bg_color(scr, lv_color_hex(0x101820), 0);

    // full-screen live preview (320x240 RGB565)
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
    { lv_mem_monitor_t m; lv_mem_monitor(&m); ESP_LOGI(TAG, "ui-stage-%s ok=%d lvfree=%u frag=%u used=%u%%", "image", 1, (unsigned)m.free_size, (unsigned)m.frag_pct, (unsigned)m.used_pct); }
        lv_image_set_src(s_cam_obj, &s_shot_dsc);
        lv_obj_align(s_cam_obj, LV_ALIGN_CENTER, 0, 0);
    }

    lv_obj_t *title = lv_label_create(scr);
    lv_label_set_text_fmt(title, "CoreS3 face access  v%s", FW);
    lv_obj_set_style_text_color(title, lv_color_hex(0x7fd4ff), 0);
    lv_obj_set_style_bg_color(title, lv_color_hex(0x000000), 0);
    lv_obj_set_style_bg_opa(title, LV_OPA_50, 0);
    lv_obj_set_style_pad_all(title, 3, 0);
    lv_obj_align(title, LV_ALIGN_TOP_LEFT, 4, 4);

    // right-hand status column: large vertical Chinese characters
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
    { lv_mem_monitor_t m; lv_mem_monitor(&m); ESP_LOGI(TAG, "ui-stage-%s ok=%d lvfree=%u frag=%u used=%u%%", "status_label", 1, (unsigned)m.free_size, (unsigned)m.frag_pct, (unsigned)m.used_pct); }
    lv_label_set_text(s_status, "\u672a\n\u8bc6\n\u522b\n\u5230\n\u4eba\n\u8138");
    lv_obj_set_style_text_font(s_status, &font_cn, 0);
    lv_obj_set_style_text_color(s_status, lv_color_hex(0xb8c4d0), 0);
    lv_obj_set_style_text_align(s_status, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_line_space(s_status, 0, 0);
    lv_obj_center(s_status);

    s_prompt = lv_label_create(scr);
    { lv_mem_monitor_t m; lv_mem_monitor(&m); ESP_LOGI(TAG, "ui-stage-%s ok=%d lvfree=%u frag=%u used=%u%%", "prompt", 1, (unsigned)m.free_size, (unsigned)m.frag_pct, (unsigned)m.used_pct); }
    lv_label_set_text(s_prompt, "\u8bf7\u770b\n\u8fd9\u91cc");   // 请看 / 这里 (2x2, fills the screen)
    lv_obj_set_style_text_font(s_prompt, &font_big, 0);
    lv_obj_set_style_text_color(s_prompt, lv_color_hex(0xffd200), 0);
    lv_obj_set_style_text_align(s_prompt, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_center(s_prompt);

    // full-screen green 'OK' shown when the door is unlocked
    s_ok_obj = lv_obj_create(scr);
    { lv_mem_monitor_t m; lv_mem_monitor(&m); ESP_LOGI(TAG, "ui-stage-%s ok=%d lvfree=%u frag=%u used=%u%%", "ok", 1, (unsigned)m.free_size, (unsigned)m.frag_pct, (unsigned)m.used_pct); }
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

    s_ng_obj = lv_obj_create(scr);
    { lv_mem_monitor_t m; lv_mem_monitor(&m); ESP_LOGI(TAG, "ui-stage-%s ok=%d lvfree=%u frag=%u used=%u%%", "ng", 1, (unsigned)m.free_size, (unsigned)m.frag_pct, (unsigned)m.used_pct); }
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
    lv_obj_add_flag(s_ng_obj, LV_OBJ_FLAG_HIDDEN);

    ESP_LOGI(TAG, "ui_ready END: prompt=%d cam=%d ok=%d ng=%d status=%d",
             (int)(s_prompt != NULL), (int)(s_cam_obj != NULL),
             (int)(s_ok_obj != NULL), (int)(s_ng_obj != NULL), (int)(s_status != NULL));

    // standby screen: the admin tool is not connected, so the camera is off
    s_standby_obj = lv_obj_create(scr);
    lv_obj_set_size(s_standby_obj, BSP_LCD_H_RES, BSP_LCD_V_RES);
    lv_obj_center(s_standby_obj);
    lv_obj_set_style_bg_color(s_standby_obj, lv_color_hex(0x05070a), 0);
    lv_obj_set_style_bg_opa(s_standby_obj, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(s_standby_obj, 0, 0);
    lv_obj_set_style_radius(s_standby_obj, 0, 0);
    lv_obj_clear_flag(s_standby_obj, LV_OBJ_FLAG_SCROLLABLE);
    {
        lv_obj_t *lbl = lv_label_create(s_standby_obj);
        lv_label_set_text(lbl, "STANDBY\nPC offline");
        lv_obj_set_style_text_align(lbl, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_color(lbl, lv_color_hex(0x5b6675), 0);
        lv_obj_center(lbl);
    }
    lv_obj_add_flag(s_standby_obj, LV_OBJ_FLAG_HIDDEN);

    // name banner area (filled by the PC, empty until a match)
    s_banner = heap_caps_calloc(1, BANNER_BYTES, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (s_banner) {
        s_banner_dsc.header.magic = LV_IMAGE_HEADER_MAGIC;
        s_banner_dsc.header.cf = LV_COLOR_FORMAT_RGB565;
        s_banner_dsc.header.w = BANNER_W;
        s_banner_dsc.header.h = BANNER_H;
        s_banner_dsc.header.stride = BANNER_W * 2;
        s_banner_dsc.data = s_banner;
        s_banner_dsc.data_size = BANNER_BYTES;

        s_banner_obj = lv_image_create(scr);
        lv_image_set_src(s_banner_obj, &s_banner_dsc);
        lv_obj_align(s_banner_obj, LV_ALIGN_BOTTOM_MID, 0, -8);
        lv_obj_add_flag(s_banner_obj, LV_OBJ_FLAG_HIDDEN);
    }

    bsp_display_unlock();
}

// ------------------------------------------------------------------ standby
// The PC is considered gone when nothing arrives for LINK_TIMEOUT_MS. Standby
// stops capturing (saves power, stops the panel from flickering) and dims the
// backlight; the USB reader task stays alive so the next byte wakes us.
static void standby_enter(void)
{
    s_standby = true;
    s_ui_dirty = true;
    s_preview_on = false;

    if (bsp_display_lock(0)) {
        if (s_cam_obj) lv_obj_add_flag(s_cam_obj, LV_OBJ_FLAG_HIDDEN);
        if (s_prompt) lv_obj_add_flag(s_prompt, LV_OBJ_FLAG_HIDDEN);
        if (s_ok_obj) lv_obj_add_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN);
        if (s_ng_obj) lv_obj_add_flag(s_ng_obj, LV_OBJ_FLAG_HIDDEN);
        if (s_banner_obj) lv_obj_add_flag(s_banner_obj, LV_OBJ_FLAG_HIDDEN);
        if (s_standby_obj) lv_obj_remove_flag(s_standby_obj, LV_OBJ_FLAG_HIDDEN);
        bsp_display_unlock();
    }
    bsp_display_brightness_set(15);
    ESP_LOGW(TAG, "standby: no PC traffic for %d ms, capture paused", LINK_TIMEOUT_MS);
}

static void standby_exit(void)
{
    s_standby = false;
    s_ui_dirty = true;
    if (bsp_display_lock(0)) {
        if (s_standby_obj) lv_obj_add_flag(s_standby_obj, LV_OBJ_FLAG_HIDDEN);
        bsp_display_unlock();
    }
    bsp_display_brightness_set(100);
    // force the next set_status() to redraw even if the text is unchanged
    set_status("waiting", "link restored", 0x66dd88);
    ESP_LOGW(TAG, "standby: PC is back, capture resumed");
    send_line("{\"ev\":\"wake\"}");
}

// ------------------------------------------------------------------ camera
static esp_err_t camera_open(void)
{
    esp_err_t err = bsp_camera_start(NULL);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "bsp_camera_start: %s", esp_err_to_name(err));
        return err;
    }

    s_vfd = open(ESP_VIDEO_DVP_DEVICE_NAME, O_RDWR);
    if (s_vfd < 0) {
        ESP_LOGE(TAG, "open %s failed", ESP_VIDEO_DVP_DEVICE_NAME);
        return ESP_FAIL;
    }

    struct v4l2_format fmt = {0};
    fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    fmt.fmt.pix.width = CAM_W;
    fmt.fmt.pix.height = CAM_H;
    fmt.fmt.pix.pixelformat = V4L2_PIX_FMT_RGB565;
    if (ioctl(s_vfd, VIDIOC_S_FMT, &fmt) != 0) {
        ESP_LOGE(TAG, "VIDIOC_S_FMT failed");
        return ESP_FAIL;
    }
    s_pixfmt = fmt.fmt.pix.pixelformat;
    ESP_LOGI(TAG, "format: %ux%u fourcc=0x%08x sizeimage=%u",
             fmt.fmt.pix.width, fmt.fmt.pix.height, s_pixfmt, fmt.fmt.pix.sizeimage);

    struct v4l2_requestbuffers req = {0};
    req.count = BUF_COUNT;
    req.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    req.memory = V4L2_MEMORY_MMAP;
    if (ioctl(s_vfd, VIDIOC_REQBUFS, &req) != 0 || req.count < 1) {
        ESP_LOGE(TAG, "VIDIOC_REQBUFS failed");
        return ESP_FAIL;
    }

    for (int i = 0; i < req.count; i++) {
        struct v4l2_buffer buf = {0};
        buf.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
        buf.memory = V4L2_MEMORY_MMAP;
        buf.index = i;
        if (ioctl(s_vfd, VIDIOC_QUERYBUF, &buf) != 0) return ESP_FAIL;
        s_buf[i] = mmap(NULL, buf.length, PROT_READ | PROT_WRITE, MAP_SHARED, s_vfd, buf.m.offset);
        s_buf_len[i] = buf.length;
        if (s_buf[i] == MAP_FAILED) return ESP_FAIL;
        if (ioctl(s_vfd, VIDIOC_QBUF, &buf) != 0) return ESP_FAIL;
    }

    int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    if (ioctl(s_vfd, VIDIOC_STREAMON, &type) != 0) {
        ESP_LOGE(TAG, "VIDIOC_STREAMON failed");
        return ESP_FAIL;
    }

    jpeg_enc_config_t enc = {0};
    enc.width = fmt.fmt.pix.width;
    enc.height = fmt.fmt.pix.height;
    enc.quality = 80;
    enc.src_type = (s_pixfmt == V4L2_PIX_FMT_RGB565) ? JPEG_PIXEL_FORMAT_RGB565_BE
                                                     : JPEG_PIXEL_FORMAT_YCbYCr;
    enc.subsampling = JPEG_SUBSAMPLE_422;
    if (jpeg_enc_open(&enc, &s_enc) != ESP_OK) {
        ESP_LOGE(TAG, "jpeg_enc_open failed");
        return ESP_FAIL;
    }

    s_jpg_cap = fmt.fmt.pix.width * fmt.fmt.pix.height * 2 * 3 / 4;
    s_jpg = heap_caps_malloc(s_jpg_cap, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!s_jpg) {
        ESP_LOGE(TAG, "no jpeg buffer");
        return ESP_FAIL;
    }
    return ESP_OK;
}

// 鍙栦竴甯у苟缂栫爜鎴?JPEG锛涜繑鍥為暱搴︼紝澶辫触杩斿洖 0
static uint32_t camera_grab(uint8_t **out)
{
    struct v4l2_buffer buf = {0};
    buf.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    buf.memory = V4L2_MEMORY_MMAP;
    if (ioctl(s_vfd, VIDIOC_DQBUF, &buf) != 0) {
        ESP_LOGW(TAG, "VIDIOC_DQBUF failed");
        return 0;
    }

    if (buf.index >= BUF_COUNT || !s_buf[buf.index]) {
        ESP_LOGW(TAG, "DQBUF index %u out of range", (unsigned)buf.index);
        ioctl(s_vfd, VIDIOC_QBUF, &buf);
        return 0;
    }
    uint32_t src_size = buf.bytesused ? buf.bytesused : s_buf_len[buf.index];

    // Gate 1: only pay for JPEG encoding + USB transfer when a face is present.
    if (s_fd_ok && s_fd_gate) {   // ~150 ms of inference, paid only when gating
        (void)0;
        float score = 0;
        int fw = 0, fh = 0, cx = 0, cy = 0;
        s_faces = fd_detect(s_buf[buf.index], CAM_W, CAM_H, &score, &fw, &fh, &cx, &cy);
        s_face_w = fw;
        if (s_faces <= 0) {
            ioctl(s_vfd, VIDIOC_QBUF, &buf);
            return 0;               // nothing in front: do not transmit
        }
        ESP_LOGD(TAG, "face %d score=%.2f w=%d", s_faces, score, fw);
    }

    // Live preview: a full-screen 153 KB invalidate per frame is what makes the
    // panel flicker, so it only runs while somebody is actually in view.
    static uint8_t preview_skip;
    if (s_shot && s_preview_on && (preview_skip++ & 1) == 0) {
        uint32_t t_copy0 = now_ms();
        // Two pixels per iteration. NOTE: swap the two halves of each 16-bit pixel
        // (byte order inside the pixel), NOT the 32-bit word - a plain bswap32
        // would also exchange the two neighbouring pixels.
        const uint32_t *src = (const uint32_t *)s_buf[buf.index];
        uint32_t *dst = (uint32_t *)s_shot;
        const size_t pairs = ((size_t)CAM_W * CAM_H) / 2;
        for (size_t i = 0; i < pairs; i++) {
            uint32_t v = src[i];
            dst[i] = ((v & 0x00FF00FFu) << 8) | ((v & 0xFF00FF00u) >> 8);
        }
        uint32_t copy_ms = now_ms() - t_copy0;
        preview_update();
        s_preview_draws++;
        ESP_LOGI(TAG, "preview copy %lu ms", (unsigned long)copy_ms);
    }

    int out_len = 0;
    int ret = jpeg_enc_process(s_enc, s_buf[buf.index], src_size, s_jpg, s_jpg_cap, &out_len);
    ioctl(s_vfd, VIDIOC_QBUF, &buf);
    if (ret != 0 || out_len <= 0) {
        ESP_LOGW(TAG, "jpeg_enc_process failed ret=%d", ret);
        return 0;
    }
    *out = s_jpg;
    return (uint32_t)out_len;
}

// usb_serial_jtag_write_bytes() cannot take more than the TX ring buffer in one
// call; a short write used to truncate the payload and break the CRC at the PC.
static bool write_all(const uint8_t *data, size_t len)
{
    size_t off = 0;
    while (off < len) {
        size_t chunk = len - off;
        if (chunk > 512) {
            chunk = 512;
        }
        int wrote = usb_serial_jtag_write_bytes(data + off, chunk, pdMS_TO_TICKS(200));
        if (wrote <= 0) {
            ESP_LOGW(TAG, "usb write stalled at %u/%u", (unsigned)off, (unsigned)len);
            return false;
        }
        off += (size_t)wrote;
    }
    return true;
}

static void send_frame(uint16_t seq, const uint8_t *jpg, uint32_t len)
{
    uint8_t hdr[10] = {'F', 'I', 'M', 'G',
                       len & 0xFF, (len >> 8) & 0xFF, (len >> 16) & 0xFF, (len >> 24) & 0xFF,
                       seq & 0xFF, (seq >> 8) & 0xFF};
    uint32_t crc = crc32_buf(jpg, len);
    uint8_t tail[4] = {crc & 0xFF, (crc >> 8) & 0xFF, (crc >> 16) & 0xFF, (crc >> 24) & 0xFF};
    tx_begin();
    bool ok = write_all(hdr, sizeof(hdr)) && write_all(jpg, len) && write_all(tail, sizeof(tail));
    tx_end();
    if (!ok) {
        ESP_LOGW(TAG, "frame %u: usb write incomplete", seq);
    }
}

// ------------------------------------------------------------------ protocol
static bool json_number(const char *line, const char *key, long *out)
{
    char pat[48];
    snprintf(pat, sizeof(pat), "\"%s\":", key);
    const char *p = strstr(line, pat);
    if (!p) return false;
    p += strlen(pat);
    while (*p == ' ') p++;
    if (*p == 'n') return false;  // null
    *out = strtol(p, NULL, 10);
    return true;
}

static void json_string(const char *line, const char *key, char *out, size_t cap)
{
    if (!out || cap == 0) {
        return;
    }
    char pat[48];
    snprintf(pat, sizeof(pat), "\"%s\":\"", key);
    const char *p = strstr(line, pat);
    out[0] = '\0';
    if (!p) return;
    p += strlen(pat);
    const char *q = strchr(p, '"');
    if (!q) return;
    size_t n = MIN((size_t)(q - p), cap - 1);
    memcpy(out, p, n);
    out[n] = '\0';
}

static void handle_command(const char *line)
{
    if (strstr(line, "\"cmd\":\"ping\"")) {
        send_line("{\"ev\":\"pong\"}");
    } else if (strstr(line, "\"cmd\":\"reboot\"")) {
        send_line("{\"ev\":\"rebooting\"}");
        vTaskDelay(pdMS_TO_TICKS(150));
        esp_restart();
    } else if (strstr(line, "\"cmd\":\"policy\"")) {
        long m = 30;
        if (json_number(line, "pause_min", &m)) {
            if (m < 0) m = 0;
            if (m > 1440) m = 1440;
            s_pause_min = (uint32_t)m;
        }
        char ack[64];
        snprintf(ack, sizeof(ack), "{\"ev\":\"policy\",\"pause_min\":%lu}", (unsigned long)s_pause_min);
        send_line(ack);
        ESP_LOGI(TAG, "policy: pause %lu min after pass", (unsigned long)s_pause_min);
    } else if (strstr(line, "\"cmd\":\"resume\"")) {
        s_resume_req = true;
    } else if (strstr(line, "\"cmd\":\"gate\"")) {
        s_fd_gate = strstr(line, "true") != NULL;
        send_line(s_fd_gate ? "{\"ev\":\"gate\",\"on_device\":true}"
                            : "{\"ev\":\"gate\",\"on_device\":false}");
    } else if (strstr(line, "\"cmd\":\"capture\"")) {
        s_last_capture = 0;
    } else if (strstr(line, "\"cmd\":\"log\"")) {
        // {"cmd":"log","on":true} -> verbose, anything else -> quiet
        bool verbose = strstr(line, "\"on\":true") != NULL;
        esp_log_level_set(TAG, verbose ? ESP_LOG_INFO : ESP_LOG_WARN);
        send_line(verbose ? "{\"ev\":\"log\",\"level\":\"info\"}"
                          : "{\"ev\":\"log\",\"level\":\"warn\"}");
    }
}

// ---- inbound binary frame (FNAM) + JSON line demux ----
typedef enum { RX_LINE, RX_MAGIC, RX_HDR, RX_PAY, RX_CRC } rx_state_t;

static rx_state_t s_rx = RX_LINE;
static uint8_t s_magic[4];
static size_t s_magic_n;
static uint8_t s_hdr[8];
static size_t s_hdr_n;
static uint32_t s_pay_len;
static size_t s_pay_got;
static uint8_t s_crc_buf[4];
static size_t s_crc_n;
static char s_rx_line[256];
static size_t s_rx_len;

static void banner_apply(void)
{
    if (!s_banner_obj || !s_banner) {
        return;
    }
    if (!bsp_display_lock(0)) {
        return;
    }
    lv_obj_remove_flag(s_banner_obj, LV_OBJ_FLAG_HIDDEN);
    lv_obj_invalidate(s_banner_obj);
    bsp_display_unlock();
}

static void rx_line(const char *line)
{
    if (strlen(line) < 2) {
        return;
    }
    if (strstr(line, "\"result\"") && strstr(line, "\"seq\"")) {
        long seq = -1;
        json_number(line, "seq", &seq);
        s_result.seq = (uint16_t)seq;
        json_string(line, "status", s_result.status, sizeof(s_result.status));
        if (!json_number(line, "staff_id", &s_result.staff_id)) {
            s_result.staff_id = -1;
        }
        xSemaphoreGive(s_result.sem);
    } else {
        handle_command(line);
    }
}

static void rx_feed_byte(uint8_t b)
{
    s_last_rx_ms = now_ms();   // any inbound byte keeps the link alive
    switch (s_rx) {
    case RX_LINE:
        if (b == '\n') {
            s_rx_line[s_rx_len] = 0;
            rx_line(s_rx_line);
            s_rx_len = 0;
        } else if (b == '\r') {
            /* ignore */
        } else if (s_rx_len == 0 && b == 'F') {
            s_magic[0] = 'F';
            s_magic_n = 1;
            s_rx = RX_MAGIC;
        } else if (s_rx_len < sizeof(s_rx_line) - 1) {
            s_rx_line[s_rx_len++] = (char)b;
        }
        break;

    case RX_MAGIC:
        s_magic[s_magic_n++] = b;
        if (s_magic_n == 4) {
            if (memcmp(s_magic, "FNAM", 4) == 0) {
                s_hdr_n = 0;
                s_rx = RX_HDR;
            } else {
                s_rx_line[s_rx_len] = 0;   // drop the misfire, keep going
                s_rx_len = 0;
                s_rx = RX_LINE;
            }
        }
        break;

    case RX_HDR:
        s_hdr[s_hdr_n++] = b;
        if (s_hdr_n == 8) {
            s_pay_len = (uint32_t)s_hdr[0] | ((uint32_t)s_hdr[1] << 8) |
                        ((uint32_t)s_hdr[2] << 16) | ((uint32_t)s_hdr[3] << 24);
            uint16_t w = (uint16_t)(s_hdr[4] | (s_hdr[5] << 8));
            uint16_t h = (uint16_t)(s_hdr[6] | (s_hdr[7] << 8));
            if (!s_banner || w != BANNER_W || h != BANNER_H || s_pay_len != BANNER_BYTES) {
                s_pay_len = 0;
                s_crc_n = 0;
                s_rx = RX_LINE;             // unsupported banner, ignore
            } else {
                s_pay_got = 0;
                s_rx = RX_PAY;
            }
        }
        break;

    case RX_PAY:
        s_banner[s_pay_got++] = b;
        if (s_pay_got >= s_pay_len) {
            s_crc_n = 0;
            s_rx = RX_CRC;
        }
        break;

    case RX_CRC:
        s_crc_buf[s_crc_n++] = b;
        if (s_crc_n == 4) {
            uint32_t want = (uint32_t)s_crc_buf[0] | ((uint32_t)s_crc_buf[1] << 8) |
                            ((uint32_t)s_crc_buf[2] << 16) | ((uint32_t)s_crc_buf[3] << 24);
            if (crc32_buf(s_banner, BANNER_BYTES) == want) {
                banner_apply();
            } else {
                ESP_LOGW(TAG, "FNAM crc mismatch");
            }
            s_rx = RX_LINE;
        }
        break;
    }
}

// dedicated USB reader: every line is handled, results go through a semaphore
static void usb_reader_task(void *arg)
{
    // Read in chunks: the 33 KB FNAM banner used to cost 33 000 driver calls.
    static uint8_t chunk[128];
    while (true) {
        int got = usb_serial_jtag_read_bytes(chunk, sizeof(chunk), pdMS_TO_TICKS(100));
        for (int i = 0; i < got; i++) {
            rx_feed_byte(chunk[i]);
        }
    }
}

// ------------------------------------------------------------------ main
void app_main(void)
{
    ESP_LOGI(TAG, "face-access firmware %s", FW);
    ESP_LOGW(TAG, "reset reason: %d (esp_reset_reason)", (int)esp_reset_reason());

    ESP_LOGI(TAG, "display: starting");
    lv_display_t *disp = bsp_display_start();
    ESP_LOGI(TAG, "display: %s", disp ? "ok" : "FAILED");
    ESP_LOGI(TAG, "heap free=%u internal=%u psram=%u",
             (unsigned)esp_get_free_heap_size(),
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
    ui_ready();
    bsp_display_backlight_on();
    ESP_LOGI(TAG, "backlight on");

    // ---- display self-test: solid blue for 1.5 s, so a blank screen can be
    // told apart from a rendering problem ----
    if (bsp_display_lock(0)) {
        lv_obj_t *probe = lv_obj_create(lv_screen_active());
        lv_obj_set_size(probe, 320, 240);
        lv_obj_center(probe);
        lv_obj_set_style_bg_color(probe, lv_color_hex(0x0055ff), 0);
        lv_obj_set_style_bg_opa(probe, LV_OPA_COVER, 0);
        lv_obj_set_style_border_width(probe, 0, 0);
        lv_obj_set_style_radius(probe, 0, 0);
        lv_obj_clear_flag(probe, LV_OBJ_FLAG_SCROLLABLE);
        bsp_display_unlock();
        ESP_LOGI(TAG, "selftest: blue screen shown");
        vTaskDelay(pdMS_TO_TICKS(1500));
        if (bsp_display_lock(0)) {
            lv_obj_delete(probe);
            ESP_LOGI(TAG, "selftest: removed (ok=%d ng=%d prompt=%d cam=%d)",
                     lv_obj_has_flag(s_ok_obj, LV_OBJ_FLAG_HIDDEN),
                     lv_obj_has_flag(s_ng_obj, LV_OBJ_FLAG_HIDDEN),
                     s_prompt ? lv_obj_has_flag(s_prompt, LV_OBJ_FLAG_HIDDEN) : -1,
                     s_cam_obj ? lv_obj_has_flag(s_cam_obj, LV_OBJ_FLAG_HIDDEN) : -1);
            bsp_display_unlock();
        } else {
            ESP_LOGE(TAG, "selftest: second lock FAILED");
        }
    } else {
        ESP_LOGE(TAG, "selftest: first lock FAILED");
    }

    usb_serial_jtag_driver_config_t cfg = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    cfg.tx_buffer_size = 16384;
    cfg.rx_buffer_size = 8192;
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&cfg));

    // only start reading after the driver exists, otherwise the read API runs on
    // an uninitialised queue (that was the LoadProhibited panic)
    s_tx_lock = xSemaphoreCreateMutex();
    configASSERT(s_tx_lock);

    // warm the CRC table before two tasks can race on its lazy init
    crc32_buf((const uint8_t *)"", 0);

    s_result.sem = xSemaphoreCreateBinary();
    configASSERT(s_result.sem);
    BaseType_t created = xTaskCreate(usb_reader_task, "usb_reader", 5120, NULL, 5, NULL);
    configASSERT(created == pdPASS);

    uint8_t mac[6] = {0};
    esp_read_mac(mac, ESP_MAC_WIFI_STA);
    char ready[192];
    snprintf(ready, sizeof(ready),
             "{\"ev\":\"ready\",\"fw\":\"%s\",\"serial\":\"CORE3-%02X%02X%02X\","
             "\"mac\":\"%02x:%02x:%02x:%02x:%02x:%02x\"}",
             FW, mac[3], mac[4], mac[5], mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    send_line(ready);

    s_fd_ok = fd_init(CAM_W, CAM_H);
    {
        batt_info_t b = batt_read();   // batt probe
        ESP_LOGI(TAG, "batt: ok=%d chip=0x%02x status=0x%02x present=%d vbus=%d mv=%u pct=%d%%",
                 b.ok, b.chip_id, b.status1, b.present, b.vbus, b.mv, batt_percent(b.mv));
    }
    ESP_LOGI(TAG, "on-device face detect: %s", s_fd_ok ? "enabled" : "unavailable");
    send_line(s_fd_ok ? "{\"ev\":\"detect\",\"mode\":\"on_device\"}"
                      : "{\"ev\":\"detect\",\"mode\":\"off\"}");

#ifdef DIAG_STATIC_ONLY
    set_status("waiting", "static diag", 0x66dd88);
    while (true) {
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
#endif

    esp_err_t cam_err = camera_open();
    if (cam_err == ESP_OK) {
        // raw capture rate: dequeue/requeue 10 times without encoding or drawing
        uint32_t t0 = esp_timer_get_time() / 1000;
        int got = 0;
        for (int i = 0; i < 10; i++) {
            struct v4l2_buffer b = {0};
            b.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
            b.memory = V4L2_MEMORY_MMAP;
            if (ioctl(s_vfd, VIDIOC_DQBUF, &b) == 0) {
                got++;
                ioctl(s_vfd, VIDIOC_QBUF, &b);
            }
        }
        uint32_t dt = (uint32_t)(esp_timer_get_time() / 1000 - t0);
        ESP_LOGI(TAG, "camera fps: %d frames in %lu ms -> %.1f fps", got, (unsigned long)dt,
                 dt ? (1000.0f * got / dt) : 0.0f);
    }

    if (cam_err != ESP_OK) {
        set_status("camera error", "check GC0308 / esp_video", 0xff5555);
        send_line("{\"ev\":\"error\",\"code\":\"cam\",\"msg\":\"camera init failed\"}");
    } else {
        set_status("waiting", "stand in front", 0x66dd88);
        send_line("{\"ev\":\"camera\",\"format\":\"RGB565\",\"w\":320,\"h\":240}");
    }

    // Boot chat is over: stay quiet unless something goes wrong. The admin tool
    // can re-enable verbose logging with {"cmd":"log","on":true}.
    esp_log_level_set(TAG, ESP_LOG_WARN);
    s_last_rx_ms = now_ms();   // give the PC LINK_TIMEOUT_MS to show up

    while (true) {
        if (s_vfd < 0) {
            vTaskDelay(pdMS_TO_TICKS(500));
            continue;
        }

        // ---- link watchdog: no admin tool -> standby, stop capturing ----
        if (now_ms() - s_last_rx_ms > LINK_TIMEOUT_MS) {
            if (!s_standby) {
                standby_enter();
            }
            vTaskDelay(pdMS_TO_TICKS(200));
            continue;
        }
        if (s_standby) {
            standby_exit();
        }
        if (s_last_capture && now_ms() - s_last_capture < CAPTURE_INTERVAL_MS) {
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }
        s_last_capture = now_ms();

        uint32_t t_cycle = now_ms();
        uint8_t *jpg = NULL;
        uint32_t t_grab0 = now_ms();
        uint32_t len = camera_grab(&jpg);
        ESP_LOGD(TAG, "grab %lu ms len=%lu", (unsigned long)(now_ms() - t_grab0), (unsigned long)len);
        if (!len) {
            if (s_fd_ok) {
                set_status("waiting", "stand in front", 0x8899aa);
            } else {
                set_status("capture failed", "check camera", 0xff5555);
            }
            vTaskDelay(pdMS_TO_TICKS(120));
            continue;
        }

        uint16_t seq = ++s_seq;
        char line1[48];
        snprintf(line1, sizeof(line1), "sent #%u (%lu B)", seq, (unsigned long)len);
        set_status("recognising", line1, 0xffffff);
        uint32_t t_send0 = now_ms();
        send_frame(seq, jpg, len);
        ESP_LOGD(TAG, "send %lu ms", (unsigned long)(now_ms() - t_send0));

        char status[32] = {0};
        long staff_id = -1;
        uint32_t t_wait0 = now_ms();
        bool got_result = xSemaphoreTake(s_result.sem, pdMS_TO_TICKS(RESULT_TIMEOUT_MS)) == pdTRUE;
        if (got_result) {
            snprintf(status, sizeof(status), "%s", s_result.status);
            staff_id = s_result.staff_id;
        }
        ESP_LOGD(TAG, "wait %lu ms -> status='%s'", (unsigned long)(now_ms() - t_wait0), status);
        if (!got_result) {
            set_status("timeout", "no result from PC", 0xffaa33);
            continue;
        }

        char detail[48];
        if (strcmp(status, "authorized") == 0) {
            snprintf(detail, sizeof(detail), "ID %ld", staff_id);
            set_status("PASS", detail, 0x66ff88);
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
            set_status("waiting", "pause over", 0x66dd88);   // back to 请看这里
        } else if (strcmp(status, "denied") == 0) {
            snprintf(detail, sizeof(detail), "ID %ld", staff_id);
            set_status("DENIED", detail, 0xff5555);
            vTaskDelay(pdMS_TO_TICKS(4000));   // keep the red NG readable
        } else if (strcmp(status, "verifying") == 0) {
            set_status("recognising", "confirming", 0xffffff);
        } else {
            set_status(strcmp(status, "unknown") == 0 ? "unknown" : "no face",
                       "not handled on site", 0x8899aa);
        }
        ESP_LOGD(TAG, "cycle %lu ms", (unsigned long)(now_ms() - t_cycle));
        uint32_t t_pause = now_ms();
        static uint32_t last_batt;
        if (now_ms() - last_batt > 30000) {
            last_batt = now_ms();
            batt_info_t b = batt_read();
            if (b.ok) {
                char j[96];
                snprintf(j, sizeof(j), "{\"ev\":\"batt\",\"mv\":%u,\"pct\":%d,\"chg\":%d}",
                         b.mv, batt_percent(b.mv), b.vbus ? 1 : 0);
                send_line(j);
            }
        }

        static uint32_t last_report;
        if (now_ms() - last_report > 5000) {
            last_report = now_ms();
            ESP_LOGI(TAG, "ui updates=%lu preview draws=%lu",
                     (unsigned long)s_ui_updates, (unsigned long)s_preview_draws);
        }
        vTaskDelay(pdMS_TO_TICKS(IDLE_YIELD_MS));   // must actually yield
        (void)t_pause;
    }
}

