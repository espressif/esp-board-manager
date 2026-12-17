/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

/* Panel and touch factories for the ESP-Mosaico.
 *
 * dev_display_lcd's SPI path calls lcd_panel_factory_entry_t to build the
 * concrete panel; without this translation unit the board does not link.
 * dev_lcd_touch's I2C path calls lcd_touch_factory_entry_t the same way.
 *
 * Panel: 480x480 CO5300 AMOLED on a QSPI bus, driven by espressif/esp_lcd_co5300
 * (named in board_devices.yaml). The driver's built-in default table targets a
 * 466x466 panel with an X offset of 6. This factory supplies the verified
 * 480x480 sequence from esp-mosaico-bsp, leaves the pixel format to the
 * driver (COLMOD) and clears the panel gap to (0, 0).
 *
 * Touch: CST9220, driven by espressif/esp_lcd_touch_cst9220 (named in
 * board_devices.yaml), with native contact IDs and multi-touch support.
 * Its own probe runs, so no touch register table is needed.
 */

#include <stdint.h>
#include <string.h>
#include "esp_board_device.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_touch.h"
#if __has_include(<esp_lcd_co5300.h>)
#define HAS_CO5300  1
#include "esp_lcd_co5300.h"
#endif  /* __has_include(<esp_lcd_co5300.h>) */
#if __has_include(<esp_lcd_touch_cst9220.h>)
#define HAS_CST9220  1
#include "esp_lcd_touch_cst9220.h"
#endif  /* __has_include(<esp_lcd_touch_cst9220.h>) */
#include "esp_log.h"

static const char *TAG = "ESP_MOSAICO_SETUP";

#if defined(HAS_CO5300)
static const co5300_lcd_init_cmd_t s_mosaico_co5300_init[] = {
    {0x11, NULL, 0, 600},
    {0xFE, (uint8_t[]) {0x20}, 1, 0},
    {0x19, (uint8_t[]) {0x10}, 1, 0},
    {0x1C, (uint8_t[]) {0xA0}, 1, 0},
    {0xFE, (uint8_t[]) {0x00}, 1, 0},
    {0xC4, (uint8_t[]) {0x80}, 1, 0},
    {0x53, (uint8_t[]) {0x20}, 1, 0},
    {0x51, (uint8_t[]) {0xFF}, 1, 0},
    {0x63, (uint8_t[]) {0xFF}, 1, 0},
    {0x2A, (uint8_t[]) {0x00, 0x00, 0x01, 0xDF}, 4, 0},
    {0x2B, (uint8_t[]) {0x00, 0x00, 0x01, 0xDF}, 4, 0},
    {0x29, NULL, 0, 600},
};

__attribute__((weak)) esp_err_t lcd_panel_factory_entry_t(esp_lcd_panel_io_handle_t io, const esp_lcd_panel_dev_config_t *panel_dev_config, esp_lcd_panel_handle_t *ret_panel)
{
    static const co5300_vendor_config_t vendor_config = {
        .init_cmds = s_mosaico_co5300_init,
        .init_cmds_size = sizeof(s_mosaico_co5300_init) / sizeof(s_mosaico_co5300_init[0]),
        .flags = {
            .use_qspi_interface = 1,
        },
    };

    esp_lcd_panel_dev_config_t panel_dev_cfg = {0};
    memcpy(&panel_dev_cfg, panel_dev_config, sizeof(esp_lcd_panel_dev_config_t));
    panel_dev_cfg.vendor_config = (void *)&vendor_config;

    esp_err_t ret = esp_lcd_new_panel_co5300(io, &panel_dev_cfg, ret_panel);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to create CO5300 panel: %s", esp_err_to_name(ret));
        return ret;
    }
    ret = esp_lcd_panel_set_gap(*ret_panel, 0, 0);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to set CO5300 panel gap: %s", esp_err_to_name(ret));
        esp_lcd_panel_del(*ret_panel);
        *ret_panel = NULL;
        return ret;
    }
    return ESP_OK;
}
#endif  /* defined(HAS_CO5300) */

#if defined(HAS_CST9220)
__attribute__((weak)) esp_err_t lcd_touch_factory_entry_t(esp_lcd_panel_io_handle_t io, const esp_lcd_touch_config_t *touch_dev_config, esp_lcd_touch_handle_t *ret_touch)
{
    esp_lcd_touch_config_t touch_cfg = {0};
    memcpy(&touch_cfg, touch_dev_config, sizeof(esp_lcd_touch_config_t));

    esp_err_t ret = esp_lcd_touch_new_i2c_cst9220(io, &touch_cfg, ret_touch);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to create CST9220 touch driver: %s", esp_err_to_name(ret));
        return ret;
    }
    return ESP_OK;
}
#endif  /* defined(HAS_CST9220) */
