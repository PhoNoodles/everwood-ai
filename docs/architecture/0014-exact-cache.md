# ADR 0014 · Exact reuse behind authorization

Experimental, off by default. The [stateless decision](0013-stateless.md)
still applies. No transcript, related-query matching, conversation identifiers
or rewriting. Compare one artifact at a time. These paths reuse the existing
providers and PostgreSQL authority. No new service or dependency.

## Why a revision?

An answer cites the current five-day refund document. A second document
publishes an exception for weekend purchases. Every old citation is still
visible, yet the best answer may have changed. Checking citations alone
misses that change. A TTL alone would serve withdrawn information until
expiry. A flush sent only to the writing process would miss other replicas.

The knowledge_revision migration advances a per-base bigint in the same
PostgreSQL transaction as the change. KB activation, audience, tenant,
active model and retrieval settings advance it. Document triggers cover
publication, replacement, withdrawal, moves and removal of visible documents.
Changing active-version readiness or filename also invalidates. Unpublished
ingestion and shadow backfill can proceed without disturbing the active
revision. Switching or rolling back a model always advances it. Row updates
serialize changes and a rollback undoes the increment. The triggers operate
with fixed search paths and give the worker no general KB update privilege.

This assumes the existing immutable version pipeline. Editing stored vectors,
chunks or model specifications out of band is unsupported. Stop the API and
clear every process before a restore or manual repair. A KB-wide counter
trades unnecessary misses on unrelated edits for simple, safe invalidation.
Monitor KB write contention before considering finer revisions.

## Request lifecycle

```mermaid
flowchart TD
 A[Authenticate and charge API quota] --> B[Resolve active base with RLS]
 B --> C{Early clarification enabled and matched?}
 C -->|yes| D[Ask for a complete question]
 C -->|no| E[Derive exact key in chosen mode]
 E --> F{Cached answer?}
 F -->|yes| G[Check revision, active model and all context IDs]
 F -->|no| H[Rank or reload authorized hits]
 H --> I[Check visibility before generation]
 I --> J[Ground and validate quotes]
 J --> G
 G -->|current| K[Return result and admit eligible fills]
 G -->|changed| L[Withhold result]
```

Every request passes ordinary API limits and credentials. Cache hits incur
no inference charge for a skipped call. app/cache.py computes a keyed
SHA-256 digest with a new random secret per lifespan. Key inputs include
artifact type, tenant, base, audience, current admin scope, credential
digest, exact validated question, active model ID and full embedding space
including dimensions, revision and formatting. No lowercasing or fuzzy match.
Pydantic trims outer whitespace as before.

| Mode | Additional dependencies | Stored value | What still runs |
|---|---|---|---|
| off | None | Nothing | Full pipeline |
| embedding | None | Query vector | Current SQL ranking and generation |
| retrieval | KB revision and effective Options including mode, k, candidates, RRF, rerank and floor | Ordered chunk UUIDs and scores | Authorized source reload and generation |
| answer | Retrieval dependencies, grounding instructions, generator provider, models, revision and decoding settings | Validated full answer with citations and every context chunk ID | Live SQL authorization and visibility check |

Query vectors have no document dependency. They survive publication or a
return to the identical embedding space without reusing old retrieval.
Custom rerankers bypass ranked reuse. Keyword search does not embed.
Grounded answers are eligible only for answered responses with sources.
Partial, insufficient and error responses never enter the answer cache.
The legacy direct route, migration probes and workers bypass all caches.

app/repositories/retrieval.py checks scope, active model, revision and all
original IDs in one SQL snapshot. It applies the same publication and RLS
conditions used for ranking. Cache hits fail closed if the check fails.
The original key stays fixed during inference. A changed corpus causes an
abstention or empty search. Even a commit immediately after the last check
leaves any subsequent fill under the old revision. Another request resolves
the new revision before lookup. The snapshot defines the visibility boundary.
A later change cannot recall delivered bytes or context already sent to a
provider. Concurrent misses may duplicate work. No locks span inference.

## Lifecycle and privacy

Each API process owns an LRU with entry and serialized byte limits. Oversize
values are skipped. Monotonic expiry is checked on read and timers remove
idle entries. Hits never renew TTL. Shutdown clears timers and entries.
Withdrawal makes old entries unreachable across replicas at commit. Stale
bytes may remain in process memory until eviction or expiry (at most five
minutes of eligibility, with cleanup subject to event loop scheduling).
This is much shorter than the 30-day recovery window. No cache is written to
PostgreSQL, disk or backups. Restrict swap and crash dumps. This is not
secure memory wiping. For immediate physical removal restart every API
process and reconcile external copies separately.

Keys contain no readable request text. Embeddings are sensitive and answers
can contain quoted source text or model echoes. A service credential can
represent multiple customers. Keep answer caching disabled for personalized,
private or account-specific traffic. Exact reuse can repeat a wrong answer.
Do not expose process counters as tenant metrics. Code and endpoint changes
start a new empty lifespan. Pin model versions, rotate revision settings
and restart replicas when provider aliases change.

The [measurements](../experiments/007-cache.md) do not establish production
hit rates. A shared store would add network traffic, sensitive retained data
and an additional erasure boundary. Reconsider only after measuring misses
from replica fragmentation, with a separate architecture review.
