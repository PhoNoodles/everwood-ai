# ADR 0001: Python and FastAPI as the backend framework

## Context

The service will extract documents, generate embeddings, retrieve context and
stream model output. It is mostly I/O-bound and needs a documented HTTP API that
another backend can call.

## Decision

Use Python 3.14 with FastAPI, Pydantic and Uvicorn. Implement the core RAG
components in this repository instead of adopting a RAG framework.

## Alternatives considered

- **TypeScript (inside a web application's backend, such as Next.js):** one
  language, but a weaker document and ML ecosystem, and it would couple the AI
  service to that application.
- **Django:** mature, but its ORM, admin and templating are not needed.
- **Go or Rust:** efficient, but slower to iterate with and thinner in ML tooling.
- **LangChain or LlamaIndex:** faster first demo, but hides behaviour that should
  stay understandable and adds a large, fast-changing dependency surface.

## Trade-offs

Async I/O and type-driven validation come cheaply. CPU-bound work, such as text
extraction, must be kept off the event loop. Building RAG components ourselves
costs more effort up front.

## Consequences

Code is type-annotated and checked with mypy in strict mode. Heavy processing
belongs in a separate worker (see [ADR 0005](0005-asynchronous-document-ingestion.md)).

## Implementation status

Implemented: application factory, health endpoints, configuration, logging and
error handling, versioned RAG routes and a separate Python worker.
