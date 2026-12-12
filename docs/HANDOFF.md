# Wajhah — state of the project (hand-off, 27 Nov 2026)

Written at the end of a long working session so the next session (Claude Code or anyone) can continue
without the chat history.

## What exists and works

### Site (`frontend/`)
- Complaint → authority/service match (`MATCHED` / `NEEDS_CLARIFICATION` / `NOT_SUPPORTED`), follow-up chat,
  complaint draft, service guidance page, accounts. Redesigned to a plain, human-made look
  (backup of the old design: `_backups/v1-before-redesign`).
- "افتح مع مساعد الإضافة" button hands the complaint, service id, authority and official URL to the
  extension (`src/extension-bridge.js` → `extension/wajhah-bridge.js` → `background.js`).
- Service guidance shows **observed_form** (what users of the extension saw on the real form: route, sections,
  required/optional fields, list choices) with a "not an official source" note. Drafts show `form_notes`.

### Extension (`extension/`)
- Covered authorities (content scripts): tawasul.moe.gov.sa (education), 937.moh.gov.sa (health),
  selfservice.hrsd.gov.sa (HR), misa.gov.sa / investsaudi.sa (investment), e.gmedia.gov.sa (media).
  Test-only hosts: zatca.gov.sa, localhost.
- Reader (`content.js`): fields with labels/required/options (incl. Choices.js/Form.io widgets, nested
  required groups, transparent helper inputs skipped), up to 60 buttons/targets with card titles for
  duplicate texts ("تقديم طلب — بلاغ إعلامي"), current tab marked "— القسم الحالي", maps, and
  **upload boxes with no `<input type=file>`** (Form.io "أفلت الملفات … تصفح").
- Side panel: page verdict (TARGET_FORM / OTHER_FORM / NAVIGATION / LOGIN), points at the next click,
  per-field advice, fill one / fill all (only empty fields; never files, passwords, checkboxes, maps),
  wrong-site warning, auto-follow (re-reads locally, calls the AI only when the page really changed —
  including when a list loads its choices on first open).
- Opt-in "ساعد غيرك" sends form structure to the knowledge base.

### Backend (`backend/`)
- `/page-guide`: Gemini answer → `sanitize()` enforces: no submit pointer while required fields are empty
  («حفظ» counts as submit-like), keeps the next tab name in the text, page_type rules, drops placeholder
  suggestions ("https://", "غير متوفر"), etc.
