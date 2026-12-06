import { useCallback, useEffect, useRef, useState } from 'react'
import { ACCEPTED_FILES, MAX_MESSAGE_LENGTH, checkHealth, fileError, messageError, safeOfficialUrl, sendComplaint, sendFollowup, generateComplaintDraft, ApiError } from './api'
import { translations } from './i18n'
import { startRequestProgress } from './request-state'
import ServiceGuidance from './ServiceGuidance.jsx'
import ComplaintDraft from './ComplaintDraft.jsx'
import { draftContextChanged } from './draft-state.js'
import { canHandOff, sendHandoff, watchExtension } from './extension-bridge.js'
import Account from './Account.jsx'
import SavedComplaints, { SaveComplaint } from './SavedComplaints.jsx'
import { getProfile, loadSession, saveSession } from './account-api.js'
import './App.css'

const invalidAttachmentCodes = new Set(['fileLarge', 'fileType', 'fileEmpty', 'fileContent', 'invalidPdf', 'encryptedPdf', 'pdfPageLimit', 'invalidImage'])

function Icon({ name, size = 22, className = '' }) {
  const paths = {
    compass: <><circle cx="12" cy="12" r="9" /><path d="m16 8-2.5 5.5L8 16l2.5-5.5Z" /></>,
    upload: <path d="M12 16V3m-5 5 5-5 5 5M4 15v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5" />,
    file: <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Zm0 0v6h6M8 13h8m-8 4h5" />,
    arrow: <path d="M19 12H5m6-6-6 6 6 6" />,
    external: <path d="M14 3h7v7m0-7L11 13M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5" />,
    check: <path d="m5 12 4 4L19 6" />,
    question: <><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3m0 4h.01" /><circle cx="12" cy="12" r="10" /></>,
    info: <><circle cx="12" cy="12" r="10" /><path d="M12 11v6m0-10h.01" /></>,
    close: <path d="m6 6 12 12M6 18 18 6" />,
    globe: <><circle cx="12" cy="12" r="9" /><ellipse cx="12" cy="12" rx="4" ry="9" /><path d="M3 12h18" /></>,
    lock: <><rect x="5" y="10" width="14" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2" /></>,
    reset: <path d="M3 4v6h6m-6 0a9 9 0 1 1 1 8" />,
    user: <><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></>,
    sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5" /></>,
    moon: <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5Z" />,
    contrast: <><circle cx="12" cy="12" r="9" /><path d="M12 3v18a9 9 0 0 0 0-18Z" fill="currentColor" /></>,
  }
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={className}>{paths[name] || paths.compass}</svg>
}

function AnalysisValue({ value }) {
  if (value === null || value === undefined || value === '' || value === false) return null
  if (Array.isArray(value)) return <ul>{value.map((item, index) => <li key={index}><AnalysisValue value={item} /></li>)}</ul>
  if (typeof value === 'object') return <dl>{Object.entries(value).map(([key, item]) => <div key={key}><dt dir="auto">{key}</dt><dd><AnalysisValue value={item} /></dd></div>)}</dl>
  return <span dir="auto">{String(value)}</span>
}

