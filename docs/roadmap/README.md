# Redrock roadmap

**Integrate existing upstream capabilities. Fix demonstrated defects. Leave machine and model evaluation to Kopernik.** [Accepted scope](../adr/0001-upstream-first.md) · [Official upstreams](../../UPSTREAM.md#official-upstreams) · [Evidence terms](../../CONTEXT.md) · [Tracker](https://github.com/brunoorsolon/redrock/issues)

## Choose the next assignment

1. **Start with the gaps below, not the available GPU.** First compare the retained DeepSeek V4 and V4.1 paths with the actual upstream entry points and supported files. Check the five feeds only where relevant. Identify what is already selectable, what is merely disabled and what is missing. This is a source comparison, not a download, port or benchmark.
2. **Recommend the smallest useful change.** For a specific capability, cite the upstream revision, known working format, companion files, backend, license, local entry point, missing link and proposed verification. Prefer packaging an existing implementation over adapting a different quantization. If none fits, record the gap and a concrete reason to revisit it. Stop there.
3. **Maintain the supported paths.** Prioritize reproducible engine defects, build and protocol compatibility and upstream fixes over new features. Keep the affected checks and [release requirements](../../RELEASING.md). Use [hardware admission](evidence.md) only for an explicitly authorized claim that needs a device.

## Capability inventory

This is the starting inventory, not a claim about the latest upstream heads. The [builder](../../tools/redrock.py) defines selectable engines; an inherited setup guide does not. Update a row when an integration or its evidence changes.

| Capability | Redrock path | Evidence and remaining boundary |
|---|---|---|
| Qwen3.8 Flash-Next | Integrated: `strata` | [Accepted 1.0.0 baseline](../../releases/1.0.0.md), exact R9700 configuration only. |
| Qwen4 | Integrated: `strata-poly-qwen4` | [HIP](../qualification/qwen4-http.md) and [CUDA](../qualification/qwen4-rtx3080.md) runtime records. Distinguish original and corrected cache builds. |
| Inkling 2 Mini Old_Support | Integrated: `strata-ik2` | [Qualified R9700 text path](../INKLING_MINI_HIP.md). No inference about other backends or modalities. |
| Inkling 2 Mini mainline GGUF | Integrated: `strata-poly-qwen4` | [Exact text input and launch](../INKLING_MINI_MAINLINE.md). CUDA build, pre-GPU dispatch and adapter CPU fixtures; real model execution is unverified. |
| Hy4 Flash | Integrated: `strata-hy4` | [R9700 SQ-64 and linked Engram-Q8](../qualification/hy4-http.md). Not Hy4.1. |
| DeepSeek V4 Flash 0731, GLM 5.3 Flash, Qwen3.6, Gemma 4 MoE and LFM2 MoE | Integrated architectures: `strata-poly` | [Exact text inputs, launch and evidence](../strata-poly-models.md). CUDA `86` package built; upstream model runs and CPU adapter fixtures are not Redrock runtime or hardware qualification. |
| DeepSeek V4.1 Flash 1017 | Integrated: [`strata-dsv41`](../DEEPSEEK41-1017.md) | Pinned Unsloth `UD-Q8_K_XL` text path. Build and synthetic contract checks are not Redrock inference evidence or compatibility with 1214 or EXL3. |
| DeepSeek V4.1 Flash 1214 GGUF | [Evaluated; not integrated](../DEEPSEEK41-1214.md) | Both candidate runners require EXL3 code at GGUF startup. Standalone llama.cpp has the documented ISTA input path; Maya upstream has the separate packed Maya-M path. |
| Hy4.1 Flash and Mistral 5 Nano | Separate llama.cpp paths, not integrated Redrock engines | [Hy4.1 decision](../qualification/hy41-decision.md) and [Mistral exploration](https://github.com/brunoorsolon/redrock/issues/88#issuecomment-8122061454). Use the existing runtime unless a distinct upstream integration is justified. |

## Specifications

The linked A–G plans preserve all 30 original work items and their evidence. **The dispositions here supersede their scheduling instructions.** They do not reopen completed work, transfer tickets, waive acceptance criteria or authorize closing a partially delivered spec.

| Track | Decision now | Next action or stop condition |
|---|---|---|
| [A · Reliability](A-reliability.md) · [#95](https://github.com/brunoorsolon/redrock/issues/95) | Preserve [#146](https://github.com/brunoorsolon/redrock/pull/146), including the failed Hy4 recovery criterion. | Retain targeted regressions. Future routine endurance belongs in Kopernik. |
| [B · Hy4 prefix reuse](B-prefix.md) · [#96](https://github.com/brunoorsolon/redrock/issues/96) | Keep the [B1–B2 evidence](https://github.com/brunoorsolon/redrock/issues/96#issuecomment-8152963452). No new restore position proved safe. | Park B3–B4. Revisit for an upstream solution with state ownership and fallback evidence, not a speculative algorithm. |
| [C · Hy4.1](C-hy41.md) · [#97](https://github.com/brunoorsolon/redrock/issues/97) | Decision delivered in [#139](https://github.com/brunoorsolon/redrock/pull/139). Standalone control only. | Native path stopped. Reconsider when upstream provides a compatible licensed loader and inputs. |
| [D · Mistral](D-mistral.md) · [#98](https://github.com/brunoorsolon/redrock/issues/98) | [#88](https://github.com/brunoorsolon/redrock/issues/88) established standalone feasibility. Park the Redrock comparison campaign. | Operator may compare models through Kopernik. No native port implied. |
| [E · Qwen4](E-qwen4.md) · [#99](https://github.com/brunoorsolon/redrock/issues/99) | Preserve the [CUDA record](../qualification/qwen4-z20-cache-measurement.md), including the failed append comparison. HIP remains unmeasured. | Defer standalone [#110](https://github.com/brunoorsolon/redrock/issues/110). Use the replay for an affected cache change, a HIP symptom or an explicit verification claim. |
| [F · DeepSeek](F-deepseek.md) · [#9](https://github.com/brunoorsolon/redrock/issues/9), [#10](https://github.com/brunoorsolon/redrock/issues/10) | Keep the [host feasibility estimates](../qualification/deepseek-v41-feasibility.md) separate from software support. | Inventory GGUF and EXL3 independently. No acquisition, original kernel work or operator trial by default. |
| [G · Concurrency](G-concurrency.md) · [#11](https://github.com/brunoorsolon/redrock/issues/11) | Keep serial defaults. | Check upstream admission, real overlap and isolation first. No scheduling redesign without a separate decision. |

## How to use the tracker

Use existing issues and check live dependencies before starting. A ready label, an older breakdown or a historical host plan does not override the scope decision. For parked work, record a relevant upstream change or an explicit owner exception before resuming. Preserve branch-only evidence as such until promoted. Do not equate an open issue with missing implementation.

Where installed, `/deliver <spec-number>` takes one approved, decomposed specification. Follow the [tracker contract](../agents/issue-management.md); reconcile scope changes before claiming delivery. Preserve [prior results](../qualification/r9700-coding.md) and distinguish [technical verification from operator qualification](../qualification/README.md).
