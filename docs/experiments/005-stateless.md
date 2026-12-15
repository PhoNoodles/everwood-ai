# 005 · Can an answer have a valid quote and still be a guess?

A local synthetic PDF contained only "Refund in five days" on page one.
The original system sent one question per call. With just one passage,
semantic retrieval kept supplying that passage even for ambiguous questions.
The defect appeared at generation, where the model inferred a subject.
Extraction, chunk boundaries and ranking were unchanged.

Run the Docker demo with all-minilm:latest at 384 dimensions and local
qwen3.6:latest. Use the customer key and the same demo base. POST each row
in order as a separate question to the grounded chat endpoint with default
semantic retrieval. Use one client and omit prior messages. Compare the
original 4e03026 with the clarification change. Only the question changes
between calls. No hosted calls in this study.

| Question | Original | Revised |
|---|---|---|
| When will I get my refund? | Cited five days | Cited five days |
| How long does it take? | Guessed five days | Asked to clarify |
| What about that? | Partial refund claim | Asked to clarify |
| How long does a refund take? | Cited five days | Cited five days |
| How much is it? | Generic abstention | Asked to clarify |
| What are your hours? | Abstained | Abstained |

Clarifications rose from 0/3 to 3/3. Both arms answered 2/2 explicit
questions with a source and abstained on the missing hours. These are
targeted regression cases, one local run per arm. Three ambiguous requests
still used query embeddings but skipped generation. No inference about
general accuracy or hosted performance follows from this small sample.

The deterministic tests in checks/test_stateless.py inspect mocked Groq
and Ollama traffic across two bases with one client. They check rejection
of history fields, current evidence only and loss of access after revocation.
The fragment check left all 28 existing evaluation questions eligible for
normal processing. This last check exercises classification only.

Next compare ambiguous and complete pairs in additional languages.
How often would a short valid question be needlessly refused?

## Concurrent withdrawal drill

Run `uv run pytest checks/test_stateless.py` on the isolated QA database.
The concurrent test shares one app, connection pool and mocked Ollama
transport. Two synthetic businesses ask about different closing times.
An event pauses both generation responses after retrieval. Only then
does the first admin withdraw their source. Release both responses.
This synchronization avoids depending on an arbitrary sleep.

The first answer was withheld with zero citations. The second retained its
own closing time and document ID. Each outbound prompt contained exactly
one authorized source. The two usage reports recorded the correct separate
mocked outputs of four and six tokens. Retrieval authorization alone would
miss the withdrawal. The final visibility check in grounded_chat suppresses
the stale answer. It cannot recall data already sent to a provider or
prevent a change after the final check. These results exercise real SQL
with simulated inference and do not measure provider latency.
