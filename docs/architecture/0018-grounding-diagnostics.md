# 0018 · Tolerate formatting, not meaning, and explain refusals

Approved by the owner on December 25, 2026. **Implemented and tested offline.
Awaiting live quality qualification** with [study 011](../experiments/011-false-refusals.md).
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
match. A blank line can only be crossed by an exact copy. A quote cannot start
or stop inside a number, so "$4" no longer matches "$4.50". The citation stays
within the 1000 characters that callers accept.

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
- pypdf separates paragraphs and table rows with a single line break. A quote
  can therefore span two adjacent rows. It is still continuous source text, but
  an answer could pair a price with the wrong row. Watch table cases.
- The rules compare quantities and quotes, not logic. Prose that drops a "not"
  while citing the right sentence still passes. Dates are compared as separate
  numbers, so 5 March and 5 May are not distinguished.
- A few checks are stricter: "9" no longer matches "9:00 AM", and swapped
  minutes or AM/PM are caught.
- merchant_evidence still drops passages that do not repeat the business name.
  The new code will show how often. Decide after measuring.
- An injected instruction that wraps across two lines is not removed as one
  phrase. This existed before and needs its own change.

Revisit if the study shows any newly accepted answer that is unsupported, or if
one code dominates refusals for questions whose evidence was retrieved.
