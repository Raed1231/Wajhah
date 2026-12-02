// Wajhah side panel. All text from the page or the model is rendered with
// textContent, never innerHTML.
const DEFAULT_BACKEND = 'https://wajhah-app.vercel.app/api';
// extension/dev/build_release.py sets this to false for the store version: no test parameters, no other server.
const DEV_BUILD = true;
// The pages the reader runs on, taken from the manifest so the list lives in one place.
// Test-only hosts there are left out of the store version by extension/dev/build_release.py.
const SUPPORTED_HOSTS = chrome.runtime.getManifest().content_scripts
  .filter((entry) => entry.js.includes('content.js'))
  .flatMap((entry) => entry.matches.map((pattern) => new URL(pattern.replace('/*', '/')).hostname));
const BADGES = { FILL: 'اكتب', OPTIONAL: 'اختياري', CHOOSE: 'اختر', ATTACH: 'أرفق', SKIP: 'لا حاجة', USER_ONLY: 'بنفسك' };
const REQUEST_TIMEOUT_MS = 75000;
const CONSENT_VERSION = 3; // bump when what is sent changes, so users are asked again
const HANDOFF_MAX_AGE_MS = 10 * 60 * 1000;

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const forcedTab = DEV_BUILD ? params.get('targetTab') : null; // development only: lets tests aim the panel at a tab
// Development only: follow the active tab of this window (tests open the panel in a window of its own).
const watchWindow = DEV_BUILD ? params.get('watchWindow') : null;
const allowAny = DEV_BUILD && params.get('allowAny') === '1'; // development only: the e2e mock pages

let lastSnapshot = null;
let busy = false;
// A question asked while an analysis is running; it is sent as soon as that analysis ends.
let pendingQuestion = '';
let followAgain = false;
let previousPage = null; // the page analysed before in the same tab, to record how users reach the form
// The last analysis of each browser tab: going back to a tab whose page has not changed shows its
// guidance again without a new AI call.
const byTab = new Map();
// What the user pressed on the page they are on, in order, per tab: the step recorded when the next page is reached.
// A portal that opens a service without changing the address («العمل» then «شكاوى على موظفي مراكز الاتصال 19911»
// on selfservice.hrsd.gov.sa/complaints) needs every press on that page, not only the last one.
const presses = new Map();
const STEP_MAX = 120; // the server keeps at most this much of a step
function pressedOn(tabId, url, text) {
  let trail = presses.get(tabId);
  if (!trail || trail.url !== url) { trail = { url, texts: [] }; presses.set(tabId, trail); }
  if (trail.texts[trail.texts.length - 1] !== text) trail.texts.push(text);
  trail.texts = trail.texts.slice(-4);
}
function stepFrom(tabId, url) {
  const trail = presses.get(tabId);
  if (!trail || trail.url !== url) return '';
  // Keep the last presses that fit: the last one is the one that left the page.
  let step = '';
  for (let i = trail.texts.length - 1; i >= 0; i -= 1) {
    const longer = step ? `${trail.texts[i]} ← ${step}` : trail.texts[i];
    if (longer.length > STEP_MAX) break;
    step = longer;
  }
  return step || trail.texts[trail.texts.length - 1].slice(0, STEP_MAX);
}

// A plain verdict on where the user stands; the type itself is checked on the server.
const VERDICTS = {
  TARGET_FORM: ['✓ هذا نموذج الشكوى', 'عبّئ الحقول ثم راجعها. التقديم بيدك.'],
  OTHER_FORM: ['نموذج، لكنه غالبًا مو نموذج شكواك', 'تأكد إنك في الصفحة الصحيحة قبل أي تعبئة.'],
  NAVIGATION: ['في الطريق إلى النموذج', 'اضغط المكان المؤشَّر عليه، وأكمل معك في الصفحة الجاية.'],
  LOGIN: ['سجّل دخولك بنفسك', 'بعد الدخول أقرأ الصفحة الجديدة وأكمل معك.'],
};

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') node.className = value;
    else if (key === 'onclick') node.addEventListener('click', value);
    else node.setAttribute(key, value);
  }
  for (const child of children) if (child != null) node.append(child);
  return node;
}

async function currentTab() {
  if (forcedTab) return chrome.tabs.get(Number(forcedTab));
  const [tab] = await chrome.tabs.query(watchWindow ? { active: true, windowId: Number(watchWindow) } : { active: true, lastFocusedWindow: true });
  return tab;
}

// A covered authority's sign-in page lives on another host (937's is www.moh.gov.sa/…/ssologin.aspx) or on the
// national sign-in (Nafath, IAM). The extension does not read it; it says so instead of "this site is not covered".
const SIGN_IN_HOSTS = ['iam.gov.sa', 'nafath.sa', 'sso.gov.sa'];
const SIGN_IN_PATH = /log-?in|sign-?in|sso|auth|otp|nafath|account/i;
function signInPage(url) {
  try {
    const { hostname, pathname } = new URL(url);
    if (SIGN_IN_HOSTS.some((host) => hostname === host || hostname.endsWith('.' + host))) return true;
    const site = (host) => host.split('.').slice(-3).join('.'); // moh.gov.sa, moe.gov.sa, hrsd.gov.sa
    return SUPPORTED_HOSTS.some((host) => site(host) === site(hostname)) && SIGN_IN_PATH.test(hostname + pathname);
  } catch { return false; }
}
const SIGN_IN_TEXT = 'هذه صفحة تسجيل الدخول: سجّل دخولك بنفسك، والإضافة ما تقرأ صفحات الدخول ولا تعبّيها. إذا ما وصلك رمز التحقق اضغط «إعادة إرسال» وتأكد من رقمك وبريدك المسجّلين لدى الجهة. بعد الدخول ترجع لصفحة الجهة وأكمل معك.';

function supported(url) {
  try { return SUPPORTED_HOSTS.includes(new URL(url).hostname) || allowAny; } catch { return false; }
}

async function sendToTab(message) {
  const tab = await currentTab();
  if (!tab || !supported(tab.url || '')) throw new Error(tab && signInPage(tab.url || '') ? 'SIGN_IN_PAGE' : 'UNSUPPORTED_PAGE');
  try {
    return await chrome.tabs.sendMessage(tab.id, message);
  } catch {
    throw new Error('NO_CONTENT_SCRIPT');
  }
}

function setStatus(text, isError = false) {
  const node = $('status');
  node.textContent = text || '';
  node.className = 'status' + (isError ? ' error' : '');
}

function explain(error) {
  if (error.message === 'SIGN_IN_PAGE') return SIGN_IN_TEXT;
  if (error.message === 'UNSUPPORTED_PAGE') return 'افتح صفحة نموذج الجهة في هذا التبويب ثم اضغط «اقرأ الصفحة وأرشدني». الإضافة تعمل على نماذج الجهات التي يغطيها وجهة: التعليم (تواصل)، الصحة (937)، الموارد البشرية، الاستثمار، والإعلام.';
  if (error.message === 'NO_CONTENT_SCRIPT') return 'ما قدرت أقرأ الصفحة. حدّث الصفحة (F5) ثم حاول مجددًا.';
  if (error.message === 'NO_CONSENT') return 'وافق أولًا على ما يُرسَل ثم حاول مجددًا.';
  if (error.name === 'AbortError') return 'انتهت مهلة الطلب. حاول مجددًا.';
  return error.message || 'حدث خطأ غير متوقع.';
}

async function settings() {
  const stored = await chrome.storage.local.get(['complaint', 'userType', 'backend']);
  return { complaint: stored.complaint || '', userType: stored.userType || '', backend: (DEV_BUILD && stored.backend) || DEFAULT_BACKEND };
}

async function hasConsent() {
  const { consent } = await chrome.storage.local.get('consent');
  return consent === CONSENT_VERSION;
}

