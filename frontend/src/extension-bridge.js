// Talks to the Wajhah browser extension (if installed) through window.postMessage.
// The extension's content script runs on this origin only, so every message is
// checked to come from this same window and this same origin.
export const PAGE = 'wajhah-page'
export const EXTENSION = 'wajhah-extension'
export const ACK_TIMEOUT_MS = 2500

function trusted(event, target) {
  return event.source === target && event.origin === target.location.origin
    && event.data && typeof event.data === 'object' && event.data.source === EXTENSION
}

export function hostOf(url) {
  try { return new URL(url).hostname } catch { return '' }
}

export function canHandOff(officialUrl, hosts) {
  const host = hostOf(officialUrl)
  return Boolean(host) && Array.isArray(hosts) && hosts.includes(host)
}

// Calls `onChange(hosts | null)` when the extension announces itself. Returns a cleanup function.
export function watchExtension(onChange, target = window) {
  const listener = (event) => {
    if (!trusted(event, target) || event.data.type !== 'ready') return
    const hosts = Array.isArray(event.data.hosts) ? event.data.hosts.filter((host) => typeof host === 'string').slice(0, 20) : []
    onChange(hosts)
  }
  target.addEventListener('message', listener)
  target.postMessage({ source: PAGE, type: 'ping' }, target.location.origin)
  return () => target.removeEventListener('message', listener)
}

// Resolves {ok, panel}: ok only if the extension confirms it took the handoff (false on timeout or
// refusal); panel says whether the side panel opened by itself.
export function sendHandoff({ complaint, serviceId, serviceName, authority, officialUrl, formType }, { target = window, timeout = ACK_TIMEOUT_MS } = {}) {
  return new Promise((resolve) => {
    const id = `h${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`
    let timer
    const finish = (value) => { clearTimeout(timer); target.removeEventListener('message', listener); resolve(value) }
    const listener = (event) => {
      if (!trusted(event, target) || event.data.type !== 'handoff-ack' || event.data.id !== id) return
      finish({ ok: event.data.ok === true, panel: event.data.panel === true })
    }
    target.addEventListener('message', listener)
    timer = setTimeout(() => finish({ ok: false, panel: false }), timeout)
    target.postMessage({ source: PAGE, type: 'handoff', id, payload: { complaint: String(complaint || '').slice(0, 6000), serviceId: String(serviceId || '').slice(0, 100), serviceName: String(serviceName || '').slice(0, 200), authority: String(authority || '').slice(0, 200), officialUrl,
      // The type routing named on the authority's form, so the panel points at that exact service and type.
      ...(formType && formType.group && formType.name ? { formType: { group: String(formType.group).slice(0, 200), name: String(formType.name).slice(0, 300) } } : {}) } }, target.location.origin)
  })
}