- **Knowledge base** (`observations.py`, SQLite at `backend/data/observations.sqlite3`, git-ignored):
  - One row per distinct shape of a page **section** (tab/step), not per visit. Same shape again →
    `times_seen`/`last_seen` only. Changed section → new version of that section only.
    Old versions are kept, not deleted (owner's decision, 28 Nov): the newest confirmed one is shown, and one
    install seeing a different shape cannot wipe a confirmed form.
  - Rows are tagged with the Wajhah **service_id** from the hand-off (e.gmedia uses one `/request` page for
    all its services). Tagged rows win; untagged rows are the fallback.
  - Shown only after `WAJHAH_OBSERVATIONS_MIN_CONTRIBUTORS` distinct installs (default 1 locally; use 3+ in
    production). `WAJHAH_OBSERVATIONS=off` disables it. Schema version 2 (`PRAGMA user_version`), migrates v1.
  - Used by: service guidance (`observed_form`), chat facts, draft `form_notes`, and as an untrusted hint
    (`untrusted_known_route`) to the page-guide model.

## Proven live (real site, real Gemini, owner's Chrome, read-only)
- e.gmedia.gov.sa journey: home → «البلاغ الاعلامى» filter → «تقديم طلب — بلاغ إعلامي» → form.
  Gemini pointed at the right element at every step and at the next tab in order:
  بيانات أولية → التصنيف → تفاصيل البلاغ → المرفقات → تعهُّد.
- Duplicates are not stored twice (home seen 4×, one row, `times_seen` 4).
- Form now stored as 5 sections / 11 fields, tagged `svc.media.report`; guidance shows it whole.
- Attachments tab read correctly (first attachment required).
- Lazy lists (read by opening, nothing chosen): التصنيف الرئيسي = التراخيص، المحتوى، البث، العاملون في قطاع
  الإعلام; فئة البلاغ = منصات، مواقع إلكترونية، واقعة ميدانية.
- The real final button on that form is «تقديم الطلب» (disabled until valid); «حفظ» saves a request.
- Service id from the **installed** extension (27 Nov, owner's Chrome, journey started from the site's
  hand-off button): one «حلّل هذه الصفحة» on the e.gmedia form → the `/request` «بيانات أولية» row for
  `svc.media.report` went `times_seen` 1 → 2 with a second distinct contributor; no untagged row was created
  (0 untagged rows in `shapes`). Note: the service id is only sent after the site hand-off (≤ 12 h, same host).

- Real Gemini (gemini-3.5-flash-lite) on the e.gmedia report pages, 27 Nov: 13 cases × 3 runs, rebuilt from the
  stored form shapes (`share=false`, synthetic complaint). Home → «تقديم طلب — بلاغ إعلامي» every time; each tab
  points at the next tab / «التالي», never «حفظ» or «تقديم الطلب» while required fields are empty; next-tab
  name kept when the text is rewritten; date from the complaint as YYYY-MM-DD, missing date → USER_ONLY;
  no "https://" placeholders; required attachment said to be required; pledge checkbox left to the user.
  Fixed after the first run: an off-topic complaint was still told to go on to the next tab (now: no pointer,
  "go back to Wajhah"); list choices must quote the complaint in «» in the note or they are dropped
  (the offender type went from guessed every time to guessed 1 in 6; a company or «مشهور» named in the
  complaint is still chosen).
- The «حفظ» rule now covers the answer to the user's own question (28 Nov): a sentence saying «حفظ» keeps a
  draft / saves temporarily / lets you come back later is removed, and a code-written warning names the
  page's save/submit buttons. Live: 4 questions × 3 runs, every claim removed, «التالي» advice kept, an
  unrelated question left untouched. Gemini believes «حفظ» = draft almost every time it is asked, so this
  check matters for any model.
- First visit with an EMPTY knowledge base (28 Nov, real Gemini): the reader now marks the pressed chip of a
  filter row «— المختار» (e.gmedia marks it only by colour classes: bg-primary vs bg-background; checked on
  the real page, read only), and sanitize() never points at it. After the filter: 5/5 to «تقديم طلب — بلاغ
  إعلامي» (was 1/3, the user was stuck re-pressing the filter); before the filter: 5/5.
- Draft notes now list everything the observed form asks for: sections in order, where to paste the draft,
  values to have ready (date), required attachment, lists, the pledge, useful optional fields.
- Lazy list choices (28 Nov): the extension sends them on opening and the knowledge base stores them (e2e).
  A later visit that did not open the list used to become «the latest version» and hide them; now the
  newest version that has the choices fills them in (a list whose choices really changed shows the new ones).
- Switching browser tabs (28 Nov): the panel analyses the tab now in front; going back to a tab whose page
  did not change shows its guidance again with no AI call; a tab switch is never recorded as a route step.
- Free tier is 15 requests/minute. The advice item schema is at Gemini's size limit: one more string
  property gives 400 "too many states" on every call (guarded by a test).

## Not yet proven
- Gemini still guesses a choice now and then when the quote is real but does not decide it (1 in 6 above).
- An English user sees the observed form's Arabic labels in the chat facts (the portal is Arabic); decide if fine.
- Tawasul (education) and 937 forms behind login; HRSD was not permitted in the owner's Chrome.

## Next: live test on e.gmedia (planned with the owner for 29 Nov)
The form page needs a Nafath sign-in (logged out, /request falls back to the home page).
1. Claude alone: Playwright + unpacked extension + real Gemini on the real home page; press only the
   «البلاغ الاعلامى» filter. Expect the «— المختار» mark, the pointer moving to «تقديم طلب — بلاغ إعلامي»,
   and auto-follow. Do not press «تقديم طلب» (leads to sign-in), «حفظ» or «تقديم الطلب».
2. With the owner: reload the extension; owner signs in; start from the site's «افتح مع مساعد الإضافة» with
   «ساعد غيرك» on; walk the 5 tabs; open each list and close it with Escape, choosing nothing. Check after
   each step: sections and list choices stored, times_seen, no untagged rows; then switch browser tabs.

### Live run on 28 Nov (owner's Chrome, signed in)
Done in the owner's own Chrome (the site blocks Playwright). Claude in Chrome cannot open the side panel, so the
reader (`content.js` + `redact.js`, pasted into the page; the site's CSP blocks loading it) read each tab and the
snapshot went to the dev backend with real Gemini. Navigation only: the filter, «تقديم طلب» (owner approved
opening the form), the 5 tabs, two lists opened and closed with Escape. Nothing typed, chosen or saved.
- Proven live: home filter works in a real browser; form recognised as TARGET_FORM on every tab; the pointer
  walks the tabs in order (التصنيف → تفاصيل البلاغ → المرفقات → تعهُّد); «نوع المخالف» guess turned into
  USER_ONLY; «التصنيف الرئيسي» → «المحتوى» and «فئة البلاغ» → «منصات» with quotes from the complaint; date
  left to the user; required attachment marked; the pledge left to the user; the «حفظ» question answered with
  the warning. The owner's panel (share on) followed the tab switches by itself.
- Fixed: (1) Choices.js search box read as a required field labelled "false" (also stored in the KB);
  (2) after a pick, a Choices list was read as only the chosen item, with markup (`<span>Individual - فرد</span>`,
  `<span> Male | ذكر</span>`) — that put **the user's choice into the knowledge base**; now the dropdown's full
  list is read and the field counts as filled; (3) CHOOSE with the value only named in the note
  («ونختار «منصات»») is recovered when exactly one option is named (evidence check still applies).
- Seen, not fixed: Gemini 503 AI_OVERLOADED twice in ~10 calls (backend retries once more; panel shows the
  error). Choosing a value adds dependent fields (التصنيف الفرعي, the offender's details for «فرد»), so one
  section gets several shapes in the KB. Rows stored before the fix still hold the owner's picks
  (فرد / ذكر / التراخيص) in `backend/data/observations.sqlite3` — deleting them is the owner's call.
- Not yet proven: the installed extension after these fixes (owner must reload it), the panel UI itself on
  the real site (only the owner can see it).

### Form branches (28 Nov, owner's design)
The knowledge base now keeps each form as a tree: "picking «فرد» in «نوع المخالف» brings up رقم الهوية…".
- Reader (`content.js`) notes `chosen` for lists; it never leaves the browser as part of the page (`withoutPicks`
  in `sidepanel.js`). With sharing on, `branchFor` reports `{section, control, option, adds}` when exactly one list
  changed its pick since the last look at that section and the fields changed. Lists about the person (gender,
  nationality, marital status, religion, age, birth date) are never named; a pick that changes nothing is not sent.
- Server (`observations.py`, schema 3, table `branches`) keeps a branch only if the page backs it (a real list,
  one of its real choices, fields on the page), behind the same MIN_CONTRIBUTORS. A section keeps one base shape:
  fields a pick brings up and choices that only show while a list is open no longer make "versions".
  Untagged branches/choices serve the tagged form of the same page.
- Shown in `describe()` (chat + model hint), the draft notes, and the site's observed form (nested, with the
  picks nobody has tried yet). Consent text updated and CONSENT_VERSION = 2 (users are asked again); privacy draft updated.
- Real KB cleaned: backup in `_backups/observations-2026-11-28-before-branches.sqlite3`; rows with the owner's
  picks or the "false" box removed; turned into two branches (فرد → 6 fields, التراخيص → التصنيف الفرعي).
- Next: a mapping session with the owner per authority (he picks each choice, never «حفظ»/«تقديم»); Claude checks
  the tree after each pick and lists what is still unknown. Not proven yet with the installed extension.

### misa.gov.sa and investsaudi.sa, read only (28 Nov, first look)
- `misa.gov.sa/ar/complaints/` loads without login and is the **integrity / misconduct report** form (Gravity
  Forms), which matches the KB (that service is the integrity route; service complaints go to investsaudi contact-us,
  as the page itself says). Today's fields: الاسم الكامل، البريد الإلكتروني، الهاتف، رقم الهوية/الإقامة، **العنوان**
  (not in the documented list), معلومات عن صاحب العمل، اسم الكيان، نوع الشكوى (11 checkboxes incl. أخرى)، تفاصيل
  الشكوى، المستندات الداعمة (8 MB)، two pledges، CAPTCHA. «اللقب المهني» from the old documentation is gone.
  Fixed: required is written as «(مطلوب)» text, not a star or `required`, so the reader called every field optional;
  `cleanLabel` now reads «(مطلوب)/(إلزامي)/(required)» as required and drops it from the label (e2e mock-edge).
- `investsaudi.sa/contact-us` loads without login, in English. Radio «Local/Foreign Investment», text fields,
  mobile with a +966 country picker, file, terms checkbox. «Reason For Contact» (Complaint | Inquiry), «Select
  Category» and «Select Sub-Category» are custom buttons, not inputs: the reader passes them as buttons (the model
  can point at «Complaint»), but the knowledge base does not learn them as lists. Not fixed (needs a reader for
  button-group choices and custom dropdowns).
- Not tried on either: the extension panel itself (Claude cannot open it); nothing typed or pressed.
- Gemini 503 retries left at 2 attempts (pinned by tests, free-tier quota); revisit with the model switch.
- Server guard: a list option written as markup (an older extension's pick) and labels such as "false" are never
  kept (`observations._structure`).

### Form maps and choosing in Form.io lists (28 Nov, owner approved)
- e.gmedia.gov.sa is built with Form.io 4.21.6, which keeps the whole form definition in the page (fields,
  required, list choices, show/hide conditions). `extension/page-maps.js` runs in the page (world MAIN, through
  `chrome.scripting`, new `scripting` permission; hosts unchanged) only when the panel asks, and READS it: it
  evaluates the conditions on made-up data with Form.io's own `Utils.checkCondition` (values stored the way
  Form.io stores them: "6" becomes 6), never on the user's data, and changes nothing. Result: every branch on the
  first visit, nested two levels; lists whose choices come from the authority's server give "(أي خيار)" branches
  when any pick brings up the same fields (or real choices once the list was opened). Personal lists are skipped.
- Live check, read only, on the real form: منشأة → 8 fields, فرد → 6, التصنيف الرئيسي (any pick) → التصنيف الفرعي.
  «فئة البلاغ» → the platforms table depends on which server choice: left to what users pick.
- Sent as `form_map` with sharing on (once per page and tab), kept by `observations.record_map` (real lists and
  choices only, personal lists never, same MIN_CONTRIBUTORS); not sent to the model.
- «عبّئ» on a Form.io list now picks the choice through Form.io's API (`formioChoose` in sidepanel.js, on the
  user's press only, only a choice the list really has). Text filling on Form.io already worked (checked on the
  real library): the owner's "fill did nothing" was the lists. Other widget libraries are still manual.
- Tests: `extension/dev/mock-formio.html` runs the real Form.io 4.21.6 (frontend devDependency `formiojs`, served
  by stub_server at /vendor/formiojs/); e2e covers the map, the KB and choosing. CONSENT_VERSION = 3.
- Gravity Forms (misa) also keeps conditions in the page, but its form has none today; no reader for it yet.

### Owner's own run on e.gmedia (28 Nov, after the reload)
- Proven by the owner: auto-fill filled every suggested field, personal fields were left to him, and at the end
  the panel pointed at where to submit (he did not submit). Choosing in a list with «عبّئ» not tried yet.
- Knowledge base after his run: the Form.io map was stored (منشأة → 8 fields, فرد → 6, التصنيف الرئيسي → التصنيف
  الفرعي after any pick, «المحتوى» learned from his own pick), all 5 sections tagged svc.media.report, the route
  «تقديم طلب — بلاغ إعلامي» known.
- Fixed from that data: «تعهُّد» stored with its marks in two orders and shown as two tabs (NFC everywhere in
  observations); flatpickr's own month list and year box read as fields «شهر»/«سنة»; a required Form.io attachment
  disappeared from the reading once a file was attached (so it vanished from the form's required list). e2e covers
  both on the real Form.io.

### What Wajhah knows without the extension (owner's goal, 28 Nov)
The owner's aim: asked about an authority's form with no extension running, Wajhah knows every field, whether it
is required, its kind and choices, what to write in it, and what each choice brings up. `observations.describe()`
(used by the chat as `observed_form` and as the model's hint) now lists every field section by section with
required/optional, kind, choices, length limit and the page's own hint («يقول الموقع: …»), and each branch's fields
the same way. Hints are kept only without long numbers, e-mails or markup. The real KB's attachment section was
repaired (row from the attachment bug removed; backup `_backups/observations-2026-11-28-before-attachment-repair.sqlite3`).
Known gap: Form.io dates are read as text from the page (the map knows them as dates).

### misa.gov.sa with the extension (owner, 28 Nov)
- The integrity form opens without login (as the page says; it is a public report form, with a CAPTCHA at the end).
  Stored: one TARGET_FORM shape, 21 fields, tagged svc.investment.integrity. The hand-off opened the **English**
  page (`/complaints/`, the channel URL), so the labels are English; the Arabic page is `/ar/complaints/`; by the owner's choice the channel now opens the Arabic page (sources keep the address they were taken from), so its form must be read once more in Arabic.
- Fixed: the 11 «Type of Complaint» boxes were 11 optional fields, while the group is required. A titled group of
  checkboxes is now one field with its choices, required when the title says so (`gfield_contains_required` too).
- Scope note for the owner: one authority can have many complaint types; Wajhah covers one documented service per
  entry (6 today), each with its own form. e.gmedia serves every service from /request?serviceId=…; the knowledge base
  keeps them apart by Wajhah's service_id (hand-off), but a visit without a hand-off is untagged and could mix two
  services' forms on that path. Possible fix: keep allow-listed public ids such as `serviceId` in the page key.

### investsaudi.sa with the extension (owner, 28 Nov)
Stored one TARGET_FORM shape (svc.investment.service_contact), but the reader got five things wrong there; all fixed
in `content.js` as general patterns (e2e `mock-buttons.html`):
- «Reason For Contact» (Complaint | Inquiry), a row of buttons, was not read: a row of 2–8 choice buttons in a form,
  titled by the line before it, is now a choice field (`radio`); «عبّئ» presses the matching button.
- «Select Category», a button that opens a list of buttons (choices drawn only while open), was not read: a label +
  a box whose first child is the opening button is now a list field (`select`), its choices read while open;
  «عبّئ» opens it and presses the choice. A disabled one («Sub-Category» before a category) is not a field.
- the radio group was named by its internal name `investmentType`: a group without legend/label takes the line
  before its box («Select Investment Type»).
- the upload box took the text before it («Your Message * Kindly…») and its «*» made it required: it takes its own
  heading («Upload File»).
- the terms checkbox took the reCAPTCHA notice: a label that only wraps the box takes the words right after it.
Fields now come in page order. This site has no required markers at all, so nothing is marked required there.

### tawasul.moe.gov.sa with the extension (owner, 28 Nov)
- Way recorded: home («/Index») ← «شكوى» ← dashboard («/Pages/Dashboard», after Nafath) ← «شكوى رفع الشكاوى ومتابعتها
  بإشراف لجنة عليا». That last button took the owner to the **site's own error page** (/Error: «حدث خطأ أثناء معالجة
  البيانات .. الرجاء التواصل مع الدعم الفني»), so the form was never seen. The old channel URL
  /Pages/eTickets?Complaint now redirects to the home page when signed out. Retry later; not our bug.
- Fixed: the error page was stored as a page and as a step (and «العودة للصفحة الرئيسية» from it as another).
  Error pages (path /error, /404… or an error heading on a page without fields) are no longer kept, nor steps to or
  from them. Real KB cleaned (backup `_backups/observations-2026-11-28-before-tawasul-error-cleanup.sqlite3`).
- New: before anyone reaches the form, `form_knowledge` returns the way so far (`form: None`); the chat then says
  «اضغط بالترتيب «شكوى» ← «شكوى رفع الشكاوى…». لم يُرصد نموذج الشكوى نفسه بعد». The site's form panel waits for the form.

### 937.moh.gov.sa (owner, 28 Nov)
- 937's «تسجيل الدخول» goes to www.moh.gov.sa/_layouts/15/moh/ssologin.aspx (another host), then an OTP page. The OTP
  never arrived (neither SMS nor e-mail): the ministry's side; the owner retries / checks his registered contact.
- The panel said «not a covered site» there. Not widened (the allowlist stays strict, sign-in pages are never read):
  the panel now recognises a covered authority's sign-in page (same ministry domain + login/sso/otp/auth in the
  address, or iam.gov.sa / nafath.sa) and says to sign in yourself, what to do if no code arrives, and that it
  continues after. e2e covers it. Nothing was stored for 937 yet.

### selfservice.hrsd.gov.sa, and reading patterns ahead of time (owner, 28 Nov)
- The 19911 page shows two cards («سوء تعامل موظف», «تقصير في أداء موظف»), each with «طلب جديد». The panel pointed at the
  search box: the buttons are DGA design-system web components (`<dga-button>`, open shadow root), invisible to the
  reader, and the card titles are plain text, not headings.
- The owner rightly asked for anticipation instead of fixing site by site. So, besides the fix:
  - the reader now looks through open shadow roots everywhere (fields, buttons, links, texts, labels, radio groups,
    refs) and walks up across them; DGA components are spreading over government portals;
  - a card with no heading is named by its plain text (never by a sibling action);
  - `extension/dev/mock-patterns.html` collects patterns met or likely on government portals and e2e checks each:
    web-component buttons and inputs, ARIA radio cards (aria-required), ARIA switches (read, never pressed), ARIA
    comboboxes with options drawn while open (read; «عبّئ» opens and picks), page order across shadow roots.
- Checked on the real page with the same logic (read only): «طلب جديد — سوء تعامل موظف» / «— تقصير في أداء موظف».
- Not covered yet, known: forms inside iframes (the content script runs in the top frame only), closed shadow roots.
- 937: the OTP still does not arrive (the ministry's side).

## Left to do (owner's priorities)
1. Model choice: benchmark Gemini vs a stronger model + cross-provider fallback once keys exist.
   `backend/tests/page_guide_benchmark.py` scores /page-guide on the e.gmedia journey (17 cases: pointers,
   page types, values, the «حفظ» rule) and counts how often sanitize() had to correct the model — compare
   models on both. It talks only to the local API, so it works unchanged after a provider switch.
   `backend/tests/live_benchmark.py` covers complaint routing (status only, not scored).
   Baseline 28 Nov, gemini-3.5-flash-lite, 16 cases × 3: checks 206/207 (one «مشهور» offender left unchosen),
   0 errors, median 2.2 s. sanitize() corrections: «حفظ» = draft in the answer 6 (every save question),
   next step mentioning save/submit rewritten 11 (the original text is not visible, so not judged).
2. Release: Chrome Web Store listing, privacy policy, remove test hosts, Vercel deploy, hosted database
   for observations, `MIN_CONTRIBUTORS` ≥ 3.
   Rate limiting is in (28 Nov, `backend/rate_limit.py`): per client 20 AI requests/minute and 200/hour across
   /route, /route-with-attachment, /follow-up, /analyze-attachment, /page-guide; 10 sign-up/sign-in/code
   requests per 10 minutes; optional global AI cap; 429 TOO_MANY_REQUESTS with Retry-After, refused before
   the AI is called. Counts live in memory per process: on Vercel each instance counts alone, so production
   needs a shared store (Redis/Upstash) and WAJHAH_TRUST_PROXY=1. Proven on the dev server: 20 × 422, then 429.
   Production settings are in (28 Nov): `backend/production.py` stops the server with WAJHAH_ENV=production while
   any setting is unsafe (the list is in `backend/production.py`). Not switched on for the current wajhah-app.vercel.app deployment:
   set WAJHAH_ENV=production there only together with the settings it asks for. Found on the way: the
   conversation signing key was random per process (on Vercel follow-ups would fail between instances; now
   WAJHAH_SESSION_KEY), and without SMTP the verification code is written to the log (now blocked in production).
   Store build: `extension/dev/build_release.py` (no zatca/localhost, DEV_BUILD=false, server field hidden;
   loaded in Chromium: no errors, allowAny ignored). Privacy policy draft: `docs/PRIVACY_POLICY.md` — the owner
   fills the [placeholders] and decides on the Gemini free tier (Google may use free-tier content).
3. Optional: a review tool to promote confirmed observations into `service_information.json`.
4. Maybe: guided choosing inside Choices widgets (now manual by design: `custom_widget`).

## Gotchas learned the hard way
- Run backend tests from `backend/`.
- Uvicorn without `--reload` keeps old code in memory after files change.
- Claude in Chrome cannot click inside the extension side panel or open `chrome://` pages; computer use sees
  Chrome read-only. Use Playwright (`extension/dev/`) for panel behaviour.
- For live API tests from the browser, a tab on `http://localhost:8000/docs` can `fetch('/page-guide')`
  same-origin; there is no CORS on the backend (the extension uses host permissions).
- Gov sites log out when the laptop sleeps; the owner must sign in again.
- e.gmedia.gov.sa blocks Playwright's Chromium ("Web Page Blocked!", 28 Nov). Do not try to get around it:
  live checks there run in the owner's own Chrome with the installed extension.

### The way to the form is learnt from what users press (28 Nov, HRSD /complaints)

Before: the step recorded for a page was the button the guide had *suggested* there. A wrong or missing suggestion
became the recorded way (HRSD /complaints → /caministryStaff was stored with an empty step), and presses that do
not change the address (HRSD: «العمل» then «شكاوى على موظفي مراكز الاتصال 19911» on the same /complaints) were lost.
Now `content.js` reports each press on an element the last reading named (ref only; header/footer buttons are
skipped, their links kept); `sidepanel.js` names it from that redacted reading and sends the presses on the page,
in order, as `came_from.step` («قطاع التعليم ← تقديم طلب — تقديم شكوى», at most 120 characters, last presses kept).
The prompt tells the model to pick the last of those present on the page. Production still needs MIN_CONTRIBUTORS
installs to agree on a step before it is shown, so a one-off press (or a name) never becomes the way.

### A list and its form at one address; search-only pages; page titles (28 Nov, HRSD again)

- selfservice.hrsd.gov.sa/complaints is the sector list first and, after «العمل» → service → «طلب جديد», the form,
  at the same address. The list seen after the form used to hide the form (latest shape per section won) and the
  presses that bring the form up were never a step. Now `_page_view(page_type=...)` ignores NAVIGATION/INFO/LOGIN
  rows, the panel sends the presses on the same address when the previous reading was not a form, and the server
  keeps such a self-step only when this reading is the form; `_route_to` puts it last.
- A page whose only box is a search («بحث التصنيفات», /caministryStaff) is not a form (`SEARCH_LABEL` in sanitize).
  The real KB row was re-marked NAVIGATION (backup `_backups/observations-before-search-only-form-cleanup.sqlite3`).
- Headings are targets only on cards (pressable / hand cursor / a row of look-alike boxes), not the page's own title.
- Collapsed sector lists on HRSD are not in the page until opened (React), so they cannot be read ahead; the learnt
  way covers them.

### The routed service and its place reach the guide (28 Nov, HRSD /caministryStaff)

A 19911 call-centre complaint (service_id svc.hrsd.call_center_19911, routed to «الشكاوى > العمل > شكاوى على موظفي
مراكز الاتصال 19911») was steered to «شكاوى سلوكية» under the general staff report: the model got only the id.
Now `_model_payload` adds `target_service` {name, where} from Wajhah's routing data, and `point_at_service` (code,
after sanitize) points a NAVIGATION page at the deepest step of the service's place on the page («ضمن A > B:» in
scope_description, then the name), unless the page's headings already name the service. Live Gemini without the code
rule varied between «شكاوى سلوكية» and «الشكاوى»; with it, «الشكاوى» both runs. Only HRSD 19911 has a «ضمن … :» place
so far; other services can get one in the routing data.

