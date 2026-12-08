/* Battery readout for CoreS3 (AXP2101 PMU at I2C 0x34).
 *
 * Registers used (AXP2101 datasheet):
 *   0x00 STATUS1        bit3 = VBUS good, bit1 = battery present
 *   0x02 CHIP ID        0x4A expected
 *   0x30 ADC CH1 EN     bit0 = VBAT ADC enable
 *   0x34/0x35 VBAT      battery voltage, 14-bit, 1 mV/LSB
 *
 * The AXP2101 has no fuel gauge, so the percentage comes from a Li-ion
 * voltage curve (only meaningful while not charging heavily).
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool     ok;         /* I2C read succeeded */
    bool     present;    /* battery physically connected (STATUS1 bit1) */
    bool     vbus;       /* USB/charger present (STATUS1 bit3) */
    uint16_t mv;         /* battery voltage in mV */
    uint8_t  chip_id;    /* 0x4A for AXP2101 */
    uint8_t  status1;
} batt_info_t;

/* Reads the PMU. Safe to call every few seconds; returns ok=false on I2C errors. */
batt_info_t batt_read(void);

/* Rough Li-ion state of charge (%) from open-circuit voltage. */
int batt_percent(uint16_t mv);
