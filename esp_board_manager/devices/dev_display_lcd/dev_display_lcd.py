# SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.

# LCD Display device config parser
VERSION = 'v1.0.0'

import logging
import re

from generators.utils.idf_enum import resolve_idf_macro
from generators.utils.idf_version import get_idf_version
from generators.utils.soc_capability_query import current_soc

KNOWN_LCD_CLK_SRC = frozenset((
    'LCD_CLK_SRC_DEFAULT',
    'LCD_CLK_SRC_PLL160M',
    'LCD_CLK_SRC_PLL240M',
    'LCD_CLK_SRC_XTAL',
    'LCD_CLK_SRC_APLL',
))
KNOWN_MIPI_DSI_DPI_CLK_SRC = frozenset((
    'MIPI_DSI_DPI_CLK_SRC_DEFAULT',
    'MIPI_DSI_DPI_CLK_SRC_XTAL',
    'MIPI_DSI_DPI_CLK_SRC_APLL',
    'MIPI_DSI_DPI_CLK_SRC_PLL_F160M',
    'MIPI_DSI_DPI_CLK_SRC_PLL_F240M',
))
KNOWN_PARLIO_CLK_SRC = frozenset((
    'PARLIO_CLK_SRC_DEFAULT',
    'PARLIO_CLK_SRC_XTAL',
    'PARLIO_CLK_SRC_PLL_F96M',
    'PARLIO_CLK_SRC_PLL_F160M',
    'PARLIO_CLK_SRC_PLL_F240M',
    'PARLIO_CLK_SRC_RC_FAST',
    'PARLIO_CLK_SRC_EXTERNAL',
))

logger = logging.getLogger(__name__)

DEV_DISPLAY_LCD_IO_LIST = {
    'dsi': [
        'te_gpio_num',
        'reset_gpio_num',
    ],
    'i80': [
        'te_gpio_num',
        'dc_gpio_num',
        'wr_gpio_num',
        'data_gpio_nums',
        'cs_gpio_num',
        'reset_gpio_num',
    ],
    'spi': [
        'te_gpio_num',
        'cs_gpio_num',
        'dc_gpio_num',
        'reset_gpio_num',
    ],
    'parlio': [
        'te_gpio_num',
        'dc_gpio_num',
        'clk_gpio_num',
        'cs_gpio_num',
        'data_gpio_nums',
        'reset_gpio_num',
    ],
    'rgb': [
        'te_gpio_num',
        'hsync_gpio_num',
        'vsync_gpio_num',
        'de_gpio_num',
        'pclk_gpio_num',
        'disp_gpio_num',
        'data_gpio_nums',
    ],
    'rgb_3wire_spi': [
        'te_gpio_num',
        'cs_gpio_num',
        'cs_expander_pin',
        'scl_gpio_num',
        'scl_expander_pin',
        'sda_gpio_num',
        'sda_expander_pin',
        'hsync_gpio_num',
        'vsync_gpio_num',
        'de_gpio_num',
        'pclk_gpio_num',
        'disp_gpio_num',
        'data_gpio_nums',
        'reset_gpio_num',
    ],
}

IDF_VERSION_WITH_SPI_PSRAM_DMA_DIRECT = (6, 1, 0)
# esp_lcd_i80_bus_config_t.flags.allow_pd was added in ESP-IDF v6.0.1,
# it is not present in the v6.0.0 release.
IDF_VERSION_WITH_I80_ALLOW_PD = (6, 0, 1)

_FRAME_FORMAT_TOKENS = {
    'RGB565_LE': 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_LE',
    'RGB565_BE': 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB565_BE',
    'BGR888': 'DEV_DISPLAY_LCD_FRAME_FORMAT_BGR888',
    'RGB888': 'DEV_DISPLAY_LCD_FRAME_FORMAT_RGB888',
}


def _frame_format_from_color_format(color_format, idf_version):
    if not isinstance(color_format, str):
        return None
    if 'RGB565' in color_format:
        return 'RGB565_LE'
    if 'RGB888' in color_format:
        return 'BGR888' if idf_version[0] >= 6 else 'RGB888'
    return None


def _color_format_from_legacy_pixel_format(pixel_format):
    if not isinstance(pixel_format, str):
        return None
    return {
        'LCD_COLOR_PIXEL_FORMAT_RGB565': 'LCD_COLOR_FMT_RGB565',
        'LCD_COLOR_PIXEL_FORMAT_RGB666': 'LCD_COLOR_FMT_RGB666',
        'LCD_COLOR_PIXEL_FORMAT_RGB888': 'LCD_COLOR_FMT_RGB888',
    }.get(pixel_format)


def _legacy_pixel_format_from_color_format(color_format):
    if not isinstance(color_format, str):
        return None
    return {
        'LCD_COLOR_FMT_RGB565': 'LCD_COLOR_PIXEL_FORMAT_RGB565',
        'LCD_COLOR_FMT_RGB666': 'LCD_COLOR_PIXEL_FORMAT_RGB666',
        'LCD_COLOR_FMT_RGB888': 'LCD_COLOR_PIXEL_FORMAT_RGB888',
    }.get(color_format)


def _resolve_dsi_color_formats(dpi_config, warn_on_conflict=False):
    pixel_format = dpi_config.get('pixel_format')
    explicit_input = dpi_config.get('in_color_format')
    legacy_input = _color_format_from_legacy_pixel_format(pixel_format)

    if explicit_input is not None:
        input_format = explicit_input
        if warn_on_conflict and legacy_input is not None and legacy_input != explicit_input:
            logger.warning(
                'LCD display DSI in_color_format overrides pixel_format because the formats differ.'
            )
    else:
        input_format = legacy_input or 'LCD_COLOR_FMT_RGB565'

    output_format = dpi_config.get('out_color_format', input_format)
    if pixel_format is None:
        pixel_format = (
            _legacy_pixel_format_from_color_format(input_format)
            or 'LCD_COLOR_PIXEL_FORMAT_RGB565'
        )
    return pixel_format, input_format, output_format


