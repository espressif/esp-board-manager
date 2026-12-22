/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 */

#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include "driver/gpio.h"
#include "esp_idf_version.h"
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
#include "esp_private/esp_gpio_reserve.h"
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */
#include "periph_gpio.h"
#include "generated_gpio.h"

static int config_calls;
static int level_calls;
static int revoke_calls;
static int config_error;
static int level_error;
static uint32_t last_level;
static uint64_t output_reservations;
static int reservation_conflicts;

#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
bool esp_gpio_is_reserved(uint64_t mask)
{
    assert(mask != 0);
    return (output_reservations & mask) != 0;
}

uint64_t esp_gpio_revoke(uint64_t mask)
{
    uint64_t previous = output_reservations;
    assert(mask != 0 && (previous & mask) == mask);
    output_reservations &= ~mask;
    revoke_calls++;
    return previous;
}
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */

esp_err_t gpio_config(const gpio_config_t *config)
{
    assert(config->pin_bit_mask != 0);
    config_calls++;
    if (config_error != ESP_OK) {
        return config_error;
    }
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
    /* ESP-IDF warns about an existing reservation but still returns success. */
    if (config->mode & GPIO_MODE_OUTPUT) {
        if (output_reservations & config->pin_bit_mask) {
            reservation_conflicts++;
        }
        output_reservations |= config->pin_bit_mask;
    }
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */
    return ESP_OK;
}

esp_err_t gpio_set_level(gpio_num_t gpio_num, uint32_t level)
{
    assert(gpio_num >= 0 && gpio_num < GPIO_NUM_MAX);
    last_level = level;
    level_calls++;
    return level_error;
}

static void test_native_output(gpio_num_t pin, gpio_mode_t mode, int default_level)
{
    /* Legacy native initializers omit gpio_num, including for nonzero pins. */
    periph_gpio_config_t native = {
        .gpio_config = {.pin_bit_mask = BIT64(pin), .mode = mode},
        .default_level = default_level,
    };
    config_calls = level_calls = revoke_calls = 0;
    for (int cycle = 1; cycle <= 2; cycle++) {
        void *handle = NULL;
        assert(periph_gpio_init(&native, sizeof(native), &handle) == 0);
        assert(((periph_gpio_handle_t *)handle)->gpio_num == pin);
        assert(last_level == (uint32_t)default_level);
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
        assert(output_reservations == BIT64(pin));
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */
        /* The consuming device sets its own idle level before releasing the pin. */
        assert(gpio_set_level(pin, !default_level) == ESP_OK);
        assert(periph_gpio_deinit(handle) == 0);
        assert(config_calls == cycle && level_calls == 2 * cycle);
        assert(last_level == (uint32_t)!default_level);
        assert(output_reservations == 0);
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
        assert(revoke_calls == cycle);
#else
        assert(revoke_calls == 0);
#endif  /* ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0) */
    }
    assert(reservation_conflicts == 0);
}

static void test_existing_reservation(void)
{
    periph_gpio_config_t native = {
        .gpio_config = {.pin_bit_mask = BIT64(2), .mode = GPIO_MODE_OUTPUT},
    };
    void *handle = NULL;
    output_reservations = BIT64(2) | BIT64(3);
    revoke_calls = 0;
    assert(periph_gpio_init(&native, sizeof(native), &handle) == 0);
    assert(periph_gpio_deinit(handle) == 0);
    assert(output_reservations == (BIT64(2) | BIT64(3)) && revoke_calls == 0);

    handle = NULL;
    level_error = -1;
    assert(periph_gpio_init(&native, sizeof(native), &handle) == -1);
    assert(handle == NULL && revoke_calls == 0);
    assert(output_reservations == (BIT64(2) | BIT64(3)));
    level_error = 0;
    output_reservations = 0;
}

static void test_native_input(void)
{
    periph_gpio_config_t native = {
        .gpio_config = {.pin_bit_mask = BIT64(2), .mode = GPIO_MODE_INPUT},
    };
    config_calls = level_calls = revoke_calls = 0;
    void *handle = NULL;
    assert(periph_gpio_init(&native, sizeof(native), &handle) == 0);
    assert(((periph_gpio_handle_t *)handle)->gpio_num == 2);
    assert(periph_gpio_deinit(handle) == 0);
    assert(config_calls == 1 && level_calls == 0 && revoke_calls == 0);
    assert(output_reservations == 0);
}

static void test_native_errors(void)
{
    periph_gpio_config_t native = {
        .gpio_config = {.pin_bit_mask = BIT64(0), .mode = GPIO_MODE_OUTPUT},
        .default_level = 1,
    };
    config_calls = level_calls = revoke_calls = 0;
    void *handle = NULL;
    config_error = -1;
    assert(periph_gpio_init(&native, sizeof(native), &handle) == -1);
    assert(handle == NULL && output_reservations == 0 && revoke_calls == 0);
    config_error = 0;

    level_error = -1;
    assert(periph_gpio_init(&native, sizeof(native), &handle) == -1);
    assert(handle == NULL && level_calls == 1 && output_reservations == 0);
    level_error = 0;

    native.gpio_config.pin_bit_mask = 0;
    assert(periph_gpio_init(&native, sizeof(native), &handle) == -1);
    assert(handle == NULL);
    native.gpio_config.pin_bit_mask = BIT64(0) | BIT64(2);
    assert(periph_gpio_init(&native, sizeof(native), &handle) == -1);
    assert(handle == NULL);
}

static void test_virtual_pin(periph_gpio_config_t config, gpio_num_t pin)
{
    config_calls = level_calls = revoke_calls = 0;
    void *handle = NULL;
    assert(periph_gpio_init(&config, sizeof(config), &handle) == 0);
    assert(((periph_gpio_handle_t *)handle)->gpio_num == pin);
    assert(periph_gpio_deinit(handle) == 0);
    assert(config_calls == 0 && level_calls == 0 && revoke_calls == 0);
}

int main(void)
{
    test_native_output(2, GPIO_MODE_OUTPUT, 1);
    test_native_output(0, GPIO_MODE_OUTPUT, 0);
    test_native_output(39, GPIO_MODE_OUTPUT, 0);
    test_native_output(2, GPIO_MODE_INPUT_OUTPUT, 1);
    test_native_output(2, GPIO_MODE_OUTPUT_OD, 0);
    test_native_output(2, GPIO_MODE_INPUT_OUTPUT_OD, 1);
    test_existing_reservation();
    test_native_input();
    test_native_errors();

    test_virtual_pin(generated_gpio, 65);

    /* Virtual pins below 64 also delegate their configuration to the expander. */
    periph_gpio_config_t virtual_gpio = generated_gpio;
    virtual_gpio.gpio_config.pin_bit_mask = BIT64(GPIO_NUM_MAX);
    virtual_gpio.gpio_num = GPIO_NUM_MAX;
    test_virtual_pin(virtual_gpio, GPIO_NUM_MAX);

    assert(periph_gpio_deinit(NULL) == 0);
    assert(revoke_calls == 0);
    return 0;
}
