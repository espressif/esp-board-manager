/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 */

#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "driver/i2s_common.h"
#include "driver/i2s_std.h"
#include "esp_board_manager_err.h"
#include "periph_i2s.h"

struct i2s_channel {
    bool  registered;
    bool  initialized;
    bool  enabled;
};

static struct i2s_channel s_tx;
static struct i2s_channel s_rx;
static char s_release_calls[96];
static int s_info_calls;
static esp_err_t s_info_error;
static bool s_fail_rx_init;
static bool s_fail_rx_new;
static bool s_fail_tx_disable;
static i2s_chan_handle_t s_fail_delete;

static void record_release_call(i2s_chan_handle_t channel, const char *operation)
{
    size_t used = strlen(s_release_calls);
    size_t available = sizeof(s_release_calls) - used;
    int written = snprintf(s_release_calls + used, available, "%s%s %s",
                           used == 0 ? "" : ", ", channel == &s_tx ? "TX" : "RX", operation);
    assert(written >= 0 && (size_t)written < available);
}

esp_err_t esp_board_periph_get_config(const char *name, void **config)
{
    (void)name;
    (void)config;
    return ESP_BOARD_ERR_PERIPH_NOT_FOUND;
}

esp_err_t i2s_new_channel(const i2s_chan_config_t *config, i2s_chan_handle_t *tx, i2s_chan_handle_t *rx)
{
    assert(config->id == 0);
    if (tx != NULL) {
        assert(!s_tx.registered);
        s_tx = (struct i2s_channel) {.registered = true};
        *tx = &s_tx;
    }
    if (rx != NULL) {
        if (s_fail_rx_new) {
            return ESP_FAIL;
        }
        assert(!s_rx.registered);
        s_rx = (struct i2s_channel) {.registered = true};
        *rx = &s_rx;
    }
    return ESP_OK;
}

esp_err_t i2s_channel_init_std_mode(i2s_chan_handle_t channel, const i2s_std_config_t *config)
{
    assert(config != NULL && channel->registered && !channel->initialized);
    if (channel == &s_rx && s_fail_rx_init) {
        return ESP_FAIL;
    }
    channel->initialized = true;
    return ESP_OK;
}

esp_err_t i2s_channel_enable(i2s_chan_handle_t channel)
{
    assert(channel->registered && channel->initialized && !channel->enabled);
    channel->enabled = true;
    return ESP_OK;
}

esp_err_t i2s_channel_disable(i2s_chan_handle_t channel)
{
    assert(channel->registered);
    record_release_call(channel, "disable");
    if (!channel->enabled || (channel == &s_tx && s_fail_tx_disable)) {
        return ESP_ERR_INVALID_STATE;
    }
    channel->enabled = false;
    return ESP_OK;
}

esp_err_t i2s_del_channel(i2s_chan_handle_t channel)
{
    assert(channel->registered);
    record_release_call(channel, "delete");
    if (channel->enabled) {
        return ESP_ERR_INVALID_STATE;
    }
    if (channel == s_fail_delete) {
        return ESP_FAIL;
    }
    channel->registered = false;
    return ESP_OK;
}

esp_err_t i2s_channel_get_info(i2s_chan_handle_t channel, i2s_chan_info_t *info)
{
    s_info_calls++;
    if (!channel->registered) {
        return ESP_ERR_NOT_FOUND;
    }
    if (s_info_error != ESP_OK) {
        return s_info_error;
    }
#if HOST_I2S_HAS_IS_ENABLED
    info->is_enabled = channel->enabled;
#else
    (void)info;
#endif  /* HOST_I2S_HAS_IS_ENABLED */
    return ESP_OK;
}

static void *init_channel(i2s_dir_t direction)
{
    periph_i2s_config_t config = {.mode = I2S_COMM_MODE_STD, .direction = direction};
    void *handle = NULL;
    assert(periph_i2s_init(&config, sizeof(config), &handle) == 0);
    assert(handle == (direction == I2S_DIR_TX ? &s_tx : &s_rx));
    return handle;
}

static void assert_release(const char *calls, int num_channels)
{
    assert(strcmp(s_release_calls, calls) == 0);
    assert(s_info_calls == (HOST_I2S_HAS_IS_ENABLED ? num_channels : 0));
}

static void clear_release_calls(void)
{
    s_release_calls[0] = '\0';
    s_info_calls = 0;
}

