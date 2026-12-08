// ESP-DL face detection wrapper: C API for main.c, C++ inside.
//
// Step 1 of "only send when someone is in front": detect at all, no frontal
// judgement here (yaw is still decided on the PC).
//
// Note: feeding the camera's RGB565 straight to ESP-DL did not detect anything,
// so we expand to RGB888 ourselves and hand over a plain RGB888 image.
#include <cstdint>
#include <cstring>
#include <new>
#include "esp_log.h"

#include "human_face_detect.hpp"
#include "dl_image.hpp"

#define FD_MIN_INTERNAL_FREE (96 * 1024)   // detector needs a few tens of KB

namespace {
human_face_detect::MSRMNP *s_det = nullptr;
uint8_t *s_rgb888 = nullptr;
int s_w = 0;
int s_h = 0;
}  // namespace

extern "C" bool fd_init(int width, int height)
{
    if (s_det) {
        return true;
    }
    s_w = width;
    s_h = height;
    s_rgb888 = static_cast<uint8_t *>(heap_caps_aligned_alloc(
        16, static_cast<size_t>(width) * height * 3, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (!s_rgb888) {
        return false;
    }
    // Model names are the .espdl file names as packed by the component.
    // C++ exceptions are disabled on this target, so a failed allocation would
    // abort the device. Check the heap first and use nothrow as a second guard.
    const size_t internal_free = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    if (internal_free < FD_MIN_INTERNAL_FREE) {
        ESP_LOGW("fd", "skip detector: only %u bytes of internal RAM", (unsigned)internal_free);
        return false;
    }
    s_det = new (std::nothrow) human_face_detect::MSRMNP(
        "human_face_detect_msr_s8_v1.espdl", 0.5f, 0.5f,
        "human_face_detect_mnp_s8_v1.espdl", 0.5f, 0.5f);
    if (!s_det) {
        ESP_LOGW("fd", "detector construction failed (out of memory)");
        return false;
    }
    return s_det != nullptr;
}

/**
 * Detect faces in a frame straight from the camera (RGB565, big-endian bytes).
 *
 * @return number of faces; the largest one's box/score is written to the out params
 */
extern "C" int fd_detect(const uint8_t *rgb565_be, int w, int h,
                         float *out_score, int *out_w, int *out_h,
                         int *out_cx, int *out_cy)
{
    if (!s_det || !rgb565_be || w != s_w || h != s_h) {
        return 0;
    }

    const uint16_t *src = reinterpret_cast<const uint16_t *>(rgb565_be);
    const size_t px = static_cast<size_t>(w) * h;
    for (size_t i = 0; i < px; i++) {
        // memory holds [high, low]; the value is (high << 8) | low
        uint16_t v = src[i];
        uint16_t p = static_cast<uint16_t>((v >> 8) | (v << 8));
        uint8_t r = (p >> 11) & 0x1F;
        uint8_t g = (p >> 5) & 0x3F;
        uint8_t b = p & 0x1F;
        s_rgb888[i * 3 + 0] = static_cast<uint8_t>((r << 3) | (r >> 2));
        s_rgb888[i * 3 + 1] = static_cast<uint8_t>((g << 2) | (g >> 4));
        s_rgb888[i * 3 + 2] = static_cast<uint8_t>((b << 3) | (b >> 2));
    }

    dl::image::img_t img = {
        .data = s_rgb888,
        .width = static_cast<uint16_t>(w),
        .height = static_cast<uint16_t>(h),
        .pix_type = dl::image::DL_IMAGE_PIX_TYPE_RGB888,
    };

    auto &results = s_det->run(img);
    int best_area = 0;
    int count = 0;
    for (auto &r : results) {
        count++;
        int area = r.box[2] * r.box[3];
        if (area > best_area) {
            best_area = area;
            if (out_w) *out_w = r.box[2];
            if (out_h) *out_h = r.box[3];
            if (out_cx) *out_cx = r.box[0] + r.box[2] / 2;
            if (out_cy) *out_cy = r.box[1] + r.box[3] / 2;
            if (out_score) *out_score = r.score;
        }
    }
    return count;
}

