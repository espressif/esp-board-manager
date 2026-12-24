# SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.

"""
SDKConfig management for ESP Board Manager
"""

import json
import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple, Union

from .utils.logger import LoggerMixin
from .utils.file_utils import normalize_project_dir, resolve_project_root_dir, safe_write_file
from .utils.yaml_utils import load_yaml_safe
import yaml


SDKCONFIG_DEFAULTS_BOARD_FILE = 'sdkconfig.defaults.board'


def _cmake_cache_value(build_dir: Path, key: str) -> str:
    cache_file = build_dir / 'CMakeCache.txt'
    prefix = f'{key}:'
    try:
        if not cache_file.is_file():
            return ''
        with cache_file.open(encoding='utf-8', errors='replace') as cache:
            for line in cache:
                if line.startswith(prefix):
                    return line.rstrip('\r\n').partition('=')[2]
    except OSError:
        return ''
    return ''


def cached_sdkconfig_defaults(build_dir: Path) -> str:
    return _cmake_cache_value(build_dir, 'SDKCONFIG_DEFAULTS')


def cached_idf_target(build_dir: Path) -> Optional[str]:
    return SDKConfigManager.normalize_idf_target_string(_cmake_cache_value(build_dir, 'IDF_TARGET'))


def build_target_mismatch_message(
    project_dir: Path, build_dir: Path, cached_target: str, board: Optional[str], board_target: str,
) -> str:
    command = 'idf.py'
    if build_dir != project_dir / 'build':
        path = subprocess.list2cmdline([str(build_dir)]) if os.name == 'nt' else shlex.quote(str(build_dir))
        command += f' -B {path}'
    selected = f'selected board "{board}"' if board else 'selected board'
    return (
        f'Build directory "{build_dir}" targets {cached_target}, but the {selected} targets {board_target}. '
        f'Run `{command} fullclean` or `{command} set-target {board_target}` before building.'
    )


def defaults_cache_state(build_dir: Path, cached: str) -> Dict:
    """Recover the original -D inputs only if CMake still has our merged list."""
    if cached:
        try:
            state = json.loads((build_dir / 'config' / 'bmgr_defaults.json').read_text(encoding='utf-8'))
            if (isinstance(state, dict) and state.get('merged') == cached
                    and isinstance(state.get('explicit'), str) and isinstance(state.get('automatic_board'), str)):
                return state
        except (OSError, ValueError):
            pass
    return {}


class SDKConfigDefaults(NamedTuple):
    paths: List[str]
    explicit: Optional[str]  # None means CMake should use the environment, not a -D entry.
    automatic_board: str


def resolve_sdkconfig_defaults(
    project_dir: Path, generated: Path, board_defaults: Optional[str], *,
    explicit: Optional[str], cached: str, state: Dict,
) -> SDKConfigDefaults:
    """Order default files identically for CMake, build checks and same-board regeneration."""
    def paths(value: str) -> List[str]:
        resolved = (project_dir / Path(entry.strip()).expanduser() for entry in value.split(';') if entry.strip())
        return list(dict.fromkeys(str(path.resolve()) for path in resolved))

    project_defaults = project_dir / 'sdkconfig.defaults'
    base = [str(project_defaults)] if project_defaults.is_file() else []
    base.append(str(generated))
    project_resolved = str(project_defaults.resolve()) if project_defaults.is_file() else ''
    generated_resolved = str(generated.resolve())
    board_resolved = str(Path(board_defaults).resolve()) if board_defaults else ''

    def strip_leading_base(entries: List[str]) -> List[str]:
        rest = list(entries)
        if rest and project_resolved and rest[0] == project_resolved:
            if generated_resolved not in rest[1:] or (len(rest) > 1 and rest[1] == generated_resolved):
                rest.pop(0)
        if rest and rest[0] == generated_resolved and project_resolved not in rest[1:]:
            rest.pop(0)
        return rest

    env_overrides = strip_leading_base(paths(os.environ.get('SDKCONFIG_DEFAULTS', '')))

    use_cached = explicit is None and bool(cached)
    if use_cached:
        explicit = state.get('explicit', cached)
    raw_overrides = paths(explicit or '')
    cli_overrides = strip_leading_base(raw_overrides)
    if use_cached and not state and generated_resolved in raw_overrides:
        # Older extensions cached the entire list without its original -D inputs.
        lower_resolved = set(env_overrides)
        if board_resolved:
            lower_resolved.add(board_resolved)
        cli_overrides = [path for path in cli_overrides if path not in lower_resolved]
        explicit = ';'.join(cli_overrides)

    cli_set = set(cli_overrides)
    env_overrides = [path for path in env_overrides if path not in cli_set]
    higher = cli_set | set(env_overrides)

    automatic_board = ''
    board_layer: List[str] = []
    if board_defaults and board_resolved not in higher:
        automatic_board = board_defaults
        board_layer.append(board_defaults)

    base = [path for path in base if str(Path(path).resolve()) not in higher]
    return SDKConfigDefaults(base + board_layer + env_overrides + cli_overrides, explicit, automatic_board)


def expand_sdkconfig_defaults(paths: Sequence[str], idf_target: Optional[str]) -> List[str]:
    """Mirror the per-file target suffix expansion performed by ESP-IDF CMake."""
    target = SDKConfigManager.normalize_idf_target_string(idf_target)
    expanded = []
    for base in paths:
        expanded.append(base)
        if target:
            specific = f'{base}.{target}'
            if Path(specific).is_file():
                expanded.append(specific)
    return expanded


