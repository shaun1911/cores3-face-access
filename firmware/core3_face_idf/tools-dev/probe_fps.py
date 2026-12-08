"""Measure the raw camera frame interval right after camera_open (no encode, no UI)."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

if "camera fps" not in t:
    old = """    if (camera_open() != ESP_OK) {"""
    new = """    if (camera_open() == ESP_OK) {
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

    if (camera_open() != ESP_OK) {"""
    if old in t:
        t = t.replace(old, new, 1)
        print("camera fps probe added")
    else:
        print("WARN anchor missing")

p.write_text(t, encoding="utf-8")
