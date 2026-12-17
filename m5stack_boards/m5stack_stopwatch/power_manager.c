/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_err.h"
#include "sdkconfig.h"
#include "esp_board_device.h"
#include "esp_io_expander.h"
#include "dev_power_ctrl.h"

#ifdef CONFIG_ESP_BOARD_DEV_GPIO_EXPANDER_SUPPORT
#include "dev_gpio_expander.h"
#endif  /* CONFIG_ESP_BOARD_DEV_GPIO_EXPANDER_SUPPORT */

static const char *TAG = "STOPWATCH_POWER_CTRL";

#define STOPWATCH_AU_EN    (IO_EXPANDER_PIN_NUM_2)  /* PYB_AU_EN: ES8311 + microphone rail */
#define STOPWATCH_TP_RST   (IO_EXPANDER_PIN_NUM_3)  /* PYB_TP_RST, active-low */
#define STOPWATCH_LCD_RST  (IO_EXPANDER_PIN_NUM_4)  /* PYB_OLED_RST, active-low */
#define STOPWATCH_L3B_EN   (IO_EXPANDER_PIN_NUM_7)  /* PYB_L3B_EN: AMOLED rail */
#define STOPWATCH_SPK_EN   (IO_EXPANDER_PIN_NUM_9)  /* PYB_SPK_EN: AW8737A amplifier */

#define STOPWATCH_RAILS   (STOPWATCH_AU_EN | STOPWATCH_L3B_EN | STOPWATCH_SPK_EN)
#define STOPWATCH_RESETS  (STOPWATCH_TP_RST | STOPWATCH_LCD_RST)

typedef enum {
    STOPWATCH_HOLDER_LCD,
    STOPWATCH_HOLDER_DAC,
    STOPWATCH_HOLDER_ADC,
    STOPWATCH_HOLDER_MAX,
} stopwatch_holder_t;

typedef struct {
    esp_io_expander_handle_t  expander;
    uint32_t                  held[STOPWATCH_HOLDER_MAX];  /* rails each consumer holds */
    bool                      lcd_reset_done;
    bool                      touch_on;
} stopwatch_power_ctx_t;

static uint32_t stopwatch_rails_held(const stopwatch_power_ctx_t *ctx, int skip)
{
    uint32_t rails = 0;
    for (int i = 0; i < STOPWATCH_HOLDER_MAX; i++) {
        if (i != skip) {
            rails |= ctx->held[i];
        }
    }
    return rails;
}

static int stopwatch_power_init(const dev_power_ctrl_config_t *config, void **context)
{
    (void)config;
    void *device_handle = NULL;
    esp_err_t err = esp_board_device_get_handle("gpio_expander", &device_handle);
    if (err != ESP_OK || device_handle == NULL) {
        ESP_LOGE(TAG, "M5IOE1 expander not available");
        return err != ESP_OK ? err : ESP_ERR_INVALID_STATE;
    }
#if defined(DEV_GPIO_EXPANDER_HAS_TYPED_HANDLE)
    esp_io_expander_handle_t expander = ((const dev_gpio_expander_handles_t *)device_handle)->expander_handle;
#else
    esp_io_expander_handle_t expander = *(const esp_io_expander_handle_t *)device_handle;
#endif  /* defined(DEV_GPIO_EXPANDER_HAS_TYPED_HANDLE) */
    if (expander == NULL) {
        ESP_LOGE(TAG, "M5IOE1 expander not available");
        return ESP_ERR_INVALID_STATE;
    }

    stopwatch_power_ctx_t *ctx = calloc(1, sizeof(stopwatch_power_ctx_t));
    if (ctx == NULL) {
        return ESP_ERR_NO_MEM;
    }
    ctx->expander = expander;

    /* set_level refuses input pins, so switch to output first. The M5IOE1 init
     * clears the output register, so the rails come up off and the resets held. */
    err = esp_io_expander_set_dir(ctx->expander, STOPWATCH_RAILS | STOPWATCH_RESETS, IO_EXPANDER_OUTPUT);
    if (err == ESP_OK) {
        err = esp_io_expander_set_level(ctx->expander, STOPWATCH_RAILS, 0);
    }
    if (err == ESP_OK) {
        err = esp_io_expander_set_level(ctx->expander, STOPWATCH_RESETS, 1);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Failed to configure rail enables and resets: %s", esp_err_to_name(err));
        free(ctx);
        return err;
    }

    *context = ctx;
    return ESP_OK;
}