### Lists whose choices exist only while open are read by the extension (28 Nov, HRSD «المنطقة»)

HRSD's «المنطقة» is a Headless UI listbox: a button (aria-haspopup=listbox) whose [role=option] items are in the page
only while open; the reader also collected only <button> options for such lists. Now `listOptions()` reads buttons and
[role=option] (box and aria-controls), and before each analysis the panel asks the content script to `wajhah:peek`:
lists the reader recognises (dropdown/combobox marks, or aria-haspopup=listbox) and has no choices for are opened,
read, closed with Escape (or a second press), focus and scroll restored; never menus, dialogs or submit buttons;
synthetic clicks are not counted as the user's presses. Read once per page (WeakMap). Verified by hand on the live
HRSD form: 13 regions, closed with Escape, nothing chosen. Not yet seen through the installed extension.

### An open list hid the rest of the form (28 Nov, HRSD «المنطقة» / «المدينة»)

Headless UI sets aria-hidden + inert on the rest of the form while a listbox is open. The reader skipped aria-hidden
fields (anti-spam honeypots), so readings taken while the owner had a list open held only «المنطقة» and the
attachment; they were kept as a newer version of the form, and the fields coming back when the city list closed were
recorded as a branch «المدينة = الرياض adds email, mobile, details». Now an aria-hidden box that is also inert is not
skipped. Real KB cleaned (backup `_backups/observations-before-partial-hrsd-cleanup.sqlite3`): two partial shapes and
that one branch removed. The real branch «المنطقة = الرياض adds المدينة (18 cities)» is kept.

