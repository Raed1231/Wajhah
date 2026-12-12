import test from 'node:test'
import assert from 'node:assert/strict'
import {
  AccountError, COMPLAINT_STATUSES, MAX_SAVED_DESCRIPTION, MAX_SAVED_DRAFT, changePassword, codeDigits, confirmPasswordReset, deleteComplaint, listComplaints, referenceError,
  requestPasswordReset, saveComplaint, submittedOnError, todayIso, trackingLink, updateComplaint,
} from '../src/account-api.js'
import { translations } from '../src/i18n.js'

const response = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })

function recorder(reply = {}) {
  const calls = []
  const fetcher = async (url, options) => {
    calls.push({ url, ...options, body: options.body ? JSON.parse(options.body) : undefined })
    return typeof reply === 'function' ? reply() : response(reply)
  }
  return { calls, fetcher }
}

test('FR-39 reset request and confirm send only what the server needs', async () => {
  const { calls, fetcher } = recorder({ code_sent: true })
  await requestPasswordReset('  Khaled@Example.com ', 'en', fetcher)
  await confirmPasswordReset('khaled@example.com', ' 123456 ', 'newpass456', fetcher)
  assert.deepEqual(calls.map((call) => [call.url, call.method, call.body]), [
    ['/api/auth/password-reset/request', 'POST', { email: 'Khaled@Example.com', language: 'en' }],
    ['/api/auth/password-reset/confirm', 'POST', { email: 'khaled@example.com', code: '123456', new_password: 'newpass456' }],
  ])
})

test('FR-40 change password sends the session and maps a wrong current password', async () => {
  const { calls, fetcher } = recorder(() => response({ detail: { code: 'INVALID_CREDENTIALS', fields: { current_password: 'WRONG_PASSWORD' } } }, 401))
  await assert.rejects(changePassword('tok', 'old1pass', 'new2pass', fetcher), (error) => error instanceof AccountError
    && error.code === 'invalidCredentials' && error.fields.current_password === 'passwordWrong')
  assert.equal(calls[0].headers.Authorization, 'Bearer tok')
  const same = recorder(() => response({ detail: { code: 'INVALID_DETAILS', fields: { new_password: 'SAME_PASSWORD' } } }, 422))
  await assert.rejects(changePassword('tok', 'a1b2c3d4', 'a1b2c3d4', same.fetcher), (error) => error.fields.new_password === 'passwordSame')
})

test('FR-41 save sends the service, the description and the draft only', async () => {
  const { calls, fetcher } = recorder({ id: 'x' })
  await saveComplaint('tok', { serviceId: 'svc.media.report', description: 'نص', draft: '' }, fetcher)
  assert.deepEqual(calls[0].body, { service_id: 'svc.media.report', description: 'نص', draft: null })
  assert.equal(calls[0].url, '/api/complaints')
})

test('FR-42/45 list and delete use the user session and escape the id', async () => {
  const { calls, fetcher } = recorder({ complaints: [] })
  await listComplaints('tok', fetcher)
  await deleteComplaint('tok', 'a/b', fetcher)
  assert.deepEqual(calls.map((call) => [call.url, call.method]), [['/api/complaints', 'GET'], ['/api/complaints/a%2Fb', 'DELETE']])
  const missing = recorder(() => response({ detail: { code: 'RECORD_NOT_FOUND' } }, 404))
  await assert.rejects(listComplaints('tok', missing.fetcher), (error) => error.code === 'recordNotFound')
})

test('FR-43 status update: a submission carries its date and reference, «not submitted» carries neither', async () => {
  const { calls, fetcher } = recorder({})
  await updateComplaint('tok', 'r1', { status: 'submitted', submittedOn: '2026-12-01', reference: '  TKT-1 ' }, fetcher)
  await updateComplaint('tok', 'r1', { status: 'resolved', submittedOn: '2026-12-01', reference: '' }, fetcher)
  await updateComplaint('tok', 'r1', { status: 'not_submitted', submittedOn: '2026-12-01', reference: 'TKT-1' }, fetcher)
  assert.deepEqual(calls.map((call) => call.body), [
    { status: 'submitted', submitted_on: '2026-12-01', reference: 'TKT-1' },
    { status: 'resolved', submitted_on: '2026-12-01', reference: null },
    { status: 'not_submitted' },
  ])
  assert.equal(calls[0].method, 'PATCH')
})

