"""Second routing step for HRSD: area, then type, from the 477 types read on the Beneficiary Page."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

import kb_routing as kb  # noqa: E402
import main  # noqa: E402
import type_picker  # noqa: E402

HRSD = 'svc.hrsd.call_center_19911'
AREA = 'قطاع التنمية ← شكاوى الخدمات المالية (الإعانات) للمستفيد من ذوي الإعاقة'
TYPE = next(type_id for type_id, item in kb.OFFICIAL_TYPES.items() if item['group'] == AREA and 'توقف' in item['name'])


class TypePicker(unittest.IsolatedAsyncioTestCase):
    def test_only_wide_services_take_the_second_step(self):
        self.assertTrue(type_picker.needs_picking(HRSD))
        for service_id in ('svc.media.report', 'svc.education.complaint', 'svc.health.technical_access'):
            self.assertFalse(type_picker.needs_picking(service_id))
        card = next(card for card in kb.ROUTING_CARDS if card['service_id'] == HRSD)
        self.assertIn(AREA, card['form_areas'])
        self.assertNotIn('form_types', card)

    async def test_area_then_type_and_only_listed_ids(self):
        calls = []

        async def fake(schema, _instructions, contents, stage):
            calls.append((stage, contents))
            area_names = list(dict.fromkeys(item['group'] for item in kb.OFFICIAL_TYPES.values() if item['service_id'] == HRSD))
            if stage == 'ai_type_area':
                return schema(choice=str(area_names.index(AREA)))
            return schema(choice=TYPE)
        with patch.object(type_picker, 'generate', fake):
            self.assertEqual(await type_picker.pick_type(HRSD, 'توقفت إعانة ولدي من ذوي الإعاقة'), TYPE)
        self.assertEqual([stage for stage, _ in calls], ['ai_type_area', 'ai_type_pick'])
        # The second request only lists the chosen area's types.
        self.assertNotIn('سوء تعامل موظف', calls[1][1])
        # A model can only answer from the list: an id from elsewhere does not validate.
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            type_picker._schema('T', ['otype.a']).model_validate({'choice': 'otype.b'})

    async def test_no_clear_area_leaves_the_type_unnamed(self):
        async def fake(schema, *_args):
            return schema(choice=None)
        with patch.object(type_picker, 'generate', fake):
            self.assertIsNone(await type_picker.pick_type(HRSD, 'شي ما له علاقة'))


class RouteNamesTheType(unittest.TestCase):
    def test_a_hrsd_route_carries_the_picked_type_and_a_failure_keeps_the_route(self):
        client = TestClient(main.app)
        decision = main.RoutingDecision.model_validate({'status': 'MATCHED', 'service_id': HRSD, 'reason': 'سبب', 'evidence_ids': ['oscope.' + HRSD]})

        async def route_model(*_args, **_kwargs):
            return decision

        async def picked(*_args):
            return TYPE

        async def broken(*_args):
            raise RuntimeError('provider down')
        with patch.object(main, 'generate', route_model), patch.object(type_picker, 'pick_type', picked):
            body = client.post('/route', json={'message': 'توقفت إعانة ولدي من ذوي الإعاقة', 'history': []}).json()
        self.assertEqual(body['complaint_type'], {'group': AREA, 'name': kb.OFFICIAL_TYPES[TYPE]['name']})
        with patch.object(main, 'generate', route_model), patch.object(type_picker, 'pick_type', broken):
            body = client.post('/route', json={'message': 'توقفت إعانة ولدي', 'history': []}).json()
        self.assertEqual(body['service_id'], HRSD)
        self.assertIsNone(body['complaint_type'])


if __name__ == '__main__':
    unittest.main()
