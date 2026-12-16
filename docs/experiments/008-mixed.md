# 008 · Does sharing inference help during ingestion?

Run `uv run python -m checks.mixed` only on the isolated synthetic QA
database. Two tenants have distinct prices for an identical pickup question.
Each round starts two requests per tenant concurrently. A third tenant adds
a document every second round. Use real FastAPI and PostgreSQL, a fresh
worker connection pool per background job, artificial embeddings and mock
Ollama generation with 450 ms sleep. Completed caches stay off.

An initial round every second hit the tenant limit of 120 inference
requests per minute. Without sharing, two queries per second require
four model calls per second per tenant. The quota worked. Keep the limit
unchanged and issue one round every 2.2 seconds for both measured arms.
Each runs 40 rounds in 88 seconds. API ingress RPM is set to 600 in the
test fixture. Tenant and provider reservations remain active.

| Mode | Correct cited replies | Published | Query embeds | Generations | Joined | p50 / p95 ms | Python CPU s |
|---|---:|---:|---:|---:|---:|---:|---:|
| Off | 160/160 | 20/20 | 160 | 160 | 0 | 649.14 / 679.40 | 2.08 |
| On | 160/160 | 20/20 | 80 | 80 | 80 | 656.81 / 764.19 | 2.05 |

Throughput was paced at 1.82 questions/s and 0.23 publications/s per arm.
The query counts exclude ingestion. The check requires the expected price
and a nonempty source list. No tenant price was swapped. Provider requests
halved while p95 increased. Fixed mock latency does not model GPU queuing.
Some independent QA and evaluation activity overlapped the second arm.
This is a correctness and call-count comparison, not a capacity estimate
or evidence of a causal latency regression. Keep sharing off by default.

checks/test_flights.py synchronizes events during four-way bursts. Each
burst recorded four API admissions and one generation. Provider failure
propagated as 503, withdrawal withheld all answers, and a new revision
avoided an older in-flight answer. A deadline produced 504 and the next
question succeeded. tests/unit/test_flights.py exercises shielding,
capacity, shared failure and final cancellation. A first cancellation
test caught a completed task still in the shutdown registry. Explicitly
clear the registry after draining.

Next compare fixed concurrency without pacing, distinct-question traffic
and provider queue times on isolated hardware. At what point would rising
queue time offset the benefit of joining a slow request?
