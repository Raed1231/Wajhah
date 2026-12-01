import test from 'node:test'
import assert from 'node:assert/strict'
import { readyFacts } from '../src/ready.js'

test('before you start: counts from the form users saw, and says nothing it does not know', () => {
  const form = { fields: [{ required: true }, { required: true }, { required: false }, { required: true }, { required: false }] }
  const facts = readyFacts(form, [{ title: 'حساب نفاذ', requirement_status: 'MANDATORY' }, { title: 'غير منطبق', requirement_status: 'NOT_APPLICABLE' }])
  assert.deepEqual(facts, { total: 5, required: 3, minutes: 3, needs: ['حساب نفاذ'] })
  assert.deepEqual(readyFacts(null, []), { total: 0, required: 0, minutes: 0, needs: [] })
  assert.equal(readyFacts({ fields: Array.from({ length: 20 }, () => ({ required: false })) }, []).minutes, 12)
})

test('before you start: Arabic counts read naturally', async () => {
  const { translations } = await import('../src/i18n.js')
  const say = translations.ar.readyFields
  assert.equal(say(1, 1), 'النموذج فيه خانة وحدة، منها 1 إلزامية.')
  assert.equal(say(2, 1), 'النموذج فيه خانتين، منها 1 إلزامية.')
  assert.equal(say(5, 3), 'النموذج فيه 5 خانات، منها 3 إلزامية.')
  assert.equal(say(11, 7), 'النموذج فيه 11 خانة، منها 7 إلزامية.')
})
