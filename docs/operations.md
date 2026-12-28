# Running the MVP

Use only synthetic, non-confidential documents, questions and business names.
All tokens are backend credentials. Do not put them in browser code, chat,
logs or shell history. Never print a resolved Compose configuration. Use
`docker compose config --quiet`. Ignore rules do not protect forced Git adds.

## First local run with Docker Desktop

Install Docker Compose, Git and uv. Work at the repo root. These commands
create a new isolated **local** Supabase Postgres 17 instance on 127.0.0.1:56592
and a named volume. They do not change a running Supabase CLI project.
Run bootstrap and initialize only once on a clean instance.

```sh
uv sync --locked
uv run python -m checks.local bootstrap
docker compose -f compose.database.yml --env-file .env.mvp-local up -d --wait
uv run python -m checks.local initialize
docker compose build api
```

The protected operator file `.env.mvp-local` holds generated database passwords
and separate service logins. `.env.mvp-keys` holds ADMIN and CUSTOMER bearer
tokens for one synthetic tenant. Both are ignored. Restrict their filesystem
ACLs to your user. Keep encrypted backups of the credentials separately.
On restart repeat the database up command. Do not reinitialize or remove the
volume. Existing projects require reviewed incremental migrations.

### Choose inference before creating a KB

For hosted development set these variables in a private `.env` alongside
EVERWOOD_GEMINI_KEY and EVERWOOD_GROQ_KEY. Do not overwrite an existing file.
Authorization to send synthetic data is explicit. Leave the flag off otherwise.

```dotenv
EVERWOOD_ENVIRONMENT=production
EVERWOOD_HOSTED_SYNTHETIC=true
EVERWOOD_EMBEDDING_PROVIDER=gemini
EVERWOOD_EMBEDDING_MODEL=gemini-embedding-2
EVERWOOD_DIMENSIONS=768
EVERWOOD_GENERATION_PROVIDER=groq
EVERWOOD_GROQ_MODEL=openai/gpt-oss-120b
EVERWOOD_EMBEDDING_RPM=8
EVERWOOD_WORKER_RPM=4
EVERWOOD_GENERATION_RPM=8
```

For a fully local alternative install Ollama with the named embedding and
generation models available. Use the following settings instead. An Ollama
instance reachable from Docker is required. Keep it private. MiniLM has a
small input window. Shorten chunks if long texts exceed it. Truncation is
disabled. The Qwen example needs substantial memory and can load slowly.

```dotenv
EVERWOOD_ENVIRONMENT=production
EVERWOOD_HOSTED_SYNTHETIC=false
EVERWOOD_EMBEDDING_PROVIDER=ollama
EVERWOOD_EMBEDDING_MODEL=all-minilm:latest
EVERWOOD_DIMENSIONS=384
EVERWOOD_GENERATION_PROVIDER=ollama
EVERWOOD_OLLAMA_MODEL=qwen3.6:latest
EVERWOOD_OLLAMA_BASE_URL=http://host.docker.internal:11434
EVERWOOD_CHUNK_CHARS=400
EVERWOOD_OVERLAP_CHARS=60
```

```sh
docker compose --env-file .env --env-file .env.mvp-local --profile rag up -d --wait
uv run python -m checks.demo
```

The demo creates a customer KB, uploads a synthetic PDF with explicit publication,
polls status, searches as a customer and prints the answer and citation.
It uses loopback port 8000. Pass `--search-only` to omit generation.
Model selections for embeddings are frozen per KB. Changing generation
configuration affects the next process startup. After edits rebuild the image.
Use `docker compose --env-file .env --env-file .env.mvp-local --profile rag stop`
to stop API and worker. Stop the database separately with the database Compose
file. No automatic application of migrations at startup.

To test restart recovery, stop the worker, run the demo with `--upload-only`,
restart the API, start the worker and run `uv run python -m checks.demo --resume UUID`
with the printed base ID. An interrupted claim becomes available after 180 s.
A failed ingestion can be submitted again after correcting its cause.
Do not reset a lease manually. For a second business use the operator-only
`uv run python -m checks.local issue --name "Second workshop"` with
EVERWOOD_OPERATOR_DSN injected securely for that process only. It creates new
keys in an ignored .env.business-* file. Revoke by setting rag.credentials.revoked
for the matching digest in a privileged, audited session. API logins cannot
mint keys. Membership binding requires an operator to set user_id on the
credential for an existing tenant_memberships entry.

## HTTP contract

Apply the bound_credentials migration before API startup. For integrations
use only the [bound question and document credentials](bookings.md).
The broader keys below are for isolated demos and trusted provisioning.

