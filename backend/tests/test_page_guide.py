"""/page-guide contract tests; they never contact an AI provider."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

URL = 'https://tawasul.moe.gov.sa/Pages/NewTicket?id=SECRET123#frag'


def snapshot(**overrides):
    page = {
        'url': URL, 'title': 'تذكرة شكوى', 'headings': ['تقديم شكوى'],
        'fields': [
            {'ref': 'f1', 'label': 'موضوع الشكوى', 'kind': 'text', 'required': True, 'filled': False, 'max_length': 40},
            {'ref': 'f2', 'label': 'تفاصيل الشكوى', 'kind': 'textarea', 'required': True, 'filled': False},
            {'ref': 'f3', 'label': 'رقم الجوال', 'kind': 'tel', 'required': True, 'filled': False},
            {'ref': 'f4', 'label': 'الجهة المستقبلة', 'kind': 'select', 'required': True, 'filled': False,
             'options': ['اختر', 'إدارة تعليم الرياض', 'الإدارة العامة']},
            {'ref': 'f5', 'label': 'مرفق', 'kind': 'file', 'required': False, 'filled': False},
            {'ref': 'f6', 'label': 'عنوان الشكوى', 'kind': 'text', 'required': False, 'filled': False},
        ],
        'buttons': [{'ref': 'b1', 'text': 'تقديم'}], 'messages': [],
    }
    page.update(overrides)
    return page


MODEL_OUTPUT = {
    'page_summary': 'نموذج تذكرة شكوى.',
    'advice': [
        {'ref': 'f1', 'action': 'FILL', 'suggested_value': 'رفع الرسوم الدراسية دون توضيح للأهالي في المدرسة', 'note': ''},
        {'ref': 'f2', 'action': 'FILL', 'suggested_value': 'المدرسة رفعت الرسوم دون توضيح.', 'note': ''},
        {'ref': 'f3', 'action': 'FILL', 'suggested_value': '0500000000', 'note': 'مخترع'},
        {'ref': 'f4', 'action': 'CHOOSE', 'suggested_value': 'جهة غير موجودة', 'note': ''},
        {'ref': 'f5', 'action': 'FILL', 'suggested_value': 'x', 'note': ''},
        {'ref': 'f6', 'action': 'FILL', 'suggested_value': 'رسوم دراسية', 'note': ''},
        {'ref': 'ghost', 'action': 'FILL', 'suggested_value': 'لا وجود له', 'note': ''},
    ],
    'next_step': 'راجع الحقول ثم اضغط تقديم بنفسك.', 'answer': '', 'warnings': [],
}


class PageGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main
        import ai_gateway
        from fastapi.testclient import TestClient
        cls.main, cls.gateway, cls.TestClient = main, ai_gateway, TestClient

    def setUp(self):
        self.client = self.TestClient(self.main.app)
        self.addCleanup(self.client.close)
        self.output, self.prompts = dict(MODEL_OUTPUT), []

        async def generate_content(**kwargs):
            self.prompts.append(kwargs['contents'])
            return SimpleNamespace(text=json.dumps(self.output, ensure_ascii=False))
        sdk = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
        patcher = patch.object(self.gateway, 'get_client', return_value=sdk)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, **body):
        return self.client.post('/page-guide', json={'page': snapshot(), 'complaint_text': 'المدرسة رفعت الرسوم', **body})

    def advice(self, response):
        return {item['ref']: item for item in response.json()['advice']}

    def test_server_enforces_what_the_prompt_asks(self):
        response = self.post()
        self.assertEqual(response.status_code, 200, response.text)
        advice = self.advice(response)
        self.assertNotIn('ghost', advice)  # unknown refs are dropped
        self.assertEqual(advice['f3']['action'], 'USER_ONLY')  # personal data is never suggested
        self.assertEqual(advice['f3']['suggested_value'], '')
        self.assertEqual(advice['f4']['action'], 'CHOOSE')  # value must come from options
        self.assertEqual(advice['f4']['suggested_value'], '')
        self.assertEqual(advice['f5']['action'], 'ATTACH')  # files are never filled
        self.assertEqual(advice['f5']['suggested_value'], '')
        self.assertLessEqual(len(advice['f1']['suggested_value']), 40)  # field max_length
        self.assertIn('قُصّ', advice['f1']['note'])

    def test_complaint_title_field_is_not_mistaken_for_an_address(self):
        advice = self.advice(self.post())
        self.assertEqual(advice['f6']['action'], 'FILL')
        self.assertEqual(advice['f6']['suggested_value'], 'رسوم دراسية')

    def test_placeholder_values_are_not_suggested(self):
        for value in ('غير متوفر', 'لا يوجد', 'N/A', '-', 'غير معروف.'):
            with self.subTest(value=value):
                self.output = {**MODEL_OUTPUT, 'advice': [{'ref': 'f6', 'action': 'FILL', 'suggested_value': value, 'note': ''}]}
                advice = self.advice(self.post())
                self.assertEqual(advice['f6']['action'], 'USER_ONLY')
                self.assertEqual(advice['f6']['suggested_value'], '')
                self.assertIn('لم تذكر', advice['f6']['note'])

    def test_required_fields_are_never_called_optional(self):
        self.output = {**MODEL_OUTPUT, 'advice': [
            {'ref': 'f1', 'action': 'OPTIONAL', 'suggested_value': '', 'note': 'اختياري'},
            {'ref': 'f5', 'action': 'ATTACH', 'suggested_value': '', 'note': 'أرفق المستندات إن وجدت.'},
        ]}
        page = snapshot()
        page['fields'][4]['required'] = True  # the attachment is marked required on the page
        advice = self.advice(self.client.post('/page-guide', json={'page': page}))
        self.assertEqual(advice['f1']['action'], 'USER_ONLY')
        self.assertIn('إلزامي', advice['f1']['note'])
        self.assertEqual(advice['f5']['action'], 'ATTACH')
        self.assertIn('مطلوب', advice['f5']['note'])
        self.assertNotIn('إن وجدت', advice['f5']['note'])

    def test_internal_refs_are_hidden_from_the_user(self):
        self.output = {**MODEL_OUTPUT, 'next_step': 'اضغط على زر التالي (b1) بعد مراجعة الحقل f1 و c9.',
                       'page_summary': 'نموذج (f2)', 'warnings': ['تأكد من b1'],
                       'advice': [{'ref': 'f6', 'action': 'FILL', 'suggested_value': 'رسوم', 'note': 'اكتب في (f6) العنوان'}]}
        body = self.post().json()
        for text in (body['next_step'], body['page_summary'], body['warnings'][0], body['advice'][0]['note']):
            self.assertNotRegex(text, r'\b[bcf]\d+\b')
        self.assertIn('اضغط على زر التالي', body['next_step'])

    def test_query_string_and_fragment_never_reach_the_model(self):
        self.post()
        self.assertNotIn('SECRET123', self.prompts[0])
        self.assertNotIn('frag', self.prompts[0])
        self.assertIn('https://tawasul.moe.gov.sa/Pages/NewTicket', self.prompts[0])

    def test_only_official_hosts_are_accepted(self):
        for url in ('https://evil.example.com/form', 'http://tawasul.moe.gov.sa/x',
                    'https://tawasul.moe.gov.sa.evil.com/x', 'https://user:pw@tawasul.moe.gov.sa/x'):
            with self.subTest(url=url):
                response = self.client.post('/page-guide', json={'page': snapshot(url=url)})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(self.prompts, [])

    def test_unknown_request_fields_are_rejected(self):
        # A snapshot must not be able to smuggle typed values.
        page = snapshot()
        page['fields'][0]['value'] = 'typed secret'
        self.assertEqual(self.client.post('/page-guide', json={'page': page}).status_code, 422)

    def test_highlight_ref_must_be_a_button_or_target(self):
        page = snapshot(targets=[{'ref': 'c1', 'text': 'شكوى'}], buttons=[{'ref': 'b1', 'text': 'التالي'}])
        for ref, expected in (('c1', 'c1'), ('b1', 'b1'), ('f1', ''), ('ghost', '')):
            with self.subTest(ref=ref):
                self.output = {**MODEL_OUTPUT, 'highlight_ref': ref}
                response = self.client.post('/page-guide', json={'page': page})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['highlight_ref'], expected)

    def test_question_is_passed_as_untrusted_data(self):
        self.output = {**MODEL_OUTPUT, 'answer': 'هذا الحقل اختياري.'}
        response = self.post(question='هل لازم أعبي عنوان الشكوى؟')
        self.assertEqual(response.json()['answer'], 'هذا الحقل اختياري.')
        self.assertIn('untrusted_question', self.prompts[0])


    def test_submit_not_suggested_while_required_fields_are_empty(self):
        self.output = {**MODEL_OUTPUT, 'highlight_ref': 'b1', 'next_step': 'اضغط تقديم لإتمام الشكوى.'}
        body = self.post().json()  # default page: required fields are empty and b1 is "تقديم"
        self.assertEqual(body['highlight_ref'], '')
        self.assertNotIn('تقديم', body['next_step'])
        self.assertIn('الحقول الإلزامية', body['next_step'])

    def test_submit_allowed_when_required_fields_are_filled(self):
        page = snapshot()
        for field in page['fields']:
            field['filled'] = True
        self.output = {**MODEL_OUTPUT, 'highlight_ref': 'b1', 'next_step': 'اضغط تقديم لإتمام الشكوى.'}
        body = self.client.post('/page-guide', json={'page': page}).json()
        self.assertEqual(body['highlight_ref'], 'b1')
        self.assertIn('تقديم', body['next_step'])

    def test_test_hosts_are_off_by_default_and_opt_in(self):
        page = snapshot(url='https://zatca.gov.sa/ar/x')
        self.assertEqual(self.client.post('/page-guide', json={'page': page}).status_code, 422)
        with patch.dict('os.environ', {'WAJHAH_TEST_HOSTS': 'zatca.gov.sa'}):
            self.assertEqual(self.client.post('/page-guide', json={'page': page}).status_code, 200)


    def test_map_field_is_always_left_to_the_user(self):
        page = snapshot()
        page['fields'].append({'ref': 'f9', 'label': 'اختر الموقع على الخريطة', 'kind': 'other',
                               'required': False, 'filled': False, 'hint': 'خريطة تفاعلية'})
        self.output = {**MODEL_OUTPUT, 'advice': [{'ref': 'f9', 'action': 'FILL', 'suggested_value': 'الرياض', 'note': ''}]}
        item = self.client.post('/page-guide', json={'page': page}).json()['advice'][0]
        self.assertEqual((item['action'], item['suggested_value']), ('USER_ONLY', ''))
        self.assertIn('الخريطة', item['note'])


    def test_acknowledgement_checkbox_is_left_to_the_user(self):
        for label in ('أقر بصحة البيانات والمعلومات المدخلة', 'أوافق على الشروط والأحكام', 'أقر بالاطلاع والموافقة على سياسة الخصوصية'):
            page = snapshot()
            page['fields'].append({'ref': 'f9', 'label': label, 'kind': 'checkbox', 'required': False, 'filled': False})
            self.output = {**MODEL_OUTPUT, 'advice': [{'ref': 'f9', 'action': 'OPTIONAL', 'suggested_value': '', 'note': 'اختياري'}]}
            item = self.client.post('/page-guide', json={'page': page}).json()['advice'][0]
            self.assertEqual((item['action'], item['suggested_value']), ('USER_ONLY', ''), label)
            self.assertNotIn('اختياري', item['note'])

    def test_ordinary_checkbox_is_not_treated_as_an_acknowledgement(self):
        page = snapshot()
        page['fields'].append({'ref': 'f9', 'label': 'أرغب بالحصول على مكافأة', 'kind': 'checkbox', 'required': False, 'filled': False})
        self.output = {**MODEL_OUTPUT, 'advice': [{'ref': 'f9', 'action': 'OPTIONAL', 'suggested_value': '', 'note': 'اختياري'}]}
        item = self.client.post('/page-guide', json={'page': page}).json()['advice'][0]
        self.assertEqual(item['action'], 'OPTIONAL')

    def test_pending_count_uses_correct_arabic_plural(self):
        import page_guide
        self.assertEqual([page_guide._count_fields(n) for n in (1, 2, 3, 10, 11)], ['حقل واحد', 'حقلان', '3 حقول', '10 حقول', '11 حقلًا'])

    def test_without_a_complaint_no_value_is_suggested(self):
        self.output = {**MODEL_OUTPUT, 'advice': [
            {'ref': 'f1', 'action': 'FILL', 'suggested_value': 'موضوع مخترع', 'note': 'لم تذكر هذا في شكواك'},
            {'ref': 'f4', 'action': 'CHOOSE', 'suggested_value': 'الإدارة العامة', 'note': 'الحقل معبأ مسبقًا'},
        ]}
        advice = self.client.post('/page-guide', json={'page': snapshot()}).json()['advice']
        self.assertEqual([item['suggested_value'] for item in advice], ['', ''])
        self.assertEqual([item['note'] for item in advice], ['', ''])

    def test_prefilled_claim_is_dropped_for_an_empty_field(self):
        self.output = {**MODEL_OUTPUT, 'advice': [{'ref': 'f1', 'action': 'FILL', 'suggested_value': 'عنوان', 'note': 'الحقل معبأ مسبقًا'}]}
        item = self.post().json()['advice'][0]
        self.assertNotIn('مسبق', item['note'])

    def test_mismatched_complaint_clears_every_suggestion(self):
        self.output = {**MODEL_OUTPUT, 'complaint_matches_page': False, 'warnings': []}
        body = self.post().json()
        for item in body['advice']:
            self.assertEqual(item['suggested_value'], '', item)
            self.assertNotIn(item['action'], ('FILL', 'CHOOSE'))
        self.assertIn('موضوعًا مختلفًا', body['warnings'][0])

    def test_mismatched_complaint_does_not_lead_further_into_the_form(self):
        # Live Gemini (27 Nov): a school-fees complaint on e.gmedia's report form got the warning, but was
        # still told to fill the required fields and press the next tab «المرفقات».
        page = snapshot(buttons=[{'ref': 'b1', 'text': 'تفاصيل البلاغ — القسم الحالي'}, {'ref': 'b2', 'text': 'المرفقات'},
                                 {'ref': 'b3', 'text': 'التالي'}, {'ref': 'b4', 'text': 'تقديم الطلب'}])
        self.output = {**MODEL_OUTPUT, 'complaint_matches_page': False, 'highlight_ref': 'b2',
                       'next_step': 'بعد تعبئة هذا القسم اضغط «المرفقات».',
                       'advice': [{'ref': 'f2', 'action': 'USER_ONLY', 'suggested_value': '',
                                   'note': 'لم تذكر التفاصيل في الشكوى، يرجى إدخالها.'}],
                       'warnings': ['هذه الصفحة تخص موضوعًا مختلفًا عن شكواك.']}
        body = self.client.post('/page-guide', json={'page': page, 'complaint_text': 'المدرسة رفعت الرسوم'}).json()
        self.assertEqual(body['highlight_ref'], '')
        for pointer in ('المرفقات', 'التالي', 'تقديم', 'عبّئ'):
            self.assertNotIn(pointer, body['next_step'])
        self.assertIn('الجهة', body['next_step'])
        self.assertEqual(body['advice'][0]['note'], '')  # no nudge to fill a form about another matter

    def test_a_choice_needs_words_from_the_complaint(self):
        # Live Gemini (27 Nov): for «حساب على منصة…» it chose «فرد» once and «منشأة» the next time: a guess.
        page = snapshot(fields=[
            {'ref': 'f1', 'label': 'نوع المخالف', 'kind': 'select', 'required': True, 'filled': False,
             'options': ['اختر', 'Establishment - منشأة', 'Individual - فرد']},
            {'ref': 'f2', 'label': 'فئة البلاغ', 'kind': 'select', 'required': True, 'filled': False,
             'options': ['منصات', 'مواقع إلكترونية', 'واقعة ميدانية']},
            {'ref': 'f3', 'label': 'التصنيف الرئيسي', 'kind': 'select', 'required': True, 'filled': False,
             'options': ['التراخيص', 'المحتوى']}])
        complaint = 'حساب على منصة تواصل اجتماعي ينشر إعلانات مضلّلة.'
        cases = {
            'no quote': ({'ref': 'f1', 'action': 'CHOOSE', 'suggested_value': 'Individual - فرد',
                          'note': 'اختر فرد لأن المخالف حساب شخصي.'}, 'USER_ONLY'),
            'invented quote': ({'ref': 'f1', 'action': 'CHOOSE', 'suggested_value': 'Establishment - منشأة',
                                'note': 'لأن الشكوى تذكر «شركة مسجلة».'}, 'USER_ONLY'),
            'quoted from the complaint': ({'ref': 'f2', 'action': 'CHOOSE', 'suggested_value': 'منصات',
                                           'note': 'لأن الشكوى تذكر «على  منصة تواصل اجتماعي».'}, 'CHOOSE'),
            'quote differs only in diacritics': ({'ref': 'f3', 'action': 'CHOOSE', 'suggested_value': 'المحتوى',
                                                  'note': 'لأن الشكوى تذكر «إعلانات مضللة».'}, 'CHOOSE'),
        }
        for name, (item, expected) in cases.items():
            with self.subTest(name):
                self.output = {**MODEL_OUTPUT, 'advice': [item]}
                result = self.client.post('/page-guide', json={'page': page, 'complaint_text': complaint}).json()['advice'][0]
                self.assertEqual(result['action'], expected, result)
                if expected == 'USER_ONLY':
                    self.assertEqual(result['suggested_value'], '')
                    self.assertIn('Individual - فرد', result['note'])  # the user is shown the choices
                    self.assertNotIn('اختر،', result['note'])  # but not the placeholder
                else:
                    self.assertEqual(result['suggested_value'], item['suggested_value'])

    def test_a_choice_named_only_in_the_note_is_recovered(self):
        # Live Gemini on e.gmedia (28 Nov): CHOOSE with an empty suggested_value and the note «…ونختار «منصات»»;
        # the panel showed "choose" with nothing chosen.
        page = snapshot(fields=[{'ref': 'f1', 'label': 'فئة البلاغ', 'kind': 'select', 'required': True, 'filled': False,
                                 'options': ['منصات', 'مواقع إلكترونية', 'واقعة ميدانية']}])
        complaint = 'حساب في تويتر ينشر أخبار كاذبة ومحتوى مسيء عن جهة حكومية.'
        cases = {
            'one option named, complaint quoted': ('لأن الشكوى تذكر «حساب في تويتر» ونختار «منصات» الأقرب لها.', 'CHOOSE', 'منصات'),
            'one option named, no quote from the complaint': ('الأقرب «منصات».', 'USER_ONLY', ''),
            'two options named': ('لأن الشكوى تذكر «حساب في تويتر»: «منصات» أو «مواقع إلكترونية».', 'CHOOSE', ''),
            'option named without «»': ('لأن الشكوى تذكر «حساب في تويتر» فاختر منصات.', 'CHOOSE', ''),
        }
        for name, (note, action, value) in cases.items():
            with self.subTest(name):
                self.output = {**MODEL_OUTPUT, 'advice': [{'ref': 'f1', 'action': 'CHOOSE', 'suggested_value': '', 'note': note}]}
                result = self.client.post('/page-guide', json={'page': page, 'complaint_text': complaint}).json()['advice'][0]
                self.assertEqual((result['action'], result['suggested_value']), (action, value), result)

    def test_advice_schema_stays_small_enough_for_gemini(self):
        # One more string property in an advice item made Gemini reject the response schema with
        # 400 "too many states for serving" on every call (27 Nov). Probe live before growing it.
        from page_guide import FieldAdvice
        self.assertEqual(sorted(FieldAdvice.model_json_schema()['properties']), ['action', 'note', 'ref', 'suggested_value'])

    def test_matching_complaint_keeps_suggestions(self):
        self.output = {**MODEL_OUTPUT, 'complaint_matches_page': True}
        values = [item['suggested_value'] for item in self.post().json()['advice']]
        self.assertTrue(any(values))


    def test_mismatch_flag_is_ignored_on_pages_without_fields(self):
        page = snapshot(fields=[], buttons=[{'ref': 'b1', 'text': 'دخول عبر النفاذ'}])
        self.output = {'page_summary': 'صفحة دخول.', 'advice': [], 'next_step': 'اضغط دخول.', 'answer': '',
                       'warnings': [], 'complaint_matches_page': False}
        body = self.client.post('/page-guide', json={'page': page}).json()
        self.assertEqual(body['warnings'], [])

    def test_page_type_is_returned(self):
        self.output = {**MODEL_OUTPUT, 'page_type': 'TARGET_FORM'}
        self.assertEqual(self.post().json()['page_type'], 'TARGET_FORM')

    def test_a_page_without_fields_is_never_called_a_form(self):
        page = snapshot(fields=[], targets=[{'ref': 'c1', 'text': 'تقديم شكوى'}])
        for claimed, highlight, expected in (('TARGET_FORM', 'c1', 'NAVIGATION'), ('OTHER_FORM', '', 'INFO'), ('LOGIN', 'zz', 'INFO')):
            with self.subTest(claimed=claimed):
                self.output = {'page_summary': 'صفحة.', 'advice': [], 'next_step': 'اضغط «تقديم شكوى».', 'answer': '',
                               'warnings': [], 'highlight_ref': highlight, 'page_type': claimed}
                self.assertEqual(self.client.post('/page-guide', json={'page': page}).json()['page_type'], expected)

    def test_a_form_about_another_matter_is_not_the_target_form(self):
        self.output = {**MODEL_OUTPUT, 'complaint_matches_page': False, 'page_type': 'TARGET_FORM'}
        self.assertEqual(self.post().json()['page_type'], 'OTHER_FORM')

    def test_page_type_defaults_to_info(self):
        self.output = {k: v for k, v in MODEL_OUTPUT.items() if k != 'page_type'}
        self.assertEqual(self.post().json()['page_type'], 'INFO')


if __name__ == '__main__':
    unittest.main()



class SectionPointer(unittest.TestCase):
    def test_pending_fields_keep_the_next_tab_in_the_text(self):
        from page_guide import GuideAnswer, PageSnapshot, sanitize
        snapshot = PageSnapshot.model_validate({'url': 'https://e.gmedia.gov.sa/request', 'title': 't', 'headings': [], 'messages': [],
            'fields': [{'ref': 'f1', 'label': 'التصنيف الرئيسي', 'kind': 'select', 'required': True, 'filled': False}],
            'buttons': [{'ref': 'b1', 'text': 'حفظ'}],
            'targets': [{'ref': 'c1', 'text': 'التصنيف — القسم الحالي'}, {'ref': 'c2', 'text': 'تفاصيل البلاغ'}]})
        answer = GuideAnswer.model_validate({'page_summary': 's', 'complaint_matches_page': True, 'page_type': 'TARGET_FORM',
            'advice': [], 'next_step': 'اختر التصنيف ثم اضغط إرسال', 'highlight_ref': 'c2', 'answer': '', 'warnings': []})
        result = sanitize(answer, snapshot)
        self.assertEqual(result['highlight_ref'], 'c2')
        self.assertIn('ثم اضغط «تفاصيل البلاغ»', result['next_step'])

    def test_an_unknown_service_id_is_ignored(self):
        from page_guide import GuideRequest
        page = {'url': 'https://e.gmedia.gov.sa/request', 'title': 't', 'headings': [], 'fields': [], 'buttons': [], 'targets': [], 'messages': []}
        self.assertIsNone(GuideRequest.model_validate({'page': page, 'service_id': 'svc.not.real'}).service_id)
        self.assertEqual(GuideRequest.model_validate({'page': page, 'service_id': 'svc.media.report'}).service_id, 'svc.media.report')

    def test_a_bare_url_scheme_is_not_a_suggestion_and_required_attachments_are_said_once(self):
        from page_guide import GuideAnswer, PageSnapshot, sanitize
        snapshot = PageSnapshot.model_validate({'url': 'https://e.gmedia.gov.sa/request', 'title': 't', 'headings': [], 'messages': [], 'buttons': [], 'targets': [],
            'fields': [{'ref': 'f1', 'label': 'رابط البلاغ', 'kind': 'text', 'required': False, 'filled': False},
                       {'ref': 'f2', 'label': 'مرفق البلاغ الأول', 'kind': 'file', 'required': True, 'filled': False}]})
        answer = GuideAnswer.model_validate({'page_summary': 's', 'complaint_matches_page': True, 'page_type': 'TARGET_FORM', 'answer': '', 'warnings': [],
            'next_step': '', 'highlight_ref': '', 'advice': [
                {'ref': 'f1', 'action': 'OPTIONAL', 'suggested_value': 'https://', 'note': 'اختياري.'},
                {'ref': 'f2', 'action': 'ATTACH', 'suggested_value': '', 'note': 'مرفق البلاغ الأول مطلوب، أرفق ملفًا يدعم بلاغك.'}]})
        advice = {item['ref']: item for item in sanitize(answer, snapshot)['advice']}
        self.assertEqual(advice['f1']['suggested_value'], '')
        self.assertEqual(advice['f2']['note'].count('مطلوب'), 1)

    def test_save_is_not_pointed_at_while_required_fields_are_empty(self):
        from page_guide import GuideAnswer, PageSnapshot, sanitize
        snapshot = PageSnapshot.model_validate({'url': 'https://e.gmedia.gov.sa/request', 'title': 't', 'headings': [], 'messages': [],
            'fields': [{'ref': 'f1', 'label': 'أقر بصحة البيانات', 'kind': 'checkbox', 'required': True, 'filled': False}],
            'buttons': [{'ref': 'b1', 'text': 'حفظ'}], 'targets': [{'ref': 'c1', 'text': 'تعهُّد — القسم الحالي'}]})
        answer = GuideAnswer.model_validate({'page_summary': 's', 'complaint_matches_page': True, 'page_type': 'TARGET_FORM', 'answer': '',
            'warnings': [], 'advice': [], 'next_step': 'حدد الإقرار ثم اضغط حفظ.', 'highlight_ref': 'b1'})
        result = sanitize(answer, snapshot)
        self.assertEqual(result['highlight_ref'], '')
        self.assertIn('بقي حقل واحد', result['next_step'])


class SearchOnlyPage(unittest.TestCase):
    """selfservice.hrsd.gov.sa/caministryStaff (28 Nov): a list of categories with a «بحث التصنيفات» box was called
    the complaint form, and the knowledge base kept the search box as the form's only field."""

    def answer(self, page_type='TARGET_FORM', highlight=''):
        from page_guide import GuideAnswer
        return GuideAnswer.model_validate({'page_summary': 's', 'complaint_matches_page': True, 'page_type': page_type, 'answer': '',
            'warnings': [], 'advice': [], 'next_step': 'اختر التصنيف.', 'highlight_ref': highlight})

    def page(self, labels):
        from page_guide import PageSnapshot
        return PageSnapshot.model_validate({'url': 'https://selfservice.hrsd.gov.sa/caministryStaff', 'title': 't', 'headings': [], 'messages': [],
            'fields': [{'ref': f'f{i}', 'label': label, 'kind': 'text', 'required': False, 'filled': False} for i, label in enumerate(labels)],
            'buttons': [{'ref': 'b1', 'text': 'الشكاوى الإدارية'}], 'targets': []})

    def test_a_page_with_only_a_search_box_is_not_a_form(self):
        from page_guide import sanitize
        self.assertEqual(sanitize(self.answer(), self.page(['بحث التصنيفات']))['page_type'], 'INFO')
        self.assertEqual(sanitize(self.answer(highlight='b1'), self.page(['البحث عن القطاعات', 'Search services']))['page_type'], 'NAVIGATION')

    def test_a_form_with_a_search_box_and_real_fields_stays_a_form(self):
        from page_guide import sanitize
        self.assertEqual(sanitize(self.answer(), self.page(['بحث التصنيفات', 'معلومات البلاغ']))['page_type'], 'TARGET_FORM')
        self.assertEqual(sanitize(self.answer(), self.page(['نتيجة البحث المطلوبة']))['page_type'], 'TARGET_FORM')