test('FR-43 the date and reference are checked like the server', () => {
  const now = new Date('2026-12-06T10:00:00')
  assert.equal(todayIso(now), '2026-12-06')
  assert.equal(submittedOnError('2026-12-06', now), '')
  assert.equal(submittedOnError('', now), 'fieldRequired')
  for (const bad of ['2026-12-07', '2026-02-30', '2019-12-31', '06/12/2026']) assert.equal(submittedOnError(bad, now), 'dateInvalid', bad)
  assert.equal(referenceError(''), '')
  assert.equal(referenceError('TKT-2026 / 4471'), '')
  assert.equal(referenceError('بلاغ-١٢٣'), '')
  assert.equal(referenceError('<script>'), 'referenceInvalid')
  assert.equal(referenceError('x'.repeat(101)), 'referenceInvalid')
})

test('FR-44 only an https tracking link is shown, in the page language', () => {
  const record = { tracking: { url: 'https://937.moh.gov.sa/tickets/', label_ar: 'تابع بلاغك', label_en: 'Track your ticket' } }
  assert.deepEqual(trackingLink(record, 'ar'), { url: 'https://937.moh.gov.sa/tickets/', label: 'تابع بلاغك' })
  assert.equal(trackingLink(record, 'en').label, 'Track your ticket')
  for (const url of ['http://937.moh.gov.sa/', 'javascript:alert(1)', 'https://user:pw@937.moh.gov.sa/', 'not a url']) {
    assert.equal(trackingLink({ tracking: { ...record.tracking, url } }, 'ar'), null, url)
  }
  assert.equal(trackingLink({ tracking: null }, 'ar'), null)
})

test('every new message and status has Arabic and English text', () => {
  const keys = ['forgotPassword', 'resetTitle', 'resetCodeSent', 'passwordResetDone', 'changePasswordTitle', 'passwordChanged', 'passwordSame',
    'savedTitle', 'savedEmpty', 'saveRequest', 'savePreviewTitle', 'saveNote', 'savedDone', 'updateStatusTitle', 'trackingTitle', 'trackingNote',
    'deleteRecordWarning', 'noDraftCreated', 'tooLongToSave', 'recordNotFound', 'tooManyRecords', 'dateInvalid', 'referenceInvalid', ...COMPLAINT_STATUSES.map((status) => `status_${status}`)]
  for (const language of ['ar', 'en']) for (const key of keys) assert.ok(translations[language][key], `${language}.${key}`)
})

test('FR-39 a reset code typed with Arabic digits is the same code', () => {
  assert.equal(codeDigits('١٢٣٤٥٦'), '123456')
  assert.equal(codeDigits('۱۲۳۴۵۶'), '123456')
  assert.equal(codeDigits(' 12-34 56 '), '123456')
  assert.equal(codeDigits('١٢٣ ٤٥٦٧٨'), '123456')
  assert.equal(codeDigits('abc'), '')
})

test('FR-41 the site offers saving only what the server accepts (saved_complaints.py limits)', async () => {
  const { readFile } = await import('node:fs/promises')
  const server = await readFile(new URL('../../backend/saved_complaints.py', import.meta.url), 'utf8')
  const contracts = await readFile(new URL('../../backend/contracts.py', import.meta.url), 'utf8')
  const drafts = await readFile(new URL('../../backend/complaint_drafts.py', import.meta.url), 'utf8')
  const history = Number(contracts.match(/^MAX_HISTORY_TOTAL = (\d+)/m)[1])
  const extra = Number(server.match(/^MAX_DESCRIPTION = MAX_HISTORY_TOTAL \+ (\d+)/m)[1])
  assert.equal(MAX_SAVED_DESCRIPTION, history + extra)
  assert.equal(MAX_SAVED_DRAFT, Number(drafts.match(/^MAX_DRAFT_TEXT = (\d+)/m)[1]))
})
