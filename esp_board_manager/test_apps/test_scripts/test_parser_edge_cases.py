"""
Tests for parser edge cases and generation behavior regressions.
"""

import json
from pathlib import Path
import re
import sys

import pytest


def _configure_adc_soc_limits(tmp_path, bmgr_root, limits):
    sys.path.insert(0, str(bmgr_root))
    from generators.utils import soc_capability_query

    catalog_dir = tmp_path / 'soc_capability_catalog'
    catalog_dir.mkdir()
    (catalog_dir / 'index.json').write_text(
        json.dumps({
            'schemaVersion': 1,
            'catalogSchemaVersion': 3,
            'profiles': [
                {'id': '5.5', 'version': '5.5.0', 'path': 'idf_5_5.json'},
            ],
        }),
        encoding='utf-8',
    )
    (catalog_dir / 'idf_5_5.json').write_text(
        json.dumps({
            'schemaVersion': 3,
            'capabilityDefs': {},
            'hardwareLimitDefs': {},
            'profile': {'id': '5.5'},
            'chips': {
                'esp32s3': {
                    'capabilities': {},
                    'gpio': {'validInput': [], 'validOutput': []},
                    'hardwareLimits': limits,
                },
            },
        }),
        encoding='utf-8',
    )
    soc_capability_query.configure_soc_capabilities(catalog_dir, '5.5.0', 'esp32s3')
    return soc_capability_query

