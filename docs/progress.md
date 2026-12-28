# Development tracker

[Staging verification](staging.md) covers Bitwarden verification, bounded evaluation batches, keyword misses and HTTPS recovery. Independent review and live qualification remain open.

The [learning guide](learning.md) covers the original MVP. Continue in order
using the [experiment index](experiments/README.md) and the current notes here.

| Area | Implemented | Remaining work |
|---|---|---|
| Concurrent inference | [Local single-flight, bounded deadlines and mixed load](experiments/008-mixed.md) | Isolated provider queue and saturation tests |
| Integration | [Bound keys, provisioning and anonymous question contract](bookings.md) | [Release blockers](architecture/0015-integration.md#release-blockers) |
| Repeated requests | [Early clarification](experiments/006-repeated.md), [exact cache comparison](experiments/007-cache.md), [revision checks](architecture/0014-exact-cache.md) and [independent API instances](experiments/007-cache.md#independent-api-instances) | Sustained multi-process traffic and first-answer quality |
| MVP chat | [Stateless questions](architecture/0013-stateless.md) and [clarification replay](experiments/005-stateless.md) | Measure ambiguous and self-contained questions across languages |
| Answer quality | [Attribution and partials](experiments/009-independent.md), [single-intent evaluation](experiments/010-intent.md), [format-tolerant validation, refusal codes and qualification recovery](architecture/0018-grounding-diagnostics.md) | Fresh independent review of the corrected candidate, then [live qualification](experiments/011-false-refusals.md), [known validator limitations](grounding-limitations.md), related requests, conditional refusals and broader attribution coverage |
| Data lifecycle | [Withdrawal, recovery, audited purge and bounded PDF parsing](architecture/0011-retention.md), [concurrent withdrawal test](experiments/005-stateless.md#concurrent-withdrawal-drill) | Reconcile legacy replicas and test staging Storage |
| Retrieval | [Windows, dimensions and thresholds](experiments/003-retrieval.md) | Larger corpus and new blind split before changing defaults |
| Operations | Docker, RLS, [tenant usage and admission](architecture/0012-usage.md), [load and recovery](experiments/004-operations.md), [Bookings contract](bookings.md) | Mixed traffic, full staging recovery and Bookings validation |

Do not treat individual demonstrations or small evaluation sets as production
assurance. Make future deployment decisions separately.
