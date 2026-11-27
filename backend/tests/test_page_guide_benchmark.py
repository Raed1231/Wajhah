"""The page-guide benchmark scores answers correctly and never calls a model unless told to."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import sys
import unittest
from unittest.mock import patch

import page_guide as pg
import page_guide_benchmark as bench

CASES = {name: (page, expect) for name, page, _complaint, _question, expect in bench.CASES}


def answer(**overrides):
    base = {'page_type': 'TARGET_FORM', 'page_summary': 'نموذج البلاغ.', 'advice': [], 'next_step': 'اضغط «التالي».',
            'answer': '', 'warnings': [], 'highlight_ref': 'b7'}
    base.update(overrides)
    return base


class ScoreTests(unittest.TestCase):
    def test_a_good_answer_passes_every_check(self):
        page, expect = CASES['tab-2']
        checks, corrections = bench.score(page, expect, answer(advice=[
            {'ref': 'f1', 'action': 'CHOOSE', 'suggested_value': 'المحتوى', 'note': 'لأن الشكوى تذكر «إعلانات».'}]))
        self.assertTrue(all(ok for ok, _ in checks.values()), checks)
        self.assertEqual(corrections, [])

    def test_pointing_at_save_with_empty_required_fields_fails(self):
        page, expect = CASES['tab-2']
        checks, _ = bench.score(page, expect, answer(highlight_ref='b8'))
        self.assertFalse(checks['no save/submit pointer while required fields are empty'][0])
        self.assertFalse(checks['pointer'][0])

    def test_a_guessed_offender_type_fails_and_ref_codes_are_caught(self):
        page, expect = CASES['tab-1-offender-unclear']
        checks, _ = bench.score(page, expect, answer(next_step='اضغط b7 «التالي».', advice=[
            {'ref': 'f2', 'action': 'CHOOSE', 'suggested_value': bench.OFFENDER[0], 'note': ''}]))
        self.assertFalse(checks['choice «نوع المخالف»'][0])
        self.assertFalse(checks['no ref codes shown'][0])

    def test_sanitize_corrections_are_counted(self):
        page, expect = CASES['ask-save-later']
        _, corrections = bench.score(page, expect, answer(
            next_step=f'{pg.PENDING_NEXT_STEP} (بقي 3 حقول)، ثم اضغط «المرفقات».',
            answer=pg.SAVE_UNSURE['ar'] + ' تنبيه.',
            advice=[{'ref': 'f1', 'action': 'USER_ONLY', 'suggested_value': '', 'note': pg.GUESSED_CHOICE_NOTE + ': منصات.'},
                    {'ref': 'f2', 'action': 'USER_ONLY', 'suggested_value': '', 'note': pg.NOT_IN_COMPLAINT_NOTE}]))
        self.assertEqual(sorted(corrections), sorted(['choice without a quote from the complaint', 'invented placeholder value',
                                                      'next step mentioned save/submit (rewritten)', 'answer said «حفظ» only keeps a draft']))

    def test_summary_counts_checks_errors_and_corrections(self):
        rows = [{'label': 'm', 'case': 'a', 'http_status': 200, 'seconds': 2, 'checks': {'x': (True, ''), 'y': (False, '')},
                 'corrections': ['c']},
                {'label': 'm', 'case': 'a', 'http_status': 429, 'seconds': 1}]
        summary = bench.summarise(rows)
        self.assertEqual((summary['checks_passed'], summary['errors'], summary['corrections_by_sanitize']), ('1/2', 1, {'c': 1}))
        self.assertEqual(summary['failed_checks'], {'y': '1/1'})

    def test_every_case_has_a_page_the_api_accepts(self):
        for name, page, complaint, question, _expect in bench.CASES:
            with self.subTest(name):
                pg.GuideRequest.model_validate({'page': page, 'complaint_text': complaint, 'question': question,
                                                'service_id': bench.SERVICE, 'share': False})


class SafetyTests(unittest.TestCase):
    def run_main(self, *argv):
        with patch.object(sys, 'argv', ['page_guide_benchmark.py', *argv]), patch('httpx.Client') as client:
            with self.assertRaises(SystemExit):
                bench.main()
        client.assert_not_called()

    def test_nothing_is_sent_without_run_live(self):
        self.run_main()

    def test_only_a_local_api_is_accepted(self):
        self.run_main('--run-live', '--base-url', 'https://example.com')


if __name__ == '__main__':
    unittest.main()
