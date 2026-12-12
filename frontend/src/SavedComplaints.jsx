import { useEffect, useState } from 'react'
import { COMPLAINT_STATUSES, MAX_REFERENCE_LENGTH, MAX_SAVED_DESCRIPTION, MAX_SAVED_DRAFT, deleteComplaint, getComplaint, listComplaints, referenceError, saveComplaint, submittedOnError, todayIso, trackingLink, updateComplaint } from './account-api.js'
import { TextInput } from './Account.jsx'

function formatDate(value, language) {
  const date = typeof value === 'number' ? new Date(value * 1000) : new Date(`${value}T12:00:00`)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleDateString(language === 'ar' ? 'ar-SA-u-ca-gregory' : 'en-GB', { year: 'numeric', month: 'long', day: 'numeric' })
}

function StatusBadge({ status, t }) {
  return <span className={`status-badge status-${status}`}>{t[`status_${status}`] || status}</span>
}

function names(record, language) {
  const pick = (value) => (language === 'en' ? value?.en : value?.ar) || value?.ar || value?.en || ''
  return { authority: pick(record.authority), service: pick(record.service) }
}

// FR-41: the save button on a matched result. What will be stored is shown first; nothing is kept without «Save».
export function SaveComplaint({ result, complaintText, draftText, session, t, onSignIn, onSignedOut }) {
  const [open, setOpen] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(null)
  const description = (complaintText || '').trim()
  const draft = (draftText || '').trim()
  if (result?.status !== 'MATCHED' || typeof result.service_id !== 'string' || !description) return null
  if (!session) return <p className="save-request quiet-note"><button className="text-button" type="button" onClick={onSignIn}>{t.signInToSave}</button></p>
  if (description.length > MAX_SAVED_DESCRIPTION || draft.length > MAX_SAVED_DRAFT) return <p className="save-request quiet-note">{t.tooLongToSave}</p>
  if (saved) return <div className="save-request"><p className="notice" role="status">{t.savedDone} <a href={`#/complaints/${encodeURIComponent(saved.id)}`}>{t.openSaved}</a></p></div>

  async function save() {
    if (pending) return
    setPending(true); setError('')
    try {
      setSaved(await saveComplaint(session.token, { serviceId: result.service_id, description, draft }))
      setOpen(false)
    } catch (failure) {
      if (failure.code === 'signedOut') { onSignedOut(); return }
      setError(failure.code || 'requestFailed')
    } finally {
      setPending(false)
    }
  }

  return <div className="save-request">
    {!open ? <button className="button secondary save-button" type="button" onClick={() => setOpen(true)}>{t.saveRequest}</button>
      : <section className="save-preview" aria-labelledby="save-preview-heading">
        <h3 id="save-preview-heading">{t.savePreviewTitle}</h3>
        <dl>
          <div><dt>{t.authority}</dt><dd dir="auto">{result.authority}</dd></div>
          <div><dt>{t.service}</dt><dd dir="auto">{String(result.service_name || '').split(' / ')[0]}</dd></div>
          <div><dt>{t.saveDescription}</dt><dd><p className="saved-text" dir="auto">{description}</p></dd></div>
          <div><dt>{t.saveDraft}</dt><dd>{draft ? <p className="saved-text" dir="auto">{draft}</p> : <span className="muted">{t.noDraftSaved}</span>}</dd></div>
          <div><dt>{t.saveDate}</dt><dd>{t.today}</dd></div>
          <div><dt>{t.statusLabel}</dt><dd><StatusBadge status="not_submitted" t={t} /></dd></div>
        </dl>
        <p className="quiet-note">{t.saveNote}</p>
        {error && <div className="error-banner" role="alert"><p>{t[error] || t.requestFailed}</p></div>}
        <div className="account-actions">
          <button className="button primary" type="button" onClick={save} disabled={pending}>{pending ? <><span className="spinner" />{t.accountPending}</> : t.confirmSave}</button>
          <button className="text-button" type="button" onClick={() => { setOpen(false); setError('') }} disabled={pending}>{t.cancelAction}</button>
        </div>
      </section>}
  </div>
}

