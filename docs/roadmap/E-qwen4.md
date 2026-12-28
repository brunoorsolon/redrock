# E · Qwen4 references, storage and cache controls

[Roadmap](README.md) · Source: [#99](https://github.com/brunoorsolon/redrock/issues/99) · [Hardware and evidence rules](evidence.md)

**Retain the regression, not a standing hardware campaign.** [#87](../qualification/qwen4-rtx3080.md#numerical-rerun-87) renewed the numerical evidence for its exact inputs. In [#112 on CUDA](../qualification/qwen4-z20-cache-measurement.md), the edit matched cold; the live append failed exact equivalence twice. The useful warm answer does not identify a numerical cause. The HIP arm (#110) is unmeasured, so #99 has no two-host pass. Storage tuning (#57) and broader A3000 qualification (#65) are operator work.

**When HIP evidence matters.** The [old HIP pair](../qualification/qwen4-http.md) predates the opt-out and grid-rewind changes. CPU tests cover forwarding and checkpoint selection, not [device row restoration](../../third_party/polystrata-qwen4/src/poly/qwen4.cpp#L4031). A HIP run could expose incorrect state after eviction or cancellation, but a second backend’s append result cannot diagnose CUDA. Defer the standalone sweep under [ADR 0001](../adr/0001-upstream-first.md). Use the [replay](../qualification/qwen4-cache-replay.md) for a reported HIP symptom, an affected cache change or before claiming verified HIP behavior for this pair. Require actual reuse, matched fresh controls and separate results for append and edit. Do not infer a pass from CUDA.

> [Historical scope](README.md#specifications) below preserves the original tests and work IDs, not instructions to start them.

Keep the original [#54](https://github.com/brunoorsolon/redrock/issues/54) relationships. The post-#82 study is a separate comparison, not a rerun of every earlier result.

| ID | Source and dependencies | Decision |
|---|---|---|
| E1 | [#87](https://github.com/brunoorsolon/redrock/issues/87) follows [#81](https://github.com/brunoorsolon/redrock/issues/81) | Do the CUDA references and engine comparison still hold on sound memory? |
| E2 | [#57](https://github.com/brunoorsolon/redrock/issues/57) follows [#43](https://github.com/brunoorsolon/redrock/issues/43) | Should each host map the n-gram table or read it directly? Independent of E4. |
| E3 | [#82](https://github.com/brunoorsolon/redrock/issues/82) landed in [#90](https://github.com/brunoorsolon/redrock/pull/90); verify integrity before trusting new z20 measurements | Does the current pair honor reuse controls without changing answers or introducing a latency regression? |
| E4 | [#65](https://github.com/brunoorsolon/redrock/issues/65) requires #87 in addition to its other dependencies | What works on the actual RTX A3000? A ready label does not waive blockers. |

## E1 · Use the original RTX 3080 host

The [repeat investigation](../qualification/qwen4-rtx3080.md#does-the-output-repeat-81) improved from 94 differing block reads to zero, but earlier outputs were not corrected retroactively. Use the exact engine, llama-dump, model and n-gram table from [#64](../qualification/qwen4-rtx3080.md) and [#67](../qualification/qwen4-cuda-control.md). Verify hashes and use a new evidence directory. Separate historical timings from a new hardware authorization.

1. Run the [CPU read check](../qualification/qwen4-rtx3080/memory-check/ram.c) before and after the batch. Require zero differences in 40 passes over the first 14 GiB. On a difference stop and report. An incomplete check cannot pass.
2. Reproduce the 24 CUDA and 23 CPU reference sequences with #67’s fixed IDs, record drift, then run all 24 sequences in two fresh Redrock processes. Report new greedy choices without changing the forced answers.
3. Score both engine passes under old and new limits using #64’s 1.5× noise rule. Preserve superseded evidence and every attempt. Run the [reference verifier](../qualification/qwen4-cuda-control/references.py) and [engine scorer](../qualification/qwen4-rtx3080/run.py). If repeats disagree, the comparison remains unsettled. If a gate fails, refer the #64 decision to the owner. This is not a new speed, HTTP or 196,608-token result.

## E2–E4 · Separate decisions

**Storage.** The [#43 settings](../qualification/qwen4-http.md) record mapping, not a paired direct-read trial. On each authorized host compare `--ple-direct` off/on under identical prompts, cache state, placement, context, sampling, thread count and repetitions. Separate cold-advised and warm starts. Measure first token, prefill, decode, RAM and disk reads. Keep SATA and NVMe decisions separate. Record on, off, no material difference or the exact missing measurement. Change documented launch settings only where warranted.

**Reuse.** Run [the shared cache-control replay](../qualification/qwen4-cache-replay.md) against [the Qwen4-only protocol](../PROTOCOL.md) with the actual updated pair. Require `cache_prompt: false` to process from token zero. The next eligible extension with reuse enabled must be able to use that new state. Compare answers against fresh execution; cover edits, eviction and canceled turns. Hold placement and storage mode fixed within each comparison. Preserve the historical #43 grade; a new grade needs complete new evidence.

**A3000.** Resolve the same-commit requirement before scheduling: #64 records adapter `4152f98` and #43 records `3fbf634`, with engine provenance separate. Prove the relevant identities, and resolve any literal revision conflict before claiming compliance. Use the corrected #67 reference as #65 requires and disclose the different reference device. An attended run must measure the A3000’s own occupied maximum, output, tool/recovery behavior and timing. Neither CUDA 86 compatibility nor a z20 result replaces it.
