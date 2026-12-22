/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <inttypes.h>
#include <stdint.h>
#include <string.h>
#include <sys/param.h>
#include "esp_err.h"
#include "esp_lcd_panel_io.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_board_manager.h"
#include "esp_board_manager_err.h"
#include "esp_lvgl_port.h"

#ifdef CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT
#include "esp_lcd_touch.h"
#endif  /* CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT */
#include "esp_lcd_types.h"
#include "esp_board_manager_includes.h"
#ifdef CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT
#include "periph_spi.h"
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT */
#include "bmgr_test_names.h"
#include "test_dev_lcd_lvgl.h"

#define TAG  "LCD_INIT"

// LVGL configuration
#define LVGL_TICK_PERIOD_MS      5
#define LVGL_TASK_MAX_SLEEP_MS   500
#define LVGL_TASK_MIN_SLEEP_MS   5
#define LVGL_TASK_STACK_SIZE     (10 * 1024)
#define LVGL_TASK_PRIORITY       5
#define LVGL_FALLBACK_BUF_LINES  20

#ifdef CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT
#define LCD_SPI_MAX_TRANSFER_BYTES  32767U
#define LCD_RGB565_BYTES_PER_PIXEL  2U
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT */

#if defined(CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT) && LVGL_VERSION_MAJOR >= 9
typedef struct {
    lv_point_t        point;
    lv_indev_state_t  state;
    esp_err_t         error;
} lcd_touch_state_t;
#endif  /* defined(CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT) && LVGL_VERSION_MAJOR >= 9 */

// Global handles
static void *lcd_handle = NULL;
static void *touch_handle = NULL;
static esp_lcd_panel_handle_t panel_handle = NULL;
static esp_lcd_panel_io_handle_t io_handle = NULL;
#ifdef CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT
static esp_lcd_touch_handle_t tp = NULL;
#endif  /* CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT */
static lv_display_t *disp = NULL;
static lv_indev_t *touch_indev = NULL;

// esp_lvgl_port provides no user data for the single test display's rounder.
static uint16_t lcd_align_x;
static uint16_t lcd_align_y;

static void lcd_round_area(lv_area_t *area)
{
    // LVGL passes a clipped rectangle with inclusive end coordinates.
    if (lcd_align_x > 1) {
        area->x1 -= area->x1 % lcd_align_x;
        area->x2 += lcd_align_x - 1 - area->x2 % lcd_align_x;
    }
    if (lcd_align_y > 1) {
        area->y1 -= area->y1 % lcd_align_y;
        area->y2 += lcd_align_y - 1 - area->y2 % lcd_align_y;
    }
}

#if defined(CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT) && LVGL_VERSION_MAJOR >= 9
/* Accessed only while holding the LVGL port lock. */
static lcd_touch_state_t touch_state;

static void lcd_touch_read_cb(lv_indev_t *indev, lv_indev_data_t *data)
{
    (void)indev;
    data->point = touch_state.point;
    data->state = touch_state.state;
    data->continue_reading = false;
    if (touch_state.error != ESP_OK) {
        return;
    }

    esp_lcd_touch_point_data_t points[CONFIG_ESP_LCD_TOUCH_MAX_POINTS] = {0};
    uint8_t point_count = 0;
    esp_err_t ret = esp_lcd_touch_read_data(tp);
    if (ret == ESP_OK) {
        ret = esp_lcd_touch_get_data(tp, points, &point_count, CONFIG_ESP_LCD_TOUCH_MAX_POINTS);
    }
    if (ret == ESP_ERR_NOT_FINISHED) {
        /* No new snapshot: preserve both the last position and pressed state. */
        return;
    }
    if (ret == ESP_OK && point_count > CONFIG_ESP_LCD_TOUCH_MAX_POINTS) {
        ret = ESP_ERR_INVALID_RESPONSE;
    }
    if (ret != ESP_OK) {
        touch_state.error = ret;
        ESP_LOGE(TAG, "LVGL touch acquisition failed: %s", esp_err_to_name(ret));
        return;
    }

    /* This manual LCD test uses a single pointer to operate PASS/FAIL buttons. */
    if (point_count > 0) {
        touch_state.point.x = points[0].x;
        touch_state.point.y = points[0].y;
        touch_state.state = LV_INDEV_STATE_PRESSED;
    } else {
        touch_state.state = LV_INDEV_STATE_RELEASED;
    }
    data->point = touch_state.point;
    data->state = touch_state.state;
}
#endif  /* defined(CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT) && LVGL_VERSION_MAJOR >= 9 */

