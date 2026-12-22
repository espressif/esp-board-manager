"""
Tests for sdkconfig consistency guard and auto-fix behavior.
"""

from pathlib import Path
import sys
import tempfile

import pytest


def _read(path: Path) -> str:
    return path.read_text(encoding='utf-8')


@pytest.mark.parametrize('board_cfg_macro', ['BOARD_MY_BOARD', 'ESP_BOARD_MY_BOARD'])
def test_sdkconfig_consistency_auto_fix_only_updates_bmgr_symbols(bmgr_root, tmp_path, board_cfg_macro):
    sys.path.insert(0, str(bmgr_root))
    from generators.sdkconfig_manager import SDKConfigManager

    framework = tmp_path / 'framework'
    gen_codes = framework / 'gen_codes'
    gen_codes.mkdir(parents=True)
    projbuild_dir = tmp_path / 'components' / 'gen_bmgr_codes'
    projbuild_dir.mkdir(parents=True)
    kconfig = gen_codes / 'Kconfig.in'
    projbuild = projbuild_dir / 'Kconfig.projbuild'
    kconfig.write_text(
        'config ESP_BOARD_PERIPH_I2C_SUPPORT\n    bool\n'
        'config ESP_BOARD_PERIPH_I2S_SUPPORT\n    bool\n'
        'config ESP_BOARD_DEV_AUDIO_CODEC_SUPPORT\n    bool\n'
        'config ESP_BOARD_LEGACY_FLAG\n    bool\n',
        encoding='utf-8',
    )
    projbuild.write_text(
        'config ESP_BOARD_CUSTOM_FLAG\n    bool\n'
        'config ESP_BOARD_DEV_CUSTOM_FLAG_SUPPORT\n    bool\n'
        'config ESP_BOARD_NAME\n    string\n'
        'config ESP_BOARD_MANAGER_CUSTOM_FLAG\n    bool\n',
        encoding='utf-8',
    )
    board_kconfig = kconfig if board_cfg_macro.startswith('BOARD_') else projbuild
    with board_kconfig.open('a', encoding='utf-8') as f:
        f.write(f'config {board_cfg_macro}\n    bool\n')

    manager = SDKConfigManager(framework, project_dir=str(tmp_path))
    sdkconfig = tmp_path / 'sdkconfig'
    unmanaged_lines = [
        'CONFIG_FREERTOS_HZ=1000',
        'CONFIG_ESP_BOARD_LEGACY_FLAG=y',
        'CONFIG_ESP_BOARD_CUSTOM_FLAG=y',
        'CONFIG_ESP_BOARD_DEV_CUSTOM_FLAG_SUPPORT=y',
        'CONFIG_ESP_BOARD_NAME="my_board"',
        'CONFIG_ESP_BOARD_MANAGER_CUSTOM_FLAG=y',
    ]
    sdkconfig.write_text(
        '\n'.join([
            *unmanaged_lines,
            'CONFIG_ESP_BOARD_PERIPH_I2C_SUPPORT=y',
            f'CONFIG_{board_cfg_macro}=n',
            '',
        ]),
        encoding='utf-8',
    )

    result = manager.ensure_sdkconfig_consistency(
        sdkconfig_path=str(sdkconfig),
        selected_board='my_board',
        device_types={'audio_codec'},
        peripheral_types={'i2s'},
        device_subtypes={},
        auto_fix=True,
    )

    assert result['ok'] is True
    assert result['fixed'] is True

    content = _read(sdkconfig).splitlines()
    # Unrelated sdkconfig options should remain untouched
    assert content[:len(unmanaged_lines)] == unmanaged_lines
    # Board and selected type symbols should be corrected/enabled
    assert f'CONFIG_{board_cfg_macro}=y' in content
    assert f'CONFIG_{board_cfg_macro}=n' not in content
    assert 'CONFIG_ESP_BOARD_DEV_AUDIO_CODEC_SUPPORT=y' in content
    assert 'CONFIG_ESP_BOARD_PERIPH_I2S_SUPPORT=y' in content
    # Non-selected but managed symbols should be forced to not set
    assert '# CONFIG_ESP_BOARD_PERIPH_I2C_SUPPORT is not set' in content


