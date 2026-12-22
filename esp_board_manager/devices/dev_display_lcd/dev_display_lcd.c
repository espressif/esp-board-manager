/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <string.h>
#include "esp_lcd_panel_interface.h"
#include "esp_lcd_panel_ops.h"
#include "esp_log.h"
#include "dev_display_lcd.h"
#include "esp_board_device.h"
#include "esp_board_entry.h"

static const char *TAG = "DEV_DISPLAY_LCD";
static uint8_t s_lcd_rollback_failed_handle;

typedef int (*lcd_deinit_with_config_func_t)(void *device_handle, const dev_display_lcd_config_t *cfg);

typedef struct {
    const char                    *sub_type;
    lcd_deinit_with_config_func_t  deinit;
} lcd_deinit_with_config_entry_t;

#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_DSI_SUPPORT
int dev_display_lcd_sub_dsi_deinit_with_config(void *device_handle, const dev_display_lcd_config_t *cfg);
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_DSI_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT
int dev_display_lcd_sub_spi_deinit_with_config(void *device_handle, const dev_display_lcd_config_t *cfg);
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_PARLIO_SUPPORT
int dev_display_lcd_sub_parlio_deinit_with_config(void *device_handle, const dev_display_lcd_config_t *cfg);
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_PARLIO_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_SUPPORT
int dev_display_lcd_sub_rgb_deinit_with_config(void *device_handle, const dev_display_lcd_config_t *cfg);
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_3WIRE_SPI_SUPPORT
int dev_display_lcd_sub_rgb_3wire_spi_deinit_with_config(void *device_handle, const dev_display_lcd_config_t *cfg);
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_3WIRE_SPI_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_I80_SUPPORT
int dev_display_lcd_sub_i80_deinit_with_config(void *device_handle, const dev_display_lcd_config_t *cfg);
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_I80_SUPPORT */

static const lcd_deinit_with_config_entry_t s_lcd_deinit_entries[] = {
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_DSI_SUPPORT
    {ESP_BOARD_DEVICE_LCD_SUB_TYPE_DSI, dev_display_lcd_sub_dsi_deinit_with_config},
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_DSI_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT
    {ESP_BOARD_DEVICE_LCD_SUB_TYPE_SPI, dev_display_lcd_sub_spi_deinit_with_config},
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_PARLIO_SUPPORT
    {ESP_BOARD_DEVICE_LCD_SUB_TYPE_PARLIO, dev_display_lcd_sub_parlio_deinit_with_config},
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_PARLIO_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_SUPPORT
    {ESP_BOARD_DEVICE_LCD_SUB_TYPE_RGB, dev_display_lcd_sub_rgb_deinit_with_config},
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_3WIRE_SPI_SUPPORT
    {ESP_BOARD_DEVICE_LCD_SUB_TYPE_RGB_3WIRE_SPI, dev_display_lcd_sub_rgb_3wire_spi_deinit_with_config},
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_3WIRE_SPI_SUPPORT */
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_I80_SUPPORT
    {ESP_BOARD_DEVICE_LCD_SUB_TYPE_I80, dev_display_lcd_sub_i80_deinit_with_config},
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_I80_SUPPORT */
    {NULL, NULL},
};

static int dev_display_lcd_deinit_with_config(void *device_handle, const dev_display_lcd_config_t *cfg)
{
    if (cfg == NULL) {
        ESP_LOGE(TAG, "Failed to get config from device handle");
        return -1;
    }
    if (cfg->sub_type == NULL) {
        ESP_LOGE(TAG, "Invalid LCD sub_type");
        return -1;
    }

    for (const lcd_deinit_with_config_entry_t *entry = s_lcd_deinit_entries; entry->sub_type != NULL; entry++) {
        if (strcmp(cfg->sub_type, entry->sub_type) != 0) {
            continue;
        }
        int ret = entry->deinit(device_handle, cfg);
        if (ret != 0) {
            ESP_LOGE(TAG, "LCD(sub_type: %s) deinit failed with error: %d", cfg->sub_type, ret);
        } else {
            ESP_LOGI(TAG, "LCD(sub_type: %s) deinitialized successfully", cfg->sub_type);
        }
        return ret;
    }

    ESP_LOGW(TAG, "No custom deinit function found for sub type '%s'", cfg->sub_type);
    return -1;
}

