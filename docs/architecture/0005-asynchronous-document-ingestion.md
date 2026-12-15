# ADR 0005: Asynchronous document ingestion

## Context

Extracting, chunking and embedding a document can take minutes, may fail partway
and must survive restarts.

## Decision

An upload stores the original, records a persistent job in PostgreSQL and returns.
A separate Python worker process claims and runs jobs. Steps are idempotent, with
retries, cancellation and document versioning.

## Alternatives considered

- **Processing during the request:** simple, but times out and loses work.
- **FastAPI background tasks:** in-memory, so jobs vanish on restart and share the
  API's resources.
- **Celery with Redis:** capable, but adds infrastructure not yet justified.

## Trade-offs

A database-backed queue needs claiming, retry and stale-job recovery logic of our
own, and polling adds some latency. In return there is nothing extra to run, and
job state is transactional with document state.

## Consequences

Clients observe processing status instead of waiting. The worker can be scaled
separately from the API.

## Implementation status

Implemented in app/worker.py with a PostgreSQL queue, leased claims and
fenced batches. Explicit cancellation of individual ingest jobs remains open.
