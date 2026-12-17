#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

"""Sync pending board reviews to GitLab issues and apply checked decisions."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, build_opener

from archive_ecosystem_history import save_history
from ecosystem_history import _validate_history, confirm_board
from gitlab_ecosystem_history import HistoryRegistry, NoRedirect, RegistryError, _url
from public_ecosystem_stats import public_files
from publish_ecosystem_stats import publish_files


REVIEW_LABEL_MAIN = 'ecosystem-review'
REVIEW_LABEL_TEST = 'ecosystem-review-test'
ISSUE_TOKEN_ENV = 'ECOSYSTEM_REVIEW_ISSUE_TOKEN'
MARKER_RE = re.compile(
    r'<!--\s*ecosystem-review:ref=(\S+)\s+candidate=(outside-[0-9a-f]{16})\s+scan=([1-9][0-9]*)\s*-->'
)
CHECKBOX_RE = re.compile(r'^\s*-\s*\[([ xX])\]\s*`(include|board-[0-9a-f]{64})`\s*—', re.MULTILINE)
MULTIPLE_CHOICE_NOTE = '⚠️ 检测到同时勾选了多项裁决，本次未写入。请仅保留 **1 项** 后重新触发确认或等待下次定时扫描。'


def review_label_for_branch(branch):
    return REVIEW_LABEL_MAIN if branch == 'main' else REVIEW_LABEL_TEST


def _clean_text(value, limit=240):
    text = re.sub(r'[\x00-\x1f\x7f]+', ' ', str(value or '')).strip()
    return text[:limit]


def _preferred_url(urls):
    candidates = [url for url in (urls or ()) if isinstance(url, str) and url]
    if not candidates:
        return ''
    for url in candidates:
        if url.lower().startswith('https://github.com/espressif/'):
            return url
    return candidates[0]


def _short_repo(url):
    parsed = urlsplit(url)
    parts = [part for part in parsed.path.split('/') if part]
    if parsed.netloc == 'github.com' and len(parts) >= 2:
        return '{}/{}'.format(parts[0], parts[1])
    return url


def _latest_scan_id(history):
    for entry in reversed(history['entries']):
        if 'board_review' not in entry:
            scan_id = entry['run']['id']
            if not re.fullmatch(r'[1-9][0-9]*', scan_id):
                raise ValueError('Review issues require a completed GitLab scan')
            return scan_id
    raise ValueError('Review issues require a completed GitLab scan')


def issue_title(board_name, candidate, branch):
    short_id = candidate.removeprefix('outside-')
    clean_name = _clean_text(board_name, 80) or 'board'
    if branch == 'main':
        return '[Ecosystem Review] {} ({})'.format(clean_name, short_id)
    return '[Ecosystem Review][Test: {}] {} ({})'.format(_clean_text(branch, 48), clean_name, short_id)


def render_review_issue(candidate, case, models, pending, partners, branch, scan_id):
    board = case['board']
    source_url = board.get('url') or ''
    source_label = ' / '.join(part for part in board.get('primary_source', []) if part) or _short_repo(source_url)
    source_md = '[{}]({})'.format(_clean_text(source_label, 160), source_url) if source_url else _clean_text(source_label, 160)
    reason = _clean_text(case.get('reason'), 200) or 'Needs manual confirmation'
    lines = [
        '### 待审核板卡：`{}`'.format(_clean_text(board['name'], 120)),
        '',
        '- **候选 ID**：`{}`'.format(candidate),
        '- **芯片**：`{}`'.format(_clean_text(board.get('chip'), 32)),
        '- **来源**：{}'.format(source_md),
        '- **待审原因**：`{}`'.format(reason),
        '- **扫描分支 / 任务**：`{}` / `#{}'.format(_clean_text(branch, 80), scan_id) + '`',
        '',
        '### 请在下方勾选 **1 项** 裁决（浏览页直接点复选框即可）',
        '',
        '- [ ] `include` — **独立录入**（记为全新板卡型号）',
    ]
    for target in case['targets']:
        if target in partners:
            partner = partners[target]
            tboard = pending[partner]['board']
            turl = tboard.get('url') or ''
            tlink = ' ([{}]({}))'.format(_short_repo(turl), turl) if turl else ''
            lines.append('- [ ] `{}` — **合并录入**到待审候选 `{}` `[{}]`{}'.format(
                target, _clean_text(tboard['name'], 100), partner.removeprefix('outside-'), tlink))
        else:
            model = models[target]
            turl = _preferred_url(model.get('sources') or [model.get('url', '')])
            tlink = ' ([{}]({}))'.format(_short_repo(turl), turl) if turl else ''
            lines.append('- [ ] `{}` — **归并**到 `{}` `[{}]`{}'.format(
                target, _clean_text(model['name'], 100), target[6:18], tlink))
    lines += [
        '',
        '> 勾选后：',
        '> - 下次定时 `update_ecosystem_stats` 会在扫描前自动应用裁决、在此回帖确认并关闭本 Issue；',
        '> - 如需**立刻生效**，可在最新流水线中手动运行 **`confirm_ecosystem_board_reviews`** 任务。',
        '',
        '<!-- ecosystem-review:ref={} candidate={} scan={} -->'.format(branch, candidate, scan_id),
        '',
    ]
    return '\n'.join(lines)


def parse_issue_marker(description):
    match = MARKER_RE.search(description or '')
    if not match:
        return None
    return {'ref': match.group(1), 'candidate': match.group(2), 'scan': match.group(3)}


def parse_issue_decision(description):
    checked = [match.group(2) for match in CHECKBOX_RE.finditer(description or '') if match.group(1).lower() == 'x']
    unique = list(dict.fromkeys(checked))
    if not unique:
        return None, 'unselected'
    if len(unique) > 1:
        return None, 'multiple'
    return unique[0], 'selected'


class GitLabIssueClient:
    """Minimal HTTPS client for reading and updating board review issues in this project."""

    def __init__(self, api_url, project_id, token):
        self.api_url = _url(api_url, 'CI_API_V4_URL')
        if not re.fullmatch(r'[1-9][0-9]*', str(project_id)):
            raise RegistryError('Invalid numeric identifier: CI_PROJECT_ID')
        self.project = str(project_id)
        if not isinstance(token, str) or not token or any(ch.isspace() for ch in token):
            raise RegistryError('Missing or invalid required variable: ' + ISSUE_TOKEN_ENV)
        self.token = token
        self.opener = build_opener(NoRedirect())

    @classmethod
    def from_environment(cls, environ=None):
        environ = os.environ if environ is None else environ
        token = environ.get(ISSUE_TOKEN_ENV)
        if not token:
            return None
        return cls(environ.get('CI_API_V4_URL'), environ.get('CI_PROJECT_ID'), token)

    def _request(self, method, path, payload=None):
        url = '{}/projects/{}{}'.format(self.api_url, self.project, path)
        headers = {
            'PRIVATE-TOKEN': self.token,
            'User-Agent': 'esp-board-manager-ecosystem-review',
        }
        data = None
        if payload is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        request = Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=30) as response:
                body = response.read().decode('utf-8')
                return json.loads(body) if body else {}
        except HTTPError as error:
            status = error.code
            error.close()
            raise RuntimeError('GitLab issue API {} {} failed with HTTP {}'.format(method, path.split('?', 1)[0], status)) from None
        except Exception as error:
            raise RuntimeError('GitLab issue API {} {} failed ({})'.format(
                method, path.split('?', 1)[0], type(error).__name__)) from None

    def ensure_label(self, name, color='#428BCA', description='Ecosystem board manual review'):
        try:
            self._request('POST', '/labels', {'name': name, 'color': color, 'description': description})
        except RuntimeError as error:
            if 'HTTP 409' not in str(error):
                # Label creation is optional if it already exists or caller lacks label permission.
                print('Warning: could not ensure label {}: {}'.format(name, error), file=sys.stderr)

    def list_open_issues(self, label):
        issues = []
        for page in range(1, 21):
            query = urlencode({'state': 'opened', 'labels': label, 'per_page': 100, 'page': page})
            batch = self._request('GET', '/issues?' + query)
            if not isinstance(batch, list) or not batch:
                break
            issues.extend(batch)
            if len(batch) < 100:
                break
        return issues

    def create_issue(self, title, description, labels):
        return self._request('POST', '/issues', {
            'title': title,
            'description': description,
            'labels': ','.join(labels),
        })

    def update_issue(self, iid, **fields):
        return self._request('PUT', '/issues/{}'.format(quote(str(iid), safe='')), fields)

    def list_notes(self, iid):
        notes = self._request('GET', '/issues/{}/notes?per_page=20&sort=desc'.format(quote(str(iid), safe='')))
        return notes if isinstance(notes, list) else []

    def add_note(self, iid, body):
        return self._request('POST', '/issues/{}/notes'.format(quote(str(iid), safe='')), {'body': body})


def _branch_issues(client, branch):
    label = review_label_for_branch(branch)
    matched = {}
    for issue in client.list_open_issues(label):
        marker = parse_issue_marker(issue.get('description'))
        if marker and marker['ref'] == branch:
            matched.setdefault(marker['candidate'], []).append(issue)
    return matched


def sync_review_issues(history, client, branch):
    """Create/update one issue per pending board and close obsolete issues for this branch."""
    _validate_history(history)
    scan_id = _latest_scan_id(history)
    label = review_label_for_branch(branch)
    pending = history.get('pending_reviews', {})
    models = {model['id']: model for model in history['latest']['boards']}
    partners = {case['board']['id']: key for key, case in pending.items()}
    existing = _branch_issues(client, branch)

    if pending:
        client.ensure_label(label)

    created, updated, closed = [], [], []
    for candidate, case in pending.items():
        title = issue_title(case['board']['name'], candidate, branch)
        body = render_review_issue(candidate, case, models, pending, partners, branch, scan_id)
        open_list = existing.pop(candidate, [])
        if open_list:
            primary = open_list[0]
            _, status = parse_issue_decision(primary.get('description'))
            if status == 'unselected' and (primary.get('title') != title or primary.get('description') != body):
                client.update_issue(primary['iid'], title=title, description=body)
                updated.append(primary['iid'])
            for duplicate in open_list[1:]:
                client.add_note(duplicate['iid'], '重复待审 Issue，请以 #{} 为准，已自动关闭。'.format(primary['iid']))
                client.update_issue(duplicate['iid'], state_event='close')
                closed.append(duplicate['iid'])
        else:
            issue = client.create_issue(title, body, [label])
            created.append(issue.get('iid'))
            print('Created review issue #{}: {} ({})'.format(
                issue.get('iid'), title, issue.get('web_url', '')))

    for candidate, open_list in existing.items():
        for issue in open_list:
            client.add_note(issue['iid'], '最新扫描 `#{} ` 中该候选 `{}` 已不再需要人工审核，已自动关闭。'.format(scan_id, candidate))
            client.update_issue(issue['iid'], state_event='close')
            closed.append(issue['iid'])

    print('Review issues synced (branch={}, pending={}, created={}, updated={}, closed={}).'.format(
        branch, len(pending), len(created), len(updated), len(closed)))
    return {'created': created, 'updated': updated, 'closed': closed}


def apply_review_issues(registry, client, output, updated_at, remote=None):
    """Apply checked decisions from open review issues, archive once, publish on main, and close issues."""
    history = registry.load()
    if history is None:
        print('No board history exists on this branch yet; skipping issue review apply.')
        return None
    _validate_history(history)
    branch = registry.run['ref']
    scan_id = _latest_scan_id(history)
    open_by_candidate = _branch_issues(client, branch)
    if not open_by_candidate:
        print('No open review issues on branch {}.'.format(branch))
        return history

    applied = []
    skipped_multiple = []
    obsolete = []
    step_index = 0

    for candidate, issues in sorted(open_by_candidate.items()):
        issue = issues[0]
        for duplicate in issues[1:]:
            obsolete.append((duplicate['iid'], '重复待审 Issue，请以 #{} 为准，已自动关闭。'.format(issue['iid'])))
        pending = history.get('pending_reviews', {})
        if candidate not in pending:
            obsolete.append((issue['iid'], '该候选 `{}` 已不在最新待审清单中，已自动关闭。'.format(candidate)))
            continue
        choice, status = parse_issue_decision(issue.get('description'))
        if status == 'unselected':
            continue
        if status == 'multiple':
            skipped_multiple.append(issue['iid'])
            notes = client.list_notes(issue['iid'])
            if not notes or (notes[0].get('body') or '').strip() != MULTIPLE_CHOICE_NOTE:
                client.add_note(issue['iid'], MULTIPLE_CHOICE_NOTE)
            continue

        case = pending[candidate]
        if choice != 'include' and choice not in case['targets']:
            client.add_note(issue['iid'], '⚠️ 所选裁决 `{}` 不在当前允许的目标列表中，请核对最新正文后重新勾选。'.format(choice))
            continue

        step_index += 1
        step_run = dict(registry.run)
        if step_index > 1:
            step_run['id'] = '{}-{}'.format(registry.run['id'], step_index)
        next_history = confirm_board(history, step_run, scan_id, candidate, choice, updated_at)
        if next_history is not history:
            history = next_history
            entry = history['entries'][-1]['board_review']
            applied.append((issue['iid'], entry))

    if applied:
        save_history(history, output, registry)
        if remote:
            publish_review(history, remote)
        total_boards = history['entries'][-1]['counts']['boards']
        applied_iids = set()
        for iid, entry in applied:
            applied_iids.add(iid)
            if entry['decision'] == 'include':
                summary = '**独立录入**为新型号 `{}` (`{}`)'.format(entry['model'], entry['model_id'][:18])
            elif entry['decision'] == 'pair':
                summary = '**合并录入**到 `{}` (`{}`，配对候选 `{}`)'.format(
                    entry['model'], entry['model_id'][:18], entry['partner'])
            else:
                summary = '**归并**到 `{}` (`{}`)'.format(entry['model'], entry['model_id'][:18])
            note = (
                '✅ 已应用审核裁决：{}。\n\n'
                '- 归档任务：[Run {}]({})\n'
                '- 当前分支 `{}` 统计板卡数：**{}**{}'
            ).format(
                summary,
                registry.run['id'],
                registry.run['url'],
                branch,
                total_boards,
                '（已同步发布公开统计）' if remote else '（测试分支仅更新私有测试归档）',
            )
            client.add_note(iid, note)
            client.update_issue(iid, state_event='close')

        # Close partner issues automatically resolved by a paired decision.
        remaining_pending = history.get('pending_reviews', {})
        obsolete_iids = {iid for iid, _ in obsolete}
        for candidate, issues in sorted(open_by_candidate.items()):
            iid = issues[0]['iid']
            if iid not in applied_iids and iid not in obsolete_iids and candidate not in remaining_pending:
                obsolete.append((iid, '✅ 该候选已随本批关联裁决一并确认完成，已自动关闭。'))
                obsolete_iids.add(iid)

    for iid, reason in obsolete:
        client.add_note(iid, reason)
        client.update_issue(iid, state_event='close')

    print('Review issues applied (branch={}, applied={}, multiple={}, closed_obsolete={}).'.format(
        branch, len(applied), len(skipped_multiple), len(obsolete)))
    return history


def apply_review(registry, scan_job, candidate, choice, output, updated_at):
    previous = registry.load()
    if previous is None:
        raise ValueError('No board history exists on this branch')
    result = confirm_board(previous, registry.run, scan_job, candidate, choice, updated_at)
    if result is previous:
        print('Board already confirmed. Keeping the current inventory.')
    else:
        save_history(result, output, registry)
    return result


def publish_review(history, remote):
    _validate_history(history)
    latest = history['entries'][-1]
    if 'board_review' not in latest or latest['run']['ref'] != 'main':
        raise ValueError('Only confirmed main-branch board reviews can update public totals')
    counts = latest['counts']
    snapshot = {'updated_at': latest['updated_at'], 'boards': {'count': counts['boards']},
                'projects': {'count': counts['projects']}}
    publish_files(public_files(snapshot), remote)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)

    sync_cmd = commands.add_parser('sync-issues')
    sync_cmd.add_argument('--history', required=True, type=Path)
    sync_cmd.add_argument('--branch', default=os.environ.get('CI_COMMIT_BRANCH', ''))
    sync_cmd.add_argument('--allow-missing-token', action='store_true')

    apply_issues_cmd = commands.add_parser('apply-issues')
    apply_issues_cmd.add_argument('--output', required=True, type=Path)
    apply_issues_cmd.add_argument('--remote')
    apply_issues_cmd.add_argument('--allow-missing-token', action='store_true')

    apply_cmd = commands.add_parser('apply')
    apply_cmd.add_argument('--scan', required=True)
    apply_cmd.add_argument('--candidate', required=True)
    apply_cmd.add_argument('--choice', required=True)
    apply_cmd.add_argument('--output', required=True, type=Path)
    apply_cmd.add_argument('--remote')

    args = parser.parse_args(argv)
    try:
        if args.action == 'sync-issues':
            history = json.loads(args.history.read_text(encoding='utf-8'))
            pending = history.get('pending_reviews', {})
            print('Pending board definitions: {}'.format(len(pending)))
            for candidate, case in pending.items():
                board = case['board']
                print('  - {} [{}]: {} ({})'.format(
                    board['name'], candidate.removeprefix('outside-'),
                    board.get('url', ''), case.get('reason', '')))
            client = GitLabIssueClient.from_environment()
            if client is None:
                if args.allow_missing_token:
                    print('Warning: {} is not set; skipping GitLab review issue sync.'.format(ISSUE_TOKEN_ENV))
                    return 0
                raise RegistryError('Missing required variable: ' + ISSUE_TOKEN_ENV)
            branch = args.branch or history['entries'][-1]['run']['ref']
            sync_review_issues(history, client, branch)
        elif args.action == 'apply-issues':
            client = GitLabIssueClient.from_environment()
            if client is None:
                if args.allow_missing_token:
                    print('Warning: {} is not set; skipping GitLab review issue apply.'.format(ISSUE_TOKEN_ENV))
                    return 0
                raise RegistryError('Missing required variable: ' + ISSUE_TOKEN_ENV)
            registry = HistoryRegistry.from_environment()
            if (registry.run['ref'] == 'main') != bool(args.remote):
                raise ValueError('A GitHub destination is required only for main-branch reviews')
            timestamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            apply_review_issues(registry, client, args.output, timestamp, remote=args.remote)
        else:
            registry = HistoryRegistry.from_environment()
            if (registry.run['ref'] == 'main') != bool(args.remote):
                raise ValueError('A GitHub destination is required only for main-branch reviews')
            timestamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            history = apply_review(registry, args.scan, args.candidate, args.choice, args.output, timestamp)
            if args.remote:
                publish_review(history, args.remote)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        print('Board review failed: {}'.format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
