# D · Mistral 5 Nano

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/D-mistral.md)

**Reopened 2026-12-30 for native Nano text serving.** The [native candidate](../NATIVE-GGUF.md#mistral-5-nano-95b-a7b-preview) uses [Project Maya’s standalone child](https://github.com/mw00/project-maya/tree/580ba5b5aeb9c1d21c952ab5e4ce896f2374d0a8/src/nemochonk) rather than [Strata’s NemoChonk engine](https://github.com/Niko1221/Strata/tree/60ae5d102c20aa51bde0eeb77ab4cb21d935973b/engine/src/nemochonk). Maya has named S/XS inputs and a synthetic child fixture, with no second HTTP stack. Start with [Maya-S IQ2_M](https://huggingface.co/peasantsmith/NemoChonk-Nano-95B-A7B-Preview-Maya-GGUF/tree/77b6990f864d6be50f7f81b60634a82dde1594b8/Maya-S) for Maya. Verify actual GPU selection, tokenizer IDs, tool calls and results, streaming and cancellation.

[Flash 422B (#173)](../upstream-capabilities.md#mistral-5-flash-422b) is not shipped. The source assessment identifies one Strata safetensors runner for both HIP and CUDA; a future bounded import would need a separate Flash vocabulary/adapter contract. Do not block Nano on Flash or develop a new graph.

### Original investigation

| Work | Disposition |
| --- | --- |
| D1 | The feasibility question concerned standalone llama.cpp, not a native implementation. |
| D2 | [#88](https://github.com/brunoorsolon/redrock/issues/88#issuecomment-8122061454) demonstrated retrieval at 196,608. One retrieval value was wrong at 262,144. |
| D3 | The proposed coding comparison was parked. The feasibility result is not a grade. |
| D4 | The original study did not propose a port. Operator comparisons belong to Kopernik. |