int dev_display_lcd_init(void *cfg, int cfg_size, void **device_handle)
{
    if (cfg == NULL || device_handle == NULL) {
        ESP_LOGE(TAG, "Invalid parameters");
        return -1;
    }
    if (cfg_size != sizeof(dev_display_lcd_config_t)) {
        ESP_LOGE(TAG, "Invalid config size");
        return -1;
    }
    esp_err_t ret = ESP_FAIL;
    dev_display_lcd_handles_t *handle = NULL;

    const dev_display_lcd_config_t *config = (const dev_display_lcd_config_t *)cfg;
    ESP_LOGI(TAG, "Initializing LCD display: %s, chip: %s, sub_type: %s",
             config->name, config->chip, config->sub_type);
    const esp_board_entry_desc_t *entry_desc = esp_board_entry_find_subtype_desc("display_lcd", config->sub_type);
    if (entry_desc == NULL) {
        ESP_LOGE(TAG, "Failed to find sub device: %s", config->sub_type);
        return -1;
    }
    if (entry_desc->init_func == NULL) {
        ESP_LOGE(TAG, "LCD sub_type '%s' has no init function", config->sub_type);
        return -1;
    }
    ret = entry_desc->init_func((void *)config, cfg_size, (void **)&handle);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to initialize sub device: %s", config->sub_type);
        if (handle != NULL) {
            *device_handle = handle;
        }
        return -1;
    }
    if (handle == NULL || handle->panel_handle == NULL) {
        ESP_LOGE(TAG, "LCD sub_type '%s' did not return a panel handle", config->sub_type);
        goto fail;
    }
    esp_lcd_panel_handle_t panel = handle->panel_handle;

    if (config->need_reset) {
        if (panel->reset != NULL) {
            ret = esp_lcd_panel_reset(panel);
            if (ret != ESP_OK) {
                ESP_LOGE(TAG, "Failed to reset LCD panel: %s", esp_err_to_name(ret));
                goto fail;
            }
        } else {
            ESP_LOGW(TAG, "LCD panel does not support reset");
        }
    }

    if (panel->init == NULL) {
        ESP_LOGE(TAG, "LCD panel has no init callback");
        goto fail;
    }
    ret = esp_lcd_panel_init(panel);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to initialize LCD panel: %s", esp_err_to_name(ret));
        goto fail;
    }

    if (panel->mirror != NULL) {
        ret = esp_lcd_panel_mirror(panel, config->mirror_x, config->mirror_y);
        if (ret != ESP_OK) {
            ESP_LOGW(TAG, "Failed to mirror LCD panel: %s", esp_err_to_name(ret));
        }
    } else if (config->mirror_x || config->mirror_y) {
        ESP_LOGW(TAG, "LCD panel does not support mirroring");
    } else {
        ESP_LOGD(TAG, "LCD panel has no mirror callback; skipping");
    }

    if (panel->swap_xy != NULL) {
        ret = esp_lcd_panel_swap_xy(panel, config->swap_xy);
        if (ret != ESP_OK) {
            ESP_LOGW(TAG, "Failed to swap LCD panel XY: %s", esp_err_to_name(ret));
        }
    } else if (config->swap_xy) {
        ESP_LOGW(TAG, "LCD panel does not support swapping X and Y");
    } else {
        ESP_LOGD(TAG, "LCD panel has no swap_xy callback; skipping");
    }

    /* Leave any offset set by the board's panel factory intact when both gaps are zero. */
    if (config->x_gap || config->y_gap) {
        if (panel->set_gap != NULL) {
            ret = esp_lcd_panel_set_gap(panel, config->x_gap, config->y_gap);
            if (ret != ESP_OK) {
                ESP_LOGW(TAG, "Failed to set LCD panel gap: %s", esp_err_to_name(ret));
            }
        } else {
            ESP_LOGW(TAG, "LCD panel does not support setting gap");
        }
    }

    if (config->invert_color) {
        if (panel->invert_color != NULL) {
            ret = esp_lcd_panel_invert_color(panel, true);
            if (ret != ESP_OK) {
                ESP_LOGW(TAG, "Failed to invert color on LCD panel: %s", esp_err_to_name(ret));
            }
        } else {
            ESP_LOGW(TAG, "LCD panel does not support color inversion");
        }
    }

    if (panel->disp_on_off != NULL) {
        ret = esp_lcd_panel_disp_on_off(panel, true);
        if (ret != ESP_OK) {
            ESP_LOGW(TAG, "Failed to turn on LCD panel: %s", esp_err_to_name(ret));
        }
    } else {
        ESP_LOGD(TAG, "LCD panel has no disp_on_off callback; skipping");
    }
    ESP_LOGI(TAG, "Successfully initialized LCD display: %s (sub_type: %s), panel: %p, io: %p",
             config->name, config->sub_type, panel, handle->io_handle);
    *device_handle = handle;
    return 0;

fail:
    if (handle != NULL) {
        if (dev_display_lcd_deinit_with_config(handle, config) != 0) {
            *device_handle = &s_lcd_rollback_failed_handle;
        }
    }
    return -1;
}

int dev_display_lcd_deinit(void *device_handle)
{
    if (device_handle == NULL) {
        ESP_LOGE(TAG, "Invalid parameters");
        return -1;
    }

    dev_display_lcd_config_t *cfg = NULL;
    esp_board_device_get_config_by_handle(device_handle, (void **)&cfg);
    return dev_display_lcd_deinit_with_config(device_handle, cfg);
}
