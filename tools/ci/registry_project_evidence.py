# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

"""Verify project manifests against published Registry component dependencies."""

from urllib.parse import quote

from idf_component_tools.manifest.models import DependencyItem
from idf_component_tools.semver import SimpleSpec, Version
from idf_component_tools.utils import canonical_component_name

from registry_dependents import BMGR, REGISTRY_URL, is_official_registry


def uses_alternate_source(declaration):
    if not isinstance(declaration, dict):
        return False
    if any(key in declaration for key in ('path', 'override_path', 'git')):
        return True
    return any(key in declaration and not is_official_registry(declaration[key])
               for key in ('registry_url', 'service_url'))


def _classify_component(name, declaration, releases, manager_source_overridden):
    record = {'component': name, 'requirement': '(unavailable)'}
    fields = declaration if isinstance(declaration, dict) else {'version': declaration}
    if fields.get('require') is False or fields.get('require') == 'no':
        return None
    if uses_alternate_source(fields):
        # Local paths, Git refs and private registry URLs are not public version evidence.
        return dict(record, reason='Manifest selects an alternate or unverified component source')
    try:
        requirement = fields.get('version', '*')
        if not isinstance(requirement, str):
            raise ValueError
        spec = SimpleSpec(requirement)
    except ValueError:
        return dict(record, reason='Invalid registry version requirement')
    record['requirement'] = requirement.rstrip('\n')
    if fields.get('rules') or fields.get('matches'):
        return dict(record, reason='Manifest uses conditional dependency rules or matches')
    try:
        # Validate build visibility and pre_release without evaluating manifest conditions
        # or instantiating a source that can inspect the local ESP-IDF environment.
        dependency = DependencyItem.model_validate(fields)
    except (TypeError, ValueError):
        return dict(record, reason='Invalid manifest dependency fields')
    if dependency.public is not None and dependency.require is not None:
        return dict(record, reason='Manifest sets both public and require')

    allow_prerelease = dependency.pre_release or spec.contains_prerelease
    matching = []
    for published in releases:
        try:
            version = Version(published)
        except (TypeError, ValueError):
            return dict(record, reason='Catalogue contains an invalid published version')
        if (allow_prerelease or not version.prerelease) and spec.match(version):
            matching.append((version.precedence_key, published))
    if not matching:
        return dict(record, reason='No eligible published version matches the requirement')
    versions = [published for _, published in sorted(matching)]
    if all(releases[version] is False for version in versions):
        return None
    if any(releases[version] is not True for version in versions):
        return dict(record, reason='Only some matching versions unconditionally require Board Manager')
    if manager_source_overridden:
        return dict(record, reason='Manifest selects an alternate or unverified Board Manager source')
    registry_url = f'{REGISTRY_URL}/components/{name}/versions/{quote(versions[-1], safe="")}/dependencies'
    return dict(record, versions=versions, registry_url=registry_url)


def registry_project_evidence(dependencies, catalogue):
    """Return confirmed one-hop dependencies and candidates that need review.

    The catalogue maps each known Registry component to all its non-yanked releases.
    A true value means that release unconditionally requires Board Manager from the
    official registry. A manifest qualifies when every eligible matching release does.
    """
    declarations = {}
    manager_source_overridden = False
    for raw_name, declaration in dependencies.items():
        if not isinstance(raw_name, str) or raw_name.lower() == 'idf':
            continue
        name = canonical_component_name(raw_name)
        if name == BMGR:
            manager_source_overridden = manager_source_overridden or uses_alternate_source(declaration)
        elif name in catalogue:
            declarations.setdefault(name, []).append(declaration)

    confirmed, pending = [], []
    for name, entries in sorted(declarations.items()):
        if len(entries) != 1:
            pending.append({'component': name, 'requirement': '(multiple)',
                            'reason': 'Manifest declares the same component under multiple names'})
            continue
        record = _classify_component(name, entries[0], catalogue[name], manager_source_overridden)
        if record is None:
            continue
        if 'reason' in record:
            pending.append(record)
        else:
            confirmed.append(record)
    return confirmed, pending
