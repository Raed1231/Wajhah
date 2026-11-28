// Runs in the page itself (world: 'MAIN'), only when the side panel asks, only on the covered authorities' hosts.
// It READS the form definition a form library keeps in the page and returns the form's map: every field, which
// ones are required, the choices of each list, and which choice brings up which fields. Nothing on the page is
// changed: conditions are evaluated on made-up data, never on what the user typed or picked, and no user value
// is read. The result is plain data; the panel and the server treat it as untrusted.
(() => {
  const MAX_FIELDS = 120;
  const KINDS = { textfield: 'text', textarea: 'textarea', email: 'email', phoneNumber: 'tel', number: 'number', currency: 'number',
    password: 'password', select: 'select', radio: 'radio', selectboxes: 'checkbox', checkbox: 'checkbox', datetime: 'date', day: 'date',
    time: 'text', file: 'file', url: 'text', tags: 'text', signature: 'other', address: 'text' };
  const PERSONAL = /جنس|الجنسية|الحالة الاجتماعية|ديانة|العمر|تاريخ الميلاد|gender|\bsex\b|nationality|marital|religion|\bage\b|birth/i;
  const clip = (text, max) => String(text == null ? '' : text).replace(/\s+/g, ' ').trim().slice(0, max);
  const ANY = '(أي خيار)'; // a list whose choices come from the authority's server: "after any pick"
  // Form.io stores a list's value the way its dataType says; 'auto' (the default) turns "6" into 6, so a condition
  // such as `data.type === 6` holds. Conditions must be tried with the value as the form would store it.
  function stored(component, value) {
    const type = component.dataType || 'auto';
    if (type === 'string') return String(value);
    if (type === 'number') return Number(value);
    if (type === 'boolean') return value === true || value === 'true';
    if (typeof value === 'string' && /^-?\d+(\.\d+)?$/.test(value.trim())) return Number(value);
    if (value === 'true' || value === 'false') return value === 'true';
    return value;
  }

  function formioMap() {
    const library = window.Formio;
    if (!library || !library.forms || !library.Utils || typeof library.Utils.checkCondition !== 'function') return null;
    const forms = Object.values(library.forms).filter((form) => form && form.form && form.element && form.element.isConnected);
    if (!forms.length) return null;
    // The form with the most components is the one the user is filling (a page may also hold a small search form).
    const form = forms.sort((a, b) => JSON.stringify(b.form.components || []).length - JSON.stringify(a.form.components || []).length)[0];
    const t = (text) => { try { return clip(typeof form.t === 'function' ? form.t(String(text || '')) : text, 200); } catch (error) { return clip(text, 200); } };

    const items = [];
    function walk(components, ancestors, section) {
      for (const component of components || []) {
        if (!component || typeof component !== 'object' || items.length >= MAX_FIELDS) continue;
        if (component.type === 'tabs' && Array.isArray(component.components)) {
          for (const tab of component.components) walk(tab.components, [...ancestors, component, tab], t(tab.label) || section);
          continue;
        }
        const isPage = form.form.display === 'wizard' && component.type === 'panel' && ancestors.length === 0;
        const here = isPage ? (t(component.title) || section) : section;
        const kind = KINDS[component.type];
        if (component.input && kind && !component.hidden && component.type !== 'hidden') {
          const values = (component.data && Array.isArray(component.data.values) ? component.data.values : null) || (Array.isArray(component.values) ? component.values : []);
          let fromServer = component.type === 'select' && component.dataSrc && component.dataSrc !== 'values';
          let options = values.filter((v) => v && v.label !== undefined).map((v) => ({ label: t(v.label), value: v.value }));
          if (fromServer) {
            // Choices the list already fetched from the authority's server (it was opened): usable like listed ones.
            let instance = null;
            try { instance = typeof form.getComponent === 'function' ? form.getComponent(component.key) : null; } catch (error) { instance = null; }
            const loaded = instance && !Array.isArray(instance) && Array.isArray(instance.selectOptions) ? instance.selectOptions : [];
            options = loaded.filter((o) => o && o.value !== '' && o.value !== undefined)
              .map((o) => ({ label: clip(String(o.label == null ? '' : o.label).replace(/<[^>]*>/g, ' '), 80), value: o.value, raw: true }));
            fromServer = !options.length;
          }
          items.push({ component, ancestors, section: here, kind, label: t(component.label) || clip(component.key, 80),
            required: Boolean(component.validate && component.validate.required),
            options: options.filter((v) => v.label).slice(0, 40), fromServer });
        }
        walk(component.components, [...ancestors, component], here);
        if (Array.isArray(component.columns)) component.columns.forEach((column) => walk(column.components, [...ancestors, component, column], here));
        if (Array.isArray(component.rows)) component.rows.forEach((row) => (row || []).forEach((cell) => walk(cell && cell.components, [...ancestors, component], here)));
      }
    }
    walk(form.form.components, [], '');

    // Visible under made-up data: the component and every container above it must pass their conditions.
    const shows = (item, data) => [...item.ancestors, item.component].every((part) => {
      if (!part || (!part.conditional && !part.customConditional)) return true;
      try { return library.Utils.checkCondition(part, data, data, form.form, form) !== false; } catch (error) { return true; }
    });
    const visible = (data) => new Set(items.filter((item) => shows(item, data)));
    const plain = (item) => {
      const definition = item.component;
      const limit = definition.validate && Number(definition.validate.maxLength);
      // What the form tells the user to write: its placeholder, description or tooltip.
      const hint = t(definition.placeholder) || t(definition.description) || t(definition.tooltip);
      return { label: item.label, kind: item.kind, required: item.required, options: item.options.map((o) => o.label), section: item.section,
        ...(item.fromServer ? { options_from_server: true } : {}), ...(limit > 0 ? { max_length: limit } : {}),
        ...(hint && hint !== item.label ? { hint: hint.slice(0, 200) } : {}) };
    };

    const base = visible({});
    const branches = [];
    function explore(data, shown, depth) {
      for (const control of items) {
        if (!shown.has(control) || !['select', 'radio', 'checkbox'].includes(control.kind) || PERSONAL.test(control.label)) continue;
        if (Object.prototype.hasOwnProperty.call(data, control.component.key) || (depth > 0 && base.has(control))) continue;
        if (control.fromServer) {
          // The choices are not in the page. Try two made-up picks: if both bring up the same fields, they come with
          // any pick; if not, which pick brings what is unknown here and is left to what users see.
          const key = control.component.valueProperty;
          const fake = (id) => (key ? id : { id, value: id, label: String(id) });
          const one = visible({ ...data, [control.component.key]: fake(1) });
          const two = visible({ ...data, [control.component.key]: fake(987654) });
          const adds = items.filter((item) => one.has(item) && !shown.has(item));
          const same = adds.length === items.filter((item) => two.has(item) && !shown.has(item)).length && adds.every((item) => two.has(item));
          if (adds.length && same) branches.push({ section: control.section, control: control.label, option: ANY, adds: adds.map(plain) });
          continue;
        }
        const picks = control.kind === 'checkbox' && !control.options.length ? [{ label: 'نعم', value: true }] : control.options;
        for (const pick of picks) {
          const next = { ...data, [control.component.key]: control.kind === 'checkbox' || pick.raw ? pick.value : stored(control.component, pick.value) };
          const now = visible(next);
          const adds = items.filter((item) => now.has(item) && !shown.has(item));
          if (!adds.length) continue; // a pick that only hides fields asks for nothing more
          branches.push({ section: control.section, control: control.label, option: pick.label, adds: adds.map(plain) });
          if (depth < 2 && adds.length) explore(next, now, depth + 1);
        }
      }
    }
    explore({}, base, 0);
    const sections = [...new Set(items.map((item) => item.section).filter(Boolean))];
    return { engine: 'formio', version: clip(library.version, 20), sections, fields: items.filter((item) => base.has(item)).map(plain), branches: branches.slice(0, 80) };
  }

  try { return formioMap(); } catch (error) { return null; }
})();
