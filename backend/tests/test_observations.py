"""The shared knowledge of authority forms: what is kept, who sees it, and where it is used."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import importlib
import json
import re
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import observations  # noqa: E402
from page_guide import PageSnapshot  # noqa: E402

HOME = 'https://tawasul.moe.gov.sa/Index'
SERVICES = 'https://tawasul.moe.gov.sa/Services?ref=abc#top'
FORM = 'https://tawasul.moe.gov.sa/Tickets/12345/New'


def page(url, title, fields=(), targets=(), headings=()):
    return PageSnapshot.model_validate({'url': url, 'title': title, 'headings': list(headings), 'fields': list(fields),
                                        'targets': list(targets), 'buttons': [], 'messages': []})


FIELDS = [
    {'ref': 'f1', 'label': 'تصنيف الشكوى', 'kind': 'select', 'required': True, 'filled': True,
     'options': ['اختر', 'الرسوم الدراسية', 'النقل المدرسي']},
    {'ref': 'f2', 'label': 'تفاصيل الشكوى', 'kind': 'textarea', 'required': True, 'filled': False, 'max_length': 300},
    {'ref': 'f3', 'label': 'رقم الجوال', 'kind': 'tel', 'required': True, 'filled': False},
    {'ref': 'f4', 'label': 'ملاحظات', 'kind': 'text', 'required': False, 'filled': False},
]


def service_guidance_module():
    import service_guidance
    return service_guidance


class Store(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / 'obs.sqlite3'
        self.patches = [patch.object(observations, 'DB_PATH', self.path), patch.object(observations, 'MIN_CONTRIBUTORS', 1)]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()

    def journey(self, who='install-aaaaaaaaaaaaaaaa'):
        home = page(HOME, 'تواصل', targets=[{'ref': 'c1', 'text': 'الخدمات'}])
        services = page(SERVICES, 'الخدمات', targets=[{'ref': 'c2', 'text': 'تقديم شكوى'}])
        form = page(FORM, 'نموذج شكوى', fields=FIELDS, headings=['مرحبًا محمد', 'تقديم شكوى'])
        observations.record(home, {'page_type': 'NAVIGATION', 'highlight_ref': 'c1'}, who)
        observations.record(services, {'page_type': 'NAVIGATION', 'highlight_ref': 'c2'}, who, {'url': HOME, 'step': 'الخدمات'})
        observations.record(form, {'page_type': 'TARGET_FORM', 'highlight_ref': ''}, who, {'url': SERVICES, 'step': 'تقديم شكوى'})

    def dump(self):
        connection = sqlite3.connect(self.path)
        return {table: connection.execute(f'SELECT * FROM {table}').fetchall()
                for table in ('shapes', 'shape_seen_by', 'texts_seen_by', 'steps')}

    def test_a_list_and_its_form_at_one_address(self):
        # selfservice.hrsd.gov.sa/complaints (28 Nov): the sector list, then «العمل», the service and «طلب جديد» bring the
        # form up without changing the address. The list seen after the form hid the form, and those presses were lost.
        hrsd, who = 'https://selfservice.hrsd.gov.sa/complaints', 'install-aaaaaaaaaaaaaaaa'
        rail = page('https://selfservice.hrsd.gov.sa/requests', 'الطلبات', targets=[{'ref': 'c1', 'text': 'الشكاوى'}])
        empty = page(hrsd, 'صفحة المستفيد', headings=['الشكاوى'], targets=[{'ref': 'c2', 'text': 'العمل'}],
                     fields=[{'ref': 'f0', 'label': 'البحث عن القطاعات', 'kind': 'text', 'required': False, 'filled': False}])
        form = page(hrsd, 'صفحة المستفيد', fields=FIELDS, headings=['إنشاء طلب جديد'])
        presses = 'العمل ← شكاوى على موظفي مراكز الاتصال 19911 ← طلب جديد — سوء تعامل موظف'
        observations.record(rail, {'page_type': 'NAVIGATION', 'highlight_ref': 'c1'}, who)
        observations.record(empty, {'page_type': 'NAVIGATION', 'highlight_ref': 'c2'}, who, {'url': rail.url, 'step': 'الشكاوى'})
        observations.record(empty, {'page_type': 'NAVIGATION', 'highlight_ref': ''}, who, {'url': hrsd, 'step': 'العمل'})
        observations.record(form, {'page_type': 'TARGET_FORM', 'highlight_ref': ''}, who, {'url': hrsd, 'step': presses})
        observations.record(empty, {'page_type': 'NAVIGATION', 'highlight_ref': 'c2'}, who, {'url': rail.url, 'step': 'الشكاوى'})
        known = observations.form_knowledge({'selfservice.hrsd.gov.sa'})
        self.assertEqual(known['path'], '/complaints')
        self.assertEqual([f['label'] for f in known['form']['fields']], [f['label'] for f in FIELDS])
        self.assertEqual([step['click'] for step in known['route']], ['الشكاوى', presses])
        # Presses on the list that did not bring up the form are not a step.
        self.assertNotIn('العمل', [row[5] for row in self.dump()['steps']])

    def test_what_was_pressed_on_each_page_of_the_route(self):
        # The presses that start on a page, for the guide to follow in code (e.gmedia.gov.sa, 30 Nov).
        hrsd, who = 'https://selfservice.hrsd.gov.sa/complaints', 'install-aaaaaaaaaaaaaaaa'
        rail = page('https://selfservice.hrsd.gov.sa/requests', 'الطلبات', targets=[{'ref': 'c1', 'text': 'الشكاوى'}])
        empty = page(hrsd, 'صفحة المستفيد', targets=[{'ref': 'c2', 'text': 'العمل'}])
        form = page(hrsd, 'صفحة المستفيد', fields=FIELDS, headings=['إنشاء طلب جديد'])
        observations.record(rail, {'page_type': 'NAVIGATION', 'highlight_ref': 'c1'}, who)
        observations.record(empty, {'page_type': 'NAVIGATION', 'highlight_ref': 'c2'}, who, {'url': rail.url, 'step': 'الشكاوى'})
        observations.record(form, {'page_type': 'TARGET_FORM', 'highlight_ref': ''}, who, {'url': hrsd, 'step': 'العمل ← طلب جديد'})
        self.assertEqual(observations.presses_here(rail.url + '?x=1'), ['الشكاوى'])
        self.assertEqual(observations.presses_here(hrsd), ['العمل', 'طلب جديد'])
        self.assertEqual(observations.presses_here('https://selfservice.hrsd.gov.sa/other'), [])
        self.assertEqual(observations.presses_here('https://unknown.gov.sa/'), [])

    def test_only_structure_is_kept(self):
        self.journey()
        everything = json.dumps(self.dump(), ensure_ascii=False)
        self.assertNotIn('ref=abc', everything)
        self.assertNotIn('install-aaaaaaaaaaaaaaaa', everything)  # only a salted hash
        self.assertNotIn('"filled"', everything)
        self.assertIn('/Tickets/:id/New', everything)

    def test_the_same_form_again_adds_nothing_new(self):
        self.journey('install-aaaaaaaaaaaaaaaa')
        before = {table: len(rows) for table, rows in self.dump().items()}
        self.journey('install-aaaaaaaaaaaaaaaa')
        after = {table: len(rows) for table, rows in self.dump().items()}
        self.assertEqual(before, after)
        form = observations.form_knowledge({'tawasul.moe.gov.sa'})['form']
        self.assertEqual((form['observations'], form['contributors'], form['versions']), (2, 1, 1))

    def test_another_user_confirms_without_a_new_copy(self):
        self.journey('install-aaaaaaaaaaaaaaaa')
        self.journey('install-bbbbbbbbbbbbbbbb')
        self.assertEqual(len(self.dump()['shapes']), 3)  # home, services, form: one shape each
        self.assertEqual(observations.form_knowledge({'tawasul.moe.gov.sa'})['form']['contributors'], 2)

    def test_a_changed_form_is_kept_as_a_new_version_and_shown(self):
        self.journey()
        changed = [dict(field) for field in FIELDS]
        changed[0]['options'] = ['اختر', 'الرسوم الدراسية', 'النقل المدرسي', 'المناهج']
        observations.record(page(FORM, 'نموذج شكوى', fields=changed), {'page_type': 'TARGET_FORM'}, 'install-aaaaaaaaaaaaaaaa')
        form = observations.form_knowledge({'tawasul.moe.gov.sa'})['form']
        self.assertEqual(form['fields'][0]['options'], ['اختر', 'الرسوم الدراسية', 'النقل المدرسي', 'المناهج'])
        self.assertEqual(form['versions'], 2)

    def test_route_and_fields_of_the_form(self):
        self.journey()
        knowledge = observations.form_knowledge({'tawasul.moe.gov.sa'})
        self.assertEqual([step['click'] for step in knowledge['route']], ['الخدمات', 'تقديم شكوى'])
        self.assertEqual([field['label'] for field in knowledge['form']['fields']], ['تصنيف الشكوى', 'تفاصيل الشكوى', 'رقم الجوال', 'ملاحظات'])
        text = observations.describe(knowledge)
        self.assertIn('«الخدمات» ← «تقديم شكوى»', text)
        self.assertIn('الحقول الإلزامية: تصنيف الشكوى، تفاصيل الشكوى، رقم الجوال', text)
        self.assertIn('الرسوم الدراسية', text)
        self.assertNotIn('اختر،', text)

    def test_other_hosts_see_nothing(self):
        self.journey()
        self.assertIsNone(observations.form_knowledge({'937.moh.gov.sa'}))

    def test_with_a_threshold_one_install_is_not_enough(self):
        with patch.object(observations, 'MIN_CONTRIBUTORS', 2):
            self.journey('install-aaaaaaaaaaaaaaaa')
            self.assertIsNone(observations.form_knowledge({'tawasul.moe.gov.sa'}))
            self.journey('install-bbbbbbbbbbbbbbbb')
            form = observations.form_knowledge({'tawasul.moe.gov.sa'})['form']
            self.assertEqual(form['contributors'], 2)

    def test_a_heading_with_a_name_needs_several_installs(self):
        with patch.object(observations, 'MIN_CONTRIBUTORS', 2):
            self.journey('install-aaaaaaaaaaaaaaaa')
            other = page(FORM, 'نموذج شكوى', fields=FIELDS, headings=['مرحبًا سارة', 'تقديم شكوى'])
            observations.record(other, {'page_type': 'TARGET_FORM'}, 'install-bbbbbbbbbbbbbbbb')
            headings = observations.form_knowledge({'tawasul.moe.gov.sa'})['form']['headings']
            self.assertEqual(headings, ['تقديم شكوى'])

    def test_the_model_gets_the_known_route_as_a_hint(self):
        self.journey()
        import page_guide
        request = page_guide.GuideRequest.model_validate({'page': {'url': HOME, 'title': 'تواصل', 'fields': [], 'buttons': [], 'messages': []}})
        payload = json.loads(page_guide._model_payload(request))
        self.assertIn('«الخدمات» ← «تقديم شكوى»', payload['untrusted_known_route'])

    def test_switched_off(self):
        with patch.object(observations, 'ENABLED', False):
            self.journey()
        self.assertFalse(self.path.exists())


class Endpoints(Store):
    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient
        import main
        self.client = TestClient(main.app)

    def guide(self, **extra):
        from types import SimpleNamespace
        answer = {'page_summary': 'نموذج.', 'advice': [], 'next_step': '', 'answer': '', 'warnings': [], 'page_type': 'TARGET_FORM'}
        async def fake(**_):
            return SimpleNamespace(text=json.dumps(answer, ensure_ascii=False))
        sdk = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=fake)))
        import ai_gateway
        with patch.object(ai_gateway, 'get_client', return_value=sdk), patch.dict(os.environ, {'GEMINI_API_KEY': 'test'}):
            body = {'page': {'url': FORM, 'title': 'نموذج شكوى', 'fields': FIELDS, 'buttons': [], 'messages': []}, **extra}
            return self.client.post('/page-guide', json=body)

    def count(self):
        return sqlite3.connect(self.path).execute('SELECT SUM(times_seen) FROM shapes').fetchone()[0] or 0 if self.path.exists() else 0

    def test_nothing_is_kept_without_the_opt_in(self):
        self.assertEqual(self.guide().status_code, 200)
        self.assertEqual(self.count(), 0)

    def test_opt_in_keeps_one_observation(self):
        self.assertEqual(self.guide(share=True, contributor='install-aaaaaaaaaaaaaaaa').status_code, 200)
        self.assertEqual(self.count(), 1)

    def test_a_malformed_contributor_is_refused(self):
        self.assertEqual(self.guide(share=True, contributor='x').status_code, 422)

    def test_service_guidance_shows_the_observed_form(self):
        self.journey()
        body = self.client.get('/services/svc.education.complaint/guidance').json()
        self.assertEqual(body['observed_form']['route'], ['الخدمات', 'تقديم شكوى'])
        self.assertEqual(body['observed_form']['fields'][0]['options'], ['الرسوم الدراسية', 'النقل المدرسي'])

    def test_service_guidance_carries_the_form_map_read_on_the_site(self):
        # The media authority's form as read on e.gmedia.gov.sa (1 Dec): complaint types, sections, what a pick brings up.
        guide = self.client.get('/services/svc.media.report/guidance').json()['form_guide']
        self.assertEqual([group['name'] for group in guide['types']['groups']], ['المحتوى', 'التراخيص', 'البث', 'العاملون في قطاع الإعلام'])
        self.assertEqual(sum(len(group['items']) for group in guide['types']['groups']), 36)
        self.assertEqual([section['name'] for section in guide['sections']], ['بيانات أولية', 'التصنيف', 'تفاصيل البلاغ', 'المرفقات', 'تعهُّد'])
        self.assertIn('فئة البلاغ = منصات', [branch['when'] for branch in guide['branches']])
        # A service without a map has none; a crafted id never reaches the file system.
        self.assertIsNone(service_guidance_module().form_guide('svc.no.map_here'))
        import service_guidance
        self.assertIsNone(service_guidance.form_guide('../../etc/passwd'))

    def test_hrsd_form_map_and_catalog_read_on_the_portal(self):
        # selfservice.hrsd.gov.sa as read on 1 Dec: one shared form, the region list and each region's cities.
        guide = self.client.get('/services/svc.hrsd.call_center_19911/guidance').json()['form_guide']
        call_centre = next(group for group in guide['types']['groups'] if group['name'] == 'العمل ← شكاوى على موظفي مراكز الاتصال 19911')
        self.assertEqual(call_centre['items'], ['سوء تعامل موظف', 'تقصير في أداء موظف'])
        self.assertEqual([section['name'] for section in guide['sections']], ['معلومات التواصل', 'معلومات الموقع', 'معلومات البلاغ', 'المرفقات'])
        region = guide['sections'][1]['fields'][0]
        self.assertTrue(region['required'])
        self.assertEqual(len(region['choices']), 13)
        # Every region on the list has its cities, and nothing else does.
        self.assertEqual([branch['when'] for branch in guide['branches']], ['المنطقة = ' + name for name in region['choices']])
        riyadh = guide['branches'][0]['adds'][0]
        self.assertEqual(len(riyadh.split('،')), 18)
        # The whole catalog: three sectors, 100 services; the 19911 service matches the map.
        catalog = json.loads((Path(__file__).resolve().parent.parent / 'authority_maps' / 'catalogs' / 'hrsd.json').read_text(encoding='utf-8'))
        self.assertEqual([sector['name'] for sector in catalog['sectors']], ['العمل', 'قطاع التنمية', 'الخدمة المدنية'])
        services = [service for sector in catalog['sectors'] for service in sector['services']]
        self.assertEqual(len(services), 100)
        self.assertEqual(len({(sector['name'], service['name']) for sector in catalog['sectors'] for service in sector['services']}), 100)
        call_center = next(service for service in services if service['name'] == 'شكاوى على موظفي مراكز الاتصال 19911')
        self.assertEqual(sorted(call_center['types']), sorted(call_centre['items']))
        # A service with no types says why, instead of an empty list with no word.
        self.assertTrue(all(service['types'] or service.get('note') for service in services))

    def test_form_maps_and_scope_follow_the_site_language(self):
        # In English the map is English; Arabic stays only where it quotes the portal's words, in («») or ().
        arabic = re.compile('[؀-ۿ]')

        def leftover(text):
            while True:
                shorter = re.sub(r'«[^«»]*»|\([^()]*\)', '', text)
                if shorter == text:
                    return arabic.findall(text)
                text = shorter

        def texts(value, path=''):
            if isinstance(value, str):
                yield path, value
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    yield from texts(item, f'{path}[{index}]')
            elif isinstance(value, dict):
                for key, item in value.items():
                    yield from texts(item, f'{path}.{key}')

        # Lengths the site keeps (frontend/src/api.js formGuide); longer text would be cut on the page.
        limits = {'form_title': 120, 'source': 300, 'note': 500, 'way': 120, 'label': 160, 'help': 300, 'name': 160,
                  'items': 160, 'choices': 80, 'when': 160, 'adds': 300}
        maps = sorted(path.stem for path in (Path(__file__).resolve().parent.parent / 'authority_maps').glob('svc.*.json'))
        self.assertIn('svc.education.complaint', maps)
        for service_id in maps:
            for language in ('ar', 'en'):
                response = self.client.get(f'/services/{service_id}/guidance', params={'language': language}).json()
                guide = response['form_guide']
                for path, text in texts(guide):
                    self.assertFalse(re.search(r'_en(\.|\[|$)', path), path)
                    if language == 'en' and not path.startswith(('.service_id', '.mapped_at')):
                        self.assertEqual(leftover(text), [], f'{service_id} {path}: {text}')
                    key = re.sub(r'\[\d+\]$', '', path).rsplit('.', 1)[-1]
                    if key in limits:
                        self.assertLessEqual(len(text), limits[key], f'{service_id} {language} {path}')
                if language == 'en':
                    self.assertEqual(response['service_scope_language'], 'en')
                    self.assertEqual(leftover(response['service_scope']), [])
        # Every covered service has its scope in English.
        from kb_routing import SERVICES
        import service_guidance
        self.assertEqual(set(service_guidance.SCOPE_EN), set(SERVICES))

    def test_guidance_without_observations_has_none(self):
        self.assertIsNone(self.client.get('/services/svc.education.complaint/guidance').json()['observed_form'])

    def test_draft_notes_come_from_the_observed_form(self):
        self.journey()
        import complaint_drafts
        notes = complaint_drafts.form_notes('svc.education.complaint', 'س' * 400, True)
        self.assertTrue(any('يقبل 300 حرفًا' in note for note in notes), notes)
        self.assertTrue(any('الرسوم الدراسية' in note for note in notes), notes)
        self.assertTrue(any('رقم الجوال' in note for note in notes), notes)
        self.assertEqual(complaint_drafts.form_notes('svc.media.report', 'x', True), [])

    def test_chat_facts_include_the_observed_form(self):
        self.journey()
        import conversation
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import test_conversation as existing
        facts = conversation._catalog(conversation._open(existing.seed()), 'ar')
        self.assertIn('observed_form', facts)
        self.assertIn('تقديم شكوى', facts['observed_form'])


if __name__ == '__main__':
    unittest.main()


GMEDIA_FORM = 'https://e.gmedia.gov.sa/request'


def tab(current, fields, tabs=('بيانات أولية', 'التصنيف', 'المرفقات')):
    targets = [{'ref': f'c{index}', 'text': name + (' — القسم الحالي' if name == current else '')} for index, name in enumerate(tabs)]
    return page(GMEDIA_FORM, 'الهيئة العامة لتنظيم الإعلام', fields=fields, targets=targets, headings=['بلاغ إعلامي'])


TAB_FIELDS = {
    'بيانات أولية': [{'ref': 'f1', 'label': 'نوع المخالف', 'kind': 'select', 'required': True, 'filled': False, 'options': ['منشأة', 'فرد']}],
    'التصنيف': [{'ref': 'f2', 'label': 'التصنيف الرئيسي', 'kind': 'select', 'required': True, 'filled': False}],
    'المرفقات': [{'ref': 'f3', 'label': 'مرفق البلاغ الأول', 'kind': 'file', 'required': True, 'filled': False},
                 {'ref': 'f4', 'label': 'مرفق البلاغ الثاني', 'kind': 'file', 'required': False, 'filled': False}],
}


class Sections(Store):
    """A form in tabs is one form with sections, not a form that changes every time a tab is opened."""

    def walk(self, who='install-aaaaaaaaaaaaaaaa', service=''):
        for name, fields in TAB_FIELDS.items():
            observations.record(tab(name, fields), {'page_type': 'TARGET_FORM'}, who, None, service)

    def test_tabs_are_sections_of_one_form(self):
        self.walk()
        form = observations.form_knowledge({'e.gmedia.gov.sa'})['form']
        self.assertEqual(form['sections'], ['بيانات أولية', 'التصنيف', 'المرفقات'])
        self.assertEqual([field['label'] for field in form['fields']], ['نوع المخالف', 'التصنيف الرئيسي', 'مرفق البلاغ الأول', 'مرفق البلاغ الثاني'])
        self.assertEqual(form['fields'][2]['section'], 'المرفقات')
        self.assertEqual(form['versions'], 1)

    def test_walking_the_tabs_again_stores_nothing_new(self):
        self.walk()
        before = {table: len(rows) for table, rows in self.dump().items()}
        self.walk()
        self.assertEqual(before, {table: len(rows) for table, rows in self.dump().items()})
        self.assertEqual(observations.form_knowledge({'e.gmedia.gov.sa'})['form']['observations'], 2)

    def test_a_changed_tab_is_a_new_version_of_that_tab_only(self):
        self.walk()
        changed = [*TAB_FIELDS['التصنيف'], {'ref': 'f9', 'label': 'التصنيف الفرعي', 'kind': 'select', 'required': True, 'filled': False}]
        observations.record(tab('التصنيف', changed), {'page_type': 'TARGET_FORM'}, 'install-aaaaaaaaaaaaaaaa')
        form = observations.form_knowledge({'e.gmedia.gov.sa'})['form']
        self.assertEqual([field['label'] for field in form['fields']],
                         ['نوع المخالف', 'التصنيف الرئيسي', 'التصنيف الفرعي', 'مرفق البلاغ الأول', 'مرفق البلاغ الثاني'])
        self.assertEqual(form['versions'], 2)
        self.assertEqual(len(self.dump()['shapes']), 4)

    def test_choices_read_once_stay_known_after_a_later_visit_without_them(self):
        # e.gmedia's lists load their choices only when opened. A later visit that does not open the list
        # used to become «the latest version» again and hid the choices from the site and the draft.
        closed = [{'ref': 'f1', 'label': 'فئة البلاغ', 'kind': 'select', 'required': True, 'filled': False},
                  {'ref': 'f2', 'label': 'تاريخ البلاغ', 'kind': 'text', 'required': True, 'filled': False}]
        opened = [{**closed[0], 'options': ['منصات', 'مواقع إلكترونية', 'واقعة ميدانية']}, closed[1]]
        for fields in (closed, opened, closed):
            observations.record(tab('تفاصيل البلاغ', fields, tabs=('تفاصيل البلاغ',)), {'page_type': 'TARGET_FORM'},
                                'install-aaaaaaaaaaaaaaaa', None, 'svc.media.report')
        form = observations.form_knowledge({'e.gmedia.gov.sa'}, 'svc.media.report')['form']
        self.assertEqual(form['fields'][0]['options'], ['منصات', 'مواقع إلكترونية', 'واقعة ميدانية'])
        self.assertEqual([field['label'] for field in form['fields']], ['فئة البلاغ', 'تاريخ البلاغ'])

    def test_a_list_whose_choices_really_changed_shows_the_new_ones(self):
        old = [{'ref': 'f1', 'label': 'فئة البلاغ', 'kind': 'select', 'required': True, 'filled': False, 'options': ['منصات', 'قديم']}]
        new = [{**old[0], 'options': ['منصات', 'جديد']}]
        for fields in (old, new):
            observations.record(tab('تفاصيل البلاغ', fields, tabs=('تفاصيل البلاغ',)), {'page_type': 'TARGET_FORM'},
                                'install-aaaaaaaaaaaaaaaa', None, 'svc.media.report')
        form = observations.form_knowledge({'e.gmedia.gov.sa'}, 'svc.media.report')['form']
        self.assertEqual(form['fields'][0]['options'], ['منصات', 'جديد'])

    def test_draft_notes_say_everything_the_form_will_ask_for(self):
        # 28 Nov: for the real media-report form the draft only said «ستختار نوع المخالف…»; it did not say
        # the form also wants a date, a required attachment and the pledge, so users came unprepared.
        form = {
            'بيانات أولية': [{'ref': 'f1', 'label': 'هل المخالف مجهول الهوية؟', 'kind': 'checkbox', 'required': False, 'filled': False},
                             {'ref': 'f2', 'label': 'نوع المخالف', 'kind': 'select', 'required': True, 'filled': False,
                              'options': ['Establishment - منشأة', 'Individual - فرد']}],
            'التصنيف': [{'ref': 'f3', 'label': 'التصنيف الرئيسي', 'kind': 'select', 'required': True, 'filled': False}],
            'تفاصيل البلاغ': [{'ref': 'f4', 'label': 'تاريخ البلاغ', 'kind': 'text', 'required': True, 'filled': False},
                              {'ref': 'f5', 'label': 'رابط البلاغ', 'kind': 'text', 'required': False, 'filled': False},
                              {'ref': 'f6', 'label': 'وصف البلاغ', 'kind': 'textarea', 'required': True, 'filled': False}],
            'المرفقات': [{'ref': 'f7', 'label': 'مرفق البلاغ الأول', 'kind': 'file', 'required': True, 'filled': False},
                         {'ref': 'f8', 'label': 'مرفق البلاغ الثاني', 'kind': 'file', 'required': False, 'filled': False}],
            'تعهُّد': [{'ref': 'f9', 'label': 'أقرّ أنا مقدّم البلاغ بأن المعلومات صحيحة', 'kind': 'checkbox', 'required': True, 'filled': False}],
        }
        for name, fields in form.items():
            observations.record(tab(name, fields, tabs=tuple(form)), {'page_type': 'TARGET_FORM'}, 'install-aaaaaaaaaaaaaaaa', None, 'svc.media.report')
        import complaint_drafts
        text = '\n'.join(complaint_drafts.form_notes('svc.media.report', 'نص المسودة', True))
        for expected in ('«بيانات أولية» ← «التصنيف» ← «تفاصيل البلاغ» ← «المرفقات» ← «تعهُّد»',  # the sections, in order
                         '«تاريخ البلاغ»',          # a required value to have ready
                         '«وصف البلاغ»',            # where the draft goes
                         '«مرفق البلاغ الأول»',     # a required attachment
                         'إقرار',                  # the pledge at the end
                         '«التصنيف الرئيسي»',       # a required list whose choices were not read
                         '«رابط البلاغ»'):          # an optional field worth having
            self.assertIn(expected, text)
        self.assertNotIn('هل المخالف مجهول الهوية', text)  # an optional tick box is not worth a note
        english = '\n'.join(complaint_drafts.form_notes('svc.media.report', 'draft', False))
        self.assertIn('"مرفق البلاغ الأول"', english)
        self.assertNotRegex(english.replace('"', ''), r'جهّز|ستختار|إقرار')

    def test_describe_names_the_sections(self):
        self.walk()
        text = observations.describe(observations.form_knowledge({'e.gmedia.gov.sa'}))
        self.assertIn('«بيانات أولية» ← «التصنيف» ← «المرفقات»', text)
        self.assertIn('مرفق البلاغ الأول (المرفقات)', text)

    def test_a_section_judged_off_topic_is_left_out(self):
        self.walk()
        observations.record(tab('تعهد', [{'ref': 'f7', 'label': 'أقر', 'kind': 'checkbox', 'required': True, 'filled': False}],
                                tabs=('بيانات أولية', 'تعهد')), {'page_type': 'OTHER_FORM'}, 'install-aaaaaaaaaaaaaaaa')
        form = observations.form_knowledge({'e.gmedia.gov.sa'})['form']
        self.assertNotIn('أقر', [field['label'] for field in form['fields']])


class ServiceTags(Store):
    """One portal page (/request) serves many services; a hand-off from Wajhah says which one this is."""

    def test_the_tagged_service_wins_over_a_later_untagged_form(self):
        media = [{'ref': 'f1', 'label': 'نوع المخالف', 'kind': 'select', 'required': True, 'filled': False}]
        games = [{'ref': 'f1', 'label': 'اسم اللعبة', 'kind': 'text', 'required': True, 'filled': False}]
        observations.record(page(GMEDIA_FORM, 'نموذج', fields=media), {'page_type': 'TARGET_FORM'}, 'install-aaaaaaaaaaaaaaaa', None, 'svc.media.report')
        observations.record(page(GMEDIA_FORM, 'نموذج', fields=games), {'page_type': 'TARGET_FORM'}, 'install-bbbbbbbbbbbbbbbb')
        tagged = observations.form_knowledge({'e.gmedia.gov.sa'}, 'svc.media.report')['form']
        self.assertEqual([field['label'] for field in tagged['fields']], ['نوع المخالف'])
        self.assertEqual(tagged['service_id'], 'svc.media.report')
        # Another service on the same host never gets the media form; it only falls back to untagged rows.
        other = observations.form_knowledge({'e.gmedia.gov.sa'}, 'svc.other')['form']
        self.assertEqual([field['label'] for field in other['fields']], ['اسم اللعبة'])


BASE = [{'ref': 'f1', 'label': 'نوع المخالف', 'kind': 'select', 'required': True, 'filled': False, 'options': ['منشأة', 'فرد']},
        {'ref': 'f2', 'label': 'جنس المخالف', 'kind': 'select', 'required': False, 'filled': False, 'options': ['ذكر', 'أنثى']}]
PERSON = [{'ref': 'f3', 'label': 'رقم الهوية', 'kind': 'text', 'required': False, 'filled': False},
          {'ref': 'f4', 'label': 'تاريخ الميلاد', 'kind': 'text', 'required': True, 'filled': False}]


class Branches(Store):
    """Which pick brings up which fields, so Wajhah can say it before the user opens the form."""

    def visit(self, fields, branch=None, who='install-aaaaaaaaaaaaaaaa', name='بيانات أولية'):
        observations.record(tab(name, fields), {'page_type': 'TARGET_FORM'}, who, None, '', branch)

    def first(self):
        return observations.form_knowledge({'e.gmedia.gov.sa'})['form']

    def test_a_pick_is_kept_with_the_fields_it_brings_up_and_the_section_keeps_one_shape(self):
        self.visit(BASE)
        self.visit(BASE + PERSON, {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'فرد', 'adds': ['رقم الهوية', 'تاريخ الميلاد']})
        form = self.first()
        self.assertEqual([field['label'] for field in form['fields']], ['نوع المخالف', 'جنس المخالف'])
        kind = form['fields'][0]
        self.assertEqual([(b['option'], [a['label'] for a in b['adds']]) for b in kind['branches']], [('فرد', ['رقم الهوية', 'تاريخ الميلاد'])])
        self.assertEqual(form['versions'], 1)  # picking did not make a second version of the section
        text = observations.describe(observations.form_knowledge({'e.gmedia.gov.sa'}))
        self.assertIn('إذا اخترت في «نوع المخالف»: «فرد» يطلب أيضًا: رقم الهوية (اختياري، نص)؛ تاريخ الميلاد (إلزامي، نص) | ', text)
        self.assertIn('لم يُعرف بعد ما يطلبه: «منشأة»', text)

    def test_fields_seen_before_their_branch_was_known_move_under_it(self):
        self.visit(BASE + PERSON)  # the user picked before the panel had seen the section
        self.visit(BASE + PERSON, {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'فرد', 'adds': ['رقم الهوية', 'تاريخ الميلاد']})
        self.assertEqual([field['label'] for field in self.first()['fields']], ['نوع المخالف', 'جنس المخالف'])

    def test_branches_the_page_does_not_back_are_not_kept(self):
        cases = {
            'personal list': {'control': 'جنس المخالف', 'option': 'أنثى', 'adds': ['رقم الهوية']},
            'not a choice of the list': {'control': 'نوع المخالف', 'option': 'محمد العتيبي', 'adds': ['رقم الهوية']},
            'not a list': {'control': 'رقم الهوية', 'option': 'فرد', 'adds': []},
            'unknown list': {'control': 'شيء آخر', 'option': 'فرد', 'adds': []},
        }
        for name, branch in cases.items():
            with self.subTest(name):
                self.visit(BASE + PERSON, {'section': 'بيانات أولية', **branch})
                rows = sqlite3.connect(self.path).execute('SELECT control, option FROM branches').fetchall()
                self.assertEqual(rows, [])
        raw = self.path.read_bytes().decode('utf-8', 'ignore')
        self.assertNotIn('محمد العتيبي', raw)

    def test_a_pick_that_brings_up_nothing_is_kept_as_such(self):
        self.visit(BASE + PERSON, {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'فرد', 'adds': ['رقم الهوية', 'تاريخ الميلاد']})
        self.visit(BASE, {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'منشأة', 'adds': []})
        kind = self.first()['fields'][0]
        self.assertEqual([(b['option'], len(b['adds'])) for b in kind['branches']], [('منشأة', 0), ('فرد', 2)])
        self.assertIn('«منشأة» لا يطلب شيئًا إضافيًا', observations.describe(observations.form_knowledge({'e.gmedia.gov.sa'})))

    def test_a_branch_needs_enough_installs_like_everything_else(self):
        with patch.object(observations, 'MIN_CONTRIBUTORS', 2):
            for who in ('install-aaaaaaaaaaaaaaaa', 'install-bbbbbbbbbbbbbbbb'):
                self.visit(BASE, who=who)
            self.visit(BASE + PERSON, {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'فرد', 'adds': ['رقم الهوية']})
            self.assertNotIn('branches', self.first()['fields'][0])

    def test_a_list_with_choices_only_while_open_keeps_one_shape(self):
        self.visit(BASE)
        closed = [{**BASE[0], 'options': []}, BASE[1]]  # a Choices.js list after a pick: its choices are not drawn
        self.visit(closed)
        form = self.first()
        self.assertEqual(form['versions'], 1)
        self.assertEqual(form['fields'][0]['options'], ['منشأة', 'فرد'])

    def test_branches_learnt_without_a_hand_off_still_serve_the_tagged_form(self):
        # 28 Nov: the form was tagged svc.media.report on an earlier visit; today the owner opened it directly.
        observations.record(tab('بيانات أولية', BASE), {'page_type': 'TARGET_FORM'}, 'install-aaaaaaaaaaaaaaaa', None, 'svc.media.report')
        self.visit(BASE + PERSON, {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'فرد', 'adds': ['رقم الهوية']})
        form = observations.form_knowledge({'e.gmedia.gov.sa'}, 'svc.media.report')['form']
        self.assertEqual(form['service_id'], 'svc.media.report')
        self.assertEqual(form['fields'][0]['branches'][0]['option'], 'فرد')

    def test_what_an_older_extension_sent_wrongly_is_not_kept(self):
        # Before 28 Nov the reader sent a picked Choices.js list as "<span>Individual - فرد</span>" and a list's
        # search box as a field labelled "false". An extension not yet updated may still send them.
        picked = [{**BASE[0], 'options': ['<span>Individual - فرد</span>']},
                  {'ref': 'f9', 'label': 'false', 'kind': 'text', 'required': True, 'filled': False}]
        self.visit(BASE)
        self.visit(picked)
        raw = self.path.read_bytes().decode('utf-8', 'ignore')
        self.assertNotIn('<span>', raw)
        form = self.first()
        self.assertEqual([field['label'] for field in form['fields']], ['نوع المخالف'])
        self.assertEqual(form['fields'][0]['options'], ['منشأة', 'فرد'])

    def map_of_the_form(self, **change):
        add = lambda label, kind='text', required=False, options=(): {'label': label, 'kind': kind, 'required': required, 'options': list(options), 'section': 'بيانات أولية'}
        form_map = {'engine': 'formio', 'version': '4.21.6', 'sections': ['بيانات أولية', 'التصنيف'],
                    'fields': [add('نوع المخالف', 'select', True, ['منشأة', 'فرد']), add('الجنس الأساسي', 'select', False, ['ذكر', 'أنثى']),
                               {**add('التصنيف الرئيسي', 'select', True), 'section': 'التصنيف', 'options_from_server': True}],
                    'branches': [{'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'منشأة', 'adds': [add('اسم المنشأة', required=True)]},
                                 {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'فرد', 'adds': [add('رقم الهوية')]},
                                 {'section': 'التصنيف', 'control': 'التصنيف الرئيسي', 'option': observations.ANY_CHOICE,
                                  'adds': [{**add('التصنيف الفرعي', 'select', True), 'section': 'التصنيف'}]}]}
        form_map.update(change)
        return form_map

    def test_without_the_extension_wajhah_says_what_each_field_asks_for(self):
        # The owner (28 Nov): asked about a form without the extension, Wajhah should know every field, whether it is
        # required, its choices and what to write in it.
        fields = BASE + [{'ref': 'f6', 'label': 'رابط البلاغ', 'kind': 'text', 'required': False, 'filled': False, 'hint': 'https://'},
                         {'ref': 'f7', 'label': 'وصف البلاغ', 'kind': 'textarea', 'required': True, 'filled': False, 'max_length': 1000},
                         {'ref': 'f8', 'label': 'رقم الطلب', 'kind': 'text', 'required': False, 'filled': False, 'hint': 'مثل 1234567890'}]
        self.visit(fields)
        text = observations.describe(observations.form_knowledge({'e.gmedia.gov.sa'}))
        self.assertIn('نوع المخالف (إلزامي، قائمة: منشأة، فرد)', text)
        self.assertIn('رابط البلاغ (اختياري، نص، يقول الموقع: «https://»)', text)
        self.assertIn('وصف البلاغ (إلزامي، نص طويل، حتى 1000 حرف)', text)
        self.assertIn('رقم الطلب (اختياري، نص)', text)  # a hint with a long number is never kept
        self.assertNotIn('1234567890', self.path.read_bytes().decode('utf-8', 'ignore'))

    def test_one_tab_written_with_its_marks_in_another_order_is_one_section(self):
        # e.gmedia (28 Nov): «تعهُّد» arrived as damma+shadda and as shadda+damma; the form showed the tab twice.
        pledge = [{'ref': 'f9', 'label': 'أقرّ بصحة البلاغ', 'kind': 'checkbox', 'required': True, 'filled': False}]
        tabs = ('بيانات أولية', 'تعه\u064f\u0651د')
        self.visit(BASE, name='بيانات أولية')
        observations.record(tab('تعه\u064f\u0651د', pledge, tabs), {'page_type': 'TARGET_FORM'}, 'install-aaaaaaaaaaaaaaaa')
        observations.record(tab('تعه\u0651\u064fد', pledge, ('بيانات أولية', 'تعه\u0651\u064fد')), {'page_type': 'TARGET_FORM'}, 'install-aaaaaaaaaaaaaaaa')
        form = self.first()
        self.assertEqual(len(form['sections']), 2, form['sections'])
        self.assertEqual([field['label'] for field in form['fields']].count('أقرّ بصحة البلاغ'), 1)

    def test_a_form_map_gives_every_branch_on_the_first_visit(self):
        self.visit(BASE)
        observations.record(tab('التصنيف', [{'ref': 'f5', 'label': 'التصنيف الرئيسي', 'kind': 'select', 'required': True, 'filled': False}]),
                            {'page_type': 'TARGET_FORM'}, 'install-aaaaaaaaaaaaaaaa')
        self.assertEqual(observations.record_map(GMEDIA_FORM, self.map_of_the_form(), 'install-aaaaaaaaaaaaaaaa'), 3)
        text = observations.describe(observations.form_knowledge({'e.gmedia.gov.sa'}))
        self.assertIn('«منشأة» يطلب أيضًا: اسم المنشأة', text)
        self.assertIn('«فرد» يطلب أيضًا: رقم الهوية', text)
        self.assertIn('إذا اخترت في «التصنيف الرئيسي»: بعد أي اختيار يطلب أيضًا: التصنيف الفرعي', text)
        self.assertNotIn('لم يُعرف بعد', text)

    def test_a_form_map_cannot_slip_in_choices_or_personal_lists(self):
        bad = self.map_of_the_form(branches=[
            {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'محمد العتيبي', 'adds': [{'label': 'س', 'kind': 'text'}]},
            {'section': 'بيانات أولية', 'control': 'الجنس الأساسي', 'option': 'أنثى', 'adds': [{'label': 'س', 'kind': 'text'}]},
            {'section': 'بيانات أولية', 'control': 'لا توجد', 'option': 'فرد', 'adds': [{'label': 'س', 'kind': 'text'}]},
            {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': observations.ANY_CHOICE, 'adds': [{'label': 'س', 'kind': 'text'}]}])
        self.assertEqual(observations.record_map(GMEDIA_FORM, bad, 'install-aaaaaaaaaaaaaaaa'), 0)
        self.assertNotIn('محمد العتيبي', self.path.read_bytes().decode('utf-8', 'ignore') if self.path.exists() else '')

    def test_the_endpoint_keeps_a_map_only_with_sharing(self):
        from fastapi.testclient import TestClient
        import main
        import page_guide
        answer = page_guide.GuideAnswer.model_validate({'page_type': 'TARGET_FORM', 'page_summary': '', 'advice': [], 'next_step': '', 'answer': '', 'warnings': []})
        body = {'page': tab('بيانات أولية', BASE).model_dump(), 'form_map': self.map_of_the_form()}
        with patch.object(page_guide, 'generate', return_value=answer):
            client = TestClient(main.app)
            self.assertEqual(client.post('/page-guide', json=body).status_code, 200)
            self.assertFalse(self.path.exists() and sqlite3.connect(self.path).execute("SELECT name FROM sqlite_master WHERE name='branches'").fetchone()
                             and sqlite3.connect(self.path).execute('SELECT COUNT(*) FROM branches').fetchone()[0])
            shared = {**body, 'share': True, 'contributor': 'install-aaaaaaaaaaaaaaaa'}
            self.assertEqual(client.post('/page-guide', json=shared).status_code, 200)
        self.assertEqual(sqlite3.connect(self.path).execute('SELECT COUNT(*) FROM branches').fetchone()[0], 3)

    def test_the_site_and_the_draft_show_the_branches(self):
        self.visit(BASE)
        self.visit(BASE + PERSON, {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'فرد', 'adds': ['رقم الهوية', 'تاريخ الميلاد']})
        import complaint_drafts
        import service_guidance
        with patch.object(service_guidance, 'service_hosts', return_value={'e.gmedia.gov.sa'}):
            form = service_guidance.observed_form('svc.media.report')
            notes = complaint_drafts.form_notes('svc.media.report', 'مسودة', True)
        self.assertEqual(form['fields'][0]['branches'][0]['option'], 'فرد')
        self.assertTrue(any('«فرد» يطلب أيضًا: رقم الهوية' in note for note in notes), notes)


class ErrorPages(Store):
    """tawasul.moe.gov.sa (28 Nov): «شكوى» led to the site's /Error page; «العودة للصفحة الرئيسية» led back home."""

    HOME = 'https://tawasul.moe.gov.sa/Index'
    BOARD = 'https://tawasul.moe.gov.sa/Pages/Dashboard'
    ERROR = 'https://tawasul.moe.gov.sa/Error'

    def walk(self):
        who = 'install-aaaaaaaaaaaaaaaa'
        observations.record(page(self.HOME, 'الرئيسية', targets=[{'ref': 'c1', 'text': 'شكوى'}]), {'page_type': 'NAVIGATION', 'highlight_ref': 'c1'}, who, None, 'svc.education.complaint')
        observations.record(page(self.BOARD, 'لوحة المستفيد', targets=[{'ref': 'c2', 'text': 'شكوى رفع الشكاوى'}]), {'page_type': 'NAVIGATION', 'highlight_ref': 'c2'},
                            who, {'url': self.HOME, 'step': 'شكوى'}, 'svc.education.complaint')
        observations.record(page(self.ERROR, '- إدارة رعاية المستفيدين', headings=['حدث خطأ أثناء معالجة البيانات .. الرجاء التواصل مع الدعم الفني']),
                            {'page_type': 'INFO'}, who, {'url': self.BOARD, 'step': 'شكوى رفع الشكاوى'}, 'svc.education.complaint')
        observations.record(page(self.HOME, 'الرئيسية', targets=[{'ref': 'c1', 'text': 'شكوى'}]), {'page_type': 'NAVIGATION', 'highlight_ref': 'c1'},
                            who, {'url': self.ERROR, 'step': 'العودة للصفحة الرئيسية'}, 'svc.education.complaint')

    def test_an_error_page_is_neither_kept_nor_a_step(self):
        self.walk()
        rows = self.dump()
        self.assertFalse(any(row[1] == '/Error' for row in rows['shapes']), rows['shapes'])
        self.assertFalse(any('/Error' in (row[1], row[4]) for row in rows['steps']), rows['steps'])

    def test_the_way_so_far_is_known_before_anyone_reaches_the_form(self):
        self.walk()
        knowledge = observations.form_knowledge({'tawasul.moe.gov.sa'}, 'svc.education.complaint')
        self.assertIsNone(knowledge['form'])
        self.assertEqual([step['click'] for step in knowledge['route']], ['شكوى', 'شكوى رفع الشكاوى'])
        self.assertIn('اضغط بالترتيب «شكوى» ← «شكوى رفع الشكاوى». لم يُرصد نموذج الشكوى نفسه بعد', observations.describe(knowledge))

    def test_an_error_page_without_error_in_its_address_is_recognised_by_its_text(self):
        observations.record(page('https://tawasul.moe.gov.sa/Pages/x', 'خطأ', headings=['الصفحة غير موجودة']), {'page_type': 'INFO'}, 'install-aaaaaaaaaaaaaaaa')
        self.assertFalse(self.path.exists() and sqlite3.connect(self.path).execute('SELECT COUNT(*) FROM shapes').fetchone()[0])


