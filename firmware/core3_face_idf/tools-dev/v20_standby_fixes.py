"""v2.0 firmware patch:
   - standby when the admin tool is not connected (no inbound traffic)
   - fix C1..C5 / H1,H2 / M1,M2 / P1,P3..P7 from the review report
   - code hygiene (header, title, dead code)
Every replacement is asserted so a silent miss cannot slip through.
"""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")
ok, fail = [], []


def sub(old, new, tag, count=1):
    global t
    if old not in t:
        fail.append(tag)
        return
    t = t.replace(old, new, count)
    ok.append(tag)


# ---------------------------------------------------------------- header
old_header = t[:t.index("#include <stdio.h>")]
new_header = '''// CoreS3 access-control terminal (device side).
//
//   capture (GC0308 RGB565) -> JPEG -> "FIMG" frame -> USB-CDC -> PC
//   PC verdict  -> display (green OK / red NG / vertical status) + buzzer
//
// Protocol (see docs/PROTOCOL.md):
//   device -> PC : "FIMG" | u32 len | u16 seq | jpeg | u32 crc32   (little endian)
//   PC -> device : {"ev":"result","seq":7,"status":"authorized","staff_id":10001,...}\\n
//                  {"cmd":"policy"|"resume"|"gate"|"log"|"capture"|"ping"|"reboot",...}\\n
//   device -> PC : {"ev":"ready"|"battery"|"batt"|"camera"|"wake"|...}\\n
//
// Standby: the admin tool pings every 3 s. If nothing is received for
// LINK_TIMEOUT_MS the camera is stopped, the panel is dimmed and the device
// shows STANDBY until the next inbound byte wakes it up again.

'''
t = t.replace(old_header, new_header, 1)
ok.append("header")

sub('static const char *FW = "1.6";', 'static const char *FW = "2.0";', "version")
sub('LV_FONT_DECLARE(font_ok);   // only the glyphs used by the status column',
    'LV_FONT_DECLARE(font_ok);   // "OK" / "NG" glyphs for the full-screen verdict',
    "font-comment")
sub('#define RESULT_TIMEOUT_MS 4000',
    '#define RESULT_TIMEOUT_MS 4000\n'
    '#define LINK_TIMEOUT_MS 8000      // no inbound traffic -> PC is gone -> standby\n'
    '#define IDLE_YIELD_MS 1           // vTaskDelay(0) does not yield on FreeRTOS',
    "link-timeout")

# ---------------------------------------------------------------- globals
sub('static uint32_t s_ui_updates;      // real LVGL state changes\nstatic uint32_t s_preview_draws;   // full-frame picture refreshes   // only refresh the picture while somebody is in view   // \'please look here\' shown when nobody is in view',
    'static uint32_t s_ui_updates;      // real LVGL state changes\n'
    'static uint32_t s_preview_draws;   // full-frame picture refreshes\n'
    'static lv_obj_t *s_standby_obj;    // "STANDBY" screen shown when the PC is away\n'
    'static bool s_standby;\n'
    'static SemaphoreHandle_t s_tx_lock;      // serialises every write to the PC (C1)\n'
    'static volatile uint32_t s_last_rx_ms;   // last inbound byte from the PC\n'
    'static volatile bool s_resume_req;',
    "globals")

# ---------------------------------------------------------------- tx lock (C1)
sub('''static void send_line(const char *text)
{
    usb_serial_jtag_write_bytes((const uint8_t *)text, strlen(text), pdMS_TO_TICKS(200));
    usb_serial_jtag_write_bytes((const uint8_t *)"\\n", 1, pdMS_TO_TICKS(200));
}''',
'''// Every byte the device sends goes through s_tx_lock: header/payload/tail of a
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
    usb_serial_jtag_write_bytes((const uint8_t *)"\\n", 1, pdMS_TO_TICKS(200));
    tx_end();
}''',
    "tx-lock-send-line")

# ---------------------------------------------------------------- set_status guards (C3)
sub('''static void set_status(const char *line1, const char *line2, uint32_t color)
{
    (void)line2;''',
'''static void set_status(const char *line1, const char *line2, uint32_t color)
{
    (void)line2;
    (void)color;
    if (!s_status) {
        return;   // UI never came up (display lock failed at boot): stay silent
    }''',
    "set-status-guard")

# ---------------------------------------------------------------- standby screen + title
sub('lv_label_set_text(title, "CoreS3 face access  v1.1");',
    'lv_label_set_text_fmt(title, "CoreS3 face access  v%s", FW);',
    "title-version")

sub('''    s_detail = lv_label_create(scr);
    lv_obj_add_flag(s_detail, LV_OBJ_FLAG_HIDDEN);
''',
'''    // standby screen: the admin tool is not connected, so the camera is off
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
        lv_label_set_text(lbl, "STANDBY\\nPC offline");
        lv_obj_set_style_text_align(lbl, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_color(lbl, lv_color_hex(0x5b6675), 0);
        lv_obj_center(lbl);
    }
    lv_obj_add_flag(s_standby_obj, LV_OBJ_FLAG_HIDDEN);
''',
    "standby-obj")