def _frame_format_from_data_endian(data_endian):
    if data_endian == 'LCD_RGB_DATA_ENDIAN_BIG':
        return 'RGB565_BE'
    if data_endian == 'LCD_RGB_DATA_ENDIAN_LITTLE':
        return 'RGB565_LE'
    return None


def _frame_format_from_bits_per_pixel(bits_per_pixel):
    if int(bits_per_pixel) == 16:
        return 'RGB565_LE'
    return None


def _derive_frame_format(full_config, sub_type):
    """Derive BMGR's stable frame format from raw, pre-default YAML fields."""
    config = full_config.get('config') or {}
    override = config.get('frame_format')
    if override is not None and override not in _FRAME_FORMAT_TOKENS:
        raise ValueError(
            'LCD display frame_format must be one of RGB565_LE, RGB565_BE, BGR888, RGB888'
        )

    authoritative_format = None
    data_endian = None
    data_endian_present = False
    swap_color_bytes = False
    unsupported_reason = None

    if sub_type == 'dsi':
        dpi_config = config.get('dpi_config') or {}
        idf_version = get_idf_version()
        _, input_format, _ = _resolve_dsi_color_formats(dpi_config, warn_on_conflict=True)
        authoritative_format = _frame_format_from_color_format(input_format, idf_version)
        unsupported_reason = 'DSI in_color_format'
    elif sub_type in ('rgb', 'rgb_3wire_spi'):
        rgb_config = config.get('rgb_panel_config') or {}
        if get_idf_version()[0] < 6:
            authoritative_format = _frame_format_from_bits_per_pixel(
                rgb_config.get('bits_per_pixel', config.get('bits_per_pixel', 16))
            )
            unsupported_reason = 'RGB bits_per_pixel'
        else:
            authoritative_format = _frame_format_from_color_format(
                rgb_config.get('in_color_format', 'LCD_COLOR_FMT_RGB565'),
                get_idf_version(),
            )
            unsupported_reason = 'RGB in_color_format'
    elif sub_type in ('spi', 'i80'):
        panel_key = 'lcd_panel_config' if sub_type == 'spi' else 'panel_config'
        panel_config = config.get(panel_key) or {}
        data_endian_present = 'data_endian' in panel_config
        data_endian = panel_config.get('data_endian')
        bits_per_pixel = panel_config.get('bits_per_pixel', config.get('bits_per_pixel', 16))
        if int(bits_per_pixel) != 16:
            unsupported_reason = f'{sub_type} bits_per_pixel'
        if sub_type == 'i80':
            io_flags = (config.get('io_config') or {}).get('flags') or {}
            swap_color_bytes = bool(io_flags.get('swap_color_bytes', False))
            if io_flags.get('reverse_color_bits', False):
                unsupported_reason = 'I80 reverse_color_bits'
            elif io_flags.get('lsb_first', False):
                unsupported_reason = 'I80 lsb_first'
        else:
            io_flags = (config.get('io_spi_config') or {}).get('flags') or {}
            if io_flags.get('lsb_first', False):
                unsupported_reason = 'SPI lsb_first'
    else:
        unsupported_reason = 'sub_type'

    auto_format = authoritative_format
    if auto_format is None and unsupported_reason is None:
        auto_format = _frame_format_from_data_endian(data_endian) if data_endian_present else 'RGB565_BE'
        if auto_format is None:
            unsupported_reason = 'data_endian'
    if sub_type == 'i80' and auto_format is not None and swap_color_bytes:
        auto_format = 'RGB565_LE' if auto_format == 'RGB565_BE' else 'RGB565_BE'

    if override is not None:
        if auto_format is None or override != auto_format:
            logger.warning(
                'LCD display frame_format %s differs from automatically inferred format %s; '
                'using the explicit value.',
                override,
                auto_format or 'UNKNOWN',
            )
        return _FRAME_FORMAT_TOKENS[override]

    if auto_format is None:
        logger.warning('LCD display frame format is UNKNOWN: unsupported %s.', unsupported_reason)
        return 'DEV_DISPLAY_LCD_FRAME_FORMAT_UNKNOWN'
    return _FRAME_FORMAT_TOKENS[auto_format]

def _iter_peripheral_names(peripherals_list):
    """Yield normalized peripheral names from YAML list items."""
    if not peripherals_list:
        return

    for periph in peripherals_list:
        if isinstance(periph, dict):
            periph_name = periph.get('name', '')
        elif isinstance(periph, str):
            periph_name = periph
        else:
            continue

        if periph_name:
            yield periph_name


def _find_peripheral_name_in_list(device_name: str, peripherals_list, prefix: str, peripherals_dict=None):
    """Find the first peripheral name matching prefix from configured peripherals list."""
    for periph_name in _iter_peripheral_names(peripherals_list):
        if periph_name.startswith(prefix):
            if peripherals_dict is not None and periph_name not in peripherals_dict:
                raise ValueError(f"LCD display device {device_name} references undefined peripheral '{periph_name}'")
            return periph_name
    return None