def test_adc_continuous_patterns_reject_single_unit_conv_mode_for_mixed_units(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    with pytest.raises(ValueError, match='conv_mode cannot be single-unit'):
        mod.parse(
            'adc_audio_in',
            {
                'role': 'continuous',
                'config': {
                    'patterns': [
                        {
                            'unit': 'ADC_UNIT_1',
                            'channel': 4,
                            'atten': 'ADC_ATTEN_DB_0',
                            'bit_width': 'ADC_BITWIDTH_DEFAULT',
                        },
                        {
                            'unit': 'ADC_UNIT_2',
                            'channel': 0,
                            'atten': 'ADC_ATTEN_DB_0',
                            'bit_width': 'ADC_BITWIDTH_DEFAULT',
                        },
                    ],
                    'conv_mode': 'ADC_CONV_SINGLE_UNIT_1',
                },
            },
        )

def test_adc_oneshot_rejects_list_channel_id(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    with pytest.raises(ValueError, match='must be a single integer'):
        mod.parse(
            'adc_oneshot',
            {
                'role': 'oneshot',
                'config': {
                    'unit_id': 'ADC_UNIT_1',
                    'channel_id': [4],
                },
            },
        )

def test_adc_oneshot_accepts_numeric_bit_width(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    result = mod.parse(
        'adc_oneshot',
        {
            'role': 'oneshot',
            'config': {
                'unit_id': 'ADC_UNIT_1',
                'channel_id': 4,
                'bit_width': 17,
            },
        },
    )

    chan_cfg = result['struct_init']['cfg']['oneshot']['chan_cfg']
    assert chan_cfg['bitwidth'] == 17


@pytest.mark.parametrize(
    'clk_src',
    ['ADC_RTC_CLK_SRC_DEFAULT', 'ADC_DIGI_CLK_SRC_DEFAULT'],
)
def test_adc_oneshot_accepts_rtc_and_digital_clock_sources(bmgr_root, clk_src):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    result = mod.parse(
        'adc_oneshot',
        {
            'role': 'oneshot',
            'config': {
                'unit_id': 'ADC_UNIT_1',
                'channel_id': 0,
                'clk_src': clk_src,
            },
        },
    )

    unit_cfg = result['struct_init']['cfg']['oneshot']['unit_cfg']
    assert unit_cfg['clk_src'] == clk_src


def test_adc_oneshot_uses_driver_selected_default_clock_source(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    result = mod.parse(
        'adc_oneshot',
        {
            'role': 'oneshot',
            'config': {
                'unit_id': 'ADC_UNIT_1',
                'channel_id': 0,
            },
        },
    )

    unit_cfg = result['struct_init']['cfg']['oneshot']['unit_cfg']
    assert unit_cfg['clk_src'] == 0


@pytest.mark.parametrize('clk_src', [0, '0'])
def test_adc_oneshot_accepts_numeric_zero_clock_source(bmgr_root, clk_src):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    result = mod.parse(
        'adc_oneshot',
        {
            'role': 'oneshot',
            'config': {
                'unit_id': 'ADC_UNIT_1',
                'channel_id': 0,
                'clk_src': clk_src,
            },
        },
    )

    unit_cfg = result['struct_init']['cfg']['oneshot']['unit_cfg']
    assert unit_cfg['clk_src'] == 0


@pytest.mark.parametrize('bit_width', [True, -1])
def test_adc_oneshot_rejects_invalid_numeric_bit_width(bmgr_root, bit_width):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    with pytest.raises(ValueError, match='Invalid ADC bit width value'):
        mod.parse(
            'adc_oneshot',
            {
                'role': 'oneshot',
                'config': {
                    'unit_id': 'ADC_UNIT_1',
                    'channel_id': 4,
                    'bit_width': bit_width,
                },
            },
        )

def test_adc_continuous_single_unit_accepts_matching_explicit_conv_mode(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    result = mod.parse(
        'adc_audio_in',
        {
            'role': 'continuous',
            'config': {
                'unit_id': 'ADC_UNIT_1',
                'atten': 'ADC_ATTEN_DB_0',
                'bit_width': 'ADC_BITWIDTH_DEFAULT',
                'channel_list': [4],
                'conv_mode': 'ADC_CONV_SINGLE_UNIT_1',
            },
        },
    )

    assert result['struct_init']['cfg']['continuous']['conv_mode'] == 'ADC_CONV_SINGLE_UNIT_1'


def test_adc_continuous_accepts_numeric_bit_widths(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    single_unit_result = mod.parse(
        'adc_audio_in',
        {
            'role': 'continuous',
            'config': {
                'unit_id': 'ADC_UNIT_1',
                'channel_list': [4],
                'bit_width': 17,
            },
        },
    )
    single_unit_cfg = single_unit_result['struct_init']['cfg']['continuous']['cfg']['single_unit']
    assert single_unit_cfg['bit_width'] == 17

    pattern_result = mod.parse(
        'adc_audio_in',
        {
            'role': 'continuous',
            'config': {
                'patterns': [
                    {
                        'unit': 'ADC_UNIT_1',
                        'channel': 4,
                        'bit_width': 17,
                    },
                ],
            },
        },
    )
    patterns_cfg = pattern_result['struct_init']['cfg']['continuous']['cfg']['patterns']
    assert patterns_cfg[0]['bit_width'] == 17

def test_adc_parser_does_not_consume_soc_limits(tmp_path, bmgr_root):
    soc_capability_query = _configure_adc_soc_limits(
        tmp_path,
        bmgr_root,
        {
            'adc.pattern_length_max': 2,
            'adc.unit_count': 1,
            'adc.max_channel_count': 4,
        },
    )
    from peripherals.periph_adc import periph_adc as mod

    try:
        continuous_result = mod.parse(
            'adc_audio_in',
            {
                'role': 'continuous',
                'config': {
                    'unit_id': 'ADC_UNIT_2',
                    'channel_list': [0, 1, 4],
                },
            },
        )
        oneshot_result = mod.parse(
            'adc_oneshot',
            {
                'role': 'oneshot',
                'config': {
                    'unit_id': 'ADC_UNIT_2',
                    'channel_id': 4,
                },
            },
        )
    finally:
        soc_capability_query.clear_soc_capabilities()

    single_unit = continuous_result['struct_init']['cfg']['continuous']['cfg']['single_unit']
    assert single_unit['unit_id'] == 'ADC_UNIT_2'
    assert single_unit['channel_id'] == [0, 1, 4]
    oneshot_cfg = oneshot_result['struct_init']['cfg']['oneshot']
    assert oneshot_cfg['unit_cfg']['unit_id'] == 'ADC_UNIT_2'
    assert oneshot_cfg['channel_id'] == 4


def test_adc_unknown_soc_catalog_does_not_block_unit_or_channel(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from generators.utils import soc_capability_query
    from peripherals.periph_adc import periph_adc as mod

    soc_capability_query.clear_soc_capabilities()

    result = mod.parse(
        'adc_oneshot',
        {
            'role': 'oneshot',
            'config': {
                'unit_id': 'ADC_UNIT_2',
                'channel_id': 99,
            },
        },
    )

    oneshot_cfg = result['struct_init']['cfg']['oneshot']
    assert oneshot_cfg['unit_cfg']['unit_id'] == 'ADC_UNIT_2'
    assert oneshot_cfg['channel_id'] == 99


def test_fs_fat_sdmmc_accepts_zero_slot_flags(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_fs_fat import dev_fs_fat as mod

    result = mod.parse(
        'fs_sdcard',
        {
            'type': 'fs_fat',
            'sub_type': 'sdmmc',
            'config': {
                'sub_config': {
                    'slot_flags': 0,
                },
            },
        },
    )

    assert result['struct_init']['sub_cfg']['sdmmc']['slot_flags'] == 0


def test_littlefs_flash_parses_native_vfs_config(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_littlefs import dev_littlefs as mod

    result = mod.parse(
        'littlefs',
        {
            'type': 'littlefs',
            'sub_type': 'flash',
            'config': {
                'vfs_config': {
                    'base_path': '/littlefs',
                    'partition_label': 'storage',
                    'format_if_mount_failed': False,
                    'read_only': False,
                    'dont_mount': False,
                    'grow_on_mount': True,
                },
            },
        },
    )

    littlefs_cfg = result['struct_init']['vfs_config']
    assert littlefs_cfg['base_path'] == '/littlefs'
    assert littlefs_cfg['partition_label'] == 'storage'
    assert littlefs_cfg['partition'] is None
    assert littlefs_cfg['grow_on_mount'] is True


def test_littlefs_sdmmc_accepts_zero_slot_flags(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_littlefs import dev_littlefs as mod

    result = mod.parse(
        'littlefs',
        {
            'type': 'littlefs',
            'sub_type': 'sdmmc',
            'config': {
                'vfs_config': {
                    'base_path': '/littlefs',
                    'partition_label': 'ignored_for_sd',
                },
                'sub_config': {
                    'frequency': 'SDMMC_FREQ_DEFAULT',
                    'slot_flags': 0,
                },
            },
        },
    )

    littlefs_cfg = result['struct_init']['vfs_config']
    assert littlefs_cfg['partition_label'] is None
    assert result['struct_init']['sub_cfg']['sdmmc']['slot_flags'] == 0


def test_littlefs_spi_resolves_spi_master_peripheral(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_littlefs import dev_littlefs as mod

    result = mod.parse(
        'littlefs',
        {
            'type': 'littlefs',
            'sub_type': 'spi',
            'peripherals': [
                {
                    'name': 'sd_spi_bus',
                },
            ],
            'config': {
                'sub_config': {
                    'cs_gpio_num': 10,
                    'frequency': 'SDMMC_FREQ_DEFAULT',
                },
            },
        },
        {
            'sd_spi_bus': SimpleNamespace(type='spi', role='master'),
        },
    )

    spi_cfg = result['struct_init']['sub_cfg']['spi']
    assert spi_cfg['cs_gpio_num'] == 10
    assert spi_cfg['spi_bus_name'] == 'sd_spi_bus'


def test_littlefs_spi_requires_peripheral_context(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_littlefs import dev_littlefs as mod

    with pytest.raises(ValueError, match='peripheral validation context'):
        mod.parse(
            'littlefs',
            {
                'type': 'littlefs',
                'sub_type': 'spi',
                'peripherals': [{'name': 'sd_spi_bus'}],
                'config': {},
            },
        )


def test_littlefs_spi_reports_bad_peripheral_reference(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_littlefs import dev_littlefs as mod

    with pytest.raises(ValueError, match='checked references'):
        mod.parse(
            'littlefs',
            {
                'type': 'littlefs',
                'sub_type': 'spi',
                'peripherals': [{'name': 'i2c_master'}],
                'config': {},
            },
            {
                'i2c_master': SimpleNamespace(type='i2c', role='master'),
            },
        )


def test_littlefs_spi_reports_missing_peripheral_reference(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_littlefs import dev_littlefs as mod

    with pytest.raises(ValueError, match='missing references'):
        mod.parse(
            'littlefs',
            {
                'type': 'littlefs',
                'sub_type': 'spi',
                'peripherals': [{'name': 'sd_spi_bus'}],
                'config': {},
            },
            {},
        )


def test_littlefs_rejects_runtime_handles(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_littlefs import dev_littlefs as mod

    with pytest.raises(ValueError, match='runtime handle fields'):
        mod.parse(
            'littlefs',
            {
                'type': 'littlefs',
                'sub_type': 'flash',
                'config': {
                    'vfs_config': {
                        'base_path': '/littlefs',
                        'sdcard': 'card',
                    },
                },
            },
        )


def test_littlefs_rejects_read_only_format_or_grow(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_littlefs import dev_littlefs as mod

    with pytest.raises(ValueError, match='format_if_mount_failed'):
        mod.parse(
            'littlefs',
            {
                'type': 'littlefs',
                'sub_type': 'flash',
                'config': {
                    'vfs_config': {
                        'read_only': True,
                        'format_if_mount_failed': True,
                    },
                },
            },
        )

    with pytest.raises(ValueError, match='grow_on_mount'):
        mod.parse(
            'littlefs',
            {
                'type': 'littlefs',
                'sub_type': 'flash',
                'config': {
                    'vfs_config': {
                        'read_only': True,
                        'grow_on_mount': True,
                    },
                },
            },
        )


def test_peripheral_yaml_rejects_duplicate_names(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.peripheral_parser import PeripheralParser
    from generators.utils.yaml_utils import BoardConfigYamlError

    periph_yaml = tmp_path / 'board_peripherals.yaml'
    periph_yaml.write_text(
        '''
peripherals:
  - name: gpio_power
    type: gpio
    config: {}
  - name: gpio_power
    type: gpio
    config: {}
''',
        encoding='utf-8',
    )

    parser = PeripheralParser(bmgr_root)
    with pytest.raises(BoardConfigYamlError, match="duplicate peripheral name 'gpio_power'"):
        parser.parse_peripherals_yaml(str(periph_yaml))


def test_device_yaml_rejects_duplicate_names(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.device_parser import DeviceParser
    from generators.utils.yaml_utils import BoardConfigYamlError

    device_yaml = tmp_path / 'board_devices.yaml'
    device_yaml.write_text(
        '''
devices:
  - name: display_lcd
    type: display_lcd
    config: {}
  - name: display_lcd
    type: display_lcd
    config: {}
''',
        encoding='utf-8',
    )

    parser = DeviceParser(bmgr_root)
    with pytest.raises(BoardConfigYamlError, match="duplicate device name 'display_lcd'"):
        parser.parse_devices_yaml_legacy(str(device_yaml), peripherals_dict={})


def test_adc_continuous_single_unit_accepts_legacy_channel_id(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    result = mod.parse(
        'adc_audio_in',
        {
            'role': 'continuous',
            'config': {
                'unit_id': 'ADC_UNIT_1',
                'channel_id': [4],
            },
        },
    )

    single_unit = result['struct_init']['cfg']['continuous']['cfg']['single_unit']
    assert single_unit['channel_id'] == [4]


def test_adc_continuous_single_unit_rejects_channel_list_and_legacy_channel_id(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_adc import periph_adc as mod

    with pytest.raises(ValueError, match='channel_list.*legacy.*channel_id'):
        mod.parse(
            'adc_audio_in',
            {
                'role': 'continuous',
                'config': {
                    'unit_id': 'ADC_UNIT_1',
                    'channel_list': [4],
                    'channel_id': [4],
                },
            },
        )


def test_adc_schema_demotes_cross_role_fields_to_debug(bmgr_root, caplog):
    """Cross-role config keys (e.g. oneshot's `channel_id` in a continuous ADC)
    must NOT surface as user-facing WARNINGs — they are part of the type-wide
    union of valid ADC keys, so :class:`PeripheralSchemaValidator` reports
    them via a debug log instead. This avoids noisy false positives when an
    amend swaps role and keeps real typos visible as WARNINGs.
    """
    import logging

    sys.path.insert(0, str(bmgr_root))
    from generators.schema_validator import PeripheralSchemaValidator

    validator = PeripheralSchemaValidator(bmgr_root / 'peripherals')

    # `channel_id` belongs to oneshot's role-specific schema; supplying it for
    # role=continuous used to raise a WARNING. With the unified type-wide
    # validation policy we demote it to a debug log on the validator's logger.
    with caplog.at_level(logging.DEBUG, logger=validator.logger.name):
        continuous_issues = validator.validate_config(
            'adc',
            {'unit_id': 'ADC_UNIT_1', 'channel_id': [4]},
            'adc_audio_in',
            role='continuous',
        )
    assert continuous_issues == []
    debug_msgs = [r.getMessage() for r in caplog.records
                  if r.levelno == logging.DEBUG and 'channel_id' in r.getMessage()]
    assert debug_msgs, (
        f'Expected a debug message mentioning channel_id, got records: '
        f'{[(r.levelname, r.getMessage()) for r in caplog.records]}'
    )

    # `channel_id` is legitimate for role=oneshot — no warning, no demotion.
    oneshot_issues = validator.validate_config(
        'adc',
        {'unit_id': 'ADC_UNIT_1', 'channel_id': 4},
        'adc_oneshot',
        role='oneshot',
    )
    assert oneshot_issues == []

    # A genuinely unknown key (in neither role's schema) must still WARN with a fuzzy suggestion.
    typo_issues = validator.validate_config(
        'adc',
        {'unit_id': 'ADC_UNIT_1', 'channel_id_typoz': [4]},
        'adc_typoz',
        role='continuous',
    )
    assert len(typo_issues) == 1
    assert typo_issues[0].key_path == 'channel_id_typoz'


@pytest.mark.parametrize(
    ('sub_type', 'config'),
    [
        ('dsi', {
            'frame_format': 'RGB888',
            'data_endian': 'LCD_RGB_DATA_ENDIAN_LITTLE',
        }),
        ('spi', {
            'frame_format': 'RGB565_LE',
            'lcd_panel_config': {'data_endian': 'LCD_RGB_DATA_ENDIAN_LITTLE'},
        }),
        ('rgb', {
            'frame_format': 'RGB565_LE',
            'data_endian': 'LCD_RGB_DATA_ENDIAN_BIG',
        }),
        ('rgb_3wire_spi', {
            'frame_format': 'RGB565_LE',
            'lcd_panel_config': {'data_endian': 'LCD_RGB_DATA_ENDIAN_LITTLE'},
        }),
        ('parlio', {
            'frame_format': 'RGB565_BE',
            'lcd_panel_config': {'data_endian': 'LCD_RGB_DATA_ENDIAN_BIG'},
        }),
        ('i80', {
            'frame_format': 'RGB565_BE',
            'panel_config': {'data_endian': 'LCD_RGB_DATA_ENDIAN_BIG'},
        }),
    ],
)
def test_display_lcd_schema_accepts_frame_format_and_data_endian(
        bmgr_root, sub_type, config):
    """LCD template keys must remain configurable instead of warning as unknown."""
    sys.path.insert(0, str(bmgr_root))
    from generators.schema_validator import DeviceSchemaValidator

    validator = DeviceSchemaValidator(bmgr_root / 'devices')

    assert validator.validate_config(
        device_type='display_lcd',
        sub_type=sub_type,
        config=config,
        device_name='display_lcd',
    ) == []


def test_i2c_rejects_lp_port_with_regular_clk_source(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_i2c import periph_i2c as mod

    with pytest.raises(ValueError, match='incompatible with LP I2C port'):
        mod.parse(
            'i2c_master',
            {
                'config': {
                    'port': 'LP_I2C_NUM_0',
                    'clk_source': 'I2C_CLK_SRC_DEFAULT',
                    'pins': {
                        'sda': 1,
                        'scl': 2,
                    },
                },
            },
        )

def test_i2c_rejects_regular_port_with_lp_clk_source(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_i2c import periph_i2c as mod

    with pytest.raises(ValueError, match='incompatible with regular I2C port'):
        mod.parse(
            'i2c_master',
            {
                'config': {
                    'port': 0,
                    'clk_source': 'LP_I2C_SCLK_DEFAULT',
                    'pins': {
                        'sda': 1,
                        'scl': 2,
                    },
                },
            },
        )

def test_i2c_basic_parse_returns_i2c_master_bus_config(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_i2c import periph_i2c as mod

    result = mod.parse(
        'i2c_master',
        {
            'config': {
                'port': 0,
                'pins': {
                    'sda': 18,
                    'scl': 23,
                },
            },
        },
    )

    assert result['struct_type'] == 'i2c_master_bus_config_t'
    assert result['struct_init']['i2c_port'] == 'I2C_NUM_0'
    assert result['struct_init']['sda_io_num'] == 18
    assert result['struct_init']['scl_io_num'] == 23

def test_i2c_numeric_port_maps_to_lp_enum_when_number_is_in_lp_range(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_i2c import periph_i2c as mod

    class SocWithTwoHpAndOneLpI2c:
        def supports(self, key, default=False):
            return True if key == 'i2c.lp_supported' else default

        def limit(self, key, default=None):
            limits = {
                'i2c.instance_count': 3,
                'i2c.hp_instance_count': 2,
                'i2c.lp_instance_count': 1,
            }
            return limits.get(key, default)

    monkeypatch.setattr(mod, 'current_soc', lambda: SocWithTwoHpAndOneLpI2c())

    result = mod.parse(
        'i2c_lp',
        {
            'config': {
                'port': 2,
                'pins': {
                    'sda': 1,
                    'scl': 2,
                },
            },
        },
    )

    assert result['struct_init']['i2c_port'] == 'LP_I2C_NUM_0'
    assert result['struct_init']['lp_source_clk'] == 'LP_I2C_SCLK_DEFAULT'
    assert 'clk_source' not in result['struct_init']

def test_i2c_rejects_lp_port_when_soc_lacks_lp_i2c(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_i2c import periph_i2c as mod

    class SocWithoutLpI2c:
        def supports(self, key, default=False):
            return False

        def limit(self, key, default=None):
            return 0 if key == 'i2c.lp_instance_count' else default

    monkeypatch.setattr(mod, 'current_soc', lambda: SocWithoutLpI2c())

    with pytest.raises(ValueError, match='LP I2C.*i2c_master'):
        mod.parse(
            'i2c_master',
            {
                'config': {
                    'port': 'LP_I2C_NUM_0',
                    'pins': {
                        'sda': 1,
                        'scl': 2,
                    },
                },
            },
        )

def test_i2c_rejects_lp_port_when_soc_support_flag_is_false(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_i2c import periph_i2c as mod

    class SocWithoutLpI2cSupportFlag:
        def supports(self, key, default=False):
            return False if key == 'i2c.lp_supported' else default

        def limit(self, key, default=None):
            return default

    monkeypatch.setattr(mod, 'current_soc', lambda: SocWithoutLpI2cSupportFlag())

    with pytest.raises(ValueError, match='LP I2C.*i2c_master'):
        mod.parse(
            'i2c_master',
            {
                'config': {
                    'port': 'LP_I2C_NUM_0',
                    'pins': {
                        'sda': 1,
                        'scl': 2,
                    },
                },
            },
        )

def test_i2c_allows_lp_port_when_soc_catalog_is_unknown(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_i2c import periph_i2c as mod

    result = mod.parse(
        'i2c_master',
        {
            'config': {
                'port': 'LP_I2C_NUM_0',
                'pins': {
                    'sda': 1,
                    'scl': 2,
                },
            },
        },
    )

    assert result['struct_init']['i2c_port'] == 'LP_I2C_NUM_0'
    assert result['struct_init']['lp_source_clk'] == 'LP_I2C_SCLK_DEFAULT'
def test_spi_bus_dma_burst_size_is_idf6_only(bmgr_root, monkeypatch, capsys):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_spi import periph_spi as mod

    cfg = {
        'config': {
            'spi_bus_config': {
                'spi_port': 1,
                'mosi_io_num': 1,
                'miso_io_num': 2,
                'sclk_io_num': 3,
                'dma_burst_size': 64,
            },
        },
    }

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 1, 0))
    result = mod.parse('spi_master', cfg)
    assert result['struct_init']['spi_bus_config']['dma_burst_size'] == 64

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 0, 1))
    result = mod.parse('spi_master', cfg)
    assert 'dma_burst_size' not in result['struct_init']['spi_bus_config']
    assert 'requires ESP-IDF v6.1' in capsys.readouterr().out

def test_dsi_clock_lane_force_hs_is_idf6_only(bmgr_root, monkeypatch, capsys):
    sys.path.insert(0, str(bmgr_root))
    from peripherals.periph_dsi import periph_dsi as mod

    cfg = {
        'config': {
            'bus_id': 0,
            'data_lanes': 2,
            'phy_clk_src': 0,
            'lane_bit_rate_mbps': 1000,
            'flags': {
                'clock_lane_force_hs': True,
            },
        },
    }

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 0, 1))
    result = mod.parse('dsi_panel', cfg)
    assert result['struct_init']['flags']['clock_lane_force_hs'] is True

    # v6.0.0 does not have the flags member yet, it was added in v6.0.1
    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 0, 0))
    result = mod.parse('dsi_panel', cfg)
    assert 'flags' not in result['struct_init']
    assert 'requires ESP-IDF v6.0.1' in capsys.readouterr().out

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (5, 5, 4))
    result = mod.parse('dsi_panel', cfg)
    assert 'flags' not in result['struct_init']
    assert 'requires ESP-IDF v6.0.1' in capsys.readouterr().out

def test_dependency_manager_treats_null_devices_as_empty(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.dependency_manager import DependencyManager

    dev_yaml = tmp_path / 'board_devices.yaml'
    dev_yaml.write_text('# Devices Configuration\ndevices:\n', encoding='utf-8')

    manager = DependencyManager(bmgr_root)
    assert manager.extract_device_dependencies(str(dev_yaml)) == {}

def test_m5stack_tab5_display_dependencies_include_st7121(bmgr_root, resolve_board_dir):
    sys.path.insert(0, str(bmgr_root))
    from generators.dependency_manager import DependencyManager

    dev_yaml = resolve_board_dir('m5stack_tab5') / 'board_devices.yaml'

    manager = DependencyManager(bmgr_root)
    dependencies = manager.extract_device_dependencies(str(dev_yaml))

    assert dependencies['espressif/esp_lcd_st7121'] == '*'

def test_process_peripherals_rejects_unsupported_role_from_public_enum_list(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    generator = BoardConfigGenerator(bmgr_root)
    generator.set_project_dir(str(tmp_path))

    board_yaml = bmgr_root / 'test_apps' / 'components' / 'test_component_2' / 'path1' / 'test_board_c' / 'board_peripherals.yaml'
    with pytest.raises(ValueError, match="Unsupported peripheral role 'console'"):
        generator.process_peripherals(str(board_yaml))

def test_process_devices_codegen_emits_chip_in_descriptors_and_handles(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    periph_yaml = tmp_path / 'board_peripherals.yaml'
    periph_yaml.write_text('peripherals: []\n', encoding='utf-8')

    dev_yaml = tmp_path / 'board_devices.yaml'
    dev_yaml.write_text(
        """
devices:
  - name: motor_driver
    type: custom
    chip: mx16161
    config:
      test_int: 123
""".strip()
        + '\n',
        encoding='utf-8',
    )

    generator = BoardConfigGenerator(bmgr_root)
    generator.set_project_dir(str(tmp_path))

    peripherals_dict, periph_name_map, _ = generator.process_peripherals(str(periph_yaml))
    generator.process_devices(str(dev_yaml), peripherals_dict, periph_name_map)

    config_c = (tmp_path / 'components' / 'gen_bmgr_codes' / 'gen_board_device_config.c').read_text(encoding='utf-8')
    handles_c = (tmp_path / 'components' / 'gen_bmgr_codes' / 'gen_board_device_handles.c').read_text(encoding='utf-8')

    assert '.chip = "mx16161",' in config_c
    assert '.chip = "mx16161",' in handles_c


def test_process_devices_preserves_explicit_adc_name_binding(bmgr_root, tmp_path):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    dev_yaml = tmp_path / 'board_devices.yaml'
    dev_yaml.write_text(
        '''
devices:
  - name: audio_adc
    type: audio_codec
    chip: internal
    config:
      adc_enabled: true
    peripherals:
      - adc_name: microphone_input
'''.lstrip(),
        encoding='utf-8',
    )
    generator = BoardConfigGenerator(bmgr_root)
    generator.set_project_dir(str(tmp_path))
    generator.process_devices(
        str(dev_yaml),
        {'microphone_input': SimpleNamespace(type='adc', config={})},
        {'microphone_input': 'microphone_input'},
    )

    generated = (tmp_path / 'components' / 'gen_bmgr_codes' / 'gen_board_device_config.c').read_text(
        encoding='utf-8'
    )
    assert '.periph_name = "microphone_input",' in generated

def test_camera_dvp_requires_i2c_peripheral(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_camera import dev_camera as mod

    with pytest.raises(ValueError, match='requires an i2c peripheral'):
        mod.parse(
            'camera',
            {
                'type': 'camera',
                'sub_type': 'dvp',
                'config': {
                    'dvp_config': {},
                },
                'peripherals': [],
            },
        )

def test_button_gpio_rejects_legacy_gpio_name_and_events_keys(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_button import dev_button as mod

    with pytest.raises(ValueError, match="Legacy 'events' is no longer supported"):
        mod.parse(
            'gpio_button_0',
            {
                'type': 'button',
                'sub_type': 'gpio',
                'config': {
                    'events': {
                        'press_down': True,
                    },
                    'gpio_name': 'gpio_button',
                },
                'peripherals': [
                    {'name': 'gpio_button'},
                ],
            },
        )


@pytest.mark.parametrize('reference', [{'name': 'gpio_legacy'}, 'gpio_legacy'])
def test_button_legacy_name_and_string_references_warn(bmgr_root, caplog, reference):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_button import dev_button

    with caplog.at_level('WARNING'):
        result = dev_button.parse(
            'legacy_button',
            {
                'type': 'button',
                'sub_type': 'gpio',
                'config': {},
                'peripherals': [reference],
            },
            peripherals_dict={
                'gpio_legacy': SimpleNamespace(type='gpio', config={'pin': 1}),
            },
        )

    assert result['struct_init']['sub_cfg']['gpio']['gpio_name'] == 'gpio_legacy'
    assert 'legacy gpio peripheral inference' in caplog.text

def test_button_gpio_requires_top_level_gpio_peripheral(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_button import dev_button as mod

    with pytest.raises(ValueError, match="Legacy 'config.gpio_name' is no longer supported"):
        mod.parse(
            'gpio_button_0',
            {
                'type': 'button',
                'sub_type': 'gpio',
                'config': {
                    'events_cfg': {
                        'press_down': True,
                    },
                    'gpio_name': 'gpio_button',
                },
            },
        )

def test_button_adc_requires_top_level_adc_peripheral(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_button import dev_button as mod

    with pytest.raises(ValueError, match="Legacy 'config.adc_name' is no longer supported"):
        mod.parse(
            'adc_button_0',
            {
                'type': 'button',
                'sub_type': 'adc_single',
                'config': {
                    'adc_name': 'adc_oneshot',
                    'button_index': 0,
                    'min_voltage': 0,
                    'max_voltage': 500,
                },
            },
        )


def test_button_gpio_resolves_explicit_gpio_name_without_prefix(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_button import dev_button as mod

    result = mod.parse(
        'button_0',
        {
            'type': 'button',
            'sub_type': 'gpio',
            'config': {'events_cfg': {}},
            'peripherals': [{'gpio_name': 'panel_enable'}],
        },
        peripherals_dict={'panel_enable': SimpleNamespace(type='gpio', config={'pin': 4})},
    )
    assert result['struct_init']['sub_cfg']['gpio']['gpio_name'] == 'panel_enable'


def test_button_gpio_rejects_explicit_binding_with_wrong_type(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_button import dev_button as mod

    with pytest.raises(ValueError, match='must have type gpio'):
        mod.parse(
            'button_0',
            {
                'type': 'button',
                'sub_type': 'gpio',
                'config': {},
                'peripherals': [{'gpio_name': 'panel_enable'}],
            },
            peripherals_dict={'panel_enable': SimpleNamespace(type='i2c', config={})},
        )


def test_button_error_keeps_original_device_name_when_event_arrays_are_configured(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_button import dev_button as mod

    with pytest.raises(ValueError, match=r'Button device button_0 references undefined peripheral'):
        mod.parse(
            'button_0',
            {
                'type': 'button',
                'sub_type': 'gpio',
                'config': {'events_cfg': {'long_press_up_time': [3000]}},
                'peripherals': [{'gpio_name': 'missing_gpio'}],
            },
            peripherals_dict={},
        )


@pytest.mark.parametrize(
    ('sub_type', 'binding_key', 'legacy_name'),
    [
        ('gpio', 'gpio_name', 'gpio_legacy'),
        ('adc_single', 'adc_name', 'adc_legacy'),
    ],
)
def test_button_rejects_explicit_and_legacy_binding_for_same_role(
        bmgr_root, sub_type, binding_key, legacy_name):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_button import dev_button as mod

    periph_type = 'gpio' if sub_type == 'gpio' else 'adc'
    with pytest.raises(ValueError, match=f'cannot mix {binding_key}'):
        mod.parse(
            'button_0',
            {
                'type': 'button',
                'sub_type': sub_type,
                'config': {},
                'peripherals': [
                    {binding_key: 'button_input'},
                    {'name': legacy_name},
                ],
            },
            peripherals_dict={
                'button_input': SimpleNamespace(type=periph_type),
                legacy_name: SimpleNamespace(type=periph_type),
            },
        )


def test_device_parser_keeps_custom_label_name_as_user_data(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from generators.device_parser import DeviceParser

    reference = {'name': 'gpio_line', 'label_name': 'speaker'}
    assert DeviceParser.normalize_peripheral_reference(reference, 'custom') == reference
    assert DeviceParser.normalize_peripheral_reference(reference, 'power_ctrl', 'custom') == reference


def test_audio_codec_resolves_explicit_pa_and_reset_names(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    result = mod.parse(
        'audio_dac',
        {
            'type': 'audio_codec',
            'chip': 'es8311',
            'config': {'dac_enabled': True},
            'peripherals': [
                {'pa_name': 'enable_line', 'active_level': 1},
                {'reset_name': 'codec_line', 'active_level': 0},
            ],
        },
        peripherals_dict={
            'enable_line': SimpleNamespace(type='gpio', config={'pin': 12}),
            'codec_line': SimpleNamespace(type='gpio', config={'pin': 13}),
        },
    )
    assert result['struct_init']['pa_peripheral']['name'] == 'enable_line'
    assert result['struct_init']['reset_peripheral']['name'] == 'codec_line'


@pytest.mark.parametrize('binding', ['pa_name', 'reset_name'])
@pytest.mark.parametrize('pin', [-1, 32768, 65535, 2147483647, True, '65'])
def test_audio_codec_rejects_gpio_outside_signed_port(bmgr_root, binding, pin):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    with pytest.raises(ValueError, match='0.*32767'):
        mod.parse('audio_dac', {
            'type': 'audio_codec', 'chip': 'es8311',
            'config': {'dac_enabled': True},
            'peripherals': [{binding: 'control', 'active_level': 1}],
        }, peripherals_dict={'control': SimpleNamespace(type='gpio', config={'pin': pin})})


@pytest.mark.parametrize('binding,member', [('pa_name', 'pa_peripheral'), ('reset_name', 'reset_peripheral')])
@pytest.mark.parametrize('pin', [0, 65, 32767])
def test_audio_codec_preserves_gpio_port_boundaries(bmgr_root, binding, member, pin):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    result = mod.parse('audio_dac', {
        'type': 'audio_codec', 'chip': 'es8311',
        'config': {'dac_enabled': True},
        'peripherals': [{binding: 'control', 'active_level': 1}],
    }, peripherals_dict={'control': SimpleNamespace(type='gpio', config={'pin': pin})})
    assert result['struct_init'][member]['port'] == pin


def test_audio_codec_rejects_duplicate_explicit_pa_bindings(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    peripherals = {
        'enable_a': SimpleNamespace(type='gpio', config={'pin': 12}),
        'enable_b': SimpleNamespace(type='gpio', config={'pin': 13}),
    }
    with pytest.raises(ValueError, match='multiple PA GPIO'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [
                    {'pa_name': 'enable_a', 'active_level': 1},
                    {'pa_name': 'enable_b', 'active_level': 1},
                ],
            },
            peripherals_dict=peripherals,
        )

def test_camera_csi_allows_missing_ldo_when_dont_init_ldo_false(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_camera import dev_camera as mod

    result = mod.parse(
        'camera',
        {
            'type': 'camera',
            'sub_type': 'csi',
            'config': {
                'csi_config': {
                    'dont_init_ldo': False,
                },
            },
            'peripherals': [
                {'name': 'i2c_master', 'frequency': 400000},
            ],
        },
    )

    assert result['struct_init']['sub_cfg']['csi']['ldo_name'] == ''

def test_camera_csi_requires_ldo_when_dont_init_ldo_true(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_camera import dev_camera as mod

    with pytest.raises(ValueError, match='requires an ldo peripheral'):
        mod.parse(
            'camera',
            {
                'type': 'camera',
                'sub_type': 'csi',
                'config': {
                    'csi_config': {
                        'dont_init_ldo': True,
                    },
                },
                'peripherals': [
                    {'name': 'i2c_master', 'frequency': 400000},
                ],
            },
        )

def test_display_lcd_dsi_finds_dsi_and_ldo_without_order_dependency(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    peripherals_dict = {
        'ldo_panel': object(),
        'dsi_panel': object(),
    }

    result = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': 'dsi',
            'config': {
                'dbi_config': {},
                'dpi_config': {},
            },
            'peripherals': [
                {'name': 'ldo_panel'},
                {'name': 'dsi_panel'},
            ],
        },
        peripherals_dict=peripherals_dict,
    )

    dsi_cfg = result['struct_init']['sub_cfg']['dsi']
    assert dsi_cfg['ldo_name'] == 'ldo_panel'
    assert dsi_cfg['dsi_name'] == 'dsi_panel'
    assert dsi_cfg['dpi_config']['in_color_format'] == 'LCD_COLOR_FMT_RGB565'

def test_display_lcd_spi_fallback_uses_generic_spi_prefix(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    peripherals_dict = {
        'spi_bus_custom': object(),
    }

    result = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': 'spi',
            'config': {
                'io_spi_config': {},
            },
        },
        peripherals_dict=peripherals_dict,
    )

    assert result['struct_init']['sub_cfg']['spi']['spi_name'] == 'spi_bus_custom'


def test_display_lcd_explicit_spi_name_uses_exact_type_without_fallback(bmgr_root, caplog):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    with caplog.at_level('WARNING'):
        result = mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd', 'type': 'display_lcd', 'sub_type': 'spi',
                'config': {'io_spi_config': {}},
                'peripherals': [{'spi_name': 'panel_bus'}],
            },
            peripherals_dict={'panel_bus': SimpleNamespace(type='spi')},
        )
    assert result['struct_init']['sub_cfg']['spi']['spi_name'] == 'panel_bus'
    assert not caplog.records


def test_display_lcd_legacy_global_spi_fallback_warns(bmgr_root, caplog):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    with caplog.at_level('WARNING'):
        mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd', 'type': 'display_lcd', 'sub_type': 'spi',
                'config': {'io_spi_config': {}},
            },
            peripherals_dict={'spi_bus': SimpleNamespace(type='spi')},
        )
    assert 'legacy global SPI fallback' in caplog.text


def test_camera_explicit_i2c_name_uses_actual_type(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_camera import dev_camera as mod

    result = mod.parse(
        'camera',
        {
            'type': 'camera', 'sub_type': 'dvp',
            'config': {'dvp_config': {}},
            'peripherals': [{'i2c_name': 'sensor_bus'}],
        },
        peripherals_dict={'sensor_bus': SimpleNamespace(type='i2c')},
    )
    assert result['struct_init']['sub_cfg']['dvp']['i2c_name'] == 'sensor_bus'


def test_lcd_touch_explicit_i2c_name_uses_actual_type(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_lcd_touch import dev_lcd_touch as mod

    result = mod.parse(
        'lcd_touch',
        {
            'type': 'lcd_touch', 'sub_type': 'i2c', 'config': {},
            'peripherals': [{'i2c_name': 'touch_bus', 'i2c_addr': 0xBA}],
        },
        peripherals_dict={'touch_bus': SimpleNamespace(type='i2c')},
    )
    assert result['struct_init']['sub_cfg']['i2c']['i2c_name'] == 'touch_bus'


def test_gpio_expander_explicit_i2c_name_uses_actual_type(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_gpio_expander import dev_gpio_expander as mod

    result = mod.parse(
        'expander',
        {
            'type': 'gpio_expander', 'config': {},
            'peripherals': [{'i2c_name': 'expander_bus', 'i2c_addr': 0x70}],
        },
        peripherals_dict={'expander_bus': SimpleNamespace(type='i2c')},
    )
    assert result['struct_init']['i2c_name'] == 'expander_bus'


def test_power_ctrl_gpio_resolves_explicit_gpio_name(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_power_ctrl import dev_power_ctrl as mod

    result = mod.parse(
        'panel_power',
        {
            'type': 'power_ctrl', 'sub_type': 'gpio', 'config': {},
            'peripherals': [{'gpio_name': 'panel_enable', 'active_level': 1}],
        },
        peripherals_dict={'panel_enable': SimpleNamespace(type='gpio')},
    )
    assert result['struct_init']['sub_cfg']['gpio']['gpio_name'] == 'panel_enable'


def test_power_ctrl_gpio_skips_type_validation_without_peripherals_dict(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_power_ctrl import dev_power_ctrl as mod

    result = mod.parse(
        'panel_power',
        {
            'type': 'power_ctrl', 'sub_type': 'gpio', 'config': {},
            'peripherals': [{'gpio_name': 'panel_enable', 'active_level': 1}],
        },
    )
    assert result['struct_init']['sub_cfg']['gpio']['gpio_name'] == 'panel_enable'


@pytest.mark.parametrize(
    ('module_name', 'device_type', 'binding_key', 'peripheral_type', 'expected_key'),
    [
        ('dev_gpio_ctrl', 'gpio_ctrl', 'gpio_name', 'gpio', 'gpio_name'),
        ('dev_ledc_ctrl', 'ledc_ctrl', 'ledc_name', 'ledc', 'ledc_name'),
    ],
)
def test_control_devices_resolve_explicit_binding_names(
        bmgr_root, module_name, device_type, binding_key, peripheral_type, expected_key):
    from types import SimpleNamespace
    import importlib

    sys.path.insert(0, str(bmgr_root))
    mod = importlib.import_module(f'devices.{module_name}.{module_name}')
    result = mod.parse(
        'control',
        {
            'type': device_type,
            'config': {},
            'peripherals': [{binding_key: 'control_line'}],
        },
        peripherals_dict={'control_line': SimpleNamespace(type=peripheral_type)},
    )
    assert result['struct_init'][expected_key] == 'control_line'


@pytest.mark.parametrize('module_name, device_type', [
    ('dev_fs_fat', 'fs_fat'),
    ('dev_littlefs', 'littlefs'),
])
def test_spi_filesystems_resolve_explicit_spi_name(bmgr_root, module_name, device_type):
    from types import SimpleNamespace
    import importlib

    sys.path.insert(0, str(bmgr_root))
    mod = importlib.import_module(f'devices.{module_name}.{module_name}')
    result = mod.parse(
        'storage',
        {
            'type': device_type, 'sub_type': 'spi',
            'config': {'sub_config': {}},
            'peripherals': [{'spi_name': 'storage_bus'}],
        },
        peripherals_dict={'storage_bus': SimpleNamespace(type='spi', role='master')},
    )
    assert result['struct_init']['sub_cfg']['spi']['spi_bus_name'] == 'storage_bus'

def test_display_lcd_spi_psram_dma_direct_is_idf61_only(bmgr_root, monkeypatch, capsys):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    cfg = {
        'name': 'display_lcd',
        'type': 'display_lcd',
        'sub_type': 'spi',
        'config': {
            'io_spi_config': {
                'flags': {
                    'psram_dma_direct': True,
                },
            },
        },
        'peripherals': [
            {'name': 'spi_master'},
        ],
    }

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 1, 0))
    result = mod.parse('display_lcd', cfg, peripherals_dict={'spi_master': object()})
    flags = result['struct_init']['sub_cfg']['spi']['io_spi_config']['flags']
    assert flags['psram_dma_direct'] is True

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 0, 1))
    result = mod.parse('display_lcd', cfg, peripherals_dict={'spi_master': object()})
    flags = result['struct_init']['sub_cfg']['spi']['io_spi_config']['flags']
    assert 'psram_dma_direct' not in flags
    assert 'requires ESP-IDF v6.1' in capsys.readouterr().out

def test_display_lcd_i80_allow_pd_is_idf6_only(bmgr_root, monkeypatch, capsys):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    cfg = {
        'name': 'display_lcd',
        'type': 'display_lcd',
        'sub_type': 'i80',
        'config': {
            'bus_config': {
                'flags': {
                    'allow_pd': True,
                },
            },
        },
    }

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 0, 1))
    result = mod.parse('display_lcd', cfg)
    bus_cfg = result['struct_init']['sub_cfg']['i80']['bus_config']
    assert bus_cfg['flags']['allow_pd'] is True

    # v6.0.0 does not have the allow_pd flag yet, it was added in v6.0.1
    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 0, 0))
    result = mod.parse('display_lcd', cfg)
    bus_cfg = result['struct_init']['sub_cfg']['i80']['bus_config']
    assert 'flags' not in bus_cfg
    assert 'requires ESP-IDF v6.0.1' in capsys.readouterr().out

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (5, 5, 4))
    result = mod.parse('display_lcd', cfg)
    bus_cfg = result['struct_init']['sub_cfg']['i80']['bus_config']
    assert 'flags' not in bus_cfg
    assert 'requires ESP-IDF v6.0.1' in capsys.readouterr().out


def test_display_lcd_spi_frame_format_tracks_raw_data_endian_presence(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    base_config = {
        'name': 'display_lcd',
        'type': 'display_lcd',
        'sub_type': 'spi',
        'config': {'io_spi_config': {}},
        'peripherals': [{'name': 'spi_master'}],
    }

    omitted = mod.parse('display_lcd', base_config, peripherals_dict={'spi_master': object()})
    explicit = mod.parse(
        'display_lcd',
        {
            **base_config,
            'config': {
                'io_spi_config': {},
                'lcd_panel_config': {'data_endian': 'LCD_RGB_DATA_ENDIAN_LITTLE'},
            },
        },
        peripherals_dict={'spi_master': object()},
    )

    assert omitted['struct_init']['frame_format'] == 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_BE'
    assert explicit['struct_init']['frame_format'] == 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_LE'


def test_display_lcd_spi_frame_format_override_is_allowed_when_endian_is_unresolved(bmgr_root, caplog):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    with caplog.at_level('WARNING'):
        result = mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd',
                'type': 'display_lcd',
                'sub_type': 'spi',
                'config': {
                    'frame_format': 'RGB565_LE',
                    'io_spi_config': {},
                },
                'peripherals': [{'name': 'spi_master'}],
            },
            peripherals_dict={'spi_master': object()},
        )

    assert result['struct_init']['frame_format'] == 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_LE'
    assert 'differs from automatically inferred format RGB565_BE' in caplog.text


@pytest.mark.parametrize(
    'config, error',
    [
        ({'frame_format': 'UNKNOWN', 'io_spi_config': {}}, 'frame_format must be one of'),
    ],
)
def test_display_lcd_spi_frame_format_rejects_invalid_override(bmgr_root, config, error):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    with pytest.raises(ValueError, match=error):
        mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd',
                'type': 'display_lcd',
                'sub_type': 'spi',
                'config': config,
                'peripherals': [{'name': 'spi_master'}],
            },
            peripherals_dict={'spi_master': object()},
        )


@pytest.mark.parametrize('sub_type', ['rgb', 'rgb_3wire_spi'])
@pytest.mark.parametrize(
    'idf_version, rgb_panel_config, bits_per_pixel, expected',
    [
        ((5, 5, 0), {}, 16, 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_LE'),
        ((6, 0, 0), {'in_color_format': 'LCD_COLOR_FMT_RGB888'}, 16,
         'DEV_DISPLAY_LCD_FRAME_FORMAT_BGR888'),
    ],
)
def test_display_lcd_rgb_frame_format_uses_version_specific_raw_fields(
        bmgr_root, monkeypatch, sub_type, idf_version, rgb_panel_config, bits_per_pixel, expected):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    monkeypatch.setattr(mod, 'get_idf_version', lambda: idf_version)
    result = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': sub_type,
            'config': {
                'bits_per_pixel': bits_per_pixel,
                'rgb_panel_config': rgb_panel_config,
            },
        },
    )

    assert result['struct_init']['frame_format'] == expected


def test_display_lcd_rgb_3wire_spi_top_level_bpp_prefers_framebuffer_over_panel_config(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 0, 0))

    explicit = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': 'rgb_3wire_spi',
            'config': {
                'bits_per_pixel': 16,
                'lcd_panel_config': {'bits_per_pixel': 18},
                'rgb_panel_config': {'in_color_format': 'LCD_COLOR_FMT_RGB565'},
            },
        },
    )
    assert explicit['struct_init']['bits_per_pixel'] == 16
    assert explicit['struct_init']['sub_cfg']['rgb_3wire_spi']['panel_config']['bits_per_pixel'] == 18

    derived = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': 'rgb_3wire_spi',
            'config': {
                'lcd_panel_config': {'bits_per_pixel': 18},
                'rgb_panel_config': {'in_color_format': 'LCD_COLOR_FMT_RGB888'},
            },
        },
    )
    assert derived['struct_init']['bits_per_pixel'] == 24
    assert derived['struct_init']['sub_cfg']['rgb_3wire_spi']['panel_config']['bits_per_pixel'] == 18


def test_display_lcd_dsi_frame_format_warns_on_conflicting_override(bmgr_root, caplog):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    with caplog.at_level('WARNING'):
        result = mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd',
                'type': 'display_lcd',
                'sub_type': 'dsi',
                'config': {
                    'frame_format': 'RGB888',
                    'dbi_config': {},
                    'dpi_config': {'in_color_format': 'LCD_COLOR_FMT_RGB565'},
                },
                'peripherals': [{'name': 'dsi_panel'}, {'name': 'ldo_panel'}],
            },
            peripherals_dict={'dsi_panel': object(), 'ldo_panel': object()},
        )

    assert result['struct_init']['frame_format'] == 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB888'
    assert 'differs from automatically inferred format RGB565_LE' in caplog.text


@pytest.mark.parametrize(
    'idf_version, pixel_format, in_color_format, expected',
    [
        ((5, 4, 4), 'LCD_COLOR_PIXEL_FORMAT_RGB565', 'LCD_COLOR_FMT_RGB888',
         'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB888'),
        ((5, 5, 4), 'LCD_COLOR_PIXEL_FORMAT_RGB888', 'LCD_COLOR_FMT_RGB565',
         'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_LE'),
        ((6, 0, 0), None, 'LCD_COLOR_FMT_RGB888',
         'DEV_DISPLAY_LCD_FRAME_FORMAT_BGR888'),
    ],
)
def test_display_lcd_dsi_frame_format_uses_effective_input_format(
        bmgr_root, monkeypatch, caplog, idf_version, pixel_format, in_color_format, expected):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    monkeypatch.setattr(mod, 'get_idf_version', lambda: idf_version)
    dpi_config = {'in_color_format': in_color_format}
    if pixel_format is not None:
        dpi_config['pixel_format'] = pixel_format
    with caplog.at_level('WARNING'):
        result = mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd',
                'type': 'display_lcd',
                'sub_type': 'dsi',
                'config': {
                    'dbi_config': {},
                    'dpi_config': dpi_config,
                },
                'peripherals': [{'name': 'dsi_panel'}, {'name': 'ldo_panel'}],
            },
            peripherals_dict={'dsi_panel': object(), 'ldo_panel': object()},
        )

    assert result['struct_init']['frame_format'] == expected
    if pixel_format is not None and pixel_format.replace('LCD_COLOR_PIXEL_FORMAT_', '') != in_color_format.replace('LCD_COLOR_FMT_', ''):
        assert 'in_color_format overrides pixel_format' in caplog.text


def test_display_lcd_dsi_legacy_pixel_format_populates_effective_idf5_formats(
        bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (5, 5, 4))
    result = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': 'dsi',
            'config': {
                'dbi_config': {},
                'dpi_config': {'pixel_format': 'LCD_COLOR_PIXEL_FORMAT_RGB888'},
            },
            'peripherals': [{'name': 'dsi_panel'}, {'name': 'ldo_panel'}],
        },
        peripherals_dict={'dsi_panel': object(), 'ldo_panel': object()},
    )

    dpi_config = result['struct_init']['sub_cfg']['dsi']['dpi_config']
    assert dpi_config['in_color_format'] == 'LCD_COLOR_FMT_RGB888'
    assert dpi_config['out_color_format'] == 'LCD_COLOR_FMT_RGB888'
    assert result['struct_init']['frame_format'] == 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB888'


@pytest.mark.parametrize(
    'config_extra, dpi_config, expected_bpp',
    [
        ({}, {}, 16),
        ({}, {'in_color_format': 'LCD_COLOR_FMT_RGB888'}, 24),
        (
            {},
            {
                'in_color_format': 'LCD_COLOR_FMT_RGB565',
                'out_color_format': 'LCD_COLOR_FMT_RGB888',
            },
            24,
        ),
        ({}, {'pixel_format': 'LCD_COLOR_PIXEL_FORMAT_RGB666'}, 18),
        ({'bits_per_pixel': 24}, {'in_color_format': 'LCD_COLOR_FMT_RGB565'}, 24),
    ],
)
def test_display_lcd_dsi_bits_per_pixel_defaults_from_dpi_color_format(
        bmgr_root, config_extra, dpi_config, expected_bpp):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    config = {
        'dbi_config': {},
        'dpi_config': dpi_config,
        **config_extra,
    }
    result = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': 'dsi',
            'config': config,
            'peripherals': [{'dsi_name': 'dsi_panel'}, {'ldo_name': 'ldo_panel'}],
        },
    )

    assert result['struct_init']['bits_per_pixel'] == expected_bpp


def test_display_lcd_i80_frame_format_applies_swap_color_bytes(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    result = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': 'i80',
            'config': {
                'panel_config': {'data_endian': 'LCD_RGB_DATA_ENDIAN_LITTLE'},
                'io_config': {'flags': {'swap_color_bytes': True}},
            },
        },
    )

    assert result['struct_init']['frame_format'] == 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_BE'


def test_display_lcd_i80_frame_format_override_wins_over_transfer_derived_value(bmgr_root, caplog):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    with caplog.at_level('WARNING'):
        result = mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd',
                'type': 'display_lcd',
                'sub_type': 'i80',
                'config': {
                    'frame_format': 'RGB565_BE',
                    'panel_config': {'data_endian': 'LCD_RGB_DATA_ENDIAN_BIG'},
                    'io_config': {'flags': {'swap_color_bytes': True}},
                },
            },
        )

    assert result['struct_init']['frame_format'] == 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_BE'
    assert 'differs from automatically inferred format RGB565_LE' in caplog.text


def test_display_lcd_parlio_frame_format_override_warns_when_auto_derivation_is_unavailable(bmgr_root, caplog):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    with caplog.at_level('WARNING'):
        result = mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd',
                'type': 'display_lcd',
                'sub_type': 'parlio',
                'config': {'frame_format': 'RGB888'},
            },
        )

    assert result['struct_init']['frame_format'] == 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB888'
    assert 'differs from automatically inferred format UNKNOWN' in caplog.text


