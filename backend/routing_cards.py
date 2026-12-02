"""The routing model's view of each covered service: a short card built from what the authority itself says.

Each card holds the service's official scope (read on the authority's own site, authority_maps/<service>.json), what
the authority says is not handled there, the types on its own form, and the evidence ids the model may cite. The
research knowledge base (wajhah_routing_kb.json) still decides which services, channels and links exist; its long
research notes are not shown to the model, because their older, narrower wording made it refuse complaints the
authority's own form plainly takes (education, 2 Dec 2026: 4/32 and 17/32 right)."""
import json

import official_types


CARD_TYPE_LIMIT = 80


def scope_id(service_id):
    """The evidence id for a service's official scope statement."""
    return f'oscope.{service_id}'


def _map(service_id):
    path = official_types.MAPS_DIR / f'{service_id}.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and data.get('service_id') == service_id else {}


def build(services, authorities, scenarios, official):
    """Cards for the services that pass validation, in the KB's order."""
    cards = []
    for service in services:
        data = _map(service['id'])
        authority = authorities.get(service.get('authority_id'), {})
        groups = {}
        for type_id, item in official.items():
            if item['service_id'] == service['id']:
                entry = {'id': type_id, 'name': item['name']}
                if item.get('about'):
                    entry['about'] = item['about'][:220]
                groups.setdefault(item['group'], []).append(entry)
        card = {
            'service_id': service['id'],
            'authority': authority.get('name_ar', ''),
            'service': (service.get('name_ar') or '').split(' / ')[0],
            'official_scope': data.get('official_scope') or service.get('scope_description') or '',
            'scope_evidence_id': scope_id(service['id']) if data.get('official_scope') else None,
        }
        if data.get('not_here'):
            card['not_here'] = data['not_here']
        legal = data.get('legal_basis') or {}
        if legal.get('quotes'):
            # The authority's mandate in its own law (laws.boe.gov.sa), quoted.
            card['legal_mandate'] = [quote[:240] for quote in legal['quotes'][:4]]
        if sum(len(items) for items in groups.values()) > CARD_TYPE_LIMIT:
            # Too many to show in every request (HRSD: 477): the card names the form's areas, and the type is picked
            # in a second, small step within this service only (type_picker.py).
            card['form_areas'] = list(groups)
        elif groups:
            card['form_types'] = [{'group': name, 'types': items} for name, items in groups.items()]
        documented = [{'id': scenario['id'], 'about': scenario.get('description', '')[:200]}
                      for scenario in scenarios.values() if scenario.get('service_id') == service['id']]
        if documented:
            card['documented_scenarios'] = documented
        cards.append({key: value for key, value in card.items() if value is not None})
    return cards
