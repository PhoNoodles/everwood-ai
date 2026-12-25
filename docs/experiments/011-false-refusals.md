# 011 · How many refusals were our own fault?

**Status: awaiting fresh independent review, then live quality qualification.** The
development machine for this change has no Ollama service, GPU or hosted keys.
No model has seen the blind questions. Everything marked *pending* needs the
run described here. See [ADR 0018](../architecture/0018-grounding-diagnostics.md).

## Hypothesis

Ignoring formatting differences corrects false refusals on realistic documents
without accepting any wrong, unsupported or badly cited answer.

## What is known without a model

The initial validator tests were run unchanged against the original validator
at dc2d893, using hand-written drafts.

| Behaviour | Tests | Fail on original | Fail now |
|---|---:|---:|---:|
| Equivalent quote layout and typography | 7 | 7 | 0 |
| Wrapped sentences and single table rows can be quoted | 11 | 10 | 0 |
| Joined table rows must be rejected | 14 | 1 | 0 |
| Quotes that cut a number short must be rejected | 4 | 4 | 0 |
| Equivalent number formats | 15 | 14 | 0 |
| Notations that must stay accepted, and AM/PM ranges | 15 | 4 | 0 |
| Changed amounts, units, times and identifiers must be rejected | 34 | 11 | 0 |
| 34 spellings, each compared with 14 meanings | 34 | 30 | 0 |
| Other wording, stitching and boundary guards | 21 | 0 | 0 |

The one joined-row failure is a rendered table whose neighbouring wrapped
sentences the original refused. It did reject the joined rows. These are chosen
examples. They show which rules changed, not how often a real model needs them.

Before the annotated-row correction, the wrapping rule was measured on 111
paragraphs from this repository's documentation, rendered as PDFs. It accepted
547 of 552 respaced quotes across a line break. The other five were refused.
This historical
measurement does not estimate the revised rule’s acceptance rate.

## What the first review changed

A self-review of 07c31a2 returned NO-GO. It found that joined table rows were
accepted, that some supported number notations were newly refused, that the
decision rule passed when nothing had changed, and that the text-overlap
citation measure was wrong in both directions. The corrected rules are in
[qualification.md](../../evals/qualification.md). No model had been run, so no
result influenced them.

## Sets

| Set | Questions | Purpose |
|---|---:|---|
| [blind.json](../../evals/blind.json) | 48: 38 answerable, 2 partly, 8 to decline | Qualification |
| [independent.json](../../evals/independent.json) | 24 | Regression, from [study 009](009-independent.md) |
| [intent.json](../../evals/intent.json) | 30 | Regression, from [study 010](010-intent.md) |

The blind set covers four new synthetic businesses. Six documents are PDFs of
two or three pages with wrapped text, page headers and price tables. Two are
text FAQs. Tests check that labels exist and that no business or question
repeats an earlier set.

The same author wrote the validator and the questions, so this is weaker than
questions from an independent person. The questions were not changed after the
review. Seventeen references were: optional detail moved to a separate field,
and cases 4 and 39 gained a second passage. A scripted model that always
declines showed that case 9 is stopped by the one-question screen and case 24 by
the business-name filter, for both validators. With 400-character chunks, the
passage for case 5 is split across two chunks. Once live results are read, this
becomes a regression set.

## Run it on Windows

First complete the independent review. Use PowerShell at the repository root
with Docker Desktop and Ollama running, and the disposable QA database from
[operations](../operations.md#verification). There is no new migration, so an
existing QA container works after `docker start everwood-qa-mvp`. Never use a
production DSN.

```powershell
git fetch origin
git switch feat/grounding-refusal-diagnostics
git pull --ff-only
uv sync --locked
ollama pull qwen3.6:latest
ollama pull all-minilm:latest
uv run python -m checks.quality check
uv run pytest tests checks

# Regression sets first, so that a harness problem cannot spend the blind set
uv run python -m checks.quality run independent --tag fixed
uv run python -m checks.quality run intent --tag fixed
uv run python -m checks.quality run blind --tag fixed --reviewed-by REVIEWER

$r = "evals/results"
uv run python -m checks.quality grade $r/quality-blind-fixed.json $r/quality-independent-fixed.json $r/quality-intent-fixed.json
# Fill in each null in evals/results/grades-*.json as described in the rubric.
uv run python -m checks.quality qualify $r/quality-blind-fixed.json $r/quality-independent-fixed.json $r/quality-intent-fixed.json
```

Both models are loaded with neutral text before the first question. The report
is saved after every answer. Three consecutive failures before generation
stop the run. For these failures, fix the service and repeat the command with
`--resume` and the original tag. A missing checkpoint stops recovery.
Reports record the
candidate, reviewer, model digests, settings, retries and a dataset hash. They
stay in the ignored evals/results directory.

Each case retains its attempt outcomes. If a checkpoint still says `pending`,
generation may have run or a draft could not be measured. Preserve the
report and stop for review. Do not replay
the case or start another blind run. Edit only grading fields. Changing answer
text or citation layout invalidates the grade.

Temperature is a separate, optional comparison:

```powershell
uv run python -m checks.quality run independent --tag original --sampling default
uv run python -m checks.quality run intent --tag original --sampling default
uv run python -m checks.quality grade $r/quality-independent-original.json $r/quality-intent-original.json
uv run python -m checks.quality temperature $r/quality-independent-fixed.json $r/quality-independent-original.json
uv run python -m checks.quality temperature $r/quality-intent-fixed.json $r/quality-intent-original.json
```

## Results

| Set | Verdict | Corrected | Harmful | Lost |
|---|---|---:|---:|---:|
| Blind | pending | pending | pending | pending |
| Independent | pending | pending | pending | pending |
| Intent | pending | pending | pending | pending |

Even zero unsupported claims in 30 answers leaves a 95% upper bound near 11%.
A pass supports this change. It does not establish production quality.

Then read the refusal codes. If model_insufficient leads while evidence was
retrieved, work on the prompt or model. If evidence is missing or distributed,
work on chunking or ranking. What would you change first if most false refusals
were unsupported_number?