class RoutedTypeIsPicked(unittest.TestCase):
    """The type routing named (complaint_type) is chosen in the authority's own list, from Wajhah's data, not the model's."""

    MEDIA = {'group': 'المحتوى', 'name': 'عرض محتوى مخالف للآداب العامة والاحتشام'}

    def form(self, fields, url='https://e.gmedia.gov.sa/services/report'):
        from page_guide import PageSnapshot
        return PageSnapshot.model_validate({'url': url, 'title': 't', 'headings': [], 'messages': [], 'buttons': [], 'targets': [],
            'fields': [{'required': True, 'filled': False, **field} for field in fields]})

    def pick(self, fields, advice=(), page_type='TARGET_FORM', kind=None, language='ar'):
        from page_guide import FormType, pick_routed_type
        result = {'page_type': page_type, 'advice': list(advice)}
        return pick_routed_type(result, self.form(fields), FormType.model_validate(kind or self.MEDIA), language)['advice']

    def test_the_type_and_its_category_are_chosen_with_the_pages_own_spelling(self):
        advice = self.pick([
            {'ref': 'f0', 'label': 'تصنيف البلاغ', 'kind': 'select', 'options': ['اختر', 'الإعلانات', 'المحتوى']},
            {'ref': 'f1', 'label': 'نوع البلاغ', 'kind': 'select', 'options': ['عرض محتوى مخالف للاداب العامة والاحتشام', 'التحريض']},
            {'ref': 'f2', 'label': 'التفاصيل', 'kind': 'textarea'}],
            advice=[{'ref': 'f1', 'action': 'CHOOSE', 'suggested_value': 'التحريض', 'note': ''},
                    {'ref': 'f2', 'action': 'FILL', 'suggested_value': 'نص', 'note': ''}])
        self.assertEqual([(item['ref'], item['action'], item['suggested_value']) for item in advice], [
            ('f0', 'CHOOSE', 'المحتوى'),
            ('f1', 'CHOOSE', 'عرض محتوى مخالف للاداب العامة والاحتشام'),  # the model's other pick is replaced
            ('f2', 'FILL', 'نص')])
        self.assertIn('وجهة', advice[0]['note'])
        self.assertIn('Wajhah', self.pick([{'ref': 'f1', 'label': 'Type', 'kind': 'radio', 'options': ['التحريض', 'عرض محتوى مخالف للآداب العامة والاحتشام']}], language='en')[0]['note'])

    def test_nothing_is_chosen_where_it_should_not_be(self):
        lists = [{'ref': 'f1', 'label': 'نوع البلاغ', 'kind': 'select', 'options': ['عرض محتوى مخالف للآداب العامة والاحتشام']}]
        # Not the routed form (another form, a navigation page): left alone.
        self.assertEqual(self.pick(lists, page_type='OTHER_FORM'), [])
        self.assertEqual(self.pick(lists, page_type='NAVIGATION'), [])
        # A list the user already picked from, a list about the person, or no such choice on the page.
        self.assertEqual(self.pick([{**lists[0], 'filled': True}]), [])
        self.assertEqual(self.pick([{**lists[0], 'label': 'نوع الهوية'}]), [])
        self.assertEqual(self.pick([{**lists[0], 'options': ['محتوى مخالف']}]), [])
        # A text box is never "chosen", even when its label is the type.
        self.assertEqual(self.pick([{'ref': 'f1', 'label': 'عرض محتوى مخالف للآداب العامة والاحتشام', 'kind': 'text'}]), [])
        # HRSD's group is the way to the form («sector ← service»); its parts are not matched against lists.
        hrsd = {'group': 'العمل ← شكاوى على موظفي مراكز الاتصال 19911', 'name': 'سوء تعامل موظف'}
        self.assertEqual(self.pick([{'ref': 'f1', 'label': 'القطاع', 'kind': 'select', 'options': ['العمل', 'التنمية']}], kind=hrsd), [])
        self.assertEqual(self.pick([{'ref': 'f1', 'label': 'نوع الشكوى', 'kind': 'select', 'options': ['تأخر الرد', 'سوء تعامل موظف']}], kind=hrsd)[0]['suggested_value'], 'سوء تعامل موظف')

    def test_the_model_is_told_the_type_for_a_service_without_a_path(self):
        from page_guide import GuideRequest, _model_payload
        page = {'url': 'https://e.gmedia.gov.sa/', 'title': 't'}
        payload = json.loads(_model_payload(GuideRequest.model_validate({'page': page, 'service_id': 'svc.media.report', 'form_type': self.MEDIA})))
        self.assertEqual(payload['target_service']['type'], 'المحتوى: عرض محتوى مخالف للآداب العامة والاحتشام')
        self.assertNotIn('type', json.loads(_model_payload(GuideRequest.model_validate({'page': page, 'service_id': 'svc.media.report'})))['target_service'])


