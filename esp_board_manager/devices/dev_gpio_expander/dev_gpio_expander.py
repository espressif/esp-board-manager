# SPDX-FileCopyrightText: 2025-2026 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.

# GPIO Expander device config parser
VERSION = 'v1.0.0'

import logging
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

DEV_IO_EXPANDER_MAX_ADDR_COUNT = 2
logger = logging.getLogger(__name__)


def get_includes() -> list:
    """Return list of required include headers for IO Expander device"""
    return [
        'dev_gpio_expander.h'
    ]


def parse_i2c_addresses(addr_input):
    """Parse I2C addresses from yaml"""
    if isinstance(addr_input, str):
        addr_input = addr_input.split(',')
    elif not isinstance(addr_input, list):
        addr_input = [addr_input]
    if not 1 <= len(addr_input) <= DEV_IO_EXPANDER_MAX_ADDR_COUNT:
        raise ValueError(f'i2c_addr must contain 1 to {DEV_IO_EXPANDER_MAX_ADDR_COUNT} addresses')

    addresses = []
    for addr in addr_input:
        if isinstance(addr, str):
            addr = addr.strip()
            base = 16 if addr.lower().lstrip('+-').startswith('0x') else 10
            try:
                addr = int(addr, base)
            except ValueError as exc:
                raise ValueError(f'i2c_addr value {addr!r} must be an even 8-bit write address from 0x02 to 0xFE') from exc
        if type(addr) is not int or not 0 < addr <= 0xFE or addr & 1:
            raise ValueError(f'i2c_addr value {addr!r} must be an even 8-bit write address from 0x02 to 0xFE')
        addresses.append(addr)
    return addresses


def _parse_pin_mask(pins, field, max_pins):
    if not isinstance(pins, list):
        raise ValueError(f'config.{field} must be a list of pins')
    mask = 0
    for pin in pins:
        if type(pin) is not int or not 0 <= pin < max_pins:
            raise ValueError(f'config.{field} pin {pin!r} must be an integer from 0 to {max_pins - 1}')
        pin_bit = 1 << pin
        if mask & pin_bit:
            raise ValueError(f'config.{field} lists pin {pin} more than once')
        mask |= pin_bit
    return mask


def _parse_output_mask(values, pins, field):
    if not isinstance(values, list) or len(values) != len(pins):
        raise ValueError(f'config.{field} must contain one value per pin in output_io_mask')
    mask = 0
    for pin, value in zip(pins, values):
        if type(value) is not int or value not in (0, 1):
            raise ValueError(f'config.{field} value for pin {pin} must be 0 or 1, got {value!r}')
        mask |= value << pin
    return mask