static void test_external_disable(void)
{
    void *tx = init_channel(I2S_DIR_TX);
    assert(i2s_channel_disable(tx) == ESP_OK);
    s_release_calls[0] = '\0';

    assert(periph_i2s_deinit(tx) == 0);
    const char *calls = HOST_I2S_HAS_IS_ENABLED ? "RX delete, TX delete" : "RX delete, TX disable, TX delete";
    assert_release(calls, 2);
    assert(!s_tx.registered && !s_rx.registered);
}

static void test_active_channel(void)
{
    void *tx = init_channel(I2S_DIR_TX);
    assert(periph_i2s_deinit(tx) == 0);
    assert_release("RX delete, TX disable, TX delete", 2);
    assert(!s_tx.registered && !s_rx.registered);
}

static void test_duplex_ownership(void)
{
    void *tx = init_channel(I2S_DIR_TX);
    void *rx = init_channel(I2S_DIR_RX);
    assert(periph_i2s_deinit(tx) == 0);
    assert_release("", 0);
    assert(s_tx.registered && s_tx.enabled && s_rx.registered && s_rx.enabled);

    assert(periph_i2s_deinit(rx) == 0);
    assert_release("RX disable, TX disable, TX delete, RX delete", 2);
    assert(!s_tx.registered && !s_rx.registered);
}

static void test_channel_not_found(void)
{
    void *tx = init_channel(I2S_DIR_TX);
    assert(i2s_channel_disable(tx) == ESP_OK);
    assert(i2s_del_channel(tx) == ESP_OK);
    s_release_calls[0] = '\0';

    assert(periph_i2s_deinit(tx) == 0);
    assert_release("RX delete", 2);
    assert(!s_tx.registered && !s_rx.registered);

    s_release_calls[0] = '\0';
    s_info_calls = 0;
    test_active_channel();
}

static void test_info_error(void)
{
    s_info_error = ESP_FAIL;
    test_active_channel();
}

static void test_release_failure(i2s_dir_t direction, bool fail_disable, bool keep_tx)
{
    void *tx = keep_tx ? init_channel(I2S_DIR_TX) : NULL;
    void *handle = init_channel(direction);
    s_fail_tx_disable = fail_disable;
    s_fail_delete = fail_disable ? NULL : handle;
    assert(periph_i2s_deinit(handle) == -1);
    if (direction == I2S_DIR_TX) {
        assert_release("RX delete, TX disable, TX delete", 2);
        assert(!s_rx.registered && s_tx.registered && s_tx.enabled == fail_disable);
    } else if (keep_tx) {
        assert_release("RX disable, RX delete", 1);
        assert(s_tx.registered && s_tx.enabled && s_rx.registered && !s_rx.enabled);
    } else {
        assert_release(fail_disable ? "RX disable, TX disable, TX delete" : "RX disable, TX disable, TX delete, RX delete", 2);
        assert(s_rx.registered && !s_rx.enabled && s_tx.registered == fail_disable);
    }

    s_fail_tx_disable = false;
    s_fail_delete = NULL;
    clear_release_calls();
    periph_i2s_config_t config = {.mode = I2S_COMM_MODE_STD, .direction = direction == I2S_DIR_TX ? I2S_DIR_RX : I2S_DIR_TX};
    void *other = NULL;
    assert(periph_i2s_init(&config, sizeof(config), &other) != 0 && other == NULL);
    config.direction = direction;
    assert(periph_i2s_init(&config, sizeof(config), &other) != 0 && other == NULL);
    assert(periph_i2s_deinit(handle) != 0);
    if (tx) {
        assert(periph_i2s_deinit(tx) != 0);
    }
    assert_release("", 0);
}

static void test_init_rollback(void)
{
    periph_i2s_config_t config = {.mode = I2S_COMM_MODE_STD, .direction = I2S_DIR_RX};
    void *handle = NULL;
    s_fail_rx_init = true;

    assert(periph_i2s_init(&config, sizeof(config), &handle) == -1);
    assert(handle == NULL && !s_tx.registered && !s_rx.registered);
    assert_release("RX delete, TX disable, TX delete", 2);

    s_fail_rx_init = false;
    s_release_calls[0] = '\0';
    s_info_calls = 0;
    test_duplex_ownership();
}

