import assert from 'node:assert/strict'
import test from 'node:test'
import { askPublic } from './bookings.mjs'

const id = '12345678-aaaa-4321-bbbb-111111111111'
const binding = { enabled: true, business: 'store', base: id, tenant: id, queryKey: 'a'.repeat(64) }
const body = { question: 'When do you close?' }
const source = { document: id, version: id, chunk: id, page: 1, ordinal: 0, quote: 'At five.', name: 'hours.txt' }
const answer = { status: 'answered', answer: 'At five.', sources: [source] }
function ask(overrides = {}, json = body) {
  const request = new Request('https://shop.invalid/ask', {
    method: 'POST', headers: { 'x-api-key': 'bk_synthetic', 'content-type': 'application/json' },
    body: JSON.stringify(json),
  })
  return askPublic(request, {
    origin: 'https://ai.invalid', validateWidget: () => ({ active: true, id: 'store' }),
    admit: () => true, lookup: () => binding, send: () => Response.json(answer), ...overrides,
  })
}

test('anonymous question with a server-only binding and reduced response', async () => {
  let sent
  const result = await ask({ send(url, init) { sent = { url, init }; return Response.json(answer) } })
  assert.equal(sent.url, 'https://ai.invalid/api/v1/bases/' + id + '/chat')
  assert.deepEqual(JSON.parse(sent.init.body), body)
  assert.equal(sent.init.headers['X-AI-Tenant'], binding.tenant)
  assert.equal(sent.init.headers.Authorization, 'Bearer ' + binding.queryKey)
  assert.equal(sent.init.redirect, 'error')
  assert.equal(sent.init.cache, 'no-store')
  assert.equal(sent.init.headers['x-api-key'], undefined)
  assert.equal(result.status, 200)
  assert.deepEqual(result.sources, [{ name: 'hours.txt', page: 1, quote: 'At five.' }])
})
test('scope clarification is displayed once without retrying or inventing sources', async () => {
  let calls = 0
  const message = 'Could you please ask one question at a time?'
  const result = await ask({ send: () => {
    calls++
    return Response.json({ status: 'insufficient', answer: message, sources: [] })
  } }, { question: 'Where are you located and do you accept cash?' })
  assert.equal(calls, 1)
  assert.deepEqual(result, { status: 200, result: 'insufficient', answer: message, sources: [] })
})
test('invalid business, quota, mapping, TLS and extra fields stop before inference', async () => {
  let calls = 0
  const send = () => { calls++ }
  for (const overrides of [
    { validateWidget: () => null }, { validateWidget: () => ({ active: false, id: 'store' }) },
    { admit: () => false }, { lookup: () => ({ ...binding, business: 'other' }) },
    { origin: 'http://ai.invalid' }, { lookup: () => null },
  ]) assert.ok((await ask({ send, ...overrides })).status >= 400)
  for (const field of ['tenant','base','mode','messages','history','apiKey']) {
    assert.equal((await ask({ send }, { ...body, [field]: 'other' })).status, 422)
  }
  assert.equal(calls, 0)
})
test('outages and broken citations stay separate from missing knowledge', async () => {
  for (const send of [
    () => { throw Error('private') }, () => Response.json({ ...answer, sources: [] }),
    () => Response.json({ ...answer, sources: [{}] }), () => new Response('private', { status: 403 }),
  ]) {
    const result = await ask({ send })
    assert.equal(result.status, 503)
    assert.ok(!JSON.stringify(result).includes('private'))
  }
  const missing = await ask({ send: () => Response.json({ ...answer, status: 'insufficient', sources: [] }) })
  assert.equal(missing.result, 'insufficient')
  const limited = await ask({ send: () => new Response(null, { status: 429, headers: { 'Retry-After': '17' } }) })
  assert.equal(limited.retryAfter, 17)
})