def test_sdkconfig_consistency_check_only_reports_without_modifying(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.sdkconfig_manager import SDKConfigManager

    manager = SDKConfigManager(bmgr_root)
    sdkconfig = tmp_path / 'sdkconfig'
    sdkconfig.write_text(
        '\n'.join([
            'CONFIG_FREERTOS_HZ=1000',
            'CONFIG_ESP_BOARD_PERIPH_I2C_SUPPORT=y',
            '',
        ]),
        encoding='utf-8',
    )
    before = _read(sdkconfig)

    result = manager.ensure_sdkconfig_consistency(
        sdkconfig_path=str(sdkconfig),
        selected_board='my_board',
        device_types={'audio_codec'},
        peripheral_types={'i2s'},
        device_subtypes={},
        auto_fix=False,
    )

    assert result['ok'] is False
    assert result['fixed'] is False
    assert result['issues']
    assert _read(sdkconfig) == before


def test_parse_bmgr_defaults_prefers_latest_board_name(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.sdkconfig_manager import SDKConfigManager

    defaults = tmp_path / 'board_manager.defaults'
    defaults.write_text(
        'CONFIG_ESP_BOARD_NAME="old_board"\n'
        'CONFIG_ESP_BOARD_NAME="my_board"\n'
        'CONFIG_ESP_BOARD_FOO=y\n'
        '# CONFIG_ESP_BOARD_NAME="commented_out"\n',
        encoding='utf-8',
    )
    assert SDKConfigManager.parse_bmgr_defaults_symbols(defaults)[0] == 'my_board'

    override = tmp_path / 'board_manager.defaults.my_board'
    override.write_text("CONFIG_ESP_BOARD_NAME='Mixed_Case'\nCONFIG_ESP_BOARD_BAR=y\n", encoding='utf-8')
    assert SDKConfigManager.parse_bmgr_defaults_symbols([defaults, str(override)])[0] == 'Mixed_Case'


def test_parse_bmgr_defaults_applies_boolean_overrides_and_parent_dependencies(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.sdkconfig_manager import SDKConfigManager

    defaults = tmp_path / 'board_manager.defaults'
    defaults.write_text(
        'CONFIG_ESP_BOARD_LEGACY_BOARD=y\n'
        'CONFIG_ESP_BOARD_OTHER_BOARD=y\n'
        'CONFIG_ESP_BOARD_MANAGER_CUSTOM_FLAG=y\n'
        'CONFIG_ESP_BOARD_EXTRA_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_lowercase=y\n'
        'CONFIG_ESP_BOARD_PERIPH_I2C_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_PERIPH_I2C_SUPPORT=n\n'
        'CONFIG_ESP_BOARD_PERIPH_SPI_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_DEV_AUDIO_CODEC_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_DEV_BUTTON_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_DEV_BUTTON_SUB_ADC_SINGLE_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_DEV_BUTTON_SUB_GPIO_SUPPORT=y\n',
        encoding='utf-8',
    )
    override = tmp_path / 'board_manager.defaults.legacy_board'
    override.write_text(
        'CONFIG_ESP_BOARD_OTHER_BOARD=n\n'
        '# CONFIG_ESP_BOARD_PERIPH_SPI_SUPPORT is not set\n'
        'CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_DEV_AUDIO_CODEC_SUPPORT=n\n'
        '# CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUPPORT is not set\n'
        'CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_DSI_SUPPORT=y\n'
        'CONFIG_ESP_BOARD_DEV_BUTTON_SUB_ADC_SINGLE_SUPPORT=n\n'
        'CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUB_GPIO_SUPPORT=y\n'
        '# BMGR_CONFIG_OVERRIDE by amend: # CONFIG_ESP_BOARD_PERIPH_GPIO_SUPPORT is not set\n'
        '# CONFIG_ESP_BOARD_PERIPH_I2S_SUPPORT=y\n',
        encoding='utf-8',
    )
    assert SDKConfigManager.parse_bmgr_defaults_symbols((defaults, tmp_path / 'missing', override)) == (
        'legacy_board', {'button', 'power_ctrl'}, {'gpio'}, {'button': {'gpio'}, 'power_ctrl': {'gpio'}},
    )


@pytest.mark.parametrize('separator', ['/', '\\'])
def test_project_board_defaults_rejects_path_separators(bmgr_root, tmp_path, separator):
    sys.path.insert(0, str(bmgr_root))
    from generators.sdkconfig_manager import SDKConfigManager

    board_name = f'folder{separator}board'
    defaults = tmp_path / f'board_manager.defaults.{board_name}'
    defaults.parent.mkdir(exist_ok=True)
    defaults.touch()

    assert SDKConfigManager.resolve_project_board_defaults_path(tmp_path, board_name) is None


def test_board_manager_defaults_contains_device_peripheral_symbols(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.sdkconfig_manager import SDKConfigManager

    manager = SDKConfigManager(bmgr_root)
    board_name = 'esp32_s3_korvo2_v3'
    board_path = bmgr_root / 'boards' / board_name
    output_file = tmp_path / 'board_manager.defaults'

    result = manager.generate_board_manager_defaults(
        board_path=str(board_path),
        project_path=str(tmp_path),
        board_name=board_name,
        chip_name='esp32s3',
        output_file=str(output_file),
        device_types={'audio_codec', 'display_lcd'},
        peripheral_types={'i2c', 'i2s'},
        device_subtypes={'display_lcd': {'spi'}},
    )

    assert result['added']
    content = _read(output_file)
    assert 'CONFIG_ESP_BOARD_ESP32_S3_KORVO2_V3=y' in content
    assert 'CONFIG_ESP_BOARD_PERIPH_I2C_SUPPORT=y' in content
    assert 'CONFIG_ESP_BOARD_PERIPH_I2S_SUPPORT=y' in content
    assert 'CONFIG_ESP_BOARD_DEV_AUDIO_CODEC_SUPPORT=y' in content
    assert 'CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUPPORT=y' in content
    assert 'CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT=y' in content


def test_get_selected_board_from_sdkconfig(bmgr_root, monkeypatch):
    sys.path.insert(0, str(bmgr_root))
    from generators.config_generator import ConfigGenerator

    with tempfile.TemporaryDirectory() as project_dir:
        sdkconfig = Path(project_dir) / 'sdkconfig'
        sdkconfig.write_text(
            '\n'.join([
                'CONFIG_FREERTOS_HZ=1000',
                'CONFIG_ESP_BOARD_LYRAT_MINI_V1_1=y',
                '',
            ]),
            encoding='utf-8',
        )

        cfg = ConfigGenerator(bmgr_root)
        monkeypatch.setattr(cfg, 'get_project_root', lambda: Path(project_dir))

        assert cfg.get_selected_board_from_sdkconfig() == 'lyrat_mini_v1_1'


def test_check_idf_target_matches_sdkconfig_ok(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.sdkconfig_manager import SDKConfigManager

    manager = SDKConfigManager(bmgr_root)
    sdkconfig = tmp_path / 'sdkconfig'
    sdkconfig.write_text('CONFIG_IDF_TARGET="esp32c5"\n', encoding='utf-8')
    ok, err = manager.check_idf_target_matches_sdkconfig(
        sdkconfig_path=str(sdkconfig),
        expected_chip='esp32-c5',
    )
    assert ok is True
    assert err is None


def test_check_idf_target_matches_sdkconfig_mismatch(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.sdkconfig_manager import SDKConfigManager

    manager = SDKConfigManager(bmgr_root)
    sdkconfig = tmp_path / 'sdkconfig'
    sdkconfig.write_text('CONFIG_IDF_TARGET="esp32c5"\n', encoding='utf-8')
    ok, err = manager.check_idf_target_matches_sdkconfig(
        sdkconfig_path=str(sdkconfig),
        expected_chip='esp32s3',
    )
    assert ok is False
    assert err and 'mismatch' in err


def test_idf_target_mismatch_defaults_vs_sdkconfig(bmgr_root, tmp_path):
    sys.path.insert(0, str(bmgr_root))
    from generators.sdkconfig_manager import SDKConfigManager

    manager = SDKConfigManager(bmgr_root)
    defaults = tmp_path / 'board_manager.defaults'
    sdkconfig = tmp_path / 'sdkconfig'
    defaults.write_text('CONFIG_IDF_TARGET="esp32s3"\n', encoding='utf-8')
    sdkconfig.write_text('CONFIG_IDF_TARGET="esp32c5"\n', encoding='utf-8')
    msg = manager.idf_target_mismatch_defaults_vs_sdkconfig(
        defaults_path=str(defaults),
        sdkconfig_path=str(sdkconfig),
    )
    assert msg and 'mismatch' in msg
