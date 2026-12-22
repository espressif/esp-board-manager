# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT

"""Exercise FAT SDMMC and SPI cleanup, including a VFS error after the card is freed."""

import os
import re
import shutil
import subprocess

import pytest


HEADERS = {
    'sd_pwr_ctrl.h': '#pragma once\ntypedef struct sd_pwr_ctrl *sd_pwr_ctrl_handle_t;\n',
    'sd_pwr_ctrl_by_on_chip_ldo.h': '''#pragma once
#include "esp_err.h"
#include "sd_pwr_ctrl.h"
typedef struct { int ldo_chan_id; } sd_pwr_ctrl_ldo_config_t;
esp_err_t sd_pwr_ctrl_new_on_chip_ldo(const sd_pwr_ctrl_ldo_config_t *, sd_pwr_ctrl_handle_t *);
esp_err_t sd_pwr_ctrl_del_on_chip_ldo(sd_pwr_ctrl_handle_t);
''',
    'driver/sdmmc_host.h': '''#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "sd_pwr_ctrl.h"
typedef struct {
    uint32_t flags;
    int slot;
    int max_freq_khz;
    float io_voltage;
    int command_timeout_ms;
    sd_pwr_ctrl_handle_t pwr_ctrl_handle;
} sdmmc_host_t;
typedef struct {
    int cd, wp, clk, cmd, d0, d1, d2, d3, d4, d5, d6, d7;
    uint8_t width;
    uint32_t flags;
} sdmmc_slot_config_t;
#define SDMMC_HOST_DEFAULT() {0}
#define SDMMC_SLOT_CONFIG_DEFAULT() {0}
''',
    'driver/sdspi_host.h': '''#pragma once
typedef struct { int host_id, gpio_cs; } sdspi_device_config_t;
#define SDSPI_HOST_DEFAULT() {0}
#define SDSPI_DEVICE_CONFIG_DEFAULT() {0}
''',
    'driver/spi_common.h': '''#pragma once
typedef int spi_host_device_t;
typedef struct { int unused; } spi_bus_config_t;
''',
    'driver/spi_master.h': '#pragma once\n#include "driver/spi_common.h"\n',
    'sdmmc_cmd.h': '#pragma once\ntypedef struct { int unused; } sdmmc_card_t;\n',
    'esp_vfs_fat.h': '''#pragma once
#include <stdbool.h>
#include <stddef.h>
#include "driver/sdmmc_host.h"
#include "driver/sdspi_host.h"
#include "esp_err.h"
#include "sdmmc_cmd.h"
typedef struct {
    bool format_if_mount_failed;
    int max_files;
    size_t allocation_unit_size;
} esp_vfs_fat_mount_config_t;
esp_err_t esp_vfs_fat_sdmmc_mount(const char *, const sdmmc_host_t *, const void *,
                                 const esp_vfs_fat_mount_config_t *, sdmmc_card_t **);
esp_err_t esp_vfs_fat_sdspi_mount(const char *, const sdmmc_host_t *, const sdspi_device_config_t *,
                                 const esp_vfs_fat_mount_config_t *, sdmmc_card_t **);
esp_err_t esp_vfs_fat_sdcard_unmount(const char *, sdmmc_card_t *);
''',
}


@pytest.fixture(scope='module')
def fs_fat_binary(bmgr_root, tmp_path_factory, host_board_linker_flags):
    compiler = shutil.which('cc')
    workdir = tmp_path_factory.mktemp('fs_fat_runtime')
    for name, content in HEADERS.items():
        path = workdir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    stubs = bmgr_root / 'test_apps/host_tests/runtime_override/stubs'
    device_dir = bmgr_root / 'devices/dev_fs_fat'
    binary = workdir / 'fs_fat_test'
    compiled = subprocess.run([
        compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
        '-DSOC_GP_LDO_SUPPORTED=1',
        '-I', str(workdir), '-I', str(stubs), '-I', str(device_dir),
        '-I', str(bmgr_root / 'include'), '-I', str(bmgr_root / 'private_inc'),
        '-I', str(bmgr_root / 'peripherals/periph_spi'), *host_board_linker_flags,
        str(device_dir / 'dev_fs_fat_sub_sdmmc.c'), str(device_dir / 'dev_fs_fat_sub_spi.c'),
        str(bmgr_root / 'test_apps/host_tests/fs_fat/host_main.c'),
        '-o', str(binary),
    ], capture_output=True, text=True, timeout=30)
    assert compiled.returncode == 0, compiled.stderr
    return binary


