# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

"""Match current board definitions to the private inventory across all sources."""

from collections import defaultdict
from pathlib import PurePosixPath
import re

from board_stats_decisions import _ledger_entries, apply_board_decisions
from discover_board_stats import CollectionError, _lineage, consolidate_board_sources
from ecosystem_history import board_entity
from review_board_stats import _configuration_pairs, _names, _normalize, _source, board_candidate


GENERIC_NAMES = {'board', 'boards', 'default', 'custom', 'main'}


def _model_owners(previous, ledger):
    """Index confirmed identities before discovery copies are matched to the catalog."""
    owners = {tuple(t): model['id'] for model in previous for t in model['identities']}
    if ledger is None:
        return owners
    # Before the first archive, use the review ID as a temporary owner.
    # A distinct_from target can also have its own include entry.
    distinct = set()
    for entry in _ledger_entries(ledger):
        if entry['decision'] != 'include':
            continue
        for kind, name, path, chip in entry['selectors']:
            review = ('review', entry['id'], chip)
            owners.setdefault((kind, name, path or '.', chip), owners.get(review, review))
            distinct.update(('source', repo, target or '.', chip) for repo, target in entry['distinct_from'])
    for token in distinct:
        owners.setdefault(token, token)
    return owners


def preserve_distinct_models(boards, filters, previous):
    """Split exact copies only where their tree would join separate model IDs."""
    owners = _model_owners(previous, filters.get('board_decisions'))
    if not owners:
        return boards

    # A matching model may be absent from this scan but still be a possible
    # owner of a new copy. Only current models can be offered for review.
    tree_models = defaultdict(set)
    for model in previous:
        for key in model.get('fingerprints', ()):
            if key[0] == 'tree':
                tree_models[model['chip'].casefold(), key[1]].add(model['id'])

    lineages = filters.get('board_lineages', [])
    known = {}
    for pack in boards['packs']:
        for definition in pack.get('definitions', []):
            chip = definition['chip'].casefold()
            for origin in definition['origins']:
                repo, path = _source(origin)
                source = ('source', repo, path, chip)
                owner = owners.get(('source', repo, path or '.', chip))
                if owner is None and lineages:
                    # Discovery kept only the primary origin's lineage.
                    lineage, _ = _lineage(origin, chip, lineages)
                    if lineage and len(lineage) == 3:
                        lineage = ('lineage', lineage[0].casefold(), lineage[1].casefold(), chip)
                    owner = owners.get(lineage)
                sha = origin.get('tree_sha') or definition.get('tree_sha')
                if owner is not None and sha:
                    tree = (chip, sha)
                    tree_models[tree].add(owner)
                    known[source] = (tree, owner)

    # Keep unknown copies in their own group for comparison against all owners.
    separate = {source: owner for source, (tree, owner) in known.items() if len(tree_models[tree]) > 1}
    if not separate:
        return boards
    return consolidate_board_sources(boards, lineages, source_models=separate)


def _without_custom(name):
    return re.sub(r'[-_\s]+custom$', '', name, flags=re.IGNORECASE)


