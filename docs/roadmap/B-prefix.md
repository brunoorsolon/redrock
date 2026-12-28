# B · Reuse shared prefixes after a conversation changes

[Roadmap](README.md) · Source: [#96](https://github.com/brunoorsolon/redrock/issues/96) · [Hardware and evidence rules](evidence.md)

**Decision: keep stock behavior.** The [opportunity analysis](../qualification/hy4-prefix-b1.md) found shared tokens, but the [state audit](../qualification/hy4-prefix-b2.md) established no safe new restore position. B3 and B4 were retired without implementation or timing. Keep exact extensions and fresh fallback. The [Strata v0.2.20 backport assessment](../qualification/hy4-upstream-rewind.md) found that its rewind bound can accept a second rewind into overwritten sliding-window rows. Revisit for a corrected upstream slice with state ownership and clean fallback, not a new cache design.

> [Historical scope](README.md#specifications) below preserves the original tests and work IDs, not instructions to start them.

**Question:** How much repeated prefill can we safely avoid on edited coding conversations? [Hy4 HTTP](../qualification/hy4-http.md) reused 40,003 of 40,020 positions for a true extension. It reused none on the modified ledger replay at 262,144 context. The middle replay took 312.69 seconds to first token versus 0.82 seconds in a different llama.cpp setup. These timings motivate an investigation, not a predicted gain.

## Proposed work

| ID | Requires | Result |
|---|---|---|
| B1 | — | [CPU evidence and replay](../qualification/hy4-prefix-b1.md): rendered token prefixes, divergence, resident positions and reuse. Estimates avoidable tokens, not wall time. |
| B2 | B1 | [CPU contract and state gate](../qualification/hy4-prefix-b2.md): no-go for restoration now; no verified safe new restore position. |
| B3 | B2 and a material opportunity | Prove the smallest safe change on one engine, from HTTP request through token protocol and cache invalidation to fresh-equivalent output. |
| B4 | B3 | Compare matched baseline and candidate traces on the R9700. Keep the change only if measured benefit and correctness both meet the declared gates. |

## Decision and proof

Trace [Hy4 serving](../../src/hy4flash/run/hy4_serve.hip.h), [graph state](../../src/hy4flash/run/hy4_graph.hip.h), the [adapter](../../frontend/strata_context.cpp) and [protocol](../PROTOCOL.md). Hy4 currently needs a pure extension. [#82](https://github.com/brunoorsolon/redrock/issues/82) changed Qwen4 only. Its opt-out is a useful control, not an existing Hy4 capability. Check which invariants of the [conversation cache](../../include/strata/core/conversation_cache.hpp) apply before reusing it.

Test edits inside and outside the sliding window, at pooled-index boundaries and across chunks. Include changed tools or templates, A/B/A, eviction, partial prefill and canceled decode. Verify matching token IDs, not text alone. Recompute from scratch when sliding-window rows, sparse indices or Engram state cannot be restored exactly. Never reuse stale or another client’s state.

Before timing, declare the trace mix, minimum useful latency reduction, maximum memory cost and fresh-path regression bounds. Compare reused and recomputed positions, prefill, HTTP latency, memory and output against a fresh run of the same tokens. Require exact greedy agreement for deterministic claims or a separately justified predeclared tolerance. Count actual reuse, not a requested cache flag.

Stop after B1 or B2 if savings are negligible, no safe restoration boundary exists or the solution needs a new engine. Record the evidence and revisit condition. No persistent disk cache or cross-client reuse. z20 can prove protocol behavior and a separate CUDA control; only the target can prove Hy4 HIP restoration and speed. Hy4.1 reuse requires checking its actual state contract.
