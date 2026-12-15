# ADR 0009 — Independent hosted providers for synthetic development

## Decision

Allow hosted development on non-confidential synthetic data only. This amends
[ADR 0003](0003-ollama-self-hosted-inference.md). Keep Ollama as a local
option. Select generation and embedding independently. Never silently route
local data to a hosted fallback.

Initial candidates checked against public documentation on 2026-12-15:

| Role | API | Model |
|---|---|---|
| Document and query embeddings | [Google Gemini API](https://ai.google.dev/gemini-api/docs/embeddings) | `gemini-embedding-2` |
| Answer generation | [Groq](https://console.groq.com/docs/model/openai/gpt-oss-120b) | `openai/gpt-oss-120b` |

Before live use, confirm account access, region, pricing, quotas, retention
settings and applicable terms. [Google's terms](https://ai.google.dev/gemini-api/terms)
allow human review under unpaid service terms and restrict audience and region.
Review [Groq's agreement](https://console.groq.com/docs/legal/services-agreement)
and [data controls](https://console.groq.com/docs/your-data) for the features
used. Hosted production use requires separate review.

## Alternatives and consequences

Local-only development keeps data on controlled hardware but makes testing
large models hardware-dependent. Hosted APIs add network latency, usage costs
and external data processing. Coupling both roles would make it harder to
measure a generator change with retrieval held constant.

Changing the generator alone should preserve the index. For embeddings,
record provider, model, revision, dimensions and input formatting version.
Record when a provider exposes only a mutable alias. Equal vector lengths
alone do not establish compatibility. Keep queries and documents in compatible
embedding spaces, including their respective query and document instructions.

Support different dimensions across versions. Re-embed in the background
while the current version serves traffic. Validate coverage, concurrent changes
and deletions, retrieval quality and tenant isolation before switching queries
and stored vectors together. Preserve a tested rollback path without restoring
deleted content. Never mix scores from incompatible spaces.

## Implementation status

Development policy accepted. Hosted access has not been tested. Provider
interfaces, dimensions, storage layout and migration mechanics remain open.
