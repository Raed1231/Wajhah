"""Real Wajhah front end + the real, unpatched extension manifest in a real Chromium.

Serves frontend/dist on localhost:5173 and fakes only the /api calls, then checks the
"open with the extension assistant" button end to end.

    (cd frontend && npm run build) && python extension/dev/e2e_site_button.py
"""
import http.server
import json
import shutil
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
EXT = HERE.parent
DIST = EXT.parent / 'frontend' / 'dist'
failures = []
COMPLAINT = 'المدرسة رفعت الرسوم الدراسية دون توضيح وأبي أعرف وين أقدّم شكوى.'


def check(name, condition, detail=''):
    print(('PASS ' if condition else 'FAIL ') + name + (f'  [{detail}]' if detail and not condition else ''))
    if not condition:
        failures.append(name)


def serve():
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(DIST), **k)

        def log_message(self, *a):
            pass
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    server = socketserver.ThreadingTCPServer(('127.0.0.1', 5173), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def matched(url):
    return {'status': 'MATCHED', 'service_id': 'school.complaint', 'service_name': 'شكوى على مدرسة أهلية', 'authority': 'وزارة التعليم',
            'official_url': url, 'link_verification': 'VERIFIED', 'reason': 'الشكوى تخص رسوم مدرسة.',
            'conversation': {'token': 'abc.def', 'turn_count': 1}}


def fake_api(page, official_url):
    page.route('**/api/health', lambda r: r.fulfill(json={'status': 'ok'}))
    page.route('**/api/route', lambda r: r.fulfill(json=matched(official_url)))


def ask(page):
    page.goto('http://127.0.0.1:5173/')  # the address START_HERE.md and Vite use
    page.fill('textarea', COMPLAINT)
    page.keyboard.press('Control+Enter')
    if not page.query_selector('.official-button'):
        page.click('button[type=submit]')
    page.wait_for_selector('.official-button', timeout=10000)


def main():
    server = serve()
    work = Path(tempfile.mkdtemp())
    try:
        shutil.copytree(EXT, work / 'ext', ignore=shutil.ignore_patterns('dev'))
        with sync_playwright() as p:
            # 1) without the extension there is no assistant button
            browser = p.chromium.launch(args=['--no-sandbox'])
            plain = browser.new_page()
            fake_api(plain, 'https://tawasul.moe.gov.sa/')
            ask(plain)
            plain.wait_for_timeout(800)
            check('no extension: only the normal official link', plain.query_selector('.assist-button') is None)
            browser.close()

            # 2) with the extension
            context = p.chromium.launch_persistent_context(
                str(work / 'profile'), headless=False,
                args=['--headless=new', f'--disable-extensions-except={work / "ext"}', f'--load-extension={work / "ext"}', '--no-sandbox'])
            worker = context.service_workers[0] if context.service_workers else context.wait_for_event('serviceworker')

            other = context.new_page()
            fake_api(other, 'https://other.gov.sa/complaint')
            ask(other)
            other.wait_for_timeout(1000)
            check('extension present but host not supported: no assistant button', other.query_selector('.assist-button') is None)
            other.close()

            # Every covered authority's form page gets the button, not only Tawasul.
            for url in ['https://937.moh.gov.sa/tickets/create', 'https://selfservice.hrsd.gov.sa/complaints', 'https://misa.gov.sa/ar/complaints/', 'https://investsaudi.sa/contact-us', 'https://e.gmedia.gov.sa/request?serviceId=4c96e290-16a1-498b-877f-4fb70099f139']:
                covered = context.new_page()
                fake_api(covered, url)
                ask(covered)
                try:
                    covered.wait_for_selector('.assist-button', timeout=8000)
                    check(f'assistant button for {url.split("/")[2]}', True)
                except Exception:
                    check(f'assistant button for {url.split("/")[2]}', False)
                covered.close()

            # The sandbox has no route to the real portal; answer it locally so the tab can load.
            context.route('https://tawasul.moe.gov.sa/**', lambda r: r.fulfill(content_type='text/html; charset=utf-8', body='<h1>تواصل (نسخة اختبار محلية)</h1>'))
            site = context.new_page()
            fake_api(site, 'https://tawasul.moe.gov.sa/')
            ask(site)
            site.wait_for_selector('.assist-button', timeout=8000)
            check('extension present and host supported: assistant button appears', True)
            check('normal official link is still there', site.get_attribute('.official-button', 'href') == 'https://tawasul.moe.gov.sa/')
            # After an update or reload the extension puts its script back into the site tabs already open
            # (30 Nov: the open site got no answer and hid the assistant button).
            count_ready = """async () => { let n = 0; const on = (e) => { if (e.data && e.data.source === 'wajhah-extension' && e.data.type === 'ready') n += 1; };
                window.addEventListener('message', on); window.postMessage({ source: 'wajhah-page', type: 'ping' }, location.origin);
                await new Promise((r) => setTimeout(r, 800)); window.removeEventListener('message', on); return n; }"""
            alone = site.evaluate(count_ready)
            site_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:5173/*'}))[0].id")
            try:
                # A live copy is not doubled (two copies opened the authority's site twice on one press).
                worker.evaluate('reattach()')
                site.wait_for_timeout(1000)
                live = site.evaluate(count_ready)
                # A copy cut off from the extension (as after an update) is replaced.
                worker.evaluate("async (id) => { await chrome.scripting.executeScript({ target: { tabId: id }, func: () => { window.__wajhahBridge.alive = () => false; } }); }", site_tab)
                worker.evaluate('reattach()')
                site.wait_for_timeout(1000)
                again = site.evaluate(count_ready)
            except Exception as error:
                live, again = 0, repr(error)[:120]
            check('after an update the extension reattaches to the open site tab, and never doubles a live copy', alone == 1 and live == 1 and again == 2, f'{alone}, {live}, then {again}')
            # The pretend cut-off copy above still answers; a fresh page has the one real copy again.
            site.reload()
            ask(site)
            site.wait_for_selector('.assist-button', timeout=8000)
            site.screenshot(path=str(Path(tempfile.gettempdir()) / 'site-button.png'), full_page=True)

            before = len(context.pages)
            site.click('.assist-button')
            for _ in range(40):  # up to 8 s: wait for the tab, not a fixed time
                if len(context.pages) > before:
                    break
                site.wait_for_timeout(200)
            site.wait_for_timeout(500)
            tabs = [pg.url for pg in context.pages]
            check('click opened the portal in a new tab', len(context.pages) == before + 1 and any(u.startswith('https://tawasul.moe.gov.sa') for u in tabs), str(tabs))
            stored = worker.evaluate("async () => ({ s: (await chrome.storage.session.get('handoff')).handoff, l: (await chrome.storage.local.get('complaint')).complaint })")
            got = (stored['s'] or {}).get('complaint') or stored['l']
            check('the complaint typed in Wajhah reached the extension', got == COMPLAINT, str(stored))
            service = worker.evaluate("async () => ({ s: (await chrome.storage.session.get('handoff')).handoff, t: (await chrome.storage.local.get('target')).target })")
            got_service = ((service['s'] or {}).get('serviceId')) or ((service['t'] or {}).get('serviceId'))
            check('the matched service id travelled with the hand-off', got_service == 'school.complaint', str(service))
            # A panel opened fresh must show the hand-off text, not an older saved complaint.
            ext_id = worker.url.split('/')[2]
            worker.evaluate("chrome.storage.local.set({ complaint: 'شكوى قديمة محفوظة', consent: 3 })")
            panel = context.new_page()
            # Hand this page its own pending hand-off, so the side panel already open cannot take it first.
            fake_handoff = json.dumps({'handoff': {'complaint': COMPLAINT, 'serviceName': 'خدمة'}}, ensure_ascii=False)
            panel.add_init_script(
                "(() => { const get = chrome.storage.session.get.bind(chrome.storage.session);"
                f" const pending = {fake_handoff}; pending.handoff.at = Date.now();"
                " chrome.storage.session.get = async (key) => key === 'handoff' ? pending : get(key);"
                " chrome.storage.session.remove = async () => {}; })()")
            panel.goto(f'chrome-extension://{ext_id}/sidepanel.html')
            panel.wait_for_timeout(800)
            shown = panel.input_value('#complaint')
            check('a fresh panel shows the hand-off complaint, not the old saved one', shown == COMPLAINT, shown)
            panel.close()
            text = site.inner_text('.result-card')
            print('INFO message under the button:', [t for t in ('فُتح موقع الجهة', 'لم تستجب') if t in text] or 'none (panel opened by itself)')
            context.close()
    finally:
        server.shutdown()
        shutil.rmtree(work, ignore_errors=True)
    print('\nFAILED: ' + ', '.join(failures) if failures else '\nALL CHECKS PASSED')
    sys.exit(1 if failures else 0)


main()
