# ADR 0012 · Durable usage and admission

Owner decision: measure usage and enforce request quotas first. Monetary
caps, estimates, budget reservations and price schedules remain separate.
Process-local counters reset and multiply across replicas. A Redis counter
would require another failure domain and reconciliation with PostgreSQL.
Use the existing database as the common clock and serialization point.

```mermaid
sequenceDiagram
 participant A as API or worker
 participant D as PostgreSQL
 participant P as Provider
 A->>D: Reserve API operation or worker step
 A->>D: Lock provider then tenant and reserve attempt
 D-->>A: Commit ticket or deny with retry delay
 A->>P: Call outside transaction
 P-->>A: Response or quota error
 A->>D: Finish ticket with measured counts and optional cooldown
 A->>D: Finish parent operation
```

The dependency in knowledge.py binds a task-local Scope after authorization.
Worker.step derives the tenant from the claimed version. Standalone provider
tests and prefetch outside the service have no tenant and are excluded.
Each operation and each network attempt use short independent transactions.
A failed model call does not disappear when application work rolls back.
Provider events describe transport outcome. A structurally wrong HTTP 200
can still fail the enclosing API or worker event. A retry is marked on its
attempt, not added to reported tokens a second time. The dry-run experiment
cache does not represent customer billing.

## Admin report and limits

GET /api/v1/usage?days=7&bucket=hour groups events by UTC hour or day for
the authenticated tenant. The rolling lookback accepts 1–90 days. Reported
integer input and output counts are measured. A missing count is NULL, never
estimated or silently zero. Unknown input and generation output event counts
are explicit. Embedding outputs have no generation token count. No prompts,
file names, customer text, vectors, headers or service credentials are stored.
Admin reporting and metrics can be read even during exhaustion. Unauthenticated
and malformed requests are handled by the separate process-local ingress guard.

Limits live in rag.limits. A privileged operator can change them with bound
parameters. Use the following example only after selecting a synthetic tenant.

```sql
insert into rag.limits(tenant_id,api_rpm,api_daily,api_concurrent)
values ($1, 60, 2000, 4)
on conflict (tenant_id) do update set api_rpm=excluded.api_rpm,
 api_daily=excluded.api_daily,api_concurrent=excluded.api_concurrent;
```

Each group has independent rpm (rolling 60 seconds), daily (UTC midnight)
and concurrent limits. Defaults are API 120/5000/8, job 60/5000/2 and
inference 120/5000/6. Jobs count bounded steps. Inference counts attempts
including batch requests. Admitted failures consume quota. Limited requests
do not. The limits response is null until the first reservation. Tenant
denials return 429 and Retry-After. Shared provider capacity or provider
429 returns 503 with Retry-After. Cooldowns use numeric seconds or a conservative
60 second fallback. Workers postpone without spending a failure attempt.
The operator must align rag.provider_limits with actual upstream contracts.
Worker sublimits leave foreground headroom. This does not reserve actual
GPU memory or upstream token-per-minute quota. Separate installations using
the same key cannot coordinate unless they share the same database.

Four-minute reservation expiry bounds restart leakage. Abandoned attempts
become expired and still count against daily admission. Token loss on crash
is possible. A ticket UUID provides a future settlement key. The design
accepts database overhead, hot-row contention, and growing event storage.
Set an operational retention plan before high traffic. Do not invoice from
these records without reconciliation, pricing versions and accounting review.

## Learning notes

Originally only in-process provider counters existed. Eight simultaneous
independent connections now admit one and reject seven at concurrency one.
A new app instance inherits exhausted quotas. Tests also simulate lease expiry,
500 retry followed by provider 429 and shared cooldown, reserved foreground
capacity, tenant isolation and worker deferral. A first test exposed empty
429 bodies misclassified as failures. Preserve throttle status before parsing.
See checks/test_usage.py and app/repositories/usage.py. How should a future
budget reservation handle a lost response after the provider consumed tokens?
