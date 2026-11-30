"""What the extension has seen of the authorities' own pages, shared by users who opted in.

Only page *structure* is kept: field labels, kinds, whether required, list options and length
limits, the page title and headings, and which link led to the next page. Never what anyone
typed, never the complaint text, never the URL query. Contributors are counted through a salted
hash of a random install id, so the store can tell "three people saw this" without knowing who.

Lists that change the form are kept as a tree: "picking «فرد» in «نوع المخالف» brings up رقم الهوية…".
The pick is only kept when it changed the form, never for lists about the person (gender, nationality…),
and only with the same salted hash, so the tree says what the form does, not who picked what.

Text that could be personal (a heading such as "مرحبًا محمد") is only shown to others once
MIN_CONTRIBUTORS different installs have seen exactly the same text.

The store is a local SQLite file. That suits running Wajhah on one machine; a hosted deployment
needs a hosted database instead (serverless file systems are wiped between requests).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

DB_PATH = Path(os.getenv('WAJHAH_OBSERVATIONS_DB', Path(__file__).resolve().parent / 'data' / 'observations.sqlite3'))
ENABLED = os.getenv('WAJHAH_OBSERVATIONS', 'on').lower() not in ('0', 'off', 'false', 'no')
# One install is enough on a single developer machine; a public deployment should raise this.
MIN_CONTRIBUTORS = max(1, int(os.getenv('WAJHAH_OBSERVATIONS_MIN_CONTRIBUTORS', '1')))
SALT = os.getenv('WAJHAH_OBSERVATIONS_SALT', 'wajhah-local')

_lock = threading.Lock()
_ID_SEGMENT = re.compile(r'^(\d+|[0-9a-f]{8,}|[0-9a-f-]{20,})$', re.I)
_LONG_DIGITS = re.compile(r'\d{6,}|@')
_PLACEHOLDER = re.compile(r'^\W*(اختر|اختار|حدد|select|choose)\b', re.I)


def _nfc(text) -> str:
    # The same word can arrive with its marks in another order (تعهُّد: damma+shadda or shadda+damma, 28 Nov):
    # one canonical form, so one tab is not counted twice.
    return unicodedata.normalize('NFC', str(text or ''))


def _now() -> str:
    # Microseconds, so a form that changes within the same second still sorts as newer.
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def page_key(url: str) -> tuple[str, str] | None:
    """host and path with record ids folded, so /tickets/123 and /tickets/456 are one page."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ('https', 'http') or not parts.hostname:
        return None
    segments = [(':id' if _ID_SEGMENT.match(segment) else segment) for segment in parts.path.split('/')]
    return parts.hostname.lower(), ('/'.join(segments) or '/')


def contributor_hash(install_id: str) -> str:
    return hashlib.sha256((SALT + ':' + install_id).encode()).hexdigest()[:32]


SCHEMA = 3  # 2: forms split into sections (tabs/steps) and tagged with the Wajhah service; 3: branches
LIST_KINDS = frozenset({'select', 'radio', 'checkbox'})
ANY_CHOICE = '(أي خيار)'  # a list whose choices come from the authority's server: what any pick brings up
# Lists whose pick says something about the person, not about the form (the panel drops them too).
PERSONAL_CHOICE = re.compile(r'جنس|الجنسية|الحالة الاجتماعية|ديانة|العمر|تاريخ الميلاد|gender|\bsex\b|nationality|marital|religion|\bage\b', re.I)


