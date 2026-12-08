"""Wire ESP-DL face detection into the capture loop: no face -> no frame sent."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

# 1) declare the C API and detection state
if "fd_detect" not in t:
    anchor = "static uint8_t *s_banner;"
    add = """// ESP-DL face detection (implemented in face_detect.cpp)
extern bool fd_init(int width, int height);
extern int fd_detect(const uint8_t *rgb565_be, int w, int h,
                     float *out_score, int *out_w, int *out_h, int *out_cx, int *out_cy);
static bool s_fd_ok;
static int s_faces;        // faces seen in the latest frame
static int s_face_w;       // widest face in the latest frame

static uint8_t *s_banner;"""
    t = t.replace(anchor, add, 1)

# 2) run detection inside camera_grab, before JPEG encoding
old = """    uint32_t src_size = buf.bytesused ? buf.bytesused : s_buf_len[buf.index];
    int out_len = 0;"""
new = """    uint32_t src_size = buf.bytesused ? buf.bytesused : s_buf_len[buf.index];

    // Gate 1: only pay for JPEG encoding + USB transfer when a face is present.
    if (s_fd_ok) {
        float score = 0;
        int fw = 0, fh = 0, cx = 0, cy = 0;
        s_faces = fd_detect(s_buf[buf.index], CAM_W, CAM_H, &score, &fw, &fh, &cx, &cy);
        s_face_w = fw;
        if (s_faces <= 0) {
            ioctl(s_vfd, VIDIOC_QBUF, &buf);
            return 0;               // nothing in front: do not transmit
        }
        ESP_LOGI(TAG, "face %d score=%.2f w=%d", s_faces, score, fw);
    }

    int out_len = 0;"""
if old in t:
    t = t.replace(old, new, 1)
else:
    print("WARN: camera_grab body not matched")

# 3) init the detector after the camera is up
old_init = """    if (camera_open() != ESP_OK) {"""
new_init = """    s_fd_ok = fd_init(CAM_W, CAM_H);
    ESP_LOGI(TAG, "on-device face detect: %s", s_fd_ok ? "enabled" : "unavailable");
    send_line(s_fd_ok ? "{\\"ev\\":\\"detect\\",\\"mode\\":\\"on_device\\"}"
                      : "{\\"ev\\":\\"detect\\",\\"mode\\":\\"off\\"}");

    if (camera_open() != ESP_OK) {"""
if old_init in t:
    t = t.replace(old_init, new_init, 1)

# 4) loop: no face is a normal idle state, not an error
old_loop = """        if (!len) {
            set_status("capture failed", "check camera", 0xff5555);
            vTaskDelay(pdMS_TO_TICKS(300));
            continue;
        }"""
new_loop = """        if (!len) {
            if (s_fd_ok) {
                set_status("waiting", "no face in view", 0x8899aa);
            } else {
                set_status("capture failed", "check camera", 0xff5555);
            }
            vTaskDelay(pdMS_TO_TICKS(300));
            continue;
        }"""
if old_loop in t:
    t = t.replace(old_loop, new_loop, 1)
else:
    print("WARN: idle branch not matched")

p.write_text(t, encoding="utf-8")
print("fd wired:", "s_fd_ok = fd_init" in t and "if (s_faces <= 0)" in t)
