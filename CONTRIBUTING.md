# Contributing to Everwood AI

The project is at an early stage. For anything larger than a small fix, open an
issue first so the approach can be agreed.

## Setup

```bash
uv sync --locked
```

See the [README](README.md) for running the service.

## Before proposing a change

All of these must pass. They are run locally; there is no CI yet.

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy app
docker compose build
```

## Guidelines

- Keep changes focused. One concern per pull request.
- Keep HTTP handling, business logic, infrastructure and data access separate.
- Annotate types. mypy runs in strict mode.
- Prefer composition to inheritance, and inject dependencies where it helps testing.
- Add an abstraction when there is a real second use for it, not in anticipation.
- Add tests for new behaviour. Tests must be deterministic and must not call
  external services.
- Update documentation in the same change. Do not describe planned features as
  implemented.
- Keep the generic engine free of logic specific to any one business.
- Record significant design decisions as an ADR in
  [docs/architecture](docs/architecture/README.md).

## Dependencies

- Add runtime dependencies with `uv add`, development ones with `uv add --dev`,
  and commit `uv.lock` with `pyproject.toml`.
- Explain why a new dependency is needed.
- Check that its license is compatible with Apache 2.0.
- Check for known vulnerabilities after changing dependencies:

  ```bash
  uv export --locked --all-groups --no-emit-project -o requirements-audit.txt
  uvx pip-audit -r requirements-audit.txt --require-hashes --disable-pip
  ```

  Delete the exported file afterwards. The Docker base images and the uv build tool
  are not covered by this command; review them when updating their digests.
- Redis, Kubernetes, LangChain, LlamaIndex, Celery and dedicated vector databases
  are deliberately not used at this stage.

## Never commit

Credentials, connection strings, `.env` files, keys or certificates, customer
documents, business data, database exports or model weights. Use synthetic data in
tests and examples. If a secret is committed, revoke it; deleting the commit is
not enough.

## Database work (future)

Use the Supabase CLI first, and explain any exception. Never develop or test
against a production database.

## License

Unless you state otherwise, contributions you submit are licensed under the
[Apache License 2.0](LICENSE), as described in section 5 of the license.