static esp_err_t lcd_lvgl_port_init(void)
{
    ESP_LOGI(TAG, "Initializing LVGL port...");
    const lvgl_port_cfg_t lvgl_cfg = {
        .task_priority = LVGL_TASK_PRIORITY,
        .task_stack = LVGL_TASK_STACK_SIZE,
        .task_max_sleep_ms = LVGL_TASK_MAX_SLEEP_MS,
        .timer_period_ms = LVGL_TICK_PERIOD_MS,
    };

    esp_err_t ret = lvgl_port_init(&lvgl_cfg);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to initialize LVGL port: %s", esp_err_to_name(ret));
        return ESP_FAIL;
    }
    return ESP_OK;
}
#ifdef CONFIG_ESP_BOARD_DEV_LEDC_CTRL_SUPPORT
static esp_err_t lcd_backlight_set(int brightness_percent)
{
    if (brightness_percent > 100) {
        brightness_percent = 100;
    }
    if (brightness_percent < 0) {
        brightness_percent = 0;
    }

    ESP_LOGI(TAG, "Setting LCD backlight: %d%%,", brightness_percent);
    periph_ledc_handle_t *ledc_handle = NULL;
    ESP_BOARD_RETURN_ON_ERROR(esp_board_manager_get_device_handle(BMGR_TEST_NAME_LCD_BRIGHTNESS, (void **)&ledc_handle), TAG, "Get LEDC control device handle failed");
    dev_ledc_ctrl_config_t *dev_ledc_cfg = NULL;
    esp_err_t config_ret = esp_board_manager_get_device_config(BMGR_TEST_NAME_LCD_BRIGHTNESS, (void *)&dev_ledc_cfg);
    if (config_ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to get LEDC peripheral config '%s': %s", "lcd_brightness", esp_err_to_name(config_ret));
        return ESP_FAIL;
    }
    ESP_LOGI(TAG, "dev_ledc_cfg.ledc_name: %s, name: %s, type: %s", dev_ledc_cfg->ledc_name, dev_ledc_cfg->name, dev_ledc_cfg->type);
    periph_ledc_config_t *ledc_config = NULL;
    esp_board_manager_get_periph_config(dev_ledc_cfg->ledc_name, (void **)&ledc_config);
    uint32_t duty = (brightness_percent * ((1 << (uint32_t)ledc_config->duty_resolution) - 1)) / 100;
    ESP_LOGI(TAG, "duty_cycle: %" PRIu32 ", speed_mode: %d, channel: %d, duty_resolution: %d", duty, ledc_handle->speed_mode, ledc_handle->channel, ledc_config->duty_resolution);
    ESP_BOARD_RETURN_ON_ERROR(ledc_set_duty(ledc_handle->speed_mode, ledc_handle->channel, duty), TAG, "LEDC set duty failed");
    ESP_BOARD_RETURN_ON_ERROR(ledc_update_duty(ledc_handle->speed_mode, ledc_handle->channel), TAG, "LEDC update duty failed");

    return ESP_OK;
}
#endif  /* CONFIG_ESP_BOARD_DEV_LEDC_CTRL_SUPPORT */

static bool lcd_frame_format_is_rgb565(dev_display_lcd_frame_format_t frame_format)
{
    return frame_format == DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_LE ||
           frame_format == DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_BE;
}

#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_SUPPORT || CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_3WIRE_SPI_SUPPORT
static bool lcd_is_rgb_panel(const dev_display_lcd_config_t *lcd_cfg)
{
    return lcd_cfg &&
           ((strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_RGB) == 0) ||
            (strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_RGB_3WIRE_SPI) == 0));
}

