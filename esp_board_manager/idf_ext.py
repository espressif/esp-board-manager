#!/usr/bin/env python3
"""
# SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.
"""

"""
ESP Board Manager IDF Action Extension

This module provides IDF action integration for the ESP Board Manager configuration generator.
It converts the standalone gen_bmgr_config_codes.py script into an IDF action accessible via:
    idf.py bmgr [options]
    idf.py gen-bmgr-config [options]   # legacy compatibility entry

This extension is automatically discovered by ESP-IDF v6.0+ when placed as 'idf_ext.py' in a component
directory. The extension will be loaded after project configuration with 'idf.py reconfigure' or 'idf.py build'.
"""

import json
import os
import sys
import click
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union
import logging

# Add current directory to path for imports
current_dir = Path(__file__).parent
sys.path.insert(0, str(current_dir))

from gen_bmgr_config_codes import BoardConfigGenerator, board_directory_from_path, resolve_board_name_or_index
from generators.config_generator import (
    AmbiguousBoardSelectorError,
    BoardDirectory,
    UnknownBoardListFilterError,
    build_list_board_output,
)
from generators.utils.file_utils import (
    ensure_existing_directory,
    normalize_project_dir,
    resolve_customer_path_arg,
)
from generators.utils.yaml_utils import BoardConfigYamlError, load_board_yaml_file
from generators.sdkconfig_manager import (
    SDKConfigManager,
    build_target_mismatch_message,
    cached_idf_target,
    cached_sdkconfig_defaults,
    defaults_cache_state,
    expand_sdkconfig_defaults,
    resolve_sdkconfig_defaults,
)
from create_new_board import BoardCreator
import re

try:
    from idf_py_actions.errors import FatalError
except Exception:
    class FatalError(RuntimeError):
        """Fallback error type when idf_py_actions is unavailable."""
        pass


def _env_flag_true(var_name: str) -> bool:
    value = os.environ.get(var_name, '')
    return value.strip().lower() in {'1', 'true', 'yes', 'on'}


# idf.py subcommands that should not run global board-manager preflight (inject / sdkconfig warn).
_GLOBAL_CALLBACK_SKIP_TASKS = frozenset({
    'help',
    'list-targets',
    'python-clean',
    'fullclean',
    'clean',
    'docs',
    'erase-flash',
    'dfu-list',
    'gen-bmgr-config',
    'bmgr',
})

_BUILD_TARGET_SKIP_TASKS = _GLOBAL_CALLBACK_SKIP_TASKS | {
    'monitor', 'openocd', 'gdb', 'gdbgui', 'gdbtui', 'coredump-info', 'coredump-debug',
    'size', 'size-components', 'size-files', 'efuse-summary',
}


def _validate_mixed_bmgr_tasks(task_names: Tuple[str, ...]) -> None:
    """Disallow ``idf.py bmgr ... gen-bmgr-config`` (or reverse) in one invocation."""
    if 'gen-bmgr-config' in task_names and 'bmgr' in task_names:
        raise FatalError(
            '[Board Manager] Do not mix legacy and new command styles in one invocation. '
            'Use either "idf.py gen-bmgr-config -b <board>" or "idf.py bmgr -b <board>".'
        )


def _task_names(task) -> Set[str]:
    return {task.name, *(getattr(task, 'aliases', None) or [])}


def _global_callback_needs_config(tasks) -> bool:
    return any(_GLOBAL_CALLBACK_SKIP_TASKS.isdisjoint(_task_names(task)) for task in tasks)


def _needs_build_target_check(tasks) -> bool:
    """Only a cleanup before the first build/configure action makes the old target irrelevant."""
    for task in tasks:
        names = _task_names(task)
        if names & {'fullclean', 'set-target'}:
            return False
        if _BUILD_TARGET_SKIP_TASKS.isdisjoint(names):
            return True
    return False


_GLOBAL_CALLBACK_RUN_KEYS: Set[Tuple[str, str, Tuple[str, ...]]] = set()


def _is_placeholder_bmgr_action(action: Any) -> bool:
    if not isinstance(action, dict):
        return False
    callback = action.get('callback')
    if callback is None:
        return False
    callback_name = getattr(callback, '__name__', '')
    callback_module = getattr(callback, '__module__', '') or ''
    return (
        callback_name == '_placeholder_bmgr_callback'
        or callback_module == 'bmgr_placeholder_ext'
        or callback_module.endswith('.bmgr_placeholder_ext')
    )


