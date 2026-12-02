"""Government bodies Wajhah does not guide through yet (referrals.json), each with its official complaint channel and
a quote from its own site. When a complaint is outside every covered service, routing may name one of these so the
person is not left with «not covered» alone; it can never name a body that is not on this list."""
import json
from pathlib import Path
import re

_ID = re.compile(r'^ref\.[a-z_]{2,40}$')


def load(path=Path(__file__).with_name('referrals.json')):
    data = json.loads(path.read_text(encoding='utf-8'))
    found = {}
    for item in data['referrals']:
        if not _ID.match(item.get('id', '')) or item['id'] in found:
            raise ValueError('referrals.json: a bad or repeated id')
        for key in ('authority_ar', 'authority_en', 'channel_ar', 'channel_en', 'url', 'read_on', 'quote'):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f'referrals.json: {item["id"]} has no {key}')
        if not re.match(r'^https://[a-z0-9.-]+\.(gov\.sa|sa)(/|$)', item['url']):
            raise ValueError(f'referrals.json: {item["id"]} is not an official .sa source')
        found[item['id']] = item
    return found


REFERRALS = load()


def for_prompt():
    """The model's view: id, body, and what the body says it takes (its own words)."""
    return [{'id': item['id'], 'authority': item['authority_ar'], 'takes': item['quote'][:300], 'channel': item['channel_ar']}
            for item in REFERRALS.values()]


def public(referral_id, language='ar'):
    item = REFERRALS.get(referral_id or '')
    if not item:
        return None
    suffix = 'en' if language == 'en' else 'ar'
    return {'authority': item[f'authority_{suffix}'], 'channel': item[f'channel_{suffix}'], 'url': item['url']}
