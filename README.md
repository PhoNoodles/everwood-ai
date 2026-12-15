# Everwood AI

A self-hosted, multi-tenant Retrieval-Augmented Generation (RAG) platform, in
early development.

> **Status** — FastAPI supports health checks and direct chat through Ollama.
> Chat has no authentication, document retrieval or tenant isolation yet.
> Keep it local and use synthetic inputs.

See the [learning workflow](AGENTS.md), [synthetic evaluation cases](evals/README.md)
and [hosted development plan](docs/architecture/0009-hosted-development.md).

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

### Planned (not implemented)

- Business-specific knowledge bases and strict tenant isolation
- Authentication and authorization
- Document upload, management and asynchronous processing
- Configurable embedding generation, semantic and hybrid search
- Self-hosted LLM inference with streaming responses
- Replaceable embedding and generation models
- RAG evaluation and benchmarking
- Distributed inference across several machines
- Embeddable chatbot widget

The detailed requirements are in
[docs/architecture/future-requirements.md](docs/architecture/future-requirements.md).

## Architecture

The **target** architecture is shown below. Today the API calls Ollama directly.

```mermaid
flowchart LR
    web["Your application<br/>(for example, Next.js)"] -. "authenticated HTTPS<br/>(for example, via Cloudflare Tunnel)" .-> api["Everwood AI API<br/>(FastAPI, self-hosted)"]
    api -.-> db[("Supabase<br/>PostgreSQL + pgvector")]
    api -.-> files[("Supabase Storage")]
    worker["Ingestion worker"] -.-> db
    worker -.-> files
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
| Database and vectors | Supabase PostgreSQL, pgvector | Planned |
| Document storage | Supabase Storage | Planned |
| Generation | Ollama | In use for chat |
| Hosted development | Gemini Embedding 2 and GPT-OSS 120B on Groq | Planned, synthetic data only |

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

Startup and tests need no database, model runtime, GPU or credentials.
Chat requires a reachable Ollama server and an installed model. Defaults are
`http://localhost:11434` and `qwen3.6:latest`. Inside Docker, localhost refers
to the container.

## Local development

Run these from the repository root.

### Windows (PowerShell)

```powershell
uv sync --locked
Copy-Item .env.example .env        # optional
uv run python -m app
```

In a second terminal:

```powershell
curl.exe http://127.0.0.1:8000/health/ready
```

### Linux

```bash
uv sync --locked
cp .env.example .env               # optional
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

Compose passes through the name, environment and log level only.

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

`/health/ready` returns `503` while the application is not ready. It checks no
external services, so it can succeed while Ollama is offline.

Errors have this shape. `details` is filled in for validation errors only.
Submitted values are not repeated, but field names, including unknown keys sent by
the client, are.

```json
{"error": {"code": "not_found", "message": "Not Found", "details": null}}
```

While the server runs, interactive documentation is at `/docs` and `/redoc`, and
the schema is at `/openapi.json`. The two documentation pages load their scripts
from a public CDN.

There is **no authentication**. Do not expose this service to an untrusted network.

## Quality checks

```bash
uv run pytest                  # tests
uv run ruff check .            # lint
uv run ruff format --check .   # formatting check
uv run ruff format .           # apply formatting
uv run mypy app                # type checking
docker compose build           # image build
```

Tests run in-process and need no network, credentials, Ollama or GPU. There is no
CI pipeline yet, so run these before proposing a change.

## Project structure

```
app/
  __main__.py        server entry point (python -m app)
  main.py            application factory and lifecycle
  api/
    errors.py        error format and exception handlers
    health.py        unversioned health endpoints
    v1/              versioned chat API
  providers/         Ollama generation client
  core/
    config.py        settings
    logging.py       log formatting and redaction
tests/
  unit/              configuration, logging and Ollama
  integration/       the assembled application, in-process
docs/architecture/   decision records and future requirements
evals/               synthetic cases and evaluation protocol
```

Directories for later phases are created when they have code:

| Directory | Will hold |
|---|---|
| `app/models/` | Domain models |
| `app/services/` | Business logic |
| `app/repositories/` | Data access, always tenant-scoped |
| `app/workers/` | Background document processing |
| `examples/` | Integration examples |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as described in
[SECURITY.md](SECURITY.md), not in public issues.

## License

[Apache License 2.0](LICENSE).