def _base_actions_have_bmgr(base_actions: Dict) -> bool:
    actions = base_actions.get('actions', {}) if isinstance(base_actions, dict) else {}
    if not isinstance(actions, dict):
        return False

    bmgr_names = {'bmgr', 'gen-bmgr-config'}
    for name, action in actions.items():
        if _is_placeholder_bmgr_action(action):
            continue
        if name in bmgr_names:
            return True
        if isinstance(action, dict) and (bmgr_names & set(action.get('aliases', []))):
            return True
    return False


@dataclass
class BmgrCommandArgs:
    list_boards: bool
    board_name: Optional[str]
    board_customer_path: Optional[str]
    amend_dir: Optional[str]
    peripherals_only: bool
    devices_only: bool
    kconfig_only: bool
    writable: bool
    skip_sdkconfig_check: bool
    skip_soc_capability_check: bool
    log_level: str
    clean: bool
    new_board: Optional[str]
    list_filter: Optional[str] = None
    gen_defines: bool = False
    build_dir: Optional[str] = None
    explicit_sdkconfig_defaults: Optional[str] = None
    idf_target: Optional[str] = None


BMGR_OPTIONS_REQUIRING_VALUE = frozenset({
    '-b',
    '--board',
    '-c',
    '--customer-path',
    '-a',
    '--amend',
    '-n',
    '--new-board',
    '--log-level',
})


def _resolve_project_dir(global_args, fallback_project_path: str) -> str:
    if isinstance(global_args, dict):
        try:
            project_dir = ensure_existing_directory(global_args.get('project_dir'), 'Project directory')
        except ValueError as e:
            raise FatalError(f'[Board Manager] {e}')
        if project_dir:
            return project_dir
    try:
        fallback_project_dir = ensure_existing_directory(fallback_project_path, 'Project directory')
    except ValueError as e:
        raise FatalError(f'[Board Manager] {e}')
    if fallback_project_dir:
        return fallback_project_dir
    return normalize_project_dir(os.getcwd()) or os.getcwd()


def _find_positional_argument_after_command(argv: List[str], command_name: str) -> Optional[str]:
    command_seen = False
    skip_next = False

    for token in argv[1:]:
        if not command_seen:
            if token == command_name:
                command_seen = True
            continue

        if skip_next:
            skip_next = False
            continue

        if token in BMGR_OPTIONS_REQUIRING_VALUE:
            skip_next = True
            continue

        if any(token.startswith(f'{opt}=') for opt in BMGR_OPTIONS_REQUIRING_VALUE if opt.startswith('--')):
            continue

        if token.startswith('-'):
            continue

        return token

    return None


def _parse_bmgr_defaults_symbols(
    defaults_path: Union[str, Path, Sequence[Union[str, Path]]],
) -> Tuple[Optional[str], Set[str], Set[str], Dict[str, Set[str]]]:
    """Parse expected board-manager symbols from ordered board defaults."""
    return SDKConfigManager.parse_bmgr_defaults_symbols(defaults_path)


def _generated_board_name(generated_defaults: Path) -> Optional[str]:
    try:
        metadata = load_board_yaml_file(generated_defaults.with_name('gen_board_metadata.yaml'))
        board = metadata.get('board')
    except (OSError, BoardConfigYamlError):
        board = None
    if not board:
        # Older generated components record the original spelling in board_manager.defaults.
        board, _, _, _ = SDKConfigManager.parse_bmgr_defaults_symbols(generated_defaults)
    return board


def _project_board_defaults(project_dir: Path, generated_defaults: Path) -> Optional[str]:
    """Find the project defaults named for the board selected at generation time."""
    board = _generated_board_name(generated_defaults)
    path = SDKConfigManager.resolve_project_board_defaults_path(project_dir, board)
    return str(path) if path is not None else None


def _cache_entry_index(entries: Sequence[str], name: str) -> Optional[int]:
    """The last -D assignment wins, including an explicit empty value."""
    for i in reversed(range(len(entries))):
        if re.match(rf'^{name}(?::[A-Za-z]+)?=', entries[i]):
            return i
    return None


def _idf_target_cache_entry(entries: Sequence[str]) -> Optional[str]:
    index = _cache_entry_index(entries, 'IDF_TARGET')
    return entries[index].partition('=')[2] if index is not None else None


