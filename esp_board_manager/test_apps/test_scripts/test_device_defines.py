# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.

"""Test opt-in compile-time device macros through the generator and IDF extension."""

import logging
import shutil
import subprocess
import sys
from types import SimpleNamespace

import click
import pytest
import yaml


HEADER_NAME = 'gen_board_device_defines.h'
WRITABLE_WARNING = '--gen-defines with --writable emits static macros'


@pytest.fixture(scope='module')
def standalone_script(bmgr_root, tmp_path_factory):
    component = tmp_path_factory.mktemp('defines_component')
    for directory in ('devices', 'peripherals', 'generators', 'include'):
        shutil.copytree(bmgr_root / directory, component / directory, ignore=shutil.ignore_patterns('__pycache__'))
    for filename in ('gen_bmgr_config_codes.py', 'idf_component.yml'):
        shutil.copy2(bmgr_root / filename, component / filename)
    return component / 'gen_bmgr_config_codes.py'


def _write_yaml(path, content):
    path.write_text(yaml.safe_dump(content, sort_keys=False), encoding='utf-8')


def _update_panel_config(board, **dimensions):
    path = board / 'board_devices.yaml'
    contents = yaml.safe_load(path.read_text(encoding='utf-8'))
    panel = next(device for device in contents['devices'] if device['name'] == 'panel-1')
    panel['config'].update(dimensions)
    _write_yaml(path, contents)


@pytest.fixture
def defines_board(tmp_path):
    board = tmp_path / 'defines_board'
    board.mkdir()
    _write_yaml(board / 'board_info.yaml', {'board': board.name, 'chip': 'esp32s3', 'version': '1.0.0'})
    (board / 'board_peripherals.yaml').write_text('''version: 1.0.0
peripherals:
  - name: spi_display
    type: spi
    role: master
    config:
      spi_bus_config:
        spi_port: SPI2_HOST
        mosi_io_num: 11
        miso_io_num: 13
        sclk_io_num: 10
  - name: i2c_touch
    type: i2c
    role: master
    config:
      port: 0
      pins: {sda: 4, scl: 5}
''', encoding='utf-8')
    (board / 'board_devices.yaml').write_text('''version: 1.0.0
devices:
  - name: panel-1
    type: display_lcd
    sub_type: spi
    config:
      x_max: 320
      io_spi_config: {cs_gpio_num: 7, dc_gpio_num: 8}
    peripherals:
      - spi_name: spi_display
  - name: touch
    type: lcd_touch
    sub_type: i2c
    chip: gt911
    config:
      touch_config: {x_max: 321, y_max: 241}
    peripherals:
      - i2c_name: i2c_touch
        i2c_addr: 0xBA
  - name: status_leds
    type: led_strip
    sub_type: rmt
    config: {strip_gpio_num: 2, max_leds: 12}
  - name: speaker
    type: audio_codec
    chip: internal
    config: {dac_enabled: true}
  - name: storage
    type: fs_fat
    sub_type: spi
    config:
      mount_point: /media
      sub_config: {cs_gpio_num: 14}
    peripherals:
      - spi_name: spi_display
  - name: web
    type: fs_spiffs
  - name: flash
    type: littlefs
    sub_type: flash
    config:
      vfs_config: {base_path: /flash}
  - name: backlight
    type: power_ctrl
    sub_type: custom
''', encoding='utf-8')
    return board


@pytest.fixture
def run_defines(tmp_path, standalone_script, defines_board, monkeypatch):
    project = tmp_path / 'project'
    project.mkdir()
    (project / 'CMakeLists.txt').write_text('project(device_defines)\n', encoding='utf-8')
    monkeypatch.delenv('PROJECT_DIR', raising=False)
    monkeypatch.setenv('ESP_BOARD_MANAGER_DISABLE_AUTO_AMEND', '1')
    monkeypatch.setenv('PYTHONDONTWRITEBYTECODE', '1')

    def run(*args, project_dir=project, standalone=False):
        project_arg = [] if standalone else ['--project-dir', str(project_dir)]
        result = subprocess.run(
            [sys.executable, str(standalone_script), '-b', str(defines_board), *project_arg, *args],
            cwd=project_dir, capture_output=True, text=True, timeout=30,
        )
        logs = result.stdout + result.stderr
        assert result.returncode == 0, logs
        return project_dir / 'components' / 'gen_bmgr_codes' / HEADER_NAME, logs

    return run


