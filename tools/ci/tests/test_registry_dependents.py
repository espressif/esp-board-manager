# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0

import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.response import addinfourl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from discover_board_stats import CollectionError
from registry_dependents import REGISTRY_URL, is_official_registry, load_registry_dependents

REGISTRY = 'https://components.espressif.com'
BMGR = 'espressif/esp_board_manager'
API = REGISTRY + '/api/components/'
PAGE_PATH = '/components/' + BMGR + '/versions/0.10.0~2/dependents'
PAGE = REGISTRY + PAGE_PATH + '?language=en'


def release(version, dependencies=(), yanked=None):
    return {'version': version, 'yanked_at': yanked, 'dependencies': list(dependencies)}


def metadata(component, releases):
    namespace, name = component.split('/')
    return {'namespace': namespace, 'name': name, 'versions': releases}


def dependency(**fields):
    result = {'source': 'service', 'registry_url': REGISTRY, 'namespace': 'espressif',
              'name': 'esp_board_manager', 'is_public': False, 'require': True,
              'rules': [], 'matches': [], 'spec': '^0.7'}
    result.update(fields)
    return result


def card(component):
    return ('<li class="py-4"><div class="inline">'
            '<a href="/components/{0}/versions/1.2.3~1/readme" class="link inline-block">'
            '<span class="font-semibold">{0}</span></a></div></li>').format(component)


def page(names, count=None, next_href=None):
    count = len(names) if count is None else count
    link = ('<a href="{}"><span class="sr-only">Next</span><svg></svg></a>'.format(next_href)
            if next_href else '')
    return ('<div role="tablist"><a role="tab" href="/elsewhere">Dependencies <span>45</span></a>'
            '<a href="{}?language=en" role="tab" class="tab tab-active">'
            'Dependents <span class="badge">{}</span></a></div>'
            '<ul class="divide-y" role="list">{}</ul>'
            '<nav class="join">{}</nav>'
            '<footer>{}</footer>').format(PAGE_PATH, count, ''.join(map(card, names)), link, card('other/footer'))


