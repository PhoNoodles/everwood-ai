# 007 · Which exact artifact is worth keeping?

Start with the [original baseline](006-repeated.md). These comparisons use
a fresh uncached control with the same revision checks and early clarification
enabled in every arm. Run on the isolated synthetic QA database after all
migrations. Use local Ollama with the two models from study 006.

```sh
for mode in off embedding retrieval answer
do
  uv run python -m checks.repeated --early --mode "$mode"
done
for mode in answer retrieval embedding off
do
  uv run python -m checks.repeated --early --mixed --mode "$mode"
done
```

A fresh process and business per arm, one different warm-up, then an empty
cache with 120-second TTL. Same document and semantic defaults. Each arm
measures 12 sequential API questions including misses. The first repeats
one question 12 times. The second cycles through six different phrasings
twice in the opposite arm order. No semantic reuse. Each arm also ran six
clarifications after measurement. All 48 asked for clarification with zero
provider calls. No hosted API usage or API price assumptions.

## Measured results

Hits count accepted lookups. Calls are query embedding / generation.
Tokens are measured embedding input / generation input / generation output
from the usage report with zero unknown counts. Bytes include 32-byte keys
and serialized values at the end of the arm. Peak is Python tracemalloc
during requests, including the test harness. It excludes PostgreSQL and
Ollama. CPU is Python process time in seconds.

| One wording | Hits | p50/p95 ms | Calls | Tokens | Bytes | Peak | CPU |
|---|---:|---:|---:|---:|---:|---:|---:|
| Off | — | 1049.49 / 1267.50 | 12 / 12 | 108 / 4212 / 648 | 0 | 835464 | 0.547 |
| Embedding | 11/12 | 819.41 / 1493.07 | 1 / 12 | 9 / 4212 / 640 | 4743 | 729587 | 0.375 |
| Retrieval | 11/12 | 805.72 / 918.85 | 1 / 12 | 9 / 4212 / 640 | 101 | 725885 | 0.375 |
| Answer | 11/12 | 68.90 / 889.98 | 1 / 1 | 9 / 351 / 50 | 365 | 362411 | 0.234 |

| Six wordings | Hits | p50/p95 ms | Calls | Tokens | Bytes | Peak | CPU |
|---|---:|---:|---:|---:|---:|---:|---:|
| Off | — | 802.22 / 924.91 | 12 / 12 | 118 / 4222 / 644 | 0 | 835805 | 0.562 |
| Embedding | 6/12 | 804.88 / 897.54 | 6 / 12 | 59 / 4222 / 646 | 28391 | 818309 | 0.375 |
| Retrieval | 6/12 | 753.97 / 1015.15 | 6 / 12 | 59 / 4222 / 641 | 606 | 793713 | 0.406 |
| Answer | 6/12 | 433.77 / 806.38 | 6 / 6 | 59 / 2111 / 327 | 2277 | 605167 | 0.375 |

All 96 substantive responses passed the expected status, five-day string
and matching version/quote check. This simple assertion cannot grade general
faithfulness. Hits replay the first generation, so repeated successes are
not independent quality observations. No byte figures include Python object
overhead or timer handles. The retrieval fixture contains just one chunk.

## Interpretation

With 91.7% reuse, embedding and retrieval each avoided 11 calls, answer
reuse avoided 22. At 50% they avoided 6, 6 and 12 respectively. With six
wordings, embedding reuse saved calls while median latency barely changed.
Retrieval p95 got worse. The largest observed benefit came from skipping
generation. Answer p50 fell 93% for identical requests and 46% for six
wordings. At 50% the median averages the two middle observations and may
describe neither a hit nor a miss. Nearest-rank p95 is the slowest request
in these small samples. Model warm state and machine load varied across
arms. Do not extrapolate these timings or hit rates to production.

Keep caches off by default. Consider a synthetic public FAQ pilot with
answer caching only after reviewing privacy and first-answer accuracy.
Use checks/test_cache.py for controlled concurrent publication, deletion
during a hit, rollback, model switch, cross-business requests, authorization
and quota regressions. Those tests use real PostgreSQL and mock providers.
See [ADR 0014](../architecture/0014-exact-cache.md).

Next measure unrelated queries, many KBs, staggered bursts and simultaneous
cold misses across replicas. What fraction of requests must repeat before
saved generation time outweighs the cost of the lookup and validation?

## Independent API instances

Run `uv run pytest checks/test_cache.py -k independent` on isolated QA.
Two FastAPI lifespans with separate event loops, connection pools, caches
and mock transports share the same PostgreSQL database. Both warmed a
five-dollar answer and served one hit each, making two generation calls
for four requests. A single shared cache could have needed just one call.
After a replacement through the first instance, both generated the new
eight-dollar answer and cited the replacement version. Deactivation returned
404 on the second instance. Reactivation forced a miss. Withdrawal left
zero sources on the second instance and on a fresh third lifespan. Neither
generated after withdrawal. This exercises database coordination in one
Python test process. It does not measure network partitions or cluster load.
