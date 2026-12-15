# ADR 0007: Replaceable model providers and vector storage

## Context

Better models appear often, hardware changes, and pgvector may eventually be
outgrown.

## Decision

Confine model calls to `app/providers/` and data access to `app/repositories/`, with
small interfaces owned by this project. Write each interface when its first
implementation is built, not before. Record the model and version behind every
stored embedding.

## Alternatives considered

- **Calling Ollama and SQL directly from business logic:** least code now, expensive
  to change later.
- **A general plugin system up front:** speculative, with interfaces likely to be
  wrong.
- **A third-party abstraction library:** ties our boundaries to its design.

## Trade-offs

Thin boundaries cost a little indirection and cannot hide every difference between
models or stores. Switching an embedding model still requires re-embedding.

## Consequences

Business logic does not import provider or database client libraries. Vectors from
different embedding models are never compared.

## Implementation status

Independent RAG providers, model versioning and pgvector repositories are
implemented. Direct chat remains Ollama-specific. The API and worker still
contain workflow SQL. A second vector backend has not been implemented.
