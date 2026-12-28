# z20 Qwen4 cache measurement (#112) — work in progress

This standalone [#112](https://github.com/brunoorsolon/redrock/issues/112) record belongs to [#99](https://github.com/brunoorsolon/redrock/issues/99) and uses the [shared #106 replay](qwen4-cache-replay.md). No live measurement is recorded yet. This does not revise the historical RTX 3080 results or change the engine, adapter, or installation.

The planned comparison uses the reviewed [#136 source](https://github.com/brunoorsolon/redrock/tree/28070e71b6a662317aee10aac5a2e0317168c8e7) with the retained CUDA 86 build and original #108/011 adapter and inputs. It separates the zero-parking replay, bounded one-slot parking, and the 20 retained edit-miss diagnostics. Each batch needs fresh opening and closing [#87 integrity checks](https://github.com/brunoorsolon/redrock/issues/87). The historical first results and private payloads are not replaced or published. A private execution harness and its exact plan require independent review before hardware admission.

| Question | Current result |
| --- | --- |
| Numerical fidelity | Not assessed; the integrity gate is not a numerical equivalence test. |
| Engine/protocol/cache correctness | Unmeasured on the real pair. |
| Operational stability and timings | Unmeasured. This is not an endurance qualification. |
| Model capability | No new grade; retained misses are attribution probes. |
