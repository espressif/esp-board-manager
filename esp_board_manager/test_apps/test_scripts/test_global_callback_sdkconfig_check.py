"""
Tests for sdkconfig consistency checking in board_manager_global_callback.
"""

import logging
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import click
import pytest



class _Task:
    def __init__(self, name, aliases=None):
        self.name = name
        self.aliases = aliases or []


def _make_project(tmp_path: Path, with_sdkconfig: bool = True, board_name: str = 'test_board') -> Path:
    proj = tmp_path / 'proj'
    gen_dir = proj / 'components' / 'gen_bmgr_codes'
    gen_dir.mkdir(parents=True, exist_ok=True)
    for filename in (
        'CMakeLists.txt',
        'idf_component.yml',
        'gen_board_info.c',
        'gen_board_periph_config.c',
        'gen_board_periph_handles.c',
        'gen_board_device_config.c',
        'gen_board_device_handles.c',
    ):
        (gen_dir / filename).write_text('', encoding='utf-8')
    (gen_dir / 'board_manager.defaults').write_text(
        '\n'.join(
            [
                'CONFIG_IDF_TARGET="esp32s3"',
                f'CONFIG_ESP_BOARD_{board_name.upper()}=y',
                f'CONFIG_ESP_BOARD_NAME="{board_name}"',
                'CONFIG_ESP_BOARD_PERIPH_I2C_SUPPORT=y',
                'CONFIG_ESP_BOARD_DEV_AUDIO_CODEC_SUPPORT=y',
                'CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT=y',
            ]
        )
        + '\n',
        encoding='utf-8',
    )
    if with_sdkconfig:
        (proj / 'sdkconfig').write_text(
            'CONFIG_IDF_TARGET="esp32s3"\nCONFIG_FREERTOS_HZ=1000\n',
            encoding='utf-8',
        )
    return proj


def _load_callback(bmgr_root: Path, project_dir: Path):
    sys.path.insert(0, str(bmgr_root))
    import idf_ext  # noqa: F401

    ext = idf_ext.action_extensions({}, str(project_dir))
    return ext['global_action_callbacks'][0], idf_ext


@pytest.fixture
def sdkconfig_test_project(bmgr_root, tmp_path, monkeypatch):
    project_dir = tmp_path / 'project'
    project_dir.mkdir()
    board_dir = tmp_path / 'test_amend_features'
    board_dir.mkdir()
    source_board = bmgr_root / 'test_apps' / 'components' / board_dir.name
    for filename in ('board_info.yaml', 'board_peripherals.yaml', 'board_devices.yaml'):
        shutil.copyfile(source_board / filename, board_dir / filename)

    build_callback, idf_ext = _load_callback(bmgr_root, project_dir)
    from generators.utils import logger

    monkeypatch.setattr(logger, 'get_logger', logging.getLogger)
    kconfig_dir = tmp_path / 'framework' / 'gen_codes'

    class _IsolatedBoardConfigGenerator(idf_ext.BoardConfigGenerator):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.gen_codes_dir = kconfig_dir
            self.sdkconfig_manager.gen_codes_dir = kconfig_dir

    monkeypatch.setattr(idf_ext, 'BoardConfigGenerator', _IsolatedBoardConfigGenerator)
    monkeypatch.setattr(sys, 'argv', ['idf.py', 'bmgr', '-b', str(board_dir)])
    monkeypatch.delenv('ESP_BOARD_MANAGER_SKIP_SDKCONFIG_CHECK', raising=False)
    generate_callback = idf_ext.action_extensions({}, str(project_dir))['actions']['bmgr']['callback']

    def generate(*, build_dir=None, define_cache_entry=None, **options):
        args = SimpleNamespace(project_dir=str(project_dir), build_dir=build_dir, define_cache_entry=define_cache_entry or [])
        generate_callback('bmgr', None, args, board=str(board_dir), **options)

    def build():
        build_callback(None, {'project_dir': str(project_dir), 'define_cache_entry': []}, [_Task('build')])

    return project_dir, board_dir, generate, build


@pytest.mark.parametrize('entry, expected', [
    ('IDF_TARGET:STRING=esp32c3', 'esp32c3'),
    ('IDF_TARGET:UNINITIALIZED=esp32', 'esp32'),
    ('IDF_TARGET:STRING="ESP32-S3"', 'esp32s3'),
    ('IDF_TARGET_ARCH:STRING=xtensa', None),
    (None, None),
])
def test_cached_idf_target(bmgr_root, tmp_path, monkeypatch, entry, expected):
    monkeypatch.syspath_prepend(str(bmgr_root))
    from generators.sdkconfig_manager import cached_idf_target, cached_sdkconfig_defaults

    if entry is not None:
        (tmp_path / 'CMakeCache.txt').write_bytes(
            b'// Non-UTF-8 comment: \xff\nSDKCONFIG_DEFAULTS:STRING=a;b\n' + entry.encode() + b'\n'
        )
    assert cached_idf_target(tmp_path) == expected
    assert cached_sdkconfig_defaults(tmp_path) == ('a;b' if entry is not None else '')


def test_unreadable_cmake_cache(bmgr_root, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(bmgr_root))
    from generators.sdkconfig_manager import cached_idf_target, cached_sdkconfig_defaults

    def deny_read(*args, **kwargs):
        raise PermissionError('Cannot open cache')

    (tmp_path / 'CMakeCache.txt').touch()
    monkeypatch.setattr(Path, 'open', deny_read)
    assert cached_idf_target(tmp_path) is None
    assert cached_sdkconfig_defaults(tmp_path) == ''


