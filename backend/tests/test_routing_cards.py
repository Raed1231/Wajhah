"""The routing model's cards: every fact comes from the authority's own site, with its source."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kb_routing as kb  # noqa: E402
import official_types  # noqa: E402

MAPS = sorted(official_types.MAPS_DIR.glob('svc.*.json'))


class SourcedMaps(unittest.TestCase):
    def test_every_map_names_its_official_sources(self):
        self.assertGreaterEqual(len(MAPS), 6)
        for path in MAPS:
            data = json.loads(path.read_text(encoding='utf-8'))
            with self.subTest(map=path.name):
                self.assertTrue(data.get('official_scope', '').strip(), 'a map without the authority\'s own scope')
                self.assertTrue(data.get('sources'), 'a map without sources')
                for source in data['sources']:
                    self.assertRegex(source.get('url', ''), r'^https://[a-z0-9.-]+\.(gov\.sa|sa)(/|$)')
                    self.assertRegex(source.get('read_on', ''), r'^\d{4}-\d{2}-\d{2}$')
                    self.assertTrue(source.get('quote', '').strip())

    def test_every_covered_service_has_a_sourced_card(self):
        cards = {card['service_id']: card for card in kb.ROUTING_CARDS}
        for service_id in cards:
            with self.subTest(service=service_id):
                self.assertTrue((official_types.MAPS_DIR / f'{service_id}.json').exists())
                self.assertEqual(cards[service_id]['scope_evidence_id'], f'oscope.{service_id}')
                self.assertIn(f'oscope.{service_id}', kb.evidence_ids_for(service_id))


class WhatTheModelSees(unittest.TestCase):
    def test_the_old_research_limits_are_not_in_the_prompt(self):
        import main
        # Their narrower wording made the model refuse complaints the authority's own form takes (2 Dec 2026).
        for marker in ('routing_readiness', 'limitations', 'coverage_status', 'لا يثبت الملف'):
            self.assertNotIn(marker, main.SYSTEM_INSTRUCTION)
        # Cards + other bodies; the old prompt was about 61,000 characters.
        self.assertLess(len(main.SYSTEM_INSTRUCTION), 45000)

    def test_cards_carry_the_authoritys_words_and_boundaries(self):
        cards = {card['service_id']: card for card in kb.ROUTING_CARDS}
        self.assertIn('كافة قطاعات الوزارة', cards['svc.education.complaint']['official_scope'])
        self.assertIn('مدرستي', ' '.join(cards['svc.education.complaint']['not_here']))
        self.assertIn('النزاهة', cards['svc.investment.integrity']['official_scope'])
        self.assertIn('Invest Saudi', ' '.join(cards['svc.investment.integrity']['not_here']))
        self.assertIn('صحتي', cards['svc.health.technical_access']['official_scope'])
        # The media authority's own law: digital content and advertising are its remit.
        self.assertTrue(any('المحتوى الرقمي' in quote for quote in cards['svc.media.report']['legal_mandate']))
        types = {item['name'] for group in cards['svc.health.technical_access']['form_types'] for item in group['types']}
        self.assertIn('سوء في التعامل مع المريض', types)
        self.assertTrue(all(re.match(r'^otype\.svc\.', item['id']) for card in cards.values()
                            for group in card.get('form_types', []) for item in group['types']))


if __name__ == '__main__':
    unittest.main()
