# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT

"""Exercise I2S channel ownership and teardown with legacy and current IDF APIs."""

import os
import shutil
import subprocess

import pytest


HEADERS = {
    'driver/i2s_types.h': '''#pragma once
typedef struct i2s_channel *i2s_chan_handle_t;
typedef enum { I2S_ROLE_MASTER, I2S_ROLE_SLAVE } i2s_role_t;
typedef enum { I2S_COMM_MODE_STD, I2S_COMM_MODE_PDM, I2S_COMM_MODE_TDM } i2s_comm_mode_t;
typedef enum { I2S_DIR_RX = 1, I2S_DIR_TX = 2 } i2s_dir_t;
''',
    'driver/i2s_common.h': '''#pragma once
#include <stdbool.h>
#include "esp_err.h"
#include "driver/i2s_types.h"
typedef struct {
    int id;
    i2s_role_t role;
    bool auto_clear;
} i2s_chan_config_t;
#define I2S_CHANNEL_DEFAULT_CONFIG(port, i2s_role) { .id = (port), .role = (i2s_role) }
typedef struct {
    i2s_dir_t dir;
#if HOST_I2S_HAS_IS_ENABLED
    bool is_enabled;
#endif
} i2s_chan_info_t;
esp_err_t i2s_new_channel(const i2s_chan_config_t *, i2s_chan_handle_t *, i2s_chan_handle_t *);
esp_err_t i2s_del_channel(i2s_chan_handle_t);
esp_err_t i2s_channel_get_info(i2s_chan_handle_t, i2s_chan_info_t *);
esp_err_t i2s_channel_enable(i2s_chan_handle_t);
esp_err_t i2s_channel_disable(i2s_chan_handle_t);
''',
    'driver/i2s_std.h': '''#pragma once
#include "driver/i2s_common.h"
typedef struct {
    struct { int ws, bclk, dout, din; } gpio_cfg;
} i2s_std_config_t;
esp_err_t i2s_channel_init_std_mode(i2s_chan_handle_t, const i2s_std_config_t *);
''',
    'driver/i2s_pdm.h': '#pragma once\n',
    'driver/i2s_tdm.h': '#pragma once\n',
}

I2S_PERIPH_HEADER = '''#pragma once
#define SOC_I2S_PDM_MAX_TX_LINES 0
typedef struct { int data_out_sig; } i2s_signal_conn_t;
static const i2s_signal_conn_t i2s_periph_signal[] = {{ .data_out_sig = 1 }};
'''