static int stopwatch_power_deinit(void *context)
{
    stopwatch_power_ctx_t *ctx = (stopwatch_power_ctx_t *)context;
    if (ctx == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    esp_err_t err = esp_io_expander_set_level(ctx->expander, STOPWATCH_RAILS, 0);
    if (err == ESP_OK) {
        free(ctx);
    }
    return err;
}

static esp_err_t stopwatch_pulse_reset(esp_io_expander_handle_t expander, uint32_t pin, uint32_t settle_ms)
{
    esp_err_t err = esp_io_expander_set_level(expander, pin, 0);
    if (err != ESP_OK) {
        return err;
    }
    vTaskDelay(pdMS_TO_TICKS(10));
    err = esp_io_expander_set_level(expander, pin, 1);
    if (err == ESP_OK) {
        vTaskDelay(pdMS_TO_TICKS(settle_ms));
    }
    return err;
}

/* The audio rail is shared by audio_dac and audio_adc, so a rail goes low only
 * when no consumer still holds it. Power-on runs on every init of a consumer,
 * including a repeated one, so a reset is pulsed only when the consumer was off
 * or a previous reset failed. */
static int stopwatch_power_set_power(void *context, const char *device_name, bool power_on)
{
    stopwatch_power_ctx_t *ctx = (stopwatch_power_ctx_t *)context;
    if (ctx == NULL || device_name == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    /* Touch runs from the always-on 3V3_L2 rail; it only needs its reset. */
    if (strcmp(device_name, "lcd_touch") == 0) {
        esp_err_t err = ESP_OK;
        if (power_on && !ctx->touch_on) {
            err = stopwatch_pulse_reset(ctx->expander, STOPWATCH_TP_RST, 50);
        }
        if (err == ESP_OK) {
            ctx->touch_on = power_on;
        }
        return err;
    }

    stopwatch_holder_t holder;
    uint32_t rails;
    if (strcmp(device_name, "display_lcd") == 0) {
        holder = STOPWATCH_HOLDER_LCD;
        rails = STOPWATCH_L3B_EN;
    } else if (strcmp(device_name, "audio_dac") == 0) {
        holder = STOPWATCH_HOLDER_DAC;
        rails = STOPWATCH_AU_EN | STOPWATCH_SPK_EN;
    } else if (strcmp(device_name, "audio_adc") == 0) {
        holder = STOPWATCH_HOLDER_ADC;
        rails = STOPWATCH_AU_EN;
    } else {
        ESP_LOGW(TAG, "no power branch for device %s", device_name);
        return ESP_OK;
    }

    uint32_t want = power_on ? rails : 0;
    uint32_t before = stopwatch_rails_held(ctx, -1);
    uint32_t after = stopwatch_rails_held(ctx, holder) | want;

    esp_err_t err = ESP_OK;
    if (after & ~before) {
        err = esp_io_expander_set_level(ctx->expander, after & ~before, 1);
        if (err != ESP_OK) {
            return err;
        }
        /* The rail is now driven high; record it before reset so an explicit
         * power-off can still cut power if the reset transaction fails. */
        ctx->held[holder] = want;
    }
    if (before & ~after) {
        err = esp_io_expander_set_level(ctx->expander, before & ~after, 0);
        if (err != ESP_OK) {
            return err;
        }
    }
    if (holder == STOPWATCH_HOLDER_LCD) {
        if (!power_on) {
            ctx->lcd_reset_done = false;
        } else if (!ctx->lcd_reset_done) {
            /* Same timing as the CO5300 driver's own hardware reset. */
            err = stopwatch_pulse_reset(ctx->expander, STOPWATCH_LCD_RST, 150);
            if (err != ESP_OK) {
                return err;
            }
            ctx->lcd_reset_done = true;
        }
    }
    ctx->held[holder] = want;
    return ESP_OK;
}

static const dev_power_ctrl_custom_ops_t s_stopwatch_power_ops = {
    .init      = stopwatch_power_init,
    .deinit    = stopwatch_power_deinit,
    .set_power = stopwatch_power_set_power,
};

DEVICE_EXTRA_FUNC_REGISTER(stopwatch_power, &s_stopwatch_power_ops);
