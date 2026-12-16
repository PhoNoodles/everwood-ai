# 009 · When retrieval succeeds and the answer fails

A new split adds 24 questions over 12 documents from four synthetic
businesses. Only the initial run was unseen. This is now a regression set.
Use local Ollama all-minilm:latest with 384 dimensions and qwen3.6:latest,
Windows TestClient and Docker PostgreSQL. Run the following after QA setup.

```sh
uv run python -m checks.experiment --independent --mode semantic --local-answers
uv run python -m checks.plan
```

The harness preloads vectors in two batches, then checks all four retrieval
strategies in rotating order. Answers use the explicitly requested mode and
k=2. Caching, single-flight and early clarification are disabled. Timings
include the in-process API and final authorization but exclude preloading.
No hosted calls. The local model may produce different answers between runs.

## Correction to earlier evidence

The old ranking loop reused the mode variable for generation. Both arms of
[study 002](002-grounding.md) actually used hybrid for the 12-case holdout
despite the semantic label. The intended mode now has its own variable.
checks/test_experiment.py observes actual HTTP payloads and ensures a final
hybrid retrieval trial cannot change a semantic chat request.

## Grounding

Manually grade by meaning against independent.json. Require the correct
status and cited source, all required facts and an explicit statement of
the missing detail for partials. Null answers require no citations. The
ambiguous case also requires a clarification. Each arm ran once in order,
with identical retrieved IDs and rounded cosine scores.

| Arm | Strict | Correct abstentions | p50 / p95 ms | Generated calls | Input / output tokens |
|---|---:|---:|---:|---:|---:|
| Original grounding at 840c369 | 19/24 | 8/8 | 799.55 / 1153.30 | Unrecorded | Unknown |
| More explicit partial prompt | 19/24 | 8/8 | 829.35 / 1187.40 | 22 | 10161 / 1051 |
| Same prompt with evidence-gap status check | 19/24 | 7/8 | 776.45 / 1241.50 | 22 | 10161 / 1112 |
| Original prompt, gap check and named-business filter | 22/24 | 8/8 | 762.00 / 1017.40 | 20 | 7882 / 1078 |

Generation tokens are measured via the isolated per-tenant usage reports.
The initial harness only collected the Groq transport counter. An empty
counter for Ollama means unknown. The final embedding preload reported 481
input tokens. All final citations mapped to the expected tenant and source.
A matching source alone does not prove that the prose is correct.

### All observed failures by zero-based case

- Studio 2 failed in all four runs. Both time facts were retrieved. The
  first two drafts incorrectly labeled a complete reply partial. The last
  two omitted a fact. The final response missed Saturday's 4 PM cutoff.
- Studio 3 failed in the first three runs. The apron fee was supported.
  The cash-payment uncertainty was omitted or the status was answered.
- Studio 5 failed only in the third run. The authorized studio price was
  attributed to a different merchant. No foreign document was retrieved.
  Revert the longer prompt. For recognized merchant questions require a
  matching name in the passage before generation.
- Print 9 omitted the missing waterproofing detail in the first three runs.
- Music 15 abstained throughout despite a retrieved warranty duration.
  Generation and validation are both possible causes. Raw drafts were
  not retained. A correct partial would state 14 days and unknown extension.
- Garden 21 initially and in the second arm acknowledged the missing
  price but claimed a complete response. The status check corrected this.
  Offline replay also identified Studio 3 in the second arm. Such explicit
  evidence gaps now prevent admission to the full-answer cache.

All sources were single text chunks. No extraction, chunking or Top-2
ranking misses explained these failures. The filter covers specific English
patterns and can miss aliases or suppress a valid answer if the business
name is absent. A name appearing in a document does not prove attribution.
The change bundles two guards and stochastic generation varied, so the
three extra successes cannot be attributed to one rule.

## Business relevance versus nearest-neighbor recall

On 16 evidence-bearing questions each required one relevant document.
Precision@2 was 0.50 and recall@2 was 1.00 in every arm of retrieval.
Semantic, hybrid and reranked MRR were 0.9688 and NDCG@2 was 0.9769.
Keyword MRR and NDCG were both 1.0. Each KB had only three documents.
Keep the existing semantic default.

Separately, checks/plan.py constructs 384-dimensional unit vectors on
a short circular arc. The four smallest angular differences give an
independent exact reference. Run the real semantic SQL as the restricted
API role. Across 20 probes per size, nearest-neighbor recall@4 was 80/80
at both 8 and 64 chunks. Warm EXPLAIN ANALYZE execution p50/p95 was
2.88/3.30 ms and 3.24/3.71 ms respectively. These database-only times
exclude network and planning. No approximate index is justified here.

The QA schema contains two identical B-trees on documents.knowledge_base_id,
each 57,344 bytes at inspection. The versioning and RAG migrations both
created one. Leave installed indexes intact pending review of actual
catalogs, dependencies and write overhead. No production DDL was run.

Next measure realistic multi-document corpora and paraphrases, assess
multi-part false refusals separately and keep a new blind split for the
next prompt change.
