# Learning guide for the working MVP

Read [the private integration boundary](bookings.md) alongside
[the mixed workload](experiments/008-mixed.md). Follow two simultaneous
requests from the same credential through app/flights.py. Why must each
waiter repeat source checks? Then use [the four-business evaluation](experiments/009-independent.md)
to distinguish vector recall, business relevance and answer correctness.

Follow [study 006](experiments/006-repeated.md) and [study 007](experiments/007-cache.md)
from provider usage counts to cache keys in app/cache.py. Compare an active
document replacement with adding a new exception to another document.
Why does the second change require a revision even when the first source
remains visible? Trace the transaction and the in-flight checks in
[ADR 0014](architecture/0014-exact-cache.md).

See [the stateless replay](experiments/005-stateless.md) for an example
of a correctly quoted answer to an underspecified question.

Start with [local setup and the PDF demo](operations.md). Then compare the
[measured baseline](experiments/001-baseline.md) with the code, one concept
at a time. The demo asks when a refund will arrive. A complete run returns
the five-day statement, its exact supporting quote and page 1.

## Components and trust boundaries

```mermaid
flowchart LR
  B[Calling backend] -->|Tenant service token| A[FastAPI]
  A -->|Restricted API login| D[(Supabase Postgres + pgvector)]
  W[Worker] -->|Leases and fenced writes| D
  W -.->|Optional replica| S[Private Storage]
  A -->|Question| E[Gemini Embedding 2 or Ollama]
  W -->|Document batches| E
  A -->|Question and authorized text| G[Groq GPT-OSS 120B or Ollama]
  A -->|Verified source IDs and quotes| B
```

| Open in order | Responsibility |
|---|---|
| [Application factory](../app/main.py) and [settings](../app/core/config.py) | Lifespan, immutable configuration, HTTP and SQL pools |
| [Original embedding protocol](../app/providers/embeddings/base.py) and [models](../app/providers/models.py) | Distinct query and document calls, validation, pacing and model identity |
| [OllamaClient](../app/providers/ollama.py) | Original direct chat plus optional structured generation |
| [Database](../app/repositories/database.py) and [RLS](../supabase/migrations/20261215120000_rag.sql) | Transaction-local authorization and ownership through parent rows |
| [KB endpoints](../app/api/v1/knowledge.py) and [documents](../app/api/v1/documents.py) | Publication intent, version allocation, duplicates and queue submission |
| [Extraction](../app/ingestion.py), [worker](../app/worker.py) and [archive](../app/storage.py) | Page boundaries, checkpoints, lease recovery and atomic publication |
| [Scoped retrieval](../app/repositories/retrieval.py) and [ranking](../app/ranking.py) | Allowed rows, cosine, English full text, RRF and optional overlap |
| [Search and chat](../app/api/v1/search.py) and [grounding](../app/grounding.py) | Context, structured response and exact quote verification |
| [Migration](../app/api/v1/migration.py) | Shadow embeddings, probe, switch and rollback |
| [Database tests](../checks/test_workflow.py) and [experiment](../checks/experiment.py) | Controlled failures and reproducible comparisons |

## Walkthrough 1. Follow one document

```mermaid
sequenceDiagram
  participant A as API
  participant D as Postgres
  participant W as Worker
  participant E as Encoder
  A->>D: Lock KB and store version, original and job
  D-->>A: Commit and accept
  W->>D: Claim lease, increment fence, commit
  W->>W: Extract and split pages
  W->>D: Check fence, persist chunks and requeue
  loop Until every chunk has the configured vector
    W->>D: Claim and read missing batch, release connection
    W->>E: Encode texts
    E-->>W: One validated vector per chunk
    W->>D: Check fence, insert unique vectors and progress
  end
  W->>D: In last transaction mark ready and move active pointer
```

Try killing a worker immediately after a provider response. Explain how a
second charge could occur while the database still has one vector per pair.
Find the query that protects against out-of-order replacement completion.
Then trace the explicit unpublish flag during processing.

For a page with L characters, width W and overlap O, the stride is W − O.
A long page produces roughly 1 + ceil((L − W)/(W − O)) windows before
whitespace filtering. Shrinking the stride increases repeated text, storage
and embedding work. Character counts do not predict token limits precisely.

## Walkthrough 2. Follow one question

