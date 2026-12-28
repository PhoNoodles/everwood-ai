// Test-only bindings arrive on stdin and never enter the browser request.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { askPublic } from './bookings.mjs'

const { origin, bindings, withdrawn } = JSON.parse(readFileSync(0, 'utf8'))
const [a, b] = bindings
async function ask(binding, business = binding.business) {
  const request = new Request('https://widget.invalid/ask', {
    method: 'POST',
    headers: { 'x-api-key': 'bk_synthetic', 'content-type': 'application/json' },
    body: JSON.stringify({ question: 'What is the pickup fee?' }),
  })
  return askPublic(request, {
    origin, validateWidget: () => ({ active: true, id: business }),
    admit: () => true, lookup: () => binding,
  })
}
for (const [index, binding] of bindings.entries()) {
  const answer = await ask(binding)
  assert.equal(answer.status, 200)
  if (withdrawn && index === 0) {
    assert.equal(answer.result, 'insufficient')
    assert.deepEqual(answer.sources, [])
  } else {
    const text = index ? 'Pickup costs $9.' : 'Pickup costs $7.'
    assert.equal(answer.answer, text)
    assert.deepEqual(answer.sources, [{ name: 'test.txt', page: null, quote: text }])
  }
}
for (const change of [{ base: b.base }, { tenant: b.tenant }, { queryKey: b.queryKey }]) {
  assert.equal((await ask({ ...a, ...change })).status, 503)
}
console.log('TLS tenant isolation and public responses verified')
