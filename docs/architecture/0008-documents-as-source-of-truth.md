# ADR 0008: Original documents are the source of truth

## Context

Extraction methods, chunking strategies and embedding models will all change.

## Decision

Keep every uploaded original. Treat extracted text, chunks and embeddings as derived
data that can be rebuilt from the originals, and record which versions of the
pipeline and model produced them.

## Alternatives considered

- **Keeping only chunks and vectors:** less storage, but improvements would require
  customers to upload again.
- **Treating the vector index as authoritative:** makes migration and recovery
  fragile.

## Trade-offs

Higher storage use, and sensitive originals must be protected for as long as they
are kept.

## Consequences

Backups prioritise originals and metadata. Re-processing must be safe to repeat.
Deleting a document must delete the original and everything derived from it.

## Implementation status

Versioned originals, pipeline settings and derived embeddings are stored.
Unpublishing preserves data. See [ADR 0011](0011-retention.md) for withdrawal and erasure.