def parse(name: str, config: dict, peripherals_dict=None) -> dict:
    """Parse IO Expander device configuration from YAML to C structure"""
    # Parse the device name - use name directly for C naming
    c_name = name.replace('-', '_')  # Convert hyphens to underscores for C naming

    # Get the device config
    device_config = config.get('config', {})
    peripherals = config.get('peripherals', [])
    if not isinstance(device_config, dict):
        raise ValueError(f'IO Expander device {name} config must be a map')
    if not isinstance(peripherals, list) or not all(isinstance(item, dict) for item in peripherals):
        raise ValueError(f'IO Expander device {name} peripherals must be a list of maps')

    # Get chip and type from device level
    chip_name = config.get('chip', 'tca9554')
    device_type = config.get('type', 'gpio_expander')

    # Process peripherals to find I2C master
    matches = []
    for periph in peripherals:
        periph_name = periph.get('i2c_name', periph.get('name', ''))
        explicit = 'i2c_name' in periph or periph.get('_binding_role') == 'i2c'
        if explicit or (isinstance(periph_name, str) and periph_name.startswith('i2c')):
            matches.append((periph, periph_name, explicit))
    if not matches:
        raise ValueError(f'IO Expander device {name} requires one I2C peripheral entry in peripherals')
    if len(matches) > 1:
        raise ValueError(f'IO Expander device {name} references multiple i2c peripherals')
    periph, i2c_name, explicit = matches[0]
    if not isinstance(i2c_name, str) or not i2c_name:
        raise ValueError(f'IO Expander device {name} requires a nonempty i2c_name')
    if not explicit:
        logger.warning('IO Expander device %s uses legacy I2C peripheral inference; migrate to i2c_name.', name)
    if peripherals_dict is not None:
        if i2c_name not in peripherals_dict:
            raise ValueError(f"IO Expander device {name} references undefined peripheral '{i2c_name}'")
        if getattr(peripherals_dict[i2c_name], 'type', None) != 'i2c':
            raise ValueError(f'IO Expander device {name} i2c peripheral must have type i2c')
    try:
        i2c_addr = parse_i2c_addresses(periph.get('i2c_addr'))
    except ValueError as exc:
        raise ValueError(f"IO Expander device {name} peripheral '{i2c_name}' {exc}") from exc

    max_pins = device_config.get('max_pins', 8)
    pin_count_error = f'IO Expander device {name} config.max_pins must be an integer from 1 to 32'
    if isinstance(max_pins, str):
        try:
            max_pins = int(max_pins)
        except ValueError as exc:
            raise ValueError(pin_count_error) from exc
    if type(max_pins) is not int or not 1 <= max_pins <= 32:
        raise ValueError(pin_count_error)

    gpio_mapping = device_config.get('gpio_mapping', {})
    if not isinstance(gpio_mapping, dict):
        raise ValueError(f'IO Expander device {name} config.gpio_mapping must be a map')
    unknown_keys = set(gpio_mapping) - {'enabled', 'start_io_num'}
    if unknown_keys:
        raise ValueError(f'IO Expander device {name} config.gpio_mapping has unknown keys: {sorted(unknown_keys)}')
    gpio_mapping_enabled = gpio_mapping.get('enabled', False)
    if not isinstance(gpio_mapping_enabled, bool):
        raise ValueError(f'IO Expander device {name} config.gpio_mapping.enabled must be boolean')
    gpio_start_io_num = -1  # Resolve the target-dependent GPIO_NUM_MAX at runtime.
    if 'start_io_num' in gpio_mapping:
        gpio_start_io_num = gpio_mapping['start_io_num']
        if (isinstance(gpio_start_io_num, bool) or not isinstance(gpio_start_io_num, int)
                or not 0 <= gpio_start_io_num <= 2147483616):
            raise ValueError(f'IO Expander device {name} config.gpio_mapping.start_io_num must be an integer '
                             'from 0 to 2147483616; it must also be >= GPIO_NUM_MAX on the target')

    output_pins = device_config.get('output_io_mask', [])
    input_pins = device_config.get('input_io_mask')
    output_io_mode_mask = 0
    enable_mode_set = False
    try:
        output_io_mask = _parse_pin_mask(output_pins, 'output_io_mask', max_pins)
        input_io_mask = _parse_pin_mask([] if input_pins is None else input_pins, 'input_io_mask', max_pins)
        io_pullup_mask = _parse_pin_mask(device_config.get('io_pullup_list', []), 'io_pullup_list', max_pins)
        io_pulldown_mask = _parse_pin_mask(device_config.get('io_pulldown_list', []), 'io_pulldown_list', max_pins)
        if output_io_mask & input_io_mask:
            raise ValueError('config.output_io_mask and input_io_mask must not share pins')
        if io_pullup_mask & io_pulldown_mask:
            raise ValueError('config.io_pullup_list and io_pulldown_list must not share pins')
        output_io_level_mask = _parse_output_mask(
            device_config.get('output_io_level_mask', []), output_pins, 'output_io_level_mask',
        )
        if 'output_io_mode_mask' in device_config:
            output_io_mode_mask = _parse_output_mask(
                device_config['output_io_mode_mask'], output_pins, 'output_io_mode_mask',
            )
            enable_mode_set = bool(output_pins)
    except ValueError as exc:
        raise ValueError(f'IO Expander device {name} {exc}') from exc

    result = {
        'struct_type': 'dev_io_expander_config_t',
        'struct_var': f'{c_name}_cfg',
        'struct_init': {
            'name': c_name,
            'type': device_type,
            'chip': chip_name,
            'i2c_name': i2c_name,
            'i2c_addr_count': len(i2c_addr),
            'i2c_addr': i2c_addr,
            'max_pins': max_pins,
            'gpio_mapping_enabled': gpio_mapping_enabled,
            'gpio_start_io_num': gpio_start_io_num,
            'output_io_mask': output_io_mask,
            'output_io_level_mask': output_io_level_mask,
            'enable_mode_set': enable_mode_set,
            'output_io_mode_mask': output_io_mode_mask,
            'io_pullup_mask': io_pullup_mask,
            'io_pulldown_mask': io_pulldown_mask,
            'input_io_mask': input_io_mask
        }
    }

    return result


def extract_metadata(name: str, raw_config: dict, parse_result: dict, context: dict) -> dict:
    """Expose the configured virtual GPIO range separately from native IO."""
    cfg = parse_result.get('struct_init', {})
    if not cfg.get('gpio_mapping_enabled', False):
        return {'io': {}}
    return {
        'io': {},
        'gpio_mapping': {
            'start_io_num': cfg['gpio_start_io_num'],
            'max_pins': cfg['max_pins'],
        },
    }
