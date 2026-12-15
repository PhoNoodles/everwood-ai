# 004 · Local load and logical recovery

## What happens as requests overlap?

Run `uv run python -m checks.load` only against isolated QA after setup
in [operations](../operations.md). The script creates a fresh synthetic
business and six tiny published documents with mocked embeddings. It warms
one keyword query and checks 24 responses at each concurrency level in
sequence. Each must return two results. A thread pool calls FastAPI TestClient
in the Windows process against local Docker PostgreSQL. This includes request
logging, authentication and persistent admission. No model calls during search.

| Concurrency | p50 ms | p95 ms | Requests/s | Process CPU s | Peak traced bytes |
|---:|---:|---:|---:|---:|---:|
| 1 | 103.79 | 112.34 | 9.57 | 0.281 | 586530 |
| 4 | 117.92 | 143.92 | 32.70 | 0.250 | 798131 |
| 8 | 148.81 | 188.54 | 50.39 | 0.281 | 1011814 |

All 72 passed. Eight clients produced 5.27 times the throughput of one
with a 68% rise in p95. An earlier run before the request log change was
9.70, 35.45 and 53.98 requests/s. These single sweeps cannot isolate the
effect of logging. The database grew between runs. Tracemalloc measures
Python allocations during each sweep and excludes database memory and GPU
cost. No real network ingress, TLS, large corpus, generation or sustained
mixed load was measured. Each run adds synthetic rows. Keep QA isolated.

Next measure connection wait and admission transaction time with a fixed
snapshot. Compare many tenants with one hot tenant. Would locking one
provider row dominate under sustained concurrent model traffic?

## Can the application data be recovered?

Quiesce the dedicated everwood-qa-mvp fixture and run
`uv run python -m checks.restore` with the pinned Supabase image available.
The rehearsal checks tenant names and absence of auth users. These checks
cannot certify that content is synthetic. Never point it at real data.

The script streams a custom-format dump of public and rag through memory
to a fresh container without networking. It creates restricted roles and
pgvector, restores in one transaction and compares counts and ordered
row digests. An unscoped API role must see zero chunks. A failed first
attempt encountered instance-managed default privileges. The drill skips
default ACLs and the preexisting public schema creation. The role test
also needed explicit permission to assume the API role in the fixture.
Do not grant that membership to an application account.

The latest run matched all 15 listed tables. The dump was 623964 bytes,
took 0.284 seconds and restored in 0.319 seconds excluding provisioning,
validation and shutdown. All eight migrations also applied in sequence to
a separate empty local Supabase instance. The existing QA database used
the incremental path.

This verifies a small logical copy. A complete recovery needs encrypted
off-host backups, roles and ACL review, auth identities, Storage replicas,
WAL or other point-in-time recovery, current revocations and deletion
records. Reconcile those before reconnecting a restored database. Recheck
RLS, rotate keys, verify search, expire stale work and test a new upload.
Set a recovery time target and allowable data loss before staging. How
would a restore from last week handle a document purged yesterday?
