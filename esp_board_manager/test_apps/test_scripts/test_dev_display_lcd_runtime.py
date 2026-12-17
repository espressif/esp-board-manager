# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT

"""Verify required and optional LCD panel callbacks through BMGR's LCD initializer."""

import os
import shutil
import subprocess

import pytest


HEADERS = {
    'esp_idf_version.h': '''#pragma once
#define ESP_IDF_VERSION_VAL(major, minor, patch) (((major) << 16) | ((minor) << 8) | (patch))
#define ESP_IDF_VERSION ESP_IDF_VERSION_VAL(6, 1, 1)
''',
    'esp_lcd_types.h': '''#pragma once
#include <stdint.h>
typedef struct esp_lcd_panel_t esp_lcd_panel_t;
typedef esp_lcd_panel_t *esp_lcd_panel_handle_t;
typedef struct esp_lcd_panel_io_t *esp_lcd_panel_io_handle_t;
typedef int lcd_rgb_element_order_t;
typedef int lcd_rgb_data_endian_t;
''',
    'esp_lcd_panel_io.h': '#pragma once\n#include "esp_lcd_types.h"\n',
    'esp_lcd_panel_dev.h': '#pragma once\n#include "esp_lcd_types.h"\n',
    'esp_lcd_mipi_dsi.h': '''#pragma once
typedef struct { int unused; } esp_lcd_dbi_io_config_t;
typedef struct { int unused; } esp_lcd_dpi_panel_config_t;
''',
    'esp_lcd_panel_interface.h': '''#pragma once
#include <stdbool.h>
#include "esp_err.h"
#include "esp_lcd_types.h"
struct esp_lcd_panel_t {
    esp_err_t (*reset)(esp_lcd_panel_t *);
    esp_err_t (*init)(esp_lcd_panel_t *);
    esp_err_t (*mirror)(esp_lcd_panel_t *, bool, bool);
    esp_err_t (*swap_xy)(esp_lcd_panel_t *, bool);
    esp_err_t (*set_gap)(esp_lcd_panel_t *, int, int);
    esp_err_t (*invert_color)(esp_lcd_panel_t *, bool);
    esp_err_t (*disp_on_off)(esp_lcd_panel_t *, bool);
};
''',
    'esp_lcd_panel_ops.h': '''#pragma once
#include <stdbool.h>
#include "esp_err.h"
#include "esp_lcd_types.h"
esp_err_t esp_lcd_panel_reset(esp_lcd_panel_handle_t);
esp_err_t esp_lcd_panel_init(esp_lcd_panel_handle_t);
esp_err_t esp_lcd_panel_mirror(esp_lcd_panel_handle_t, bool, bool);
esp_err_t esp_lcd_panel_swap_xy(esp_lcd_panel_handle_t, bool);
esp_err_t esp_lcd_panel_set_gap(esp_lcd_panel_handle_t, int, int);
esp_err_t esp_lcd_panel_invert_color(esp_lcd_panel_handle_t, bool);
esp_err_t esp_lcd_panel_disp_on_off(esp_lcd_panel_handle_t, bool);
''',
}


@pytest.fixture(scope='module')
def lcd_binary(bmgr_root, tmp_path_factory, host_board_linker_flags):
    compiler = shutil.which('cc')
    workdir = tmp_path_factory.mktemp('lcd_runtime')
    for name, content in HEADERS.items():
        (workdir / name).write_text(content, encoding='utf-8')

    stubs = bmgr_root / 'test_apps/host_tests/runtime_override/stubs'
    device_dir = bmgr_root / 'devices/dev_display_lcd'
    binary = workdir / 'lcd_test'
    compiled = subprocess.run([
        compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined',
        '-DCONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_DSI_SUPPORT=1',
        '-I', str(workdir), '-I', str(stubs), '-I', str(device_dir),
        '-I', str(bmgr_root / 'include'), '-I', str(bmgr_root / 'private_inc'),
        *host_board_linker_flags,
        str(device_dir / 'dev_display_lcd.c'),
        str(bmgr_root / 'test_apps/host_tests/display_lcd/host_main.c'),
        '-o', str(binary),
    ], capture_output=True, text=True, timeout=30)
    assert compiled.returncode == 0, compiled.stderr
    return binary


EXPECTED_LOGS = {
    'ek79007': [],
    'swap-unsupported': ['W (DEV_DISPLAY_LCD) LCD panel does not support swapping X and Y'],
    'mirror-unsupported-off': [],
    'mirror-unsupported-on': ['W (DEV_DISPLAY_LCD) LCD panel does not support mirroring'],
    'reset-unsupported': ['W (DEV_DISPLAY_LCD) LCD panel does not support reset'],
    'reset-fails': ['E (DEV_DISPLAY_LCD) Failed to reset LCD panel: ESP_FAIL'],
    'invert-unsupported': ['W (DEV_DISPLAY_LCD) LCD panel does not support color inversion'],
    'supported-options': [],
    'gap-x-only': [],
    'gap-y-only': [],
    'gap-xy': [],
    'gap-unsupported': ['W (DEV_DISPLAY_LCD) LCD panel does not support setting gap'],
    'gap-fails': ['W (DEV_DISPLAY_LCD) Failed to set LCD panel gap: ESP_FAIL'],
    'optional-ops-fail': [
        'W (DEV_DISPLAY_LCD) Failed to mirror LCD panel: ESP_FAIL',
        'W (DEV_DISPLAY_LCD) Failed to swap LCD panel XY: ESP_FAIL',
        'W (DEV_DISPLAY_LCD) Failed to invert color on LCD panel: ESP_FAIL',
        'W (DEV_DISPLAY_LCD) Failed to turn on LCD panel: ESP_FAIL',
    ],
    'null-panel': ["E (DEV_DISPLAY_LCD) LCD sub_type 'dsi' did not return a panel handle"],
    'null-subtype-handle': ["E (DEV_DISPLAY_LCD) LCD sub_type 'dsi' did not return a panel handle"],
    'init-unsupported': ['E (DEV_DISPLAY_LCD) LCD panel has no init callback'],
    'init-fails': ['E (DEV_DISPLAY_LCD) Failed to initialize LCD panel: ESP_FAIL'],
    'init-rollback-fails': [
        'E (DEV_DISPLAY_LCD) Failed to initialize LCD panel: ESP_FAIL',
        'E (DEV_DISPLAY_LCD) LCD(sub_type: dsi) deinit failed with error: -1',
    ],
}


@pytest.mark.parametrize('case', EXPECTED_LOGS)
def test_dev_display_lcd_runtime(lcd_binary, case):
    executed = subprocess.run(
        [str(lcd_binary), case], capture_output=True, text=True, timeout=10,
        env={**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1'},
    )
    assert executed.returncode == 0, executed.stdout + executed.stderr
    assert executed.stderr.splitlines() == EXPECTED_LOGS[case]