def _find_bound_peripheral(device_name, peripherals_list, role, peripherals_dict=None):
    """Resolve an explicit role binding, falling back to legacy prefix syntax."""
    explicit = []
    legacy = []
    for periph in peripherals_list or []:
        if isinstance(periph, dict):
            if f'{role}_name' in periph:
                explicit.append(periph[f'{role}_name'])
            elif periph.get('_binding_role') == role:
                explicit.append(periph.get('name'))
            elif 'name' in periph and periph['name'].startswith(role):
                legacy.append(periph['name'])
        elif isinstance(periph, str) and periph.startswith(role):
            legacy.append(periph)
    if len(explicit) > 1:
        raise ValueError(f'LCD display device {device_name} references multiple {role} peripherals')
    if explicit and legacy:
        raise ValueError(f'LCD display device {device_name} cannot mix {role}_name with legacy {role} binding')
    if explicit:
        name = explicit[0]
        if not isinstance(name, str) or not name:
            raise ValueError(f'LCD display device {device_name} {role}_name must be a non-empty string')
        if peripherals_dict is not None:
            if name not in peripherals_dict:
                raise ValueError(f"LCD display device {device_name} references undefined peripheral '{name}'")
            if getattr(peripherals_dict[name], 'type', None) != role:
                raise ValueError(f'LCD display device {device_name} {role} peripheral must have type {role}')
        return name, True
    if len(legacy) > 1:
        raise ValueError(f'LCD display device {device_name} references multiple legacy {role} peripherals')
    if legacy:
        logger.warning('LCD display device %s uses legacy %s peripheral inference; migrate to %s_name.', device_name, role, role)
        return legacy[0], False
    return None, False


def _find_peripheral_name_in_dict(peripherals_dict, prefix: str):
    """Fallback lookup from peripherals_dict using a prefix match."""
    if not peripherals_dict:
        return None

    peripheral_names = peripherals_dict.keys() if hasattr(peripherals_dict, 'keys') else peripherals_dict
    for periph_name in peripheral_names:
        if isinstance(periph_name, str) and periph_name.startswith(prefix):
            return periph_name
    return None

def _warn_ignored_idf6_field(device_name: str, field_path: str) -> None:
    print(f"YAML WARNING: LCD display device {device_name} field '{field_path}' requires ESP-IDF v6.0 or later and will be ignored.")

def _warn_ignored_idf61_field(device_name: str, field_path: str) -> None:
    print(f"YAML WARNING: LCD display device {device_name} field '{field_path}' requires ESP-IDF v6.1 or later and will be ignored.")

def _warn_ignored_idf601_field(device_name: str, field_path: str) -> None:
    print(f"YAML WARNING: LCD display device {device_name} field '{field_path}' requires ESP-IDF v6.0.1 or later and will be ignored.")

def get_includes() -> list:
    """Return list of required include headers for LCD Display device"""
    return [
        'dev_display_lcd.h',
    ]

def parse_dsi_sub_config(full_config: dict = None, peripherals_dict=None) -> dict:
    """Parse DSI sub configuration"""
    # Get basic DSI configuration
    sub_config = full_config.get('config', {})
    reset_gpio_num = sub_config.get('reset_gpio_num', -1)
    reset_active_high = sub_config.get('reset_active_high', 0)

    # Get DBI configuration
    dbi_config = sub_config.get('dbi_config', {})
    dbi_config_parsed = {
        'virtual_channel': dbi_config.get('virtual_channel', 0),
        'lcd_cmd_bits': dbi_config.get('lcd_cmd_bits', 8),
        'lcd_param_bits': dbi_config.get('lcd_param_bits', 8)
    }

    # Get DPI configuration
    dpi_config = sub_config.get('dpi_config', {})

    pixel_format_val, in_color_format_val, out_color_format_val = _resolve_dsi_color_formats(dpi_config)

    dpi_config_parsed = {
        'virtual_channel': dpi_config.get('virtual_channel', 0),
        'dpi_clk_src': resolve_idf_macro(
            dpi_config.get('dpi_clk_src', 'MIPI_DSI_DPI_CLK_SRC_DEFAULT'),
            default='MIPI_DSI_DPI_CLK_SRC_DEFAULT',
            prefixes=('MIPI_DSI_DPI_CLK_SRC_',),
            known=KNOWN_MIPI_DSI_DPI_CLK_SRC,
            field_name='dpi_clk_src',
        ),
        'dpi_clock_freq_mhz': dpi_config.get('dpi_clock_freq_mhz', 48),
        'in_color_format': in_color_format_val,
        'out_color_format': out_color_format_val,
        'num_fbs': dpi_config.get('num_fbs', 1),
        'flags': {
            'disable_lp': dpi_config.get('flags', {}).get('disable_lp', False)
        }
    }
    use_dma2d_flag = dpi_config.get('flags', {}).get('use_dma2d', False)

    idf_version = get_idf_version()
    idf_major = idf_version[0]
    if idf_major < 6:
        # v5: include legacy pixel_format and use_dma2d struct fields
        dpi_config_parsed['pixel_format'] = pixel_format_val
        dpi_config_parsed['flags']['use_dma2d'] = use_dma2d_flag

    # Get video timing configuration
    video_timing = dpi_config.get('video_timing', {})
    dpi_config_parsed['video_timing'] = {
        'h_size': video_timing.get('h_size', 1024),
        'v_size': video_timing.get('v_size', 600),
        'hsync_back_porch': video_timing.get('hsync_back_porch', 120),
        'hsync_pulse_width': video_timing.get('hsync_pulse_width', 10),
        'hsync_front_porch': video_timing.get('hsync_front_porch', 120),
        'vsync_back_porch': video_timing.get('vsync_back_porch', 20),
        'vsync_pulse_width': video_timing.get('vsync_pulse_width', 1),
        'vsync_front_porch': video_timing.get('vsync_front_porch', 20)
    }

    # Get DSI / LDO peripheral names
    device_name = full_config.get('name')
    dsi_bus_name = None
    ldo_name = None
    peripherals_list = None

    # First try to get peripherals from config (for backward compatibility)
    peripherals_list = full_config.get('peripherals')
    if peripherals_list is None or len(peripherals_list) == 0:
        peripherals_list = sub_config.get('peripherals')

    if peripherals_list:
        dsi_bus_name, explicit_dsi = _find_bound_peripheral(device_name, peripherals_list, 'dsi', peripherals_dict)
        ldo_name, explicit_ldo = _find_bound_peripheral(device_name, peripherals_list, 'ldo', peripherals_dict)
    else:
        explicit_dsi = explicit_ldo = False

    # Fallback to peripherals_dict if not found in config
    if not dsi_bus_name and peripherals_dict and not explicit_dsi:
        logger.warning('LCD display device %s uses legacy global DSI fallback; add dsi_name.', device_name)
        dsi_bus_name = _find_peripheral_name_in_dict(peripherals_dict, 'dsi')

    if not ldo_name and peripherals_dict and not explicit_ldo:
        logger.warning('LCD display device %s uses legacy global LDO fallback; add ldo_name.', device_name)
        ldo_name = _find_peripheral_name_in_dict(peripherals_dict, 'ldo')

    if not dsi_bus_name:
        raise ValueError(f'LCD display device {device_name} require valid DSI peripherals.')

    if not ldo_name:
        raise ValueError(f'LCD display device {device_name} require valid LDO peripherals.')

    ret_dict = {
        'dsi_name': dsi_bus_name,
        'ldo_name': ldo_name,
        'reset_gpio_num': reset_gpio_num,
        'reset_active_high': reset_active_high,
        'dbi_config': dbi_config_parsed,
        'dpi_config': dpi_config_parsed
    }

    if idf_major >= 6:
        ret_dict['use_dma2d'] = use_dma2d_flag

    return ret_dict