@pytest.mark.parametrize('old_target, custom', [('esp32c3', False), ('esp32s3', False), ('esp32s3', True)])
def test_board_switch_preserves_build_cache(sdkconfig_test_project, caplog, old_target, custom):
    project, board, generate, _ = sdkconfig_test_project
    generated = project / 'components' / 'gen_bmgr_codes'
    generated.mkdir(parents=True)
    (generated / 'gen_board_info.c').write_text('.name = "old_board"\n', encoding='utf-8')
    sdkconfig = project / 'sdkconfig'
    previous = f'CONFIG_IDF_TARGET="{old_target}"\n'.encode()
    sdkconfig.write_bytes(previous)
    build_dir = project / ('custom-build' if custom else 'build')
    (build_dir / 'toolchain').mkdir(parents=True)
    flags = build_dir / 'toolchain' / 'cflags'
    flags.write_bytes(b'previous compiler flags')
    cache = build_dir / 'CMakeCache.txt'
    original = f'IDF_TARGET:STRING={old_target}\n'.encode()
    cache.write_bytes(original)

    generate(build_dir=str(build_dir) if custom else None)

    assert cache.read_bytes() == original
    assert flags.read_bytes() == b'previous compiler flags'
    assert not sdkconfig.exists()
    assert (generated / 'sdkconfig.bmgr_board.old').read_bytes() == previous
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    if old_target == 'esp32c3':
        assert not any('fullclean' in message for message in warnings)
    else:
        command = f'idf.py -B {build_dir} fullclean' if custom else 'idf.py fullclean'
        expected = (str(build_dir), old_target, board.name, 'esp32c3', command)
        assert any(all(part in message for part in expected) for message in warnings)


@pytest.mark.parametrize('tasks', [
    'build', 'reconfigure', 'menuconfig', 'monitor build', 'build fullclean', 'reconfigure set-target',
])
@pytest.mark.parametrize('custom', [False, True], ids=['default', 'custom'])
def test_callback_rejects_cross_chip_build(bmgr_root, tmp_path, monkeypatch, tasks, custom):
    project = _make_project(tmp_path, with_sdkconfig=False)
    callback, idf_ext = _load_callback(bmgr_root, project)
    build_dir = project / ('custom-build' if custom else 'build')
    build_dir.mkdir()
    (build_dir / 'CMakeCache.txt').write_text('IDF_TARGET:STRING=esp32c3\n', encoding='utf-8')
    args = {'project_dir': str(project), 'define_cache_entry': ['SDKCONFIG_DEFAULTS=explicit.defaults']}
    if custom:
        args['build_dir'] = str(build_dir)
    monkeypatch.setenv('SDKCONFIG_DEFAULTS', 'env.defaults')

    with pytest.raises(idf_ext.FatalError) as error:
        callback(None, args, [_Task(name) for name in tasks.split()])

    message = str(error.value)
    command = f'idf.py -B {build_dir}' if custom else 'idf.py'
    for part in (str(build_dir), 'esp32c3', 'test_board', f'{command} fullclean', f'{command} set-target esp32s3'):
        assert part in message
    assert os.environ['SDKCONFIG_DEFAULTS'] == 'env.defaults'
    assert args['define_cache_entry'] == ['SDKCONFIG_DEFAULTS=explicit.defaults']


def test_callback_checks_each_build_directory(bmgr_root, tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    callback, idf_ext = _load_callback(bmgr_root, project)
    metadata = project / 'components' / 'gen_bmgr_codes' / 'gen_board_metadata.yaml'
    metadata.write_text('board: esp_Ditto\n', encoding='utf-8')
    monkeypatch.setenv('ESP_BOARD_MANAGER_SKIP_SDKCONFIG_CHECK', '1')
    args = {'project_dir': str(project)}
    callback(None, args, [_Task('build')])

    custom = project / 'other build'
    custom.mkdir()
    (custom / 'CMakeCache.txt').write_text('IDF_TARGET:UNINITIALIZED=esp32c3\n', encoding='utf-8')
    args['build_dir'] = str(custom)
    with pytest.raises(idf_ext.FatalError, match='esp_Ditto'):
        callback(None, args, [_Task('build')])


@pytest.mark.parametrize('tasks', [
    [_Task('fullclean')], [_Task('fullclean'), _Task('build')], [_Task('set-target')],
    [_Task('fullclean'), _Task('set-target')], [_Task('set-target'), _Task('build')],
    [_Task('monitor')], [_Task('size')], [_Task('monitor'), _Task('report', aliases=['size-files'])],
    [_Task('clean-all', aliases=['fullclean']), _Task('build')],
])
def test_callback_allows_cross_chip_cleanup_and_utilities(bmgr_root, tmp_path, tasks):
    project = _make_project(tmp_path)
    callback, _ = _load_callback(bmgr_root, project)
    (project / 'build').mkdir()
    (project / 'build' / 'CMakeCache.txt').write_text('IDF_TARGET:STRING=esp32c3\n', encoding='utf-8')
    callback(None, {'project_dir': str(project)}, tasks)


def test_callback_allows_same_chip_build(bmgr_root, tmp_path, monkeypatch):
    project = _make_project(tmp_path, with_sdkconfig=False)
    callback, _ = _load_callback(bmgr_root, project)
    (project / 'build').mkdir()
    (project / 'build' / 'CMakeCache.txt').write_text('IDF_TARGET:STRING="ESP32-S3"\n', encoding='utf-8')
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)
    callback(None, {'project_dir': str(project)}, [_Task('build')])
    assert 'board_manager.defaults' in os.environ['SDKCONFIG_DEFAULTS']


@pytest.mark.parametrize('source', ['board', 'amend', 'project', 'project-target'])
def test_same_board_rerun_and_build_use_final_defaults(sdkconfig_test_project, caplog, capsys, source):
    project_dir, board_dir, generate, build = sdkconfig_test_project
    symbol = 'CONFIG_ESP_BOARD_DEV_AUDIO_CODEC_SUPPORT'
    options = {}
    if source == 'board':
        defaults = board_dir / 'sdkconfig.defaults.board'
    elif source == 'amend':
        amend = board_dir / 'amend'
        amend.mkdir()
        (amend / 'board_amend.yaml').write_text('apply:\n  - sdkconfig.defaults.board\n', encoding='utf-8')
        defaults = amend / 'sdkconfig.defaults.board'
        options['amend'] = str(amend)
    else:
        (board_dir / 'sdkconfig.defaults.board').write_text(f'{symbol}=n\n', encoding='utf-8')
        defaults = project_dir / f'board_manager.defaults.{board_dir.name}'
        if source == 'project-target':
            defaults.write_text(f'{symbol}=n\n', encoding='utf-8')
            defaults = defaults.with_name(f'{defaults.name}.esp32c3')
    defaults.write_text(f'{symbol}=y\n', encoding='utf-8')

    generate(**options)
    sdkconfig = project_dir / 'sdkconfig'
    initial_state = 'n' if source.startswith('project') else 'y'
    sdkconfig.write_text(f'CONFIG_IDF_TARGET="esp32c3"\n{symbol}={initial_state}\n', encoding='utf-8')

    caplog.set_level(logging.INFO)
    generate(**options)
    generated_defaults = project_dir / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults'
    generated_state = 'n' if source.startswith('project') else 'y'
    assert f'{symbol}={generated_state}' in generated_defaults.read_text(encoding='utf-8').splitlines()
    content = sdkconfig.read_text(encoding='utf-8')
    assert f'{symbol}=y' in content.splitlines()
    assert f'{symbol}=n' not in content.splitlines()
    if source.startswith('project'):
        assert any(record.getMessage().strip() == f'- {symbol} -> y' for record in caplog.records)

    capsys.readouterr()
    build()
    out = capsys.readouterr().out
    assert 'Checking sdkconfig consistency before action execution' in out
    assert 'sdkconfig inconsistency issue(s)' not in out
    assert sdkconfig.read_text(encoding='utf-8') == content


