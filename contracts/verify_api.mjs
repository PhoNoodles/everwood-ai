import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { askPublic } from './bookings.mjs'

const replies = JSON.parse(readFileSync(0, 'utf8'))
const id = '12345678-aaaa-4321-bbbb-111111111111'
assert.equal(replies.length, 3)
for (const [index, reply] of replies.entries()) {
  const request = new Request('https://shop.invalid/ask', {
    method: 'POST', headers: { 'x-api-key': 'bk_synthetic', 'content-type': 'application/json' },
    body: JSON.stringify({ question: 'What is the pickup fee?' }),
  })
  const result = await askPublic(request, {
    origin: 'https://ai.invalid', validateWidget: () => ({ active: true, id: 'shop' }),
    admit: () => true,
    lookup: () => ({ enabled: true, business: 'shop', base: id, tenant: id, queryKey: 'a'.repeat(64) }),
    send: () => Response.json(reply),
  })
  assert.equal(result.status, 200)
  assert.equal(result.result, index === 1 ? 'answered' : 'insufficient')
  if (index === 1) assert.equal(result.answer, 'Pickup costs $7.')
  assert.deepEqual(result.sources, index === 1
    ? [{ name: 'test.txt', page: null, quote: 'Pickup costs $7.' }] : [])
}
console.log('Bookings adapter accepted unpublished, published and withdrawn API responses')
