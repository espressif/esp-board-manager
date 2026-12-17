# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.

"""Generate compile-time device macros from resolved board configurations."""

import logging
import re
from pathlib import Path
from typing import Any, Dict, Iterable, Tuple


DEVICE_DEFINES_FILENAME = 'gen_board_device_defines.h'

_HEADER = '''/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * Generated board device defines
 * DO NOT MODIFY THIS FILE MANUALLY
 *
 * These macros are generation-time snapshots of the resolved board YAML.
 * Their values remain fixed after esp_board_device_override_config(), runtime
 * table edits, or the addition of runtime nodes.
 *
 * See LICENSE file for details.
 */

#pragma once'''

_STRING_ESCAPES = str.maketrans({
    **{chr(code): f'\\{code:03o}' for code in (*range(32), 127)},
    '\\': r'\\',
    '"': r'\"',
    '\n': r'\n',
    '\r': r'\r',
    '\t': r'\t',
    '?': r'\?',  # Prevent C trigraphs in string literals.
})


def _device_token(name: str) -> str:
    token = re.sub(r'[^A-Za-z0-9]', '_', name).strip('_').upper()
    if not re.fullmatch(r'[A-Z_][A-Z0-9_]*', token):
        raise ValueError(f'Device name {name!r} does not form a valid macro token')
    return token


def _format_value(name: str, field: str, value: Any) -> str:
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, int):
        return f'({value:d})' if value < 0 else f'{value:d}'
    if isinstance(value, str):
        return '"' + value.translate(_STRING_ESCAPES) + '"'
    raise TypeError(f'Device {name!r} field {field!r} has unsupported macro value type {type(value).__name__}')


def _get_device_fields(artifact: Dict[str, Any]) -> dict:
    get_defines = artifact['parse_func'].__globals__.get('get_defines')
    if get_defines is None:
        return {}

    name = artifact['name']
    defines = get_defines(name, artifact['result'])
    if not isinstance(defines, dict):
        raise ValueError(f'get_defines for device {name!r} must return a dict')

    fields = {}
    for field, value in defines.items():
        if not isinstance(field, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]*', field):
            raise ValueError(f'Device {name!r} has invalid macro field suffix {field!r}')
        if value is not None:
            # Compare the original types and values as well as the C literals.
            fields[field] = (type(value), value, _format_value(name, field, value))
    return fields


def _omit_macro(lines: list, log: logging.Logger, macro: str, reason: str) -> None:
    message = f'Omitted {macro} because {reason}.'
    log.warning(message)
    lines.append(f'/* {message} */')


def write_device_defines(
    output_path: Path,
    variants: Iterable[Tuple[str, Iterable[Dict[str, Any]]]],
    log: logging.Logger,
) -> None:
    """Write the device presence and parameters shared by all board variants."""
    device_names = {}
    variant_devices = []
    for variant_name, artifacts in variants:
        devices = {}
        for artifact in artifacts:
            name = artifact['name']
            token = _device_token(name)
            previous = device_names.setdefault(token, name)
            if previous != name:
                raise ValueError(f'Device names {previous!r} and {name!r} both map to macro token {token!r}')
            devices[token] = _get_device_fields(artifact)
        variant_devices.append((variant_name, devices))

    lines = [_HEADER]
    for token in sorted(device_names):
        lines.append('')
        presence = f'ESP_BOARD_HAS_DEV_{token}'
        missing_variants = [name for name, devices in variant_devices if token not in devices]
        if missing_variants:
            _omit_macro(lines, log, presence, f'the device is missing from {", ".join(missing_variants)}')
            continue

        lines.append(f'#define {presence}  1')
        variant_fields = [devices[token] for _, devices in variant_devices]
        for field in sorted(set().union(*variant_fields)):
            macro = f'ESP_BOARD_DEV_{token}_{field}'
            values = [fields.get(field) for fields in variant_fields]
            if None in values:
                _omit_macro(lines, log, macro, 'the parameter is missing from some board variants')
            elif any(value != values[0] for value in values[1:]):
                _omit_macro(lines, log, macro, 'the parameter type or value differs across board variants')
            else:
                _, _, literal = values[0]
                lines.append(f'#define {macro}  {literal}')

    output_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