def test_same_board_rerun_warns_when_defaults_disable_yaml_capability(sdkconfig_test_project, caplog):
    project_dir, board_dir, generate, _ = sdkconfig_test_project
    generate()

    symbol = 'CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT'
    defaults = project_dir / f'board_manager.defaults.{board_dir.name}'
    defaults.write_text(f'{symbol}=n\n', encoding='utf-8')
    sdkconfig = project_dir / 'sdkconfig'
    sdkconfig.write_text(f'CONFIG_IDF_TARGET="esp32c3"\n{symbol}=y\n', encoding='utf-8')

    generate()

    assert f'# {symbol} is not set' in sdkconfig.read_text(encoding='utf-8').splitlines()
    assert any(
        record.levelno == logging.WARNING
        and symbol in record.getMessage()
        and 'break compilation of generated code' in record.getMessage()
        and 'gen_skip: true' in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.parametrize('source', ['cached', 'custom-build', 'command', 'environment'])
@pytest.mark.parametrize('target_specific', [False, True], ids=['base', 'target'])
def test_same_board_rerun_respects_sdkconfig_defaults(
    bmgr_root, sdkconfig_test_project, monkeypatch, caplog, capsys, source, target_specific,
):
    project, board, generate, _ = sdkconfig_test_project
    monkeypatch.setenv('SDKCONFIG_DEFAULTS', '')
    generate()
    symbol = 'CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT'
    board_defaults = project / f'board_manager.defaults.{board.name}'
    board_defaults.write_text(f'{symbol}=n\n', encoding='utf-8')

    override = project / 'custom.defaults'
    if target_specific:
        override.write_text(f'{symbol}=n\n', encoding='utf-8')
        override.with_name(f'{override.name}.esp32c3').write_text(f'{symbol}=y\n', encoding='utf-8')
        override.with_name(f'{override.name}.esp32s3').write_text(f'{symbol}=n\n', encoding='utf-8')
    else:
        override.write_text(f'{symbol}=y\n', encoding='utf-8')
    build_dir = project / ('custom-build' if source == 'custom-build' else 'build')
    callback, _ = _load_callback(bmgr_root, project)
    args = {'project_dir': str(project), 'build_dir': str(build_dir), 'define_cache_entry': []}
    cli = f'SDKCONFIG_DEFAULTS:STRING={override.name}'
    if source == 'environment':
        monkeypatch.setenv('SDKCONFIG_DEFAULTS', override.name)
    else:
        args['define_cache_entry'] = [cli]

    # Simulate CMake caching the merged -D value on the first configure.
    with click.Context(click.Command('reconfigure')) as ctx:
        callback(ctx, args, [_Task('reconfigure')])
        merged = os.environ['SDKCONFIG_DEFAULTS']
        assert merged.split(';')[-1] == str(override)
        if source in ('cached', 'custom-build'):
            (build_dir / 'config').mkdir(parents=True)
            (build_dir / 'CMakeCache.txt').write_text(
                f'SDKCONFIG_DEFAULTS:STRING={merged}\n', encoding='utf-8',
            )
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)
    if source == 'environment':
        monkeypatch.setenv('SDKCONFIG_DEFAULTS', override.name)
    args['define_cache_entry'] = [cli] if source == 'command' else []
    sdkconfig = project / 'sdkconfig'
    sdkconfig.write_text(f'CONFIG_IDF_TARGET="esp32c3"\n{symbol}=y\nCONFIG_FREERTOS_HZ=777\n', encoding='utf-8')
    caplog.clear()
    generate(build_dir=str(build_dir) if source == 'custom-build' else None,
             define_cache_entry=args['define_cache_entry'])
    saved = sdkconfig.read_text(encoding='utf-8').splitlines()
    assert f'{symbol}=y' in saved
    assert 'CONFIG_FREERTOS_HZ=777' in saved
    assert 'disabled capabilities required' not in caplog.text

    capsys.readouterr()
    callback(None, args, [_Task('build')])
    assert 'sdkconfig inconsistency issue(s)' not in capsys.readouterr().out


def test_target_defaults_stay_next_to_their_base(sdkconfig_test_project, capsys):
    project, board, generate, build = sdkconfig_test_project
    power = 'CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT'
    uart = 'CONFIG_ESP_BOARD_PERIPH_UART_SUPPORT'
    defaults = project / f'board_manager.defaults.{board.name}'
    (project / 'sdkconfig.defaults').touch()
    (project / 'sdkconfig.defaults.esp32c3').write_text(f'{power}=y\n{uart}=n\n', encoding='utf-8')
    defaults.write_text(f'{power}=n\n{uart}=y\n', encoding='utf-8')
    generate()
    sdkconfig = project / 'sdkconfig'
    sdkconfig.write_text(f'CONFIG_IDF_TARGET="esp32c3"\n# {power} is not set\n{uart}=y\n', encoding='utf-8')

    generate()
    saved = sdkconfig.read_text(encoding='utf-8').splitlines()
    assert f'# {power} is not set' in saved
    assert f'{uart}=y' in saved

    capsys.readouterr()
    build()
    assert 'sdkconfig inconsistency issue(s)' not in capsys.readouterr().out


