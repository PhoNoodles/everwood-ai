# Grounding limitations

Known weaknesses of the answer validator that existed before
[ADR 0018](architecture/0018-grounding-diagnostics.md) and remain. Each was
checked with the original (dc2d893) and the current validator, and both behave
the same. They are recorded here so that the current milestone stays small.
Each needs its own decision, tests and measurements.

## Wrong answers that can pass

The validator compares words and quantities. It does not understand claims.

| Weakness | Example source | Accepted answer |
|---|---|---|
| Dropped negation in prose | Deposits are not refundable | Deposits are refundable |
| Quote cropped before the "not" | the same, quoting "refundable" | Yes, refundable |
| Changed limit | At least 5 guests | At most 5 guests |
| Changed month | 5 March | 5 May |
| Day and month confused | 5/3 | May 3 |
| Lost minus sign | -5 degrees | 5 degrees |
| End of a range as the value | $5-$9 | $9 |
| Changed rate | $5 per hour | $5 per day |
| Lost magnitude | $2 million | $2 |
| Lost currency country | A$5 | $5 |
| Wrong column of the right row | Kayak $36 $58 | A full day is $36 |
| Rows quoted separately, or with the original line break | Silver $25, Gold $40 | Gold costs $25 |

## Correct answers that can be refused

- 1,000 and 1000, or $4.50 and $4.5
- 24 hrs and 24 hours, three days and 3 days, noon and 12 PM, 17:00 and 5 PM
- An en dash quoted as a hyphen, words hyphenated across lines, and ligatures
- Amounts that must be calculated, such as half of $46
- Numbers that appear only in the question (deliberate, see ADR 0018)
- Passages that do not repeat a business name used in the question
- Two questions in one message that the one-question screen stops (ADR 0017)

## Security

The phrase filter for injected instructions works line by line. An instruction
that wraps across two lines is not removed as one phrase. The filter was never a
security boundary. Tenant isolation, access checks and the quote check do not
depend on it. Customers should still upload only documents that they trust.
