/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <inttypes.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include "driver/gpio.h"
#include "esp_idf_version.h"
#include "esp_log.h"
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
#include "esp_private/esp_gpio_reserve.h"
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */
#include "periph_gpio.h"

typedef struct {
    periph_gpio_handle_t  base;
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
    uint64_t  reserved_mask;
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */
} periph_gpio_ctx_t;

_Static_assert(offsetof(periph_gpio_ctx_t, base) == 0, "GPIO handle must be the first member");

static const char *TAG = "PERIPH_GPIO";

static int _periph_gpio_bit_mask_to_num(uint64_t pin_bit_mask)
{
    if (pin_bit_mask == 0) {
        ESP_LOGE(TAG, "No bit set: 0x%" PRIx64, pin_bit_mask);
        return -1;  // No bit set
    }
    // Check if only one bit is set (power of 2)
    if ((pin_bit_mask & (pin_bit_mask - 1)) != 0) {
        ESP_LOGE(TAG, "Multiple bits set: 0x%" PRIx64, pin_bit_mask);
        return -1;  // Multiple bits set
    }
    // Use built-in function for optimal performance (GCC/Clang)
    // This compiles to a single CPU instruction (BSF/CTZ)
    return __builtin_ctzll(pin_bit_mask);
}

static bool _periph_gpio_is_output_mode(gpio_mode_t mode)
{
    return mode == GPIO_MODE_OUTPUT || mode == GPIO_MODE_INPUT_OUTPUT ||
           mode == GPIO_MODE_OUTPUT_OD || mode == GPIO_MODE_INPUT_OUTPUT_OD;
}

int periph_gpio_init(void *cfg, int cfg_size, void **periph_handle)
{
    if (!cfg || cfg_size < (int)sizeof(periph_gpio_config_t) || (periph_handle == NULL)) {
        ESP_LOGE(TAG, "Invalid parameters");
        return -1;
    }
    periph_gpio_ctx_t *ctx = calloc(1, sizeof(*ctx));
    if (ctx == NULL) {
        ESP_LOGE(TAG, "Failed to allocate GPIO context");
        return -1;
    }
    periph_gpio_config_t *periph_cfg = (periph_gpio_config_t *)cfg;
    gpio_config_t config = periph_cfg->gpio_config;
    int gpio_num = config.pin_bit_mask ? _periph_gpio_bit_mask_to_num(config.pin_bit_mask) : periph_cfg->gpio_num;
    if (gpio_num < 0 || (config.pin_bit_mask == 0 && gpio_num < GPIO_NUM_MAX)) {
        ESP_LOGE(TAG, "Invalid pin_bit_mask: 0x%" PRIx64, config.pin_bit_mask);
        free(ctx);
        return -1;
    }
    ctx->base.gpio_num = gpio_num;
    if (gpio_num >= GPIO_NUM_MAX) {
        ESP_LOGW(TAG, "Skip configuration of virtual GPIO %d; configure mode, pulls and initial level on the IO expander", gpio_num);
        *periph_handle = &ctx->base;
        return 0;
    }
    bool is_output = _periph_gpio_is_output_mode(config.mode);
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
    // gpio_config() can succeed even when another driver already reserved the pin.
    bool was_reserved = is_output && esp_gpio_is_reserved(config.pin_bit_mask);
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */
    esp_err_t err = gpio_config(&config);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "gpio_config failed on GPIO %d: %d", gpio_num, err);
        free(ctx);
        return -1;
    }
    if (is_output) {
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
        if (!was_reserved && esp_gpio_is_reserved(config.pin_bit_mask)) {
            ctx->reserved_mask = config.pin_bit_mask;
        }
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */
        err = gpio_set_level(gpio_num, periph_cfg->default_level);
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "gpio_set_level failed: %d", err);
            periph_gpio_deinit(&ctx->base);
            return -1;
        }
        ESP_LOGI(TAG, "Initialize success, pin: %d, set the default level: %d", gpio_num, periph_cfg->default_level);
    } else {
        ESP_LOGI(TAG, "Initialize success, pin: %d, default_level: %d", gpio_num, periph_cfg->default_level);
    }

    *periph_handle = &ctx->base;
    return 0;
}

int periph_gpio_deinit(void *periph_handle)
{
    periph_gpio_ctx_t *ctx = periph_handle;
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
    if (ctx && ctx->reserved_mask) {
        // gpio_reset_pin() would disable the output and change the pull resistors.
        esp_gpio_revoke(ctx->reserved_mask);
    }
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */
    free(ctx);
    return 0;
}
