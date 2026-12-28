# Everwood AI

A self-hosted, multi-tenant Retrieval-Augmented Generation (RAG) platform, in
early development.

> **Local RAG MVP** — Synthetic use only. Run the
> [local walkthrough](docs/operations.md) to upload a PDF, watch a worker,
> retrieve sources and test a model switch. Production deployment requires review.

Start with the [learning guide](docs/learning.md), [progress tracker](docs/progress.md),
[experiment index](docs/experiments/README.md)
and [provider decision](docs/architecture/0009-hosted-development.md).

See [staging evidence and remaining gates](docs/staging.md) and [Bitwarden QA and batch limits](docs/operations.md#synthetic-qa-through-bitwarden).

## Vision

Businesses upload their own documents and deploy chatbots that answer customer
questions from that knowledge base, on infrastructure they control. The service is
designed to be deployed on its own and called by any application over HTTP. For
example, a Next.js backend could call it through Cloudflare Tunnel; neither is
required.

## Implementation status

### Implemented

- FastAPI application factory with startup and shutdown handling
- `GET /health/live` and `GET /health/ready`
- Non-streaming `POST /api/v1/chat` through Ollama
- Environment-based configuration, validated at startup
- JSON logging with client addresses and query strings removed from access logs
- One error format for all API errors
- Generated OpenAPI documentation
- Dockerfile and Docker Compose for local use
- Tests, linting, formatting and type checking, run locally

- Tenant-bound service keys, restricted roles and row-level security
- [Separate KB-bound question and document service keys](docs/bookings.md) with a tested server reference. Apply the bound_credentials migration before upgrading.
- [Optional concurrent request sharing](docs/architecture/0016-single-flight.md) and [mixed-load results](docs/experiments/008-mixed.md)
- [Four-business regression study and exact vector sanity check](docs/experiments/009-independent.md)
- [Persistent usage reporting and shared tenant limits](docs/architecture/0012-usage.md)
- [Local load and restore results](docs/experiments/004-operations.md) and [Bookings backend contract](docs/bookings.md)
- PDF and UTF-8 versions, PostgreSQL jobs and resumable backfills
- Exact cosine, full-text search, hybrid RRF and optional lexical reranking with [controlled comparisons](docs/experiments/003-retrieval.md)
- [Stateless business Q&A](docs/architecture/0013-stateless.md) with citations, partial answers, clarification and abstention
- [One standalone question at a time](docs/architecture/0017-single-intent.md) with [separate clarification and answer scores](docs/experiments/010-intent.md)
- [Format-tolerant citations, refusal codes and qualification checks](docs/architecture/0018-grounding-diagnostics.md), awaiting fresh independent review and [live quality qualification](docs/experiments/011-false-refusals.md). See [known limitations](docs/grounding-limitations.md)
- [Repeated question and early clarification measurements](docs/experiments/006-repeated.md)
- [Opt-in exact caches](docs/architecture/0014-exact-cache.md) and [local cache comparison](docs/experiments/007-cache.md). Apply the knowledge revision migration before upgrading, even with caching off.
- Independent providers with model cutover and rollback

### Planned

- Self-hosted LLM inference with streaming responses
- End-user authentication and billing
- Distributed inference across several machines
- Embeddable chatbot widget

The detailed requirements are in
[docs/architecture/future-requirements.md](docs/architecture/future-requirements.md).

## Architecture

The API and worker share durable state. External inference is opt-in.

```mermaid
flowchart LR
    web["Your application<br/>(for example, Next.js)"] -. "authenticated HTTPS<br/>(for example, via Cloudflare Tunnel)" .-> api["Everwood AI API<br/>(FastAPI, self-hosted)"]
    api -.-> db[("Supabase<br/>PostgreSQL + pgvector")]
    worker["Ingestion worker"] -.-> db
    worker -.-> files[("Optional private Supabase Storage archive")]
    worker -.-> embeddings["Embedding provider"]
    api -.-> embeddings
    api -.-> generation["Generation provider"]
```

Design decisions and their trade-offs are recorded in
[docs/architecture](docs/architecture/README.md).

## Technology stack

| Component | Technology | Status |
|---|---|---|
| Language | Python 3.14 | In use |
| API | FastAPI, Uvicorn | In use |
| Validation and settings | Pydantic, pydantic-settings | In use |
| Packages | uv | In use |
| Quality | pytest, Ruff, mypy | In use |
| Containers | Docker, Docker Compose | In use |
| Database and vectors | Supabase PostgreSQL, pgvector | Verified locally |
| Document storage | Private Postgres originals and optional Storage replica | Archive tested with mocks |
| Generation | Ollama | In use for chat |
| Hosted development | Gemini Embedding 2 and GPT-OSS 120B on Groq | Synthetic smoke verified |

**Why Python 3.14:** it has had a year of patch releases, receives security fixes
until 2030, and the dependencies here support it. 3.15 was newly released when the
project started. The version is set in `.python-version`, `pyproject.toml` and the
`Dockerfile`.

## Prerequisites

- Git
- [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.4 or newer,
  because earlier releases have published security advisories (it can install
  Python 3.14 for you)
- Optional: Docker with the Compose plugin (Docker Desktop on Windows)

The health-only startup and offline tests need no database, GPU or keys.
Direct chat requires a reachable Ollama server and an installed model. Defaults are
`http://localhost:11434` and `qwen3.6:latest`. Inside Docker, localhost refers
to the container.

## Standalone API without retrieval

Run these from the repository root.

### Windows (PowerShell)

```powershell
uv sync --locked
if (!(Test-Path .env)) { Copy-Item .env.example .env }
uv run python -m app
```

In a second terminal:

```powershell
curl.exe http://127.0.0.1:8000/health/ready
```

### Linux

```bash
uv sync --locked
test -f .env || cp .env.example .env
uv run python -m app
```

In a second terminal:

```bash
curl http://127.0.0.1:8000/health/ready
```

### Auto-reload

Either platform. This command takes its address from Uvicorn options (`--host`,
`--port`), not from `EVERWOOD_HOST` and `EVERWOOD_PORT`.

```bash
uv run uvicorn app.main:create_app --factory --reload
```

## Docker

```bash
docker compose up --build --detach --wait
curl http://127.0.0.1:8000/health/ready      # curl.exe in PowerShell
docker compose logs api
docker compose down
```

The image runs as an unprivileged user. Compose also publishes the port on
`127.0.0.1` only, makes the filesystem read-only and drops all Linux capabilities.

The image defaults to the `production` environment, but **Compose overrides it to
`development`** unless `EVERWOOD_ENVIRONMENT` is set, so error logs then include
exception messages. The Compose file is for local use, not production deployment.

Base images are pinned by digest for `linux/amd64` and `linux/arm64`. Pinned images
do not pick up security fixes on their own; update the digests in the `Dockerfile`
regularly.

## Configuration

Settings come from environment variables, then from `.env` in the working
directory, then from defaults. Invalid values stop the application at startup with
the name of each bad variable. Unrecognised variables are ignored, so check
spelling.

| Variable | Default | Description |
|---|---|---|
| `EVERWOOD_APP_NAME` | `Everwood AI` | Name shown in the API documentation |
| `EVERWOOD_APP_VERSION` | package version | Version shown in the API documentation |
| `EVERWOOD_ENVIRONMENT` | `development` | `development`, `test` or `production` |
| `EVERWOOD_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `EVERWOOD_HOST` | `127.0.0.1` | Listen address for `python -m app` |
| `EVERWOOD_PORT` | `8000` | Listen port for `python -m app` |
| `EVERWOOD_PUBLISHED_PORT` | `8000` | Docker Compose only: port on your machine |

See [.env.example](.env.example) and [operations](docs/operations.md) for model
settings and the two distinct Compose logins.

### Logging

Server logs are JSON lines on stdout with `timestamp`, `level`, `logger`, `message`
and, for errors, `exception`. A failure before logging starts is printed as plain
text on stderr.

In `production`, exception messages are left out and only exception types and code
locations are logged, because messages often quote configuration, connection details
or the data being processed. This also applies to startup and shutdown failures.
Configuration errors name the variable and never its value, in every environment.

In `production` the same applies to uncaught exceptions in threads and to Python
warnings, and any other handler on the root logger is removed.

This does not make arbitrary log calls safe: never format credentials, customer
data, document contents or exception text into a log message yourself. It also
cannot cover handlers that a library attaches to its own logger, text written
directly to stdout or stderr, or failures while modules are first imported.

FastAPI's built-in OpenTelemetry instrumentation is switched off.

## API

| Method and path | Success | Meaning |
|---|---|---|
| `GET /health/live` | `200 {"status":"alive"}` | The process is running |
| `GET /health/ready` | `200 {"status":"ready"}` | Startup has completed |
| `POST /api/v1/chat` | `200 {"response_message":"..."}` | Send `{"request_message":"Hello"}` to Ollama |

`/health/ready` checks startup and the database if configured. It does not
probe inference services. [RAG routes and scopes](docs/operations.md) use
`/api/v1/bases`. Direct chat requires admin access in RAG or production mode.

Errors have this shape. `details` is filled in for validation errors only.
Submitted values are not repeated, but field names, including unknown keys sent by
the client, are.

```json
{"error": {"code": "not_found", "message": "Not Found", "details": null}}
```

While the server runs, interactive documentation is at `/docs` and `/redoc`, and
the schema is at `/openapi.json`. The two documentation pages load their scripts
from a public CDN.

Keep the service private. Never ship service tokens to a browser.

## Quality checks

```bash
uv run pytest                  # tests
uv run ruff check .            # lint
uv run ruff format --check .   # formatting check
uv run ruff format .           # apply formatting
uv run mypy app                # type checking
docker compose build           # image build
```

The default suite runs offline. Also run the [database checks](docs/operations.md)
against a disposable local instance before merging changes. No CI is configured.

## Project structure

```
app/
  __main__.py        server entry point (python -m app)
  main.py            application factory and lifecycle
  api/
    errors.py        error format and exception handlers
    health.py        unversioned health endpoints
    v1/              KBs, versions, search, chat, metrics and migration
  providers/         Ollama, Gemini and Groq adapters
  repositories/      restricted transactions and scoped retrieval
  worker.py          durable queue consumer
  ingestion.py       extraction and chunking
  ranking.py         retrieval orchestration and scoring
  grounding.py       answer and citation validation
  core/
    config.py        settings
    logging.py       log formatting and redaction
tests/
  unit/              configuration, logging and Ollama
  integration/       the assembled application, in-process
docs/architecture/   decision records and future requirements
evals/               synthetic cases and evaluation protocol
checks/              opt-in database checks, demo and experiments
supabase/migrations/ original schema and additive RAG migrations
```

Directories for later phases are created when they have code:

| Directory | Will hold |
|---|---|
| `app/models/` | Domain models |
| `app/services/` | Business logic |
| `examples/` | Integration examples |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as described in
[SECURITY.md](SECURITY.md), not in public issues.

## License

[Apache License 2.0](LICENSE).
