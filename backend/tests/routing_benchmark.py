"""Opt-in live routing accuracy benchmark: sends the synthetic complaints in routing_cases.json to the local /route
and scores each answer against what is right. Real model calls; nothing personal is sent.

    .venv/bin/python tests/routing_benchmark.py --run-live --label before --samples 2
"""
import argparse
from collections import Counter, defaultdict
import json
import sys
from pathlib import Path
import time
from urllib.parse import urlsplit

import httpx

CASES = Path(__file__).with_name('routing_cases.json')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from referrals import REFERRALS  # noqa: E402


def outcome(result):
    if result.get('status') == 'MATCHED':
        return result.get('service_id') or 'MATCHED?'
    return result.get('status') or 'ERROR'


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--run-live', action='store_true', help='Explicitly permit real model calls through the local API')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--samples', type=int, choices=(1, 2, 3), default=1)
    parser.add_argument('--label', default='current')
    parser.add_argument('--only', default='', help='Run only case ids starting with this')
    parser.add_argument('--hidden', action='store_true', help='Use the hidden set (final check only, never for tuning)')
    parser.add_argument('--pause', type=float, default=6, help="Seconds between requests (the model provider's per-minute limit)")
    args = parser.parse_args()
    if not args.run_live:
        parser.error('No requests sent. Pass --run-live to permit real provider usage.')
    url = urlsplit(args.base_url)
    if url.scheme != 'http' or url.hostname not in {'127.0.0.1', 'localhost', '::1'} or url.username or url.password:
        parser.error('Use a local HTTP API URL without credentials.')
    source = CASES.with_name('routing_cases_hidden.json') if args.hidden else CASES
    cases = [case for case in json.loads(source.read_text(encoding='utf-8'))['cases'] if case['id'].startswith(args.only)]
    output = Path(__file__).parent / 'reports' / f'routing-{args.label}.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    with httpx.Client(base_url=args.base_url, timeout=90) as client:
        for sample in range(1, args.samples + 1):
            for case in cases:
                started = time.perf_counter()
                payload = {}
                try:
                    for wait in (0, 30, 60):  # the provider's per-minute limit is not a routing answer: wait and ask again
                        time.sleep(wait or args.pause)
                        response = client.post('/route', json={'message': case['message'], 'history': []})
                        if response.status_code != 429:
                            break
                    payload = response.json()
                    got = outcome(payload) if response.status_code == 200 else f'HTTP_{response.status_code}'
                    reason = payload.get('reason') or payload.get('question') or ''
                except (httpx.HTTPError, ValueError) as error:
                    got, reason = type(error).__name__, ''
                referral = (payload.get('referral') or {}).get('authority') if isinstance(payload, dict) else None
                ref_id = next((key for key, item in REFERRALS.items() if item['authority_ar'] == referral), None)
                row = {'id': case['id'], 'group': case['group'], 'sample': sample, 'got': got, 'referral': ref_id,
                       'ref_ok': (ref_id in case['referral']) if 'referral' in case else None, 'ok': got in case['accept'],
                       'best': got == case['accept'][0], 'seconds': round(time.perf_counter() - started, 2), 'reason': reason[:300]}
                rows.append(row)
                print(('✔' if row['ok'] else '✘'), case['id'], '→', got, '' if row['ok'] else f"(want {case['accept']}) {reason[:140]}", flush=True)
                output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    by_group = defaultdict(Counter)
    for row in rows:
        by_group[row['group']]['n'] += 1
        by_group[row['group']]['ok'] += row['ok']
        by_group[row['group']]['best'] += row['best']
    print(f'\n== {args.label} ==')
    for group, count in sorted(by_group.items()):
        print(f"{group:8} right {count['ok']}/{count['n']}  best {count['best']}/{count['n']}")
    referred = [row for row in rows if row['ref_ok'] is not None]
    if referred:
        print(f"referral right {sum(row['ref_ok'] for row in referred)}/{len(referred)}")
    total = sum(row['ok'] for row in rows)
    print(f'all      right {total}/{len(rows)}  → {output}')


if __name__ == '__main__':
    main()
