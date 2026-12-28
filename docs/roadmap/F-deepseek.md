# F · DeepSeek V4.1 Flash: two independent feasibility decisions

[Roadmap](README.md) · [Hardware and evidence rules](evidence.md)

**Integration inventory first.** Trace [V4 dispatch](../../src/poly/engine.cpp) separately from the retained [V4.1 engine](../DEEPSEEK41.md). Compare upstream-known working files, loaders, companion handling, backends, packaging and adapter support before selecting any new quantization. Record GGUF and EXL3 gaps independently. A c34 memory estimate neither enables nor disqualifies a reader. Host tests belong in Kopernik; no download or original port is on the Redrock queue.

> [Historical scope](README.md#specifications) below preserves the original tests and work IDs, not instructions to start them.

Keep [#9 GGUF](https://github.com/brunoorsolon/redrock/issues/9) and [#10 EXL3](https://github.com/brunoorsolon/redrock/issues/10) independent. The [CPU feasibility assessment](../qualification/deepseek-v41-feasibility.md) identified a **conditional** operator diagnostic on c34: one standalone ISTA 1214 IQ1_S control, after live resource and latency admission. EXL3 2.25 is a **no-go** for the selected envelope; smaller EXL3 packs do not yet justify a separate acquisition or native work. Neither decision authorizes hardware or downloads.

## Admission before implementation

The original assessments assumed roughly 64 GB of system memory. Recompute the budget on the selected host. Historical estimates were 277 GB on disk and 121 GB working memory for Maya-XS, versus 362 GB on disk and 160 GB working memory for the investigated 2.25-bpw EXL3 variant. These are decimal estimates, not pins. Host memory plus nominal VRAM is not a usable pool. Disk-resident Engram and streamed experts have different access patterns and latency costs.

For each candidate record source revision, license, model, companions, tokenizer/template, format, download and staging sizes, file-backed working set, pinned transfers, expert cache, KV/index growth, scratch, desktop headroom, temporary peaks and expected random I/O. Verify free space and agree on latency and resource limits before acquisition. If safe placement is ruled out, record the failing term and revisit conditions rather than downloading a model to prove an arithmetic failure.

## Proposed work

| ID | Requires | Result |
|---|---|---|
| F1 | — | [CPU evidence](../qualification/deepseek-v41-feasibility.md#9--gguf): prefer standalone llama.cpp over adapting the retained GGUF reader before a benefit is measured. |
| F2 | Live admission, frozen usability limits and owner-approved acquisition/run | R9700: bounded standalone no-draft diagnostic at the coding floor, then a packaged native candidate only if the result justifies it. |
| F3 | — | [CPU evidence](../qualification/deepseek-v41-feasibility.md#10--exl3): 2.25 bpw misses the resident envelope; smaller releases still have layout, streaming and performance gates. |
| F4 | New feasibility evidence and owner-approved inputs | Deferred. If reopened, verify portable decode and fallback before a matched grouped-prefill comparison and headless proof. |

## Acceptance and stops

- **GGUF:** distinguish [V4](../DEEPSEEK.md) from [V4.1](../DEEPSEEK41.md). The optional `strata-dsv41` target is not automatically a supported [Redrock recipe](../../tools/redrock.py). Check metadata and Engram linkage, actual no-draft behavior and refusal of wrong layouts. If using `strata-poly`, investigate #9’s Linux fatal-reader and segmented HIP cache-copy concerns. Prove bounded shutdown and saved-state integrity.
- **EXL3:** verify bitrates, routing, tails and tiles against independent references. Freeze numerical bounds before grading and show which kernels ran. Include layout, fallback and scratch lifetime in any adaptation. Do not infer a decode speedup from an isolated prompt kernel.
- **Both:** compare cold and warm starts, first token, sustained generation, prompt rate, cache misses and bytes read. Exercise limits, interruption, clean restart and unaffected configurations. A short functional result does not qualify a coding model. Publish every unsuccessful attempt and a support boundary or concrete stopping evidence.

Use z20 for budgeting, metadata and synthetic decoder tests, plus small CUDA checks where supported. Neither its memory envelope nor SATA throughput can settle the R9700 cases. Do not stage both model families on its 512 GB disk.
