"""Dump the camera's V4L2 controls (so we can lock exposure/gain), and refresh the
preview on every frame again."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

# 1) preview every frame (latency matters more than the extra bus time)
t = t.replace("    static int s_prev_n;\n    if (s_shot && (++s_prev_n & 1) == 0) {",
              "    if (s_shot) {", 1)

# 2) control dump right after the fps probe
if "CAM CTL" not in t:
    old = """    if (cam_err != ESP_OK) {"""
    dump = """    if (cam_err == ESP_OK) {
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

    if (cam_err != ESP_OK) {"""
    if old in t:
        t = t.replace(old, dump, 1)
        print("control dump added")

p.write_text(t, encoding="utf-8")
print("preview every frame:", "if (s_shot) {" in t)
