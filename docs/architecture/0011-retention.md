# ADR 0011 · Recoverable deletion

Accepted by the owner. DELETE on a KB document withdraws it immediately.
Subsequent DELETEs preserve the original deadline. POST to its /restore
subroute before 720 hours returns it unpublished, requeues interrupted work
and fills any missing active model representation. Check status, then opt in
to publication again. GET /history returns tenant-scoped events. Customers
cannot call management routes. Unpublish alone has no expiry.

A worker checks once per minute, claims one overdue item with a 15-minute
retry delay and confirms any Storage removals before calling a time-gated
SQL function. Originals, chunks, jobs and embeddings cascade from versions.
Only event, opaque IDs and time persist in the audit table. There is no
user-facing early purge. Backups have separate retention obligations.

The alternative of immediate purge loses the recovery window. Unpublish
alone keeps unwanted originals forever. Database transactions cannot cover
remote deletion. Ambiguous or missing confirmations require reconciliation.
For existing versions archive_origin is NULL until an operator checks
whether a replica exists. Set it to the verified project origin or to an
empty string only after confirming no archive exists. Never guess. Unknown
inventory deliberately delays purge. Document processing can already be in
flight when withdrawal commits. Remote requests cannot be recalled.

## Verification and learning

See checks/test_workflow.py, app/retention.py and the retention migration.
The isolated QA test exercised immediate withdrawal, repeated delete,
cross-tenant denial, restoration and backdated synthetic expiry. It verified
the audit event survived while originals and versions disappeared. No real
customer data was erased. Live Storage deletion remains unverified.

PDF extraction now uses a fresh Python process with a minimal environment,
20-second parent timeout and Linux address-space and CPU limits. Reject
malformed trailers, catalog actions, forms and embedded content. This
restricts supported PDFs and adds subprocess overhead. The process has
worker filesystem and network privileges. It still needs OS sandboxing.

Discussion question: how would you prove archive erasure if the network
failed after Storage accepted a deletion but before the worker recorded it?