class Migration(unittest.TestCase):
    def test_a_store_from_before_sections_keeps_its_rows(self):
        path = Path(tempfile.mkdtemp()) / 'old.sqlite3'
        old = sqlite3.connect(path)
        old.executescript('''
            CREATE TABLE shapes (host TEXT NOT NULL, path TEXT NOT NULL, signature TEXT NOT NULL, page_type TEXT NOT NULL,
                structure TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, times_seen INTEGER NOT NULL,
                PRIMARY KEY (host, path, signature));
            CREATE TABLE shape_seen_by (host TEXT, path TEXT, signature TEXT, contributor TEXT, PRIMARY KEY (host, path, signature, contributor));
            CREATE TABLE texts_seen_by (host TEXT, path TEXT, text TEXT, contributor TEXT, PRIMARY KEY (host, path, text, contributor));
            CREATE TABLE steps (host TEXT, path TEXT, from_host TEXT, from_path TEXT, came_by TEXT, contributor TEXT, last_seen TEXT,
                PRIMARY KEY (host, path, from_host, from_path, came_by, contributor));''')
        structure = json.dumps({'title': 'نموذج', 'headings': [], 'fields': [{'label': 'التفاصيل', 'kind': 'textarea', 'required': True, 'options': [], 'max_length': None}]})
        old.execute("INSERT INTO shapes VALUES ('e.gmedia.gov.sa', '/request', 'sig', 'TARGET_FORM', ?, '2026-11-01', '2026-11-01', 3)", (structure,))
        old.execute("INSERT INTO shape_seen_by VALUES ('e.gmedia.gov.sa', '/request', 'sig', 'who')")
        old.execute("INSERT INTO steps VALUES ('e.gmedia.gov.sa', '/request', 'e.gmedia.gov.sa', '/', 'تقديم طلب', 'who', '2026-11-01')")
        old.commit()
        old.close()
        with patch.object(observations, 'DB_PATH', path), patch.object(observations, 'MIN_CONTRIBUTORS', 1):
            knowledge = observations.form_knowledge({'e.gmedia.gov.sa'}, 'svc.media.report')
            self.assertEqual(knowledge['form']['fields'][0]['label'], 'التفاصيل')
            self.assertEqual(knowledge['form']['observations'], 3)
            self.assertEqual(knowledge['route'][0]['click'], 'تقديم طلب')
            self.assertEqual(sqlite3.connect(path).execute('PRAGMA user_version').fetchone()[0], observations.SCHEMA)
