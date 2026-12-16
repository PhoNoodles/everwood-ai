# 0017 · One standalone business question per request

Accepted for the initial release. Extends [stateless Q&A](0013-stateless.md).

A customer asking about eligibility under several conditions needs one
decision. A customer asking about opening hours and ticket prices needs
two independent answers. Combining the latter into one embedding can
miss evidence for one part even when the top result is relevant.

## Decision

Keep one question, one retrieval pipeline and at most one logical generation.
In app/grounding.py, clarification_for distinguishes missing context from
multiple independent questions. The English screen requires two question
openings, enough words on each side and distinct topic words. Conditions,
shared terms, references and quoted text lower confidence. Leave uncertain
cases to the normal answer prompt when evidence is available. No additional
classifier, decomposition, memory, parallel subqueries or automatic resubmission.

The model may signal multiple. Only the server supplies clarification text.
The public response stays HTTP 200 with status insufficient and empty sources.
Gaps in evidence for a single request can still yield cited partial answers.
An outage remains a service error.

In app/api/v1/search.py authorization and base resolution precede the optional
early check. By default retrieval still runs before the check in ground.
The early flag can save that work. Keep it opt-in pending broader measurements.
Clarifications never fill the grounded answer cache.

## Consequences

This deliberately gives up some correct compound answers. A second model
call would add cost and latency. Decomposition would also require separate
evidence checks, merging and partial failure handling. Revisit if the
[measured trade-off](../experiments/010-intent.md) is unacceptable on a
larger representative set. Word overlap is an imperfect proxy for intent,
especially with synonyms, omitted subjects, other languages and shared
products. The model can also misclassify. This rule provides no authorization
or prompt injection protection.
