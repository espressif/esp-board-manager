# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

"""Collect published release evidence for one registry dependency hop to BMGR."""

from html.parser import HTMLParser
from http.client import HTTPException
import json
import re
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from idf_component_tools.registry.api_models import DependencyResponse
from idf_component_tools.semver import SimpleSpec, Version
from idf_component_tools.utils import canonical_component_name

from discover_board_stats import CollectionError


REGISTRY_URL = 'https://components.espressif.com'
BMGR = 'espressif/esp_board_manager'
COMPONENT_LINK = re.compile(r'/components/([A-Za-z0-9_-]+/[A-Za-z0-9_-]+)(?:/versions/[^/?#]+/readme)?')


def is_official_registry(url):
    """Recognize the public registry and its older Component Manager API spelling."""
    return isinstance(url, str) and url.removesuffix('/') in (
        REGISTRY_URL, REGISTRY_URL + '/api', 'https://api.components.espressif.com',
    )


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get(opener, path):
    request = Request(REGISTRY_URL + path, headers={'User-Agent': 'esp-board-manager/ecosystem-stats'})
    for attempt in range(3):
        try:
            with opener.open(request, timeout=20) as response:
                if response.status != 200:
                    raise CollectionError('Unexpected HTTP {} from the public registry at {}'.format(response.status, path))
                return response.read().decode('utf-8')
        except HTTPError as error:
            error.close()
            reason = 'HTTP {}'.format(error.code)
            if error.code not in (408, 429, 500, 502, 503, 504):
                break
        except (OSError, HTTPException) as error:
            reason = type(error).__name__
        except UnicodeError:
            raise CollectionError('Invalid UTF-8 from the public registry at ' + path) from None
        if attempt < 2:
            time.sleep(2 ** attempt)
    raise CollectionError('Public registry request failed at {} ({})'.format(path, reason))


class _DependentsPage(HTMLParser):
    """Read the count from the Dependents tab and names only from its result list."""

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.count = None
        self.names = set()
        self.next_link = None
        self.list_closed = False
        self.list_depth = 0
        self.in_nav = False
        self.anchor = None
        self.anchor_text = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == 'ul':
            if self.list_depth:
                self.list_depth += 1
            elif fields.get('role') == 'list':
                if self.list_closed:
                    raise CollectionError('Ambiguous Dependents result list')
                self.list_depth = 1
        elif tag == 'nav':
            self.in_nav = True
        elif tag == 'a':
            href = fields.get('href') or ''
            if href.startswith(REGISTRY_URL + '/'):
                href = href[len(REGISTRY_URL):]
            if not href.startswith('/'):
                href = ''
            path = unquote(href.partition('?')[0])
            if self.list_depth:
                match = COMPONENT_LINK.fullmatch(path)
                if not match:
                    raise CollectionError('Invalid component link in the public registry Dependents list')
                self.names.add(canonical_component_name(match.group(1)))
            elif fields.get('role') == 'tab' and path == self.path:
                self.anchor = ('tab', href)
            elif self.in_nav:
                self.anchor = ('nav', href)

    def handle_data(self, data):
        if self.anchor:
            self.anchor_text.append(data)

    def handle_endtag(self, tag):
        if tag == 'ul' and self.list_depth:
            self.list_depth -= 1
            self.list_closed = self.list_depth == 0
        elif tag == 'nav':
            self.in_nav = False
        elif tag == 'a' and self.anchor:
            kind, href = self.anchor
            label = ' '.join(' '.join(self.anchor_text).split())
            if kind == 'tab':
                match = re.fullmatch(r'Dependents ([0-9]+)', label)
                if self.count is not None or not match:
                    raise CollectionError('Invalid count in the public registry Dependents tab')
                self.count = int(match.group(1))
            elif label == 'Next':
                if self.next_link is not None:
                    raise CollectionError('Ambiguous next Dependents page')
                self.next_link = href
            self.anchor = None
            self.anchor_text = []


