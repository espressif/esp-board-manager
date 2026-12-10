/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

/* Expander, panel and touch factories for the M5Stack StopWatch.
 *
 * Panel: CO5300 AMOLED on QSPI. The device schema has no field for
 * co5300_vendor_config_t, so this factory supplies it: use_qspi_interface
 * lives there, and the init table is the one the m5stack_stopwatch BSP
 * (esp-bsp) uses for this panel. The 466x466 window starts at GRAM column 6;
 * dev_display_lcd cannot express a gap, and the driver only stores it, so it
 * is set here before the panel is initialised.
 *
 * Touch: the CST820 speaks the CST816S protocol and is driven by
 * esp_lcd_touch_cst816s, as in the BSP.
 */

#include <string.h>
#include "esp_log.h"
#include "esp_io_expander.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_touch.h"
#if __has_include(<esp_io_expander_m5ioe1.h>)
#define HAS_M5IOE1  1
#include "esp_io_expander_m5ioe1.h"
#endif  /* __has_include(<esp_io_expander_m5ioe1.h>) */
#if __has_include(<esp_lcd_co5300.h>)
#define HAS_CO5300  1
#include "esp_lcd_co5300.h"
#endif  /* __has_include(<esp_lcd_co5300.h>) */
#if __has_include(<esp_lcd_touch_cst816s.h>)
#define HAS_CST816S  1
#include "esp_lcd_touch_cst816s.h"
#endif  /* __has_include(<esp_lcd_touch_cst816s.h>) */

static const char *TAG = "M5STACK_STOPWATCH_SETUP_DEVICE";

#if defined(HAS_M5IOE1)
__attribute__((weak)) esp_err_t io_expander_factory_entry_t(i2c_master_bus_handle_t i2c_handle, const uint16_t dev_addr, esp_io_expander_handle_t *handle_ret)
{
    return esp_io_expander_new_i2c_m5ioe1(i2c_handle, dev_addr, handle_ret);
}
#endif  /* defined(HAS_M5IOE1) */

#if defined(HAS_CO5300)
static const co5300_lcd_init_cmd_t s_lcd_init_cmds[] = {
    {0x11, NULL, 0, 150},  /* Sleep out */
    {0xC4, (uint8_t[]) {0x80}, 1, 0},
    {0x35, (uint8_t[]) {0x80}, 1, 0},        /* Tearing effect on */
    {0x44, (uint8_t[]) {0x01, 0xD2}, 2, 0},  /* Tear scanline 466 */
    {0x53, (uint8_t[]) {0x20}, 1, 0},        /* Brightness control on */
    {0x20, NULL, 0, 0},                      /* Inversion off */
    {0x36, (uint8_t[]) {0x00}, 1, 0},        /* MADCTL */
    {0x51, (uint8_t[]) {0xA0}, 1, 0},        /* Brightness */
    {0x29, NULL, 0, 0},                      /* Display on */
};

__attribute__((weak)) esp_err_t lcd_panel_factory_entry_t(esp_lcd_panel_io_handle_t io, const esp_lcd_panel_dev_config_t *panel_dev_config, esp_lcd_panel_handle_t *ret_panel)
{
    static const co5300_vendor_config_t vendor_config = {
        .init_cmds = s_lcd_init_cmds,
        .init_cmds_size = sizeof(s_lcd_init_cmds) / sizeof(s_lcd_init_cmds[0]),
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
    return esp_lcd_panel_set_gap(*ret_panel, 6, 0);
}
#endif  /* defined(HAS_CO5300) */

#if defined(HAS_CST816S)
__attribute__((weak)) esp_err_t lcd_touch_factory_entry_t(esp_lcd_panel_io_handle_t io, const esp_lcd_touch_config_t *touch_dev_config, esp_lcd_touch_handle_t *ret_touch)
{
    return esp_lcd_touch_new_i2c_cst816s(io, touch_dev_config, ret_touch);
}
#endif  /* defined(HAS_CST816S) */