def _connect() -> sqlite3.Connection:
    """One row per distinct shape of a page section, not per visit: seeing the same form again only
    updates its counters; a changed section adds a new shape, which then becomes the one shown.

    A form in tabs ("بيانات أولية", "التصنيف", "المرفقات") is one page with several sections; each
    section keeps its own shapes, so moving between tabs is not mistaken for the form changing."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    version = connection.execute('PRAGMA user_version').fetchone()[0]
    if version < 2:
        _migrate(connection)
    if version < 3:
        connection.executescript('''
            -- "Picking `option` in the list `control` of this section brought up the fields in `adds`."
            CREATE TABLE IF NOT EXISTS branches (host TEXT, path TEXT, service_id TEXT, section TEXT, control TEXT,
                option TEXT, signature TEXT, adds TEXT, contributor TEXT, last_seen TEXT,
                PRIMARY KEY (host, path, service_id, section, control, option, signature, contributor));
        ''')
        connection.execute(f'PRAGMA user_version = {SCHEMA}')
        connection.commit()
    return connection


def _migrate(connection: sqlite3.Connection) -> None:
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for name in ('shapes', 'shape_seen_by', 'steps'):
        if name in tables:
            connection.execute(f'ALTER TABLE {name} RENAME TO {name}_v1')
    connection.executescript('''
        CREATE TABLE shapes (
            host TEXT NOT NULL, path TEXT NOT NULL, service_id TEXT NOT NULL, section TEXT NOT NULL,
            signature TEXT NOT NULL, page_type TEXT NOT NULL, structure TEXT NOT NULL,
            first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, times_seen INTEGER NOT NULL,
            PRIMARY KEY (host, path, service_id, section, signature));
        -- who confirmed a shape, a text or a step: a salted hash per install, one row each at most
        CREATE TABLE shape_seen_by (host TEXT, path TEXT, service_id TEXT, section TEXT, signature TEXT, contributor TEXT,
            PRIMARY KEY (host, path, service_id, section, signature, contributor));
        CREATE TABLE IF NOT EXISTS texts_seen_by (host TEXT, path TEXT, text TEXT, contributor TEXT,
            PRIMARY KEY (host, path, text, contributor));
        CREATE TABLE steps (host TEXT, path TEXT, service_id TEXT, from_host TEXT, from_path TEXT, came_by TEXT,
            contributor TEXT, last_seen TEXT, PRIMARY KEY (host, path, service_id, from_host, from_path, came_by, contributor));
    ''')
    # Rows from before sections existed carry no section and no service; they stay usable.
    if 'shapes' in tables:
        connection.execute("INSERT INTO shapes SELECT host, path, '', '', signature, page_type, structure, first_seen, last_seen, times_seen FROM shapes_v1")
        connection.execute("INSERT INTO shape_seen_by SELECT host, path, '', '', signature, contributor FROM shape_seen_by_v1")
        connection.execute("INSERT INTO steps SELECT host, path, '', from_host, from_path, came_by, contributor, last_seen FROM steps_v1")
        connection.executescript('DROP TABLE shapes_v1; DROP TABLE shape_seen_by_v1; DROP TABLE steps_v1;')
    connection.execute('PRAGMA user_version = 2')
    connection.commit()


SECTION_MARK = ' — القسم الحالي'


def _section(snapshot) -> str:
    """The tab or step the page is on, as the extension marks it ("التصنيف — القسم الحالي")."""
    for item in (*snapshot.targets, *snapshot.buttons):
        if item.text.endswith(SECTION_MARK):
            return _nfc(item.text[:-len(SECTION_MARK)].strip())[:80]
    return ''


_MARKUP = re.compile(r'<[^>]*>')
_NOT_A_LABEL = {'false', 'true', 'null', 'undefined', 'nan'}


def _options(options) -> list:
    # An older extension read a picked Choices.js list as its one chosen item, written as markup
    # ("<span>Individual - فرد</span>"): that is the user's pick, not the list. Never kept.
    if any(_MARKUP.search(option) for option in options):
        return []
    return [option for option in options if option.strip()][:40]


def _hint(text, label='') -> str:
    """What the page says to write in a field ("https://", "YYYY-MM-DD"): kept unless it could be someone's data."""
    text = _nfc(' '.join(str(text or '').split()))[:120]
    if not text or text == _nfc(label) or _LONG_DIGITS.search(text) or _MARKUP.search(text):
        return ''
    return text


def _structure(snapshot) -> dict:
    fields = [{'label': _nfc(field.label), 'kind': field.kind, 'required': field.required,
               'options': [_nfc(option) for option in _options(field.options)],
               'max_length': field.max_length, 'hint': _hint(field.hint, field.label)} for field in snapshot.fields
              if field.label.strip() and field.label.strip().lower() not in _NOT_A_LABEL]
    return {'title': snapshot.title, 'headings': list(snapshot.headings)[:6], 'fields': fields}


def _signature(structure: dict) -> str:
    """The form's shape without free text, so a greeting with someone's name does not split it."""
    shape = [(field['label'], field['kind'], field['required'], tuple(field['options'])) for field in structure['fields']]
    return hashlib.sha256(json.dumps(shape, ensure_ascii=False).encode()).hexdigest()[:24]