def _remember_cached_defaults(ctx, build_dir: Path, merged: str, explicit: str, automatic_board: str) -> None:
    # Record which paths came from -D after CMake has created its build directory.
    def save() -> None:
        if cached_sdkconfig_defaults(build_dir) == merged:
            state_file = build_dir / 'config' / 'bmgr_defaults.json'
            if state_file.parent.is_dir():
                state = {'merged': merged, 'explicit': explicit, 'automatic_board': automatic_board}
                with NamedTemporaryFile(mode='w', encoding='utf-8', dir=state_file.parent, delete=False) as tmp:
                    json.dump(state, tmp)
                Path(tmp.name).replace(state_file)

    if ctx is not None:
        ctx.call_on_close(save)


def _configure_sdkconfig_defaults(ctx, args, project_dir: Path, generated: Path, sdkconfig_exists: bool) -> List[str]:
    """Use the same defaults for first configure and subsequent consistency checks."""
    build_dir = Path(args.get('build_dir') or project_dir / 'build')
    cache_entries = args.get('define_cache_entry', [])
    defaults_index = _cache_entry_index(cache_entries, 'SDKCONFIG_DEFAULTS')
    cli = cache_entries[defaults_index].partition('=')[2] if defaults_index is not None else None
    cached = cached_sdkconfig_defaults(build_dir)
    state = defaults_cache_state(build_dir, cached)
    defaults = resolve_sdkconfig_defaults(
        project_dir, generated, _project_board_defaults(project_dir, generated),
        explicit=cli, cached=cached, state=state,
    )
    if sdkconfig_exists:
        # CMake checks that all cached paths exist even when the sdkconfig is already saved.
        previous_board = state.get('automatic_board')
        if defaults_index is None and previous_board and not Path(previous_board).is_file():
            remaining = ';'.join(path for path in cached.split(';') if path != previous_board)
            cache_entries.append(f'SDKCONFIG_DEFAULTS={remaining}')
            _remember_cached_defaults(ctx, build_dir, remaining, state['explicit'], '')
        elif state and cli is not None:
            _remember_cached_defaults(ctx, build_dir, cli, cli, '')
        return defaults.paths

    merged = ';'.join(defaults.paths)
    os.environ['SDKCONFIG_DEFAULTS'] = merged
    if defaults_index is not None:
        key = cache_entries[defaults_index].partition('=')[0]
        cache_entries[defaults_index] = f'{key}={merged}'
    elif defaults.explicit is not None:
        cache_entries.append(f'SDKCONFIG_DEFAULTS={merged}')
    if defaults.explicit is not None:
        _remember_cached_defaults(ctx, build_dir, merged, defaults.explicit, defaults.automatic_board)
    print(f'[Board Manager] SDKCONFIG_DEFAULTS set to: {merged}')
    return defaults.paths


def _print_board_defaults_precedence_hint() -> None:
    print(
        '[Board Manager] board_manager.defaults has higher priority than the project '
        'sdkconfig.defaults.'
    )
    print(
        '[Board Manager] If a configuration does not take effect, inspect: '
        'components/gen_bmgr_codes/board_manager.defaults'
    )


