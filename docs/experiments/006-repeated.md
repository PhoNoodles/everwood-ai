# 006 · Repeated requests and early clarification

Before adding any cache, run `uv run python -m checks.repeated` against
isolated local QA, then repeat with `--early`. Requires local Ollama
all-minilm:latest (384 dimensions) and qwen3.6:latest. The script creates
a fresh synthetic tenant per run, ingests "Refunds take 5 days." and warms
models with a different question. FastAPI TestClient calls the real API
in process against Docker PostgreSQL. Provider pacing is raised locally.
Each run has 12 identical semantic refund questions followed by six
"How long does it take?" fragments. Exclude setup, the warm-up and reports.

| Path | Correct | p50/p95 ms | Embed/generate calls | Measured tokens embed in / generation in / out | Process CPU s | Peak traced bytes |
|---|---:|---:|---:|---:|---:|---:|
| Original standalone | 12/12 | 669.47 / 1546.27 | 12 / 12 | 108 / 4212 / 632 | 0.453 | 834708 |
| Original fragment | 6/6 | 173.41 / 202.97 | 6 / 0 | 48 / 0 / 0 | 0.125 | 503659 |
| Early standalone | 12/12 | 651.29 / 743.20 | 12 / 12 | 108 / 4212 / 648 | 0.484 | 834569 |
| Early fragment | 6/6 | 27.71 / 29.45 | 0 / 0 | 0 / 0 / 0 | 0.094 | 156900 |

The baseline used d93e3f4. The early arm sets EVERWOOD_EARLY_CLARIFICATION
to true. In grounded_chat the same deterministic needs_context rule now
optionally runs after authenticated base resolution and before retrieval.
Tenant admission still applies. Search is unchanged. The default remains
false. A new integration test checks foreign and internal bases as well
as missing credentials. tests/unit/test_stateless.py found zero false
clarifications across 28 existing regression rows and four standalone
examples. All 11 targeted fragments matched. These are English development
fixtures, not an independent estimate of real customer intent.

Median fragment latency fell 84%. All six embeddings were avoided.
No standalone inference was saved. A correct refund response must answer
with 5 days and quote it from the uploaded version. Each clarification
must ask for restatement with no sources. Token counts come from the
per-tenant usage report with no unknown inputs or generation outputs here.
CPU and tracemalloc measure the Python process only. No GPU or database
resource attribution. Small sequential samples make nearest-rank p95 the
maximum. Do not attribute standalone timing variation to the early check.
Would a broader rule save enough to justify more false clarifications?