def _known(connection, host, path, service_id, section) -> tuple[dict, set]:
    """For one section: the choices each list was seen with, and the labels of fields some pick brings up."""
    choices: dict[tuple, list] = {}
    for (structure,) in connection.execute('SELECT structure FROM shapes WHERE host=? AND path=? AND service_id=? AND section=? '
                                           'ORDER BY last_seen DESC', (host, path, service_id, section)):
        for field in json.loads(structure)['fields']:
            if field['options']:
                choices.setdefault((field['label'], field['kind']), field['options'])
    revealed = set()
    for (adds,) in connection.execute('SELECT adds FROM branches WHERE host=? AND path=? AND service_id=? AND section=?',
                                      (host, path, service_id, section)):
        revealed.update((field['label'], field['kind']) for field in json.loads(adds))
    return choices, revealed


def _checked_branch(branch: dict | None, structure: dict, choices: dict) -> tuple[str, str, list] | None:
    """The branch the extension reported, if the page backs it: a real list, one of its real choices, fields that
    are on the page. Lists about the person are never kept."""
    if not branch:
        return None
    fields = {field['label']: field for field in structure['fields']}
    control = fields.get(branch.get('control', ''))
    if not control or control['kind'] not in LIST_KINDS or PERSONAL_CHOICE.search(control['label']):
        return None
    option = branch.get('option', '')
    known = control['options'] or choices.get((control['label'], control['kind']), [])
    if not (option in known or (control['kind'] == 'checkbox' and option == 'نعم')):
        return None
    adds = [fields[label] for label in dict.fromkeys(branch.get('adds') or []) if label in fields and label != control['label']]
    return control['label'], option, adds


_ERROR_PATH = re.compile(r'/(error|errors|404|500|notfound|not-found|oops)(/|$)', re.I)
_ERROR_TEXT = re.compile(r'حدث خطأ|خطأ أثناء|الصفحة غير موجودة|الصفحة المطلوبة غير متوفرة|page not found|an error occurred|something went wrong|\b40[34]\b|\b50[0-3]\b', re.I)


def _error_page(key, snapshot=None) -> bool:
    """The site's own error page (tawasul.moe.gov.sa/Error, 28 Nov): not a step on the way, not part of the form."""
    if key and _ERROR_PATH.search(key[1]):
        return True
    if snapshot is None or snapshot.fields:
        return False
    return any(_ERROR_TEXT.search(text or '') for text in (snapshot.title, *snapshot.headings[:4]))


