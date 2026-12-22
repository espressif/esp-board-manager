/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
#include "freertos/FreeRTOS.h"
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */
#include "driver/gpio.h"
#include "driver/i2s_common.h"
#include "dev_audio_codec.h"
#include "esp_board_device.h"
#include "esp_board_periph.h"
#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
#include "periph_gpio.h"
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */
#include "periph_i2c_internal.h"
#include "periph_i2s.h"

enum {
    PA_GPIO        = 4,
    RESET_GPIO     = 5,
    UNMANAGED_GPIO = 6,
    AUX_GPIO       = 7,
    VIRTUAL_GPIO   = 65,
    I2S_OUT_SIGNAL = 8,
};

typedef int (*gpio_setup_fn_t)(int16_t gpio, audio_gpio_dir_t dir, audio_gpio_mode_t mode);

typedef struct {
    dev_audio_codec_config_t  config;
    void                     *handle;
} host_device_t;

typedef struct {
    const char *name;
    void       *handle;
    void       *config;
    unsigned    refs;
} host_periph_t;

struct audio_codec_if_t {
    const audio_codec_gpio_if_t *gpio_if;
    int16_t                      pa_pin;
    int16_t                      reset_pin;
    int (*close)(const audio_codec_if_t *codec);
};

struct i2s_channel {
    int  port;
};

static struct i2s_channel s_i2s_channel;
static int s_i2c_bus;
static periph_i2s_config_t s_i2s_config = {
    .direction            = I2S_DIR_TX,
    .mode                 = I2S_COMM_MODE_STD,
    .i2s_cfg.std.gpio_cfg = {.ws = 1, .bclk = 2, .dout = 3},
};
#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
static periph_gpio_handle_t s_pa_gpio = {.gpio_num = PA_GPIO};
static periph_gpio_handle_t s_reset_gpio = {.gpio_num = RESET_GPIO};
static periph_gpio_config_t s_pa_config = {.gpio_config.mode = GPIO_MODE_OUTPUT};
static periph_gpio_config_t s_reset_config = {.gpio_config.mode = GPIO_MODE_INPUT_OUTPUT};
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */

static host_periph_t s_peripherals[] = {
    {.name = "i2s", .handle = &s_i2s_channel, .config = &s_i2s_config},
    {.name = "i2c", .handle = &s_i2c_bus},
#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
    {.name = "pa", .handle = &s_pa_gpio, .config = &s_pa_config},
    {.name = "reset", .handle = &s_reset_gpio, .config = &s_reset_config},
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */
};
static host_device_t s_devices[2];
static unsigned s_live_codec_objects;
static unsigned s_default_gpio_deletes;
static bool s_gpio_mux_held;
static bool s_fail_i2s_delete;
static bool s_fail_i2c_unref;
static bool s_fail_codec_new;
static bool s_fail_device_new;
static esp_err_t s_aux_reset_result;
static esp_err_t s_config_lookup_result;
static gpio_setup_fn_t s_last_codec_setup;
static unsigned s_fallback_calls;
static int16_t s_fallback_gpio;
static audio_gpio_dir_t s_fallback_dir;
static audio_gpio_mode_t s_fallback_mode;
static unsigned s_pull_calls;
static gpio_num_t s_pull_gpio;
static gpio_pull_mode_t s_pull_mode;
static esp_err_t s_pull_result;
#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
static bool s_setup_on_create;
static bool s_setup_on_close;
static unsigned s_close_calls;
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */

static host_periph_t *find_periph(const char *name)
{
    for (size_t i = 0; i < sizeof(s_peripherals) / sizeof(s_peripherals[0]); i++) {
        if (strcmp(name, s_peripherals[i].name) == 0) {
            return &s_peripherals[i];
        }
    }
    assert(false);
    return NULL;
}

static void *new_codec_object(size_t size)
{
    void *object = calloc(1, size);
    assert(object != NULL);
    s_live_codec_objects++;
    return object;
}

static void delete_codec_object(const void *object)
{
    assert(object != NULL && s_live_codec_objects > 0);
    free((void *)object);
    s_live_codec_objects--;
}

static int fallback_setup(int16_t gpio, audio_gpio_dir_t dir, audio_gpio_mode_t mode)
{
    assert(!s_gpio_mux_held);
    s_fallback_calls++;
    s_fallback_gpio = gpio;
    s_fallback_dir = dir;
    s_fallback_mode = mode;
    return ESP_CODEC_DEV_INVALID_ARG;
}