class RoutedService(unittest.TestCase):
    """selfservice.hrsd.gov.sa (28 Nov): a 19911 call-centre complaint, routed by Wajhah to «شكاوى على موظفي مراكز
    الاتصال 19911», was steered to «شكاوى سلوكية» under the general staff report. The model never got the service."""

    def snapshot(self, buttons):
        from page_guide import PageSnapshot
        return PageSnapshot.model_validate({'url': 'https://selfservice.hrsd.gov.sa/complaints', 'title': 't', 'headings': [], 'messages': [],
            'fields': [], 'buttons': [{'ref': f'b{i}', 'text': text} for i, text in enumerate(buttons)], 'targets': []})

    # Since 2 Dec the HRSD service covers every complaint on the page; routing names the service and type inside it.
    TYPE = {'group': 'العمل ← شكاوى على موظفي مراكز الاتصال 19911', 'name': 'سوء تعامل موظف'}

    def test_the_model_is_told_the_service_and_where_it_is(self):
        from page_guide import FormType, GuideRequest, _model_payload
        page = {'url': 'https://selfservice.hrsd.gov.sa/caministryStaff', 'title': 't', 'headings': [], 'fields': [], 'buttons': [], 'targets': [], 'messages': []}
        payload = json.loads(_model_payload(GuideRequest.model_validate({'page': page, 'service_id': 'svc.hrsd.call_center_19911', 'form_type': self.TYPE})))
        self.assertEqual(payload['target_service']['name'], 'شكاوى على موظفي مراكز الاتصال 19911')
        self.assertIn('الشكاوى > العمل', payload['target_service']['where'])
        self.assertIn('سوء تعامل موظف', payload['target_service']['where'])
        self.assertNotIn('target_service', json.loads(_model_payload(GuideRequest.model_validate({'page': page}))))

    def test_the_service_named_on_the_page_is_pointed_at(self):
        from page_guide import point_at_service
        page = self.snapshot(['شكاوى سلوكية', 'شكاوى على موظفي مراكز الاتصال 19911', 'نظام حماية الأجور'])
        from page_guide import FormType
        result = point_at_service({'page_type': 'NAVIGATION', 'highlight_ref': 'b0', 'next_step': 'اختر «شكاوى سلوكية».'}, page, 'svc.hrsd.call_center_19911', FormType.model_validate(self.TYPE))
        self.assertEqual(result['highlight_ref'], 'b1')
        self.assertIn('شكاوى على موظفي مراكز الاتصال 19911', result['next_step'])

    def test_the_deepest_step_of_its_place_is_pointed_at(self):
        from page_guide import point_at_service
        # The general staff report page: back to «الشكاوى».
        from page_guide import FormType
        kind = FormType.model_validate(self.TYPE)
        result = point_at_service({'page_type': 'NAVIGATION', 'highlight_ref': 'b0', 'next_step': ''},
                                  self.snapshot(['شكاوى سلوكية', 'تقديم البلاغ', 'الشكاوى']), 'svc.hrsd.call_center_19911', kind)
        self.assertEqual(result['highlight_ref'], 'b2')
        self.assertIn('الشكاوى ← العمل ← شكاوى على موظفي مراكز الاتصال 19911', result['next_step'])
        # The sector list: «العمل», not the search box nor «الشكاوى» (the page the user is on).
        result = point_at_service({'page_type': 'NAVIGATION', 'highlight_ref': 'b0', 'next_step': ''},
                                  self.snapshot(['تقديم البلاغ', 'الشكاوى — المختار', 'العمل', 'قطاع التنمية']), 'svc.hrsd.call_center_19911', kind)
        self.assertEqual(result['highlight_ref'], 'b2')
        # Another type routes to its own sector and service.
        other = FormType.model_validate({'group': 'قطاع التنمية ← شكاوى الخدمات المالية (الإعانات) للمستفيد من ذوي الإعاقة', 'name': 'شكوى على توقف الاعانة المالية لذوي الإعاقة'})
        result = point_at_service({'page_type': 'NAVIGATION', 'highlight_ref': 'b0', 'next_step': ''},
                                  self.snapshot(['تقديم البلاغ', 'الشكاوى — المختار', 'العمل', 'قطاع التنمية']), 'svc.hrsd.call_center_19911', other)
        self.assertEqual(result['highlight_ref'], 'b3')
        # Without a type, only «الشكاوى» is known.
        result = point_at_service({'page_type': 'NAVIGATION', 'highlight_ref': 'b0', 'next_step': ''},
                                  self.snapshot(['شكاوى سلوكية', 'تقديم البلاغ', 'الشكاوى']), 'svc.hrsd.call_center_19911')
        self.assertEqual(result['highlight_ref'], 'b2')

    def test_nothing_changes_inside_the_service_or_on_a_form(self):
        from page_guide import PageSnapshot, point_at_service
        page = PageSnapshot.model_validate({'url': 'https://selfservice.hrsd.gov.sa/complaints', 'title': 't', 'messages': [], 'fields': [], 'targets': [],
            'headings': ['شكاوى على موظفي مراكز الاتصال 19911'],
            'buttons': [{'ref': 'b0', 'text': 'طلب جديد — سوء تعامل موظف'}, {'ref': 'b1', 'text': 'العمل'}, {'ref': 'b2', 'text': 'شكاوى على موظفي مراكز الاتصال 19911'}]})
        before = {'page_type': 'NAVIGATION', 'highlight_ref': 'b0', 'next_step': 'اضغط «طلب جديد».'}
        self.assertEqual(point_at_service(before, page, 'svc.hrsd.call_center_19911'), before)
        page = self.snapshot(['قطاع التنمية'])
        self.assertEqual(point_at_service(before, page, 'svc.hrsd.call_center_19911'), before)
        form = {'page_type': 'TARGET_FORM', 'highlight_ref': '', 'next_step': ''}
        self.assertEqual(point_at_service(form, self.snapshot(['شكاوى على موظفي مراكز الاتصال 19911']), 'svc.hrsd.call_center_19911'), form)
        self.assertEqual(point_at_service(before, page, None), before)


