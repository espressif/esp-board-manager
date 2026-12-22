# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect_ecosystem_stats as stats


PACK = 'waveshare/waveshare_boards'
BMGR = 'espressif/esp_board_manager'
RELEASES = {PACK: {'0.2.0': True, '0.3.5': True}}
REVISION = 'a' * 40


def manifest(deps, **other):
    return json.dumps(dict(other, dependencies=deps))


class RepositorySearch:
    """A code-search index and the independently pinned repository files."""

    def __init__(self):
        self.hits = {}
        self.files = {}
        self.reads = []
        self.queries = []
        self.repos = {}

    def add(self, repo, path, content, *search_terms):
        self.files[repo, path] = content
        self.repos.setdefault(repo, {'id': len(self.repos) + 1, 'full_name': repo, 'default_branch': 'main'})
        for term in search_terms:
            self.hits.setdefault((term, Path(path).name), []).append({'repository': {'full_name': repo}, 'path': path})

    def search(self, filename):
        return self.hits.get(('esp_board_manager', filename), [])

    def search_query(self, query):
        self.queries.append(query)
        term, filename, _ = query.split()
        return self.hits.get((term, filename.removeprefix('filename:')), [])

    def repository(self, repo):
        return self.repos[repo]

    def default_revision(self, repo, branch):
        return REVISION

    def content(self, repo, path, revision):
        assert revision == REVISION
        self.reads.append((repo, path))
        content = self.files.get((repo, path))
        return (content, self.sha(content)) if content is not None else (None, None)

    @staticmethod
    def sha(content):
        return hashlib.sha1(content.encode()).hexdigest()

    def tree(self, repo, revision, *, allow_truncated=False):
        assert revision == REVISION
        return [{'type': 'blob', 'mode': '100644', 'path': path, 'sha': self.sha(content)}
                for (owner, path), content in self.files.items() if owner == repo]