### Card buttons named by the card's heading, not by a line beside them (30 Nov, e.gmedia)

On e.gmedia.gov.sa two «تقديم طلب» cards were named «تقديم طلب — زمن التنفيذ: فوري» and «… 5 أيام»: `cardTitle` took the
first plain-text line next to the button (added for selfservice.hrsd.gov.sa's heading-less cards) before climbing to the
card's heading. The guide could not tell the services apart and sent the owner to /dashboard/my-statements. Now a heading
anywhere in the card wins; plain text names a card only when it has no heading. The wrong route steps it recorded were deleted
(backup `_backups/observations-before-gmedia-wrong-card-cleanup.sqlite3`). Test: services page in `e2e_test.py`
(`mock-journey-services.html` now has the duration line beside each button).

### Full check after the e.gmedia wrong card (30 Nov)

What could repeat the wrong card on any site, and what now stops it:

- **The learnt way is followed in code, not only hinted.** `follow_known_route` (page_guide.py) points at what earlier users
  pressed on this page (`observations.presses_here`) when it is on the page under the same name; the last press of the
  route that is present wins. It never points at a chosen item or at a bare send/save/submit button.
- **The service's place on its site** can now be a structured `site_path` in `wajhah_routing_kb.json` (svc.media.report:
  «البلاغ الإعلامي» then the card «بلاغ إعلامي»). `point_at_service` now also: matches a card's action named after the
  service («تقديم طلب — بلاغ إعلامي»), compares Arabic spelt loosely («الاعلامى» = «الإعلامي»), never points at a chosen
  item, and treats only the page's first heading as "already in the service" (a card's heading on a list is not).
