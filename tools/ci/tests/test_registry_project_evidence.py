# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from registry_project_evidence import registry_project_evidence


PACK = 'waveshare/waveshare_boards'
BOARD_MANAGER = 'espressif/esp_board_manager'
REGISTRY = 'https://components.espressif.com'
RELEASES = {'0.3.10': True, '0.1.0': False, '0.2.0': True, '0.4.0': True, '0.3.5': True}


class RegistryProjectEvidenceTests(unittest.TestCase):
    def test_waveshare_ranges_prove_every_matching_version_and_link_the_newest(self):
        for requirement, versions in (
            ('>=0.2.0', ['0.2.0', '0.3.5', '0.3.10', '0.4.0']),
            ('^0.3.5', ['0.3.5', '0.3.10']),
        ):
            with self.subTest(requirement=requirement):
                confirmed, pending = registry_project_evidence({PACK: requirement}, {PACK: RELEASES})
                self.assertEqual(pending, [])
                self.assertEqual(confirmed, [{
                    'component': PACK,
                    'requirement': requirement,
                    'versions': versions,
                    'registry_url': f'{REGISTRY}/components/{PACK}/versions/{versions[-1]}/dependencies',
                }])

    def test_default_namespace_and_exact_names_survive_another_direct_declaration(self):
        espressif_pack = 'espressif/esp_boards'
        catalogue = {PACK: RELEASES, espressif_pack: {'1.0.0': True}}
        dependencies = {BOARD_MANAGER: '*', 'idf': '>=5.4', 'waveshare_boards': '*',
                        'elsewhere/esp_boards': '*', 'waveshare__waveshare_boards': '*',
                        PACK.upper(): '^0.3.5', 'esp_boards': {}}
        confirmed, pending = registry_project_evidence(dependencies, catalogue)
        self.assertEqual([(row['component'], row['requirement']) for row in confirmed],
                         [(espressif_pack, '*'), (PACK, '^0.3.5')])
        self.assertEqual(pending, [])
        self.assertEqual(registry_project_evidence({'waveshare_boards': '*'}, catalogue), ([], []))

    def test_mixed_version_range_and_no_matching_release_remain_pending(self):
        for requirement in ('*', '^9.0.0'):
            with self.subTest(requirement=requirement):
                confirmed, pending = registry_project_evidence({PACK: requirement}, {PACK: RELEASES})
                self.assertEqual(confirmed, [])
                self.assertEqual(len(pending), 1)
                self.assertEqual(set(pending[0]), {'component', 'requirement', 'reason'})
                self.assertEqual(pending[0]['component'], PACK)
                self.assertEqual(pending[0]['requirement'], requirement)
                self.assertTrue(pending[0]['reason'])
        self.assertEqual(registry_project_evidence({PACK: '0.1.0'}, {PACK: RELEASES}), ([], []))

    def test_both_registry_url_keys_accept_public_registry_and_legacy_endpoints(self):
        for key in ('service_url', 'registry_url'):
            for url in (REGISTRY, REGISTRY + '/', REGISTRY + '/api', 'https://api.components.espressif.com/'):
                with self.subTest(key=key, url=url):
                    deps = {PACK: {'version': '0.2.0', key: url}}
                    confirmed, pending = registry_project_evidence(deps, {PACK: RELEASES})
                    self.assertEqual([row['component'] for row in confirmed], [PACK])
                    self.assertEqual(pending, [])

    def test_alternative_sources_produce_only_safe_review_records(self):
        secret = 'sensitive-fixture'
        foreign_url = f'https://user:{secret}@registry.example.org'
        for source in ({'git': foreign_url, 'version': f'1.0.0-{secret}'},
                       {'path': '../' + secret}, {'override_path': '../' + secret},
                       {'service_url': foreign_url}, {'registry_url': foreign_url},
                       {'registry_url': REGISTRY, 'service_url': foreign_url},
                       {'service_url': f'{REGISTRY}/{secret}'},
                       {'service_url': f'{REGISTRY}?token={secret}'},
                       {'registry_url': f'{REGISTRY}.example.org'}, {'service_url': None},
                       {'registry_url': None},
                       {'registry_url': f'https://{secret}@components.espressif.com'}):
            with self.subTest(fields=tuple(source)):
                output = io.StringIO()
                with redirect_stdout(output), redirect_stderr(output):
                    confirmed, pending = registry_project_evidence({PACK: source}, {PACK: RELEASES})
                self.assertEqual(confirmed, [])
                self.assertEqual(len(pending), 1)
                self.assertNotIn(secret, repr(pending) + output.getvalue())

    def test_explicit_board_manager_source_in_the_same_manifest_makes_the_chain_uncertain(self):
        for override in ({'path': 'local-copy'}, {'override_path': 'local-copy'}, {'git': 'private-ref'},
                         {'service_url': 'https://registry.example.org'}):
            with self.subTest(override=override):
                confirmed, pending = registry_project_evidence(
                    {PACK: '0.2.0', 'esp_board_manager': override}, {PACK: RELEASES})
                self.assertEqual(confirmed, [])
                self.assertEqual([row['component'] for row in pending], [PACK])

    def test_conflicting_canonical_declarations_require_review(self):
        name = 'espressif/esp_boards'
        deps = {name: {'path': 'elsewhere'}, 'esp_boards': '^0.3.5'}
        confirmed, pending = registry_project_evidence(deps, {name: RELEASES})
        self.assertEqual(confirmed, [])
        self.assertEqual([row['component'] for row in pending], [name])

    def test_private_requirements_count_and_disabled_requirements_are_omitted(self):
        for attributes in ({'require': 'private'}, {'require': 'public'}, {'public': False},
                           {'public': True}, {'rules': [], 'matches': []}):
            with self.subTest(attributes=attributes):
                confirmed, pending = registry_project_evidence(
                    {PACK: dict(attributes, version='^0.3.5')}, {PACK: RELEASES})
                self.assertEqual([row['component'] for row in confirmed], [PACK])
                self.assertEqual(pending, [])
        for value in ('no', False):
            with self.subTest(require=value):
                self.assertEqual(registry_project_evidence(
                    {PACK: {'require': value, 'version': '^0.3.5'}}, {PACK: RELEASES}), ([], []))

    def test_conditions_do_not_evaluate_a_target_or_publish_the_expression(self):
        for field in ('rules', 'matches'):
            with self.subTest(field=field):
                deps = {PACK: {'version': '0.2.0', field: [{'if': 'sensitive-fixture', 'version': '0.1.0'}]}}
                confirmed, pending = registry_project_evidence(deps, {PACK: RELEASES})
                self.assertEqual(confirmed, [])
                self.assertEqual(len(pending), 1)
                self.assertNotIn('sensitive-fixture', repr(pending))

    def test_prereleases_need_opt_in_or_an_explicit_prerelease_constraint(self):
        catalogue = {PACK: {'1.0.0': True, '1.1.0-beta.1': False}}
        for requirement in ('>=1.0.0', {'version': '>=1.0.0', 'pre_release': False}):
            with self.subTest(requirement=requirement):
                confirmed, pending = registry_project_evidence({PACK: requirement}, catalogue)
                self.assertEqual(confirmed[0]['versions'], ['1.0.0'])
                self.assertEqual(pending, [])
        confirmed, pending = registry_project_evidence(
            {PACK: {'version': '>=1.0.0', 'pre_release': True}}, catalogue)
        self.assertEqual(confirmed, [])
        self.assertEqual(len(pending), 1)
        confirmed, pending = registry_project_evidence(
            {PACK: '==1.1.0-beta.1'}, {PACK: {'1.1.0-beta.1': True}})
        self.assertEqual(confirmed[0]['versions'], ['1.1.0-beta.1'])
        self.assertEqual(pending, [])

    def test_idf_revision_is_a_distinct_ordered_version_including_exact_pins(self):
        catalogue = {PACK: {'1.0.1': False, '1.0.0~12': True, '1.0.0~2': True, '1.0.0': False}}
        for requirement, versions in [('==1.0.0~2', ['1.0.0~2']),
                                      ('>1.0.0,<1.0.1', ['1.0.0~2', '1.0.0~12'])]:
            with self.subTest(requirement=requirement):
                confirmed, pending = registry_project_evidence({PACK: requirement}, catalogue)
                self.assertEqual(confirmed[0]['versions'], versions)
                self.assertTrue(confirmed[0]['registry_url'].endswith(f'/{versions[-1]}/dependencies'))
                self.assertEqual(pending, [])
        self.assertEqual(registry_project_evidence({PACK: '==1.0.0'}, catalogue), ([], []))

    def test_invalid_requirement_and_unsupported_fields_fail_closed_without_leaking_values(self):
        secret = 'sensitive-fixture'
        for declaration in (None, [secret], 1.25, f'https://example.org/{secret}',
                            {'version': {'nested': secret}}, {'if': secret, 'version': '0.2.0'},
                            {'version': '0.2.0', 'pre_release': secret},
                            {'version': '0.2.0', 'require': secret},
                            {'version': '0.2.0', 'public': True, 'require': 'private'}):
            with self.subTest(declaration=declaration):
                output = io.StringIO()
                with redirect_stdout(output), redirect_stderr(output):
                    confirmed, pending = registry_project_evidence({PACK: declaration}, {PACK: RELEASES})
                self.assertEqual(confirmed, [])
                self.assertEqual(len(pending), 1)
                self.assertNotIn(secret, repr(pending) + output.getvalue())


if __name__ == '__main__':
    unittest.main()