@pytest.mark.parametrize(('version', 'has_is_enabled'), [
    ('5.4.3', False),
    ('5.4.4', True),
    ('5.5.2', False),
    ('5.5.3', True),
    ('6.0.0', True),
    ('6.1.1', True),
    ('6.3.0', True),
])
def test_periph_i2s_runtime(bmgr_root, tmp_path, version, has_is_enabled):
    compiler = shutil.which('cc')
    if compiler is None:
        pytest.skip('Host C compiler is not installed')
    major, minor, patch = map(int, version.split('.'))
    headers = dict(HEADERS)
    headers['esp_idf_version.h'] = (
        '#pragma once\n'
        '#define ESP_IDF_VERSION_VAL(major, minor, patch) (((major) << 16) | ((minor) << 8) | (patch))\n'
        f'#define ESP_IDF_VERSION ESP_IDF_VERSION_VAL({major}, {minor}, {patch})\n'
    )
    if major >= 6:
        headers['hal/i2s_periph.h'] = I2S_PERIPH_HEADER
        headers['hal/i2s_ll.h'] = '#pragma once\n#define I2S_LL_GET_INST_NUM 1\n#define I2S_LL_GET(key) I2S_LL_GET_##key\n'
    else:
        headers['soc/i2s_periph.h'] = I2S_PERIPH_HEADER + '#define SOC_I2S_NUM 1\n'
    for name, content in headers.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    stubs = bmgr_root / 'test_apps/host_tests/runtime_override/stubs'
    peripheral_dir = bmgr_root / 'peripherals/periph_i2s'
    binary = tmp_path / 'i2s_test'
    compiled = subprocess.run([
        compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined',
        f'-DHOST_I2S_HAS_IS_ENABLED={int(has_is_enabled)}',
        '-I', str(tmp_path), '-I', str(stubs), '-I', str(peripheral_dir),
        '-I', str(bmgr_root / 'include'), '-I', str(bmgr_root / 'private_inc'),
        str(peripheral_dir / 'periph_i2s.c'),
        str(bmgr_root / 'test_apps/host_tests/periph_i2s/host_main.c'),
        '-o', str(binary),
    ], capture_output=True, text=True, timeout=30)
    assert compiled.returncode == 0, compiled.stderr

    failed_init_log = ('E', 'cleanup previously failed; restart required')
    cases = {
        'external-disable': [] if has_is_enabled else ['Failed to disable I2S TX channel: ESP_ERR_INVALID_STATE'],
        'active-channel': [],
        'duplex-ownership': [],
        'tx-disable-failure': ['Failed to disable I2S TX channel: ESP_ERR_INVALID_STATE',
                               'Failed to delete I2S TX channel: ESP_ERR_INVALID_STATE',
                               failed_init_log, failed_init_log],
        'rx-clock-failure': ['Failed to disable I2S TX channel: ESP_ERR_INVALID_STATE',
                             'Failed to delete I2S TX channel: ESP_ERR_INVALID_STATE',
                             failed_init_log, failed_init_log],
        'tx-delete-failure': ['Failed to delete I2S TX channel: ESP_FAIL',
                              failed_init_log, failed_init_log],
        'rx-delete-failure': ['Failed to delete I2S RX channel: ESP_FAIL',
                              failed_init_log, failed_init_log],
        'rx-failure-with-tx': ['Failed to delete I2S RX channel: ESP_FAIL',
                               failed_init_log, failed_init_log],
        'init-rollback': [('E', 'initialize failed: ESP_FAIL')],
        'init-rollback-failure': ['Failed to disable I2S TX channel: ESP_ERR_INVALID_STATE',
                                  'Failed to delete I2S TX channel: ESP_ERR_INVALID_STATE',
                                  ('E', 'initialize failed: ESP_FAIL'),
                                  failed_init_log, failed_init_log],
        'init-rollback-failure-with-tx': ['Failed to delete I2S RX channel: ESP_FAIL',
                                          ('E', 'initialize failed: ESP_FAIL'),
                                          failed_init_log, failed_init_log],
        'init-rollback-preserves-tx': [('E', 'initialize failed: ESP_FAIL')],
        'partial-allocation': [('E', 'new channel failed: ESP_FAIL')],
        'partial-allocation-failure': ['Failed to delete I2S TX channel: ESP_FAIL',
                                       ('E', 'new channel failed: ESP_FAIL'),
                                       failed_init_log],
    }
    if has_is_enabled:
        cases['channel-not-found'] = ['I2S TX channel is no longer registered']
        cases['info-error'] = ['Failed to get I2S RX channel info: ESP_FAIL',
                               'Failed to get I2S TX channel info: ESP_FAIL']
    for case, expected_logs in cases.items():
        executed = subprocess.run(
            [str(binary), case], capture_output=True, text=True, timeout=10,
            env={**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1'},
        )
        assert executed.returncode == 0, f'{case}: {executed.stderr}'
        logs = executed.stderr.splitlines()
        assert len(logs) == len(expected_logs), f'{case}: {executed.stderr}'
        for log, expected in zip(logs, expected_logs):
            level, expected = expected if isinstance(expected, tuple) else ('W', expected)
            assert log.startswith(f'{level} (PERIPH_I2S) ') and expected in log, (case, log)