class GmediaCards(unittest.TestCase):
    """e.gmedia.gov.sa (30 Nov): after the filter «البلاغ الاعلامى», two cards each with «تقديم طلب»: «افاداتي» and
    «بلاغ إعلامي». The guide sent the owner to «افاداتي». The way is now followed in code, not only hinted."""

    def home(self, buttons, headings=('عزّز حضورك الإعلامي الرقمي', 'خدماتنا', 'افاداتي', 'بلاغ إعلامي')):
        from page_guide import PageSnapshot
        return PageSnapshot.model_validate({'url': 'https://e.gmedia.gov.sa/?group=Media+Reports', 'title': 'الهيئة العامة لتنظيم الإعلام',
            'headings': list(headings), 'messages': [], 'fields': [], 'targets': [],
            'buttons': [{'ref': f'b{i}', 'text': text} for i, text in enumerate(buttons)]})

    CARDS = ['الكل', 'البلاغ الاعلامى — المختار', 'تقديم طلب — افاداتي', 'تفاصيل الخدمة — افاداتي',
             'تقديم طلب — بلاغ إعلامي', 'تفاصيل الخدمة — بلاغ إعلامي']

    def test_the_service_card_is_pointed_at_even_with_its_heading_on_the_page(self):
        from page_guide import point_at_service
        wrong = {'page_type': 'NAVIGATION', 'highlight_ref': 'b2', 'next_step': 'اضغط «تقديم طلب».'}
        result = point_at_service(wrong, self.home(self.CARDS), 'svc.media.report')
        self.assertEqual(result['highlight_ref'], 'b4')

    def test_the_filter_is_pointed_at_whatever_its_spelling_and_never_once_chosen(self):
        from page_guide import point_at_service
        before = {'page_type': 'NAVIGATION', 'highlight_ref': 'b0', 'next_step': ''}
        self.assertEqual(point_at_service(before, self.home(['الكل', 'السينما', 'البلاغ الاعلامى']), 'svc.media.report')['highlight_ref'], 'b2')
        # Chosen and no card yet: nothing to press again; the model's answer stands.
        self.assertEqual(point_at_service(before, self.home(['الكل', 'البلاغ الاعلامى — المختار']), 'svc.media.report'), before)

    def test_the_learnt_way_is_followed_in_code(self):
        from page_guide import follow_known_route
        presses = ['البلاغ الاعلامى', 'تقديم طلب — بلاغ إعلامي']
        wrong = {'page_type': 'NAVIGATION', 'highlight_ref': 'b2', 'next_step': 'اضغط «تقديم طلب».'}
        result = follow_known_route(wrong, self.home(self.CARDS), presses)
        self.assertEqual(result['highlight_ref'], 'b4')
        self.assertIn('تقديم طلب — بلاغ إعلامي', result['next_step'])
        right = {'page_type': 'NAVIGATION', 'highlight_ref': 'b4', 'next_step': 'x'}
        self.assertEqual(follow_known_route(right, self.home(self.CARDS), presses), right)
        # Before the filter: the filter (its press is here, the card's is not yet).
        self.assertEqual(follow_known_route(wrong, self.home(['الكل', 'البلاغ الإعلامي']), presses)['highlight_ref'], 'b1')
        # A press no longer on the page under that name, or a form: the model's answer stands.
        self.assertEqual(follow_known_route(wrong, self.home(['تقديم طلب', 'تقديم طلب']), presses), wrong)
        form = {'page_type': 'TARGET_FORM', 'highlight_ref': '', 'next_step': ''}
        self.assertEqual(follow_known_route(form, self.home(self.CARDS), presses), form)
        # A learnt press that sends or saves is never pointed at by code, whoever planted it.
        self.assertEqual(follow_known_route(wrong, self.home(['تقديم الطلب', 'حفظ', 'إرسال']), ['حفظ', 'تقديم الطلب']), wrong)