def parse_spi_sub_config(full_config: dict = None, peripherals_dict=None) -> dict:
    """Parse SPI sub configuration"""
    # Get basic SPI configuration
    sub_config = full_config.get('config', {})
    # Get IO SPI configuration
    io_spi_config = sub_config.get('io_spi_config', {})
    io_spi_flags = io_spi_config.get('flags', {})
    idf_version = get_idf_version()
    io_spi_config_parsed = {
        'cs_gpio_num': io_spi_config.get('cs_gpio_num', -1),
        'dc_gpio_num': io_spi_config.get('dc_gpio_num', -1),
        'spi_mode': io_spi_config.get('spi_mode', 0),
        'pclk_hz': io_spi_config.get('pclk_hz', 40000000),
        'trans_queue_depth': io_spi_config.get('trans_queue_depth', 2),
        'lcd_cmd_bits': io_spi_config.get('lcd_cmd_bits', 8),
        'lcd_param_bits': io_spi_config.get('lcd_param_bits', 8),
        'cs_ena_pretrans': io_spi_config.get('cs_ena_pretrans', 0),
        'cs_ena_posttrans': io_spi_config.get('cs_ena_posttrans', 0),
        'flags': {
            'dc_high_on_cmd': io_spi_flags.get('dc_high_on_cmd', False),
            'dc_low_on_data': io_spi_flags.get('dc_low_on_data', False),
            'dc_low_on_param': io_spi_flags.get('dc_low_on_param', False),
            'octal_mode': io_spi_flags.get('octal_mode', False),
            'quad_mode': io_spi_flags.get('quad_mode', False),
            'sio_mode': io_spi_flags.get('sio_mode', False),
            'lsb_first': io_spi_flags.get('lsb_first', False),
            'cs_high_active': io_spi_flags.get('cs_high_active', False)
        }
    }
    if idf_version >= IDF_VERSION_WITH_SPI_PSRAM_DMA_DIRECT:
        io_spi_config_parsed['flags']['psram_dma_direct'] = io_spi_flags.get('psram_dma_direct', False)
    elif io_spi_flags.get('psram_dma_direct', False):
        _warn_ignored_idf61_field(full_config.get('name'), 'io_spi_config.flags.psram_dma_direct')

    panel_config_parsed = _parse_lcd_panel_dev_config_dict(sub_config)

    # Get SPI bus name from peripherals
    device_name = full_config.get('name')
    spi_bus_name = None
    peripherals_list = None
    peripherals_list = full_config.get('peripherals')
    if peripherals_list is None or len(peripherals_list) == 0:
        peripherals_list = sub_config.get('peripherals')
    if peripherals_list is None or len(peripherals_list) == 0:
        # Try to get peripherals from nested io_spi_config
        peripherals_list = io_spi_config.get('peripherals')

    if peripherals_list:
        spi_bus_name, explicit_spi = _find_bound_peripheral(device_name, peripherals_list, 'spi', peripherals_dict)
    else:
        explicit_spi = False

    # Fallback to peripherals_dict if not found in config
    if not spi_bus_name and peripherals_dict and not explicit_spi:
        logger.warning('LCD display device %s uses legacy global SPI fallback; add spi_name.', device_name)
        spi_bus_name = _find_peripheral_name_in_dict(peripherals_dict, 'spi')

    if not spi_bus_name:
        raise ValueError(f'LCD display device {device_name} require valid SPI peripherals.')

    return {
        'spi_name': spi_bus_name,
        'panel_config': panel_config_parsed,
        'io_spi_config': io_spi_config_parsed,
    }

def _normalize_vendor_config(value):
    """Use a null pointer for absent or automatic panel vendor configuration."""
    return None if value in (None, '', 'auto', 'NULL') else value


def _parse_lcd_panel_dev_config_dict(sub_config: dict) -> dict:
    """Shared esp_lcd_panel_dev_config_t-style block (SPI / PARLIO)."""
    lcd_panel_config = sub_config.get('lcd_panel_config', {})
    return {
        'reset_gpio_num': lcd_panel_config.get('reset_gpio_num', -1),
        'rgb_ele_order': lcd_panel_config.get('rgb_ele_order', 'LCD_RGB_ELEMENT_ORDER_RGB'),
        'data_endian': lcd_panel_config.get('data_endian', 'LCD_RGB_DATA_ENDIAN_BIG'),
        'bits_per_pixel': lcd_panel_config.get('bits_per_pixel', 16),
        'flags': {
            'reset_active_high': lcd_panel_config.get('flags', {}).get('reset_active_high', False)
        },
        'vendor_config': _normalize_vendor_config(lcd_panel_config.get('vendor_config'))
    }