class SDKConfigManager(LoggerMixin):
    """Manages SDKConfig file operations, auto-enabling features, and board-specific configurations"""

    _SDKCONFIG_SET_RE = re.compile(r'^(CONFIG_[A-Za-z0-9_]+)\s*=')
    _SDKCONFIG_BOOL_SET_RE = re.compile(r'^(CONFIG_[A-Za-z0-9_]+)\s*=\s*([yn])$')
    _SDKCONFIG_UNSET_RE = re.compile(r'^#\s+(CONFIG_[A-Za-z0-9_]+)\s+is\s+not\s+set\s*$')
    _SDKCONFIG_BARE_RE = re.compile(r'^(CONFIG_[A-Za-z0-9_]+)\s*$')
    _BMGR_BOARD_NAME_RE = re.compile(r'CONFIG_ESP_BOARD_NAME\s*=\s*(.*)')
    _BMGR_FLAG_RE = re.compile(r'ESP_BOARD_[A-Z0-9_]+')
    _BMGR_CAPABILITY_RE = re.compile(r'ESP_BOARD_(PERIPH|DEV)_([A-Z0-9_]+)_SUPPORT')
    _BMGR_SUBTYPE_RE = re.compile(r'([A-Z0-9_]+)_SUB_([A-Z0-9_]+)')

    def __init__(self, root_dir: Path, project_dir: Optional[str] = None):
        super().__init__()
        self.root_dir = root_dir
        self.project_path = normalize_project_dir(project_dir)

        # All paths are now relative to root_dir
        self.gen_codes_dir = self.root_dir / 'gen_codes'
        self.devices_dir = self.root_dir / 'devices'
        self.peripherals_dir = self.root_dir / 'peripherals'

    def set_project_path(self, project_dir: Optional[str]) -> None:
        """Update cached project path explicitly."""
        self.project_path = normalize_project_dir(project_dir)

    def update_sdkconfig_from_board_types(self, device_types: Set[str], peripheral_types: Set[str],
                                         sdkconfig_path: Optional[str] = None,
                                         enable: bool = True) -> Dict[str, List[str]]:
        """
        Update sdkconfig file based on board device and peripheral types.

        This function only manages device/peripheral support configurations.
        Board selection (CONFIG_ESP_BOARD_XXX) and chip target (CONFIG_IDF_TARGET)
        are managed by generate_board_manager_defaults() in board_manager.defaults file.

        Args:
            device_types: Set of device types from board YAML
            peripheral_types: Set of peripheral types from board YAML
            sdkconfig_path: Path to sdkconfig file (auto-detect if None)
            enable: Whether to enable features (True) or just check (False)

        Returns:
            Dict with 'enabled' and 'checked' lists of config items
        """
        result = {'enabled': [], 'checked': []}

        # Auto-detect sdkconfig path if not provided
        if sdkconfig_path is None:
            sdkconfig_path = self._find_sdkconfig_path()

        if not sdkconfig_path:
            self.logger.warning(f'    sdkconfig path not found')
            return result

        # Check if sdkconfig file exists, create if not
        if not os.path.exists(sdkconfig_path):
            self.logger.info(f'   sdkconfig file is not exists at {sdkconfig_path}, creating new one')
            # Create directory if it doesn't exist
            os.makedirs(os.path.dirname(sdkconfig_path), exist_ok=True)
            # Create empty sdkconfig file
            sdkconfig_content = ''
        else:
            self.logger.debug(f'   Updating existing sdkconfig: {sdkconfig_path}')
            # Read current sdkconfig
            try:
                with open(sdkconfig_path, 'r', encoding='utf-8') as f:
                    sdkconfig_content = f.read()
            except Exception as e:
                self.logger.error(f'Error reading sdkconfig: {e}')
                return result

        self.logger.debug(f'   Device types: {device_types}')
        self.logger.debug(f'   Peripheral types: {peripheral_types}')

        # Build mapping from YAML types to sdkconfig options, separately for devices and peripherals
        device_mapping, peripheral_mapping = self._build_type_to_config_mappings()
        self.logger.debug(f'Device mapping: {device_mapping}')
        self.logger.debug(f'Peripheral mapping: {peripheral_mapping}')

        # Filter types by validity rule
        valid_device_types = {t for t in device_types if self._is_valid_type(t)}
        invalid_device_types = set(device_types) - valid_device_types
        if invalid_device_types:
            self.logger.warning(f'⚠️  Ignored invalid device types: {sorted(invalid_device_types)}')

        valid_peripheral_types = {t for t in peripheral_types if self._is_valid_type(t)}
        invalid_periph_types = set(peripheral_types) - valid_peripheral_types
        if invalid_periph_types:
            self.logger.warning(f'⚠️  Ignored invalid peripheral types: {sorted(invalid_periph_types)}')

        # Update Peripheral Support section
        if enable:
            sdkconfig_content, periph_changes = self._apply_section_updates(
                sdkconfig_content,
                section_header='Peripheral Support',
                section_end='end of Peripheral Support',
                selected_types=valid_peripheral_types,
                type_to_config_mapping=peripheral_mapping,
            )
            result['enabled'].extend(periph_changes)
        else:
            # Check only
            _, periph_changes = self._apply_section_updates(
                sdkconfig_content,
                section_header='Peripheral Support',
                section_end='end of Peripheral Support',
                selected_types=valid_peripheral_types,
                type_to_config_mapping=peripheral_mapping,
                apply_changes=False,
            )
            result['checked'].extend(periph_changes)

        # Update Device Support section
        if enable:
            sdkconfig_content, dev_changes = self._apply_section_updates(
                sdkconfig_content,
                section_header='Device Support',
                section_end='end of Device Support',
                selected_types=valid_device_types,
                type_to_config_mapping=device_mapping,
            )
            result['enabled'].extend(dev_changes)
        else:
            # Check only
            _, dev_changes = self._apply_section_updates(
                sdkconfig_content,
                section_header='Device Support',
                section_end='end of Device Support',
                selected_types=valid_device_types,
                type_to_config_mapping=device_mapping,
                apply_changes=False,
            )
            result['checked'].extend(dev_changes)

        # Write updated content back to file if changes were made
        if enable and result['enabled']:
            try:
                with open(sdkconfig_path, 'w', encoding='utf-8') as f:
                    f.write(sdkconfig_content)
                self.logger.info(f"   Successfully updated sdkconfig with {len(result['enabled'])} changes")

                # Delete build/config/sdkconfig.json after updating sdkconfig
                self._delete_sdkconfig_json(sdkconfig_path)
            except Exception as e:
                self.logger.error(f'Error writing sdkconfig: {e}')
                return result

        return result

    def _find_sdkconfig_path(self) -> Optional[str]:
        """Find sdkconfig file path"""
        if self.project_path:
            return str(Path(self.project_path) / 'sdkconfig')

        # Prefer current working directory as the project directory
        current_dir = Path.cwd()
        cwd_sdkconfig = current_dir / 'sdkconfig'
        if cwd_sdkconfig.exists():
            return str(cwd_sdkconfig)

        project_root = resolve_project_root_dir(start_dir=current_dir)
        if project_root:
            return os.path.join(project_root, 'sdkconfig')

        # Fallback: try parent directories of CWD
        for parent in [current_dir] + list(current_dir.parents):
            potential_sdkconfig = parent / 'sdkconfig'
            if potential_sdkconfig.exists():
                return str(potential_sdkconfig)

        return None

    def is_auto_config_disabled_in_sdkconfig(self, sdkconfig_path: Optional[str] = None) -> bool:
        """
        Check if auto-config is disabled via sdkconfig CONFIG_ESP_BOARD_MANAGER_AUTO_CONFIG_DEVICE_AND_PERIPHERAL

        Args:
            sdkconfig_path: Path to sdkconfig file (auto-detect if None)

        Returns:
            True if auto-config is disabled, False otherwise
        """
        # Auto-detect sdkconfig path if not provided
        if sdkconfig_path is None:
            sdkconfig_path = self._find_sdkconfig_path()

        if not sdkconfig_path or not os.path.exists(sdkconfig_path):
            self.logger.warning(f'   sdkconfig file not found at {sdkconfig_path}')
            return False

        try:
            with open(sdkconfig_path, 'r', encoding='utf-8') as f:
                sdkconfig_content = f.read()
            # Check if CONFIG_ESP_BOARD_MANAGER_AUTO_CONFIG_DEVICE_AND_PERIPHERAL is disabled
            if 'CONFIG_ESP_BOARD_MANAGER_AUTO_CONFIG_DEVICE_AND_PERIPHERAL=n' in sdkconfig_content:
                self.logger.info('Auto-config disabled via sdkconfig: CONFIG_ESP_BOARD_MANAGER_AUTO_CONFIG_DEVICE_AND_PERIPHERAL=n')
                return True
            else:
                self.logger.info('   Auto-config enabled via sdkconfig (or not set)')
                return False
        except Exception as e:
            self.logger.warning(f'⚠️  Could not read sdkconfig to check auto-config setting: {e}')
            return False

    def _build_type_to_config_mappings(self) -> Tuple[Dict[str, List[str]], Dict[str, List[str]]]:
        """Build mappings from YAML types to sdkconfig options.

        Priority:
        1) Parse gen_codes/Kconfig.in (authoritative)
        2) Fallback to devices/peripherals CMakeLists.txt (legacy)

        Returns:
            (device_mapping, peripheral_mapping)
        """
        device_mapping: Dict[str, List[str]] = {}
        peripheral_mapping: Dict[str, List[str]] = {}

        # 1) Prefer parsing the generated Kconfig.in
        kconfig_in_path = self.gen_codes_dir / 'Kconfig.in'
        if kconfig_in_path.exists():
            try:
                with open(kconfig_in_path, 'r', encoding='utf-8') as f:
                    kconfig_text = f.read()
                # Device entries: config ESP_BOARD_DEV_<TYPE>_SUPPORT
                for m in re.findall(r'^config\s+(ESP_BOARD_DEV_([A-Z0-9_]+)_SUPPORT)\b', kconfig_text, flags=re.M):
                    full, type_upper = m
                    type_lower = type_upper.lower()
                    device_mapping[type_lower] = [f'CONFIG_{full}']
                # Peripheral entries: config ESP_BOARD_PERIPH_<TYPE>_SUPPORT
                for m in re.findall(r'^config\s+(ESP_BOARD_PERIPH_([A-Z0-9_]+)_SUPPORT)\b', kconfig_text, flags=re.M):
                    full, type_upper = m
                    type_lower = type_upper.lower()
                    peripheral_mapping[type_lower] = [f'CONFIG_{full}']
                # If we found any via Kconfig.in, return early
                if device_mapping or peripheral_mapping:
                    return device_mapping, peripheral_mapping
            except Exception as e:
                self.logger.warning(f'⚠️  Failed parsing Kconfig.in: {e}')

        # 2) Fallback: parse devices/peripherals CMakeLists.txt (legacy names without DEV_/PERIPH_ prefix)
        # Parse devices CMakeLists.txt
        devices_cmake_path = self.devices_dir / 'CMakeLists.txt'

        if devices_cmake_path.exists():
            with open(devices_cmake_path, 'r', encoding='utf-8') as f:
                cmake_content = f.read()

            # Find all CONFIG_ESP_BOARD_*_SUPPORT patterns
            for match in re.findall(r'CONFIG_ESP_BOARD_([A-Z][A-Z0-9_]*)_SUPPORT', cmake_content):
                # Legacy: derive type name directly
                type_name = match.lower()
                config_option = f'CONFIG_ESP_BOARD_{match}_SUPPORT'
                device_mapping[type_name] = [config_option]

        # Parse peripherals CMakeLists.txt
        peripherals_cmake_path = self.peripherals_dir / 'CMakeLists.txt'

        if peripherals_cmake_path.exists():
            with open(peripherals_cmake_path, 'r', encoding='utf-8') as f:
                cmake_content = f.read()

            # Find all CONFIG_ESP_BOARD_*_SUPPORT patterns
            for match in re.findall(r'CONFIG_ESP_BOARD_([A-Z][A-Z0-9_]*)_SUPPORT', cmake_content):
                # Legacy: derive type name directly
                type_name = match.lower()
                config_option = f'CONFIG_ESP_BOARD_{match}_SUPPORT'
                peripheral_mapping[type_name] = [config_option]

        return device_mapping, peripheral_mapping

    def _is_valid_type(self, type_name: str) -> bool:
        """Validate type naming: lowercase letters, digits, underscores; cannot be only digits."""
        if not isinstance(type_name, str):
            return False
        if not re.fullmatch(r'[a-z0-9_]+', type_name):
            return False
        if re.fullmatch(r'[0-9]+', type_name):
            return False
        return True

    def _apply_section_updates(
        self,
        sdkconfig_content: str,
        *,
        section_header: str,
        section_end: str,
        selected_types: Set[str],
        type_to_config_mapping: Dict[str, List[str]],
        apply_changes: bool = True,
    ) -> Tuple[str, List[str]]:
        """Update a section in sdkconfig based on selected types and mapping.

        Args:
            sdkconfig_content: Full sdkconfig text
            section_header: The text inside the header line, e.g. 'Peripheral Support'
            section_end: The text inside the end line, e.g. 'end of Peripheral Support'
            selected_types: Set of types from YAML
            type_to_config_mapping: Mapping from type to list of CONFIG_ options
            apply_changes: If False, only compute what would change

        Returns:
            A tuple of (possibly updated content, list of change descriptions)
        """
        # Find section start and end line indices
        lines = sdkconfig_content.splitlines()
        header_regex = re.compile(rf'^#\s*{re.escape(section_header)}\s*$', re.M)
        end_regex = re.compile(rf'^#\s*{re.escape(section_end)}\s*$', re.M)

        start_idx = None
        end_idx = None
        for idx, line in enumerate(lines):
            if start_idx is None and header_regex.match(line):
                start_idx = idx
            if start_idx is not None and end_regex.match(line):
                end_idx = idx
                break

        if start_idx is None or end_idx is None or end_idx <= start_idx:
            self.logger.info(f"   Section '{section_header}' not found in sdkconfig; skipping")
            return sdkconfig_content, []

        # The actual configurable lines are between (start_idx+2) and (end_idx-1) typically,
        # but we will operate on the full exclusive range (start_idx+1, end_idx)
        content_start = start_idx + 1
        content_end = end_idx  # exclusive

        # Build desired config map
        all_configs: List[str] = []
        for cfg_list in type_to_config_mapping.values():
            all_configs.extend(cfg_list)
        all_configs = sorted(set(all_configs))

        selected_configs: Set[str] = set()
        for t in selected_types:
            for cfg in type_to_config_mapping.get(t, []):
                selected_configs.add(cfg)

        # Scan existing lines in section and compute replacements
        changes: List[str] = []
        present_configs: Set[str] = set()
        config_line_regex = re.compile(r'^(#\s+)?(CONFIG_ESP_BOARD_[A-Z0-9_]+_SUPPORT)\s*(=\s*[yn])?(\s+is not set)?\s*$')

        idx = content_start
        while idx < content_end:
            line = lines[idx]
            m = config_line_regex.match(line)
            if not m:
                idx += 1
                continue
            config_name = m.group(2)
            if config_name not in all_configs:
                # Not managed by current mapping (legacy symbol) -> remove it
                if apply_changes:
                    del lines[idx]
                    content_end -= 1
                    changes.append(f'{config_name} (legacy) -> removed')
                    continue  # do not advance idx
                else:
                    changes.append(f'{config_name} (legacy) present')
                    idx += 1
                    continue
            present_configs.add(config_name)
            should_enable = config_name in selected_configs
            desired_line = f'{config_name}=y' if should_enable else f'# {config_name} is not set'
            if line.strip() != desired_line:
                if apply_changes:
                    lines[idx] = desired_line
                changes.append(f"{config_name} -> {'y' if should_enable else 'not set'}")
            idx += 1

        # Insert missing configs before end marker
        missing_configs = [c for c in all_configs if c not in present_configs]
        if missing_configs:
            insert_pos = content_end  # before end line
            new_lines: List[str] = []
            for cfg in missing_configs:
                should_enable = cfg in selected_configs
                desired_line = f'{cfg}=y' if should_enable else f'# {cfg} is not set'
                new_lines.append(desired_line)
                changes.append(f"{cfg} -> {'y' if should_enable else 'not set'} (added)")
            if apply_changes and new_lines:
                # Insert with a preceding blank line if not already
                if insert_pos > 0 and lines[insert_pos - 1].strip() != '':
                    new_lines = [''] + new_lines
                lines[insert_pos:insert_pos] = new_lines

        updated_content = '\n'.join(lines) if apply_changes else sdkconfig_content
        return updated_content, changes

    def _delete_sdkconfig_json(self, sdkconfig_path: str) -> None:
        """
        Delete build/config/sdkconfig.json file after updating sdkconfig.

        Args:
            sdkconfig_path: Path to sdkconfig file
        """
        try:
            # Get project root directory from sdkconfig path
            sdkconfig_file = Path(sdkconfig_path)
            project_root = sdkconfig_file.parent
            # Build path to build/config/sdkconfig.json
            sdkconfig_json_path = project_root / 'build' / 'config' / 'sdkconfig.json'
            # Delete the file if it exists
            if sdkconfig_json_path.exists():
                sdkconfig_json_path.unlink()
                self.logger.debug(f'   Deleted {sdkconfig_json_path}')
            else:
                self.logger.debug(f'   {sdkconfig_json_path} does not exist, skipping deletion')
        except Exception as e:
            # Log warning but don't fail the operation
            self.logger.warning(f'⚠️  Failed to delete build/config/sdkconfig.json: {e}')

    @classmethod
    def _extract_sdkconfig_symbol(cls, line: str) -> Optional[str]:
        """Return CONFIG_* symbol for active sdkconfig set/unset lines."""
        stripped = line.strip()
        m = cls._SDKCONFIG_SET_RE.match(stripped)
        if m:
            return m.group(1)
        m = cls._SDKCONFIG_UNSET_RE.match(stripped)
        if m:
            return m.group(1)
        m = cls._SDKCONFIG_BARE_RE.match(stripped)
        if m:
            return m.group(1)
        return None

    @classmethod
    def _count_active_sdkconfig_lines(cls, content: str) -> int:
        return sum(1 for line in content.splitlines() if cls._extract_sdkconfig_symbol(line))

    @classmethod
    def _prepare_sdkconfig_defaults_content(
        cls,
        content: str,
        section_label: str,
    ) -> Tuple[str, Set[str], int]:
        """Mark duplicate symbols inside one appended defaults section.

        ESP-IDF applies later sdkconfig defaults last, so repeated symbols in one
        section should leave only the last active line while retaining the old
        value for traceability.
        """
        lines = content.strip().splitlines()
        latest_line_for_symbol: Dict[str, int] = {}
        overridden_count = 0

        for idx, line in enumerate(lines):
            symbol = cls._extract_sdkconfig_symbol(line)
            if not symbol:
                continue
            if cls._SDKCONFIG_BARE_RE.match(line.strip()):
                lines[idx] = f'{symbol}=y'

            previous_idx = latest_line_for_symbol.get(symbol)
            if previous_idx is not None:
                lines[previous_idx] = (
                    f'# BMGR_CONFIG_OVERRIDE by later entry in {section_label}: '
                    f'{lines[previous_idx]}'
                )
                overridden_count += 1
            latest_line_for_symbol[symbol] = idx

        return '\n'.join(lines), set(latest_line_for_symbol.keys()), overridden_count

    @classmethod
    def _mark_overridden_sdkconfig_lines(
        cls,
        existing_content: str,
        override_symbols: Set[str],
        section_label: str,
    ) -> Tuple[str, int]:
        """Comment active sdkconfig lines overridden by a later defaults section."""
        if not existing_content or not override_symbols:
            return existing_content, 0

        lines = existing_content.splitlines()
        overridden_count = 0
        for idx, line in enumerate(lines):
            symbol = cls._extract_sdkconfig_symbol(line)
            if symbol and symbol in override_symbols:
                lines[idx] = f'# BMGR_CONFIG_OVERRIDE by {section_label}: {line}'
                overridden_count += 1

        trailing_newline = '\n' if existing_content.endswith('\n') else ''
        return '\n'.join(lines) + trailing_newline, overridden_count

    def append_sdkconfig_defaults_section(
        self,
        output_file: str,
        section_title: str,
        source_path: str,
        content: str,
    ) -> Dict[str, List[str]]:
        """Append sdkconfig defaults and mark earlier same-symbol entries.

        Active lines are either ``CONFIG_FOO=...`` or
        ``# CONFIG_FOO is not set``. Other comments are kept as ordinary text
        and do not participate in override detection.
        """
        result = {'added': [], 'updated': []}
        stripped_content = content.strip()
        if not stripped_content:
            return result

        output_path = Path(output_file)
        section_label = f'{section_title} from {source_path}'
        prepared_content, active_symbols, internal_overrides = self._prepare_sdkconfig_defaults_content(
            stripped_content,
            section_label,
        )

        existing_content = ''
        if output_path.exists():
            try:
                with open(output_path, 'r', encoding='utf-8') as f:
                    existing_content = f.read()
            except Exception as e:
                self.logger.error(f'   Error reading {output_file}: {e}')
                return result

        updated_content, previous_overrides = self._mark_overridden_sdkconfig_lines(
            existing_content,
            active_symbols,
            section_label,
        )

        section_lines = [
            f'# --- {section_title} ---',
            f'# Source: {source_path}',
            prepared_content,
            f'# --- End of {section_title} ---',
        ]
        if updated_content and not updated_content.endswith('\n'):
            updated_content += '\n'
        if updated_content:
            updated_content += '\n'
        updated_content += '\n'.join(section_lines) + '\n'

        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(updated_content)
        except Exception as e:
            self.logger.error(f'   Error writing to output file {output_file}: {e}')
            return result

        config_count = self._count_active_sdkconfig_lines(prepared_content)
        result['config_count'] = config_count
        if config_count:
            result['added'].append(f'{config_count} sdkconfig defaults from {source_path}')
        override_count = previous_overrides + internal_overrides
        if override_count:
            result['updated'].append(f'{override_count} overridden sdkconfig default(s)')
        return result

    def append_sdkconfig_defaults_file(
        self,
        output_file: str,
        section_title: str,
        source_path: str,
        content_filter=None,
    ) -> Dict[str, List[str]]:
        """Read a defaults file, optionally filter its text, then append it."""
        source = Path(source_path)
        result = {'added': [], 'updated': []}
        if not source.exists():
            self.logger.debug(f'   No {source.name} found at {source}')
            return result

        try:
            with open(source, 'r', encoding='utf-8') as f:
                content = f.read()
        except Exception as e:
            self.logger.error(f'❌ Error reading {source}: {e}')
            return result

        if content_filter is not None:
            content = content_filter(content)
        if not content or not content.strip():
            return result

        return self.append_sdkconfig_defaults_section(
            output_file=output_file,
            section_title=section_title,
            source_path=str(source),
            content=content,
        )

    def generate_board_manager_defaults(self, board_path: str, project_path: Optional[str] = None,
                                        board_name: Optional[str] = None, chip_name: Optional[str] = None,
                                        output_file: Optional[str] = None,
                                        device_types: Optional[Set[str]] = None,
                                        peripheral_types: Optional[Set[str]] = None,
                                        device_subtypes: Optional[Dict[str, Set[str]]] = None) -> Dict[str, List[str]]:
        """
        Generate board_manager.defaults file with board-specific configurations.

        This file will be automatically applied via SDKCONFIG_DEFAULTS environment variable
        during build/menuconfig/reconfigure by the global callback in idf_ext.py.

        The generated file includes:
        - CONFIG_IDF_TARGET: chip name
        - CONFIG_ESP_BOARD_XXX: board selection macro
        - CONFIG_ESP_BOARD_NAME: board name string
        - CONFIG_ESP_BOARD_PERIPH_XXX_SUPPORT: enabled peripheral types from board config
        - CONFIG_ESP_BOARD_DEV_XXX_SUPPORT: enabled device types from board config
        - CONFIG_ESP_BOARD_DEV_<DEV>_SUB_<SUBTYPE>_SUPPORT: enabled device subtypes
        - Content from board's sdkconfig.defaults.board file (if exists)

        Args:
            board_path: Path to the board directory
            project_path: Path to the project directory (auto-detect if None)
            board_name: Board name for CONFIG_ESP_BOARD_XXX selection (optional)
            chip_name: Chip name for CONFIG_IDF_TARGET (optional)
            output_file: Path to output file (board_manager.defaults)
            device_types: Enabled device types from board parsing
            peripheral_types: Enabled peripheral types from board parsing
            device_subtypes: Enabled device subtypes from board parsing

        Returns:
            Dict with 'added' list of config items count
        """
        result = {'updated': [], 'added': []}

        # Extract board name from path if not provided
        if board_name is None:
            board_name = Path(board_path).name

        resolved_project_path = self._get_project_path(project_path)

        # Build board-specific section content
        marker_start = '# --- Board-specific configuration (managed by esp_board_manager) ---'
        marker_end = '# --- End of board-specific configuration ---'

        board_section_content = f'{marker_start}\n'
        board_section_content += f'# Board: {board_name}\n'

        # Add chip target config if provided
        config_count = 0
        if chip_name:
            board_section_content += f'CONFIG_IDF_TARGET="{chip_name}"\n'
            config_count += 1

        # Add board selection configs
        board_config_macro = f'CONFIG_ESP_BOARD_{board_name.upper().replace("-", "_")}'
        board_section_content += f'{board_config_macro}=y\n'
        board_section_content += f'CONFIG_ESP_BOARD_NAME="{board_name}"\n'
        config_count += 2  # Board selection + board name

        # Add device/peripheral board-manager config symbols.
        # These are generated from parsed board YAML and should be treated as
        # source-of-truth defaults for the selected board.
        enabled_bmgr_symbols: List[str] = []
        for periph_type in sorted(peripheral_types or set()):
            enabled_bmgr_symbols.append(f'CONFIG_ESP_BOARD_PERIPH_{periph_type.upper()}_SUPPORT=y')
        for dev_type in sorted(device_types or set()):
            enabled_bmgr_symbols.append(f'CONFIG_ESP_BOARD_DEV_{dev_type.upper()}_SUPPORT=y')
        for dev_type in sorted((device_subtypes or {}).keys()):
            for subtype in sorted(device_subtypes.get(dev_type, set())):
                enabled_bmgr_symbols.append(
                    f'CONFIG_ESP_BOARD_DEV_{dev_type.upper()}_SUB_{subtype.upper()}_SUPPORT=y'
                )

        if enabled_bmgr_symbols:
            board_section_content += '\n'
            board_section_content += '\n'.join(enabled_bmgr_symbols) + '\n'
            config_count += len(enabled_bmgr_symbols)

        board_section_content += f'{marker_end}\n'

        # Write board_manager.defaults file
        if output_file is None:
            self.logger.error('   output_file parameter is required')
            return result

        try:
            output_path = Path(output_file)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(board_section_content)
            board_defaults_path = Path(board_path) / SDKCONFIG_DEFAULTS_BOARD_FILE
            if board_defaults_path.exists():
                self.logger.info(f'   Found {SDKCONFIG_DEFAULTS_BOARD_FILE} at {board_defaults_path}')
                append_result = self.append_sdkconfig_defaults_file(
                    output_file=str(output_path),
                    section_title='Board sdkconfig defaults',
                    source_path=str(board_defaults_path),
                )
                config_count += append_result.get('config_count', 0)
                result['updated'].extend(append_result.get('updated', []))
            else:
                self.logger.debug(f'   No {SDKCONFIG_DEFAULTS_BOARD_FILE} found at {board_defaults_path}')
            result['added'] = [f'{config_count} board-specific defaults']
            self.logger.debug(f'   Generated {config_count} board defaults to {output_file}')

            # Delete build cache files to ensure fresh configuration
            self._delete_sdkconfig_json(Path(resolved_project_path) / 'sdkconfig')

            return result
        except Exception as e:
            self.logger.error(f'   Error writing to output file {output_file}: {e}')
            return result

    def clear_board_manager_defaults(self, project_path: Optional[str] = None) -> bool:
        """
        Delete board_manager.defaults file.

        Args:
            project_path: Path to the project directory (auto-detect if None)

        Returns:
            True if successful or file doesn't exist, False on error
        """
        project_path = self._get_project_path(project_path)
        board_manager_defaults_path = Path(project_path) / 'components/gen_bmgr_codes/board_manager.defaults'

        if not board_manager_defaults_path.exists():
            self.logger.debug('   board_manager.defaults not found')
            return True

        try:
            board_manager_defaults_path.unlink()
            self.logger.info('   Deleted board_manager.defaults')
            return True
        except Exception as e:
            self.logger.warning(f'   ⚠️  Failed to delete board_manager.defaults: {e}')
            return False

    def _get_project_path(self, project_path: Optional[str]) -> str:
        """Get project path, auto-detect if None."""
        if project_path is None:
            return self.project_path if self.project_path else os.getcwd()
        normalized = normalize_project_dir(project_path)
        return normalized if normalized else project_path

    @staticmethod
    def resolve_project_board_defaults_path(
        project_dir: Union[str, Path], board_name: Optional[str],
    ) -> Optional[Path]:
        """Find the optional defaults file for a board in the project root."""
        if not isinstance(board_name, str) or not board_name or '/' in board_name or '\\' in board_name:
            return None
        path = Path(project_dir) / f'board_manager.defaults.{board_name}'
        return path if path.is_file() else None

    @classmethod
    def _parse_sdkconfig_bool_line(cls, line: str) -> Optional[Tuple[str, bool]]:
        line = line.strip()
        match = cls._SDKCONFIG_BOOL_SET_RE.fullmatch(line)
        if match:
            return match[1].removeprefix('CONFIG_'), match[2] == 'y'
        match = cls._SDKCONFIG_UNSET_RE.fullmatch(line)
        if match:
            return match[1].removeprefix('CONFIG_'), False
        return None

    @classmethod
    def parse_bmgr_defaults_symbols(
        cls, defaults_paths: Union[str, Path, Sequence[Union[str, Path]]],
    ) -> Tuple[Optional[str], Set[str], Set[str], Dict[str, Set[str]]]:
        """Return the selected board and enabled capabilities from defaults.

        Skip missing files and apply later assignments last.
        """
        if isinstance(defaults_paths, (str, Path)):
            defaults_paths = (defaults_paths,)

        board_name_value = None
        states: Dict[str, bool] = {}
        for defaults_path in defaults_paths:
            try:
                with Path(defaults_path).open(encoding='utf-8') as defaults:
                    for raw in defaults:
                        line = raw.strip()
                        match = cls._BMGR_BOARD_NAME_RE.fullmatch(line)
                        if match:
                            board_name_value = match[1]
                            continue
                        state = cls._parse_sdkconfig_bool_line(line)
                        if state and cls._BMGR_FLAG_RE.fullmatch(state[0]):
                            symbol, enabled = state
                            # Preserve the order of the last assignment to each legacy board flag.
                            states.pop(symbol, None)
                            states[symbol] = enabled
            except FileNotFoundError:
                continue

        selected_board = None
        device_types: Set[str] = set()
        peripheral_types: Set[str] = set()
        device_subtypes: Dict[str, Set[str]] = {}
        for symbol, enabled in states.items():
            if not enabled:
                continue
            capability = cls._BMGR_CAPABILITY_RE.fullmatch(symbol)
            if not capability:
                if (board_name_value is None
                        and not symbol.endswith('_SUPPORT')
                        and not symbol.startswith('ESP_BOARD_MANAGER_')):
                    selected_board = symbol.removeprefix('ESP_BOARD_').lower()
                continue

            kind, type_name = capability.groups()
            if kind == 'PERIPH':
                peripheral_types.add(type_name.lower())
                continue

            subtype = cls._BMGR_SUBTYPE_RE.fullmatch(type_name)
            if not subtype:
                device_types.add(type_name.lower())
                continue

            parent, child = subtype.groups()
            if states.get(f'ESP_BOARD_DEV_{parent}_SUPPORT') is not False:
                device_type = parent.lower()
                device_types.add(device_type)
                device_subtypes.setdefault(device_type, set()).add(child.lower())

        if board_name_value is not None:
            match = re.fullmatch(r'''(["'])(.*?)\1''', board_name_value)
            selected_board = match[2] if match else None
        return selected_board, device_types, peripheral_types, device_subtypes

    def _parse_bmgr_symbols_from_kconfig(self) -> Set[str]:
        """Read the capability whitelist from gen_codes/Kconfig.in."""
        symbols: Set[str] = set()

        kconfig_in_path = self.gen_codes_dir / 'Kconfig.in'
        if kconfig_in_path.exists():
            try:
                with open(kconfig_in_path, 'r', encoding='utf-8') as f:
                    for line in f:
                        match = re.fullmatch(r'\s*config\s+(\S+)\s*', line)
                        if match and self._BMGR_CAPABILITY_RE.fullmatch(match[1]):
                            symbols.add(match[1])
            except Exception as e:
                self.logger.warning(f'⚠️  Failed to parse Kconfig.in for symbols: {e}')
        else:
            self.logger.warning(f'   Kconfig.in not found at {kconfig_in_path}, skip checking internal symbols')

        return symbols

    @staticmethod
    def build_bmgr_capability_symbols(
        *,
        device_types: Set[str],
        peripheral_types: Set[str],
        device_subtypes: Optional[Dict[str, Set[str]]] = None,
    ) -> Set[str]:
        """Build capability symbols without the CONFIG_ prefix."""
        expected: Set[str] = set()

        for periph_type in peripheral_types:
            expected.add(f'ESP_BOARD_PERIPH_{periph_type.upper()}_SUPPORT')

        for dev_type in device_types:
            expected.add(f'ESP_BOARD_DEV_{dev_type.upper()}_SUPPORT')

        for dev_type, subtypes in (device_subtypes or {}).items():
            dev_upper = dev_type.upper()
            for subtype in subtypes:
                expected.add(f'ESP_BOARD_DEV_{dev_upper}_SUB_{subtype.upper()}_SUPPORT')

        return expected

    def _detect_board_select_symbol(self, selected_board: str, project_path: Optional[str] = None) -> Optional[str]:
        """Detect board selection symbol from Kconfig.in or Kconfig.projbuild for current board name.

        Supports both historical naming styles:
        - BOARD_<BOARD_NAME>
        - ESP_BOARD_<BOARD_NAME>

        Args:
            selected_board: Currently selected board name
            project_path: Project directory for locating the selected-board Kconfig.projbuild.
                          Falls back to _get_project_path(None) if not provided.
        """
        board_upper = selected_board.upper().replace('-', '_')
        candidates = [f'BOARD_{board_upper}']
        esp_symbol = f'ESP_BOARD_{board_upper}'
        if (esp_symbol != 'ESP_BOARD_NAME'
                and not esp_symbol.startswith('ESP_BOARD_MANAGER_')
                and not self._BMGR_CAPABILITY_RE.fullmatch(esp_symbol)):
            candidates.append(esp_symbol)

        # Check internal board configs (Kconfig.in)
        kconfig_in_path = self.gen_codes_dir / 'Kconfig.in'
        if kconfig_in_path.exists():
            try:
                with open(kconfig_in_path, 'r', encoding='utf-8') as f:
                    text = f.read()
                for sym in candidates:
                    if re.search(rf'^\s*config\s+{re.escape(sym)}\s*$', text, flags=re.M):
                        return sym
            except Exception as e:
                self.logger.warning(f'⚠️  Failed to detect board selection symbol in Kconfig.in: {e}')

        # Check project-side selected-board configs (Kconfig.projbuild)
        resolved_project_path = project_path or self._get_project_path(None)
        projbuild_path = Path(resolved_project_path) / 'components' / 'gen_bmgr_codes' / 'Kconfig.projbuild'
        if projbuild_path.exists():
            try:
                with open(projbuild_path, 'r', encoding='utf-8') as f:
                    text = f.read()
                for sym in candidates:
                    if re.search(rf'^\s*config\s+{re.escape(sym)}\s*$', text, flags=re.M):
                        return sym
            except Exception as e:
                self.logger.warning(f'⚠️  Failed to detect board selection symbol in Kconfig.projbuild: {e}')

        return None

    def _parse_sdkconfig_bmgr_state(self, sdkconfig_content: str, managed_symbols: Set[str]) -> Dict[str, bool]:
        """Return the last boolean value for each managed symbol in sdkconfig."""
        states: Dict[str, bool] = {}
        for line in sdkconfig_content.splitlines():
            state = self._parse_sdkconfig_bool_line(line)
            if state and state[0] in managed_symbols:
                symbol, enabled = state
                states[symbol] = enabled
        return states

    @staticmethod
    def normalize_idf_target_string(value: Optional[str]) -> Optional[str]:
        """Normalize chip id for comparison (e.g. esp32-c5 / ESP32C5 -> esp32c5)."""
        if not value or not str(value).strip():
            return None
        s = str(value).strip().strip('"').strip("'").lower().replace('-', '')
        return s if s else None

    @staticmethod
    def parse_idf_target_from_text(content: str) -> Optional[str]:
        """Return CONFIG_IDF_TARGET value from sdkconfig/defaults text, or None if absent."""
        line_re_dq = re.compile(r'^CONFIG_IDF_TARGET="([^"]*)"\s*$')
        line_re_sq = re.compile(r"^CONFIG_IDF_TARGET='([^']*)'\s*$")
        line_re_bare = re.compile(r'^CONFIG_IDF_TARGET=([^#\s]+)\s*$')
        for line in content.splitlines():
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            m = line_re_dq.match(s) or line_re_sq.match(s)
            if m:
                return m.group(1)
            m = line_re_bare.match(s)
            if m:
                return m.group(1).strip('"').strip("'")
        return None

    @classmethod
    def parse_idf_target_from_sdkconfig_file(cls, sdkconfig_path: str) -> Optional[str]:
        if not sdkconfig_path or not os.path.isfile(sdkconfig_path):
            return None
        try:
            with open(sdkconfig_path, 'r', encoding='utf-8') as f:
                return cls.parse_idf_target_from_text(f.read())
        except OSError:
            return None

    @classmethod
    def parse_idf_target_from_defaults_file(cls, defaults_path: str) -> Optional[str]:
        return cls.parse_idf_target_from_sdkconfig_file(defaults_path)

    def idf_target_mismatch_defaults_vs_sdkconfig(
        self,
        *,
        defaults_path: str,
        sdkconfig_path: str,
    ) -> Optional[str]:
        """If board_manager.defaults and sdkconfig both set CONFIG_IDF_TARGET and they differ, return message."""
        exp_raw = self.parse_idf_target_from_defaults_file(defaults_path)
        act_raw = self.parse_idf_target_from_sdkconfig_file(sdkconfig_path)
        if exp_raw is None or act_raw is None:
            return None
        exp_n = self.normalize_idf_target_string(exp_raw)
        act_n = self.normalize_idf_target_string(act_raw)
        if not exp_n or not act_n:
            return None
        if exp_n == act_n:
            return None
        return (
            f'CONFIG_IDF_TARGET mismatch: sdkconfig has "{act_raw}" (normalized: {act_n}), '
            f'board_manager.defaults expects "{exp_raw}" ({exp_n}). '
            f'Run: idf.py set-target {exp_n} or regenerate with idf.py bmgr -b <board>.'
        )

    def check_idf_target_matches_sdkconfig(
        self,
        *,
        sdkconfig_path: str,
        expected_chip: str,
    ) -> Tuple[bool, Optional[str]]:
        """Return (True, None) if check passes or cannot run; (False, error) on mismatch.

        Skips when sdkconfig has no CONFIG_IDF_TARGET or expected_chip is empty.
        """
        exp = self.normalize_idf_target_string(expected_chip)
        if not exp:
            return True, None
        raw = self.parse_idf_target_from_sdkconfig_file(sdkconfig_path)
        if raw is None:
            return True, None
        act = self.normalize_idf_target_string(raw)
        if not act:
            return True, None
        if act != exp:
            return False, (
                f'CONFIG_IDF_TARGET mismatch: sdkconfig has "{raw}" ({act}), '
                f'board chip expects "{expected_chip}" ({exp}). '
                f'Run: idf.py set-target {exp} or choose a matching board with idf.py bmgr -b <board>.'
            )
        self.logger.info('   CONFIG_IDF_TARGET matches board chip')
        return True, None

    def ensure_sdkconfig_consistency(
        self,
        *,
        sdkconfig_path: str,
        selected_board: str,
        device_types: Set[str],
        peripheral_types: Set[str],
        device_subtypes: Optional[Dict[str, Set[str]]] = None,
        auto_fix: bool = True,
        project_path: Optional[str] = None,
    ) -> Dict[str, object]:
        """Ensure sdkconfig matches the selected board and its expected capabilities.

        Checks the board selection symbol and capability declarations from Kconfig.in.

        Args:
            project_path: Project directory for locating external board Kconfig.projbuild.
                          Falls back to os.getcwd() if not provided.
        """
        result: Dict[str, object] = {
            'ok': True,
            'fixed': False,
            'issues': [],
            'fixed_items': [],
        }

        if not os.path.exists(sdkconfig_path):
            self.logger.info(f'   sdkconfig not found at {sdkconfig_path}, skip consistency check')
            return result

        try:
            with open(sdkconfig_path, 'r', encoding='utf-8') as f:
                sdkconfig_content = f.read()
        except Exception as e:
            self.logger.error(f'❌ Failed to read sdkconfig for consistency check: {e}')
            result['ok'] = False
            return result

        managed_symbols = self._parse_bmgr_symbols_from_kconfig()
        # Board selection macro style differs between versions (BOARD_* / ESP_BOARD_*).
        board_select_symbol = self._detect_board_select_symbol(selected_board, project_path=project_path)
        if board_select_symbol:
            managed_symbols.add(board_select_symbol)
        if not managed_symbols:
            return result

        expected_enabled = self.build_bmgr_capability_symbols(
            device_types=device_types,
            peripheral_types=peripheral_types,
            device_subtypes=device_subtypes,
        )
        if board_select_symbol:
            expected_enabled.add(board_select_symbol)
        expected_states = {sym: (sym in expected_enabled) for sym in managed_symbols}
        actual_states = self._parse_sdkconfig_bmgr_state(sdkconfig_content, managed_symbols)

        issues: List[str] = []
        updates: Dict[str, bool] = {}

        for sym in sorted(managed_symbols):
            expected = expected_states[sym]
            actual = actual_states.get(sym, None)

            # Missing symbol in sdkconfig should be treated as "not set".
            # So only missing-but-expected-y is an inconsistency.
            if actual is None:
                if expected:
                    issues.append(f'CONFIG_{sym} missing, expected y')
                    updates[sym] = True
                continue

            if actual != expected:
                issues.append(f'CONFIG_{sym} is {"y" if actual else "not set"}, expected {"y" if expected else "not set"}')
                updates[sym] = expected

        result['issues'] = issues

        if not issues:
            self.logger.info('   sdkconfig board-manager symbols are consistent with current board generation')
            return result

        self.logger.warning(f'⚠️  Detected {len(issues)} board-manager sdkconfig inconsistency issue(s)')
        for issue in issues:
            self.logger.warning(f'   - {issue}')

        if not auto_fix:
            result['ok'] = False
            return result

        lines = sdkconfig_content.splitlines()
        fixed_items: List[str] = []
        touched: Set[str] = set()

        for i, line in enumerate(lines):
            state = self._parse_sdkconfig_bool_line(line)
            if not state or state[0] not in updates:
                continue
            sym, _ = state
            desired = updates[sym]
            lines[i] = f'CONFIG_{sym}=y' if desired else f'# CONFIG_{sym} is not set'
            fixed_items.append(f'CONFIG_{sym} -> {"y" if desired else "not set"}')
            touched.add(sym)

        missing = [sym for sym in sorted(updates.keys()) if sym not in touched]
        if missing:
            lines.append('')
            lines.append('# --- Board Manager sdkconfig consistency fix ---')
            for sym in missing:
                desired = updates[sym]
                lines.append(f'CONFIG_{sym}=y' if desired else f'# CONFIG_{sym} is not set')
                fixed_items.append(f'CONFIG_{sym} -> {"y" if desired else "not set"} (added)')

        try:
            with open(sdkconfig_path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')
            self._delete_sdkconfig_json(sdkconfig_path)
        except Exception as e:
            self.logger.error(f'❌ Failed to auto-fix sdkconfig consistency: {e}')
            result['ok'] = False
            return result

        result['fixed'] = True
        result['fixed_items'] = fixed_items
        self.logger.info(f'✅ Auto-fixed {len(fixed_items)} board-manager sdkconfig symbol(s)')
        return result
