# 002 · Grounding under fixed retrieval

December 15, 2026. The historical score was 5/9. A fresh b99a482 control
also scored 5/9. The override guard fixed case 7 but deterministic ties
pushed the opening time out of hybrid top two in case 11. Hybrid recall@2
was .875 versus .9583 historically. Semantic remained 1.0. This is why we
compare with a contemporaneous control.

## Design

Same Windows host, Docker Supabase Postgres 17, in-process API, isolated
synthetic tenants, Gemini Embedding 2 at 768, Groq GPT-OSS 120B at temperature
zero, one sequential response per case per arm, cached batch vectors, k=2,
45 second provider timeout, up to three HTTP attempts. Run the old grounding
code with the expanded harness first. Use the following commands once per
arm after [QA setup](../operations.md). Replace control with treatment for
the second run. The first workshop control used the original harness.

```sh
uv run python -m checks.experiment --hosted --mode hybrid --tag control
uv run python -m checks.experiment --hosted --holdout --mode hybrid --tag control
```

The workshop arm preserved the original nine hybrid questions. The second
split used hybrid retrieval across bike rental, laundry
and flowers. Correction after code review of 8a0516c: the original CLI
requested semantic and recorded that label, but the ranking comparison
loop overwrote mode. For 12 and 16 cases its final iteration ended with
hybrid, which was passed to chat for both arms. The command above now
reproduces the effective mode. The paired answer counts stand. Do not use
them as semantic generation results. Separate retrieval metrics are unaffected.
No tuning on holdout responses. Ranked IDs and rounded cosines
matched within each pair. Model aliases may drift. Review by meaning against
all expected facts, including the explicit seven-day condition in florist
case 9. A missing required fact fails strict grading. Count abstentions
separately. These are single-reviewer diagnostics.

| Set and arm | Strict | Correct abstentions | p50 / p95 ms | Groq input / output |
|---|---:|---:|---:|---:|
| Workshop control | 5/9 | 3/3 | 483 / 719 | 2506 / 587 |
| Workshop revised | 6/9 | 3/3 | 558 / 1112 | 3206 / 607 |
| Holdout control | 10/12 | 4/4 | 537 / 653 | 3758 / 968 |
| Holdout revised | 11/12 | 4/4 | 545 / 775 | 4853 / 982 |

Timings exclude embedding prefetch and between-case pacing. Eight generation
requests per workshop arm, twelve per holdout arm. All returned citations
mapped to authorized retrieved versions. On holdout the same seven substantive
answers cited eight relevant references per arm. No observed wrong-business
attribution. Increase in prompt tokens was about 29% on holdout. At the
[previous report's rates](001-baseline.md), estimated generation usage across
the four arms is about $0.007 before discounts. Actual charges, hosted
resources and exact embedding tokens unavailable. No load inference.

## Every miss by zero-based case

| Case | Stage and evidence | Change |
|---|---|---|
| Workshop 3 | Correct fee passage b2 ranked first. Both arms abstained. A separate revised replay answered, indicating downstream variability. | Still unstable |
| Workshop 4 | Fusion displaced refund timing a3 with a6. Both answers correctly admitted the missing time. | Ranking remains the bottleneck |
| Workshop 11 | a6 ranked second in semantic but fell outside hybrid. | Ranking miss in both |
| Workshop 15 | a6 present. Control declined the entire question. Revised response gave 9 AM and acknowledged unknown instructor. | Partial handling improved |
| Laundry 4 | l2 present. Both abstained. Diagnostic replay returned a substantive draft with a matching quote that validation rejected. | Investigate comparison numbers without relaxing price protection |
| Florist 9 | Both facts retrieved. Control omitted seven-day condition. | Revised response included it |

All inputs were single-window plain text. No evidence of extraction or split
failures in this comparison. Original raw drafts were not retained, so
generation versus validation cannot be separated retrospectively in every
case. The two additional diagnostic replays used checks.diagnose, 801 input
and 213 output tokens. They do not count toward accuracy.

## Learning notes

Read app/grounding.py in order. passages removes obvious instruction tails,
the system message separates business identity and partial answers, and verify
checks exact boundaries, amounts and units. This bundle tests one grounding
revision, not the contribution of each rule. Legitimate content after an
instruction can be lost. Subtle instructions and implied business identity
can still fool it. Would a separate, bounded comparison field allow a user
amount without presenting it as a sourced price? Test on a fresh split.
