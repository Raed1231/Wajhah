// node --test extension/dev/redact.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const { redact, redactDeep, MASK } = require('../redact.js');

test('national ids, phones and long digit runs are masked, in Latin and Arabic-Indic digits', () => {
  for (const text of ['1234567890', '٢٣٤٥٦٧٨٩٠١', '0501234567', '+966 50 123 4567', '966501234567', '05-0123-4567', '۱۰۲۳۴۵۶۷۸۹']) {
    assert.equal(redact(`رقم ${text} هنا`), `رقم ${MASK} هنا`, text);
  }
});

test('emails and IBANs are masked', () => {
  assert.equal(redact('راسلني على ali.x+1@mail.example.com الآن'), `راسلني على ${MASK} الآن`);
  assert.equal(redact('SA03 8000 0000 6080 1016 7519'), MASK);
  assert.equal(redact('SA0380000000608010167519'), MASK);
});

test('ordinary page text is left alone', () => {
  for (const text of ['عنوان الشكوى', 'الحد الأقصى 60 حرفًا', 'الخطوة 3 من 5', 'تذكرة رقم 12345', 'نموذج 2024']) {
    assert.equal(redact(text), text);
  }
});

test('redactDeep masks strings in nested data but keeps refs and kinds', () => {
  const out = redactDeep({ url: 'x', fields: [{ ref: 'f12345678', kind: 'text', label: 'جوال 0501234567', options: ['1234567890'], required: true, max_length: 60 }] });
  assert.equal(out.fields[0].ref, 'f12345678');
  assert.equal(out.fields[0].label, `جوال ${MASK}`);
  assert.deepEqual(out.fields[0].options, [MASK]);
  assert.equal(out.fields[0].required, true);
  assert.equal(out.fields[0].max_length, 60);
});
