#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

"""Archive private daily count changes and source links in this GitLab project."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

from collect_ecosystem_stats import write_report
from discover_board_stats import CollectionError
from ecosystem_history import build_history, previous_boards, render_changes, render_history
from gitlab_ecosystem_history import HistoryRegistry
from publish_ecosystem_stats import validate_snapshot


def archive_history(source, output, registry=None):
    """Validate a complete scan, retain its local report, then durably archive it."""
    source, output = Path(source), Path(output)
    snapshot = validate_snapshot(source)
    registry = registry if registry is not None else HistoryRegistry.from_environment()
    previous = registry.load()
    if previous is not None and 'models' in snapshot['boards'].get('decision_summary', {}):
        inventory = previous_boards(previous, registry.run)
        # A retry must compare the original snapshot digest, not reclassify the
        # just-added boards using this job's own archive as their baseline.
        if not any(entry['run']['id'] == registry.run['id'] for entry in previous['entries']):
            snapshot = write_report(snapshot, source, inventory)
    history = build_history(previous, snapshot, registry.run)
    save_history(history, output, registry)
    return history


def save_history(history, output, registry):
    """Use the same private artifacts and immutable archive for scans and reviews."""
    markdown = render_history(history)
    changes = render_changes(history, registry.run['id'])
    files = {'history.json': json.dumps(history, ensure_ascii=False, indent=2) + '\n',
             'README.md': markdown, 'changes.md': changes}
    if output.is_symlink():
        raise ValueError('History output must be a regular directory')
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(output)) as temporary:
        for name, content in files.items():
            (Path(temporary) / name).write_text(content, encoding='utf-8')
        for name in files:
            (Path(temporary) / name).replace(output / name)
    registry.save(history, markdown, changes)
    print('Private history archived to package {} version {} with {} records and {} supported boards.'.format(
        registry.package_name, registry.version, len(history['entries']), len(history['latest']['boards'])))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path, help='Directory containing the complete private scan')
    parser.add_argument('--output', type=Path, help='Local private history report; defaults to SOURCE/history')
    args = parser.parse_args(argv)
    try:
        archive_history(args.source, args.output if args.output is not None else args.source / 'history')
    except (CollectionError, OSError, ValueError, RuntimeError) as error:
        print('Private history archive failed; public statistics were not updated: {}'.format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
