# 0018 · Tolerate formatting, not meaning, and explain refusals

Approved by the owner on December 25, 2026. **Implemented and tested offline.
Awaiting fresh independent review and live quality qualification** with
[study 011](../experiments/011-false-refusals.md). Revised the same day after a
self-review of the first version.
Extends the grounded chat checks in [ADR 0010](0010-mvp.md).

## The failure

A PDF stores "Refunds are issued⏎within 5 business days." The model quotes
the same sentence with a space. The original check compared characters, so a
correct, cited answer became "I don't have enough information". Studies
[009](../experiments/009-independent.md) and [010](../experiments/010-intent.md)
could not tell that apart from a model that declined.

A validator makes two kinds of mistake. A false rejection hides a good answer.
A false acceptance shows an unsupported one. Loosening a check usually trades
one for the other. The aim here is to remove differences that cannot carry
meaning, so that only the first kind falls.

## Decision

**Quotes.** `locate` in app/grounding.py finds the quoted words in the stored
passage and returns the *stored* text as the citation. It ignores the width of
spaces, at most one line break between two words, and straight versus curly
quotation marks. Words, case, digits, currency, punctuation and order must
match. A blank line can only be crossed by an exact copy.

A PDF gives wrapped sentences and table rows the same line break. Joining rows
would let "$25 Gold plan" support a wrong price. A respaced quote may therefore
cross a break only where the text looks like one sentence.

First compare both full lines. When both contain numbers, assume separate
rows even if either value has a trailing note. This takes precedence over
punctuation and capitalization. Narrow exceptions allow a split date with a
year, a clock range, or a duration followed by a prepositional phrase and a
separate clause. This can reject genuine prose containing multiple quantities.
Exact copies still preserve the original layout.

For other breaks the following signals apply.

| Around the break | Respaced quote |
|---|---|
| The line ends with punctuation | Allowed |
| The next line starts in lower case, and neither side looks like a table cell | Allowed |
| A value, then lower case prose ("14 days⏎before the booking") | Allowed |
| A capital after a line that reached the right margin ("Heron⏎Quay") | Allowed |
| A value, then a capital, a digit or an amount | Refused, except for plausible day/month and clock/meridiem splits |
| A capital after a short line, such as a heading or a table row | Refused |

A month name alone could be a row label. "25⏎May" can be a date, but
"$25⏎May" cannot. A second row value also weighs against joining the lines.
When unsure, the rule refuses, as the original did.

A quote cannot start or stop inside a number, so "$4" no longer matches "$4.50".
The citation stays within the 1000 characters that callers accept.

**Quantities.** `quantities` reads currency, number and unit, and requires
every quantity in the answer to appear in a cited quote.

| Treated as equal | Kept different |
|---|---|
| 4 PM, 4PM, 4 p.m., 4:00 PM | 4 AM, 4:30 PM |
| 14 days, 14-day | 14 weeks, 14 hours |
| 5 business days, 5-business-day | 5 days |
| $4, $4.00 and $1,200, $1200 | $4.50, £4, €4 |
| 15%, 15 percent | $15, 15 days |
| | 3.1 and 3.10, WP-04 and WP-4, €1.200 and €1.20 |

Some notations also state a second form. "9am", "9:00", "14-day" and "15 percent"
support the bare number, as they did before. "1-5pm" supports 1 PM, and "10-4pm"
supports 10 AM, because the range could not otherwise run forwards. Both
endpoints must have hours 1–12 and minutes 00–59 if present.
A spaced hyphen is punctuation, so "$50 - day pass" is $50. A bare number
never supports a unit, AM or PM.

Euro separators, plain numbers and dates keep their exact spelling because
their format is ambiguous. A number that appears only in the question is still
rejected. A customer could otherwise state a false price and invite agreement.

**Reasons.** Every refusal has one code from `Refusal`. It appears as `refusal`
in the existing "API request" log event, next to the request ID, and nowhere
in the response. The log accepts only members of that enum, so it cannot carry
a question, answer, document, credential or customer detail.

| Stage | Codes |
|---|---|
| Question screen | question_needs_context, question_multiple, unsafe_question |
| Retrieval | no_evidence, unsafe_evidence, merchant_not_in_evidence |
| Model choice | model_insufficient, model_needs_context, model_multiple |
| Rejected draft | malformed_draft, empty_answer, missing_citation, unknown_source, unsafe_quote, quote_mismatch, unsafe_answer, unsupported_number |
| Final source check | evidence_changed |

