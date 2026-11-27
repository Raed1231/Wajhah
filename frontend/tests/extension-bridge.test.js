import test from 'node:test'
import assert from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import { canHandOff, hostOf, sendHandoff, watchExtension } from '../src/extension-bridge.js'

// A minimal window: postMessage records, and `deliver` dispatches like the browser would.
function fakeWindow(origin = 'https://wajhah-app.vercel.app') {
  const emitter = new EventEmitter()
  const win = {
    location: { origin }, sent: [],
    addEventListener: (type, fn) => emitter.on(type, fn),
    removeEventListener: (type, fn) => emitter.off(type, fn),
    postMessage(data, targetOrigin) { win.sent.push({ data, targetOrigin }) },
    deliver(data, { source = win, origin: from = origin } = {}) { emitter.emit('message', { data, source, origin: from }) },
  }
  return win
}

test('canHandOff only accepts hosts the extension announced', () => {
  assert.equal(hostOf('https://tawasul.moe.gov.sa/Index'), 'tawasul.moe.gov.sa')
  assert.equal(canHandOff('https://tawasul.moe.gov.sa/Index', ['tawasul.moe.gov.sa']), true)
  assert.equal(canHandOff('https://evil.example/tawasul.moe.gov.sa', ['tawasul.moe.gov.sa']), false)
  assert.equal(canHandOff('https://tawasul.moe.gov.sa/', null), false)
  assert.equal(canHandOff('not a url', ['tawasul.moe.gov.sa']), false)
})

test('watchExtension pings and only trusts same-window same-origin extension messages', () => {
  const win = fakeWindow()
  const seen = []
  const stop = watchExtension((hosts) => seen.push(hosts), win)
  assert.deepEqual(win.sent[0], { data: { source: 'wajhah-page', type: 'ping' }, targetOrigin: win.location.origin })
  win.deliver({ source: 'wajhah-extension', type: 'ready', hosts: ['tawasul.moe.gov.sa'] })
  win.deliver({ source: 'wajhah-extension', type: 'ready', hosts: ['x.com'] }, { source: {} })
  win.deliver({ source: 'wajhah-extension', type: 'ready', hosts: ['x.com'] }, { origin: 'https://evil.example' })
  win.deliver({ source: 'someone-else', type: 'ready', hosts: ['x.com'] })
  assert.deepEqual(seen, [['tawasul.moe.gov.sa']])
  stop()
  win.deliver({ source: 'wajhah-extension', type: 'ready', hosts: ['y.com'] })
  assert.equal(seen.length, 1)
})

test('sendHandoff resolves true only for a matching ack and false on timeout or refusal', async () => {
  const win = fakeWindow()
  const payload = { complaint: 'ش'.repeat(7000), serviceName: 'خدمة', authority: 'جهة', officialUrl: 'https://tawasul.moe.gov.sa/' }
  const okPromise = sendHandoff(payload, { target: win, timeout: 500 })
  const { data } = win.sent[0]
  assert.equal(data.type, 'handoff')
  assert.equal(data.payload.complaint.length, 6000)
  win.deliver({ source: 'wajhah-extension', type: 'handoff-ack', id: 'other', ok: true })
  win.deliver({ source: 'wajhah-extension', type: 'handoff-ack', id: data.id, ok: true, panel: true })
  assert.deepEqual(await okPromise, { ok: true, panel: true })

  const refused = sendHandoff(payload, { target: win, timeout: 500 })
  win.deliver({ source: 'wajhah-extension', type: 'handoff-ack', id: win.sent[1].data.id, ok: false })
  assert.deepEqual(await refused, { ok: false, panel: false })

  assert.deepEqual(await sendHandoff(payload, { target: win, timeout: 20 }), { ok: false, panel: false })
})
