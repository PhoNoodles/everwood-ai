# 003 · Windows, dimensions and cosine calibration

December 15, 2026. Use the isolated database setup from [operations](../operations.md).
Local Ollama all-minilm:latest, Windows host and Docker Desktop, one pass
per configuration. No remote model requests. Rerun with these commands.

```sh
uv run python -m checks.windows
uv run python -m checks.experiment --dimensions 384
uv run python -m checks.experiment --dimensions 256
uv run python -m checks.thresholds
```

## Boundaries

checks.windows joins workshop notes into one plain text per tenant. It embeds
the twelve answerable questions once, changes only the split and computes
exact cosine in Python. A success requires an entire reference passage to
occur in one of the top two windows. There are thirteen required passages
including one two-part question. This stricter proxy penalizes a correct
fragment. It is distinct from ID-based recall and answer accuracy.

| Characters / overlap | Total chunks | Fixed intact | Word-aligned intact |
|---|---:|---:|---:|
| 100 / 0 | 8 | 6 | 5 |
| 100 / 25 | 10 | 8 | 8 |
| 200 / 0 | 5 | 9 | 9 |
| 200 / 50 | 5 | 12 | 12 |
| 400 / 60 | 3 | 11 | 11 |

Word alignment did not improve coverage. Overlap rescued three passages
at width 200 without increasing chunk count on these two short texts. This
does not justify changing production defaults. Next test a wider length
distribution and real page boundaries. Which facts become ambiguous if two
overlapping chunks share a price but refer to different plans?

## Dimensions

Use checks.experiment to preserve the original single-window documents,
model identity, four rankers, k=2, same 16 queries and cached vectors.
All three semantic runs in this and the previous study retrieved all required
IDs. The two local widths tied on all quality measures. In the table metrics
are means over twelve answerable cases. Times include application and SQL
work on sixteen requests per arm. The runs overlapped local verification
work and are too small for a speed conclusion.

| Mode | P@2 | R@2 | MRR@2 | nDCG@2 | 384 p50/95 ms | 256 p50/95 ms |
|---|---:|---:|---:|---:|---:|---:|
| Semantic | .5417 | 1 | 1 | 1 | 100.80 / 118.35 | 101.15 / 110.67 |
| Keyword | .3750 | .7083 | .7500 | .7178 | 99.29 / 111.67 | 98.52 / 110.95 |
| Hybrid | .5000 | .9583 | .9583 | .9370 | 103.03 / 111.64 | 101.69 / 118.89 |
| Hybrid + overlap | .4583 | .8750 | .8750 | .8656 | 100.70 / 120.87 | 102.81 / 115.89 |

Selected payload dropped from 21,612 to 14,956 bytes (30.8%).
This excludes indexes and row overhead. Shortening a representation can
lose discriminative features. The result does not establish equivalence.
Gemini 768 in [002](002-grounding.md) used 41,528 bytes and achieved
semantic MRR .9583. That comparison changes both model and width.

## Threshold replay

checks.thresholds uses saved cosine scores, no generation. Each cell is
complete evidence sets out of 12 / empty results on 4 unanswerable queries.

| Floor | Gemini 768 | MiniLM 384 | MiniLM 256 |
|---|---:|---:|---:|
| 0 | 12 / 0 | 12 / 0 | 12 / 0 |
| .25 | 12 / 0 | 10 / 3 | 11 / 3 |
| .50 | 12 / 0 | 4 / 4 | 5 / 4 |
| .65 | 11 / 3 | 2 / 4 | 2 / 4 |
| .70 | 10 / 4 | 2 / 4 | 2 / 4 |
| .85 | 2 / 4 | 2 / 4 | 2 / 4 |

A Gemini floor of .65 looks promising for a separate held-out experiment.
It would discard ten complete MiniLM cases. Keep exact semantic search
and no universal cutoff. HNSW comparison is deferred because there are at
most six visible chunks per tenant. First profile the scoped query at
larger scales, then compare latency against exact top-k recall.