static void lcd_unregister_rgb_callbacks(void)
{
    if (panel_handle == NULL) {
        return;
    }

    dev_display_lcd_config_t *lcd_cfg = NULL;
    esp_err_t ret = esp_board_manager_get_device_config(BMGR_TEST_NAME_DISPLAY_LCD, (void **)&lcd_cfg);
    if (ret != ESP_OK || !lcd_is_rgb_panel(lcd_cfg)) {
        return;
    }

    esp_lcd_rgb_panel_event_callbacks_t callbacks = {0};
    ret = esp_lcd_rgb_panel_register_event_callbacks(panel_handle, &callbacks, NULL);
    if (ret != ESP_OK) {
        ESP_LOGW(TAG, "Failed to unregister RGB LCD callbacks: %s", esp_err_to_name(ret));
    }
}
#else
static void lcd_unregister_rgb_callbacks(void)
{
}
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_SUPPORT || CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_3WIRE_SPI_SUPPORT */

esp_err_t test_dev_lcd_lvgl_init(void)
{
    /* The port owns global LVGL state, including while its task is exiting. */
    if (disp != NULL || touch_indev != NULL) {
        ESP_LOGE(TAG, "LVGL is already active or still stopping");
        return ESP_ERR_INVALID_STATE;
    }
#if LVGL_VERSION_MAJOR >= 9
    if (lv_is_initialized()) {
        ESP_LOGE(TAG, "LVGL is already active or still stopping");
        return ESP_ERR_INVALID_STATE;
    }
#endif  /* LVGL_VERSION_MAJOR >= 9 */

    // Initialize LVGL port
    esp_err_t ret = lcd_lvgl_port_init();
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "LVGL port initialization failed");
        return ret;
    }

    ESP_LOGI(TAG, "Initializing LCD display using Board Manager...");
#ifdef CONFIG_ESP_BOARD_DEV_LEDC_CTRL_SUPPORT
    lcd_backlight_set(100);