- **Spent presses are dropped** (sidepanel.js): once the next page is read, the presses before it are gone, so a wrong
  card, back, then the right card is learnt as the right card alone (it was «wrong ← right»).
- **Real page shapes as tests:** `extension/dev/real-gmedia-cards.html` is e.gmedia's card structure as read on 30 Nov
  (no user data). e2e checks the reader still names those cards by their heading. Add a file like it for each site read.

### The extension reattaches to open tabs after an update (30 Nov)

After an extension update or reload, scripts in tabs already open are cut off: the open Wajhah site got no answer and hid
«افتح مع مساعد الإضافة», and a portal tab could not be read until refreshed. `background.js` `reattach()` (on install /
update) puts the manifest's own scripts back into matching open tabs; `content.js` lets the new copy take over only from a
cut-off one (`alive()`). Test: `e2e_site_button.py` «after an update the extension reattaches to the open site tab».

### The form reached is checked against the routed service (30 Nov)

`check_destination` (page_guide.py) runs on every page the model calls the complaint form when a service was handed off.
Accepted: the service's official link, or a form users of that same service confirmed (`observations.service_forms`),
compared without www., language prefix or trailing slash. Another page on the same site:
- if users confirmed the form at the official link itself → not the complaint form (OTHER_FORM), no suggested values,
  «هذا مو نموذج «…» اللي وجّهتك له وجهة».
