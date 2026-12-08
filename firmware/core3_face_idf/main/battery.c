#include "battery.h"

#include "driver/i2c_master.h"
#include "esp_log.h"
#include "bsp/m5stack_core_s3.h"

static const char *TAG = "batt";

#define AXP_ADDR        0x34
#define AXP_REG_STATUS1 0x00
#define AXP_REG_CHIPID  0x02
#define AXP_REG_ADC_EN  0x30
#define AXP_REG_VBAT_H  0x34
#define I2C_TIMEOUT_MS  50

static i2c_master_dev_handle_t s_axp;
static bool s_adc_on;

static esp_err_t axp_read(uint8_t reg, uint8_t *buf, size_t len)
{
    return i2c_master_transmit_receive(s_axp, &reg, 1, buf, len, I2C_TIMEOUT_MS);
}

static esp_err_t axp_write(uint8_t reg, uint8_t val)
{
    uint8_t data[2] = { reg, val };
    return i2c_master_transmit(s_axp, data, sizeof(data), I2C_TIMEOUT_MS);
}

static bool axp_init(void)
{
    if (s_axp) {
        return true;
    }
    if (bsp_i2c_get_handle() == NULL) {
        ESP_LOGE(TAG, "i2c not initialised");
        return false;
    }

    const i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address  = AXP_ADDR,
        .scl_speed_hz    = 400000,
    };
    if (i2c_master_bus_add_device(bsp_i2c_get_handle(), &cfg, &s_axp) != ESP_OK) {
        ESP_LOGE(TAG, "add AXP2101 device failed");
        return false;
    }
    return true;
}

batt_info_t batt_read(void)
{
    batt_info_t info = { 0 };

    if (!axp_init()) {
        return info;
    }

    if (axp_read(AXP_REG_CHIPID, &info.chip_id, 1) != ESP_OK) {
        ESP_LOGW(TAG, "chip id read failed");
        return info;
    }

    /* enable the VBAT ADC once (bit0 of 0x30) */
    if (!s_adc_on) {
        uint8_t adc = 0;
        if (axp_read(AXP_REG_ADC_EN, &adc, 1) == ESP_OK && (adc & 0x01) == 0) {
            axp_write(AXP_REG_ADC_EN, adc | 0x01);
            vTaskDelay(pdMS_TO_TICKS(20));   /* let the ADC settle */
        }
        s_adc_on = true;
    }

    if (axp_read(AXP_REG_STATUS1, &info.status1, 1) != ESP_OK) {
        ESP_LOGW(TAG, "status read failed");
        return info;
    }

    uint8_t v[2] = { 0 };
    if (axp_read(AXP_REG_VBAT_H, v, 2) != ESP_OK) {
        ESP_LOGW(TAG, "vbat read failed");
        return info;
    }

    info.ok      = true;
    info.mv      = (uint16_t)(((v[0] & 0x3F) << 8) | v[1]);   /* 14-bit, 1 mV/LSB */
    info.vbus    = (info.status1 & 0x08) != 0;                /* VBUS good */
    info.present = (info.status1 & 0x02) != 0 || info.mv > 2500;
    return info;
}

int batt_percent(uint16_t mv)
{
    /* Li-ion discharge curve (approximate, single cell). */
    static const struct { uint16_t mv; uint8_t pct; } curve[] = {
        { 4150, 100 }, { 4080, 95 }, { 4020, 88 }, { 3960, 78 },
        { 3900, 68 },  { 3850, 58 }, { 3800, 48 },  { 3760, 38 },
        { 3720, 30 },  { 3680, 22 }, { 3640, 15 },  { 3580, 8 },
        { 3500, 3 },   { 3300, 0 },
    };
    if (mv >= curve[0].mv) return 100;
    for (size_t i = 1; i < sizeof(curve) / sizeof(curve[0]); i++) {
        if (mv >= curve[i].mv) {
            uint16_t hi_mv = curve[i - 1].mv, lo_mv = curve[i].mv;
            uint8_t  hi_p = curve[i - 1].pct, lo_p = curve[i].pct;
            return (int)(lo_p + (float)(mv - lo_mv) * (hi_p - lo_p) / (hi_mv - lo_mv));
        }
    }
    return 0;
}