def parse_parlio_sub_config(full_config: dict = None, peripherals_dict=None) -> dict:
    """Parse PARLIO (esp_lcd_io_parl) sub configuration; no SPI peripheral reference."""
    idf_version = get_idf_version()
    if idf_version != (0, 0, 0) and idf_version < (5, 5, 0):
        raise ValueError('LCD display sub_type parlio requires ESP-IDF v5.5 or later')

    sub_config = full_config.get('config', {})
    x_max = int(sub_config.get('x_max', 320))
    io = sub_config.get('io_parl_config', {})

    data_nums = io.get('data_gpio_nums')
    if data_nums is not None:
        data_nums = [int(x) for x in data_nums]
    else:
        data_nums = [int(io.get(f'data_gpio_{i}', -1)) for i in range(8)]

    while len(data_nums) < 8:
        data_nums.append(-1)
    data_nums = data_nums[:8]

    default_max_transfer = x_max * 20 * 2
    max_transfer = int(io.get('max_transfer_bytes', default_max_transfer))
    if max_transfer <= 0:
        max_transfer = default_max_transfer

    io_parl_parsed = {
        'dc_gpio_num': int(io.get('dc_gpio_num', -1)),
        'clk_gpio_num': int(io.get('clk_gpio_num', -1)),
        'cs_gpio_num': int(io.get('cs_gpio_num', -1)),
        'data_gpio_nums': data_nums,
        'data_width': int(io.get('data_width', 1)),
        'pclk_hz': int(io.get('pclk_hz', 40000000)),
        'clk_src': resolve_idf_macro(
            io.get('clk_src', 'PARLIO_CLK_SRC_DEFAULT'),
            default='PARLIO_CLK_SRC_DEFAULT',
            prefixes=('PARLIO_CLK_SRC_',),
            known=KNOWN_PARLIO_CLK_SRC,
            field_name='clk_src',
        ),
        'max_transfer_bytes': max_transfer,
        'dma_burst_size': int(io.get('dma_burst_size', 32)),
        'trans_queue_depth': int(io.get('trans_queue_depth', 10)),
        'lcd_cmd_bits': int(io.get('lcd_cmd_bits', 8)),
        'lcd_param_bits': int(io.get('lcd_param_bits', 8)),
        'dc_levels': {
            'dc_cmd_level': int(io.get('dc_levels', {}).get('dc_cmd_level', 0)),
            'dc_data_level': int(io.get('dc_levels', {}).get('dc_data_level', 1)),
        },
        'flags': {
            'cs_active_high': io.get('flags', {}).get('cs_active_high', False),
        },
    }

    return {
        'io_parl': io_parl_parsed,
        'panel_config': _parse_lcd_panel_dev_config_dict(sub_config),
    }

def _rgb_bits_per_pixel_from_color_format(color_format: str, default: int = 16) -> int:
    """Best-effort RGB bits-per-pixel from ESP-IDF LCD color format constants."""
    if not isinstance(color_format, str):
        return default
    if 'RGB888' in color_format:
        return 24
    if 'RGB666' in color_format:
        return 18
    if 'RGB565' in color_format:
        return 16
    return default

def _parse_rgb_data_gpio_nums(rgb_config: dict) -> list:
    data_nums = rgb_config.get('data_gpio_nums')
    if data_nums is not None:
        return list(data_nums)
    return [rgb_config.get(f'data_gpio_{i}', -1) for i in range(int(rgb_config.get('data_width', 16)))]

def parse_rgb_sub_config(full_config: dict = None, peripherals_dict=None) -> dict:
    """Parse RGB (esp_lcd_new_rgb_panel) sub configuration."""
    sub_config = full_config.get('config', {})
    rgb_config = sub_config.get('rgb_panel_config', {})
    timings = rgb_config.get('timings', {})
    timing_flags = timings.get('flags', {})
    flags = rgb_config.get('flags', {})
    idf_major = get_idf_version()[0]

    user_fbs_func = rgb_config.get('user_fbs_func', sub_config.get('user_fbs_func', ''))
    if user_fbs_func and idf_major < 6:
        raise ValueError('RGB user_fbs_func requires ESP-IDF v6.0 or later')

    in_color_format = rgb_config.get('in_color_format', 'LCD_COLOR_FMT_RGB565')
    out_color_format = rgb_config.get('out_color_format', in_color_format)
    bits_per_pixel = int(rgb_config.get(
        'bits_per_pixel',
        sub_config.get('bits_per_pixel', _rgb_bits_per_pixel_from_color_format(in_color_format)),
    ))

    panel_config = {
        'clk_src': resolve_idf_macro(
            rgb_config.get('clk_src', 'LCD_CLK_SRC_DEFAULT'),
            default='LCD_CLK_SRC_DEFAULT',
            prefixes=('LCD_CLK_SRC_',),
            known=KNOWN_LCD_CLK_SRC,
            field_name='clk_src',
        ),
        'timings': {
            'pclk_hz': int(timings.get('pclk_hz', rgb_config.get('pclk_hz', 18000000))),
            'h_res': int(timings.get('h_res', sub_config.get('x_max', 800))),
            'v_res': int(timings.get('v_res', sub_config.get('y_max', 480))),
            'hsync_pulse_width': int(timings.get('hsync_pulse_width', 1)),
            'hsync_back_porch': int(timings.get('hsync_back_porch', 40)),
            'hsync_front_porch': int(timings.get('hsync_front_porch', 20)),
            'vsync_pulse_width': int(timings.get('vsync_pulse_width', 1)),
            'vsync_back_porch': int(timings.get('vsync_back_porch', 10)),
            'vsync_front_porch': int(timings.get('vsync_front_porch', 5)),
            'flags': {
                'hsync_idle_low': timing_flags.get('hsync_idle_low', False),
                'vsync_idle_low': timing_flags.get('vsync_idle_low', False),
                'de_idle_high': timing_flags.get('de_idle_high', False),
                'pclk_active_neg': timing_flags.get('pclk_active_neg', True),
                'pclk_idle_high': timing_flags.get('pclk_idle_high', False),
            },
        },
        'data_width': int(rgb_config.get('data_width', 16)),
        'num_fbs': int(rgb_config.get('num_fbs', 1)),
        'bounce_buffer_size_px': int(rgb_config.get('bounce_buffer_size_px', 0)),
        'dma_burst_size': int(rgb_config.get('dma_burst_size', 64)),
        'hsync_gpio_num': rgb_config.get('hsync_gpio_num', -1),
        'vsync_gpio_num': rgb_config.get('vsync_gpio_num', -1),
        'de_gpio_num': rgb_config.get('de_gpio_num', -1),
        'pclk_gpio_num': rgb_config.get('pclk_gpio_num', -1),
        'disp_gpio_num': rgb_config.get('disp_gpio_num', -1),
        'data_gpio_nums': _parse_rgb_data_gpio_nums(rgb_config),
        'flags': {
            'disp_active_low': flags.get('disp_active_low', False),
            'refresh_on_demand': flags.get('refresh_on_demand', False),
            'fb_in_psram': flags.get('fb_in_psram', True),
            'double_fb': flags.get('double_fb', False),
            'no_fb': flags.get('no_fb', False),
            'bb_invalidate_cache': flags.get('bb_invalidate_cache', False),
        },
    }

    if idf_major >= 6:
        panel_config['in_color_format'] = in_color_format
        panel_config['out_color_format'] = out_color_format
    else:
        panel_config['bits_per_pixel'] = bits_per_pixel

    return {
        'user_fbs_func': user_fbs_func,
        'panel_config': panel_config,
    }