def test_display_lcd_i80_frame_format_warns_when_color_bits_are_reversed(bmgr_root, caplog):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    with caplog.at_level('WARNING'):
        result = mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd',
                'type': 'display_lcd',
                'sub_type': 'i80',
                'config': {
                    'io_config': {'flags': {'reverse_color_bits': True}},
                },
            },
        )

    assert result['struct_init']['frame_format'] == 'DEV_DISPLAY_LCD_FRAME_FORMAT_UNKNOWN'
    assert 'reverse_color_bits' in caplog.text


def test_lcd_lvgl_rejects_non_rgb565_frame_formats(bmgr_root):
    source = (bmgr_root / 'test_apps' / 'main' / 'test_dev_lcd_init.c').read_text(encoding='utf-8')

    assert 'static bool lcd_frame_format_is_rgb565' in source
    assert 'if (!lcd_frame_format_is_rgb565(lcd_cfg->frame_format))' in source


def test_display_lcd_parlio_rejects_known_idf_before_5_5(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (5, 4, 3))

    with pytest.raises(ValueError, match='parlio requires ESP-IDF v5.5'):
        mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd',
                'type': 'display_lcd',
                'sub_type': 'parlio',
                'config': {},
            },
        )

def test_display_lcd_rgb_idf6_uses_color_formats_and_user_fbs_func(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 0, 0))

    result = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': 'rgb',
            'config': {
                'rgb_panel_config': {
                    'data_width': 16,
                    'in_color_format': 'LCD_COLOR_FMT_RGB565',
                    'out_color_format': 'LCD_COLOR_FMT_RGB565',
                    'user_fbs_func': 'lcd_rgb_user_fbs',
                    'data_gpio_nums': [8, 9, 10, 11],
                    'timings': {
                        'h_res': 800,
                        'v_res': 480,
                    },
                },
            },
        },
    )

    rgb_cfg = result['struct_init']['sub_cfg']['rgb']
    panel_cfg = rgb_cfg['panel_config']
    assert rgb_cfg['user_fbs_func'] == 'lcd_rgb_user_fbs'
    assert panel_cfg['in_color_format'] == 'LCD_COLOR_FMT_RGB565'
    assert panel_cfg['out_color_format'] == 'LCD_COLOR_FMT_RGB565'
    assert 'bits_per_pixel' not in panel_cfg
    assert panel_cfg['data_gpio_nums'] == [8, 9, 10, 11]
    assert result['struct_init']['lcd_width'] == 800
    assert result['struct_init']['lcd_height'] == 480

