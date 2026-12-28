# G · Isolate concurrent requests before measuring throughput

[Roadmap](README.md) · [Hardware and evidence rules](evidence.md) · Source: [#11](https://github.com/brunoorsolon/redrock/issues/11). **Critical:** routing or slot reuse can disclose another request’s data. Opt in explicitly. Keep single-request defaults, cache and supported speculation unchanged.

**Upstream check only.** Look for an existing engine and protocol that admit overlapping decode with isolated routing, state and cancellation. If absent, document the gap and keep serial behavior. Do not start a scheduler or serving-stack rewrite. Any future integration still needs the isolation and failure tests below.

> [Historical scope](README.md#specifications) below preserves the original tests and work IDs, not instructions to start them.

## Proposed work

| ID | Requires | Result |
|---|---|---|
| G1 | — | CPU: inspect the [protocol](../PROTOCOL.md), [engine adapter](../../frontend/engine.hpp) and [request handler](../../frontend/strata_context.cpp). Select a backend with real admission and overlapping decode. Record negotiated capacity, refusal and safe serial behavior. |
| G2 | G1 | Drive the real adapter with a controllable child. Exercise request identity and terminal-state ownership under interleaved streams, malformed events, cancellation and death. |
| G3 | G2 and capable backend | Implement explicit opt-in, negotiated capacity and bounded queuing. Prove a canceled or failed slot cannot deliver events to the next owner. |
| G4 | G3 | One authorized real backend at a time: demonstrate actual overlap, correctness and isolated versus concurrent performance. |

## Acceptance and integration proof

Send distinct synthetic canaries, prompts, tool calls, output limits, stop strings and parsers through two simultaneous HTTP streams. During admission of B, interleave A’s tokens with B’s intermediate completion. Each client gets only its own stream, one final outcome and accurate usage. An intermediate acknowledgment is not terminal. A queued request must progress or receive a bounded refusal.

Cancel a client during admission, prefill and decode. Disconnect it, reuse the slot and deliver a delayed event from the previous owner. The survivor and replacement must remain uncontaminated. Cover cache separation, stale usage, failed tool parsing, engine death with active requests, restart and a clean turn. Any cross-talk blocks delivery. Use no private prompts.

Reject unsupported capacity or expose a truthful serial fallback. Multiple sockets and serialized replies are not concurrent decode. Test reduced capacity, memory refusal, fairness, cleanup and single-request behavior. Require independent critical full-diff review with failure and recovery evidence.

On the first real target, compare one slot with two under fixed prompts, context, placement, reuse, sampling, cache and drafting. Report active slots, aggregate throughput, latency per client, generation rate, memory and slowdown. Do not equate greedy variability with a routing failure: prove isolation through identities and canaries.

z20 can cover G1–G2 and potentially qualify one CUDA setup. Check actual slot support and memory first: Qwen4’s previous single-request peak of 17.26 GiB leaves little room for extra KV. A smaller CUDA test is not a coding claim. Any HIP claim needs its own live G4. No automatic batched MTP, extra GPUs, replacement serving stack or production activation.