def test_same_board_rerun_with_unmerged_cmake_cache(sdkconfig_test_project, monkeypatch):
    project, board, generate, _ = sdkconfig_test_project
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)
    symbol = 'CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT'
    (board / 'sdkconfig.defaults.board').write_text(f'{symbol}=n\n', encoding='utf-8')
    generate()
    (project / 'custom.defaults').write_text(f'{symbol}=y\n', encoding='utf-8')
    sdkconfig = project / 'sdkconfig'
    sdkconfig.write_text(f'CONFIG_IDF_TARGET="esp32c3"\n{symbol}=y\n', encoding='utf-8')
    build_dir = project / 'build'
    build_dir.mkdir(exist_ok=True)
    (build_dir / 'CMakeCache.txt').write_text('SDKCONFIG_DEFAULTS:STRING=custom.defaults\n', encoding='utf-8')
    generate()
    assert f'{symbol}=y' in sdkconfig.read_text(encoding='utf-8').splitlines()


def test_same_board_rerun_target_mismatch_preserves_generated_defaults(sdkconfig_test_project, caplog):
    project_dir, _, generate, _ = sdkconfig_test_project
    generate()

    defaults = project_dir / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults'
    previous_defaults = defaults.read_bytes() + b'# Previous generated defaults\n'
    defaults.write_bytes(previous_defaults)
    sdkconfig = project_dir / 'sdkconfig'
    previous_sdkconfig = 'CONFIG_IDF_TARGET="esp32s3"\n'
    sdkconfig.write_text(previous_sdkconfig, encoding='utf-8')

    with pytest.raises(SystemExit) as error:
        generate()

    assert error.value.code == 1
    assert 'CONFIG_IDF_TARGET mismatch' in caplog.text
    assert defaults.read_bytes() == previous_defaults
    assert sdkconfig.read_text(encoding='utf-8') == previous_sdkconfig


def test_parse_bmgr_defaults_symbols(bmgr_root, tmp_path):
    _, idf_ext = _load_callback(bmgr_root, tmp_path)
    defaults = tmp_path / 'board_manager.defaults'
    defaults.write_text(
        '\n'.join(
            [
                'CONFIG_ESP_BOARD_TEST_BOARD=y',
                'CONFIG_ESP_BOARD_PERIPH_I2C_SUPPORT=y',
                'CONFIG_ESP_BOARD_DEV_AUDIO_CODEC_SUPPORT=y',
                'CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUB_SPI_SUPPORT=y',
            ]
        )
        + '\n',
        encoding='utf-8',
    )
    board, devs, periphs, subtypes = idf_ext._parse_bmgr_defaults_symbols(str(defaults))
    assert board == 'test_board'
    assert devs == {'audio_codec', 'display_lcd'}
    assert periphs == {'i2c'}
    assert subtypes == {'display_lcd': {'spi'}}


def test_callback_warns_on_inconsistent_sdkconfig(bmgr_root, tmp_path, monkeypatch, capsys):
    project_dir = _make_project(tmp_path, with_sdkconfig=True)
    callback, idf_ext = _load_callback(bmgr_root, project_dir)

    def _fake_check(self, **kwargs):
        return {
            'ok': False,
            'issues': ['CONFIG_ESP_BOARD_DEV_AUDIO_CODEC_SUPPORT missing, expected y'],
        }

    monkeypatch.setattr(
        idf_ext.SDKConfigManager,
        'ensure_sdkconfig_consistency',
        _fake_check,
        raising=True,
    )
    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task('build')],
    )
    out = capsys.readouterr().out
    assert '[Board Manager] Running global callback for tasks: build' in out
    assert '[Board Manager] Checking sdkconfig consistency before action execution...' in out
    assert '[Board Manager] Detected 1 sdkconfig inconsistency issue(s):' in out
    assert 'Please run: idf.py bmgr -b test_board' in out
    assert 'legacy: idf.py gen-bmgr-config -b test_board' in out

def test_callback_runs_once_for_duplicate_extension_load(bmgr_root, tmp_path, monkeypatch, capsys):
    project_dir = _make_project(tmp_path, with_sdkconfig=True)
    callback, idf_ext = _load_callback(bmgr_root, project_dir)
    calls = {'count': 0}

    def _fake_check(self, **kwargs):
        calls['count'] += 1
        return {'ok': True, 'issues': []}

    monkeypatch.setattr(
        idf_ext.SDKConfigManager,
        'ensure_sdkconfig_consistency',
        _fake_check,
        raising=True,
    )

    args = {'project_dir': str(project_dir), 'define_cache_entry': []}
    tasks = [_Task('all'), _Task('flash'), _Task('monitor')]
    callback(None, args, tasks)
    callback(None, args, tasks)

    out = capsys.readouterr().out
    assert out.count('[Board Manager] Running global callback for tasks: all, flash, monitor') == 1
    assert out.count('[Board Manager] Checking sdkconfig consistency before action execution...') == 1
    assert calls['count'] == 1

def test_extension_returns_no_callback_when_bmgr_action_already_loaded(bmgr_root, tmp_path):
    _, idf_ext = _load_callback(bmgr_root, tmp_path)

    ext = idf_ext.action_extensions(
        {
            'actions': {
                'bmgr': {
                    'aliases': [],
                },
            },
            'global_action_callbacks': [object()],
        },
        str(tmp_path),
    )

    assert ext['actions'] == {}
    assert ext['global_action_callbacks'] == []


def test_extension_replaces_assist_placeholder_actions(bmgr_root, tmp_path):
    _, idf_ext = _load_callback(bmgr_root, tmp_path)

    def _placeholder_bmgr_callback(*_args, **_kwargs):
        raise AssertionError('placeholder should be replaced by real bmgr action')

    _placeholder_bmgr_callback.__module__ = 'esp_bmgr_py.bmgr_placeholder_ext'

    ext = idf_ext.action_extensions(
        {
            'actions': {
                'bmgr': {'callback': _placeholder_bmgr_callback},
                'gen-bmgr-config': {'callback': _placeholder_bmgr_callback},
            },
            'global_action_callbacks': [object()],
        },
        str(tmp_path),
    )

    assert 'bmgr' in ext['actions']
    assert 'gen-bmgr-config' in ext['actions']
    assert ext['actions']['bmgr']['callback'] is not _placeholder_bmgr_callback
    assert len(ext['global_action_callbacks']) == 1

