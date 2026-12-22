# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.

"""Verify microphone geometry from board YAML through C generation."""

import re

import pytest
import yaml


@pytest.fixture
def audio_codec_parser(bmgr_root, monkeypatch):
    monkeypatch.syspath_prepend(str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec

    return dev_audio_codec


def _device(name, **config):
    return {
        'name': name,
        'type': 'audio_codec',
        'chip': 'es7210',
        'config': {'adc_enabled': True, 'adc_cfg': {'label': ['FL', 'RE', 'FR', 'NA']}, **config},
    }


def _point(adc_label_id, x=0, y=0, z=0):
    return {'adc_label_id': adc_label_id, 'x': x, 'y': y, 'z': z}


@pytest.fixture
def generated_audio_codec_configs(bmgr_root, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    devices = [
        _device('microphone', mic_coord=[_point(3, 0.025), _point(1, -0.025, 0.01, -0.02)]),
        _device('secondary', adc_cfg={'label': 'FC, RE, NA, SL, SR, BL, BR, FC'},
                mic_coord=[_point(8, y=0.025), _point(1, y=-0.025)]),
        _device('legacy', adc_cfg={'label': ['FL', 'RR']}),
        _device('empty', adc_enabled=False, dac_enabled=True, adc_cfg={}, mic_coord=[]),
    ]
    devices_yaml = tmp_path / 'board_devices.yaml'
    devices_yaml.write_text(yaml.safe_dump({'devices': devices}), encoding='utf-8')
    generator = BoardConfigGenerator(bmgr_root)
    generator.project_root = str(tmp_path)
    generator.process_devices(str(devices_yaml), {}, {})
    generated = tmp_path / 'components/gen_bmgr_codes/gen_board_device_config.c'
    return generated.read_text(encoding='utf-8')


def _config_initializer(generated, name):
    match = re.search(rf'dev_audio_codec_config_t esp_bmgr_{name}_cfg = \{{(.*?)^\}};',
                      generated, re.DOTALL | re.MULTILINE)
    assert match is not None, f'Missing codec configuration for {name}'
    return match.group(1)


@pytest.mark.parametrize(('name', 'expected_points'), [
    ('microphone', [(3, 0.025, 0, 0), (1, -0.025, 0.01, -0.02)]),
    ('secondary', [(8, 0, 0.025, 0), (1, 0, -0.025, 0)]),
])
def test_mic_coord_generates_native_adc_label_ids(generated_audio_codec_configs, name, expected_points):
    generated = generated_audio_codec_configs
    config = _config_initializer(generated, name)
    assert f'.mic_num = {len(expected_points)},' in config
    pointer = re.search(r'\.mic_coord = (?:&)?(\w+)(?:\[0\])?,', config)
    assert pointer is not None, f'Missing microphone coordinate pointer for {name}'
    array = re.search(rf'\b{pointer.group(1)}\[\] = \{{(.*?)^\}};', generated, re.DOTALL | re.MULTILINE)
    assert array is not None, f'Missing microphone coordinate array for {name}'
    number = r'([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)[fF]?'
    points = re.findall(
        rf'\.adc_label_id = (\d+),\s+\.x = {number},\s+\.y = {number},\s+\.z = {number}\s*[,}}]',
        array.group(1),
    )
    assert [tuple(map(float, point)) for point in points] == expected_points


@pytest.mark.parametrize('name', ['legacy', 'empty'])
def test_mic_coord_defaults_to_zero_count_and_null_pointer(generated_audio_codec_configs, name):
    config = _config_initializer(generated_audio_codec_configs, name)
    assert '.mic_num' not in config or '.mic_num = 0,' in config
    assert '.mic_coord' not in config or '.mic_coord = NULL,' in config


@pytest.mark.parametrize('config', [
    pytest.param({'mic_coord': [_point(0)]}, id='zero-id'),
    pytest.param({'mic_coord': [_point(-1)]}, id='negative-id'),
    pytest.param({'mic_coord': [_point(5)]}, id='id-past-label-list'),
    pytest.param({'mic_coord': [_point(True)]}, id='boolean-id'),
    pytest.param({'mic_coord': [_point('1')]}, id='string-id'),
    pytest.param({'mic_coord': [_point(2)]}, id='reference-label'),
    pytest.param({'mic_coord': [_point(4)]}, id='unused-label'),
    pytest.param({'mic_coord': [_point(1), _point(1, x=0.025)]}, id='duplicate-id'),
    pytest.param({'adc_cfg': {}, 'mic_coord': [_point(1)]}, id='missing-label-list'),
    pytest.param({'adc_cfg': {'label': ['UNKNOWN']}, 'mic_coord': [_point(1)]}, id='unknown-label'),
    pytest.param({'adc_cfg': {'label': ['FC'] * 9}, 'mic_coord': [_point(1)]}, id='too-many-labels'),
    pytest.param({'adc_enabled': False, 'mic_coord': [_point(1)]}, id='adc-disabled'),
    pytest.param({'mic_coord': [[0, 0, 0]]}, id='missing-label-id'),
    pytest.param({'mic_coord': [{'adc_label_id': 1, 'x': 0, 'y': 0}]}, id='missing-coordinate'),
    pytest.param({'mic_coord': [_point(1, x=True)]}, id='boolean-coordinate'),
    pytest.param({'mic_coord': [_point(1, x='0.025')]}, id='string-coordinate'),
    pytest.param({'mic_coord': [_point(1, x=float('nan'))]}, id='nan-coordinate'),
    pytest.param({'mic_coord': [_point(1, y=float('inf'))]}, id='infinite-coordinate'),
    pytest.param({'mic_coord': [_point(1, z=1e39)]}, id='float-overflow'),
])
def test_mic_coord_rejects_invalid_geometry(audio_codec_parser, config):
    with pytest.raises(ValueError, match=r'config\.mic_coord'):
        audio_codec_parser.parse('microphone', _device('microphone', **config))
