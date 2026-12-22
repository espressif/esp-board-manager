# SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT

"""Tests for main/idf_component.yml override board path heuristics."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import pytest
import yaml

from generators.utils.main_idf_override import (
    collect_main_override_board_paths,
    dependency_name_suggests_main_override_board_scan,
)


@pytest.mark.parametrize(
    'dep,expected',
    [
        ('espressif/esp_board_manager', False),
        ('vendor/foo_board_manager', False),
        ('acme/my_boards_pack', True),
        ('acme/foo_boards_bar', True),
        ('acme/foo_board_bar', True),
        ('acme/custom_board', True),
        ('espressif/gmf_core', False),
        ('espressif/esp_capture', False),
    ],
)
def test_dependency_name_suggests_main_override_board_scan(dep: str, expected: bool) -> None:
    assert dependency_name_suggests_main_override_board_scan(dep) is expected


def test_collect_main_override_board_paths_resolves_relative(tmp_path: Path) -> None:
    board_root = tmp_path / 'ext' / 'my_boards'
    board_root.mkdir(parents=True)
    (board_root / 'board_info.yaml').write_text('chip: esp32\n', encoding='utf-8')
    (board_root / 'board_peripherals.yaml').write_text('peripherals: []\n', encoding='utf-8')
    (board_root / 'board_devices.yaml').write_text('devices: []\n', encoding='utf-8')

    main_dir = tmp_path / 'main'
    main_dir.mkdir()
    rel = Path('..') / 'ext' / 'my_boards'
    (main_dir / 'idf_component.yml').write_text(
        f'dependencies:\n  acme/ws_boards_vendor:\n    override_path: {rel.as_posix()}\n',
        encoding='utf-8',
    )

    found, missing, replaced = collect_main_override_board_paths(tmp_path)
    assert missing == []
    assert replaced == {'acme/ws_boards_vendor'}
    assert len(found) == 1
    assert found[0][0] == 'acme/ws_boards_vendor'
    assert found[0][1] == board_root.resolve()


def test_collect_accepts_absolute_override_path(tmp_path: Path) -> None:
    board_root = tmp_path / 'abs_boards_root'
    board_root.mkdir(parents=True)
    (board_root / 'board_info.yaml').write_text('chip: esp32\n', encoding='utf-8')
    (board_root / 'board_peripherals.yaml').write_text('peripherals: []\n', encoding='utf-8')
    (board_root / 'board_devices.yaml').write_text('devices: []\n', encoding='utf-8')

    main_dir = tmp_path / 'main'
    main_dir.mkdir()
    abs_literal = str(board_root.resolve())
    (main_dir / 'idf_component.yml').write_text(
        f'dependencies:\n  acme/pkg_boards_abs:\n    override_path: {abs_literal}\n',
        encoding='utf-8',
    )

    found, missing, replaced = collect_main_override_board_paths(tmp_path)
    assert missing == []
    assert replaced == {'acme/pkg_boards_abs'}
    assert len(found) == 1
    assert found[0][1] == board_root.resolve()


@pytest.mark.parametrize('create_file', [False, True])
def test_collect_reports_invalid_override(tmp_path: Path, create_file: bool) -> None:
    if create_file:
        (tmp_path / 'nope').touch()
    main_dir = tmp_path / 'main'
    main_dir.mkdir()
    (main_dir / 'idf_component.yml').write_text(
        'dependencies:\n  acme/foo_boards_x:\n    override_path: ../nope\n',
        encoding='utf-8',
    )
    found, missing, replaced = collect_main_override_board_paths(tmp_path)
    assert found == []
    assert replaced == set()
    assert len(missing) == 1
    assert missing[0][0] == 'acme/foo_boards_x'
    assert missing[0][1] == '../nope'


def _write_manifest(project: Path, dependencies: dict) -> None:
    main = project / 'main'
    main.mkdir()
    (main / 'idf_component.yml').write_text(yaml.safe_dump({'dependencies': dependencies}), encoding='utf-8')


def test_collect_uses_full_override_identity_and_deduplicates_roots(tmp_path, monkeypatch):
    board_root = tmp_path / 'esp_boards'
    board_root.mkdir()
    (board_root / 'CMakeLists.txt').touch()
    monkeypatch.setenv('BMGR_TEST_LOCAL_BOARDS', str(board_root))
    _write_manifest(tmp_path, {
        'esp_boards': {'override_path': '${BMGR_TEST_LOCAL_BOARDS}'},
        'vendor/esp_boards': {'override_path': '../esp_boards'},
    })

    found, missing, replaced = collect_main_override_board_paths(tmp_path)

    assert found == [('esp_boards', board_root.resolve())]
    assert missing == []
    assert replaced == {'espressif/esp_boards', 'vendor/esp_boards'}


def test_collect_scans_local_path_dependencies_and_leaves_the_git_path_to_idf(tmp_path):
    local = tmp_path / 'local'
    local.mkdir()
    (tmp_path / 'git_path').mkdir()
    _write_manifest(tmp_path, {
        'vendor/esp_boards': {'path': '../local'},
        'espressif/esp_boards': {'git': 'https://example.com/boards.git', 'path': '../git_path'},
    })

    found, missing, replaced = collect_main_override_board_paths(tmp_path)

    assert found == [('vendor/esp_boards', local.resolve())]
    assert missing == []
    assert replaced == set()


@pytest.mark.parametrize(('target', 'idf_version', 'active'), [
    ('esp32s3', '6.3.0', True),
    ('esp32', '6.3.0', False),
    ('esp32s3', '5.4.0', False),
    (None, '6.3.0', None),
    ('esp32s3', None, None),
])
def test_collect_conditional_override(tmp_path, monkeypatch, target, idf_version, active):
    pytest.importorskip('idf_component_tools.manifest.models')
    for name in ('CI_TESTING_IDF_VERSION', 'IDF_TARGET', 'IDF_VERSION', 'IDF_PATH', 'ESP_BMGR_BOOTSTRAP_TARGET'):
        monkeypatch.delenv(name, raising=False)
    if target is not None:
        monkeypatch.setenv('IDF_TARGET', target)
    if idf_version is not None:
        monkeypatch.setenv('IDF_VERSION', idf_version)
    local = tmp_path / 'esp_boards'
    local.mkdir()
    (local / 'CMakeLists.txt').touch()
    _write_manifest(tmp_path, {
        'espressif/esp_boards': {
            'override_path': '../esp_boards',
            'matches': [{'if': 'target == esp32c5'}, {'if': 'target != esp32'}],
            'rules': [{'if': 'idf_version >=6.0.0 && target in [esp32s3, esp32c5]'}],
        },
    })

    found, missing, replaced = collect_main_override_board_paths(tmp_path)

    assert found == ([] if active is False else [('espressif/esp_boards', local.resolve())])
    assert missing == []
    assert replaced == ({'espressif/esp_boards'} if active is True else set())


def test_collect_keeps_managed_when_condition_evaluator_is_unavailable(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, 'idf_component_tools.manifest.models', None)
    local = tmp_path / 'esp_boards'
    local.mkdir()
    (local / 'CMakeLists.txt').touch()
    _write_manifest(tmp_path, {
        'espressif/esp_boards': {'override_path': '../esp_boards', 'matches': [{'if': 'target != esp32'}]},
    })

    assert collect_main_override_board_paths(tmp_path) == (
        [('espressif/esp_boards', local.resolve())], [], set()
    )


@pytest.mark.parametrize('target,active', [('esp32s3', True), ('esp32', False)])
def test_collect_uses_project_target_before_cmake(tmp_path, monkeypatch, target, active):
    pytest.importorskip('idf_component_tools.manifest.models')
    monkeypatch.delenv('IDF_TARGET', raising=False)
    monkeypatch.delenv('ESP_BMGR_BOOTSTRAP_TARGET', raising=False)
    (tmp_path / 'sdkconfig.defaults').write_text('CONFIG_IDF_TARGET="esp32s3"\n', encoding='utf-8')
    local = tmp_path / 'esp_boards'
    local.mkdir()
    _write_manifest(tmp_path, {
        'espressif/esp_boards': {'override_path': '../esp_boards', 'rules': [{'if': f'target == {target}'}]},
    })

    found, missing, replaced = collect_main_override_board_paths(tmp_path)

    assert found == ([('espressif/esp_boards', local.resolve())] if active else [])
    assert missing == []
    assert replaced == ({'espressif/esp_boards'} if active else set())
    assert 'IDF_TARGET' not in os.environ
