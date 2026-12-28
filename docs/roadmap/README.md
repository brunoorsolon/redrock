# Redrock roadmap

Start with the decision you need to make, then choose a host that can actually establish the result. These are **proposed work packages**, not support claims or permission to run models. [Qualification policy](../qualification/README.md) · [What is qualified today](../qualification/r9700-coding.md) · [Hardware and evidence rules](evidence.md) · [Open issues](https://github.com/brunoorsolon/redrock/issues)

## Specifications

The letters are stable references within the roadmap. Numbers such as C1 identify proposed slices, not GitHub tickets. Existing issues retain their scope, parents and blockers.

| Priority | Specification | First decision | Tracker |
|---|---|---|---|
| 1 | [C · Hy4.1 Flash](C-hy41.md) | Can an existing loader, format and runtime support the new checkpoint? | [#97](https://github.com/brunoorsolon/redrock/issues/97) · control before native work |
| 2 | [B · Hy4 shared-prefix reuse](B-prefix.md) | Do edited prompts waste enough prefill to justify a safe state restore? | [#96](https://github.com/brunoorsolon/redrock/issues/96) · [#82](https://github.com/brunoorsolon/redrock/issues/82) covered Qwen4 only |
| 3 | [A · Continuous reliability](A-reliability.md) | Can one process remain correct and bounded through repeated use? | [#95](https://github.com/brunoorsolon/redrock/issues/95) · endurance, not a coding grade |
| Parallel | [E · Qwen4 and NVIDIA references](E-qwen4.md) | Can we rely on the CUDA reference, and which storage and cache controls work? | [#87](https://github.com/brunoorsolon/redrock/issues/87) → [#65](https://github.com/brunoorsolon/redrock/issues/65); [#57](https://github.com/brunoorsolon/redrock/issues/57) storage; [#99](https://github.com/brunoorsolon/redrock/issues/99) cache |
| 4 | [D · Mistral 5 Nano](D-mistral.md) | Is a separate llama.cpp configuration useful enough? | [#88](https://github.com/brunoorsolon/redrock/issues/88) exploration → [#98](https://github.com/brunoorsolon/redrock/issues/98) comparison |
| 5 | [F · DeepSeek V4.1](F-deepseek.md) | [CPU decision](../qualification/deepseek-v41-feasibility.md): conditional GGUF diagnostic; defer EXL3 and native work | [#9 GGUF](https://github.com/brunoorsolon/redrock/issues/9) and [#10 EXL3](https://github.com/brunoorsolon/redrock/issues/10) are independent |
| 6 | [G · Concurrent serving](G-concurrency.md) | Can two clients share an engine without sharing state? | [#11](https://github.com/brunoorsolon/redrock/issues/11), critical |

**Choosing a source for delivery:** #95–#99 are proposals for review. #98 is conditional on #88. #99 covers E3 only. For F choose either #9 or #10; for G use #11. Those existing issues already define the work. Check the [delivery requirements](#how-to-use-the-tracker) before invoking a workflow.

## Choose the next assignment

| Available resource | First choice | Then |
|---|---|---|
| CPU only | C1 compatibility and B1 trace analysis can proceed independently | A1–A2 recovery harness or E2 evidence audit |
| RTX 3080 host, CPU only | Prepare E1 and reproduce scorecards from pinned inputs | Offline builds and deterministic adapter and isolation tests |
| [Idle RTX 3080](evidence.md#desktop-gpu-and-disk-admission) | E1 on the original z20 host: verify memory, rebuild references and repeat the engine comparison | A3 Qwen4 soak, local E2/E3 comparisons or capable CUDA backend tests |
| Short R9700 window | A4 after A2 if a full uninterrupted interval plus setup and cleanup fits; otherwise a matched E2 storage test | B3–B4 if the reuse gate passes |
| Long R9700 window | C2–C3 after C1 proves feasibility | C4–C5 if justified, otherwise finish the decision before starting D |
| Attended RTX A3000 | E4 after #87 closes and measured source pins are reconciled | Report the actual occupied maximum on that device |

## How to use the tracker

1. Read the selected specification, its linked issues and their live dependencies. Verify that prerequisite evidence is reachable on the intended target. A ready label alone does not clear an open blocker.
2. For a new campaign, agree on the scope and review its ticket breakdown before publishing work as ready. Reuse an existing ticket instead of creating a second owner for the same result. Record the approved breakdown and dependencies on the tracker.
3. Where the managed workflow is installed, `/deliver <spec-number>` takes **one approved, decomposed GitHub specification**. Use its issue number, not a letter, a slice ID, this index, a pull request or an individual task. A numbered proposal is not yet a delivery mission. Follow [the tracker contract](../agents/issue-management.md) and obtain separate hardware and artifact authorization.
4. Keep execution state on the issues: outcome, exact build and inputs, device, linked evidence, outstanding blocker and next action. Update this index when a decision or dependency changes, not for individual test attempts. Publish reproducible summaries rather than local logs or private handoffs.

## Baseline and outstanding work

[PR #94](https://github.com/brunoorsolon/redrock/pull/94) completed the remaining [#21](https://github.com/brunoorsolon/redrock/issues/21) implementation. The recorded R9700 setups met the 96K coding minimum: Qwen4 94.7 and Hy4 90.0. Preserve those results. The eleven deferred Hy4 hard and open-ended jobs are optional quality work, not the next stability test. [#90](https://github.com/brunoorsolon/redrock/pull/90) changed Qwen4 cache handling after those measurements. [#54](https://github.com/brunoorsolon/redrock/issues/54) remains the source for the Qwen4 storage and A3000 work.