def record(snapshot, result: dict, install_id: str, came_from: dict | None = None, service_id: str = '',
           branch: dict | None = None) -> bool:
    """Note one visit. Never raises: the guide must work even when this cannot."""
    if not ENABLED or not install_id:
        return False
    key = page_key(snapshot.url)
    if key is None or _error_page(key, snapshot):
        return False  # a page that failed teaches nothing about the form, and is no step towards it
    structure = _structure(snapshot)
    section = _section(snapshot)
    structure['section'] = section
    pressable = {item.ref: item.text for item in (*snapshot.buttons, *snapshot.targets)}
    structure['next_click'] = pressable.get(result.get('highlight_ref') or '', '') if result.get('page_type') == 'NAVIGATION' else ''
    who, now = contributor_hash(install_id), _now()
    previous = page_key(came_from['url']) if came_from and came_from.get('url') else None
    if previous and _error_page(previous):
        previous = None  # "back to the home page" from an error page is not the way to the form
    if previous == key and not (result.get('page_type') == 'TARGET_FORM' and (came_from or {}).get('step')):
        # The same address: a step only when presses on it brought up the form itself (selfservice.hrsd.gov.sa opens
        # «طلب جديد» on /complaints, after «العمل» and the service, without changing the address).
        previous = None
    try:
        with _lock, _connect() as connection:
            choices, revealed = _known(connection, *key, service_id or '', section)
            picked = _checked_branch(branch, structure, choices)
            if picked:
                revealed.update((field['label'], field['kind']) for field in picked[2])
            # The section's own shape: without the fields a pick brought up (those live in the branch), and with
            # the choices of lists that only show them while open, so neither splits one form into "versions".
            structure['fields'] = [field if field['options'] or field['kind'] not in LIST_KINDS
                                   else {**field, 'options': choices.get((field['label'], field['kind']), [])}
                                   for field in structure['fields'] if (field['label'], field['kind']) not in revealed]
            signature = _signature(structure)
            where = (*key, service_id or '', section, signature)
            if picked:
                adds = json.dumps(picked[2], ensure_ascii=False)
                connection.execute('INSERT OR REPLACE INTO branches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                                   (*key, service_id or '', section, picked[0], picked[1],
                                    hashlib.sha256(adds.encode()).hexdigest()[:24], adds, who, now))
            known = connection.execute('SELECT 1 FROM shapes WHERE host=? AND path=? AND service_id=? AND section=? AND signature=?', where).fetchone()
            if known:
                # The same form again: nothing new to keep, only that it is still there.
                connection.execute('UPDATE shapes SET last_seen=?, times_seen=times_seen+1, page_type=?, structure=? '
                                   'WHERE host=? AND path=? AND service_id=? AND section=? AND signature=?',
                                   (now, result.get('page_type', 'INFO'), json.dumps(structure, ensure_ascii=False), *where))
            else:
                connection.execute('INSERT INTO shapes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)',
                                   (*where, result.get('page_type', 'INFO'), json.dumps(structure, ensure_ascii=False), now, now))
            connection.execute('INSERT OR IGNORE INTO shape_seen_by VALUES (?, ?, ?, ?, ?, ?)', (*where, who))
            for text in {structure['title'], *structure['headings'], section} - {''}:
                connection.execute('INSERT OR IGNORE INTO texts_seen_by VALUES (?, ?, ?, ?)', (*key, text, who))
            if previous:
                connection.execute('INSERT OR REPLACE INTO steps VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                                   (*key, service_id or '', *previous, (came_from or {}).get('step', '')[:120], who, now))
        return True
    except (sqlite3.Error, OSError):
        return False


def record_map(url: str, form_map: dict, install_id: str, service_id: str = '') -> int:
    """Keep the branches of a form map the extension read from the page's form library. Returns how many.

    A branch needs a real list of the map (or of another branch) and one of its choices; lists about the person
    are never kept. Like everything else here, it is shown to others only after MIN_CONTRIBUTORS installs."""
    if not ENABLED or not install_id or not form_map:
        return 0
    key = page_key(url)
    if key is None:
        return 0
    form_map = json.loads(_nfc(json.dumps(form_map, ensure_ascii=False)))
    lists = {}
    for field in [*form_map.get('fields', []), *(add for branch in form_map.get('branches', []) for add in branch.get('adds', []))]:
        if field.get('kind') in LIST_KINDS:
            lists.setdefault(field['label'], set()).update(field.get('options') or [])
            if field.get('options_from_server'):
                lists[field['label']].add(ANY_CHOICE)
            if field.get('kind') == 'checkbox':
                lists[field['label']].add('نعم')
    who, now, kept = contributor_hash(install_id), _now(), 0
    try:
        with _lock, _connect() as connection:
            for branch in form_map.get('branches', [])[:80]:
                control, option = branch.get('control', ''), branch.get('option', '')
                if control not in lists or option not in lists[control] or PERSONAL_CHOICE.search(control):
                    continue
                adds = [{'label': add['label'], 'kind': add['kind'], 'required': bool(add.get('required')),
                         'options': _options(add.get('options') or []), 'max_length': add.get('max_length'),
                         'hint': _hint(add.get('hint'), add['label'])}
                        for add in branch.get('adds', [])[:40] if add.get('label', '').strip().lower() not in _NOT_A_LABEL]
                if not adds:
                    continue
                text = json.dumps(adds, ensure_ascii=False)
                connection.execute('INSERT OR REPLACE INTO branches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                                   (*key, service_id or '', (branch.get('section') or '')[:80], control, option,
                                    hashlib.sha256(text.encode()).hexdigest()[:24], text, who, now))
                kept += 1
        return kept
    except (sqlite3.Error, OSError):
        return 0


def _query(sql: str, args: tuple) -> list[sqlite3.Row]:
    if not ENABLED or not DB_PATH.exists():
        return []
    try:
        with _lock, _connect() as connection:
            connection.row_factory = sqlite3.Row
            return connection.execute(sql, args).fetchall()
    except (sqlite3.Error, OSError):
        return []


NOT_A_FORM = ('NAVIGATION', 'INFO', 'LOGIN')


