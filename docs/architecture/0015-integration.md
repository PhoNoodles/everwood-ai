# ADR 0015 · Private application-independent integration

Approved. Use the [Bookings server contract](../bookings.md). Public business
discovery stays in Bookings. FastAPI independently authenticates a generic
service credential. It has no knowledge of external locator formats, billing
products or account sessions. Direct browser access would expose a credential
and allow bypassing application admission. Reusing an unbound customer key
would let the holder select another public KB within a tenant.

The bound_credentials migration adds an optional base_id tied to both tenant
and KB. Existing keys retain their legacy semantics. For bound credentials,
a non-admin can submit one grounded question only. The admin flag on a bound
key enables the document route allowlist only. Neither can enumerate bases,
access metrics or usage, run migrations or call the legacy diagnostic chat.
API authentication checks the expected tenant against the resolved credential
and canonical path. Additional restrictive RLS intersects existing policies.
Use revocation and replacement for scope changes. Service logins are trusted
infrastructure and must remain private. SQL access is never given to callers.

The reference uses a 60-second AI timeout, no redirects or automatic replay.
Keep the complete response boundary so validation and final source checks
precede display. Consider streaming only if measured wait times justify
redesigning that boundary. Hosted models remain synthetic only. Maintain
explicit provider selection, independent worker capacity, PostgreSQL and
exact vector search. No automatic model switch during failure.

## Release blockers

- Bookings route implementation, actual secret mapping, entitlement and
  owner checks, rate controls, frontend fallback and end-to-end staging
  verification all require separate Bookings approval.
- Linux staging needs private reachability from the Next.js runtime, TLS
  verification, ingress restrictions, secret rotation, outage tests and
  monitored backup recovery including authentication, archives and purges.
- Review provider terms, data handling, retention, pricing and commercial
  permission for the actual accounts before processing any customer data.
- Establish mixed-load capacity and quality targets on independent cases.
  Production deployment remains a separate decision.

Run checks/test_binding.py for actual PostgreSQL scope tests and the Node
contract tests for anonymous browser scenarios. Which component can detect
an internally consistent but incorrect tenant mapping?
