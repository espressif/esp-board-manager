# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

"""Verify direct, locked and one-hop registry evidence at a pinned project revision."""

from fnmatch import fnmatchcase
from pathlib import PurePosixPath
import re
from urllib.parse import quote

import yaml

from discover_board_stats import CollectionError


MANIFEST = 'idf_component.yml'
LOCK = 'dependencies.lock'
MANAGER = 'espressif/esp_board_manager'
OPAQUE_MODES = ('120000', '160000')  # Symlink or Git submodule.


class _DependencyLoader(yaml.SafeLoader):
    """Keep legacy YAML values but flag duplicate explicit keys before expanding merges."""

    duplicate_keys = False

    def construct_mapping(self, node, deep=False):
        keys = [(key.tag, key.value) for key, _ in node.value
                if isinstance(key, yaml.ScalarNode) and key.tag != 'tag:yaml.org,2002:merge']
        if len(keys) != len(set(keys)):
            self.duplicate_keys = True
        return super().construct_mapping(node, deep=deep)


def _dependencies(document):
    deps = document.get('dependencies') if isinstance(document, dict) else None
    return deps if isinstance(deps, dict) else {}


def _direct_kind(document, filename):
    deps = _dependencies(document)
    if MANAGER in deps or 'esp_board_manager' in deps:
        return 'direct' if filename == MANIFEST else 'resolved'
    return None


def _parse(content):
    if content is None:
        return None, False
    loader = _DependencyLoader(content)
    try:
        return loader.get_single_data(), loader.duplicate_keys
    except yaml.YAMLError as error:
        raise CollectionError('Invalid dependency YAML') from error
    finally:
        loader.dispose()


def dependency_kind(content, filename):
    return _direct_kind(_parse(content)[0], filename)


def is_project_evidence(path, excluded_paths):
    return not any(fnmatchcase('/' + path, pattern) for pattern in excluded_paths)


def _queries(client, registry):
    for filename in (MANIFEST, LOCK):
        yield filename, client.search(filename)
    # A complete lock containing a transitive manager dependency already matches the search above.
    for name in sorted({component.split('/')[1] for component in registry}):
        yield MANIFEST, client.search_query('{} filename:{} in:file'.format(name, MANIFEST))


def _candidate_repositories(client, excluded, excluded_paths, registry):
    paths = {}
    for filename, hits in _queries(client, registry):
        for hit in hits:
            repo, path = hit['repository']['full_name'], hit['path']
            if repo.lower() not in excluded and PurePosixPath(path).name == filename and is_project_evidence(path, excluded_paths):
                paths.setdefault(repo, set()).add(path)
    repositories = {}
    for name, matches in paths.items():
        info = client.repository(name)
        if (not info or info['full_name'].lower() in excluded or info.get('private')
                or info.get('fork') or info.get('is_template')):
            continue
        repositories.setdefault(info['id'], (info, set()))[1].update(matches)
    return sorted(repositories.values(), key=lambda entry: entry[0]['full_name'].lower())


def _project_root(path):
    parent = PurePosixPath(path).parent
    if parent.name == 'main':
        return parent.parent
    if parent.parent.name == 'components':
        return parent.parent.parent
    return parent


class _Project:
    def __init__(self, client, info, paths):
        self.client = client
        self.repo = info['full_name']
        self.revision = client.default_revision(self.repo, info['default_branch'])
        self.documents = {}
        self.blobs = {}
        self.duplicate_blobs = set()
        self.index = None
        self.tree_checked = False
        self.candidates = paths
        self.component_manifests = {}
        self.component_dir_names = set()
        self.overrides = {}
        self.cmakes = {}
        self.variant_lock_roots = set()

    def load_context(self):
        if self.tree_checked:
            return
        entries = self.client.tree(self.repo, self.revision, allow_truncated=True)
        self.tree_checked = True
        if entries is None:
            return
        self.index = {}
        for item in entries:
            path = PurePosixPath(item['path'])
            if re.fullmatch(r'dependencies(?:\.lock[._-].+|[._-].+\.lock)', path.name):
                self.variant_lock_roots.add(path.parent)
            if path.name in (MANIFEST, LOCK, 'CMakeLists.txt') or item.get('mode') in OPAQUE_MODES:
                self.index[item['path']] = item
            if path.name == 'CMakeLists.txt':
                self.component_dir_names.add(path.parent.name)
            elif item.get('mode') in OPAQUE_MODES:
                self.component_dir_names.add(path.name)
            if path.name == MANIFEST and path.parent.parent.name == 'components':
                self.component_manifests.setdefault(_project_root(path), set()).add(str(path))
        for path in self.candidates:
            if PurePosixPath(path).name == MANIFEST and path in self.index:
                self.component_manifests.setdefault(self.application_root(path), set()).add(path)

    def cmake(self, root):
        if root not in self.cmakes:
            path = str(root / 'CMakeLists.txt')
            content = self.client.content(self.repo, path, self.revision)[0] if self.index and path in self.index else ''
            self.cmakes[root] = re.sub(r'(?m)^\s*#[^\n]*', '', content or '')
        return self.cmakes[root]

    def application_root(self, path):
        conventional = _project_root(path)
        if self.index is None:
            return conventional
        for parent in (conventional, *conventional.parents):
            if (str(parent / LOCK) in self.index or parent in self.variant_lock_roots
                    or str(parent / 'main' / MANIFEST) in self.index
                    or 'tools/cmake/project.cmake' in self.cmake(parent)):
                return parent
        return conventional

    def document(self, path):
        if path not in self.documents:
            tree = self.index
            sha = tree.get(path, {}).get('sha') if tree is not None else None
            if tree is not None and path not in tree:
                value = None, None
            elif sha in self.blobs:
                value = self.blobs[sha], sha
            else:
                content, fetched_sha = self.client.content(self.repo, path, self.revision)
                if sha and tree[path].get('mode') != '120000' and fetched_sha != sha:
                    raise CollectionError('Pinned tree and file disagree: {}/{}'.format(self.repo, path))
                sha = fetched_sha
                try:
                    document, duplicates = _parse(content)
                    value = document, sha
                    if duplicates:
                        self.duplicate_blobs.add(sha)
                except CollectionError:
                    raise CollectionError('Invalid dependency YAML: {}/{}'.format(self.repo, path)) from None
                if sha:
                    self.blobs[sha] = value[0]
            self.documents[path] = value
        return self.documents[path]

    def has_local_component(self, root, component):
        components = root / 'components'
        if self.index.get(str(components), {}).get('mode') in OPAQUE_MODES:
            return True
        names = {component.split('/')[1], component.replace('/', '__')}
        for name in names:
            directory = str(components / name)
            if directory + '/CMakeLists.txt' in self.index or self.index.get(directory, {}).get('mode') in OPAQUE_MODES:
                return True
        # CMake may compute extra directories. Defer if a matching local component could be selected.
        return bool(names & self.component_dir_names and re.search(r'\bEXTRA_COMPONENT_DIRS\b', self.cmake(root), re.I))

    def override_names(self, root):
        if root not in self.overrides:
            files = [str(root / MANIFEST), str(root / 'main' / MANIFEST), *self.component_manifests.get(root, ())]
            names = set()
            for path in files:
                document, sha = self.document(path)
                names.update({'*'} if sha in self.duplicate_blobs else _override_names(document))
            self.overrides[root] = names
        return self.overrides[root]

    def proof(self, path, sha, kind):
        return {'path': path, 'kind': kind, 'blob_sha': sha, 'url': 'https://github.com/{}/blob/{}/{}'.format(
            self.repo, self.revision, quote(path, safe='/'))}


