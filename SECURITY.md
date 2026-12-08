# Security Policy

## Supported versions

The project is pre-release. Only the latest code on the default branch receives
security fixes.

## Reporting a vulnerability

Please do not open a public issue containing vulnerability details.

Use GitHub's private vulnerability reporting: open this repository's **Security**
tab and choose **Report a vulnerability**. If that option is not available, open an
issue that only asks the maintainers for a private contact channel, with no details.

Include, as far as you can:

- the affected version or commit,
- steps to reproduce, using synthetic data,
- the impact you expect.

Do not include real credentials or other people's data. Do not test against systems
you do not own or have permission to test.

## Current security posture

- There is no authentication or authorization. Run the service only on a trusted
  machine or network.
- No credentials, database or customer data are used.
- Tenant isolation is a design requirement and is **not yet implemented**.

## Rules for operators and contributors

- Keep production secrets outside the repository and the container image.
- Never expose Ollama directly to the internet.
- Never give frontend clients privileged Supabase credentials.
- Never treat a client-supplied business ID as proof of authorization.
- Grant each component only the access it needs.
