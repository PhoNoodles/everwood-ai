# Development tracker

The [learning guide](learning.md) covers the original MVP. Continue in order
using the [experiment index](experiments/README.md) and the current notes here.

| Area | Implemented | Remaining work |
|---|---|---|
| Answer quality | Paired runs on workshops and held-out industries, stronger evidence checks | Broader attribution and false refusals |
| Data lifecycle | [Withdrawal, recovery, audited purge and bounded PDF parsing](architecture/0011-retention.md) | Reconcile legacy replicas and test staging Storage |
| Retrieval | [Windows, dimensions and thresholds](experiments/003-retrieval.md) | Larger corpus and new blind split before changing defaults |
| Operations | Docker, RLS, [tenant usage, shared admission and recovery](architecture/0012-usage.md) | Load, restore and integration contract |

Do not treat individual demonstrations or small evaluation sets as production
assurance. Make future deployment decisions separately.
