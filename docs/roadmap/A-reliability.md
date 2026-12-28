# A · Continuous server reliability

[Roadmap](README.md) · Source: [#95](https://github.com/brunoorsolon/redrock/issues/95) · [Hardware and evidence rules](evidence.md)

**Measurement complete.** [PR #146](https://github.com/brunoorsolon/redrock/pull/146) records two passing uninterrupted windows: [80 Qwen4 CUDA cycles and a separate restart pass](https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8138143764), and [90 Hy4 HIP cycles with a failed recovery criterion](https://github.com/brunoorsolon/redrock/issues/111#issuecomment-8158524365). The Hy4 replacement replied and cleaned up, but 35 → 27 threads exceeded the frozen ±4 tolerance. Preserve the failure; it is not proof of a leak. Keep regression fixtures here. Future routine soaks and optional A5 grading belong in Kopernik.

> [Historical scope](README.md#specifications) below preserves the original tests and work IDs, not instructions to start them.

**Question:** Can one adapter and one engine serve a mixed workload for hours without leaking state or resources? The [Hy4 ledger](../qualification/report-cards/hy4-redrock-hip/attempts.json) records 252 native requests across 58 attempts with requests, but no more than 16 within an attempt. The longest attempt lasted about 32 minutes. The [coding driver](../qualification/qwen4-hip-control/run.py) starts a separate server per task. Adding more tasks does not test the lifetime of one server.

## Proposed work

| ID | Requires | Result |
|---|---|---|
| A1 | — | CPU-only repeatable request cycles. Correlate client calls, native completion, process identity and follow-up. Detect a wrong reply and a stalled response. |
| A2 | A1 | Exercise admission, telemetry, bounded shutdown and recovery under injected faults. Reproduce the verdict from recorded evidence. |
| A3 | A2 and verified z20 integrity | Run the bounded historical-edit diagnostics first, then [corrected-build endurance](../qualification/qwen4-rtx3080/soak.md#corrected-endurance-only) on the exact Qwen4 CUDA configuration. Require a final-binary cache comparison before warm-up; earlier diagnostics do not qualify it. No cumulative execution expiry; retain guarded phase limits, scratch retention and both #87 checks. Report the four independent qualification verdicts for that configuration only. |
| A4 | A2, independent of A3 | Test the [9 GiB expert-arena Hy4 setup](../qualification/hy4-http.md) on the R9700. Record Qwen4 separately if tested. |
| A5 | Separate value decision | Optional quality study. It does not block or substitute for A1–A4. |

## What counts as a pass

Apply the [qualification policy](../qualification/README.md#decide-whether-to-continue-a-soak) to both hardware arms. Mix representative coding conversations with targeted stress probes. Replay must distinguish an ordinary wrong answer followed by a healthy turn from a stale or misrouted reply. The former counts against task quality; the latter fails correctness. Keep exact expected replies in the deterministic fake-engine controls. Report cache correctness and model quality separately from uptime.

- Reuse the [adapter fixtures](../../frontend/tests/e2e.sh), [conversation cases](../../tools/conversation_cache_http_smoke.py) and [monitoring](../qualification/hy4-http/run.py). Prove detection of stale replies, missing completions, a leaked worker, rising memory and an unexpected child restart with bounded synthetic inputs.
- Proposed minimum: warm up once, then **two uninterrupted hours and ten complete cycles** with the same adapter and child. Record PID and start identity. Alternate short and long requests, a tool round trip, exact extension, edited tail, context refusal, and cancellation in prefill and decode. After each interruption, verify the next request completes on the same pair with the right context, request identity and terminal event. Score its generated answer separately. An unexpected exit, timeout, nonfinite output, stale result or failure to recover fails the run. Missing telemetry or an incomplete window cannot pass.
- Freeze latency bounds, sample interval, warm-up, growth tolerance and limits before the run. Compare idle points at equal occupancy across cycles. Report private and mapped memory, RSS, group and device peaks, descriptors, threads, swap, I/O and first-token latency. Distinguish initial cache growth from unbounded growth.
- After the uninterrupted interval, test intentional failure and restart separately. Require bounded cleanup, no orphaned scope, memory back within the declared baseline tolerance and a new request that completes correctly through the replacement pair. Verify routing and completion independently of answer quality. Publish duration and cycle count, not a blanket claim of production stability.

For A5 preserve the core grade. At 98,304 context run `hard-queue`, `hard-stock` and `hard-speed` with seeds 7–9. Score only the complete nine-run set. Run `hard-pack` and `hard-route` once with seed 7 and report results separately without points. A CUDA result cannot extend the measured Hy4 HIP card.
