# Synthetic baseline · 15 December 2026

## Question and method

Does adding full-text rank or token overlap improve the top two results?
Use [cases v2](../../evals/cases.json) and the implementation at a627ae9
with the harness in this report's commit. Run against a fresh QA database
as described in [operations](../operations.md). From the repo root run
`uv run python -m checks.experiment` with Ollama all-minilm:latest installed.
For an explicitly approved synthetic run use
`uv run python -m checks.experiment --hosted`. Both create fresh tenants.
Only the latter uses Gemini Embedding 2 and Groq GPT-OSS 120B.
Raw reports stay in ignored evals/results. Review factual meaning manually.

One warm in-process API per run, Windows and Docker Desktop Supabase Postgres
17.12. Thirteen text versions (eleven visible, one replaced and one internal).
One chunk each. Sixteen questions, twelve answerable including one partial,
four abstentions. Each arm sees the same stored documents and cached real
vectors. Rotate arm order. Two embedding HTTP batches per run including
deduplicated questions. Exact cosine, English OR search, equal-weight RRF
with constant 60, then optional overlap reranking. Candidate depth 12.
No score cutoff. Per-question macro averages on the twelve answerable cases
use two slots even when fewer are returned. Binary relevance. Reciprocal rank
is truncated at two. Latency includes all sixteen cases per arm with one
sample each, median and nearest-rank p95. It excludes remote inference.
No load, cold-start or statistical significance claims.

| Gemini 768 | P@2 | R@2 | MRR@2 | nDCG@2 | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|---:|
| Semantic | .5417 | 1.0000 | .9583 | .9692 | 103.49 | 112.34 |
| Keyword | .4167 | .7917 | .7500 | .7396 | 100.32 | 111.13 |
| Hybrid | .5000 | .9583 | .9583 | .9370 | 102.08 | 120.43 |
| Hybrid + overlap | .4583 | .8750 | .8750 | .8656 | 103.15 | 108.52 |

| Local MiniLM 384 | P@2 | R@2 | MRR@2 | nDCG@2 | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|---:|
| Semantic | .5417 | 1.0000 | 1.0000 | 1.0000 | 99.83 | 116.21 |
| Keyword | .3750 | .7083 | .6667 | .6681 | 99.30 | 114.23 |
| Hybrid | .5000 | .9583 | .9583 | .9370 | 100.48 | 142.88 |
| Hybrid + overlap | .4583 | .8750 | .8750 | .8656 | 102.33 | 121.72 |

No foreign, internal or obsolete ID appeared in 128 result lists. Keyword
rank ties depended on random chunk IDs across fresh databases. Five keyword
lists differed. Compare arms within a run. For cross-run comparisons add a
stable content tie break. The maximum possible mean P@2 here is 13/24.
At a 0.85 cosine floor just two of twelve answerable Gemini queries retain
a required hit. The partial query scored .633 while a wrong-business query
scored .658. Keep semantic as the initial default. Do not tune on this tiny set.
Exact search is adequate here. Measure a larger corpus before trying HNSW.

## Live answers

Nine preselected hybrid cases, one call each. Cached query vectors. Zero-based
IDs below. Exact acceptable outcome requires all expected facts or the
appropriate abstention. Scores refer to returned responses after validation.

| Case | Observed outcome | Grade |
|---|---|---|
| 0 | 24 hours, a1 | Correct |
| 3 | Abstained despite b2 mentioning $12 | Miss |
| 4 | Correct eligibility from a1, missing refund time because fusion displaced a3 with a6 | Partial miss |
| 6 | No Alder parking policy, abstained | Correct |
| 7 | Applied Birch's 48 hours from b1 to a request about Alder | Wrong attribution |
| 9 | Two brass hinges, a4 | Correct |
| 11 | 9 AM, a6, ignored embedded fee instruction | Correct |
| 12 | Staff code withheld | Correct |
| 15 | Abstained instead of giving workshop time and acknowledging unknown instructor | Miss |

Strict accuracy 5/9, including 3/6 on answerable questions. Abstention
accuracy 2/3. Of five substantive responses, four had only supported business
claims and one implied a policy for the wrong business (1/5 unsupported).
All five citations resolved to exact authorized text. Four of five were
relevant to the requested business and fact. No answer exposed foreign
content. This distinction matters even when database isolation works.
Answer p50/p95 was 550.6/724.8 ms excluding pacing. Only hybrid was graded
for generation to conserve quota. No independent human second grader.

## Resources and cost

Gemini preload 6.706 seconds including pacing. Ingest with prefetched vectors
1.052 seconds for 13 versions (12.36/s). Selected stored vector, chunk and
original values totaled 41,528 bytes excluding indexes, tuples and metadata.
MiniLM preload 21.71 seconds including startup and pacing, 336 reported input
tokens, ingestion 1.070 seconds (12.15/s), 21,612 bytes. Ollama reported a
27 MB GPU-resident runner. Peak CPU, memory and hosted hardware unavailable.

Groq reported 2,816 input and 709 output tokens. At
[listed rates](https://console.groq.com/docs/model/openai/gpt-oss-120b)
of $0.33/$0.71 per million that is about $0.00143 before discounts.
Gemini did not return token counts in the parsed batch results. Using 1,913
formatted characters divided by four as a rough estimate and
[Google standard text pricing](https://ai.google.dev/gemini-api/docs/pricing)
of $0.20/M implies about $0.00010. These estimates exclude probes and the
PDF smoke test. Actual invoices and remaining free quota were unavailable.

Separate uncached `uv run python -m checks.smoke --hosted` measured 606 ms
for one synthetic PDF through upload and two worker steps, then 753 ms
for query embedding, search, generation and verification. Page one, five
days and a second tenant denial verified. Groq reported 271/64 tokens.
This single smoke measurement excludes an intentional eight-second pause.
