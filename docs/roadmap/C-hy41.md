# C · Hy4.1 Flash: evaluate before porting

[Roadmap](README.md) · Source: [#97](https://github.com/brunoorsolon/redrock/issues/97) · [Hardware and evidence rules](evidence.md)

**Decision delivered in [#139](https://github.com/brunoorsolon/redrock/pull/139).** The [standalone control](../qualification/hy41-decision.md) earned 100/100 at the scored floor but crashed at 196,608. Neither is evidence about native Redrock. Keep the existing Hy4 path. Revisit Hy4.1 only with a compatible upstream implementation and licensed text weights plus linked Engram; do not commission a converter by default.

> [Historical scope](README.md#specifications) below preserves the original tests and work IDs, not instructions to start them.

**Decision:** retain Hy4, recommend a separate llama.cpp control, or justify adapting a retained native engine. The [Hy4 baseline](../qualification/hy4-http.md) stands; its optional hard jobs are not a prerequisite.

## Compatibility questions

- Tencent’s [Hy4](https://huggingface.co/tencent/Hy4-flash/tree/d88c9dfd96ba4f2e6b92adba0b8e8f1c8696f959) and [Hy4.1](https://huggingface.co/tencent/Hy4.1-flash/tree/e08355106a4203e212bc512c809912a28d2509ff) share 42 layers, width 3,072, 512 routed experts, top 16, 120,832 vocabulary entries and identical tokenizer bytes. The text config changes `engram_fp8_embedding` from true to false. The drafter differs, and the newer template accepts `high` and `no_think` but not `max`. The [adapter](../../frontend/strata_context.cpp) can request `max`. Check rejection and actual rendering instead of silently changing the workload.
- The [Strata distribution inspected](https://huggingface.co/strata-engine/Hy4.1-Flash-Strata/tree/6b6d5cd2c49537889a02722ad0efda13324aa856) offers a drafter and visual companion, not the tiered text trunk and linked Engram shard required by the [native loader](../../src/hy4flash/run/hy4_gpu_model.hip.h). Never substitute Hy4’s shard based on geometry alone.
- Candidate control: [Serveurperso Hy4.1 Q2_K_XL](https://huggingface.co/Serveurperso/Hy4.1-flash-GGUF/tree/f5e9853bb5456fef209ac82121a1ef308385d9d8), 127,144,956,416 bytes, publisher SHA-256 `86827008018bbe43f3bf709c834b1b9ec4752e6f55189047d329b15b64c306d0`. Its tensor-type map and [Hy4’s](https://huggingface.co/Serveurperso/Hy4-flash-GGUF/tree/464fd7168644641a12baba1bba812bb30ae959e4) share 846 names but differ at 123 type assignments. Compare configurations, not model generations in isolation. Metadata is not local verification.

## Proposed work

| ID | Requires | Result |
|---|---|---|
| C1 | — | [CPU feasibility record](../qualification/hy41-c1.md): artifact identities, licenses, template, Engram, expert codecs, CPU/HIP placement, KV growth and staging. Separate control and native decisions. |
| C2 | Bounded C1 control proposal, pre-run admission gates and separate prior authorization | [Bounded R9700 control diagnostic](../qualification/hy41-c2.md): verified load, text and streamed tool-result continuation in a single 4K slot. Not a qualification result. |
| C3 | Viable C2 | [R9700 qualification](../qualification/hy41-c3.md): 36/36 graded results and a separate upper-rung engine failure. Keep Hy4 for daily use; retain the standalone control. The native input gate remains closed. |
| C4 | C3 positive decision and bounded native path | [Stopped at the licensed input gate](https://github.com/brunoorsolon/redrock/issues/113#issuecomment-8141745702); no native package or run. |
| C5 | C4 if pursued, otherwise the last evidenced decision | [Final recommendation and exact reconstruction](../qualification/hy41-decision.md): keep measured Hy4 for daily use and retain Hy4.1 as a separate standalone control. |

## Acceptance and stops

Use the [upstream policy](../../UPSTREAM.md) and [comparison protocol](../qualification/comparison-protocol.md). Freeze eligibility, prompt IDs, settings and limits before scoring. Require real streaming, reasoning, tool-result use, limits, cancellation/recovery and restart. Include edits as well as fresh prompts. Separate numerical correctness from task grades. Different weights cannot supply a reference noise floor.

Unsafe placement, missing licensed inputs or an incompatible loader need a reproducible explanation and revisit conditions. A new graph, wholesale import or unbounded conversion stops the native path without invalidating a working control. Exclude vision, drafting, concurrency, stock Strata execution and activation. z20 can do C1; the R9700 owns the primary measurements.
