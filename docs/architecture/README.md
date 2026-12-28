# Architecture

Architecture Decision Records (ADRs) capture why the system is shaped as it is.
Each record separates the original intent from current implementation status.

| ADR | Decision | Implementation |
|---|---|---|
| [0001](0001-python-and-fastapi.md) | Python and FastAPI | Partly implemented |
| [0002](0002-supabase-postgresql-and-pgvector.md) | Supabase PostgreSQL and pgvector | Local database verified |
| [0003](0003-ollama-self-hosted-inference.md) | Ollama and self-hosted inference | Local chat implemented, amended by 0009 |
| [0004](0004-multi-tenancy-and-isolation.md) | Multi-tenancy and tenant isolation | Service tokens and RLS |
| [0005](0005-asynchronous-document-ingestion.md) | Asynchronous document ingestion | Leased batch worker |
| [0006](0006-independent-deployment.md) | Independent deployment | Partly implemented |
| [0007](0007-replaceable-models-and-vector-storage.md) | Replaceable models and vector storage | Provider selection and migration |
| [0008](0008-documents-as-source-of-truth.md) | Documents as the source of truth | Originals retained |
| [0009](0009-hosted-development.md) | Independent providers for synthetic development | Live synthetic run |
| [0010](0010-mvp.md) | MVP implementation and limitations | Local verification |

See [ADR 0010 — MVP implementation](0010-mvp.md) and [future requirements](future-requirements.md).

[0011 · Document retention and recovery](0011-retention.md) supersedes the pending erasure plan in ADR 0008.

[0012 · Persistent usage and shared limits](0012-usage.md) covers admission, cooldown and measurement.

[0013 · Stateless business questions](0013-stateless.md) defines the MVP chat boundary.

[0014 · Exact reuse behind authorization](0014-exact-cache.md) describes the optional process caches and transactional knowledge revisions.

[0015 · Private integration](0015-integration.md) defines credential boundaries and release blockers.

[0016 · Single-flight](0016-single-flight.md) covers shared work, timeouts and cancellation.

[0017 · Single intent](0017-single-intent.md) scopes clarification and related details.

[0018 · Grounding diagnostics](0018-grounding-diagnostics.md) defines tolerated formatting, refusal codes and safe qualification recovery, including quota-limited hosted diagnostics. Awaiting fresh independent review and live quality qualification.

[0019 · Development secrets](0019-development-secrets.md) covers Bitwarden injection for API, worker and synthetic QA.
