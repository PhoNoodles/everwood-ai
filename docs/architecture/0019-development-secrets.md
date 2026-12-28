# 0019 · Ubuntu development secrets

## Decision

Use [the Bash launcher](../operations.md#ubuntu-development-with-bitwarden)
and project-scoped `bws run` for the API and ingestion worker. The existing
Python entry points consume process settings. An SDK would couple startup to
a vendor, and generating dotenv files would leave additional plaintext copies.

## Consequences

A stale shell DSN could mask a missing project key or select the wrong login.
Pydantic folds case when reading settings, so Bash must clear all case
variants of managed credentials before injection. After injection keep only
the exact uppercase managed keys needed by the selected role. Remove both DSN
aliases and the machine token before Python starts. PostgreSQL role checks remain
authoritative. Keep the working directory free of stale dotenv files because
Pydantic still loads missing settings from them.

One read-only project simplifies setup. The CLI and its child shell can see
all project secrets, including both logins. Filtering known variables before
Python starts cannot isolate arbitrary additional keys. Keep unrelated and
operator credentials out of this project. Processes running as the developer
can still read the token file. Trust the executable search path,
shell startup configuration and project key names. Privileged users or
debuggers may inspect process memory or environments. The launcher cannot
redact arbitrary application logs.

Use separate projects and machine accounts if the roles need independent
access controls. Startup requires Bitwarden availability. Running processes
keep their existing settings until restarted. This development decision
does not select a production credential delivery mechanism.

For QA, use the same project and token. The intent and independent commands
retain only the two managed inference keys and run the frozen harness with
the disposable QA roles. No blind mode is exposed. Verification of injection
is separate from checking provider access, billing status and review.