class RegistryDependentsTests(unittest.TestCase):
    def setUp(self):
        self.urls = []
        self.responses = {API + BMGR: metadata(BMGR, [
            release('0.9.9'), release('0.99.0-rc.1'), release('0.10.0~2'),
            release('1.0.0', yanked='2026-09-01'), release('0.10.0~1'),
        ])}
        transport = patch('urllib.request.HTTPSHandler.https_open', autospec=True, side_effect=self.serve)
        transport.start()
        self.addCleanup(transport.stop)

    def serve(self, handler, request):
        self.urls.append(request.full_url)
        self.assertEqual(request.get_method(), 'GET')
        self.assertNotIn('Authorization', dict(request.header_items()))
        self.assertGreater(request.timeout, 0)
        self.assertLessEqual(request.timeout, 60)
        response = self.responses[request.full_url]
        if isinstance(response, list):
            response = response.pop(0)
        if isinstance(response, Exception):
            raise response
        status, headers = 200, {}
        if isinstance(response, tuple):
            status, headers, response = response
        body = response if isinstance(response, bytes) else (
            response if isinstance(response, str) else json.dumps(response)).encode()
        stream = addinfourl(io.BytesIO(body), headers, request.full_url, status)
        stream.msg = 'fixture'
        return stream

    def test_only_recognizes_official_registry_identities(self):
        self.assertEqual(REGISTRY_URL, REGISTRY)
        for url in (REGISTRY, REGISTRY + '/', REGISTRY + '/api', REGISTRY + '/api/',
                    'https://api.components.espressif.com', 'https://api.components.espressif.com/'):
            with self.subTest(url=url):
                self.assertTrue(is_official_registry(url))
        for url in (None, {}, REGISTRY + '/mirror', REGISTRY + '/api?x=1',
                    REGISTRY + '.invalid', 'http://components.espressif.com',
                    'https://user@components.espressif.com', 'https://api.components.espressif.com/api'):
            with self.subTest(url=url):
                self.assertFalse(is_official_registry(url))

    def test_reads_unique_qualified_names_and_preserves_all_published_release_verdicts(self):
        names = ['guition/boards', 'guition-jc/boards', 'demo/conditional']
        self.responses[PAGE] = page(names + names[:1], count=3)
        self.responses[API + names[0]] = metadata(names[0], [
            release('2.1.0', [dependency(registry_url=REGISTRY + '/')]),
            release('2.0.0', [dependency(matches=[{'if': 'target == esp32'}])]),
            release('1.9.0', [dependency(rules=[{'if': 'target == esp32'}])]),
            release('1.8.0', [dependency(require=False)]),
            release('1.7.0', [dependency(registry_url='https://other.invalid')]),
            release('1.6.0', [dependency(source='git')]),
            release('1.5.0', [dependency(namespace='elsewhere')]),
            release('1.4.0', [dependency()], yanked='2026-09-01'),
            release('1.3.0'), release('2.2.0-rc.1', [dependency()]),
        ])
        self.responses[API + names[1]] = metadata(names[1], [release('3.0.0', [dependency()])])
        self.responses[API + names[2]] = metadata(names[2], [
            release('0.1.0', [dependency(require=False)]), release('1.0.0', [dependency()], yanked='2026-09-01')])
        self.assertEqual(load_registry_dependents(), {
            names[0]: {'2.1.0': True, '2.0.0': False, '1.9.0': False, '1.8.0': False, '1.7.0': False,
                       '1.6.0': False, '1.5.0': False, '1.3.0': False, '2.2.0-rc.1': True},
            names[1]: {'3.0.0': True},
        })
        self.assertCountEqual(self.urls, [API + BMGR, PAGE] + [API + name for name in names])

    def test_duplicate_release_needs_every_available_copy_to_agree(self):
        name = 'demo/wrapper'
        self.responses[PAGE] = page([name])
        self.responses[API + name] = metadata(name, [
            release('1.0.0'), release('1.0.0', [dependency()]),
            release('2.0.0', [dependency()]), release('2.0.0'),
            release('3.0.0', yanked='2026-09-01'), release('3.0.0', [dependency()]),
            release('4.0.0', [dependency()]), release('4.0.0', [dependency()]),
        ])
        self.assertEqual(load_registry_dependents(), {name: {'1.0.0': False, '2.0.0': False, '3.0.0': True, '4.0.0': True}})

    def test_public_registry_response_defaults_and_build_visibility(self):
        name = 'vendor/boards'
        minimal = {'source': 'service', 'namespace': 'espressif', 'name': 'esp_board_manager', 'spec': '*'}
        self.responses[PAGE] = page([name])
        self.responses[API + name] = metadata(name, [
            release('1.0.0', [dependency(registry_url=None)]), release('1.0.1', [dependency(registry_url='')]),
            release('1.1.0', [dependency(is_public=True, require=False)]),
            release('1.2.0', [dict(minimal, is_public=True)]), release('1.3.0', [minimal]),
            release('1.4.0', [dict(minimal, require=True)]),
            release('2.0.0', [dependency(is_public=True, registry_url='https://mirror.invalid')]),
            release('2.1.0', [dependency(is_public=True, require=False, matches=[{'if': 'target == esp32'}])]),
            release('2.2.0', [dependency(registry_url=None, source='git', is_public=True)]),
        ])
        self.assertEqual(load_registry_dependents(), {name: {
            '1.0.0': True, '1.0.1': True, '1.1.0': True, '1.2.0': True, '1.3.0': False, '1.4.0': True,
            '2.0.0': False, '2.1.0': False, '2.2.0': False,
        }})

    def test_normalizes_registry_names_across_links_metadata_and_dependencies(self):
        name = 'vendor/boards'
        self.responses[PAGE] = page(['Vendor/Boards', name], count=1)
        self.responses[API + name] = metadata('VENDOR/Boards', [
            release('1.0.0', [dependency(namespace='EsPrEsSiF', name='ESP_BOARD_MANAGER')])])
        self.assertEqual(load_registry_dependents(), {name: {'1.0.0': True}})
        self.assertEqual(self.urls, [API + BMGR, PAGE, API + name])

    def test_rejects_broken_response_fields_even_when_public_is_true(self):
        name = 'vendor/boards'
        self.responses[PAGE] = page([name])
        invalid = [dependency(is_public=True, **{key: None})
                   for key in ('source', 'name', 'namespace', 'require', 'rules', 'matches', 'spec')]
        invalid.extend([dependency(is_public=None), dependency(is_public='true'), dependency(spec='broken spec'),
                        {key: value for key, value in dependency().items() if key != 'spec'}])
        for record in invalid:
            with self.subTest(record=record):
                self.responses[API + name] = metadata(name, [release('1.0.0', [record])])
                with self.assertRaises(CollectionError):
                    load_registry_dependents()

    def test_follows_next_page_then_compares_combined_unique_names_to_count(self):
        first, second = 'first/boards', 'second/boards'
        self.responses[PAGE] = page([first], count=2, next_href=PAGE_PATH + '?language=en&amp;page=2')
        self.responses[PAGE + '&page=2'] = page([second], count=2)
        for name in (first, second):
            self.responses[API + name] = metadata(name, [release('1.0.0', [dependency()])])
        self.assertEqual(load_registry_dependents(), {first: {'1.0.0': True}, second: {'1.0.0': True}})
        self.assertEqual(self.urls[:3], [API + BMGR, PAGE, PAGE + '&page=2'])

    def test_rejects_changed_markup_truncated_listing_and_inconsistent_counts(self):
        one = page(['demo/boards'])
        for bad in ('<html>Try again</html>', one.replace('role="tab"', 'role="link"'),
                    one.replace('role="list"', 'role="navigation"'), one.split('</ul>')[0],
                    one.replace('0.10.0~2/dependents', '1.2.3/dependents'),
                    page(['demo/boards'], count=2), page(['demo/boards', 'demo/boards'], count=2),
                    page(['demo/boards'], count=0), page([], count='unknown')):
            with self.subTest(document=bad):
                self.responses[PAGE] = bad
                with self.assertRaises(CollectionError):
                    load_registry_dependents()
        self.assertEqual(set(self.urls), {API + BMGR, PAGE})

    def test_explicit_empty_count_and_empty_list(self):
        self.responses[PAGE] = page([], count=0)
        self.assertEqual(load_registry_dependents(), {})

    def test_component_and_versioned_readme_links_use_the_same_registry_identity(self):
        first, second = 'espressif/brookesia_hal_adaptor', 'guition-jc/guition_boards'
        self.responses[PAGE] = page([first, second, second], count=2).replace('/versions/1.2.3~1/readme', '', 2)
        for name in (first, second):
            self.responses[API + name] = metadata(name, [release('1.0.0', [dependency()])])
        self.assertEqual(load_registry_dependents(), {first: {'1.0.0': True}, second: {'1.0.0': True}})
        self.assertCountEqual(self.urls, [API + BMGR, PAGE, API + first, API + second])

    def test_unrecognized_or_foreign_card_link_cannot_disappear_behind_a_zero_count(self):
        for link in ('/components/demo/boards/versions/1.0.0', '/components/demo/boards/other',
                     'https://another.invalid/components/demo/boards',
                     'https://another.invalid/components/demo/boards/versions/1.0.0/readme'):
            with self.subTest(link=link):
                self.responses[PAGE] = page(['demo/boards'], count=0).replace(
                    '/components/demo/boards/versions/1.2.3~1/readme', link)
                with self.assertRaisesRegex(CollectionError, 'Invalid component link'):
                    load_registry_dependents()

    def test_rejects_external_misdirected_or_cyclic_page_links(self):
        for target in ('https://elsewhere.invalid/?page=2', '//elsewhere.invalid/?page=2', '/another?page=2',
                       REGISTRY + '%2F' + PAGE_PATH.lstrip('/') + '?language=en&amp;page=2',
                       PAGE_PATH + '?language=en&amp;page=1', PAGE_PATH + '?language=en&amp;page=3'):
            with self.subTest(target=target):
                self.responses[PAGE] = page(['demo/one'], count=2, next_href=target)
                with self.assertRaises(CollectionError):
                    load_registry_dependents()
        self.assertEqual(set(self.urls), {API + BMGR, PAGE})

    def test_rejects_changing_advertised_total_between_pages(self):
        self.responses[PAGE] = page(['demo/one'], count=3, next_href=PAGE_PATH + '?language=en&amp;page=2')
        self.responses[PAGE + '&page=2'] = page(['demo/two'], count=2)
        with self.assertRaises(CollectionError):
            load_registry_dependents()

    def test_missing_stable_release_cannot_request_a_dependents_page(self):
        self.responses[API + BMGR] = metadata(BMGR, [release('0.9.0-preview'), release('0.8.0', yanked='2026-09-01')])
        with self.assertRaises(CollectionError):
            load_registry_dependents()
        self.assertEqual(self.urls, [API + BMGR])

    def test_rejects_bad_component_or_release_data(self):
        name = 'demo/boards'
        self.responses[PAGE] = page([name])
        for bad in (b'{"missing"', metadata('demo/wrong', [release('1.0.0')]), {}, metadata(name, []),
                    metadata(name, [release('broken')]), metadata(name, [release('1.0.0\n')]),
                    metadata(name, [{'version': '1.0.0', 'dependencies': []}]),
                    metadata(name, [{'version': '1.0.0', 'yanked_at': None}]), metadata(name, [release('1.0.0', [None])]),
                    metadata(name, [release('1.0.0', [dependency(require='true')])]),
                    metadata(name, [release('1.0.0', [dependency(matches={})])]),
                    metadata(name, [release('1.0.0', [dependency(), {}])])):
            with self.subTest(metadata=bad):
                self.responses[API + name] = bad
                with self.assertRaises(CollectionError):
                    load_registry_dependents()

    def test_rejects_conflicting_keys_in_registry_json(self):
        name = 'demo/boards'
        self.responses[PAGE] = page([name])
        self.responses[API + name] = json.dumps(metadata(name, [release('1.0.0', [dependency()])])).replace(
            '"require": true', '"require": false, "require": true')
        with self.assertRaises(CollectionError):
            load_registry_dependents()

    def test_does_not_use_a_partial_http_response_even_if_it_decodes(self):
        self.responses[PAGE] = (206, {}, page([]))
        with self.assertRaises(CollectionError):
            load_registry_dependents()

    def test_read_retries_transient_failures_with_a_bound(self):
        with patch('time.sleep') as sleep:
            self.responses[PAGE] = [URLError('network unavailable'), (503, {}, 'busy'), page([])]
            self.assertEqual(load_registry_dependents(), {})
            self.assertEqual(sleep.call_count, 2)
            self.responses[PAGE] = [(503, {}, 'busy')] * 10
            with self.assertRaises(CollectionError):
                load_registry_dependents()
            self.assertLess(len(self.urls), 12)

    def test_no_redirect_or_retry_to_another_origin(self):
        self.responses[API + BMGR] = (302, {'location': 'https://elsewhere.invalid/trap'}, b'')
        with self.assertRaises(CollectionError):
            load_registry_dependents()
        self.assertEqual(self.urls, [API + BMGR])


if __name__ == '__main__':
    unittest.main()