def _parse_3wire_spi_line_config(line_config: dict) -> dict:
    """Parse spi_line_config_t, emitting only the active union member for each line."""
    parsed = {}

    for line in ('cs', 'scl', 'sda'):
        type_key = f'{line}_io_type'
        gpio_key = f'{line}_gpio_num'
        expander_key = f'{line}_expander_pin'
        io_type = line_config.get(type_key, 'IO_TYPE_GPIO')

        parsed[type_key] = io_type
        if io_type == 'IO_TYPE_EXPANDER':
            parsed[expander_key] = line_config.get(expander_key, -1)
        else:
            parsed[gpio_key] = line_config.get(gpio_key, -1)

    parsed['io_expander'] = None
    return parsed

def _parse_3wire_spi_io_config_dict(sub_config: dict) -> dict:
    """Parse esp_lcd_panel_io_3wire_spi_config_t-style block."""
    io = sub_config.get('io_3wire_spi_config', {})
    flags = io.get('flags', {})
    return {
        'line_config': _parse_3wire_spi_line_config(io.get('line_config', {})),
        'expect_clk_speed': int(io.get('expect_clk_speed', 500000)),
        'spi_mode': int(io.get('spi_mode', 0)),
        'lcd_cmd_bytes': int(io.get('lcd_cmd_bytes', 1)),
        'lcd_param_bytes': int(io.get('lcd_param_bytes', 1)),
        'flags': {
            'use_dc_bit': flags.get('use_dc_bit', True),
            'dc_zero_on_data': flags.get('dc_zero_on_data', False),
            'lsb_first': flags.get('lsb_first', False),
            'cs_high_active': flags.get('cs_high_active', False),
            'del_keep_cs_inactive': flags.get('del_keep_cs_inactive', True),
        },
    }

def parse_rgb_3wire_spi_sub_config(full_config: dict = None, peripherals_dict=None) -> dict:
    """Parse RGB LCD with 3-wire SPI command IO sub configuration."""
    sub_config = full_config.get('config', {})
    rgb_sub_cfg = parse_rgb_sub_config(full_config, peripherals_dict)
    panel_config = _parse_lcd_panel_dev_config_dict(sub_config)

    io_3wire = sub_config.get('io_3wire_spi_config', {})
    lcd_panel_config = sub_config.get('lcd_panel_config', {})

    return {
        'io_expander_name': io_3wire.get('io_expander_name', ''),
        'user_fbs_func': rgb_sub_cfg.get('user_fbs_func', ''),
        'io_3wire_spi_config': _parse_3wire_spi_io_config_dict(sub_config),
        'rgb_panel_config': rgb_sub_cfg.get('panel_config', {}),
        'panel_config': panel_config,
        'auto_del_panel_io': lcd_panel_config.get('auto_del_panel_io', False),
    }