class IndirectProjectTests(unittest.TestCase):
    def test_full_scan_adds_a_bounded_search_allowance_for_registry_discovery(self):
        board_scan = stats.PartitionedGitHubClient()
        full_scan = stats.PartitionedGitHubClient(registry_search=True)
        self.assertGreater(full_scan.REGISTRY_SEARCH_ALLOWANCE, 0)
        with patch.object(stats.GitHubClient, '_before_search_request'):
            board_scan.search_requests = board_scan.SEARCH_REQUEST_LIMIT
            with self.assertRaisesRegex(stats.CollectionError, 'search request budget'):
                board_scan._before_search_request()
            full_scan.search_requests = full_scan.SEARCH_REQUEST_LIMIT
            for _ in range(full_scan.REGISTRY_SEARCH_ALLOWANCE):
                full_scan._before_search_request()
            with self.assertRaisesRegex(stats.CollectionError, 'search request budget'):
                full_scan._before_search_request()

    def test_both_waveshare_projects_are_discovered_without_manager_search_hits(self):
        client = RepositorySearch()
        for board, example, requirement in [('DB', '09_board_manager', '^0.3.5'),
                                            ('DB-POE-ETH', '15_hw_console', '>=0.2.0')]:
            repo = 'waveshareteam/ESP32-P4-WIFI6-' + board
            path = 'examples/esp-idf/' + example + '/main/idf_component.yml'
            client.add(repo, path, manifest({PACK: requirement}), 'waveshare_boards')
        self.assertEqual(stats.collect_projects(client, []), [])
        projects = stats.collect_projects(client, [], registry=RELEASES)
        self.assertEqual([p['repository'] for p in projects], sorted(client.repos))
        proofs = [p['evidence'][0] for p in projects]
        self.assertEqual([e['versions'] for e in proofs], [['0.3.5'], ['0.2.0', '0.3.5']])
        for p, proof in zip(projects, proofs):
            self.assertEqual(proof['kind'], 'indirect')
            self.assertEqual(proof['component'], PACK)
            self.assertIn('/blob/' + REVISION + '/', proof['url'])
            self.assertIn('/' + PACK + '/versions/', proof['registry_url'])
            self.assertEqual(client.reads.count((p['repository'], proof['path'])), 1)

    def test_scoped_lock_is_authoritative_and_sibling_examples_do_not_share_it(self):
        client = RepositorySearch()
        data = manifest({PACK: '*'})
        client.add('user/locked', 'examples/demo/main/idf_component.yml', data, 'waveshare_boards')
        client.add('user/locked', 'examples/demo/dependencies.lock', manifest({PACK: {'version': '0.2.0'}}))
        client.add('user/other', 'examples/demo/main/idf_component.yml', data, 'waveshare_boards')
        client.add('user/other', 'examples/separate/dependencies.lock', manifest({'other/name': {}}))
        client.add('user/mixed', 'app/components/gui/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/mixed', 'app/dependencies.lock', manifest({BMGR: {'version': '0.7.5'}, PACK: {'version': '0.3.5'}}))
        pending = []
        projects = stats.collect_projects(client, [], registry=RELEASES, pending=pending)
        self.assertEqual([p['repository'] for p in projects], ['user/mixed', 'user/other'])
        self.assertEqual([(e['kind'], e['path']) for e in projects[0]['evidence']], [('resolved', 'app/dependencies.lock')])
        self.assertEqual(projects[1]['evidence'][0]['kind'], 'indirect')
        self.assertIn('user/locked', [p['repository'] for p in pending])

    def test_one_repo_id_and_one_file_across_queries_filters_and_pending(self):
        client = RepositorySearch()
        client.add('user/app', 'main/idf_component.yml', manifest({BMGR: '*'}), 'esp_board_manager')
        client.add('user/app', 'components/gui/idf_component.yml', manifest({PACK: '^0.3.5'}),
                   'esp_board_manager', 'waveshare_boards')
        client.add('user/fork', 'main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.repos['user/fork']['fork'] = True
        client.add('user/vendor', 'vendor/main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/pending', 'main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/mention', 'main/idf_component.yml', 'description: waveshare_boards', 'waveshare_boards')
        pending = []
        projects = stats.collect_projects(client, [], ['**/vendor/**'],
                                          registry={PACK: {'0.2.0': False, '0.3.5': True}}, pending=pending)
        self.assertEqual([p['repository'] for p in projects], ['user/app'])
        self.assertEqual(sorted(e['kind'] for e in projects[0]['evidence']), ['direct', 'indirect'])
        self.assertEqual([p['repository'] for p in pending], ['user/pending'])
        self.assertEqual(client.reads.count(('user/app', 'components/gui/idf_component.yml')), 1)

    def test_app_override_and_local_component_prevent_registry_inference(self):
        client = RepositorySearch()
        client.add('user/replaced', 'app/components/gui/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/replaced', 'app/main/idf_component.yml',
                   manifest({}, overrides=[{PACK.upper(): {'with': {'custom/pack': {'version': '*'}}}}]))
        client.add('user/local', 'app/main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/local', 'app/components/waveshare_boards/CMakeLists.txt', 'idf_component_register()')
        pending = []
        self.assertEqual(stats.collect_projects(client, [], registry=RELEASES, pending=pending), [])
        self.assertEqual({p['repository'] for p in pending}, {'user/local', 'user/replaced'})

    def test_sibling_component_override_is_scoped_to_the_same_application(self):
        client = RepositorySearch()
        for repo, app in [('user/replaced', 'first'), ('user/separate', 'other')]:
            client.add(repo, 'first/main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
            client.add(repo, app + '/components/display/idf_component.yml', manifest({
                PACK: {'override_path': '../../custom/panel'}}))
        pending = []
        projects = stats.collect_projects(client, [], registry=RELEASES, pending=pending)
        self.assertEqual([project['repository'] for project in projects], ['user/separate'])
        self.assertEqual([item['repository'] for item in pending], ['user/replaced'])

    def test_truncated_tree_still_accepts_a_pinned_lock_and_defers_manifest_only_inference(self):
        client = RepositorySearch()
        for repo in ('user/lock', 'user/no-lock'):
            client.add(repo, 'app/main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/lock', 'app/dependencies.lock', manifest({BMGR: {'version': '0.7.5'}}))
        pending = []
        with patch.object(client, 'tree', return_value=None):
            projects = stats.collect_projects(client, [], registry=RELEASES, pending=pending)
        self.assertEqual([project['repository'] for project in projects], ['user/lock'])
        self.assertEqual(projects[0]['evidence'][0]['kind'], 'resolved')
        self.assertEqual([item['repository'] for item in pending], ['user/no-lock'])

    def test_custom_component_directory_uses_enclosing_app_and_respects_nested_project(self):
        client = RepositorySearch()
        for repo in ('user/override', 'user/nested'):
            client.add(repo, 'app/dependencies.lock', manifest({'another/lib': {}}))
            client.add(repo, 'app/CMakeLists.txt', 'include($ENV{IDF_PATH}/tools/cmake/project.cmake)')
        client.add('user/override', 'app/extras/gui/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/nested', 'app/examples/display/CMakeLists.txt', 'include($ENV{IDF_PATH}/tools/cmake/project.cmake)')
        client.add('user/nested', 'app/examples/display/extras/gui/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        pending = []
        projects = stats.collect_projects(client, [], registry=RELEASES, pending=pending)
        self.assertEqual([p['repository'] for p in projects], ['user/nested'])
        self.assertEqual([p['repository'] for p in pending], ['user/override'])

    def test_submodule_and_duplicate_yaml_keys_cannot_prove_a_registry_release(self):
        client = RepositorySearch()
        client.add('user/module', 'app/main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/duplicate', 'main/idf_component.yml',
                   f'dependencies:\n  {PACK}: {{path: ./local}}\n  {PACK}: "*"\n', 'waveshare_boards')
        original = client.tree

        def tree(repo, ref, **kwargs):
            entries = original(repo, ref, **kwargs)
            if repo == 'user/module':
                entries.append({'type': 'commit', 'mode': '160000', 'path': 'app/components/waveshare_boards',
                                'sha': 'b' * 40})
            return entries

        pending = []
        with patch.object(client, 'tree', side_effect=tree):
            self.assertEqual(stats.collect_projects(client, [], registry=RELEASES, pending=pending), [])
        self.assertEqual({item['repository'] for item in pending}, {'user/module', 'user/duplicate'})

    def test_target_specific_lock_and_custom_lock_selection_need_review(self):
        client = RepositorySearch()
        for repo in ('user/target-lock', 'user/custom-lock'):
            client.add(repo, 'demo/main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/target-lock', 'demo/dependencies.lock.esp32p4', manifest({'unrelated': '*'}))
        client.add('user/custom-lock', 'demo/CMakeLists.txt',
                   'idf_build_set_property(DEPENDENCIES_LOCK "${CMAKE_SOURCE_DIR}/config/approved.lock")')
        pending = []
        self.assertEqual(stats.collect_projects(client, [], registry=RELEASES, pending=pending), [])
        self.assertEqual({p['repository'] for p in pending}, {'user/target-lock', 'user/custom-lock'})

    def test_extra_component_directories_use_the_app_lock_and_can_shadow_the_pack(self):
        client = RepositorySearch()
        client.add('user/nested-components', 'app/extra/components/display/idf_component.yml',
                   manifest({PACK: '*'}), 'waveshare_boards')
        client.add('user/nested-components', 'app/dependencies.lock', manifest({'other/pkg': {}}))
        for repo in ('user/local', 'user/other'):
            client.add(repo, 'app/main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
            client.add(repo, 'app/CMakeLists.txt', 'set(EXTRA_COMPONENT_DIRS local_components)')
        client.add('user/local', 'app/local_components/waveshare_boards/CMakeLists.txt', 'idf_component_register()')
        client.add('user/other', 'app/local_components/display/CMakeLists.txt', 'idf_component_register()')
        pending = []
        projects = stats.collect_projects(client, [], registry=RELEASES, pending=pending)
        self.assertEqual([p['repository'] for p in projects], ['user/other'])
        self.assertEqual({p['repository'] for p in pending}, {'user/nested-components', 'user/local'})

    def test_full_entry_point_loads_registry_and_stops_before_writing_if_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sources = root / 'sources.json'
            sources.write_text(json.dumps({'board_review_ledger': 'review.json', 'board_packs': [],
                                           'excluded_repositories': []}))
            (root / 'review.json').write_text('{}')
            (root / 'stats.json').write_text('previous scan')
            with patch.dict(os.environ, {'ECOSYSTEM_GITHUB_TOKEN': 'unused'}), \
                    patch.object(stats, 'discover_boards', return_value={}), \
                    patch('registry_dependents.load_registry_dependents', side_effect=stats.CollectionError('Registry unavailable')), \
                    patch.object(stats, 'collect_projects') as scan:
                self.assertEqual(stats.main(['--sources', str(sources), '--output', tmp]), 1)
                scan.assert_not_called()
            self.assertEqual((root / 'stats.json').read_text(), 'previous scan')

    def test_private_report_shows_both_links_and_uncounted_declarations(self):
        client = RepositorySearch()
        client.add('user/confirmed', 'main/idf_component.yml', manifest({PACK: '^0.3.5'}), 'waveshare_boards')
        client.add('user/unverified', 'main/idf_component.yml', manifest({PACK: '*'}), 'waveshare_boards')
        pending = []
        projects = stats.collect_projects(client, [], registry={PACK: {'0.2.0': False, '0.3.5': True}}, pending=pending)
        snapshot = {'updated_at': '2026-11-25T01:00:00Z', 'boards': {'count': 0, 'packs': []},
                    'projects': {'count': len(projects), 'repositories': projects, 'pending': pending}}
        with tempfile.TemporaryDirectory() as tmp:
            stats.write_report(snapshot, Path(tmp))
            report = (Path(tmp) / 'README.md').read_text()
        self.assertIn(projects[0]['evidence'][0]['url'], report)
        self.assertIn(projects[0]['evidence'][0]['registry_url'], report)
        self.assertIn('user/unverified', report)
        self.assertIn(pending[0]['reason'], report)
