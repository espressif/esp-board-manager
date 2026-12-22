# SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
# SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
#
# See LICENSE file for details.

"""
Resolve local board scan roots and registry overrides from the main component manifest.

Only dependencies whose *component slug* looks like a board/boards pack are considered, so
normal overrides (gmf_core, esp_capture, …) are not scanned.
"""

import os
from pathlib import Path
from string import Template
from typing import Any, Dict, List, Optional, Set, Tuple

from .yaml_utils import load_yaml_safe

MAIN_IDF_COMPONENT_FILENAMES = ('idf_component.yml', 'idf_component.yaml')


def dependency_name_suggests_main_override_board_scan(dep_key: str) -> bool:
    """Return True if dependency name should trigger board scan for its local override path.

    Heuristic (slug = part after last '/', lowercased):
    - Contains ``_boards_`` or ends with ``_boards`` → board collection pack.
    - Contains ``_board_`` or ends with ``_board`` → single-board style pack.
    - Slugs containing ``board_manager`` are skipped so ``esp_board_manager`` is never scanned
      via this path (it would duplicate builtin ``boards/``).
    """
    if not isinstance(dep_key, str) or not dep_key.strip():
        return False
    slug = dep_key.split('/')[-1].lower()
    if 'board_manager' in slug:
        return False
    if '_boards_' in slug or slug.endswith('_boards'):
        return True
    if '_board_' in slug or slug.endswith('_board'):
        return True
    return False


def registry_component_name(name: str) -> str:
    """Return the Component Manager identity of a named registry dependency."""
    component = name.lower()
    return component if '/' in component else f'espressif/{component}'


def explicit_idf_target(idf_target: Optional[str] = None) -> Optional[str]:
    """Get a target supplied through the environment, the CLI or assist."""
    from ..sdkconfig_manager import SDKConfigManager

    return SDKConfigManager.normalize_idf_target_string(
        os.environ.get('IDF_TARGET') or idf_target or os.environ.get('ESP_BMGR_BOOTSTRAP_TARGET')
    )


def _project_target(project_root: Path) -> Optional[str]:
    """Get the last project target before CMake has set IDF_TARGET."""
    from ..sdkconfig_manager import SDKConfigManager

    for name in ('sdkconfig', 'sdkconfig.defaults', 'components/gen_bmgr_codes/board_manager.defaults'):
        target = SDKConfigManager.parse_idf_target_from_sdkconfig_file(str(project_root / name))
        if target:
            return SDKConfigManager.normalize_idf_target_string(target)
    return None


def _dependency_is_active(
    spec: Dict[str, Any], target: Optional[str], fallback_project: Optional[Path],
) -> Optional[bool]:
    """Return None if the conditions cannot be resolved before board selection."""
    matches = spec.get('matches') or []
    rules = spec.get('rules') or []
    if not matches and not rules:
        return True

    try:
        from idf_component_tools.build_system_tools import get_idf_version
        from idf_component_tools.errors import MissingKconfigError, RunningEnvironmentError
        from idf_component_tools.manifest.models import OptionalRequirement
    except ImportError:
        # The standalone generator can run without Component Manager.
        return None

    previous_target = os.environ.get('IDF_TARGET')
    try:
        clauses = [item['if'] for item in matches + rules]
        # Avoid evaluating against the placeholder values "unknown" and "0.0.0".
        if any('idf_version' in clause for clause in clauses):
            get_idf_version()
        if any('target' in clause for clause in clauses):
            if not target and fallback_project is not None:
                target = _project_target(fallback_project)
            if not target:
                return None
            os.environ['IDF_TARGET'] = target
        requirement = OptionalRequirement(matches=matches, rules=rules)
        return requirement.version_spec_if_meet_conditions('*') is not None
    except (KeyError, TypeError, ValueError, OSError, MissingKconfigError, RunningEnvironmentError):
        return None
    finally:
        if previous_target is None:
            os.environ.pop('IDF_TARGET', None)
        else:
            os.environ['IDF_TARGET'] = previous_target


def collect_main_override_board_paths(
    project_root: Path, *, idf_target: Optional[str] = None, defer_target: bool = False,
) -> Tuple[List[Tuple[str, Path]], List[Tuple[str, str]], Set[str]]:
    """Collect local board roots, invalid paths and replaced managed component names.

    Resolution rules (cross-platform via :class:`pathlib.Path`):

    - **Relative** paths are resolved against ``{project_root}/main`` (same as typical IDF
      ``override_path`` usage).
    - **Absolute** paths (POSIX ``/...``, Windows ``C:\\...`` / ``C:/...``) ignore ``main/`` and
      resolve from the filesystem root; the right-hand path wins when joining with ``main_dir``.
    - A leading ``~`` or ``~user`` is expanded via :meth:`Path.expanduser` before resolving.

    The first list includes existing roots for local ``path`` and ``override_path``
    dependencies with active or unresolved conditions. With ``defer_target``, keep all candidates
    for target-dependent conditions, including multiple dependencies pointing at the same root.
    The caller can then resolve the conditions for each board's target.
    The second list reports local paths that could not be resolved to a directory.

    Only an active ``override_path`` pointing to an existing directory replaces the
    cached managed component. Use the dependency's full registry name for that check.
    """
    main_dir = project_root / 'main'
    seen_resolved: Set[Tuple[str, Path]] = set()
    seen_missing: Set[str] = set()
    ordered: List[Tuple[str, Path]] = []
    missing: List[Tuple[str, str]] = []
    replaced_components: Set[str] = set()
    target = explicit_idf_target(idf_target)
    fallback_project = None if defer_target else project_root

    for fname in MAIN_IDF_COMPONENT_FILENAMES:
        yml_path = main_dir / fname
        if not yml_path.is_file():
            continue
        data = load_yaml_safe(yml_path)
        if not data or not isinstance(data, dict):
            continue
        deps = data.get('dependencies')
        if not isinstance(deps, dict):
            continue
        for dep_name, spec in deps.items():
            if not isinstance(dep_name, str) or not isinstance(spec, dict) or spec.get('git'):
                continue
            if not dependency_name_suggests_main_override_board_scan(dep_name):
                continue
            override_path = spec.get('override_path')
            raw = override_path if override_path not in (None, '') else spec.get('path')
            if not isinstance(raw, str) or not raw.strip():
                continue
            active = _dependency_is_active(spec, target, fallback_project)
            if active is False:
                continue
            raw_s = raw.strip()
            try:
                expanded = Template(raw_s).substitute(os.environ)
                if not expanded.strip():
                    raise ValueError('Empty local path')
                candidate = Path(expanded).expanduser()
                resolved = (main_dir / candidate).resolve()
                is_directory = resolved.is_dir()
            except (KeyError, OSError, RuntimeError, ValueError):
                is_directory = False
            if not is_directory:
                if raw_s not in seen_missing:
                    seen_missing.add(raw_s)
                    missing.append((dep_name, raw_s))
                continue
            if active is True and override_path:
                replaced_components.add(registry_component_name(dep_name))
            root_key = (dep_name if defer_target else '', resolved)
            if root_key not in seen_resolved:
                seen_resolved.add(root_key)
                ordered.append((dep_name, resolved))

    return ordered, missing, replaced_components