def _override_names(document):
    from registry_project_evidence import canonical_component_name, uses_alternate_source
    if not isinstance(document, dict):
        return set()
    overrides = document.get('overrides') or []
    if not isinstance(overrides, list) or any(not isinstance(item, dict) for item in overrides):
        return {'*'}
    targets = {key for item in overrides for key in item}
    targets.update(name for name, fields in _dependencies(document).items() if uses_alternate_source(fields))
    return {canonical_component_name(name) for name in targets if isinstance(name, str)}


def _registry_proofs(project, path, document, sha, registry, excluded_paths, pending):
    from registry_project_evidence import registry_project_evidence
    confirmed, uncertain = registry_project_evidence(_dependencies(document), registry)
    if not (confirmed or uncertain):
        return []
    # Load the tree only for actual candidate declarations, including ones needing lock evidence.
    project.load_context()
    root = project.application_root(path)
    lock_path = str(root / LOCK)
    lock_doc, lock_sha = project.document(lock_path) if is_project_evidence(lock_path, excluded_paths) else (None, None)
    custom_lock = root in project.variant_lock_roots or re.search(r'\bDEPENDENCIES_LOCK\b', project.cmake(root), re.I)
    if not custom_lock and lock_sha and lock_sha not in project.duplicate_blobs and _direct_kind(lock_doc, LOCK):
        return [project.proof(lock_path, lock_sha, 'resolved')]
    proofs = []
    for item in confirmed:
        component = item['component']
        if custom_lock:
            reason = 'Project uses a custom or target-specific dependency lock'
        elif sha in project.duplicate_blobs or lock_sha in project.duplicate_blobs:
            reason = 'Duplicate YAML keys in the project evidence'
        elif lock_sha:
            reason = 'Project lock does not record ESP Board Manager'
        elif project.index is None:
            reason = 'Local overrides could not be checked in the incomplete repository tree'
        elif project.override_names(root).intersection({MANAGER, component, '*'}):
            reason = 'Project overrides a component in the registry dependency chain'
        elif any(project.has_local_component(root, name) for name in (component, MANAGER)):
            reason = 'Local project component can replace the registry release'
        else:
            proofs.append(dict(project.proof(path, sha, 'indirect'), **item))
            continue
        uncertain.append({'component': component, 'requirement': item['requirement'], 'reason': reason})
    if pending is not None:
        for item in uncertain:
            pending.append(dict(item, repository=project.repo, url=project.proof(path, sha, 'indirect')['url'], path=path))
    return proofs


def collect_projects(client, excluded, excluded_paths=(), *, registry=None, pending=None):
    """Count each repository ID once, preserving distinct pinned evidence paths."""
    registry = registry or {}
    excluded = {repo.lower() for repo in excluded}
    result = []
    for info, paths in _candidate_repositories(client, excluded, excluded_paths, registry):
        project = _Project(client, info, paths)
        evidence = {}
        for path in sorted(paths):
            document, sha = project.document(path)
            filename = PurePosixPath(path).name
            kind = _direct_kind(document, filename)
            if kind:
                evidence[path, ''] = project.proof(path, sha, kind)
            elif registry and filename == MANIFEST:
                for item in _registry_proofs(project, path, document, sha, registry, excluded_paths, pending):
                    evidence[item['path'], item.get('component', '')] = item
        if evidence:
            result.append({'repository_id': info['id'], 'repository': project.repo,
                           'url': 'https://github.com/' + project.repo, 'revision': project.revision,
                           'evidence': [evidence[key] for key in sorted(evidence)]})
    return result