def _page_view(host: str, path: str, page_type: str | None = None, service_id: str | None = None) -> dict:
    """One page as enough different installs have confirmed it: for each section (tab or step), its
    most recently seen shape, in the order the sections were first met."""
    sql = ('SELECT s.*, COUNT(b.contributor) AS contributors FROM shapes s JOIN shape_seen_by b '
           'USING (host, path, service_id, section, signature) WHERE s.host=? AND s.path=?')
    args: list = [host, path]
    if service_id is not None:
        sql += ' AND s.service_id=?'
        args.append(service_id)
    rows = [{**dict(row), 'section': _nfc(row['section'])}
            for row in _query(sql + ' GROUP BY s.host, s.path, s.service_id, s.section, s.signature HAVING contributors >= ? '
                              'ORDER BY s.last_seen DESC', (*args, MIN_CONTRIBUTORS))]
    if not rows:
        return {}
    if service_id is None:
        # Several services' rows on one page: use the one seen last.
        service_id = rows[0]['service_id']
        rows = [row for row in rows if row['service_id'] == service_id]
    if page_type:
        # A page that is a list first and the form after a few presses, at one address (selfservice.hrsd.gov.sa
        # /complaints): its list shape is not a newer version of the form.
        rows = [row for row in rows if row['page_type'] not in NOT_A_FORM]
    latest: dict[str, sqlite3.Row] = {}
    versions: dict[str, int] = {}
    first: dict[str, str] = {}
    for row in rows:  # newest first
        latest.setdefault(row['section'], row)
        versions[row['section']] = versions.get(row['section'], 0) + 1
        first[row['section']] = min(first.get(row['section'], row['first_seen']), row['first_seen'])
    if page_type and not any(row['page_type'] == page_type for row in latest.values()):
        return {}
    # A section the model judged to be a different matter (OTHER_FORM) is not part of this form.
    keep = [section for section in sorted(latest, key=lambda name: first[name])
            if not page_type or latest[section]['page_type'] == page_type]
    safe = {_nfc(row['text']) for row in _query('SELECT text, COUNT(contributor) AS n FROM texts_seen_by WHERE host=? AND path=? '
                                          'GROUP BY text HAVING n >= ?', (host, path, MIN_CONTRIBUTORS))
            if not _LONG_DIGITS.search(row['text'])}
    newest = max((latest[section] for section in keep), key=lambda row: row['last_seen'])
    structure = json.loads(newest['structure'])
    fields, sections = [], []
    # A list that loads its choices only when opened (Form.io on e.gmedia.gov.sa) is seen both ways. A later
    # visit that did not open it must not hide choices an earlier visit read: take them from the newest
    # version of the same section that has them.
    known_choices: dict[tuple, list] = {}
    # Rows of this service first, then untagged ones (the same page reached without a hand-off from Wajhah).
    untagged = [{'section': _nfc(row['section']), 'structure': row['structure']}
                for row in _query("SELECT section, structure FROM shapes WHERE host=? AND path=? AND service_id='' ORDER BY last_seen DESC",
                                  (host, path))] if service_id else []
    for row in [*rows, *untagged]:  # newest first
        for field in json.loads(row['structure'])['fields']:
            if field['options']:
                known_choices.setdefault((row['section'], field['label'], field['kind']), field['options'])
    # What each pick brings up, as enough installs reported it: the newest version per list and choice.
    tree: dict[tuple, dict] = {}
    for row in _query('SELECT section, control, option, adds, COUNT(contributor) AS n, MAX(last_seen) AS seen FROM branches '
                      "WHERE host=? AND path=? AND service_id IN (?, '') GROUP BY section, control, option, signature HAVING n >= ? "
                      'ORDER BY MAX(service_id = ?) DESC, seen DESC', (host, path, service_id, MIN_CONTRIBUTORS, service_id)):
        tree.setdefault((_nfc(row['section']), _nfc(row['control'])), {}).setdefault(_nfc(row['option']), json.loads(row['adds']))
    revealed = {(section, field['label'], field['kind']) for (section, _), picks in tree.items()
                for adds in picks.values() for field in adds}
    for section in keep:
        section_fields = []
        for field in json.loads(latest[section]['structure'])['fields']:
            if (section, field['label'], field['kind']) in revealed:
                continue  # seen before its branch was known: it belongs under the pick that brings it up
            if not field['options']:
                field = {**field, 'options': known_choices.get((section, field['label'], field['kind']), [])}
            section_fields.append(_with_branches(field, section, tree))
        name = section if section in safe else ''
        if section and section_fields:
            sections.append(name)
        fields.extend({**field, 'section': name} for field in section_fields)
    return {
        'title': structure['title'] if structure['title'] in safe else '',
        'headings': [heading for heading in structure['headings'] if heading in safe],
        'fields': fields[:60],
        'sections': [name for name in sections if name],
        'service_id': service_id,
        'contributors': max(latest[section]['contributors'] for section in keep),
        'observations': max(latest[section]['times_seen'] for section in keep),
        'last_seen': newest['last_seen'][:10],
        'first_seen': min(first[section] for section in keep)[:10],
        'versions': max(versions[section] for section in keep),
    }


