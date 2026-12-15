# ADR 0004: Multi-tenant architecture and tenant isolation

## Context

One deployment serves several businesses. Showing one business's data to another is
the most serious failure the system can have.

## Decision

Share one backend and one database. Every tenant-owned row carries a tenant
identifier. Isolation is enforced twice: by the server's authorization checks and
by PostgreSQL row-level security (RLS). The tenant is derived from authenticated
credentials; a business ID sent by a client is never proof of access.

## Alternatives considered

- **A database or deployment per tenant:** strongest isolation, much higher cost and
  operational work.
- **A schema per tenant:** migrations and connection handling grow with tenant count.
- **Application filtering only:** one missing `WHERE` clause leaks data.

## Trade-offs

Sharing is cheap to operate but makes correctness critical. RLS adds policy design
and testing work.

## Consequences

The service must not query tenant data with a role that bypasses RLS, such as a
Supabase service-role key, or the database layer provides no protection. Data
access always takes a tenant context. Tests must attempt cross-tenant access and
fail to get it. History, usage limits and caches are tenant-scoped too.

## Implementation status

Restricted API login and tenant service keys implemented. The original schema
derives ownership through foreign keys, so RLS follows the parent chain.
The separate trusted worker can process jobs across tenants. End-user login
and browser delegation remain outside the MVP.