class Destination(unittest.TestCase):
    """The form reached must be the routed service's, checked in code: its official link or the form users of that same
    service confirmed there. e.gmedia.gov.sa (30 Nov) has «افاداتي» beside «بلاغ إعلامي» on one site."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import observations
        self.patches = [patch.object(observations, 'DB_PATH', Path(tempfile.mkdtemp()) / 'obs.sqlite3'),
                        patch.object(observations, 'MIN_CONTRIBUTORS', 1)]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()

    def form(self, url):
        from page_guide import PageSnapshot
        return PageSnapshot.model_validate({'url': url, 'title': 't', 'headings': ['نموذج'], 'messages': [], 'buttons': [], 'targets': [],
            'fields': [{'ref': 'f1', 'label': 'تفاصيل البلاغ', 'kind': 'textarea', 'required': True, 'filled': False},
                       {'ref': 'f2', 'label': 'التصنيف', 'kind': 'select', 'required': True, 'filled': False, 'options': ['أ', 'ب']}]})

    def confirm(self, url, service_id):
        import observations
        observations.record(self.form(url), {'page_type': 'TARGET_FORM', 'highlight_ref': ''}, 'install-aaaaaaaaaaaaaaaa', None, service_id)

    ANSWER = {'page_type': 'TARGET_FORM', 'highlight_ref': '', 'next_step': 'عبّئ الحقول.', 'warnings': [],
              'advice': [{'ref': 'f1', 'action': 'FILL', 'suggested_value': 'نص', 'note': ''},
                         {'ref': 'f2', 'action': 'CHOOSE', 'suggested_value': 'أ', 'note': 'لأن…'}]}

    def test_another_services_form_on_the_same_site_is_stopped(self):
        from page_guide import check_destination
        self.confirm('https://e.gmedia.gov.sa/request', 'svc.media.report')
        result = check_destination(self.ANSWER, self.form('https://e.gmedia.gov.sa/dashboard/my-statements'), 'svc.media.report')
        self.assertEqual(result['page_type'], 'OTHER_FORM')
        self.assertEqual([(a['action'], a['suggested_value']) for a in result['advice']], [('USER_ONLY', ''), ('USER_ONLY', '')])
        self.assertIn('مو نموذج', result['warnings'][0])
        # The service's own form, whatever the language prefix or www.
        self.assertEqual(check_destination(self.ANSWER, self.form('https://e.gmedia.gov.sa/request'), 'svc.media.report'), self.ANSWER)
        self.confirm('https://misa.gov.sa/complaints/', 'svc.investment.integrity')
        self.assertEqual(check_destination(self.ANSWER, self.form('https://www.misa.gov.sa/en/complaints'), 'svc.investment.integrity'), self.ANSWER)

    def test_without_a_confirmed_official_form_the_user_is_only_told_to_check(self):
        from page_guide import check_destination
        # A form someone reached first by mistake never makes the official one look wrong.
        self.confirm('https://tawasul.moe.gov.sa/wrong', 'svc.education.complaint')
        self.assertEqual(check_destination(self.ANSWER, self.form('https://tawasul.moe.gov.sa/Pages/eTickets'), 'svc.education.complaint'), self.ANSWER)
        result = check_destination(self.ANSWER, self.form('https://tawasul.moe.gov.sa/Tickets/12/New'), 'svc.education.complaint')
        self.assertEqual(result['page_type'], 'TARGET_FORM')
        self.assertIn('ما تأكدنا', result['warnings'][0])

    def test_nothing_changes_without_a_service_or_off_its_site(self):
        from page_guide import check_destination
        self.confirm('https://e.gmedia.gov.sa/request', 'svc.media.report')
        page = self.form('https://e.gmedia.gov.sa/dashboard/my-statements')
        self.assertEqual(check_destination(self.ANSWER, page, None), self.ANSWER)
        self.assertEqual(check_destination(self.ANSWER, self.form('https://tawasul.moe.gov.sa/x'), 'svc.media.report'), self.ANSWER)
        navigation = {**self.ANSWER, 'page_type': 'NAVIGATION'}
        self.assertEqual(check_destination(navigation, page, 'svc.media.report'), navigation)


class SaveInAnswers(unittest.TestCase):
    """«حفظ» on e.gmedia.gov.sa saves a real request. Live Gemini (27 Nov) answered «أضغط حفظ؟» with
    «لا تضغط حفظ إلا إذا أردت حفظ المسودة»: the answer text was not checked, only next_step and the pointer."""

    def run_sanitize(self, answer_text, next_step='اضغط «التالي».', filled=False, language='ar'):
        from page_guide import GuideAnswer, PageSnapshot, sanitize
        snapshot = PageSnapshot.model_validate({'url': 'https://e.gmedia.gov.sa/request', 'title': 't', 'headings': [], 'messages': [],
            'fields': [{'ref': 'f1', 'label': 'نوع المخالف', 'kind': 'select', 'required': True, 'filled': filled,
                        'options': ['Establishment - منشأة', 'Individual - فرد']}],
            'buttons': [{'ref': 'b1', 'text': 'التالي'}, {'ref': 'b2', 'text': 'حفظ'}, {'ref': 'b3', 'text': 'تقديم الطلب'}], 'targets': []})
        answer = GuideAnswer.model_validate({'page_summary': 's', 'complaint_matches_page': True, 'page_type': 'TARGET_FORM',
            'warnings': [], 'advice': [], 'answer': answer_text, 'next_step': next_step, 'highlight_ref': 'b1'})
        return sanitize(answer, snapshot, language=language)

    def test_a_save_is_only_a_draft_claim_is_removed_and_the_user_is_warned(self):
        result = self.run_sanitize('بعد ما تخلص هذا القسم اضغط «التالي». لا تضغط حفظ إلا إذا أردت حفظ المسودة.')
        self.assertNotIn('إلا إذا أردت حفظ المسودة', result['answer'])
        self.assertIn('اضغط «التالي»', result['answer'])  # the useful part stays
        self.assertIn('طلبًا حقيقيًا', result['answer'])
        self.assertIn('«حفظ»', result['answer'])

    def test_come_back_later_claims_are_removed_too(self):
        # Gemini's own words on 27 Nov, none of them says draft.
        for claim in ('زر حفظ يقوم بحفظ المدخلات الحالية مؤقتًا لتعود إليها لاحقًا دون تقديم الطلب نهائيًا.',
                      'نعم، يمكنك الضغط على زر «حفظ» لحفظ ما أدخلته وإكمال البلاغ لاحقًا.',
                      'زر حفظ يسمح لك بحفظ المدخلات مؤقتا والعودة لاحقا لإكمال البلاغ.'):
            with self.subTest(claim=claim[:30]):
                result = self.run_sanitize(claim)
                self.assertNotIn(claim.rstrip('.'), result['answer'])
                self.assertIn('لا يمكن التأكد', result['answer'])
                self.assertIn('طلبًا حقيقيًا', result['answer'])

    def test_a_plain_do_not_press_save_now_is_kept(self):
        result = self.run_sanitize('لا تضغط على حفظ أو تقديم الطلب الآن، اضغط «التالي».')
        self.assertIn('لا تضغط على حفظ أو تقديم الطلب الآن', result['answer'])
        self.assertNotIn('لا يمكن التأكد', result['answer'])

    def test_telling_the_user_to_press_save_gets_the_warning(self):
        result = self.run_sanitize('نعم، اضغط حفظ بعد ما تخلص.')
        self.assertIn('طلبًا حقيقيًا', result['answer'])
        self.assertEqual(result['answer'].count('طلبًا حقيقيًا'), 1)

    def test_an_answer_that_does_not_mention_save_or_submit_is_left_alone(self):
        text = 'نوع المخالف تختاره بنفسك حسب حالتك.'
        self.assertEqual(self.run_sanitize(text)['answer'], text)

    def test_draft_claim_is_removed_from_next_step_even_when_all_is_filled(self):
        result = self.run_sanitize('', next_step='راجع البيانات. اضغط حفظ لحفظ مسودة الطلب.', filled=True)
        self.assertNotIn('مسود', result['next_step'])
        self.assertIn('راجع البيانات', result['next_step'])

    def test_english_answer_is_warned_in_english(self):
        result = self.run_sanitize('You can press Save to keep a draft and continue later.', language='en')
        self.assertNotIn('keep a draft', result['answer'])
        self.assertIn('real request', result['answer'])


class ChosenFilter(unittest.TestCase):
    def test_the_chosen_filter_is_never_the_pointer(self):
        # Live Gemini, first visit (28 Nov): after «البلاغ الاعلامى» was pressed it pointed at it again 2 times
        # in 3, and pressing it again changes nothing, so the user was stuck.
        from page_guide import GuideAnswer, PageSnapshot, sanitize
        snapshot = PageSnapshot.model_validate({'url': 'https://e.gmedia.gov.sa/', 'title': 't', 'headings': [], 'messages': [], 'fields': [],
            'buttons': [{'ref': 'b1', 'text': 'الكل'}, {'ref': 'b2', 'text': 'البلاغ الاعلامى — المختار'},
                        {'ref': 'b3', 'text': 'تقديم طلب — بلاغ إعلامي'}], 'targets': []})
        answer = GuideAnswer.model_validate({'page_summary': 's', 'page_type': 'NAVIGATION', 'advice': [], 'answer': '',
            'next_step': 'اضغط «البلاغ الاعلامى».', 'highlight_ref': 'b2'})
        self.assertEqual(sanitize(answer, snapshot)['highlight_ref'], '')

    def test_the_prompt_explains_the_chosen_mark(self):
        from page_guide import INSTRUCTIONS
        self.assertIn('— المختار', INSTRUCTIONS)
