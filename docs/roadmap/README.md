# Redrock roadmap

**Integrate existing upstream capabilities. Fix demonstrated defects. Leave machine and model evaluation to Kopernik.** [Accepted scope](../adr/0001-upstream-first.md) · [Official upstreams](../../UPSTREAM.md#official-upstreams) · [Evidence terms](../../CONTEXT.md) · [Tracker](https://github.com/brunoorsolon/redrock/issues)

## Maintenance priorities

1. Keep the [published engine matrix](../../README.md#choose-an-engine), [builder recipes](../../tools/redrock.py) and [release targets](../../ci/release_targets.py) aligned. Fix reproducible build, loading, tokenization and serving failures first.
2. For a requested capability, identify a maintained implementation, exact inputs and backend coverage. Apply the [technical decision criteria and human responsibilities](../adr/0001-upstream-first.md#who-owns-the-result). Prefer one coherent integration over a new graph, kernel or fork. The [source inventory](../upstream-capabilities.md) is a dated starting point, not a queue.
3. Test the changed contract. Keep hardware evidence specific to the tested inputs. Model comparisons and recurring operator tests belong to Kopernik.

## Capability inventory

Use this table to find evidence. For downloads, files and launch commands, see [the user guide](../README.md). [Release preflight](https://github.com/brunoorsolon/redrock/pull/168) compiled all 16 engine/target combinations and checked archive contents. It did not qualify the binaries on hardware.

| Capability | Redrock path | Evidence and remaining boundary |
|---|---|---|
| Qwen3.8 Flash-Next | Integrated: `strata` | [Accepted 1.0.0 baseline](../../releases/1.0.0.md), exact R9700 configuration only. |
| Qwen4 | Integrated: `strata-poly-qwen4` | [HIP](../qualification/qwen4-http.md) and [CUDA](../qualification/qwen4-rtx3080.md) runtime records. Distinguish original and corrected cache builds. |
| Inkling 2 Mini Old_Support | Integrated: `strata-ik2` | [Qualified R9700 text path](../INKLING_MINI_HIP.md). No inference about other backends or modalities. |
| Inkling 2 Mini mainline GGUF | Integrated: `strata-poly-qwen4` | [Exact text input and launch](../INKLING_MINI_MAINLINE.md). CUDA build, pre-GPU dispatch and adapter CPU fixtures; real model execution is unverified. |
| Hy4 Flash | Integrated: `strata-hy4` | [R9700 SQ-64 and linked Engram-Q8](../qualification/hy4-http.md). Not Hy4.1. |
| DeepSeek V4 Flash 0731, GLM 5.3 Flash, Qwen3.6, Gemma 4 MoE and LFM2 MoE | Integrated architectures: `strata-poly` | [Exact text inputs, launch and evidence](../strata-poly-models.md). HIP and CUDA builds; upstream model runs and CPU adapter fixtures are not Redrock runtime or hardware qualification. |
| DeepSeek V4.1 Flash 1017 | Integrated: [`strata-dsv41`](../DEEPSEEK41-1017.md) | Pinned Unsloth `UD-Q8_K_XL` text path. Build and synthetic contract checks are not Redrock inference evidence or compatibility with 1214 or EXL3. |
| DeepSeek V4.1 Flash 1214 GGUF | Integrated: [`strata-dsv41-1214`](../DEEPSEEK41-1214.md) | Strata direct ISTA IQ2_XXS + IQ4_NL Engram, HIP and CUDA. No 1017 pack, Maya-M or external EXL3 input claim. Real-model execution unverified. |
| Hy4.1 Flash and Mistral 5 Nano | [Native text candidates](../NATIVE-GGUF.md): `strata-hy41-gguf` and `maya-nemochonk` | [Hy4.1 decision](../qualification/hy41-decision.md) and [Mistral exploration](https://github.com/brunoorsolon/redrock/issues/88#issuecomment-8122061454). Keep the standalone llama.cpp runs as controls. HIP gfx1201 and CUDA sm86 engine builds and CPU adapter fixtures only. No real-model verification. |

## Specifications

These records preserve the 30 original work IDs and their outcomes. They are not an execution queue. A deferred or retired item is not an implemented feature.

| Track | Decision now | Next action or stop condition |
|---|---|---|
| [A · Reliability](A-reliability.md) · [#95](https://github.com/brunoorsolon/redrock/issues/95) | Preserve [#146](https://github.com/brunoorsolon/redrock/pull/146), including the failed Hy4 recovery criterion. | Retain targeted regressions. Future routine endurance belongs in Kopernik. |
| [B · Hy4 prefix reuse](B-prefix.md) · [#96](https://github.com/brunoorsolon/redrock/issues/96), [#156](https://github.com/brunoorsolon/redrock/issues/156) | Exact extensions only. [Guarded rewind failed parity](../qualification/hy4-rewind-result.md); no timing result. | Revisit only with a credible fix for the state and numerical differences. |
| [C · Hy4.1](C-hy41.md) · [#97](https://github.com/brunoorsolon/redrock/issues/97) | Reopen for Strata’s GGUF loader. [#139](https://github.com/brunoorsolon/redrock/pull/139) still rules out reusing the old SQ pack. | Check the AngelSlim pair separately from the Hy4 pack on authorized hardware. |
| [D · Mistral](D-mistral.md) · [#98](https://github.com/brunoorsolon/redrock/issues/98) | Native Nano text candidate; [#88](https://github.com/brunoorsolon/redrock/issues/88) remains standalone evidence only. Flash 422B is not shipped. | Use Maya-S first for Nano. See the [separate Flash assessment](../upstream-capabilities.md#mistral-5-flash-422b) ([#173](https://github.com/brunoorsolon/redrock/issues/173)); do not infer Flash support from Nano. |
| [E · Qwen4](E-qwen4.md) · [#99](https://github.com/brunoorsolon/redrock/issues/99) | Preserve the [CUDA record](../qualification/qwen4-z20-cache-measurement.md), including the failed append comparison. HIP remains unmeasured. | Defer standalone [#110](https://github.com/brunoorsolon/redrock/issues/110). Use the replay for an affected cache change, a HIP symptom or an explicit verification claim. |
| [F · DeepSeek](F-deepseek.md) · [#9](https://github.com/brunoorsolon/redrock/issues/9), [#10](https://github.com/brunoorsolon/redrock/issues/10) | Both V4.1 text paths are integrated. The [early CPU assessment](../qualification/deepseek-v41-feasibility.md) concerns different operator inputs. | No external EXL3 input claim or default hardware campaign. |
| [G · Concurrency](G-concurrency.md) · [#11](https://github.com/brunoorsolon/redrock/issues/11) | Opt-in parallel text serving shipped in v1.4.0 via retained BGEN protocols; serial remains the default. | Controlled CPU checks cover overlap, isolation and recovery. No GPU performance or numerical fidelity claim; no scheduling redesign without a separate decision. |

## How to use the tracker

Use existing issues and check live dependencies before starting. A ready label, an older breakdown or a historical host plan does not override the scope decision. For parked work, record a relevant upstream change or an explicit owner exception before resuming. Preserve branch-only evidence as such until promoted. Do not equate an open issue with missing implementation.

Where installed, `/deliver <spec-number>` takes one approved, decomposed specification. Follow the [tracker contract](../agents/issue-management.md); reconcile scope changes before claiming delivery. Preserve [prior results](../qualification/r9700-coding.md) and distinguish [technical verification from operator qualification](../qualification/README.md).