#endif  /* CONFIG_ESP_BOARD_DEV_LEDC_CTRL_SUPPORT */
    // Get LCD device handle from board manager
    ret = esp_board_manager_get_device_handle(BMGR_TEST_NAME_DISPLAY_LCD, &lcd_handle);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to get LCD device handle: %s", esp_err_to_name(ret));
        goto cleanup;
    }

    if (lcd_handle) {
        // Cast to the device structure based on configuration
        dev_display_lcd_handles_t *lcd_handles = (dev_display_lcd_handles_t *)lcd_handle;
        panel_handle = lcd_handles->panel_handle;
        io_handle = lcd_handles->io_handle;

        // Get LCD configuration directly
        dev_display_lcd_config_t *lcd_cfg = NULL;
        ret = esp_board_manager_get_device_config(BMGR_TEST_NAME_DISPLAY_LCD, (void **)&lcd_cfg);
        if (ret != ESP_OK) {
            ESP_LOGE(TAG, "Failed to get LCD device config: %s", esp_err_to_name(ret));
            goto cleanup;
        }
        if (!lcd_frame_format_is_rgb565(lcd_cfg->frame_format)) {
            ESP_LOGE(TAG, "LCD frame format %d is unsupported by the RGB565 LVGL test", lcd_cfg->frame_format);
            ret = ESP_ERR_NOT_SUPPORTED;
            goto cleanup;
        }

        uint32_t lvgl_buffer_pixels = lcd_cfg->lcd_width * lcd_cfg->lcd_height;
        bool lvgl_double_buffer = true;
        bool lvgl_use_spiram = false;
#ifdef CONFIG_SPIRAM
        lvgl_use_spiram = true;
#else
        uint32_t fallback_lines = lcd_cfg->lcd_height < LVGL_FALLBACK_BUF_LINES ? lcd_cfg->lcd_height : LVGL_FALLBACK_BUF_LINES;
        lvgl_buffer_pixels = lcd_cfg->lcd_width * fallback_lines;
        lvgl_double_buffer = false;
#endif  /* CONFIG_SPIRAM */

#ifdef CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT
        if (strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_SPI) == 0 && lcd_cfg->lcd_width > 0) {
            size_t bus_max_bytes = SPI_MAX_DMA_LEN;
            const char *spi_name = lcd_cfg->sub_cfg.spi.spi_name;
            periph_spi_config_t *spi_cfg = NULL;
            if (spi_name != NULL &&
                esp_board_manager_get_periph_config(spi_name, (void **)&spi_cfg) == ESP_OK && spi_cfg != NULL) {
                if (spi_cfg->spi_bus_config.max_transfer_sz > 0) {
                    bus_max_bytes = (size_t)spi_cfg->spi_bus_config.max_transfer_sz;
                } else {
                    // One DMA descriptor is the default, and its capacity depends on alignment.
                    (void)spi_bus_get_max_transaction_len(spi_cfg->spi_port, &bus_max_bytes);
                }
            }

            // Stay within the 18-bit SPI data length to avoid ESP-IDF's SCT auto-split.
            uint32_t max_transfer_bytes = MIN(LCD_SPI_MAX_TRANSFER_BYTES, bus_max_bytes);
            uint32_t bytes_per_line = (uint32_t)lcd_cfg->lcd_width * LCD_RGB565_BYTES_PER_PIXEL;
            uint32_t max_lines = max_transfer_bytes / bytes_per_line;
            if (max_lines >= 2 && lcd_cfg->area_align_y <= 1) {
                // Preserve even SPI strip heights for boards without a declared alignment.
                max_lines &= ~1U;
            } else if (max_lines == 0) {
                ESP_LOGW(TAG, "One LCD line (%" PRIu32 " bytes) exceeds SPI transfer limit (%" PRIu32 " bytes)",
                         bytes_per_line, max_transfer_bytes);
                max_lines = 1U;
            }
            lvgl_buffer_pixels = MIN(lvgl_buffer_pixels, (uint32_t)lcd_cfg->lcd_width * max_lines);
        }
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT */

        lcd_align_x = lcd_cfg->area_align_x;
        lcd_align_y = lcd_cfg->area_align_y;
        if (lcd_align_y > 1) {
            // LVGL must fit at least one full-width aligned strip in the draw buffer.
            uint32_t strip_pixels = (uint32_t)lcd_cfg->lcd_width * lcd_align_y;
            if (strip_pixels == 0 || lvgl_buffer_pixels < strip_pixels) {
                ESP_LOGE(TAG, "LCD draw buffer cannot fit %u aligned rows", lcd_align_y);
                ret = ESP_ERR_INVALID_SIZE;
                goto cleanup;
            }
            lvgl_buffer_pixels -= lvgl_buffer_pixels % strip_pixels;
        }

        lvgl_port_display_cfg_t disp_cfg = {
            .io_handle = io_handle,
            .panel_handle = panel_handle,
            .buffer_size = lvgl_buffer_pixels,
            .double_buffer = lvgl_double_buffer,
            .hres = lcd_cfg->lcd_width,
            .vres = lcd_cfg->lcd_height,
            .monochrome = false,
            .rounder_cb = (lcd_align_x > 1 || lcd_align_y > 1) ? lcd_round_area : NULL,
            .rotation = {
                .swap_xy = lcd_cfg->swap_xy,
                .mirror_x = lcd_cfg->mirror_x,
                .mirror_y = lcd_cfg->mirror_y,
            },
            .flags = {
                .buff_spiram = lvgl_use_spiram,
                .buff_dma = !lvgl_use_spiram,
#if LVGL_VERSION_MAJOR >= 9
                .swap_bytes = lcd_cfg->frame_format == DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_BE,
#endif  /* LVGL_VERSION_MAJOR >= 9 */
            }};

        ESP_LOGI(TAG, "Unified LCD - Panel handle: %p, IO handle: %p, lcd_width: %d, lcd_height: %d, swap_xy: %d, mirror_x: %d, mirror_y: %d",
                 panel_handle, io_handle, lcd_cfg->lcd_width, lcd_cfg->lcd_height,
                 lcd_cfg->swap_xy, lcd_cfg->mirror_x, lcd_cfg->mirror_y);
        ESP_LOGI(TAG, "LVGL draw buffer config - use_psram: %d, buffer_pixels: %" PRIu32 ", double_buffer: %d",
                 lvgl_use_spiram, lvgl_buffer_pixels, lvgl_double_buffer);

        // Add LCD screen to LVGL based on sub_type
        if (strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_SPI) == 0
            || strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_PARLIO) == 0
            || strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_I80) == 0) {
            disp = lvgl_port_add_disp(&disp_cfg);
            if (disp == NULL) {
                ESP_LOGE(TAG, "Failed to add unified %s LCD display", lcd_cfg->sub_type);
                ret = ESP_FAIL;
                goto cleanup;
            }
        } else if (strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_DSI) == 0) {
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_DSI_SUPPORT
            lvgl_port_display_dsi_cfg_t dsi_cfg = {
                .flags = {
                    .avoid_tearing = false,
                },
            };
#if LVGL_VERSION_MAJOR >= 9
            disp_cfg.flags.swap_bytes = lcd_cfg->frame_format == DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_BE;
#endif  /* LVGL_VERSION_MAJOR >= 9 */
            disp = lvgl_port_add_disp_dsi(&disp_cfg, &dsi_cfg);
            if (disp == NULL) {
                ESP_LOGE(TAG, "Failed to add unified DSI LCD display");
                ret = ESP_FAIL;
                goto cleanup;
            }
#else
            ESP_LOGE(TAG, "DSI LCD display is not supported in this configuration");
            ret = ESP_FAIL;
            goto cleanup;
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_DSI_SUPPORT */
        } else if (strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_RGB) == 0) {
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_SUPPORT
            lvgl_port_display_rgb_cfg_t rgb_cfg = {
                .flags = {
                    .bb_mode = lcd_cfg->sub_cfg.rgb.panel_config.bounce_buffer_size_px > 0,
                    .avoid_tearing = lcd_cfg->sub_cfg.rgb.panel_config.num_fbs > 1,
                },
            };
            disp_cfg.flags.direct_mode = rgb_cfg.flags.avoid_tearing;
#if LVGL_VERSION_MAJOR >= 9
            disp_cfg.flags.swap_bytes = lcd_cfg->frame_format == DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_BE;
#endif  /* LVGL_VERSION_MAJOR >= 9 */
            disp = lvgl_port_add_disp_rgb(&disp_cfg, &rgb_cfg);
            if (disp == NULL) {
                ESP_LOGE(TAG, "Failed to add unified RGB LCD display");
                ret = ESP_FAIL;
                goto cleanup;
            }
#else
            ESP_LOGE(TAG, "RGB LCD display is not supported in this configuration");
            ret = ESP_FAIL;
            goto cleanup;
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_SUPPORT */
        } else if (strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_RGB_3WIRE_SPI) == 0) {
#if CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_3WIRE_SPI_SUPPORT
            lvgl_port_display_rgb_cfg_t rgb_cfg = {
                .flags = {
                    .bb_mode = lcd_cfg->sub_cfg.rgb_3wire_spi.rgb_panel_config.bounce_buffer_size_px > 0,
                    .avoid_tearing = lcd_cfg->sub_cfg.rgb_3wire_spi.rgb_panel_config.num_fbs > 1,
                },
            };
            disp_cfg.flags.direct_mode = rgb_cfg.flags.avoid_tearing;
#if LVGL_VERSION_MAJOR >= 9
            disp_cfg.flags.swap_bytes = lcd_cfg->frame_format == DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_BE;
#endif  /* LVGL_VERSION_MAJOR >= 9 */
            disp = lvgl_port_add_disp_rgb(&disp_cfg, &rgb_cfg);
            if (disp == NULL) {
                ESP_LOGE(TAG, "Failed to add unified RGB 3-wire SPI LCD display");
                ret = ESP_FAIL;
                goto cleanup;
            }
#else
            ESP_LOGE(TAG, "RGB 3-wire SPI LCD display is not supported in this configuration");
            ret = ESP_FAIL;
            goto cleanup;
#endif  /* CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_RGB_3WIRE_SPI_SUPPORT */
        } else {
            ESP_LOGE(TAG, "Unknown LCD sub_type: %s", lcd_cfg->sub_type);
            ret = ESP_FAIL;
            goto cleanup;
        }
        ESP_LOGI(TAG, "LCD display initialized successfully");
        return ESP_OK;
    }

    ESP_LOGE(TAG, "LCD device handle is NULL");
    ret = ESP_ERR_INVALID_STATE;

