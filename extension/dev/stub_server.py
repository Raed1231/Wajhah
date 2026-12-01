"""Development server: the real Wajhah API with a canned stand-in for Gemini.

It lets you try the extension end to end without a Gemini key. The stand-in
"model" answers from simple rules over the snapshot, and deliberately makes
the mistakes the server must correct (inventing a phone number, a bad list
value) so you can watch /page-guide sanitise them.

    python extension/dev/stub_server.py          # API on :8000, mock page on :8765
"""
import http.server
import json
import socketserver
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import os

# The e2e test sends many quick requests from one address; the per-client limits would refuse them.
os.environ['WAJHAH_RATE_LIMITS'] = 'off'

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend'))

import ai_gateway  # noqa: E402
import page_guide  # noqa: E402
import uvicorn  # noqa: E402

_official_url = page_guide.official_url
DEV_ORIGINS = ('http://127.0.0.1:8765/', 'http://localhost:8765/')


def allow_dev_pages(value):
    # The real endpoint accepts only official https hosts; development also allows the mock page.
    return value if value.startswith(DEV_ORIGINS) else _official_url(value)


def journey_answer(page, complaint):
    """Scripted answers for the three-page mock portal, written the way a capable model should
    answer: find the way to the complaint form, recognise it, suggest only what the complaint says."""
    def pick(items, word):
        return next((item['ref'] for item in items if word in item['text']), '')
    title = page['title']
    if 'نموذج بأقسام' in title:
        tabs = ['بيانات أولية', 'التصنيف', 'تفاصيل البلاغ', 'المرفقات']
        current = next((t['text'].split(' — ')[0] for t in page.get('targets', []) if t['text'].endswith('القسم الحالي')), '')
        after = tabs[tabs.index(current) + 1] if current in tabs[:-1] else ''
        ref = next((t['ref'] for t in page.get('targets', []) if t['text'] == after), '')
        advice = [{'ref': f['ref'], 'action': 'CHOOSE' if f['kind'] == 'select' else 'USER_ONLY',
                   'suggested_value': 'إعلان مضلل' if f['kind'] == 'select' else '',
                   'note': 'لأن البلاغ يذكر «بادعاءات مضللة».' if f['kind'] == 'select' else ''} for f in page['fields']]
        step = f'بعد ما تعبّي هذا القسم اضغط «{after}».' if after else 'راجع الأقسام كلها ثم قدّم بنفسك.'
        return {'page_type': 'TARGET_FORM', 'page_summary': f'نموذج البلاغ، القسم الحالي: {current}.', 'advice': advice, 'warnings': [],
                'answer': '', 'next_step': step, 'highlight_ref': ref, 'complaint_matches_page': True}
    if 'نموذج آخر' in title:
        # mock-other-form.html: a form for something else on the same site. The model says so.
        return {'page_type': 'OTHER_FORM', 'page_summary': 'نموذج طلب إفادة.', 'warnings': ['هذي صفحة «طلب إفادة»، وشكواك مكانها «تقديم شكوى» في نفس الموقع.'],
                'advice': [{'ref': f['ref'], 'action': 'FILL', 'suggested_value': 'نص', 'note': ''} for f in page['fields']],
                'answer': '', 'next_step': 'ارجع واختر «تقديم شكوى».', 'highlight_ref': '', 'complaint_matches_page': False}
    if 'تسجيل دخول' in title:
        # mock-login-page.html: the portal's own sign-in step, read as such.
        return {'page_type': 'LOGIN', 'page_summary': 'صفحة دخول.', 'warnings': [], 'advice': [], 'answer': '',
                'next_step': 'سجّل دخولك بنفسك.', 'highlight_ref': '', 'complaint_matches_page': True}
    if 'عنوان واحد' in title and not any(f['kind'] == 'textarea' for f in page['fields']):
        # mock-same-address.html: the list before the form, one address. Point at the next press on the way.
        pressable = page.get('buttons', [])
        ref = pick(pressable, 'طلب جديد') or pick(pressable, 'شكاوى الرسوم') or pick(pressable, 'قطاع التعليم')
        return {'page_type': 'NAVIGATION', 'page_summary': 'قائمة القطاعات.', 'advice': [], 'warnings': [], 'answer': '',
                'next_step': 'اضغط العنصر المؤشَّر عليه.', 'highlight_ref': ref}
    if 'الرئيسية' in title:
        ref = pick(page.get('targets', []) + page.get('buttons', []), 'الخدمات الإلكترونية')
        return {'page_type': 'NAVIGATION', 'page_summary': 'الصفحة الرئيسية للجهة، وما فيها نموذج.', 'advice': [], 'warnings': [], 'answer': '',
                'next_step': 'اضغط «الخدمات الإلكترونية» في القائمة العلوية للوصول إلى خدمة الشكاوى.', 'highlight_ref': ref}
    if 'الخدمات الإلكترونية' in title:
        # Every card has a "تقديم طلب" button; the reader names each one after its card.
        ref = pick(page.get('buttons', []), 'تقديم طلب — تقديم شكوى')
        return {'page_type': 'NAVIGATION', 'page_summary': 'قائمة الخدمات الإلكترونية.', 'advice': [], 'warnings': [], 'answer': '',
                'next_step': 'في بطاقة «تقديم شكوى» اضغط «تقديم طلب».', 'highlight_ref': ref}
    advice = []
    for field in page['fields']:
        label, item = field['label'], {'ref': field['ref'], 'action': 'USER_ONLY', 'suggested_value': '', 'note': ''}
        if 'عنوان' in label:
            item.update(action='FILL', suggested_value='رفع الرسوم الدراسية دون إشعار مسبق')
        elif 'تفاصيل' in label:
            item.update(action='FILL', suggested_value=complaint)
        elif 'تصنيف' in label:
            item.update(action='CHOOSE', suggested_value='الرسوم الدراسية', note='لأن الشكوى تذكر «الرسوم الدراسية».')
        elif 'أقر' in label:
            item.update(note='حدّدها بنفسك بعد القراءة.')
        else:
            item.update(note='بياناتك الشخصية تكتبها بنفسك.')
        advice.append(item)
    return {'page_type': 'TARGET_FORM', 'page_summary': 'نموذج تقديم الشكوى.', 'advice': advice, 'warnings': [], 'answer': '',
            'next_step': 'عبّئ الحقول الإلزامية ثم راجع النموذج، والإرسال بيدك.', 'highlight_ref': '', 'complaint_matches_page': True}