// What the user picked in a list never leaves the browser as part of the page.
const withoutPicks = (page) => ({ ...page, fields: page.fields.map(({ chosen, ...field }) => field) });

// Lists whose pick says something about the person, not about the form: never named, even when sharing.
const PERSONAL_CHOICE = /جنس|الجنسية|الحالة الاجتماعية|ديانة|الديانة|العمر|تاريخ الميلاد|gender|sex|nationality|marital|religion|age/i;
const SECTION_MARK = ' — القسم الحالي';
const LIST_KINDS = new Set(['select', 'radio', 'checkbox']);
// Per tab, page and section: the fields seen last and what each pick brought up. Used only with sharing on.
const picksSeen = new Map();

function sectionOf(page) {
  const current = [...(page.targets || []), ...(page.buttons || [])].find((item) => item.text.endsWith(SECTION_MARK));
  return current ? current.text.slice(0, -SECTION_MARK.length).trim().slice(0, 80) : '';
}

// "Picking «فرد» in «نوع المخالف» brought up these fields", when exactly one list changed its pick since the
// last look at the same section and the fields changed with it. Anything less clear is not reported.
function branchFor(tabId, page) {
  const section = sectionOf(page);
  const key = [tabId, page.url, section].join('|');
  const seen = picksSeen.get(key);
  const now = page.fields.filter((f) => f.label);
  picksSeen.set(key, { fields: now, revealed: seen ? seen.revealed : new Map() });
  if (!seen) return null;
  const id = (f) => f.kind + ':' + f.label;
  const before = new Map(seen.fields.map((f) => [id(f), f]));
  const changed = now.filter((f) => LIST_KINDS.has(f.kind) && before.has(id(f)) && (before.get(id(f)).chosen || '') !== (f.chosen || ''));
  if (changed.length !== 1) return null;
  const [control] = changed;
  const old = before.get(id(control)).chosen || '';
  if (!control.chosen || PERSONAL_CHOICE.test(control.label)) return null;
  const revealed = seen.revealed;
  // Fields the old pick had brought up and the new one keeps count as the new pick's too.
  const keptFromOld = new Set(revealed.get(id(control) + '\u0000' + old) || []);
  const adds = now.filter((f) => f !== control && (!before.has(id(f)) || keptFromOld.has(id(f)))).map(id);
  const gone = seen.fields.some((f) => !now.some((g) => id(g) === id(f)));
  if (!adds.length && !gone) return null; // nothing changed with the pick: nothing to learn, nothing sent
  revealed.set(id(control) + '\u0000' + control.chosen, adds);
  return { section, control: control.label, option: control.chosen,
    adds: adds.map((value) => value.slice(value.indexOf(':') + 1)).slice(0, 40) };
}

async function callGuide(snapshot, question, tabId) {
  if (!(await hasConsent())) throw new Error('NO_CONSENT');
  const { complaint, userType, backend } = await settings();
  const branch = branchFor(tabId, snapshot);
  const body = { page: withoutPicks(snapshot), language: 'ar' };
  if (complaint.trim()) body.complaint_text = complaint.trim();
  if (userType) body.user_type = userType;
  if (question) body.question = question;
  // Opt-in, separate from the main consent: let Wajhah keep this page's shape so others are guided too.
  const { shareStructure } = await chrome.storage.local.get('shareStructure');
  if (shareStructure === true) {
    body.share = true;
    body.contributor = await installId();
    // Only a page reached in the same tab: switching tabs is not a step on the way to the form.
    if (previousPage && previousPage.tabId === tabId && Date.now() - previousPage.at < 15 * 60 * 1000) {
      const step = stepFrom(tabId, previousPage.url);
      if (previousPage.url !== snapshot.url) body.came_from = { url: previousPage.url, step };
      // The same address, a list before and maybe the form now (selfservice.hrsd.gov.sa/complaints): the presses on
      // it are sent; the server keeps them only if this reading turns out to be the form.
      else if (step && !['TARGET_FORM', 'OTHER_FORM'].includes(previousPage.pageType)) body.came_from = { url: previousPage.url, step };
    }
    if (branch) body.branch = branch;
    if (tabId) {
      const map = await formMap(tabId, snapshot.url);
      if (map) body.form_map = map;
    }
  }
  // Which Wajhah service this journey is for, so a portal that hosts many services (one /request
  // page for all of them) does not mix their forms. Only sent on the host the hand-off pointed to.
  const { target } = await chrome.storage.local.get('target');
  let host = '';
  try { host = new URL(snapshot.url).hostname; } catch { /* keep empty */ }
  if (target && target.serviceId && target.host === host && Date.now() - target.at < TARGET_MAX_AGE_MS) {
    body.service_id = target.serviceId;
    // The exact service and type on the authority's form, as routing named it (HRSD: «sector ← service»).
    if (target.formType && target.formType.group && target.formType.name) body.form_type = { group: target.formType.group, name: target.formType.name };
  }
  $('sent').textContent = JSON.stringify(body, null, 2);
  $('sentBox').hidden = false;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const response = await fetch(backend.replace(/\/+$/, '') + '/page-guide', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: controller.signal,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error((data.detail && data.detail.message) || `تعذّر إكمال الطلب (${response.status}).`);
    return data;
  } finally {
    clearTimeout(timer);
  }
}

// A random id for this install, so the server can count different users without knowing who they are.
async function installId() {
  const stored = await chrome.storage.local.get('installId');
  if (stored.installId) return stored.installId;
  const id = 'wj-' + crypto.randomUUID();
  await chrome.storage.local.set({ installId: id });
  return id;
}

async function copy(text, button) {
  try { await navigator.clipboard.writeText(text); button.textContent = 'تم النسخ'; } catch { button.textContent = 'تعذّر النسخ'; }
  setTimeout(() => { button.textContent = 'نسخ'; }, 1500);
}

// Runs in the page (world: 'MAIN') when a list is drawn by Form.io's widget: picks the choice through Form.io's own
// API, the way a click would. Only the one list named, only a choice the list really has, only on the user's press.
function formioChoose(name, text) {
  try {
    const library = window.Formio;
    const match = /^data\[([^\]]+)\]$/.exec(String(name || ''));
    if (!library || !library.forms || !match) return { ok: false, reason: 'custom_widget' };
    const clean = (value) => String(value == null ? '' : value).replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
    for (const form of Object.values(library.forms)) {
      if (!form || !form.element || !form.element.isConnected || typeof form.getComponent !== 'function') continue;
      const component = form.getComponent(match[1]);
      if (!component || Array.isArray(component) || typeof component.setValue !== 'function') continue;
      const t = (value) => { try { return clean(typeof form.t === 'function' ? form.t(String(value)) : value); } catch (error) { return clean(value); } };
      const definition = component.component || {};
      const listed = ((definition.data && Array.isArray(definition.data.values)) ? definition.data.values : (definition.values || []))
        .map((option) => ({ label: t(option.label), value: option.value, listed: true }));
      const loaded = (Array.isArray(component.selectOptions) ? component.selectOptions : []).map((option) => ({ label: clean(option.label), value: option.value }));
      const option = [...listed, ...loaded].find((item) => item.label && item.label === clean(text));
      if (!option) return { ok: false, reason: 'option_not_found' };
      let value = option.value;
      // As Form.io stores it: 'auto' (the default) keeps "6" as the number 6, which is what the form's conditions expect.
      const type = definition.dataType || 'auto';
      if (option.listed && typeof value === 'string' && (type === 'number' || (type === 'auto' && /^-?\d+(\.\d+)?$/.test(value)))) value = Number(value);
      component.setValue(value, { modified: true });
      if (typeof component.triggerChange === 'function') component.triggerChange({ modified: true });
      return { ok: true };
    }
    return { ok: false, reason: 'custom_widget' };
  } catch (error) { return { ok: false, reason: 'custom_widget' }; }
}

