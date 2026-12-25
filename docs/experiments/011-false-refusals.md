# 011 · How many refusals were our own fault?

**Status: awaiting live quality qualification.** The development machine for
this change has no Ollama service, GPU or hosted keys. No model has answered
the blind questions. Everything below marked *pending* needs the run described
here. See [ADR 0018](../architecture/0018-grounding-diagnostics.md).

## Hypothesis

Ignoring formatting differences reduces false refusals on realistic documents
and does not increase unsupported claims.

## What is known without a model

The new validator tests were run unchanged against the original validator at
dc2d893, using hand-written drafts.

| Behaviour | Tests | Original failures | Current failures |
|---|---:|---:|---:|
| Equivalent quote layout and typography | 7 | 7 | 0 |
| Equivalent number formats | 15 | 14 | 0 |
| Changed amounts, units, times and identifiers must be rejected | 22 | 3 | 0 |
| Quotes that cut a number short must be rejected | 4 | 4 | 0 |
| Other wording, stitching and boundary guards | 21 | 0 | 0 |

The original code also accepted seven wrong drafts, such as "4 a.m." for
"4 p.m." and "$4" quoted from "$4.50". These are chosen examples. They show
which rules changed, not how often a real model triggers them.

## Blind set

[blind.json](../../evals/blind.json) has 48 questions about four new synthetic
businesses: 40 answerable (two of them partly) and 8 that must be declined.
Six documents are rendered as PDFs of two or three pages with wrapped text,
page headers and price tables. Two are text FAQs. Labels name the document,
page and passage. Tests check only that labels exist and that no business or
question repeats an earlier set.

The validator was committed (5e9a38a) before the questions were written
(2134e9c). This is blind to every model and prompt, but the same author wrote
both, so it is weaker than questions from an independent person. A mechanical
dry run used a scripted model that always declines. It showed that case 9 is
stopped by the existing one-question screen and case 24 by the business-name
filter. No code changed afterwards. Once live results are read, this becomes a
regression set. Do not tune on it.

## Method

The harness generates one draft per question through the real API. The original
validator, loaded from Git, and the current one then judge **the same draft**.
Any difference is caused by validation alone. A second run with `--sampling
default` shows the effect of temperature separately.

| Measure | Definition |
|---|---|
| Correct answers | Right status, all required facts and nothing unsupported / answerable questions |
| False refusals | Declined or asked to clarify / answerable questions |
| Unsupported claims | Answers with any claim the documents do not support / substantive answers |
| Citation accuracy | Citations showing the labelled passage on its page / all citations |
| Correct abstentions | Declined / unanswerable questions |
| Errors | Service errors / all questions, never counted as abstention |

Correctness and support are graded by a person. The sheet lists each distinct
answer once and does not say which arm wrote it. Scoring stops until every
answer is graded. Each rate prints its count and 95% Wilson interval.

## Run it on Windows

Use PowerShell at the repository root with Docker Desktop and Ollama running.
Use the disposable QA database from [operations](../operations.md#verification).
There is no new migration, so an existing QA container works after
`docker start everwood-qa-mvp`. Never use a production DSN.

```powershell
git fetch origin
git switch feat/grounding-refusal-diagnostics
uv sync --locked
ollama pull qwen3.6:latest
ollama pull all-minilm:latest
uv run pytest tests checks

uv run python -m checks.quality run --tag fixed
uv run python -m checks.quality run --tag original --sampling default

uv run python -m checks.quality grade --grades evals/results/grades.json evals/results/quality-fixed.json evals/results/quality-original.json
# Open grades.json. Set correct and unsupported to true or false for each answer.
uv run python -m checks.quality score --grades evals/results/grades.json evals/results/quality-fixed.json evals/results/quality-original.json
```

`correct` means that every fact in the reference is present. `unsupported`
means that any claim goes beyond the source documents, even if it seems true.
Compare with the full text in blind.json, not only the quotes. Repeating
`grade` keeps finished grades. Reports record the commit, model digests,
settings and dataset hash. They stay in the ignored evals/results directory.

Before = original validator with `--tag original`. After = current validator
with `--tag fixed`. The other two columns isolate each change.

## Decision rule, fixed before the run

Qualify the change if, in the fixed run:

1. no answer accepted only by the current validator is unsupported,
2. false refusals fall, or stay equal with no quote_mismatch caused by layout,
3. correct answers and citation accuracy are not lower than before, and
4. errors are explained.

Even zero unsupported claims in 30 answers leaves a 95% upper bound near 11%.
Passing supports this change. It does not establish production quality.

## Results

| Measure | Original validator | Current validator |
|---|---:|---:|
| Correct answers | pending | pending |
| False refusals | pending | pending |
| Unsupported claims | pending | pending |
| Citation accuracy | pending | pending |

Then read the refusal codes. If model_insufficient leads while evidence was
retrieved, work on the prompt or model. If no_evidence or missing retrieval
leads, work on chunking or ranking. What would you change first if most false
refusals were unsupported_number?