static int fallback_set(int16_t gpio, bool high)
{
    assert(gpio == UNMANAGED_GPIO && high);
    return ESP_CODEC_DEV_OK;
}

static const audio_codec_gpio_if_t s_default_gpio_if = {
    .setup = fallback_setup,
    .set   = fallback_set,
};

static void expect_fallback(gpio_setup_fn_t setup, int16_t gpio, audio_gpio_dir_t dir, audio_gpio_mode_t mode)
{
    unsigned fallback_calls = s_fallback_calls;
    unsigned pull_calls = s_pull_calls;
    assert(setup != NULL && setup(gpio, dir, mode) == ESP_CODEC_DEV_INVALID_ARG);
    assert(s_fallback_calls == fallback_calls + 1 && s_pull_calls == pull_calls);
    assert(s_fallback_gpio == gpio && s_fallback_dir == dir && s_fallback_mode == mode);
}

#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
static void expect_managed_float(gpio_setup_fn_t setup, int16_t gpio)
{
    unsigned fallback_calls = s_fallback_calls;
    unsigned pull_calls = s_pull_calls;
    assert(setup != NULL && setup(gpio, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT) == ESP_CODEC_DEV_OK);
    assert(s_fallback_calls == fallback_calls && s_pull_calls == pull_calls);
}

static int close_codec(const audio_codec_if_t *codec)
{
    s_close_calls++;
    expect_managed_float(codec->gpio_if->setup, codec->pa_pin);
    expect_managed_float(codec->gpio_if->setup, codec->reset_pin);
    return ESP_CODEC_DEV_OK;
}

void portENTER_CRITICAL(portMUX_TYPE *mux)
{
    assert(mux != NULL && !s_gpio_mux_held);
    s_gpio_mux_held = true;
}

void portEXIT_CRITICAL(portMUX_TYPE *mux)
{
    assert(mux != NULL && s_gpio_mux_held);
    s_gpio_mux_held = false;
}
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */

esp_err_t gpio_set_pull_mode(gpio_num_t gpio, gpio_pull_mode_t pull)
{
    assert(!s_gpio_mux_held);
    s_pull_calls++;
    s_pull_gpio = gpio;
    s_pull_mode = pull;
    return s_pull_result;
}

esp_err_t gpio_reset_pin(gpio_num_t gpio)
{
    assert(!s_gpio_mux_held && gpio == AUX_GPIO);
    return s_aux_reset_result;
}

esp_err_t gpio_set_direction(gpio_num_t gpio, gpio_mode_t mode)
{
    assert(gpio == AUX_GPIO && mode == GPIO_MODE_OUTPUT);
    return ESP_OK;
}

esp_err_t gpio_set_drive_capability(gpio_num_t gpio, gpio_drive_cap_t cap)
{
    assert(gpio == AUX_GPIO && cap == GPIO_DRIVE_CAP_0);
    return ESP_OK;
}

void esp_rom_gpio_connect_out_signal(uint32_t gpio, uint32_t signal, bool out_inv, bool oen_inv)
{
    assert(gpio == AUX_GPIO && signal == I2S_OUT_SIGNAL && !out_inv && !oen_inv);
}

esp_err_t i2s_channel_get_info(i2s_chan_handle_t channel, i2s_chan_info_t *info)
{
    assert(channel == &s_i2s_channel);
    info->pair_chan = NULL;
    return ESP_OK;
}

esp_err_t periph_i2s_get_data_out_signal(const char *name, int line, int *sig_idx)
{
    assert(strcmp(name, "i2s") == 0 && line == 0);
    *sig_idx = I2S_OUT_SIGNAL;
    return ESP_OK;
}

esp_err_t periph_i2c_set_effective_addr_internal(const char *i2c_name, const char *device_name, uint16_t addr)
{
    assert(strcmp(i2c_name, "i2c") == 0 && strcmp(device_name, "audio") == 0 && addr == 0x30);
    return ESP_OK;
}

esp_err_t periph_i2c_clear_effective_addr_internal(const char *device_name)
{
    assert(strcmp(device_name, "audio") == 0);
    return ESP_OK;
}

