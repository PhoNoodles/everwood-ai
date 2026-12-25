# Experiment index

Use [the protocol](../../evals/README.md) and [QA setup](../operations.md).
Generated traces stay local. Each report identifies the comparison population
and limitations. See the [implementation tracker](../progress.md).

| Study | Question |
|---|---|
| [001](001-baseline.md) | How do the original retrieval approaches compare? |
| [002](002-grounding.md) | Which failures survive a controlled grounding change? |
| [003](003-retrieval.md) | How do chunk boundaries, model width and similarity floors affect recall? |
| [004](004-operations.md) | How does concurrent load affect latency and what survives a logical restore? |
| [005](005-stateless.md) | Can a cited answer still guess the subject of a follow-up? |
| [006](006-repeated.md) | What does repeated inference cost and when can we skip it? |
| [007](007-cache.md) | How do exact vector, retrieval and answer reuse compare at different repeat rates? |
| [008](008-mixed.md) | Do simultaneous identical questions need separate inference during ingestion? |
| [009](009-independent.md) | Can a correct Top-2 result still produce a misleading business answer? |
| [010](010-intent.md) | Which requests should be clarified, and what answers do we give up? |
| [011](011-false-refusals.md) | How many refusals came from our own validator? Awaiting independent review and the live run. |
