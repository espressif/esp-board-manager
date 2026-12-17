# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT

"""Exercise audio codec GPIO setup and peripheral lifetime through BMGR."""

import os
import shutil
import subprocess

import pytest


HEADERS = {
    'sdkconfig.h': '#pragma once\n',
    'soc/soc_caps.h': '#pragma once\n#define SOC_ADC_SUPPORTED 0\n',
    'esp_adc/adc_continuous.h': '#pragma once\n',
    'driver/i2c_master.h': '#pragma once\n',
    'esp_idf_version.h': '''#pragma once
#define ESP_IDF_VERSION_VAL(major, minor, patch) (((major) << 16) | ((minor) << 8) | (patch))
#define ESP_IDF_VERSION ESP_IDF_VERSION_VAL(6, 1, 1)
''',
    'esp_check.h': r'''#pragma once
#include "host_idf_stubs.h"
#define ESP_RETURN_ON_ERROR(expr, tag, message) do { \
    esp_err_t err = (expr); \
    if (err != ESP_OK) { \
        ESP_LOGE(tag, "%s", message); \
        return err; \
    } \
} while (0)
''',
    'freertos/FreeRTOS.h': '''#pragma once
#ifndef CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT
#error Audio codec must not include FreeRTOS with the GPIO peripheral disabled
#endif
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
void portENTER_CRITICAL(portMUX_TYPE *mux);
void portEXIT_CRITICAL(portMUX_TYPE *mux);
''',
    'driver/gpio.h': '''#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#define GPIO_NUM_MAX 48
typedef int gpio_num_t;
typedef enum {
    GPIO_MODE_INPUT = 1,
    GPIO_MODE_OUTPUT = 2,
    GPIO_MODE_OUTPUT_OD = 6,
    GPIO_MODE_INPUT_OUTPUT_OD = 7,
    GPIO_MODE_INPUT_OUTPUT = 3,
} gpio_mode_t;
typedef enum {
    GPIO_PULLUP_ONLY, GPIO_PULLDOWN_ONLY, GPIO_PULLUP_PULLDOWN, GPIO_FLOATING,
} gpio_pull_mode_t;
typedef struct {
    uint64_t pin_bit_mask;
    gpio_mode_t mode;
} gpio_config_t;
typedef enum { GPIO_DRIVE_CAP_0 } gpio_drive_cap_t;
esp_err_t gpio_set_pull_mode(gpio_num_t gpio, gpio_pull_mode_t pull);
esp_err_t gpio_reset_pin(gpio_num_t gpio);
esp_err_t gpio_set_direction(gpio_num_t gpio, gpio_mode_t mode);
esp_err_t gpio_set_drive_capability(gpio_num_t gpio, gpio_drive_cap_t cap);
void esp_rom_gpio_connect_out_signal(uint32_t gpio, uint32_t signal, bool out_inv, bool oen_inv);
''',
    'driver/i2s_types.h': '''#pragma once
typedef struct i2s_channel *i2s_chan_handle_t;
typedef enum { I2S_ROLE_MASTER, I2S_ROLE_SLAVE } i2s_role_t;
typedef enum { I2S_COMM_MODE_STD, I2S_COMM_MODE_PDM, I2S_COMM_MODE_TDM } i2s_comm_mode_t;
typedef enum { I2S_DIR_RX = 1, I2S_DIR_TX = 2 } i2s_dir_t;
''',
    'driver/i2s_common.h': '''#pragma once
#include "driver/i2s_types.h"
#include "esp_err.h"
typedef struct { i2s_chan_handle_t pair_chan; } i2s_chan_info_t;
esp_err_t i2s_channel_get_info(i2s_chan_handle_t channel, i2s_chan_info_t *info);
''',
    'driver/i2s_std.h': '''#pragma once
typedef struct { struct { int ws, bclk, dout; } gpio_cfg; } i2s_std_config_t;
''',
    'driver/i2s_pdm.h': '#pragma once\n',
    'driver/i2s_tdm.h': '#pragma once\n',
    'hal/i2s_ll.h': '#pragma once\n',
    'esp_codec_dev.h': '''#pragma once
#include "esp_err.h"
typedef struct audio_codec_if_t audio_codec_if_t;
typedef struct audio_codec_ctrl_if_t audio_codec_ctrl_if_t;
typedef struct audio_codec_data_if_t audio_codec_data_if_t;
typedef enum {
    ESP_CODEC_DEV_TYPE_NONE, ESP_CODEC_DEV_TYPE_IN = 1, ESP_CODEC_DEV_TYPE_OUT = 2,
} esp_codec_dev_type_t;
typedef struct {
    esp_codec_dev_type_t dev_type;
    const audio_codec_if_t *codec_if;
    const audio_codec_data_if_t *data_if;
} esp_codec_dev_cfg_t;
typedef void *esp_codec_dev_handle_t;
#define ESP_CODEC_DEV_OK ESP_OK
#define ESP_CODEC_DEV_DRV_ERR ESP_FAIL
#define ESP_CODEC_DEV_INVALID_ARG ESP_ERR_INVALID_ARG
esp_codec_dev_handle_t esp_codec_dev_new(esp_codec_dev_cfg_t *cfg);
void esp_codec_dev_delete(esp_codec_dev_handle_t codec);
''',
    'esp_codec_dev_defaults.h': '''#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_codec_dev.h"
typedef enum {
    AUDIO_GPIO_MODE_FLOAT, AUDIO_GPIO_MODE_PULL_UP = 1, AUDIO_GPIO_MODE_PULL_DOWN = 2,
} audio_gpio_mode_t;
typedef enum { AUDIO_GPIO_DIR_OUT, AUDIO_GPIO_DIR_IN } audio_gpio_dir_t;
typedef struct {
    int (*setup)(int16_t gpio, audio_gpio_dir_t dir, audio_gpio_mode_t mode);
    int (*set)(int16_t gpio, bool high);
    bool (*get)(int16_t gpio);
    int (*add_isr)(int16_t gpio, void (*isr)(void *), void *arg);
    int (*remove_isr)(int16_t gpio);
} audio_codec_gpio_if_t;
typedef struct { uint8_t addr; void *bus_handle; uint32_t clock_speed_hz; } audio_codec_i2c_cfg_t;
typedef struct { uint8_t port; void *rx_handle; void *tx_handle; int clk_src; } audio_codec_i2s_cfg_t;
typedef struct { int unused; } audio_hw_sys_cfg_t;
typedef struct { int unused; } audio_hw_adc_cfg_t;
typedef struct { int unused; } audio_hw_dac_cfg_t;
typedef struct { int16_t pa_pin; } audio_hw_pa_cfg_t;
typedef struct { int16_t reset_pin; } audio_hw_reset_cfg_t;
typedef struct { int unused; } audio_hw_int_cfg_t;
typedef struct {
    const audio_codec_ctrl_if_t *ctrl_if;
    const audio_codec_gpio_if_t *gpio_if;
    audio_hw_sys_cfg_t sys_cfg;
    audio_hw_adc_cfg_t adc_cfg;
    audio_hw_dac_cfg_t dac_cfg;
    audio_hw_pa_cfg_t pa_cfg;
    audio_hw_reset_cfg_t reset_cfg;
    audio_hw_int_cfg_t int_cfg;
} audio_codec_cfg_t;
const audio_codec_data_if_t *audio_codec_new_i2s_data(audio_codec_i2s_cfg_t *cfg);
const audio_codec_ctrl_if_t *audio_codec_new_i2c_ctrl(audio_codec_i2c_cfg_t *cfg);
const audio_codec_gpio_if_t *audio_codec_new_gpio(void);
const audio_codec_if_t *audio_codec_new(const char *name, const void *cfg, int cfg_size);
int audio_codec_delete_data_if(const audio_codec_data_if_t *data_if);
int audio_codec_delete_ctrl_if(const audio_codec_ctrl_if_t *ctrl_if);
int audio_codec_delete_gpio_if(const audio_codec_gpio_if_t *gpio_if);
int audio_codec_delete_codec_if(const audio_codec_if_t *codec_if);
''',
}


