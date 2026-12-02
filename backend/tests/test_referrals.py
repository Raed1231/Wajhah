"""Uncovered bodies: named only from referrals.json, with their official channel, and only on NOT_SUPPORTED."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import referrals  # noqa: E402
from contracts import RoutingDecision  # noqa: E402


class Referrals(unittest.TestCase):
    def test_every_body_has_an_official_source_and_its_own_words(self):
        self.assertGreaterEqual(len(referrals.REFERRALS), 12)
        for item in referrals.REFERRALS.values():
            with self.subTest(body=item['id']):
                self.assertRegex(item['url'], r'^https://[a-z0-9.-]+\.(gov\.sa|sa)(/|$)')
                self.assertRegex(item['read_on'], r'^\d{4}-\d{2}-\d{2}$')
                self.assertTrue(item['quote'].strip())
        # The model sees them, with what each body says it takes.
        self.assertIn('other_bodies', main.SYSTEM_INSTRUCTION)
        self.assertIn('بلاغ تجاري', main.SYSTEM_INSTRUCTION)

    def route(self, output):
        async def fake(*_args, **_kwargs):
            return RoutingDecision.model_validate(output)
        with patch.object(main, 'generate', fake):
            return TestClient(main.app).post('/route', json={'message': 'شكوى اختبار', 'history': []}).json()

    def test_a_not_supported_answer_names_the_body_with_its_own_channel(self):
        body = self.route({'status': 'NOT_SUPPORTED', 'reason': 'متجر إلكتروني', 'referral_id': 'ref.commerce'})
        self.assertEqual(body['referral'], {'authority': 'وزارة التجارة', 'channel': 'تطبيق «بلاغ تجاري» أو الرقم الموحد 1900',
                                            'url': referrals.REFERRALS['ref.commerce']['url']})
        self.assertNotIn('referral', self.route({'status': 'NOT_SUPPORTED', 'reason': 'لا شيء'}))

    def test_a_referral_never_rides_on_a_match_or_a_question(self):
        decision = RoutingDecision.model_validate({'status': 'NEEDS_CLARIFICATION', 'question': 'س؟', 'referral_id': 'ref.commerce'})
        self.assertIsNone(decision.referral_id)
        # A body that is not on the list is never shown, whatever the model returns.
        self.assertNotIn('referral', self.route({'status': 'NOT_SUPPORTED', 'reason': 'x', 'referral_id': 'ref.invented'}))
        self.assertEqual(RoutingDecision.model_json_schema()['properties']['referral_id']['anyOf'][0]['enum'], sorted(referrals.REFERRALS))


if __name__ == '__main__':
    unittest.main()
