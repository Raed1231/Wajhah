// Removes personal identifiers from page text before it leaves the browser.
// Loaded before content.js. It cannot recognise names, so the consent screen says so.
(() => {
  const MASK = '[محجوب]';
  const ARABIC_DIGITS = /[٠-٩۰-۹]/g;

  const toLatinDigits = (text) => text.replace(ARABIC_DIGITS, (ch) => {
    const code = ch.charCodeAt(0);
    return String(code >= 0x06F0 ? code - 0x06F0 : code - 0x0660);
  });

  function redact(value) {
    let text = toLatinDigits(String(value == null ? '' : value));
    text = text.replace(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, MASK);                // email
    text = text.replace(/\bSA\d{2}(?:[\s-]?[0-9A-Z]{4}){4,6}\b/gi, MASK);        // IBAN
    text = text.replace(/(?:\+|00)?\d(?:[\s-]?\d){7,}/g, MASK);                  // ids, phones, any run of 8+ digits
    return text;
  }

  // Redact every string in a snapshot except identifiers the extension itself made.
  function redactDeep(value, key) {
    if (typeof value === 'string') return key === 'ref' || key === 'kind' ? value : redact(value);
    if (Array.isArray(value)) return value.map((item) => redactDeep(item, key));
    if (value && typeof value === 'object') {
      return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, redactDeep(v, k)]));
    }
    return value;
  }

  const api = { redact, redactDeep, MASK };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else globalThis.__wajhahRedact = api;
})();
