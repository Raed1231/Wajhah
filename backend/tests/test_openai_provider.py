"""The OpenAI-compatible provider path: same fixed schema, fallback to JSON mode, errors mapped, key never logged."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai_gateway  # noqa: E402
from contracts import RoutingDecision  # noqa: E402
from service_errors import ServiceError  # noqa: E402

KEY = 'synthetic-test-key-never-real'
ENV = {'WAJHAH_AI_BASE_URL': 'https://gateway.example.test/v1', 'WAJHAH_AI_API_KEY': KEY}
ANSWER = {'status': 'NOT_SUPPORTED', 'reason': 'سبب اختبار'}


def reply(content, status=200):
    return httpx.Response(status, json={'choices': [{'message': {'content': content}}]})


class OpenAICompatible(unittest.IsolatedAsyncioTestCase):
    async def run_with(self, handler):
        self.requests = []

        def recorded(request):
            self.requests.append(request)
            return handler(request, len(self.requests))
        client = httpx.AsyncClient(transport=httpx.MockTransport(recorded))
        with patch.dict(os.environ, ENV), patch.object(ai_gateway, 'PROVIDER', 'openai_compatible'), \
                patch.object(ai_gateway, 'MODEL', 'synthetic-model'), patch.object(ai_gateway, '_openai_http', client), \
                patch.dict(ai_gateway._schema_mode, {'json_schema': True}):
            try:
                return await ai_gateway.generate(RoutingDecision, 'policy', 'شكوى اختبار', 'offline_openai')
            finally:
                await client.aclose()

    async def test_the_answer_is_held_to_the_same_schema(self):
        result = await self.run_with(lambda request, n: reply(json.dumps(ANSWER, ensure_ascii=False)))
        self.assertEqual(result.status, 'NOT_SUPPORTED')
        sent = json.loads(self.requests[0].content)
        self.assertEqual(sent['response_format']['type'], 'json_schema')
        self.assertEqual(sent['response_format']['json_schema']['schema'], RoutingDecision.model_json_schema())
        self.assertEqual(sent['temperature'], 0)
        self.assertEqual(self.requests[0].url, 'https://gateway.example.test/v1/chat/completions')
        # The schema and its fields are in the instructions too (some servers do not enforce it).
        self.assertIn('evidence_ids', sent['messages'][0]['content'])
        self.assertIn('reason', sent['messages'][0]['content'])

    async def test_a_server_without_json_schema_falls_back_to_json_mode(self):
        def handler(request, n):
            if json.loads(request.content)['response_format']['type'] == 'json_schema':
                return httpx.Response(400, json={'error': 'unsupported'})
            return reply('```json\n' + json.dumps(ANSWER, ensure_ascii=False) + '\n```')
        result = await self.run_with(handler)
        self.assertEqual(result.reason, 'سبب اختبار')
        second = json.loads(self.requests[1].content)
        self.assertEqual(second['response_format'], {'type': 'json_object'})
        self.assertIn('"status"', second['messages'][0]['content'])

    async def test_a_line_before_the_object_is_dropped_and_the_rest_still_validated(self):
        result = await self.run_with(lambda request, n: reply('هذا هو القرار:\n' + json.dumps(ANSWER, ensure_ascii=False)))
        self.assertEqual(result.status, 'NOT_SUPPORTED')
        with self.assertRaises(ServiceError) as raised:
            await self.run_with(lambda request, n: reply('القرار: {"status": "MATCHED"}'))
        self.assertEqual(raised.exception.code, 'AI_INVALID_RESPONSE')

    async def test_quota_and_bad_output_map_to_the_usual_errors_without_the_key_in_logs(self):
        with self.assertLogs('wajhah', level='WARNING') as logs, self.assertRaises(ServiceError) as raised:
            await self.run_with(lambda request, n: httpx.Response(429, json={'error': {'message': 'quota ' + KEY}}))
        self.assertEqual(raised.exception.code, 'AI_RATE_LIMITED')
        self.assertNotIn(KEY, '\n'.join(logs.output))
        with self.assertRaises(ServiceError) as raised:
            await self.run_with(lambda request, n: reply('{"status": "MATCHED"}'))
        self.assertEqual(raised.exception.code, 'AI_INVALID_RESPONSE')

    async def test_attachments_and_missing_settings_are_refused_plainly(self):
        with patch.dict(os.environ, ENV), patch.object(ai_gateway, 'PROVIDER', 'openai_compatible'), patch.object(ai_gateway, 'MODEL', 'm'):
            with self.assertRaises(ServiceError) as raised:
                await ai_gateway.generate(RoutingDecision, 'p', ['not', 'text'], 'offline')
            self.assertEqual(raised.exception.code, 'AI_UNSUPPORTED_INPUT')
        with patch.dict(os.environ, {**ENV, 'WAJHAH_AI_BASE_URL': 'http://insecure.example/v1'}), \
                patch.object(ai_gateway, 'PROVIDER', 'openai_compatible'), patch.object(ai_gateway, 'MODEL', 'm'):
            with self.assertRaises(ServiceError) as raised:
                await ai_gateway.generate(RoutingDecision, 'p', 'text', 'offline')
            self.assertEqual(raised.exception.code, 'AI_NOT_CONFIGURED')

    def test_production_checks_the_chosen_providers_settings(self):
        import production
        found = production.problems({'WAJHAH_AI_PROVIDER': 'openai_compatible', 'WAJHAH_AI_BASE_URL': 'http://x'})
        self.assertTrue(any('WAJHAH_AI_API_KEY' in item for item in found))
        self.assertTrue(any('https://' in item for item in found))
        self.assertFalse(any('GEMINI_API_KEY' in item for item in found))


if __name__ == '__main__':
    unittest.main()