def _dependent_names(opener, version):
    path = '/components/{}/versions/{}/dependents'.format(BMGR, version)
    names = set()
    expected = None
    page_number = 1
    while True:
        query = '?language=en' if page_number == 1 else '?language=en&page={}'.format(page_number)
        page = _DependentsPage(path)
        try:
            page.feed(_get(opener, path + query))
            page.close()
        except (ValueError, AssertionError):
            raise CollectionError('Invalid HTML in the public registry Dependents page') from None
        if page.count is None or not page.list_closed or page.list_depth:
            raise CollectionError('Missing Dependents count or complete result list')
        if expected is not None and page.count != expected:
            raise CollectionError('The public registry Dependents count changed during collection')
        expected = page.count
        previous_size = len(names)
        names.update(page.names)
        if page.next_link is None:
            if len(names) != expected:
                raise CollectionError('Public registry lists {} of {} advertised dependents'.format(len(names), expected))
            return sorted(names)
        if len(names) == previous_size or len(names) >= expected:
            raise CollectionError('Inconsistent public registry Dependents pagination')
        page_number += 1
        next_path, _, next_query = page.next_link.partition('?')
        pages = {'page': [str(page_number)]}
        if unquote(next_path) != path or parse_qs(next_query, keep_blank_values=True) not in (
                pages, dict(pages, language=['en'])):
            raise CollectionError('Invalid next link in the public registry Dependents page')


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('duplicate public registry JSON field')
    return fields


def _qualified_name(namespace, name):
    if not all(isinstance(part, str) and re.fullmatch(r'[A-Za-z0-9_-]+', part) for part in (namespace, name)):
        raise CollectionError('Invalid component identity in public registry metadata')
    return canonical_component_name(namespace + '/' + name)


def _published_releases(opener, component):
    try:
        data = json.loads(_get(opener, '/api/components/' + component), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise CollectionError('Invalid public registry JSON for ' + component) from None
    if (not isinstance(data, dict) or _qualified_name(data.get('namespace'), data.get('name')) != component
            or not isinstance(data.get('versions'), list) or not data['versions']):
        raise CollectionError('Invalid component or version list from the public registry for ' + component)
    for release in data['versions']:
        if (not isinstance(release, dict) or not isinstance(release.get('version'), str)
                or release['version'] != release['version'].strip() or 'yanked_at' not in release):
            raise CollectionError('Invalid public registry release for ' + component)
        try:
            version = Version(release['version'])
        except ValueError:
            raise CollectionError('Invalid public registry version for ' + component) from None
        yanked = release['yanked_at']
        if yanked is None:
            if not isinstance(release.get('dependencies'), list):
                raise CollectionError('Missing public registry release dependencies for ' + component)
            yield version, release
        elif not isinstance(yanked, str) or not yanked.strip():
            raise CollectionError('Invalid public registry yank status for ' + component)


def _requires_bmgr(dependency, component):
    invalid = 'Invalid public registry dependency metadata for ' + component
    if not isinstance(dependency, dict) or not isinstance(dependency.get('source'), str) or not dependency['source']:
        raise CollectionError(invalid)
    if dependency['source'] != 'service':
        return False
    try:
        response = DependencyResponse.model_validate(dependency, strict=True)
        SimpleSpec(response.spec or '*')
    except ValueError:
        raise CollectionError(invalid) from None
    # ComponentRequirement.from_dependency_response defaults the registry and gives public visibility precedence.
    return (_qualified_name(response.namespace, response.name) == BMGR
            and is_official_registry(response.registry_url or REGISTRY_URL)
            and (response.is_public or response.require) and not response.rules and not response.matches)


def load_registry_dependents() -> dict[str, dict[str, bool]]:
    """Return every available version of candidates with a confirmed BMGR dependency."""
    opener = build_opener(_NoRedirect())
    stable = [(version, release['version']) for version, release in _published_releases(opener, BMGR)
              if not version.prerelease]
    if not stable:
        raise CollectionError('No stable, published BMGR release is available in the public registry')
    latest = max(stable, key=lambda entry: entry[0])[1]
    catalogue = {}
    for component in _dependent_names(opener, latest):
        versions = {}
        for _, release in _published_releases(opener, component):
            version = release['version']
            # Check every dependency before accepting this release, even after a positive match.
            requires = [_requires_bmgr(dep, component) for dep in release['dependencies']]
            # The registry can return multiple uploads for the same version.
            versions[version] = versions.get(version, True) and any(requires)
        if any(versions.values()):
            catalogue[component] = versions
    return catalogue
