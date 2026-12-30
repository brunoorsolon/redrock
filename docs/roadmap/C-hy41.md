# C · Hy4.1 Flash

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/C-hy41.md)

**Reopened 2026-12-30 for native GGUF text serving.** The [earlier decision](../qualification/hy41-decision.md) concerns the legacy SQ-64 input contract. Keep that engine and the standalone control separate. This does not reopen the [edited-prefix experiment](B-prefix.md).

The [native candidate](../NATIVE-GGUF.md#tencent-hy41-flash) uses [Strata’s shared HIP/CUDA runner](https://github.com/Niko1221/Strata/tree/60ae5d102c20aa51bde0eeb77ab4cb21d935973b/engine/src/hy4flash/run) and the [AngelSlim IQ2_CH pair](https://huggingface.co/AngelSlim/Hy4.1-flash-GGUF/tree/6e4532ba75ed34cb38480222dc72836f37a4693e). The separate child is `strata-hy41-gguf`. The adapter uses shard one for vocabulary and supplies shard two explicitly. Verify model bytes, token IDs, real generation, streaming and cancellation separately on hardware.

### Original investigation

| Work | Disposition |
| --- | --- |
| C1 | [CPU feasibility](../qualification/hy41-c1.md) separated the GGUF control from the native artifact requirements. |
| C2 | [R9700 diagnostic](../qualification/hy41-c2.md) exercised load, text and streamed tool continuation. |
| C3 | [Standalone results](../qualification/hy41-c3.md): 36/36 graded results and a separate crash at 196,608 context. |
| C4 | [Native work stopped](https://github.com/brunoorsolon/redrock/issues/113#issuecomment-8141745702) at the native input contract. |
| C5 | [Recommendation and reconstruction](../qualification/hy41-decision.md) published in [#139](https://github.com/brunoorsolon/redrock/pull/139). |