```mermaid
sequenceDiagram
  participant C as Backend
  participant A as API
  participant D as Postgres
  participant E as Encoder
  participant G as Generator
  C->>A: Bearer token, KB and question
  A->>D: Resolve digest, active tenant, KB and model
  par Hybrid lexical branch
    A->>D: English full text over authorized rows
  and Dense branch
    A->>E: Encode query in KB space
    A->>D: Exact cosine over authorized rows
  end
  A->>A: Merge ranks and optionally rerank
  A->>D: Confirm visibility
  A->>G: Send numbered text without credentials
  A->>A: Check JSON, references, numbers and quotes
  A->>D: Recheck visibility after generation
  A-->>C: Answer, partial answer or abstention
```

Cosine similarity equals the dot product divided by the two vector norms.
pgvector returns cosine distance with the <=> operator. The API subtracts
that distance from one. The result measures alignment in one embedding
space. A score of .85 has no general probability interpretation.

In hybrid mode each list contributes 1/(60 + position), starting at one.
A result at rank two in both lists gets 2/62, more than 1/61 for a result
ranked first in only one. In case 4 lexical overlap promoted the wrong
second passage. Read the two source texts and calculate the rankings by hand.
Would more context help if the additional passage contained an instruction?

## Walkthrough 3. Change the embedding space

Create a second representation and keep the old one serving. Trace how a
new upload queues work for both during migration. The KB row lock protects
the final snapshot comparison. A model change requires compatible document
and query vectors even at identical dimensions. An independent generator
change leaves stored vectors intact.

In the local Docker drill the API restarted after upload. A newly started
worker finished the queued PDF. Ollama Qwen returned the correct five-day
answer with page 1. A real MiniLM migration from 384 to 256 dimensions
passed a single-document probe in 65.35 ms. Rollback to 384 took 1,897.36 ms
for its probe including pacing. These are individual observations, not
capacity estimates. The mocked migration test separately covers concurrent
updates, failed probes, customer denial and incomplete coverage.

## Decisions and next experiments

[ADR 0010](architecture/0010-mvp.md) complements the original
[decision records](architecture/README.md). A database queue avoids operating
Redis. It adds polling, lease management and potential starvation. Exact search
simplifies scoping and recall analysis but materializes the authorized corpus
on each query. Server-held keys simplify onboarding but require an upstream
identity service. A lexical reranker has negligible model cost and harmed
recall here. A learned reranker would require latency and quality evidence.

1. **Relevance.** Semantic recall was 1.0 and hybrid recall .9583. Add
   held-out policies with nearly identical identifiers. Compare k=1, 2, 4
   and separate ranking from the generator's use of the retrieved text.
2. **Attribution.** Case 7 used the authorized company's policy for a question
   about another company. The narrow override check now stops that wording.
   Add benign references to other firms and paraphrased attacks. Test whether
   explicit business scope improves answers without increasing false refusals.
3. **Chunking.** Compare 400/60 with 800/100 on multi-page policies and count
   split clauses, redundant evidence, token cost and exact quote failures.
4. **Latency.** Cached retrieval took roughly 100 ms even on tiny KBs. Measure
   connection acquisition, RLS subplans, sorting and network hops separately.
   Run EXPLAIN ANALYZE under the actual API role on synthetic data. Compare
   exact search against HNSW only at sizes where search is a measured bottleneck.
5. **Reliability.** Add controlled outages, queued retries, quota pressure
   and two simultaneous migrations. Measure p95, starvation and duplicate bills.
   Validate that a revoked credential cannot receive an in-flight answer.

The initial live sample scored 5/9 on strict answers. It is a debugging set.
Do not use this as a reliability guarantee. The operations checklist records
remaining deployment and privacy work.

## Follow the post-MVP changes

Use the [tracker](progress.md) for the paired answer runs and retrieval
sweeps. Trace one [Bookings request](bookings.md) through Limits in
app/api/limits.py and api_account in app/repositories/usage.py. The request
event contains a server-generated ID, route name, status and elapsed time.
Usage tickets track individual operations across restarts. Why might one
request have several tickets? What is lost when a process crashes?

Direct admin chat now rechecks admin rights before releasing the response.
The previous tenant-only recheck could miss a downgrade during inference.
See checks/test_usage.py for the downgrade and revocation tests. The
database pool also verifies the login identity because admission classifies
worker traffic by session user. Compare the [load and recovery results](experiments/004-operations.md)
before deciding whether to change pool size or introduce another service.

## When should the assistant ask for one question?

Trace clarification_for in app/grounding.py from grounded_chat and ground.
Then compare [the two scorecards](experiments/010-intent.md). Conditional
and descriptive answers improved from 13/16 to 15/16 while all substantive
targets fell from 18/24 to 15/24. Explain why both can happen. Try writing
a pair of questions that share a conjunction but differ in whether the
second clause depends on the first. Which failure costs the customer more,
an extra turn or an answer missing a condition?