- otherwise → kept, with the warning «ما تأكدنا إن هذا نموذج «…»». A form reached first by mistake can never make the
  official one look wrong.
Real KB on 30 Nov: confirmed official forms for e.gmedia, HRSD 19911, misa and investsaudi (hard check active there);
tawasul and MOH have none yet (soft warning only).

Layers that now stand between the user and a wrong form, in order: routing to the service (Wajhah site) → the service's
place on its site (`site_path` / «ضمن …», code) → the learnt way (`follow_known_route`, code) → the model → the form
check above (code) → the user submits by hand (the extension never submits).

### UI redesign (branch `redesign`, from 30 Nov)

`main` is the version before the redesign (tag `before-redesign`); the redesign lives on branch `redesign`. Design canvas
(private to the owner): https://claude.ai/artifact/HvQQAC7fpdU5eTkrkBWmND
- Phase 1 (side panel): colours «واحة» by day and «ليلي» by night, chosen in the settings (auto/day/night); a header gear
  for settings (server address and «ما أُرسل» only in dev builds); the complaint folds after the first reading; a
  three-step bar (الطريق، التعبئة، المراجعة); a «الخطوة الجاية» card; fields as rows in three groups with progress.
- Phase 2 (states): a wrong form shows a red card with «رجّعني للطريق الصح» (the routed service's link, else back) and no
  fields; a sign-in page is the user's step (a card, not an error); «خلصت؟ راجع قبل التقديم» re-reads the page locally (no
  AI) and lists the required fields still empty, with «التقديم بيدك». e2e covers each (mock-other-form, mock-login-page)
  and saves screenshots (state-*.png, journey-form-dark.png) when given an output folder.
