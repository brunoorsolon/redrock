# D · Mistral 5 Nano: is the standalone control enough?

[Roadmap](README.md) · Source: [#98](https://github.com/brunoorsolon/redrock/issues/98) · [Hardware and evidence rules](evidence.md)

**Standalone path available; Redrock comparison parked.** [#88](https://github.com/brunoorsolon/redrock/issues/88#issuecomment-8122061454) demonstrated useful retrieval at 196,608, not a coding grade. Route #98’s comparative study to Kopernik if the operator wants it. Reconsider a Redrock integration only for a distinct, reusable upstream path.

> [Historical scope](README.md#specifications) below preserves the original tests and work IDs, not instructions to start them.

The exploration and comparative study were separate decisions. Neither authorized a port.

## Inputs to verify

The [published GGUF card](https://huggingface.co/ggml-org/NemoChonk-Nano-95B-A7B-Preview-GGUF/blob/f3fb9c7ea5b4f026692ac12c81666e7692a6ed2b/README.md) describes 95.2B parameters, 6.7B active, MXFP4 routed experts and Q8_0 for other quantizable tensors. The proposed text input is `NemoChonk-Nano-95B-A7B-Preview-MXFP4.gguf` at that revision: 53,382,640,032 bytes, publisher SHA-256 `ddd9c24d20d8d7b0d7c0a0f20a57f547eb09296ad45817645e0c3a2baa1d6347`. Verify all bytes before use and retain the [license and attribution](https://huggingface.co/ggml-org/NemoChonk-Nano-95B-A7B-Preview-GGUF/blob/f3fb9c7ea5b4f026692ac12c81666e7692a6ed2b/LICENSE.md). Internal evaluation does not authorize deployment.

Verify ancestry of [llama.cpp #35028](https://github.com/ggml-org/llama.cpp/pull/35028) and [#35052](https://github.com/ggml-org/llama.cpp/pull/35052) when pinning a separate upstream build. Freeze tokenizer, effective template, runtime and backend. Keep the Redrock gitlink unchanged. No projector, MTP sidecar, multi-GPU or concurrent serving.

## Proposed work

| ID | Requires | Result |
|---|---|---|
| D1 | #88 scheduling gate | CPU: check format, dispatch versus fallback, host residency, temporary allocations, KV and disk. Decide if an isolated control can run safely. |
| D2 | D1 feasible and authorized | Run #88’s single 8,192-capacity R9700 diagnostic with MTP off. Record load, usable output, CPU offload, prompt speed, generation, memory, swap and I/O. |
| D3 | D2 viable | Start at the highest eligible occupied coding rung down to 98,304. Conclude #88 with a recommendation. For a useful baseline, separately compare the full graded core with Qwen4 and Hy4 on the same host. |
| D4 | D3 or documented stop | Recommend standalone use, deferral or a separate native proposal with a bounded source, operator, packaging, numerical and HTTP proof plan. |

## Acceptance and stops

An 8K reply, a compile or reserving a cache is not coding evidence. Demonstrate occupied retrieval, streamed output, applicable reasoning separation, a passing file-changing task, tool results, limits, cancellation followed by a clean turn and restart. Record failures, first results, cold/warm differences and actual cache counters. Score only a complete comparable set under the [frozen protocol](../qualification/comparison-protocol.md). If a required setting is unsupported, report it before grading. No passing rung at or above 98,304 means unqualified for coding here.

A separate CUDA compatibility trial on z20 is optional. Even ideal use of all 20 GiB leaves roughly 30 GiB of weights elsewhere before KV, scratch and reserves. Measure the actual kernel path and CPU work. A CUDA trial cannot finish D2 or D3.