def test_set_target_runs_sdkconfig_check_when_sdkconfig_present(bmgr_root, tmp_path, capsys):
    """Like build, set-target runs warn-only sdkconfig consistency when sdkconfig exists."""
    project_dir = _make_project(tmp_path, with_sdkconfig=True)
    (project_dir / 'sdkconfig').write_text(
        'CONFIG_IDF_TARGET="esp32c5"\nCONFIG_FREERTOS_HZ=1000\n',
        encoding='utf-8',
    )
    callback, _ = _load_callback(bmgr_root, project_dir)
    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task('set-target')],
    )
    out = capsys.readouterr().out
    assert '[Board Manager] Checking sdkconfig consistency before action execution...' in out


@pytest.mark.parametrize(
    'task_name',
    ['menuconfig', 'confserver', 'config-report'],
)
def test_configure_tasks_run_sdkconfig_check_when_sdkconfig_present(
    bmgr_root, tmp_path, capsys, task_name
):
    project_dir = _make_project(tmp_path, with_sdkconfig=True)
    (project_dir / 'sdkconfig').write_text(
        'CONFIG_IDF_TARGET="esp32c5"\nCONFIG_FREERTOS_HZ=1000\n',
        encoding='utf-8',
    )
    callback, _ = _load_callback(bmgr_root, project_dir)
    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task(task_name)],
    )
    out = capsys.readouterr().out
    assert '[Board Manager] Checking sdkconfig consistency before action execution...' in out


def test_set_target_injects_when_sdkconfig_missing(bmgr_root, tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)
    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task('set-target')],
    )
    assert 'board_manager.defaults' in os.environ.get('SDKCONFIG_DEFAULTS', '')


def test_callback_skip_switch(bmgr_root, tmp_path, monkeypatch, capsys):
    project_dir = _make_project(tmp_path, with_sdkconfig=True)
    callback, idf_ext = _load_callback(bmgr_root, project_dir)

    def _should_not_be_called(self, **kwargs):
        raise AssertionError('ensure_sdkconfig_consistency should not be called when skip switch is enabled')

    monkeypatch.setattr(
        idf_ext.SDKConfigManager,
        'ensure_sdkconfig_consistency',
        _should_not_be_called,
        raising=True,
    )
    monkeypatch.setenv('ESP_BOARD_MANAGER_SKIP_SDKCONFIG_CHECK', '1')
    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task('build')],
    )
    out = capsys.readouterr().out
    assert 'ESP_BOARD_MANAGER_SKIP_SDKCONFIG_CHECK' in out
    assert 'sdkconfig consistency check skipped' in out


def test_callback_injects_defaults_when_sdkconfig_missing(bmgr_root, tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)
    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task('build')],
    )
    sdkdefaults = os.environ.get('SDKCONFIG_DEFAULTS', '')
    assert 'board_manager.defaults' in sdkdefaults


def test_callback_ignores_unmatched_board_defaults(
    bmgr_root, tmp_path, monkeypatch
):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    (project_dir / 'sdkconfig.defaults').write_text(
        'CONFIG_SPIRAM_SPEED_120M=y\n',
        encoding='utf-8',
    )
    user_defaults = project_dir / 'sdkconfig.user'
    user_defaults.write_text('CONFIG_FREERTOS_HZ=1000\n', encoding='utf-8')
    (project_dir / 'board_manager.defaults.other_board').touch()
    gen_dir = project_dir / 'components' / 'gen_bmgr_codes'
    (gen_dir / 'board_manager.defaults.test_board').touch()
    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.setenv('SDKCONFIG_DEFAULTS', str(user_defaults))

    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task('build')],
    )

    defaults = os.environ.get('SDKCONFIG_DEFAULTS', '').split(';')
    assert defaults == [
        str(project_dir / 'sdkconfig.defaults'),
        str(gen_dir / 'board_manager.defaults'),
        str(user_defaults),
    ]