# ---------------------------------------------------------------- standby helpers
sub('''// ------------------------------------------------------------------ camera''',
'''// ------------------------------------------------------------------ standby
// The PC is considered gone when nothing arrives for LINK_TIMEOUT_MS. Standby
// stops capturing (saves power, stops the panel from flickering) and dims the
// backlight; the USB reader task stays alive so the next byte wakes us.
static void standby_enter(void)
{
    s_standby = true;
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
    ESP_LOGI(TAG, "standby: no PC traffic for %d ms, capture paused", LINK_TIMEOUT_MS);
}

static void standby_exit(void)
{
    s_standby = false;
    if (bsp_display_lock(0)) {
        if (s_standby_obj) lv_obj_add_flag(s_standby_obj, LV_OBJ_FLAG_HIDDEN);
        bsp_display_unlock();
    }
    bsp_display_brightness_set(100);
    // force the next set_status() to redraw even if the text is unchanged
    set_status("waiting", "link restored", 0x66dd88);
    ESP_LOGI(TAG, "standby: PC is back, capture resumed");
    send_line("{\\"ev\\":\\"wake\\"}");
}

// ------------------------------------------------------------------ camera''',
    "standby-helpers")

# ---------------------------------------------------------------- camera index guard + swap (H1, P1)
sub('''    uint32_t src_size = buf.bytesused ? buf.bytesused : s_buf_len[buf.index];''',
'''    if (buf.index >= BUF_COUNT || !s_buf[buf.index]) {
        ESP_LOGW(TAG, "DQBUF index %u out of range", (unsigned)buf.index);
        ioctl(s_vfd, VIDIOC_QBUF, &buf);
        return 0;
    }
    uint32_t src_size = buf.bytesused ? buf.bytesused : s_buf_len[buf.index];''',
    "buffer-index-guard")

sub('''    if (s_fd_ok && s_fd_gate) {   // 150ms of inference we only pay when gating''',
'''    if (s_fd_ok && s_fd_gate) {   // ~150 ms of inference, paid only when gating
        (void)0;''',
    "gate-comment")

sub('''        const uint16_t *src = (const uint16_t *)s_buf[buf.index];
        uint16_t *dst = (uint16_t *)s_shot;
        const size_t px = (size_t)CAM_W * CAM_H;
        for (size_t i = 0; i < px; i++) {
            uint16_t v = src[i];
            dst[i] = (uint16_t)((v >> 8) | (v << 8));
        }''',
'''        // 32-bit bswap: two pixels per iteration instead of a 16-bit shift pair.
        const uint32_t *src = (const uint32_t *)s_buf[buf.index];
        uint32_t *dst = (uint32_t *)s_shot;
        const size_t pairs = ((size_t)CAM_W * CAM_H) / 2;
        for (size_t i = 0; i < pairs; i++) {
            dst[i] = __builtin_bswap32(src[i]);
        }''',
    "fast-swap")

# ---------------------------------------------------------------- write_all tuning (P7)
sub('''        if (chunk > 2048) {
            chunk = 2048;
        }
        int wrote = usb_serial_jtag_write_bytes(data + off, chunk, pdMS_TO_TICKS(2000));''',
'''        if (chunk > 512) {
            chunk = 512;
        }
        int wrote = usb_serial_jtag_write_bytes(data + off, chunk, pdMS_TO_TICKS(200));''',
    "write-chunk")

# ---------------------------------------------------------------- send_frame under the lock
sub('''    bool ok = write_all(hdr, sizeof(hdr)) && write_all(jpg, len) && write_all(tail, sizeof(tail));''',
'''    tx_begin();
    bool ok = write_all(hdr, sizeof(hdr)) && write_all(jpg, len) && write_all(tail, sizeof(tail));
    tx_end();''',
    "frame-lock")

# ---------------------------------------------------------------- json_string guard (H2)
sub('''static void json_string(const char *line, const char *key, char *out, size_t cap)
{
    char pat[48];''',
'''static void json_string(const char *line, const char *key, char *out, size_t cap)
{
    if (!out || cap == 0) {
        return;
    }
    char pat[48];''',
    "json-string-guard")

# ---------------------------------------------------------------- commands: log level + wake
sub('''    } else if (strstr(line, "\\"cmd\\":\\"capture\\"")) {
        s_last_capture = 0;
    }''',
'''    } else if (strstr(line, "\\"cmd\\":\\"capture\\"")) {
        s_last_capture = 0;
    } else if (strstr(line, "\\"cmd\\":\\"log\\"")) {
        // {"cmd":"log","on":true} -> verbose, anything else -> quiet
        bool verbose = strstr(line, "\\"on\\":true") != NULL;
        esp_log_level_set(TAG, verbose ? ESP_LOG_INFO : ESP_LOG_WARN);
        send_line(verbose ? "{\\"ev\\":\\"log\\",\\"level\\":\\"info\\"}"
                          : "{\\"ev\\":\\"log\\",\\"level\\":\\"warn\\"}");
    }''',
    "log-command")