def _with_branches(field: dict, section: str, tree: dict, depth: int = 0) -> dict:
    """The field with what each of its picks brings up, nested (a pick can bring up another list)."""
    picks = tree.get((section, field['label']))
    if not picks or depth > 3:
        return field
    order = {option: i for i, option in enumerate(field['options'])}
    return {**field, 'branches': [{'option': option, 'adds': [_with_branches(add, section, tree, depth + 1) for add in adds]}
                                  for option, adds in sorted(picks.items(), key=lambda item: order.get(item[0], 99))]}


KIND_WORDS = {'ar': {'text': 'نص', 'textarea': 'نص طويل', 'date': 'تاريخ', 'select': 'قائمة', 'radio': 'اختيار واحد',
                      'checkbox': 'خانة تحديد', 'file': 'مرفق', 'tel': 'رقم جوال', 'email': 'بريد إلكتروني', 'number': 'رقم',
                      'password': 'كلمة مرور', 'other': 'حقل خاص'},
              'en': {'text': 'text', 'textarea': 'long text', 'date': 'date', 'select': 'list', 'radio': 'single choice',
                     'checkbox': 'tick box', 'file': 'attachment', 'tel': 'mobile number', 'email': 'e-mail', 'number': 'number',
                     'password': 'password', 'other': 'special field'}}


def field_text(field: dict, language: str = 'ar') -> str:
    """«وصف البلاغ (إلزامي، نص طويل حتى 1000 حرف)»: the field as the user will meet it."""
    ar = language == 'ar'
    label = field['label'] if len(field['label']) <= 70 else field['label'][:60].rsplit(' ', 1)[0] + '…'
    details = [('إلزامي' if field.get('required') else 'اختياري') if ar else ('required' if field.get('required') else 'optional')]
    kind = KIND_WORDS['ar' if ar else 'en'].get(field.get('kind'), '')
    choices = [option for option in field.get('options') or [] if not _PLACEHOLDER.match(option)]
    if choices:
        listed = ('، ' if ar else ', ').join(choices[:8]) + ('…' if len(choices) > 8 else '')
        details.append((f'{kind}: {listed}' if ar else f'{kind}: {listed}'))
    elif field.get('options_from_server'):
        details.append(f'{kind} تأتي خياراتها من موقع الجهة' if ar else f'{kind} filled from the authority\'s site')
    elif kind:
        details.append(kind)
    if field.get('max_length'):
        details.append(f"حتى {field['max_length']} حرف" if ar else f"up to {field['max_length']} characters")
    if field.get('hint'):
        details.append(f"يقول الموقع: «{field['hint']}»" if ar else f'the site says: "{field["hint"]}"')
    return f"{label} ({'، '.join(details) if ar else ', '.join(details)})"


def branch_lines(fields: list, language: str = 'ar', depth: int = 0) -> list[str]:
    """One line per list whose picks change the form: what each known pick brings up, and what is not known yet."""
    ar = language == 'ar'
    lines = []
    for field in fields:
        if not field.get('branches'):
            continue
        parts = []
        for branch in field['branches']:
            if branch['option'] == ANY_CHOICE:
                names = ('؛ ' if ar else '; ').join(field_text(add, language) for add in branch['adds'])
                parts.append(f'بعد أي اختيار يطلب أيضًا: {names}' if ar else f'after any pick it also asks for: {names}')
                continue
            names = ('؛ ' if ar else '; ').join(field_text(add, language) for add in branch['adds'])
            if ar:
                parts.append(f"«{branch['option']}» يطلب أيضًا: {names}" if names else f"«{branch['option']}» لا يطلب شيئًا إضافيًا")
            else:
                parts.append(f'"{branch["option"]}" also asks for: {names}' if names else f'"{branch["option"]}" asks for nothing more')
        known = {branch['option'] for branch in field['branches']}
        unknown = [] if ANY_CHOICE in known else [option for option in field['options'] if option not in known and not _PLACEHOLDER.match(option)]
        if unknown:
            parts.append(('لم يُعرف بعد ما يطلبه: ' if ar else 'not known yet: ') + ('، ' if ar else ', ').join(f'«{o}»' for o in unknown[:6]))
        indent = '  ' * depth
        lines.append(indent + (f"إذا اخترت في «{field['label']}»: " if ar else f'If you pick in "{field["label"]}": ') + ' | '.join(parts))
        for branch in field['branches']:
            lines.extend(branch_lines(branch['adds'], language, depth + 1))
    return lines


