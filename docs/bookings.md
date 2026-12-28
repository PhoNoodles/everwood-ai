# Everwood Bookings private integration contract

Approved target. No production integration exists. Run the executable
[server reference](../contracts/bookings.mjs) with
`node --test contracts/bookings.test.mjs`. Keep it in this repository
until Bookings changes receive separate approval. The reference uses
injected callbacks and simulated upstream responses.

```mermaid
sequenceDiagram
 participant C as Anonymous browser
 participant B as Next.js backend
 participant A as Private FastAPI on Linux
 C->>B: Public widget locator and question
 B->>B: Check origin, business, entitlement, limits and mapping
 B->>A: HTTPS POST /api/v1/bases/{base}/chat
 A->>A: Verify bearer, tenant, base, audience, quota and current sources
 A-->>B: Complete validated answer or error
 B-->>C: Plain text and public citations or fallback
```

## Existing locator

Inspected Bookings main at e6e45bdd. widget/src/api.ts sends X-API-Key.
src/app/api/widget/auth.ts checks the bk_ prefix, resolves the business
and enforces host, origin, preview and readiness rules. src/lib/booking.ts
uses booking_configs.api_key with businesses joined. Normal lookup filters
active configuration and returns combined activity. Explicitly check
business.active. Never use the relaxed existing-booking management lookup.
The old widget/chat route returns 410. Preserve its retirement. A future
separate POST route needs review before any Bookings edits.

## Public questions

Accept anonymous questions without a customer account. Reuse the widget
validation code through validateWidget, including origin and merchant checks.
The public locator grants no service permission. Origin checks alone cannot
stop non-browser abuse. Reject test and preview traffic for this contract.
Enforce an edge body cap of 16 KiB before parsing, header limits, trusted
proxy client attribution, IP and business limits, and bounded concurrency.
Apply cheap limits before lookup. The injected admit function handles
business-aware admission. Set explicit deadlines on those dependencies.

Use the resolved business ID to read a server-only enabled mapping containing
business, tenant UUID, customer base UUID and secret references. Validate
business ownership and uniqueness when provisioning. Resolve only the query
secret for this handler. No tenant, model, base, URL, history, headers or
retrieval controls come from the browser. Keep the AI origin fixed in server
configuration. Enforce private routing and TLS. Send the bound query bearer
and X-AI-Tenant with the canonical tenant UUID as a consistency check. An
unbound bearer with that header fails closed. A fully swapped valid binding
must be prevented by Bookings. AI cannot infer who owns a Bookings business.

Only send JSON with question, trimmed to 1–1000 characters without NUL.
Keep conditions and related details together. For independent requests
display the [single-question clarification](architecture/0017-single-intent.md)
as returned. Do not parse its text for routing, split, retry or append
previous messages. Invite the customer to ask one standalone question.
Follow [ADR 0013](architecture/0013-stateless.md). Page-local messages may
be displayed until reload, business change or sign-out. Never include them
in inference. Return complete validated JSON. No streaming. Set no-store
on the browser response too. Keep credentials and request contents out of
NEXT_PUBLIC variables, logs, traces, analytics and error messages. Never
await AI inside booking submission, availability or payment paths.

## Provisioning and owner management

1. In private operator tooling verify ownership, create or select the AI tenant
   and use its provisioning admin to create an active customer base with an
   approved model. Record the IDs against the canonical Bookings business
   in a disabled mapping. No Bookings tables or widget IDs live in AI.
2. Apply the bound_credentials migration first. Inject EVERWOOD_OPERATOR_DSN
   privately. Run `uv run python -m checks.issue_binding TENANT_UUID BASE_UUID`
   from a protected directory at the AI repo root. It creates .env.binding
   exclusively with two random keys. Use restrictive Windows ACLs or Linux
   permissions. Move each secret to its own restricted store, protect or
   securely retire the temporary file and revoke any partial issuance.
   Never deploy unbound operator or demo credentials to Bookings.
3. Separate owner routes authenticate the owner, check current business
   membership and document rights, enforce CSRF and validate uploads. Use
   only the DOCUMENTS credential with the same tenant header. No widget key
   authorizes an owner action. Under /api/v1/bases/{base}/documents use POST
   with raw PDF or UTF-8 text, X-Filename and publish=false, then GET status.
   Review before PATCH /{document}?published=true. DELETE /{document}
   withdraws, POST /{document}/restore recovers unpublished within 30 days,
   and GET /{document}/history reads the audit. See [operations](operations.md).
4. Test QUERY against a known synthetic answer and a foreign base before
   enabling a mapping in staging. Disable first on offboarding, revoke both
   digests, withdraw documents under retention policy and audit completion.
   Rotate by issuing a new pair and revoking old keys after validation.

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

## Staging contract check

Run `uv run python -m contracts.verify_api` from the repository root
with Node.js and an isolated QA database initialized per [operations](operations.md).
The check provisions a synthetic binding, uploads an unpublished document,
runs the worker, publishes, unpublishes and deletes it. It passes actual chat
responses to the Node reference over stdin and verifies citation redaction.
Inference and widget authentication are simulated. The separate Node suite
covers request forwarding and failures. See the [staging checklist](staging.md)
before enabling a real mapping.

## Private HTTPS rehearsal

Run `uv run python -m contracts.private_tls` with Node.js, OpenSSL and
the isolated QA database. The test creates a one-day local certificate,
checks rejection without trust, and starts Uvicorn only on 127.0.0.1 with
a dynamic port. The Node adapter uses its normal fetch path with the
temporary trust anchor. Synthetic service keys travel over stdin, never
as command arguments. Two tenants have different fees for the same question.
The test swaps tenant, base and query key independently, withdraws one
document after cache warming, then checks both businesses again.

This exercises TLS, HTTP authentication, SQL policy, ingestion and the
adapter on one host. The widget lookup and generation are scripted.
The test certificate and bindings are temporary and cannot be reused for
staging. Use a private DNS name covered by the staging certificate, restrict
ingress to the Bookings runtime, and install the issuing CA there if private.
Use distinct tenant-specific query and document credentials from the
server-side mapping. Repeat the two-business exercise from the actual
runtime with synthetic content before enabling any widget. Keep TLS
verification enabled. Fail closed on missing mappings or upstream errors.

The rehearsal now verifies seven stages. Node first connects without the
test CA and must show the unavailable response. After both tenants answer,
a fresh question exercises a provider outage and recovery. With the original
question cached, revoke both service keys for the first base. Its old query
key must yield the public fallback and its document key must receive 403.
The second tenant continues answering. Issue replacement keys, repeat the
query and withdraw the document with the new document key. This uses
synthetic QA bindings only. Revoke-first ordering deliberately exercises
an outage and is not a zero-downtime rotation procedure.