def _build_audio_codec_binary(bmgr_root, workdir, *, gpio_support):
    compiler = shutil.which('cc')
    if compiler is None:
        pytest.skip('Host C compiler is not installed')
    for name, content in HEADERS.items():
        path = workdir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    device_dir = bmgr_root / 'devices/dev_audio_codec'
    stubs = bmgr_root / 'test_apps/host_tests/runtime_override/stubs'
    gpio_flags = []
    if gpio_support:
        gpio_flags = ['-DCONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT=1', '-I', str(bmgr_root / 'peripherals/periph_gpio')]
    binary = workdir / 'audio_codec_test'
    compiled = subprocess.run([
        compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined',
        '-DCONFIG_ESP_BOARD_PERIPH_I2S_SUPPORT=1', *gpio_flags,
        '-I', str(workdir), '-I', str(stubs), '-I', str(device_dir),
        '-I', str(bmgr_root / 'include'), '-I', str(bmgr_root / 'private_inc'),
        '-I', str(bmgr_root / 'peripherals/periph_i2s'),
        str(device_dir / 'dev_audio_codec.c'),
        str(bmgr_root / 'test_apps/host_tests/audio_codec/host_main.c'),
        '-o', str(binary),
    ], capture_output=True, text=True, timeout=30)
    assert compiled.returncode == 0, compiled.stderr
    return binary