static void test_init_rollback_failure(bool keep_tx)
{
    void *tx = keep_tx ? init_channel(I2S_DIR_TX) : NULL;
    periph_i2s_config_t config = {.mode = I2S_COMM_MODE_STD, .direction = I2S_DIR_RX};
    void *retained = NULL;
    s_fail_rx_init = true;
    s_fail_tx_disable = !keep_tx;
    s_fail_delete = keep_tx ? &s_rx : NULL;
    assert(periph_i2s_init(&config, sizeof(config), &retained) != 0);
    assert(retained != NULL && retained != tx && s_tx.registered && s_tx.enabled && s_rx.registered == keep_tx);
    assert_release(keep_tx ? "RX delete" : "RX delete, TX disable, TX delete", keep_tx ? 1 : 2);

    s_fail_rx_init = false;
    s_fail_tx_disable = false;
    s_fail_delete = NULL;
    clear_release_calls();
    void *other = NULL;
    assert(periph_i2s_init(&config, sizeof(config), &other) != 0 && other == NULL);
    config.direction = I2S_DIR_TX;
    assert(periph_i2s_init(&config, sizeof(config), &other) != 0 && other == NULL);
    if (tx) {
        assert(periph_i2s_deinit(tx) != 0);
    }
    assert_release("", 0);
}

static void test_init_rollback_preserves_tx(void)
{
    void *tx = init_channel(I2S_DIR_TX);
    periph_i2s_config_t config = {.mode = I2S_COMM_MODE_STD, .direction = I2S_DIR_RX};
    void *handle = NULL;
    s_fail_rx_init = true;
    assert(periph_i2s_init(&config, sizeof(config), &handle) == -1);
    assert(handle == NULL && s_tx.registered && s_tx.enabled && !s_rx.registered);
    assert_release("RX delete", 1);

    s_fail_rx_init = false;
    clear_release_calls();
    void *rx = init_channel(I2S_DIR_RX);
    assert(periph_i2s_deinit(rx) == 0);
    assert_release("RX disable, RX delete", 1);
    assert(s_tx.registered && s_tx.enabled);

    clear_release_calls();
    assert(periph_i2s_deinit(tx) == 0);
    assert_release("TX disable, TX delete", 1);
    assert(!s_tx.registered && !s_rx.registered);
}

static void test_partial_allocation(bool fail_delete)
{
    periph_i2s_config_t config = {.mode = I2S_COMM_MODE_STD, .direction = I2S_DIR_RX};
    void *handle = NULL;
    s_fail_rx_new = true;
    s_fail_delete = fail_delete ? &s_tx : NULL;
    assert(periph_i2s_init(&config, sizeof(config), &handle) == -1);
    assert((handle != NULL) == fail_delete && s_tx.registered == fail_delete && !s_rx.registered);
    assert_release("TX delete", 1);

    s_fail_rx_new = false;
    s_fail_delete = NULL;
    clear_release_calls();
    if (fail_delete) {
        void *other = NULL;
        assert(periph_i2s_init(&config, sizeof(config), &other) != 0 && other == NULL);
        assert_release("", 0);
    } else {
        test_duplex_ownership();
    }
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    const char *test = argv[1];
    if (strcmp(test, "external-disable") == 0) {
        test_external_disable();
    } else if (strcmp(test, "active-channel") == 0) {
        test_active_channel();
    } else if (strcmp(test, "duplex-ownership") == 0) {
        test_duplex_ownership();
    } else if (strcmp(test, "channel-not-found") == 0) {
        test_channel_not_found();
    } else if (strcmp(test, "info-error") == 0) {
        test_info_error();
    } else if (strcmp(test, "tx-disable-failure") == 0) {
        test_release_failure(I2S_DIR_TX, true, false);
    } else if (strcmp(test, "rx-clock-failure") == 0) {
        test_release_failure(I2S_DIR_RX, true, false);
    } else if (strcmp(test, "tx-delete-failure") == 0) {
        test_release_failure(I2S_DIR_TX, false, false);
    } else if (strcmp(test, "rx-delete-failure") == 0) {
        test_release_failure(I2S_DIR_RX, false, false);
    } else if (strcmp(test, "rx-failure-with-tx") == 0) {
        test_release_failure(I2S_DIR_RX, false, true);
    } else if (strcmp(test, "init-rollback") == 0) {
        test_init_rollback();
    } else if (strcmp(test, "init-rollback-failure") == 0) {
        test_init_rollback_failure(false);
    } else if (strcmp(test, "init-rollback-failure-with-tx") == 0) {
        test_init_rollback_failure(true);
    } else if (strcmp(test, "init-rollback-preserves-tx") == 0) {
        test_init_rollback_preserves_tx();
    } else if (strcmp(test, "partial-allocation") == 0) {
        test_partial_allocation(false);
    } else if (strcmp(test, "partial-allocation-failure") == 0) {
        test_partial_allocation(true);
    } else {
        assert(false);
    }
    return 0;
}
