/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#pragma once

#include "driver/gpio.h"

#ifdef __cplusplus
extern "C" {
#endif  /* __cplusplus */

/**
 * @brief  GPIO peripheral handle
 *
 *         This structure represents a GPIO number
 */
typedef struct {
    gpio_num_t  gpio_num;  /*!< GPIO number */
} periph_gpio_handle_t;

/**
 * @brief  Peripheral GPIO configuration structure
 *
 *         Native pins use gpio_config and default_level. Virtual pins at or above
 *         GPIO_NUM_MAX are configured by the IO expander instead.
 */
typedef struct {
    gpio_config_t  gpio_config;    /*!< Standard GPIO configuration */
    int            default_level;  /*!< Default output level (0 or 1) for output pins */
    int            gpio_num;       /*!< Explicit GPIO number when gpio_config.pin_bit_mask is zero (virtual pins only) */
} periph_gpio_config_t;

/**
 * @brief  Initialize a single GPIO peripheral
 *
 *         Native pins are configured and output pins receive default_level.
 *         Virtual pins at or above GPIO_NUM_MAX only receive a handle; their mode,
 *         pulls, interrupts and initial level must be configured by the IO expander.
 *
 * @param[in]   cfg            Pointer to periph_gpio_config_t
 * @param[in]   cfg_size       Size of the configuration structure
 * @param[out]  periph_handle  Returns the periph_gpio_handle_t handle
 *
 * @return
 *       - 0   On success
 *       - -1  On error
 */
int periph_gpio_init(void *cfg, int cfg_size, void **periph_handle);

/**
 * @brief  Release a GPIO peripheral handle
 *
 *         Releases any native output reservation acquired during initialization.
 *         The pin keeps its current configuration, including drive mode, pulls and
 *         output level. Set the desired idle level before releasing the handle.
 *
 * @param[in]  periph_handle  Handle returned by periph_gpio_init(), or NULL
 *
 * @return
 *       - 0  after releasing the handle, or when periph_handle is NULL
 */
int periph_gpio_deinit(void *periph_handle);

#ifdef __cplusplus
}
#endif  /* __cplusplus */
