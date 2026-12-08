"""Firmware: name banner display (PC-rendered RGB565) + inbound FNAM frame parsing.

ASCII-only edits so the PowerShell/UTF-8 round trip cannot corrupt the file.
"""
from pathlib import Path

p = Path(r"F:\M5Stack\face-access\firmware\core3_face_idf\main\main.c")
t = p.read_text(encoding="utf-8")

# 1) globals for the banner
if "s_banner_obj" not in t:
    anchor = "static lv_obj_t *s_status;\nstatic lv_obj_t *s_detail;"
    add = anchor + """

// Name banner: the PC renders the Chinese name into RGB565 and pushes it as an
// FNAM frame, so the device needs no CJK font at all.
#define BANNER_W 300
#define BANNER_H 56
#define BANNER_BYTES (BANNER_W * BANNER_H * 2)
static uint8_t *s_banner;
static lv_image_dsc_t s_banner_dsc;
static lv_obj_t *s_banner_obj;"""
    t = t.replace(anchor, add, 1)

# 2) create the image object in ui_ready (before the final unlock)
if "lv_image_set_src(s_banner_obj" not in t:
    anchor2 = """    lv_obj_set_style_text_font(s_detail, &lv_font_montserrat_14, 0);
    lv_obj_align(s_detail, LV_ALIGN_CENTER, 0, 18);"""
    add2 = anchor2 + """

    s_banner = heap_caps_calloc(1, BANNER_BYTES, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (s_banner) {
        memset(&s_banner_dsc, 0, sizeof(s_banner_dsc));
        s_banner_dsc.header.magic = LV_IMAGE_HEADER_MAGIC;
        s_banner_dsc.header.cf = LV_COLOR_FORMAT_RGB565;
        s_banner_dsc.header.w = BANNER_W;
        s_banner_dsc.header.h = BANNER_H;
        s_banner_dsc.header.stride = BANNER_W * 2;
        s_banner_dsc.data = s_banner;
        s_banner_dsc.data_size = BANNER_BYTES;

        s_banner_obj = lv_image_create(lv_screen_active());
        lv_image_set_src(s_banner_obj, &s_banner_dsc);
        lv_obj_align(s_banner_obj, LV_ALIGN_BOTTOM_MID, 0, -10);
        lv_obj_add_flag(s_banner_obj, LV_OBJ_FLAG_HIDDEN);
    }"""
    t = t.replace(anchor2, add2, 1)

# 3) inbound frame state machine + apply function, inserted before usb_reader_task
if "rx_feed_byte" not in t:
    anchor3 = "// dedicated USB reader: every line is handled, results go through a semaphore"
    parser = '''// ---- inbound binary frame (FNAM) + JSON line demux ----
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
    if (strstr(line, "\\"result\\"") && strstr(line, "\\"seq\\"")) {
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
        if (b == '\\n') {
            s_rx_line[s_rx_len] = 0;
            rx_line(s_rx_line);
            s_rx_len = 0;
        } else if (b == '\\r') {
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

'''
    t = t.replace(anchor3, parser + anchor3, 1)

# 4) usb_reader_task: route every byte through the demux
old_loop = """        uint8_t byte;
        int got = usb_serial_jtag_read_bytes(&byte, 1, pdMS_TO_TICKS(100));
        if (got <= 0) {
            continue;
        }"""
new_loop = """        uint8_t byte;
        int got = usb_serial_jtag_read_bytes(&byte, 1, pdMS_TO_TICKS(100));
        if (got <= 0) {
            continue;
        }
        rx_feed_byte(byte);"""
if old_loop in t:
    t = t.replace(old_loop, new_loop, 1)

# 5) drop the old inline line handling in the reader task (now in rx_line)
start = t.find("        if (byte == '\\n') {")
if start > 0:
    end = t.find("        } else if (byte != '\\r' && n < sizeof(acc) - 1) {", start)
    end2 = t.find("    }\n}\n\n// ------------------------------------------------------------------ main", start)
    if end > 0 and end2 > 0:
        t = t[:start] + t[end2:]

p.write_text(t, encoding="utf-8")
print("banner globals:", "s_banner_obj" in t)
print("banner create:", "lv_image_set_src(s_banner_obj" in t)
print("demux:", "rx_feed_byte" in t)
print("reader routes bytes:", "rx_feed_byte(byte);" in t)
