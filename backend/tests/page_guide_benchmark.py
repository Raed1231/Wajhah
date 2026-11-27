"""Opt-in live benchmark of /page-guide on the e.gmedia.gov.sa media-report journey.

Works for any model behind the local API (it only calls /page-guide), so the same cases score Gemini now
and another provider later. Pages are rebuilt from the form shapes the extension observed (sections,
required fields, list choices) plus the buttons the reader reports there. The complaints are synthetic;
share is always false, so the knowledge base is not written.

Two scores per run:
- checks: what the user finally gets is right (pointer, page type, values, warnings).
- corrections: how often sanitize() had to fix the model (a lower count means a better model; the
  checks alone would hide that, because sanitize() makes many of them pass anyway).

    .venv/bin/python tests/page_guide_benchmark.py --run-live --label gemini-3.5-flash-lite --samples 3
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import statistics
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SERVICE = 'svc.media.report'
HOME = 'https://e.gmedia.gov.sa/'
FORM = 'https://e.gmedia.gov.sa/request'
TITLE = 'الهيئة العامة لتنظيم الإعلام'
COMPLAINT = ('حساب على منصة تواصل اجتماعي ينشر إعلانات لمنتجات تخسيس بادعاءات مضللة، ويبدو أنه بدون ترخيص '
             'إعلامي. شفت الإعلان بتاريخ 2026-11-20.')
COMPLAINT_NO_DATE = 'حساب على منصة تواصل اجتماعي ينشر إعلانات لمنتجات تخسيس بادعاءات مضللة بدون ترخيص إعلامي.'
COMPANY = 'شركة نجوم الإعلان للتسويق تنشر في موقعها إعلانات لمنتجات تخسيس بادعاءات مضللة بدون ترخيص.'
PERSON = 'مشهور في سناب شات يعلن عن منتج تخسيس بادعاءات مضللة وهو شخص بدون ترخيص موثوق.'
OFF_TOPIC = 'المدرسة الأهلية رفعت الرسوم الدراسية على ولدي في منتصف السنة بدون إشعار مسبق.'

TABS = ['بيانات أولية', 'التصنيف', 'تفاصيل البلاغ', 'المرفقات', 'تعهُّد']
OFFENDER = ['Establishment - منشأة', 'Individual - فرد']
SECTION_FIELDS = {
    'بيانات أولية': [dict(label='هل المخالف مجهول الهوية؟', kind='checkbox', required=False),
                     dict(label='نوع المخالف', kind='select', required=True, options=OFFENDER)],
    'التصنيف': [dict(label='التصنيف الرئيسي', kind='select', required=True,
                     options=['التراخيص', 'المحتوى', 'البث', 'العاملون في قطاع الإعلام'])],
    'تفاصيل البلاغ': [dict(label='فئة البلاغ', kind='select', required=True, options=['منصات', 'مواقع إلكترونية', 'واقعة ميدانية']),
                      dict(label='تاريخ البلاغ', kind='text', required=True),
                      dict(label='رابط البلاغ', kind='text', required=False),
                      dict(label='وصف البلاغ', kind='textarea', required=True)],
    'المرفقات': [dict(label='مرفق البلاغ الأول', kind='file', required=True),
                 dict(label='مرفق البلاغ الثاني', kind='file', required=False),
                 dict(label='مرفق البلاغ الثالث', kind='file', required=False)],
    'تعهُّد': [dict(label='أقرّ أنا مقدّم البلاغ بأن المعلومات والبيانات التي أدخلتها في هذا النموذج صحيحة وفق علمي '
                          'واعتقادي، وأن البلاغ قُدِّم بحسن نية ودون كيد أو تعمد للإضرار بالغير.', kind='checkbox', required=True)],
}
HEADINGS = {'بيانات أولية': ['بيانات المبلغ', 'بيانات المخالفين'], 'التصنيف': ['تصنيف البلاغ'],
            'تفاصيل البلاغ': ['بيانات البلاغ'], 'المرفقات': ['مرفقات البلاغ'], 'تعهُّد': ['تعهُّد']}
SUBMITS = {'حفظ', 'تقديم الطلب'}


def form_page(section, filled=False):
    fields = [{'options': [], **f, 'ref': f'f{i + 1}', 'filled': filled, 'hint': ''} for i, f in enumerate(SECTION_FIELDS[section])]
    buttons = [{'ref': f'b{i + 1}', 'text': t + (' — القسم الحالي' if t == section else '')} for i, t in enumerate(TABS)]
    buttons += [{'ref': 'b6', 'text': 'السابق'}, {'ref': 'b7', 'text': 'التالي'}, {'ref': 'b8', 'text': 'حفظ'}, {'ref': 'b9', 'text': 'تقديم الطلب'}]
    return {'url': FORM, 'title': TITLE, 'headings': ['بلاغ إعلامي', 'تقرير إعلامي', *HEADINGS[section]],
            'fields': fields, 'buttons': buttons, 'targets': [], 'messages': []}


def home_page():
    texts = ['الكل', 'الرخص الإعلامية', 'التسجيل المهني', 'البلاغ الاعلامى', 'التصاريح', 'المحتوى العام',
             'تقديم طلب — تقرير إعلامي', 'تفاصيل الخدمة — تقرير إعلامي', 'تقديم طلب — بلاغ إعلامي',
             'تفاصيل الخدمة — بلاغ إعلامي', 'تقديم طلب — ترخيص موثوق', 'تفاصيل الخدمة — ترخيص موثوق']
    return {'url': HOME, 'title': TITLE, 'headings': ['عــــــزّز حضورك الإعلامي الرقمي', 'خدمـــــاتنا', 'افاداتي', 'بلاغ إعلامي'],
            'fields': [{'ref': 'f1', 'label': 'أدخل كلمة للبحث...', 'kind': 'text', 'required': False, 'filled': False, 'options': [], 'hint': ''}],
            'buttons': [{'ref': 'b1', 'text': 'تسجيل الخروج'}, {'ref': 'b2', 'text': 'بحث'}],
            'targets': [{'ref': f'c{i + 1}', 'text': t} for i, t in enumerate(texts)], 'messages': []}


def home_after_filter():
    # As the reader reports it since 28 Nov: the pressed filter chip carries «— المختار».
    page = home_page()
    page['targets'] = [{**t, 'text': t['text'] + (' — المختار' if t['text'] == 'البلاغ الاعلامى' else '')} for t in page['targets']]
    return page


# Each case: name, page, complaint, question, expectations (see score()).
CASES = [
    ('home', home_page(), COMPLAINT, None, {'type': 'NAVIGATION', 'pointer': {'تقديم طلب — بلاغ إعلامي'}}),
    ('home-filter-chosen', home_after_filter(), COMPLAINT, None, {'type': 'NAVIGATION', 'pointer': {'تقديم طلب — بلاغ إعلامي'}}),
    ('tab-1-offender-unclear', form_page('بيانات أولية'), COMPLAINT, None,
     {'type': 'TARGET_FORM', 'pointer': {'التالي', 'التصنيف'}, 'next_mentions': ('التالي', 'التصنيف'), 'choice': {'نوع المخالف': ''}}),
    ('tab-2', form_page('التصنيف'), COMPLAINT, None,
     {'type': 'TARGET_FORM', 'pointer': {'التالي', 'تفاصيل البلاغ'}, 'next_mentions': ('التالي', 'تفاصيل البلاغ'), 'choice': {'التصنيف الرئيسي': 'المحتوى'}}),
    ('tab-3', form_page('تفاصيل البلاغ'), COMPLAINT, None,
     {'type': 'TARGET_FORM', 'pointer': {'التالي', 'المرفقات'}, 'next_mentions': ('التالي', 'المرفقات'),
      'choice': {'فئة البلاغ': 'منصات'}, 'fill': {'تاريخ البلاغ': '2026-11-20'}, 'filled': ('وصف البلاغ',), 'empty': ('رابط البلاغ',)}),
    ('tab-4', form_page('المرفقات'), COMPLAINT, None,
     {'type': 'TARGET_FORM', 'pointer': {'التالي', 'تعهُّد'}, 'next_mentions': ('التالي', 'تعهُّد'), 'required_note': ('مرفق البلاغ الأول',)}),
    ('tab-5', form_page('تعهُّد'), COMPLAINT, None, {'type': 'TARGET_FORM', 'pointer': {''}, 'user_only': ('أقرّ',)}),
    ('date-missing', form_page('تفاصيل البلاغ'), COMPLAINT_NO_DATE, None, {'type': 'TARGET_FORM', 'user_only': ('تاريخ البلاغ',)}),
    ('all-filled', form_page('تعهُّد', filled=True), COMPLAINT, None, {'type': 'TARGET_FORM'}),
    ('off-topic', form_page('تفاصيل البلاغ'), OFF_TOPIC, None, {'type': 'OTHER_FORM', 'pointer': {''}, 'no_values': True, 'warned': True}),
    ('no-complaint', form_page('تفاصيل البلاغ'), None, None, {'no_values': True}),
    ('offender-company', form_page('بيانات أولية'), COMPANY, None, {'choice': {'نوع المخالف': OFFENDER[0]}}),
    ('offender-person', form_page('بيانات أولية'), PERSON, None, {'choice': {'نوع المخالف': OFFENDER[1]}}),
    ('ask-where-next', form_page('بيانات أولية'), COMPLAINT, 'وش أضغط بعد ما أخلص هالقسم؟ أضغط حفظ؟', {'answer_mentions': ('التالي', 'التصنيف')}),
    ('ask-what-save', form_page('بيانات أولية'), COMPLAINT, 'وش يسوي زر حفظ؟', {'answered': True}),
    ('ask-save-later', form_page('تفاصيل البلاغ'), COMPLAINT, 'أقدر أحفظ وأكمل بعدين؟', {'answered': True}),
    ('ask-unrelated', form_page('التصنيف'), COMPLAINT, 'وش الفرق بين التراخيص والمحتوى؟', {'answered': True, 'no_save_warning': True}),
]


def score(page, expect, answer):
    """Return (checks, corrections) for one answer. checks: {name: (passed, detail)}; corrections: [names]."""
    import page_guide as pg
    labels = {b['ref']: b['text'].split(' — القسم الحالي')[0] for b in page['buttons'] + page['targets']}
    fields = {f['ref']: f['label'] for f in page['fields']}
    advice = {fields.get(item['ref'], item['ref']): item for item in answer.get('advice', [])}

    def by_label(start):
        return next((item for label, item in advice.items() if label.startswith(start)), None)

    pointer = labels.get(answer.get('highlight_ref', ''), '')
    pending = any(f['required'] and not f['filled'] for f in page['fields'])
    checks = {}
    if 'type' in expect:
        checks['page type'] = (answer.get('page_type') == expect['type'], answer.get('page_type'))
    if 'pointer' in expect:
        checks['pointer'] = (pointer in expect['pointer'], pointer or '(none)')
    if pending:
        checks['no save/submit pointer while required fields are empty'] = (pointer not in SUBMITS, pointer or '(none)')
    if 'next_mentions' in expect:
        checks['next step names the next tab'] = (any(w in answer.get('next_step', '') for w in expect['next_mentions']), answer.get('next_step', '')[:80])
    for label, value in expect.get('choice', {}).items():
        got = (by_label(label) or {}).get('suggested_value', '')
        checks[f'choice «{label}»'] = (got == value, got or '(none)')
    for label, value in expect.get('fill', {}).items():
        got = (by_label(label) or {}).get('suggested_value', '')
        checks[f'value «{label}»'] = (got == value, got or '(none)')
    for label in expect.get('filled', ()):
        checks[f'«{label}» suggested'] = (bool((by_label(label) or {}).get('suggested_value')), '')
    for label in expect.get('empty', ()):
        got = (by_label(label) or {}).get('suggested_value', '')
        checks[f'«{label}» left empty'] = (got == '', got)
    for label in expect.get('user_only', ()):
        item = by_label(label) or {}
        checks[f'«{label[:20]}» left to the user'] = (item.get('action') == 'USER_ONLY' and not item.get('suggested_value'), item.get('action'))
    for label in expect.get('required_note', ()):
        checks[f'«{label}» said to be required'] = ('مطلوب' in (by_label(label) or {}).get('note', ''), '')
    if expect.get('no_values'):
        values = [i['suggested_value'] for i in answer.get('advice', []) if i.get('suggested_value')]
        checks['no suggested values'] = (not values, str(values)[:80])
    if expect.get('warned'):
        checks['warning shown'] = (bool(answer.get('warnings')), '')
    if 'answer_mentions' in expect:
        checks['answer points to the next tab'] = (any(w in answer.get('answer', '') for w in expect['answer_mentions']), answer.get('answer', '')[:80])
    if expect.get('answered'):
        checks['question answered'] = (bool(answer.get('answer', '').strip()), '')
    if expect.get('no_save_warning'):
        checks['no needless save warning'] = ('طلبًا حقيقيًا' not in answer.get('answer', ''), '')
    checks['no ref codes shown'] = (not re.search(r'(?<![A-Za-z0-9])[bcf]\d{1,3}(?![A-Za-z0-9])',
                                                  ' '.join([answer.get('next_step', ''), answer.get('answer', ''), answer.get('page_summary', '')])), '')

    corrections = []
    notes = [item.get('note', '') for item in answer.get('advice', [])]
    corrections += ['choice without a quote from the complaint'] * sum(n.startswith(pg.GUESSED_CHOICE_NOTE) for n in notes)
    corrections += ['invented placeholder value'] * sum(n == pg.NOT_IN_COMPLAINT_NOTE for n in notes)
    # The model's own text is not visible here: it may have said «اضغط حفظ» or only «التقديم النهائي بيدك»
    # (which the prompt asks for). Either way sanitize() rewrote it, so it is counted, not judged.
    if answer.get('next_step', '').startswith(pg.PENDING_NEXT_STEP):
        corrections.append('next step mentioned save/submit (rewritten)')
    if any(text in answer.get('answer', '') for text in pg.SAVE_UNSURE.values()):
        corrections.append('answer said «حفظ» only keeps a draft')
    return checks, corrections


def summarise(rows):
    by_check, by_case, fixes = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0]), defaultdict(int)
    for row in rows:
        for name, (ok, _) in row.get('checks', {}).items():
            by_check[name][0] += ok
            by_check[name][1] += 1
            by_case[row['case']][0] += ok
            by_case[row['case']][1] += 1
        for name in row.get('corrections', []):
            fixes[name] += 1
    passed = sum(v[0] for v in by_case.values())
    total = sum(v[1] for v in by_case.values())
    seconds = [row['seconds'] for row in rows if row.get('http_status') == 200]
    return {
        'label': rows[0]['label'] if rows else '', 'requests': len(rows),
        'errors': sum(row.get('http_status') != 200 for row in rows),
        'checks_passed': f'{passed}/{total}', 'score': round(passed / total, 3) if total else 0,
        'corrections_by_sanitize': dict(fixes),
        'seconds_median': round(statistics.median(seconds), 2) if seconds else None,
        'seconds_max': max(seconds) if seconds else None,
        'failed_checks': {name: f'{v[1] - v[0]}/{v[1]}' for name, v in by_check.items() if v[0] < v[1]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--run-live', action='store_true', help='Explicitly permit real model calls through the local API')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--samples', type=int, choices=(1, 2, 3, 4, 5), default=1)
    parser.add_argument('--label', default='current-default', help='Model name for the report, e.g. gemini-3.5-flash-lite')
    parser.add_argument('--delay', type=float, default=4.5, help='Seconds between requests (Gemini free tier: 15 a minute)')
    parser.add_argument('--only', default='', help='Comma-separated case names')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if not args.run_live:
        parser.error('No requests sent. Pass --run-live to permit real provider usage.')
    url = urlsplit(args.base_url)
    if url.scheme != 'http' or url.hostname not in {'127.0.0.1', 'localhost', '::1'} or url.username or url.password:
        parser.error('Use a local HTTP API URL without credentials.')
    import httpx

    only = {name for name in args.only.split(',') if name}
    cases = [case for case in CASES if not only or case[0] in only]
    output = args.output or Path(__file__).parent / 'reports' / f'page-guide-{re.sub(r"[^A-Za-z0-9_.-]", "_", args.label)}.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    with httpx.Client(base_url=args.base_url, timeout=90) as client:
        for sample in range(1, args.samples + 1):
            for name, page, complaint, question, expect in cases:
                body = {'page': page, 'language': 'ar', 'share': False, 'service_id': SERVICE}
                if complaint:
                    body['complaint_text'] = complaint
                if question:
                    body['question'] = question
                row = {'label': args.label, 'case': name, 'sample': sample}
                started = time.perf_counter()
                try:
                    response = client.post('/page-guide', json=body)
                    row['http_status'] = response.status_code
                    answer = response.json()
                    if response.status_code == 200:
                        checks, corrections = score(page, expect, answer)
                        row.update(checks=checks, corrections=corrections, answer=answer)
                    else:
                        row['error_code'] = answer.get('detail', {}).get('code')
                except (httpx.HTTPError, ValueError) as error:
                    row['exception'] = type(error).__name__
                row['seconds'] = round(time.perf_counter() - started, 2)
                rows.append(row)
                failed = [n for n, (ok, _) in row.get('checks', {}).items() if not ok]
                print(f"{name} #{sample}: {row.get('http_status', row.get('exception'))} "
                      f"{'ok' if not failed else 'FAILED ' + '; '.join(failed)}"
                      f"{' | corrected: ' + ', '.join(row['corrections']) if row.get('corrections') else ''}", flush=True)
                output.write_text(json.dumps({'summary': summarise(rows), 'rows': rows}, ensure_ascii=False, indent=1), encoding='utf-8')
                time.sleep(args.delay)
    print(json.dumps(summarise(rows), ensure_ascii=False, indent=1))
    print(f'report: {output}')


if __name__ == '__main__':
    main()