def test_callback_merges_and_rewrites_sdkconfig_defaults_from_define_cache_entry(
    bmgr_root, tmp_path, monkeypatch
):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    (project_dir / 'sdkconfig.defaults').write_text(
        'CONFIG_SPIRAM_SPEED_120M=y\n',
        encoding='utf-8',
    )
    env_defaults = project_dir / 'sdkconfig.env'
    env_defaults.write_text('CONFIG_FREERTOS_HZ=1000\n', encoding='utf-8')
    board_defaults = project_dir / 'board_manager.defaults.test_board'
    board_defaults.write_text('CONFIG_FREERTOS_HZ=500\n', encoding='utf-8')
    cache_defaults = project_dir / 'sdkconfig.cache'
    cache_defaults.write_text('CONFIG_COMPILER_OPTIMIZATION_SIZE=y\n', encoding='utf-8')
    nested_defaults_dir = project_dir / 'nested'
    nested_defaults_dir.mkdir()
    nested_defaults = nested_defaults_dir / 'sdkconfig.extra'
    nested_defaults.write_text('CONFIG_PARTITION_TABLE_CUSTOM=y\n', encoding='utf-8')

    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.setenv('SDKCONFIG_DEFAULTS', str(env_defaults))
    global_args = {
        'project_dir': str(project_dir),
        'define_cache_entry': [
            'OTHER_OPTION=1',
            'SDKCONFIG_DEFAULTS=sdkconfig.cache;nested/sdkconfig.extra',
        ],
    }

    callback(None, global_args, [_Task('build')])

    defaults = os.environ.get('SDKCONFIG_DEFAULTS', '').split(';')
    assert defaults == [
        str(project_dir / 'sdkconfig.defaults'),
        str(project_dir / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults'),
        str(board_defaults),
        str(env_defaults),
        str(cache_defaults),
        str(nested_defaults),
    ]

    assert global_args['define_cache_entry'][0] == 'OTHER_OPTION=1'
    assert global_args['define_cache_entry'][1] == f'SDKCONFIG_DEFAULTS={";".join(defaults)}'


def test_callback_merges_cached_defaults_when_reusing_build_directory(bmgr_root, tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    project_defaults = project_dir / 'sdkconfig.defaults'
    env_defaults = project_dir / 'sdkconfig.env'
    board_defaults = project_dir / 'board_manager.defaults.test_board'
    cli_defaults = project_dir / 'sdkconfig.cli'
    for defaults_file in (project_defaults, env_defaults, board_defaults, cli_defaults):
        defaults_file.touch()

    build_dir = tmp_path / 'reused-build'
    build_dir.mkdir()
    (build_dir / 'CMakeCache.txt').write_text('SDKCONFIG_DEFAULTS:UNINITIALIZED=sdkconfig.cli\n', encoding='utf-8')
    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.setenv('SDKCONFIG_DEFAULTS', f'{cli_defaults};{env_defaults}')
    global_args = {'project_dir': str(project_dir), 'build_dir': str(build_dir), 'define_cache_entry': []}

    callback(None, global_args, [_Task('build')])

    defaults = ';'.join(str(path) for path in (
        project_defaults,
        project_dir / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults',
        board_defaults,
        env_defaults,
        cli_defaults,
    ))
    assert global_args['define_cache_entry'] == [f'SDKCONFIG_DEFAULTS={defaults}']
    assert os.environ['SDKCONFIG_DEFAULTS'] == defaults


@pytest.mark.parametrize('explicit_board', [False, True], ids=['automatic', 'explicit'])
def test_callback_preserves_cached_defaults_sources_across_reconfigure(
    bmgr_root, tmp_path, monkeypatch, explicit_board,
):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    build_dir = project_dir / 'build'
    (build_dir / 'config').mkdir(parents=True)
    cache_file = build_dir / 'CMakeCache.txt'
    generated_defaults = project_dir / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults'
    env_defaults = project_dir / 'sdkconfig.env'
    board_defaults = project_dir / 'board_manager.defaults.test_board'
    cli_defaults = project_dir / 'sdkconfig.cli'
    for defaults_file in (env_defaults, board_defaults, cli_defaults):
        defaults_file.touch()
    callback, idf_ext = _load_callback(bmgr_root, project_dir)

    def reconfigure(define_cache_entry):
        monkeypatch.setattr(idf_ext, '_GLOBAL_CALLBACK_RUN_KEYS', set())
        args = {'project_dir': str(project_dir), 'define_cache_entry': define_cache_entry}
        with click.Context(click.Command('reconfigure')) as ctx:
            callback(ctx, args, [_Task('reconfigure')])
            if define_cache_entry:
                merged = define_cache_entry[0].partition('=')[2]
                cache_file.write_text(f'SDKCONFIG_DEFAULTS:UNINITIALIZED={merged}\n', encoding='utf-8')
        return define_cache_entry

    monkeypatch.setenv('SDKCONFIG_DEFAULTS', str(env_defaults))
    cli_entries = [board_defaults.name, cli_defaults.name] if explicit_board else [cli_defaults.name]
    reconfigure([f'SDKCONFIG_DEFAULTS={";".join(cli_entries)}'])
    cached_defaults = cache_file.read_text(encoding='utf-8')
    assert str(board_defaults) in cached_defaults

    sdkconfig = project_dir / 'sdkconfig'
    sdkconfig.write_text('CONFIG_ESP_BOARD_TEST_BOARD=y\n', encoding='utf-8')
    board_defaults.unlink()
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)
    define_cache_entry = reconfigure([])
    if explicit_board:
        assert define_cache_entry == []
        assert cache_file.read_text(encoding='utf-8') == cached_defaults
        return
    assert define_cache_entry == [f'SDKCONFIG_DEFAULTS={generated_defaults};{env_defaults};{cli_defaults}']

    sdkconfig.unlink()
    board_defaults.touch()
    expected = f'{generated_defaults};{board_defaults};{cli_defaults}'
    assert reconfigure([]) == [f'SDKCONFIG_DEFAULTS={expected}']
    assert os.environ['SDKCONFIG_DEFAULTS'] == expected


def test_callback_loads_duplicate_paths_in_explicit_defaults_order(bmgr_root, tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    env_defaults = project_dir / 'sdkconfig.env'
    board_defaults = project_dir / 'board_manager.defaults.test_board'
    cache_defaults = project_dir / 'sdkconfig.cache'
    for defaults_file in (env_defaults, board_defaults, cache_defaults):
        defaults_file.touch()

    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.setenv('SDKCONFIG_DEFAULTS', f'{env_defaults};{board_defaults}')
    global_args = {
        'project_dir': str(project_dir),
        'define_cache_entry': [
            f'SDKCONFIG_DEFAULTS=sdkconfig.cache;./{board_defaults.name};sdkconfig.env;{board_defaults}',
        ],
    }

    callback(None, global_args, [_Task('build')])

    defaults = [
        str(project_dir / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults'),
        str(cache_defaults),
        str(board_defaults),
        str(env_defaults),
    ]
    assert os.environ['SDKCONFIG_DEFAULTS'].split(';') == defaults
    assert global_args['define_cache_entry'] == [f'SDKCONFIG_DEFAULTS={";".join(defaults)}']


@pytest.mark.parametrize(
    ('env_entries', 'cli_entries', 'expected_order'),
    [
        ([], ['sdkconfig.defaults'], ['A', 'B', 'D']),
        ([], ['sdkconfig.defaults', 'sdkconfig.ci'], ['A', 'B', 'D', 'C']),
        (['sdkconfig.env'], ['sdkconfig.defaults', 'sdkconfig.ci'], ['A', 'B', 'D', 'E', 'C']),
        (
            [],
            ['sdkconfig.defaults', 'components/gen_bmgr_codes/board_manager.defaults', 'sdkconfig.ci'],
            ['A', 'B', 'D', 'C'],
        ),
        (
            [],
            ['components/gen_bmgr_codes/board_manager.defaults', 'sdkconfig.ci'],
            ['A', 'B', 'D', 'C'],
        ),
        (
            ['sdkconfig.defaults', 'components/gen_bmgr_codes/board_manager.defaults'],
            [],
            ['A', 'B', 'D'],
        ),
        (['sdkconfig.ci'], [], ['A', 'B', 'D', 'C']),
        (
            [],
            ['components/gen_bmgr_codes/board_manager.defaults', 'sdkconfig.defaults'],
            ['D', 'B', 'A'],
        ),
        (
            ['sdkconfig.env'],
            ['components/gen_bmgr_codes/board_manager.defaults', 'sdkconfig.defaults'],
            ['D', 'E', 'B', 'A'],
        ),
        (
            [],
            ['sdkconfig.defaults', 'sdkconfig.ci', 'components/gen_bmgr_codes/board_manager.defaults'],
            ['D', 'A', 'C', 'B'],
        ),
        ([], ['sdkconfig.ci', 'sdkconfig.defaults'], ['B', 'D', 'C', 'A']),
        (
            [],
            ['sdkconfig.ci', 'components/gen_bmgr_codes/board_manager.defaults'],
            ['A', 'D', 'C', 'B'],
        ),
        (
            [],
            [
                'board_manager.defaults.test_board',
                'components/gen_bmgr_codes/board_manager.defaults',
                'sdkconfig.defaults',
            ],
            ['D', 'B', 'A'],
        ),
        ([], ['sdkconfig.ci', 'board_manager.defaults.test_board'], ['A', 'B', 'C', 'D']),
        (
            ['components/gen_bmgr_codes/board_manager.defaults', 'sdkconfig.defaults'],
            [],
            ['D', 'B', 'A'],
        ),
    ],
    ids=[
        'cli-project-defaults-only',
        'cli-project-defaults-and-ci',
        'env-and-cli-project-defaults-with-ci',
        'cli-project-generated-ci',
        'cli-generated-ci',
        'env-project-and-generated',
        'env-ci-overrides-board-defaults',
        'cli-explicit-reversed-b-a',
        'env-and-cli-explicit-reversed-b-a',
        'cli-explicit-a-c-b-intact',
        'cli-explicit-c-a',
        'cli-explicit-c-b',
        'cli-explicit-d-b-a',
        'cli-explicit-c-d',
        'env-explicit-reversed-b-a',
    ],
)
def test_callback_orders_leading_base_and_explicit_custom_defaults(
    bmgr_root, tmp_path, monkeypatch, env_entries, cli_entries, expected_order,
):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    project_defaults = project_dir / 'sdkconfig.defaults'
    generated_defaults = project_dir / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults'
    board_defaults = project_dir / 'board_manager.defaults.test_board'
    env_defaults = project_dir / 'sdkconfig.env'
    ci_defaults = project_dir / 'sdkconfig.ci'
    for defaults_file in (project_defaults, board_defaults, env_defaults, ci_defaults):
        defaults_file.touch()

    by_key = {
        'A': str(project_defaults),
        'B': str(generated_defaults),
        'D': str(board_defaults),
        'E': str(env_defaults),
        'C': str(ci_defaults),
    }

    callback, _ = _load_callback(bmgr_root, project_dir)
    if env_entries:
        monkeypatch.setenv('SDKCONFIG_DEFAULTS', ';'.join(env_entries))
    else:
        monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)

    define_entries = [f'SDKCONFIG_DEFAULTS={";".join(cli_entries)}'] if cli_entries else []
    global_args = {'project_dir': str(project_dir), 'define_cache_entry': define_entries}

    callback(None, global_args, [_Task('build')])

    expected = [by_key[key] for key in expected_order]
    assert os.environ['SDKCONFIG_DEFAULTS'].split(';') == expected
    if cli_entries:
        assert global_args['define_cache_entry'] == [f'SDKCONFIG_DEFAULTS={";".join(expected)}']
    else:
        assert global_args['define_cache_entry'] == []


def test_callback_preserves_missing_project_defaults_in_explicit_cli(bmgr_root, tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    generated_defaults = project_dir / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults'
    missing_defaults = project_dir / 'sdkconfig.defaults'
    assert not missing_defaults.exists()

    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)
    global_args = {
        'project_dir': str(project_dir),
        'define_cache_entry': ['SDKCONFIG_DEFAULTS=sdkconfig.defaults'],
    }

    callback(None, global_args, [_Task('build')])

    expected = [str(generated_defaults), str(missing_defaults.resolve())]
    assert os.environ['SDKCONFIG_DEFAULTS'].split(';') == expected
    assert global_args['define_cache_entry'] == [f'SDKCONFIG_DEFAULTS={";".join(expected)}']


@pytest.mark.parametrize(
    ('cli_value', 'with_board', 'without_board'),
    [
        ('sdkconfig.defaults;sdkconfig.ci', ['A', 'B', 'D', 'C'], ['A', 'B', 'C']),
        ('components/gen_bmgr_codes/board_manager.defaults;sdkconfig.defaults', ['D', 'B', 'A'], ['B', 'A']),
    ],
    ids=['leading-base-with-ci', 'explicit-reversed-b-a'],
)
def test_callback_reuses_cached_cli_when_base_defaults_were_included(
    bmgr_root, tmp_path, monkeypatch, cli_value, with_board, without_board,
):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    build_dir = project_dir / 'build'
    (build_dir / 'config').mkdir(parents=True)
    cache_file = build_dir / 'CMakeCache.txt'
    project_defaults = project_dir / 'sdkconfig.defaults'
    generated_defaults = project_dir / 'components' / 'gen_bmgr_codes' / 'board_manager.defaults'
    board_defaults = project_dir / 'board_manager.defaults.test_board'
    ci_defaults = project_dir / 'sdkconfig.ci'
    for defaults_file in (project_defaults, board_defaults, ci_defaults):
        defaults_file.touch()

    by_key = {
        'A': str(project_defaults),
        'B': str(generated_defaults),
        'D': str(board_defaults),
        'C': str(ci_defaults),
    }

    callback, idf_ext = _load_callback(bmgr_root, project_dir)
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)

    def reconfigure(define_cache_entry):
        monkeypatch.setattr(idf_ext, '_GLOBAL_CALLBACK_RUN_KEYS', set())
        args = {'project_dir': str(project_dir), 'define_cache_entry': define_cache_entry}
        with click.Context(click.Command('reconfigure')) as ctx:
            callback(ctx, args, [_Task('reconfigure')])
            if define_cache_entry:
                merged = define_cache_entry[0].partition('=')[2]
                cache_file.write_text(f'SDKCONFIG_DEFAULTS:UNINITIALIZED={merged}\n', encoding='utf-8')
        return define_cache_entry

    expected_with_board = ';'.join(by_key[key] for key in with_board)
    expected_without_board = ';'.join(by_key[key] for key in without_board)
    assert reconfigure([f'SDKCONFIG_DEFAULTS={cli_value}']) == [
        f'SDKCONFIG_DEFAULTS={expected_with_board}',
    ]

    sdkconfig = project_dir / 'sdkconfig'
    sdkconfig.write_text('CONFIG_ESP_BOARD_TEST_BOARD=y\n', encoding='utf-8')
    board_defaults.unlink()
    assert reconfigure([]) == [f'SDKCONFIG_DEFAULTS={expected_without_board}']

    sdkconfig.unlink()
    board_defaults.touch()
    assert reconfigure([]) == [f'SDKCONFIG_DEFAULTS={expected_with_board}']
    assert os.environ['SDKCONFIG_DEFAULTS'] == expected_with_board


@pytest.mark.parametrize('has_metadata', [True, False], ids=['metadata', 'legacy-defaults'])
def test_callback_uses_original_board_name_for_project_defaults(bmgr_root, tmp_path, monkeypatch, has_metadata):
    project_dir = _make_project(
        tmp_path, with_sdkconfig=False, board_name='test_board' if has_metadata else 'esp_Ditto',
    )
    gen_dir = project_dir / 'components' / 'gen_bmgr_codes'
    if has_metadata:
        (gen_dir / 'gen_board_metadata.yaml').write_text('version: 1\nboard: esp_Ditto\n', encoding='utf-8')
    (project_dir / 'board_manager.defaults.test_board').touch()
    board_defaults = project_dir / 'board_manager.defaults.esp_Ditto'
    board_defaults.touch()
    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)

    callback(None, {'project_dir': str(project_dir), 'define_cache_entry': []}, [_Task('build')])

    assert os.environ['SDKCONFIG_DEFAULTS'].split(';') == [
        str(gen_dir / 'board_manager.defaults'),
        str(board_defaults),
    ]


