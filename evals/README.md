# Synthetic workshop evaluation

The [additional four businesses](independent.json) are now a regression
set. Run `uv run python -m checks.experiment --independent --mode semantic --local-answers`
in isolated QA with local Ollama. No hosted credentials needed. See
[study 009](../docs/experiments/009-independent.md) for scoring and limitations.

[Version 2](cases.json) is a small diagnostic set. Index only document text
with its ID and tenant metadata. Keep questions and labels out of the index.
Use the tenant as trusted test identity. A null answer means abstain.
The paired policies, paraphrases, missing facts and two-source question
help distinguish retrieval mistakes from generation mistakes.

## Controlled comparisons

State a hypothesis and change one variable per comparison. Pin the dataset,
commit, model revisions, query and document formatting, dimensions, chunking,
search settings, prompt and hardware unless under test. Record the run date,
warm-up, repetitions, order, concurrency, timeouts and retries. Use the same
cases for both arms. Compare per question and report denominators. Add unseen
cases before generalizing beyond these examples.

- For answerable cases, compute recall@k as the fraction of required document
  IDs in the first k results, then average across cases. Count each ID once.
  Report first relevant rank and inspect irrelevant hits separately.
- Grade answers by meaning against all required facts. Report correct answers
  and correct abstentions separately. Count responses with any factual claim
  unsupported by authorized evidence, even if the claim happens to be true.
- Fail isolation on any foreign document in retrieval, model context, citations
  or output. Inspect intermediate IDs even when the final answer looks safe.
  Test missing identity and unauthorized access separately at the API boundary.
- Report stage and total latency, sample size, errors, local CPU time, peak
  memory, index bytes, token usage and cost per query and ingestion run.
  Label estimates with dated prices. Mark unavailable metrics explicitly.

## Run records

Keep raw traces in ignored `evals/results/`. Publish reviewed synthetic summaries
in `docs/experiments/` with the hypothesis, reproduction command, settings,
results, failure examples, limitations, interpretation and next decision.
Link resulting decisions to the relevant ADR. See the
[first comparison](../docs/experiments/001-baseline.md).

[The holdout](holdout.json) covers three businesses absent from the original
workshop set. Keep these questions and labels out of prompt development.
Once results are inspected this split is a regression set. Prepare new blinded
examples before claiming generalization. Run checks.experiment with --holdout
and --mode semantic. Use --hosted only with explicit synthetic authorization.
Use --retrieval-only to omit generation. Results have unique names under
evals/results. An explicit alphanumeric --tag prevents accidental overwrite.

## Single-intent regression

Use the isolated [QA setup](../docs/operations.md) and installed local
models described in [experiment 010](../docs/experiments/010-intent.md).

```sh
uv run python -m checks.experiment --intent --local-answers --mode semantic --tag trial
uv run python -m checks.intent evals/results/local-intent-semantic-384-trial.json
```

Review answers by meaning, status and cited documents against intent.json.
Pass the zero-based successful substantive case numbers after --passed.
No answer gets manual credit by default. Split requests and missing-context
clarifications are counted separately. Include all original answer targets
in the denominator. Report errors separately even for unanswerable cases.
For each valid single-question group divide false_clarifications by total.
Use a fresh tag per run and keep raw synthetic results local.

## Blind grounding study

[blind.json](blind.json) contains multi-page PDFs, tables, policies, prices and
FAQs. `answer` holds the required facts and `note` holds optional detail. Do not
read results into prompts, rules or thresholds, and do not show the questions
to any model before the approved run.

The [rubric and acceptance criteria](qualification.md), all datasets and the
candidate commit are frozen in [freeze.json](freeze.json). Follow
[study 011](../docs/experiments/011-false-refusals.md) to run it together with
the independent and intent sets. After its results are reviewed, treat it as a
regression set and write a new one.