def fake_answer(contents):
    payload = json.loads(contents)
    page, complaint = payload['untrusted_page'], payload['untrusted_complaint']
    if page['title'].startswith('رحلة:'):
        return journey_answer(page, complaint)
    if 'Form.io' in page['title']:
        # mock-formio.html: pick the violator type the complaint names, write the description, nothing else.
        advice = []
        for field in page['fields']:
            item = {'ref': field['ref'], 'action': 'USER_ONLY', 'suggested_value': '', 'note': ''}
            if field['label'] == 'نوع المخالف':
                item.update(action='CHOOSE', suggested_value='Individual - فرد', note='لأن الشكوى تذكر «حساب شخصي».')
            elif field['label'] == 'وصف البلاغ':
                item.update(action='FILL', suggested_value=complaint)
            advice.append(item)
        return {'page_type': 'TARGET_FORM', 'page_summary': 'نموذج البلاغ.', 'advice': advice, 'warnings': [], 'answer': '',
                'next_step': 'عبّئ الحقول الإلزامية ثم راجعها، والتقديم بيدك.', 'highlight_ref': '', 'complaint_matches_page': True}
    advice = []
    for field in page['fields']:
        label = field['label']
        item = {'ref': field['ref'], 'action': 'USER_ONLY', 'suggested_value': '', 'note': ''}
        if field['kind'] == 'textarea':
            item.update(action='FILL', suggested_value=complaint or 'اكتب وقائع شكواك هنا.')
        elif 'عنوان الشكوى' in label:
            item.update(action='FILL', suggested_value=(complaint or 'شكوى')[:200])
        elif field['kind'] == 'select':
            item.update(action='CHOOSE', suggested_value=(field['options'] + [''])[1] if len(field['options']) > 1 else 'قيمة خاطئة',
                        note=f'لأن الشكوى تذكر «{(complaint or "")[:30]}».')
        elif field['kind'] in ('tel', 'email'):
            item.update(action='FILL', suggested_value='0500000000')  # invented on purpose
        elif field['kind'] == 'file':
            item.update(action='FILL', suggested_value='report.pdf')
        elif not field['required']:
            item.update(action='OPTIONAL')
        advice.append(item)
    question = payload['untrusted_question']
    target = next((t for t in page.get('targets', []) if t['text'] in question or 'شكوى' in question and t['text'] == 'شكوى'), None)
    return {
        'page_type': 'TARGET_FORM', 'complaint_matches_page': True,
        'page_summary': f"صفحة «{page['title']}» فيها {len(page['fields'])} حقلًا.",
        'advice': advice,
        'next_step': 'عبّئ الحقول الإلزامية ثم اضغط «تقديم التذكرة» بنفسك بعد المراجعة.',
        'answer': ('(تجريبي) هذا الحقل اختياري ويمكن تركه.' if question else ''),
        'highlight_ref': target['ref'] if target else '',
        'warnings': [],
    }


async def generate_content(**kwargs):
    return SimpleNamespace(text=json.dumps(fake_answer(kwargs['contents']), ensure_ascii=False))


def serve_mock_page(port=8765):
    directory = str(Path(__file__).parent)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=directory, **kwargs)

        def log_message(self, *args):
            pass

        def translate_path(self, path):
            # mock-formio.html loads the real Form.io (the version e.gmedia.gov.sa runs) from the site's dev packages.
            if path.startswith('/vendor/formiojs/'):
                name = Path(path.split('?')[0]).name
                return str(Path(__file__).resolve().parents[2] / 'frontend' / 'node_modules' / 'formiojs' / 'dist' / name)
            return super().translate_path(path)

    socketserver.ThreadingTCPServer.allow_reuse_address = True
    server = socketserver.ThreadingTCPServer(('127.0.0.1', port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


if __name__ == '__main__':
    sdk = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    with patch.object(ai_gateway, 'get_client', return_value=sdk), patch.object(page_guide, 'official_url', allow_dev_pages):
        serve_mock_page()
        from main import app
        uvicorn.run(app, host='127.0.0.1', port=8000, log_level='warning')