# ---------------------------------------------------------------- rx: mark activity (standby wake)
sub('''static void rx_feed_byte(uint8_t b)
{
    switch (s_rx) {''',
'''static void rx_feed_byte(uint8_t b)
{
    s_last_rx_ms = now_ms();   // any inbound byte keeps the link alive
    switch (s_rx) {''',
    "rx-activity")

# ---------------------------------------------------------------- reader task: chunked read (P4)
sub('''    while (true) {
        uint8_t byte;
        int got = usb_serial_jtag_read_bytes(&byte, 1, pdMS_TO_TICKS(100));
        if (got <= 0) {
            continue;
        }
        rx_feed_byte(byte);
    }''',
'''    // Read in chunks: the 33 KB FNAM banner used to cost 33 000 driver calls.
    static uint8_t chunk[128];
    while (true) {
        int got = usb_serial_jtag_read_bytes(chunk, sizeof(chunk), pdMS_TO_TICKS(100));
        for (int i = 0; i < got; i++) {
            rx_feed_byte(chunk[i]);
        }
    }''',
    "reader-chunk")

# ---------------------------------------------------------------- app_main: crc warmup, log level, remove CAM CTL probe
sub('''    s_result.sem = xSemaphoreCreateBinary();''',
'''    s_tx_lock = xSemaphoreCreateMutex();
    configASSERT(s_tx_lock);

    // warm the CRC table before two tasks can race on its lazy init
    crc32_buf((const uint8_t *)"", 0);

    s_result.sem = xSemaphoreCreateBinary();''',
    "tx-lock-init")

sub('''    if (cam_err == ESP_OK) {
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

''', '', "remove-camctl")

sub('''    while (true) {
        if (s_vfd < 0) {
            vTaskDelay(pdMS_TO_TICKS(500));
            continue;
        }''',
'''    // Boot chat is over: stay quiet unless something goes wrong. The admin tool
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
        }''',
    "loop-standby")

# ---------------------------------------------------------------- loop: drop force-send, yield properly
sub('''        static int idle_count;
        s_force_send = (s_fd_gate && s_fd_ok && ++idle_count % 5 == 0);
        uint8_t *jpg = NULL;
        uint32_t t_grab0 = now_ms();
        uint32_t len = camera_grab(&jpg);
        if (len > 0) {
            idle_count = 0;
        }''',
'''        s_force_send = false;   // the gate means what it says: no face, no frame
        uint8_t *jpg = NULL;
        uint32_t t_grab0 = now_ms();
        uint32_t len = camera_grab(&jpg);''',
    "drop-force-send")

sub('''        ESP_LOGI(TAG, "grab %lu ms len=%lu", (unsigned long)(now_ms() - t_grab0), (unsigned long)len);''',
'''        ESP_LOGD(TAG, "grab %lu ms len=%lu", (unsigned long)(now_ms() - t_grab0), (unsigned long)len);''',
    "log-grab")

sub('''        ESP_LOGI(TAG, "[ui] before set_status");
        set_status("recognising", line1, 0xffffff);
        ESP_LOGI(TAG, "[ui] after set_status");''',
'''        set_status("recognising", line1, 0xffffff);''',
    "drop-ui-logs")

sub('''        ESP_LOGI(TAG, "send %lu ms", (unsigned long)(now_ms() - t_send0));''',
'''        ESP_LOGD(TAG, "send %lu ms", (unsigned long)(now_ms() - t_send0));''',
    "log-send")

sub('''        ESP_LOGI(TAG, "wait %lu ms -> status='%s'", (unsigned long)(now_ms() - t_wait0), status);''',
'''        ESP_LOGD(TAG, "wait %lu ms -> status='%s'", (unsigned long)(now_ms() - t_wait0), status);''',
    "log-wait")

sub('''        ESP_LOGI(TAG, "cycle %lu ms", (unsigned long)(now_ms() - t_cycle));''',
'''        ESP_LOGD(TAG, "cycle %lu ms", (unsigned long)(now_ms() - t_cycle));''',
    "log-cycle")

sub('''        vTaskDelay(pdMS_TO_TICKS(LOOP_PAUSE_MS));
        ESP_LOGI(TAG, "pause asked %d ms, took %lu ms", LOOP_PAUSE_MS,
                 (unsigned long)(now_ms() - t_pause));''',
'''        vTaskDelay(pdMS_TO_TICKS(IDLE_YIELD_MS));   // must actually yield
        (void)t_pause;''',
    "loop-yield")

# ---------------------------------------------------------------- hygiene
sub('''    // preview first, but only every 2nd frame: a full-screen 153KB update starves
    // the camera DMA and drops the capture rate to ~1 fps''',
'''    // Live preview: a full-screen 153 KB invalidate per frame is what makes the
    // panel flicker, so it only runs while somebody is actually in view.''',
    "preview-comment")

sub('    (void)color;\n    if (!s_status) {', '    if (!s_status) {', "drop-color-cast")

p.write_text(t, encoding="utf-8")

print("applied :", len(ok))
for tag in ok:
    print("   ok  ", tag)
if fail:
    print("MISSED  :", len(fail))
    for tag in fail:
        print("   FAIL", tag)
print("FW:", 'FW = "2.0"' in t, "| lines:", t.count("\n") + 1)
