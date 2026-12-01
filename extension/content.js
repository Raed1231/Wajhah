// Wajhah content script: reads the structure of the official portal page the
// user is already signed in to. It never reads or sends typed values (only
// whether a field is filled), never submits, and never clicks for the user.
(() => {
  // A second copy (put back after the extension was updated) takes over only from a copy cut off from the extension.
  if (window.__wajhahGuide && window.__wajhahGuide.alive()) return;

  const REF = 'data-wajhah-ref';
  // Web components keep real controls inside an open shadow root (the DGA design system's <dga-button> on
  // selfservice.hrsd.gov.sa, 28 Nov): every lookup below goes through these roots too, and walks up across them.
  let rootsCache = null;
  function allRoots() {
    if (rootsCache) return rootsCache;
    const roots = [document];
    for (let i = 0; i < roots.length && roots.length < 300; i += 1) {
      for (const el of roots[i].querySelectorAll('*')) if (el.shadowRoot) roots.push(el.shadowRoot);
    }
    return roots;
  }
  const deepAll = (selector) => allRoots().flatMap((root) => [...root.querySelectorAll(selector)]);
  const rootOf = (el) => (el && typeof el.getRootNode === 'function' ? el.getRootNode() : document);
  const upward = (node) => node.parentElement || (node.parentNode && node.parentNode.host) || null;
  function closestDeep(el, selector) {
    for (let node = el; node; node = upward(node)) if (node.matches && node.matches(selector)) return node;
    return null;
  }
  function containsDeep(outer, inner) {
    for (let node = inner; node; node = upward(node)) if (node === outer) return true;
    return false;
  }
  const WIDGET_MARK = 'data-wajhah-widget';
  // Zero-width and bidi control characters show up in CMS-authored labels and only add noise.
  const INVISIBLE = /[\u200B-\u200F\u202A-\u202E\u2066-\u2069\uFEFF]/g;
  const squash = (text, max) => String(text || '').replace(INVISIBLE, '').replace(/\s+/g, ' ').trim().slice(0, max);
  let seq = 0;

  const CONTROLS = 'input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=image]):not([type=reset]), textarea, select';
  const KINDS = {
    text: 'text', search: 'text', tel: 'tel', email: 'email', number: 'number', password: 'password',
    checkbox: 'checkbox', radio: 'radio', file: 'file', date: 'date', 'datetime-local': 'date',
  };

  function isVisible(el) {
    if (!el.isConnected) return false;
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    const box = el.getBoundingClientRect();
    return box.width > 0 || box.height > 0;
  }

  // A real <select> that a styled widget stands in for is either hidden or shrunk to a pixel (select2).
  function isStandIn(el) {
    if (!isVisible(el)) return true;
    if (el.tagName !== 'SELECT') return false;
    const box = el.getBoundingClientRect();
    return (box.width < 5 || box.height < 5) && Boolean(widgetFor(el));
  }

  function kindOf(el) {
    const tag = el.tagName.toLowerCase();
    if (tag === 'textarea') return 'textarea';
    if (tag === 'select') return 'select';
    return KINDS[(el.getAttribute('type') || 'text').toLowerCase()] || 'other';
  }

  function refFor(el, prefix) {
    let ref = el.getAttribute(REF);
    if (!ref) {
      do { ref = prefix + (++seq); } while (document.querySelector(`[${REF}="${ref}"]`));
      el.setAttribute(REF, ref);
    }
    return ref;
  }

  // Controls that belong to a field. Custom dropdown widgets often carry their own search
  // input, which must not make two fields look like one group.
  const WIDGET = '[class*=dropdown], [class*=select2], [class*=choices], [class*=combobox]';
  const groupControls = (scope) => [...scope.querySelectorAll(CONTROLS)].filter((c) => !c.closest(WIDGET));

  // Many sites replace a <select> with a styled widget and hide the real one. The visible
  // widget is what the user sees, so that is what gets highlighted.
  function widgetFor(el) {
    if (el.tagName !== 'SELECT') return null;
    const near = [el.nextElementSibling, el.previousElementSibling].filter(Boolean);
    const inside = el.parentElement ? [...el.parentElement.querySelectorAll(WIDGET)] : [];
    return [...near, ...inside].find((node) => node !== el && isVisible(node)) || null;
  }

  // A required marker is often its own element ("*" in a red span) before the label. Sites
  // keep hidden stars in the page for fields that only become required later, so only a
  // visible star counts.
  const WIDGET_HOST = '.choices, .select2-container, .ng-select, .ant-select, .v-select';
  // The search box a list widget draws in its dropdown (Choices.js, Select2). It stays in the page after
  // the list closes, has no label of its own (e.gmedia.gov.sa: aria-label="false") and is never a field.
  const WIDGET_SEARCH = '.choices__input--cloned, .select2-search__field';
  const WIDGET_OPTION = '[role=option], .choices__item--choice, .select2-results__option, .ng-option, .ant-select-item-option';
  function widgetOptions(el) {
    const host = el.closest(WIDGET_HOST) || widgetFor(el);
    if (!host) return [];
    const texts = [...host.querySelectorAll(WIDGET_OPTION)].filter((node) => !node.matches('.choices__placeholder, .has-no-choices, .has-no-results, [aria-disabled=true]'))
      .map((node) => squash(node.textContent, 80)).filter(Boolean);
    return [...new Set(texts)].slice(0, 40);
  }

  function starFor(el) {
    let scope = el.parentElement;
    for (let depth = 0; scope && depth < 4; depth += 1, scope = scope.parentElement) {
      if (groupControls(scope).length > 1) return false;
      const mark = [...scope.querySelectorAll('span, abbr, i, b, strong, em, sup')].find((node) =>
        /^\*+$/.test(node.textContent.trim()) && isVisible(node) && (node.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING));
      if (mark) return true;
    }
    return false;
  }

  // Required markers drawn by CSS (a ::after star, or a "required" class on the label or the field wrapper)
  // leave no text in the page, so they are read from the style instead.
  const REQUIRED_CLASS = new Set(['required', 'is-required', 'form-required', 'js-form-required', 'ant-form-item-required', 'mandatory',
    'gfield_contains_required']);
  const hasRequiredClass = (node) => [...(node.classList || [])].some((name) => REQUIRED_CLASS.has(name.toLowerCase()));

  function markedRequired(el) {
    const nodes = [];
    if (el.id) { const explicit = rootOf(el).querySelector(`label[for="${CSS.escape(el.id)}"]`); if (explicit) nodes.push(explicit); }
    const wrapper = el.closest('label'); if (wrapper) nodes.push(wrapper);
    for (const id of (el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean)) {
      const node = document.getElementById(id); if (node) nodes.push(node);
    }
    for (const node of nodes) {
      if (hasRequiredClass(node)) return true;
      for (const part of ['::before', '::after']) {
        if ((getComputedStyle(node, part).content || '').includes('*')) return true;
      }
    }
    // Widgets nest groups (Form.io: a "required" component around a Choices .form-group), so look a few up.
    const GROUP = '.form-group, .form-item, .js-form-item, .field, .ant-form-item, .formio-component';
    let group = el.closest(GROUP);
    for (let depth = 0; group && depth < 3; depth += 1, group = group.parentElement && group.parentElement.closest(GROUP)) {
      if (hasRequiredClass(group)) return true;
    }
    return false;
  }

  // Text of a label without the text of the controls inside it.
  function labelOnly(label) {
    const clone = label.cloneNode(true);
    clone.querySelectorAll('input, select, textarea, script, style').forEach((node) => node.remove());
    return clone.textContent;
  }

  function nearestLabel(el) {
    // Walk up a few ancestors (ASP.NET/Bootstrap forms keep the label in the same
    // group or column) and take the last label that precedes the control.
    let scope = el.parentElement;
    for (let depth = 0; scope && depth < 6; depth += 1, scope = scope.parentElement) {
      const controls = groupControls(scope);
      const sameGroup = el.type === 'radio'
        ? [...controls].every((c) => c === el || (c.type === 'radio' && c.name === el.name))
        : controls.length <= 1;
      if (!sameGroup) return '';
      const labels = [...scope.querySelectorAll('label, legend, .control-label, .form-label')].filter((node) =>
        !node.querySelector(CONTROLS) && (node.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING));
      if (labels.length) return labels[labels.length - 1].textContent;
    }
    return '';
  }

  // Survey-style forms (SharePoint/ASP.NET) put the question in a plain <span> or <div> just before the
  // box, with no <label>. Take the short text that precedes the control's own wrapper.
  function titleBefore(el) {
    let scope = el.parentElement;
    for (let depth = 0; scope && depth < 4; depth += 1, scope = scope.parentElement) {
      if (groupControls(scope).length > 1) return '';
      let sibling = scope.previousElementSibling;
      for (let hops = 0; sibling && hops < 2; hops += 1, sibling = sibling.previousElementSibling) {
        const text = squash(sibling.textContent, 120);
        if (text.length > 1 && text.length <= 100 && !sibling.querySelector(CONTROLS)) return text;
      }
    }
    return '';
  }

  // The title of a group of controls that has no legend or label: the short text right before their common box.
  function groupTitle(controls) {
    let box = controls[0] && controls[0].parentElement;
    while (box && !controls.every((control) => box.contains(control))) box = box.parentElement;
    for (let depth = 0; box && depth < 2; depth += 1, box = box.parentElement) {
      let sibling = box.previousElementSibling;
      for (let hops = 0; sibling && hops < 2; hops += 1, sibling = sibling.previousElementSibling) {
        if (sibling.querySelector(CONTROLS) || sibling.querySelector('button')) break;
        const text = squash(sibling.textContent, 120);
        if (text.length > 1 && text.length <= 80) return text;
      }
    }
    return '';
  }

  function findLabel(el) {
    const aria = el.getAttribute('aria-label');
    if (aria) return aria;
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const text = by.split(/\s+/).map((id) => (document.getElementById(id) || {}).textContent || '').join(' ');
      if (squash(text, 5)) return text;
    }
    if (el.id) {
      const explicit = rootOf(el).querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (explicit) return labelOnly(explicit);
    }
    const wrapper = el.closest('label');
    if (wrapper && squash(labelOnly(wrapper), 5)) return labelOnly(wrapper);
    // A label that only wraps the box, with the words right after it ("I agree to … Terms" on investsaudi.sa).
    if (wrapper && wrapper.nextElementSibling && !wrapper.nextElementSibling.querySelector(CONTROLS)) {
      const after = squash(wrapper.nextElementSibling.textContent, 200);
      if (after.length > 2) return after;
    }
    // An upload box titled by its own heading ("Upload File"), not by the field before it.
    if (el.type === 'file') {
      let scope = el.parentElement;
      for (let depth = 0; scope && depth < 3 && groupControls(scope).length <= 1; depth += 1, scope = scope.parentElement) {
        const heading = scope.querySelector('h2, h3, h4, h5, h6, label, legend');
        if (heading && !heading.querySelector(CONTROLS) && squash(heading.textContent, 5)) return heading.textContent;
      }
    }
    if ((el.type === 'checkbox' || el.type === 'radio') && el.parentElement && groupControls(el.parentElement).length <= 1) {
      const own = squash(labelOnly(el.parentElement), 200);
      if (own) return own;
    }
    const near = nearestLabel(el);
    if (near) return near;
    const typed = el.getAttribute('placeholder') || el.getAttribute('title');
    if (typed) return typed;
    if (el.getAttribute('role') === 'combobox' || el.getAttribute('aria-autocomplete')) {
      const drawn = placeholderText(el);
      if (drawn) return drawn;
    }
    return titleBefore(el) || el.name || el.id || '';
  }

  // Some portals write the requirement as text after the label (misa.gov.sa, Gravity Forms: «الاسم الكامل(مطلوب)»).
  const REQUIRED_TEXT = /[(（]\s*(مطلوب|مطلوبة|إلزامي|إلزامية|required)\s*[)）]/i;
  function cleanLabel(raw) {
    const text = squash(raw, 260);
    const bare = text.replace(new RegExp(REQUIRED_TEXT.source, 'gi'), ' ');
    return { text: squash(bare.replace(/\*/g, ''), 260).replace(/[:：]+\s*$/, '').trim().slice(0, 200), star: text.includes('*') || REQUIRED_TEXT.test(text) };
  }

  function hintFor(el) {
    const ids = (el.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
    const described = ids.map((id) => (document.getElementById(id) || {}).textContent || '').join(' ');
    return squash(described || el.getAttribute('placeholder') || '', 200);
  }

  function isFilled(el, kind) {
    if (kind === 'checkbox' || kind === 'radio') return el.checked;
    if (kind === 'file') return !!(el.files && el.files.length);
    // A Choices.js list keeps only the chosen item in its <select>, so that item is at index 0.
    if (kind === 'select') return el.value !== '' && (el.selectedIndex > 0 || Boolean(el.closest(WIDGET_HOST)));
    return el.value.trim().length > 0;
  }

  // Sloppy markup puts the option text in the element right after the control, with no for=.
  function siblingText(control) {
    const next = control.nextElementSibling;
    if (next && /^(LABEL|SPAN)$/.test(next.tagName) && !next.querySelector(CONTROLS)) return squash(next.textContent, 80);
    return '';
  }

  function optionLabel(radio) {
    return squash(radio.id && rootOf(radio).querySelector(`label[for="${CSS.escape(radio.id)}"]`)
      ? labelOnly(rootOf(radio).querySelector(`label[for="${CSS.escape(radio.id)}"]`))
      : radio.closest('label') ? labelOnly(radio.closest('label'))
        : siblingText(radio) || radio.value, 80);
  }


  // Embedded maps (Google Maps and similar) are not form controls, so they would be missed.
  // They are reported as a field the user fills in themselves; nothing is ever clicked on a map.
  const MAP = '.gm-style, iframe[src*="google.com/maps"], iframe[src*="maps.google"], .leaflet-container, .mapboxgl-map, .ol-viewport';

  function mapContainer(el) {
    let node = el;
    while (node.parentElement && node.parentElement !== document.body) {
      const a = node.getBoundingClientRect(); const b = node.parentElement.getBoundingClientRect();
      if (Math.abs(a.width - b.width) > 2 || Math.abs(a.height - b.height) > 2) break;
      node = node.parentElement;
    }
    return node;
  }

  function mapLabel(el) {
    let node = el;
    for (let depth = 0; node && depth < 4; depth += 1, node = node.parentElement) {
      let sibling = node.previousElementSibling;
      for (let hops = 0; sibling && hops < 3; hops += 1, sibling = sibling.previousElementSibling) {
        const text = squash(sibling.textContent, 120);
        if (text.length > 2 && text.length <= 80 && !sibling.querySelector(CONTROLS)) return cleanLabel(text).text;
      }
    }
    return 'تحديد الموقع على الخريطة';
  }

  function collectMaps(limit) {
    const seen = new Set(); const maps = [];
    for (const el of document.querySelectorAll(MAP)) {
      if (maps.length >= limit) break;
      if (el.closest('header, nav, footer')) continue;
      const box = mapContainer(el);
      if (seen.has(box) || !isVisible(box) || box.getBoundingClientRect().width < 150) continue;
      seen.add(box);
      maps.push({ ref: refFor(box, 'f'), kind: 'other', filled: false, label: mapLabel(box), required: false, options: [], hint: 'خريطة تفاعلية' });
    }
    return maps;
  }

  function isMap(el) { return Boolean(el.matches && (el.matches(MAP) || el.querySelector(MAP))); }

  // Upload boxes ("drop files here or browse") in Form.io and dropzone libraries often create the
  // real <input type=file> only after the click, so the page shows an attachment field with no input.
  // Date pickers draw their own controls (flatpickr on Form.io portals such as e.gmedia.gov.sa).
  const CALENDAR = '.flatpickr-calendar, .ui-datepicker, .datepicker-dropdown, .react-datepicker, .air-datepicker';
  // Choices some portals draw with buttons instead of form controls (investsaudi.sa): «Complaint | Inquiry» as a row of
  // buttons, «Select Category» as a button that opens a list of buttons. Read as a choice field (radio / select).
  const CHOICE_PLACEHOLDER = /^\W*(select|choose|اختر|اختار|حدد|no\s)/i;
  const optionTitle = (button) => squash((button.firstElementChild && button.firstElementChild.firstElementChild
    ? button.firstElementChild.firstElementChild.textContent : button.textContent).split('\n')[0], 80);
  function shortTitleBefore(node) {
    let sibling = node.previousElementSibling;
    for (let hops = 0; sibling && hops < 2; hops += 1, sibling = sibling.previousElementSibling) {
      if (sibling.querySelector(CONTROLS) || sibling.querySelector('button')) return '';
      const text = squash(sibling.textContent, 120);
      if (text.length > 1 && text.length <= 80) return text;
    }
    return '';
  }
  function collectChoiceWidgets(limit) {
    const found = [];
    for (const form of document.querySelectorAll('form')) {
      for (const box of form.querySelectorAll('div, [role=radiogroup]')) {
        if (found.length >= limit) return found;
        if (box.closest(PAGE_CHROME) || box.closest(SECTION_LIST) || !isVisible(box) || box.querySelector(CONTROLS)) continue;
        const kids = [...box.children];
        // A row of 2–8 choice buttons and nothing else, titled by the line before it.
        if (kids.length >= 2 && kids.length <= 8 && kids.every((kid) => (kid.tagName === 'BUTTON' && kid.type !== 'submit') || kid.getAttribute('role') === 'radio')
            && kids.every((kid) => { const t = squash(kid.textContent, 60); return t.length > 0 && t.length <= 40; })) {
          const named = box.getAttribute('aria-labelledby') && rootOf(box).getElementById
            ? box.getAttribute('aria-labelledby').split(/\s+/).map((id) => (rootOf(box).getElementById(id) || {}).textContent || '').join(' ') : '';
          const title = cleanLabel(box.getAttribute('aria-label') || named || shortTitleBefore(box));
          if (!title.text) continue;
          if (box.getAttribute('aria-required') === 'true') title.star = true;
          const picked = kids.find((kid) => kid.matches(CHOSEN) || kid.getAttribute('aria-checked') === 'true');
          box.setAttribute(WIDGET_MARK, 'buttons');
          found.push({ ref: refFor(box, 'f'), kind: 'radio', filled: Boolean(picked), label: title.text, required: title.star,
            options: kids.map((kid) => squash(kid.textContent, 80)), hint: '', chosen: picked ? squash(picked.textContent, 80) : '' });
          continue;
        }
        // A label followed by a box whose first child is the button that opens the list.
        const trigger = kids[0];
        const label = box.previousElementSibling;
        if (!trigger || trigger.tagName !== 'BUTTON' || trigger.disabled || !label || label.tagName !== 'LABEL' || label.querySelector(CONTROLS)) continue;
        const title = cleanLabel(label.textContent);
        const shown = squash(trigger.textContent, 80);
        if (!title.text) continue;
        const live = listOptions(trigger);
        const options = live.length ? live : (peeked.get(trigger) || []);
        const picked = shown && shown !== title.text && !CHOICE_PLACEHOLDER.test(shown) ? shown : '';
        trigger.setAttribute(WIDGET_MARK, 'dropdown');
        found.push({ ref: refFor(trigger, 'f'), kind: 'select', filled: Boolean(picked), label: title.text, required: title.star,
          options: [...new Set(options)].slice(0, 40), hint: '', chosen: picked });
      }
    }
    for (const el of deepAll('[role=switch], [role=combobox]')) {
      if (found.length >= limit) break;
      if (el.matches(CONTROLS) || el.closest(WIDGET_HOST) || closestDeep(el, PAGE_CHROME) || !isVisible(el) || el.querySelector(CONTROLS)) continue;
      const root = rootOf(el);
      const byIds = (attr) => (el.getAttribute(attr) || '').split(/\s+/).filter(Boolean).map((id) => (root.getElementById ? root.getElementById(id) : null)).filter(Boolean);
      const title = cleanLabel(el.getAttribute('aria-label') || byIds('aria-labelledby').map((node) => node.textContent).join(' ') || shortTitleBefore(el));
      if (!title.text) continue;
      const required = title.star || el.getAttribute('aria-required') === 'true';
      if (el.getAttribute('role') === 'switch') {
        // An on/off switch is the user's own choice, like a checkbox: read, never pressed for them.
        found.push({ ref: refFor(el, 'f'), kind: 'checkbox', filled: el.getAttribute('aria-checked') === 'true', label: title.text, required, options: [], hint: '',
          chosen: el.getAttribute('aria-checked') === 'true' ? 'نعم' : '' });
        continue;
      }
      // A combobox drawn with ARIA (MUI, ng-select…): its choices are the options of the list it controls, often drawn
      // only while it is open; the shown text is the pick unless it is a placeholder.
      const shown = squash(el.textContent, 80);
      const live = comboOptions(el).map((option) => squash(option.textContent, 80)).filter(Boolean);
      const options = live.length ? live : (peeked.get(el) || []);
      const picked = shown && shown !== title.text && !CHOICE_PLACEHOLDER.test(shown) ? shown : '';
      el.setAttribute(WIDGET_MARK, 'combobox');
      found.push({ ref: refFor(el, 'f'), kind: 'select', filled: Boolean(picked), label: title.text, required,
        options: [...new Set(options)].slice(0, 40), hint: '', chosen: picked });
    }
    return found;
  }
  // The choices of a list drawn by a script: its own option buttons (investsaudi.sa), or [role=option] in the box or
  // in the list it controls (Headless UI on selfservice.hrsd.gov.sa: «المنطقة»). Most are in the page only while open.
  function listOptions(trigger) {
    const box = trigger.parentElement;
    const buttons = box ? [...box.querySelectorAll('button')].filter((button) => button !== trigger && !trigger.contains(button)).map(optionTitle) : [];
    const roles = [...comboOptions(trigger), ...(box ? box.querySelectorAll('[role=option]') : [])]
      .filter((option) => option.getAttribute('aria-disabled') !== 'true').map((option) => squash(option.textContent, 80));
    return [...new Set([...roles, ...buttons].filter(Boolean))];
  }

  // Lists whose choices appear only once opened are opened here, read, and closed with Escape (or a second press on
  // the same button), without choosing; focus and scroll are put back. Only lists: a button the reader took for a
  // list, or one that says it opens a listbox; never a menu, a dialog or a submit button. What is read is kept, so a
  // list is opened once per page. The owner (28 Nov, HRSD «المنطقة»): «ما يمديك تقراها بدون ما افتحها انا».
  const peeked = new WeakMap();
  const LIST_TRIGGER = `[${WIDGET_MARK}=dropdown], [${WIDGET_MARK}=combobox], button[aria-haspopup=listbox], [role=combobox][aria-haspopup=listbox]`;
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  async function peekLists(limit = 8) {
    snapshot(); // marks the lists the reader recognises
    const lists = deepAll(LIST_TRIGGER).filter((el) => !peeked.has(el) && isVisible(el) && !el.disabled && el.type !== 'submit'
      && el.getAttribute('aria-expanded') !== 'true' && !closestDeep(el, PAGE_CHROME) && !listOptions(el).length).slice(0, limit);
    let read = 0;
    for (const el of lists) {
      const focused = document.activeElement;
      const scroll = [window.scrollX, window.scrollY];
      el.click();
      let options = [];
      for (let tries = 0; tries < 12 && !options.length; tries += 1) { await wait(100); options = listOptions(el); }
      peeked.set(el, options.slice(0, 40));
      if (options.length) read += 1;
      const isOpen = () => el.getAttribute('aria-expanded') === 'true' || listOptions(el).length > 0;
      for (const target of [document.activeElement, el]) {
        if (target) target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true }));
      }
      await wait(150);
      if (isOpen()) { el.click(); await wait(150); }
      if (focused && focused !== document.body && typeof focused.focus === 'function') focused.focus({ preventScroll: true });
      else if (document.activeElement === el) el.blur();
      window.scrollTo(scroll[0], scroll[1]);
    }
    return read;
  }

  function comboOptions(el) {
    const root = rootOf(el);
    const ids = `${el.getAttribute('aria-controls') || ''} ${el.getAttribute('aria-owns') || ''}`.split(/\s+/).filter(Boolean);
    const lists = ids.map((id) => (root.getElementById ? root.getElementById(id) : null)).filter(Boolean);
    if (el.nextElementSibling) lists.push(el.nextElementSibling);
    if (el.parentElement) lists.push(el.parentElement);
    return [...new Set(lists.flatMap((list) => [...list.querySelectorAll('[role=option]')]))].filter((option) => option.getAttribute('aria-disabled') !== 'true');
  }
  const DROP_ZONE = '.fileSelector, .dropzone, [class*=dropzone], [class*=drop-zone], [class*=file-drop], [class*=upload-area]';
  const FIELD_GROUP = '.formio-component, .form-group, .form-item, .field, .ant-form-item';
  // Form.io lists uploaded files as rows under a "file name / size" header row; dropzone adds previews.
  function hasUploadedFile(group) {
    if (group.querySelector('.dz-preview')) return true;
    return [...group.querySelectorAll('.list-group-item')].some((row) =>
      !row.matches('.list-group-header') && row.querySelector('a[href], [ref=fileStatusRemove], .fa-remove, .fa-times'));
  }

  function collectDropZones(limit) {
    const zones = [];
    const seen = new Set();
    for (const el of document.querySelectorAll(DROP_ZONE)) {
      if (zones.length >= limit) break;
      if (el.closest('header, nav, footer') || !isVisible(el)) continue;
      const group = el.closest(FIELD_GROUP) || el.parentElement;
      if (!group || seen.has(group) || group.querySelector('input[type=file]')) continue;
      if ([...seen].some((other) => other.contains(el))) continue;
      seen.add(group);
      const labelNode = group.querySelector('label, .control-label, .form-label');
      const { text, star } = cleanLabel(labelNode ? labelNode.textContent : mapLabel(el));
      const required = star || hasRequiredClass(group) || Boolean(labelNode && (hasRequiredClass(labelNode) || labelNode.matches('.field-required')));
      zones.push({ ref: refFor(el, 'f'), kind: 'file', filled: hasUploadedFile(group), label: text || 'مرفق', required, options: [], hint: '' });
    }
    // Once a file is attached, Form.io removes the drop zone of a one-file field and shows the file instead. The field
    // is still there (and still required): report it as attached rather than let it vanish.
    for (const group of document.querySelectorAll('.formio-component-file')) {
      if (zones.length >= limit) break;
      if (seen.has(group) || !isVisible(group) || group.querySelector('input[type=file]') || !hasUploadedFile(group)) continue;
      if ([...seen].some((other) => other.contains(group) || group.contains(other))) continue;
      seen.add(group);
      const labelNode = group.querySelector('label, .control-label, .form-label');
      if (!labelNode) continue;
      const { text, star } = cleanLabel(labelNode.textContent);
      const required = star || hasRequiredClass(group) || hasRequiredClass(labelNode) || labelNode.matches('.field-required');
      zones.push({ ref: refFor(group, 'f'), kind: 'file', filled: true, label: text || 'مرفق', required, options: [], hint: '' });
    }
    return zones;
  }

  // Chat-bot widgets and "was this page useful?" surveys sit on many portals; they are not part of the form.
  const NOISE = /hudhud|chatbot|livechat/i;
  const RATING_WIDGET = '[class*=vote-useful], [class*=rating-region], [class*=page-rating], [class*=page-feedback], [class*=useful-wrapper]';

  // Honeypots and visually-hidden inputs: the box exists but sits far outside the page, or it is
  // taken out of the tab order with no label. A person never sees or fills them.
  function isOffscreen(el) {
    const box = el.getBoundingClientRect();
    const left = box.left + window.scrollX; const right = box.right + window.scrollX;
    return right <= 0 || left >= document.documentElement.scrollWidth + 200 || box.bottom + window.scrollY <= 0;
  }

  // A custom combobox (react-select and similar) keeps a technical id on its input; the readable
  // name is the placeholder text drawn next to it.
  function placeholderText(el) {
    let scope = el.parentElement;
    for (let depth = 0; scope && depth < 4; depth += 1, scope = scope.parentElement) {
      const node = scope.querySelector('[class*=placeholder]');
      if (node && squash(node.textContent, 80)) return node.textContent;
    }
    return '';
  }
  const PAGE_SURVEY = /هل (كانت|كان|استفدت|وجدت)[^؟?]{0,40}(الصفحة|المعلومات|مفيد)|was this page (helpful|useful)/i;

  function collectFields() {
    const fields = [];
    const owners = [];
    const doneRadioGroups = new Set();
    const doneCheckGroups = new Set();
    for (const el of deepAll(CONTROLS)) {
      if (fields.length >= 60) break;
      if (el.matches(WIDGET_SEARCH) && (el.closest(WIDGET_HOST) || document).querySelector('select')) continue; // a list's own search box
      if (el.closest(CALENDAR)) continue; // a date picker's own month list and year box («شهر»، «سنة»), not fields
      if (el.matches(':disabled') || closestDeep(el, 'header, nav, footer, [role=search], [role=navigation]') || el.closest(RATING_WIDGET) || NOISE.test(`${el.name} ${el.id} ${el.className}`)) continue;
      // Read-only boxes that already hold a value are display fields. Empty read-only boxes stay: date pickers use them.
      if (el.readOnly && el.value.trim() && !['checkbox', 'radio'].includes(el.type)) continue;
      const kind = kindOf(el);
      if (kind !== 'file' && !isVisible(el) && !widgetFor(el)) continue;
      if (kind !== 'file' && isVisible(el) && isOffscreen(el)) continue;
      // Anti-spam honeypots are hidden from people and screen readers (aria-hidden) but still have a box.
      // (select2 marks the real <select> aria-hidden and shrinks it to 1px, but a visible widget stands in for it.)
      // An open list or dialog (Headless UI on selfservice.hrsd.gov.sa) hides the rest of the page the same way while it
      // is open, but also makes it inert: those fields are still the form's (a reading then kept «المنطقة» alone).
      const hidden = el.closest('[aria-hidden=true]');
      if (isVisible(el) && hidden && !hidden.closest('[inert]') && !widgetFor(el)) continue;
      // A fully transparent control that the keyboard cannot reach is a library helper (Form.io's
      // "autocomplete" input), not a field. Styled checkboxes are transparent too, but focusable.
      if (isVisible(el) && el.tabIndex < 0 && getComputedStyle(el).opacity === '0') continue;
      const base = { ref: refFor(el, 'f'), kind, filled: isFilled(el, kind) };
      if (kind === 'radio') {
        const key = el.name || base.ref;
        if (doneRadioGroups.has(key)) continue;
        doneRadioGroups.add(key);
        const group = el.name ? [...rootOf(el).querySelectorAll(`input[type=radio][name="${CSS.escape(el.name)}"]`)] : [el];
        const fieldset = el.closest('fieldset');
        const legend = fieldset && fieldset.querySelector('legend');
        const { text, star } = cleanLabel(legend ? legend.textContent : nearestLabel(el) || groupTitle(group) || el.name);
        if (PAGE_SURVEY.test(text)) continue;
        const options = group.map(optionLabel).filter(Boolean).slice(0, 40);
        // A lone radio (each one has its own name, or the group label is missing) reads as a checkbox-like choice.
        const lone = options.length === 1 && (!text || text === el.name);
        const picked = group.find((r) => r.checked);
        fields.push({
          ...base, label: lone ? options[0] : text, required: el.required || star, filled: Boolean(picked),
          options: lone ? [] : options, hint: '', chosen: picked && !lone ? optionLabel(picked) : '',
        });
        owners.push(el.form || null);
        continue;
      }
      let { text, star } = cleanLabel(findLabel(el));
      if (PAGE_SURVEY.test(text)) continue;
      if (kind === 'checkbox') {
        // Checkboxes under one title ("Type of Complaint(Required)" on misa.gov.sa) are one field with choices: the
        // title says whether ticking at least one is required, and the choices are what the list offers.
        const set = el.closest('fieldset');
        const title = set && set.querySelector('legend');
        const boxes = set ? groupControls(set).filter((c) => c.type === 'checkbox' && !c.matches(':disabled')) : [];
        if (title && !title.contains(el) && boxes.length > 1) {
          if (doneCheckGroups.has(set)) continue;
          doneCheckGroups.add(set);
          const heading = cleanLabel(title.textContent);
          const labels = boxes.map((box) => cleanLabel(findLabel(box)).text).filter(Boolean);
          const picked = boxes.filter((box) => box.checked).map((box) => cleanLabel(findLabel(box)).text);
          fields.push({
            ...base, label: heading.text, required: heading.star || hasRequiredClass(set), filled: picked.length > 0,
            options: labels.slice(0, 40).map((label) => label.slice(0, 80)), hint: '', chosen: picked.join('، ').slice(0, 80),
          });
          owners.push(el.form || null);
          continue;
        }
      }
      const field = {
        ...base, label: text, required: el.required || el.getAttribute('aria-required') === 'true' || star || starFor(el) || markedRequired(el),
        options: [], hint: hintFor(el),
      };
      if (kind === 'select') {
        if (el.closest(WIDGET_HOST) && el.value !== '') {
          // After a pick, Choices.js keeps only the chosen item in its <select> (as markup). Reading it would send
          // the user's own choice as "the list", and the knowledge base must never keep what the user chose:
          // take every choice from the widget's dropdown instead (none if it has not been drawn yet).
          field.options = widgetOptions(el);
        } else {
          field.options = [...el.options].map((o) => squash(o.textContent.replace(/<[^>]*>/g, ' '), 80)).filter(Boolean).slice(0, 40);
          // Choices.js (Form.io) and similar widgets keep the real <select> empty and list the options themselves.
          if (!field.options.length) field.options = widgetOptions(el);
        }
      }
      // Which choice of a list is picked. It stays in the browser: the panel removes it before sending and only
      // names it, with sharing on, as "picking X here brings up these fields" (see branchFor in sidepanel.js).
      if (kind === 'select') field.chosen = field.filled ? squash(String((el.selectedOptions[0] || {}).textContent || '').replace(/<[^>]*>/g, ' '), 80) : '';
      if (kind === 'checkbox') field.chosen = el.checked ? 'نعم' : '';
      if (el.maxLength > 0 && el.maxLength < 100000) field.max_length = el.maxLength;
      fields.push(field);
      owners.push(el.form || null);
    }
    // A page can carry a second, unrelated form (a "was this page useful?" survey, a newsletter box).
    // When one form has required fields and another has none, only the first is the form to fill.
    const requiredForms = new Set(owners.filter((_, i) => fields[i].required));
    const forms = new Set(owners.filter(Boolean));  // controls outside any <form> are always kept
    const trimmed = forms.size > 1 && requiredForms.size > 0
      ? fields.filter((_, i) => !owners[i] || requiredForms.has(owners[i])) : fields;
    const withChoices = trimmed.concat(collectChoiceWidgets(60 - trimmed.length));
    const withZones = withChoices.concat(collectDropZones(60 - withChoices.length));
    // In the order the user meets them on the page, whichever way each one was found.
    const anchorOf = (el) => { let node = el; while (node && rootOf(node) !== document && rootOf(node).host) node = rootOf(node).host; return node; };
    const at = (field) => anchorOf(byRef(field.ref));
    withZones.sort((a, b) => (at(a) && at(b) && at(a) !== at(b) ? (at(a).compareDocumentPosition(at(b)) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1) : 0));
    return withZones.concat(collectMaps(60 - withZones.length));
  }

  const CONSENT = '[id*=cookie i], [class*=cookie i], [id*=consent i], [class*=consent i], [aria-label*=cookie i]';

  // Page furniture (header, menus, footer) is listed after the page's own buttons, so a long
  // header or a row of filter chips cannot crowd out the button the user actually needs.
  const PAGE_CHROME = 'header, nav, footer, aside, [role=banner], [role=navigation], [role=contentinfo]';
  const MAX_BUTTONS = 60;

  // The title of the card a button sits in: the nearest ancestor that holds a heading of its own.
  // The card an action belongs to, named by its heading, or else by its own first line of text («سوء تعامل موظف»
  // above «طلب جديد» on selfservice.hrsd.gov.sa) as long as the box holds only this one of the same-named actions.
  // A heading anywhere in the card wins over plain text nearer the button: on e.gmedia.gov.sa (30 Nov) the line
  // «زمن التنفيذ: فوري» beside «تقديم طلب» named two cards by their duration, not by their service, and the guide
  // sent the user to the wrong one. Plain text names the card only when the card has no heading at all.
  function cardTitle(el, sameNamed = [el]) {
    const own = squash(el.textContent, 80);
    const ACTION = 'button, a, [role=button], [role=link], input, select, textarea';
    let plainTitle = '';
    let node = upward(el);
    for (let depth = 0; node && node !== document.body && depth < 7; depth += 1, node = upward(node)) {
      if (!node.querySelectorAll) continue;
      if (sameNamed.filter((other) => containsDeep(node, other)).length > 1) break;
      const heading = [...node.querySelectorAll('h1, h2, h3, h4, h5, h6, [class*=title], [class*=Title]')]
        .find((h) => !containsDeep(h, el) && isVisible(h) && squash(h.textContent, 60));
      if (heading) return squash(heading.textContent, 60);
      if (plainTitle) continue;
      // Plain text only: a sibling button («تفاصيل الخدمة») or link is another action, not the card's name.
      const plain = [...node.children].find((child) => !containsDeep(child, el) && !child.shadowRoot && !child.matches(ACTION)
        && !child.querySelector(ACTION) && isVisible(child) && squash(child.textContent, 60) && squash(child.textContent, 60) !== own);
      if (plain) plainTitle = squash(plain.textContent, 60);
    }
    return plainTitle;
  }

  function collectButtons() {
    const found = [];
    for (const el of deepAll('button, input[type=submit], input[type=button], a.btn, [role=button]')) {
      if (found.length >= 150) break;
      if (!isVisible(el) || el.matches(':disabled') || closestDeep(el, CONSENT)) continue;
      // A web component's host that is itself [role=button] and holds the real button: keep only the inner one.
      if (el.shadowRoot && el.shadowRoot.querySelector('button')) continue;
      const text = squash(el.tagName === 'INPUT' ? el.value : el.textContent, 80);
      if (text) found.push({ el, text });
    }
    // "تقديم طلب" on every service card means nothing alone: name each one after its card.
    const counts = new Map();
    for (const item of found) counts.set(item.text, (counts.get(item.text) || 0) + 1);
    const seen = new Set();
    const main = [];
    const edge = [];
    for (const item of found) {
      let text = item.text;
      const inChrome = Boolean(closestDeep(item.el, PAGE_CHROME));
      if (counts.get(text) > 1 && !inChrome) {
        const title = cardTitle(item.el, found.filter((other) => other.text === item.text).map((other) => other.el));
        if (title && title !== text) text = squash(text + ' — ' + title, 80);
      }
      if (isChosenInRow(item.el)) text = squash(text, 80 - CHOSEN_MARK.length) + CHOSEN_MARK;
      if (seen.has(text)) continue; // the same control drawn twice (desktop and mobile headers)
      seen.add(text);
      (inChrome ? edge : main).push({ el: item.el, text });
    }
    return [...main, ...edge].slice(0, MAX_BUTTONS).map((item) => ({ ref: refFor(item.el, 'b'), text: item.text }));
  }

  // Things a user may need to press that are not buttons: links, menu items and card
  // headings (the portal's "complaint" card is a plain div with a heading, no link).
  const MAX_TARGETS = 60;
  // Tabs and steps of a form split into sections: which one is open now, so the guide can name the next.
  const SECTION_LIST = '.nav-tabs, [role=tablist], .nav-pills, [class*=wizard], [class*=stepper], [class*=steps]';
  const CURRENT = '.active, .current, [aria-selected=true], [aria-current=page], [aria-current=step], [aria-current=true]';
  function isCurrentSection(el) {
    if (!el.closest(SECTION_LIST)) return false;
    return el.matches(CURRENT) || Boolean(el.parentElement && el.parentElement.matches(CURRENT));
  }

  // The chosen chip in a row of filters. e.gmedia.gov.sa marks it only by its colour classes (bg-primary
  // against bg-background), with no .active and no aria. Without this mark the guide kept pointing at the
  // filter the user had already pressed, and the page never changed. Classes, not computed colours: a
  // hover changes the colour, not the class list.
  const CHOSEN = '[aria-pressed=true], [aria-selected=true], [aria-checked=true], [aria-current=true], [aria-current=page], .active, .selected';
  const CHOSEN_MARK = ' — المختار';
  function isChosenInRow(el) {
    const row = el.parentElement;
    if (!row || el.closest(SECTION_LIST)) return false; // tabs are marked «القسم الحالي» instead
    const peers = [...row.children].filter((child) => child.tagName === el.tagName && isVisible(child));
    if (peers.length < 4) return false; // a card's two buttons or a form's save/cancel are not a filter row
    const marked = peers.filter((child) => child.matches(CHOSEN));
    if (marked.length) return marked.length === 1 && marked[0] === el;
    const look = (child) => [...child.classList].sort().join(' ');
    const others = peers.filter((child) => child !== el).map(look);
    return Boolean(look(el)) && others.every((other) => other === others[0]) && others[0] !== look(el);
  }

  // A heading is something to press only on a card: inside a pressable element (or one drawn with a hand cursor), or
  // one of a row of look-alike boxes each with its own heading (tawasul's cards are plain divs, their click added by
  // script). The page's own title is not («تقديم بلاغ على أحد موظفي الوزارة» on selfservice.hrsd.gov.sa was pointed
  // at as the next step and nothing happened when pressed).
  function isCardHeading(heading) {
    let node = heading;
    for (let depth = 0; node && node !== document.body && depth < 4; depth += 1, node = upward(node)) {
      if (node.nodeType !== 1) continue;
      if (node.matches('a[href], [onclick], [role=button], [role=link], [tabindex="0"]') || getComputedStyle(node).cursor === 'pointer') return true;
      const row = node.parentElement;
      if (depth > 0 && row) {
        const look = (el) => `${el.tagName} ${el.className}`;
        const alike = [...row.children].filter((el) => look(el) === look(node) && el.querySelector('h1, h2, h3, h4, h5, h6'));
        if (alike.length >= 2) return true;
      }
    }
    return false;
  }

  function collectTargets(knownTexts) {
    const found = [];
    const nodes = deepAll('a[href], [onclick], [role=link], [role=tab], [role=menuitem], [tabindex="0"], h2, h3, h4, h5, h6, summary');
    for (const el of nodes) {
      if (found.length >= 300) break;
      if (!isVisible(el) || el.matches('button, input, select, textarea')) continue;
      if (/^H[1-6]$/.test(el.tagName) && !isCardHeading(el)) continue;
      const text = squash(el.textContent, 80);
      // A heading inside its own link is one target, not two.
      if (!text || found.some((item) => item.text === text && item.el.contains(el))) continue;
      found.push({ el, text });
    }
    // Same-named links on several cards ("تقديم الطلب", "اعرف المزيد") are named after their card,
    // and the page's own links come before the header and menus, as with buttons.
    const counts = new Map();
    for (const item of found) counts.set(item.text, (counts.get(item.text) || 0) + 1);
    const seen = new Set(knownTexts);
    const main = [];
    const edge = [];
    for (const item of found) {
      let text = item.text;
      const inChrome = Boolean(closestDeep(item.el, PAGE_CHROME));
      if (counts.get(text) > 1 && !inChrome && !/^H[1-6]$/.test(item.el.tagName)) {
        const title = cardTitle(item.el, found.filter((other) => other.text === item.text).map((other) => other.el));
        if (title && title !== text) text = squash(text + ' — ' + title, 80);
      }
      if (isCurrentSection(item.el)) text = squash(text + ' — القسم الحالي', 80);
      else if (isChosenInRow(item.el)) text = squash(text, 80 - CHOSEN_MARK.length) + CHOSEN_MARK;
      if (seen.has(text)) continue;
      seen.add(text);
      (inChrome ? edge : main).push({ el: item.el, text });
    }
    return [...main, ...edge].slice(0, MAX_TARGETS).map((item) => ({ ref: refFor(item.el, 'c'), text: item.text }));
  }

  function collectTexts(selector, limit, max) {
    const seen = new Set();
    for (const el of deepAll(selector)) {
      if (seen.size >= limit) break;
      const text = squash(el.textContent, max);
      if (text && isVisible(el)) seen.add(text);
    }
    return [...seen];
  }

  function snapshot() {
    rootsCache = null;
    rootsCache = allRoots(); // one walk through the shadow roots for the whole reading
    try { return readPage(); } finally { rootsCache = null; }
  }

  function readPage() {
    const buttons = collectButtons();
    const raw = {
      // Only the page address, never the query string or fragment (they can carry ids).
      url: location.origin + location.pathname,
      title: squash(document.title, 200),
      headings: collectTexts('h1, h2, h3, h4, legend', 12, 160),
      fields: collectFields(),
      buttons,
      targets: collectTargets(buttons.map((b) => b.text)),
      messages: collectTexts('[role=alert], .alert, .validation-summary-errors, .field-validation-error, .text-danger, .invalid-feedback', 10, 200),
    };
    const { redactDeep } = globalThis.__wajhahRedact || {};
    // Fail closed: without the redactor nothing is sent.
    if (!redactDeep) throw new Error('redactor_missing');
    const { url, ...rest } = raw;
    return { url, ...redactDeep(rest) };
  }

  const byRef = (ref) => {
    const selector = `[${REF}="${CSS.escape(String(ref))}"]`;
    return document.querySelector(selector) || deepAll(selector)[0] || null;
  };

  function highlight(ref) {
    const found = byRef(ref);
    if (!found) return false;
    const el = (isStandIn(found) && widgetFor(found)) || found;
    el.scrollIntoView({ block: 'center', behavior: 'smooth' });
    const saved = { outline: el.style.outline, offset: el.style.outlineOffset };
    el.style.outline = '3px solid #d9a400';
    el.style.outlineOffset = '3px';
    setTimeout(() => { el.style.outline = saved.outline; el.style.outlineOffset = saved.offset; }, 2500);
    return true;
  }

  function setNative(el, value) {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype
      : el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
  }

  // Only plain text-like fields, lists and radio options are filled, and only when the
  // user presses the button for that field. Passwords, files and checkboxes are refused.
  // options.onlyEmpty: leave a field alone if it already holds something (used by "fill all").
  // options.quiet: do not scroll to and flash each field.
  function fillWidget(el, text, options) {
    const wanted = squash(text, 80);
    if (el.getAttribute(WIDGET_MARK) === 'buttons') {
      const kids = [...el.children];
      if (options.onlyEmpty && kids.some((kid) => kid.matches(CHOSEN) || kid.getAttribute('aria-checked') === 'true')) return { ok: false, reason: 'already_filled' };
      const button = kids.find((kid) => squash(kid.textContent, 80) === wanted);
      if (!button) return { ok: false, reason: 'option_not_found' };
      button.click();
      return { ok: true };
    }
    if (el.getAttribute(WIDGET_MARK) === 'combobox') {
      const shown = squash(el.textContent, 80);
      if (options.onlyEmpty && shown && !CHOICE_PLACEHOLDER.test(shown)) return { ok: false, reason: 'already_filled' };
      const pick = () => comboOptions(el).find((option) => squash(option.textContent, 80) === wanted);
      return new Promise((resolve) => {
        const ready = pick();
        if (!ready) el.click();
        setTimeout(() => {
          const option = ready || pick();
          if (!option) { el.click(); resolve({ ok: false, reason: 'option_not_found' }); return; }
          option.click();
          resolve({ ok: true });
        }, ready ? 0 : 400);
      });
    }
    // A button that opens a list: open it, press the matching choice, as the user would.
    const box = el.parentElement;
    const shown = squash(el.textContent, 80);
    const label = box.previousElementSibling ? cleanLabel(box.previousElementSibling.textContent).text : '';
    if (options.onlyEmpty && shown && shown !== label && !CHOICE_PLACEHOLDER.test(shown)) return { ok: false, reason: 'already_filled' };
    const choose = () => [...box.querySelectorAll('button')].find((button) => button !== el && !el.contains(button) && optionTitle(button) === wanted);
    return new Promise((resolve) => {
      const ready = choose();
      if (!ready) el.click();
      setTimeout(() => {
        const button = ready || choose();
        if (!button) { if (!ready) el.click(); resolve({ ok: false, reason: 'option_not_found' }); return; }
        button.click();
        resolve({ ok: true });
      }, ready ? 0 : 400);
    });
  }

  function fill(ref, value, options = {}) {
    const el = byRef(ref);
    if (!el) return { ok: false, reason: 'not_found' };
    if (el.hasAttribute(WIDGET_MARK)) {
      const done = fillWidget(el, String(value || ''), options);
      const show = (result) => { if (result.ok && !options.quiet) highlight(ref); return result; };
      return done && typeof done.then === 'function' ? done.then(show) : show(done);
    }
    const kind = kindOf(el);
    if (['password', 'file', 'checkbox'].includes(kind) || isMap(el) || !el.matches(CONTROLS)) return { ok: false, reason: 'not_allowed' };
    if (options.onlyEmpty) {
      const group = kind === 'radio' && el.name ? [...rootOf(el).querySelectorAll(`input[type=radio][name="${CSS.escape(el.name)}"]`)] : [el];
      if (group.some((member) => isFilled(member, kind))) return { ok: false, reason: 'already_filled' };
    }
    // A hidden <select> behind a styled widget would change without the page noticing.
    // A list drawn by a widget (Choices.js on Form.io portals): the panel may pick through the form library itself.
    if (isStandIn(el)) return { ok: false, reason: 'custom_widget', name: el.tagName === 'SELECT' ? String(el.name || '').slice(0, 200) : '' };
    const text = String(value || '');
    if (kind === 'radio') {
      const group = el.name ? [...rootOf(el).querySelectorAll(`input[type=radio][name="${CSS.escape(el.name)}"]`)] : [el];
      const target = group.find((r) => optionLabel(r) === squash(text, 80));
      if (!target) return { ok: false, reason: 'option_not_found' };
      target.click();
    } else if (kind === 'select') {
      const option = [...el.options].find((o) => squash(o.textContent, 80) === squash(text, 80));
      if (!option) return { ok: false, reason: 'option_not_found' };
      setNative(el, option.value);
      el.dispatchEvent(new Event('change', { bubbles: true }));
    } else {
      setNative(el, el.maxLength > 0 ? text.slice(0, el.maxLength) : text);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    }
    if (!options.quiet) highlight(ref);
    return { ok: true };
  }

  // «تراجع»: empties a field the panel itself filled a moment ago (text, or a list back to its empty first choice).
  // Never a widget, a radio, a checkbox or a file: those are the user's to change.
  function clear(ref) {
    const el = byRef(ref);
    if (!el || el.hasAttribute(WIDGET_MARK) || isStandIn(el)) return { ok: false, reason: 'not_allowed' };
    const kind = kindOf(el);
    if (kind === 'select') {
      const empty = [...el.options].find((o) => o.value === '');
      if (!empty) return { ok: false, reason: 'not_allowed' };
      setNative(el, '');
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return { ok: true };
    }
    if (!el.matches('textarea, input') || ['password', 'file', 'checkbox', 'radio'].includes(kind)) return { ok: false, reason: 'not_allowed' };
    setNative(el, '');
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return { ok: true };
  }

  const alive = () => { try { return Boolean(chrome.runtime && chrome.runtime.id); } catch { return false; } };
  window.__wajhahGuide = { snapshot, highlight, fill, alive };

  if (typeof chrome === 'undefined' || !chrome.runtime || !chrome.runtime.onMessage) return;

  chrome.runtime.onMessage.addListener((message, _sender, respond) => {
    if (!message || typeof message.type !== 'string' || !message.type.startsWith('wajhah:')) return false;
    try {
      if (message.type === 'wajhah:snapshot') respond({ ok: true, snapshot: snapshot() });
      else if (message.type === 'wajhah:peek') {
        peekLists().then((read) => respond({ ok: true, read }), () => respond({ ok: false, reason: 'error' }));
        return true; // the answer comes once the lists were opened and closed
      }
      else if (message.type === 'wajhah:highlight') respond({ ok: highlight(message.ref) });
      else if (message.type === 'wajhah:clear') respond(clear(message.ref));
      else if (message.type === 'wajhah:fill') {
        const result = fill(message.ref, message.value, { onlyEmpty: message.onlyEmpty === true, quiet: message.quiet === true });
        if (result && typeof result.then === 'function') {
          result.then(respond, () => respond({ ok: false, reason: 'error' }));
          return true; // the answer comes once the list has opened
        }
        respond(result);
      }
      else respond({ ok: false, reason: 'unknown_message' });
    } catch (error) {
      respond({ ok: false, reason: 'error' });
    }
    return false;
  });

  // Tell the side panel when the page changes so it can offer a fresh analysis.
  // Typing and our own highlight only change attributes/values, which are not observed.
  let timer = null;
  const notify = () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      try { chrome.runtime.sendMessage({ type: 'wajhah:page-changed', url: location.href.split(/[?#]/)[0] }); } catch (error) { /* extension reloaded */ }
    }, 800);
  };
  new MutationObserver(notify).observe(document.documentElement, { childList: true, subtree: true });
  // The user typed or picked something: the panel re-reads which fields are filled (locally, no AI) and moves on to
  // the next field that is theirs. Only that something changed is said, never what.
  let typedTimer = null;
  const typed = (event) => {
    if (!event.isTrusted) return;
    clearTimeout(typedTimer);
    typedTimer = setTimeout(() => {
      try { chrome.runtime.sendMessage({ type: 'wajhah:typed', url: location.href.split(/[?#]/)[0] }); } catch (error) { /* extension reloaded */ }
    }, 700);
  };
  document.addEventListener('input', typed, true);
  document.addEventListener('change', typed, true);
  // Switching a tab or opening a section often only toggles classes, which the observer above
  // does not see; a click is the user's own act, so it is a cheap moment to let the panel check.
  document.addEventListener('click', notify, true);
  // Which button or link the user pressed, so the way to the form is learnt from what users did, not from what the
  // guide suggested (a wrong suggestion used to become the recorded way, and a missing one left none). Only the
  // reference of an element the last reading already named is sent; the panel names it from that reading, which
  // went through the redactor. Header and footer buttons (a greeting with the user's name, the language switch)
  // are not steps on the way; their links are.
  document.addEventListener('click', (event) => {
    if (!event.isTrusted) return; // the reader's own opening of a list is not the user's press
    const path = typeof event.composedPath === 'function' ? event.composedPath() : [event.target];
    const el = path.find((node) => node && node.getAttribute && /^[bc]\d+$/.test(node.getAttribute(REF) || ''));
    if (!el) return;
    if (closestDeep(el, 'header, footer, [role=banner], [role=contentinfo]') && !el.matches('a[href]')) return;
    try { chrome.runtime.sendMessage({ type: 'wajhah:pressed', ref: el.getAttribute(REF), url: location.href.split(/[?#]/)[0] }); } catch (error) { /* extension reloaded */ }
  }, true);
  window.addEventListener('popstate', notify);
  window.addEventListener('hashchange', notify);
})();
