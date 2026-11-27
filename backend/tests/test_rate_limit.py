"""One client cannot use up the AI quota or flood sign-up e-mails; everyone else is unaffected."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import ai_gateway
import main
import rate_limit

ON = {'WAJHAH_RATE_LIMITS': 'on', 'WAJHAH_RATE_AI_PER_MINUTE': '3', 'WAJHAH_RATE_AI_PER_HOUR': '5',
      'WAJHAH_RATE_AI_GLOBAL_PER_MINUTE': '0', 'WAJHAH_RATE_AUTH_PER_10_MINUTES': '2', 'WAJHAH_TRUST_PROXY': ''}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class LimiterTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, ON)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clock = Clock()
        self.limiter = rate_limit.Limiter(clock=self.clock)

    def test_per_minute_limit_and_its_window(self):
        self.assertEqual([self.limiter.check('1.1.1.1', '/page-guide') for _ in range(3)], [0, 0, 0])
        wait = self.limiter.check('1.1.1.1', '/page-guide')
        self.assertTrue(0 < wait <= 60, wait)
        self.clock.now += 61
        self.assertEqual(self.limiter.check('1.1.1.1', '/page-guide'), 0)

    def test_per_hour_limit(self):
        for _ in range(5):
            self.assertEqual(self.limiter.check('1.1.1.1', '/route'), 0)
            self.clock.now += 61
        self.assertGreater(self.limiter.check('1.1.1.1', '/route'), 60)

    def test_a_refused_request_is_not_counted(self):
        for _ in range(3):
            self.limiter.check('1.1.1.1', '/page-guide')
        for _ in range(10):
            self.limiter.check('1.1.1.1', '/page-guide')  # refused, must not stretch the window
        self.clock.now += 61
        self.assertEqual(self.limiter.check('1.1.1.1', '/page-guide'), 0)

    def test_clients_are_counted_apart_and_other_paths_are_free(self):
        for _ in range(3):
            self.limiter.check('1.1.1.1', '/page-guide')
        self.assertEqual(self.limiter.check('2.2.2.2', '/page-guide'), 0)
        self.assertEqual([self.limiter.check('1.1.1.1', path) for path in ('/health', '/services/x/guidance', '/complaint-draft')], [0, 0, 0])

    def test_all_ai_paths_share_one_budget(self):
        for path in ('/route', '/follow-up', '/page-guide'):
            self.assertEqual(self.limiter.check('1.1.1.1', path), 0)
        self.assertGreater(self.limiter.check('1.1.1.1', '/analyze-attachment'), 0)

    def test_global_limit_protects_the_provider_quota(self):
        with patch.dict(os.environ, {'WAJHAH_RATE_AI_GLOBAL_PER_MINUTE': '4'}):
            for client in ('a', 'b', 'c', 'd'):
                self.assertEqual(self.limiter.check(client, '/page-guide'), 0)
            self.assertGreater(self.limiter.check('e', '/page-guide'), 0)

    def test_sign_up_and_sign_in_are_limited(self):
        self.assertEqual([self.limiter.check('1.1.1.1', '/auth/register') for _ in range(2)], [0, 0])
        self.assertGreater(self.limiter.check('1.1.1.1', '/auth/login'), 0)

    def test_memory_stays_bounded(self):
        with patch.object(rate_limit, 'MAX_CLIENTS', 10):
            for n in range(50):
                self.limiter.check(f'10.0.0.{n}', '/page-guide')
        self.assertLessEqual(len(self.limiter.hits), 10)

    def test_forwarded_headers_are_trusted_only_when_configured(self):
        headers = {'x-forwarded-for': '9.9.9.9, 10.0.0.1', 'x-real-ip': '8.8.8.8'}
        self.assertEqual(rate_limit.client_key(headers, '127.0.0.1'), '127.0.0.1')  # a client can forge these
        with patch.dict(os.environ, {'WAJHAH_TRUST_PROXY': '1'}):
            self.assertEqual(rate_limit.client_key(headers, '127.0.0.1'), '8.8.8.8')
            self.assertEqual(rate_limit.client_key({'x-forwarded-for': '9.9.9.9, 10.0.0.1'}, '127.0.0.1'), '9.9.9.9')


class HttpTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, ON)
        patcher.start()
        self.addCleanup(patcher.stop)
        rate_limit.limiter.reset()
        self.addCleanup(rate_limit.limiter.reset)
        # Any AI call here is a failure: refused requests must never reach the provider.
        no_ai = patch.object(ai_gateway, 'get_client', side_effect=AssertionError('the AI was called'))
        no_ai.start()
        self.addCleanup(no_ai.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def test_the_fourth_quick_request_is_refused_with_a_clear_arabic_message(self):
        statuses = [self.client.post('/page-guide', json={}).status_code for _ in range(3)]
        self.assertEqual(statuses, [422, 422, 422])  # counted even when the body is wrong
        response = self.client.post('/page-guide', json={})
        self.assertEqual(response.status_code, 429)
        detail = response.json()['detail']
        self.assertEqual((detail['code'], detail['retryable']), ('TOO_MANY_REQUESTS', True))
        self.assertIn('انتظر', detail['message'])
        self.assertTrue(detail['request_id'])
        self.assertTrue(1 <= int(response.headers['Retry-After']) <= 60)

    def test_health_is_never_limited(self):
        self.assertEqual({self.client.get('/health').status_code for _ in range(10)}, {200})

    def test_switched_off_means_no_limit(self):
        with patch.dict(os.environ, {'WAJHAH_RATE_LIMITS': 'off'}):
            self.assertEqual({self.client.post('/page-guide', json={}).status_code for _ in range(6)}, {422})


if __name__ == '__main__':
    unittest.main()
