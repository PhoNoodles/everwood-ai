// Reference only. Import from a server-only Next.js module, never a client bundle.
import { Buffer } from 'node:buffer'

const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/
const text = (s, max) => typeof s === 'string' && s.trim() && [...s].length <= max
const unavailable = () => ({ status: 503, error: 'Questions are temporarily unavailable. You can still book.' })

function present(data) {
  if (!text(data.answer, 2000) || !Array.isArray(data.sources) || data.sources.length > 20) return unavailable()
  if (data.status === 'insufficient' && !data.sources.length) {
    return { status: 200, answer: data.answer, result: data.status, sources: [] }
  }
  if (!['answered', 'partial'].includes(data.status) || !data.sources.length) return unavailable()
  const sources = []
  for (const s of data.sources) {
    if (![s.chunk, s.version, s.document].every(id => typeof id === 'string' && uuid.test(id))
      || !text(s.name, 120) || !text(s.quote, 1000) || !Number.isInteger(s.ordinal) || s.ordinal < 0
      || !(s.page === null || (Number.isInteger(s.page) && s.page >= 1))) return unavailable()
    sources.push({ name: s.name, quote: s.quote, page: s.page })
  }
  return { status: 200, answer: data.answer, result: data.status, sources }
}

// validateWidget wraps Bookings' existing widget and origin checks.
// admit applies anonymous abuse limits. lookup uses the resolved business ID.
export async function askPublic(request, { validateWidget, admit, lookup, origin, send = fetch }) {
  try {
    if (request.method !== 'POST' || !request.headers.get('x-api-key')?.startsWith('bk_')
      || request.headers.has('x-booking-mode')) return { status: 403 }
    const business = await validateWidget(request)
    if (!business?.active || !business.id) return { status: 403 }
    if (!await admit(request, business.id)) return { status: 429 }
    if (!/^application\/json(?:;|$)/i.test(request.headers.get('content-type') ?? '')) return { status: 415 }
    // The calling route must cap the request stream before parsing.
    const input = await request.json().catch(() => null)
    if (!input || Object.keys(input).length !== 1 || !text(input.question, 1000)
      || input.question.includes('\0')) return { status: 422 }
    const b = await lookup(business.id)
    if (!b?.enabled || b.business !== business.id || !uuid.test(b.base) || !uuid.test(b.tenant)
      || !/^[0-9a-f]{64}$/.test(b.queryKey) || new URL(origin).origin !== origin
      || !origin.startsWith('https://')) return unavailable()
    const r = await send(origin + '/api/v1/bases/' + b.base + '/chat', {
      method: 'POST', cache: 'no-store', redirect: 'error',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(60_000)]),
      headers: { Authorization: 'Bearer ' + b.queryKey, 'X-AI-Tenant': b.tenant, 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: input.question.trim() }),
    })
    if ([429, 503].includes(r.status)) {
      const delay = Number(r.headers.get('retry-after'))
      return { ...unavailable(), status: r.status,
        retryAfter: Number.isInteger(delay) && delay > 0 && delay <= 86400 ? delay : 60 }
    }
    if (r.status !== 200 || !r.body) return unavailable()
    const parts = []
    let size = 0
    for await (const bytes of r.body) {
      size += bytes.length
      if (size > 196608) return unavailable()
      parts.push(bytes)
    }
    return present(JSON.parse(Buffer.concat(parts).toString('utf8')))
  } catch {
    return unavailable()
  }
}
