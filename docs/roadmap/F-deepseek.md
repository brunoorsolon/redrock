# F · DeepSeek V4.1 Flash

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/F-deepseek.md)

The [1017 pack](../DEEPSEEK41-1017.md) and [1214 direct GGUF](../DEEPSEEK41-1214.md) paths are integrated for HIP and CUDA. The separate [V4 Flash 0731](../strata-poly-models.md) path uses `strata-poly`. Standalone availability and machine fit are not integration gates.

| Work | Disposition |
| --- | --- |
| F1 | [GGUF CPU feasibility](../qualification/deepseek-v41-feasibility.md#9--gguf) concerned an IQ1_S operator configuration, not the packaged IQ2_XXS reference. |
| F2 | The proposed standalone trial was not a prerequisite for [1214 integration](https://github.com/brunoorsolon/redrock/pull/162). Real-model inference remains unverified. |
| F3 | [EXL3 assessment](../qualification/deepseek-v41-feasibility.md#10--exl3): the investigated 2.25 bpw placement did not fit the assumed memory budget. |
| F4 | No external EXL3 input contract. Retaining upstream EXL3 internals for GGUF does not imply one. |