// FR-43: mark as submitted (date, reference) and follow the status by hand.
function StatusForm({ record, session, t, onSaved, onSignedOut }) {
  const [status, setStatus] = useState(record.status)
  const [submittedOn, setSubmittedOn] = useState(record.submitted_on || todayIso())
  const [reference, setReference] = useState(record.reference || '')
  const [errors, setErrors] = useState({})
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [pending, setPending] = useState(false)
  const needsDate = status !== 'not_submitted'

  async function submit(event) {
    event.preventDefault()
    const found = needsDate ? Object.fromEntries(Object.entries({ submitted_on: submittedOnError(submittedOn), reference: referenceError(reference) }).filter(([, value]) => value)) : {}
    setErrors(found); setNotice('')
    if (Object.keys(found).length) { setError('accountInvalid'); return }
    setPending(true); setError('')
    try {
      onSaved(await updateComplaint(session.token, record.id, { status, submittedOn, reference }))
      setNotice('statusSaved')
    } catch (failure) {
      if (failure.code === 'signedOut') { onSignedOut(); return }
      setError(failure.code || 'requestFailed'); setErrors(failure.fields || {})
    } finally {
      setPending(false)
    }
  }

  return <form className="account-section" onSubmit={submit} noValidate aria-labelledby="status-heading">
    <h3 id="status-heading">{t.updateStatusTitle}</h3>
    <p className="account-hint">{t.updateStatusIntro}</p>
    {notice && <p className="notice" role="status">{t[notice]}</p>}
    {error && <div className="error-banner" role="alert"><p>{t[error] || t.requestFailed}</p></div>}
    <div className="account-field">
      <label className="field-label" htmlFor="record-status">{t.statusLabel}</label>
      <select id="record-status" value={status} onChange={(event) => { setStatus(event.target.value); setErrors({}); setError(''); setNotice('') }} disabled={pending}>
        {COMPLAINT_STATUSES.map((value) => <option key={value} value={value}>{t[`status_${value}`]}</option>)}
      </select>
    </div>
    {needsDate && <>
      <div className="account-field">
        <label className="field-label" htmlFor="record-date">{t.submittedOn}</label>
        <input id="record-date" type="date" value={submittedOn} min="2020-01-01" max={todayIso()} onChange={(event) => { setSubmittedOn(event.target.value); setErrors((value) => ({ ...value, submitted_on: '' })) }}
          disabled={pending} dir="ltr" aria-invalid={Boolean(errors.submitted_on)} aria-describedby={errors.submitted_on ? 'record-date-error' : undefined} />
        {errors.submitted_on && <p className="field-error" id="record-date-error">{t[errors.submitted_on] || t.invalidRequest}</p>}
      </div>
      <TextInput id="record-reference" label={t.referenceNumber} hint={t.referenceHint} value={reference} onChange={(value) => { setReference(value); setErrors((current) => ({ ...current, reference: '' })) }}
        error={errors.reference} t={t} dir="ltr" disabled={pending} maxLength={MAX_REFERENCE_LENGTH} />
    </>}
    <div className="account-actions">
      <button className="button primary" type="submit" disabled={pending}>{pending ? <><span className="spinner" />{t.accountPending}</> : t.saveStatus}</button>
    </div>
  </form>
}