cleanup:
    test_dev_lcd_lvgl_deinit();
    return ret;
}

esp_err_t test_dev_lcd_touch_init(void)
{
#ifdef CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT
    ESP_LOGI(TAG, "Initializing touch input using Board Manager...");

    if (touch_indev != NULL) {
        return ESP_ERR_INVALID_STATE;
    }
    if (!esp_board_manager_check_name(BMGR_TEST_NAME_LCD_TOUCH)) {
        ESP_LOGI(TAG, "Touch device %s is not present on this board, continuing without touch",
                 BMGR_TEST_NAME_LCD_TOUCH);
        return ESP_FAIL;
    }

    // Get touch device handle from board manager
    esp_err_t ret = esp_board_manager_get_device_handle(BMGR_TEST_NAME_LCD_TOUCH, &touch_handle);
    if (ret != ESP_OK) {
        ESP_LOGW(TAG, "Failed to get touch device handle: %s (continuing without touch)", esp_err_to_name(ret));
        return ESP_FAIL;
    }
    if (touch_handle) {
        // Cast to the specific device structure
        dev_lcd_touch_handles_t *touch_handles = (dev_lcd_touch_handles_t *)touch_handle;
        tp = touch_handles->touch_handle;
        if (tp == NULL) {
            return ESP_ERR_INVALID_STATE;
        }
        ESP_LOGI(TAG, "Touch device handle obtained: %p, tp: %p", touch_handle, tp);
        const lvgl_port_touch_cfg_t touch_cfg = {
            .disp = disp,  // Use the display we just created
            .handle = tp,
        };

        /* Keep the port's interrupt/ownership context, but install our read
         * callback before either event or timer processing can use the input. */
        if (!lvgl_port_lock(0)) {
            return ESP_ERR_TIMEOUT;
        }
#if LVGL_VERSION_MAJOR >= 9
        touch_state = (lcd_touch_state_t) {.state = LV_INDEV_STATE_RELEASED};
#endif  /* LVGL_VERSION_MAJOR >= 9 */
        touch_indev = lvgl_port_add_touch(&touch_cfg);
#if LVGL_VERSION_MAJOR >= 9
        if (touch_indev != NULL) {
            lv_indev_set_read_cb(touch_indev, lcd_touch_read_cb);
        }
#endif  /* LVGL_VERSION_MAJOR >= 9 */
        lvgl_port_unlock();
        if (touch_indev == NULL) {
            ESP_LOGW(TAG, "Failed to add touch input (continuing without touch)");
            return ESP_FAIL;
        }

        ESP_LOGI(TAG, "Touch input initialized successfully");
        return ESP_OK;
    } else {
        ESP_LOGW(TAG, "Touch device handle is NULL (continuing without touch)");
    }
#endif  /* CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT */
    return ESP_FAIL;
}

