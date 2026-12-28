# Staging readiness, 2026-12-28

**Hold for independent review and live evaluation.** No customer data,
production deployment or Bookings product changes. The local starting point
was 921303d707b15e737ab36ec10b88fbfc41246d07 (464 offline tests), four commits
ahead of 5653355. Main was dc2d893. The freeze now points at 3c273e9.
This replaces 032240d after changes to the harness. Application code,
including both grounding and retrieval, is identical between candidates.
Dataset fingerprints and the [rubric](../evals/qualification.md) are unchanged.

## Local evidence

A fresh loopback-only Supabase Postgres 17.12.0.012 Docker container ran
the migrations and the API and worker role tests. Used the cached Supabase
image because the Supabase CLI was unavailable. Run the
[verification steps](operations.md#verification) in a separate QA environment.

- 512 offline tests, 87 checks under checks/, four Node contract tests,
  Ruff lint and format, mypy and Docker Compose build passed.
- An upload queued before restarting the database survived. A fresh worker
  recovered an expired lease, rejected a stale worker and published the
  document. A fresh API returned the expected cited answer.
- The [adapter check](bookings.md#staging-contract-check) passed. The database
  checks include direct RLS denial, revoked and mismatched credentials,
  cross-tenant chat, prompt injection, publication races, provider throttling,
  lost replies and invalidation across replicas.

Local wall times in milliseconds include SQL and application overhead.
Provider responses were scripted. Other QA work overlapped the benchmarks.

| Workload | Requests | p50 | p95 | Generations |
|---|---:|---:|---:|---:|
| Keyword search, 8 concurrent | 24 | 208.39 | 298.37 | 0 |
| Exact repeats, cache off | 12 | 327.93 | 358.20 | 12 |
| Exact repeats, answer cache including cold request | 12 | 106.55 | 358.21 | 1 |
| Mixed, single-flight off | 160 | 796.22 | 900.60 | 160 |
| Mixed, single-flight on | 160 | 781.00 | 860.40 | 80 |

Exact repeats used checks.test_cache.replica with 50 ms generation delay.
Run checks.load and checks.mixed as Python modules. Each mixed arm used
450 ms generation delay, verified tenant-specific answers and published
20 documents. Single-flight joined 80 calls. Keep defaults unchanged until
hosted quality and staging capacity are measured.

A separate retrieval-only check used the QA API with keyword search at k=2,
synthetic text uploads, checks.quality.load and coverage. Complete labelled
evidence was present for 16/16 independent and 22/24 intent cases (15 single,
seven distributed, two misses). Excluded 14 cases without evidence labels.
These results do not measure hosted semantic retrieval or generated answers.

## Why two keyword cases missed

Zero-based intent cases 16 and 24 ask about “pick up”. The required
bakery2 text uses “pickup”. PostgreSQL English full-text search drops
“up” and keeps “pick” distinct from “pickup”. The delivery document
matches “order”. Increasing k from two to three still missed bakery2
through the API because the keyword filter had already excluded it.

In an isolated SQL replay on the two regression sets, adding “pickup”
to the OR query recovered case 24. In case 16 all three documents tied
at 0.1 and the pickup text ranked third by body. Adding 0.1 to the score
of a matching compound when the question contained “pick up” recovered
both, giving 40/40 labelled cases in this exploratory replay. This rule
was selected after inspecting the failures. It needs new examples before
adoption. Case 16 also triggers multiple-question clarification when
screened. No candidate code, frozen inputs or grades changed.

## Hosted procedure

Bitwarden verification and both authenticated model metadata requests
succeeded. The launcher previously existed only on the development branch,
and its verify command checked DSNs alone. The metadata responses did
not establish free quota, billing status or remaining account allowance.
See [QA launch instructions](operations.md#synthetic-qa-through-bitwarden).

1. Verify the independent review and prior blind-set exposure history before
   using blind questions. Run `uv run python -m checks.quality check`.
   Follow the [qualification rules](../evals/qualification.md) for a new
   blind set if a model has already seen it.
2. Use a fresh isolated QA database. Run `scripts/dev-start.sh verify-hosted`.
   Spending authorization is $0. Verify the free tier for the exact accounts,
   model access and remaining request and token quotas before any inference.
   Check the [Google dashboard](https://aistudio.google.com/rate-limit)
   and [Groq organization limits](https://console.groq.com/settings/organization/limits).
   Include warm-up, document batches, search and chat in each allowance.
   Export QA_GEMINI_CALLS and QA_GROQ_CALLS using the verified free budgets.
   Set EVERWOOD_EMBEDDING_RPM and
   EVERWOOD_GENERATION_RPM within account limits. RPM does not cap spend.
3. Within authorized quota, start with
   `EVERWOOD_HOSTED_SYNTHETIC=true QA_TAG=hosted01 scripts/dev-start.sh independent`.
   Inspect failures before proceeding. Stop for review on uncertain execution.
   Keep reports private. Each chat_metrics entry separates gate_ns from
   http_ns (including network). Groq prompt_time_ns, completion_time_ns,
   queue_time_ns and input/output token counts are reported when available.
   Batch counters include setup and search. Each token field has a sample
   count. Missing fields cannot establish zero cost or time. A checkpoint
   covers completed cases. Failed setup or an interrupted call can consume
   quota beyond recorded usage. Confirm remaining capacity again after
   resets, then resume with QA_RESUME=true and the original tag. A pending
   case blocks resume, even after a reset.
4. Follow the grading workflow in [study 011](experiments/011-false-refusals.md).
   Hosted aliases lack immutable model digests. They cannot satisfy the
   existing overall pass condition. Preserve the blind set for an eligible
   run. No hosted accuracy, citation grades, refusal rates, unsupported
   answer rates, token totals or latency claims are available.

## Deployment gate

The [loopback TLS rehearsal](bookings.md#private-https-rehearsal) passed
with two tenants, six cross-tenant denials and a separate revoked-key
denial on chat. Revoked document access also returned 403. Both tenants
recovered after a simulated provider outage and the first tenant accepted
rotated credentials. Actual private routing, widget
authentication and trust from the deployed Bookings runtime remain open.

Follow [Linux preparation](operations.md#linux-deployment-preparation).
Verify private TLS from the Bookings runtime, role-separated credentials,
readiness, worker heartbeat, monitored restore and rollback before enabling
any synthetic binding. Exercise the [Bookings contract](bookings.md) with
two tenants. Confirm withdrawal takes effect on warm replicas, revoke each
key, verify 403 and test timeouts with booking still available. Roll back by
disabling the mapping and revoking its keys, then restore the last verified
compatible API and worker images. Record evidence against the
[release blockers](architecture/0015-integration.md#release-blockers).
