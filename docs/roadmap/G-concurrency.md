# G · Request isolation

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/G-concurrency.md)

[Concurrency](https://github.com/brunoorsolon/redrock/issues/11) keeps one active request by default. [Opt-in parallel serving](../BATCHING.md) reuses the supported child BGEN protocols through the existing adapter queue. Loopback CPU fixtures check overlapping output, request and slot ownership, cancellation, failure and reported capacity. No concurrent performance or hardware result is claimed.