esp_err_t esp_board_periph_ref_handle(const char *name, void **handle)
{
    host_periph_t *periph = find_periph(name);
    periph->refs++;
    *handle = periph->handle;
    return ESP_OK;
}

esp_err_t esp_board_periph_unref_handle(const char *name)
{
    assert(!s_gpio_mux_held);
    host_periph_t *periph = find_periph(name);
    assert(periph->refs > 0);
    if (s_fail_i2s_delete && periph->refs == 1 && strcmp(name, "i2s") == 0) {
        return ESP_FAIL;
    }
    if (s_fail_i2c_unref && periph->refs == 1 && strcmp(name, "i2c") == 0) {
        return ESP_FAIL;
    }
    periph->refs--;
    return ESP_OK;
}

esp_err_t esp_board_periph_get_config(const char *name, void **config)
{
    assert(!s_gpio_mux_held);
    host_periph_t *periph = find_periph(name);
    assert(periph->refs > 0);
    *config = periph->config;
    return ESP_OK;
}

esp_err_t esp_board_device_get_config_by_handle(void *handle, void **config)
{
    if (s_config_lookup_result != ESP_OK) {
        return s_config_lookup_result;
    }
    for (size_t i = 0; i < sizeof(s_devices) / sizeof(s_devices[0]); i++) {
        if (s_devices[i].handle == handle) {
            *config = &s_devices[i].config;
            return ESP_OK;
        }
    }
    return ESP_ERR_NOT_FOUND;
}

const audio_codec_data_if_t *audio_codec_new_i2s_data(audio_codec_i2s_cfg_t *cfg)
{
    assert(cfg->tx_handle == &s_i2s_channel);
    return new_codec_object(1);
}

const audio_codec_ctrl_if_t *audio_codec_new_i2c_ctrl(audio_codec_i2c_cfg_t *cfg)
{
    assert(cfg->bus_handle == &s_i2c_bus);
    return new_codec_object(1);
}

const audio_codec_gpio_if_t *audio_codec_new_gpio(void)
{
    return &s_default_gpio_if;
}

const audio_codec_if_t *audio_codec_new(const char *name, const void *config, int cfg_size)
{
    assert(strcmp(name, "es8311") == 0 && cfg_size == sizeof(audio_codec_cfg_t));
    const audio_codec_cfg_t *cfg = config;
    assert(cfg->ctrl_if != NULL && cfg->gpio_if != NULL);
    s_last_codec_setup = cfg->gpio_if->setup;
#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
    if (s_setup_on_create) {
        expect_managed_float(s_last_codec_setup, cfg->pa_cfg.pa_pin);
        expect_managed_float(s_last_codec_setup, cfg->reset_cfg.reset_pin);
    }
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */
    if (s_fail_codec_new) {
        return NULL;
    }
    audio_codec_if_t *codec = new_codec_object(sizeof(*codec));
    codec->gpio_if = cfg->gpio_if;
    codec->pa_pin = cfg->pa_cfg.pa_pin;
    codec->reset_pin = cfg->reset_cfg.reset_pin;
#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
    codec->close = s_setup_on_close ? close_codec : NULL;
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */
    return codec;
}

esp_codec_dev_handle_t esp_codec_dev_new(esp_codec_dev_cfg_t *cfg)
{
    int expected = ESP_CODEC_DEV_TYPE_OUT | (s_devices[0].config.adc_enabled ? ESP_CODEC_DEV_TYPE_IN : 0);
    assert((int)cfg->dev_type == expected && cfg->codec_if != NULL && cfg->data_if != NULL);
    return s_fail_device_new ? NULL : new_codec_object(1);
}

void esp_codec_dev_delete(esp_codec_dev_handle_t codec)
{
    delete_codec_object(codec);
}

int audio_codec_delete_data_if(const audio_codec_data_if_t *data_if)
{
    delete_codec_object(data_if);
    return ESP_CODEC_DEV_OK;
}

int audio_codec_delete_ctrl_if(const audio_codec_ctrl_if_t *ctrl_if)
{
    delete_codec_object(ctrl_if);
    return ESP_CODEC_DEV_OK;
}

int audio_codec_delete_gpio_if(const audio_codec_gpio_if_t *gpio_if)
{
    if (gpio_if == &s_default_gpio_if) {
        s_default_gpio_deletes++;
    } else {
        free((void *)gpio_if);
    }
    return ESP_CODEC_DEV_OK;
}