def form_knowledge(hosts: set[str], service_id: str = '') -> dict | None:
    """The complaint form as users of the extension last saw it on these hosts, and how they got there.

    Rows tagged with this service win; untagged rows (no hand-off from Wajhah) are the fallback."""
    hosts = {host.lower() for host in hosts if host}
    if not hosts:
        return None
    marks = ','.join('?' * len(hosts))
    forms = _query(f"SELECT host, path, service_id, MAX(last_seen) AS seen FROM shapes WHERE page_type='TARGET_FORM' "
                   f"AND host IN ({marks}) AND service_id IN (?, '') GROUP BY host, path, service_id "
                   'ORDER BY (service_id = ?) DESC, seen DESC', (*hosts, service_id or '', service_id or ''))
    for candidate in forms:
        form = _page_view(candidate['host'], candidate['path'], 'TARGET_FORM', candidate['service_id'])
        if form:
            break
    else:
        return _way_so_far(hosts, service_id)
    form_key = (candidate['host'], candidate['path'])
    return {'host': form_key[0], 'path': form_key[1], 'form': form, 'route': _route_to(form_key, service_id)}


def _way_so_far(hosts: set[str], service_id: str) -> dict | None:
    """No one has reached the form yet (tawasul.moe.gov.sa answered with its error page, 28 Nov): the way as far as
    users got, ending with the button they were told to press there."""
    marks = ','.join('?' * len(hosts))
    last = _query(f"SELECT host, path, COUNT(contributor) AS n, MAX(last_seen) AS seen FROM steps WHERE host IN ({marks}) "
                  "AND came_by != '' AND service_id IN (?, '') GROUP BY host, path HAVING n >= ? "
                  'ORDER BY MAX(service_id = ?) DESC, seen DESC LIMIT 1', (*hosts, service_id or '', MIN_CONTRIBUTORS, service_id or ''))
    if not last:
        return None
    end = (last[0]['host'], last[0]['path'])
    route = _route_to(end, service_id)
    page = _page_view(*end)
    rows = _query("SELECT structure FROM shapes WHERE host=? AND path=? AND page_type='NAVIGATION' AND service_id IN (?, '') "
                  'ORDER BY (service_id = ?) DESC, last_seen DESC LIMIT 1', (*end, service_id or '', service_id or ''))
    next_click = json.loads(rows[0]['structure']).get('next_click', '') if rows else ''
    if next_click:
        route.append({'page': (page.get('title') or (page.get('headings') or [''])[0]) if page else '', 'click': next_click, 'from': end})
    return {'host': end[0], 'path': end[1], 'form': None, 'route': route} if route else None


def _route_to(form_key: tuple, service_id: str) -> list:
    # Walk back from a page along steps that enough installs took, at most five pages.
    route, current, visited = [], form_key, {form_key}
    # Presses on the form's own address that brought the form up come last.
    here = _query("SELECT came_by, COUNT(contributor) AS n, MAX(last_seen) AS seen FROM steps WHERE host=? AND path=? AND from_host=? "
                  "AND from_path=? AND came_by != '' AND service_id IN (?, '') GROUP BY came_by HAVING n >= ? "
                  'ORDER BY MAX(service_id = ?) DESC, seen DESC LIMIT 1', (*form_key, *form_key, service_id or '', MIN_CONTRIBUTORS, service_id or ''))
    if here:
        view = _page_view(*form_key)
        route.append({'page': (view.get('title') or (view.get('headings') or [''])[0]) if view else '', 'click': here[0]['came_by'],
                      'from': form_key})
    for _ in range(5):
        arrivals = _query('SELECT from_host, from_path, came_by, COUNT(contributor) AS n, MAX(last_seen) AS seen FROM steps '
                          "WHERE host=? AND path=? AND came_by != '' AND service_id IN (?, '') GROUP BY from_host, from_path, came_by "
                          'HAVING n >= ? ORDER BY MAX(service_id = ?) DESC, seen DESC',
                          (*current, service_id or '', MIN_CONTRIBUTORS, service_id or ''))
        arrivals = [row for row in arrivals if (row['from_host'], row['from_path']) != current]
        if not arrivals:
            break
        previous = (arrivals[0]['from_host'], arrivals[0]['from_path'])
        if previous in visited:
            break
        visited.add(previous)
        source = _page_view(*previous)
        route.insert(0, {'page': (source.get('title') or (source.get('headings') or [''])[0]) if source else '', 'click': arrivals[0]['came_by'],
                         'from': previous})
        current = previous
    return route


