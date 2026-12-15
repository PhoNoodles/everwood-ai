# ADR 0006: Independent deployment from calling applications

## Context

Applications that use this service have critical functions of their own. AI work is
resource-heavy and may run on different hardware. Anyone should be able to deploy
this project without a particular application in front of it.

## Decision

Keep the AI service in its own repository and deploy it separately. Applications
call it over authenticated HTTP. The engine contains no logic specific to one
business.

How the call reaches the service is the operator's choice. As an optional example, a
Next.js backend could call it through Cloudflare Tunnel with service
authentication.

## Alternatives considered

- **Build it into the calling application:** fewer moving parts, but AI failures or
  load could affect its other functions, and others could not reuse it.
- **A shared library instead of a service:** no network hop, but ties every caller
  to Python and to the same process and hardware.

## Trade-offs

Isolation and reuse in exchange for a network boundary that needs authentication,
timeouts and versioned contracts.

## Consequences

Callers must treat the AI service as optional: when it is down, their other
functions keep working. Business endpoints live under `/api/v1`.

## Implementation status

Partly implemented: a standalone, containerized service with a versioned router.
Service authentication is implemented. Application integrations remain open.