Codes are stable. Add new ones instead of renaming. malformed_draft is still a
503, not an answer. Provider outages keep their own 5xx status and a null code.

**Sampling.** Grounded Ollama requests use temperature 0, as Groq already did.
Direct diagnostic chat is unchanged.

The public API schema, database schema, prompt and retrieval are unchanged.

## Alternatives

- Clean text during ingestion. This changes chunks and embeddings, so every
  document would need reprocessing, and citations would lose the stored text.
- Fuzzy or embedding similarity. "Refundable" and "not refundable" are nearly
  identical by both measures. Reject.
- A second model as judge. This adds cost, latency and another source of error.
  Reconsider if study 011 shows unsupported prose that these rules cannot see.
- Reasons in the response or a table. The first changes the contract and helps
  an attacker probe the filter. The second needs a migration and retention.

## Consequences and limits

- Only the first failure is reported. A draft can have several.
- no_evidence also covers sources that change *during* retrieval. Only changes
  after generation, or behind a cached answer, report evidence_changed.
- Table detection uses line shape only. Rows written wholly in lower case
  without values, rows that end in punctuation and wide rows of plain words can
  still be joined. The earlier prose acceptance rate predates the stricter rule.
- A few checks are stricter than before: "4 PM" no longer supports "4 a.m.", and
  "4:30" no longer supports "4".
- Weaknesses that existed before this change are listed in
  [grounding limitations](../grounding-limitations.md). They are not fixed here.

## How it is qualified

Both validators judge the same draft, so the model's randomness cannot explain
a difference. The verdict is pass, fail or inconclusive, and only the blind set
requires a corrected refusal. Any new answer to a mandatory decline is harmful,
even when the dataset includes a reference. People grade citations because
an automatic overlap
score marked correct table headers wrong and single words right. The
[rubric and criteria](../../evals/qualification.md) are frozen with the
candidate commit and the datasets before a model sees the blind questions.

Revisit if the study shows any harmful or lost answer, or if
one code dominates refusals for questions whose evidence was retrieved.

## Review corrections

Grades follow exact answer text and ordered source citations. Folding whitespace
would let different table layouts share a grade. A changed layout needs another
human judgment. The overall verdict checks the frozen commit and both model
digests across sets. Missing proof leaves the study inconclusive unless harm
already establishes failure.

Qualification checks every case index against the dataset. Missing, duplicate
or invalid indices preclude a pass. Each usable row in a damaged report is
checked separately so a duplicate cannot hide a harmful change.

A checkpoint before chat trades an extra local write for protection against
repeating a possibly completed generation. A crash just before sending can
also leave an unresolved attempt. Automatic recovery stops in either case.
Only confirmed failures before generation can be retried. Once the recorder
enters generation, a provider error or a later comparison failure leaves the
case pending and preserves any available draft. A missing checkpoint cannot
be resumed.

Empty quote placeholders are discarded only on model abstention or clarification.
Answered and partial drafts still require nonempty quotes on every citation.

## Hosted diagnostic runs

Use explicit hosted opt-in and the same frozen sets, chunking and replay path.
A lost generation response blocks replay because a second attempt could
silently replace the first draft. Embedding retries remain bounded. Pace
ingestion at the lower of the configured rate and four requests per minute
with a small margin for the default database worker budget.

Record model aliases as aliases. Hashing their names would give a stable
identifier even after a provider changed the weights. Without matching
immutable digests these runs remain diagnostic under the existing rubric.
Keep the local digest-based qualification path unchanged. A hosted run on
blind questions consumes that set even if the verdict is inconclusive.

### Quota-limited batches

Review of 032240d found that a whitespace reviewer could start a blind run
and overall scoring did not check reviewer presence. Reject missing or blank
reviewers in both places. A recorded name still needs independent verification.

Use positive per-provider request ceilings on every hosted run, including
resumes. Count HTTP dispatches from warm-up, ingestion, search and chat.
Disable hosted transport retries and repeat warm-ups within a batch. A 429
stops subsequent requests in the batch. Pause before starting a case without
allowance for both embeddings and one generation. Persist counters with
case checkpoints. A completed case is skipped on resume, and a pending
generation still requires manual review. The Linux launcher serializes
batches per worktree. Do not run concurrent evaluations from other worktrees.

A request allowance cannot establish account tier or token headroom.
Confirm those separately before each batch. Rebuilding the synthetic
database fixtures on resume consumes fresh embedding quota. The alternative
of persisting tenant credentials in report files would create a new secret
storage requirement.