function ResultCard({ result, pending, processingMessage, t, onReset, resetDisabled, complaintText, draftText, session, onSignIn, onSignedOut }) {
  const status = result?.status
  const officialUrl = safeOfficialUrl(result?.official_url)
  const [extensionHosts, setExtensionHosts] = useState(null)
  const [assistState, setAssistState] = useState('')
  const [sendDraft, setSendDraft] = useState(false)
  useEffect(() => watchExtension(setExtensionHosts), [])
  const canAssist = Boolean(officialUrl) && canHandOff(officialUrl, extensionHosts)
  // The assistant runs in Chrome on a computer; on a phone, say so instead of offering a button that cannot work.
  const onPhone = typeof window !== 'undefined' && window.matchMedia?.('(pointer: coarse) and (max-width: 760px)').matches
  // Offered only when the whole draft fits the hand-off (it carries at most MAX_MESSAGE_LENGTH): never cut silently.
  const draftFits = Boolean(draftText?.trim()) && draftText.length <= MAX_MESSAGE_LENGTH
  const useDraft = sendDraft && draftFits
  async function openWithAssistant() {
    setAssistState('pending')
    const { ok, panel } = await sendHandoff({ complaint: useDraft ? draftText : complaintText, serviceId: result.status === 'MATCHED' && typeof result.service_id === 'string' ? result.service_id : '', serviceName: result.service_name, authority: result.authority, officialUrl, formType: result.complaint_type })
    setAssistState(!ok ? 'failed' : panel ? 'done' : 'openPanel')
  }
  const statusTitle = status === 'MATCHED' ? t.matched : status === 'NEEDS_CLARIFICATION' ? t.clarification : t.unsupported
  return <section className={`result-card ${status ? `result-${status.toLowerCase()}` : 'result-empty'}`} aria-labelledby="result-heading" aria-busy={pending}>
    <p className="result-kicker">{t.resultLabel}</p>
    <div aria-live="polite" aria-atomic="true">
      {pending || !result ? <div className="empty-result">
          <h2 id="result-heading">{pending ? t.loading : t.emptyTitle}</h2>
          <p>{pending ? processingMessage : t.emptyText}</p>
          {pending ? <span className="loading-bar" aria-hidden="true"><span /></span> : <p className="empty-foot">{t.emptyFoot}</p>}
        </div>
        : <div className="result-content">
          <h2 id="result-heading" className="result-status"><Icon name={status === 'MATCHED' ? 'check' : status === 'NEEDS_CLARIFICATION' ? 'question' : 'info'} size={18} />{statusTitle}</h2>
          {status === 'MATCHED' && <>
            <dl className="service-details">{result.authority && <div className="service-authority"><dt>{t.authority}</dt><dd dir="auto">{result.authority}</dd></div>}<div className="service-name"><dt>{t.service}</dt><dd dir="auto">{String(result.service_name || '').split(' / ')[0]}</dd></div>{result.complaint_type && <div className="service-type"><dt>{t.formType}</dt><dd dir="auto">{result.complaint_type.group} ← {result.complaint_type.name}</dd></div>}</dl>
            {result.reason && <div className="reason"><h3>{t.reason}</h3><p dir="auto">{result.reason}</p></div>}
            {officialUrl ? <>
              {canAssist && draftFits && <fieldset className="send-choice"><legend>{t.sendWhich}</legend>
                <label><input type="radio" name="send-which" checked={!useDraft} onChange={() => setSendDraft(false)} />{t.sendOriginal}</label>
                <label><input type="radio" name="send-which" checked={useDraft} onChange={() => setSendDraft(true)} />{t.sendDraft}</label>
              </fieldset>}
              <div className="result-actions">{canAssist && <button className="button primary assist-button" type="button" onClick={openWithAssistant} disabled={assistState === 'pending'}>{t.assistLink}</button>}<a className={`button ${canAssist ? 'secondary' : 'primary'} official-button`} href={officialUrl} target="_blank" rel="noopener noreferrer">{t.officialLink}<Icon name="external" size={17} /></a></div>
              <ul className="link-notes">{canAssist && <li>{t.assistNote}</li>}<li>{t.linkNote}</li></ul>
              {!canAssist && onPhone && <p className="tip">{t.mobileTip}</p>}
              {canAssist && assistState === 'failed' && <p className="notice" role="status">{t.assistFailed}</p>}{canAssist && assistState === 'openPanel' && <p className="notice" role="status">{t.assistOpenPanel}</p>}
            </> : <p className="notice">{t.unavailableLink}</p>}
            {officialUrl && result.link_verification !== 'VERIFIED' && <p className="quiet-note">{t.unverified}</p>}
            <SaveComplaint key={`${result.service_id}:${complaintText}`} result={result} complaintText={complaintText} draftText={draftText} session={session} t={t} onSignIn={onSignIn} onSignedOut={onSignedOut} />
          </>}
          {status === 'NEEDS_CLARIFICATION' && <><p className="clarification-question sr-only" dir="auto">{result.question}</p><p className="muted small-copy">{t.replyHint}</p></>}
          {status === 'NOT_SUPPORTED' && <><p className="unsupported-text">{t.unsupportedText}</p>
            {result.referral && <div className="referral"><h3>{t.referralTitle}</h3><p dir="auto"><strong>{result.referral.authority}</strong>: {result.referral.channel}</p>
              <p className="muted small-copy">{t.referralNote} <a href={result.referral.url} target="_blank" rel="noreferrer">{t.referralSource}</a></p></div>}
            {result.reason && <div className="reason"><h3>{t.reason}</h3><p dir="auto">{result.reason}</p></div>}</>}
          {status !== 'NEEDS_CLARIFICATION' && <button className="text-button start-again" type="button" onClick={onReset} disabled={resetDisabled}><Icon name="reset" size={16} />{t.newComplaint}</button>}
        </div>}
    </div><p className="result-disclaimer">{t.resultNotice}</p>
  </section>
}

function BrandMark() {
  return <svg className="brand-mark" width="28" height="28" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="11" fill="var(--primary)" /><path d="M12 27 L20 11 L28 27 L20 22.5 Z" fill="var(--on-primary)" /></svg>
}

