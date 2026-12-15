# ADR 0013 · Stateless business questions for the MVP

Accepted by the product owner. The customer endpoint is
`POST /api/v1/bases/{base}/chat`. Each question must stand on its own.
The legacy direct Ollama route is a separate diagnostic interface restricted
to admins in database mode. Never route customer traffic to it.

## Request boundary

1. Authenticate the bearer credential on every call. The authorized
   dependency in app/api/v1/knowledge.py starts a new usage scope. A key
   resolves to one active tenant. A client-supplied base is a lookup within
   that scope. The Question schema forbids extra fields including history.
2. In app/api/v1/search.py resolve the active base, then rank authorized
   published chunks for the current question. The retrieval SQL also checks
   audience and model. A previous successful call grants no future access.
3. In app/grounding.py check for incomplete questions. For a substantive
   answer, send the fixed system instructions plus one user payload with
   the current question and selected passages. GroqClient and OllamaClient
   build fresh message arrays even when using pooled connections.
4. Validate citations and recheck source visibility before returning.
   Responses carry private, no-store. Usage records retain operational
   metadata and token counts. They contain no conversation text.

## Missing context

A customer asks about refunds and then asks "How long does it take?"
Even a perfectly quoted refund policy cannot establish what "it" means.
Ask for a complete question. "How long does a refund take?" can be answered
directly when supported. A clear question with no evidence gets the normal
insufficient-information response.

Common English fragments bypass generation after retrieval. For other
ambiguous questions the generator may request clarification. Its internal
clarify signal maps to the existing insufficient status with a fixed
server-authored question and no citations. This avoids extending the public
status enum and discards any invented text from such a draft. The rules
cannot recognize every language or distinguish all possible readings.
See [the controlled replay](../experiments/005-stateless.md).

## Deliberate exclusions

The page may keep a temporary in-memory display list, cleared on reload,
sign-out or business change. Send only the new question. Do not concatenate
the transcript into it. The server cannot reliably identify pasted text.
No conversation storage, session IDs, memory, summaries, prior-response
handles or history-dependent query rewriting. Ordinary authentication
sessions and durable ingestion jobs remain separate.

Client-supplied history would add untrusted context, token cost and possible
cross-business disclosure. Server memory would also need retention, deletion,
authorization on every turn and freshness rules when documents change.
The cost of this choice is that customers sometimes repeat a subject.
Track false answers and unnecessary clarification requests with synthetic
cases. Revisit only with a new decision and measured benefit. The existing
one-request provider interfaces need no speculative changes. External
provider retention and caller logs require independent privacy review.
