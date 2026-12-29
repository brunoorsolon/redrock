# G · Request isolation

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/G-concurrency.md)

[Concurrency](https://github.com/brunoorsolon/redrock/issues/11) is deferred. The [adapter](../../frontend/strata_context.cpp) serves one active request. Native batch commands alone do not provide isolated HTTP streams.

| Work | Disposition |
| --- | --- |
| G1 | Revisit only for a concrete consumer need and a maintained upstream path with real overlapping decode. |
| G2 | Isolation would require ownership checks for events, state, cancellation and child failure. |
| G3 | No scheduler or multi-slot HTTP contract is integrated. |
| G4 | No concurrent performance or hardware result is claimed. |
