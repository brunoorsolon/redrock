# F · DeepSeek V4.1 Flash: two independent feasibility decisions

[Roadmap](README.md) · [Hardware and evidence rules](evidence.md)

Keep [#9 GGUF](https://github.com/brunoorsolon/redrock/issues/9) and [#10 EXL3](https://github.com/brunoorsolon/redrock/issues/10) independent. Investigate GGUF first because its historical footprint is lower, not because EXL3 depends on it. Neither estimate authorizes a download.

## Admission before implementation

The original assessments assumed roughly 64 GB of system memory. Recompute the budget on the selected host. Historical estimates were 277 GB on disk and 121 GB working memory for Maya-XS, versus 362 GB on disk and 160 GB working memory for the investigated 2.25-bpw EXL3 variant. These are decimal estimates, not pins. Host memory plus nominal VRAM is not a usable pool. Disk-resident Engram and streamed experts have different access patterns and latency costs.

For each candidate record source revision, license, model, companions, tokenizer/template, format, download and staging sizes, file-backed working set, pinned transfers, expert cache, KV/index growth, scratch, desktop headroom, temporary peaks and expected random I/O. Verify free space and agree on latency and resource limits before acquisition. If safe placement is ruled out, record the failing term and revisit conditions rather than downloading a model to prove an arithmetic failure.

## Proposed work

| ID | Requires | Result |
|---|---|---|
| F1 | — | CPU: refresh #9 distributions, match one exact GGUF layout to actual retained readers and decide feasibility. |
| F2 | Safe F1 and approved inputs | R9700: exact GGUF → preparation → packaged isolated candidate → useful streamed answer, tool result and recovery. Report evidence of support or a bounded failure. |
| F3 | — | CPU: refresh #10’s bitrate, routing, decoder compatibility, mixed addressing, per-expert offsets and resource budget separately. |
| F4 | Safe F3 and approved inputs | R9700: verify portable decode and fallback first. Compare portable and accelerated grouped-expert prefill, then test the real headless service. |

## Acceptance and stops

- **GGUF:** distinguish [V4](../DEEPSEEK.md) from [V4.1](../DEEPSEEK41.md). The optional `strata-dsv41` target is not automatically a supported [Redrock recipe](../../tools/redrock.py). Check metadata and Engram linkage, actual no-draft behavior and refusal of wrong layouts. If using `strata-poly`, investigate #9’s Linux fatal-reader and segmented HIP cache-copy concerns. Prove bounded shutdown and saved-state integrity.
- **EXL3:** verify bitrates, routing, tails and tiles against independent references. Freeze numerical bounds before grading and show which kernels ran. Include layout, fallback and scratch lifetime in any adaptation. Do not infer a decode speedup from an isolated prompt kernel.
- **Both:** compare cold and warm starts, first token, sustained generation, prompt rate, cache misses and bytes read. Exercise limits, interruption, clean restart and unaffected configurations. A short functional result does not qualify a coding model. Publish every unsuccessful attempt and a support boundary or concrete stopping evidence.

Use z20 for budgeting, metadata and synthetic decoder tests, plus small CUDA checks where supported. Neither its memory envelope nor SATA throughput can settle the R9700 cases. Do not stage both model families on its 512 GB disk.