async function fillField(message) {
  const result = await sendToTab(message);
  if (!result || result.reason !== 'custom_widget' || !result.name || !message.value) return result;
  try {
    const tab = await currentTab();
    const [run] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, world: 'MAIN', func: formioChoose, args: [result.name, message.value] });
    return (run && run.result) || result;
  } catch (error) { return result; }
}

// The form's map as its form library holds it (page-maps.js): every field, list choices and which pick brings up
// which fields, known on the first visit. Only sent with sharing on, once per page and tab.
const mapsSent = new Set();
async function formMap(tabId, url) {
  const key = tabId + '|' + url;
  if (mapsSent.has(key)) return null;
  try {
    const [run] = await chrome.scripting.executeScript({ target: { tabId }, world: 'MAIN', files: ['page-maps.js'] });
    const map = run && run.result;
    if (!map || !Array.isArray(map.branches) || !Array.isArray(map.fields)) return null;
    mapsSent.add(key);
    return map;
  } catch (error) { return null; }
}

async function act(message, okText) {
  try {
    const result = message.type === 'wajhah:fill' ? await fillField(message) : await sendToTab(message);
    if (result && result.ok) { setStatus(okText); return true; }
    const reasons = { not_found: 'الحقل لم يعد موجودًا. اقرأ الصفحة مجددًا.', option_not_found: 'القيمة غير موجودة في القائمة. اخترها بنفسك.', not_allowed: 'هذا الحقل تعبّئه بنفسك.', custom_widget: 'هذه قائمة مخصّصة في الصفحة. اخترها بنفسك (يمكنك نسخ القيمة المقترحة).' };
    setStatus(reasons[result && result.reason] || 'تعذّر تنفيذ الإجراء.', true);
  } catch (error) { setStatus(explain(error), true); }
  return false;
}

let pendingRefs = new Set();
let progressCounts = { done: 0, total: 0 };

function updatePending() {
  const node = $('leftRequired');
  if (!node) return;
  node.textContent = pendingRefs.size ? 'إلزامي لم يُعبّأ: ' + fieldWord(pendingRefs.size) : 'الحقول الإلزامية معبّأة';
  node.classList.toggle('all-done', pendingRefs.size === 0);
  const count = $('doneCount');
  if (count) count.textContent = progressCounts.done + ' من ' + progressCounts.total + ' جاهزة';
  const fill = $('doneBar');
  if (fill) fill.style.width = (progressCounts.total ? Math.round(progressCounts.done / progressCounts.total * 100) : 0) + '%';
  showSteps(lastData && lastData.page_type, lastData && lastData.page_type === 'TARGET_FORM' && fillMemory.reviewing ? 2 : undefined);
  const badge = $('fieldsBadge');
  if (badge) { badge.textContent = String(pendingRefs.size); badge.hidden = !pendingRefs.size; }
}

function markFilled(ref) {
  fillMemory.filledByUs.add(ref);
  const card = document.querySelector(`.card[data-ref="${CSS.escape(ref)}"]`);
  const counted = card && !card.classList.contains('was-filled') && !card.classList.contains('is-filled');
  if (counted) progressCounts.done += 1;
  pendingRefs.delete(ref);
  updatePending();
  if (!card || card.querySelector('.filled-mark')) return;
  card.classList.add('was-filled');
  card.querySelector('.dot').textContent = '✓';
  card.querySelector('.top').append(el('span', { class: 'filled-mark' }, '✓ عُبّئ'));
}

// One click for every confident suggestion the user kept ticked. Fields that already hold something are left
// alone, and so is anything the model left to the user (no value): personal data, acknowledgements, files.
async function fillAll(items, button) {
  button.disabled = true;
  let filled = 0, kept = 0, manual = 0, firstRef = '';
  const done = [];
  try {
    for (const item of items) {
      const result = await fillField({ type: 'wajhah:fill', ref: item.ref, value: item.suggested_value, onlyEmpty: true, quiet: true });
      if (result && result.ok) { filled += 1; firstRef = firstRef || item.ref; markFilled(item.ref); done.push(item.ref); }
      else if (result && result.reason === 'already_filled') kept += 1;
      else manual += 1;
    }
  } catch (error) { setStatus(explain(error), true); button.disabled = false; return done; }
  if (firstRef) sendToTab({ type: 'wajhah:highlight', ref: firstRef }).catch(() => {});
  const parts = [filled ? 'عُبّئ ' + fieldWord(filled) + '.' : 'ما عُبّئ أي حقل.'];
  if (kept) parts.push('لم نغيّر ' + fieldWord(kept) + ' لأن فيها كتابتك.');
  if (manual) parts.push('باقي عليك ' + fieldWord(manual) + ' (قائمة مخصّصة أو خيار غير موجود)؛ اختره من الصفحة بنفسك.');
  parts.push('راجع كل الحقول قبل التقديم، والتقديم بيدك.');
  setStatus(parts.join(' '), filled === 0);
  button.disabled = false;
  return done;
}

// Which of the three groups a field belongs to: what Wajhah can fill, what is the user's own, what is optional.
function groupOf(item, field) {
  if (item.suggested_value && (item.action === 'FILL' || item.action === 'CHOOSE')) return 'auto';
  if ((field && field.required) || item.action === 'USER_ONLY') return 'mine';
  return 'optional';
}

// One field as a compact row: what it is and its state at a glance, the details (value, why, copy, show) on a press.
function renderAdvice(item, field, group, index) {
  const label = field ? field.label || '(حقل بدون عنوان)' : item.ref;
  const filled = Boolean(field && field.filled);
  const canFill = group === 'auto';
  const title = el('span', { class: 'title' }, el('span', { class: 'label' }, label));
  if (field && field.required) title.append(el('span', { class: 'flag' + (filled ? ' done' : '') }, filled ? 'إلزامي · معبّأ' : 'إلزامي'));
  const sub = canFill ? item.suggested_value : (item.note || '');
  const card = el('div', { class: 'card ' + group + (filled ? ' is-filled' : '') + (field && field.required && !filled ? ' is-required' : ''), 'data-ref': item.ref });
  const open = el('button', { type: 'button', class: 'open', 'aria-expanded': 'false' }, title, el('span', { class: 'sub', dir: 'auto' }, sub));
  const dot = el('span', { class: 'dot', 'aria-hidden': 'true' }, filled ? '✓' : (group === 'auto' ? String(index + 1) : (group === 'mine' ? '!' : '+')));
  const top = el('div', { class: 'top' }, dot, open, el('span', { class: 'badge ' + item.action }, BADGES[item.action] || item.action));
  if (canFill) {
    top.append(el('button', { type: 'button', class: 'quick', onclick: async () => {
      if (await act({ type: 'wajhah:fill', ref: item.ref, value: item.suggested_value }, 'عُبّئ الحقل. راجعه قبل المتابعة.')) markFilled(item.ref);
    } }, 'عبّئ في الصفحة'));
  }
  const more = el('div', { class: 'more' });
  if (item.suggested_value) more.append(el('div', { class: 'value', dir: 'auto' }, item.suggested_value));
  if (item.note) more.append(el('p', { class: 'note' }, item.note));
  const actions = el('div', { class: 'actions' });
  if (item.suggested_value && canFill) {
    const copyButton = el('button', { type: 'button' }, 'نسخ');
    copyButton.addEventListener('click', () => copy(item.suggested_value, copyButton));
    actions.append(copyButton);
  }
  actions.append(el('button', { type: 'button', class: 'show', onclick: () => act({ type: 'wajhah:highlight', ref: item.ref }, 'تم التأشير على الحقل في الصفحة.') }, 'وينه في الصفحة؟'));
  more.append(actions);
  open.addEventListener('click', () => {
    const expanded = card.classList.toggle('expanded');
    open.setAttribute('aria-expanded', String(expanded));
    if (expanded) sendToTab({ type: 'wajhah:highlight', ref: item.ref }).catch(() => {});
  });
  card.append(top, more);
  // What Wajhah filled stays marked whenever the rows are drawn again.
  if (fillMemory.filledByUs.has(item.ref)) {
    card.classList.add('was-filled');
    dot.textContent = '✓';
    top.append(el('span', { class: 'filled-mark' }, '✓ عُبّئ'));
  }
  return card;
}