function RecordDetail({ id, session, language, t, onSignedOut }) {
  const [record, setRecord] = useState(null)
  const [error, setError] = useState('')
  const [deleting, setDeleting] = useState(false)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    let active = true
    getComplaint(session.token, id).then((value) => { if (active) setRecord(value) }).catch((failure) => {
      if (!active) return
      if (failure.code === 'signedOut') onSignedOut()
      else setError(failure.code || 'requestFailed')
    })
    return () => { active = false }
  }, [id, session.token, onSignedOut])

  async function remove() {
    setPending(true); setError('')
    try {
      await deleteComplaint(session.token, id)
      window.location.hash = '#/complaints?deleted=1'
    } catch (failure) {
      if (failure.code === 'signedOut') { onSignedOut(); return }
      setError(failure.code || 'requestFailed')
    } finally {
      setPending(false)
    }
  }

  const back = <a className="text-button" href="#/complaints">{t.backToList}</a>
  if (error && !record) return <>{back}<div className="error-banner" role="alert"><p>{t[error] || t.requestFailed}</p></div></>
  if (!record) return <>{back}<p className="muted" role="status">{t.savedLoading}</p></>
  const { authority, service } = names(record, language)
  const tracking = trackingLink(record, language)
  return <>
    {back}
    <div className="record-head">
      <p className="muted small-copy" dir="auto">{authority}</p>
      <h2 dir="auto">{service}</h2>
      <p className="record-meta"><StatusBadge status={record.status} t={t} /><span>{t.savedOn} {formatDate(record.saved_at, language)}</span></p>
    </div>
    <dl className="record-fields">
      <div><dt>{t.saveDescription}</dt><dd><p className="saved-text" dir="auto">{record.description}</p></dd></div>
      <div><dt>{t.saveDraft}</dt><dd>{record.draft ? <p className="saved-text" dir="auto">{record.draft}</p> : <span className="muted">{t.noDraftCreated}</span>}</dd></div>
      {record.status !== 'not_submitted' && <>
        <div><dt>{t.submittedOn}</dt><dd>{record.submitted_on ? formatDate(record.submitted_on, language) : t.notEntered}</dd></div>
        <div><dt>{t.referenceNumber}</dt><dd dir="ltr" className="reference">{record.reference || <span className="muted">{t.notEntered}</span>}</dd></div>
      </>}
    </dl>
    {tracking && <div className="account-section tracking-link">
      <h3>{t.trackingTitle}</h3>
      <a className="button secondary" href={tracking.url} target="_blank" rel="noopener noreferrer">{tracking.label}</a>
      <p className="quiet-note">{t.trackingNote}</p>
    </div>}
    <StatusForm key={record.id} record={record} session={session} t={t} onSaved={setRecord} onSignedOut={onSignedOut} />
    <div className="account-danger">
      {error && <div className="error-banner" role="alert"><p>{t[error] || t.requestFailed}</p></div>}
      {!deleting ? <button className="text-button danger-button" type="button" onClick={() => setDeleting(true)} disabled={pending}>{t.deleteRecord}</button>
        : <><p className="account-warning">{t.deleteRecordWarning}</p>
          <div className="account-actions">
            <button className="button danger" type="button" onClick={remove} disabled={pending}>{pending ? <><span className="spinner" />{t.accountPending}</> : t.confirmDeleteRecord}</button>
            <button className="text-button" type="button" onClick={() => setDeleting(false)} disabled={pending}>{t.cancelAction}</button>
          </div></>}
    </div>
  </>
}

function RecordList({ session, language, t, onSignedOut, deleted }) {
  const [records, setRecords] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    listComplaints(session.token).then((value) => { if (active) setRecords(value.complaints) }).catch((failure) => {
      if (!active) return
      if (failure.code === 'signedOut') onSignedOut()
      else setError(failure.code || 'requestFailed')
    })
    return () => { active = false }
  }, [session.token, onSignedOut])

  if (error) return <div className="error-banner" role="alert"><p>{t[error] || t.requestFailed}</p></div>
  if (!records) return <p className="muted" role="status">{t.savedLoading}</p>
  return <>
    {deleted && <p className="notice" role="status">{t.recordDeleted}</p>}
    {records.length === 0 ? <p className="account-hint">{t.savedEmpty}</p>
      : <ul className="record-list">{records.map((record) => {
        const { authority, service } = names(record, language)
        return <li key={record.id}><a href={`#/complaints/${encodeURIComponent(record.id)}`}>
          <span className="record-title"><strong dir="auto">{service}</strong><span className="muted" dir="auto">{authority}</span></span>
          <span className="record-meta"><StatusBadge status={record.status} t={t} /><span className="muted">{formatDate(record.saved_at, language)}</span></span>
        </a></li>
      })}</ul>}
  </>
}

// FR-42 to FR-45: the user's own saved complaints, at #/complaints and #/complaints/<id>.
export default function SavedComplaints({ id, deleted, session, language, t, onSignIn, onSignedOut }) {
  return <div className="page-width"><section className="form-card account-card saved-card" aria-labelledby="saved-heading">
    <div className="form-heading account-heading">
      <div><h2 id="saved-heading">{t.savedTitle}</h2>{!id && <p>{t.savedIntro}</p>}</div>
      <a className="text-button" href="#/">{t.backToComplaint}</a>
    </div>
    {!session ? <><p className="account-hint">{t.savedSignIn}</p><div className="account-actions"><button className="button primary" type="button" onClick={onSignIn}>{t.signIn}</button></div></>
      : id ? <RecordDetail key={id} id={id} session={session} language={language} t={t} onSignedOut={onSignedOut} />
        : <RecordList session={session} language={language} t={t} onSignedOut={onSignedOut} deleted={deleted} />}
  </section></div>
}
