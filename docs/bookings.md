# Everwood Bookings backend contract

This is a proposed private interface for the Next.js server. No browser
integration or production traffic is enabled. Use synthetic data only.

```mermaid
sequenceDiagram
  participant B as Browser
  participant N as Bookings server
  participant A as Everwood AI
  B->>N: Session and question
  N->>N: Verify session and business access
  N->>N: Resolve customer key and KB from server configuration
  N->>A: POST /api/v1/bases/{base}/chat
  A->>A: Authorize, admit, retrieve, generate, recheck visibility
  A-->>N: Status, answer, sources and request ID
  N-->>B: Validated plain text or safe fallback
```

## Server boundary

Follow [ADR 0013](architecture/0013-stateless.md). The session in the
diagram authenticates the Bookings user. AI receives only the current
question, never a transcript or session identifier. Display earlier messages
in page memory only. Clear on reload, sign-out or business change. Do not
append earlier answers or rewrite follow-ups. Ask for a complete question.

Check origin, CSRF protections, session and business permissions before
calling. For a public widget the server needs a separate reviewed mapping
from the public storefront to a fixed customer audience. Reject extra browser
fields. Never forward a tenant ID, KB, mode, credential, URL or request ID
from the browser. Use one customer credential per business. Keep secrets
out of NEXT_PUBLIC variables, client components, traces and analytics.
Disable shared caching and apply per-session abuse limits at Bookings.

Use a private TLS origin and a server-selected UUID. Send a JSON object with
only question, a trimmed nonempty string up to 1000 characters without NUL.
The following TypeScript transport assumes the caller performed these checks
and supplies a trusted binding. Validate the returned body before use.

```ts
import 'server-only'

type Binding = { origin: string, base: string, customerKey: string }

export async function ask(binding: Binding, question: string) {
  const path = '/api/v1/bases/' + encodeURIComponent(binding.base) + '/chat'
  return fetch(new URL(path, binding.origin), {
    method: 'POST',
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(60_000),
    headers: {
      'Content-Type': 'application/json',
      Authorization: 'Bearer ' + binding.customerKey,
    },
    body: JSON.stringify({ question }),
  })
}
```

## Response checks

Use the Answer and Citation schemas in app/grounding.py and the generated
OpenAPI schema as the runtime validation contract. Reject malformed bodies.
A 200 carries status, answer (string) and sources (array). Each citation has
document, version and chunk UUIDs, name and quote strings, nullable integer
page and integer ordinal. Only display the necessary human-readable fields.
Treat every string as untrusted plain text. Never render HTML or execute
links, tool instructions, booking updates, payments or refunds from a reply.

| Result | Caller action |
|---|---|
| answered | Require at least one source and display the quotes with the answer |
| partial | Require sources and explicitly flag incomplete information |
| insufficient | Display the server's plain-text clarification or fallback, with no sources. Offer a human contact if needed |
| 401, 403, 404 | Fail closed and check binding or revocation privately |
| 413, 422 | Ask for a shorter valid question |
| 429, 503 | Honor numeric Retry-After when supplied and defer further submissions |
| Other errors, timeout, invalid response | Show temporary unavailability |

Use X-Request-ID when present for support. Avoid raw error bodies. A client
timeout may leave work running and another call can consume additional
quota. Do not replay automatically. Never fall back to direct chat or admin.
The 60-second timeout is an initial UX setting to measure in staging.

Before launch test swapped bindings, inactive credentials, internal-only
bases, concurrent requests, throttling and malicious citation text. Rotation
requires issuing a fresh scoped key, updating the server mapping, verifying
with a synthetic question and revoking the previous digest. Monitor expired
usage reservations when revoking in-flight requests.