esp_err_t test_dev_lcd_touch_get_error(void)
{
#if defined(CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT) && LVGL_VERSION_MAJOR >= 9
    if (touch_indev != NULL) {
        if (!lvgl_port_lock(0)) {
            return ESP_ERR_TIMEOUT;
        }
        esp_err_t ret = touch_state.error;
        lvgl_port_unlock();
        return ret;
    }
#endif  /* defined(CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT) && LVGL_VERSION_MAJOR >= 9 */
    return ESP_OK;
}

esp_err_t test_dev_lcd_touch_deinit(void)
{
    ESP_LOGI(TAG, "Deinitializing touch input...");

    esp_err_t ret = ESP_OK;

    // Remove touch input device from LVGL
    if (touch_indev != NULL) {
        if (!lvgl_port_lock(0)) {
            return ESP_ERR_TIMEOUT;
        }
        ret = lvgl_port_remove_touch(touch_indev);
        if (ret != ESP_OK) {
            ESP_LOGW(TAG, "Failed to remove touch input device from LVGL: %s", esp_err_to_name(ret));
        } else {
            ESP_LOGI(TAG, "Touch input device removed from LVGL successfully");
            touch_indev = NULL;
#ifdef CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT
            tp = NULL;
#endif  /* CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT */
        }
        lvgl_port_unlock();
        if (ret != ESP_OK) {
            return ret;
        }
    }
    // Clear touch handle
    touch_handle = NULL;

    ESP_LOGI(TAG, "Touch input deinitialization completed");
    return ESP_OK;
}

