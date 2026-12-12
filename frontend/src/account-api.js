export const USER_TYPES = ['citizen', 'resident', 'visitor', 'pilgrim']
const SESSION_KEY = 'wajhah-session'

const errorKeys = {
  INVALID_DETAILS: 'accountInvalid', ACCOUNT_EXISTS: 'accountExists', INVALID_CODE: 'codeInvalid',
  CODE_EXPIRED: 'codeExpired', TOO_MANY_ATTEMPTS: 'codeAttempts', CODE_COOLDOWN: 'codeCooldown',
  ALREADY_VERIFIED: 'alreadyVerified', INVALID_CREDENTIALS: 'invalidCredentials', ACCOUNT_NOT_VERIFIED: 'notVerified',
  NOT_SIGNED_IN: 'signedOut', DATABASE_UNAVAILABLE: 'accountUnavailable', INVALID_REQUEST: 'invalidRequest',
  REQUEST_TOO_LARGE: 'invalidRequest',
  RECORD_NOT_FOUND: 'recordNotFound', TOO_MANY_RECORDS: 'tooManyRecords', RECORDS_UNAVAILABLE: 'accountUnavailable',
}
const fieldKeys = {
  INVALID_NAME: 'nameInvalid', INVALID_EMAIL: 'emailInvalid', INVALID_PHONE: 'phoneInvalid', WEAK_PASSWORD: 'passwordWeak',
  INVALID_USER_TYPE: 'userTypeInvalid', EMAIL_TAKEN: 'emailTaken', PHONE_TAKEN: 'phoneTaken', WRONG_PASSWORD: 'passwordWrong',
  SAME_PASSWORD: 'passwordSame', REQUIRED: 'fieldRequired', INVALID_SERVICE: 'invalidRequest', INVALID_DATE: 'dateInvalid',
  INVALID_REFERENCE: 'referenceInvalid',
}

export class AccountError extends Error {
  constructor(code, fields = {}) {
    super(code)
    this.name = 'AccountError'
    this.code = code
    this.fields = fields
  }
}

export function normalizePhone(phone) {
  const value = phone.replace(/[\s\-()]/g, '')
  if (/^05\d{8}$/.test(value)) return `+966${value.slice(1)}`
  if (/^\+[1-9]\d{7,14}$/.test(value)) return value
  return null
}

export function nameError(name) {
  const value = name.split(/\s+/).filter(Boolean).join(' ')
  if (!value) return 'fieldRequired'
  return value.length >= 2 && value.length <= 100 && /^\p{L}+(?:[ '-]\p{L}+)*$/u.test(value) ? '' : 'nameInvalid'
}

export function emailError(email) {
  const value = email.trim().toLowerCase()
  if (!value) return 'fieldRequired'
  return value.length <= 254 && /^[^@\s]{1,64}@[^@\s.]+(?:\.[^@\s.]+)*\.[a-z]{2,}$/.test(value) ? '' : 'emailInvalid'
}

export function phoneError(phone) {
  if (!phone.trim()) return 'fieldRequired'
  return normalizePhone(phone) ? '' : 'phoneInvalid'
}

export function passwordError(password) {
  if (!password) return 'fieldRequired'
  return password.length >= 8 && password.length <= 128 && /\p{L}/u.test(password) && /\d/.test(password) ? '' : 'passwordWeak'
}

export function userTypeError(userType) {
  if (!userType) return 'fieldRequired'
  return USER_TYPES.includes(userType) ? '' : 'userTypeInvalid'
}

function onlyErrors(errors) {
  return Object.fromEntries(Object.entries(errors).filter(([, value]) => value))
}

export function registrationErrors(form) {
  return onlyErrors({
    name: nameError(form.name), email: emailError(form.email), phone: phoneError(form.phone),
    password: passwordError(form.password), user_type: userTypeError(form.user_type),
    confirm: form.confirm === form.password ? '' : 'passwordMismatch',
  })
}

export function profileErrors(form) {
  return onlyErrors({ name: nameError(form.name), phone: phoneError(form.phone), user_type: userTypeError(form.user_type) })
}

export function loadSession() {
  try {
    const value = JSON.parse(localStorage.getItem(SESSION_KEY))
    return typeof value?.token === 'string' ? value : null
  } catch {
    return null
  }
}

export function saveSession(session) {
  try {
    if (session) localStorage.setItem(SESSION_KEY, JSON.stringify(session))
    else localStorage.removeItem(SESSION_KEY)
  } catch {
    return
  }
}

async function request(path, { method = 'POST', body, token } = {}, fetcher = fetch) {
  const headers = { Accept: 'application/json' }
  if (body) headers['Content-Type'] = 'application/json'
  if (token) headers.Authorization = `Bearer ${token}`
  let response
  try {
    response = await fetcher(`/api${path}`, { method, headers, body: body ? JSON.stringify(body) : undefined })
  } catch {
    throw new AccountError('network')
  }
  let payload
  try {
    payload = await response.json()
  } catch {
    throw new AccountError(response.ok ? 'invalidResponse' : 'accountUnavailable')
  }
  if (!response.ok) {
    const detail = payload?.detail
    const fields = Object.fromEntries(Object.entries(detail?.fields || {}).map(([field, code]) => [field, fieldKeys[code] || 'invalidRequest']))
    throw new AccountError(errorKeys[detail?.code] || (response.status >= 500 ? 'accountUnavailable' : 'requestFailed'), fields)
  }
  return payload
}

export function register(form, language, fetcher) {
  const { name, email, phone, password, user_type } = form
  return request('/auth/register', { body: { name, email: email.trim(), phone, password, user_type, language } }, fetcher)
}

export function verifyAccount(email, code, fetcher) {
  return request('/auth/verify', { body: { email: email.trim(), code: code.trim() } }, fetcher)
}

export function resendCode(email, language, fetcher) {
  return request('/auth/resend-code', { body: { email: email.trim(), language } }, fetcher)
}

export function signIn(email, password, fetcher) {
  return request('/auth/login', { body: { email: email.trim(), password } }, fetcher)
}

export function signOut(token, fetcher) {
  return request('/auth/logout', { token }, fetcher)
}

export function getProfile(token, fetcher) {
  return request('/profile', { method: 'GET', token }, fetcher)
}

export function updateProfile(token, form, fetcher) {
  const { name, phone, user_type } = form
  return request('/profile', { method: 'PATCH', token, body: { name, phone, user_type } }, fetcher)
}

export function deleteAccount(token, password, fetcher) {
  return request('/profile', { method: 'DELETE', token, body: { password } }, fetcher)
}

// Password management (FR-39, FR-40) --------------------------------------------------------------------------------

// A code typed on an Arabic keyboard (١٢٣٤٥٦ or ۱۲۳۴۵۶) is the same code: keep its digits, drop anything else.
export function codeDigits(value) {
  return value.replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - 0x660)).replace(/[۰-۹]/g, (digit) => String(digit.charCodeAt(0) - 0x6f0)).replace(/\D/g, '').slice(0, 6)
}