// Pages by address: #/ (home and the complaint journey), #/authority/<service>, #/extension,
// #/complaints and #/complaints/<id> (the signed-in user's saved complaints).
function readRoute() {
  const [path, query = ''] = (typeof window === 'undefined' ? '' : window.location.hash).replace(/^#\/?/, '').split('?')
  const [name, id] = path.split('/')
  if (name === 'complaints') return { name: 'complaints', id: id ? decodeURIComponent(id) : '', deleted: new URLSearchParams(query).has('deleted') }
  if (name === 'authority' && id) return { name: 'authority', id: decodeURIComponent(id) }
  if (name === 'extension') return { name: 'extension' }
  return { name: 'home' }
}

const THEMES = ['', 'light', 'dark']
function initialTheme() {
  try { const saved = localStorage.getItem('wajhah-theme') || ''; return THEMES.includes(saved) ? saved : '' } catch { return '' }
}

function initialLanguage() {
  try { return localStorage.getItem('wajhah-language') === 'en' ? 'en' : 'ar' } catch { return 'ar' }
}

function App() {
  const [language, setLanguage] = useState(initialLanguage)
  const [theme, setTheme] = useState(initialTheme)
  const [route, setRoute] = useState(readRoute)
  const [resultTab, setResultTab] = useState('prepare')
  const [draftText, setDraftText] = useState('')
  const [languageRevision, setLanguageRevision] = useState(0)
  const [message, setMessage] = useState('')
  const [file, setFile] = useState(null)
  const [errors, setErrors] = useState({})
  const [errorCode, setErrorCode] = useState('')
  const [errorRetryable, setErrorRetryable] = useState(false)
  const [noticeCode, setNoticeCode] = useState('')
  const [result, setResult] = useState(null)
  const [history, setHistory] = useState([])
  const [transcript, setTranscript] = useState([])
  const [analysis, setAnalysis] = useState(null)
  const [attachedName, setAttachedName] = useState('')
  const [pending, setPending] = useState(false)
  const [conversation, setConversation] = useState(null)
  const [followupDraft, setFollowupDraft] = useState('')
  const [followupMessages, setFollowupMessages] = useState([])
  const [followupPending, setFollowupPending] = useState(false)
  const [draftPending, setDraftPending] = useState(false)
  const [serviceRevision, setServiceRevision] = useState(0)
  const [followupError, setFollowupError] = useState('')
  const [followupRetryable, setFollowupRetryable] = useState(false)
  const [followupNotice, setFollowupNotice] = useState('')
  const [followupTrimmed, setFollowupTrimmed] = useState(false)
  const [progressPhase, setProgressPhase] = useState('processing')
  const [health, setHealth] = useState('checking')
  const [healthAttempt, setHealthAttempt] = useState(0)
  const [session, setSession] = useState(loadSession)
  const [accountOpen, setAccountOpen] = useState(false)
  const sessionToken = session?.token
  const inputRef = useRef(null)
  const fileRef = useRef(null)
  const removeFileRef = useRef(null)
  const controllerRef = useRef(null)
  const busyRef = useRef(false)
  const followupRef = useRef(null)
  const followupLogRef = useRef(null)
  const t = translations[language]
  const isFollowup = result?.status === 'NEEDS_CLARIFICATION'
  const finished = Boolean(result && !isFollowup)
  const currentFileError = errors.file || fileError(file)
  const canRetry = errorRetryable || noticeCode === 'timeout'
  const busy = pending || followupPending || draftPending
  const matchedServiceId = result?.status === 'MATCHED' && typeof result.service_id === 'string' ? result.service_id : ''

  useEffect(() => {
    document.documentElement.lang = language
    document.documentElement.dir = language === 'ar' ? 'rtl' : 'ltr'
    document.title = `${t.brand} | ${t.brandNote}`
    try { localStorage.setItem('wajhah-language', language) } catch { /* Storage may be disabled. */ }
  }, [language, t.brand, t.brandNote])

  useEffect(() => {
    const follow = () => { setRoute(readRoute()); window.scrollTo(0, 0) }
    window.addEventListener('hashchange', follow)
    return () => window.removeEventListener('hashchange', follow)
  }, [])

  useEffect(() => {
    // Day, night, or the device's setting (the default).
    if (theme) document.documentElement.dataset.theme = theme
    else delete document.documentElement.dataset.theme
    try { localStorage.setItem('wajhah-theme', theme) } catch { /* Storage may be disabled. */ }
  }, [theme])

  useEffect(() => {
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), 8000)
    checkHealth(controller.signal).then(() => setHealth('online')).catch(() => {
      if (!controller.signal.aborted || controller.signal.reason?.name === 'AbortError') setHealth('offline')
    })
    return () => { controller.abort('cleanup'); clearTimeout(timeout) }
  }, [healthAttempt])
  useEffect(() => () => controllerRef.current?.abort('cleanup'), [])
  useEffect(() => {
    if (!sessionToken) return
    let active = true
    getProfile(sessionToken).then((user) => {
      if (active) updateSession({ token: sessionToken, user })
    }).catch((error) => {
      if (active && error.code === 'signedOut') updateSession(null)
    })
    return () => { active = false }
  }, [sessionToken])
  useEffect(() => {
    const log = followupLogRef.current
    if (log) log.scrollTop = log.scrollHeight
  }, [followupMessages])

  function updateSession(next) {
    setSession(next)
    saveSession(next)
  }

  // A session that ended while a saved-complaints page was open: back to sign-in.
  const sessionEnded = useCallback(() => {
    setSession(null)
    saveSession(null)
    setAccountOpen(true)
  }, [])

  function reset() {
    if (busyRef.current) return
    setMessage(''); setFile(null); setErrors({}); setErrorCode(''); setErrorRetryable(false); setNoticeCode('')
    setResult(null); setHistory([]); setTranscript([]); setAnalysis(null); setAttachedName(''); setServiceRevision(0)
    setConversation(null); setDraftText(''); setFollowupDraft(''); setFollowupMessages([]); setFollowupError(''); setFollowupRetryable(false); setFollowupNotice(''); setFollowupTrimmed(false)
    if (fileRef.current) fileRef.current.value = ''
    requestAnimationFrame(() => inputRef.current?.focus())
  }

  async function submit(event) {
    event.preventDefault()
    if (busyRef.current || finished) return
    const validation = { message: messageError(message), file: currentFileError }
    setErrors(validation); setErrorCode(''); setErrorRetryable(false); setNoticeCode('')
    if (validation.message || validation.file) {
      if (validation.message) inputRef.current?.focus()
      else removeFileRef.current?.focus()
      return
    }
    busyRef.current = true
    setPending(true)
    const controller = new AbortController()
    controllerRef.current = controller
    const stopProgress = startRequestProgress({
      onProgress: setProgressPhase,
      onTimeout: () => controller.abort('timeout'),
      signal: controller.signal,
    })
    try {
      const continued = isFollowup && conversation
        ? await sendFollowup({ message, conversationToken: conversation.token, language, signal: controller.signal })
        : null
      const next = continued ? { ...continued.route, conversation: continued.conversation }
        : await sendComplaint({ message, history, file, signal: controller.signal })
      if (controller.signal.aborted) return
      if (draftContextChanged(result, next, continued?.intent)) setServiceRevision((value) => value + 1)
      setResult(next); setHistory(next.history); setHealth('online')
      setConversation(next.conversation)
      if (next.attachmentAnalysis) setAnalysis(next.attachmentAnalysis)
      if (file) setAttachedName(file.name)
      const answer = continued?.reply || (next.status === 'NEEDS_CLARIFICATION' ? next.question : next.reason || next.service_name || '')
      setTranscript((previous) => [...previous.slice(-18), { role: 'user', text: message.trim(), filename: file?.name }, { role: 'assistant', text: answer, status: next.status }])
      setMessage(''); setFile(null)
      if (fileRef.current) fileRef.current.value = ''
      if (next.status === 'NEEDS_CLARIFICATION') requestAnimationFrame(() => inputRef.current?.focus())
    } catch (error) {
      if (controller.signal.aborted) {
        if (controller.signal.reason !== 'cleanup') setNoticeCode(controller.signal.reason === 'timeout' ? 'timeout' : 'canceled')
      } else {
        if (invalidAttachmentCodes.has(error.code)) {
          setErrors((previous) => ({ ...previous, file: error.code }))
          requestAnimationFrame(() => removeFileRef.current?.focus())
        } else {
          setErrorCode(error.code || 'network')
          setErrorRetryable(error.retryable ?? !error.code)
        }
        // Upstream AI errors do not imply a lost connection to the backend.
        if (!error.code || error.code === 'network') setHealth('offline')
      }
    } finally {
      stopProgress()
      busyRef.current = false
      setPending(false)
      controllerRef.current = null
    }
  }

  async function submitFollowup(event) {
    event.preventDefault()
    if (busyRef.current || !conversation) return
    const validation = messageError(followupDraft)
    setFollowupError(validation); setFollowupRetryable(false); setFollowupNotice('')
    if (validation) { followupRef.current?.focus(); return }
    busyRef.current = true
    setFollowupPending(true)
    const controller = new AbortController()
    controllerRef.current = controller
    const stopProgress = startRequestProgress({
      onProgress: setProgressPhase,
      onTimeout: () => controller.abort('timeout'),
      signal: controller.signal,
    })
    try {
      const next = await sendFollowup({ message: followupDraft, conversationToken: conversation.token, language, signal: controller.signal })
      if (controller.signal.aborted) return
      if (draftContextChanged(result, next.route, next.intent)) setServiceRevision((value) => value + 1)
      setResult(next.route); setHistory(next.route.history); setConversation(next.conversation); setHealth('online')
      const messages = [...followupMessages, { role: 'user', text: followupDraft.trim() }, { role: 'assistant', text: next.reply }]
      setFollowupMessages(messages.slice(-12))
      if (messages.length > 12) setFollowupTrimmed(true)
      setFollowupDraft('')
      requestAnimationFrame(() => followupRef.current?.focus())
    } catch (error) {
      if (controller.signal.aborted) {
        if (controller.signal.reason !== 'cleanup') setFollowupNotice(controller.signal.reason === 'timeout' ? 'timeout' : 'canceled')
      } else {
        setFollowupError(error.code || 'network')
        setFollowupRetryable(error.retryable ?? !error.code)
        if (!error.code || error.code === 'network') setHealth('offline')
      }
      // Commit the new route, messages and signed context only on success.
    } finally {
      stopProgress(); busyRef.current = false; setFollowupPending(false); controllerRef.current = null
    }
  }

  async function createDraft(reviewOptions = {}) {
    if (busyRef.current || !conversation) return null
    busyRef.current = true
    setDraftPending(true)
    const controller = new AbortController()
    controllerRef.current = controller
    const stopProgress = startRequestProgress({ onProgress: setProgressPhase, onTimeout: () => controller.abort('timeout'), signal: controller.signal })
    try {
      const draft = await generateComplaintDraft({ conversationToken: conversation.token, serviceId: matchedServiceId || null, language, turnCount: conversation.turn_count, signal: controller.signal, ...reviewOptions })
      if (controller.signal.aborted) throw new ApiError(controller.signal.reason === 'timeout' ? 'timeout' : 'canceled')
      return draft
    } catch (error) {
      if (controller.signal.aborted) throw new ApiError(controller.signal.reason === 'timeout' ? 'timeout' : 'canceled')
      throw error
    } finally {
      stopProgress(); busyRef.current = false; setDraftPending(false); controllerRef.current = null
    }
  }

  function pickFile(event) {
    const selected = event.target.files?.[0] || null
    setFile(selected); setErrors((previous) => ({ ...previous, file: fileError(selected) })); setErrorCode(''); setErrorRetryable(false); setNoticeCode('')
    if (selected) requestAnimationFrame(() => removeFileRef.current?.focus())
  }
  function removeFile() {
    setFile(null); setErrors((previous) => ({ ...previous, file: '' })); setErrorCode(''); setErrorRetryable(false); setNoticeCode('')
    if (fileRef.current) fileRef.current.value = ''
    requestAnimationFrame(() => fileRef.current?.focus())
  }
  const statusText = { MATCHED: t.matched, NEEDS_CLARIFICATION: t.clarification, NOT_SUPPORTED: t.unsupported }
  const firstComplaint = transcript.find((entry) => entry.role === 'user')?.text || ''
  const formCard = finished
    ? <section className="recap-card" aria-labelledby="form-heading">
      <h2 id="form-heading">{t.doneTitle}</h2>
      {firstComplaint && <p className="recap-text" dir="auto">{firstComplaint}</p>}
      {attachedName && <p className="recap-file"><Icon name="file" size={15} />{t.fileAttached}: <bdi>{attachedName}</bdi></p>}
      {errorCode && <div className="error-banner" role="alert"><p>{t[errorCode] || t.requestFailed}</p></div>}
      {noticeCode && <p className="notice" role="status">{t[noticeCode]}</p>}
    </section>
    : <section className="form-card" aria-labelledby="form-heading">
      <header className="form-heading"><h2 id="form-heading">{isFollowup ? t.followupTitle : t.formTitle}</h2>{isFollowup && <p>{t.followupIntro}{conversation && <> {t.clarificationChoice}</>}</p>}</header>
      <form onSubmit={submit} noValidate aria-busy={pending}>
        {isFollowup && <div className="inline-question"><Icon name="question" size={19} /><p dir="auto">{result.question}</p></div>}
        <label className="field-label sr-only" htmlFor="complaint">{isFollowup ? t.followupLabel : t.complaintLabel}</label>
        <textarea id="complaint" ref={inputRef} value={message} onChange={(event) => { setMessage(event.target.value); setErrors((previous) => ({ ...previous, message: '' })); setErrorCode(''); setErrorRetryable(false); setNoticeCode('') }} disabled={busy} dir="auto" placeholder={isFollowup ? t.followupPlaceholder : t.placeholder} rows={isFollowup ? 4 : 6} maxLength={MAX_MESSAGE_LENGTH} required aria-invalid={Boolean(errors.message)} aria-describedby={`input-help character-count${errors.message ? ' message-error' : ''}`} />
        <div className="input-meta"><p id="input-help">{isFollowup ? t.inputHelp : t.initialInputHelp}</p><span id="character-count" className="character-count" aria-label={`${message.length} / ${MAX_MESSAGE_LENGTH} ${t.characters}`}>{message.length.toLocaleString(language)} / {MAX_MESSAGE_LENGTH.toLocaleString(language)}</span></div>
        {errors.message && <p className="field-error" id="message-error" role="alert">{t[errors.message]}</p>}
        {!isFollowup ? <div className="upload-field" role="group" aria-labelledby="attachment-label" aria-invalid={Boolean(currentFileError)} aria-describedby={`file-hint${currentFileError ? ' file-error' : ''}`}>
          <div className="upload-label" id="attachment-label">{t.attachment}<span className="optional">{t.optional}</span></div>
          <div className={`upload-box ${file ? 'has-file' : ''} ${currentFileError ? 'invalid-file' : ''}`}><Icon name={file ? 'file' : 'upload'} size={20} /><div className="upload-copy"><strong>{file ? <bdi>{file.name}</bdi> : t.uploadTitle}</strong><span>{file ? `${(file.size / 1024 / 1024).toLocaleString(language, { maximumFractionDigits: 2 })} MB` : t.uploadHint}</span></div>{file ? <button ref={removeFileRef} className="icon-button" type="button" onClick={removeFile} disabled={pending} aria-label={t.removeFile} aria-describedby={`file-hint${currentFileError ? ' file-error' : ''}`}><Icon name="close" size={17} /></button> : <label className={`file-picker ${pending ? 'is-disabled' : ''}`}>{t.uploadAction}<input ref={fileRef} type="file" accept={ACCEPTED_FILES} onChange={pickFile} disabled={pending} aria-label={t.uploadAction} aria-describedby="file-hint" /></label>}</div>
          <p className="sr-only" id="file-hint">{t.uploadHint}</p>{currentFileError && <p className="field-error" id="file-error" role="alert">{t[currentFileError]}</p>}
        </div>
          : attachedName && <div className="attached-context"><Icon name="file" size={18} /><div><strong>{t.attachmentSent}: <bdi>{attachedName}</bdi></strong><p>{t.attachmentFollowup}</p></div></div>}
        {errorCode && <div className="error-banner" role="alert"><Icon name="info" size={18} /><p>{t[errorCode] || t.requestFailed}</p></div>}
        {noticeCode && <p className="notice" role="status">{t[noticeCode]}</p>}
        <div className="submit-row"><button className="button primary submit-button" type="submit" disabled={busy || Boolean(currentFileError)} aria-describedby={currentFileError ? 'file-error' : undefined}>{pending ? <><span className="spinner" />{file ? t.loadingFile : t.loading}</> : <>{canRetry ? t.retrySubmission : isFollowup ? t.submitFollowup : t.submit}<Icon name="arrow" size={18} className="direction-arrow" /></>}</button>{pending && <button className="text-button" type="button" onClick={() => controllerRef.current?.abort('user')}>{t.cancel}</button>}</div>
        <p className="privacy-note"><Icon name="lock" size={14} />{t.privacy}</p>
      </form>
    </section>
  const historyPanel = transcript.length > 0 && <details className="history-panel"><summary>{t.history}<span>{transcript.length / 2}</span></summary><ol>{transcript.map((entry, index) => <li key={index} className={`message message-${entry.role}`}><strong>{entry.role === 'user' ? t.you : t.assistant}</strong>{entry.text && <p dir="auto">{entry.text}</p>}{entry.status && entry.status !== 'NEEDS_CLARIFICATION' && <span className="transcript-status">{statusText[entry.status]}</span>}{entry.filename && <small>{t.fileAttached}: <bdi>{entry.filename}</bdi></small>}</li>)}</ol></details>
  const resultCard = <ResultCard result={result} pending={pending} processingMessage={t[progressPhase]} t={t} onReset={reset} resetDisabled={busy} complaintText={transcript.filter((turn) => turn.role === 'user').map((turn) => turn.text).join('\n\n')} draftText={draftText} session={session} onSignIn={() => setAccountOpen(true)} onSignedOut={sessionEnded} />
  const followupCard = result && conversation && <section className="followup-card" aria-labelledby="followup-heading">
    <h2 id="followup-heading">{t.conversationTitle}</h2><p className="followup-help" id="followup-help">{t.conversationHelp}</p>
    {followupTrimmed && <p className="small-copy muted">{t.recentMessages}</p>}
    {followupMessages.length > 0 && <ol ref={followupLogRef} className="followup-messages" aria-label={t.history} tabIndex={0}>{followupMessages.map((entry, index) => <li key={index} className={`message message-${entry.role}`}><strong>{entry.role === 'user' ? t.you : t.assistant}</strong><p dir="auto">{entry.text}</p></li>)}</ol>}
    <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">{followupPending ? t[progressPhase] : followupMessages.at(-1)?.text}</div>
    <form onSubmit={submitFollowup} noValidate aria-busy={followupPending}>
      <label htmlFor="followup-message" className="field-label">{t.conversationLabel}</label>
      <textarea id="followup-message" ref={followupRef} value={followupDraft} onChange={(event) => { setFollowupDraft(event.target.value); setFollowupError(''); setFollowupRetryable(false); setFollowupNotice('') }} dir="auto" rows={3} maxLength={MAX_MESSAGE_LENGTH} placeholder={t.conversationPlaceholder} disabled={busy} required aria-invalid={Boolean(followupError)} aria-describedby={`followup-help followup-privacy${followupError ? ' followup-error' : ''}`} />
      {followupError && <p className="field-error" id="followup-error" role="alert">{t[followupError] || t.requestFailed}</p>}
      {followupNotice && <p className="notice" role="status">{t[followupNotice]}</p>}
      {followupPending && <p className="followup-wait" aria-hidden="true">{t[progressPhase]}</p>}
      <div className="followup-actions"><button className="button primary" type="submit" disabled={busy}>{followupPending ? <><span className="spinner" />{t.conversationLoading}</> : followupRetryable || followupNotice === 'timeout' ? t.retrySubmission : t.conversationSend}</button>{followupPending ? <button type="button" className="text-button" onClick={() => controllerRef.current?.abort('user')}>{t.cancel}</button> : <button type="button" className="text-button" onClick={reset} disabled={busy}>{t.startNew}</button>}</div>
      <p className="followup-privacy" id="followup-privacy">{t.conversationPrivacy}</p>
    </form>
  </section>
  const analysisPanel = analysis && <details className="analysis-panel"><summary>{t.analysis}</summary>{[['summary', t.summary], ['extracted_facts', t.facts], ['missing_information', t.missing], ['unreadable_content', t.unreadable]].map(([key, label]) => analysis[key] ? <div className="analysis-item" key={key}><h3>{label}</h3><AnalysisValue value={analysis[key]} /></div> : null)}</details>
  const connectionBar = health === 'offline' && <div className="connection-bar"><p><span className="connection-dot offline" /><span role="status">{t.healthOffline}</span><button className="text-button" type="button" onClick={() => { setHealth('checking'); setHealthAttempt((value) => value + 1) }}>{t.retry}</button></p><p className="connection-help">{t.offlineHelp}</p></div>
  const authorityIds = Object.keys(t.authorities)
  const onBrand = !accountOpen && route.name === 'home' && (!result || finished)
  const goHome = () => { if (route.name !== 'home') window.location.hash = '#/'; setAccountOpen(false) }

  let page
  if (accountOpen) {
    page = <div className="page-width"><Account language={language} t={t} session={session} onSession={updateSession} onClose={() => setAccountOpen(false)} /></div>
  } else if (route.name === 'complaints') {
    page = <SavedComplaints id={route.id} deleted={route.deleted} session={session} language={language} t={t} onSignIn={() => setAccountOpen(true)} onSignedOut={sessionEnded} />
  } else if (route.name === 'authority') {
    const [name, covers] = t.authorities[route.id] || []
    page = <div className="page-width narrow page-pad">{name ? <>
      <a className="text-button" href="#/">{t.home}</a>
      <h1 className="display page-title">{name}</h1>
      <p className="lead-copy">{covers}</p>
      <a className="button primary" href="#/" onClick={() => requestAnimationFrame(() => inputRef.current?.focus())}>{t.authorityStart}</a>
      <ServiceGuidance serviceId={route.id} language={language} revision={0} t={t} />
      <p className="quiet-note">{t.authorityNote}</p>
    </> : <p className="lead-copy">{t.notFound}</p>}</div>
  } else if (route.name === 'extension') {
    page = <div className="page-width narrow page-pad">
      <h1 className="display page-title">{t.extTitle}</h1>
      <p className="lead-copy">{t.extLead}</p>
      <ol className="ext-steps">{t.extSteps.map((step) => <li key={step}>{step}</li>)}</ol>
      <div className="do-dont"><div className="do"><h2>{t.doTitle}</h2><p>{t.doList}</p></div><div className="dont"><h2>{t.dontTitle}</h2><p>{t.dontList}</p></div></div>
      <p className="quiet-note">{t.extRequests}</p>
    </div>
  } else if (!result) {
    // Home: the action first (the complaint box is in the hero), then what happens next, honesty, coverage.
    page = <>
      <section className="hero"><div className="page-width hero-inner">
        <div className="hero-copy"><h1 id="page-title" className="display hero-title">{t.heroTitle[0]}<br />{t.heroTitle[1]}<br /><span className="accent">{t.heroTitle[2]}</span></h1><p className="hero-lead">{t.heroLead}</p></div>
        <div className="hero-card">{formCard}
          {!pending && <div className="examples"><span>{t.examplesLabel}</span><div className="example-chips">{t.examples.map((example) => <button key={example.label} type="button" className="chip" onClick={() => { setMessage(example.text); setErrors((previous) => ({ ...previous, message: '' })); requestAnimationFrame(() => inputRef.current?.focus()) }}>{example.label}</button>)}</div></div>}
          {pending && resultCard}
        </div>
      </div></section>
      {!pending && <>
        <section className="page-width product"><div className="product-copy"><h2 className="display">{t.productTitle[0]}<br />{t.productTitle[1]}</h2>
          <ol className="product-steps">{t.productSteps.map(([bold, rest], index) => <li key={bold}><span className="display how-number">{(index + 1).toLocaleString(language)}</span><span><strong>{bold}</strong> {rest}</span></li>)}</ol>
          <a className="button secondary" href="#/extension">{t.aboutExtension}</a></div>
          <div className="product-shot" aria-hidden="true"><div className="shot-site"><span className="shot-label">{language === 'ar' ? 'موقع الجهة' : 'Authority site'}</span><span className="shot-line" /><div className="shot-card"><strong>{language === 'ar' ? 'بلاغ إعلامي' : 'Media report'}</strong><span className="shot-button">{language === 'ar' ? 'تقديم طلب' : 'Apply'}</span></div><span className="shot-line short" /></div>
            <div className="shot-panel"><strong className="shot-brand">{t.brand}</strong><div className="shot-now"><span>{language === 'ar' ? 'الحين' : 'Now'}</span><strong>{language === 'ar' ? 'اضغط «تقديم طلب» في «بلاغ إعلامي»' : 'Press «Apply» on «Media report»'}</strong></div></div></div>
        </section>
        <section className="page-width do-dont"><div className="do"><h2 className="display">{t.doTitle}</h2><p>{t.doList}</p></div><div className="dont"><h2 className="display">{t.dontTitle}</h2><p>{t.dontList}</p></div></section>
        <section className="page-width covered-block"><h2 className="display">{t.coveredTitle}</h2><div className="example-chips">{authorityIds.map((id) => <a key={id} className="chip big" href={`#/authority/${encodeURIComponent(id)}`}>{t.authorities[id][0]}</a>)}</div><p className="muted small-copy">{t.coveredHint}</p></section>
        {historyPanel && <div className="page-width">{historyPanel}</div>}
      </>}
    </>
  } else if (isFollowup) {
    // One question, on a screen of its own.
    page = <div className="page-width narrow page-pad journey">
      <p className="kicker">{t.clarifyKicker} · {t.stepOf(2, 3)}</p>
      {formCard}
      {historyPanel}
      {connectionBar}
    </div>
  } else {
    // The destination leads; what to prepare, the tidied text and questions are tabs, all kept mounted.
    const tabs = matchedServiceId ? [['prepare', t.tabPrepare], ['draft', t.tabDraft], ['ask', t.tabAsk]] : [['draft', t.tabDraft], ['ask', t.tabAsk]]
    const activeTab = tabs.some(([key]) => key === resultTab) ? resultTab : tabs[0][0]
    page = <>
      <section className="result-hero"><div className="page-width">{resultCard}</div></section>
      <div className="page-width result-body">
        {conversation && <div className="result-tabs" role="tablist">{tabs.map(([key, label]) => <button key={key} type="button" role="tab" id={`tab-${key}`} aria-selected={activeTab === key} aria-controls={`panel-${key}`} className={activeTab === key ? 'on' : ''} onClick={() => setResultTab(key)}>{label}</button>)}</div>}
        {matchedServiceId && <div role="tabpanel" id="panel-prepare" aria-labelledby="tab-prepare" hidden={activeTab !== 'prepare'}><ServiceGuidance serviceId={matchedServiceId} language={language} revision={serviceRevision} t={t} /></div>}
        {conversation && <div role="tabpanel" id="panel-draft" aria-labelledby="tab-draft" hidden={activeTab !== 'draft'}><ComplaintDraft onDraftChange={setDraftText} serviceId={matchedServiceId || null} serviceName={result.service_name || t.draftNoDestination} language={language} languageRevision={languageRevision} revision={serviceRevision} busy={busy} pending={draftPending} processingMessage={t[progressPhase]} onGenerate={createDraft} t={t} /></div>}
        <div role="tabpanel" id="panel-ask" aria-labelledby="tab-ask" hidden={Boolean(conversation) && activeTab !== 'ask'} className="ask-panel">{formCard}{followupCard}{historyPanel}{analysisPanel}</div>
        {connectionBar}
        {language === 'en' && <p className="original-language">{t.originalLanguage}</p>}
      </div>
    </>
  }

  return <div className="app-shell">
    <a className="skip-link" href="#complaint">{t.skip}</a>
    <header className={`site-header ${onBrand ? 'is-brand' : ''}`}><div className="page-width header-inner"><a className="brand" href="#/" onClick={goHome} aria-label={t.brand}><BrandMark /><span className="brand-name">{t.brand}</span>{result && !finished && <span className="brand-note">{t.stepOf(2, 3)}</span>}</a><div className="header-actions"><span className="beta-badge">{t.beta}</span>{session && <a className="header-button saved-link" href="#/complaints" onClick={() => setAccountOpen(false)} aria-label={t.myComplaints}><Icon name="file" size={16} /><span>{t.myComplaints}</span></a>}<button className="header-button account-button" type="button" onClick={() => setAccountOpen((open) => !open)} aria-expanded={accountOpen}><Icon name="user" size={16} /><bdi>{session?.user?.name || t.signIn}</bdi></button><button className="header-button theme-button" type="button" onClick={() => setTheme((current) => THEMES[(THEMES.indexOf(current) + 1) % THEMES.length])} aria-label={`${t.themeLabel}: ${theme === 'light' ? t.themeLight : theme === 'dark' ? t.themeDark : t.themeAuto}`}><Icon name={theme === 'dark' ? 'moon' : theme === 'light' ? 'sun' : 'contrast'} size={16} /><span>{theme === 'light' ? t.themeLight : theme === 'dark' ? t.themeDark : t.themeAuto}</span></button><button className="header-button" type="button" onClick={() => { setLanguage((current) => current === 'ar' ? 'en' : 'ar'); setLanguageRevision((value) => value + 1) }} aria-label={t.switchLanguage}><Icon name="globe" size={16} /><span lang={language === 'ar' ? 'en' : 'ar'}>{t.language}</span></button></div></div></header>
    <main>{page}</main>
    <footer className="site-footer"><div className="page-width footer-inner"><span>{t.footer}</span><a href="#/extension">{t.extTitle}</a>{transcript.length > 0 && <button className="text-button" type="button" onClick={() => { reset(); goHome() }} disabled={busy}>{t.newComplaint}</button>}</div></footer>
  </div>
}

export default App
