// CoreS3 浜鸿劯闂ㄧ 路 璁惧绔浐浠?v0.2锛堢浉鏈?+ 鎺ㄥ抚锛?//
//  鎷嶇収(RGB565) -> JPEG 缂栫爜 -> "FIMG" 甯?-> USB-CDC -> 绛?PC 鐨?result -> 灞忔樉/铚傞福
//
// 鍗忚瑙?docs/PROTOCOL.md锛?//   璁惧 -> PC : "FIMG" | u32 len | u16 seq | jpeg | u32 crc32   (灏忕)
//   PC -> 璁惧 : {"ev":"result","seq":7,"status":"authorized","staff_id":2152,...}\n
//   璁惧 -> PC : {"ev":"ready","fw":"0.2","serial":"...","mac":"..."}\n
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
#include "bsp/m5stack_core_s3.h"
#include "esp_video_device.h"
#include "esp_video_init.h"
#include "linux/videodev2.h"
#include "esp_jpeg_enc.h"
#include "lvgl.h"

static const char *FW = "1.1";
static const char *TAG = "face3";

LV_FONT_DECLARE(font_cn);
LV_FONT_DECLARE(font_big);
LV_FONT_DECLARE(font_ok);   // only the glyphs used by the status column

#define CAM_W 320
#define CAM_H 240
#define BUF_COUNT 2
#define LOOP_PAUSE_MS 0     // camera is the bottleneck; do not add latency
#define CAPTURE_INTERVAL_MS 2000
#define RESULT_TIMEOUT_MS 4000

static int s_vfd = -1;
static uint8_t *s_buf[BUF_COUNT];
static uint32_t s_buf_len[BUF_COUNT];
static jpeg_enc_handle_t s_enc;
static uint8_t *s_jpg;
static uint32_t s_jpg_cap;
static uint32_t s_pixfmt;

static lv_obj_t *s_status;
static lv_obj_t *s_detail;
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
static bool s_force_send;  // debug: send even when no face was detected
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
static uint32_t s_ui_updates;      // real LVGL state changes
static uint32_t s_preview_draws;   // full-frame picture refreshes   // only refresh the picture while somebody is in view   // 'please look here' shown when nobody is in view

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

static void send_line(const char *text)
{
    usb_serial_jtag_write_bytes((const uint8_t *)text, strlen(text), pdMS_TO_TICKS(200));
    usb_serial_jtag_write_bytes((const uint8_t *)"\n", 1, pdMS_TO_TICKS(200));
}