def action_extensions(base_actions: Dict, project_path: str) -> Dict:
    """
    IDF action extension entry point.

    Args:
        base_actions: Dictionary with actions already available for idf.py
        project_path: Working directory, may be defaulted to os.getcwd()

    Returns:
        Dictionary with action extensions for ESP Board Manager
    """
    if _base_actions_have_bmgr(base_actions):
        return {
            'version': '1',
            'global_action_callbacks': [],
            'actions': {},
        }

    board_name_cache: Dict[str, Set[str]] = {}

    def _collect_known_board_names(project_dir: str) -> Set[str]:
        cache_key = os.path.abspath(project_dir)
        if cache_key in board_name_cache:
            return board_name_cache[cache_key]

        try:
            from generators import get_config_generator
            cfg_gen = get_config_generator()(current_dir, project_dir=project_dir)
            all_boards = cfg_gen.scan_board_directories()
            board_names = {info.name for info in all_boards.values()}
        except Exception:
            board_names = set()

        board_name_cache[cache_key] = board_names
        return board_names

    def _get_positional_board_candidate(task_name: Optional[str], project_dir: str) -> Optional[str]:
        if not task_name:
            return None
        if task_name.isdigit():
            return task_name
        if task_name in _collect_known_board_names(project_dir):
            return task_name
        if re.match(r'^[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+$', task_name):
            return task_name
        return None

    def board_manager_global_callback(ctx, global_args, tasks):
        """Check the build target before injecting defaults or checking an existing sdkconfig."""
        task_names = tuple(t.name for t in tasks)
        _validate_mixed_bmgr_tasks(task_names)
        if not _global_callback_needs_config(tasks):
            return
        proj_dir = _resolve_project_dir(global_args, project_path)
        build_dir = Path(global_args.get('build_dir') or (Path(proj_dir) / 'build'))
        run_key = (os.path.abspath(proj_dir), os.path.abspath(build_dir), task_names)
        if run_key in _GLOBAL_CALLBACK_RUN_KEYS:
            return

        print(f"[Board Manager] Running global callback for tasks: {', '.join(t.name for t in tasks)}")
        patch_file = os.path.join(proj_dir, 'components', 'gen_bmgr_codes', 'board_manager.defaults')
        if not os.path.exists(patch_file):
            return

        if _needs_build_target_check(tasks):
            cached_target = cached_idf_target(build_dir)
            board_target = SDKConfigManager.normalize_idf_target_string(
                SDKConfigManager.parse_idf_target_from_defaults_file(patch_file)
            )
            if cached_target and board_target and cached_target != board_target:
                message = build_target_mismatch_message(
                    Path(proj_dir), build_dir, cached_target, _generated_board_name(Path(patch_file)), board_target,
                )
                raise FatalError(f'[Board Manager] {message}')

        _GLOBAL_CALLBACK_RUN_KEYS.add(run_key)
        _print_board_defaults_precedence_hint()

        sdk_file = os.path.join(proj_dir, 'sdkconfig')
        sdkconfig_exists = os.path.exists(sdk_file)
        defaults_paths = _configure_sdkconfig_defaults(
            ctx, global_args, Path(proj_dir), Path(patch_file), sdkconfig_exists,
        )
        if sdkconfig_exists:
            if _env_flag_true('ESP_BOARD_MANAGER_SKIP_SDKCONFIG_CHECK'):
                print('[Board Manager] sdkconfig consistency check skipped by ESP_BOARD_MANAGER_SKIP_SDKCONFIG_CHECK')
                return

            print('[Board Manager] Checking sdkconfig consistency before action execution...')
            idf_target = (
                os.environ.get('IDF_TARGET')
                or _idf_target_cache_entry(global_args.get('define_cache_entry') or [])
                or SDKConfigManager.parse_idf_target_from_sdkconfig_file(sdk_file)
                or SDKConfigManager.parse_idf_target_from_defaults_file(patch_file)
            )
            selected_board, device_types, peripheral_types, device_subtypes = _parse_bmgr_defaults_symbols(
                expand_sdkconfig_defaults(defaults_paths, idf_target)
            )
            if not selected_board:
                print('[Board Manager] Warning: failed to parse selected board from board_manager.defaults.')
                print(
                    '[Board Manager] Please run: idf.py bmgr -b <board> '
                    '(legacy: idf.py gen-bmgr-config -b <board>) to refresh board metadata.'
                )
                return

            sdkconfig_manager = SDKConfigManager(current_dir, project_dir=proj_dir)
            check_result = sdkconfig_manager.ensure_sdkconfig_consistency(
                sdkconfig_path=sdk_file,
                selected_board=selected_board,
                device_types=device_types,
                peripheral_types=peripheral_types,
                device_subtypes=device_subtypes,
                auto_fix=False,
                project_path=proj_dir,
            )
            if not check_result.get('ok', False):
                issues = check_result.get('issues', [])
                print(f'[Board Manager] Detected {len(issues)} sdkconfig inconsistency issue(s):')
                for issue in issues:
                    print(f'[Board Manager]   - {issue}')
                print(
                    f'[Board Manager] Please run: idf.py bmgr -b {selected_board} '
                    f'(legacy: idf.py gen-bmgr-config -b {selected_board})'
                )
                print(
                    '[Board Manager] Or temporarily bypass this check with: '
                    'ESP_BOARD_MANAGER_SKIP_SDKCONFIG_CHECK=1 idf.py <action>'
                )
                print('[Board Manager] Warning: sdkconfig consistency check failed. Build continues without auto-fix in callback.')
            return

    def _build_bmgr_command_args(kwargs) -> BmgrCommandArgs:
        return BmgrCommandArgs(
            list_boards=kwargs.get('list_boards', False),
            board_name=kwargs.get('board'),
            board_customer_path=kwargs.get('customer_path'),
            amend_dir=kwargs.get('amend', None),
            peripherals_only=kwargs.get('peripherals_only', False),
            devices_only=kwargs.get('devices_only', False),
            kconfig_only=kwargs.get('kconfig_only', False),
            writable=kwargs.get('writable', False),
            gen_defines=kwargs.get('gen_defines', False),
            skip_sdkconfig_check=kwargs.get('skip_sdkconfig_check', False),
            skip_soc_capability_check=kwargs.get('skip_soc_capability_check', False),
            log_level=kwargs.get('log_level', 'INFO'),
            clean=kwargs.get('clean', False),
            new_board=kwargs.get('new_board'),
            list_filter=kwargs.get('list_filter'),
        )

    def _set_bmgr_log_level(log_level: str) -> None:
        log_level_map = {
            'DEBUG': logging.DEBUG,
            'INFO': logging.INFO,
            'WARNING': logging.WARNING,
            'ERROR': logging.ERROR
        }
        from generators.utils.logger import set_global_log_level
        set_global_log_level(log_level_map[log_level])

    def _resolve_command_project_dir(args) -> str:
        if hasattr(args, 'project_dir') and args.project_dir:
            try:
                project_dir = ensure_existing_directory(args.project_dir, 'Project directory')
            except ValueError as e:
                raise FatalError(f'[Board Manager] {e}')
            print(f'ℹ️  Using user-specified project directory: {project_dir}')
            return project_dir
        try:
            normalized_project_path = ensure_existing_directory(project_path, 'Project directory')
        except ValueError as e:
            raise FatalError(f'[Board Manager] {e}')
        if normalized_project_path:
            project_dir = normalized_project_path
            print(f'ℹ️  Using IDF-detected project directory: {project_dir}')
            return project_dir
        project_dir = normalize_project_dir(os.getcwd()) or os.getcwd()
        print(f'ℹ️  Using current working directory: {project_dir}')
        return project_dir

    def _validate_board_name(board_name: str) -> None:
        if not re.match(r'^[a-z0-9_]+$', board_name):
            raise ValueError(
                f'Invalid board name: {board_name}\n'
                'Board name must contain only lowercase letters, numbers, and underscores'
            )

    def _ensure_directory(path_obj: Path, create_message: str) -> None:
        if not path_obj.exists():
            path_obj.mkdir(parents=True, exist_ok=True)
            print(f'ℹ️  {create_message}: {path_obj}')
            return
        if not path_obj.is_dir():
            raise ValueError(f'Create path is not a directory: {path_obj}')

    def _resolve_new_board_target(new_board_arg: str, project_dir: str) -> Tuple[str, Path]:
        input_path = Path(new_board_arg).expanduser()
        project_root = Path(project_dir)
        if input_path.parent != Path('.'):
            board_name = input_path.name
            create_path = input_path.parent if input_path.is_absolute() else (project_root / input_path.parent)
        else:
            board_name = new_board_arg
            create_path = project_root / 'components'
        _validate_board_name(board_name)
        return board_name, create_path.resolve()

    def _run_new_board_command(script_dir: Path, new_board_arg: str, project_dir: str) -> None:
        print('ESP Board Manager - Create New Board')
        print('=' * 60)

        board_name, create_path = _resolve_new_board_target(new_board_arg, project_dir)
        default_components_dir = (Path(project_dir) / 'components').resolve()
        create_message = 'Created components directory' if create_path == default_components_dir else 'Created directory'
        _ensure_directory(create_path, create_message)

        print(f'ℹ️  Creating board "{board_name}"')
        print(f'ℹ️  Creating in directory: {create_path}')

        creator = BoardCreator(script_dir)
        success = creator.run(board_name, create_path, new_board_arg)
        if not success:
            raise RuntimeError('Board creation failed!')

    def _run_clean_command(generator: BoardConfigGenerator, project_dir: str) -> None:
        print('ESP Board Manager - Clean Generated Files')
        print('=' * 60)

        project_root = normalize_project_dir(project_dir)

        if not project_root:
            raise ValueError('Project root not found! Please run this command from a project directory.')

        if not generator.clear_generated_files(project_root):
            raise RuntimeError('Failed to clean generated files!')

        print('✅ Clean operation completed successfully!')

    def _print_grouped_boards(
        generator: BoardConfigGenerator,
        customer_path: Optional[str],
        list_filter: Optional[str] = None,
        *,
        idf_target: Optional[str] = None,
    ) -> None:
        board_infos = generator.config_generator.scan_board_directories(
            customer_path, idf_target=idf_target,
        )
        if not board_infos:
            print('⚠️  No boards found!')
            return

        try:
            header, lines = build_list_board_output(
                board_infos,
                list_filter,
                generator.config_generator.get_project_root(),
            )
        except UnknownBoardListFilterError as e:
            raise FatalError(str(e))

        print(f'✅ {header}')
        print()

        for line in lines:
            print(f'ℹ️  {line}' if line and not line.startswith(' ') else line)

    def _run_list_boards_command(generator: BoardConfigGenerator, command_args: BmgrCommandArgs) -> None:
        print('ESP Board Manager - Board Listing')
        print('=' * 40)

        _print_grouped_boards(
            generator, command_args.board_customer_path, command_args.list_filter, idf_target=command_args.idf_target,
        )
        print('✅ Board listing completed!')

    def _resolve_requested_board(generator: BoardConfigGenerator, command_args: BmgrCommandArgs) -> Optional[Dict[str, 'BoardDirectory']]:
        if not command_args.board_name:
            return None

        # Fast path: direct board directory path bypasses the full scan.
        direct_info = board_directory_from_path(generator, command_args.board_name)
        if direct_info is not None:
            command_args.board_name = direct_info.name
            generator.selected_board_info = direct_info
            print(f'ℹ️  Resolved board: {direct_info.name}')
            return {direct_info.path: direct_info}

        all_boards = generator.config_generator.scan_board_directories(
            command_args.board_customer_path, idf_target=command_args.idf_target,
            use_board_targets=not command_args.board_name.isdigit(),
        )
        try:
            resolved_board = resolve_board_name_or_index(
                command_args.board_name,
                all_boards,
                generator,
                command_args.board_customer_path,
            )
        except AmbiguousBoardSelectorError as exc:
            raise ValueError(str(exc))
        if resolved_board is None:
            if command_args.board_name.isdigit():
                raise ValueError(f'Board index {command_args.board_name} is out of range (1-{len(all_boards)})')
            available = sorted({info.name for info in all_boards.values()})
            raise ValueError(f'Board "{command_args.board_name}" not found\nAvailable boards: {available}')

        command_args.board_name = resolved_board.name
        generator.selected_board_info = resolved_board
        print(f'ℹ️  Resolved board: {resolved_board.name}')
        return all_boards

    def _run_generator_command(generator: BoardConfigGenerator, command_args: BmgrCommandArgs, project_dir: str) -> None:
        cached_boards = _resolve_requested_board(generator, command_args)

        if project_dir and project_dir != os.getcwd():
            original_cwd = os.getcwd()
            try:
                os.chdir(project_dir)
                print(f'ℹ️  Changed working directory to: {project_dir}')
                success = generator.run(command_args, cached_boards=cached_boards)
            finally:
                os.chdir(original_cwd)
                print(f'ℹ️  Restored working directory to: {original_cwd}')
        else:
            success = generator.run(command_args, cached_boards=cached_boards)

        if not success:
            raise RuntimeError('ESP Board Manager configuration generation failed!')

        print('✅ ESP Board Manager configuration generation completed successfully!')

        # ``bmgr`` is excluded from the global callback, so report the same
        # defaults precedence and shadowing diagnostics directly on ``-b``.
        patch_file = os.path.join(
            project_dir, 'components', 'gen_bmgr_codes', 'board_manager.defaults'
        )
        if os.path.exists(patch_file):
            _print_board_defaults_precedence_hint()

    def _run_bmgr_gen(target_name: str, ctx, args, **kwargs) -> None:
        """
        Shared callback implementation for board-manager generation commands.

        Args:
            target_name: Name of the target/action
            ctx: Click context
            args: PropertyDict with global arguments
            **kwargs: Command arguments from Click
        """
        command_args = _build_bmgr_command_args(kwargs)

        # If no substantive action is specified, print this subcommand's help (aligned with esp-gmf idf_ext).
        action_args = [
            command_args.list_boards,
            command_args.board_name,
            command_args.new_board,
            command_args.clean,
            command_args.kconfig_only,
            command_args.peripherals_only,
            command_args.devices_only,
        ]
        if not any(action_args):
            try:
                cmd = ctx.command.get_command(ctx, target_name)
                if cmd:
                    with click.Context(cmd, info_name=target_name, parent=ctx) as cmd_ctx:
                        print(cmd.get_help(cmd_ctx))
                    sys.exit(0)
            except Exception as e:
                logging.debug('Failed to get subcommand help for %s: %s', target_name, e)
            if ctx is not None:
                print(ctx.get_help())
            sys.exit(0)

        _set_bmgr_log_level(command_args.log_level)
        project_dir = _resolve_command_project_dir(args)
        command_args.board_customer_path = resolve_customer_path_arg(command_args.board_customer_path, project_dir)

        # Create generator and run
        script_dir = current_dir
        generator = BoardConfigGenerator(
            script_dir,
            project_dir=project_dir,
            amend_dir=command_args.amend_dir,
        )
        entries = getattr(args, 'define_cache_entry', None) or []
        command_args.idf_target = _idf_target_cache_entry(entries)

        try:
            if command_args.new_board:
                _run_new_board_command(script_dir, command_args.new_board, project_dir)
                return
            if command_args.clean:
                _run_clean_command(generator, project_dir)
                return
            if command_args.list_boards:
                _run_list_boards_command(generator, command_args)
                return

            command_args.build_dir = getattr(args, 'build_dir', None)
            index = _cache_entry_index(entries, 'SDKCONFIG_DEFAULTS')
            if index is not None:
                command_args.explicit_sdkconfig_defaults = entries[index].partition('=')[2]
            _run_generator_command(generator, command_args, project_dir)
        except KeyboardInterrupt:
            print('⚠️  Operation cancelled by user')
            sys.exit(1)
        except ValueError as e:
            print(f'❌ {e}')
            sys.exit(1)
        except RuntimeError as e:
            print(f'❌ {e}')
            sys.exit(1)
        except Exception as e:
            print(f'❌ Unexpected error: {e}')
            import traceback
            traceback.print_exc()
            sys.exit(1)

    def esp_bmgr_command_callback(target_name: str, ctx, args, **kwargs) -> None:
        """Shared entry for ``bmgr`` and ``gen-bmgr-config`` (only ``target_name`` differs for help / argv scan)."""
        project_dir = _resolve_project_dir({}, getattr(args, 'project_dir', project_path if project_path else os.getcwd()))
        list_boards = bool(kwargs.get('list_boards'))
        positional_token = _find_positional_argument_after_command(list(sys.argv), target_name)
        list_filter = kwargs.get('list_filter')
        if list_boards:
            if not list_filter:
                list_filter = positional_token
            kwargs['list_filter'] = list_filter
        else:
            positional_board = _get_positional_board_candidate(positional_token, project_dir)
            if kwargs.get('board') is None and positional_board is not None:
                raise FatalError(
                    f'[Board Manager] Board value "{positional_board}" was passed as a positional argument. '
                    'Use "idf.py bmgr -b <board>" or "idf.py gen-bmgr-config -b <board>".'
                )
            if kwargs.get('list_filter'):
                raise FatalError(
                    f'[Board Manager] Unexpected positional argument "{kwargs["list_filter"]}". '
                    'Use --list-boards <filter> to filter boards; run other idf.py actions separately.'
                )
        _run_bmgr_gen(target_name, ctx, args, **kwargs)

    # Define command options
    gen_bmgr_config_options = [
        {
            'names': ['-l', '--list-boards'],
            'help': (
                'List boards and exit. Optional FILTER matches chip, full source, '
                'the last source segment, or the compatibility word customer'
            ),
            'is_flag': True,
        },
        {
            'names': ['-b', '--board'],
            'help': (
                'Board name, global index, source/board_name, or board directory path '
                '(absolute or relative)'
            ),
            'type': str,
        },
        {
            'names': ['-c', '--customer-path'],
            'help': (
                "Custom boards path(s), ';'-separated; later paths win for duplicate board names "
                '(leave unset to skip)'
            ),
            'type': str,
        },
        {
            'names': ['-a', '--amend'],
            'help': (
                'Path to an amend directory containing a board_amend.yaml manifest. '
                'The manifest declares an ordered list of fragments (YAML / C / directory) to '
                'apply on top of the selected board; later entries override earlier ones.'
            ),
            'type': str,
        },
        {
            'names': ['-x', '--clean'],
            'help': 'Clean generated .c and .h files, and reset CMakeLists.txt and idf_component.yml',
            'is_flag': True,
        },
        {
            'names': ['-n', '--new-board'],
            'help': 'Create a new board with specified name or path (e.g., "xxx_board" or "xxx_path/xxx_board")',
            'type': str,
        },
        {
            'names': ['--peripherals-only'],
            'help': 'Only process peripherals (skip devices)',
            'is_flag': True,
        },
        {
            'names': ['--devices-only'],
            'help': 'Only process devices (skip peripherals)',
            'is_flag': True,
        },
        {
            'names': ['--kconfig-only'],
            'help': 'Only generate Kconfig menu without board switching (skips sdkconfig deletion and board code generation)',
            'is_flag': True,
        },
        {
            'names': ['-w', '--writable'],
            'help': 'Generate writable descriptor tables for C-defined runtime nodes',
            'is_flag': True,
        },
        {
            'names': ['--gen-defines'],
            'help': 'Generate gen_board_device_defines.h with compile-time device macros',
            'is_flag': True,
        },
        {
            'names': ['--skip-sdkconfig-check'],
            'help': (
                'Skip CONFIG_IDF_TARGET and ESP_BOARD_* sdkconfig preflight warnings in idf_ext '
                '(generator step may still enforce its own rules)'
            ),
            'is_flag': True,
        },
        {
            'names': ['--skip-soc-capability-check'],
            'help': 'Skip parser-stage SoC capability validation for device/peripheral YAML.',
            'is_flag': True,
        },
        {
            'names': ['--log-level'],
            'help': 'Set the log level (DEBUG, INFO, WARNING, ERROR)',
            'type': str,
            'default': 'INFO',
        },
    ]

    gen_bmgr_config_arguments = [
        {
            'names': ['list_filter'],
            'required': False,
        }
    ]

    # Define the actions
    esp_actions = {
        'version': '1',
        'global_action_callbacks': [
            board_manager_global_callback,
        ],
        'actions': {
            'bmgr': {
                'callback': esp_bmgr_command_callback,
                'options': gen_bmgr_config_options,
                'arguments': gen_bmgr_config_arguments,
                'short_help': 'Run ESP Board Manager',
                'help': """Run ESP Board Manager.

Usage:
    idf.py bmgr -b <board_name>                   # Specify board by name

    idf.py bmgr -b <board_index>                  # Specify board by index number

    idf.py bmgr -l                                # List all available boards

    idf.py bmgr -l esp32s3                        # List boards for one chip

    idf.py bmgr -l esp_boards                     # List boards from one component

    idf.py bmgr -x                                # Clean generated files created by Board Manager

    idf.py bmgr -n xxx_board                      # Create a new board in components directory

Notes:When using idf.py, use -b to select a board (name, index, source/board_name,
or board directory path). Under -l, an optional positional FILTER matches chip,
source, or customer and is not a board selection.
For positional board selection, run the script directly:
    python gen_bmgr_config_codes.py <board>

For more examples, see the README.md file.""",
            },
            'gen-bmgr-config': {
                'callback': esp_bmgr_command_callback,
                'options': gen_bmgr_config_options,
                'arguments': gen_bmgr_config_arguments,
                'short_help': 'Generate ESP Board Manager configuration files',
                'help': """Generate ESP Board Manager configuration files for board peripherals and devices.

This command generates C configuration files based on YAML configuration files in the board directories.
It can process peripherals, devices, generate Kconfig menus, and update SDK configuration automatically.

Usage:
    idf.py gen-bmgr-config -b <board_name>        # Specify board by name

    idf.py gen-bmgr-config -b <board_index>       # Specify board by index number

    idf.py gen-bmgr-config -l                     # List all available boards

    idf.py gen-bmgr-config -l esp32s3             # List boards for one chip

    idf.py gen-bmgr-config -l esp_boards          # List boards from one component

    idf.py gen-bmgr-config -x                     # Clean generated files created by gen-bmgr-config

    idf.py gen-bmgr-config -n xxx_board           # Create a new board in components directory

Note: When using idf.py, use -b to select a board (name, index, source/board_name,
or board directory path). Under -l, an optional positional FILTER matches chip,
source, or customer and is not a board selection.
For positional board selection, run the script directly:
    python gen_bmgr_config_codes.py <board>

For more examples, see the README.md file.""",
            },
        }
    }

    return esp_actions
