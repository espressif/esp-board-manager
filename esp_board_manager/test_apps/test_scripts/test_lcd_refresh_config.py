# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.

"""Check LCD refresh configuration through parsing, C generation and IO metadata."""

import pytest


@pytest.fixture
def lcd_parse(bmgr_root, monkeypatch, request):
    monkeypatch.syspath_prepend(str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd
    from generators.utils.soc_capability_query import (
        clear_soc_capabilities,
        configure_soc_capabilities,
        current_soc_chip,
    )

    chip = getattr(request, 'param', 'esp32p4')
    monkeypatch.setattr(dev_display_lcd, 'get_idf_version', lambda: (6, 1, 0))
    configure_soc_capabilities(bmgr_root / 'private_inc' / 'soc_capability_catalog', '6.1.0', chip)
    try:
        assert current_soc_chip() is not None
        yield dev_display_lcd.parse
    finally:
        clear_soc_capabilities()


def _lcd_device(sub_type='spi', **options):
    # Each alignment divides one dimension only.
    width, height = 320, 294
    peripherals = []
    if sub_type == 'dsi':
        config = {'dpi_config': {'video_timing': {'h_size': width, 'v_size': height}}}
        peripherals = [{'dsi_name': 'dsi_display'}, {'ldo_name': 'ldo_display'}]
    elif sub_type in ('rgb', 'rgb_3wire_spi'):
        config = {'rgb_panel_config': {'timings': {'h_res': width, 'v_res': height}}}
    else:
        config = {'x_max': width, 'y_max': height}
        if sub_type == 'spi':
            peripherals = [{'spi_name': 'spi_display'}]
    config.update(options)
    return {
        'name': 'display_lcd', 'type': 'display_lcd', 'sub_type': sub_type,
        'config': config, 'peripherals': peripherals,
    }


def _assert_generated_config(bmgr_root, parsed, expected):
    from generators.config_generator import ConfigGenerator

    assert parsed['struct_type'] == 'dev_display_lcd_config_t'
    config = parsed['struct_init']
    generated = ConfigGenerator(bmgr_root).dict_to_c_initializer(config)
    for field, value in expected.items():
        assert config[field] == value
        literal = str(value).lower() if isinstance(value, bool) else value
        assert f'.{field} = {literal},' in generated


@pytest.mark.parametrize('sub_type', ['dsi', 'i80', 'spi', 'parlio', 'rgb', 'rgb_3wire_spi'])
@pytest.mark.parametrize('options, expected_io', [
    pytest.param({}, {}, id='defaults'),
    pytest.param({'area_align_x': 8, 'area_align_y': 7, 'te_gpio_num': 0,
                  'x_gap': 40, 'y_gap': 52, 'swap_xy': True, 'mirror_x': True},
                 {'te_gpio_num': 0}, id='explicit'),
])
def test_lcd_refresh_config_generates_config_and_io(bmgr_root, lcd_parse, sub_type, options, expected_io):
    from generators.board_metadata_generator import BoardMetadataGenerator

    device = _lcd_device(sub_type, **options)
    parsed = lcd_parse(device['name'], device)
    expected = {
        'area_align_x': 1, 'area_align_y': 1, 'te_gpio_num': -1,
        'x_gap': 0, 'y_gap': 0, 'swap_xy': False, 'mirror_x': False, 'mirror_y': False,
        **options,
    }
    _assert_generated_config(bmgr_root, parsed, expected)

    metadata = BoardMetadataGenerator().generate_metadata_dict(
        board_name='lcd_test_board',
        chip_name='esp32p4',
        device_artifacts=[{
            'name': device['name'], 'type': device['type'], 'sub_type': sub_type,
            'raw': device, 'result': parsed, 'parse_func': lcd_parse,
        }],
        peripheral_artifacts=[],
    )
    assert metadata['devices'][device['name']].get('io', {}) == expected_io


@pytest.mark.parametrize('field, value', [
    ('x_gap', -1), ('x_gap', 65536), ('x_gap', False),
    ('y_gap', '52'), ('y_gap', 3.5), ('y_gap', None),
    ('area_align_x', 0), ('area_align_x', -1), ('area_align_x', None),
    ('area_align_x', True), ('area_align_x', '8'), ('area_align_y', 7.0),
    ('area_align_x', 7), ('area_align_y', 8),
    ('te_gpio_num', False), ('te_gpio_num', '0'), ('te_gpio_num', 0.0),
    ('te_gpio_num', None), ('te_gpio_num', -2), ('te_gpio_num', 55),
])
def test_lcd_refresh_config_rejects_invalid_values(lcd_parse, field, value):
    device = _lcd_device(**{field: value})
    with pytest.raises(ValueError, match=field):
        lcd_parse(device['name'], device)


def test_dsi_mirror_y_and_single_axis_gap(bmgr_root, lcd_parse):
    device = _lcd_device('dsi', mirror_y=True, y_gap=12)
    parsed = lcd_parse(device['name'], device)
    _assert_generated_config(bmgr_root, parsed, {
        'swap_xy': False, 'mirror_x': False, 'mirror_y': True, 'x_gap': 0, 'y_gap': 12,
    })


def test_lcd_alignment_enforces_uint16_limit(lcd_parse):
    device = _lcd_device(x_max=65535, area_align_x=65535)
    assert lcd_parse(device['name'], device)['struct_init']['area_align_x'] == 65535

    device = _lcd_device(x_max=65536, area_align_x=65536)
    with pytest.raises(ValueError, match='area_align_x'):
        lcd_parse(device['name'], device)


@pytest.mark.parametrize('lcd_parse', ['esp32'], indirect=True)
@pytest.mark.parametrize('te_gpio_num', [-1, 34], ids=['nc', 'input-only'])
def test_lcd_te_accepts_nc_and_input_only_gpio(lcd_parse, te_gpio_num):
    device = _lcd_device(te_gpio_num=te_gpio_num)
    assert lcd_parse(device['name'], device)['struct_init']['te_gpio_num'] == te_gpio_num


@pytest.mark.parametrize('lcd_parse', ['esp32'], indirect=True)
def test_lcd_te_rejects_gpio_missing_from_soc(lcd_parse):
    device = _lcd_device(te_gpio_num=24)
    with pytest.raises(ValueError, match='te_gpio_num'):
        lcd_parse(device['name'], device)


@pytest.mark.parametrize('lcd_parse', ['esp32s31'], indirect=True)
@pytest.mark.parametrize('revision', [pytest.param(None, id='v1_0'), 'v1_2'])
def test_mosaico_lcd_refresh_config(bmgr_root, resolve_board_dir, lcd_parse, revision):
    from generators.amend import build_amend_plan, build_revision_overlay_plan
    from generators.utils.config_utils import load_yaml_with_includes

    board_dir = resolve_board_dir('esp_mosaico')
    overlay = None
    if revision:
        plan = build_amend_plan(board_dir, allow_board_revisions=True, board_manifest=True)
        overlay = build_revision_overlay_plan(revision, plan, None)
    board = load_yaml_with_includes(str(board_dir / 'board_devices.yaml'), amend_plan=overlay)
    device = next(device for device in board['devices'] if device['name'] == 'display_lcd')
    parsed = lcd_parse(device['name'], device)
    _assert_generated_config(bmgr_root, parsed, {'area_align_x': 4, 'area_align_y': 2, 'te_gpio_num': 43})
