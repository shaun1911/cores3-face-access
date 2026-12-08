"""Make on-device gating switchable; default OFF until ESP-DL detection is proven."""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

# default off
if "s_fd_gate" not in t:
    t = t.replace("static bool s_force_send;  // debug: send even when no face was detected",
                  "static bool s_force_send;  // debug: send even when no face was detected\n"
                  "static bool s_fd_gate;     // true = only transmit when the on-device detector sees a face",
                  1)

# gate only when enabled
t = t.replace("        if (s_faces <= 0 && !s_force_send) {",
              "        if (s_fd_gate && s_faces <= 0 && !s_force_send) {", 1)

# command to toggle it
old_cmd = """    } else if (strstr(line, "\\"cmd\\":\\"capture\\"")) {"""
new_cmd = """    } else if (strstr(line, "\\"cmd\\":\\"gate\\"")) {
        s_fd_gate = strstr(line, "true") != NULL;
        send_line(s_fd_gate ? "{\\"ev\\":\\"gate\\",\\"on_device\\":true}"
                            : "{\\"ev\\":\\"gate\\",\\"on_device\\":false}");
    } else if (strstr(line, "\\"cmd\\":\\"capture\\"")) {"""
if old_cmd in t:
    t = t.replace(old_cmd, new_cmd, 1)

# debug frame only matters when gating is on
t = t.replace("        s_force_send = (s_fd_ok && ++idle_count % 5 == 0);",
              "        s_force_send = (s_fd_gate && s_fd_ok && ++idle_count % 5 == 0);", 1)

p.write_text(t, encoding="utf-8")
print("gate flag:", "s_fd_gate" in t)
print("gate command:", 'cmd\\":\\"gate' in t or '"gate"' in t)
