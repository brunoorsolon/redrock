# Qwen4 CUDA endurance on z20 (#108)

## Corrected endurance only

[Attempt 011](https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8138143764) completed **80 cycles in 7,241.650 seconds** after warm-up on one adapter/engine pair. The separate intentional engine kill and replacement test passed. Both 14 GiB RAM checks reported zero differing blocks. Peak sampled device memory was 17,271 MiB; samples cannot rule out shorter excursions.

This applies to the [corrected Qwen4 engine](https://github.com/brunoorsolon/redrock/pull/136) at `28070e71b6a662317aee10aac5a2e0317168c8e7`, RTX 3080, 131,072 context, one slot and drafting off. Before warm-up the [33,871-token edit](../qwen4-rtx3080.md#edited-prompt-cache-diagnostic-108) matched cold execution with 32,768 tokens reused. Other variants missed the task rubric; [attribution remains incomplete](../qwen4-z20-cache-measurement.md). This is not a general numerical equivalence result or a model grade.

## Evidence and replay

The [pilot runbook](https://github.com/brunoorsolon/redrock/blob/3b8dfcbf068cd2af910655c145af05402aacb85a/docs/qualification/qwen4-rtx3080/soak.md) records the historical limits, control sequence and attempt rules. Attempt 002 remains untrusted. Attempts 008, 009 and 010 reproduced, isolated and checked the fix respectively; they are not additional endurance windows. Use each attempt’s own recorded revision for replay.

The [011 harness](https://github.com/brunoorsolon/redrock/tree/d5f3a2f8d52d4ba0b351ef90f15c9b85be3e53a1/docs/qualification/qwen4-rtx3080) requires the private trace and logs. Verify them against the [published digests and replay instructions](https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8138143764); the receipt SHA-256 is `544b7ba8e13de6934853332873d00b733e086383e59e0f382d4aa01d79531ef9`. No model or GPU is needed to replay a retained trace.
