# ADR 0016 · Share concurrent exact chat work within one API process

Approved for the MVP with opt-in activation. The app lifespan owns an
asyncio Flights instance. Authentication, API quotas, base resolution and
cache lookup happen independently. For a miss each caller computes the
full answer fingerprint in a separate flight namespace even in embedding
mode. It includes the credential digest, tenant, audience, base, revision,
model spaces, generator, settings, exact question and prompt. No joins across
credentials, replicas or revisions. The cache can remain off.

```mermaid
sequenceDiagram
 participant A as Request one
 participant F as Flights
 participant B as Request two
 A->>F: Start work after admission
 B->>F: Join identical unfinished work
 F->>F: Retrieve, check sources, generate and verify
 F-->>A: Candidate and context IDs
 F-->>B: Candidate and context IDs
 A->>A: Recheck all context IDs before returning
 B->>B: Recheck all context IDs before returning
```

Single-flight has no TTL or durable entries. A completed task is never
joined. Registration takes place without awaiting on the same event loop.
Shielding protects the shared task when one waiter times out. The last
waiter cancels outstanding work. Shutdown drains remaining tasks. Individual
requests can still incur upstream cost after cancellation. A transport
disconnect may not immediately cancel a server coroutine. An independent
deadline runs from API middleware through authentication and validation,
including queue waits. Cleanup and SQL settlement can delay a timeout reply.

Failures propagate to all current waiters. Subsequent requests can retry
fresh. Transient hosted transport errors have at most three attempts with
exponential delay, bounded jitter and numeric Retry-After handling.
A provider throttle uses the shared admission cooldown. A worker defers
without burning an attempt on explicit quota pressure. Other failed steps
use durable jittered retries with a four-attempt ceiling. A 150-second worker
budget leaves recovery time before the 180-second lease. Fencing still
determines which worker can commit.

A transport outage maps to temporary unavailability, separate from a 200
insufficient answer. No automatic provider fallback. Changing embedding
providers requires compatible backfill and cutover. Keep hosted processing
synthetic. No Redis or distributed ownership. See [mixed load](../experiments/008-mixed.md)
before choosing a default. Single-flight reduces duplicate calls but a slow
leader can delay multiple users.