def parse_i80_sub_config(full_config: dict = None, peripherals_dict=None) -> dict:
    """Parse I80 sub configuration."""
    sub_config = full_config.get('config', {})
    idf_version = get_idf_version()

    bus_config = sub_config.get('bus_config', {})
    bus_flags = bus_config.get('flags', {})
    bus_config_parsed = {
        'dc_gpio_num': bus_config.get('dc_gpio_num', -1),
        'wr_gpio_num': bus_config.get('wr_gpio_num', -1),
        'clk_src': resolve_idf_macro(
            bus_config.get('clk_src', 'LCD_CLK_SRC_DEFAULT'),
            default='LCD_CLK_SRC_DEFAULT',
            prefixes=('LCD_CLK_SRC_',),
            known=KNOWN_LCD_CLK_SRC,
            field_name='clk_src',
            extra_allowed=(0,),
        ),
        'data_gpio_nums': bus_config.get('data_gpio_nums', [-1] * 8),
        'bus_width': bus_config.get('bus_width', 8),
        'max_transfer_bytes': bus_config.get('max_transfer_bytes', 4092),
        'dma_burst_size': bus_config.get('dma_burst_size', 64),
    }
    if idf_version >= IDF_VERSION_WITH_I80_ALLOW_PD:
        bus_config_parsed['flags'] = {
            'allow_pd': bool(bus_flags.get('allow_pd', False)),
        }
    elif bus_flags.get('allow_pd', False):
        _warn_ignored_idf601_field(full_config.get('name'), 'bus_config.flags.allow_pd')

    io_config = sub_config.get('io_config', {})
    io_config_parsed = {
        'cs_gpio_num': io_config.get('cs_gpio_num', -1),
        'pclk_hz': io_config.get('pclk_hz', 10000000),
        'trans_queue_depth': io_config.get('trans_queue_depth', 10),
        'lcd_cmd_bits': io_config.get('lcd_cmd_bits', 8),
        'lcd_param_bits': io_config.get('lcd_param_bits', 8),
        'dc_levels': {
            'dc_idle_level': io_config.get('dc_levels', {}).get('dc_idle_level', 0),
            'dc_cmd_level': io_config.get('dc_levels', {}).get('dc_cmd_level', 0),
            'dc_dummy_level': io_config.get('dc_levels', {}).get('dc_dummy_level', 0),
            'dc_data_level': io_config.get('dc_levels', {}).get('dc_data_level', 1),
        },
        'flags': {
            'cs_active_high': io_config.get('flags', {}).get('cs_active_high', False),
            'reverse_color_bits': io_config.get('flags', {}).get('reverse_color_bits', False),
            'swap_color_bytes': io_config.get('flags', {}).get('swap_color_bytes', False),
            'pclk_active_neg': io_config.get('flags', {}).get('pclk_active_neg', False),
            'pclk_idle_low': io_config.get('flags', {}).get('pclk_idle_low', False),
        }
    }

    panel_config = sub_config.get('panel_config', {})
    panel_config_parsed = {
        'reset_gpio_num': panel_config.get('reset_gpio_num', -1),
        'rgb_ele_order': panel_config.get('rgb_ele_order', 'LCD_RGB_ELEMENT_ORDER_RGB'),
        'data_endian': panel_config.get('data_endian', 'LCD_RGB_DATA_ENDIAN_BIG'),
        'bits_per_pixel': panel_config.get('bits_per_pixel', 16),
        'flags': {
            'reset_active_high': panel_config.get('flags', {}).get('reset_active_high', False)
        },
        'vendor_config': _normalize_vendor_config(panel_config.get('vendor_config'))
    }

    return {
        'bus_config': bus_config_parsed,
        'io_config': io_config_parsed,
        'panel_config': panel_config_parsed,
    }


def _panel_gap(name, config, field):
    value = config.get(field, 0)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 65535:
        raise ValueError(f"LCD '{name}': {field} must be an integer from 0 to 65535")
    return value


def _area_alignment(name, config, field, resolution):
    value = config.get(field, 1)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        raise ValueError(f"LCD '{name}': {field} must be an integer from 1 to 65535")
    # The last window must stay aligned without extending past the panel edge.
    if value > 1 and (isinstance(resolution, bool) or not isinstance(resolution, int)
                      or resolution <= 0 or resolution % value):
        raise ValueError(f"LCD '{name}': {field} ({value}) must divide the resolution ({resolution})")
    return value