- Phase 3 (site): Waha palette with night colours (device or the header switch), one-column start screen with
  examples, how it works and the authorities covered; the result leads with the assistant when installed, a phone
  tip otherwise; «قبل تبدأ» (form size, required count, a rough time, prerequisites) from what extension users saw
  (`frontend/src/ready.js`); a reviewed draft can be sent to the assistant instead of the original text, only when it
  fits the 6000-character hand-off.
- Phase 4 (panel): resume after reopening the panel (session memory, 2 h, same page signature, no AI call); «الصفحة
  تقول» lists the page's own messages with «وش أسوي؟»; «خانة خانة» focus mode; after submitting by hand, the request
  number can be kept on the device («طلباتك», deletable).
- Not done from the canvas: Readex Pro for headings (not bundled; Plex 600 is used), a reminder notification for
  requests (would need the notifications/alarms permissions).

### The new structure (branch `redesign`, 1 Dec)

The owner asked for a structural change, not colours. Designs on the canvas page «الهيكل الجديد».
- **Panel:** a brand header (service, authority, «طلباتي», settings, three steps) and three tabs. «الحين» shows one thing:
  the next press, a sign-in, a wrong form, or on the form (1) what Wajhah can fill, listed with values and untickable,
  filled in one press with «تراجع» (`wajhah:clear` in content.js: text fields and lists with an empty first choice
  only), (2) the user's own required fields one at a time, moving on when the user types (`wajhah:typed`: no values,
  local re-read, no AI; a refresh overtaken by a newer reading is dropped), (3) the review: what Wajhah wrote, what is
  left, «التقديم بيدك», the request number. «الخانات» lists every field; «اسأل» keeps the conversation.