int audio_codec_delete_codec_if(const audio_codec_if_t *codec_if)
{
    int ret = codec_if->close != NULL ? codec_if->close(codec_if) : ESP_CODEC_DEV_OK;
    delete_codec_object(codec_if);
    return ret;
}

static dev_audio_codec_handles_t *init_codec(host_device_t *device)
{
    assert(dev_audio_codec_init(&device->config, sizeof(device->config), &device->handle) == 0);
    dev_audio_codec_handles_t *handles = device->handle;
    assert(handles != NULL && handles->codec_dev != NULL && handles->gpio_if != NULL);
    return handles;
}

static void deinit_codec(host_device_t *device)
{
    assert(dev_audio_codec_deinit(device->handle) == 0);
    device->handle = NULL;
}

static void test_i2s_release_retry(bool duplex)
{
    host_device_t *device = &s_devices[0];
    device->config.adc_enabled = duplex;
    dev_audio_codec_handles_t *handles = init_codec(device);
    assert(find_periph("i2s")->refs == (duplex ? 2U : 1U));
    s_fail_i2s_delete = true;
    assert(dev_audio_codec_deinit(handles) == ESP_FAIL);
    assert(handles->codec_dev == NULL && handles->data_if == NULL && !s_live_codec_objects);
    assert(find_periph("i2s")->refs == 1 && find_periph("i2c")->refs == 1);
    s_fail_i2s_delete = false;
    deinit_codec(device);
}

static void test_i2s_rollback_failure(void)
{
    host_device_t *device = &s_devices[0];
    s_fail_i2s_delete = true;
    s_fail_device_new = true;
    assert(dev_audio_codec_init(&device->config, sizeof(device->config), &device->handle) == -1);
    assert(device->handle != NULL && !s_live_codec_objects);
    assert(find_periph("i2s")->refs == 1 && find_periph("i2c")->refs == 0);
    /* The manager keeps this failed instance until restart. Dispose of the test fixture. */
    free(device->handle);
    device->handle = NULL;
    find_periph("i2s")->refs = 0;
}

static void test_i2c_rollback_failure(void)
{
    host_device_t *device = &s_devices[0];
    s_fail_i2c_unref = true;
    s_fail_device_new = true;
    assert(dev_audio_codec_init(&device->config, sizeof(device->config), &device->handle) == -1);
    assert(device->handle != NULL && !s_live_codec_objects);
    assert(find_periph("i2s")->refs == 0 && find_periph("i2c")->refs == 1);
    /* The manager keeps this failed instance until restart. Dispose of the test fixture. */
    free(device->handle);
    device->handle = NULL;
    find_periph("i2c")->refs = 0;
}

