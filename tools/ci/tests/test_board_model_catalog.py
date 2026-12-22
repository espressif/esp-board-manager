# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from archive_ecosystem_history import archive_history
from collect_ecosystem_stats import write_report
from ecosystem_history import build_history, render_changes
from public_ecosystem_stats import public_files
from publish_ecosystem_stats import validate_snapshot
from test_archive_ecosystem_history import Registry


def pack(repo, name, listed=False, chip='esp32s3', vendor='Vendor', declared=None, pair=None, tree=None,
         description=None):
    path = 'boards/' + name if name else ''
    board = declared or name
    origin = {'repository': repo, 'path': path, 'revision': 'a',
              'info': {'board': board, 'manufacturer': vendor}, 'tree_sha': tree or repo + name,
              'url': 'https://github.com/{}/tree/a/{}'.format(repo, path)}
    if pair:
        origin['files'] = {'board_devices.yaml': pair[0], 'board_peripherals.yaml': pair[1]}
    if description is not None:
        origin['info']['description'] = description
    definition = {'board': name or board, 'chip': chip, 'path': path, 'tree_sha': origin['tree_sha'], 'origins': [origin]}
    return {'component': repo, 'repository': repo, 'path': 'boards' if name else '', 'listed': listed,
            'revision': 'a', 'count': 1, 'boards': [definition['board']], 'definitions': [definition]}


def include(source, identifier):
    item = source['definitions'][0]
    return {'decision': 'include', 'id': identifier, 'reason': 'Previously confirmed',
            'selectors': [{'repository': source['repository'], 'path': item['path'], 'chip': item['chip']}]}


class BoardModelCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.registry = Registry()
        self.sequence = 0

    def collect(self, packs, decisions=(), mappings=()):
        self.sequence += 1
        self.registry.run['id'] = str(self.sequence)
        snapshot = {'schema_version': 1, 'updated_at': '2026-12-11T00:00:{:02d}Z'.format(self.sequence),
                    'boards': {'count': len(packs), 'packs': packs, 'discovery_enabled': True},
                    'projects': {'count': 0, 'repositories': []},
                    'board_filters': {'board_decisions': {'schema_version': 1, 'decisions': list(decisions)},
                                      'board_review_matches': list(mappings)}}
        before = copy.deepcopy(snapshot)
        write_report(snapshot, self.directory)
        self.assertEqual(before, snapshot)

    def scan(self, packs, decisions=()):
        self.collect(packs, decisions)
        history = archive_history(self.directory, self.directory / 'history', self.registry)
        result = validate_snapshot(self.directory)
        count = len(history['latest']['boards'])
        self.assertEqual(json.loads(public_files(result)['stats.json'])['supported_boards'], count)
        self.assertIn('适配的板卡: **{}**'.format(count), (self.directory / 'README.md').read_text())
        return history

    def test_listed_and_discovered_compare_with_all_existing_models_in_both_directions(self):
        old = pack('upstream/app', 'display_p4_v1', chip='esp32p4', declared='display_p4')
        manual = include(old, 'reviewed-display')
        known = pack('vendor/a', 'alpha', True)
        baseline = self.scan([old, known], [manual])
        old_ids = {x['id'] for x in baseline['latest']['boards']}
        incoming = [pack('vendor/b', 'display_p4_v1', True, chip='esp32p4'),
                    pack('other/app', 'alpha'), pack('other/vendor', 'unique'), pack('vendor/c', 'new', True)]
        full = [old, known] + incoming
        changed = self.scan(full, [manual])
        self.assertEqual({x['name'] for x in changed['entries'][-1]['added']['boards']}, {'unique', 'new'})
        self.assertEqual(changed['entries'][-1]['removed']['boards'], [])
        self.assertEqual({x['id'] for x in changed['latest']['boards'] if len(x['sources']) == 2}, old_ids)
        again = self.scan(list(reversed(full)), [manual])
        self.assertEqual(again['latest'], changed['latest'])
        self.assertIn('无变化', render_changes(again))
        self.assertEqual(archive_history(self.directory, self.directory / 'history', self.registry), again)
        migrated = self.scan(incoming, [manual])
        self.assertEqual({x['id'] for x in migrated['latest']['boards']}, {x['id'] for x in changed['latest']['boards']})
        self.assertIn('无变化', render_changes(migrated))

    def test_discovered_peers_and_listed_peers_share_rules_and_keep_chip_boundaries(self):
        packs = [pack('vendor/a', 'foo_v1', True), pack('vendor/b', 'foo_v1', True),
                 pack('vendor/c', 'bar'), pack('vendor/d', 'BAR'), pack('vendor/e', 'bar', chip='esp32p4')]
        first = self.scan(packs)
        self.assertEqual(sorted(len(x['sources']) for x in first['latest']['boards']), [1, 2, 2])
        self.assertEqual(first['latest'], self.scan(packs[::-1])['latest'])

    def test_prior_model_survives_a_complete_source_change_even_from_legacy_history(self):
        first = self.scan([pack('a/old', 'display_v1', declared='display')])
        previous = first['latest']['boards'][0]
        previous.pop('fingerprints', None)
        self.registry.history = first
        second = self.scan([pack('b/new', 'display_v1')])
        self.assertEqual(second['latest']['boards'][0]['id'], previous['id'])
        self.assertIn('无变化', render_changes(second))
        self.assertIn('b/new', second['latest']['boards'][0]['url'])
        third = self.scan([pack('c/new', 'different')])
        self.assertEqual(len(third['entries'][-1]['removed']['boards']), 1)
        self.assertEqual(len(third['entries'][-1]['added']['boards']), 1)

    def test_two_existing_models_cannot_be_joined_by_an_ambiguous_copy(self):
        a, b = pack('a/app', 'alpha'), pack('b/app', 'beta')
        ledger = [include(a, 'model-a'), include(b, 'model-b')]
        baseline = self.scan([a, b], ledger)
        next_run = self.scan([pack('other/copy', 'alpha', declared='beta'), a, b], ledger)
        self.assertEqual(baseline['latest'], next_run['latest'])
        self.assertEqual(validate_snapshot(self.directory)['boards']['decision_summary']['pending_count'], 1)

    def test_board_directory_and_manufacturer_prefix_do_not_create_duplicates(self):
        base = pack('vendor/pack', 'screen_1_75c', True)
        extra = pack('example/app', 'vendor_screen_1_75c')
        self.scan([base])
        current = self.scan([base, extra, pack('other/app', 'screen_1_75c_v2')])
        self.assertEqual([x['name'] for x in current['entries'][-1]['added']['boards']], ['screen_1_75c_v2'])

    def test_generic_directory_is_not_a_model_and_does_not_link_unrelated_boards(self):
        first = pack('a/app', 'board', declared='alpha')
        second = pack('b/app', 'board', declared='beta')
        current = self.scan([first, second])
        self.assertEqual(len(current['latest']['boards']), 2)

    def test_chip_directory_is_not_shared_model_evidence(self):
        first = pack('a/app', 'esp32_s3', True, declared='VoiceOne')
        second = pack('b/app', 'ESP32S3', declared='PanelTwo')
        current = self.scan([first, second])
        self.assertEqual({m['name'] for m in current['latest']['boards']}, {'VoiceOne', 'PanelTwo'})
        result = validate_snapshot(self.directory)['boards']
        self.assertEqual(result['outside_review']['possible_known_count'], 0)
        for model in current['latest']['boards']:
            self.assertNotIn(['name', 'esp32s3'], model['fingerprints'])
        again = self.scan([second, first, pack('c/app', 'esp32s3', declared='VoiceOne')])
        self.assertEqual(sorted(len(m['sources']) for m in again['latest']['boards']), [1, 2])

    def test_chip_only_definition_needs_review_even_with_legacy_fingerprints(self):
        old = self.scan([pack('a/app', 'esp32s3', declared='VoiceOne')])
        old['latest']['boards'][0]['fingerprints'].extend([['name', 'esp32s3'], ['part', 'vendor', 'esp32s3']])
        self.registry.history = old
        current = self.scan([pack('b/app', 'esp32_s3')])
        self.assertEqual(current['latest']['boards'], [])
        self.assertEqual(len(current['pending_reviews']), 1)

    def test_vendor_prefix_cannot_turn_a_chip_into_a_part_number(self):
        old = self.scan([pack('a/app', 'esp32s3', declared='VoiceOne')])
        old['latest']['boards'][0]['fingerprints'].append(['part', 'vendor', 'esp32s3'])
        self.registry.history = old
        current = self.scan([pack('b/app', 'Vendor_ESP32_S3', declared='PanelTwo'),
                             pack('c/app', 'vendor_esp32s3', declared='VoiceThree')])
        self.assertEqual({m['name'] for m in current['latest']['boards']}, {'PanelTwo', 'VoiceThree'})
        self.assertNotIn(old['latest']['boards'][0]['id'], {m['id'] for m in current['latest']['boards']})

    def test_vendorless_source_matching_two_different_vendors_needs_review(self):
        first = pack('a/app', 'alpha', vendor='FactoryA')
        second = pack('b/app', 'beta', vendor='FactoryB')
        bridge = pack('c/app', 'alpha', declared='beta', vendor='')
        current = self.scan([first, bridge, second])
        models = current['latest']['boards']
        self.assertEqual({m['name'] for m in models}, {'alpha', 'beta'})
        case, = current['pending_reviews'].values()
        self.assertEqual(case['board']['sources'], [bridge['definitions'][0]['origins'][0]['url']])
        self.assertEqual(set(case['targets']), {m['id'] for m in models})
        again = self.scan([second, bridge, first])
        self.assertEqual(again['latest'], current['latest'])
        self.assertEqual(again['pending_reviews'], current['pending_reviews'])

    def test_vendor_conflict_across_two_vendorless_sources_and_an_existing_model(self):
        first = pack('a/app', 'alpha', vendor='FactoryA')
        original = self.scan([first])['latest']['boards'][0]
        packs = [first, pack('b/app', 'alpha', declared='mid', vendor=''),
                 pack('c/app', 'mid', declared='beta', vendor=''), pack('d/app', 'beta', vendor='FactoryB')]
        current = self.scan(packs)
        self.assertEqual(len(current['latest']['boards']), 2)
        self.assertIn(original, current['latest']['boards'])
        self.assertEqual(len(current['pending_reviews']), 2)

    def test_vendorless_historical_source_cannot_absorb_two_different_vendors(self):
        old = pack('a/app', 'alpha', declared='beta', vendor='')
        original = self.scan([old])
        current = self.scan([old, pack('b/app', 'alpha', vendor='FactoryA'),
                             pack('c/app', 'beta', vendor='FactoryB')])
        self.assertEqual(current['latest'], original['latest'])
        self.assertEqual(len(current['pending_reviews']), 2)

    def test_missing_vendor_still_allows_an_unambiguous_copy(self):
        first = pack('a/app', 'screen', vendor='FactoryA')
        second = pack('b/app', 'screen', vendor='')
        current = self.scan([first, second])
        model, = current['latest']['boards']
        self.assertEqual(len(model['sources']), 2)
        self.assertFalse(current['pending_reviews'])

    def test_missing_vendor_cannot_bridge_explicitly_different_manufacturers(self):
        first = pack('vendor/pack', 'screen', vendor='alpha')
        self.scan([first])
        self.scan([first, pack('other/app', 'screen', vendor='beta'), pack('third/app', 'screen', vendor='')])
        result = validate_snapshot(self.directory)['boards']['decision_summary']
        self.assertEqual(result['pending_count'], 2)

    def test_unrelated_family_aliases_do_not_authorize_merges(self):
        self.collect([pack('vendor/pack', 'alpha'), pack('other/app', 'beta')])
        snapshot = validate_snapshot(self.directory)
        snapshot['board_filters']['board_lineages'] = [
            {'family': 'legacy', 'upstream': 'example/old',
             'roots': [{'repository': 'example/old', 'path': 'boards', 'aliases': {'alpha': 'beta'}}]}]
        result = write_report(snapshot, self.directory)
        self.assertEqual(result['boards']['approved_count'], 2)

    def test_configured_overlap_hint_has_the_same_effect_for_any_pair_of_sources(self):
        hint = {'repository': 'a/one', 'path': 'boards/alpha',
                'known_matches': [{'repository': 'b/two', 'path': 'boards/beta'}]}
        for a, b in ((False, False), (False, True), (True, False), (True, True)):
            self.collect([pack('a/one', 'alpha', a), pack('b/two', 'beta', b)], mappings=[hint])
            summary = validate_snapshot(self.directory)['boards']['decision_summary']
            self.assertEqual([m['name'] for m in summary['models']], ['beta'])
            self.assertEqual(summary['pending_count'], 1)

    def test_possible_renames_do_not_count_as_unrelated_models(self):
        first = pack('vendor/boards', 'esp_sound_s3_board')
        second = pack('other/app', 'esp32_s3_sound')
        first_model = self.scan([first])['latest']['boards'][0]
        self.scan([first, second])
        summary = validate_snapshot(self.directory)['boards']['decision_summary']
        self.assertEqual((summary['approved_count'], summary['pending_count']), (1, 1))
        pending = next(r for r in summary['candidates'] if r['decision'] == 'pending')
        self.assertEqual(pending['possible_matches'], [{'board': first_model['name'], 'url': first_model['url'],
                                                        'model_id': first_model['id']}])

    def test_copied_description_does_not_hold_a_different_board(self):
        first = pack('vendor/boards', 'esp32_s3_eval_v1', pair=('a', 'b'), description='ESP32-S3 Eval V1')
        second = pack('other/app', 'my_debug_probe', pair=('c', 'd'), description='ESP32-S3 Eval V1')
        self.scan([first])
        current = self.scan([first, second])
        self.assertEqual([m['name'] for m in current['entries'][-1]['added']['boards']], ['my_debug_probe'])
        summary = validate_snapshot(self.directory)['boards']['decision_summary']
        self.assertEqual((summary['approved_count'], summary['pending_count']), (2, 0))

    def test_reordered_model_with_matching_declared_titles_keeps_its_archived_id(self):
        first = pack('vendor/boards', 'esp_sound_s3_board', pair=('a', 'b'),
                     description='ESP Sound S3 Board - Audio Demo')
        second = pack('other/app', 'esp32_s3_sound', vendor='VENDOR', pair=('c', 'd'),
                      description='ESP32-S3 Sound AI development board (round display and speaker)')
        original = self.scan([first])['latest']['boards'][0]
        current = self.scan([second])
        self.assertEqual([m['id'] for m in current['latest']['boards']], [original['id']])
        self.assertIn('无变化', render_changes(current))
        self.assertEqual(current['latest']['boards'][0]['name'], 'esp32_s3_sound')

    def test_reordered_name_with_same_vendor_devices_and_pin_config(self):
        base = pack('vendor/boards', 'esp_sound_s3_board', pair=('devices', 'peripherals'))
        copy = pack('product/boards', 'esp32_s3_sound', pair=('devices', 'peripherals'))
        original = self.scan([base])['latest']['boards'][0]
        current = self.scan([base, copy])
        self.assertFalse(current.get('pending_reviews'))
        self.assertEqual(current['latest']['boards'][0]['id'], original['id'])
        self.assertEqual(len(current['latest']['boards'][0]['sources']), 2)

    def test_matching_pin_config_alone_cannot_override_a_different_manufacturer(self):
        base = pack('vendor/boards', 'esp_sound_s3_board', pair=('dev', 'pins'))
        other = pack('other/boards', 'esp32_s3_sound', vendor='Other', pair=('dev', 'pins'))
        self.scan([base])
        self.assertEqual(len(self.scan([base, other])['pending_reviews']), 1)

    def test_reordered_model_titles_with_different_manufacturers_do_not_merge(self):
        first = pack('vendor/boards', 'esp_sound_s3_board', vendor='Vendor A',
                     description='ESP Sound S3 Board')
        second = pack('other/app', 'esp32_s3_sound', vendor='Vendor B', description='ESP32-S3 Sound')
        current = self.scan([first, second])
        self.assertEqual({m['name'] for m in current['latest']['boards']}, {'esp_sound_s3_board', 'esp32_s3_sound'})

    def test_custom_title_confirms_original_without_merging_a_related_product(self):
        first = pack('vendor/boards', 'esp32_p4_panel', True, chip='esp32p4', description='Vendor ESP32-P4 Panel')
        pro = pack('vendor/boards', 'esp32_p4_panel_pro', True, chip='esp32p4', description='ESP32-P4 Panel Pro')
        custom = pack('other/app', 'esp32_p4_panel_custom', chip='esp32p4',
                      description='ESP32-P4 Panel Custom without the LCD')
        current = self.scan([first, pro, custom])
        self.assertEqual({m['name']: len(m['sources']) for m in current['latest']['boards']},
                         {'esp32_p4_panel': 2, 'esp32_p4_panel_pro': 1})
        self.assertEqual(self.scan([custom, pro, first])['latest'], current['latest'])

    def test_custom_title_with_different_model_suffix_does_not_confirm_original(self):
        first = pack('vendor/boards', 'esp32_p4_panel', chip='esp32p4', description='ESP32-P4 Panel')
        custom = pack('other/app', 'esp32_p4_panel_custom', chip='esp32p4', description='ESP32-P4 Panel Pro')
        self.scan([first, custom])
        summary = validate_snapshot(self.directory)['boards']['decision_summary']
        self.assertEqual((summary['approved_count'], summary['pending_count']), (1, 1))

    def test_custom_suffix_does_not_force_the_original_into_review(self):
        current = self.scan([pack('vendor/pack', 'display'), pack('other/app', 'display_custom')])
        self.assertEqual([x['name'] for x in current['latest']['boards']], ['display'])

    def test_manual_distinction_remains_in_effect_with_same_name_and_chip(self):
        first, second = pack('vendor/boards', 'screen', True), pack('other/app', 'screen')
        entry = dict(include(second, 'different-screen'),
                     distinct_from=[{'repository': 'vendor/boards', 'path': 'boards/screen'}])
        current = self.scan([first, second], [entry])
        self.assertEqual(len(current['latest']['boards']), 2)
        self.assertEqual(current['latest'], self.scan([second, first], [entry])['latest'])

    def test_unchanged_same_chip_models_with_identical_yaml_are_not_collapsed(self):
        first = pack('vendor/pack', 'screen_a', True)
        second = pack('vendor/pack', 'screen_b', True)
        original = self.scan([first, second])
        for item in (first, second):
            item['definitions'][0]['origins'][0]['files'] = {'board_devices.yaml': '1', 'board_peripherals.yaml': '2'}
        current = self.scan([first, second])
        self.assertEqual([m['id'] for m in current['latest']['boards']], [m['id'] for m in original['latest']['boards']])

    def test_sibling_models_with_explicit_distinct_ids_can_share_both_config_files(self):
        first = pack('vendor/pack', 'screen_a', pair=('a', 'b'))
        second = pack('vendor/pack', 'screen_b', pair=('a', 'b'))
        current = self.scan([first, second])
        self.assertEqual(len(current['latest']['boards']), 2)

    def test_change_of_chip_is_not_forgotten_when_the_old_revision_leaves_the_latest_scan(self):
        first = pack('vendor/pack', 'screen')
        changed = pack('vendor/pack', 'screen', chip='esp32p4')
        self.scan([first])
        self.scan([changed])
        self.assertEqual(self.scan([changed])['latest']['boards'], [])

    def test_changed_chip_same_path_and_configuration_only_overlap_need_review(self):
        known = pack('vendor/boards', 'model', True, pair=('a', 'b'))
        changed = pack('owner/app', 'old', chip='esp32p4')
        self.scan([known, changed])
        self.scan([known, pack('owner/app', 'old'), pack('third/app', 'other', pair=('a', 'b')),
                   pack('fourth/app', 'fresh', pair=('a', 'c'))])
        summary = validate_snapshot(self.directory)['boards']['decision_summary']
        self.assertEqual((summary['approved_count'], summary['pending_count']), (2, 2))

    def test_pending_matches_only_identify_active_models_of_the_same_chip(self):
        fixed = pack('vendor/boards', 'fixed', pair=('a', 'b'))
        retired = pack('old/boards', 'retired', pair=('a', 'b'))
        p4 = pack('other/boards', 'p4', pair=('a', 'b'), chip='esp32p4')
        ledger = [include(fixed, 'model-fixed'), include(retired, 'model-retired')]
        baseline = self.scan([fixed, retired, p4], ledger)
        fixed_id = next(m['id'] for m in baseline['latest']['boards'] if m['name'] == 'fixed')
        first = pack('a/app', 'maybe_one', pair=('a', 'b'))
        second = pack('b/app', 'maybe_two', pair=('a', 'b'))
        self.scan([fixed, p4, first, second], ledger)
        rows = validate_snapshot(self.directory)['boards']['decision_summary']['candidates']
        pending = next(r for r in rows if r['board'] == 'maybe_one')
        self.assertEqual(pending['decision'], 'pending')
        self.assertEqual({m['board']: m.get('model_id') for m in pending['possible_matches']},
                         {'fixed': fixed_id, 'retired': None, 'maybe_two': None})

    def test_historical_target_receives_an_id_when_counted_under_a_new_source(self):
        prior = pack('vendor/old', 'display', pair=('a', 'b'))
        current = pack('vendor/new', 'display', pair=('c', 'd'))
        candidate = pack('other/app', 'maybe_display', pair=('a', 'b'))
        original = self.scan([prior])['latest']['boards'][0]
        self.scan([current, candidate])
        rows = validate_snapshot(self.directory)['boards']['decision_summary']['candidates']
        pending = next(r for r in rows if r['board'] == 'maybe_display')
        self.assertEqual(pending['decision'], 'pending')
        self.assertEqual(pending['possible_matches'], [{'board': original['name'], 'url': original['url'],
                                                        'model_id': original['id']}])

    def test_same_directory_tree_after_move_and_root_board_with_no_directory_name(self):
        first = self.scan([pack('owner/original', '', declared='root_model', tree='same')])
        second = self.scan([pack('owner/moved', 'renamed', tree='same')])
        self.assertEqual(first['latest']['boards'][0]['id'], second['latest']['boards'][0]['id'])
        self.assertIn('无变化', render_changes(second))

    def test_existing_manual_alias_survives_loss_of_original_after_both_were_seen(self):
        target = pack('vendor/known', 'known', True)
        copy_pack = pack('other/copy', 'other_name')
        alias = dict(include(copy_pack, 'copy'), decision='alias',
                     target={'repository': 'vendor/known', 'path': 'boards/known'})
        current = self.scan([target, copy_pack], [alias])
        self.assertEqual(len(current['latest']['boards']), 1)
        self.assertEqual(len(current['latest']['boards'][0]['sources']), 2)
        self.assertIn('无变化', render_changes(self.scan([copy_pack], [alias])))

    def test_unresolved_alias_requires_review_until_the_target_is_seen(self):
        extra = pack('other/copy', 'other_name')
        alias = dict(include(extra, 'copy'), decision='alias',
                     target={'repository': 'vendor/known', 'path': 'boards/known'})
        self.assertEqual(self.scan([extra], [alias])['latest']['boards'], [])

    def test_reviewed_alias_already_merged_by_discovery_counts_the_target_once(self):
        target = pack('vendor/known', 'known', True)
        extra = pack('other/copy', 'other_name')
        alias = dict(include(extra, 'copy'), decision='alias',
                     target={'repository': 'vendor/known', 'path': 'boards/known'})
        target['definitions'][0]['origins'].extend(extra['definitions'][0]['origins'])
        current = self.scan([target], [alias])
        self.assertEqual(len(current['latest']['boards']), 1)
        self.assertEqual(len(current['latest']['boards'][0]['sources']), 2)

    def test_a_retired_source_fingerprint_survives_an_intervening_scan(self):
        first = pack('vendor/pack', 'screen', True)
        duplicate = pack('other/copy', 'screen', tree='old-tree')
        self.scan([first, duplicate])
        self.scan([first])
        current = self.scan([first, pack('third/app', 'changed_name', tree='old-tree')])
        self.assertIn('无变化', render_changes(current))
        self.assertEqual(len(current['latest']['boards'][0]['sources']), 2)

    def test_distinct_models_cannot_be_joined_through_a_third_source(self):
        first, second = pack('vendor/boards', 'screen', True), pack('other/app', 'screen')
        entry = dict(include(second, 'different-screen'),
                     distinct_from=[{'repository': 'vendor/boards', 'path': 'boards/screen'}])
        current = self.scan([first, second, pack('third/app', 'screen')], [entry])
        self.assertEqual(len(current['latest']['boards']), 2)
        self.assertEqual(validate_snapshot(self.directory)['boards']['decision_summary']['pending_count'], 1)

    def test_new_alias_target_is_still_matched_to_an_existing_model(self):
        first = pack('existing/pack', 'alpha')
        target = pack('vendor/pack', 'alpha')
        copy_pack = pack('other/copy', 'beta')
        alias = dict(include(copy_pack, 'copy'), decision='alias',
                     target={'repository': 'vendor/pack', 'path': 'boards/alpha'})
        self.scan([first])
        current = self.scan([first, target, copy_pack], [alias])
        self.assertEqual(len(current['latest']['boards']), 1)
        self.assertEqual(len(current['latest']['boards'][0]['sources']), 3)

    def test_distinction_from_one_model_does_not_prevent_matching_another(self):
        first = pack('existing/pack', 'alpha')
        target = pack('vendor/pack', 'alpha')
        distinct = pack('other/app', 'beta')
        entry = dict(include(distinct, 'different'),
                     distinct_from=[{'repository': 'vendor/pack', 'path': 'boards/alpha'}])
        self.scan([first])
        current = self.scan([first, target, distinct], [entry])
        self.assertEqual(len(current['latest']['boards']), 2)

    def test_tampered_catalog_is_rejected_for_archive_and_publication(self):
        self.collect([pack('owner/app', 'fresh')])
        value = validate_snapshot(self.directory)
        value['boards']['decision_summary']['models'][0]['sources'] = ['https://github.com/other/repo']
        (self.directory / 'stats.json').write_text(json.dumps(value))
        with self.assertRaises(ValueError):
            validate_snapshot(self.directory)
        with self.assertRaises(ValueError):
            build_history(None, value, self.registry.run)

    def test_invalid_archived_evidence_cannot_seed_the_next_scan(self):
        self.scan([pack('vendor/boards', 'screen')])
        self.registry.history['latest']['boards'][0]['fingerprints'] = [['name']]
        with self.assertRaisesRegex(ValueError, 'fingerprint'):
            self.scan([pack('other/app', 'fresh')])
        self.assertEqual(len(self.registry.saved), 1)

    def test_generic_path_without_a_model_name_is_not_automatically_counted(self):
        self.scan([pack('user/app', 'board')])
        self.assertEqual(validate_snapshot(self.directory)['boards']['decision_summary']['pending_count'], 1)

    def test_generic_chip_board_directory_does_not_merge_distinct_models(self):
        first = pack('vendor/app-a', 'board_a', tree='tree-a')
        second = pack('vendor/app-b', 'board_b', tree='tree-b')
        first['definitions'][0]['origins'][0]['path'] = 'boards/esp32_s3_board'
        second['definitions'][0]['origins'][0]['path'] = 'boards/esp32_s3_board'
        current = self.scan([first, second])
        self.assertEqual(len(current['latest']['boards']), 2)
        self.assertEqual(validate_snapshot(self.directory)['boards']['decision_summary']['pending_count'], 0)