// Where the user stands, as three steps: on the way, filling, checking before they submit themselves.
function showSteps(pageType, force) {
  const steps = $('steps');
  if (!steps) return;
  const at = force !== undefined ? force : { NAVIGATION: 0, LOGIN: 0, TARGET_FORM: pendingRefs.size === 0 && progressCounts.total ? 2 : 1, OTHER_FORM: 0 }[pageType];
  steps.hidden = at === undefined;
  [...steps.children].forEach((node, i) => {
    node.classList.toggle('on', at !== undefined && i <= at);
    node.classList.toggle('now', i === at);
  });
}

function fieldWord(count) {
  if (count === 1) return 'حقل واحد';
  if (count === 2) return 'حقلان';
  return count + (count <= 10 ? ' حقول' : ' حقلًا');
}

// Wrong form: no suggestions here, and the way back to the routed service is one press.
function wrongFormCard(reason) {
  const card = el('div', { class: 'wrong', role: 'alert' },
    el('strong', {}, 'هذا مو نموذج شكواك'),
    el('p', {}, reason),
    el('p', { class: 'note' }, 'ما راح نقترح أي شي يتكتب في هالصفحة. لا تعبّي هنا.'));
  const back = el('button', { type: 'button', class: 'primary wide' }, 'رجّعني للطريق الصح');
  back.addEventListener('click', async () => {
    const tab = await currentTab().catch(() => null);
    if (!tab) return;
    const { target } = await chrome.storage.local.get('target');
    if (target && target.url && Date.now() - target.at < TARGET_MAX_AGE_MS) chrome.tabs.update(tab.id, { url: target.url });
    else chrome.tabs.goBack(tab.id).catch(() => {});
  });
  card.append(back);
  return card;
}

// Sign-in is the user's own step: said as such, never as an error, and the guide carries on after it.
function signInCard(text) {
  return el('div', { class: 'signin' },
    el('span', { class: 'who' }, 'عليك أنت'),
    el('strong', {}, 'سجّل دخولك بنفسك'),
    el('p', {}, text || 'سجّل دخولك في الصفحة (نفاذ أو رمز التحقق). الإضافة ما تقرأ صفحات الدخول ولا تكتب فيها.'),
    el('p', { class: 'wait' }, 'لما تدخل وترجع لصفحة الجهة، نكمّل معك تلقائيًا.'));
}

// What the panel remembers about filling this page: what Wajhah filled (for «تراجع»), what the user unticked or
// skipped, and whether the review is open. Forgotten when the page changes.
let fillMemory = { url: '', filledByUs: new Set(), undo: [], dismissed: new Set(), skipped: new Set(), autoDone: false, reviewing: false };
// Kept per page *and* set of fields: a form split into tabs keeps one address (e.gmedia.gov.sa has five sections),
// and each section starts with its own list to fill, not with the review the last section ended on.
function rememberFor(key) {
  if (fillMemory.url !== key) fillMemory = { url: key, filledByUs: new Set(), undo: [], dismissed: new Set(), skipped: new Set(), autoDone: false, reviewing: false };
}

// A fresh reading wins: a field Wajhah filled that the page now shows empty (the user cleared it, or the page was
// reloaded) is empty. What Wajhah filled only bridges the time until the page is read again.
function reconcile(snapshot) {
  const filled = new Set(snapshot.fields.filter((f) => f.filled).map((f) => f.ref));
  for (const ref of [...fillMemory.filledByUs]) if (!filled.has(ref)) fillMemory.filledByUs.delete(ref);
  fillMemory.undo = fillMemory.undo.filter((ref) => fillMemory.filledByUs.has(ref));
  if (!fillMemory.filledByUs.size) fillMemory.autoDone = false;
}

function isFilledNow(snapshot, ref) {
  const field = snapshot.fields.find((f) => f.ref === ref);
  return Boolean((field && field.filled) || fillMemory.filledByUs.has(ref));
}

// Check answers, then what is left, then «submitting is yours»: from a fresh local read of the page (no AI).
function reviewSection(snapshot, advice) {
  const box = el('section', { id: 'review', class: 'review' });
  const fields = new Map(snapshot.fields.map((f) => [f.ref, f]));
  box.append(el('h2', {}, 'قبل ما تقدّم'),
    el('button', { type: 'button', class: 'link', id: 'backToFill', onclick: () => { fillMemory.reviewing = false; fillMemory.skipped.clear(); renderNow(lastData, lastSnapshot); } }, 'ارجع للتعبئة'));
  const ours = advice.filter((item) => fillMemory.filledByUs.has(item.ref) && item.suggested_value);
  if (ours.length) {
    const list = el('ul', { class: 'answers' });
    ours.forEach((item) => list.append(el('li', {},
      el('span', {}, el('span', { class: 'k' }, (fields.get(item.ref) || {}).label || ''), el('span', { dir: 'auto' }, item.suggested_value)),
      el('button', { type: 'button', onclick: () => act({ type: 'wajhah:highlight', ref: item.ref }, 'تم التأشير على الحقل في الصفحة.') }, 'وينه؟'))));
    box.append(el('p', { class: 'note' }, 'راجع اللي كتبه وجهة، وعدّله في الصفحة إذا يحتاج:'), list);
  }
  const empty = snapshot.fields.filter((f) => f.required && !f.filled && !fillMemory.filledByUs.has(f.ref));
  const todo = el('ul', { class: 'checklist' });
  if (empty.length) {
    box.append(el('p', { class: 'note' }, 'باقي ' + fieldWord(empty.length) + ' إلزامي فاضي في الصفحة:'));
    empty.forEach((f) => todo.append(el('li', { class: 'todo' },
      el('span', {}, f.label || '(حقل بدون عنوان)'),
      el('button', { type: 'button', class: 'show', onclick: () => act({ type: 'wajhah:highlight', ref: f.ref }, 'تم التأشير على الحقل في الصفحة.') }, 'وينه؟'))));
  } else {
    todo.append(el('li', { class: 'ok' }, el('span', {}, 'كل الخانات الإلزامية معبّأة')));
  }
  box.append(todo, el('div', { class: 'yours' }, el('strong', {}, 'التقديم بيدك'),
    el('p', {}, 'لما تخلص، اضغط زر التقديم في الصفحة بنفسك. وجهة ما يضغطه أبد، ولا يضغط «حفظ».')));
  const number = el('input', { type: 'text', id: 'requestNumber', maxlength: '40', placeholder: 'مثلاً: 2026-123456', dir: 'auto' });
  const saved = el('span', { class: 'note', role: 'status' });
  const save = el('button', { type: 'button', id: 'saveRequest' }, 'احفظه');
  save.addEventListener('click', async () => {
    const value = number.value.trim();
    if (!value) { number.focus(); return; }
    await saveRequest(value);
    number.value = '';
    saved.textContent = 'انحفظ. تلقاه في «طلباتي» فوق.';
  });
  box.append(el('div', { class: 'after' }, el('label', { class: 'field', for: 'requestNumber' }, 'قدّمت؟ احفظ رقم طلبك عشان تتابعه'), el('div', { class: 'ask-row' }, number, save), saved));
  return box;
}

// The review button reads the page again first, so what is listed is what the page holds now.
async function review() {
  let read;
  try {
    read = await sendToTab({ type: 'wajhah:snapshot' });
    if (!read || !read.ok) throw new Error('NO_CONTENT_SCRIPT');
  } catch (error) { setStatus(explain(error), true); return; }
  lastSnapshot = read.snapshot;
  fillMemory.reviewing = true;
  renderNow(lastData, lastSnapshot);
  const box = $('review');
  if (box) box.scrollIntoView({ block: 'start', behavior: 'smooth' });
}

