# ADR 0002: Supabase PostgreSQL and pgvector as the initial data layer

## Context

The platform needs relational data (businesses, documents, jobs, conversations),
vector search and file storage, with one small team operating it.

## Decision

Use cloud-hosted Supabase: PostgreSQL for relational data, the pgvector extension
for embeddings and Supabase Storage for original documents. Use the Supabase CLI
first for database work, and justify any exception.

## Alternatives considered

- **Dedicated vector database (Qdrant, Weaviate, Milvus):** better at large scale,
  but a second system to run and to keep consistent and tenant-isolated.
- **Self-hosted PostgreSQL:** full control, but backups and upgrades become our job.
- **SQLite with a vector extension:** simple, but unsuited to concurrent
  multi-tenant use.

## Trade-offs

One database keeps vectors and their tenant ownership in the same transaction and
under the same access policies. Search performance with selective tenant filters
needs measurement as data grows. Documents and text leave the server for a hosted
service, although inference stays local. The platform depends on network access to
Supabase.

## Consequences

Retrieval must filter by tenant inside the database query, never afterwards.
Self-hosters need a PostgreSQL with pgvector; how far Supabase-specific features
may be used is to be decided when the schema is designed.

## Implementation status

Verified on local Supabase Postgres 17. Originals are staged in private bytea
rows. The worker can also archive them to a private Supabase Storage bucket.
The remote archive has mock coverage only. See ADR 0010.