def _macros(header):
    return dict(tuple(line.split(maxsplit=2)[1:]) for line in header.splitlines() if line.startswith('#define '))


@pytest.mark.parametrize('mode', [(), ('--devices-only',)])
def test_defines_default_off_and_stale_header_cleanup(run_defines, mode):
    path, _ = run_defines(*mode)
    assert not path.exists()
    run_defines('--gen-defines', *mode)
    assert path.is_file()
    run_defines(*mode)
    assert not path.exists()


def test_stale_header_cleanup_without_project_root(run_defines, tmp_path):
    # Keep any project enclosing pytest's base temp directory outside BMGR's search depth.
    standalone = tmp_path.joinpath(*(['standalone'] * 5))
    standalone.mkdir(parents=True)
    path, _ = run_defines('--gen-defines', project_dir=standalone, standalone=True)
    assert path.is_file()
    _, logs = run_defines(project_dir=standalone, standalone=True)
    assert 'Project root not found, using current directory' in logs
    assert not path.exists()


def test_defines_for_all_supported_devices_and_presence_only(run_defines):
    path, _ = run_defines('--gen-defines')
    header = path.read_text(encoding='utf-8')
    assert '#pragma once' in header
    assert '#include' not in header
    assert 'SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT' in header
    assert 'esp_board_device_override_config()' in header
    assert _macros(header) == {
        **{f'ESP_BOARD_HAS_DEV_{name}': '1' for name in (
            'PANEL_1', 'TOUCH', 'STATUS_LEDS', 'SPEAKER', 'STORAGE', 'WEB', 'FLASH', 'BACKLIGHT',
        )},
        'ESP_BOARD_DEV_PANEL_1_WIDTH': '320',
        'ESP_BOARD_DEV_PANEL_1_HEIGHT': '240',
        'ESP_BOARD_DEV_TOUCH_X_MAX': '321',
        'ESP_BOARD_DEV_TOUCH_Y_MAX': '241',
        'ESP_BOARD_DEV_STATUS_LEDS_MAX_LEDS': '12',
        'ESP_BOARD_DEV_SPEAKER_ADC_ENABLED': '0',
        'ESP_BOARD_DEV_SPEAKER_DAC_ENABLED': '1',
        'ESP_BOARD_DEV_STORAGE_MOUNT_POINT': '"/media"',
        'ESP_BOARD_DEV_WEB_BASE_PATH': '"/spiffs"',
        'ESP_BOARD_DEV_FLASH_BASE_PATH': '"/flash"',
    }