// The user typed in the page: which fields are filled now, read locally (no AI), and the guide moves on.
let readings = 0; // counts full readings: a typing refresh that a newer reading overtook is dropped
async function noticeTyping() {
  if (!lastData || lastData.page_type !== 'TARGET_FORM' || busy) return;
  const started = readings;
  let read;
  try { read = await sendToTab({ type: 'wajhah:snapshot' }); } catch { return; }
  if (busy || readings !== started) return; // a full reading started meanwhile: its page is the newer one
  if (!read || !read.ok || signature(read.snapshot) !== signature(lastSnapshot)) return;
  lastSnapshot = read.snapshot;
  reconcile(lastSnapshot);
  renderNow(lastData, lastSnapshot);
  renderFields(lastData, lastSnapshot);
}

// «تراجع»: empty what Wajhah filled a moment ago, and offer the list again.
async function undoFill() {
  const refs = fillMemory.undo;
  for (const ref of refs) {
    const result = await sendToTab({ type: 'wajhah:clear', ref }).catch(() => null);
    if (result && result.ok) fillMemory.filledByUs.delete(ref);
  }
  fillMemory.undo = [];
  fillMemory.autoDone = false;
  setStatus('رجّعنا الخانات فاضية مثل ما كانت.');
  const read = await sendToTab({ type: 'wajhah:snapshot' }).catch(() => null);
  if (read && read.ok) lastSnapshot = read.snapshot;
  renderNow(lastData, lastSnapshot);
  renderFields(lastData, lastSnapshot);
}

// Requests the user submitted, by their own reference number: kept on this device only, to follow up later.
const REQUESTS_MAX = 20;
let requestsOpen = false;
async function saveRequest(number) {
  const { target } = await chrome.storage.local.get('target');
  const { requests = [] } = await chrome.storage.local.get('requests');
  const entry = { number: number.slice(0, 40), service: (target && (target.serviceName || target.authority)) || '', host: (lastSnapshot && new URL(lastSnapshot.url).hostname) || '', at: Date.now() };
  await chrome.storage.local.set({ requests: [entry, ...requests.filter((item) => item.number !== entry.number)].slice(0, REQUESTS_MAX) });
  showRequests();
}

async function showRequests() {
  const box = $('requests');
  if (!box) return;
  const { requests = [] } = await chrome.storage.local.get('requests');
  box.textContent = '';
  // Shown before the guide starts, and whenever the user opens «طلباتي».
  box.hidden = !requests.length || (Boolean(lastData) && !requestsOpen);
  if (!requests.length) return;
  box.append(el('strong', {}, 'طلباتك'));
  const list = el('ul', {});
  requests.forEach((item) => {
    const days = Math.floor((Date.now() - item.at) / 86400000);
    const remove = el('button', { type: 'button', class: 'link', 'aria-label': 'احذف ' + item.number }, 'احذف');
    remove.addEventListener('click', async () => {
      const { requests: now = [] } = await chrome.storage.local.get('requests');
      await chrome.storage.local.set({ requests: now.filter((other) => other.number !== item.number) });
      showRequests();
    });
    list.append(el('li', {}, el('span', { dir: 'auto' }, item.number), el('span', { class: 'note' }, [item.service || item.host, days === 0 ? 'اليوم' : days === 1 ? 'قبل يوم' : 'قبل ' + days + ' أيام'].filter(Boolean).join(' · ')), remove));
  });
  box.append(list, el('p', { class: 'note' }, 'محفوظة في جهازك بس. تابع كل طلب في موقع الجهة برقمه.'));
}

let lastData = null;
const GROUPS = { auto: ['نقدر نعبّيها لك', ''], mine: ['عليك أنت', 'بياناتك وما يحتاج قرارك'], optional: ['اختياري', ''] };

// «الحين»: one thing to do now. On the way: the next press. On the form: first what Wajhah can fill (seen before
// it is written), then the user's own fields one at a time, then the review. A wrong form and a sign-in page are
// said plainly instead.
function renderNow(data, snapshot) {
  const out = $('result');
  out.textContent = '';
  const verdict = VERDICTS[data.page_type];
  if (verdict) out.append(el('div', { class: 'verdict ' + data.page_type }, el('strong', {}, verdict[0]), el('span', {}, verdict[1])));
  let warnings = data.warnings || [];
  if (data.page_type === 'OTHER_FORM') {
    out.append(wrongFormCard(warnings[0] || 'هذي الصفحة لغرض ثاني غير شكواك.'));
    warnings = warnings.slice(1);
  }
  if (data.page_type === 'LOGIN') out.append(signInCard(''));
  if (data.next_step) {
    const next = el('div', { class: 'next' + (data.page_type === 'TARGET_FORM' ? ' compact' : '') }, el('h3', {}, 'الخطوة الجاية'), el('p', {}, data.next_step));
    if (data.highlight_ref) {
      next.append(el('div', { class: 'actions' }, el('button', { type: 'button', class: 'soft wide', onclick: () => act({ type: 'wajhah:highlight', ref: data.highlight_ref }, 'تم التأشير على المكان في الصفحة.') }, 'وينه؟ ورّني إياه')));
    }
    out.append(next);
    // On the way to the form, show the user where to press without being asked (a scroll and an outline, never a click).
    if (data.highlight_ref && data.page_type === 'NAVIGATION') sendToTab({ type: 'wajhah:highlight', ref: data.highlight_ref }).catch(() => {});
  }
  if (warnings.length) {
    const list = el('ul', { class: 'warnings' });
    warnings.forEach((w) => list.append(el('li', {}, w)));
    out.append(list);
  }
  // Real messages only: a lone «*» (a required mark styled as an error) is not something the page says.
  const said = (snapshot.messages || []).filter((text) => text && /\p{L}{2,}/u.test(text)).slice(0, 3);
  if (said.length) {
    const box = el('div', { class: 'site-says' }, el('strong', {}, 'الصفحة تقول'));
    said.forEach((text) => box.append(el('p', { dir: 'auto' }, text)));
    box.append(el('button', { type: 'button', class: 'soft', onclick: () => { showPane('Ask'); analyze('الصفحة تقول: «' + said[0].slice(0, 200) + '». وش أسوي بالضبط؟'); } }, 'وش أسوي؟'));
    out.append(box);
  }
  if (data.page_type === 'TARGET_FORM') formNow(out, data, snapshot);
  if (data.page_summary) out.append(el('div', { class: 'summary' }, el('h3', {}, 'الصفحة الحالية'), el('p', {}, data.page_summary)));
  if (data.notice) out.append(el('p', { class: 'notice' }, data.notice));
  showSteps(data.page_type, data.page_type === 'TARGET_FORM' && fillMemory.reviewing ? 2 : undefined);
}