def test_callback_preserves_sdkconfig_and_defaults_arguments_when_sdkconfig_exists(bmgr_root, tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path)
    (project_dir / 'board_manager.defaults.test_board').write_text('CONFIG_FREERTOS_HZ=500\n', encoding='utf-8')
    sdkconfig = project_dir / 'sdkconfig'
    sdkconfig_contents = sdkconfig.read_bytes()
    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.setenv('SDKCONFIG_DEFAULTS', 'sdkconfig.env')
    global_args = {
        'project_dir': str(project_dir),
        'define_cache_entry': ['SDKCONFIG_DEFAULTS=sdkconfig.cache'],
    }

    callback(None, global_args, [_Task('build')])

    assert sdkconfig.read_bytes() == sdkconfig_contents
    assert os.environ['SDKCONFIG_DEFAULTS'] == 'sdkconfig.env'
    assert global_args['define_cache_entry'] == ['SDKCONFIG_DEFAULTS=sdkconfig.cache']


def test_callback_allows_user_defaults_to_override_non_bmgr_symbols(
    bmgr_root, tmp_path, monkeypatch
):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    (project_dir / 'sdkconfig.defaults').write_text(
        'CONFIG_SPIRAM_SPEED_120M=y\n',
        encoding='utf-8',
    )
    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)

    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task('build')],
    )

    assert 'board_manager.defaults' in os.environ.get('SDKCONFIG_DEFAULTS', '')