def _described_model(info, chip):
    """Accept a model title only when it corroborates the declared board name."""
    declared = info.get('board')
    description = info.get('description')
    vendor = _normalize(info.get('manufacturer'))
    if not vendor or not isinstance(declared, str) or not isinstance(description, str):
        return None
    declared = declared.strip()
    name = _without_custom(declared)
    part = _normalize(name).removeprefix(vendor)
    title = re.split(r'\s+-\s+|[–—(:,;]', description, maxsplit=1)[0].strip()
    if name != declared:
        title = re.split(r'\s+custom\b', title, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    bare_title = re.sub(r'\s+(?:(?:ai\s+)?development\s+)?board$', '', title, flags=re.IGNORECASE)
    if not part or part not in {_normalize(text).removeprefix(vendor) for text in (title, bare_title)}:
        return None

    # Normalize a generic board suffix and an explicitly positioned chip name.
    # Keep model suffixes such as 'pro' or 'v2' as part of the designation.
    bare_name = re.sub(r'[-_\s]+board$', '', name, flags=re.IGNORECASE)
    bare_part = _normalize(bare_name).removeprefix(vendor)
    if not bare_part or bare_part in GENERIC_NAMES or bare_part == chip:
        return None
    if bare_part.startswith(chip):
        part = bare_part
    chip_suffix = chip.removeprefix('esp32')
    if chip_suffix and chip_suffix != chip:
        reordered = re.fullmatch(r'esp[-_\s]+(.+)[-_\s]+' + re.escape(chip_suffix), bare_name, flags=re.IGNORECASE)
        if reordered:
            part = chip + _normalize(reordered[1])
    return 'described_model', vendor, part


def _fingerprints(row):
    origins = row['origins']
    # Scoped lineage aliases have already been applied during discovery.
    names = _names(row, origins) - GENERIC_NAMES
    vendors = {_normalize(o.get('info', {}).get('manufacturer')) for o in origins} - {''}
    keys = {('tree', o['tree_sha']) for o in origins if o.get('tree_sha')}
    keys.update(('pair', *pair) for pair in _configuration_pairs(origins))
    keys.update(('vendor', vendor) for vendor in vendors)
    chip = _normalize(row['chip'])
    suffix = chip.removeprefix('esp32')
    for origin in origins:
        path = PurePosixPath(origin['path'])
        info = origin.get('info', {})
        if origin.get('repository') and path.name and _normalize(path.name) == _normalize(info.get('board')):
            keys.add(('pack', origin['repository'].casefold(), str(path.parent)))
        described = _described_model(info, chip)
        if described:
            keys.add(described)
    for name in names:
        keys.add(('name', name))
        for vendor in vendors:
            # A pack may prefix the same part number with its manufacturer's name.
            part = name.removeprefix(vendor)
            if part:
                keys.add(('part', vendor, part))
            # Reordered chip and model tokens are only a hint, e.g. a board
            # called esp_<model>_s3_board versus esp32_s3_<model>.
            family = part.removeprefix(chip).removeprefix('esp').removesuffix('board').removesuffix(suffix)
            if family:
                keys.add(('family', vendor, family))
        if name.endswith('custom'):
            keys.add(('variant', name.removesuffix('custom')))
    return keys


def _previous_keys(model):
    # Earlier schema-1 archives have source paths and a name but no hashes.
    origins = [{'path': token[2]} for token in model['identities'] if token[0] == 'source']
    keys = _fingerprints({'board': model['name'], 'chip': model['chip'], 'origins': origins})
    keys.update(tuple(key) for key in model.get('fingerprints', []))
    return keys


def _relation(left, right):
    """A shared YAML pair alone is inconclusive: different products can reuse it."""
    shared = left & right
    kinds = {key[0] for key in shared}
    if kinds & {'tree', 'described_model'}:
        return 'same'
    if kinds & {'name', 'part'}:
        if 'vendor' not in kinds and all(any(k[0] == 'vendor' for k in group) for group in (left, right)):
            return 'vendor_conflict'
        return 'same'
    # The same manufacturer and reordered part name corroborate an exact
    # match of both the device configuration and the peripheral pin map.
    if {'family', 'pair'} <= kinds:
        return 'same'
    if 'family' in kinds or ('pair' in kinds and 'pack' not in kinds):
        return 'uncertain'
    if any(('name', key[1]) in right for key in left if key[0] == 'variant'):
        return 'uncertain'
    return None


def _groups(rows, owners):
    """Apply explicit equivalences before comparing names and configuration."""
    by_source = {_source(origin): i for i, row in enumerate(rows) for origin in row['origins']}
    groups = defaultdict(list)
    # A human may already have resolved a legacy alias with a missing target.
    # Do not let that stale rule override the confirmed source on the next scan.
    for row in rows:
        if row['reviewed'] and ('review', 'pipeline-' + row['id'], row['chip'].casefold()) in owners:
            row.update(decision='include', decision_reason='Confirmed in a previous pipeline')
            row.pop('target', None)
            row.pop('review_identity', None)
    for index, row in enumerate(rows):
        if row['reviewed'] and row['decision'] == 'pending':
            target = row.get('missing_target')
            chip = row['chip'].casefold()
            owner = target and owners.get(('source', target[0], target[1] or '.', chip))
            if not owner or not any(owners.get(('source', repo, path or '.', chip)) == owner
                                    for repo, path in map(_source, row['origins'])):
                continue
            row.update(decision='include', decision_reason='Previously linked to the missing target')
        if row['decision'] == 'alias':
            index = by_source[_source(row['target'])]
            if rows[index]['decision'] == 'alias' or (rows[index]['reviewed'] and rows[index]['decision'] == 'pending'):
                raise CollectionError('A board alias requires a unique active target')
        group = rows[index].get('review_identity', index)
        groups[group].append(row)
    return groups.values()


def _pending(rows, reason):
    for row in rows:
        row.update(decision='pending', decision_reason=reason)
        row.pop('target', None)


def _assign(rows, previous, mappings):
    """Anchor stable identities first so a new source cannot join two existing models."""
    owners = {tuple(t): m['id'] for m in previous for t in m['identities']}
    previous_sources = {token[:-1] for token in owners if token[0] in ('source', 'lineage')}
    evidence = {m['id']: _previous_keys(m) for m in previous}
    chips = {m['id']: m['chip'] for m in previous}
    assigned = defaultdict(list)
    unresolved = {}
    targets = {}
    pending_matches = []
    exclusions = defaultdict(set)
    distinct_sources = {tuple(s) for row in rows for s in row.get('distinct_from', [])}
    for group in _groups(rows, owners):
        tokens = set()
        keys = set()
        for row in group:
            entity = board_entity(row, row.get('review_identity'))
            tokens.update(tuple(t) for t in entity['identities'])
            keys.update(_fingerprints(row))
        chip_set = {t[-1] for t in tokens}
        if len(chip_set) != 1:
            _pending(group, 'Conflicting chips for one board identity')
            continue
        chip = chip_set.pop()
        matches = {owners[t] for t in tokens if t in owners}
        if len(matches) > 1:
            raise CollectionError('A board definition joins separate historical models')
        manual = [r for r in group if r['decision'] == 'include']
        if not matches and not manual and any(t[:-1] in previous_sources for t in tokens):
            _pending(group, 'Chip changed at an existing source')
            continue
        identity = next(iter(matches), min(tokens))
        chips[identity] = chip
        evidence.setdefault(identity, set()).update(keys)
        distinct = any(_source(o) in distinct_sources for row in group for o in row['origins'])
        if matches or manual:
            assigned[identity].extend(group)
        elif distinct or any(row['decision'] == 'alias' for row in group):
            targets[identity] = group
        else:
            unresolved[identity] = group
        for row in manual:
            exclusions[identity].update(tuple(s) for s in row.get('distinct_from', []))

    # A reviewed alias identifies the target of a copy, not a newly counted
    # model. Resolve those targets against the archive before ordinary copies.
    if targets:
        target_evidence = {key: value for key, value in evidence.items() if key not in unresolved}
        _match_new_models(targets, assigned, target_evidence, chips, exclusions, previous, pending_matches,
                          reviewed_targets=True)
        for key in targets:
            del evidence[key]
        for key, group in assigned.items():
            for row in group:
                evidence.setdefault(key, set()).update(_fingerprints(row))
    hints = defaultdict(set)
    for mapping in mappings:
        hints[_source(mapping)].update(_source(t) for t in mapping.get('known_matches', []))
    for key, group in unresolved.items():
        for row in group:
            for origin in row['origins']:
                evidence[key].update(('hint', *target) for target in hints[_source(origin)])
    _match_new_models(unresolved, assigned, evidence, chips, exclusions, previous, pending_matches)
    return assigned, pending_matches


def _vendor_bridges(neighbors, evidence):
    """Find sources with no manufacturer that would join incompatible vendors."""
    vendors = {key: {v[1] for v in evidence[key] if v[0] == 'vendor'} for key in neighbors}
    unseen = {key for key in vendors if not vendors[key]}
    bridges = set()
    while unseen:
        group = {unseen.pop()}
        queue = list(group)
        adjacent = set()
        while queue:
            for other in neighbors[queue.pop()]:
                if vendors[other]:
                    adjacent.add(other)
                elif other in unseen:
                    unseen.remove(other)
                    group.add(other)
                    queue.append(other)
        if len(adjacent) > 1 and not set.intersection(*(vendors[key] for key in adjacent)):
            bridges.update(group)
    return bridges


def _match_new_models(unresolved, assigned, evidence, chips, exclusions, previous, pending_matches,
                      reviewed_targets=False):
    # Compare the entire batch before assigning it. Only unanchored candidates
    # may connect to one another. Existing IDs always remain separate.
    neighbors = defaultdict(set)
    uncertain = defaultdict(set)
    conflicts = set()
    sources_by_key = {}
    labels = {m['id']: (m['name'], m['url'], None) for m in previous}
    for key, group in {**unresolved, **assigned}.items():
        sources_by_key[key] = {_source(o) for row in group for o in row['origins']}
        primary = min(group, key=lambda r: (r['decision'] == 'alias', _source(r['primary'])))
        labels[key] = (primary['board'], primary['primary']['url'], primary)
    for key in unresolved:
        sources = sources_by_key[key]
        hints = {k[1:] for k in evidence[key] if k[0] == 'hint'}
        for other, other_keys in evidence.items():
            if other == key or chips[other] != chips[key] or sources & exclusions[other]:
                continue
            relation = _relation(evidence[key], other_keys)
            if relation == 'same':
                neighbors[key].add(other)
                neighbors[other].add(key)
            elif relation == 'vendor_conflict':
                conflicts.add(key)
                uncertain[key].add(other)
            elif relation == 'uncertain' or hints & sources_by_key.get(other, set()):
                uncertain[key].add(other)

    # Keep the named endpoints independent. If the bridge itself was already
    # counted, only the new sources trying to join it can go to review.
    bridges = _vendor_bridges(neighbors, evidence)
    blocked = bridges.intersection(unresolved)
    for anchor in bridges.difference(unresolved):
        blocked.update(neighbors[anchor])
    for key in blocked:
        conflicts.add(key)
        uncertain[key].update(neighbors[key])
    for key in unresolved:
        if key in blocked:
            neighbors[key].clear()
        else:
            neighbors[key].difference_update(blocked)

    visited = set()
    for start in unresolved:
        if start in visited:
            continue
        component, anchors, queue = set(), set(), [start]
        while queue:
            key = queue.pop()
            if key not in unresolved:
                anchors.add(key)
            elif key not in component:
                component.add(key)
                queue.extend(neighbors[key])
        visited.update(component)
        group = [row for key in sorted(component) for row in unresolved[key]]
        possible = set().union(*(uncertain[key] for key in component)) - component
        if not anchors and not any(k[0] == 'name' for key in component for k in evidence[key]):
            _pending(group, 'No specific model name in the board metadata or directory')
        elif component & conflicts:
            _pending(group, 'Conflicting manufacturers among matching sources')
        elif len(anchors) > 1:
            _pending(group, 'Matches multiple existing models')
        elif not anchors and possible and not reviewed_targets:
            _pending(group, 'Possible variant or conflicting model evidence')
        else:
            assigned[next(iter(anchors), min(component))].extend(group)
            continue
        pending_matches.append((group, {key: labels[key] for key in anchors | possible}))


def _annotate_pending_matches(pending_matches, active_ids):
    """Expose the model ID only after the target has been counted."""
    for group, options in pending_matches:
        targets = set()
        for key, (name, url, row) in options.items():
            model_id = row.get('model_id', '') if row is not None else ''
            if key in active_ids:
                model_id = key
            targets.add((name, url, model_id))
        matches = []
        for name, url, model_id in sorted(targets):
            match = {'board': name, 'url': url}
            if model_id:
                match['model_id'] = model_id
            matches.append(match)
        for row in group:
            row['possible_matches'] = [dict(match) for match in matches]


def _model(group, previous):
    known = {tuple(t) for t in previous['identities']} if previous else set()

    def priority(row):
        repo, path = _source(row['primary'])
        existing = ('source', repo, path or '.', row['chip'].casefold()) in known
        original = previous and previous.get('primary_source') == [repo, path]
        custom = row['board'] != _without_custom(row['board'])
        return row['decision'] == 'alias', row['decision'] != 'include', not original, not existing, custom, repo, path

    group.sort(key=priority)
    primary = group[0]
    model = board_entity(primary, primary.get('review_identity'))
    tokens = set(known)
    links = set()
    fingerprints = {tuple(key) for key in previous.get('fingerprints', [])} if previous else set()
    for row in group:
        entity = board_entity(row, row.get('review_identity'))
        tokens.update(tuple(t) for t in entity['identities'])
        links.update(entity['sources'])
        fingerprints.update(_fingerprints(row))
    if previous:
        model['id'] = previous['id']
    model.update(identities=sorted(map(list, tokens)), sources=sorted(links), url=primary['primary']['url'],
                 primary_source=list(_source(primary['primary'])),
                 fingerprints=sorted(map(list, fingerprints)))
    for row in group:
        row['model_id'] = model['id']
        if row is primary:
            row['decision'] = 'include'
            if not row['reviewed']:
                row['decision_reason'] = 'Existing model' if previous else 'New model'
        else:
            row['decision'] = 'alias'
            row['target'] = dict(primary['primary'], board=primary['board'], chip=primary['chip'])
            if not row['reviewed']:
                row['decision_reason'] = 'Same model and chip'
    return model


def build_board_catalog(boards, review, filters, previous=()):
    """Return the current inventory plus one explainable decision per definition."""
    candidates = review['candidates'] + [
        board_candidate(pack, definition) for pack in boards['packs'] if pack.get('listed')
        for definition in pack.get('definitions', [])]
    summary = apply_board_decisions(boards, {'candidates': candidates}, filters['board_decisions'], all_sources=True)
    rows = summary['candidates']
    old = {model['id']: model for model in previous}
    groups, pending_matches = _assign(rows, previous, filters.get('board_review_matches', []))
    models = [_model(group, old.get(key)) for key, group in groups.items()]
    _annotate_pending_matches(pending_matches, {model['id'] for model in models})
    for row in rows:
        if row['decision'] == 'pending':
            row['fingerprints'] = sorted(map(list, _fingerprints(row)))
    known = sum(row['listed'] and row['decision'] == 'include' for row in rows)
    summary.update(models=sorted(models, key=lambda m: m['id']), approved_count=len(models),
                   known_count=known, included_count=len(models) - known,
                   aliased_count=sum(row['decision'] == 'alias' for row in rows),
                   pending_count=sum(row['decision'] == 'pending' for row in rows))
    return summary