function formNow(out, data, snapshot) {
  const advice = data.advice || [];
  if (!advice.length) return;
  const fields = new Map(snapshot.fields.map((f) => [f.ref, f]));
  const auto = advice.filter((item) => groupOf(item, fields.get(item.ref)) === 'auto');
  const autoOpen = auto.filter((item) => !isFilledNow(snapshot, item.ref) && !fillMemory.dismissed.has(item.ref));
  const mine = advice.filter((item) => groupOf(item, fields.get(item.ref)) === 'mine' && (fields.get(item.ref) || {}).required);
  const mineOpen = mine.filter((item) => !isFilledNow(snapshot, item.ref) && !fillMemory.skipped.has(item.ref));
  if (fillMemory.undo.length) {
    out.append(el('div', { class: 'undo-bar' }, el('span', {}, '✓ عبّينا ' + fieldWord(fillMemory.undo.length)),
      el('button', { type: 'button', id: 'undoFill', onclick: () => undoFill() }, 'تراجع')));
  }
  if (fillMemory.reviewing) { out.append(reviewSection(snapshot, advice)); return; }
  if (autoOpen.length && !fillMemory.autoDone) {
    // Part 1: what Wajhah can fill, all at once, each value seen and untickable before anything is written.
    const card = el('div', { class: 'now-card' }, el('span', { class: 'kicker' }, 'الحين · ١ من ٢'),
      el('h2', {}, 'نقدر نعبّي ' + fieldWord(autoOpen.length) + ' من شكواك'));
    const list = el('ul', { class: 'pick-list' });
    const boxes = autoOpen.map((item) => {
      const box = el('input', { type: 'checkbox', checked: '', 'data-ref': item.ref });
      list.append(el('li', {}, el('label', {}, box, el('span', {}, el('strong', {}, ((fields.get(item.ref) || {}).label || '') + ': '), el('span', { class: 'v', dir: 'auto' }, item.suggested_value)))));
      return [item, box];
    });
    const button = el('button', { type: 'button', class: 'primary wide fill-all' }, 'عبّيها في الصفحة (' + autoOpen.length + ')');
    button.addEventListener('click', async () => {
      const chosen = boxes.filter(([, box]) => box.checked).map(([item]) => item);
      boxes.filter(([, box]) => !box.checked).forEach(([item]) => fillMemory.dismissed.add(item.ref));
      const done = await fillAll(chosen, button);
      fillMemory.undo = done;
      fillMemory.autoDone = true;
      renderNow(lastData, lastSnapshot);
      renderFields(lastData, lastSnapshot);
    });
    card.append(list, button, el('p', { class: 'note fill-all-note' }, 'ما نكتب فوق شي كتبته. شِل الصح عن أي خانة ما تبيها.'));
    out.append(card);
  } else if (mineOpen.length) {
    // Part 2: the user's own fields, one at a time; typing in the page moves the guide on by itself.
    const item = mineOpen[0];
    const index = mine.indexOf(item) + 1;
    const label = (fields.get(item.ref) || {}).label || '(حقل بدون عنوان)';
    const skip = el('button', { type: 'button', onclick: () => { fillMemory.skipped.add(item.ref); renderNow(lastData, lastSnapshot); } }, 'تخطّها');
    out.append(el('div', { class: 'now-card', id: 'mineNow' },
      el('span', { class: 'kicker yours' }, 'الحين · ٢ من ٢ · عليك أنت (' + index + ' من ' + mine.length + ')'),
      el('h2', {}, label),
      el('p', { class: 'why' }, item.note || 'هذي تكتبها أنت. وجهة ما يعبّي بياناتك الشخصية.'),
      el('div', { class: 'row' }, el('button', { type: 'button', class: 'soft', onclick: () => act({ type: 'wajhah:highlight', ref: item.ref }, 'تم التأشير على الحقل في الصفحة.') }, 'وينه؟'), skip),
      el('p', { class: 'typing-note' }, 'لما تكتبها في الصفحة، ننتقل للي بعدها تلقائياً.')));
    sendToTab({ type: 'wajhah:highlight', ref: item.ref }).catch(() => {});
  } else {
    fillMemory.reviewing = true;
    out.append(reviewSection(snapshot, advice));
    return;
  }
  out.append(el('button', { type: 'button', id: 'reviewButton', class: 'link', onclick: () => review() }, 'خلصت؟ راجع قبل التقديم'));
}

// «الخانات»: every field, in three groups, with the progress.
function renderFields(data, snapshot) {
  const out = $('fields');
  out.textContent = '';
  const fields = new Map(snapshot.fields.map((f) => [f.ref, f]));
  const advice = data.page_type === 'OTHER_FORM' ? [] : (data.advice || []);
  pendingRefs = new Set();
  progressCounts = { done: 0, total: 0 };
  if (!advice.length) {
    out.append(el('p', { class: 'note' }, data.page_type === 'TARGET_FORM' ? 'ما في خانات في هالصفحة.' : 'الخانات تطلع هنا لما توصل لنموذج الشكوى.'));
    updatePending();
    return;
  }
  pendingRefs = new Set(advice.filter((item) => { const f = fields.get(item.ref); return f && f.required && !isFilledNow(snapshot, item.ref); }).map((item) => item.ref));
  progressCounts = { done: advice.filter((item) => isFilledNow(snapshot, item.ref)).length, total: advice.length };
  out.append(el('div', { class: 'progress' },
    el('div', { class: 'row' }, el('strong', { id: 'doneCount' }), el('span', { class: 'left-required', id: 'leftRequired' })),
    el('div', { class: 'bar-track' }, el('div', { class: 'bar-fill', id: 'doneBar' }))));
  for (const group of ['auto', 'mine', 'optional']) {
    const items = advice.filter((item) => groupOf(item, fields.get(item.ref)) === group);
    if (!items.length) continue;
    const [name, hint] = GROUPS[group];
    const rows = el('div', { class: 'rows' });
    items.forEach((item, i) => {
      const field = fields.get(item.ref);
      const card = renderAdvice(item, field ? { ...field, filled: isFilledNow(snapshot, item.ref) } : field, group, i);
      rows.append(card);
    });
    out.append(el('div', { class: 'group' }, el('div', { class: 'group-head' }, el('strong', {}, name), el('span', {}, hint || fieldWord(items.length))), rows));
  }
  updatePending();
}

// The «اسأل» conversation belongs to one complaint on one authority's site: a new complaint from Wajhah starts it
// empty, and another site's tab shows only what was asked there (not the last authority's questions).
const chats = [];
let chatHost = '';
const hostOf = (url) => { try { return new URL(url).hostname; } catch { return ''; } };

function drawChat(host) {
  chatHost = host;
  const log = $('chat');
  [...log.querySelectorAll('.chat:not(.wait)')].forEach((node) => node.remove());
  for (const item of chats.filter((entry) => entry.host === host)) {
    log.append(el('div', { class: 'chat me' }, item.question), el('div', { class: 'chat' }, item.answer));
  }
}

function appendChat(question, answer, host = chatHost) {
  chats.push({ host, question, answer });
  if (host !== chatHost) return;
  const log = $('chat');
  log.append(el('div', { class: 'chat me' }, question), el('div', { class: 'chat' }, answer));
  log.lastElementChild.scrollIntoView({ block: 'end' });
}

function showPane(name) {
  for (const pane of ['Now', 'Fields', 'Ask']) {
    $('pane' + pane).hidden = pane !== name;
    const tab = document.querySelector(`#tabbar [data-pane="${pane}"]`);
    tab.classList.toggle('on', pane === name);
    if (pane === name) tab.setAttribute('aria-current', 'page'); else tab.removeAttribute('aria-current');
  }
  $('ask').hidden = name !== 'Ask';
}

// The header names what this journey is for: the service from the hand-off, else the site.
async function showHeader() {
  const { target } = await chrome.storage.local.get('target');
  const fresh = target && Date.now() - target.at < TARGET_MAX_AGE_MS;
  $('headTitle').textContent = fresh && (target.serviceName || target.authority) ? (target.serviceName || target.authority) : 'وجهة';
  const sub = $('headSub');
  [...sub.childNodes].forEach((node) => { if (node.id !== 'site') node.remove(); });
  if (fresh && target.serviceName && target.authority) sub.prepend(document.createTextNode(target.authority + ' · '));
}

function render(data, snapshot, question) {
  lastData = data;
  rememberFor(signature(snapshot));
  reconcile(snapshot);
  renderNow(data, snapshot);
  renderFields(data, snapshot);
  // Once the guide has started, the complaint folds to one line and the page leads.
  const text = $('complaint').value.trim();
  if (text) { $('complaintPeek').textContent = text; $('complaintBox').open = false; }
  $('lead').hidden = true;
  $('handoff').hidden = true;
  $('requests').hidden = true;
  // After the first reading, reading again is a side action: the page's own next step leads.
  $('analyze').className = 'soft wide';
  $('analyze').textContent = 'اقرأ الصفحة من جديد';
}