esp_err_t test_dev_lcd_lvgl_deinit(void)
{
    ESP_LOGI(TAG, "Deinitializing LCD display and LVGL...");

    esp_err_t ret = ESP_OK;
    // Remove display from LVGL
    if (disp != NULL) {
        if (!lvgl_port_lock(0)) {
            return ESP_ERR_TIMEOUT;
        }
        dev_display_lcd_config_t *lcd_cfg = NULL;
        ret = esp_board_manager_get_device_config(BMGR_TEST_NAME_DISPLAY_LCD, (void **)&lcd_cfg);
        if (ret != ESP_OK || lcd_cfg == NULL) {
            lvgl_port_unlock();
            return ret != ESP_OK ? ret : ESP_ERR_INVALID_STATE;
        }
        if (io_handle != NULL && strcmp(lcd_cfg->sub_type, ESP_BOARD_DEVICE_LCD_SUB_TYPE_SPI) == 0) {
            /* SPI tx_param drains queued color transfers before returning. -1
             * with no parameters sends nothing; other IO types differ here. */
            ret = esp_lcd_panel_io_tx_param(io_handle, -1, NULL, 0);
            if (ret == ESP_OK) {
                esp_lcd_panel_io_callbacks_t callbacks = {0};
                ret = esp_lcd_panel_io_register_event_callbacks(io_handle, &callbacks, NULL);
            }
            if (ret != ESP_OK) {
                lvgl_port_unlock();
                return ret;
            }
        }
        lcd_unregister_rgb_callbacks();
        ret = lvgl_port_remove_disp(disp);
        lvgl_port_unlock();
        if (ret != ESP_OK) {
            ESP_LOGW(TAG, "Failed to remove display from LVGL: %s", esp_err_to_name(ret));
            return ret;
        } else {
            ESP_LOGI(TAG, "Display removed from LVGL successfully");
        }
        disp = NULL;
    }
    lcd_handle = NULL;
    panel_handle = NULL;
    io_handle = NULL;

    ret = lvgl_port_stop();
    if (ret != ESP_OK && ret != ESP_ERR_INVALID_STATE) {
        ESP_LOGW(TAG, "Failed to stop LVGL port: %s", esp_err_to_name(ret));
    }

    // Deinitialize LVGL port
    ret = lvgl_port_deinit();
    if (ret != ESP_OK) {
        ESP_LOGW(TAG, "Failed to deinitialize LVGL port: %s", esp_err_to_name(ret));
        return ret;
    } else {
        ESP_LOGI(TAG, "LVGL port deinitialized successfully");
    }

#if LVGL_VERSION_MAJOR >= 9
    /* Port deinit requests shutdown; its task releases the global state later.
     * Do not permit the next case to overwrite that state before it is gone. */
    const int64_t deadline = esp_timer_get_time() + INT64_C(2000000);
    while (lv_is_initialized()) {
        if (esp_timer_get_time() >= deadline) {
            ESP_LOGE(TAG, "Timed out waiting for the LVGL task to stop");
            return ESP_ERR_TIMEOUT;
        }
        vTaskDelay(1);
    }
#endif  /* LVGL_VERSION_MAJOR >= 9 */

    ESP_LOGI(TAG, "LCD display and LVGL deinitialization completed");
    return ESP_OK;
}