@pytest.fixture(scope='module')
def audio_codec_binary(bmgr_root, tmp_path_factory):
    return _build_audio_codec_binary(bmgr_root, tmp_path_factory.mktemp('audio_codec_runtime'), gpio_support=True)


EXPECTED_LOGS = {
    'basic': [],
    'i2s-release': ['E (DEV_AUDIO_CODEC) Failed to release I2S peripheral i2s: ESP_FAIL'],
    'i2s-duplex-release': ['E (DEV_AUDIO_CODEC) Failed to release I2S peripheral i2s: ESP_FAIL'],
    'i2s-rollback': [
        'E (DEV_AUDIO_CODEC) Create esp_codec_dev failed',
        'E (DEV_AUDIO_CODEC) Failed to release I2S peripheral i2s: ESP_FAIL',
        'E (DEV_AUDIO_CODEC) I2S rollback failed for audio, restart required',
    ],
    'i2c-rollback': [
        'E (DEV_AUDIO_CODEC) Create esp_codec_dev failed',
        'E (DEV_AUDIO_CODEC) Peripheral rollback failed for audio, restart required',
    ],
    'managed-output': [],
    'explicit-pulls': [],
    'fallbacks': [],
    'shared-reset': [],
    'close': [],
    'codec-new-fails': ['E (DEV_AUDIO_CODEC) Failed to create codec: audio'],
    'device-new-fails': ['E (DEV_AUDIO_CODEC) Create esp_codec_dev failed'],
    'deinit-retry': [
        'E (DEV_AUDIO_CODEC) Failed to reset tx_aux_out_io 7: ESP_FAIL',
        'E (DEV_AUDIO_CODEC) Failed to get codec config for device handle',
    ],
}


def _run_case(binary, case):
    executed = subprocess.run(
        [str(binary), case], cwd=binary.parent, capture_output=True, text=True, timeout=10,
        env={**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1'},
    )
    assert executed.returncode == 0, executed.stdout + executed.stderr
    assert executed.stderr.splitlines() == EXPECTED_LOGS[case]


@pytest.mark.parametrize('case', EXPECTED_LOGS)
def test_dev_audio_codec_runtime(audio_codec_binary, case):
    _run_case(audio_codec_binary, case)


def test_dev_audio_codec_runtime_without_gpio(bmgr_root, tmp_path):
    binary = _build_audio_codec_binary(bmgr_root, tmp_path, gpio_support=False)
    _run_case(binary, 'basic')
    _run_case(binary, 'i2s-duplex-release')