static void test_basic(void)
{
    dev_audio_codec_handles_t *handles = init_codec(&s_devices[0]);
#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
    assert(handles->gpio_if != &s_default_gpio_if && s_default_gpio_deletes == 1);
#else
    assert(handles->gpio_if == &s_default_gpio_if && s_default_gpio_deletes == 0);
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */
    assert(handles->gpio_if->set == fallback_set);
    expect_fallback(handles->gpio_if->setup, UNMANAGED_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
    deinit_codec(&s_devices[0]);
    assert(s_default_gpio_deletes == 1);
}

#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
static void bind_gpio_peripherals(dev_audio_codec_config_t *cfg)
{
    cfg->pa_peripheral = (board_codec_gpio_ref_t) {.name = "pa", .port = s_pa_gpio.gpio_num};
    cfg->codec_pa_cfg.pa_pin = s_pa_gpio.gpio_num;
    cfg->reset_peripheral = (board_codec_gpio_ref_t) {.name = "reset", .port = s_reset_gpio.gpio_num};
    cfg->codec_reset_cfg.reset_pin = s_reset_gpio.gpio_num;
}

static void test_managed_output(void)
{
    bind_gpio_peripherals(&s_devices[0].config);
    s_setup_on_create = true;
    dev_audio_codec_handles_t *handles = init_codec(&s_devices[0]);
    gpio_setup_fn_t setup = handles->gpio_if->setup;
    expect_managed_float(setup, PA_GPIO);
    expect_managed_float(setup, RESET_GPIO);
    expect_fallback(setup, RESET_GPIO, AUDIO_GPIO_DIR_IN, AUDIO_GPIO_MODE_PULL_UP);
    deinit_codec(&s_devices[0]);
}

static void expect_pull(gpio_setup_fn_t setup, int16_t gpio, audio_gpio_mode_t mode, gpio_pull_mode_t expected_pull,
                        int expected_result)
{
    unsigned pull_calls = s_pull_calls;
    assert(setup(gpio, AUDIO_GPIO_DIR_OUT, mode) == expected_result);
    assert(s_fallback_calls == 0 && s_pull_calls == pull_calls + 1);
    assert(s_pull_gpio == gpio && s_pull_mode == expected_pull);
}

static void test_explicit_pulls(void)
{
    s_pa_config.gpio_config.mode = GPIO_MODE_OUTPUT_OD;
    s_reset_config.gpio_config.mode = GPIO_MODE_INPUT_OUTPUT_OD;
    bind_gpio_peripherals(&s_devices[0].config);
    gpio_setup_fn_t setup = init_codec(&s_devices[0])->gpio_if->setup;
    expect_pull(setup, PA_GPIO, AUDIO_GPIO_MODE_PULL_UP, GPIO_PULLUP_ONLY, ESP_CODEC_DEV_OK);
    expect_pull(setup, RESET_GPIO, AUDIO_GPIO_MODE_PULL_DOWN, GPIO_PULLDOWN_ONLY, ESP_CODEC_DEV_OK);
    expect_pull(setup, PA_GPIO, AUDIO_GPIO_MODE_PULL_UP | AUDIO_GPIO_MODE_PULL_DOWN,
                GPIO_PULLUP_PULLDOWN, ESP_CODEC_DEV_OK);
    s_pull_result = ESP_FAIL;
    expect_pull(setup, RESET_GPIO, AUDIO_GPIO_MODE_PULL_UP, GPIO_PULLUP_ONLY, ESP_CODEC_DEV_DRV_ERR);
    deinit_codec(&s_devices[0]);
}

static void test_fallbacks(void)
{
    s_pa_config.gpio_config.mode = GPIO_MODE_INPUT;
    s_reset_gpio.gpio_num = VIRTUAL_GPIO;
    bind_gpio_peripherals(&s_devices[0].config);
    gpio_setup_fn_t setup = init_codec(&s_devices[0])->gpio_if->setup;
    expect_fallback(setup, PA_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
    expect_fallback(setup, VIRTUAL_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
    expect_fallback(setup, UNMANAGED_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
    deinit_codec(&s_devices[0]);
}

static gpio_setup_fn_t init_shared_reset_codecs(void)
{
    bind_gpio_peripherals(&s_devices[0].config);
    s_devices[1].config.reset_peripheral = s_devices[0].config.reset_peripheral;
    s_devices[1].config.codec_reset_cfg = s_devices[0].config.codec_reset_cfg;
    init_codec(&s_devices[0]);
    gpio_setup_fn_t setup = init_codec(&s_devices[1])->gpio_if->setup;
    assert(find_periph("reset")->refs == 2);
    expect_managed_float(setup, RESET_GPIO);
    return setup;
}

static void test_shared_reset(void)
{
    gpio_setup_fn_t setup = init_shared_reset_codecs();
    deinit_codec(&s_devices[0]);
    assert(find_periph("reset")->refs == 1);
    expect_managed_float(setup, RESET_GPIO);
    deinit_codec(&s_devices[1]);
    assert(find_periph("reset")->refs == 0);
    expect_fallback(setup, RESET_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
}

static void test_close(void)
{
    bind_gpio_peripherals(&s_devices[0].config);
    s_setup_on_close = true;
    gpio_setup_fn_t setup = init_codec(&s_devices[0])->gpio_if->setup;
    deinit_codec(&s_devices[0]);
    assert(s_close_calls == 1);
    expect_fallback(setup, PA_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
    expect_fallback(setup, RESET_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
}

static void test_init_rollback(bool fail_codec_new)
{
    host_device_t *device = &s_devices[0];
    bind_gpio_peripherals(&device->config);
    s_fail_codec_new = fail_codec_new;
    s_fail_device_new = !fail_codec_new;
    s_setup_on_create = true;
    s_setup_on_close = true;
    assert(dev_audio_codec_init(&device->config, sizeof(device->config), &device->handle) == -1);
    assert(device->handle == NULL && s_close_calls == (fail_codec_new ? 0U : 1U));
    expect_fallback(s_last_codec_setup, PA_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
    expect_fallback(s_last_codec_setup, RESET_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
}

static void test_deinit_retry(void)
{
    s_devices[0].config.i2s_cfg.tx_aux_out_io = AUX_GPIO;
    gpio_setup_fn_t setup = init_shared_reset_codecs();
    dev_audio_codec_handles_t *handles = s_devices[0].handle;
    assert(handles->tx_aux_out_io == AUX_GPIO);

    s_aux_reset_result = ESP_FAIL;
    assert(dev_audio_codec_deinit(handles) == ESP_FAIL);
    assert(handles->tx_aux_out_io == AUX_GPIO);
    assert(handles->codec_dev == NULL && handles->codec_if == NULL);
    assert(handles->ctrl_if == NULL && handles->gpio_if == NULL && handles->data_if == NULL);
    assert(find_periph("reset")->refs == 2);
    expect_managed_float(setup, PA_GPIO);
    unsigned live_codec_objects = s_live_codec_objects;

    s_aux_reset_result = ESP_OK;
    s_config_lookup_result = ESP_ERR_NOT_FOUND;
    assert(dev_audio_codec_deinit(handles) == ESP_ERR_NOT_FOUND);
    assert(handles->tx_aux_out_io == -1 && s_live_codec_objects == live_codec_objects);
    assert(find_periph("reset")->refs == 2);
    expect_managed_float(setup, PA_GPIO);

    s_config_lookup_result = ESP_OK;
    deinit_codec(&s_devices[0]);
    assert(find_periph("reset")->refs == 1);
    expect_fallback(setup, PA_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
    expect_managed_float(setup, RESET_GPIO);
    deinit_codec(&s_devices[1]);
    expect_fallback(setup, RESET_GPIO, AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_MODE_FLOAT);
}
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */

int main(int argc, char **argv)
{
    assert(argc == 2);
    for (size_t i = 0; i < sizeof(s_devices) / sizeof(s_devices[0]); i++) {
        s_devices[i].config = (dev_audio_codec_config_t) {
            .name = "audio",
            .chip = "es8311",
            .data_if_type = DEV_AUDIO_CODEC_DATA_IF_TYPE_I2S,
            .dac_enabled = true,
            .i2s_cfg = {.name = "i2s", .tx_aux_out_io = -1},
            .i2c_cfg = {.name = "i2c", .address = 0x30, .frequency = 400000},
            .codec_pa_cfg.pa_pin = UNMANAGED_GPIO,
            .codec_reset_cfg.reset_pin = -1,
        };
    }

    const char *test = argv[1];
    if (strcmp(test, "basic") == 0) {
        test_basic();
    } else if (strcmp(test, "i2s-release") == 0 || strcmp(test, "i2s-duplex-release") == 0) {
        test_i2s_release_retry(strcmp(test, "i2s-duplex-release") == 0);
    } else if (strcmp(test, "i2s-rollback") == 0) {
        test_i2s_rollback_failure();
    } else if (strcmp(test, "i2c-rollback") == 0) {
        test_i2c_rollback_failure();
#ifdef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
    } else if (strcmp(test, "managed-output") == 0) {
        test_managed_output();
    } else if (strcmp(test, "explicit-pulls") == 0) {
        test_explicit_pulls();
    } else if (strcmp(test, "fallbacks") == 0) {
        test_fallbacks();
    } else if (strcmp(test, "shared-reset") == 0) {
        test_shared_reset();
    } else if (strcmp(test, "close") == 0) {
        test_close();
    } else if (strcmp(test, "codec-new-fails") == 0 || strcmp(test, "device-new-fails") == 0) {
        test_init_rollback(strcmp(test, "codec-new-fails") == 0);
    } else if (strcmp(test, "deinit-retry") == 0) {
        test_deinit_retry();
#endif  /* CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT */
    } else {
        assert(false);
    }

    assert(!s_gpio_mux_held && s_live_codec_objects == 0);
    for (size_t i = 0; i < sizeof(s_peripherals) / sizeof(s_peripherals[0]); i++) {
        assert(s_peripherals[i].refs == 0);
    }
    return 0;
}
