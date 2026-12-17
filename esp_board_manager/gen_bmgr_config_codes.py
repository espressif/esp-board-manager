#!/usr/bin/env python3
"""
# SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.
"""

"""
Board Manager Configuration Generator

This script generates C configuration files for board peripherals and devices
based on YAML configuration files. This is the refactored version using the new
modular architecture.

Now also includes Kconfig generation functionality that can be optionally enabled.
"""

import os
import re
import shutil
import sys
import argparse
import logging
import yaml
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

# Add current directory to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from generators.utils.logger import setup_logger, get_logger, LoggerMixin
from generators.utils.file_utils import (
    ensure_existing_directory,
    normalize_project_dir,
    resolve_customer_path_arg,
    resolve_project_root_dir,
)
from generators import get_config_generator, get_sdkconfig_manager, get_dependency_manager, get_source_scanner
from generators.parser_loader import load_parsers
from generators.phy_parser_loader import phy_parser_context
from generators.config_generator import (
    AmbiguousBoardSelectorError,
    BoardDirectory,
    UnknownBoardListFilterError,
    build_list_board_output,
    indexed_board_infos,
    select_last_named_board,
    _read_board_chip,
    _resolved_log_path,
)
from generators.peripheral_parser import PeripheralParser
from generators.device_parser import DeviceParser
from generators.name_validator import parse_component_name
from generators.utils.main_idf_override import explicit_idf_target, registry_component_name
from generators.board_metadata_generator import BoardMetadataGenerator
from generators.device_defines_generator import DEVICE_DEFINES_FILENAME, write_device_defines
from generators.utils.board_schema_version import (
    warn_if_invalid_board_yaml_schema_version,
    resolved_board_info_version_string,
)
from generators.utils.yaml_utils import BoardConfigYamlError
from generators.utils.idf_version import get_idf_version
from generators.utils.soc_capability_query import (
    clear_soc_capabilities,
    configure_soc_capabilities,
    current_soc_catalog,
    current_soc_chip,
    current_soc_chip_name,
)
from generators.utils.soc_capability_validator import (
    build_soc_validation_instance,
    validate_i2s_port_direction_duplicates,
    validate_soc_capabilities,
)
from generators.sdkconfig_manager import (
    SDKCONFIG_DEFAULTS_BOARD_FILE,
    SDKConfigManager,
    build_target_mismatch_message,
    cached_idf_target,
    cached_sdkconfig_defaults,
    defaults_cache_state,
    expand_sdkconfig_defaults,
    resolve_sdkconfig_defaults,
)
from generators.amend import (
    AmendError,
    AmendPlan,
    MANIFEST_FILENAME as AMEND_MANIFEST_FILENAME,
    build_amend_plan,
    build_revision_overlay_plan,
    merge_amend_plans,
)


KCONFIG_PROJBUILD_FILE = 'Kconfig.projbuild'


def _env_flag_true(var_name: str) -> bool:
    """Return True when an environment variable is set to a truthy string."""
    value = os.environ.get(var_name, '')
    return value.strip().lower() in {'1', 'true', 'yes', 'on'}


def board_directory_path(board_info) -> Optional[str]:
    """Return a filesystem path from either legacy board path strings or BoardDirectory entries."""
    if board_info is None:
        return None
    return board_info.path if isinstance(board_info, BoardDirectory) else board_info


