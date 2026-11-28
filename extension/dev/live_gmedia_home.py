"""Live check, part 1: the unpacked extension + the dev backend (real model) on the real e.gmedia.gov.sa home page.

Read and navigate only. The one click is the «البلاغ الاعلامى» filter chip on the home page (it filters the
service cards, it is not a form field). Nothing is typed into the site, «تقديم طلب» is never pressed (it leads
to sign-in), and nothing is shared with the knowledge base (shareStructure stays off).

    backend/.venv/bin/python extension/dev/live_gmedia_home.py [out_dir]

Needs the dev backend on http://localhost:8000 with the real model key in backend/.env.

Result on 28 Nov 2026: e.gmedia.gov.sa answers this automated Chromium with "Web Page Blocked!" (its firewall).
The extension read the block page and the model said the page is blocked, not a form. Getting past the block
would be bot-detection evasion, so this check is done by the owner in his own Chrome instead.
"""
import json
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
EXT = HERE.parent
HOME = 'https://e.gmedia.gov.sa/'
COMPLAINT = 'حساب في تويتر ينشر أخبار كاذبة ومحتوى مسيء عن جهة حكومية بدون ترخيص إعلامي، وأبي أبلغ عنه.'
FORBIDDEN = ('تقديم الطلب', 'حفظ', 'إرسال', 'دخول', 'نفاذ')
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='wajhah-live-'))
results = []


def check(name, condition, detail=''):
    results.append((name, bool(condition), detail))
    print(('PASS ' if condition else 'FAIL ') + name + (f'  [{detail}]' if detail else ''), flush=True)


def outlined(page):
    """Texts of the elements the extension outlined on the page."""
    return page.evaluate("""() => [...document.querySelectorAll('*')]
        .filter(e => (e.style.outline || '').includes('solid'))
        .map(e => (e.innerText || e.value || '').trim().replace(/\\s+/g, ' ').slice(0, 80))""")


def main():
    urllib.request.urlopen('http://localhost:8000/health', timeout=5)
    work = Path(tempfile.mkdtemp())
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            str(work / 'profile'), headless=False, locale='ar-SA',
            args=['--headless=new', f'--disable-extensions-except={EXT}', f'--load-extension={EXT}', '--no-sandbox'])
        worker = context.service_workers[0] if context.service_workers else context.wait_for_event('serviceworker')
        ext_id = worker.url.split('/')[2]
        site = context.new_page()
        site.set_viewport_size({'width': 1280, 'height': 900})
        site.goto(HOME, wait_until='networkidle', timeout=60000)
        site.wait_for_timeout(2000)
        tab_id = worker.evaluate("async () => (await chrome.tabs.query({url: 'https://e.gmedia.gov.sa/*'}))[0].id")
        worker.evaluate("async () => { await chrome.storage.local.set({ autoFollow: true, shareStructure: false }); }")

        panel = context.new_page()
        calls = []
        panel.on('response', lambda r: calls.append(r) if r.url.endswith('/page-guide') else None)
        panel.set_viewport_size({'width': 420, 'height': 900})
        panel.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={tab_id}')
        panel.click('#consentYes')
        panel.click('summary:has-text("إعدادات")')
        panel.fill('#backend', 'http://localhost:8000')
        panel.dispatch_event('#backend', 'change')
        panel.fill('#complaint', COMPLAINT)

        def settle(count, timeout=60):
            end = time.time() + timeout
            while time.time() < end:
                if len(calls) >= count and panel.query_selector('.verdict') and not panel.query_selector('.busy'):
                    break
                panel.wait_for_timeout(300)
            panel.wait_for_timeout(1500)

        def record(i, name):
            body = json.loads(calls[i].request.post_data)
            answer = calls[i].json()
            (OUT / f'{name}-request.json').write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding='utf-8')
            (OUT / f'{name}-answer.json').write_text(json.dumps(answer, ensure_ascii=False, indent=2), encoding='utf-8')
            panel.screenshot(path=str(OUT / f'{name}-panel.png'), full_page=True)
            site.screenshot(path=str(OUT / f'{name}-site.png'))
            return body, answer

        panel.click('#analyze')
        settle(1)
        check('home: one analysis', len(calls) == 1 and calls[0].status == 200, str([c.status for c in calls]))
        body, answer = record(0, '1-home')
        buttons = [b['text'] for b in body['page']['buttons']]
        print('home buttons (first 40):', buttons[:40])
        print('home answer:', json.dumps({k: answer.get(k) for k in ('page_type', 'highlight', 'next_step')}, ensure_ascii=False))
        print('verdict:', panel.inner_text('.verdict'), '| next:', panel.inner_text('.next'))
        check('home: not the form, on the way', answer.get('page_type') == 'NAVIGATION', answer.get('page_type'))
        marked = outlined(site)
        print('outlined on the page:', marked)
        check('home: something is pointed out on the page', bool(marked))
        check('home: no complaint text or typed value in the request', COMPLAINT not in json.dumps(body['page'], ensure_ascii=False))

        chip = site.locator('text=/البلاغ الإعلام[يى]/').first
        chip_text = chip.inner_text().strip() if chip.count() else ''
        check('home: the «البلاغ الاعلامى» filter is on the page', bool(chip_text), chip_text)
        if not chip_text or any(word in chip_text for word in FORBIDDEN):
            raise SystemExit('stopping: the filter was not found or looks like a submit control')
        chip.click()  # the only click: a filter chip on the home page
        settle(2)
        check('after the filter: re-read on its own (auto-follow)', len(calls) == 2, str(len(calls)))
        if len(calls) >= 2:
            body2, answer2 = record(1, '2-filtered')
            buttons2 = [b['text'] for b in body2['page']['buttons']]
            chosen = [t for t in buttons2 if t.endswith('— المختار')]
            print('filtered buttons (first 40):', buttons2[:40])
            print('filtered answer:', json.dumps({k: answer2.get(k) for k in ('page_type', 'highlight', 'next_step')}, ensure_ascii=False))
            print('verdict:', panel.inner_text('.verdict'), '| next:', panel.inner_text('.next'))
            check('after the filter: the chosen chip is marked «— المختار»', any('البلاغ' in t for t in chosen), str(chosen))
            marked2 = outlined(site)
            print('outlined on the page:', marked2)
            check('after the filter: the pointer is on «تقديم طلب» of the media report card',
                  'بلاغ' in (answer2.get('highlight') or '') and 'تقديم طلب' in (answer2.get('highlight') or ''), answer2.get('highlight'))
            check('after the filter: that button is outlined on the page', any('تقديم طلب' in m for m in marked2), str(marked2))
            check('after the filter: the highlight is not the chosen chip itself', 'المختار' not in (answer2.get('highlight') or ''))
            next_text = answer2.get('next_step') or ''
            check('after the filter: the next step does not tell to submit or save', not any(w in next_text for w in ('تقديم الطلب', 'حفظ', 'إرسال')), next_text)
        print('saved to', OUT)
        context.close()
    failed = [r for r in results if not r[1]]
    print(f'{len(results) - len(failed)}/{len(results)} passed')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