@pytest.mark.parametrize(('compiler_name', 'language', 'standard'), [
    ('gcc', 'c', 'c11'),
    ('g++', 'c++', 'c++11'),
])
def test_defines_compile_as_c_and_cpp(run_defines, defines_board, compiler_name, language, standard):
    compiler = shutil.which(compiler_name)
    if compiler is None:
        pytest.skip(f'{compiler_name} is required for the header syntax check')
    _update_panel_config(defines_board, x_max=320, y_max=240)
    path, _ = run_defines('--gen-defines')
    config = path.with_name('gen_board_device_config.c').read_text(encoding='utf-8')
    for field, expected in [('lcd_width', 320), ('lcd_height', 240)]:
        initializer = next(line.strip() for line in config.splitlines() if line.strip().startswith(f'.{field} = '))
        assert int(initializer.split(' = ', 1)[1].removesuffix(','), 0) == expected
    source = '''#include "gen_board_device_defines.h"
#include "gen_board_device_defines.h"

#if !ESP_BOARD_HAS_DEV_PANEL_1 || ESP_BOARD_DEV_PANEL_1_WIDTH != 320 || ESP_BOARD_DEV_PANEL_1_HEIGHT != 240
#error Unexpected LCD configuration
#endif
#if !ESP_BOARD_DEV_SPEAKER_DAC_ENABLED || ESP_BOARD_DEV_SPEAKER_ADC_ENABLED
#error Unexpected audio codec directions
#endif

unsigned char pixels[ESP_BOARD_DEV_PANEL_1_HEIGHT][ESP_BOARD_DEV_PANEL_1_WIDTH];
const char path[] = ESP_BOARD_DEV_STORAGE_MOUNT_POINT "/file.txt";
typedef char check_path_size[sizeof(path) == sizeof("/media/file.txt") ? 1 : -1];
'''
    result = subprocess.run(
        [compiler, '-x', language, f'-std={standard}', '-pedantic-errors',
         '-Wall', '-Wextra', '-Werror', '-fsyntax-only', '-I', str(path.parent), '-'],
        input=source, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize('expression', ['PANEL_WIDTH', '0xA0 * 2'])
def test_defines_omit_unresolved_lcd_dimensions(run_defines, defines_board, expression):
    _update_panel_config(defines_board, x_max=expression)
    path, logs = run_defines('--gen-defines')
    macros = _macros(path.read_text(encoding='utf-8'))
    config = path.with_name('gen_board_device_config.c').read_text(encoding='utf-8')
    assert f'.lcd_width = {expression},' in config
    assert 'ESP_BOARD_DEV_PANEL_1_WIDTH' not in macros
    assert macros['ESP_BOARD_DEV_PANEL_1_HEIGHT'] == '240'
    assert 'omitting WIDTH macro' in logs


def test_defines_reflect_amend_and_gen_skip(run_defines, tmp_path):
    amend = tmp_path / 'app_amend'
    amend.mkdir()
    _write_yaml(amend / 'board_amend.yaml', {'apply': ['devices.yaml']})
    _write_yaml(amend / 'devices.yaml', {'devices': [
        {'name': 'panel-1', 'config': {'x_max': 480, 'y_max': 272}},
        {'name': 'touch', 'gen_skip': True},
    ]})

    path, _ = run_defines('--gen-defines', '-a', str(amend))
    macros = _macros(path.read_text(encoding='utf-8'))
    assert macros['ESP_BOARD_DEV_PANEL_1_WIDTH'] == '480'
    assert macros['ESP_BOARD_DEV_PANEL_1_HEIGHT'] == '272'
    assert 'ESP_BOARD_HAS_DEV_TOUCH' not in macros
    assert 'ESP_BOARD_DEV_TOUCH_X_MAX' not in macros
    assert 'ESP_BOARD_DEV_TOUCH_Y_MAX' not in macros


def test_defines_only_export_devices_and_parameters_shared_by_all_revisions(run_defines, defines_board):
    _write_yaml(defines_board / 'board_amend.yaml', {
        'board_revisions': {'wider': ['wider.yaml'], 'same_size': ['same_size.yaml']},
    })
    _write_yaml(defines_board / 'wider.yaml', {'devices': [
        {'name': 'panel-1', 'config': {'x_max': 480, 'y_max': 240}},
        {'name': 'web', 'unused': True},
        {'name': 'extra_fs', 'type': 'fs_spiffs'},
    ]})
    _write_yaml(defines_board / 'same_size.yaml', {'devices': [
        {'name': 'status_leds', 'init_skip': True},
    ]})

    path, logs = run_defines('--gen-defines')
    header = path.read_text(encoding='utf-8')
    macros = _macros(header)
    assert macros['ESP_BOARD_HAS_DEV_PANEL_1'] == '1'
    assert macros['ESP_BOARD_DEV_PANEL_1_HEIGHT'] == '240'
    assert macros['ESP_BOARD_HAS_DEV_STATUS_LEDS'] == '1'
    assert macros['ESP_BOARD_DEV_STATUS_LEDS_MAX_LEDS'] == '12'
    assert macros['ESP_BOARD_HAS_DEV_BACKLIGHT'] == '1'
    assert 'ESP_BOARD_DEV_WEB_BASE_PATH' not in macros
    assert 'ESP_BOARD_DEV_EXTRA_FS_BASE_PATH' not in macros
    for macro in ('ESP_BOARD_DEV_PANEL_1_WIDTH', 'ESP_BOARD_HAS_DEV_WEB', 'ESP_BOARD_HAS_DEV_EXTRA_FS'):
        assert macro not in macros
        assert f'/* Omitted {macro} because ' in header
        assert f'Omitted {macro} because ' in logs
    assert 'ESP_BOARD_MANAGER_WRITABLE_TABLES' in (path.parent / 'Kconfig.projbuild').read_text(encoding='utf-8')
    assert WRITABLE_WARNING not in logs


@pytest.mark.parametrize('writable', ['--writable', '-w'])
def test_defines_warn_with_explicit_writable(run_defines, writable):
    path, logs = run_defines(writable, '--gen-defines')
    assert path.is_file()
    assert WRITABLE_WARNING in logs
    assert 'C-defined runtime nodes or runtime table edits' in logs


@pytest.mark.parametrize('mode', ['--peripherals-only', '--kconfig-only'])
def test_defines_skipped_in_modes_without_device_output(run_defines, mode):
    path, _ = run_defines('--gen-defines')
    assert path.is_file()
    _, logs = run_defines(mode, '--gen-defines')
    assert not path.exists()
    assert f'Skipping device defines generation with {mode} because devices are not processed' in logs


@pytest.fixture
def write_defines(bmgr_root, monkeypatch):
    monkeypatch.syspath_prepend(str(bmgr_root))
    from generators.device_defines_generator import write_device_defines

    return write_device_defines


def _artifact(name, fields):
    return {
        'name': name,
        'result': fields,
        'parse_func': SimpleNamespace(__globals__={'get_defines': lambda name, result: result}),
    }


def test_defines_format_literals_and_compare_original_types(write_defines, tmp_path, caplog):
    path = tmp_path / HEADER_NAME
    common = {'OFFSET': -1, 'OPTIONAL': None, 'PATH': '/a\\b"\n\r\t', 'STRING': '0x140'}
    base = _artifact('_example.name-', {**common, 'NUMBER': True, 'LIMIT': 3})
    revision = _artifact('_example.name-', {**common, 'NUMBER': 1, 'LIMIT': None})
    write_defines(path, [('base', [base]), ('rev', [revision])], logging.getLogger(__name__))

    header = path.read_text(encoding='utf-8')
    assert _macros(header) == {
        'ESP_BOARD_HAS_DEV_EXAMPLE_NAME': '1',
        'ESP_BOARD_DEV_EXAMPLE_NAME_OFFSET': '(-1)',
        'ESP_BOARD_DEV_EXAMPLE_NAME_PATH': r'"/a\\b\"\n\r\t"',
        'ESP_BOARD_DEV_EXAMPLE_NAME_STRING': '"0x140"',
    }
    for field in ('NUMBER', 'LIMIT'):
        assert f'/* Omitted ESP_BOARD_DEV_EXAMPLE_NAME_{field} because ' in header
        assert f'Omitted ESP_BOARD_DEV_EXAMPLE_NAME_{field} because ' in caplog.text
    assert 'OPTIONAL' not in header


@pytest.mark.parametrize(('name', 'fields', 'error', 'message'), [
    ('-1display', {}, ValueError, 'valid macro token'),
    ('display', {'invalid_suffix': None}, ValueError, 'invalid macro field suffix'),
    ('display', {'VALUE': 1.5}, TypeError, 'unsupported macro value type float'),
])
def test_defines_reject_invalid_inputs(write_defines, tmp_path, name, fields, error, message):
    path = tmp_path / HEADER_NAME
    with pytest.raises(error, match=message):
        write_defines(path, [('base', [_artifact(name, fields)])], logging.getLogger(__name__))
    assert not path.exists()


def test_defines_reject_macro_name_collisions_across_variants(write_defines, tmp_path):
    path = tmp_path / HEADER_NAME
    variants = [('base', [_artifact('display-1', {})]), ('rev', [_artifact('display_1', {})])]
    with pytest.raises(ValueError, match="'display-1' and 'display_1' both map to macro token 'DISPLAY_1'"):
        write_defines(path, variants, logging.getLogger(__name__))
    assert not path.exists()


@pytest.mark.parametrize('command', ['bmgr', 'gen-bmgr-config'])
@pytest.mark.parametrize('enabled', [False, True])
def test_idf_ext_forwards_gen_defines(bmgr_root, defines_board, tmp_path, monkeypatch, command, enabled):
    monkeypatch.syspath_prepend(str(bmgr_root))
    import idf_ext

    project_args = SimpleNamespace(project_dir=str(tmp_path))
    action = idf_ext.action_extensions({}, str(tmp_path))['actions'][command]
    option = next(opt for opt in action['options'] if '--gen-defines' in opt['names'])
    seen = []

    def fake_run(self, args, cached_boards=None):
        seen.append(args.gen_defines)
        return True

    monkeypatch.setattr(idf_ext.BoardConfigGenerator, 'run', fake_run)
    cli = click.Command(
        command,
        params=[click.Option(option['names'], is_flag=option['is_flag'])],
        callback=lambda **kwargs: action['callback'](command, None, project_args, board=str(defines_board), **kwargs),
    )
    cli.main(args=['--gen-defines'] if enabled else [], standalone_mode=False)
    assert seen == [enabled]
