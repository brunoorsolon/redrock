# G · Request isolation

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/G-concurrency.md)

[Concurrency](https://github.com/brunoorsolon/redrock/issues/11) keeps one active request by default. [Opt-in parallel serving](../BATCHING.md) reuses the supported child BGEN protocols through the existing adapter queue. [Standalone CPU integration proof](../BATCHING.md#reproduce-the-controlled-http-check) checks overlapping continued output, reported capacity, cancellation and slot reuse, and child death followed by a fresh launch for each retained BGEN wire variant. Existing checks cover tool and usage isolation and timeout/framing failures. Serial fixtures cover the unchanged `GEN` path and its reported draft and reuse counters. No concurrent performance, cache fidelity, or hardware result is claimed.
