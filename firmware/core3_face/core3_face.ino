// CoreS3 人脸门禁 · 设备端固件 v0.1
// 职责：拍照 -> JPEG -> 通过 USB-CDC 推 FIMG 帧 -> 等 pc 回 result -> 屏显/蜂鸣
// 人脸检测与判定全部在 PC 上，板子不做识别。
//
// 协议见 docs/PROTOCOL.md：
//   设备 -> PC : "FIMG" | u32 len | u16 seq | jpeg | u32 crc32   (LE)
//   PC -> 设备 : {"ev":"result","seq":7,"status":"authorized","staff_id":2152,...}\n
//   设备 -> PC : {"ev":"ready","fw":"0.1","serial":"...","mac":"..."}\n
#include <M5Unified.h>
#include <esp_camera.h>

static const char *FW = "0.1";
static const uint32_t BAUD = 921600;
static const uint32_t CAPTURE_INTERVAL_MS = 2000;
static const uint32_t RESULT_TIMEOUT_MS = 3000;

static uint16_t g_seq = 0;
static bool g_paused = false;
static uint32_t g_last_capture = 0;
static char g_serial[24];

// ------------------------------------------------------------------ helpers
static uint32_t crc32_buf(const uint8_t *data, size_t len) {
  static uint32_t table[256];
  static bool init = false;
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

static void send_raw(const uint8_t *p, size_t n) { Serial.write(p, n); }

static void send_line(const char *text) {
  Serial.write((const uint8_t *)text, strlen(text));
  Serial.write((uint8_t)'\n');
}

static void send_frame(uint16_t seq, const uint8_t *jpg, size_t len) {
  uint8_t hdr[10];
  hdr[0] = 'F'; hdr[1] = 'I'; hdr[2] = 'M'; hdr[3] = 'G';
  uint32_t l = (uint32_t)len;
  hdr[4] = l & 0xFF; hdr[5] = (l >> 8) & 0xFF; hdr[6] = (l >> 16) & 0xFF; hdr[7] = (l >> 24) & 0xFF;
  hdr[8] = seq & 0xFF; hdr[9] = (seq >> 8) & 0xFF;
  uint32_t crc = crc32_buf(jpg, len);
  uint8_t tail[4] = {(uint8_t)(crc & 0xFF), (uint8_t)((crc >> 8) & 0xFF),
                     (uint8_t)((crc >> 16) & 0xFF), (uint8_t)((crc >> 24) & 0xFF)};
  send_raw(hdr, sizeof hdr);
  send_raw(jpg, len);
  send_raw(tail, sizeof tail);
  Serial.flush();
}

static void beep(float freq, uint32_t ms) {
  M5.Speaker.tone(freq, ms);
}

static void show_big(const String &line1, const String &line2, uint16_t color) {
  M5.Display.fillScreen(TFT_BLACK);
  M5.Display.setTextColor(color, TFT_BLACK);
  M5.Display.setTextSize(2);
  M5.Display.setCursor(8, 40);
  M5.Display.println(line1);
  M5.Display.setTextSize(3);
  M5.Display.setCursor(8, 110);
  M5.Display.println(line2);
}

// ------------------------------------------------------------------ result
// 极简 JSON 取值，够用就好：找 "key": 后面的数字或字符串
static bool json_number(const String &line, const char *key, long *out) {
  String k = String("\"") + key + "\":";
  int i = line.indexOf(k);
  if (i < 0) return false;
  i += k.length();
  while (i < (int)line.length() && line[i] == ' ') i++;
  if (i < (int)line.length() && line[i] == 'n') return false;  // null
  *out = line.substring(i).toInt();
  return true;
}

static String json_string(const String &line, const char *key) {
  String k = String("\"") + key + "\":\"";
  int i = line.indexOf(k);
  if (i < 0) return String();
  i += k.length();
  int j = line.indexOf('"', i);
  return j < 0 ? String() : line.substring(i, j);
}

static void handle_control(const String &line) {
  if (line.indexOf("\"cmd\":\"ping\"") >= 0) {
    send_line("{\"ev\":\"pong\"}");
  } else if (line.indexOf("\"cmd\":\"reboot\"") >= 0) {
    send_line("{\"ev\":\"rebooting\"}");
    delay(150);
    esp_restart();
  } else if (line.indexOf("\"cmd\":\"capture\"") >= 0) {
    g_last_capture = 0;  // force a capture on the next loop
  }
}

// 等待 PC 的 result 行；期间也处理控制命令
static bool wait_result(uint16_t seq, String *status, long *staff_id) {
  uint32_t start = millis();
  String acc;
  while (millis() - start < RESULT_TIMEOUT_MS) {
    M5.update();
    while (Serial.available()) {
      int c = Serial.read();
      if (c < 0) break;
      if (c == '\n') {
        acc.trim();
        if (acc.length() > 0) {
          if (acc.indexOf("\"ev\":\"result\"") >= 0) {
            long s = -1;
            if (!json_number(acc, "seq", &s) || s == seq) {
              *status = json_string(acc, "status");
              if (!json_number(acc, "staff_id", staff_id)) *staff_id = -1;
              return true;
            }
          } else {
            handle_control(acc);
          }
        }
        acc = "";
      } else if (c != '\r') {
        acc += (char)c;
      }
    }
  }
  return false;
}

// ------------------------------------------------------------------ setup
void setup() {
  auto cfg = M5.config();
  M5.begin(cfg);
  Serial.begin(BAUD);

  uint64_t mac = ESP.getEfuseMac();
  snprintf(g_serial, sizeof g_serial, "CORE3-%04X%08X",
           (uint16_t)(mac >> 32), (uint32_t)mac);

  M5.Display.setRotation(1);
  show_big("core3 face access", "booting...", TFT_WHITE);

  if (!M5.Camera.begin()) {
    show_big("camera error", "check GC0308", TFT_RED);
    send_line("{\"ev\":\"error\",\"code\":\"cam\",\"msg\":\"camera init failed\"}");
    return;
  }
  M5.Camera.setResolution(framesize_t::FRAMESIZE_QVGA);

  char ready[160];
  snprintf(ready, sizeof ready,
           "{\"ev\":\"ready\",\"fw\":\"%s\",\"serial\":\"%s\",\"mac\":\"%02x:%02x:%02x:%02x:%02x:%02x\"}",
           FW, g_serial,
           (uint8_t)(mac), (uint8_t)(mac >> 8), (uint8_t)(mac >> 16),
           (uint8_t)(mac >> 24), (uint8_t)(mac >> 32), (uint8_t)(mac >> 40));
  send_line(ready);
  show_big("core3 face access", "waiting PC...", TFT_GREEN);
}

// ------------------------------------------------------------------ loop
void loop() {
  M5.update();

  if (M5.BtnA.wasPressed()) {
    g_paused = !g_paused;
    show_big(g_paused ? "paused" : "running", g_paused ? "press A" : "looking...",
             g_paused ? TFT_ORANGE : TFT_GREEN);
  }

  // 无触发时也保持控制命令响应
  while (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    if (line.length()) handle_control(line);
  }

  if (g_paused) {
    delay(20);
    return;
  }
  if (g_last_capture != 0 && millis() - g_last_capture < CAPTURE_INTERVAL_MS) {
    delay(10);
    return;
  }
  g_last_capture = millis();

  camera_fb_t *fb = M5.Camera.get();
  if (!fb) {
    show_big("camera error", "no frame", TFT_RED);
    delay(500);
    return;
  }

  uint8_t *jpg = nullptr;
  size_t jpg_len = 0;
  bool ok = frame2jpg(fb, 80, &jpg, &jpg_len);
  esp_camera_fb_return(fb);
  if (!ok || !jpg) {
    show_big("encode error", "jpg failed", TFT_RED);
    delay(500);
    return;
  }

  uint16_t seq = ++g_seq;
  show_big("sent #" + String(seq), "waiting...", TFT_WHITE);
  send_frame(seq, jpg, jpg_len);
  free(jpg);

  String status;
  long staff_id = -1;
  if (!wait_result(seq, &status, &staff_id)) {
    show_big("timeout", "no result", TFT_ORANGE);
    return;
  }

  if (status == "authorized") {
    show_big("PASS", String("ID ") + String(staff_id), TFT_GREEN);
    beep(1800, 120);
  } else if (status == "denied") {
    show_big("DENIED", String("ID ") + String(staff_id), TFT_RED);
    beep(600, 300);
  } else if (status == "unknown") {
    show_big("unknown", "not in gallery", TFT_DARKGREY);
  } else {
    show_big("no face", "", TFT_DARKGREY);
  }
}