See [interactive local docs](http://127.0.0.1:8000/docs). All paths below
follow /api/v1. Use Authorization Bearer with the appropriate service token.
A customer can search the active customer KBs of one tenant. An admin can
also read internal KBs. Never use an admin token for customer traffic.

| Method and path | Who | Input and effect |
|---|---|---|
| GET /bases | Both | List accessible KBs |
| POST /bases | Admin | JSON name and audience (internal default or customer) |
| PATCH /bases/{id}?active=false | Admin | Disable retrieval and pause claims |
| POST /bases/{id}/documents?publish=true | Admin | Raw bytes, X-Filename and matching Content-Type application/pdf or text/plain. Add document=UUID to replace |
| GET /bases/{id}/documents | Admin | Versions, active pointer, attempts, state, completed and total per job |
| PATCH /bases/{id}/documents/{doc}?published=false | Admin | Unpublish or opt in to publication when ready |
| POST /bases/{id}/search | Both | JSON question, optional k 1–20, mode and rerank |
| POST /bases/{id}/chat | Both | Same input. Returns status, answer, sources with IDs, page and quote |
| PUT /bases/{id}/retrieval | Admin | Replace KB overrides. Empty object restores defaults |
| GET /metrics | Admin | Tenant queue counts and completed embeddings |
| POST /chat | Admin in database mode | Original direct Ollama route without retrieval |

Example search body:

```json
{"question":"When will I get a refund?","mode":"hybrid","k":2,"rerank":false}
```

KB options also accept candidates, rrf and min_cosine. A client can override
mode, k and rerank only. Defaults are semantic, k=4, candidates=12 and rrf=60.
Validate audience before publishing. A replacement inherits publication
intent. A duplicate of a current or processing file returns its existing IDs.
Poll until ready, failed or timed out. Scans without text require OCR outside
the MVP. Display all retrieved and generated text as untrusted plain text.

### Model switch drill

Use an admin token. Start with a synthetic KB and an installed target model.
On a local MiniLM 384 KB the following tests a second representation.

1. GET /bases/{id}/migration to record current space and IDs.
2. POST to the same path with
   `{"provider":"ollama","model":"all-minilm:latest","revision":"trial-1","dimensions":256}`.
   Save target_id. POST again with the same body to retry failed backfills.
3. Continue searching and optionally replace a file. Inspect /documents until
   active versions have matching target jobs. Compare representative offline
   results and check latency and authorization before committing the switch.
4. POST /bases/{id}/migration/switch with the JSON below, replacing both IDs.
   A 409 indicates a conflicting state, incomplete coverage or failed probe.
5. To roll back, repeat with expected set to previous_id and rollback true.
   To abandon a pending target use DELETE /bases/{id}/migration. Existing jobs
   may still incur costs. Keep previous models installed until rollback closes.

```json
{"expected":"TARGET_UUID","max_ms":15000,"probes":[{"question":"When will I get a refund?","document":"DOCUMENT_UUID","k":1}]}
```

## Verification

Run the offline pytest suite, Ruff, strict mypy and Docker build as described
in the README. For real database tests create another clean container.
The QA harness applies migrations directly in lexical order so developer data
and Supabase CLI state are untouched. This harness assumes a disposable local
database and creates fresh tenants per run. Never supply a production DSN.

```sh
uv run python -m checks.local qa
docker run -d --name everwood-qa-mvp -p 127.0.0.1:56591:5432 --env-file .env.mvp-test public.ecr.aws/supabase/postgres:17.12.0.006
docker exec everwood-qa-mvp pg_isready -h 127.0.0.1 -U postgres
# Wait for accepting connections before the next line. Initialize only once.
uv run python -m checks.setup_db
uv run pytest tests checks
```

Automated tests mock providers. [Experiments](experiments/001-baseline.md)
are separate opt-ins. Protect the QA database and the credentials generated
in .env.mvp-test. Existing QA installations can run the final command directly.

## Linux deployment preparation

1. Obtain approval and review provider region, terms, permitted audience,
   data retention, model licenses, deletion policy, budget alerts and billing
   caps. The synthetic switch cannot classify private data. Hosted production
   traffic is outside this release.
2. Use an isolated staging Supabase project on Postgres 17 with pgvector in
   extensions. Compare migration history with the Supabase CLI. Verify an
   encrypted backup and restore. Review the SQL plan with
   `supabase db push --dry-run` against the explicitly selected staging target.
   Apply only pending migrations after review. Never reset a used database.
   Existing KBs without model_id need operator assignment and reingestion
   before use. Verify role creation privileges and no inherited grants.
3. Set distinct strong passwords for everwood_api and everwood_worker
   using an operator connection and a secure password prompt. Set
   EVERWOOD_API_DSN and EVERWOOD_WORKER_DSN in a protected environment file
   outside the checkout. Use direct PostgreSQL with sslmode=verify-full and
   a mounted CA. Test provider support for startup options and session pooling.
   Use EVERWOOD_DATABASE_URL per process when running without Compose.
   Never run the API as postgres, a service role or an RLS bypass login.
4. Optionally configure a private bucket named everwood-originals. Grant only a
   dedicated worker JWT the necessary bucket permissions for upload,
   overwrite and verified removal. Set EVERWOOD_STORAGE_URL to the HTTPS project origin and
   EVERWOOD_STORAGE_KEY to a project publishable API key. Supply
   EVERWOOD_STORAGE_JWT separately as a restricted worker token. Arrange
   rotation before expiry. Test on staging before enabling. Archive
   replication is mock-tested only.
5. On Linux use Docker Engine with Compose, a non-root runtime and a private
   database route. Configure a reachable private Ollama address when using
   local models. Set EVERWOOD_ENVIRONMENT=production. Build the pinned image
   with `docker compose build api`. Validate configuration silently. Start the
   rag profile using the protected environment file. Check /health/live,
   /health/ready, tenant metrics, worker progress and a synthetic smoke case.
   Keep a previous tagged image and migration-compatible rollback plan.
6. Bind only loopback behind a trusted TLS proxy. Authenticate end users at
   the calling backend. Enforce body, header, concurrency, request duration
   and tenant quotas at the edge. Restrict docs and suppress request bodies,
   query strings and credentials in every proxy and database log. Use egress
   controls, isolate PDF parsing further and monitor worker memory and CPU.
   Alert on failed jobs, lease age, saturation, cost and error rates.
7. Readiness checks the database when configured. It cannot guarantee available
   model quota, worker progress or answer quality. Exercise recovery, account
   revocation, erasure of every replica, prompt attacks, load and backfill
   before public access. The IP guard resets on restart. Tenant and provider
   limits persist across processes in one database. Worker sublimits reserve
   foreground capacity. Review parser containment, archive inventory, provider
   quotas, retention of usage events and abuse prevention before deployment.

## Operational checks

Follow the [load and restore rehearsal](experiments/004-operations.md)
in synthetic QA. Verify migrations and direct login identities before
restarting. For API requests correlate X-Request-ID with the JSON request
event. Aggregate elapsed_ms and status by route name. The refusal field
holds a [fixed reason code](architecture/0018-grounding-diagnostics.md) or null. Never use request IDs
as metric labels. Limit access to logs, set rotation and suppress raw paths
at the proxy and ASGI server. Review the [Bookings contract](bookings.md)
before exposing any route to a calling backend.

## Withdrawal and erasure

Apply the [retention migration and inventory procedure](architecture/0011-retention.md)
before restarting API and worker. DELETE /api/v1/bases/{base}/documents/{doc}
withdraws immediately. Append /restore with POST before 30 days to recover
unpublished, or /history with GET for the admin audit. Verify a private
Storage worker can remove only the expected objects. Monitor overdue rows
and deferred sweeps. Retention also applies to restored backups before reuse.

## Usage and load shedding

Apply the usage migration to the shared database before upgrading both
processes. See [the limits and operator SQL](architecture/0012-usage.md).
Provider defaults are engineering settings, not verified account entitlements.
Use direct logins as documented. Session identity distinguishes workers.
Monitor expired reservations and delayed ingestion alongside provider invoices.

## Exact cache experiment

EVERWOOD_SINGLE_FLIGHT defaults to false and can be used independently of
the cache. EVERWOOD_CHAT_DEADLINE_SECONDS defaults to 50 (up to 180).
Budget additional time for cleanup. Keep the caller and proxy deadlines
longer than the service budget. Check 429, 503 and 504 rates alongside
usage counts. Use [ADR 0016](architecture/0016-single-flight.md) to review
failure handling. Booking functionality must stay independent of AI health.

Apply 20261216001000_knowledge_revision.sql after the usage migration
before upgrading API or worker, even with caching off. Verify the revision
column and triggers in staging. Older images can run with the additive
schema during rollback. Avoid mixing old and new behavior during evaluation.

| Variable | Default | Setting |
|---|---|---|
| EVERWOOD_EARLY_CLARIFICATION | false | Check deterministic chat fragments after base resolution |
| EVERWOOD_CACHE_MODE | off | off, embedding, retrieval or answer |
| EVERWOOD_CACHE_TTL_SECONDS | 60 | 1–300, fixed lifetime from insertion |
| EVERWOOD_CACHE_ENTRIES | 128 | 1–4096 entries per API process |
| EVERWOOD_CACHE_BYTES | 1048576 | 1024–67108864 serialized bytes per process |
| EVERWOOD_GENERATION_REVISION | alias-1 | Change with generator releases |

Use synthetic fixtures. Recreate API processes after configuration changes.
Restart all replicas to clear caches before restore, emergency erasure or
out-of-band repairs. Budget additional memory for Python, timers and
in-flight requests. Check provider identities after model changes. Follow
[ADR 0014](architecture/0014-exact-cache.md) for the privacy boundary and
[study 007](experiments/007-cache.md) for the local experiment.

## Ubuntu development with Bitwarden

Run these commands at the repository root with Bash, uv and the Bitwarden
Secrets Manager CLI (`bws` with [run support](https://bitwarden.com/help/secrets-manager-cli/)).
Use a trusted checkout and shell. Prepare the environment before injecting secrets.

```bash
uv sync --locked
scripts/dev-start.sh help
scripts/dev-start.sh verify
scripts/dev-start.sh api
```

Start `scripts/dev-start.sh worker` in a second terminal with the same provider
settings. Help needs no token. Verification retrieves the development project
and checks that both DSNs are nonblank. It starts no application and makes no
database or inference requests. It cannot validate database identities or models.

Keep application secrets in Bitwarden. Use the exact uppercase names below.
The launcher clears inherited credentials it manages, including mixed-case
spellings, and filters the injected credentials again before starting Python.
Only the API needs `EVERWOOD_GROQ_KEY`. Only the worker needs
`EVERWOOD_STORAGE_KEY` and `EVERWOOD_STORAGE_JWT`. Both use
`EVERWOOD_GEMINI_KEY` when embedding with Gemini.

Pydantic matches setting names without regard to case. Process values take
precedence, but a repository-root `.env` can still supply missing settings,
including credentials deliberately removed from a role's environment.
Keep this checkout free of `.env` files when using the launcher. Supply
non-secret settings through the shell. The launcher never writes a dotenv file.

Use the read-only machine account for `everwood-ai-dev`
(`1c321cf6-375d-47ee-a6bb-b52300788b3b`). Keep its single-line token at
`~/.config/bws/everwood-ai-dev.token` in a private directory. The launcher
requires a regular file owned by your effective user, mode 400 or 600, with
no symlink at the final path. Keep the token out of command arguments and logs.

| Mode | Required project key | Expected PostgreSQL login |
|---|---|---|
| api | `EVERWOOD_API_DSN` | `everwood_api` |
| worker | `EVERWOOD_WORKER_DSN` | `everwood_worker` |

Use DSNs reachable from the Ubuntu host. For the local sandbox that normally
means loopback port 56592. Each process receives its own `EVERWOOD_DATABASE_URL`.
Start with a migrated development database. Provisioning, demo and QA helpers
still have their own file requirements. This launcher does not run them.

Set non-secret options in each terminal before launch. For local Ollama with
both models installed on the host, one example is

```bash
export EVERWOOD_ENVIRONMENT=production
export EVERWOOD_EMBEDDING_PROVIDER=ollama EVERWOOD_EMBEDDING_MODEL=all-minilm:latest
export EVERWOOD_DIMENSIONS=384 EVERWOOD_GENERATION_PROVIDER=ollama
export EVERWOOD_CHUNK_CHARS=400 EVERWOOD_OVERLAP_CHARS=60
```

Here production mode limits exception details on the development host. For
hosted development use the hosted settings above instead, including explicit
`EVERWOOD_HOSTED_SYNTHETIC=true`. Store `EVERWOOD_GEMINI_KEY` for embedding and
`EVERWOOD_GROQ_KEY` for generation in the project. Use synthetic content only.
Optional worker archiving requires all three `EVERWOOD_STORAGE_*` settings.

The launcher suppresses raw CLI diagnostics and restores application output.
Check the CLI installation, account access and token permissions if injection
fails. Never dump the environment for debugging. Restart both processes after
rotation. See [ADR 0019](architecture/0019-development-secrets.md) for limits.

### Synthetic QA through Bitwarden

Use `scripts/dev-start.sh verify-hosted` to check both key names without
starting inference. The shell does not inherit credentials from a completed
launcher. The evaluation must run as its child. With verified available quota,
initialized isolated .env.mvp-test roles and no .env file, set
`QA_GEMINI_CALLS` and `QA_GROQ_CALLS` to the verified positive free request
allowances for this batch in the environment. Include setup calls. Run
`EVERWOOD_HOSTED_SYNTHETIC=true QA_TAG=run01 scripts/dev-start.sh independent`
or select `intent`. Use unique tags for new runs. After checking the reset
and assigning fresh budgets, set `QA_RESUME=true` and reuse the same tag
and configuration. Do not resume uncertain generations or completed runs.
Keep reports local. Follow the
[staging gates](staging.md) for review and billing.
