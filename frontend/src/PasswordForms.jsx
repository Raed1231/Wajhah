import { useState } from 'react'
import { changePassword, codeDigits, confirmPasswordReset, emailError, passwordError, requestPasswordReset } from './account-api.js'
import { TextInput } from './Account.jsx'

function useRunner() {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [errors, setErrors] = useState({})
  async function run(action) {
    if (pending) return
    setPending(true); setError('')
    try {
      await action()
    } catch (failure) {
      setError(failure.code || 'requestFailed')
      setErrors(failure.fields || {})
    } finally {
      setPending(false)
    }
  }
  return { pending, error, setError, errors, setErrors, run }
}

function Busy({ pending, t, label }) {
  return pending ? <><span className="spinner" />{t.accountPending}</> : label
}

// FR-39: request a six-digit code by e-mail, then set a new password with it.
export function ForgotPassword({ language, t, initialEmail = '', onDone, onCancel }) {
  const [step, setStep] = useState('request')
  const [email, setEmail] = useState(initialEmail)
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [notice, setNotice] = useState('')
  const { pending, error, setError, errors, setErrors, run } = useRunner()

  function clear(field) {
    setErrors((current) => ({ ...current, [field]: '' })); setError('')
  }

  function sendCode(event) {
    event?.preventDefault()
    const found = emailError(email)
    setErrors({ email: found })
    if (found) return
    run(async () => {
      await requestPasswordReset(email, language)
      setStep('confirm'); setNotice('resetCodeSent'); setCode('')
    })
  }

  function submitReset(event) {
    event.preventDefault()
    const found = Object.fromEntries(Object.entries({
      code: /^\d{6}$/.test(code.trim()) ? '' : 'codeFormat',
      new_password: passwordError(password),
      confirm: confirm === password ? '' : 'passwordMismatch',
    }).filter(([, value]) => value))
    setErrors(found)
    if (Object.keys(found).length) { setError('accountInvalid'); return }
    run(async () => {
      await confirmPasswordReset(email, code, password)
      onDone(email)
    })
  }

  return <>
    {notice && <p className="notice" role="status">{t[notice]}</p>}
    {error && <div className="error-banner" role="alert"><p>{t[error] || t.requestFailed}</p></div>}
    {step === 'request' ? <form onSubmit={sendCode} noValidate>
      <p className="account-hint">{t.resetRequestIntro}</p>
      <TextInput id="reset-email" label={t.email} value={email} onChange={(value) => { setEmail(value); clear('email') }} error={errors.email} t={t} type="email" autoComplete="email" dir="ltr" disabled={pending} maxLength={254} />
      <div className="account-actions">
        <button className="button primary" type="submit" disabled={pending}><Busy pending={pending} t={t} label={t.sendResetCode} /></button>
        <button className="text-button" type="button" onClick={onCancel} disabled={pending}>{t.haveAccount}</button>
      </div>
    </form> : <form onSubmit={submitReset} noValidate>
      <p className="account-hint">{t.resetIntro}</p>
      <TextInput id="reset-email-fixed" label={t.email} value={email} onChange={() => {}} t={t} dir="ltr" disabled />
      <TextInput id="reset-code" label={t.verificationCode} value={code} onChange={(value) => { setCode(codeDigits(value)); clear('code') }} error={errors.code} t={t} autoComplete="one-time-code" dir="ltr" inputMode="numeric" maxLength={12} disabled={pending} />
      <TextInput id="reset-password" label={t.newPassword} hint={t.passwordHint} value={password} onChange={(value) => { setPassword(value); clear('new_password') }} error={errors.new_password} t={t} type="password" autoComplete="new-password" dir="ltr" disabled={pending} maxLength={128} />
      <TextInput id="reset-confirm" label={t.confirmNewPassword} value={confirm} onChange={(value) => { setConfirm(value); clear('confirm') }} error={errors.confirm} t={t} type="password" autoComplete="new-password" dir="ltr" disabled={pending} maxLength={128} />
      <p className="account-hint">{t.resetResendHint}</p>
      <div className="account-actions">
        <button className="button primary" type="submit" disabled={pending}><Busy pending={pending} t={t} label={t.setNewPassword} /></button>
        <button className="text-button" type="button" onClick={sendCode} disabled={pending}>{t.resendCode}</button>
        <button className="text-button" type="button" onClick={onCancel} disabled={pending}>{t.haveAccount}</button>
      </div>
    </form>}
  </>
}

// FR-40: change the password with the current one; other devices are signed out.
export function ChangePassword({ t, session, onSignedOut }) {
  const [open, setOpen] = useState(false)
  const [current, setCurrent] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [notice, setNotice] = useState('')
  const { pending, error, setError, errors, setErrors, run } = useRunner()

  function close() {
    setOpen(false); setCurrent(''); setPassword(''); setConfirm(''); setErrors({}); setError('')
  }

  function clear(field) {
    setErrors((value) => ({ ...value, [field]: '' })); setError('')
  }

  function submit(event) {
    event.preventDefault()
    const found = Object.fromEntries(Object.entries({
      current_password: current ? '' : 'fieldRequired',
      new_password: passwordError(password) || (password && password === current ? 'passwordSame' : ''),
      confirm: confirm === password ? '' : 'passwordMismatch',
    }).filter(([, value]) => value))
    setErrors(found)
    if (Object.keys(found).length) { setError('accountInvalid'); return }
    run(async () => {
      try {
        await changePassword(session.token, current, password)
      } catch (failure) {
        if (failure.code === 'signedOut') { onSignedOut(); return }
        // The sign-in message names the e-mail too; here only the current password was checked.
        if (failure.code === 'invalidCredentials') failure.code = 'passwordWrong'
        throw failure
      }
      close(); setNotice('passwordChanged')
    })
  }

  return <div className="account-section" aria-labelledby="change-password-heading">
    <h3 id="change-password-heading">{t.changePasswordTitle}</h3>
    {notice && <p className="notice" role="status">{t[notice]}</p>}
    {!open ? <button className="text-button" type="button" onClick={() => { setOpen(true); setNotice('') }}>{t.changePasswordButton}</button>
      : <form onSubmit={submit} noValidate>
        {error && <div className="error-banner" role="alert"><p>{t[error] || t.requestFailed}</p></div>}
        <TextInput id="change-current" label={t.currentPassword} value={current} onChange={(value) => { setCurrent(value); clear('current_password') }} error={errors.current_password} t={t} type="password" autoComplete="current-password" dir="ltr" disabled={pending} maxLength={128} />
        <TextInput id="change-new" label={t.newPassword} hint={t.passwordHint} value={password} onChange={(value) => { setPassword(value); clear('new_password') }} error={errors.new_password} t={t} type="password" autoComplete="new-password" dir="ltr" disabled={pending} maxLength={128} />
        <TextInput id="change-confirm" label={t.confirmNewPassword} value={confirm} onChange={(value) => { setConfirm(value); clear('confirm') }} error={errors.confirm} t={t} type="password" autoComplete="new-password" dir="ltr" disabled={pending} maxLength={128} />
        <div className="account-actions">
          <button className="button primary" type="submit" disabled={pending}><Busy pending={pending} t={t} label={t.changePasswordButton} /></button>
          <button className="text-button" type="button" onClick={close} disabled={pending}>{t.cancelAction}</button>
        </div>
      </form>}
  </div>
}
