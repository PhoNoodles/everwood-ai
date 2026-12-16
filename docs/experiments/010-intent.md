# 010 · One question at a time

Can we avoid splitting useful conditions while detecting independent
requests? Read [ADR 0017](../architecture/0017-single-intent.md) and the
[replay instructions](../../evals/README.md).

## Controlled local replay

Six synthetic documents across a gallery and bakery. Same 30 cases in order,
one pass per arm, exact semantic k=2, 384-dimensional all-minilm:latest
and qwen3.6:latest via local Ollama, TestClient and isolated PostgreSQL.
Control uses 9f6b85f with the new harness. Treatment changes deterministic
routing and the existing system prompt. Vectors preloaded, application
caches, single-flight and early clarification off. No hosted calls.
Both runs had semantic precision@2 0.6458 and recall@2 0.9792.
Subsequent conservative routing refinements leave these 30 decisions
unchanged in unit tests. This is a development set, not a blind estimate.

| Measure | Control | Single intent |
|---|---:|---:|
| Independent requests asked to split | 0/8 | 8/8 |
| Independent substantive answers | 5/8 | 0/8 |
| Correct conditional answers | 5/8 | 7/8 |
| Correct descriptive answers | 8/8 | 8/8 |
| False clarifications, conditional | 0/8 | 0/8 |
| False clarifications, descriptive | 0/8 | 0/8 |
| Ambiguous requests asked for context | 4/4 | 4/4 |
| Unknown facts correctly declined without clarification | 2/2 | 2/2 |
| All substantive targets | 18/24 | 15/24 |
| Generation calls | 26 | 18 |
| Measured generation input / output tokens | 10627 / 1711 | 8164 / 1083 |
| Chat p50 / p95 ms | 1714.65 / 3285.60 | 962.20 / 2080.20 |

Manual meaning review requires expected status, facts and sources.
Zero-based --passed IDs for control were 0 1 2 4 5 6 8 9 10 11 15 18 19 20 23 24 25 26.
Treatment passed 4 5 6 8 9 10 11 19 20 21 22 23 24 25 26.
No credit for clarifying an answer target. Eight fewer generation calls
saved 30.8% of calls in this mix. Timings exclude vector inference.
Local scheduling, warm-up and generation variability limit attribution.

## Failures and regression review

- Control case 3 missed required evidence at k=2. Cases 16 and 17 gave
  both facts but labeled them partial. Treatment deliberately skipped
  generation on 0–3 and 15–18, including five previously correct answers.
- Both declined the 30-hour refund comparison (7). Control also declined
  delivery comparisons 21 and 22. Evidence was present. These are downstream
  generation or validation misses. The report cannot distinguish a rejected
  draft from a model refusal. No weakening of numeric or citation checks.
- An interrupted QA attempt and a run with 26 generation HTTP 503s were
  excluded from the paired comparison. Only four context clarifications
  succeeded in that outage run. Local intent runs preserve error status
  without storing error bodies or awarding abstention credit.
- On the unchanged independent.json regression set the first screen also
  split related pickup times (2) and related product details (21). It
  missed required facts in 13 and 14 and declined 15. We added shared
  pickup terminology and a conservative check for definite references
  after identifiers. Rerun with --independent in place of --intent.
  Final strict result 21/24 versus historical [22/24](009-independent.md).
  Case 2 now returned both facts labeled partial, case 3 asked to split
  apron price and payment instead of giving a partial answer, and case 15
  declined the warranty question despite retrieved evidence. All three
  count as failures. Case 21 now gave a correct cited partial. All eight
  expected abstentions passed. Final replay used 19 generations and
  8319 input / 1054 output tokens.

Next use unseen paired paraphrases for timing, product references and
eligibility thresholds. Measure unnecessary clarification separately from
ordinary refusals. Zero observed false clarifications on 16 valid singles
still allows an underlying rate around 17% at a one-sided 95% binomial
upper bound (1 minus 0.05 raised to 1/16), assuming independent samples.
These hand-written cases share facts, so that assumption is optimistic.