def test_display_lcd_rgb_idf5_rejects_user_fbs_func(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (5, 5, 0))

    with pytest.raises(ValueError, match='user_fbs_func requires ESP-IDF v6.0'):
        mod.parse(
            'display_lcd',
            {
                'name': 'display_lcd',
                'type': 'display_lcd',
                'sub_type': 'rgb',
                'config': {
                    'rgb_panel_config': {
                        'user_fbs_func': 'lcd_rgb_user_fbs',
                    },
                },
            },
        )

def test_display_lcd_rgb_3wire_spi_parses_line_unions_and_reuses_rgb_config(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_display_lcd import dev_display_lcd as mod

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (5, 5, 0))

    result = mod.parse(
        'display_lcd',
        {
            'name': 'display_lcd',
            'type': 'display_lcd',
            'sub_type': 'rgb_3wire_spi',
            'config': {
                'io_3wire_spi_config': {
                    'io_expander_name': 'io_expander',
                    'line_config': {
                        'cs_io_type': 'IO_TYPE_EXPANDER',
                        'cs_expander_pin': 1,
                        'cs_gpio_num': 99,
                        'scl_io_type': 'IO_TYPE_GPIO',
                        'scl_gpio_num': 2,
                        'sda_io_type': 'IO_TYPE_GPIO',
                        'sda_gpio_num': 3,
                    },
                },
                'rgb_panel_config': {
                    'data_gpio_nums': [8, 9, 10, 11],
                    'timings': {
                        'h_res': 480,
                        'v_res': 480,
                    },
                },
                'lcd_panel_config': {
                    'vendor_config': 'auto',
                    'auto_del_panel_io': True,
                },
            },
        },
    )

    cfg = result['struct_init']['sub_cfg']['rgb_3wire_spi']
    line_config = cfg['io_3wire_spi_config']['line_config']
    assert cfg['io_expander_name'] == 'io_expander'
    assert line_config['cs_io_type'] == 'IO_TYPE_EXPANDER'
    assert line_config['cs_expander_pin'] == 1
    assert 'cs_gpio_num' not in line_config
    assert line_config['scl_gpio_num'] == 2
    assert line_config['sda_gpio_num'] == 3
    assert line_config['io_expander'] is None
    assert cfg['rgb_panel_config']['data_gpio_nums'] == [8, 9, 10, 11]
    assert cfg['panel_config']['vendor_config'] is None
    assert cfg['auto_del_panel_io'] is True
    assert result['struct_init']['lcd_width'] == 480
    assert result['struct_init']['lcd_height'] == 480