class BoardConfigGenerator(LoggerMixin):
    """Main board configuration generator class"""

    def get_license_header(self, file_description: str) -> str:
        """Generate license header for generated C files"""
        return f'''/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * {file_description}
 * DO NOT MODIFY THIS FILE MANUALLY
 *
 * See LICENSE file for details.
 */

'''

    def __init__(self, script_dir: Path, project_dir: Optional[str] = None, amend_dir: Optional[str] = None):
        super().__init__()
        self.script_dir = script_dir
        self.project_dir = normalize_project_dir(project_dir)
        self.amend_dir_raw = amend_dir          # Original CLI string (may be relative)
        self.amend_dir: Optional[Path] = None   # Absolute, normalized after resolve_amend_plan()
        self.amend_plan: Optional[AmendPlan] = None
        self.board_amend_plan: Optional[AmendPlan] = None
        self.active_revision: Optional[str] = None
        self.writable_tables_enabled = False
        self.descriptor_device_table_max_num = 0
        self.descriptor_periph_table_max_num = 0
        # Customer (-c) path(s); may be a ';'-separated list. Stored so auto-amend
        # scanning (resolve_amend_plan) can reuse the same customer roots.
        self.board_customer_path: Optional[str] = None
        self.skip_soc_capability_check = False
        self._device_runtime_sources = set()
        self._device_runtime_source_groups = {}

        # Initialize all sub-components (version display, root_dir, parsers, etc.)
        self._init_components()

    def _resolve_explicit_amend_dir(self, board_path: Optional[str] = None) -> Optional[Path]:
        """Resolve the explicit ``-a/--amend`` directory.

        Resolution order for relative paths:

        1. Relative to ``cwd``
        2. ``<board_path>/<raw>`` (allows short names like ``-a my_amend``)

        The first candidate that points to a directory containing
        ``board_amend.yaml`` wins. Returns the resolved :class:`Path`, or
        ``None`` if no valid candidate was found (an error is logged in that
        case so the caller can abort).
        """
        raw = self.amend_dir_raw
        raw_path = Path(raw).expanduser()
        candidates: List[Path] = []
        if raw_path.is_absolute():
            candidates.append(raw_path)
        else:
            candidates.append(Path.cwd() / raw_path)
            if board_path:
                candidates.append(Path(board_path) / raw_path)

        seen: set = set()
        tried: List[Path] = []
        for candidate in candidates:
            resolved = candidate.resolve()
            key = str(resolved)
            if key in seen:
                continue
            seen.add(key)
            tried.append(candidate)
            if not resolved.exists():
                continue
            if not resolved.is_dir():
                self.logger.error(
                    f'❌ Amend path must be a directory, got file: {resolved}'
                )
                return None
            if not (resolved / AMEND_MANIFEST_FILENAME).is_file():
                continue
            return resolved

        self.logger.error(
            f'❌ Amend path not found or missing {AMEND_MANIFEST_FILENAME}: '
            f'{raw} (tried: {", ".join(str(c) for c in tried)})'
        )
        return None

    def resolve_amend_plan(
        self, board_name: str, board_path: Optional[str] = None, *, idf_target: Optional[str] = None,
    ) -> bool:
        """Resolve auto-amend + explicit ``-a`` overlays into ``self.amend_plan``.

        Steps:

        1. Auto-discover amend directories whose name matches ``board_name``
           (unless ``ESP_BOARD_MANAGER_DISABLE_AUTO_AMEND`` is truthy), build a
           plan for each, ordered low->high overlay priority.
        2. Resolve the explicit ``-a`` directory (if any) — highest priority.
        3. Merge every plan in order; explicit ``-a`` last so it overrides auto.

        Any manifest error aborts before the output directory is cleared.

        Returns ``True`` on success (including the no-amend case, where
        ``self.amend_plan`` stays ``None``); ``False`` on any amend error.
        """
        project_root = Path(self.project_dir) if self.project_dir else None

        self.board_amend_plan = None
        if board_path:
            board_manifest = Path(board_path) / AMEND_MANIFEST_FILENAME
            if board_manifest.is_file():
                try:
                    with board_manifest.open(encoding='utf-8') as manifest_file:
                        manifest_data = yaml.safe_load(manifest_file) or {}
                    if isinstance(manifest_data, dict) and 'board_revisions' in manifest_data:
                        self.board_amend_plan = build_amend_plan(
                            Path(board_path),
                            project_root=project_root,
                            allow_board_revisions=True,
                            board_manifest=True,
                        )
                except AmendError as exc:
                    self.logger.error(f'❌ Board revision manifest error in {board_path}: {exc}')
                    return False
                except (OSError, yaml.YAMLError) as exc:
                    self.logger.error(f'❌ Cannot read board revision manifest {board_manifest}: {exc}')
                    return False
                if self.board_amend_plan:
                    self.logger.info(
                        f'ℹ️  Board revisions: {", ".join(self.board_amend_plan.board_revisions)}'
                    )

        auto_plans: List[AmendPlan] = []
        if not _env_flag_true('ESP_BOARD_MANAGER_DISABLE_AUTO_AMEND'):
            try:
                auto_dirs = self.config_generator.scan_auto_amend_directories(
                    board_name, self.board_customer_path, idf_target=idf_target,
                )
            except Exception as exc:
                self.logger.debug(f'   auto-amend scan failed: {exc}')
                auto_dirs = []

            for entry in auto_dirs:
                try:
                    plan = build_amend_plan(Path(entry.path), project_root=project_root)
                except AmendError as exc:
                    self.logger.error(f'❌ Auto-amend error in {entry.path}: {exc}')
                    return False
                self.logger.debug(f'   auto-amend overlay: {entry.path}')
                auto_plans.append(plan)

        explicit_plan: Optional[AmendPlan] = None
        if self.amend_dir_raw:
            chosen = self._resolve_explicit_amend_dir(board_path)
            if chosen is None:
                return False
            try:
                explicit_plan = build_amend_plan(chosen, project_root=project_root)
            except AmendError as exc:
                self.logger.error(f'❌ {exc}')
                return False
            self.amend_dir = chosen
            self.logger.debug(f'   explicit amend overlay: {chosen}')
            if explicit_plan.description:
                self.logger.debug(f'   Amend description: {explicit_plan.description}')

        # Order low->high overlay priority: auto overlays first, explicit -a last.
        ordered_sources: List[Tuple[str, AmendPlan]] = [('auto', p) for p in auto_plans]
        if explicit_plan is not None:
            ordered_sources.append(('explicit', explicit_plan))

        self.amend_plan = merge_amend_plans([plan for _tag, plan in ordered_sources])

        # Single consolidated report of every amend source (board_amend.yaml level),
        # in application order. Per-fragment application details are logged at debug
        # level by the individual generation steps.
        self._log_amend_sources(board_name, ordered_sources, has_auto=bool(auto_plans))
        return True

    def _log_amend_sources(
        self,
        board_name: str,
        ordered_sources: List[Tuple[str, 'AmendPlan']],
        *,
        has_auto: bool,
    ) -> None:
        """Print one consolidated summary of the amend sources for ``board_name``.

        Sources are listed at the ``board_amend.yaml`` level in application order
        (low -> high priority) and tagged ``[auto]`` or ``[explicit]``. When no
        amend source is active nothing is printed.
        """
        if not ordered_sources:
            return

        self.logger.info(
            f"ℹ️  Amend sources for board '{board_name}' (low -> high priority):"
        )
        total = len(ordered_sources)
        for idx, (tag, plan) in enumerate(ordered_sources, start=1):
            tag_label = '[auto]    ' if tag == 'auto' else '[explicit]'
            count = len(plan.fragments)
            frag_word = 'fragment' if count == 1 else 'fragments'
            manifest = plan.manifest_path if plan.manifest_path else plan.amend_dir
            highest = '  <- highest' if idx == total else ''
            self.logger.info(
                f'   {idx}. {tag_label} {manifest} ({count} {frag_word}){highest}'
            )
        if has_auto:
            self.logger.info(
                '   (disable auto-amend with ESP_BOARD_MANAGER_DISABLE_AUTO_AMEND=1)'
            )

    def _init_components(self):
        """Initialize all sub-components. Called from __init__ after basic setup."""
        script_dir = self.script_dir

        # Display version information when creating the generator
        version_info = self.get_version_info()
        print('📋 Version Information:')
        print(f'   • Component Version: {version_info["component_version"]}')
        print(f'   • Git Commit: {version_info["git_commit_id"]} ({version_info["git_commit_date"]})')
        print(f'   • Generation Time: {version_info["generation_time"]}')
        print('')

        # Board Manager resources are relative to the component directory.
        self.root_dir = Path(script_dir).resolve()
        self.logger.info(f'ℹ️  Board Manager component directory: {self.root_dir}')
        if self.project_dir:
            self.logger.info(f'ℹ️  Using project directory: {Path(self.project_dir).resolve()}')

        # All paths are now relative to root_dir
        self.peripherals_dir = self.root_dir / 'peripherals'
        self.devices_dir = self.root_dir / 'devices'
        self.gen_codes_dir = self.root_dir / 'gen_codes'

        # Ensure gen_codes directory exists
        self.gen_codes_dir.mkdir(exist_ok=True)

        # Initialize components with root_dir
        self.config_generator = get_config_generator()(self.root_dir, project_dir=self.project_dir)
        self.sdkconfig_manager = get_sdkconfig_manager()(self.root_dir, project_dir=self.project_dir)
        self.dependency_manager = get_dependency_manager()(self.root_dir)
        self.source_scanner = get_source_scanner()(self.root_dir)

        # Initialize parsers with root_dir
        self.peripheral_parser = PeripheralParser(self.root_dir)
        self.device_parser = DeviceParser(self.root_dir)
        self.metadata_generator = BoardMetadataGenerator()
        self._last_peripheral_metadata_artifacts = []
        self._last_device_metadata_artifacts = []
        self._valid_periph_roles: Optional[Set[str]] = None

    def set_project_dir(self, project_dir: Optional[str]) -> None:
        """Update the effective project directory shared across helpers."""
        self.project_dir = normalize_project_dir(project_dir)
        self.config_generator.set_project_root(self.project_dir)
        self.sdkconfig_manager.set_project_path(self.project_dir)

    def resolve_project_dir(self) -> Optional[str]:
        """Resolve and cache the current effective project directory."""
        if self.project_dir is not None:
            self.set_project_dir(ensure_existing_directory(self.project_dir, 'Project directory'))
            return self.project_dir
        project_dir = resolve_project_root_dir(
            explicit_project_dir=self.project_dir,
            start_dir=Path(os.getcwd()),
        )
        self.set_project_dir(project_dir)
        return self.project_dir

    def get_effective_project_dir(self) -> str:
        """Return the best-known project directory, falling back to cwd if needed."""
        return getattr(self, 'project_root', None) or self.project_dir or os.getcwd()

    def get_component_name(self, file_path):
        """Extract component name from file path."""
        name = os.path.splitext(os.path.basename(file_path))[0]
        if name.startswith('dev_'):
            return name[4:]  # Remove 'dev_' prefix
        if name.startswith('periph_'):
            return name[7:]  # Remove 'periph_' prefix
        return name

    def _board_macro_name(self, board_name: str) -> str:
        """Convert a board name into the corresponding Kconfig symbol."""
        return 'ESP_BOARD_' + board_name.upper().replace('-', '_')

    def generate_kconfig_entry(self, name, path, is_device, default_value='n'):
        """Generate a Kconfig entry for a component."""
        component_type = 'Device' if is_device else 'Peripheral'
        prefix = 'DEV' if is_device else 'PERIPH'
        macro_name = f'ESP_BOARD_{prefix}_{name.upper()}_SUPPORT'

        entry = f"""config {macro_name}
    bool "{component_type} '{name}' support"
    help
        Enable {name} {component_type.lower()} support.
        This option enables the {name} {component_type.lower()} driver.
        The driver is located at: {path}

"""
        return entry

    @staticmethod
    def _subtype_omits_parent_depends(is_device, name, sub_type):
        """Return true for sub-type symbols that must stay selectable without the parent symbol."""
        return is_device and (name, sub_type) in {
            ('display_lcd', 'rgb_3wire_spi'),
        }

    def generate_nested_kconfig_entry(self, name, path, is_device, default_value='n', sub_types=None, sub_type_separator='_SUB_'):
        """Generate a nested Kconfig entry for a component with sub_types.

        Args:
            name: Component name
            path: Component path
            is_device: Whether this is a device (True) or peripheral (False)
            default_value: Default value for the config
            sub_types: List of sub-types for this component
            sub_type_separator: Separator used in sub-type macro names (default: '_SUB_')
        """
        component_type = 'Device' if is_device else 'Peripheral'
        prefix = 'DEV' if is_device else 'PERIPH'
        macro_name = f'ESP_BOARD_{prefix}_{name.upper()}_SUPPORT'

        entry = f"""config {macro_name}
    bool "{component_type} '{name}' support"
    help
        Enable {name} {component_type.lower()} support.
        This option enables the {name} {component_type.lower()} driver.
        The driver is located at: {path}

"""

        # Keep sub-type symbols globally visible so component-manager `matches`
        # expressions can reference them even when the parent device stays `n`.
        if sub_types:
            for sub_type in sub_types:
                sub_macro_name = f'ESP_BOARD_{prefix}_{name.upper()}{sub_type_separator}{sub_type.upper()}_SUPPORT'
                depends_on_line = '' if self._subtype_omits_parent_depends(is_device, name, sub_type) else f'    depends on {macro_name}\n'
                entry += f"""config {sub_macro_name}
    bool "{component_type} '{name}' {sub_type} sub-type support"
{depends_on_line}    help
        Enable {name} {sub_type} sub-type support.
        This option enables the {name} {sub_type} sub-type driver.

"""

        return entry

    def _generate_device_kconfig_entry(self, name, path, default_value, sub_types, device_names):
        """Helper method to generate device Kconfig entry (reduces code duplication)."""
        if sub_types:
            # Generate nested Kconfig entry with sub_types
            kconfig_content = self.generate_nested_kconfig_entry(
                name,
                path,
                True,
                default_value,
                sub_types
            )
            device_names.append(name)
            # Add sub_type names to device_names for logging
            for sub_type in sub_types:
                device_names.append(f'{name}_{sub_type}')
        else:
            # Generate regular Kconfig entry without sub_types
            kconfig_content = self.generate_kconfig_entry(
                name,
                path,
                True,
                default_value
            )
            device_names.append(name)

        return kconfig_content

    def generate_components_kconfig(self):
        """Generate peripheral and device Kconfig content (fully static, all default n).

        The actual peripheral/device enablement is driven by board_manager.defaults,
        not by default values in Kconfig.in. This makes Kconfig.in completely static.
        """

        kconfig_content = "menu \"Peripheral Support\"\n\n"

        # Process peripherals using the root directory
        periph_dir = self.peripherals_dir
        periph_names = []

        for periph_folder in sorted(periph_dir.glob('periph_*')):
            if not periph_folder.is_dir():
                continue
            name = periph_folder.name[7:]  # Remove 'periph_' prefix
            # Always default n — board_manager.defaults handles enablement
            kconfig_content += self.generate_kconfig_entry(
                name,
                f'peripherals/periph_{name}',
                False,
                'n'
            )
            periph_names.append(name)

        kconfig_content += "endmenu\n\nmenu \"Device Support\"\n\n"

        # Process devices using the root directory
        device_dir = self.devices_dir
        device_names = []

        if device_dir.exists():
            # Look for device folders
            for device_folder in sorted(device_dir.iterdir()):
                if not device_folder.is_dir():
                    continue

                device_type = device_folder.name
                if not device_type.startswith('dev_'):
                    continue

                # Look for header file in the device folder
                header_file = device_folder / f'{device_type}.h'
                if header_file.exists():
                    name = device_type[4:]  # Remove 'dev_' prefix

                    # Scan all sub_types from source files (static scan, not from board YAML)
                    sub_types = self._scan_device_sub_types(device_folder, device_type)

                    # Generate Kconfig entry using helper method (always default n via omitted default)
                    kconfig_content += self._generate_device_kconfig_entry(
                        name,
                        f'devices/{device_type}',
                        'n',
                        sub_types,
                        device_names
                    )
        else:
            # Fallback to old structure for backward compatibility
            for file in sorted(device_dir.glob('dev_*.h')):
                name = self.get_component_name(file)

                # Generate Kconfig entry using helper method (always default n via omitted default)
                kconfig_content += self._generate_device_kconfig_entry(
                    name,
                    f'devices/dev_{name}',
                    'n',
                    None,
                    device_names
                )

        kconfig_content += 'endmenu\n'

        self.logger.debug(f'✅ Generated Kconfig for {len(periph_names)} peripherals: {periph_names}')
        self.logger.debug(f'✅ Generated Kconfig for {len(device_names)} devices: {device_names}')
        return kconfig_content

    def _scan_device_sub_types(self, device_folder, device_type):
        """Scan device sub_types from source files in a device folder.

        Looks for files matching pattern: {device_type}_sub_*.c or {device_type}_sub_*.h
        Returns a sorted list of sub_type names, or None if no sub_types found.
        """
        sub_types = set()
        # Look for sub_type source files: dev_xxx_sub_yyy.c
        for sub_file in device_folder.glob(f'{device_type}_sub_*.c'):
            # Extract sub_type name from filename: dev_camera_sub_csi.c -> csi
            stem = sub_file.stem  # e.g. dev_camera_sub_csi
            prefix = f'{device_type}_sub_'
            if stem.startswith(prefix):
                sub_type = stem[len(prefix):]
                if sub_type:
                    sub_types.add(sub_type)
        # Also check header files
        for sub_file in device_folder.glob(f'{device_type}_sub_*.h'):
            stem = sub_file.stem
            prefix = f'{device_type}_sub_'
            if stem.startswith(prefix):
                sub_type = stem[len(prefix):]
                if sub_type:
                    sub_types.add(sub_type)
        return sorted(sub_types) if sub_types else None


    def generate_kconfig(self, _all_boards):
        """Generate static Kconfig content for device/peripheral capability symbols only."""
        try:
            kconfig_content = self.generate_components_kconfig()

            # Write unified Kconfig file using the root directory
            kconfig_path = self.gen_codes_dir / 'Kconfig.in'
            self.logger.debug(f'✅ Writing Kconfig file to: {_resolved_log_path(kconfig_path)}')

            # Ensure gen_codes directory exists
            kconfig_path.parent.mkdir(parents=True, exist_ok=True)

            with open(kconfig_path, 'w') as f:
                f.write(kconfig_content)

            return True

        except Exception as e:
            self.logger.error(f'Unexpected error during Kconfig generation: {e}')
            import traceback
            traceback.print_exc()
            return False

    def _collect_extra_kconfig_projbuilds(self, board_path=None):
        """Collect extra ``Kconfig.projbuild`` files in append order.

        Order (each entry is ``(label, path)``):
            1. base board's ``Kconfig.projbuild`` (if present)
            2. every amend-plan dir-item's ``Kconfig.projbuild`` (manifest order)
            3. amend top-level ``Kconfig.projbuild`` (highest)
        """
        extra_kconfigs = []

        if board_path:
            board_kconfig = Path(board_path) / KCONFIG_PROJBUILD_FILE
            if board_kconfig.is_file():
                extra_kconfigs.append(('Board', board_kconfig))

        if self.amend_plan is not None:
            for label, path in self.amend_plan.kconfig_sources():
                extra_kconfigs.append((label, path))

        return extra_kconfigs

    def generate_selected_board_kconfig_projbuild(self, selected_board=None, project_root=None, board_path=None):
        """Generate project-side Kconfig symbols for the currently selected board."""
        if not project_root:
            self.logger.warning('⚠️  project_root not set, skipping selected-board Kconfig.projbuild generation')
            return True

        gen_bmgr_codes_dir = os.path.join(project_root, 'components', 'gen_bmgr_codes')
        kconfig_projbuild_path = os.path.join(gen_bmgr_codes_dir, 'Kconfig.projbuild')

        if not selected_board:
            if os.path.exists(kconfig_projbuild_path):
                os.remove(kconfig_projbuild_path)
                self.logger.debug('   Removed Kconfig.projbuild (no selected board)')
            return True

        board_macro = self._board_macro_name(selected_board)
        kconfig_content = '# Auto-generated by esp_board_manager\n'
        kconfig_content += '# DO NOT MODIFY THIS FILE MANUALLY\n\n'
        kconfig_content += f'config {board_macro}\n'
        kconfig_content += '    bool\n'
        kconfig_content += '    default y\n\n'
        kconfig_content += 'config ESP_BOARD_NAME\n'
        kconfig_content += '    string\n'
        kconfig_content += f'    default "{selected_board}"\n'

        for label, kconfig_path in self._collect_extra_kconfig_projbuilds(board_path):
            try:
                extra_content = kconfig_path.read_text(encoding='utf-8').strip()
            except Exception as e:
                self.logger.error(f'❌ Error reading {label} Kconfig.projbuild: {e}')
                return False
            if not extra_content:
                self.logger.debug(f'   Skipping empty {label} Kconfig.projbuild: {kconfig_path}')
                continue

            kconfig_content += f'\n\n# --- {label} Kconfig.projbuild: {kconfig_path} ---\n'
            kconfig_content += extra_content
            kconfig_content += '\n'
            self.logger.debug(f'   Appended {label} Kconfig.projbuild from {_resolved_log_path(kconfig_path)}')

        if getattr(self, 'writable_tables_enabled', False):
            kconfig_content += (
                '\n\nconfig ESP_BOARD_MANAGER_WRITABLE_TABLES\n'
                '    bool\n'
                '    default y\n'
            )
        device_limit = max(1, int(getattr(self, 'descriptor_device_table_max_num', 1)))
        periph_limit = max(1, int(getattr(self, 'descriptor_periph_table_max_num', 1)))
        device_prompt = ' "Maximum device table entries"' if self.writable_tables_enabled else ''
        periph_prompt = ' "Maximum peripheral table entries"' if self.writable_tables_enabled else ''
        device_range = f'    range {device_limit} {max(4096, device_limit)}\n' if self.writable_tables_enabled else ''
        periph_range = f'    range {periph_limit} {max(4096, periph_limit)}\n' if self.writable_tables_enabled else ''
        kconfig_content += (
            '\n\nconfig ESP_BOARD_MANAGER_DEVICE_TABLE_MAX_NUM\n'
            f'    int{device_prompt}\n'
            f'{device_range}'
            f'    default {device_limit}\n'
            '\nconfig ESP_BOARD_MANAGER_PERIPH_TABLE_MAX_NUM\n'
            f'    int{periph_prompt}\n'
            f'{periph_range}'
            f'    default {periph_limit}\n'
        )

        # Write the file
        os.makedirs(gen_bmgr_codes_dir, exist_ok=True)
        with open(kconfig_projbuild_path, 'w', encoding='utf-8') as f:
            f.write(kconfig_content)

        self.logger.debug(
            f'✅ Generated selected-board Kconfig.projbuild at: {_resolved_log_path(kconfig_projbuild_path)}'
        )
        return True

    def _role_to_enum(self, role_str: str) -> str:
        """Convert role string to enum value after validating it against the public enum list."""
        if not role_str:
            return 'ESP_BOARD_PERIPH_ROLE_NONE'

        normalized_role = role_str.strip().lower().replace('-', '_')
        valid_roles = self._load_valid_periph_roles()
        if normalized_role not in valid_roles:
            raise ValueError(
                f"Unsupported peripheral role '{role_str}'. "
                f"Allowed roles: {', '.join(sorted(valid_roles))}"
            )

        role_upper = normalized_role.upper()
        return f'ESP_BOARD_PERIPH_ROLE_{role_upper}'

    def _load_valid_periph_roles(self) -> Set[str]:
        """Load valid peripheral role names from the public board manager enum definition."""
        if self._valid_periph_roles is not None:
            return self._valid_periph_roles

        defs_path = self.root_dir / 'include' / 'esp_board_manager_defs.h'
        try:
            defs_text = defs_path.read_text(encoding='utf-8')
        except OSError as exc:
            raise RuntimeError(f'Failed to read peripheral role definitions from {defs_path}: {exc}') from exc

        roles = {
            match.group(1).lower()
            for match in re.finditer(r'ESP_BOARD_PERIPH_ROLE_([A-Z0-9_]+)\s*=', defs_text)
        }
        if not roles:
            raise RuntimeError(f'No peripheral roles found in {defs_path}')

        self._valid_periph_roles = roles
        return roles

    def write_periph_c(
        self,
        generated_peripherals,
        periph_parsers,
        out_path: str,
        *,
        table_name: str = 'g_esp_board_peripherals',
        writable_table: bool = False,
        isolated_entries: bool = False,
    ):
        """Write peripheral configuration C file"""
        # Ensure output directory exists
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        peripherals = [p for p, _ in generated_peripherals]

        with open(out_path, 'w') as f:
            f.write(self.get_license_header('Auto-generated peripheral configuration file'))
            f.write('#include <stdbool.h>\n')
            f.write('#include <stdlib.h>\n')
            f.write('#include "esp_board_periph.h"\n')

            # Collect and write all required headers from peripheral modules
            all_includes = set()
            for p in peripherals:
                parse_entry = periph_parsers.get(p.type)
                if not parse_entry:
                    continue
                version, parse_func, get_includes = parse_entry
                if get_includes:
                    all_includes.update(get_includes())

            # Write collected headers
            for include in sorted(all_includes):
                f.write(f'#include "{include}"\n')
            f.write('\n')

            # Check if peripherals list is empty
            if not generated_peripherals:
                # Write descriptor array with NULL sentinel when empty
                f.write('// Peripheral descriptor array (empty - no peripherals defined)\n')
                qualifier = (
                    'ESP_BOARD_TABLE_CONST '
                    if writable_table and table_name == 'g_esp_board_peripherals'
                    else ('' if writable_table else 'const ')
                )
                f.write(f'{qualifier}esp_board_periph_desc_t {table_name}[] = {{\n')
                f.write('    {\n')
                f.write('        .next = NULL,\n')
                f.write('        .name = NULL,\n')
                f.write('        .type = NULL,\n')
                f.write('        .format = NULL,\n')
                f.write('        .role = ESP_BOARD_PERIPH_ROLE_NONE,\n')
                f.write('        .cfg = NULL,\n')
                f.write('        .cfg_size = 0,\n')
                f.write('        .id = 0,\n')
                f.write('        .init_skip = false,\n')
                f.write('    },\n')
                f.write('};\n')
                return

            # Write config structures
            f.write('// Peripheral configuration structures\n')
            for p, s in generated_peripherals:
                struct_var = 'esp_bmgr_' + p.name.replace('-', '_') + '_cfg'
                # Make SPI configurations non-const to allow runtime modification
                if p.type == 'spi':
                    f.write(f"static {s['struct_type']} {struct_var} = {{\n")
                else:
                    f.write(f"const static {s['struct_type']} {struct_var} = {{\n")
                f.writelines('    ' + l + '\n' for l in self.config_generator.dict_to_c_initializer(s['struct_init'], 4))
                f.write('};\n\n')

            # Write descriptor array
            f.write('// Peripheral descriptor array\n')
            qualifier = (
                'ESP_BOARD_TABLE_CONST '
                if writable_table and table_name == 'g_esp_board_peripherals'
                else ('' if writable_table else 'const ')
            )
            f.write(f'{qualifier}esp_board_periph_desc_t {table_name}[] = {{\n')
            N = len(generated_peripherals)
            for i, (p, _) in enumerate(generated_peripherals):
                if isolated_entries:
                    annotation = getattr(self, '_revision_peripheral_annotations', {}).get(p.name)
                    if annotation:
                        f.write(f'    // {annotation}\n')
                if isolated_entries:
                    next_str = 'NULL'
                elif i < N - 1:
                    next_str = f'&{table_name}[{i+1}]'
                else:
                    next_str = 'NULL'
                struct_var = 'esp_bmgr_' + p.name.replace('-', '_') + '_cfg'
                role_enum = self._role_to_enum(p.role)
                f.write('    {\n')
                f.write(f'        .next = {next_str},\n')
                f.write(f'        .name = "{p.name}",\n')
                f.write(f'        .type = "{p.type}",\n')
                if p.format is None:
                    f.write(f'        .format = NULL,\n')
                else:
                    f.write(f'        .format = "{p.format}",\n')
                f.write(f'        .role = {role_enum},\n')
                f.write(f'        .cfg = &{struct_var},\n')
                f.write(f'        .cfg_size = sizeof({struct_var}),\n')
                f.write(f'        .id = 0,\n')
                f.write(f'        .init_skip = {str(getattr(p, "init_skip", False)).lower()},\n')
                f.write('    },\n')
            if isolated_entries and not generated_peripherals:
                f.write('    { .next = NULL, .name = NULL },\n')
            f.write('};\n')

    def write_device_custom_h(self, device_structs, devices, out_path: str):
        """Write custom device structure definitions to header file only if custom devices exist"""
        # Check if there are any custom devices with struct definitions
        custom_devices = []
        for s, d in zip(device_structs, devices):
            if 'struct_definition' in s:
                custom_devices.append((s, d))

        self.logger.debug(f'   Found {len(custom_devices)} custom devices with struct definitions')

        if not custom_devices:
            # No custom devices, skip file creation
            self.logger.debug(f'   No custom devices found, skipping custom header file creation')
            return

        # Ensure output directory exists
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)

        with open(out_path, 'w') as f:
            f.write(self.get_license_header('Auto-generated custom device structure definitions'))
            f.write('#pragma once\n\n')
            f.write('#include <stdint.h>\n')
            f.write('#include <stdbool.h>\n\n')

            f.write('// Custom device structure definitions\n')
            f.write('// These structures are dynamically generated based on YAML configuration\n\n')

            for s, d in custom_devices:
                f.write(f'// Structure definition for {d.name}\n')
                f.write(s['struct_definition'])
                f.write('\n\n')

    def write_device_c(
        self,
        device_structs,
        devices,
        device_parsers,
        extra_configs,
        extra_includes,
        out_path: str,
        *,
        table_name: str = 'g_esp_board_devices',
        writable_table: bool = False,
        isolated_entries: bool = False,
    ):
        """Write device configuration C file with custom structures and extra configurations"""
        # Ensure output directory exists
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)

        with open(out_path, 'w') as f:
            f.write(self.get_license_header('Auto-generated device configuration file'))
            f.write('#include <stdlib.h>\n')
            f.write('#include "esp_board_device.h"\n')

            # Collect and write all required headers from device modules
            all_includes = set()
            for d in devices:
                parse_entry = device_parsers.get(d.type)
                if not parse_entry:
                    continue
                version, parse_func, get_includes = parse_entry
                if get_includes:
                    all_includes.update(get_includes())

            for result in device_structs:
                all_includes.update(result.get('includes', ()))

            # Write collected headers
            for include in sorted(all_includes):
                f.write(f'#include "{include}"\n')

            # Add extra headers from extra_dev configurations
            for include in sorted(extra_includes):
                f.write(f'#include "{include}"\n')

            # Check if there are custom devices and include custom header
            has_custom_devices = any('struct_definition' in s for s in device_structs)
            if has_custom_devices:
                f.write('#include "gen_board_device_custom.h"\n')

            f.write('\n')

            # Write extra device configurations (read-only parameters)
            if extra_configs:
                f.write('// Extra device configurations (read-only parameters)\n')
                for config_name, config_data in extra_configs.items():
                    if isinstance(config_data, str):
                        # If config_data is already a C code string, write it directly
                        f.write(f'// Configuration for {config_name}\n')
                        f.write(config_data)
                        f.write('\n\n')
                    else:
                        # If config_data is a dictionary, convert to C
                        f.write(f'// Configuration for {config_name}\n')
                        f.write(f'const static {config_name}_config_t esp_bmgr_{config_name}_config = {{\n')
                        f.writelines('    ' + l + '\n' for l in self.config_generator.dict_to_c_initializer(config_data, 4))
                        f.write('};\n\n')
                f.write('\n')

            # Check if devices list is empty
            if not devices:
                # Write descriptor array with NULL sentinel when empty
                f.write('// Device descriptor array (empty - no devices defined)\n')
                qualifier = (
                    'ESP_BOARD_TABLE_CONST '
                    if writable_table and table_name == 'g_esp_board_devices'
                    else ('' if writable_table else 'const ')
                )
                f.write(f'{qualifier}esp_board_device_desc_t {table_name}[] = {{\n')
                f.write('    {\n')
                f.write('        .next = NULL,\n')
                f.write('        .name = NULL,\n')
                f.write('        .chip = NULL,\n')
                f.write('        .type = NULL,\n')
                f.write('        .sub_type = NULL,\n')
                f.write('        .cfg = NULL,\n')
                f.write('        .cfg_size = 0,\n')
                f.write('        .init_skip = false,\n')
                f.write('    },\n')
                f.write('};\n')
                return

            # Write config structures
            f.write('// Device configuration structures\n')
            for s, d in zip(device_structs, devices):
                if 'extra_configs' in s:
                    # Process extra configs first if presented
                    for e in s['extra_configs']:
                        e_struct_init = e['struct_init'].copy()
                        f.write(f"static {e['struct_type']} {e['struct_var']} = {{\n")
                        f.writelines('    ' + l + '\n' for l in self.config_generator.dict_to_c_initializer(e_struct_init, 4))
                        f.write('};\n\n')
                struct_var = 'esp_bmgr_' + d.name.replace('-', '_') + '_cfg'
                struct_init = s['struct_init'].copy()
                struct_init['name'] = d.name  # Force use YAML name
                f.write(f"const static {s['struct_type']} {struct_var} = {{\n")
                f.writelines('    ' + l + '\n' for l in self.config_generator.dict_to_c_initializer(struct_init, 4))
                f.write('};\n\n')

            # Write descriptor array
            f.write('// Device descriptor array\n')

            # First, write all the dependency string arrays if they exist
            for d in devices:
                if hasattr(d, 'depends_on') and d.depends_on:
                    dep_var = 'esp_bmgr_' + d.name.replace('-', '_') + '_deps'
                    f.write(f'static const char* {dep_var}[] = {{\n')
                    for dep in d.depends_on:
                        f.write(f'    "{dep}",\n')
                    f.write('};\n')
            f.write('\n')

            qualifier = (
                'ESP_BOARD_TABLE_CONST '
                if writable_table and table_name == 'g_esp_board_devices'
                else ('' if writable_table else 'const ')
            )
            f.write(f'{qualifier}esp_board_device_desc_t {table_name}[] = {{\n')
            N = len(devices)
            for i, d in enumerate(devices):
                if isolated_entries:
                    annotation = getattr(self, '_revision_device_annotations', {}).get(d.name)
                    if annotation:
                        f.write(f'    // {annotation}\n')
                if isolated_entries:
                    next_str = 'NULL'
                elif i < N - 1:
                    next_str = f'&{table_name}[{i+1}]'
                else:
                    next_str = 'NULL'
                struct_var = 'esp_bmgr_' + d.name.replace('-', '_') + '_cfg'
                # Get init_skip value, default to false (do not skip initialization)
                init_skip = getattr(d, 'init_skip', False)
                chip = getattr(d, 'chip', None)
                # Get power_ctrl_device value, default to None
                power_ctrl_device = getattr(d, 'power_ctrl_device', None)
                # Get sub_type value, default to None
                sub_type = getattr(d, 'sub_type', None)
                # Dependencies
                depends_on = getattr(d, 'depends_on', None)
                depends_on_num = len(depends_on) if depends_on else 0
                dep_var = 'esp_bmgr_' + d.name.replace('-', '_') + '_deps' if depends_on else 'NULL'

                f.write('    {\n')
                f.write(f'        .next = {next_str},\n')
                f.write(f'        .name = "{d.name}",\n')
                if chip is not None:
                    f.write(f'        .chip = "{chip}",\n')
                else:
                    f.write('        .chip = NULL,\n')
                f.write(f'        .type = "{d.type}",\n')
                if sub_type is not None:
                    f.write(f'        .sub_type = "{sub_type}",\n')
                else:
                    f.write('        .sub_type = NULL,\n')
                f.write(f'        .cfg = &{struct_var},\n')
                f.write(f'        .cfg_size = sizeof({struct_var}),\n')
                f.write(f'        .init_skip = {str(init_skip).lower()},\n')
                # Only write power_ctrl_device if it's configured
                if power_ctrl_device is not None:
                    f.write(f'        .power_ctrl_device = "{(d.power_ctrl_device)}",\n')
                f.write(f'        .depends_on = {dep_var},\n')
                f.write(f'        .depends_on_num = {depends_on_num},\n')
                f.write('    },\n')
            if isolated_entries and not devices:
                f.write('    { .next = NULL, .name = NULL },\n')
            f.write('};\n')

    def write_periph_handles(self, peripherals, periph_parsers, out_path: str):
        """Write peripheral handle array C file with init/deinit function pointers"""
        # Ensure output directory exists
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)

        # Collect unique (type, role) combinations
        periph_types = set((p.type, p.role) for p in peripherals)

        with open(out_path, 'w') as f:
            f.write(self.get_license_header('Auto-generated peripheral handle definition file'))
            f.write('#include <stddef.h>\n')
            f.write('#include "esp_board_periph.h"\n')

            # Include peripheral-specific header files
            for type_name, _ in sorted(periph_types):
                f.write(f'#include "periph_{type_name}.h"\n')
            f.write('\n')

            # Check if peripheral types list is empty
            if not periph_types:
                # Write handle array with NULL sentinel when empty
                f.write('// Peripheral handle array (empty - no peripherals defined)\n')
                f.write('esp_board_periph_entry_t g_esp_board_periph_handles[] = {\n')
                f.write('    {\n')
                f.write('        .next = NULL,\n')
                f.write('        .type = NULL,\n')
                f.write('        .role = ESP_BOARD_PERIPH_ROLE_NONE,\n')
                f.write('        .init = NULL,\n')
                f.write('        .deinit = NULL\n')
                f.write('    },\n')
                f.write('};\n')
                return

            # Write handle array
            f.write('// Peripheral handle array\n')
            f.write('esp_board_periph_entry_t g_esp_board_periph_handles[] = {\n')

            # Sort types for stable output
            sorted_types = sorted(periph_types)
            N = len(sorted_types)
            for i, (type_name, role_str) in enumerate(sorted_types):
                if i < N - 1:
                    next_str = f'&g_esp_board_periph_handles[{i+1}]'
                else:
                    next_str = 'NULL'
                f.write('    {\n')
                f.write(f'        .next = {next_str},\n')
                f.write(f'        .type = "{type_name}",\n')
                f.write(f'        .role = {self._role_to_enum(role_str)},\n')
                f.write(f'        .init = periph_{type_name}_init,\n')
                f.write(f'        .deinit = periph_{type_name}_deinit\n')
                f.write('    },\n')
            f.write('};\n')

    def write_device_handles(self, devices, device_parsers, out_path: str):
        """Write device handle array C file with init/deinit function pointers"""
        # Ensure output directory exists
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)

        with open(out_path, 'w') as f:
            f.write(self.get_license_header('Auto-generated device handle definition file'))
            f.write('#include <stddef.h>\n')
            f.write('#include "esp_board_device.h"\n')

            # Include device-specific header files
            device_types = set(d.type for d in devices)
            for dev_type in sorted(device_types):
                f.write(f'#include "dev_{dev_type}.h"\n')
            f.write('\n')

            # Check if devices list is empty
            if not devices:
                # Write handle array with NULL sentinel when empty
                f.write('// Device handle array (empty - no devices defined)\n')
                f.write('esp_board_device_handle_t g_esp_board_device_handles[] = {\n')
                f.write('    {\n')
                f.write('        .next = NULL,\n')
                f.write('        .name = NULL,\n')
                f.write('        .chip = NULL,\n')
                f.write('        .type = NULL,\n')
                f.write('        .device_handle = NULL,\n')
                f.write('        .init = NULL,\n')
                f.write('        .deinit = NULL\n')
                f.write('    },\n')
                f.write('};\n')
                return

            # Write handle array
            f.write('// Device handle array\n')
            f.write('esp_board_device_handle_t g_esp_board_device_handles[] = {\n')
            N = len(devices)
            for i, d in enumerate(devices):
                if i < N - 1:
                    next_str = f'&g_esp_board_device_handles[{i+1}]'
                else:
                    next_str = 'NULL'
                chip = getattr(d, 'chip', None)
                f.write('    {\n')
                f.write(f'        .next = {next_str},\n')
                f.write(f'        .name = "{d.name}",\n')
                if chip is not None:
                    f.write(f'        .chip = "{chip}",\n')
                else:
                    f.write('        .chip = NULL,\n')
                f.write(f'        .type = "{d.type}",\n')
                f.write('        .device_handle = NULL,\n')
                f.write(f'        .init = dev_{d.type}_init,\n')
                f.write(f'        .deinit = dev_{d.type}_deinit\n')
                f.write('    },\n')
            f.write('};\n')

    def write_board_info(self, board_path: str, out_path: str):
        """Write board information C file from board_info.yaml or use default values"""
        board_info_path = os.path.join(board_path, 'board_info.yaml')

        if not os.path.exists(board_info_path):
            self.logger.warning(f'⚠️  board_info.yaml not found at {board_info_path}')
            # Use default values
            board_name = 'unknown'
            chip = 'unknown'
            version = '1.0.0'
            description = 'Board configuration'
            manufacturer = 'ESPRESSIF'
        else:
            # Read board info from board_info.yaml (use load_board_yaml_file for unified error handling)
            from generators.utils.yaml_utils import load_board_yaml_file
            board_yml = load_board_yaml_file(board_info_path)

            if not isinstance(board_yml, dict):
                self.logger.warning(f'⚠️  board_info.yaml has unexpected structure at {board_info_path}, using defaults')
                board_yml = {}

            if board_yml.get('version') is not None:
                warn_if_invalid_board_yaml_schema_version(
                    self.logger, board_yml.get('version'), board_info_path
                )

            # Extract board information
            board_name = board_yml.get('board', 'unknown')
            chip = board_yml.get('chip', 'unknown')
            version = resolved_board_info_version_string(board_yml.get('version'))
            description = board_yml.get('description', 'Board configuration')
            manufacturer = board_yml.get('manufacturer', 'ESPRESSIF')

        # Ensure output directory exists
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)

        with open(out_path, 'w') as f:
            f.write(self.get_license_header('Auto-generated board information file'))
            f.write('#include "esp_board_manager.h"\n\n')
            f.write('// Board information\n')
            f.write('const esp_board_info_t g_esp_board_info = {\n')
            f.write(f'    .name = "{board_name}",\n')
            f.write(f'    .chip = "{chip}",\n')
            f.write(f'    .version = "{version}",\n')
            f.write(f'    .description = "{description}",\n')
            f.write(f'    .manufacturer = "{manufacturer}",\n')
            f.write('};\n')

    def _peripheral_revision_entries(self, generated_peripherals):
        if self.active_revision is None:
            self._base_generated_peripherals = generated_peripherals
            self._revision_peripheral_annotations = {}
            return generated_peripherals

        base_by_name = {p.name: (p, result) for p, result in self._base_generated_peripherals}
        changed = []
        annotations = {}
        for peripheral, result in generated_peripherals:
            base = base_by_name.get(peripheral.name)
            if base is None:
                changed.append((peripheral, result))
                annotations[peripheral.name] = 'append'
                continue
            base_peripheral, base_result = base
            different_fields = []
            for field_name, base_value, revision_value in (
                ('type', base_peripheral.type, peripheral.type),
                ('role', base_peripheral.role, peripheral.role),
                ('format', base_peripheral.format, peripheral.format),
                ('init_skip', getattr(base_peripheral, 'init_skip', False),
                 getattr(peripheral, 'init_skip', False)),
                ('cfg', base_result, result),
            ):
                if base_value != revision_value:
                    different_fields.append(field_name)
            if different_fields:
                changed.append((peripheral, result))
                annotations[peripheral.name] = 'replace, differs: ' + ', '.join(different_fields)
        self._revision_peripheral_annotations = annotations
        return changed

    def _device_revision_entries(self, device_structs, devices):
        if self.active_revision is None:
            self._base_device_entries = list(zip(devices, device_structs))
            self._revision_device_annotations = {}
            self._base_custom_structs = {
                device.name: result.get('struct_definition')
                for device, result in self._base_device_entries
                if result.get('struct_definition')
            }
            return devices, device_structs

        base_by_name = {device.name: (device, result) for device, result in self._base_device_entries}
        changed_devices = []
        changed_structs = []
        annotations = {}
        for device, result in zip(devices, device_structs):
            custom_definition = result.get('struct_definition')
            if custom_definition and self._base_custom_structs.get(device.name) != custom_definition:
                raise ValueError(
                    f"Custom device '{device.name}' changes its generated structure in revision "
                    f"'{self.active_revision}'"
                )
            base = base_by_name.get(device.name)
            if base is None:
                changed_devices.append(device)
                changed_structs.append(result)
                annotations[device.name] = 'append'
                continue
            base_device, base_result = base
            different_fields = []
            for field_name, base_value, revision_value in (
                ('type', base_device.type, device.type),
                ('sub_type', getattr(base_device, 'sub_type', None), getattr(device, 'sub_type', None)),
                ('chip', getattr(base_device, 'chip', None), getattr(device, 'chip', None)),
                ('init_skip', getattr(base_device, 'init_skip', False), getattr(device, 'init_skip', False)),
                ('power_ctrl_device', getattr(base_device, 'power_ctrl_device', None),
                 getattr(device, 'power_ctrl_device', None)),
                ('depends_on', getattr(base_device, 'depends_on', None), getattr(device, 'depends_on', None)),
                ('cfg', base_result, result),
            ):
                if base_value != revision_value:
                    different_fields.append(field_name)
            if different_fields:
                if device.type != base_device.type:
                    raise ValueError(
                        f"Device '{device.name}' changes type from '{base_device.type}' to "
                        f"'{device.type}' in revision '{self.active_revision}'; use a different name"
                    )
                changed_devices.append(device)
                changed_structs.append(result)
                annotations[device.name] = 'replace, differs: ' + ', '.join(different_fields)
        self._revision_device_annotations = annotations
        return changed_devices, changed_structs

    def process_peripherals(self, periph_yaml_path: str) -> tuple:
        """Process peripherals from YAML and generate C configuration files, returns peripherals dict, name map, and types"""
        self.logger.debug('   Parsing peripheral YAML file...')
        self._last_peripheral_metadata_artifacts = []
        peripherals = self.peripheral_parser.parse_peripherals_yaml_legacy(periph_yaml_path, amend_plan=self.amend_plan)

        # Flatten the list of peripherals to handle nested lists
        self.logger.debug('   📋 Flattening peripheral configurations...')
        flattened_peripherals = self.peripheral_parser.flatten_peripherals(peripherals)
        self._last_peripherals = flattened_peripherals

        # Create a mapping from original names to parsed names
        periph_name_map = {}
        for p in flattened_peripherals:
            try:
                name_parser = parse_component_name(p.name)
                periph_name_map[p.name] = name_parser.name
            except ValueError as e:
                self.logger.warning(f'⚠️  WARNING: {e}')
                periph_name_map[p.name] = p.name

        peripherals_dict = {p.name: p for p in flattened_peripherals}
        self.logger.debug(f'   Loaded {len(flattened_peripherals)} peripheral configurations')
        self._validate_soc_yaml_instances('peripheral', flattened_peripherals)

        # Extract peripheral types for Kconfig update
        peripheral_types = set()
        for p in flattened_peripherals:
            if hasattr(p, 'type') and p.type:
                peripheral_types.add(p.type)

        self.logger.debug('   Loading peripheral parsers...')
        try:
            periph_parsers = load_parsers([], prefix='periph_', base_dir=str(self.peripherals_dir))
        except Exception as e:
            raise RuntimeError(f'Failed to load peripheral parsers: {e}') from e

        generated_peripherals = []

        self.logger.debug('   ⚙️  Generating peripheral structures...')
        for p in flattened_peripherals:
            parse_entry = periph_parsers.get(p.type)
            if not parse_entry:
                msg = f"No parser found for peripheral '{p.name}' (type: {p.type})"
                self.logger.error(f'❌ {msg}')
                raise RuntimeError(msg)
            version, parse_func, _ = parse_entry  # Unpack only what we need here
            # Pass complete peripheral information
            periph_version = getattr(p, 'version', None)
            try:
                result = parse_func(p.name, {
                    'format': p.format,
                    'role': p.role,
                    'config': p.config,
                    'version': str(periph_version) if periph_version is not None else None,
                })
            except ValueError as e:
                raise ValueError(
                    f"Failed to generate configuration for peripheral '{p.name}' (type: {p.type}): {e}"
                ) from e
            except Exception as e:
                raise RuntimeError(
                    f"Failed to generate configuration for peripheral '{p.name}' (type: {p.type}): {e}"
                ) from e
            generated_peripherals.append((p, result))
            self._last_peripheral_metadata_artifacts.append({
                'name': p.name,
                'type': p.type,
                'role': p.role,
                'format': p.format,
                'init_skip': p.init_skip,
                'raw': {
                    'name': p.name,
                    'type': p.type,
                    'role': p.role,
                    'format': p.format,
                    'config': p.config,
                    'version': str(periph_version) if periph_version is not None else None,
                },
                'result': result,
                'parse_func': parse_func,
            })

        if len(generated_peripherals) != len(flattened_peripherals):
            raise RuntimeError(
                f'Peripheral generation count mismatch: generated {len(generated_peripherals)} '
                f'for {len(flattened_peripherals)} peripherals'
            )

        self.logger.debug('   Writing peripheral configuration files...')
        # Generate files directly to components/gen_bmgr_codes
        project_root = self.get_effective_project_dir()
        gen_bmgr_codes_dir = self._get_gen_bmgr_codes_dir(project_root)
        os.makedirs(gen_bmgr_codes_dir, exist_ok=True)
        self._last_generated_peripherals = generated_peripherals
        self._last_peripheral_parsers = periph_parsers
        generated_output = self._peripheral_revision_entries(generated_peripherals)
        self._last_revision_peripheral_names = {item.name for item, _ in generated_output}
        self._last_peripheral_delta_num = len(generated_output)
        revision_suffix = f'_{self.active_revision}' if self.active_revision else ''
        table_name = (
            f'g_esp_board_revision_{self.active_revision}_peripherals'
            if self.active_revision else 'g_esp_board_peripherals'
        )
        self.write_periph_c(
            generated_output,
            periph_parsers,
            out_path=os.path.join(gen_bmgr_codes_dir, f'gen_board_periph_config{revision_suffix}.c'),
            table_name=table_name,
            writable_table=bool(self.active_revision) or self.writable_tables_enabled,
            isolated_entries=bool(self.active_revision),
        )
        if self.active_revision is None:
            self.write_periph_handles(
                flattened_peripherals,
                periph_parsers,
                out_path=os.path.join(gen_bmgr_codes_dir, 'gen_board_periph_handles.c'),
            )

        return peripherals_dict, periph_name_map, peripheral_types

    def process_devices(self, dev_yaml_path: str, peripherals_dict, periph_name_map,
                       board_path: Optional[str] = None, extra_configs: Dict = {}, extra_includes: set = set()):
        """Discover PHY extensions consistently for validation and generation."""
        if self.active_revision is None:
            self._device_runtime_sources = set()
            self._device_runtime_source_groups = {}
        with phy_parser_context(
            board_dir=board_path or Path(dev_yaml_path).parent,
            python_files=self.amend_plan.python_files() if self.amend_plan else (),
        ):
            return self._process_devices(dev_yaml_path, peripherals_dict, periph_name_map,
                                         board_path, extra_configs, extra_includes)

    def _process_devices(self, dev_yaml_path: str, peripherals_dict, periph_name_map,
                         board_path: Optional[str], extra_configs: Dict, extra_includes: set):
        """Process devices from YAML and generate C configuration files, returns device types set"""
        self.logger.debug('   Parsing device YAML file...')
        device_parsers = load_parsers([], prefix='dev_', base_dir=str(self.devices_dir))
        self._last_device_metadata_artifacts = []

        self.logger.debug(f"   Debug: peripherals_dict keys: {list(peripherals_dict.keys()) if peripherals_dict else 'None'}")

        try:
            devices = self.device_parser.parse_devices_yaml_legacy(
                dev_yaml_path, peripherals_dict, amend_plan=self.amend_plan
            )
        except ValueError as e:
            # The error message is already logged by device_parser, just re-raise to stop
            raise  # Re-raise the exception to stop the generation process

        # Parse device names
        self._last_devices = devices
        self.logger.debug('   Processing device names...')
        for d in devices:
            try:
                name_parser = parse_component_name(d.name)
                d.name = name_parser.name
            except ValueError as e:
                self.logger.warning(f'⚠️  WARNING: {e}')

        self.logger.debug(f'   Loaded {len(devices)} device configurations')
        self.logger.debug('   Loading device parsers...')
        device_structs = []

        # Extract device types and sub_types for Kconfig update
        device_types = set()
        device_subtypes = {}  # {device_type: set of sub_types}
        for d in devices:
            if hasattr(d, 'type') and d.type:
                device_types.add(d.type)
                # Check if device has sub_type information
                if hasattr(d, 'sub_type') and d.sub_type:
                    if d.type not in device_subtypes:
                        device_subtypes[d.type] = set()
                    device_subtypes[d.type].add(d.sub_type)

        from generators.utils.config_utils import load_yaml_with_includes
        dev_yml = load_yaml_with_includes(dev_yaml_path, amend_plan=self.amend_plan) or {}
        raw_devices_by_name = {}
        raw_devices = dev_yml.get('devices') or []
        for dev in raw_devices:
            raw_name = dev.get('name')
            if not raw_name:
                continue
            normalized_name = raw_name
            try:
                normalized_name = parse_component_name(raw_name).name
            except ValueError:
                pass
            raw_devices_by_name[normalized_name] = dev

        device_validation_items = []
        for d in devices:
            raw_dev = raw_devices_by_name.get(d.name, {})
            item = {
                'name': d.name,
                'type': d.type,
                'config': d.config,
            }
            if 'sub_type' in raw_dev:
                item['sub_type'] = raw_dev['sub_type']
            elif getattr(d, 'sub_type', None):
                item['sub_type'] = d.sub_type
            device_validation_items.append(item)
        self._validate_soc_yaml_instances('device', device_validation_items)

        self.logger.debug('   ⚙️  Generating device structures...')
        for d in devices:
            raw_dev = raw_devices_by_name.get(d.name, {})

            # Create full config with peripherals
            full_config = {
                'name': d.name,
                'type': d.type,
                'config': d.config,
                'peripherals': [],  # Convert peripheral references to list
                'version': str(getattr(d, 'version', None)) if getattr(d, 'version', None) is not None else None,
            }

            # Add device-level fields like chip and sub_type
            if 'chip' in raw_dev:
                full_config['chip'] = raw_dev['chip']
            if 'sub_type' in raw_dev:
                full_config['sub_type'] = raw_dev['sub_type']
            elif getattr(d, 'sub_type', None):
                full_config['sub_type'] = d.sub_type
            if 'version' in raw_dev:
                full_config['version'] = str(raw_dev['version']) if raw_dev['version'] is not None else None

            parse_entry = device_parsers.get(d.type)
            if not parse_entry:
                self.logger.warning(f'⚠️  WARNING: No parser for device type {d.type}')
                continue
            version, parse_func, _ = parse_entry  # Unpack only what we need here

            peripherals = []
            raw_peripherals = raw_dev.get('peripherals', [])
            flattened_peripherals = self.peripheral_parser.flatten_peripherals(raw_peripherals)
            for periph in flattened_peripherals:
                if isinstance(periph, dict):
                    periph_copy = self.device_parser.normalize_peripheral_reference(
                        periph, d.type, full_config.get('sub_type')
                    )
                    periph_name = periph_copy.get('name')
                    if periph_name:
                        mapped_name = periph_name_map.get(periph_name, periph_name)
                        periph_copy['name'] = mapped_name
                        peripherals.append(periph_copy)
                else:
                    mapped_name = periph_name_map.get(periph, periph)
                    peripherals.append({'name': mapped_name})
            full_config['peripherals'] = peripherals

            try:
                result = parse_func(d.name, full_config, peripherals_dict)
                device_structs.append(result)
                for group, sources in result.get('runtime_source_groups', {}).items():
                    source_set = frozenset(sources)
                    previous = self._device_runtime_source_groups.get(group)
                    if previous is not None and previous != source_set:
                        raise ValueError(
                            f"Conflicting runtime sources for '{group}' across board revisions: "
                            f'{sorted(previous)} vs {sorted(source_set)}'
                        )
                    self._device_runtime_source_groups[group] = source_set
                self._device_runtime_sources.update(result.get('runtime_sources', ()))
                self._last_device_metadata_artifacts.append({
                    'name': d.name,
                    'type': d.type,
                    'sub_type': full_config.get('sub_type'),
                    'init_skip': d.init_skip,
                    'peripherals': [
                        periph.get('name')
                        for periph in peripherals
                        if isinstance(periph, dict) and periph.get('name')
                    ],
                    'dependencies': raw_dev.get('dependencies', {}) if isinstance(raw_dev, dict) else {},
                    'raw': raw_dev,
                    'result': result,
                    'parse_func': parse_func,
                })
            except ValueError as e:
                raise
            except Exception as e:
                self.logger.error(f"❌ Device parser error for '{d.name}': {e}")
                raise

        self.logger.info(f'✅ Successfully validated {len(device_structs)} devices')
        self.logger.debug('   Writing device configuration files...')
        # Generate files directly to components/gen_bmgr_codes
        project_root = self.get_effective_project_dir()
        gen_bmgr_codes_dir = self._get_gen_bmgr_codes_dir(project_root)
        os.makedirs(gen_bmgr_codes_dir, exist_ok=True)
        self._last_device_structs = device_structs
        self._last_device_parsers = device_parsers
        devices_output, device_structs_output = self._device_revision_entries(device_structs, devices)
        self._last_revision_device_names = {item.name for item in devices_output}
        self._last_device_delta_num = len(devices_output)
        revision_suffix = f'_{self.active_revision}' if self.active_revision else ''
        table_name = (
            f'g_esp_board_revision_{self.active_revision}_devices'
            if self.active_revision else 'g_esp_board_devices'
        )
        if self.active_revision is None:
            self.write_device_custom_h(
                device_structs,
                devices,
                out_path=os.path.join(gen_bmgr_codes_dir, 'gen_board_device_custom.h'),
            )
        self.write_device_c(
            device_structs_output,
            devices_output,
            device_parsers,
            extra_configs,
            extra_includes,
            out_path=os.path.join(gen_bmgr_codes_dir, f'gen_board_device_config{revision_suffix}.c'),
            table_name=table_name,
            writable_table=bool(self.active_revision) or self.writable_tables_enabled,
            isolated_entries=bool(self.active_revision),
        )
        if self.active_revision is None:
            self.write_device_handles(
                devices,
                device_parsers,
                out_path=os.path.join(gen_bmgr_codes_dir, 'gen_board_device_handles.c'),
            )

        # Validate that extra_dev configurations are used in device configs
        self.logger.debug('   ✅ Validating extra device configurations...')
        self.dependency_manager.validate_extra_dev_usage(extra_configs, devices)

        return device_types, device_subtypes

    def _generate_board_revisions(self, periph_yaml_path, dev_yaml_path, board_path,
                                 base_peripherals, base_devices, extra_configs, extra_includes,
                                 device_types, device_subtypes, peripheral_types,
                                 device_artifact_variants=None):
        board_plan = self.board_amend_plan
        if board_plan is None or not board_plan.board_revisions:
            return device_types, device_subtypes, peripheral_types

        if getattr(self, 'generation_mode', None) in ('devices_only', 'peripherals_only'):
            raise ValueError('Board revisions require full device and peripheral generation')

        application_plan = self.amend_plan
        revision_states = []
        revision_dependencies = {}
        all_peripherals = {peripheral.name: peripheral for peripheral in base_peripherals}
        all_peripheral_variants = list(base_peripherals)
        all_devices = {device.name: device for device in base_devices}
        base_peripheral_names = set(all_peripherals)
        base_device_names = set(all_devices)

        self._reject_application_amend_revision_only_names(
            periph_yaml_path, dev_yaml_path, board_plan, application_plan
        )

        try:
            for revision_name in board_plan.board_revisions:
                self.active_revision = revision_name
                self.amend_plan = build_revision_overlay_plan(
                    revision_name, board_plan, application_plan
                )
                revision_peripherals, revision_name_map, revision_peripheral_types = self.process_peripherals(
                    periph_yaml_path
                )
                revision_device_types, revision_subtypes = self.process_devices(
                    dev_yaml_path,
                    revision_peripherals,
                    revision_name_map,
                    board_path,
                    extra_configs,
                    extra_includes,
                )
                if device_artifact_variants is not None:
                    device_artifact_variants.append((revision_name, self._last_device_metadata_artifacts))
                if dev_yaml_path:
                    for component, version in self.dependency_manager.extract_device_dependencies(
                            dev_yaml_path, amend_plan=self.amend_plan).items():
                        if component in revision_dependencies and revision_dependencies[component] != version:
                            raise ValueError(
                                f"Conflicting dependency '{component}' in board revisions: "
                                f"'{revision_dependencies[component]}' vs '{version}'"
                            )
                        revision_dependencies[component] = version
                full_revision_peripherals = list(self._last_peripherals)
                full_revision_devices = list(self._last_devices)
                all_peripheral_variants.extend(full_revision_peripherals)
                full_periph_names = {peripheral.name for peripheral in full_revision_peripherals}
                full_device_names = {device.name for device in full_revision_devices}
                duplicate_names = full_periph_names & full_device_names
                if duplicate_names:
                    raise ValueError(
                        f"Device and peripheral names must be distinct in revision '{revision_name}': "
                        + ', '.join(sorted(duplicate_names))
                    )

                for device in full_revision_devices:
                    existing = all_devices.get(device.name)
                    if existing is not None and existing.type != device.type:
                        raise ValueError(
                            f"Device '{device.name}' changes type from '{existing.type}' to "
                            f"'{device.type}' in revision '{revision_name}'; use a different name"
                        )
                    all_devices[device.name] = device
                for peripheral in full_revision_peripherals:
                    all_peripherals[peripheral.name] = peripheral

                device_types.update(revision_device_types)
                peripheral_types.update(revision_peripheral_types)
                for device_type, subtypes in revision_subtypes.items():
                    device_subtypes.setdefault(device_type, set()).update(subtypes)

                revision_states.append({
                    'name': revision_name,
                    'device_names': full_device_names,
                    'peripheral_names': full_periph_names,
                    'changed_device_names': set(getattr(self, '_last_revision_device_names', set())),
                    'changed_peripheral_names': set(getattr(self, '_last_revision_peripheral_names', set())),
                    'device_delta_num': getattr(self, '_last_device_delta_num', 0),
                    'peripheral_delta_num': getattr(self, '_last_peripheral_delta_num', 0),
                })
        finally:
            self.active_revision = None
            self.amend_plan = application_plan

        gen_dir = self._get_gen_bmgr_codes_dir(self.get_effective_project_dir())
        periph_parsers = self._last_peripheral_parsers
        device_parsers = self._last_device_parsers
        self.write_periph_handles(
            all_peripheral_variants,
            periph_parsers,
            os.path.join(gen_dir, 'gen_board_periph_handles.c'),
        )
        self.write_device_handles(
            list(all_devices.values()),
            device_parsers,
            os.path.join(gen_dir, 'gen_board_device_handles.c'),
        )
        self.descriptor_device_table_max_num = len(all_devices)
        self.descriptor_periph_table_max_num = len(all_peripherals)
        self._write_revision_apply_files(
            gen_dir,
            revision_states,
            base_device_names,
            base_peripheral_names,
            set(all_devices),
            set(all_peripherals),
        )
        universe_device_names = base_device_names | set(all_devices)
        universe_peripheral_names = base_peripheral_names | set(all_peripherals)
        for index, revision in enumerate(revision_states):
            removed_devices = universe_device_names - revision['device_names']
            removed_peripherals = universe_peripheral_names - revision['peripheral_names']
            if not (revision['changed_device_names'] or revision['changed_peripheral_names']
                    or removed_devices or removed_peripherals):
                self.logger.warning(
                    f"⚠️  Board revision '{revision['name']}' produces no generated differences"
                )
            for other in revision_states[index + 1:]:
                overlaps = sorted(
                    (revision['changed_device_names'] & other['changed_device_names'])
                    | (revision['changed_peripheral_names'] & other['changed_peripheral_names'])
                )
                if overlaps:
                    self.logger.warning(
                        f"⚠️  Board revisions '{revision['name']}' and '{other['name']}' both replace "
                        f"{', '.join(overlaps)}; applying both may overwrite earlier changes"
                    )
        self._last_revision_dependencies = revision_dependencies
        return device_types, device_subtypes, peripheral_types

    @staticmethod
    def _reject_application_amend_revision_only_names(
        periph_yaml_path, dev_yaml_path, board_plan, application_plan
    ):
        if application_plan is None:
            return

        def names_in_yaml(path):
            try:
                with open(path, encoding='utf-8') as source:
                    data = yaml.safe_load(source) or {}
            except (OSError, yaml.YAMLError):
                return {'devices': set(), 'peripherals': set()}
            return {
                kind: {
                    item.get('name') for item in data.get(kind, []) or []
                    if isinstance(item, dict) and isinstance(item.get('name'), str)
                }
                for kind in ('devices', 'peripherals')
            }

        base_names = {
            'devices': set(),
            'peripherals': set(),
        }
        for path in (dev_yaml_path, periph_yaml_path):
            for kind, names in names_in_yaml(path).items():
                base_names[kind].update(names)

        revision_only = {'devices': set(), 'peripherals': set()}
        for fragments in board_plan.board_revisions.values():
            for fragment in fragments:
                data = fragment.yaml_data or {}
                for kind in revision_only:
                    for item in data.get(kind, []) or []:
                        if isinstance(item, dict) and isinstance(item.get('name'), str):
                            if item['name'] not in base_names[kind] and item.get('unused') is not True:
                                revision_only[kind].add(item['name'])

        conflicts = []
        for fragment in application_plan.yaml_fragments():
            data = fragment.yaml_data or {}
            for kind in revision_only:
                conflicts.extend(
                    f"{kind[:-1]} '{item['name']}'"
                    for item in data.get(kind, []) or []
                    if isinstance(item, dict)
                    and item.get('name') in revision_only[kind]
                )
        if conflicts:
            raise ValueError(
                'Application apply: cannot modify revision-only names: '
                + ', '.join(sorted(set(conflicts)))
                + '; put those changes in the board revision fragment'
            )

    def _write_revision_apply_files(self, gen_dir, board_revisions, base_device_names,
                                   base_peripheral_names, all_device_names,
                                   all_peripheral_names):
        header_path = Path(gen_dir) / 'gen_board_revisions.h'
        header_lines = [
            self.get_license_header('Auto-generated board revision declarations'),
            '#pragma once\n',
            '#include "esp_err.h"\n',
            '#include "esp_board_device.h"\n',
            '#include "esp_board_periph.h"\n\n',
        ]
        for revision in board_revisions:
            name = revision['name']
            upper_name = name.upper()
            header_lines.extend([
                f'#define ESP_BOARD_VARIANT_{upper_name}_DEVICE_NUM {revision["device_delta_num"]}\n',
                f'#define ESP_BOARD_VARIANT_{upper_name}_PERIPH_NUM {revision["peripheral_delta_num"]}\n',
                f'extern esp_board_device_desc_t g_esp_board_revision_{name}_devices[];\n',
                f'extern esp_board_periph_desc_t g_esp_board_revision_{name}_peripherals[];\n',
                f'esp_err_t gen_board_revision_apply_{name}(void);\n\n',
            ])
        header_lines.extend([
            f'#define ESP_BOARD_DEVICE_TABLE_MAX_NUM {len(all_device_names)}\n',
            f'#define ESP_BOARD_PERIPH_TABLE_MAX_NUM {len(all_peripheral_names)}\n',
        ])
        header_path.write_text(''.join(header_lines), encoding='utf-8')

        universe_device_names = base_device_names | all_device_names
        universe_peripheral_names = base_peripheral_names | all_peripheral_names
        for revision in board_revisions:
            name = revision['name']
            removed_devices = sorted(universe_device_names - revision['device_names'])
            removed_peripherals = sorted(universe_peripheral_names - revision['peripheral_names'])
            source = self.get_license_header(f'Auto-generated board revision {name}')
            source += (
                '#include <stddef.h>\n'
                '#include <string.h>\n'
                '#include "sdkconfig.h"\n'
                '#include "esp_err.h"\n'
                '#include "gen_board_revisions.h"\n'
                '#include "esp_board_runtime_state.h"\n'
                '#include "esp_board_manager_defs.h"\n\n'
                'extern ESP_BOARD_TABLE_CONST esp_board_device_desc_t g_esp_board_devices[];\n'
                'extern ESP_BOARD_TABLE_CONST esp_board_periph_desc_t g_esp_board_peripherals[];\n\n'
            )
            source += self._revision_table_helpers('device', 'esp_board_device_desc_t', 'g_esp_board_devices')
            source += self._revision_table_helpers('periph', 'esp_board_periph_desc_t', 'g_esp_board_peripherals')
            source += f'static const char *const s_removed_devices_{name}[] = {{\n'
            source += ''.join(f'    "{item}",\n' for item in removed_devices) or '    NULL,\n'
            source += '};\n'
            source += f'static const char *const s_removed_peripherals_{name}[] = {{\n'
            source += ''.join(f'    "{item}",\n' for item in removed_peripherals) or '    NULL,\n'
            source += '};\n'
            source += f'\nesp_err_t gen_board_revision_apply_{name}(void)\n{{\n'
            source += '    esp_err_t ret = esp_board_runtime_check_idle();\n'
            source += '    if (ret != ESP_OK) {\n        return ret;\n    }\n'
            source += f'    for (size_t i = 0; i < {len(removed_devices)}; ++i) {{\n'
            source += f'        ret = revision_device_unlink(s_removed_devices_{name}[i]);\n        if (ret != ESP_OK) {{\n            return ret;\n        }}\n    }}\n'
            source += f'    for (size_t i = 0; i < {len(removed_peripherals)}; ++i) {{\n'
            source += f'        ret = revision_periph_unlink(s_removed_peripherals_{name}[i]);\n        if (ret != ESP_OK) {{\n            return ret;\n        }}\n    }}\n'
            source += f'    for (size_t i = 0; i < ESP_BOARD_VARIANT_{name.upper()}_PERIPH_NUM; ++i) {{\n'
            source += f'        ret = revision_periph_replace_or_append(&g_esp_board_revision_{name}_peripherals[i]);\n        if (ret != ESP_OK) {{\n            return ret;\n        }}\n    }}\n'
            source += f'    for (size_t i = 0; i < ESP_BOARD_VARIANT_{name.upper()}_DEVICE_NUM; ++i) {{\n'
            source += f'        ret = revision_device_replace_or_append(&g_esp_board_revision_{name}_devices[i]);\n        if (ret != ESP_OK) {{\n            return ret;\n        }}\n    }}\n'
            source += '    return ESP_OK;\n}\n'
            (Path(gen_dir) / f'gen_board_revision_{name}.c').write_text(source, encoding='utf-8')

    @staticmethod
    def _revision_table_helpers(kind, descriptor_type, table_name):
        prefix = 'device' if kind == 'device' else 'periph'
        table_limit = ('CONFIG_ESP_BOARD_MANAGER_DEVICE_TABLE_MAX_NUM'
                       if kind == 'device' else 'CONFIG_ESP_BOARD_MANAGER_PERIPH_TABLE_MAX_NUM')
        return f'''static {descriptor_type} *revision_{prefix}_head(void)
{{
    return ({descriptor_type} *){table_name};
}}

static esp_err_t revision_{prefix}_unlink(const char *name)
{{
    {descriptor_type} *previous = NULL;
    {descriptor_type} *entry = revision_{prefix}_head();
    for (size_t i = 0; i < {table_limit}; ++i) {{
        if (entry == NULL || entry->name == NULL) {{
            return ESP_OK;
        }}
        if (strcmp(entry->name, name) == 0) {{
            if (previous) {{
                previous->next = entry->next;
            }} else if (entry->next) {{
                *entry = *entry->next;
            }} else {{
                entry->name = NULL;
            }}
            return ESP_OK;
        }}
        previous = entry;
        entry = ({descriptor_type} *)entry->next;
    }}
    return entry && entry->name ? ESP_ERR_INVALID_STATE : ESP_OK;
}}

static esp_err_t revision_{prefix}_replace_or_append({descriptor_type} *source)
{{
    {descriptor_type} *entry = revision_{prefix}_head();
    {descriptor_type} *tail = NULL;
    for (size_t i = 0; i < {table_limit}; ++i) {{
        if (entry == NULL) {{
            if (tail == NULL) {{
                return ESP_ERR_INVALID_STATE;
            }}
            tail->next = source;
            return ESP_OK;
        }}
        if (entry->name == NULL) {{
            *entry = *source;
            entry->next = NULL;
            return ESP_OK;
        }}
        if (strcmp(entry->name, source->name) == 0) {{
            const {descriptor_type} *next = entry->next;
            *entry = *source;
            entry->next = next;
            return ESP_OK;
        }}
        tail = entry;
        entry = ({descriptor_type} *)entry->next;
    }}
    return ESP_ERR_INVALID_STATE;
}}

'''

    def _get_gen_bmgr_codes_dir(self, project_root: str) -> str:
        """Get the gen_bmgr_codes directory path"""
        return os.path.join(project_root, 'components', 'gen_bmgr_codes')

    def _validate_soc_yaml_instances(self, kind: str, items: List, labels: Optional[Dict[str, str]] = None) -> None:
        """Validate YAML-level SoC capability rules before parser dispatch."""
        instances = []
        for item in items:
            label = None
            if labels:
                name = getattr(item, 'name', None)
                if name is None and isinstance(item, dict):
                    name = item.get('name')
                label = labels.get(str(name))
            instances.append(build_soc_validation_instance(kind, item, instance_id=label))

        if kind == 'peripheral':
            duplicate_issues = validate_i2s_port_direction_duplicates(
                current_soc_chip_name() or 'unknown', instances,
            )
            if duplicate_issues:
                issue = duplicate_issues[0]
                raise ValueError(
                    'I2S configuration validation failed at %s: %s'
                    % ('/'.join(str(part) for part in issue.path), issue.message)
                )

        if self._should_skip_soc_capability_check():
            self.logger.info('   ⏭️  SoC capability validation skipped')
            return
        catalog = current_soc_catalog()
        chip_name = current_soc_chip_name()
        if catalog is None or not chip_name:
            return
        issues = validate_soc_capabilities(catalog, chip=chip_name, instances=instances)
        if not issues:
            return
        issue = issues[0]
        raise ValueError(
            'SoC capability validation failed at %s: %s'
            % ('/'.join(str(part) for part in issue.path), issue.message)
        )

    def _should_skip_soc_capability_check(self) -> bool:
        if self.skip_soc_capability_check:
            return True
        value = os.environ.get('ESP_BOARD_MANAGER_SKIP_SOC_CAPABILITY_CHECK', '')
        return value.strip().lower() in {'1', 'true', 'yes', 'on'}

    def write_board_metadata(self, board_name: str, chip_name: str, out_path: str, board_path: str = None) -> dict:
        """Write unified board metadata YAML."""
        return self.metadata_generator.write_metadata_file(
            output_path=out_path,
            board_name=board_name,
            chip_name=chip_name,
            device_artifacts=self._last_device_metadata_artifacts,
            peripheral_artifacts=self._last_peripheral_metadata_artifacts,
            board_path=board_path,
        )

    def _delete_files_by_extension(self, gen_bmgr_codes_dir: str, extensions: Optional[tuple]) -> List[str]:
        """Delete files with specified extensions in gen_bmgr_codes directory

        Args:
            gen_bmgr_codes_dir: Path to gen_bmgr_codes directory
            extensions: Tuple of file extensions to delete (e.g., ('.c', '.h')). Use None to delete all files.

        Returns:
            List of deleted filenames
        """
        deleted_files = []
        if not os.path.exists(gen_bmgr_codes_dir):
            return deleted_files

        for filename in os.listdir(gen_bmgr_codes_dir):
            file_path = os.path.join(gen_bmgr_codes_dir, filename)
            if os.path.isfile(file_path):
                # If extensions is None, delete all files; otherwise check extension
                if extensions is None or filename.endswith(extensions):
                    os.remove(file_path)
                    deleted_files.append(filename)
                    self.logger.debug(f'   Deleted: {filename}')

        return deleted_files

    def _delete_all_directories(self, gen_bmgr_codes_dir: str) -> List[str]:
        """Delete all subdirectories in gen_bmgr_codes directory

        Args:
            gen_bmgr_codes_dir: Path to gen_bmgr_codes directory

        Returns:
            List of deleted directory names
        """
        deleted_dirs = []
        if not os.path.exists(gen_bmgr_codes_dir):
            return deleted_dirs

        for filename in os.listdir(gen_bmgr_codes_dir):
            file_path = os.path.join(gen_bmgr_codes_dir, filename)
            if os.path.isdir(file_path):
                shutil.rmtree(file_path)
                deleted_dirs.append(filename)
                self.logger.debug(f'   Removed directory: {filename}')

        return deleted_dirs

    def _reset_cmakelists(self, gen_bmgr_codes_dir: str) -> bool:
        """Reset CMakeLists.txt to default state (SRC_DIRS and INCLUDE_DIRS set to ".")"""
        cmakelists_path = os.path.join(gen_bmgr_codes_dir, 'CMakeLists.txt')
        if os.path.exists(cmakelists_path):
            cmakelists_content = """idf_component_register(
    SRC_DIRS "."
    INCLUDE_DIRS "."
    REQUIRES
)

# This is equivalent to adding WHOLE_ARCHIVE option to the idf_component_register call above:
idf_component_set_property(${COMPONENT_NAME} WHOLE_ARCHIVE TRUE)
"""
            with open(cmakelists_path, 'w', encoding='utf-8') as f:
                f.write(cmakelists_content)
            self.logger.info('✅ Cleared CMakeLists.txt (SRC_DIRS and INCLUDE_DIRS set to ".")')
            return True
        else:
            self.logger.debug('   CMakeLists.txt does not exist, skipping')
            return False

    def _reset_idf_component_yml(self, gen_bmgr_codes_dir: str) -> bool:
        """Reset idf_component.yml to default state (dependencies set to empty)"""
        idf_component_path = os.path.join(gen_bmgr_codes_dir, 'idf_component.yml')
        if os.path.exists(idf_component_path):
            idf_component_content = {
                'dependencies': {}
            }
            with open(idf_component_path, 'w', encoding='utf-8') as f:
                yaml.dump(idf_component_content, f, default_flow_style=False, sort_keys=False)
            self.logger.info('✅ Cleared idf_component.yml (dependencies set to empty)')
            return True
        else:
            self.logger.debug('   idf_component.yml does not exist, skipping')
            return False

    def clear_gen_bmgr_codes_directory(self, project_root: str) -> bool:
        """Clear all files and directories in the gen_bmgr_codes directory before generating new ones"""
        try:
            gen_bmgr_codes_dir = self._get_gen_bmgr_codes_dir(project_root)

            if os.path.exists(gen_bmgr_codes_dir):
                self.logger.debug(f'   Clearing gen_bmgr_codes directory: {gen_bmgr_codes_dir}')

                # Remove all files using shared method
                deleted_files = self._delete_files_by_extension(gen_bmgr_codes_dir, None)
                # Remove all directories using shared method
                deleted_dirs = self._delete_all_directories(gen_bmgr_codes_dir)

                if deleted_files or deleted_dirs:
                    self.logger.info(f'✅ gen_bmgr_codes directory cleared successfully ({len(deleted_files)} files, {len(deleted_dirs)} directories)')
                else:
                    self.logger.info('✅ gen_bmgr_codes directory cleared successfully (already empty)')
            else:
                self.logger.debug(f'gen_bmgr_codes directory does not exist: {gen_bmgr_codes_dir}')

            return True
        except Exception as e:
            self.logger.error(f'❌ Error clearing gen_bmgr_codes directory: {e}')
            return False

    def clear_generated_files(self, project_root: str) -> bool:
        """Clear generated .c and .h files, and reset CMakeLists.txt and idf_component.yml"""
        try:
            gen_bmgr_codes_dir = self._get_gen_bmgr_codes_dir(project_root)

            if not os.path.exists(gen_bmgr_codes_dir):
                self.logger.warning(f'⚠️  gen_bmgr_codes directory does not exist: {gen_bmgr_codes_dir}')
                return True

            self.logger.info(f'⚙️  Clearing generated files in: {gen_bmgr_codes_dir}')

            # 1. Delete all .c and .h files using shared method
            deleted_files = self._delete_files_by_extension(gen_bmgr_codes_dir, ('.c', '.h'))

            if deleted_files:
                self.logger.info(f'✅ Deleted {len(deleted_files)} generated files: {", ".join(deleted_files)}')
            else:
                self.logger.info('✅ No .c or .h files found to delete')

            # 2. Reset CMakeLists.txt using shared method
            self._reset_cmakelists(gen_bmgr_codes_dir)

            # 3. Reset idf_component.yml using shared method
            self._reset_idf_component_yml(gen_bmgr_codes_dir)

            # 4. Delete board_manager.defaults file
            self.sdkconfig_manager.clear_board_manager_defaults(project_root)

            self.logger.info('✅ Generated files cleared successfully')
            return True

        except Exception as e:
            self.logger.error(f'❌ Error clearing generated files: {e}')
            import traceback
            traceback.print_exc()
            return False

    def get_chip_name_from_board_path(self, board_path: str) -> Optional[str]:
        """Extract chip name from board_info.yaml file"""
        from generators.utils.board_utils import get_chip_name_from_board_path as get_chip_name_legacy

        board_info_path = os.path.join(board_path, 'board_info.yaml')

        if not os.path.exists(board_info_path):
            self.logger.warning(f'⚠️  board_info.yaml not found at {board_info_path}')
            return None

        chip = get_chip_name_legacy(board_path)
        if chip:
            self.logger.debug(f'   Found chip name: {chip}')
            return chip
        else:
            self.logger.warning(f'⚠️  No chip field found in {board_info_path}')
            return None

    def configure_soc_capability_context(self, board_path: Optional[str]) -> None:
        """Configure parser-facing SoC capability context for the selected board."""
        clear_soc_capabilities()
        if not board_path:
            return

        chip_name = self.get_chip_name_from_board_path(board_path)
        if not chip_name:
            return

        idf_version = '.'.join(str(part) for part in get_idf_version())
        catalog_dir = self.root_dir / 'private_inc' / 'soc_capability_catalog'
        configure_soc_capabilities(catalog_dir=catalog_dir, idf_version=idf_version, chip=chip_name)
        self.logger.debug(
            f'   Configured SoC capability context: chip={chip_name}, '
            f'idf_version={idf_version}, catalog={catalog_dir}'
        )

    def get_current_board_name(self, project_root: str) -> Optional[str]:
        """Get the current board name from gen_board_info.c"""
        try:
            gen_bmgr_codes_dir = self._get_gen_bmgr_codes_dir(project_root)
            board_info_c = os.path.join(gen_bmgr_codes_dir, 'gen_board_info.c')

            if not os.path.exists(board_info_c):
                return None

            with open(board_info_c, 'r', encoding='utf-8') as f:
                content = f.read()

            # Search for .name = "board_name"
            import re
            match = re.search(r'\.name\s*=\s*"([^"]+)"', content)
            if match:
                return match.group(1)
        except Exception as e:
            self.logger.warning(f'⚠️  Failed to read current board name: {e}')

        return None

    def get_current_board_path(self, project_root: str) -> Optional[str]:
        """Read the resolved board path from generated metadata when available."""
        metadata_path = os.path.join(self._get_gen_bmgr_codes_dir(project_root), 'gen_board_metadata.yaml')
        try:
            data = yaml.safe_load(Path(metadata_path).read_text(encoding='utf-8')) or {}
            path = data.get('board_path') if isinstance(data, dict) else None
            return str(Path(path).resolve()) if path else None
        except (OSError, yaml.YAMLError, TypeError):
            return None

    def get_version_info(self):
        """Get version information including component version, git commit ID and date, and generation time"""
        import subprocess
        import json
        from datetime import datetime

        version_info = {
            'component_version': 'Unknown',
            'git_commit_id': 'Unknown',
            'git_commit_date': 'Unknown',
            'generation_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }

        # Get component version from idf_component.yml
        try:
            idf_component_path = self.script_dir / 'idf_component.yml'
            if idf_component_path.exists():
                with open(idf_component_path, 'r', encoding='utf-8') as f:
                    component_data = yaml.safe_load(f)
                    version_info['component_version'] = component_data.get('version', 'Unknown')
        except Exception as e:
            self.logger.warning(f'⚠️  Failed to read component version: {e}')

        # Get git commit information
        try:
            # Get current working directory (should be the git repository root)
            git_dir = self.script_dir
            while git_dir != git_dir.parent:
                if (git_dir / '.git').exists():
                    break
                git_dir = git_dir.parent

            if (git_dir / '.git').exists():
                # Get git commit ID
                result = subprocess.run(
                    ['git', 'rev-parse', 'HEAD'],
                    cwd=git_dir,
                    capture_output=True,
                    text=True,
                    timeout=10
                )
                if result.returncode == 0:
                    version_info['git_commit_id'] = result.stdout.strip()[:8]  # First 8 characters

                # Get git commit date
                result = subprocess.run(
                    ['git', 'log', '-1', '--format=%cd', '--date=short'],
                    cwd=git_dir,
                    capture_output=True,
                    text=True,
                    timeout=10
                )
                if result.returncode == 0:
                    version_info['git_commit_date'] = result.stdout.strip()
        except Exception as e:
            self.logger.warning(f'⚠️  Failed to get git information: {e}')

        return version_info

    def run(self, args, cached_boards=None):
        explicit_writable = bool(getattr(args, 'writable', False))
        self.writable_tables_enabled = explicit_writable
        self.generation_mode = (
            'devices_only' if args.devices_only else
            'peripherals_only' if args.peripherals_only else
            'full'
        )
        """Run the complete 8-step board configuration generation process

        Args:
            args: Command line arguments
            cached_boards: Optional dict of pre-scanned boards to avoid re-scanning
        """
        self.logger.info('=== Board Manager Configuration Generator ===')

        gen_defines = bool(getattr(args, 'gen_defines', False))
        if gen_defines and explicit_writable:
            self.logger.warning(
                '--gen-defines with --writable emits static macros that do not reflect '
                'C-defined runtime nodes or runtime table edits.'
            )
        if gen_defines and (args.peripherals_only or args.kconfig_only):
            mode = '--kconfig-only' if args.kconfig_only else '--peripherals-only'
            self.logger.warning(
                'Skipping device defines generation with %s because devices are not processed for this output.',
                mode,
            )
            gen_defines = False

        # Remember the customer path(s) so auto-amend scanning can reuse the
        # same customer roots that board discovery used.
        self.board_customer_path = args.board_customer_path
        self.skip_soc_capability_check = bool(getattr(args, 'skip_soc_capability_check', False))

        # Initialize device and peripheral types sets
        device_types = set()
        peripheral_types = set()

        # 1. Scan all board directories and clean environment
        # NOTE: Reordered to determine selected board before cleaning environment
        self.logger.info('⚙️  Step 1/8: Scanning board directories...')

        # Show scanning directories
        self.logger.debug('   Scanning directories:')
        if args.board_customer_path and args.board_customer_path != 'NONE':
            self.logger.debug(f'      • Customer boards: {args.board_customer_path}')
        else:
            self.logger.debug(f'      • Customer boards: (not specified)')

        # Show components boards path
        project_root = self.resolve_project_dir()

        # Store project_root for use in other methods
        self.project_root = project_root

        if project_root:
            components_dir = os.path.join(project_root, 'components')
            self.logger.debug(f'      • Components boards: {components_dir}')
        else:
            self.logger.debug(f'      • Components boards: (project root not found)')

        # Use cached boards if available, otherwise scan
        if cached_boards is not None:
            self.logger.debug('   Using cached board list (skipping re-scan)')
            all_boards = cached_boards
        else:
            all_boards = self.config_generator.scan_board_directories(args.board_customer_path)

        if not all_boards:
            self.logger.error('❌ Error: No valid board directories found!')
            self.logger.error('   Each board directory must contain a Kconfig file')
            return False

        self.logger.info(f'✅ Found {len(all_boards)} board(s).')
        self.logger.debug(f'   Boards: {list(all_boards.keys())}')

        # 2. Get selected board from sdkconfig or command line
        self.logger.info('⚙️  Step 2/8: Reading board selection...')

        current_board_path = self.get_current_board_path(project_root) if project_root else None
        if args.board_name:
            selected_board = args.board_name
            self.logger.info(f'✅ Using board from command line: {selected_board}')
        else:
            selected_board = self.config_generator.get_selected_board_from_sdkconfig()
            self.logger.info(f'✅ Selected board from sdkconfig: {selected_board}')

        selected_info = getattr(self, 'selected_board_info', None)
        if selected_info is None or selected_info.name != selected_board:
            selected_info = None
            # When the board comes from sdkconfig, keep the exact selected
            # directory across duplicate names. An explicit bare -b name keeps
            # the documented last-scanned-name selection behavior.
            if not args.board_name and current_board_path:
                candidate = all_boards.get(current_board_path)
                if candidate is not None and candidate.name == selected_board:
                    selected_info = candidate
            if selected_info is None:
                selected_info = select_last_named_board(all_boards, selected_board)
        board_path = board_directory_path(selected_info)

        # Display board information
        if board_path:
            self.logger.info(f'✅ Board path: {_resolved_log_path(board_path)}')
            # Check for board name consistency (moved from scan phase)
            self.config_generator.check_board_name_consistency(board_path, selected_board)
        else:
            self.logger.warning(f"⚠️  Warning: Selected board '{selected_board}' not found in scanned boards")

        # Set board path for global board utilities and resolve amend plan before any cleanup.
        if board_path:
            from generators.utils.board_utils import set_board_path
            set_board_path(board_path)
            self.logger.debug(f'   Set global board path: {board_path}')

        # Resolve auto-amend + explicit -a overlays now that the board is known.
        # Failure must abort before clearing generated files so a bad manifest
        # does not destroy the last good output.
        idf_target = explicit_idf_target(getattr(args, 'idf_target', None))
        if not idf_target and args.board_name and selected_info:
            idf_target = selected_info.chip
        if not self.resolve_amend_plan(selected_board, board_path, idf_target=idf_target):
            return False
        self.writable_tables_enabled = self.writable_tables_enabled or bool(
            self.board_amend_plan and self.board_amend_plan.board_revisions
        )

        # Validate the effective names before clearing the previous generated output.
        if isinstance(selected_info, BoardDirectory):
            periph_yaml_path, dev_yaml_path = self.config_generator.find_board_config_files(
                selected_board, {selected_info.name: selected_info}
            )
        else:
            periph_yaml_path, dev_yaml_path = self.config_generator.find_board_config_files(
                selected_board, all_boards
            )
        if periph_yaml_path and dev_yaml_path:
            from generators.utils.config_utils import load_yaml_with_includes
            try:
                periph_yaml = load_yaml_with_includes(periph_yaml_path, amend_plan=self.amend_plan) or {}
                dev_yaml = load_yaml_with_includes(dev_yaml_path, amend_plan=self.amend_plan) or {}
                def _generated_name(raw_name):
                    try:
                        return parse_component_name(raw_name).name
                    except ValueError:
                        return raw_name

                periph_names = {
                    _generated_name(item['name'])
                    for item in self.peripheral_parser.flatten_peripherals(periph_yaml.get('peripherals'))
                    if isinstance(item, dict) and item.get('name') and item.get('gen_skip') is not True
                }
                dev_names = {
                    _generated_name(item['name'])
                    for item in (dev_yaml.get('devices') or [])
                    if isinstance(item, dict) and item.get('name') and item.get('gen_skip') is not True
                }
                collisions = periph_names & dev_names
                if collisions:
                    self.logger.error(
                        'Device and peripheral names must be distinct: ' + ', '.join(sorted(collisions))
                    )
                    return False
            except BoardConfigYamlError as e:
                self.logger.error(f'Board YAML error, aborting: {e}')
                return False

        sdkconfig_preserved_same_board = False
        skip_sdkconfig_check = getattr(args, 'skip_sdkconfig_check', False)
        sdkconfig_path = os.path.join(project_root, 'sdkconfig') if project_root else str(Path.cwd() / 'sdkconfig')
        chip_name = None

        if project_root:
            if not args.kconfig_only and os.path.exists(sdkconfig_path):
                if current_board_path is None:
                    sdkconfig_preserved_same_board = self.get_current_board_name(project_root) == selected_board
                elif board_path:
                    sdkconfig_preserved_same_board = Path(current_board_path).resolve() == Path(board_path).resolve()

            # A target mismatch must leave the previous board_manager.defaults intact.
            if sdkconfig_preserved_same_board and not skip_sdkconfig_check and board_path:
                chip_name = self.get_chip_name_from_board_path(board_path)
                if not chip_name:
                    self.logger.error(f'❌ Chip name not found in board_info.yaml for {selected_board}')
                    return False
                self.logger.info('   Checking CONFIG_IDF_TARGET matches board chip...')
                ok_tgt, tgt_err = self.sdkconfig_manager.check_idf_target_matches_sdkconfig(
                    sdkconfig_path=sdkconfig_path,
                    expected_chip=chip_name,
                )
                if not ok_tgt:
                    self.logger.error(f'❌ {tgt_err}')
                    return False

            # Clean environment before generating new configuration
            self.logger.debug('   Cleaning environment...')

            # Preserve explicit -D inputs across repeated selections of the same board.
            build_dir = Path(getattr(args, 'build_dir', None) or (Path(project_root) / 'build'))
            cached = cached_sdkconfig_defaults(build_dir) if sdkconfig_preserved_same_board else ''

            # ESP-IDF needs CMakeCache.txt to recognize the directory during fullclean.
            if not args.kconfig_only and board_path:
                cached_target = cached_idf_target(build_dir)
                chip_name = chip_name or self.get_chip_name_from_board_path(board_path)
                target_chip = SDKConfigManager.normalize_idf_target_string(chip_name)
                if cached_target and target_chip and cached_target != target_chip:
                    self.logger.warning(build_target_mismatch_message(
                        Path(project_root), build_dir, cached_target, selected_board, target_chip,
                    ))

            # 1.2 Clear gen_bmgr_codes directory before generating new files
            if not self.clear_gen_bmgr_codes_directory(project_root):
                self.logger.error('❌ Error: Failed to clear gen_bmgr_codes directory!')
                return False

            # 1.3 Backup and remove sdkconfig to prevent configuration pollution
            # Skip for --kconfig-only as it only generates Kconfig menu without board switching
            if not args.kconfig_only:
                try:
                    if sdkconfig_preserved_same_board:
                        self.logger.info(f'ℹ️  Board unchanged ({selected_board}), preserving sdkconfig')
                    elif os.path.exists(sdkconfig_path):
                        # Backup next to generated board artifacts (fixed name, overwritten each time)
                        gen_bmgr_codes_dir = self._get_gen_bmgr_codes_dir(project_root)
                        os.makedirs(gen_bmgr_codes_dir, exist_ok=True)
                        backup_path = os.path.join(gen_bmgr_codes_dir, 'sdkconfig.bmgr_board.old')
                        shutil.copy2(sdkconfig_path, backup_path)
                        self.logger.debug(f'   Backed up sdkconfig to: {backup_path}')
                        # Remove original sdkconfig
                        os.remove(sdkconfig_path)
                        self.logger.info(f'⚠️  Removed sdkconfig by backup to {backup_path} to prevent configuration pollution')
                except Exception as e:
                    self.logger.error(f'❌ Error: Failed to backup/remove sdkconfig: {e}')
                    return False
        else:
            # Only the project-root path runs the full generated-directory cleanup.
            gen_dir = Path(self._get_gen_bmgr_codes_dir(self.get_effective_project_dir()))
            (gen_dir / DEVICE_DEFINES_FILENAME).unlink(missing_ok=True)

        # 3. Find configuration files for selected board
        self.logger.info('⚙️  Step 3/8: Finding board configuration files...')
        if not periph_yaml_path or not dev_yaml_path:
            self.logger.error('❌ Error: Could not find configuration files for selected board')
            if not periph_yaml_path:
                self.logger.error(f"   Missing: peripherals.yaml for board '{selected_board}'")
            if not dev_yaml_path:
                self.logger.error(f"   Missing: board_devices.yaml for board '{selected_board}'")
            return False

        self.logger.debug(f'✅ Configuration files found:')
        self.logger.debug(f'      • Peripherals: {periph_yaml_path}')
        self.logger.debug(f'      • Devices: {dev_yaml_path}')

        self.configure_soc_capability_context(board_path)

        # 4~5. Process peripherals and devices based on arguments
        peripherals_dict = None
        periph_name_map = None
        device_dependencies = {}  # Initialize device_dependencies
        peripheral_types = set()
        device_types = set()
        device_subtypes = {}  # Initialize device_subtypes
        extra_configs = {}
        extra_includes = set()

        if not args.devices_only:
            self.logger.info('⚙️  Step 4/8: Processing peripherals...')
            try:
                peripherals_dict, periph_name_map, peripheral_types = self.process_peripherals(periph_yaml_path)
                self.logger.debug(f'✅ Peripheral processing completed: {len(peripheral_types)} types found')
                self.logger.info(f'✅ Successfully validated {len(peripherals_dict)} peripherals')

            except BoardConfigYamlError as e:
                self.logger.error(f'❌ Board YAML error (peripherals), aborting: {e}')
                return False
            except Exception as e:
                self.logger.error(f'❌ Error processing peripherals: {e}')
                return False

        if not args.peripherals_only:
            if peripherals_dict is None:
                # If we're only processing devices, we need to load peripherals for reference
                self.logger.info('⚙️  Step 4/8: Processing peripherals... (LOADING FOR REFERENCE)')
                self.logger.info('   4.1 Loading peripherals for device reference...')
                try:
                    peripherals = self.peripheral_parser.parse_peripherals_yaml_legacy(
                        periph_yaml_path,
                        amend_plan=self.amend_plan,
                    )
                    periph_name_map = {}
                    for p in peripherals:
                        try:
                            name_parser = parse_component_name(p.name)
                            periph_name_map[p.name] = name_parser.name
                            p.name = name_parser.name
                        except ValueError as e:
                            self.logger.warning(f'⚠️  WARNING: {e}')
                            periph_name_map[p.name] = p.name
                    flattened_peripherals = self.peripheral_parser.flatten_peripherals(peripherals)
                    peripherals_dict = {p.name: p for p in flattened_peripherals}

                    # Extract peripheral types for Kconfig update
                    peripheral_types = set()
                    for p in flattened_peripherals:
                        if hasattr(p, 'type') and p.type:
                            peripheral_types.add(p.type)
                except BoardConfigYamlError as e:
                    self.logger.error(f'❌ Board YAML error (peripherals), aborting: {e}')
                    return False
                except Exception as e:
                    self.logger.error(f'❌ Error loading peripherals for reference: {e}')
                    return False

            self.logger.info('⚙️  Step 5/8: Processing devices and dependencies...')

            # Get board path for extra_dev scanning
            board_path = board_directory_path(selected_info)
            extra_configs = {}
            extra_includes = set()
            # TODO: Remove this once we have a way to scan extra_dev files
            if board_path and False:
                self.logger.debug('   Scanning extra device configurations...')
                extra_configs, extra_includes = self.dependency_manager.scan_extra_dev_files(board_path)

            # Extract dependencies from board_devices.yaml
            self.logger.debug('   Extracting device dependencies...')
            try:
                device_dependencies = self.dependency_manager.extract_device_dependencies(
                    dev_yaml_path, amend_plan=self.amend_plan)
            except BoardConfigYamlError as e:
                self.logger.error(f'❌ Board YAML error (devices), aborting: {e}')
                return False
            # Update idf_component.yml with new dependencies
            # Disable updating idf_component.yml, instead, dynamic dependencies rely on a Kconfig option.
            # self.logger.debug('   Updating idf_component.yml...')
            # self.dependency_manager.update_idf_component_dependencies(device_dependencies)

            # Scan board source files and update CMakeLists.txt
            self.logger.debug('   Scanning board source files...')
            board_source_files = self.source_scanner.scan_board_source_files(board_path)
            # self.logger.debug("   Updating CMakeLists.txt...")
            # self.source_scanner.update_cmakelists_with_board_sources(board_source_files)

            self.logger.debug('   Processing device configurations...')
            try:
                device_types, device_subtypes = self.process_devices(dev_yaml_path, peripherals_dict, periph_name_map, board_path, extra_configs, extra_includes)
                self.logger.debug(f'✅ Device processing completed: {len(device_types)} types found')
            except BoardConfigYamlError as e:
                self.logger.error(f'❌ Board YAML error (devices), aborting: {e}')
                return False
            except ValueError as e:
                # Re-raise ValueError to stop the generation process
                raise
            except Exception as e:
                # Print a single concise error here; detailed cause already logged above
                self.logger.error('❌ Error processing devices. See details above. Aborting.')
                return False
        else:
            self.logger.info('⏭️  Step 5/8: Processing devices... (SKIPPED)')

        device_artifact_variants = [('base', self._last_device_metadata_artifacts)] if gen_defines else None
        if self.board_amend_plan and self.board_amend_plan.board_revisions:
            self._last_revision_dependencies = {}
            try:
                base_peripheral_metadata = getattr(self, '_last_peripheral_metadata_artifacts', [])
                base_device_metadata = getattr(self, '_last_device_metadata_artifacts', [])
                device_types, device_subtypes, peripheral_types = self._generate_board_revisions(
                    periph_yaml_path,
                    dev_yaml_path,
                    board_path,
                    list(getattr(self, '_last_peripherals', [])),
                    list(getattr(self, '_last_devices', [])),
                    extra_configs,
                    extra_includes,
                    device_types,
                    device_subtypes,
                    peripheral_types,
                    device_artifact_variants=device_artifact_variants,
                )
                for component, version in self._last_revision_dependencies.items():
                    if component in device_dependencies and device_dependencies[component] != version:
                        raise ValueError(
                            f"Conflicting dependency '{component}' between base board and revision: "
                            f"'{device_dependencies[component]}' vs '{version}'"
                        )
                    device_dependencies[component] = version
                self._last_peripheral_metadata_artifacts = base_peripheral_metadata
                self._last_device_metadata_artifacts = base_device_metadata
            except BoardConfigYamlError as e:
                self.logger.error(f'❌ Board YAML error in revision, aborting: {e}')
                return False
            except Exception as e:
                self.logger.error(f'❌ Board revision generation failed: {e}')
                return False

        self.descriptor_device_table_max_num = max(
            int(getattr(self, 'descriptor_device_table_max_num', 0)),
            len(getattr(self, '_last_devices', [])),
        )
        self.descriptor_periph_table_max_num = max(
            int(getattr(self, 'descriptor_periph_table_max_num', 0)),
            len(getattr(self, '_last_peripherals', [])),
        )

        # 6. Generate Kconfig if requested (SIXTH STEP - after device and peripheral processing)
        self.logger.info('⚙️  Step 6/8: Generating Kconfig menu system...')

        # Generate fully static Kconfig.in (internal boards only, no default y)
        if not self.generate_kconfig(all_boards):
            self.logger.error('❌ Error: Kconfig generation failed!')
            return False

        # Generate project-side Kconfig definitions for the selected board.
        if not self.generate_selected_board_kconfig_projbuild(selected_board, project_root, board_path):
            self.logger.error('❌ Error: Selected-board Kconfig.projbuild generation failed!')
            return False

        self.logger.debug('✅ Kconfig generation completed successfully')

        # If only Kconfig generation is requested, exit early
        if args.kconfig_only:
            self.logger.info('ℹ️  Only Kconfig generation requested, skipping board configuration generation')
            return True

        # Some generation outputs can still be produced outside a full ESP-IDF project.
        # In that case, keep using the current working directory as the artifact root
        # instead of aborting later when project_root is None.
        project_artifact_root = project_root
        if project_artifact_root is None:
            project_artifact_root = self.get_effective_project_dir()
            self.logger.warning(
                f'⚠️  Project root not found, using current directory for generated project artifacts: {project_artifact_root}'
            )

        # 7. Generate board defaults and check any preserved sdkconfig against them.
        self.logger.info('⚙️  Step 7/8: Updating SDK configuration...')

        # Get chip name from board_info.yaml (needed for both sdkconfig and sdkconfig.defaults)
        board_path = board_directory_path(selected_info)
        if not board_path:
            self.logger.error(f'❌ Board path not found for {selected_board}')
            return False

        chip_name = chip_name or self.get_chip_name_from_board_path(board_path)
        if not chip_name:
            self.logger.error(f'❌ Chip name not found in board_info.yaml for {selected_board}')
            return False

        # # Check if auto-config is disabled via sdkconfig
        # auto_config_disabled_via_sdkconfig = False
        # if not args.disable_sdkconfig_auto_update:
        #     # Only check sdkconfig if not explicitly disabled via command line
        #     auto_config_disabled_via_sdkconfig = self.sdkconfig_manager.is_auto_config_disabled_in_sdkconfig()
        #     if auto_config_disabled_via_sdkconfig:
        #         self.logger.info('   ⏭️  Board-based SDK configuration update... (DISABLED via sdkconfig)')

        # if args.disable_sdkconfig_auto_update or auto_config_disabled_via_sdkconfig:
        #     # Disabled by user via command line or sdkconfig
        #     if args.disable_sdkconfig_auto_update:
        #         self.logger.info('   ⏭️  Board-based SDK configuration update... (DISABLED via command line)')
        #     # auto_config_disabled_via_sdkconfig case already logged above
        # elif args.sdkconfig_only:
        #     # Only check without enabling
        #     self.logger.info('   Checking sdkconfig features...')
        #     self.sdkconfig_manager.update_sdkconfig_from_board_types(
        #         device_types=device_types,
        #         peripheral_types=peripheral_types,
        #         sdkconfig_path=None,
        #         enable=False
        #     )
        # else:
        #     # Default behavior: update sdkconfig based on board device/peripheral types
        #     # Note: Board selection and chip target are managed by generate_board_manager_defaults()
        #     # which writes to board_manager.defaults. ESP-IDF will use those during build.
        #     self.logger.debug('   Updating sdkconfig based on board types...')

        #     result = self.sdkconfig_manager.update_sdkconfig_from_board_types(
        #         device_types=device_types,
        #         peripheral_types=peripheral_types,
        #         sdkconfig_path=str(Path.cwd()/'sdkconfig'),
        #         enable=True
        #     )
        #     if result['enabled']:
        #         self.logger.info(f"✅ Updated {len(result['enabled'])} sdkconfig features")

        # Generate board_manager.defaults with board selection, capabilities, and sdkconfig.defaults.board.
        board_manager_defaults_file = str(Path(project_artifact_root) / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults')

        board_defaults_result = self.sdkconfig_manager.generate_board_manager_defaults(
            board_path=board_path,
            project_path=project_artifact_root,
            board_name=selected_board,
            chip_name=chip_name,  # chip_name from board_info.yaml
            output_file=board_manager_defaults_file,
            device_types=device_types,
            peripheral_types=peripheral_types,
            device_subtypes=device_subtypes,
        )
        if board_defaults_result['added']:
            self.logger.debug(f'✅ Generated board-specific defaults to {_resolved_log_path(board_manager_defaults_file)}')
            self.logger.debug(f'   The file will be automatically applied when compilation occurs')
        elif sdkconfig_preserved_same_board and not skip_sdkconfig_check:
            return False

        # If an amend plan is active, append each amend-supplied sdkconfig.defaults.board
        # in priority order (per-dir-item entries first, amend top-level last).
        # Each later append marks earlier same-symbol entries via BMGR_CONFIG_OVERRIDE.
        if self.amend_plan is not None:
            for label, source_path in self.amend_plan.sdkconfig_sources():
                append_result = self.sdkconfig_manager.append_sdkconfig_defaults_file(
                    output_file=board_manager_defaults_file,
                    section_title=label,
                    source_path=str(source_path),
                )
                if append_result.get('added'):
                    self.logger.debug(f'   Appended amend {SDKCONFIG_DEFAULTS_BOARD_FILE} from {source_path}')

        if sdkconfig_preserved_same_board and os.path.exists(sdkconfig_path) and not skip_sdkconfig_check:
            project_board_defaults = self.sdkconfig_manager.resolve_project_board_defaults_path(
                project_artifact_root, selected_board,
            )
            defaults = resolve_sdkconfig_defaults(
                Path(project_artifact_root), Path(board_manager_defaults_file),
                str(project_board_defaults) if project_board_defaults else None,
                explicit=getattr(args, 'explicit_sdkconfig_defaults', None),
                cached=cached, state=defaults_cache_state(build_dir, cached),
            )
            parsed_board, expected_devices, expected_peripherals, expected_subtypes = (
                self.sdkconfig_manager.parse_bmgr_defaults_symbols(expand_sdkconfig_defaults(defaults.paths, chip_name))
            )

            # Every YAML-required capability starts enabled in the generated defaults.
            required_capabilities = self.sdkconfig_manager.build_bmgr_capability_symbols(
                device_types=device_types, peripheral_types=peripheral_types, device_subtypes=device_subtypes,
            )
            enabled_capabilities = self.sdkconfig_manager.build_bmgr_capability_symbols(
                device_types=expected_devices, peripheral_types=expected_peripherals, device_subtypes=expected_subtypes,
            )
            disabled_capabilities = required_capabilities - enabled_capabilities
            if disabled_capabilities:
                symbols = ', '.join(f'CONFIG_{symbol}' for symbol in sorted(disabled_capabilities))
                self.logger.warning(
                    f'⚠️  Board defaults disabled capabilities required by the board YAML ({symbols}). '
                    'This can break compilation of generated code. Use gen_skip: true in the board YAML '
                    'or amend to omit the affected devices or peripherals.'
                )

            self.logger.info('   Checking sdkconfig consistency for board-manager symbols...')
            consistency_result = self.sdkconfig_manager.ensure_sdkconfig_consistency(
                sdkconfig_path=sdkconfig_path,
                selected_board=parsed_board or selected_board,
                device_types=expected_devices,
                peripheral_types=expected_peripherals,
                device_subtypes=expected_subtypes,
                auto_fix=True,
                project_path=project_root,
            )
            if not consistency_result.get('ok', False):
                self.logger.error('❌ sdkconfig consistency check failed')
                return False
            if consistency_result.get('fixed', False):
                fixed_items = consistency_result.get('fixed_items', [])
                self.logger.info(f'✅ sdkconfig inconsistencies auto-fixed ({len(fixed_items)} items)')
                for item in fixed_items:
                    self.logger.info(f'   - {item}')
                self.logger.info('   Tip: run "idf.py reconfigure" before build to refresh generated config files')
        elif skip_sdkconfig_check:
            self.logger.info('   ⏭️  sdkconfig consistency check skipped by command line option')

        # 8. Write board information and setup components/gen_bmgr_codes
        self.logger.info('⚙️  Step 8/8: Writing board information and setting up components...')

        # Write board info directly to components/gen_bmgr_codes
        gen_bmgr_codes_dir = self._get_gen_bmgr_codes_dir(project_artifact_root)
        os.makedirs(gen_bmgr_codes_dir, exist_ok=True)
        if board_path:
            self.write_board_info(board_path, out_path=os.path.join(gen_bmgr_codes_dir, 'gen_board_info.c'))
        else:
            self.logger.warning(f'⚠️  Cannot write board info: board "{selected_board}" not found in all_boards')

        metadata_path = os.path.join(gen_bmgr_codes_dir, 'gen_board_metadata.yaml')
        self.write_board_metadata(
            board_name=selected_board,
            chip_name=chip_name,
            out_path=metadata_path,
            board_path=board_path,
        )

        # Setup components/gen_bmgr_codes directory and build system
        if not self.setup_gen_bmgr_codes_component(project_artifact_root, board_path, device_dependencies, selected_board):
            self.logger.error('❌ Error: Failed to setup components/gen_bmgr_codes!')
            return False

        if device_artifact_variants is not None:
            write_device_defines(
                Path(gen_bmgr_codes_dir) / DEVICE_DEFINES_FILENAME,
                device_artifact_variants,
                self.logger,
            )

        self.metadata_generator.report_io_conflict_warnings(self.logger)

        self.logger.info(f'✅ === Board configuration generation completed successfully for board: {selected_board} ===')
        return True

    def setup_gen_bmgr_codes_component(self, project_root: str, board_path: str, device_dependencies: dict, selected_board: str = None) -> bool:
        """
        Setup components/gen_bmgr_codes directory and build system.

        Args:
            project_root: Path to the project root directory
            board_path: Path to the selected board directory
            device_dependencies: Dictionary of device dependencies
            selected_board: Name of the selected board

        Returns:
            bool: True if setup was successful
        """
        try:
            # Handle None project_root
            if project_root is None:
                self.logger.warning('⚠️  Project root is None, using current directory')
                project_root = self.get_effective_project_dir()

            # 1. Create components/gen_bmgr_codes directory
            gen_bmgr_codes_dir = self._get_gen_bmgr_codes_dir(project_root)
            components_dir = os.path.dirname(gen_bmgr_codes_dir)

            # Create components directory if it doesn't exist
            if not os.path.exists(components_dir):
                os.makedirs(components_dir)
                self.logger.info(f'      Created components directory: {components_dir}')

            # Create gen_bmgr_codes directory
            if not os.path.exists(gen_bmgr_codes_dir):
                os.makedirs(gen_bmgr_codes_dir)
                self.logger.info(f'      Created gen_bmgr_codes directory: {gen_bmgr_codes_dir}')

            # Create .gitignore file to ignore all generated files
            gitignore_path = os.path.join(gen_bmgr_codes_dir, '.gitignore')
            try:
                with open(gitignore_path, 'w', encoding='utf-8') as f:
                    f.write('*\n')
                self.logger.debug(f'      Created .gitignore in: {gen_bmgr_codes_dir}')
            except Exception as e:
                self.logger.warning(f'⚠️  Failed to create .gitignore: {e}')

            # 2. Create CMakeLists.txt with board source paths
            # Strategy:
            # - SRC_DIRS scans "." (generated .c) and the base board directory.
            #   ESP-IDF's idf_component_register IGNORES SRC_DIRS entirely when
            #   SRCS is also supplied, so amend-supplied sources MUST be added
            #   after the register call via target_sources() — otherwise the
            #   generated gen_board_*.c files would not be compiled.
            # - target_sources() lists every C/C++ source explicitly referenced
            #   by the amend manifest (no directory scan, so we don't pick up
            #   unrelated .c files that might live in fragment dirs).
            # - INCLUDE_DIRS contains the base board dir, the amend directory
            #   itself, every amend fragment's parent directory, and every
            #   amend dir-item (deduplicated).
            board_src_dirs: List[str] = []
            if board_path and os.path.exists(board_path):
                # Calculate relative path from gen_bmgr_codes to board directory
                board_relative_path = os.path.relpath(board_path, gen_bmgr_codes_dir)
                board_relative_path = Path(board_relative_path).as_posix()
                board_path = Path(board_path).as_posix()
                board_src_dirs.append(f'"{board_relative_path}"')
                self.logger.info(f'   Added board source directory: {board_relative_path}')

            amend_srcs: List[str] = []
            amend_include_dirs: List[str] = []
            seen_src_keys = set()
            if self.amend_plan is not None:
                # Explicit sources (target_sources): every source-typed amend fragment.
                for frag in self.amend_plan.source_fragments():
                    abs_path = frag.resolved_path
                    rel = os.path.relpath(str(abs_path), gen_bmgr_codes_dir)
                    rel = Path(rel).as_posix()
                    key = str(abs_path.resolve())
                    if key in seen_src_keys:
                        continue
                    seen_src_keys.add(key)
                    amend_srcs.append(f'    # apply[{frag.item_index}]: {frag.raw_item}\n    "{rel}"')
                    self.logger.debug(f'   Added amend source: apply[{frag.item_index}] -> {rel}')

                # INCLUDE_DIRS from amend plan: header parents + dir items + amend root.
                seen_inc_keys = set()
                for inc_dir in self.amend_plan.include_dirs():
                    rel = os.path.relpath(str(inc_dir), gen_bmgr_codes_dir)
                    rel = Path(rel).as_posix()
                    key = str(Path(inc_dir).resolve())
                    if key in seen_inc_keys:
                        continue
                    seen_inc_keys.add(key)
                    amend_include_dirs.append(f'"{rel}"')

            # Selected extension adapters compile with the generated component's
            # dependencies, keeping vendor headers out of the core BMGR component.
            for source in sorted(self._device_runtime_sources):
                source_path = Path(source).resolve()
                if str(source_path) in seen_src_keys:
                    continue
                seen_src_keys.add(str(source_path))
                rel = Path(os.path.relpath(source_path, gen_bmgr_codes_dir)).as_posix()
                amend_srcs.append(f'    "{rel}"')
                inc_rel = Path(os.path.relpath(source_path.parent, gen_bmgr_codes_dir)).as_posix()
                token = f'"{inc_rel}"'
                if token not in amend_include_dirs:
                    amend_include_dirs.append(token)

            src_dirs_tokens = ['"."'] + board_src_dirs
            include_dirs_tokens = ['"."'] + board_src_dirs + amend_include_dirs
            src_dirs_str = ' '.join(src_dirs_tokens)
            include_dirs_str = ' '.join(include_dirs_tokens)

            target_sources_block = ''
            if amend_srcs:
                target_sources_block = (
                    '\n# Extension and amend sources, added after idf_component_register because '
                    'specifying\n# SRCS there would suppress the SRC_DIRS scan and drop the '
                    'generated gen_board_*.c files.\n'
                    'target_sources(${COMPONENT_LIB} PRIVATE\n'
                    + '\n'.join(amend_srcs)
                    + '\n)\n'
                )

            # Add board information output to CMakeLists.txt
            board_info_output = ''
            if selected_board:
                board_info_output = f"""# Board information output
message(STATUS "Selected Board: {selected_board}")
message(STATUS "Board Path: {board_path if board_path else 'Not specified'}")

"""

            cmakelists_content = f"""{board_info_output}idf_component_register(
    SRC_DIRS {src_dirs_str}
    INCLUDE_DIRS {include_dirs_str}
    REQUIRES esp_board_manager
)

# This is equivalent to adding WHOLE_ARCHIVE option to the idf_component_register call above:
idf_component_set_property(${{COMPONENT_NAME}} WHOLE_ARCHIVE TRUE)
{target_sources_block}"""

            cmakelists_path = os.path.join(gen_bmgr_codes_dir, 'CMakeLists.txt')
            with open(cmakelists_path, 'w', encoding='utf-8') as f:
                f.write(cmakelists_content)

            self.logger.info(f'   Created CMakeLists.txt: {cmakelists_path}')

            # 3. Create idf_component.yml with dependencies
            idf_component_content = {
                'dependencies': {
                }
            }

            # Add device dependencies to idf_component.yml
            for component, version in device_dependencies.items():
                idf_component_content['dependencies'][component] = version

            idf_component_path = os.path.join(gen_bmgr_codes_dir, 'idf_component.yml')
            with open(idf_component_path, 'w', encoding='utf-8') as f:
                yaml.dump(idf_component_content, f, default_flow_style=False, sort_keys=False)

            # Check if BOARD_PATH is used in dependencies and validate format
            has_board_path_usage = False
            has_replacement = False

            # Check idf_component.yml dependencies and replace ${BOARD_PATH} immediately
            for component, version in idf_component_content['dependencies'].items():
                if isinstance(version, dict):
                    for key, value in version.items():
                        if key in ['path', 'override_path'] and isinstance(value, str) and 'BOARD_PATH' in value:
                            has_board_path_usage = True
                            if '${BOARD_PATH}' in value:
                                if board_path:
                                    absolute_board_path = os.path.abspath(board_path)
                                    # Replace ${BOARD_PATH} in the current value
                                    updated_value = value.replace('${BOARD_PATH}', absolute_board_path)
                                    idf_component_content['dependencies'][component][key] = updated_value
                                    has_replacement = True
                                    self.logger.info(f'✅ Replaced ${{BOARD_PATH}} in {component}.{key}: {value} -> {updated_value}')
                                else:
                                    self.logger.warning(f'⚠️  Found valid ${{BOARD_PATH}} in {component}.{key} but no board path provided')
                            else:
                                self.logger.warning(f'⚠️  BOARD_PATH invalid syntax: Expected ${{BOARD_PATH}}, got "{value}" in {component}.{key}')

            # Write updated idf_component.yml only if actual replacements were made
            if has_replacement:
                with open(idf_component_path, 'w', encoding='utf-8') as f:
                    yaml.dump(idf_component_content, f, default_flow_style=False, sort_keys=False)
                self.logger.info(f'   Successfully updated idf_component.yml with board path replacements')
            elif has_board_path_usage and not board_path:
                self.logger.warning('⚠️  BOARD_PATH found in dependencies but no board path provided')

            self.logger.info(f'   Created idf_component.yml: {idf_component_path}')
            # 4. Board source files are now referenced via SRC_DIRS in CMakeLists.txt
            # No need to copy files - they are referenced directly from board directory
            self.logger.debug(f'✅ Board source files will be compiled from: {board_path}')
            self.logger.info(f'✅ Generated files directly to components/gen_bmgr_codes completed successfully!')

            return True

        except Exception as e:
            self.logger.error(f'❌ Error setting up gen_bmgr_codes component: {e}')
            return False

def board_directory_from_path(generator, board_input: str) -> Optional[BoardDirectory]:
    """If ``board_input`` looks like a board directory on disk, return a BoardDirectory for it.

    Returns ``None`` if ``board_input`` does not resolve to a directory whose layout
    matches a board (i.e. ``_is_board_directory`` is False), so the caller can fall
    back to name / index lookup against a scanned board map.

    The ``source`` field is filled with ``'external'`` because direct-path inputs
    bypass the regular discovery channels and never appear in grouped listings.
    """
    candidates = [Path(board_input).expanduser()]
    if not candidates[0].is_absolute():
        project_dir = getattr(generator, 'project_dir', None)
        if project_dir:
            candidates.append(Path(project_dir) / candidates[0])

    seen: set = set()
    for candidate in candidates:
        abs_path = str(candidate.resolve())
        if abs_path in seen:
            continue
        seen.add(abs_path)
        if not os.path.isdir(abs_path):
            continue
        if not generator.config_generator._is_board_directory(abs_path):
            continue

        board_name: Optional[str] = None
        board_info_path = os.path.join(abs_path, 'board_info.yaml')
        if os.path.exists(board_info_path):
            try:
                with open(board_info_path, 'r', encoding='utf-8') as f:
                    board_yml = yaml.safe_load(f)
                    board_name = board_yml.get('board')
            except Exception:
                pass
        if not board_name:
            board_name = os.path.basename(os.path.normpath(abs_path))

        return BoardDirectory(
            name=board_name,
            path=abs_path,
            source='external',
            source_type='component',
            chip=_read_board_chip(abs_path),
        )
    return None


def _ambiguous_selector_message(selector: str, matches: List[Tuple[int, BoardDirectory]]) -> str:
    lines = [f'Board selector "{selector}" matches more than one board:']
    for idx, info in matches:
        lines.append(f'  [{idx}] {info.source}/{info.name} ({info.path})')
    lines.append('ℹ️  Select a board by index or pass the board directory path directly.')
    return '\n'.join(lines)


def resolve_board_name_or_index(
    board_input: str,
    all_boards: Dict[str, BoardDirectory],
    generator,
    board_customer_path: Optional[str] = None,
) -> Optional[BoardDirectory]:
    """Resolve a ``-b`` selector to a single :class:`BoardDirectory` record.

    For direct-path inputs the caller should prefer :func:`board_directory_from_path`
    so that the full board scan can be skipped; this function still handles paths
    for backwards compatibility and will register the discovered board into
    ``all_boards``.
    """
    info = board_directory_from_path(generator, board_input)
    if info is not None:
        all_boards[info.path] = info
        return info

    indexed = indexed_board_infos(all_boards)
    if board_input.isdigit():
        board_idx = int(board_input)
        if board_idx < 1 or board_idx > len(indexed):
            return None
        return indexed[board_idx - 1][1]

    if '/' in board_input:
        source, _, name = board_input.rpartition('/')
        default_source = registry_component_name(source) if '/' not in source else None
        matches = [
            (idx, info)
            for idx, info in indexed
            if info.name == name
            and (info.source == source or (info.source_type == 'component' and info.source == default_source))
        ]
        if not matches:
            return None
        if len(matches) > 1:
            raise AmbiguousBoardSelectorError(_ambiguous_selector_message(board_input, matches))
        return matches[0][1]

    return select_last_named_board(all_boards, board_input)

def main():
    """Main entry point with command line argument parsing and error handling"""
    print('ESP Board Manager - Configuration Generator')
    print('=' * 60)

    # Parse command line arguments
    parser = argparse.ArgumentParser(
        description='Board Manager Configuration Generator (Refactored)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    python gen_bmgr_config_codes.py                                   # Use sdkconfig and default boards (auto-sets CONFIG_IDF_TARGET)
    python gen_bmgr_config_codes.py esp_vocat_board_v1_0           # Specify board directly (auto-sets CONFIG_IDF_TARGET)
    python gen_bmgr_config_codes.py 1                                 # Specify board by index number
    python gen_bmgr_config_codes.py -b esp_vocat_board_v1_0        # Specify board using -b parameter (auto-sets CONFIG_IDF_TARGET)
    python gen_bmgr_config_codes.py -b 1                              # Specify board by index number using -b
    python gen_bmgr_config_codes.py 1 -c /custom/boards               # Specify board with custom boards directory
    python gen_bmgr_config_codes.py -b my_board -c /custom/boards     # Both -b and -c options
    python gen_bmgr_config_codes.py -b ./myboard                      # Specify board by relative path
    python gen_bmgr_config_codes.py -b /absolute/path/to/board        # Specify board by absolute path
    python gen_bmgr_config_codes.py --peripherals-only                # Only process peripherals
    python gen_bmgr_config_codes.py --devices-only                    # Only process devices
    python gen_bmgr_config_codes.py --kconfig-only                    # Generate Kconfig menu system (default enabled)
    python gen_bmgr_config_codes.py --log-level DEBUG                 # Set log level to DEBUG
    python gen_bmgr_config_codes.py -x                                # Clear generated files and reset configs
    python gen_bmgr_config_codes.py --clean                           # Clear generated files and reset configs (same as -x)
            """
    )

    parser.add_argument(
        'board',
        nargs='?',
        help=(
            'Board name, global index, source/board_name, or board directory path '
            '(bypasses sdkconfig reading)'
        )
    )

    parser.add_argument(
        '-b', '--board',
        dest='board_name',
        help=(
            'Board name, global index, source/board_name, or board directory path '
            '(bypasses sdkconfig reading, overrides positional argument)'
        )
    )

    parser.add_argument(
        '-c', '--customer-path',
        dest='board_customer_path',
        help=(
            'Path to customer boards directory or single board directory. '
            "Multiple paths may be given separated by ';' (later paths take "
            'priority for duplicate board names and auto-amend overlays). '
            'Use "NONE" to skip.'
        )
    )

    parser.add_argument(
        '--project-dir',
        dest='project_dir',
        help='Project root directory used to resolve relative paths and generated outputs'
    )

    parser.add_argument(
        '--peripherals-only',
        action='store_true',
        help='Only process peripherals (skip devices)'
    )

    parser.add_argument(
        '--devices-only',
        action='store_true',
        help='Only process devices (skip peripherals)'
    )

    parser.add_argument(
        '--kconfig-only',
        action='store_true',
        help='Only generate Kconfig menu without board switching (skips sdkconfig deletion and board code generation)'
    )

    parser.add_argument(
        '--skip-sdkconfig-check',
        dest='skip_sdkconfig_check',
        action='store_true',
        help='Skip CONFIG_IDF_TARGET check and board-manager ESP_BOARD_* sdkconfig consistency when sdkconfig is preserved',
    )

    parser.add_argument(
        '--skip-soc-capability-check',
        dest='skip_soc_capability_check',
        action='store_true',
        help='Skip parser-stage SoC capability validation for device/peripheral YAML',
    )

    parser.add_argument(
        '--list-boards', '-l',
        action='store_true',
        help=(
            'List available boards and exit. Optional positional FILTER matches chip, '
            'full source, the last source segment, or the compatibility word customer'
        )
    )

    parser.add_argument(
        '--log-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
        default='INFO',
        help='Set log level (default: INFO)'
    )

    parser.add_argument(
        '-x', '--clean',
        action='store_true',
        help='Clean generated .c and .h files, and reset CMakeLists.txt and idf_component.yml'
    )

    parser.add_argument(
        '-a', '--amend',
        dest='amend_dir',
        help=(
            'Path to an amend directory containing a board_amend.yaml manifest. '
            'The manifest declares an ordered list of fragments (YAML / C / directory) to '
            'apply on top of the selected board; later entries override earlier ones.'
        ),
    )

    parser.add_argument(
        '-w', '--writable',
        action='store_true',
        help='Generate writable board descriptor tables for runtime customization',
    )
    parser.add_argument(
        '--gen-defines',
        action='store_true',
        help='Generate gen_board_device_defines.h with compile-time device macros',
    )

    args = parser.parse_args()

    # Merge positional argument with -b parameter (priority: -b > positional).
    # Under -l the positional token is a list filter, not a board selection.
    list_filter = None
    if args.list_boards:
        list_filter = args.board
    elif args.board_name is None and args.board is not None:
        args.board_name = args.board

    # Set global log level first
    log_level_map = {
        'DEBUG': logging.DEBUG,
        'INFO': logging.INFO,
        'WARNING': logging.WARNING,
        'ERROR': logging.ERROR
    }
    from generators.utils.logger import set_global_log_level
    set_global_log_level(log_level_map[args.log_level])

    # Setup logging with global level
    setup_logger('board_config_generator')
    logger = get_logger('main')

    if not args.list_boards and args.board_name == '':
        logger.error('Board selection cannot be empty')
        sys.exit(1)

    project_dir = resolve_project_root_dir(
        explicit_project_dir=args.project_dir,
        start_dir=Path(os.getcwd()),
    )
    if args.project_dir:
        try:
            project_dir = ensure_existing_directory(project_dir, 'Project directory')
        except ValueError as e:
            print(f'❌ {e}')
            sys.exit(1)
    args.project_dir = project_dir

    if args.board_customer_path and args.board_customer_path != 'NONE':
        args.board_customer_path = resolve_customer_path_arg(args.board_customer_path, project_dir)

    # Create generator and run
    script_dir = Path(__file__).parent
    generator = BoardConfigGenerator(script_dir, project_dir=project_dir, amend_dir=args.amend_dir)

    # Handle clean option
    if args.clean:
        print('ESP Board Manager - Clean Generated Files')
        print('=' * 60)

        try:
            project_root = generator.resolve_project_dir()

            if not project_root:
                generator.logger.error('❌ Project root not found! Please run this command from a project directory.')
                sys.exit(1)

            success = generator.clear_generated_files(project_root)
            if not success:
                generator.logger.error('❌ Failed to clean generated files!')
                sys.exit(1)

            generator.logger.info('✅ Clean operation completed successfully!')
            return

        except Exception as e:
            generator.logger.error(f'Error cleaning generated files: {e}')
            import traceback
            traceback.print_exc()
            sys.exit(1)

    # Handle list-boards option
    if args.list_boards:
        print('GMF Board Manager - Board Listing')
        print('=' * 40)

        try:
            board_infos = generator.config_generator.scan_board_directories(args.board_customer_path)

            if board_infos:
                try:
                    header, lines = build_list_board_output(
                        board_infos,
                        list_filter,
                        generator.config_generator.get_project_root(),
                    )
                except UnknownBoardListFilterError as e:
                    generator.logger.error(str(e))
                    sys.exit(1)
                generator.logger.info(header)
                print()

                for line in lines:
                    if line:
                        generator.logger.info(line)
                    else:
                        print()
            else:
                generator.logger.warning('No boards found!')

            generator.logger.info('Board listing completed!')
            return

        except Exception as e:
            generator.logger.error(f'Error listing boards: {e}')
            import traceback
            traceback.print_exc()
            sys.exit(1)

    # Resolve board name from name or index.
    # Fast path: if board_name looks like a directory on disk, build a one-entry
    # board map directly and skip the full discovery scan.
    cached_boards = None
    if args.board_name:
        direct_info = board_directory_from_path(generator, args.board_name)
        if direct_info is not None:
            cached_boards = {direct_info.path: direct_info}
            args.board_name = direct_info.name
            generator.selected_board_info = direct_info
            generator.logger.info(f'ℹ️  Resolved board: {direct_info.name}')
        else:
            cached_boards = generator.config_generator.scan_board_directories(
                args.board_customer_path, use_board_targets=not args.board_name.isdigit(),
            )
            try:
                resolved_board = resolve_board_name_or_index(
                    args.board_name, cached_boards, generator, args.board_customer_path
                )
            except AmbiguousBoardSelectorError as exc:
                generator.logger.error(str(exc))
                sys.exit(1)
            if resolved_board is None:
                if args.board_name.isdigit():
                    generator.logger.error(f'❌ Board index {args.board_name} is out of range (1-{len(cached_boards)})')
                else:
                    generator.logger.error(f'❌ Board "{args.board_name}" not found')
                    generator.logger.info(
                        f'Available boards: {sorted({info.name for info in cached_boards.values()})}'
                    )
                sys.exit(1)
            args.board_name = resolved_board.name
            generator.selected_board_info = resolved_board
            generator.logger.info(f'ℹ️  Resolved board: {resolved_board.name}')

    try:
        success = generator.run(args, cached_boards=cached_boards)
        if not success:
            generator.logger.error('❌ Configuration generation failed!')
            sys.exit(1)
        generator.logger.info('✅ GMF Board Manager setup completed successfully!')
    except KeyboardInterrupt:
        generator.logger.info('Operation cancelled by user')
        print('⚠️  Operation cancelled by user')
        sys.exit(1)
    except ValueError as e:
        # Surface the friendly one-liner first; print the full traceback only
        # under --log-level DEBUG so users running into parser/value errors
        # (e.g. ``int('20*800')`` from a malformed amend YAML) can locate the
        # exact frame without being drowned in stack noise by default.
        print(f'❌ {e}')
        if args.log_level == 'DEBUG':
            import traceback
            traceback.print_exc()
        sys.exit(1)
    except Exception as e:
        generator.logger.error(f'Unexpected error: {e}')
        print(f'❌ Unexpected error: {e}')
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == '__main__':
    main()