static void set_status(const char *line1, const char *line2, uint32_t color)
{
    (void)line2;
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
    static const char *last_cn;
    static uint32_t last_col;
    if (cn == last_cn && col == last_col) {
        return;
    }
    last_cn = cn;
    last_col = col;
    s_ui_updates++;   // this call will touch LVGL

    if (!bsp_display_lock(0)) return;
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
    if (!bsp_display_lock(0)) return;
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
        lv_image_set_src(s_cam_obj, &s_shot_dsc);
        lv_obj_align(s_cam_obj, LV_ALIGN_CENTER, 0, 0);
    }

    lv_obj_t *title = lv_label_create(scr);
    lv_label_set_text(title, "CoreS3 face access  v1.1");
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
    lv_label_set_text(s_status, "\u672a\n\u8bc6\n\u522b\n\u5230\n\u4eba\n\u8138");
    lv_obj_set_style_text_font(s_status, &font_cn, 0);
    lv_obj_set_style_text_color(s_status, lv_color_hex(0xb8c4d0), 0);
    lv_obj_set_style_text_align(s_status, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_line_space(s_status, 0, 0);
    lv_obj_center(s_status);

    s_prompt = lv_label_create(scr);
    lv_label_set_text(s_prompt, "\u8bf7\u770b\n\u8fd9\u91cc");   // 请看 / 这里 (2x2, fills the screen)
    lv_obj_set_style_text_font(s_prompt, &font_big, 0);
    lv_obj_set_style_text_color(s_prompt, lv_color_hex(0xffd200), 0);
    lv_obj_set_style_text_align(s_prompt, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_center(s_prompt);

    // full-screen green 'OK' shown when the door is unlocked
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
    lv_obj_add_flag(s_ng_obj, LV_OBJ_FLAG_HIDDEN);

    s_detail = lv_label_create(scr);
    lv_obj_add_flag(s_detail, LV_OBJ_FLAG_HIDDEN);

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

    uint32_t src_size = buf.bytesused ? buf.bytesused : s_buf_len[buf.index];

    // Gate 1: only pay for JPEG encoding + USB transfer when a face is present.
    if (s_fd_ok && s_fd_gate) {   // 150ms of inference we only pay when gating
        float score = 0;
        int fw = 0, fh = 0, cx = 0, cy = 0;
        s_faces = fd_detect(s_buf[buf.index], CAM_W, CAM_H, &score, &fw, &fh, &cx, &cy);
        s_face_w = fw;
        if (s_fd_gate && s_faces <= 0 && !s_force_send) {
            ioctl(s_vfd, VIDIOC_QBUF, &buf);
            return 0;               // nothing in front: do not transmit
        }
        ESP_LOGI(TAG, "face %d score=%.2f w=%d%s", s_faces, score, fw,
                 s_force_send ? " (debug frame)" : "");
    }

    // preview first, but only every 2nd frame: a full-screen 153KB update starves
    // the camera DMA and drops the capture rate to ~1 fps
    if (s_shot && s_preview_on) {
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
        if (chunk > 2048) {
            chunk = 2048;
        }
        int wrote = usb_serial_jtag_write_bytes(data + off, chunk, pdMS_TO_TICKS(2000));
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
    bool ok = write_all(hdr, sizeof(hdr)) && write_all(jpg, len) && write_all(tail, sizeof(tail));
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
    while (true) {
        uint8_t byte;
        int got = usb_serial_jtag_read_bytes(&byte, 1, pdMS_TO_TICKS(100));
        if (got <= 0) {
            continue;
        }
        rx_feed_byte(byte);
    }
}

// ------------------------------------------------------------------ main
void app_main(void)
{
    ESP_LOGI(TAG, "face-access firmware %s", FW);

    bsp_display_start();
    ui_ready();

    usb_serial_jtag_driver_config_t cfg = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    cfg.tx_buffer_size = 16384;
    cfg.rx_buffer_size = 8192;
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&cfg));

    // only start reading after the driver exists, otherwise the read API runs on
    // an uninitialised queue (that was the LoadProhibited panic)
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

    if (cam_err == ESP_OK) {
        // What can we tune on this sensor? (exposure / gain / white balance ...)
        for (uint32_t id = V4L2_CID_BASE; id < V4L2_CID_LASTP1; id++) {
            struct v4l2_queryctrl q = {0};
            q.id = id;
            if (ioctl(s_vfd, VIDIOC_QUERYCTRL, &q) != 0) {
                continue;
            }
            struct v4l2_control c = {0};
            c.id = id;
            int cur = (ioctl(s_vfd, VIDIOC_G_CTRL, &c) == 0) ? c.value : -99999;
            ESP_LOGI(TAG, "CAM CTL id=0x%08x min=%d max=%d step=%d def=%d cur=%d",
                     (unsigned)id, q.minimum, q.maximum, q.step, q.default_value, cur);
        }
    }

    if (cam_err != ESP_OK) {
        set_status("camera error", "check GC0308 / esp_video", 0xff5555);
        send_line("{\"ev\":\"error\",\"code\":\"cam\",\"msg\":\"camera init failed\"}");
    } else {
        set_status("waiting", "stand in front", 0x66dd88);
        send_line("{\"ev\":\"camera\",\"format\":\"RGB565\",\"w\":320,\"h\":240}");
    }

    while (true) {
        if (s_vfd < 0) {
            vTaskDelay(pdMS_TO_TICKS(500));
            continue;
        }
        if (s_last_capture && now_ms() - s_last_capture < CAPTURE_INTERVAL_MS) {
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }
        s_last_capture = now_ms();

        uint32_t t_cycle = now_ms();
        static int idle_count;
        s_force_send = (s_fd_gate && s_fd_ok && ++idle_count % 5 == 0);
        uint8_t *jpg = NULL;
        uint32_t t_grab0 = now_ms();
        uint32_t len = camera_grab(&jpg);
        if (len > 0) {
            idle_count = 0;
        }
        ESP_LOGI(TAG, "grab %lu ms len=%lu", (unsigned long)(now_ms() - t_grab0), (unsigned long)len);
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
        ESP_LOGI(TAG, "[ui] before set_status");
        set_status("recognising", line1, 0xffffff);
        ESP_LOGI(TAG, "[ui] after set_status");
        uint32_t t_send0 = now_ms();
        send_frame(seq, jpg, len);
        ESP_LOGI(TAG, "send %lu ms", (unsigned long)(now_ms() - t_send0));

        char status[32] = {0};
        long staff_id = -1;
        uint32_t t_wait0 = now_ms();
        bool got_result = xSemaphoreTake(s_result.sem, pdMS_TO_TICKS(RESULT_TIMEOUT_MS)) == pdTRUE;
        if (got_result) {
            snprintf(status, sizeof(status), "%s", s_result.status);
            staff_id = s_result.staff_id;
        }
        ESP_LOGI(TAG, "wait %lu ms -> status='%s'", (unsigned long)(now_ms() - t_wait0), status);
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
        ESP_LOGI(TAG, "cycle %lu ms", (unsigned long)(now_ms() - t_cycle));
        uint32_t t_pause = now_ms();
        static uint32_t last_report;
        if (now_ms() - last_report > 5000) {
            last_report = now_ms();
            ESP_LOGI(TAG, "ui updates=%lu preview draws=%lu",
                     (unsigned long)s_ui_updates, (unsigned long)s_preview_draws);
        }
        vTaskDelay(pdMS_TO_TICKS(LOOP_PAUSE_MS));
        ESP_LOGI(TAG, "pause asked %d ms, took %lu ms", LOOP_PAUSE_MS,
                 (unsigned long)(now_ms() - t_pause));
    }
}