def test_lcd_touch_i2c_uses_8bit_addrs_and_i2c_sub_config(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_lcd_touch import dev_lcd_touch as mod

    result = mod.parse(
        'lcd_touch',
        {
            'type': 'lcd_touch',
            'chip': 'gt911',
            'sub_type': 'i2c',
            'config': {
                'io_i2c_config': {
                    'scl_speed_hz': 400000,
                },
                'touch_config': {
                    'x_max': 480,
                    'y_max': 320,
                },
            },
            'peripherals': [
                {'name': 'i2c_master', 'i2c_addr': [0xBA, 0x2C]},
            ],
        },
        peripherals_dict={'i2c_master': object()},
    )

    assert result['struct_type'] == 'dev_lcd_touch_config_t'
    assert result['struct_init']['sub_type'] == 'i2c'
    assert result['struct_init']['touch_config']['x_max'] == 480
    i2c_cfg = result['struct_init']['sub_cfg']['i2c']
    assert i2c_cfg['i2c_name'] == 'i2c_master'
    assert i2c_cfg['i2c_addr_count'] == 2
    assert i2c_cfg['i2c_addr'] == ['0xba', '0x2c', '0x00', '0x00']
    assert i2c_cfg['io_i2c_config']['dev_addr'] == 0
    assert i2c_cfg['io_i2c_config']['scl_speed_hz'] == 400000

def test_lcd_touch_i2c_transaction_timeout_is_idf61_only(bmgr_root, monkeypatch, capsys):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_lcd_touch import dev_lcd_touch as mod

    cfg = {
        'type': 'lcd_touch',
        'chip': 'gt911',
        'sub_type': 'i2c',
        'config': {
            'io_i2c_config': {
                'transaction_timeout_ms': 50,
            },
        },
        'peripherals': [
            {'name': 'i2c_master', 'i2c_addr': 0xBA},
        ],
    }

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 1, 0))
    result = mod.parse('lcd_touch', cfg, peripherals_dict={'i2c_master': object()})
    io_cfg = result['struct_init']['sub_cfg']['i2c']['io_i2c_config']
    assert io_cfg['transaction_timeout_ms'] == 50

    monkeypatch.setattr(mod, 'get_idf_version', lambda: (6, 0, 1))
    result = mod.parse('lcd_touch', cfg, peripherals_dict={'i2c_master': object()})
    io_cfg = result['struct_init']['sub_cfg']['i2c']['io_i2c_config']
    assert 'transaction_timeout_ms' not in io_cfg
    assert 'requires ESP-IDF v6.1' in capsys.readouterr().out