def service_forms(service_id: str) -> set[tuple[str, str]]:
    """The pages enough installs confirmed as this service's complaint form (rows tagged with this service only)."""
    if not service_id:
        return set()
    rows = _query("SELECT s.host, s.path, COUNT(DISTINCT b.contributor) AS n FROM shapes s JOIN shape_seen_by b "
                  "USING (host, path, service_id, section, signature) WHERE s.page_type='TARGET_FORM' AND s.service_id=? "
                  'GROUP BY s.host, s.path HAVING n >= ?', (service_id, MIN_CONTRIBUTORS))
    return {(row['host'], row['path']) for row in rows}


def presses_here(url: str, service_id: str = '') -> list[str]:
    """What users pressed on this page on their way to the form, in order: the steps of the learnt route that start
    here (a page with a list and its form at one address has two)."""
    key = page_key(url)
    knowledge = form_knowledge({key[0]}, service_id) if key else None
    if not knowledge:
        return []
    return [press.strip() for step in knowledge['route'] if step.get('from') == key
            for press in step['click'].split(' ← ') if press.strip()]


def _times(count: int) -> str:
    if count == 1:
        return 'مرة واحدة'
    if count == 2:
        return 'مرتين'
    return f'{count} مرات' if count <= 10 else f'{count} مرة'


def describe(knowledge: dict | None, language: str = 'ar') -> str:
    """A short plain-text summary for the chat and the draft: what the form asks and how to reach it."""
    if not knowledge:
        return ''
    ar = language == 'ar'
    form = knowledge['form']
    if form is None:
        steps = ' ← '.join(f"«{step['click']}»" for step in knowledge['route'])
        return (f'الطريق كما سلكه مستخدمو الإضافة: اضغط بالترتيب {steps}. لم يُرصد نموذج الشكوى نفسه بعد، فما يطلبه غير معروف هنا.' if ar else
                f"The way extension users took: press in order {steps}. The complaint form itself has not been seen yet.")
    sep = ' ← ' if ar else ' → '
    def named(field):
        label = field['label'] if len(field['label']) <= 70 else field['label'][:60].rsplit(' ', 1)[0] + '…'
        return f"{label} ({field['section']})" if field.get('section') and len(form.get('sections') or []) > 1 else label
    required = [named(field) for field in form['fields'] if field['required']]
    lines = []
    if knowledge['route']:
        steps = ' ← '.join(f"«{step['click']}»" for step in knowledge['route'])
        lines.append(('للوصول للنموذج اضغط بالترتيب: ' if ar else 'To reach the form, press in order: ') + steps)
    if len(form.get('sections') or []) > 1:
        lines.append(('النموذج مقسّم إلى أقسام تنتقل بينها بالترتيب: ' if ar else 'The form is split into sections, in order: ')
                     + sep.join(f"«{name}»" for name in form['sections']))
    if required:
        lines.append(('الحقول الإلزامية: ' if ar else 'Required fields: ') + '، '.join(required))
    # Every field, section by section: required or optional, what kind, its choices, its limit, the site's hint.
    lines.append('تفاصيل الحقول:' if ar else 'Field by field:')
    order = [*(form.get('sections') or []), '']
    for section in sorted({field.get('section') or '' for field in form['fields']}, key=lambda name: order.index(name) if name in order else 99):
        details = ('؛ ' if ar else '; ').join(field_text(field, language) for field in form['fields'] if (field.get('section') or '') == section)
        lines.append(f'- «{section}»: {details}' if section else f'- {details}')
    lines.extend(branch_lines(form['fields'], language))
    lines.append((f"رُصد هذا من استخدام الإضافة (آخر مرة \u2066{form['last_seen']}\u2069، {_times(form['observations'])})، وقد يتغيّر النموذج." if ar else
                  f"Seen through the extension (last on {form['last_seen']}, {form['observations']} times); the form may change."))
    return '\n'.join(lines)
