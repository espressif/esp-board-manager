# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from archive_ecosystem_history import archive_history
from collect_ecosystem_stats import write_report
from discover_board_stats import consolidate_board_sources
from ecosystem_history import render_changes, render_history
from test_archive_ecosystem_history import Registry
from test_board_model_catalog import include, pack
import board_review_jobs as review


class FakeIssueClient:
    def __init__(self):
        self.next_iid = 1
        self.issues = {}
        self.notes = {}
        self.labels = set()

    def ensure_label(self, name, color='#428BCA', description=''):
        self.labels.add(name)

    def list_open_issues(self, label):
        return [
            copy.deepcopy(issue) for issue in self.issues.values()
            if issue['state'] == 'opened' and label in issue['labels']
        ]

    def create_issue(self, title, description, labels):
        iid = self.next_iid
        self.next_iid += 1
        issue = {
            'iid': iid,
            'title': title,
            'description': description,
            'labels': list(labels),
            'state': 'opened',
            'web_url': 'https://gitlab.example/team/project/-/issues/{}'.format(iid),
        }
        self.issues[iid] = issue
        self.notes[iid] = []
        return copy.deepcopy(issue)

    def update_issue(self, iid, **fields):
        issue = self.issues[iid]
        if fields.get('state_event') == 'close':
            issue['state'] = 'closed'
        for key in ('title', 'description'):
            if key in fields:
                issue[key] = fields[key]
        return copy.deepcopy(issue)

    def list_notes(self, iid):
        return list(reversed(self.notes[iid]))

    def add_note(self, iid, body):
        self.notes[iid].append({'body': body})
        return {'body': body}

    def check_option(self, iid, choice):
        desc = self.issues[iid]['description']
        old = '- [ ] `{}` —'.format(choice)
        new = '- [x] `{}` —'.format(choice)
        assert old in desc, 'Option {!r} not found in issue #{}'.format(choice, iid)
        self.issues[iid]['description'] = desc.replace(old, new, 1)


class BoardReviewJobsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.registry = Registry()
        self.issues = FakeIssueClient()
        self.base = pack('vendor/boards', 'screen', True)
        self.copy = pack('user/app', 'screen_custom')
        self.packs = [self.base, self.copy]
        self.decisions = []
        self.lineages = []

    def run_as(self, job):
        self.registry.run.update(id=str(job), url='https://gitlab.example/team/project/-/jobs/' + str(job))

    def scan(self, job=10, *, consolidate=False):
        self.run_as(job)
        boards = {'count': len(self.packs), 'packs': self.packs, 'discovery_enabled': True}
        if consolidate:
            boards = consolidate_board_sources(boards, self.lineages)
        write_report({'schema_version': 1, 'updated_at': '2026-12-16T00:00:{:02d}Z'.format(job),
                      'boards': boards,
                      'board_filters': {'board_decisions': {'schema_version': 1, 'decisions': self.decisions},
                                        'board_lineages': self.lineages},
                      'projects': {'count': 1, 'repositories': [
                          {'repository_id': 17, 'repository': 'hidden/app', 'url': 'https://github.com/hidden/app',
                           'evidence': []}]}}, self.root)
        return archive_history(self.root, self.root / 'history', self.registry)

    def decide(self, job, candidate, choice='include', scan='10'):
        self.run_as(job)
        return review.apply_review(self.registry, scan, candidate, choice, self.root / 'history',
                                   '2026-12-16T00:00:{:02d}Z'.format(job))

    def test_only_ambiguity_creates_review_issue_with_official_link_preference(self):
        history = self.scan()
        history['latest']['boards'][0]['sources'] = [
            'https://github.com/aaa/fork-copy/tree/abc/boards/screen',
            'https://github.com/espressif/esp-board-manager/tree/def/esp_boards/screen',
        ]
        case, = history['pending_reviews'].values()
        self.assertEqual(case['board']['name'], 'screen_custom')
        self.assertEqual(case['targets'], [history['latest']['boards'][0]['id']])
        synced = review.sync_review_issues(history, self.issues, 'main')
        self.assertEqual(synced, {'created': [1], 'updated': [], 'closed': []})
        issue = self.issues.issues[1]
        self.assertEqual(issue['labels'], [review.REVIEW_LABEL_MAIN])
        self.assertIn('screen_custom', issue['title'])
        self.assertIn('user/app', issue['description'])
        self.assertIn('esp32s3', issue['description'])
        self.assertIn('espressif/esp-board-manager', issue['description'])
        self.assertNotIn('aaa/fork-copy', issue['description'])
        self.assertIn('- [ ] `include` —', issue['description'])
        self.assertIn('- [ ] `{}` —'.format(case['targets'][0]), issue['description'])
        self.assertNotIn('hidden/app', issue['description'])
        report = (self.root / 'README.md').read_text()
        self.assertIn('ecosystem-review', report)
        self.assertIn(case['targets'][0][6:18], report)

    def test_include_persists_across_commit_changes_and_keeps_project_count(self):
        before = self.scan()
        candidate, = before['pending_reviews']
        result = self.decide(11, candidate)
        self.assertEqual(result['entries'][-1]['delta'], {'boards': 1, 'projects': 0})
        self.assertEqual(result['latest']['projects'], before['latest']['projects'])
        self.assertFalse(result.get('pending_reviews'))
        self.assertIn('screen', render_changes(result))
        self.assertIn('录入', render_history(result))
        origin = self.copy['definitions'][0]['origins'][0]
        origin['url'] = origin['url'].replace('/tree/a/', '/tree/b/')
        origin['tree_sha'] = 'changed'
        again = self.scan(12)
        self.assertEqual(again['entries'][-1]['delta']['boards'], 0)
        self.assertEqual(again['entries'][-1]['counts']['boards'], 2)
        self.assertFalse(again.get('pending_reviews'))

    def test_same_tree_preserves_separately_confirmed_models(self):
        candidate, = self.scan()['pending_reviews']
        confirmed = self.decide(11, candidate)
        models = {model['id']: model['sources'] for model in confirmed['latest']['boards']}
        self.assertEqual(len(models), 2)

        tree_sha = self.base['definitions'][0]['tree_sha']
        self.packs = [self.base, pack('user/app', 'screen_custom', declared='screen', tree=tree_sha)]
        same_tree = self.scan(12, consolidate=True)
        self.assertEqual({m['id']: m['sources'] for m in same_tree['latest']['boards']}, models)
        self.assertEqual(same_tree['entries'][-1]['added']['boards'], [])
        self.assertEqual(same_tree['entries'][-1]['removed']['boards'], [])
        self.assertFalse(same_tree['pending_reviews'])
        self.assertEqual(self.registry.saved[-1][0], same_tree)

        new_copy = pack('another/app', 'screen_copy', declared='screen', tree=tree_sha)
        self.packs.append(new_copy)
        with_new_copy = self.scan(13, consolidate=True)
        self.assertEqual({m['id']: m['sources'] for m in with_new_copy['latest']['boards']}, models)
        pending, = with_new_copy['pending_reviews'].values()
        self.assertEqual(pending['board']['sources'], [new_copy['definitions'][0]['origins'][0]['url']])
        self.assertEqual(set(pending['targets']), set(models))

        # One of the confirmed models goes offline. This cannot resolve the
        # third copy, and only the active target may be offered for review.
        self.packs = [self.base, new_copy]
        retired = self.scan(14, consolidate=True)
        active, = retired['latest']['boards']
        self.assertEqual(active['sources'], models[active['id']])
        case, = retired['pending_reviews'].values()
        self.assertEqual(case['targets'], [active['id']])

    def test_same_tree_at_repository_root_does_not_absorb_an_unconfirmed_copy(self):
        base = pack('vendor/boards', '', True, declared='screen')
        self.packs = [base, self.copy]
        candidate, = self.scan()['pending_reviews']
        self.decide(11, candidate)
        tree = base['definitions'][0]['tree_sha']
        self.packs = [base, pack('user/app', 'screen_custom', declared='screen', tree=tree),
                      pack('third/app', 'copy', declared='screen', tree=tree)]
        current = self.scan(12, consolidate=True)
        self.assertEqual(len(current['pending_reviews']), 1)
        self.assertEqual([len(m['sources']) for m in current['latest']['boards']], [1, 1])

    def test_same_tree_respects_separate_ledger_entries_before_archive(self):
        self.decisions = [include(self.base, 'base'), include(self.copy, 'custom')]
        original = self.scan()
        tree = self.base['definitions'][0]['tree_sha']
        self.packs = [self.base, pack('user/app', 'screen_custom', declared='screen', tree=tree)]
        current = self.scan(11, consolidate=True)
        self.assertEqual({m['id'] for m in current['latest']['boards']},
                         {m['id'] for m in original['latest']['boards']})

    def test_same_tree_respects_explicit_distinction_on_first_scan(self):
        tree = self.base['definitions'][0]['tree_sha']
        self.packs = [self.base, pack('user/app', 'screen_custom', declared='screen', tree=tree)]
        self.decisions = [dict(include(self.copy, 'custom'),
                               distinct_from=[{'repository': 'vendor/boards', 'path': 'boards/screen'}])]
        current = self.scan(consolidate=True)
        self.assertEqual(len(current['latest']['boards']), 2)
        self.assertFalse(current['pending_reviews'])

    def test_same_tree_keeps_distinct_lineages_when_both_sources_move(self):
        self.lineages = [{'family': 'boards', 'upstream': 'vendor/boards', 'roots': [{'path': 'boards'}]}]
        self.packs = [pack('a/old', 'alpha'), pack('b/old', 'beta')]
        original = self.scan(consolidate=True)
        self.packs = [pack('a/new', 'alpha', declared='same', tree='copy'),
                      pack('b/new', 'beta', declared='same', tree='copy')]
        current = self.scan(11, consolidate=True)
        self.assertEqual({m['id'] for m in current['latest']['boards']},
                         {m['id'] for m in original['latest']['boards']})

    def test_alias_adds_a_source_no_extra_model_and_persists_if_target_disappears(self):
        before = self.scan()
        target = before['latest']['boards'][0]['id']
        candidate, = before['pending_reviews']
        result = self.decide(11, candidate, target)
        self.assertEqual(result['entries'][-1]['delta'], {'boards': 0, 'projects': 0})
        self.assertEqual(len(result['latest']['boards'][0]['sources']), 2)
        self.assertIn('归并', render_changes(result))
        self.assertIn('user/app', render_history(result))
        self.copy = pack('user/app', 'screen_custom', declared='screen',
                         tree=self.base['definitions'][0]['tree_sha'])
        self.packs = [self.base, self.copy]
        same_tree = self.scan(12, consolidate=True)
        self.assertEqual([m['id'] for m in same_tree['latest']['boards']], [target])
        self.assertEqual(len(same_tree['latest']['boards'][0]['sources']), 2)
        self.assertFalse(same_tree['pending_reviews'])
        self.packs = [self.copy]
        next_scan = self.scan(13)
        self.assertEqual([m['id'] for m in next_scan['latest']['boards']], [target])
        self.assertFalse(next_scan.get('pending_reviews'))

    def test_include_overrides_unresolved_legacy_alias_when_old_target_returns(self):
        self.decisions = [{'id': 'legacy', 'decision': 'alias', 'reason': 'Old mapping',
                           'selectors': [{'repository': 'user/app', 'path': 'boards/screen_custom', 'chip': 'esp32s3'}],
                           'target': {'repository': 'vendor/boards', 'path': 'boards/screen'}}]
        self.packs = [self.copy]
        candidate, = self.scan()['pending_reviews']
        self.decide(11, candidate)
        self.assertFalse(self.scan(12).get('pending_reviews'))
        self.packs.append(self.base)
        again = self.scan(13)
        self.assertEqual(again['entries'][-1]['counts']['boards'], 2)

    def test_pending_sources_keep_configuration_evidence_after_review(self):
        self.copy['definitions'][0]['origins'][0]['files'] = {
            'board_devices.yaml': 'adc', 'board_peripherals.yaml': 'i2s'}
        candidate, = self.scan()['pending_reviews']
        self.decide(11, candidate)
        self.packs = [pack('clone/app', 'renamed', tree='user/appscreen_custom'), self.base]
        result = self.scan(12)
        self.assertEqual(result['entries'][-1]['added']['boards'], [])
        self.assertEqual(result['entries'][-1]['removed']['boards'], [])

    def test_case_evidence_and_destination_cannot_be_substituted(self):
        self.packs += [pack('another/repo', 's31', chip='esp32s31')]
        history = self.scan()
        case, = history['pending_reviews'].values()
        case['targets'] = [m['id'] for m in history['latest']['boards'] if m['chip'] == 'esp32s31']
        with self.assertRaises(ValueError):
            review.sync_review_issues(history, self.issues, 'main')
        case['targets'] = []
        case['board']['identities'][0][1] = 'different/app'
        with self.assertRaises(ValueError):
            review.sync_review_issues(history, self.issues, 'main')

    def test_choice_cannot_be_applied_to_a_different_record_even_when_names_are_equal(self):
        self.packs += [pack('another/example', 'screen_custom', vendor='Other')]
        history = self.scan()
        self.assertEqual(len(history['pending_reviews']), 2)
        cases = history['pending_reviews']
        selected = next(key for key, case in cases.items() if 'user/app' in case['board']['url'])
        result = self.decide(11, selected)
        self.assertEqual(list(result['pending_reviews']), [key for key in cases if key != selected])

    def test_review_issue_sync_and_apply_round_trip_through_cli(self):
        self.scan()
        output = self.root / 'history'
        remote = self.root / 'public.git'
        subprocess.run(['git', 'init', '--quiet', '--bare', str(remote)], check=True)
        with patch.object(review.GitLabIssueClient, 'from_environment', return_value=self.issues), \
                patch.object(review.HistoryRegistry, 'from_environment', return_value=self.registry), \
                patch('board_review_jobs.datetime') as clock:
            clock.now.return_value.strftime.return_value = '2026-12-16T00:00:11Z'
            self.assertEqual(review.main(['sync-issues', '--history', str(output / 'history.json'), '--branch', 'main']), 0)
            self.assertEqual(len(self.issues.issues), 1)
            # Unselected issue stays open and does not archive.
            self.run_as(11)
            self.assertEqual(review.main(['apply-issues', '--output', str(output), '--remote', str(remote)]), 0)
            self.assertEqual(self.issues.issues[1]['state'], 'opened')
            self.assertEqual(len(self.registry.saved), 1)
            # Multiple selections warn once without mutating history.
            target_id = self.registry.load()['latest']['boards'][0]['id']
            self.issues.check_option(1, 'include')
            self.issues.check_option(1, target_id)
            self.assertEqual(review.main(['apply-issues', '--output', str(output), '--remote', str(remote)]), 0)
            self.assertEqual(self.issues.issues[1]['state'], 'opened')
            self.assertEqual(len(self.issues.notes[1]), 1)
            self.assertEqual(review.main(['apply-issues', '--output', str(output), '--remote', str(remote)]), 0)
            self.assertEqual(len(self.issues.notes[1]), 1)
            # Selecting a single option archives, publishes, comments, and closes the issue.
            self.issues.issues[1]['description'] = self.issues.issues[1]['description'].replace(
                '- [x] `{}` —'.format(target_id), '- [ ] `{}` —'.format(target_id), 1)
            self.assertEqual(review.main(['apply-issues', '--output', str(output), '--remote', str(remote)]), 0)
            self.assertEqual(self.issues.issues[1]['state'], 'closed')
            self.assertIn('独立录入', self.issues.notes[1][-1]['body'])
        public = subprocess.check_output(['git', '-C', str(remote), 'show', 'ecosystem-stats:stats.json'])
        self.assertEqual(json.loads(public)['supported_boards'], 2)
        self.assertEqual(json.loads((output / 'history.json').read_text())['entries'][-1]['run']['id'], '11')

    def test_review_on_test_branch_cannot_publish(self):
        self.registry.run['ref'] = 'feature/stats'
        candidate, = self.scan()['pending_reviews']
        result = self.decide(11, candidate)
        with self.assertRaises(ValueError), patch('board_review_jobs.publish_files') as push:
            review.publish_review(result, 'test')
        push.assert_not_called()

    def test_cannot_replay_a_manipulated_review_target(self):
        history = self.scan()
        candidate, = history['pending_reviews']
        result = self.decide(11, candidate)
        result['entries'][-1]['board_review']['model_id'] = history['latest']['boards'][0]['id']
        with self.assertRaises(ValueError):
            render_changes(result)

    def test_second_click_preserves_first_and_repeat_does_not_write(self):
        self.packs += [pack('other/app', 'panel_custom'), pack('vendor/panels', 'panel', True)]
        before = self.scan()
        first, second = before['pending_reviews']
        self.decide(11, first)
        result = self.decide(12, second, before['pending_reviews'][second]['targets'][0])
        self.assertEqual(len(result['latest']['boards']), 3)
        self.assertEqual(len(result['entries']), 3)
        self.assertEqual(result, self.decide(13, first))
        with self.assertRaises(ValueError):
            self.decide(14, first, before['pending_reviews'][first]['targets'][0])
        self.assertEqual(len(self.registry.saved), 3)

    def test_two_unseen_variants_can_be_confirmed_together_or_in_sequence(self):
        for separate in (False, True):
            self.registry = Registry()
            self.packs = [pack('a/first', 'a', pair=('devices', 'periph')),
                          pack('b/other', 'b', pair=('devices', 'periph'))]
            before = self.scan()
            cases = before['pending_reviews']
            first, second = cases
            choice = cases[second]['board']['id']
            self.assertIn(choice, cases[first]['targets'])
            issues = FakeIssueClient()
            synced = review.sync_review_issues(before, issues, 'main')
            self.assertEqual(len(synced['created']), 2)
            if separate:
                self.decide(11, second)
            result = self.decide(12, first, choice)
            self.assertEqual(result['entries'][-1]['delta']['boards'], 0 if separate else 1)
            self.assertFalse(result['pending_reviews'])
            self.assertEqual(self.decide(13, first, choice), result)
            self.assertEqual(len(result['latest']['boards'][0]['sources']), 2)
            self.assertEqual([m['id'] for m in self.scan(14)['latest']['boards']], [choice])

    def test_cannot_redirect_an_old_button_through_another_pending_candidate(self):
        self.packs = [pack(f'owner/{name}', name, pair=('same', 'pair')) for name in ('one', 'two', 'three')]
        cases = self.scan()['pending_reviews']
        first, second, third = cases
        self.decide(11, first, cases[second]['board']['id'])
        with self.assertRaises(ValueError):
            self.decide(12, third, cases[first]['board']['id'])
        result = self.decide(13, third, cases[second]['board']['id'])
        self.assertEqual(len(result['latest']['boards'][0]['sources']), 3)

    def test_no_stale_other_branch_unknown_or_unoffered_choice(self):
        self.packs.append(pack('others/repo', 'another'))
        before = self.scan()
        candidate, = before['pending_reviews']
        unexpected = next(m['id'] for m in before['latest']['boards'] if m['name'] == 'another')
        for choice in ('unknown', unexpected):
            with self.assertRaises(ValueError):
                self.decide(11, candidate, choice)
        with self.assertRaises(ValueError):
            self.decide(11, 'outside-0000000000000000')
        self.registry.run['ref'] = 'other'
        with self.assertRaises(ValueError):
            self.decide(11, candidate)
        self.registry.run['ref'] = 'main'
        self.scan(12)
        with self.assertRaisesRegex(ValueError, 'latest'):
            self.decide(13, candidate)
        self.assertEqual(len(self.registry.saved), 2)

    def test_sync_closes_obsolete_issues_and_isolates_test_branch_labels(self):
        history = self.scan()
        self.assertEqual(review.sync_review_issues(history, self.issues, 'main')['created'], [1])
        self.assertEqual(review.sync_review_issues(history, self.issues, 'feat/test')['created'], [2])
        self.assertEqual(self.issues.issues[1]['labels'], [review.REVIEW_LABEL_MAIN])
        self.assertEqual(self.issues.issues[2]['labels'], [review.REVIEW_LABEL_TEST])
        # Second sync on main does not duplicate the open issue.
        self.assertEqual(review.sync_review_issues(history, self.issues, 'main'),
                         {'created': [], 'updated': [], 'closed': []})
        # Once pending clears on main, only main's issue closes; test branch issue stays open.
        self.packs = [self.base]
        cleared = self.scan(12)
        self.assertEqual(review.sync_review_issues(cleared, self.issues, 'main')['closed'], [1])
        self.assertEqual(self.issues.issues[1]['state'], 'closed')
        self.assertEqual(self.issues.issues[2]['state'], 'opened')

    def test_paired_issue_decision_auto_closes_partner_issue(self):
        self.packs = [pack('a/first', 'a', pair=('devices', 'periph')),
                      pack('b/other', 'b', pair=('devices', 'periph'))]
        history = self.scan()
        review.sync_review_issues(history, self.issues, 'main')
        self.assertEqual(len(self.issues.issues), 2)
        first_cand = review.parse_issue_marker(self.issues.issues[1]['description'])['candidate']
        partner_model_id = history['pending_reviews'][first_cand]['targets'][0]
        self.issues.check_option(1, partner_model_id)
        self.run_as(11)
        result = review.apply_review_issues(self.registry, self.issues, self.root / 'history', '2026-12-16T00:00:11Z')
        self.assertFalse(result['pending_reviews'])
        self.assertEqual(self.issues.issues[1]['state'], 'closed')
        self.assertEqual(self.issues.issues[2]['state'], 'closed')
        self.assertEqual(len(self.issues.notes[1]), 1)
        self.assertEqual(len(self.issues.notes[2]), 1)

    def test_multiple_checked_issues_apply_in_one_batch_without_run_id_collision(self):
        self.packs += [pack('other/app', 'panel_custom'), pack('vendor/panels', 'panel', True)]
        history = self.scan()
        review.sync_review_issues(history, self.issues, 'main')
        self.assertEqual(len(self.issues.issues), 2)
        self.issues.check_option(1, 'include')
        self.issues.check_option(2, 'include')
        self.run_as(11)
        result = review.apply_review_issues(self.registry, self.issues, self.root / 'history', '2026-12-16T00:00:11Z')
        self.assertFalse(result['pending_reviews'])
        self.assertEqual(len(result['latest']['boards']), 4)
        self.assertEqual(self.issues.issues[1]['state'], 'closed')
        self.assertEqual(self.issues.issues[2]['state'], 'closed')

    def test_missing_issue_token_skips_gracefully_when_allowed(self):
        self.scan()
        output = self.root / 'history'
        with patch.object(review.GitLabIssueClient, 'from_environment', return_value=None):
            self.assertEqual(review.main(['sync-issues', '--history', str(output / 'history.json'),
                                          '--branch', 'main', '--allow-missing-token']), 0)
            self.assertEqual(review.main(['apply-issues', '--output', str(output), '--allow-missing-token']), 0)

    def test_publish_uses_only_aggregates_from_validated_review(self):
        candidate, = self.scan()['pending_reviews']
        result = self.decide(11, candidate)
        with patch('board_review_jobs.publish_files') as publish:
            review.publish_review(result, 'test')
            files = publish.call_args.args[0]
            self.assertEqual(len(files), 8)
            self.assertEqual(json.loads(files['stats.json'])['supported_boards'], 2)
            for private in ('screen_custom', 'user/app', 'hidden/app', 'pending_reviews'):
                self.assertNotIn(private, str(files))
            invalid = copy.deepcopy(result)
            invalid['latest']['boards'] = []
            with self.assertRaises(ValueError):
                review.publish_review(invalid, 'test')
            publish.assert_called_once()

    def test_ecosystem_ci_jobs_share_rules_and_resource_group(self):
        folder = Path(__file__).resolve().parents[3] / '.gitlab/ci'
        config = yaml.safe_load((folder / 'ecosystem-stats.yml').read_text())
        self.assertFalse((folder / 'board-review.yml').exists())
        template = config['.apply_board_review_issues']
        pre_apply = config['apply_ecosystem_board_reviews']
        parent = config['update_ecosystem_stats']
        manual_confirm = config['confirm_ecosystem_board_reviews']
        self.assertEqual(pre_apply['rules'], parent['rules'])
        self.assertEqual(manual_confirm['rules'], parent['rules'])
        self.assertEqual(template['resource_group'], parent['resource_group'])
        self.assertIn('apply_ecosystem_board_reviews', parent['needs'])
        self.assertIn('update_ecosystem_stats', manual_confirm['needs'])
        self.assertEqual(manual_confirm['when'], 'manual')
        self.assertTrue(manual_confirm['allow_failure'])
        self.assertEqual(template['artifacts']['access'], 'developer')