@pytest.mark.parametrize('transport', ['sdmmc', 'spi'])
@pytest.mark.parametrize('case', ['normal', 'default-path', 'unmount-error', 'null-handle', 'mount-error'])
def test_dev_fs_fat_runtime(fs_fat_binary, transport, case):
    executed = subprocess.run(
        [str(fs_fat_binary), transport, case], capture_output=True, text=True, timeout=10,
        env={**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1', 'ASAN_OPTIONS': 'halt_on_error=1:detect_leaks=1'},
    )
    assert executed.returncode == 0, executed.stdout + executed.stderr

    expected_errors = {
        'unmount-error': 'Failed to unmount filesystem: ESP_ERR_INVALID_STATE',
        'null-handle': 'Invalid parameters',
        'mount-error': 'Failed to mount filesystem: ESP_ERR_INVALID_STATE',
    }
    if case in expected_errors:
        assert executed.stderr.splitlines() == [f'E (DEV_FS_FAT_SUB_{transport.upper()}) {expected_errors[case]}']
    else:
        assert executed.stderr == ''


def test_esp32_s31_korvo_1_generates_sd_power_enabled_by_default(bmgr_root, tmp_path, monkeypatch, resolve_board_dir):
    monkeypatch.syspath_prepend(str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    generator = BoardConfigGenerator(bmgr_root)
    generator.set_project_dir(str(tmp_path))
    board_dir = resolve_board_dir('esp32_s31_korvo_1')
    peripherals, periph_names, _ = generator.process_peripherals(str(board_dir / 'board_peripherals.yaml'))
    generator.process_devices(str(board_dir / 'board_devices.yaml'), peripherals, periph_names)

    generated_dir = tmp_path / 'components/gen_bmgr_codes'
    periph_code = (generated_dir / 'gen_board_periph_config.c').read_text(encoding='utf-8')
    device_code = (generated_dir / 'gen_board_device_config.c').read_text(encoding='utf-8')
    gpio_config = re.search(r'esp_bmgr_gpio_sd_power_cfg = \{(.*?)^\};', periph_code, re.S | re.M)
    power_config = re.search(r'esp_bmgr_sdcard_power_ctrl_cfg = \{(.*?)^\};', device_code, re.S | re.M)

    assert gpio_config is not None
    assert '.gpio_num = 39,' in gpio_config.group(1)
    assert '.default_level = 0,' in gpio_config.group(1)
    assert power_config is not None
    assert '.gpio_name = "gpio_sd_power",' in power_config.group(1)
    assert '.active_level = 0,' in power_config.group(1)


@pytest.fixture(scope='module')
def fs_fat_console(bmgr_root, tmp_path_factory, host_board_linker_flags):
    """Build the actual interactive case and registry with a fake card and host file I/O."""
    work = tmp_path_factory.mktemp('fs_fat_console')
    main = bmgr_root / 'test_apps/main'
    headers = {
        **HEADERS,
        'esp_bit_defs.h': '#define BIT(n) (1U << (n))\n',
        'sdkconfig.h': '#define CONFIG_ESP_BOARD_DEV_FS_FAT_SUPPORT 1\n'
                       '#define CONFIG_BMGR_TEST_NAME_FS_FAT "fs_sdcard"\n',
        'esp_check.h': '#include <assert.h>\n#define ESP_ERROR_CHECK(e) assert((e) == ESP_OK)\n',
        'sdmmc_cmd.h': HEADERS['sdmmc_cmd.h'] + '#include <stdio.h>\n'
                       'void sdmmc_card_print_info(FILE *, const sdmmc_card_t *);\n',
    }
    for name, content in headers.items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
    binary = work / 'fs_fat_console'
    compiled = subprocess.run([
        shutil.which('cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
        '-I', str(work), '-I', str(bmgr_root / 'test_apps/host_tests/runtime_override/stubs'),
        '-I', str(bmgr_root / 'include'), '-I', str(bmgr_root / 'private_inc'),
        '-I', str(bmgr_root / 'devices/dev_fs_fat'), '-I', str(main), '-I', str(main / 'framework'),
        '-Wl,--wrap=fopen,--wrap=fclose,--wrap=fwrite,--wrap=fread,--wrap=opendir',
        str(main / 'framework/bmgr_test_registry.c'), str(main / 'cases/bmgr_case_fs.c'),
        str(main / 'test_dev_fs_fat.c'), str(bmgr_root / 'test_apps/host_tests/fs_fat/console_main.c'),
        '-o', str(binary),
    ], capture_output=True, text=True, timeout=30)
    assert compiled.returncode == 0, compiled.stderr
    return binary


@pytest.mark.parametrize('fault,expected', [
    ('mount', 'ESP_ERR_INVALID_STATE'), ('handle', 'ESP_ERR_NOT_FOUND'),
    ('handle-and-cleanup', 'ESP_ERR_NOT_FOUND'), ('null-handle', 'ESP_ERR_INVALID_STATE'),
    ('null-card', 'ESP_ERR_INVALID_STATE'), ('create', 'ESP_FAIL'), ('short-write', 'ESP_FAIL'),
    ('reopen', 'ESP_FAIL'), ('close', 'ESP_FAIL'), ('read-close', 'ESP_FAIL'), ('trailing-data', 'ESP_FAIL'),
    ('corrupt', 'ESP_FAIL'), ('list', 'ESP_FAIL'), ('cleanup', 'ESP_ERR_INVALID_STATE'),
    ('normal', 'ESP_OK'),
])
def test_fs_fat_console_result(fs_fat_console, tmp_path, fault, expected):
    (tmp_path / 'card').mkdir()
    result = subprocess.run([str(fs_fat_console), fault], cwd=tmp_path, text=True, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    verdict = 'PASS fs.fat' if expected == 'ESP_OK' else f'FAIL fs.fat {expected}'
    assert [line for line in result.stdout.splitlines() if line.startswith('[CASE]')] == [
        '[CASE] START fs.fat', f'[CASE] {verdict}',
    ]
    if expected == 'ESP_OK':
        assert (tmp_path / 'card/test_fs_fat.txt').read_bytes() == b'Hello FS_FAT!\n'
