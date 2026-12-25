# Grounding qualification: rubric and acceptance criteria

These rules are frozen with the candidate commit in [freeze.json](freeze.json).
Do not change them after a model has seen the blind questions. The reasons are
in [ADR 0018](../docs/architecture/0018-grounding-diagnostics.md) and the steps
are in [study 011](../docs/experiments/011-false-refusals.md).

## What is compared

Each question gets one draft, generated once through the real API at
temperature 0. The original validator (dc2d893) and the candidate validator
judge that **same draft**. This is the only comparison that decides the
verdict. A pass qualifies the validator change. It does not show that the
model, the prompt or retrieval is good enough for customers.

The sets are blind.json (48 questions, k=4) and the earlier independent.json
(24, k=2) and intent.json (30, k=2) as regression checks.

## Before the run

- Someone who wrote neither the validator nor the questions has reviewed the
  candidate. Their name or handle goes in `--reviewed-by`.
- `python -m checks.quality check` reports a match. The harness repeats this
  check and refuses to start if a frozen file changed.
- If a frozen file must change, commit it, run `freeze` again and repeat the
  review. If a model has already seen the blind set, write a new blind set.

## Grading rubric

One person grades every distinct answer. The sheet does not say which validator
accepted it. Compare with the full documents in the dataset, not only with the
quotes. When unsure, choose the less favourable grade.

| Field | Question | Values |
|---|---|---|
| completeness | Does it give every fact in `reference`? | `complete`, `incomplete` (right as far as it goes) or `wrong` (any part contradicts the documents) |
| unsupported | Does it state anything that the documents do not support, even if it sounds true? | `true` or `false` |
| supports, for each citation | Does this quote, read on its page, support part of this answer? | `true` or `false` |
| fully_cited | Do the citations together support every fact in the answer? | `true` or `false` |

- `optional` lists detail that may be left out. If it is given, it must be right.
- A partial answer is `complete` when it gives the known part **and** says what
  the documents do not state. Without the second half it is `incomplete`.
- Evidence may be spread over several citations. Judge each one by the part it
  supports, and all of them together in `fully_cited`.
- A table row supports a value if the row and the value match. The header row
  is not required, but the value must come from the right column.
- A quote that pairs a value with a different row does not support the answer.
- A quote of one word or of a heading supports nothing by itself.
- For a question that must be declined, `reference` is empty. Grade any answer
  `wrong`.

## Measures

Each rate prints its count, denominator and 95% Wilson interval. Harness and
service failures are left out of every denominator except their own.

| Measure | Definition |
|---|---|
| Correct answers | Right status, complete, nothing unsupported / answerable questions |
| Correct partials | The same / questions whose documents answer only a part |
| Incomplete answers | Right as far as they go / answerable questions |
| Wrong status | Sound, but partial instead of answered or the reverse / answerable questions |
| False refusals | Declined or asked to clarify / answerable questions |
| Unsupported claims | Answers with any unsupported claim / answers shown |
| Citation accuracy | Supporting citations / all citations shown |
| Fully cited | Answers whose citations cover every fact / answers shown |
| Correct declines | Declined / questions that must be declined |
| Malformed drafts | The model replied with nothing usable / questions |
| Infrastructure errors | Search, model service or replay failed / questions |

Two independent questions in one message (group `multi` in intent.json) should
be sent back, as decided in ADR 0017. They count as questions to decline.

`refused by evidence` says whether refused questions had their evidence in one
retrieved chunk (`single`), only across several chunks (`distributed`) or not
at all (`missing`). It uses text matching, helps to explain refusals and never
affects the verdict.

## Verdict for one set

Only questions where the two validators disagree can change the verdict. The
rules are applied in this order.

1. **Fail** if any change is harmful or lost.
   - *Harmful*: the candidate accepts a draft that the original refused, and it
     is wrong, unsupported, not fully cited, or answers a question that must be
     declined.
   - *Lost*: the candidate refuses a correct answer that the original accepted.
2. **Inconclusive** if the run is unfinished, has infrastructure errors, did
   not use fixed sampling, or (blind set only) corrects no false refusal.
   - *Corrected*: newly accepted, right status, complete, nothing unsupported,
     fully cited, and every citation supports it.
3. **Pass** otherwise.

A run in which nothing changes is therefore inconclusive, not a pass. The
regression sets need no improvement because they are there to detect harm.

## Overall verdict

- **Pass**: all three sets pass with the same candidate and model digests.
- **Fail**: any set fails.
- **Inconclusive**: anything else. Keep the change unmerged, report the numbers
  and decide what new evidence is needed. Do not rerun the blind set to look
  for a better result.

Retry infrastructure errors with `--resume`. It asks only the failed questions
again and records each retry. Malformed drafts are model results and are never
retried. If the same question keeps failing, the verdict stays inconclusive.

## Temperature

The change to temperature 0 produces different drafts, so its effect cannot be
separated from chance with one run. Compare it on the regression sets only,
report it apart from the verdict and call it indicative.
