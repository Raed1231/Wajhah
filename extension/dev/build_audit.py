"""Build a coverage audit to paste into any page's DevTools console (or run through a browser tool).

It reuses the extension's own button and link readers from content.js, then checks four rules on the
live page and prints a JSON report:
  missing      - visible buttons/links that mention complaints, reports, services or "start" but
                 would not reach the model (cut by a limit, or dropped as a duplicate)
  ambiguous    - several same-named buttons that reach the model without anything telling them apart
  capHit       - a limit was reached, so something may have been cut
  unresolvable - items the panel could not point at

    python extension/dev/build_audit.py > /tmp/audit.js
"""
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / 'content.js').read_text(encoding='utf-8')


def block(start):
    i = SRC.index(start)
    depth = 0
    for k in range(SRC.index('{', i), len(SRC)):
        depth += {'{': 1, '}': -1}.get(SRC[k], 0)
        if depth == 0:
            return SRC[i:k + 1]


def line(start):
    i = SRC.index(start)
    return SRC[i:SRC.index('\n', i)]


AUDIT = r'''
const buttons = collectButtons();
const targets = collectTargets(buttons.map((b) => b.text));
const sent = [...buttons, ...targets];
const KEY = /شكو|بلاغ|تقديم|ابدأ|ابدا|طلب|الخدمات الإلكترونية|خدماتنا|complain|report|submit|apply|start/i;
const clickables = [...document.querySelectorAll('a[href], button, [role=button], [role=link], [onclick], input[type=submit], input[type=button]')]
  .filter((el) => isVisible(el) && !el.closest(CONSENT)).map((el) => ({ el, text: squash(el.tagName === 'INPUT' ? el.value : el.textContent, 80) })).filter((x) => x.text);
const represented = (text) => sent.some((s) => s.text === text || s.text.startsWith(text + ' — '));
const important = clickables.filter((x) => KEY.test(x.text) && x.text.length < 60);
const missing = [...new Set(important.filter((x) => !represented(x.text)).map((x) => x.text))];
const pageCount = (text) => clickables.filter((x) => x.text === text && !x.el.closest(PAGE_CHROME)).length;
const ambiguous = [...new Set(important.map((x) => x.text))].filter((text) => pageCount(text) > 1 && sent.some((s) => s.text === text) && !sent.some((s) => s.text.startsWith(text + ' — ')));
const unresolvable = sent.filter((s) => { const el = document.querySelector('[' + REF + '="' + s.ref + '"]'); return !el || !isVisible(el); }).length;
return JSON.stringify({ page: location.host + location.pathname, buttons: buttons.length, targets: targets.length,
  capHit: buttons.length >= MAX_BUTTONS || targets.length >= MAX_TARGETS, missing, ambiguous, unresolvable }, null, 2);
'''

parts = [line('const INVISIBLE'), line('const squash'), 'let seq = 0;', line('const REF'), block('function isVisible'), block('function refFor'),
         line('const CONSENT'), line('const PAGE_CHROME'), line('const MAX_BUTTONS'), line('const MAX_TARGETS'),
         block('function cardTitle'), block('function collectButtons'), block('function collectTargets')]
print('(() => {\n' + '\n'.join(parts) + AUDIT + '})()')
