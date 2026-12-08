"""Add a debug path: every 5th idle capture is still sent so the PC can see the frame.

This distinguishes 'nobody in view' from 'on-device detector sees garbage'.
"""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

# global force flag
if "s_force_send" not in t:
    t = t.replace("static int s_face_w;       // widest face in the latest frame",
                  "static int s_face_w;       // widest face in the latest frame\n"
                  "static bool s_force_send;  // debug: send even when no face was detected",
                  1)

# camera_grab honours the flag
old = """    if (s_fd_ok) {
        float score = 0;
        int fw = 0, fh = 0, cx = 0, cy = 0;
        s_faces = fd_detect(s_buf[buf.index], CAM_W, CAM_H, &score, &fw, &fh, &cx, &cy);
        s_face_w = fw;
        if (s_faces <= 0) {
            ioctl(s_vfd, VIDIOC_QBUF, &buf);
            return 0;               // nothing in front: do not transmit
        }
        ESP_LOGI(TAG, "face %d score=%.2f w=%d", s_faces, score, fw);
    }"""
new = """    if (s_fd_ok) {
        float score = 0;
        int fw = 0, fh = 0, cx = 0, cy = 0;
        s_faces = fd_detect(s_buf[buf.index], CAM_W, CAM_H, &score, &fw, &fh, &cx, &cy);
        s_face_w = fw;
        if (s_faces <= 0 && !s_force_send) {
            ioctl(s_vfd, VIDIOC_QBUF, &buf);
            return 0;               // nothing in front: do not transmit
        }
        ESP_LOGI(TAG, "face %d score=%.2f w=%d%s", s_faces, score, fw,
                 s_force_send ? " (debug frame)" : "");
    }"""
if old in t:
    t = t.replace(old, new, 1)
else:
    print("WARN: gate block not matched")

# loop: enable the debug frame every 5th idle capture
old_loop = """        uint8_t *jpg = NULL;
        uint32_t t_grab0 = now_ms();
        uint32_t len = camera_grab(&jpg);"""
new_loop = """        static int idle_count;
        s_force_send = (s_fd_ok && ++idle_count % 5 == 0);
        uint8_t *jpg = NULL;
        uint32_t t_grab0 = now_ms();
        uint32_t len = camera_grab(&jpg);
        if (len > 0) {
            idle_count = 0;
        }"""
if old_loop in t:
    t = t.replace(old_loop, new_loop, 1)
else:
    print("WARN: loop head not matched")

p.write_text(t, encoding="utf-8")
print("force flag:", "s_force_send" in t)