async function analyze(question) {
  if (busy) return;
  busy = true;
  readings += 1;
  $('analyze').disabled = true;
  $('banner').hidden = true;
  setStatus('جارٍ قراءة الصفحة…');
  // A question waits in the conversation, where the user asked it.
  const waiting = question ? el('div', { class: 'chat wait' }, 'أقرأ الصفحة وأجاوبك…') : null;
  if (waiting) $('chat').append(waiting);
  try {
    const tab = await currentTab();
    // Lists whose choices appear only when opened are opened, read and closed first (nothing is chosen).
    await sendToTab({ type: 'wajhah:peek' }).catch(() => null);
    const read = await sendToTab({ type: 'wajhah:snapshot' });
    if (!read || !read.ok) throw new Error('NO_CONTENT_SCRIPT');
    lastSnapshot = read.snapshot;
    setStatus('جارٍ تجهيز الإرشاد…');
    const data = await callGuide(lastSnapshot, question, tab && tab.id);
    render(data, lastSnapshot, question);
    if (question && data.answer) appendChat(question, data.answer, hostOf(lastSnapshot.url));
    // The presses on the page before were the step to this one and are spent. Kept, they joined the presses of a later
    // visit: on e.gmedia.gov.sa (30 Nov) a wrong card, back, then the right one was learnt as «wrong ← right».
    if (tab && presses.has(tab.id) && presses.get(tab.id).url !== lastSnapshot.url) presses.delete(tab.id);
    previousPage = { url: lastSnapshot.url, at: Date.now(), tabId: tab && tab.id, pageType: data.page_type };
    if (tab) {
      byTab.set(tab.id, { signature: signature(lastSnapshot), snapshot: lastSnapshot, data, question });
      // Kept for this browser session only (memory, never disk): closing and reopening the panel on the same page
      // shows the same guidance without reading the page with the AI again.
      chrome.storage.session.set({ ['resume:' + tab.id]: { signature: signature(lastSnapshot), snapshot: lastSnapshot, data, at: Date.now() } }).catch(() => {});
    }
    setStatus('');
  } catch (error) {
    if (error.message === 'SIGN_IN_PAGE') {
      setStatus('');
      $('result').textContent = '';
      $('result').append(signInCard(SIGN_IN_TEXT));
      showSteps('LOGIN');
    } else {
      setStatus(explain(error), true);
      if (question) appendChat(question, explain(error));
    }
  } finally {
    if (waiting) waiting.remove();
    busy = false;
    $('analyze').disabled = false;
    if (pendingQuestion) {
      // The user's question comes before following the page: it is about the page they see now.
      const question = pendingQuestion;
      pendingQuestion = '';
      $('question').value = '';
      analyze(question);
    } else if (followAgain) { followAgain = false; pageMayHaveChanged(); }
  }
}

// Same page structure means typing, a highlight or a small update: nothing to do.
function signature(page) {
  // Every button and link text counts: a filter that swaps the cards keeps the same address.
  // So does the number of choices: many lists (Form.io on e.gmedia.gov.sa) load them only when first opened.
  return [page.url, page.title, ...(page.headings || []), ...page.fields.map((f) => f.kind + ':' + f.label + ':' + (f.options || []).length),
    ...(page.buttons || []).map((b) => b.text), ...(page.targets || []).map((t) => t.text)].join('|');
}

// After a click takes the user to a new page, read it locally first (no AI, no cost);
// only a page that really changed is analysed again, or offered as a banner when following is off.
let followTimer = null;
function pageMayHaveChanged() {
  if (!lastSnapshot) return;
  clearTimeout(followTimer);
  followTimer = setTimeout(async () => {
    if (busy) { followAgain = true; return; }
    let read;
    try { read = await sendToTab({ type: 'wajhah:snapshot' }); } catch { return; }
    if (!read || !read.ok || signature(read.snapshot) === signature(lastSnapshot)) return;
    const { autoFollow } = await chrome.storage.local.get('autoFollow');
    if (autoFollow === false) {
      const banner = $('banner');
      banner.textContent = '';
      banner.append(el('span', {}, 'تغيّرت الصفحة. الإرشاد أعلاه قد لا ينطبق.'), el('button', { type: 'button', onclick: () => analyze('') }, 'اقرأها من جديد'));
      banner.hidden = false;
      return;
    }
    analyze('');
  }, 600);
}

// The user switched browser tabs. The panel used to keep showing the other tab's guidance.
async function tabSwitched() {
  if (!lastSnapshot) return; // nothing analysed in this panel yet: wait for «حلّل»
  let tab;
  let read;
  try {
    tab = await currentTab();
    read = await sendToTab({ type: 'wajhah:snapshot' });
  } catch {
    const banner = $('banner');
    banner.textContent = '';
    banner.append(el('span', {}, signInPage((tab && tab.url) || '') ? SIGN_IN_TEXT : 'هذا التبويب ليس من مواقع الجهات المدعومة؛ الإرشاد أعلاه لتبويب آخر.'));
    banner.hidden = false;
    return;
  }
  if (!read || !read.ok) return;
  $('banner').hidden = true;
  const cached = tab && byTab.get(tab.id);
  if (cached && cached.signature === signature(read.snapshot)) {
    lastSnapshot = read.snapshot;
    render(cached.data, read.snapshot, cached.question);
    return;
  }
  pageMayHaveChanged();
}

async function refreshSite() {
  const tab = await currentTab().catch(() => null);
  let host = '';
  try { host = new URL(tab.url).hostname; } catch { /* no tab */ }
  $('site').textContent = host;
  if (host !== chatHost) drawChat(host);
  await checkTarget(host);
}

// The authority Wajhah routed this complaint to. Kept for half a day after a hand-off.
const TARGET_MAX_AGE_MS = 12 * 60 * 60 * 1000;

// A plain host comparison, not the model's opinion: on another covered authority's site, say so.
async function checkTarget(host) {
  const box = $('mismatch');
  const { target } = await chrome.storage.local.get('target');
  const fresh = target && Date.now() - target.at < TARGET_MAX_AGE_MS;
  if (!fresh || !host || host === target.host || !SUPPORTED_HOSTS.includes(host)) { box.hidden = true; return; }
  box.textContent = '';
  box.append(el('p', {}, 'هذا موقع جهة غير اللي وجّهك لها وجهة.'),
    el('p', { class: 'note' }, 'شكواك موجّهة إلى ' + (target.authority || target.host) + ' (' + target.host + ')، وأنت الآن في ' + host + '.'));
  if (target.url) {
    box.append(el('button', { type: 'button', onclick: async () => {
      const tab = await currentTab().catch(() => null);
      if (tab) chrome.tabs.update(tab.id, { url: target.url });
    } }, 'افتح نموذج الجهة الصحيحة'));
  }
  box.hidden = false;
}

function showConsent(visible) {
  $('consent').hidden = !visible;
  $('main').hidden = visible;
  $('ask').hidden = visible || $('paneAsk').hidden;
  $('tabbar').hidden = visible;
}