def parse(name: str, full_config: dict, peripherals_dict=None) -> dict:
    """Parse LCD Display device configuration from YAML"""
    sub_type = full_config.get('sub_type')
    chip = full_config.get('chip', 'generic_lcd')

    # sub_type is mandatory
    if not sub_type:
        raise ValueError(f"LCD Display device '{name}' is missing required 'sub_type' field")

    # Validate sub_type value
    if sub_type not in ['dsi', 'spi', 'parlio', 'rgb', 'rgb_3wire_spi', 'i80']:
        raise ValueError(f"LCD Display device '{name}' has invalid 'sub_type' value '{sub_type}'")

    frame_format = _derive_frame_format(full_config, sub_type)

    # Parse sub configuration based on sub_type and extract common parameters
    if sub_type == 'dsi':
        sub_cfg = parse_dsi_sub_config(full_config, peripherals_dict)
        # Set the dsi member of the union
        sub_cfg_union = {'dsi': sub_cfg}
        # Extract common parameters from DSI sub config
        lcd_width = sub_cfg.get('dpi_config', {}).get('video_timing', {}).get('h_size', 1024)
        lcd_height = sub_cfg.get('dpi_config', {}).get('video_timing', {}).get('v_size', 600)
        need_reset = full_config.get('config').get('need_reset', True)
        invert_color = full_config.get('config').get('invert_color', False)
        rgb_ele_order = full_config.get('config').get('rgb_ele_order', 'LCD_RGB_ELEMENT_ORDER_RGB')
        data_endian = full_config.get('config').get('data_endian', 'LCD_RGB_DATA_ENDIAN_BIG')
        dpi_cfg = sub_cfg.get('dpi_config', {})
        default_bpp = _rgb_bits_per_pixel_from_color_format(
            dpi_cfg.get('out_color_format'),
            _rgb_bits_per_pixel_from_color_format(dpi_cfg.get('in_color_format'), 16),
        )
        bits_per_pixel = full_config.get('config').get('bits_per_pixel', default_bpp)
    elif sub_type == 'spi':
        sub_cfg = parse_spi_sub_config(full_config, peripherals_dict)
        # Set the spi member of the union
        sub_cfg_union = {'spi': sub_cfg}
        # Extract common parameters from SPI sub config
        lcd_width = full_config.get('config').get('x_max', 320)
        lcd_height = full_config.get('config').get('y_max', 240)
        need_reset = full_config.get('config').get('need_reset', True)
        invert_color = full_config.get('config').get('invert_color', False)
        rgb_ele_order = sub_cfg.get('panel_config', {}).get('rgb_ele_order', 'LCD_RGB_ELEMENT_ORDER_RGB')
        data_endian = sub_cfg.get('panel_config', {}).get('data_endian', 'LCD_RGB_DATA_ENDIAN_BIG')
        bits_per_pixel = sub_cfg.get('panel_config', {}).get('bits_per_pixel', 16)
    elif sub_type == 'parlio':
        sub_cfg = parse_parlio_sub_config(full_config, peripherals_dict)
        sub_cfg_union = {'parlio': sub_cfg}
        lcd_width = full_config.get('config').get('x_max', 320)
        lcd_height = full_config.get('config').get('y_max', 240)
        need_reset = full_config.get('config').get('need_reset', True)
        invert_color = full_config.get('config').get('invert_color', False)
        rgb_ele_order = sub_cfg.get('panel_config', {}).get('rgb_ele_order', 'LCD_RGB_ELEMENT_ORDER_RGB')
        data_endian = sub_cfg.get('panel_config', {}).get('data_endian', 'LCD_RGB_DATA_ENDIAN_BIG')
        bits_per_pixel = sub_cfg.get('panel_config', {}).get('bits_per_pixel', 16)
    elif sub_type == 'rgb':
        sub_cfg = parse_rgb_sub_config(full_config, peripherals_dict)
        sub_cfg_union = {'rgb': sub_cfg}
        panel_config = sub_cfg.get('panel_config', {})
        timings = panel_config.get('timings', {})
        lcd_width = timings.get('h_res', 800)
        lcd_height = timings.get('v_res', 480)
        need_reset = full_config.get('config').get('need_reset', True)
        invert_color = full_config.get('config').get('invert_color', False)
        rgb_ele_order = full_config.get('config').get('rgb_ele_order', 'LCD_RGB_ELEMENT_ORDER_RGB')
        data_endian = full_config.get('config').get('data_endian', 'LCD_RGB_DATA_ENDIAN_BIG')
        bits_per_pixel = full_config.get('config').get(
            'bits_per_pixel',
            panel_config.get('bits_per_pixel',
                             _rgb_bits_per_pixel_from_color_format(panel_config.get('in_color_format'), 16)),
        )
    elif sub_type == 'rgb_3wire_spi':
        sub_cfg = parse_rgb_3wire_spi_sub_config(full_config, peripherals_dict)
        sub_cfg_union = {'rgb_3wire_spi': sub_cfg}
        panel_config = sub_cfg.get('rgb_panel_config', {})
        timings = panel_config.get('timings', {})
        lcd_width = timings.get('h_res', 800)
        lcd_height = timings.get('v_res', 480)
        need_reset = full_config.get('config').get('need_reset', True)
        invert_color = full_config.get('config').get('invert_color', False)
        rgb_ele_order = sub_cfg.get('panel_config', {}).get('rgb_ele_order', 'LCD_RGB_ELEMENT_ORDER_RGB')
        data_endian = sub_cfg.get('panel_config', {}).get('data_endian', 'LCD_RGB_DATA_ENDIAN_BIG')
        bits_per_pixel = full_config.get('config').get(
            'bits_per_pixel',
            panel_config.get('bits_per_pixel',
                             _rgb_bits_per_pixel_from_color_format(panel_config.get('in_color_format'), 16)),
        )
    elif sub_type == 'i80':
        sub_cfg = parse_i80_sub_config(full_config, peripherals_dict)
        sub_cfg_union = {'i80': sub_cfg}
        lcd_width = full_config.get('config').get('x_max', 240)
        lcd_height = full_config.get('config').get('y_max', 280)
        need_reset = full_config.get('config').get('need_reset', True)
        invert_color = full_config.get('config').get('invert_color', False)
        rgb_ele_order = sub_cfg.get('panel_config', {}).get('rgb_ele_order', 'LCD_RGB_ELEMENT_ORDER_RGB')
        data_endian = sub_cfg.get('panel_config', {}).get('data_endian', 'LCD_RGB_DATA_ENDIAN_BIG')
        bits_per_pixel = sub_cfg.get('panel_config', {}).get('bits_per_pixel', 16)
    else:
        raise ValueError(f'Unsupported sub_type: {sub_type}')

    config = full_config['config']
    te_gpio_num = config.get('te_gpio_num', -1)
    if (isinstance(te_gpio_num, bool) or not isinstance(te_gpio_num, int)
            or not -1 <= te_gpio_num <= 0x7FFFFFFF
            or not current_soc().valid_gpio(te_gpio_num, direction='input')):
        raise ValueError(f"LCD '{name}': te_gpio_num must be -1 or a valid input GPIO, got {te_gpio_num!r}")

    return {
        'struct_type': 'dev_display_lcd_config_t',
        'struct_var': f'{name}_cfg',
        'struct_init': {
            'name': name,
            'chip': chip,
            'sub_type': sub_type,
            'lcd_width': lcd_width,
            'lcd_height': lcd_height,
            'swap_xy': config.get('swap_xy', False),
            'mirror_x': config.get('mirror_x', False),
            'mirror_y': config.get('mirror_y', False),
            'need_reset': need_reset,
            'invert_color': invert_color,
            'rgb_ele_order': rgb_ele_order,
            'data_endian': data_endian,
            'bits_per_pixel': bits_per_pixel,
            'frame_format': frame_format,
            'sub_cfg': sub_cfg_union,
            'area_align_x': _area_alignment(name, config, 'area_align_x', lcd_width),
            'area_align_y': _area_alignment(name, config, 'area_align_y', lcd_height),
            'te_gpio_num': te_gpio_num,
            'x_gap': _panel_gap(name, config, 'x_gap'),
            'y_gap': _panel_gap(name, config, 'y_gap'),
        }
    }


def get_defines(name: str, parse_result: dict) -> dict:
    struct_init = parse_result['struct_init']
    defines = {}
    for suffix, field in (('WIDTH', 'lcd_width'), ('HEIGHT', 'lcd_height')):
        value = struct_init[field]
        if isinstance(value, bool) or not isinstance(value, int):
            logger.warning("LCD '%s': omitting %s macro for non-integer dimension %r.", name, suffix, value)
            continue
        defines[suffix] = value
    return defines