- Fill memory is per page signature (sections of one address each start fresh); a fresh reading always wins over it.
- **Site:** pages by hash: home (hero with the complaint box, what happens next, do / never do, authorities), the
  clarifying question on its own, the result in a brand band with tabs (prepare · tidied text · ask; all kept mounted),
  `#/authority/<service>` (uses the service guidance) and `#/extension`.

## Password management and saved complaints (FR-39 to FR-45, added 6 Dec 2026)

- Backend: `backend/password_management.py` (FR-39 reset by e-mail code: own fields, 10 min, 5 attempts, single use, ends every
  session, never says whether an e-mail is registered; FR-40 change with the current password, other sessions ended) and
  `backend/saved_complaints.py` (FR-41 save after a preview, FR-42 own records newest first, FR-43 submitted date, reference and
  status by hand, FR-44 tracking link only from `backend/tracking_links.json` when verified on the authority's own host, FR-45
  delete). Description and draft are encrypted at rest (AES-256-GCM, `WAJHAH_RECORDS_KEY`, required in production), bound to the
  owner's id. Deleting the account deletes its saved complaints. Changes to old code: router wiring in `main.py`, the request-size
  limit for `/complaints` in `body_limits.py`, one line in `accounts.delete_account`, the key check in `production.py`.
- Tracking links verified on 6 Dec 2026: Health (937 service card «لمتابعة الطلب» → 937.moh.gov.sa/tickets/) and Education
  (Tawasul's own page: «وتتيح الخدمة إمكانية متابعة التذاكر إلكترونياً»). None found for Media, HRSD (Nafath sign-in first) and
  Investment, so none is shown for them.
- Site: «نسيت كلمة المرور؟» on sign-in, «تغيير كلمة المرور» and «شكاواي المحفوظة» on the profile, «احفظ الطلب في حسابي» on a matched
  result (preview first), pages `#/complaints` and `#/complaints/<id>`, «شكاواي» in the header when signed in.
- Requirements note: NFR-7 («no stored record contains complaint text») needs a line for FR-41: the user's own saved complaints
  are kept on purpose, encrypted, and deleted with the record or the account.
- Try it without MongoDB: `cd backend && .venv/bin/python dev/accounts_dev_server.py` (real API, in-memory database, e-mail codes in
  the log). Proven in the browser on 6 Dec with test accounts: register, verify, reset (wrong code refused, old password refused,
  new accepted), change password, save with draft, list order, status and reference, tracking link, delete, another user gets 404.
  Not proven: a real MongoDB server and real e-mail delivery (SMTP not set up here).
- Checked again on 12 Dec: `cryptography` is now declared in both requirement files (it only arrived through google-genai,
  so dropping Gemini would have stopped the server; `tests/test_requirements.py` guards this), a clean install from
  `requirements.txt` loads every route, a changed or malformed key and a missing key on Vercel give RECORDS_UNAVAILABLE (503)
  instead of a crash, and the save limits match what the site can produce (40 000 / 60 000 characters). Routing benchmark
  on DeepSeek: 102/103 (the miss was one malformed model reply, right on two re-runs); referrals 12/12.