export function requestPasswordReset(email, language, fetcher) {
  return request('/auth/password-reset/request', { body: { email: email.trim(), language } }, fetcher)
}

export function confirmPasswordReset(email, code, newPassword, fetcher) {
  return request('/auth/password-reset/confirm', { body: { email: email.trim(), code: code.trim(), new_password: newPassword } }, fetcher)
}

export function changePassword(token, currentPassword, newPassword, fetcher) {
  return request('/auth/change-password', { token, body: { current_password: currentPassword, new_password: newPassword } }, fetcher)
}

// Saved complaints (FR-41 to FR-45) ---------------------------------------------------------------------------------

export const COMPLAINT_STATUSES = ['not_submitted', 'submitted', 'under_review', 'resolved', 'closed']
// The server's limits (saved_complaints.py): a longer text is not offered for saving rather than refused after a press.
export const MAX_SAVED_DESCRIPTION = 40000
export const MAX_SAVED_DRAFT = 60000
export const MAX_REFERENCE_LENGTH = 100

export function referenceError(reference) {
  const value = reference.trim()
  if (!value) return ''
  return value.length <= MAX_REFERENCE_LENGTH && /^[\p{L}\p{N}_\-/#.: ]+$/u.test(value) ? '' : 'referenceInvalid'
}

export function todayIso(now = new Date()) {
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000)
  return local.toISOString().slice(0, 10)
}

export function submittedOnError(value, now = new Date()) {
  if (!value) return 'fieldRequired'
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return 'dateInvalid'
  const day = new Date(`${value}T00:00:00Z`)
  if (Number.isNaN(day.getTime()) || day.toISOString().slice(0, 10) !== value) return 'dateInvalid'
  return value >= '2020-01-01' && value <= todayIso(now) ? '' : 'dateInvalid'
}

export function trackingLink(record, language) {
  const link = record?.tracking
  if (!link || typeof link.url !== 'string') return null
  try {
    const url = new URL(link.url)
    if (url.protocol !== 'https:' || url.username || url.password) return null
    return { url: url.href, label: (language === 'en' ? link.label_en : link.label_ar) || url.hostname }
  } catch {
    return null
  }
}

export function saveComplaint(token, { serviceId, description, draft }, fetcher) {
  return request('/complaints', { token, body: { service_id: serviceId, description, draft: draft || null } }, fetcher)
}

export function listComplaints(token, fetcher) {
  return request('/complaints', { method: 'GET', token }, fetcher)
}

export function getComplaint(token, id, fetcher) {
  return request(`/complaints/${encodeURIComponent(id)}`, { method: 'GET', token }, fetcher)
}

export function updateComplaint(token, id, { status, submittedOn, reference }, fetcher) {
  const body = status === 'not_submitted' ? { status } : { status, submitted_on: submittedOn, reference: reference.trim() || null }
  return request(`/complaints/${encodeURIComponent(id)}`, { method: 'PATCH', token, body }, fetcher)
}

export function deleteComplaint(token, id, fetcher) {
  return request(`/complaints/${encodeURIComponent(id)}`, { method: 'DELETE', token }, fetcher)
}
