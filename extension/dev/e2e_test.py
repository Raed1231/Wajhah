"""End-to-end check of the extension in a real Chromium.

Runs the real API (with a stand-in for Gemini) and a mock portal page, loads
the unpacked extension, and drives the side panel the way a user would.

    python extension/dev/e2e_test.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
EXT = HERE.parent
ROOT = EXT.parent
MOCK = 'http://127.0.0.1:8765/mock-tawasul.html'
WAJHAH = 'http://localhost:8765/mock-wajhah.html'
BRIDGE_JS = (EXT.parent / 'frontend' / 'src' / 'extension-bridge.js').read_text(encoding='utf-8')
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir())
failures = []


def check(name, condition, detail=''):
    print(('PASS ' if condition else 'FAIL ') + name + (f'  [{detail}]' if detail and not condition else ''))
    if not condition:
        failures.append(name)


def wait_http(url, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError('server did not start: ' + url)


def patched_extension(directory):
    shutil.copytree(EXT, directory, ignore=shutil.ignore_patterns('dev'))
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    manifest['host_permissions'].append('http://127.0.0.1:8765/*')
    manifest['content_scripts'][0]['matches'].append('http://127.0.0.1:8765/*')
    # localhost and 127.0.0.1 are different origins: the first plays the Wajhah site, the second the portal.
    manifest['host_permissions'].append('http://localhost:8765/*')
    manifest['content_scripts'][1]['matches'].append('http://localhost:8765/*')
    (directory / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')


OBS_DB = Path(tempfile.mkdtemp()) / 'observations.sqlite3'


def main():
    os.environ['WAJHAH_OBSERVATIONS_DB'] = str(OBS_DB)  # the stub server keeps its knowledge here
    server = subprocess.Popen([sys.executable, str(HERE / 'stub_server.py')], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    work = Path(tempfile.mkdtemp())
    try:
        wait_http('http://127.0.0.1:8000/health')
        wait_http(MOCK)
        patched_extension(work / 'ext')
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                str(work / 'profile'), headless=False,
                args=['--headless=new', f'--disable-extensions-except={work / "ext"}', f'--load-extension={work / "ext"}', '--no-sandbox'])
            worker = context.service_workers[0] if context.service_workers else context.wait_for_event('serviceworker')
            ext_id = worker.url.split('/')[2]

            portal = context.new_page()
            portal.goto(MOCK)
            portal.wait_for_timeout(500)
            tab_id = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/*'}))[0].id")

            # --- content script: what does it read from the page? ---------------------------------
            portal.fill('#ctl00_name', 'اسم كتبه المستخدم')
            reply = worker.evaluate("async (id) => await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})", tab_id)
            snap = reply['snapshot']
            (OUT / 'snapshot.json').write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding='utf-8')
            fields = {f['label']: f for f in snap['fields']}
            check('snapshot has the visible fields', len(snap['fields']) == 10, str(len(snap['fields'])) + ' ' + str(list(fields)))
            check('label from <label for>', 'عنوان الشكوى' in fields and fields['عنوان الشكوى']['max_length'] == 60)
            check('required star detected and stripped', fields.get('الاسم الكامل', {}).get('required') is True)
            check('optional field stays optional', fields.get('البريد الإلكتروني', {}).get('required') is False)
            check('select options read', fields.get('الجهة المستقبلة', {}).get('options', [])[:2] == ['-- اختر --', 'إدارة تعليم الرياض'])
            check('radio group is one field with legend', fields.get('نوع مقدم الطلب', {}).get('options') == ['ولي أمر', 'طالب', 'أخرى'])
            check('hidden input is skipped', 'SECRET_VIEWSTATE' not in json.dumps(snap, ensure_ascii=False))
            check('typed value is never in the snapshot', 'اسم كتبه المستخدم' not in json.dumps(snap, ensure_ascii=False))
            check('filled flag reflects typed value', fields['الاسم الكامل']['filled'] is True and fields['رقم الجوال']['filled'] is False)
            check('hidden file input is still reported', fields.get('المرفقات (اختياري)', {}).get('kind') == 'file')
            check('buttons and alert read', [b['text'] for b in snap['buttons']] == ['تقديم التذكرة', 'إلغاء'] and snap['messages'])
            portal.fill('#ctl00_name', '')

            # --- side panel against the real API ---------------------------------------------------
            panel = context.new_page()
            requests = []
            panel.on('request', lambda r: requests.append(r) if r.url.endswith('/page-guide') else None)
            panel.set_viewport_size({'width': 420, 'height': 900})
            panel.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={tab_id}&allowAny=1')
            # --- consent comes first; nothing is read or sent before it ------------------------------
            check('consent screen is shown first and hides the tool', panel.is_visible('#consent') and not panel.is_visible('#analyze'))
            check('consent says names cannot be hidden', 'لا يمكن حجب الأسماء' in panel.inner_text('#consent'))
            check('no request before consent', len(requests) == 0)
            check('sharing the page shape is a separate, unticked choice', panel.is_visible('#consentShare') and not panel.is_checked('#consentShare'))
            panel.click('#consentYes')
            check('after consent the tool is shown', panel.is_visible('#analyze') and not panel.is_visible('#consent'))
            panel.click('summary:has-text("إعدادات")')
            panel.fill('#backend', 'http://localhost:8000')
            panel.dispatch_event('#backend', 'change')
            panel.click('summary:has-text("إعدادات")')  # the settings sheet closes again
            panel.fill('#complaint', 'المدرسة رفعت الرسوم الدراسية دون توضيح للأهالي وأبي أعرف وين أقدّم شكوى.')
            panel.click('#analyze')
            panel.wait_for_selector('.card', state='attached', timeout=30000)
            cards = {c.query_selector('.label').inner_text(): c for c in panel.query_selector_all('.card')}
            badge = lambda label: cards[label].query_selector('.badge').inner_text()
            value = lambda label: (cards[label].query_selector('.value').inner_text() if cards[label].query_selector('.value') else '')
            check('one card per field', len(cards) == 10, str(len(cards)))
            check('what the page itself says is shown, with one press to ask what to do', panel.is_visible('.site-says') and panel.query_selector('.site-says button') is not None, panel.inner_text('#result')[:200])
            check('mobile field is "do it yourself" with no invented number', badge('رقم الجوال') == 'بنفسك' and value('رقم الجوال') == '')
            check('email field is not invented either', badge('البريد الإلكتروني') == 'بنفسك' and value('البريد الإلكتروني') == '')
            check('select suggestion comes from the real options', value('الجهة المستقبلة') == 'إدارة تعليم الرياض')
            check('file field is attach, never filled', badge('المرفقات (اختياري)') == 'أرفق' and value('المرفقات (اختياري)') == '')
            check('password field is user only', badge('كلمة المرور') == 'بنفسك')
            check('title fits maxlength 60', 0 < len(value('عنوان الشكوى')) <= 60, str(len(value('عنوان الشكوى'))))
            check('next step asks to fill the required fields first, not to submit', 'الحقول الإلزامية' in panel.inner_text('.next') and 'تقديم التذكرة' not in panel.inner_text('.next'))
            body = requests[0].post_data
            check('request carries structure only', 'SECRET_VIEWSTATE' not in body and '"value"' not in body)
            check('without the sharing opt-in nothing is offered for keeping', '"share"' not in body and '"contributor"' not in body)
            sent = json.loads(body)
            check('ids and phones in page text are masked before sending', '1234567890' not in body and '١٠٢٣٤٥٦٧٨٩٠' not in body and '0501234567' not in body and '[محجوب]' in body)
            check('the panel shows what was sent', '[محجوب]' in panel.inner_text('#sent') or panel.eval_on_selector('#sent', 'e => e.textContent').count('[محجوب]') > 0)
            check('sent url has no query or fragment', sent['page']['url'] == MOCK)
            panel.screenshot(path=str(OUT / 'sidepanel.png'), full_page=True)

            # --- act on the page from the panel («الخانات» tab) -------------------------------------
            panel.click('#tabbar [data-pane="Fields"]')
            card_of = lambda label: next(c for c in panel.query_selector_all('.card') if c.query_selector('.label').inner_text() == label)
            card_of('تفاصيل الشكوى').query_selector('text=عبّئ في الصفحة').click()
            panel.wait_for_timeout(400)
            check('fill writes into the real page field', 'المدرسة رفعت الرسوم' in portal.input_value('#ctl00_details'))
            card_of('الجهة المستقبلة').query_selector('text=عبّئ في الصفحة').click()
            panel.wait_for_timeout(400)
            check('fill selects the list option', portal.eval_on_selector('#ctl00_authority', 'e => e.options[e.selectedIndex].text') == 'إدارة تعليم الرياض')
            check('nothing was submitted for the user', portal.inner_text('#submitted') == '')
            panel.click('#tabbar [data-pane="Now"]')

            # --- fill all: one click, and never over the user's own text ---------------------------
            # Emptied by hand, not by a reload: the browser restores form values on reload.
            portal.fill('#ctl00_details', '')
            portal.evaluate("() => { const s = document.getElementById('ctl00_authority'); s.selectedIndex = 0; s.dispatchEvent(new Event('change', { bubbles: true })); }")
            portal.fill('#ctl00_subject', 'عنوان كتبته بنفسي')
            portal.wait_for_timeout(300)
            panel.click('#analyze')
            panel.wait_for_timeout(300)
            for _ in range(100):  # the reading has ended when the button is usable again
                if panel.is_enabled('#analyze'):
                    break
                panel.wait_for_timeout(200)
            panel.wait_for_selector('.fill-all', timeout=30000)
            offered = panel.inner_text('.pick-list')
            check('the fill list offers only what is still empty, each value shown before it is written', 'عبّيها في الصفحة (2)' in panel.inner_text('.fill-all')
                  and 'عنوان الشكوى' not in offered and 'المدرسة رفعت الرسوم' in offered, panel.inner_text('.fill-all') + ' | ' + offered)
            panel.click('.fill-all')
            for _ in range(40):  # extension pages forbid eval, so poll instead of wait_for_function
                if len(panel.query_selector_all('.filled-mark')) >= 2 and 'راجع' in panel.inner_text('#status'):
                    break
                panel.wait_for_timeout(200)
            check('fill all writes the details', 'المدرسة رفعت الرسوم' in portal.input_value('#ctl00_details'))
            check('fill all picks the list option', portal.eval_on_selector('#ctl00_authority', 'e => e.options[e.selectedIndex].text') == 'إدارة تعليم الرياض')
            check("fill all leaves the user's own text alone", portal.input_value('#ctl00_subject') == 'عنوان كتبته بنفسي', portal.input_value('#ctl00_subject'))
            check('fill all never touches personal fields', portal.input_value('#ctl00_mobile') == '' and portal.input_value('#ctl00_email') == '' and portal.input_value('#ctl00_name') == '')
            check('filled cards are marked, the kept one is not', len(panel.query_selector_all('.filled-mark')) == 2)
            check('status asks for review', 'راجع' in panel.inner_text('#status'), panel.inner_text('#status'))
            check('nothing was submitted after fill all', portal.inner_text('#submitted') == '')

            # --- question and page-change banner --------------------------------------------------
            panel.click('#tabbar [data-pane="Ask"]')
            panel.fill('#question', 'هل لازم أعبي البريد الإلكتروني؟')
            panel.press('#question', 'Enter')
            panel.wait_for_selector('#chat .chat:not(.me):not(.wait)', timeout=30000)
            check('a question is answered in the «اسأل» conversation, which keeps it', 'اختياري' in panel.inner_text('#chat') and 'البريد' in panel.inner_text('#chat'), panel.inner_text('#chat'))
            # Coming back to a tab redraws its saved guidance; the question it answered is not added a second time.
            panel.evaluate("async () => { await tabSwitched(); }")
            panel.wait_for_timeout(500)
            check('going back to a tab does not repeat its question in the conversation', panel.inner_text('#chat').count('هل لازم أعبي البريد') == 1, panel.inner_text('#chat'))
            panel.click('#tabbar [data-pane="Now"]')
            before = len(requests)
            portal.evaluate("() => { const d = document.createElement('div'); d.textContent = 'خطوة جديدة'; document.body.append(d); }")
            panel.wait_for_timeout(2000)
            check('a small page update does not start a new analysis', len(requests) == before and not panel.is_visible('#banner'))
            panel.evaluate("async () => { await chrome.storage.local.set({ autoFollow: false }); }")
            portal.evaluate("() => { const l = document.createElement('label'); l.textContent = 'حقل أضافته الصفحة'; l.htmlFor = 'added'; const i = document.createElement('input'); i.id = 'added'; document.querySelector('form').append(l, i); }")
            panel.wait_for_selector('#banner:not([hidden])', timeout=8000)
            check('with following off, a changed page offers the re-analyse banner instead', 'تغيّرت الصفحة' in panel.inner_text('#banner') and len(requests) == before)

            # --- a page shaped like real government sites (found on a live public form) -------------
            portal.goto('http://127.0.0.1:8765/mock-zatca.html')
            portal.wait_for_timeout(500)
            reply = worker.evaluate("async (id) => await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})", tab_id)
            by_label = {f['label']: f for f in reply['snapshot']['fields']}
            check('styled dropdowns (hidden <select>) are reported', 'نوع البلاغ' in by_label and 'المدينة' in by_label and by_label['المدينة']['options'] == ['اختر', 'الرياض', 'جدة'] and any(f['label'] == 'نوع البلاغ' and f['kind'] == 'select' and len(f['options']) == 3 for f in reply['snapshot']['fields']), str([f for f in reply['snapshot']['fields'] if f['label'] == 'نوع البلاغ']))
            check('a "*" in a separate element marks the field required', by_label.get('المدينة', {}).get('required') is True and by_label.get('رقم الهوية', {}).get('required') is True and by_label.get('نوع البلاغ', {}).get('required') is True)
            check('a hidden "*" does not make a field required', by_label.get('البريد الإلكتروني', {}).get('required') is False, str(by_label.get('البريد الإلكتروني')))
            check('a field without a "*" stays optional', by_label.get('نص البلاغ', {}).get('required') is False and by_label['نص البلاغ'].get('max_length') == 500)
            check('checkbox takes its label from the text beside it', any('سياسة الخصوصية' in label for label in by_label), str(list(by_label)))
            check('site search in the header is not a form field', 'بحث' not in by_label)
            check('a hidden select with no visible widget is ignored', 'ddlHiddenElsewhere' not in str(reply['snapshot']['fields']))
            map_fields = [f for f in reply['snapshot']['fields'] if 'الخريطة' in f['label']]
            check('an embedded map is reported as one field, labelled from the text above it', len(map_fields) == 1 and map_fields[0]['kind'] == 'other' and map_fields[0]['required'] is False, str(map_fields))
            check('the map heading is reported', 'موقع البلاغ' in reply['snapshot']['headings'], str(reply['snapshot']['headings']))
            check('a map cannot be filled by the extension', worker.evaluate("async ([id, ref]) => await chrome.tabs.sendMessage(id, {type: 'wajhah:fill', ref, value: 'الرياض'})", [tab_id, map_fields[0]['ref']]) == {'ok': False, 'reason': 'not_allowed'})
            check('a second form with no required fields (survey) is left out', 'كان مفيداً' not in str(list(by_label)) and 'أخبرنا عن تجربتك' not in str(list(by_label)), str(list(by_label)))
            check('a chat-bot widget file input is not reported', not any(f['kind'] == 'file' for f in reply['snapshot']['fields']), str(reply['snapshot']['fields'])[:300])
            check('"was this page useful?" is not reported as a field', 'مفيدة' not in str(list(by_label)), str(list(by_label)))
            check('a label more than four levels above the control is still found', 'تاريخ البداية' in by_label, str(list(by_label)))
            # --- edge cases found by reading many public pages ----------------------------------------
            portal.goto('http://127.0.0.1:8765/mock-edge.html')
            portal.wait_for_timeout(500)
            reply = worker.evaluate("async (id) => await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})", tab_id)
            snap_e = reply['snapshot']
            labels_e = {f['label']: f for f in snap_e['fields']}
            check('zero-width characters are removed from labels', 'اختر الفرع' in labels_e, str(list(labels_e)))
            check('Form.io/Choices dropdown: options are read from the widget', labels_e.get('نوع المخالف', {}).get('options') == ['Establishment - منشأة', 'Individual - فرد'] and labels_e['نوع المخالف'].get('required') is True, str(labels_e.get('نوع المخالف')))
            check('Form.io helper input ("autocomplete") is not a field', 'autocomplete' not in labels_e, str(list(labels_e)))
            check('a dependent list waiting for its parent has no invented option', labels_e.get('التصنيف الرئيسي', {}).get('options') == [], str(labels_e.get('التصنيف الرئيسي')))
            check('a read-only box that already has a value is not a field', 'رقم الطلب' not in labels_e, str(list(labels_e)))
            check('an empty read-only box (date picker) is kept', 'تاريخ الموعد' in labels_e, str(list(labels_e)))
            check('a honeypot input far off the page is not reported', not any('giraffe' in f['label'] or 'honey' in f['label'] for f in snap_e['fields']), str(list(labels_e)))
            check('checkboxes under one title are one field with choices', labels_e.get('المرفقات المتوفرة', {}).get('options') == ['فاتورة', 'عقد']
                  and labels_e['المرفقات المتوفرة'].get('kind') == 'checkbox' and labels_e['المرفقات المتوفرة'].get('required') is False, str(labels_e.get('المرفقات المتوفرة')))
            check('a required group of checkboxes (Gravity Forms, misa.gov.sa) is required as a whole', labels_e.get('نوع الشكوى', {}).get('required') is True
                  and labels_e['نوع الشكوى'].get('options') == ['مخالفة الأنظمة', 'أخرى'], str(labels_e.get('نوع الشكوى')))
            check('a lone radio is labelled by its own text', 'أ' in labels_e, str(list(labels_e)))
            check('a radio option takes its text from the label next to it (no for=)', any(f['kind'] == 'radio' and f['options'] == ['ذكر', 'أنثى'] for f in snap_e['fields']), str([f for f in snap_e['fields'] if f['kind'] == 'radio']))
            check('«(مطلوب)» after a label makes the field required and is not part of the label', labels_e.get('اسم الكيان', {}).get('required') is True, str([f for f in snap_e['fields'] if 'الكيان' in f['label']]))
            check('a field marked «(اختياري)» stays optional', labels_e.get('المستندات المرجعية (اختياري)', {}).get('required') is False, str([f for f in snap_e['fields'] if 'المرجعية' in f['label']]))
            check('a star drawn by CSS (::after) makes the field required', labels_e.get('الاسم الكامل', {}).get('required') is True, str(labels_e.get('الاسم الكامل')))
            check('a "required" class on the field wrapper makes it required', labels_e.get('المدينة', {}).get('required') is True, str(labels_e.get('المدينة')))
            check('a field with no marker stays optional', labels_e.get('ملاحظات', {}).get('required') is False, str(labels_e.get('ملاحظات')))
            check('a control inside a disabled fieldset is not reported', 'حقل معطّل' not in labels_e, str(list(labels_e)))
            check('a question written in a plain span before the box becomes its label (and its * counts)', labels_e.get('اسم الجهة', {}).get('required') is True and 'المسمى الوظيفي' in labels_e, str(list(labels_e)))
            check('a custom combobox is labelled by its placeholder text', 'اختر المنطقة' in labels_e, str(list(labels_e)))
            check('a page-rating widget is not reported as a form', not any('مكتوب بشكل جيد' in k or 'تجربتك' in k for k in labels_e), str(list(labels_e)))
            check('cookie banner buttons are not listed', not any('ملفات الارتباط' in b['text'] for b in snap_e['buttons']), str(snap_e['buttons']))
            portal.goto('http://127.0.0.1:8765/mock-zatca.html')
            portal.wait_for_timeout(500)
            reply = worker.evaluate("async (id) => await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})", tab_id)
            by_label = {f['label']: f for f in reply['snapshot']['fields']}
            ref = by_label['المدينة']['ref']
            widget_fill = worker.evaluate("async ([id, ref]) => await chrome.tabs.sendMessage(id, {type: 'wajhah:fill', ref, value: 'جدة'})", [tab_id, ref])
            check('the page reader leaves custom dropdowns to the panel (which picks only through a form library it knows)', widget_fill.get('ok') is False and widget_fill.get('reason') == 'custom_widget', str(widget_fill))
            worker.evaluate("async ([id, ref]) => await chrome.tabs.sendMessage(id, {type: 'wajhah:highlight', ref})", [tab_id, ref])
            portal.wait_for_timeout(300)
            outlined = portal.evaluate("() => [...document.querySelectorAll('*')].filter(e => e.style.outline).map(e => e.className + ':' + e.tagName)")
            check('highlight outlines the visible widget, not the hidden select', outlined == ['dropdown:DIV'], str(outlined))
            portal.goto(MOCK)
            portal.wait_for_timeout(500)

            # --- navigation: a home page whose cards are plain divs ----------------------------------
            portal.goto('http://127.0.0.1:8765/mock-home.html')
            portal.wait_for_timeout(500)
            reply = worker.evaluate("async (id) => await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})", tab_id)
            texts = [t['text'] for t in reply['snapshot']['targets']]
            check('home page: card headings are reported as targets', all(name in texts for name in ('استفسار', 'اقتراح', 'شكوى', 'لقاء')), str(texts))
            check('home page: nav links are reported', 'عن تواصل' in texts and 'بحث' not in texts)
            # A lone section title is not something to press (selfservice.hrsd.gov.sa: the page title was pointed at).
            check('home page: a lone page heading is not reported as a target, card headings are', 'صوت المستفيد' not in texts and 'شكوى' in texts, str(texts))
            panel.click('#analyze')
            panel.wait_for_function("document.querySelector('#result').textContent.includes('الخطوة الجاية')")
            panel.click('#tabbar [data-pane="Ask"]')
            panel.fill('#question', 'وين ألقى الشكوى؟')
            panel.press('#question', 'Enter')
            panel.wait_for_selector('#chat .chat:not(.me):not(.wait)', timeout=30000)
            panel.click('#tabbar [data-pane="Now"]')
            panel.wait_for_selector('text=وينه؟ ورّني إياه', timeout=30000)
            panel.click('text=وينه؟ ورّني إياه')
            panel.wait_for_timeout(400)
            outlined = portal.evaluate("() => [...document.querySelectorAll('[data-wajhah-ref]')].filter(e => e.style.outline).map(e => e.textContent.trim().slice(0, 10))")
            check('pointing at the complaint card outlines it on the page', outlined == ['شكوى'], str(outlined))


            # --- hand-off from the Wajhah site ----------------------------------------------------
            panel.close()
            site = context.new_page()
            site.goto(WAJHAH)
            site.add_script_tag(type='module', content=BRIDGE_JS + '\nwindow.__bridge = { watchExtension, sendHandoff, canHandOff };')
            site.wait_for_function('window.__bridge')
            hosts = site.evaluate("() => new Promise((resolve) => window.__bridge.watchExtension(resolve))")
            check('extension announces itself to the Wajhah page with its hosts', '127.0.0.1' in hosts and 'tawasul.moe.gov.sa' in hosts, str(hosts))
            check('page can hand off to an announced host only', site.evaluate("(h) => [window.__bridge.canHandOff('http://127.0.0.1:8765/x', h), window.__bridge.canHandOff('https://evil.example/', h)]", hosts) == [True, False])

            refused = site.evaluate("() => window.__bridge.sendHandoff({ complaint: 'x', serviceName: 's', authority: 'a', officialUrl: 'https://evil.example/' }, { timeout: 4000 })")
            check('hand-off to a host the extension does not serve is refused', refused['ok'] is False, str(refused))
            check('refused hand-off opened nothing', not any('evil.example' in p.url for p in context.pages))

            complaint = 'المدرسة رفعت الرسوم. رقم هويتي 1234567890.'
            before = len(context.pages)
            ack = site.evaluate("(c) => window.__bridge.sendHandoff({ complaint: c, serviceName: 'شكوى مدرسة خاصة', authority: 'وزارة التعليم', officialUrl: 'http://127.0.0.1:8765/mock-tawasul.html' }, { timeout: 6000 })", complaint)
            check('hand-off is acknowledged', ack['ok'] is True, str(ack))
            print('INFO side panel opened by itself in this Chromium:', ack.get('panel'))
            site.wait_for_timeout(500)
            opened = [p for p in context.pages if p.url == MOCK and p is not portal]
            check('hand-off opened the portal in a new tab', len(context.pages) == before + 1 and len(opened) == 1, str([p.url for p in context.pages]))
            # If the side panel opened by itself it already picked the hand-off up; otherwise it is still stored.
            site.wait_for_timeout(800)
            stored = worker.evaluate("async () => (await chrome.storage.session.get('handoff')).handoff")
            applied = worker.evaluate("async () => (await chrome.storage.local.get('complaint')).complaint")
            check('hand-off reached the panel storage (stored, or already applied by the open panel)',
                  (stored and stored['serviceName'] == 'شكوى مدرسة خاصة' and stored['host'] == '127.0.0.1' and stored['complaint'] == complaint) or applied == complaint,
                  str((stored, applied)))

            # an extension page is not the Wajhah site: it must not be able to trigger a hand-off
            probe = context.new_page()
            probe.goto(f'chrome-extension://{ext_id}/sidepanel.html')
            sneaky = probe.evaluate("() => chrome.runtime.sendMessage({ type: 'wajhah:handoff', payload: { officialUrl: 'http://127.0.0.1:8765/mock-tawasul.html' } })")
            check('hand-off from a non-Wajhah sender is refused', sneaky == {'ok': False, 'reason': 'untrusted_sender'}, str(sneaky))
            probe.close()

            # the panel picks the hand-off up, pre-fills it and still waits for consent
            new_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/mock-tawasul.html'})).map(t => t.id).pop()")
            # Close the panel Chromium opened, so the controlled panel below is the only reader.
            worker.evaluate("async () => { await chrome.sidePanel.setOptions({ enabled: false }); }")
            site.wait_for_timeout(500)
            fresh = context.new_page()
            fresh_requests = []
            fresh.on('request', lambda r: fresh_requests.append(r) if r.url.endswith('/page-guide') else None)
            fresh.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={new_tab}&allowAny=1')
            fresh.evaluate("async () => { await chrome.storage.local.remove(['consent', 'complaint']); }")
            fresh.reload()
            fresh.evaluate("async () => { await chrome.storage.session.set({ handoff: { complaint: %s, serviceName: 'شكوى مدرسة خاصة', serviceId: 'svc.education.complaint', formType: { group: 'إدارة تعليم (المدارس والتعليم العام)', name: 'شكاوى الرسوم الدراسية ( تعليم خاص )' }, authority: 'وزارة التعليم', host: '127.0.0.1', at: Date.now() } }); }" % json.dumps(complaint, ensure_ascii=False))
            fresh.wait_for_timeout(500)
            check('panel shows the service from Wajhah', 'شكوى مدرسة خاصة' in fresh.inner_text('#handoff') or fresh.eval_on_selector('#handoff', 'e => e.textContent').find('شكوى مدرسة خاصة') >= 0)
            check('complaint is pre-filled from the hand-off', fresh.input_value('#complaint') == complaint)
            check('hand-off is consumed once', worker.evaluate("async () => (await chrome.storage.session.get('handoff')).handoff") is None)
            check('without consent nothing is sent after a hand-off', fresh.is_visible('#consent') and len(fresh_requests) == 0)
            fresh.click('#consentYes')
            fresh.click('#analyze')
            fresh.wait_for_selector('.card', state='attached', timeout=30000)
            check('after consent the hand-off complaint is analysed', len(fresh_requests) == 1 and 'المدرسة رفعت الرسوم' in fresh_requests[0].post_data)
            check('the id typed in the complaint text is not hidden by the extension (it is the user\'s own text)', '1234567890' in fresh_requests[0].post_data)
            sent = json.loads(fresh_requests[0].post_data)
            check('the routed service and the type to pick on its form reach the guide', sent.get('service_id') == 'svc.education.complaint'
                  and sent.get('form_type', {}).get('name') == 'شكاوى الرسوم الدراسية ( تعليم خاص )', str({k: sent.get(k) for k in ('service_id', 'form_type')}))
            # A question about this complaint, then a new complaint from Wajhah: the old questions do not carry over.
            fresh.click('#tabbar [data-pane="Ask"]')
            fresh.fill('#question', 'هل لازم أعبي البريد الإلكتروني؟')
            fresh.press('#question', 'Enter')
            fresh.wait_for_selector('#chat .chat:not(.me):not(.wait)', timeout=30000)
            asked = 'هل لازم أعبي البريد' in fresh.inner_text('#chat')
            fresh.evaluate("async () => { await chrome.storage.session.set({ handoff: { complaint: 'شكوى جديدة عن جهة ثانية', serviceName: 'خدمة ثانية', authority: 'جهة ثانية', host: '127.0.0.1', at: Date.now() } }); }")
            for _ in range(25):
                if 'هل لازم أعبي البريد' not in fresh.inner_text('#chat'):
                    break
                fresh.wait_for_timeout(200)
            check('a new complaint from Wajhah starts the «اسأل» conversation empty', asked and fresh.inner_text('#chat').strip() == '', fresh.inner_text('#chat'))
            fresh.close()

            # --- a covered authority, but not the one Wajhah routed to -----------------------------
            def target_warning(target_js):
                worker.evaluate("async () => { await chrome.storage.local.set({ target: %s }); }" % target_js)
                view = context.new_page()
                view.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={tab_id}&allowAny=1')
                view.wait_for_timeout(700)
                shown = view.is_visible('#mismatch')
                text = view.inner_text('#mismatch') if shown else ''
                view.close()
                return shown, text
            shown, text = target_warning("{ host: 'tawasul.moe.gov.sa', url: 'https://tawasul.moe.gov.sa/', authority: 'وزارة التعليم', at: Date.now() }")
            check("another authority's site is flagged", shown and 'وزارة التعليم' in text and 'افتح نموذج الجهة الصحيحة' in text, text)
            shown, _ = target_warning("{ host: '127.0.0.1', url: '', authority: 'وزارة التعليم', at: Date.now() }")
            check('the right site shows no warning', not shown)
            shown, _ = target_warning("{ host: 'tawasul.moe.gov.sa', url: '', authority: 'وزارة التعليم', at: Date.now() - 13 * 3600 * 1000 }")
            check('an old hand-off no longer warns', not shown)
            worker.evaluate("async () => { await chrome.storage.local.remove('target'); }")

            # --- a whole journey: home -> services -> complaint form, the panel following along ----
            # The model here is a scripted stand-in that answers the way a capable model should, so this
            # checks everything except the model's own judgement (that is compared separately).
            worker.evaluate("async () => { await chrome.storage.local.set({ autoFollow: true, shareStructure: true }); }")
            trip = context.new_page()
            trip.goto('http://127.0.0.1:8765/mock-journey-home.html')
            trip_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/mock-journey-home.html'}))[0].id")
            guide = context.new_page()
            trip_requests = []
            guide.on('request', lambda r: trip_requests.append(r) if r.url.endswith('/page-guide') else None)
            guide.set_viewport_size({'width': 420, 'height': 900})
            guide.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={trip_tab}&allowAny=1')
            guide.fill('#complaint', 'المدرسة الأهلية رفعت الرسوم الدراسية بدون إشعار مسبق للأهالي.')
            guide.click('#analyze')

            def verdict_on(page_type):
                for _ in range(100):
                    if guide.query_selector(f'.verdict.{page_type}'):
                        return True
                    guide.wait_for_timeout(200)
                return False

            check('home page: told it is on the way to the form', verdict_on('NAVIGATION') and 'الخدمات الإلكترونية' in guide.inner_text('.next'))
            outlined = trip.eval_on_selector('a[href="mock-journey-services.html"]', 'e => e.style.outline')
            check('home page: the link to press is pointed out without asking', 'solid' in outlined, outlined)
            trip.click('a[href="mock-journey-services.html"]')
            for _ in range(100):
                if 'تقديم شكوى' in guide.inner_text('#result'):
                    break
                guide.wait_for_timeout(200)
            check('services page: re-read on its own after the click', len(trip_requests) == 2 and verdict_on('NAVIGATION') and 'تقديم شكوى' in guide.inner_text('.next'), str(len(trip_requests)))
            sent_buttons = [b['text'] for b in json.loads(trip_requests[1].post_data)['page']['buttons']]
            check('services page: same-named card buttons are told apart by their card heading, not by a line beside the button (e.gmedia: «زمن التنفيذ»)', 'تقديم طلب — تقديم شكوى' in sent_buttons and 'تقديم طلب — طلب وظيفة' in sent_buttons, str(sent_buttons[:20]))
            check('services page: the page\'s own buttons come before the header\'s', sent_buttons.index('تقديم طلب — تقديم شكوى') < sent_buttons.index('زر الترويسة 1'), str(sent_buttons))
            check('services page: a header drawn twice is read once', sent_buttons.count('زر الترويسة 1') == 1)
            chosen = [text for text in sent_buttons if text.endswith('— المختار')]
            check('services page: the chosen filter chip (marked only by its colour classes) is reported as chosen', chosen == ['البلاغ الإعلامي — المختار'], str(chosen))
            check('services page: card buttons and identical header buttons are not marked as chosen', 'تفاصيل الخدمة — طلب وظيفة' in sent_buttons and 'زر الترويسة 2' in sent_buttons, str(sent_buttons[:30]))
            outlined = trip.eval_on_selector('#apply-complaint', 'e => e.style.outline')
            check('services page: the right card\'s button is pointed out', 'solid' in outlined, outlined)
            # What the user really presses is the way learnt: a sector opened in place first, then the card's button.
            # The header button pressed on the way is not a step (it may carry the user's name, as a greeting).
            trip.click('header >> text=زر الترويسة 1')
            trip.click('#open-education')
            guide.wait_for_timeout(300)
            trip.click('#apply-complaint')
            check('form page: recognised as the complaint form', verdict_on('TARGET_FORM') and 'هذا نموذج الشكوى' in guide.inner_text('.verdict'))
            check('one analysis per page, no extra calls', len(trip_requests) == 3, str(len(trip_requests)))
            guide.click('.fill-all')
            for _ in range(40):
                if len(guide.query_selector_all('.filled-mark')) >= 3:
                    break
                guide.wait_for_timeout(200)
            check('form page: fill all writes title, details and category', trip.input_value('#j_subject') == 'رفع الرسوم الدراسية دون إشعار مسبق' and 'رفعت الرسوم' in trip.input_value('#j_details') and trip.eval_on_selector('#j_cat', 'e => e.options[e.selectedIndex].text') == 'الرسوم الدراسية')
            check('form page: name, mobile and the acknowledgement are left to the user', trip.input_value('#j_name') == '' and trip.input_value('#j_mobile') == '' and not trip.is_checked('#j_ack'))
            check('form page: nothing was sent for the user', trip.inner_text('#sent') == '')
            check('the required counter drops after filling', 'إلزامي لم يُعبّأ: 3 حقول' in guide.inner_text('#leftRequired'), guide.inner_text('#leftRequired'))
            # Part 2: the user's own fields one at a time; typing in the page moves the guide on, read locally (no AI).
            calls_now = len(trip_requests)
            check('after filling, «الحين» shows the first field that is the user\'s own', guide.query_selector('#mineNow') is not None and 'الاسم الكامل' in guide.inner_text('#mineNow'), guide.inner_text('#result')[:300])
            trip.fill('#j_name', 'اسم تجريبي')
            for _ in range(30):
                if guide.query_selector('#mineNow') and 'رقم الجوال' in guide.inner_text('#mineNow'):
                    break
                guide.wait_for_timeout(200)
            check('typing in the page moves the guide to the next field, without a new AI reading',
                  guide.query_selector('#mineNow') is not None and 'رقم الجوال' in guide.inner_text('#mineNow') and len(trip_requests) == calls_now, guide.inner_text('#result')[:300])
            # «تراجع» empties what Wajhah filled and offers the list again; filling again works.
            guide.click('#undoFill')
            for _ in range(30):
                if trip.input_value('#j_subject') == '' and guide.query_selector('.fill-all'):
                    break
                guide.wait_for_timeout(200)
            check('«تراجع» empties what Wajhah filled and offers the list again', trip.input_value('#j_subject') == '' and trip.input_value('#j_details') == '' and guide.query_selector('.fill-all') is not None,
                  trip.input_value('#j_subject'))
            check('«تراجع» never touches what the user typed', trip.input_value('#j_name') == 'اسم تجريبي')
            guide.click('.fill-all')
            for _ in range(30):
                if trip.input_value('#j_subject'):
                    break
                guide.wait_for_timeout(200)
            trip.fill('#j_name', '')
            guide.wait_for_timeout(1500)
            # Before submitting: a fresh local read lists what is still empty and required, and says submitting is the user's.
            calls_before_review = len(trip_requests)
            guide.click('#reviewButton')
            guide.wait_for_selector('#review:not([hidden])', timeout=5000)
            todo = [li.inner_text() for li in guide.query_selector_all('#review .todo')]
            check('review before submitting lists the required fields still empty, from a fresh read without the AI',
                  len(todo) == 3 and 'التقديم بيدك' in guide.inner_text('#review') and len(trip_requests) == calls_before_review, str(todo))
            check('review lights the last step', guide.inner_text('#steps .now') == 'المراجعة', guide.inner_text('#steps'))
            check('review submitted nothing', trip.inner_text('#sent') == '')
            guide.screenshot(path=str(OUT / 'state-review.png'), full_page=True)
            # After submitting by hand: the user keeps their request number, on this device only.
            guide.fill('#requestNumber', 'REQ-55')
            guide.click('#saveRequest')
            guide.wait_for_timeout(300)
            saved_requests = worker.evaluate("async () => (await chrome.storage.local.get('requests')).requests || []")
            check('a request number is kept on the device and listed to follow up', saved_requests and saved_requests[0]['number'] == 'REQ-55'
                  and 'REQ-55' in guide.inner_text('#requests'), str(saved_requests))
            guide.click('#analyze')
            guide.wait_for_timeout(2500)
            check('a new reading shows the verdict and the next step again', guide.is_visible('#result .verdict') and guide.is_visible('#result .next'))
            # Closing and reopening the panel on the same page brings the guidance back without asking the AI again.
            again = context.new_page()
            again_requests = []
            again.on('request', lambda r: again_requests.append(r) if r.url.endswith('/page-guide') else None)
            again.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={trip_tab}&allowAny=1')
            again.wait_for_selector('#result .verdict', state='attached', timeout=8000)
            check('reopening the panel on the same page resumes where the user was, with no new AI call',
                  'هذا نموذج الشكوى' in again.inner_text('#result') and not again_requests, str(len(again_requests)))
            again.close()
            guide.screenshot(path=str(OUT / 'journey-form.png'), full_page=True)
            guide.emulate_media(color_scheme='dark')
            guide.screenshot(path=str(OUT / 'journey-form-dark.png'), full_page=True)
            ground = lambda: guide.evaluate("getComputedStyle(document.body).backgroundColor")
            dark_ground = ground()
            guide.evaluate("() => { const s = document.getElementById('theme'); s.value = 'light'; s.dispatchEvent(new Event('change')); }")
            day_on_dark_device = ground()
            guide.emulate_media(color_scheme='light')
            guide.evaluate("() => { const s = document.getElementById('theme'); s.value = 'dark'; s.dispatchEvent(new Event('change')); }")
            night_on_day_device = ground()
            guide.evaluate("() => { const s = document.getElementById('theme'); s.value = ''; s.dispatchEvent(new Event('change')); }")
            check('the appearance the user picks wins over the device setting, both ways',
                  dark_ground == 'rgb(18, 22, 21)' and day_on_dark_device == 'rgb(247, 247, 244)' and night_on_day_device == 'rgb(18, 22, 21)' and ground() == 'rgb(247, 247, 244)',
                  f'{dark_ground} {day_on_dark_device} {night_on_day_device} {ground()}')
            # --- what the journey taught Wajhah (the user opted in to sharing the page shape) -------
            bodies = [json.loads(r.post_data) for r in trip_requests]
            check('sharing sends a random install id, the same on every page', all(b.get('share') is True for b in bodies) and len({b.get('contributor') for b in bodies}) == 1 and bodies[0]['contributor'].startswith('wj-'))
            check('each page names the page before it and what the user pressed there, in order, without header buttons', 'came_from' not in bodies[0] and bodies[1]['came_from']['step'] == 'الخدمات الإلكترونية' and bodies[2]['came_from']['step'] == 'قطاع التعليم ← تقديم طلب — تقديم شكوى', str([b.get('came_from') for b in bodies]))
            sys.path.insert(0, str(ROOT / 'backend'))
            import observations
            observations.DB_PATH = OBS_DB
            stored = observations.form_knowledge({'127.0.0.1'})
            check('the server learnt the way to the form', stored and [step['click'] for step in stored['route']] == ['الخدمات الإلكترونية', 'قطاع التعليم ← تقديم طلب — تقديم شكوى'], str(stored and stored['route']))
            check('the server learnt the form fields', stored and [f['label'] for f in stored['form']['fields']][:3] == ['الاسم الكامل', 'رقم الجوال', 'تصنيف الشكوى'], str(stored and [f['label'] for f in stored['form']['fields']]))
            raw = OBS_DB.read_bytes().decode('utf-8', 'ignore')
            check('nothing the user typed or wrote was kept', 'المدرسة الأهلية رفعت' not in raw and 'رفع الرسوم الدراسية دون إشعار' not in raw and bodies[0]['contributor'] not in raw)
            guide.close()
            trip.close()

            # --- a wrong turn and back (e.gmedia.gov.sa, 30 Nov) ------------------------------------------------------
            # The presses on a page are spent once the next page is read: going back and pressing the right card is learnt
            # as that card alone, not «wrong card ← right card».
            det = context.new_page()
            det.goto('http://127.0.0.1:8765/mock-journey-services.html')
            det_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/mock-journey-services.html'}))[0].id")
            det_guide = context.new_page()
            det_requests = []
            det_guide.on('request', lambda r: det_requests.append(r) if r.url.endswith('/page-guide') else None)
            det_guide.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={det_tab}&allowAny=1')
            det_guide.fill('#complaint', 'المدرسة رفعت الرسوم بدون إشعار.')

            def det_settled(count):
                for _ in range(100):
                    if len(det_requests) >= count and det_guide.query_selector('.verdict') and not det_guide.query_selector('.busy'):
                        break
                    det_guide.wait_for_timeout(200)
                det_guide.wait_for_timeout(600)

            det_guide.click('#analyze')
            det_settled(1)
            det.click('#apply-job')
            det_settled(2)
            det.go_back()
            det_settled(3)
            det.click('#apply-complaint')
            det_settled(4)
            det_bodies = [json.loads(r.post_data) for r in det_requests]
            check('a wrong turn and back: the right card alone is the step, not the wrong one before it',
                  len(det_bodies) == 4 and (det_bodies[-1].get('came_from') or {}).get('step') == 'تقديم طلب — تقديم شكوى',
                  str([b.get('came_from') for b in det_bodies]))
            det_guide.close()
            det.close()

            # --- a wrong form and a sign-in page: said plainly, with the way on ---------------------------------------
            def panel_on(url):
                page = context.new_page()
                page.goto(url)
                tab = worker.evaluate("async (u) => (await chrome.tabs.query({url: u}))[0].id", url)
                view = context.new_page()
                view.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={tab}&allowAny=1')
                view.fill('#complaint', 'المدرسة رفعت الرسوم بدون إشعار.')
                view.click('#analyze')
                view.wait_for_selector('#result .verdict', state='attached', timeout=30000)
                return page, view
            wrong_page, wrong_view = panel_on('http://127.0.0.1:8765/mock-other-form.html')
            check('a wrong form says so first, with the way back, and suggests nothing to fill',
                  wrong_view.is_visible('.wrong') and 'رجّعني للطريق الصح' in wrong_view.inner_text('.wrong') and 'طلب إفادة' in wrong_view.inner_text('#result')
                  and not wrong_view.query_selector('.fill-all') and not wrong_view.query_selector('.card'), wrong_view.inner_text('#result')[:300])
            wrong_view.screenshot(path=str(OUT / 'state-wrong-form.png'), full_page=True)
            wrong_view.close(); wrong_page.close()
            login_page, login_view = panel_on('http://127.0.0.1:8765/mock-login-page.html')
            check('a sign-in page is the user\'s step, not an error, and the guide says it carries on after',
                  login_view.is_visible('.signin') and 'عليك أنت' in login_view.inner_text('.signin') and 'نكمّل معك' in login_view.inner_text('.signin')
                  and not login_view.query_selector('.status.error'), login_view.inner_text('#result')[:300])
            login_view.screenshot(path=str(OUT / 'state-sign-in.png'), full_page=True)
            login_view.close(); login_page.close()

            # --- real page shapes, kept as read (no user data) ---------------------------------------------------------
            real = context.new_page()
            real.goto('http://127.0.0.1:8765/real-gmedia-cards.html')
            real.wait_for_timeout(300)
            real_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/real-gmedia-cards.html'}))[0].id")
            real_buttons = [b['text'] for b in worker.evaluate("async (id) => (await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})).snapshot", real_tab)['buttons']]
            check('e.gmedia.gov.sa as read on 30 Nov: each «تقديم طلب» is named by its card heading',
                  'تقديم طلب — افاداتي' in real_buttons and 'تقديم طلب — بلاغ إعلامي' in real_buttons
                  and 'تفاصيل الخدمة — بلاغ إعلامي' in real_buttons and not any('زمن التنفيذ' in b for b in real_buttons), str(real_buttons))
            check('e.gmedia.gov.sa as read on 30 Nov: the chosen filter is marked', 'البلاغ الاعلامى — المختار' in real_buttons, str(real_buttons))
            real.close()

            # --- a list and its form at one address (selfservice.hrsd.gov.sa/complaints) -----------------------
            # The presses that bring the form up without changing the address are the way; the list is not the form.
            same = context.new_page()
            same.goto('http://127.0.0.1:8765/mock-same-address.html')
            same_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/mock-same-address.html'}))[0].id")
            same_guide = context.new_page()
            same_requests = []
            same_guide.on('request', lambda r: same_requests.append(r) if r.url.endswith('/page-guide') else None)
            same_guide.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={same_tab}&allowAny=1')
            same_guide.fill('#complaint', 'المدرسة رفعت الرسوم بدون إشعار.')

            def same_settled(count):
                for _ in range(100):
                    if len(same_requests) >= count and same_guide.query_selector('.verdict') and not same_guide.query_selector('.busy'):
                        break
                    same_guide.wait_for_timeout(200)
                same_guide.wait_for_timeout(600)

            same_guide.click('#analyze')
            same_settled(1)
            for selector, count in (('#sector', 2), ('#service', 3), ('#new', 4)):
                same.click(selector)
                same_settled(count)
            same_bodies = [json.loads(r.post_data) for r in same_requests]
            check('one address: each change on the page was read again', len(same_bodies) == 4, str(len(same_bodies)))
            check('one address: the form reading carries the presses on the list, in order',
                  (same_bodies[-1].get('came_from') or {}).get('step') == 'قطاع التعليم ← شكاوى الرسوم ← طلب جديد', str([b.get('came_from') for b in same_bodies]))
            known = observations.form_knowledge({'127.0.0.1'})
            check('one address: the server keeps the form there and the presses that bring it up as the way',
                  known and known['path'] == '/mock-same-address.html' and [f['label'] for f in known['form']['fields']] == ['تفاصيل الشكوى', 'رقم الجوال']
                  and [step['click'] for step in known['route']] == ['قطاع التعليم ← شكاوى الرسوم ← طلب جديد'], str(known and (known['path'], known['route'])))
            same_guide.close()
            same.close()

            # --- choices drawn with buttons, as on investsaudi.sa: read as choice fields and chosen on «عبّئ» ----------
            btn = context.new_page()
            btn.goto('http://127.0.0.1:8765/mock-buttons.html')
            btn.wait_for_timeout(300)
            btn_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/mock-buttons.html'}))[0].id")
            btn_read = lambda: worker.evaluate("async (id) => (await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})).snapshot", btn_tab)['fields']
            btn_fields = btn_read()
            by_label = {f['label']: f for f in btn_fields}
            check('buttons: a row of choice buttons is a choice field titled by the line before it',
                  by_label.get('Reason For Contact', {}).get('kind') == 'radio' and by_label['Reason For Contact'].get('options') == ['Complaint', 'Inquiry'], str(by_label.get('Reason For Contact')))
            check('buttons: a button that opens a list is a list field', by_label.get('Select Category', {}).get('kind') == 'select', str(by_label.get('Select Category')))
            check('buttons: a disabled list is not a field', 'Select Sub-Category' not in by_label, str(list(by_label)))
            check('buttons: a radio group is titled by the line before it, not by its internal name',
                  by_label.get('Select Investment Type', {}).get('options') == ['Local Investment', 'Foreign Investment'] and 'investmentType' not in by_label, str(list(by_label)))
            check('buttons: an upload box takes its own heading, and a «*» in the text before it does not make it required',
                  by_label.get('Upload File', {}).get('kind') == 'file' and by_label['Upload File'].get('required') is False, str([f for f in btn_fields if f['kind'] == 'file']))
            check('buttons: a checkbox takes the words after its label, not the reCAPTCHA notice', any(f['kind'] == 'checkbox' and f['label'].startswith('I agree') for f in btn_fields), str([f['label'] for f in btn_fields if f['kind'] == 'checkbox']))
            check('buttons: fields come in page order', [f['label'] for f in btn_fields].index('Reason For Contact') < [f['label'] for f in btn_fields].index('Enter Message'), str([f['label'] for f in btn_fields]))
            btn.click('#categoryButton')
            btn.wait_for_timeout(300)
            check('buttons: the list\'s choices are read while it is open', next(f for f in btn_read() if f['label'] == 'Select Category')['options'] == ['Technical Issues', 'Service Quality', 'Other Complaints'])
            btn.click('#categoryButton')
            fill_btn = lambda label, value: worker.evaluate("async ([id, ref, value]) => await chrome.tabs.sendMessage(id, {type: 'wajhah:fill', ref, value})",
                                                            [btn_tab, next(f['ref'] for f in btn_read() if f['label'] == label), value])
            check('buttons: «عبّئ» presses the matching choice button', fill_btn('Reason For Contact', 'Inquiry') == {'ok': True} and btn.inner_text('#reason .on') == 'Inquiry')
            check('buttons: «عبّئ» opens the list and picks the matching choice', fill_btn('Select Category', 'Service Quality') == {'ok': True} and btn.inner_text('#categoryButton') == 'Service Quality'
                  and next(f for f in btn_read() if f['label'] == 'Select Category').get('filled') is True)
            check('buttons: a choice the list does not have is refused', fill_btn('Reason For Contact', 'Something else') == {'ok': False, 'reason': 'option_not_found'})
            check('buttons: nothing was submitted', btn.inner_text('#sent') == '')
            btn.close()

            # --- patterns of government forms, collected ahead of time (mock-patterns.html) ------------------------
            pat = context.new_page()
            pat.goto('http://127.0.0.1:8765/mock-patterns.html')
            pat.wait_for_timeout(300)
            pat_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/mock-patterns.html'}))[0].id")
            pat_read = lambda: worker.evaluate("async (id) => (await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})).snapshot", pat_tab)
            pat_page = pat_read()
            pat_fields = {f['label']: f for f in pat_page['fields']}
            pat_buttons = [b['text'] for b in pat_page['buttons']]
            check('patterns: buttons inside web components (open shadow root, as on selfservice.hrsd.gov.sa) are read, each named by its card',
                  'طلب جديد — سوء تعامل موظف' in pat_buttons and 'طلب جديد — تقصير في أداء موظف' in pat_buttons, str(pat_buttons))
            check('patterns: a text field inside a web component is read with its label and requirement',
                  pat_fields.get('رقم الطلب', {}).get('kind') == 'text' and pat_fields['رقم الطلب'].get('required') is True, str(pat_fields.get('رقم الطلب')))
            check('patterns: ARIA radio cards are one required choice field, with the pick known',
                  pat_fields.get('قناة التواصل', {}).get('options') == ['اتصال هاتفي', 'زيارة الفرع'] and pat_fields['قناة التواصل'].get('required') is True
                  and pat_fields['قناة التواصل'].get('filled') is True, str(pat_fields.get('قناة التواصل')))
            check('patterns: an ARIA switch is read like a checkbox', pat_fields.get('إخفاء هويتي عن الموظف', {}).get('kind') == 'checkbox', str(list(pat_fields)))
            check('patterns: an ARIA combobox is a required list field', pat_fields.get('المنطقة', {}).get('kind') == 'select' and pat_fields['المنطقة'].get('required') is True, str(pat_fields.get('المنطقة')))
            check('patterns: fields come in page order, inside web components too', [f['label'] for f in pat_page['fields']][:2] == ['رقم الطلب', 'قناة التواصل'], str([f['label'] for f in pat_page['fields']]))
            pat.click('#region')
            pat.wait_for_timeout(200)
            check('patterns: the combobox\'s choices are read while it is open', next(f for f in pat_read()['fields'] if f['label'] == 'المنطقة')['options'] == ['الرياض', 'مكة المكرمة', 'المنطقة الشرقية'])
            pat.click('#region')
            region_ref = next(f['ref'] for f in pat_read()['fields'] if f['label'] == 'المنطقة')
            picked = worker.evaluate("async ([id, ref]) => await chrome.tabs.sendMessage(id, {type: 'wajhah:fill', ref, value: 'مكة المكرمة'})", [pat_tab, region_ref])
            check('patterns: «عبّئ» opens the combobox and picks the choice', picked == {'ok': True} and pat.inner_text('#region') == 'مكة المكرمة', str(picked))
            switch_ref = next(f['ref'] for f in pat_read()['fields'] if f['label'] == 'إخفاء هويتي عن الموظف')
            refused = worker.evaluate("async ([id, ref]) => await chrome.tabs.sendMessage(id, {type: 'wajhah:fill', ref, value: 'نعم'})", [pat_tab, switch_ref])
            check('patterns: a switch is never pressed for the user', refused.get('ok') is False and pat.get_attribute('[role=switch]', 'aria-checked') == 'false', str(refused))
            # Lists whose choices exist only while open are opened, read and closed by the reader, nothing chosen.
            pat.focus('#details')
            pat.click('#hl')
            pat.wait_for_timeout(200)
            labels_open = [f['label'] for f in pat_read()['fields']]
            check('patterns: while a list is open and hides the rest of the form (aria-hidden + inert), those fields are still read',
                  'تفاصيل الشكوى' in labels_open and 'قناة التواصل' in labels_open, str(labels_open))
            pat.keyboard.press('Escape')
            pat.focus('#details')
            check('patterns: before, the listbox\'s choices are not in the page', next(f for f in pat_read()['fields'] if f['label'] == 'الجهة المختصة')['options'] == [])
            peek = worker.evaluate("async (id) => await chrome.tabs.sendMessage(id, {type: 'wajhah:peek'})", pat_tab)
            hl_field = next(f for f in pat_read()['fields'] if f['label'] == 'الجهة المختصة')
            check('patterns: a listbox that draws its choices only when open is read without the user opening it',
                  hl_field['options'] == ['فرع الرياض', 'فرع جدة', 'فرع الدمام'] and hl_field['required'] is True and peek.get('ok') is True, str((peek, hl_field)))
            check('patterns: and it is closed again, nothing chosen, focus put back',
                  pat.get_attribute('#hl', 'aria-expanded') == 'false' and pat.inner_text('#hl') == 'اختر' and not pat.query_selector('#hl-list')
                  and pat.inner_text('#region') == 'مكة المكرمة' and pat.evaluate('document.activeElement.id') == 'details',
                  str((pat.get_attribute('#hl', 'aria-expanded'), pat.inner_text('#hl'), pat.inner_text('#region'), pat.evaluate('document.activeElement.id'))))
            check('patterns: a menu is never opened by the reader', pat.get_attribute('#menu', 'data-opened') is None)
            check('patterns: nothing was submitted', pat.inner_text('#sent') == '')
            pat.close()

            # --- a real Form.io form (the library e.gmedia.gov.sa runs): its map, and choosing in its lists ----------
            worker.evaluate("async () => { await chrome.storage.local.set({ autoFollow: false, shareStructure: true }); }")
            fio = context.new_page()
            fio.goto('http://127.0.0.1:8765/mock-formio.html', wait_until='domcontentloaded')
            fio.wait_for_function('window.__mockForm', timeout=20000)
            fio.wait_for_timeout(500)
            fio_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/mock-formio.html'}))[0].id")
            fio_guide = context.new_page()
            fio_requests = []
            fio_guide.on('request', lambda r: fio_requests.append(r) if r.url.endswith('/page-guide') else None)
            fio_guide.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={fio_tab}&allowAny=1')
            fio_guide.fill('#complaint', 'حساب شخصي على تيك توك ينشر محتوى مسيء وكاذب.')
            fio_guide.click('#analyze')
            fio_guide.wait_for_selector('.card', state='attached', timeout=30000)
            fio_body = json.loads(fio_requests[0].post_data) if fio_requests else {}
            fio_map = fio_body.get('form_map') or {}
            fio_branches = {(b['control'], b['option']): [a['label'] for a in b['adds']] for b in fio_map.get('branches', [])}
            check('Form.io: the form map is read from the page on the first visit', fio_map.get('engine') == 'formio' and fio_map.get('version') == '4.21.6', str({k: fio_map.get(k) for k in ('engine', 'version')}))
            check('Form.io: the map knows what each pick brings up, before anyone picks',
                  fio_branches.get(('نوع المخالف', 'Individual - فرد')) == ['رقم الهوية', 'الجنس', 'الاسم الأول']
                  and fio_branches.get(('نوع المخالف', 'Establishment - منشأة')) == ['اسم المنشأة', 'رقم الترخيص الإعلامي'], str(fio_branches))
            check('Form.io: nested picks and lists filled from the server are in the map',
                  fio_branches.get(('المنصة', 'موقع الكتروني | Website')) == ['حدد المنصة'] and fio_branches.get(('التصنيف الرئيسي', '(أي خيار)')) == ['التصنيف الفرعي'], str(fio_branches))
            person_adds = next((b['adds'] for b in fio_map.get('branches', []) if b['option'] == 'Individual - فرد'), [])
            national = next((a for a in person_adds if a['label'] == 'رقم الهوية'), {})
            check('Form.io: the map says what to write in a field and its limit', national.get('hint') == '10 أرقام تبدأ بـ 1 أو 2' and national.get('max_length') == 10, str(national))
            check('Form.io: a list about the person is never a branch of the map', not any(control == 'الجنس' for control, _ in fio_branches), str(list(fio_branches)))
            check('Form.io: reading the map changed nothing on the page', fio.evaluate('window.__mockForm.data.violatorType') in ('', None) and not fio.is_visible('input[name="data[nationalId]"]'))
            fio_guide.wait_for_timeout(1500)
            stored_fio = observations._page_view('127.0.0.1', '/mock-formio.html', 'TARGET_FORM')
            stored_kind = next((f for f in stored_fio.get('fields', []) if f['label'] == 'نوع المخالف'), {})
            check('Form.io: the knowledge base keeps the map\'s branches', [b['option'] for b in stored_kind.get('branches', [])] == ['Establishment - منشأة', 'Individual - فرد'], str(stored_kind))
            fio_cards = {c.query_selector('.label').inner_text(): c for c in fio_guide.query_selector_all('.card')}
            fio_guide.click('#tabbar [data-pane="Fields"]')
            fio_cards['نوع المخالف'].query_selector('text=عبّئ في الصفحة').click()
            fio.wait_for_timeout(1000)
            check('Form.io: «عبّئ» picks the suggested choice in a Form.io list', fio.evaluate('window.__mockForm.data.violatorType') == 6, str(fio.evaluate('window.__mockForm.data.violatorType')))
            check('Form.io: and the fields that choice brings up appear', fio.is_visible('input[name="data[nationalId]"]'))
            fio.click('a:has-text("تفاصيل البلاغ")')
            fio.wait_for_timeout(400)
            fio.click('.formio-component-violationDate input[type=text]')
            fio.wait_for_timeout(300)
            fio.keyboard.press('Escape')
            fio_read = lambda: worker.evaluate("async (id) => (await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})).snapshot", fio_tab)['fields']
            labels_after_calendar = [f['label'] for f in fio_read()]
            check('Form.io: a date picker\'s own month list and year box are not fields', 'شهر' not in labels_after_calendar and 'سنة' not in labels_after_calendar, str(labels_after_calendar))
            with fio.expect_file_chooser() as chooser:
                fio.click('.formio-component-violationFile a.browse')
            chooser.value.set_files(files=[{'name': 'evidence.png', 'mimeType': 'image/png', 'buffer': b'\x89PNG\r\n\x1a\n' + b'0' * 50}])
            fio.wait_for_timeout(1200)
            attached = next((f for f in fio_read() if f['label'] == 'مرفق المخالفة الأول'), None)
            check('Form.io: a required attachment stays a field once a file is attached, marked as attached',
                  attached is not None and attached['kind'] == 'file' and attached['required'] is True and attached['filled'] is True, str(attached))
            check('Form.io: nothing was submitted', fio.inner_text('#sent') == '')
            fio_guide.close()
            fio.close()
            worker.evaluate("async () => { await chrome.storage.local.set({ autoFollow: true }); }")

            # --- a form split into tabs that only toggle classes (as on e.gmedia.gov.sa) -------------
            tabs_page = context.new_page()
            tabs_page.goto('http://127.0.0.1:8765/mock-journey-tabs.html')
            tabs_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/mock-journey-tabs.html'}))[0].id")
            tab_guide = context.new_page()
            tab_requests = []
            tab_guide.on('request', lambda r: tab_requests.append(r) if r.url.endswith('/page-guide') else None)
            tab_guide.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={tabs_tab}&allowAny=1')
            tab_guide.fill('#complaint', 'مشهور يعلن عن منتج بادعاءات مضللة بدون إفصاح.')
            tab_guide.click('#analyze')
            for _ in range(100):
                if tab_guide.query_selector('.next') and len(tab_requests) == 1:
                    break
                tab_guide.wait_for_timeout(200)
            first = json.loads(tab_requests[0].post_data)['page']
            check('tabbed form: the open tab is marked as the current section', any(t['text'] == 'بيانات أولية — القسم الحالي' for t in first['targets']), str([t['text'] for t in first['targets']]))
            check('tabbed form: the next step names the next tab', 'التصنيف' in tab_guide.inner_text('.next'), tab_guide.inner_text('.next'))
            if tab_guide.query_selector('#reviewButton'):
                tab_guide.click('#reviewButton')  # the first section ends on its review
                tab_guide.wait_for_selector('#review', timeout=5000)
            tabs_page.click('a[href="#classification"]')
            for _ in range(100):
                if len(tab_requests) >= 2 and 'تفاصيل البلاغ' in tab_guide.inner_text('#result'):
                    break
                tab_guide.wait_for_timeout(200)
            second = json.loads(tab_requests[1].post_data)['page'] if len(tab_requests) > 1 else {'fields': [], 'targets': []}
            check('tabbed form: switching a tab (classes only) is noticed and re-read on its own', len(tab_requests) == 2, str(len(tab_requests)))
            check('tabbed form: the new tab\'s fields are read, the hidden ones are not', [f['label'] for f in second['fields']] == ['التصنيف الرئيسي'], str([f['label'] for f in second['fields']]))
            check('tabbed form: then the guide moves on to the following tab', 'تفاصيل البلاغ' in tab_guide.inner_text('.next'), tab_guide.inner_text('.next') if tab_guide.query_selector('.next') else '')
            check('tabbed form: the next section starts with its own list to fill, not the last section\'s review',
                  tab_guide.query_selector('.fill-all') is not None and tab_guide.query_selector('#review') is None, tab_guide.inner_text('#result')[:300])
            # Form.io upload boxes have no <input type=file> until "تصفح" is pressed; they are still fields.
            tabs_page.click('a[href="#files"]')
            files_page = None
            for _ in range(50):
                reply = worker.evaluate("async (id) => await chrome.tabs.sendMessage(id, {type: 'wajhah:snapshot'})", tabs_tab)
                files_page = reply['snapshot']
                if any(f['kind'] == 'file' for f in files_page['fields']):
                    break
                tab_guide.wait_for_timeout(200)
            uploads = [(f['label'], f['kind'], f['required']) for f in files_page['fields']]
            check('tabbed form: upload boxes without a file input are read as attachments', uploads == [('مرفق البلاغ الأول', 'file', True), ('مرفق البلاغ الثاني', 'file', False)], str(uploads))
            check('tabbed form: an upload box cannot be filled by the extension', worker.evaluate("async ([id, ref]) => await chrome.tabs.sendMessage(id, {type: 'wajhah:fill', ref, value: 'x'})", [tabs_tab, files_page['fields'][0]['ref']]) == {'ok': False, 'reason': 'not_allowed'})
            # A list whose choices arrive only when it is first opened: opening it is a change worth a new look.
            tabs_page.click('a[href="#details"]')
            seen, quiet = -1, 0
            while quiet < 4:  # settle: no new analysis for 2 seconds
                tab_guide.wait_for_timeout(500)
                quiet = quiet + 1 if len(tab_requests) == seen else 0
                seen = len(tab_requests)
            details_page = json.loads(tab_requests[-1].post_data)['page']
            check('tabbed form: before it is opened, the lazy list has no choices to read', next(f for f in details_page['fields'] if f['label'] == 'فئة البلاغ')['options'] == [])
            chosen_list = next((f for f in details_page['fields'] if f['label'] == 'الجنس'), {})
            check('tabbed form: a list the user already picked from reports all its choices, not the pick, and no markup',
                  chosen_list.get('options') == ['Male | ذكر', 'Female | انثي'], str(chosen_list))
            check('tabbed form: a list the user already picked from counts as filled', chosen_list.get('filled') is True, str(chosen_list))
            tab_requests.clear()
            tabs_page.click('#lazy_list')
            for _ in range(50):
                if tab_requests:
                    break
                tab_guide.wait_for_timeout(200)
            lazy = json.loads(tab_requests[0].post_data)['page'] if tab_requests else {'fields': []}
            lazy_field = next((f for f in lazy['fields'] if f['label'] == 'فئة البلاغ'), {})
            check('tabbed form: opening a list that loads its choices is noticed and read again', lazy_field.get('options') == ['منصات', 'مواقع إلكترونية', 'واقعة ميدانية'], str(lazy_field))
            check('tabbed form: the lazily loaded list is a required select', lazy_field.get('kind') == 'select' and lazy_field.get('required') is True, str(lazy_field))
            check('tabbed form: the list\'s own search box is not read as a field', [f['label'] for f in lazy['fields'] if f['kind'] != 'file'] == [f['label'] for f in details_page['fields'] if f['kind'] != 'file'], str([f['label'] for f in lazy['fields']]))
            lazy_body = json.loads(tab_requests[0].post_data) if tab_requests else {}
            tab_guide.wait_for_timeout(3000)  # the request is seen when it leaves; let the server answer and store it
            stored_tabs = observations._page_view('127.0.0.1', '/mock-journey-tabs.html', 'TARGET_FORM')
            stored_lazy = next((f for f in stored_tabs.get('fields', []) if f['label'] == 'فئة البلاغ'), {})
            check('tabbed form: with sharing on, the choices read on opening reach the knowledge base', lazy_body.get('share') is True and stored_lazy.get('options') == ['منصات', 'مواقع إلكترونية', 'واقعة ميدانية'], str((lazy_body.get('share'), stored_lazy)))
            # --- a pick that brings up more fields is learnt as a branch of the form (sharing is on) ---------
            def settle_tabs(count):
                for _ in range(75):
                    if len(tab_requests) >= count:
                        break
                    tab_guide.wait_for_timeout(200)
                tab_guide.wait_for_timeout(1500)
            tab_requests.clear()
            tabs_page.click('a[href="#first"]')
            settle_tabs(1)
            tabs_page.select_option('#t_type', label='فرد')
            settle_tabs(2)
            picks = [json.loads(r.post_data) for r in tab_requests]
            branch_one = picks[1].get('branch') if len(picks) > 1 else None
            check('branches: picking «فرد» is reported with the field it brought up',
                  branch_one == {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'فرد', 'adds': ['رقم هوية المخالف']}, str(branch_one))
            check('branches: what the user picked is never part of the page that is sent',
                  all('chosen' not in f for body in picks for f in body['page']['fields']), str([b['page']['fields'] for b in picks][-1:]))
            tabs_page.select_option('#t_type', label='منشأة')
            settle_tabs(3)
            picks = [json.loads(r.post_data) for r in tab_requests]
            branch_two = picks[2].get('branch') if len(picks) > 2 else None
            check('branches: switching to «منشأة» reports its own fields',
                  branch_two == {'section': 'بيانات أولية', 'control': 'نوع المخالف', 'option': 'منشأة', 'adds': ['اسم المنشأة', 'السجل التجاري']}, str(branch_two))
            tabs_page.select_option('#t_gender', label='أنثى')
            settle_tabs(4)
            picks = [json.loads(r.post_data) for r in tab_requests]
            check('branches: a pick in a list about the person is never named, even when it changes the form',
                  len(picks) == 4 and 'branch' not in picks[3], str(picks[3].get('branch') if len(picks) > 3 else len(picks)))
            stored_first = observations._page_view('127.0.0.1', '/mock-journey-tabs.html', 'TARGET_FORM')
            stored_type = next((f for f in stored_first.get('fields', []) if f['label'] == 'نوع المخالف'), {})
            check('branches: the knowledge base keeps each pick with the fields it brings up',
                  [(b['option'], [a['label'] for a in b['adds']]) for b in stored_type.get('branches', [])] == [('فرد', ['رقم هوية المخالف']), ('منشأة', ['اسم المنشأة', 'السجل التجاري'])],
                  str(stored_type.get('branches')))
            stored_labels = [f['label'] for f in stored_first.get('fields', [])]
            check('branches: fields a pick brings up are not listed as the section\'s own fields',
                  'رقم هوية المخالف' not in stored_labels and 'اسم المنشأة' not in stored_labels and 'نوع المخالف' in stored_labels, str(stored_labels))
            stored_raw = OBS_DB.read_bytes().decode('utf-8', 'ignore')
            check('branches: the personal pick is not kept anywhere', 'أنثى' not in stored_raw.replace('"ذكر", "أنثى"', ''), '')
            tabs_page.click('a[href="#classification"]')
            tab_guide.wait_for_timeout(3500)
            tab_requests.clear()
            tab_guide.click('#result')  # a click inside the panel itself must not start another analysis
            tab_guide.wait_for_timeout(1500)
            check('tabbed form: clicks that change nothing do not call the AI again', len(tab_requests) == 0, str(len(tab_requests)))
            check('tabbed form: nothing was sent for the user', tabs_page.inner_text('#sent') == '')
            tab_guide.close()
            tabs_page.close()

            # --- switching browser tabs: the panel follows the tab the user is looking at -------------
            # The panel runs in a window of its own and follows the active tab of the main window.
            page_a = context.new_page()
            page_a.goto('http://127.0.0.1:8765/mock-tawasul.html?switch=a')
            page_b = context.new_page()
            page_b.goto('http://127.0.0.1:8765/mock-home.html?switch=b')
            main_window = worker.evaluate("async () => (await chrome.tabs.query({url: 'http://127.0.0.1:8765/mock-tawasul.html?switch=a'}))[0].windowId")
            with context.expect_page() as opened:
                worker.evaluate("async (url) => { await chrome.windows.create({ url, type: 'popup', focused: false }); }",
                                f'chrome-extension://{ext_id}/sidepanel.html?watchWindow={main_window}&allowAny=1')
            switch_panel = opened.value
            switch_panel.wait_for_selector('#analyze')
            switch_requests = []
            switch_panel.on('request', lambda r: switch_requests.append(r) if r.url.endswith('/page-guide') else None)

            def settle(count, timeout=40):
                for _ in range(timeout):
                    if len(switch_requests) >= count and 'الخطوة الجاية' in switch_panel.inner_text('#result'):
                        break
                    switch_panel.wait_for_timeout(250)
                switch_panel.wait_for_timeout(800)

            page_a.bring_to_front()
            switch_panel.wait_for_timeout(500)
            switch_panel.click('#analyze')
            settle(1)
            a_text = switch_panel.inner_text('#result')
            page_b.bring_to_front()
            settle(2)
            b_body = json.loads(switch_requests[1].post_data) if len(switch_requests) > 1 else {}
            check('switching to another browser tab analyses that tab', len(switch_requests) == 2 and b_body['page']['url'].endswith('/mock-home.html')
                  and switch_panel.inner_text('#result') != a_text, str([json.loads(r.post_data)['page']['url'] for r in switch_requests]))
            check('switching tabs is not recorded as a step on the way to the form', b_body.get('share') is True and 'came_from' not in b_body, str({k: b_body.get(k) for k in ('share', 'came_from')}))
            page_a.bring_to_front()
            switch_panel.wait_for_timeout(2500)
            check('going back to a tab whose page did not change shows its guidance again, with no new AI call',
                  len(switch_requests) == 2 and switch_panel.inner_text('#result') == a_text, str(len(switch_requests)))
            switch_panel.close()
            page_a.close()
            page_b.close()

            # --- the unsupported-page message ------------------------------------------------------
            blank = context.new_page()
            blank.goto('about:blank')
            tab2 = worker.evaluate("async () => (await chrome.tabs.query({url: 'about:blank'}))[0].id")
            other = context.new_page()
            other.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={tab2}')
            other.click('#analyze')
            other.wait_for_function("document.querySelector('#status').textContent.length > 0")
            check('unsupported page gets a clear message', 'افتح صفحة نموذج الجهة' in other.inner_text('#status'))
            # 937's sign-in is on www.moh.gov.sa (28 Nov): not read, but named as a sign-in page, not "not covered".
            context.route('https://www.moh.gov.sa/**', lambda route: route.fulfill(status=200, content_type='text/html', body='<title>تسجيل الدخول</title><input id="otp">'))
            login = context.new_page()
            login.goto('https://www.moh.gov.sa/_layouts/15/moh/ssologin.aspx')
            login_tab = worker.evaluate("async () => (await chrome.tabs.query({url: 'https://www.moh.gov.sa/*'}))[0].id")
            login_panel = context.new_page()
            login_panel.goto(f'chrome-extension://{ext_id}/sidepanel.html?targetTab={login_tab}')
            login_panel.click('#analyze')
            login_panel.wait_for_selector('.signin', timeout=10000)
            check('a covered authority\'s sign-in page is named as such, and not read', 'صفحة تسجيل الدخول' in login_panel.inner_text('.signin')
                  and 'رمز التحقق' in login_panel.inner_text('.signin') and not login_panel.query_selector('.status.error'), login_panel.inner_text('#result'))
            context.close()
    finally:
        server.terminate()
        shutil.rmtree(work, ignore_errors=True)
    print('\nFAILED: ' + ', '.join(failures) if failures else '\nALL CHECKS PASSED')
    sys.exit(1 if failures else 0)


main()