// A hand-off from the Wajhah site pre-fills the complaint. Nothing is sent until the user consents and presses analyze.
async function applyHandoff() {
  const { handoff } = await chrome.storage.session.get('handoff');
  if (!handoff || Date.now() - handoff.at > HANDOFF_MAX_AGE_MS) return;
  await chrome.storage.session.remove('handoff');
  // A new complaint: the questions about the last one do not carry over.
  chats.length = 0;
  drawChat(chatHost);
  if (handoff.complaint) {
    $('complaint').value = handoff.complaint;
    await chrome.storage.local.set({ complaint: handoff.complaint });
  }
  if (handoff.host) {
    await chrome.storage.local.set({ target: { host: handoff.host, url: handoff.url || '', authority: handoff.authority || '', serviceId: handoff.serviceId || '', serviceName: (handoff.serviceName || '').split(' / ')[0].slice(0, 120), formType: handoff.formType || null, at: Date.now() } });
  }
  const box = $('handoff');
  box.textContent = '';
  box.append(el('p', {}, 'من وجهة'), el('p', { class: 'service' }, handoff.serviceName || 'الخدمة المقترحة'));
  if (handoff.authority) box.append(el('p', { class: 'note' }, handoff.authority));
  box.append(el('p', { class: 'note' }, 'سجّل دخولك في الصفحة بنفسك إذا طلب، ثم اضغط «اقرأ الصفحة وأرشدني».'));
  box.hidden = false;
}

const RESUME_MAX_AGE_MS = 2 * 60 * 60 * 1000;
async function resume() {
  let tab, read, saved;
  try {
    tab = await currentTab();
    const key = 'resume:' + tab.id;
    saved = (await chrome.storage.session.get(key))[key];
    if (!saved || Date.now() - saved.at > RESUME_MAX_AGE_MS) return;
    read = await sendToTab({ type: 'wajhah:snapshot' });
    if (!read || !read.ok || signature(read.snapshot) !== saved.signature) return;
  } catch { return; }
  lastSnapshot = read.snapshot;
  render(saved.data, read.snapshot, '');
  byTab.set(tab.id, { signature: saved.signature, snapshot: read.snapshot, data: saved.data, question: '' });
  previousPage = { url: read.snapshot.url, at: Date.now(), tabId: tab.id, pageType: saved.data.page_type };
  setStatus('رجعنا لك الإرشاد من حيث وقفت.');
}

async function init() {
  const stored = await settings();
  $('consentServer').textContent = stored.backend;
  showConsent(!(await hasConsent()));
  $('consentYes').addEventListener('click', async () => {
    await chrome.storage.local.set({ consent: CONSENT_VERSION, shareStructure: $('consentShare').checked });
    $('shareStructure').checked = $('consentShare').checked;
    showConsent(false);
  });
  $('shareStructure').checked = (await chrome.storage.local.get('shareStructure')).shareStructure === true;
  $('shareStructure').addEventListener('change', () => chrome.storage.local.set({ shareStructure: $('shareStructure').checked }));
  $('revoke').addEventListener('click', async () => {
    await chrome.storage.local.remove('consent');
    $('result').textContent = '';
    $('sentBox').hidden = true;
    $('consentServer').textContent = (await settings()).backend;
    showConsent(true);
  });
  chrome.storage.onChanged.addListener((changes, area) => { if (area === 'session' && changes.handoff && changes.handoff.newValue) applyHandoff().then(refreshSite); });
  // Saved text first, then a pending hand-off from the site replaces it (not the other way round).
  $('complaint').value = stored.complaint;
  await applyHandoff();
  $('userType').value = stored.userType;
  // Day, night, or the device's setting (the default).
  const applyTheme = (theme) => { if (theme) document.documentElement.dataset.theme = theme; else delete document.documentElement.dataset.theme; };
  const { theme } = await chrome.storage.local.get('theme');
  $('theme').value = theme || '';
  applyTheme(theme);
  $('theme').addEventListener('change', () => { applyTheme($('theme').value); chrome.storage.local.set({ theme: $('theme').value }); });
  $('backend').value = stored.backend;
  if (!DEV_BUILD) $('devTools').hidden = true; // the store version talks to Wajhah only, and shows no developer tools
  $('complaint').addEventListener('input', () => {
    chrome.storage.local.set({ complaint: $('complaint').value });
    $('complaintPeek').textContent = $('complaint').value.trim(); // the folded line shows what the user has now
  });
  $('userType').addEventListener('change', () => chrome.storage.local.set({ userType: $('userType').value }));
  $('autoFollow').checked = (await chrome.storage.local.get('autoFollow')).autoFollow !== false;
  $('autoFollow').addEventListener('change', () => chrome.storage.local.set({ autoFollow: $('autoFollow').checked }));
  $('backend').addEventListener('change', () => chrome.storage.local.set({ backend: $('backend').value.trim() || DEFAULT_BACKEND }));
  $('analyze').addEventListener('click', () => analyze(''));
  document.querySelectorAll('#tabbar [data-pane]').forEach((tab) => tab.addEventListener('click', () => showPane(tab.dataset.pane)));
  document.querySelectorAll('#suggest [data-q]').forEach((chip) => chip.addEventListener('click', () => {
    $('question').value = chip.dataset.q;
    $('ask').requestSubmit();
  }));
  $('mineButton').addEventListener('click', async () => {
    requestsOpen = !requestsOpen;
    showPane('Now');
    await showRequests();
    const { requests = [] } = await chrome.storage.local.get('requests');
    if (requestsOpen && !requests.length) setStatus('ما حفظت أرقام طلبات للحين. بعد ما تقدّم، احفظ رقم طلبك من شاشة المراجعة.');
    else if (requestsOpen) $('requests').scrollIntoView({ block: 'start' });
  });
  showHeader();
  chrome.storage.onChanged.addListener((changes, area) => { if (area === 'local' && changes.target) showHeader(); });
  // The settings sheet closes when the user presses anywhere else.
  document.addEventListener('click', (event) => { if ($('gear').open && !$('gear').contains(event.target)) $('gear').open = false; });
  $('ask').addEventListener('submit', (event) => {
    event.preventDefault();
    const question = $('question').value.trim();
    if (!question) return;
    // While an analysis is running the question waits in the box and is sent when it ends. A status line
    // alone is not enough: the running analysis clears it when it finishes, and the question was lost.
    showPane('Ask');
    if (busy) { pendingQuestion = question; setStatus('بسأل سؤالك أول ما يخلص التحليل الحالي.'); return; }
    $('question').value = '';
    analyze(question);
  });

  // Not async: a listener that returns a Promise can swallow replies meant for other
  // listeners (the background answers the Wajhah site through the same message channel).
  chrome.runtime.onMessage.addListener((message, sender) => {
    if (!message || message.type !== 'wajhah:pressed' || !sender.tab) return false;
    // Named from the last reading of that tab (already redacted); an element it did not name is not recorded.
    const known = byTab.get(sender.tab.id);
    const page = known && known.snapshot;
    if (!page || page.url !== message.url) return false;
    const item = [...(page.buttons || []), ...(page.targets || [])].find((entry) => entry.ref === message.ref);
    if (item) pressedOn(sender.tab.id, page.url, item.text.replace(/ — (المختار|القسم الحالي)$/, ''));
    return false;
  });
  chrome.runtime.onMessage.addListener((message, sender) => {
    if (!message || message.type !== 'wajhah:typed' || !sender.tab) return false;
    currentTab().catch(() => null).then((tab) => { if (tab && tab.id === sender.tab.id) noticeTyping(); });
    return false;
  });
  chrome.runtime.onMessage.addListener((message, sender) => {
    if (!message || message.type !== 'wajhah:page-changed') return false;
    currentTab().catch(() => null).then((tab) => {
      if (tab && sender.tab && sender.tab.id === tab.id) pageMayHaveChanged();
    });
    return false;
  });
  // A full navigation (or coming back from a login on another site) also counts.
  chrome.tabs.onUpdated.addListener((id, change) => {
    if (change.status !== 'complete') return;
    currentTab().catch(() => null).then((tab) => { if (tab && tab.id === id) pageMayHaveChanged(); });
  });
  chrome.tabs.onActivated.addListener(() => { refreshSite(); tabSwitched(); });
  chrome.tabs.onUpdated.addListener((_id, change) => { if (change.url) refreshSite(); });
  refreshSite();
  if (await hasConsent()) resume();
  showRequests();
}

init();