def test_callback_allows_unmanaged_esp_board_prefixed_defaults(
    bmgr_root, tmp_path, monkeypatch
):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    (project_dir / 'sdkconfig.defaults').write_text(
        'CONFIG_ESP_BOARD_FUTURE_OPTION=y\n',
        encoding='utf-8',
    )
    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)

    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task('build')],
    )

    assert 'board_manager.defaults' in os.environ.get('SDKCONFIG_DEFAULTS', '')


def test_callback_env_and_define_cache_override_board_manager_defaults(
    bmgr_root, tmp_path, monkeypatch
):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    env_defaults = project_dir / 'sdkconfig.env'
    env_defaults.write_text('CONFIG_FREERTOS_HZ=1000\n', encoding='utf-8')
    cache_defaults = project_dir / 'sdkconfig.cache'
    cache_defaults.write_text('CONFIG_COMPILER_OPTIMIZATION_SIZE=y\n', encoding='utf-8')

    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.setenv('SDKCONFIG_DEFAULTS', str(env_defaults))

    callback(
        None,
        {
            'project_dir': str(project_dir),
            'define_cache_entry': [f'SDKCONFIG_DEFAULTS={cache_defaults}'],
        },
        [_Task('build')],
    )

    defaults = os.environ.get('SDKCONFIG_DEFAULTS', '').split(';')
    board_index = next(
        i for i, d in enumerate(defaults)
        if d.endswith('components/gen_bmgr_codes/board_manager.defaults')
    )
    env_index = defaults.index(str(env_defaults.resolve()))
    cache_index = defaults.index(str(cache_defaults.resolve()))
    assert env_index > board_index
    assert cache_index > board_index


def test_callback_does_not_scan_project_defaults_for_conflicts(
    bmgr_root, tmp_path, monkeypatch, capsys
):
    project_dir = _make_project(tmp_path, with_sdkconfig=False)
    (project_dir / 'sdkconfig.defaults').write_text(
        '# CONFIG_ESP_BOARD_PERIPH_I2C_SUPPORT is not set\n',
        encoding='utf-8',
    )
    callback, _ = _load_callback(bmgr_root, project_dir)
    monkeypatch.delenv('SDKCONFIG_DEFAULTS', raising=False)

    callback(
        None,
        {'project_dir': str(project_dir), 'define_cache_entry': []},
        [_Task('build')],
    )

    out = capsys.readouterr().out
    assert 'board_manager.defaults has higher priority' in out
    assert 'Warning:' not in out