def test_display_lcd_dsi_deinit_disables_dma2d_before_panel_delete(bmgr_root):
    source = (
        bmgr_root
        / 'devices'
        / 'dev_display_lcd'
        / 'dev_display_lcd_sub_dsi.c'
    ).read_text(encoding='utf-8')
    deinit = source[
        source.index('int dev_display_lcd_sub_dsi_deinit_with_config'):
        source.index('int dev_display_lcd_sub_dsi_deinit(void *device_handle)')
    ]

    disable_pos = deinit.index('esp_lcd_dpi_panel_disable_dma2d')
    delete_pos = deinit.index('esp_lcd_panel_del')
    assert disable_pos < delete_pos

def test_lcd_touch_i2c_rejects_7bit_addr(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_lcd_touch import dev_lcd_touch as mod

    with pytest.raises(ValueError, match='8-bit left-shifted address'):
        mod.parse(
            'lcd_touch',
            {
                'type': 'lcd_touch',
                'chip': 'gt911',
                'sub_type': 'i2c',
                'config': {},
                'peripherals': [
                    {'name': 'i2c_master', 'i2c_addr': 0x5D},
                ],
            },
            peripherals_dict={'i2c_master': object()},
        )

def test_lcd_touch_i2c_requires_explicit_addr(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_lcd_touch import dev_lcd_touch as mod

    with pytest.raises(ValueError, match='I2C peripheral requires i2c_addr'):
        mod.parse(
            'lcd_touch',
            {
                'type': 'lcd_touch',
                'chip': 'gt911',
                'sub_type': 'i2c',
                'config': {
                    'io_i2c_config': {},
                },
                'peripherals': [
                    {'name': 'i2c_master'},
                ],
            },
            peripherals_dict={'i2c_master': object()},
        )

def test_lcd_touch_i2c_requires_i2c_peripheral_entry(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_lcd_touch import dev_lcd_touch as mod

    with pytest.raises(ValueError, match='requires one I2C peripheral entry in peripherals'):
        mod.parse(
            'lcd_touch',
            {
                'type': 'lcd_touch',
                'chip': 'gt911',
                'sub_type': 'i2c',
                'config': {},
            },
            peripherals_dict={'i2c_master': object()},
        )

def test_lcd_touch_i2c_requires_i2c_peripheral_name(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_lcd_touch import dev_lcd_touch as mod

    with pytest.raises(ValueError, match='I2C peripheral requires name'):
        mod.parse(
            'lcd_touch',
            {
                'type': 'lcd_touch',
                'chip': 'gt911',
                'sub_type': 'i2c',
                'config': {},
                'peripherals': [
                    {'i2c_addr': 0xBA},
                ],
            },
            peripherals_dict={'i2c_master': object()},
        )

def test_lcd_touch_spi_is_reserved_for_now(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_lcd_touch import dev_lcd_touch as mod

    with pytest.raises(ValueError, match='reserved but not implemented yet'):
        mod.parse(
            'lcd_touch_spi',
            {
                'type': 'lcd_touch',
                'chip': 'xpt2046',
                'sub_type': 'spi',
                'config': {},
            },
        )

def test_generate_kconfig_allows_external_only_boards(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    generator = BoardConfigGenerator(bmgr_root)
    generator.gen_codes_dir = tmp_path / 'gen_codes'

    external_board = tmp_path / 'custom_board'
    external_board.mkdir()

    result = generator.generate_kconfig({
        'custom_board': str(external_board),
    })

    assert result is True

    kconfig_content = (generator.gen_codes_dir / 'Kconfig.in').read_text(encoding='utf-8')
    assert 'menu "Board Selection"' not in kconfig_content
    assert 'config ESP_BOARD_NAME' not in kconfig_content
    assert 'config ESP_BOARD_CUSTOM_BOARD' not in kconfig_content
    assert 'menu "Peripheral Support"' in kconfig_content

@pytest.mark.parametrize('selected_board', ['esp_box_3', 'custom_board'])
def test_generate_selected_board_kconfig_projbuild_defines_current_board_only(bmgr_root, tmp_path, selected_board):
    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    generator = BoardConfigGenerator(bmgr_root)

    result = generator.generate_selected_board_kconfig_projbuild(
        selected_board=selected_board,
        project_root=str(tmp_path),
    )

    assert result is True

    projbuild_path = tmp_path / 'components' / 'gen_bmgr_codes' / 'Kconfig.projbuild'
    projbuild_content = projbuild_path.read_text(encoding='utf-8')
    board_macro = f'ESP_BOARD_{selected_board.upper().replace("-", "_")}'

    assert f'config {board_macro}' in projbuild_content
    assert '    bool\n    default y' in projbuild_content
    assert 'config ESP_BOARD_NAME' in projbuild_content
    assert f'    default "{selected_board}"' in projbuild_content


def test_generate_selected_board_kconfig_projbuild_appends_board_and_amend_kconfig(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator
    from generators.amend import AmendPlan, AmendFragment, KIND_KCONFIG_PROJBUILD

    board_dir = tmp_path / 'board'
    amend_dir = tmp_path / 'amend'
    board_dir.mkdir()
    amend_dir.mkdir()
    (board_dir / 'Kconfig.projbuild').write_text(
        'menu "board options"\nconfig BOARD_LOCAL_FEATURE\n    bool "Board local feature"\nendmenu\n',
        encoding='utf-8',
    )
    amend_kconfig = amend_dir / 'Kconfig.projbuild'
    amend_kconfig.write_text(
        'menu "amend options"\nconfig AMEND_LOCAL_FEATURE\n    bool "Amend local feature"\nendmenu\n',
        encoding='utf-8',
    )

    generator = BoardConfigGenerator(bmgr_root)
    # Inject a minimal AmendPlan whose only fragment is the amend-root
    # Kconfig.projbuild; this is the same shape build_amend_plan() would
    # produce for ``apply: [Kconfig.projbuild]``.
    generator.amend_plan = AmendPlan(
        amend_dir=amend_dir,
        manifest_path=amend_dir / 'board_amend.yaml',
        fragments=[
            AmendFragment(
                kind=KIND_KCONFIG_PROJBUILD,
                resolved_path=amend_kconfig,
                raw_item='Kconfig.projbuild',
                item_index=0,
            ),
        ],
    )

    result = generator.generate_selected_board_kconfig_projbuild(
        selected_board='custom_board',
        project_root=str(tmp_path),
        board_path=str(board_dir),
    )

    assert result is True

    projbuild_path = tmp_path / 'components' / 'gen_bmgr_codes' / 'Kconfig.projbuild'
    projbuild_content = projbuild_path.read_text(encoding='utf-8')

    assert 'config ESP_BOARD_CUSTOM_BOARD' in projbuild_content
    assert '# --- Board Kconfig.projbuild:' in projbuild_content
    assert 'config BOARD_LOCAL_FEATURE' in projbuild_content
    assert '# --- Amend Kconfig (apply[0] = ' in projbuild_content
    assert 'config AMEND_LOCAL_FEATURE' in projbuild_content
    assert projbuild_content.index('config ESP_BOARD_CUSTOM_BOARD') < projbuild_content.index('config BOARD_LOCAL_FEATURE')
    assert projbuild_content.index('config BOARD_LOCAL_FEATURE') < projbuild_content.index('config AMEND_LOCAL_FEATURE')


def test_generate_selected_board_kconfig_projbuild_skips_empty_extra_kconfigs(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    board_dir = tmp_path / 'board'
    board_dir.mkdir()
    (board_dir / 'Kconfig.projbuild').write_text('\n', encoding='utf-8')

    generator = BoardConfigGenerator(bmgr_root)

    result = generator.generate_selected_board_kconfig_projbuild(
        selected_board='custom_board',
        project_root=str(tmp_path),
        board_path=str(board_dir),
    )

    assert result is True

    projbuild_path = tmp_path / 'components' / 'gen_bmgr_codes' / 'Kconfig.projbuild'
    projbuild_content = projbuild_path.read_text(encoding='utf-8')

    assert 'config ESP_BOARD_CUSTOM_BOARD' in projbuild_content
    assert 'Kconfig.projbuild:' not in projbuild_content


def test_lyrat_mini_peripheral_generation_keeps_structs_aligned(bmgr_root, tmp_path, resolve_board_dir):
    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    generator = BoardConfigGenerator(bmgr_root)
    generator.project_root = str(tmp_path)

    board_yaml = resolve_board_dir('esp32_lyrat_mini_1_1') / 'board_peripherals.yaml'
    generator.process_peripherals(str(board_yaml))

    generated = tmp_path / 'components' / 'gen_bmgr_codes' / 'gen_board_periph_config.c'
    content = generated.read_text(encoding='utf-8')

    assert 'const static i2c_master_bus_config_t esp_bmgr_i2c_master_cfg' in content
    assert 'const static periph_i2s_config_t esp_bmgr_i2s_audio_out_cfg' in content
    assert 'const static periph_i2s_config_t esp_bmgr_i2s_audio_in_cfg' in content
    assert 'const static periph_adc_config_t esp_bmgr_adc_button_cfg' in content

    descriptor_block = content.split('// Peripheral descriptor array', 1)[1]
    descriptor_pairs = re.findall(
        r'\.name = "([^"]+)",.*?\.cfg = &(esp_bmgr_[^,]+),',
        descriptor_block,
        re.S,
    )
    assert descriptor_pairs == [
        ('i2c_master', 'esp_bmgr_i2c_master_cfg'),
        ('i2s_audio_out', 'esp_bmgr_i2s_audio_out_cfg'),
        ('i2s_audio_in', 'esp_bmgr_i2s_audio_in_cfg'),
        ('gpio_boot_button', 'esp_bmgr_gpio_boot_button_cfg'),
        ('gpio_sd_power', 'esp_bmgr_gpio_sd_power_cfg'),
        ('gpio_headphone_detection', 'esp_bmgr_gpio_headphone_detection_cfg'),
        ('gpio_power_amp', 'esp_bmgr_gpio_power_amp_cfg'),
        ('gpio_green_led', 'esp_bmgr_gpio_green_led_cfg'),
        ('gpio_blue_led', 'esp_bmgr_gpio_blue_led_cfg'),
        ('gpio_sd_detect', 'esp_bmgr_gpio_sd_detect_cfg'),
        ('adc_button', 'esp_bmgr_adc_button_cfg'),
    ]

def test_esp32_lyrat_4_3_audio_sdcard_generation_matches_schematic(bmgr_root, tmp_path, resolve_board_dir):
    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    generator = BoardConfigGenerator(bmgr_root)
    generator.project_root = str(tmp_path)

    board_dir = resolve_board_dir('esp32_lyrat_4_3')
    peripherals_dict, periph_name_map, _ = generator.process_peripherals(str(board_dir / 'board_peripherals.yaml'))
    generator.process_devices(str(board_dir / 'board_devices.yaml'), peripherals_dict, periph_name_map)

    periph_content = (tmp_path / 'components' / 'gen_bmgr_codes' / 'gen_board_periph_config.c').read_text(
        encoding='utf-8'
    )
    device_content = (tmp_path / 'components' / 'gen_bmgr_codes' / 'gen_board_device_config.c').read_text(
        encoding='utf-8'
    )

    assert '.sda_io_num = 18' in periph_content
    assert '.scl_io_num = 23' in periph_content
    assert '.mclk = 0' in periph_content
    assert '.bclk = 5' in periph_content
    assert '.ws = 25' in periph_content
    assert '.dout = 26' in periph_content
    assert '.din = 35' in periph_content
    assert '.pin_bit_mask = BIT64(21)' in periph_content
    assert '.pin_bit_mask = BIT64(12)' in periph_content
    assert '.pin_bit_mask = BIT64(34)' in periph_content

    assert '.port = 21' in device_content
    assert '.active_level = 1' in device_content
    assert '.gpio_name = "gpio_sd_power"' in device_content
    assert '.chip = "es8388"' in device_content
    assert '.address = 32' in device_content
    assert '.bus_width = 1' in device_content
    assert '.clk = 14' in device_content
    assert '.cmd = 15' in device_content
    assert '.d0 = 2' in device_content
    assert '.d1 = -1' in device_content
    assert '.d2 = -1' in device_content
    assert '.d3 = -1' in device_content
    assert '.cd = 34' in device_content


def test_device_descriptor_generation_emits_desc_level_sub_type(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from gen_bmgr_config_codes import BoardConfigGenerator

    generator = BoardConfigGenerator(bmgr_root)
    generator.project_root = str(tmp_path)

    board_dir = bmgr_root / 'test_apps' / 'components' / 'test_board_e'
    periph_yaml = board_dir / 'board_peripherals.yaml'
    dev_yaml = board_dir / 'board_devices.yaml'

    peripherals_dict, periph_name_map, _ = generator.process_peripherals(str(periph_yaml))
    generator.process_devices(str(dev_yaml), peripherals_dict, periph_name_map)

    generated = tmp_path / 'components' / 'gen_bmgr_codes' / 'gen_board_device_config.c'
    content = generated.read_text(encoding='utf-8')

    sdcard_desc = re.search(
        r'\.name = "sdcard_fat",.*?\.type = "fs_fat",.*?\.sub_type = "spi",',
        content,
        re.S,
    )
    motor_desc = re.search(
        r'\.name = "motor_driver",.*?\.type = "custom",.*?\.sub_type = NULL,',
        content,
        re.S,
    )

    assert sdcard_desc is not None
    assert motor_desc is not None

def test_process_peripherals_fails_fast_when_parser_is_missing(bmgr_root, tmp_path, monkeypatch, resolve_board_dir):
    sys.path.insert(0, str(bmgr_root))
    import gen_bmgr_config_codes as bmgr_module

    generator = bmgr_module.BoardConfigGenerator(bmgr_root)
    generator.project_root = str(tmp_path)

    real_load_parsers = bmgr_module.load_parsers

    def _load_parsers_without_i2c(*args, **kwargs):
        parsers = real_load_parsers(*args, **kwargs)
        parsers.pop('i2c', None)
        return parsers

    monkeypatch.setattr(bmgr_module, 'load_parsers', _load_parsers_without_i2c)

    board_yaml = resolve_board_dir('esp32_lyrat_mini_1_1') / 'board_peripherals.yaml'
    with pytest.raises(RuntimeError, match=r"i2c_master'.*type: i2c"):
        generator.process_peripherals(str(board_yaml))

    generated = tmp_path / 'components' / 'gen_bmgr_codes' / 'gen_board_periph_config.c'
    assert not generated.exists()

def test_parser_loader_raises_on_import_failure(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.parser_loader import load_parsers

    periph_dir = tmp_path / 'peripherals'
    parser_dir = periph_dir / 'periph_bad'
    parser_dir.mkdir(parents=True)
    (parser_dir / 'periph_bad.py').write_text(
        'raise RuntimeError("boom during import")\n',
        encoding='utf-8',
    )

    with pytest.raises(RuntimeError, match='periph_bad'):
        load_parsers([], prefix='periph_', base_dir=str(periph_dir))

def test_audio_codec_rejects_simultaneous_adc_and_dac_enablement(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    with pytest.raises(ValueError, match='cannot enable both adc_enabled and dac_enabled'):
        mod.parse(
            'audio_codec',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {
                    'adc_enabled': True,
                    'dac_enabled': True,
                },
                'peripherals': [
                    {'name': 'i2s_audio_out'},
                    {'name': 'i2c_master', 'address': 0x30},
                ],
            },
        )


def test_audio_codec_without_pa_uses_disabled_pin_sentinel(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    result = mod.parse(
        'audio_codec',
        {
            'type': 'audio_codec',
            'chip': 'es8311',
            'config': {
                'dac_enabled': True,
            },
            'peripherals': [
                {'name': 'i2s_audio_out'},
                {'name': 'i2c_master', 'address': 0x30},
            ],
        },
    )

    pa_peripheral = result['struct_init']['pa_peripheral']
    assert pa_peripheral['name'] is None
    assert pa_peripheral['port'] == -1
    assert result['struct_init']['codec_pa_cfg']['pa_pin'] == -1


@pytest.mark.parametrize(
    ('int_cfg', 'expected'),
    [
        ({}, {'int_pin': -1, 'int_active_high': False}),
        ({'int_pin': -1, 'int_active_high': True}, {'int_pin': -1, 'int_active_high': True}),
        ({'int_pin': 0, 'int_active_high': True}, {'int_pin': 0, 'int_active_high': True}),
        ({'int_pin': 21}, {'int_pin': 21, 'int_active_high': False}),
    ],
)
def test_audio_codec_passes_interrupt_config_without_peripheral(bmgr_root, int_cfg, expected):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    result = mod.parse(
        'audio_codec',
        {'type': 'audio_codec', 'chip': 'es8311', 'config': {'int_cfg': int_cfg}},
    )

    assert result['struct_init']['codec_int_cfg'] == expected


@pytest.mark.parametrize('int_pin', [-2, 32768, True, '21'])
def test_audio_codec_rejects_invalid_interrupt_pin(bmgr_root, int_pin):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    with pytest.raises(ValueError, match='int_cfg.int_pin'):
        mod.parse(
            'audio_codec',
            {'type': 'audio_codec', 'chip': 'es8311', 'config': {'int_cfg': {'int_pin': int_pin}}},
        )


def test_audio_codec_runtime_forwards_interrupt_config(bmgr_root):
    header = (bmgr_root / 'devices/dev_audio_codec/dev_audio_codec.h').read_text(encoding='utf-8')
    source = (bmgr_root / 'devices/dev_audio_codec/dev_audio_codec.c').read_text(encoding='utf-8')

    assert 'audio_hw_int_cfg_t' in header
    assert '.int_cfg = codec_cfg->codec_int_cfg,' in source


def test_audio_codec_interrupt_config_renders_c_initializer(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod
    from generators.config_generator import ConfigGenerator

    result = mod.parse('audio_codec', {'type': 'audio_codec', 'chip': 'es8311'})
    initializer = '\n'.join(ConfigGenerator(bmgr_root).dict_to_c_initializer(result['struct_init']))

    assert '.codec_int_cfg = {' in initializer
    assert '.int_pin = -1,' in initializer
    assert '.int_active_high = false,' in initializer


def test_internal_audio_codec_accepts_explicit_adc_name(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    result = mod.parse(
        'audio_adc',
        {
            'type': 'audio_codec',
            'chip': 'internal',
            'config': {'adc_enabled': True},
            'peripherals': [{'adc_name': 'microphone_input'}],
        },
        peripherals_dict={'microphone_input': SimpleNamespace(type='adc', config={})},
    )

    assert result['struct_init']['data_if_type'] == 1
    assert result['struct_init']['adc_data_cfg']['periph_name'] == 'microphone_input'


def test_audio_codec_parses_codec_dev_2_initialization_configs_without_version(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    peripherals_dict = {
        'gpio_power_amp': SimpleNamespace(type='gpio', config={'pin': 12}),
        'gpio_codec_reset': SimpleNamespace(type='gpio', config={'pin': 13}),
        'i2c_master': SimpleNamespace(type='i2c', config={'port': 0}),
        'i2s_audio_in': SimpleNamespace(type='i2s', format='in', config={'port': 0}),
    }
    result = mod.parse(
        'audio_adc',
        {
            'type': 'audio_codec',
            'chip': 'es7210',
            'config': {
                'adc_enabled': True,
                'dac_enabled': False,
                'sys_cfg': {
                    'is_master': False,
                    'no_mclk': False,
                },
                'adc_cfg': {
                    'digital_mic': False,
                    'label': ['FL', 'FR', 'RE', 'NA'],
                },
                'dac_cfg': {
                    'ref_enable': True,
                    'ref_dac_ch': 1,
                    'real_adc_data_ch': 2,
                },
            },
            'peripherals': [
                {'name': 'gpio_power_amp', 'gain': 3.0, 'pa_active_level': 1},
                {'name': 'gpio_codec_reset', 'reset_active_level': 0},
                {'name': 'i2s_audio_in'},
                {'name': 'i2c_master', 'address': 0x40},
            ],
        },
        peripherals_dict=peripherals_dict,
    )

    init = result['struct_init']
    assert init['codec_sys_cfg'] == {'is_master': False, 'no_mclk': False}
    assert init['codec_adc_cfg'] == {'digital_mic': False, 'label': 'FL,FR,RE,NA'}
    assert init['codec_dac_cfg'] == {
        'ref_enable': True,
        'ref_dac_ch': 1,
        'real_adc_data_ch': 2,
    }
    assert init['pa_peripheral'] == {'name': 'gpio_power_amp', 'port': 12}
    assert init['codec_pa_cfg'] == {
        'pa_pin': 12,
        'pa_active_low': False,
        'hw_gain': {'pa_gain': 3.0},
    }
    assert init['reset_peripheral'] == {'name': 'gpio_codec_reset', 'port': 13}
    assert init['codec_reset_cfg'] == {'reset_pin': 13, 'reset_active_low': True}


def test_audio_codec_version_does_not_reject_new_initialization_layout(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    result = mod.parse(
        'audio_dac',
        {
            'type': 'audio_codec',
            'chip': 'es8311',
            'version': '1.0.0',
            'config': {
                'dac_enabled': True,
                'sys_cfg': {'no_mclk': True},
            },
            'peripherals': [],
        },
    )

    assert result['struct_init']['codec_sys_cfg']['no_mclk'] is True


def test_audio_codec_version_does_not_reject_legacy_initialization_layout(bmgr_root, caplog):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    with caplog.at_level('WARNING'):
        result = mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'version': '2.0.0',
                'config': {
                    'dac_enabled': True,
                    'mclk_enabled': True,
                },
                'peripherals': [],
            },
        )

    assert result['struct_init']['codec_sys_cfg']['no_mclk'] is False
    assert 'config.mclk_enabled' in caplog.text


def test_audio_codec_v2_rejects_pa_and_reset_config_groups(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    with pytest.raises(ValueError, match='config.pa_cfg.*peripherals'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {
                    'dac_enabled': True,
                    'pa_cfg': {},
                },
                'peripherals': [],
            },
        )

    with pytest.raises(ValueError, match='config.reset_cfg.*peripherals'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {
                    'dac_enabled': True,
                    'reset_cfg': {},
                },
                'peripherals': [],
            },
        )


def test_audio_codec_warns_for_deferred_legacy_runtime_configs(bmgr_root, caplog):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    with caplog.at_level('WARNING'):
        result = mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {
                    'dac_enabled': True,
                    'mclk_enabled': True,
                    'adc_channel_labels': ['FC'],
                    'adc_channel_mask': '1',
                    'dac_channel_mask': '1',
                    'adc_init_gain': 3,
                    'dac_init_gain': 4,
                    'aec': True,
                    'eq': True,
                    'alc': True,
                },
                'peripherals': [],
            },
        )

    assert result['struct_init']['codec_sys_cfg']['no_mclk'] is False
    assert result['struct_init']['codec_adc_cfg']['label'] == 'FC'
    assert 'adc_channel_mask' not in result['struct_init']
    assert 'dac_init_gain' not in result['struct_init']
    assert 'aec_enabled' not in result['struct_init']
    assert 'not codec initialization settings' in caplog.text
    assert 'config.adc_channel_labels; it is copied without reordering' in caplog.text
    assert 'LSB to MSB' in caplog.text


@pytest.mark.parametrize(
    ('peripheral', 'expected_active_level', 'expected_gain'),
    [
        ({'name': 'gpio_power_amp', 'gain': 3.0, 'active_level': 1}, 1, 3.0),
        ({'name': 'gpio_power_amp', 'active_level': 1}, 1, 0.0),
        ({'name': 'gpio_power_amp', 'gain': 3.0}, 0, 3.0),
        ({'name': 'gpio_power_amp'}, 0, 0.0),
    ],
)
def test_audio_codec_legacy_pa_forms_are_inferred_with_warning(
        bmgr_root, caplog, peripheral, expected_active_level, expected_gain):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    peripherals_dict = {
        'gpio_power_amp': SimpleNamespace(type='gpio', config={'pin': 12}),
    }
    with caplog.at_level('WARNING'):
        result = mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [peripheral],
            },
            peripherals_dict=peripherals_dict,
        )

    codec_pa_cfg = result['struct_init']['codec_pa_cfg']
    assert codec_pa_cfg['pa_active_low'] is (expected_active_level != 1)
    assert codec_pa_cfg['hw_gain']['pa_gain'] == expected_gain
    assert 'legacy PA' in caplog.text


@pytest.mark.parametrize(
    ('reference', 'warning_fragment'),
    [
        ({'name': 'gpio_legacy', 'pa_active_level': 1}, 'legacy PA binding'),
        ({'name': 'gpio_legacy', 'reset_active_level': 0}, 'legacy reset binding'),
    ],
)
def test_audio_codec_legacy_active_level_bindings_warn(
        bmgr_root, caplog, reference, warning_fragment):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec

    with caplog.at_level('WARNING'):
        dev_audio_codec.parse(
            'legacy_codec',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [reference],
            },
            peripherals_dict={
                'gpio_legacy': SimpleNamespace(type='gpio', config={'pin': 1}),
            },
        )

    assert warning_fragment in caplog.text


def test_audio_codec_rejects_conflicting_pa_and_reset_peripheral_fields(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    peripherals_dict = {
        'gpio_codec': SimpleNamespace(type='gpio', config={'pin': 12}),
    }
    with pytest.raises(ValueError, match='both pa_active_level and reset_active_level'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [
                    {'name': 'gpio_codec', 'pa_active_level': 1, 'reset_active_level': 0},
                ],
            },
            peripherals_dict=peripherals_dict,
        )


def test_audio_codec_rejects_legacy_and_dedicated_pa_fields_together(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    peripherals_dict = {
        'gpio_power_amp': SimpleNamespace(type='gpio', config={'pin': 12}),
    }
    with pytest.raises(ValueError, match='both active_level and pa_active_level'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [
                    {'name': 'gpio_power_amp', 'active_level': 1, 'pa_active_level': 1},
                ],
            },
            peripherals_dict=peripherals_dict,
        )


@pytest.mark.parametrize(
    ('peripheral', 'legacy_field', 'binding_key'),
    [
        ({'pa_name': 'gpio_power_amp', 'active_level': 1, 'pa_active_level': 1}, 'pa_active_level', 'pa_name'),
        ({'reset_name': 'gpio_codec_reset', 'active_level': 0, 'reset_active_level': 0}, 'reset_active_level', 'reset_name'),
    ],
)
def test_audio_codec_rejects_explicit_binding_with_legacy_active_level_field(
        bmgr_root, peripheral, legacy_field, binding_key):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    peripheral_name = peripheral[binding_key]
    with pytest.raises(ValueError, match=f'{binding_key}.*{legacy_field}'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [peripheral],
            },
            peripherals_dict={peripheral_name: SimpleNamespace(type='gpio', config={'pin': 12})},
        )


def test_audio_codec_rejects_role_reset_and_duplicate_dedicated_gpios(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    peripherals_dict = {
        'gpio_power_amp': SimpleNamespace(type='gpio', config={'pin': 11}),
        'gpio_power_amp_2': SimpleNamespace(type='gpio', config={'pin': 10}),
        'gpio_codec_reset': SimpleNamespace(type='gpio', config={'pin': 12}),
        'gpio_codec_reset_2': SimpleNamespace(type='gpio', config={'pin': 13}),
    }
    with pytest.raises(ValueError, match='role: reset.*reset_active_level'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [
                    {'name': 'gpio_codec_reset', 'role': 'reset', 'active_level': 0},
                ],
            },
            peripherals_dict=peripherals_dict,
        )

    with pytest.raises(ValueError, match='multiple PA GPIO'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [
                    {'name': 'gpio_power_amp', 'pa_active_level': 1},
                    {'name': 'gpio_power_amp_2', 'pa_active_level': 1},
                ],
            },
            peripherals_dict=peripherals_dict,
        )

    with pytest.raises(ValueError, match='multiple reset GPIO'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [
                    {'name': 'gpio_codec_reset', 'reset_active_level': 0},
                    {'name': 'gpio_codec_reset_2', 'reset_active_level': 0},
                ],
            },
            peripherals_dict=peripherals_dict,
        )


def test_audio_codec_rejects_duplicate_adc_label_sources(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    with pytest.raises(ValueError, match='both config.adc_channel_labels and config.adc_cfg.label'):
        mod.parse(
            'audio_adc',
            {
                'type': 'audio_codec',
                'chip': 'es7210',
                'config': {
                    'adc_enabled': True,
                    'adc_channel_labels': ['FC'],
                    'adc_cfg': {'label': ['RE']},
                },
                'peripherals': [],
            },
        )


def test_audio_codec_rejects_non_gpio_init_config_peripheral(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    peripherals_dict = {
        'gpio_bad': SimpleNamespace(type='i2c', config={'port': 0}),
    }
    with pytest.raises(ValueError, match='PA GPIO peripheral must have type gpio'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {
                    'dac_enabled': True,
                },
                'peripherals': [{'name': 'gpio_bad'}],
            },
            peripherals_dict=peripherals_dict,
        )


def test_audio_codec_rejects_non_gpio_reset_peripheral(bmgr_root):
    from types import SimpleNamespace

    sys.path.insert(0, str(bmgr_root))
    from devices.dev_audio_codec import dev_audio_codec as mod

    peripherals_dict = {
        'codec_reset': SimpleNamespace(type='i2c', config={'port': 0}),
    }
    with pytest.raises(ValueError, match='reset GPIO peripheral must have type gpio'):
        mod.parse(
            'audio_dac',
            {
                'type': 'audio_codec',
                'chip': 'es8311',
                'config': {'dac_enabled': True},
                'peripherals': [
                    {'name': 'codec_reset', 'reset_active_level': 0},
                ],
            },
            peripherals_dict=peripherals_dict,
        )


def test_new_board_device_options_hide_internal_dedupe_keys(bmgr_root):
    sys.path.insert(0, str(bmgr_root))
    from create_new_board import BoardCreator

    creator = BoardCreator(bmgr_root)
    devices = creator.get_available_devices()

    assert 'audio_codec::audio_adc_mic' not in devices
    assert 'lcd_touch_i2c__2' not in devices
    assert 'audio_adc_mic_single_unit' in devices
    assert 'lcd_touch_i2c' in devices
    assert not any('::' in device or '__' in device for device in devices)
