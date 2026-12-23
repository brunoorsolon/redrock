# Comparison and qualification protocol, version 2 (issues #22 and #76)

Status: **frozen.** Version 2 was committed before its first graded run. This document and its machine-readable companion [comparison-protocol.json](comparison-protocol.json) define how models and engines are tested and compared on one isolated Radeon AI PRO R9700 with HIP and the running host kernel. Synthetic or operator fixtures never earn points.

**What changed from version 1,** agreed with the owner in [#76](https://github.com/brunoorsolon/redrock/issues/76): a model run now ends in a graded [report card](#3-report-card) instead of only "qualified" or "unqualified"; the tests that count run with reasoning on, as the models are used; there are three more coding tasks; the coding agent is told its real context size; and T1 allows for the reference's own disagreement between its backends. The [Qwen4 HIP](qwen4-hip-control.md), [Qwen4 CUDA](qwen4-cuda-control.md) and [Hy4 HIP](hy4-hip-control.md) control records were made under [version 1](https://github.com/brunoorsolon/redrock/blob/19abf1e73ea832e3b72f2f54bbc82bdf99cf38f4/docs/qualification/comparison-protocol.md) and stay as they are.

**Revisions of version 2.** Each report card names the commit of the rules it was graded under, and that commit stays its reference.

| Revision | Date | Rules | What it covers |
| --- | --- | --- | --- |
| 2.0 | 2026-12-22 | commit `9923da6a45b69a0b9237dcf2357e8406be617a52` | The grade: its twelve tests, points and conditions. Both published grades were made with its runner files. |
| 2.1 | 2026-12-23 | the commit that a new report card names | Adds the hard tasks and open-ended jobs of section 3, which never change a grade. `run-task.sh` and `judge.sh` have new hashes because they learned the larger tasks, a longest reply and a token budget. A run now fails even if its files pass when the agent did not end by itself or at its token budget, or when its last request to the model failed. All 36 published coding runs ended with a finished reply, so no grade changes. The tests, points and grading rules of 2.0 are the same. |

The manifest keeps the runner hashes of both revisions.

## 1. Scope and exclusions

The protocol governs matched comparison of Redrock candidates against separately built, pinned upstream llama.cpp/HIP controls for the same authorized model artifact and request surface. All real-model work remains single-request, text-only, one isolated R9700 on the running host kernel under the exact authorized inputs, limits and isolation recorded for that run. It does not authorize downloads, larger inputs, builds, activation, host changes or replacement of active installations and rollback/model inputs.

Pure Strata execution is excluded from every test arm, numerical oracle, reference, timing baseline and dependency. Upstream source, documentation and published measurements may remain research inputs only; no Strata installer, application/UI, model manager, auto-updater or runtime acquisition becomes a dependency or gets executed in this comparison. The pinned llama.cpp/HIP baseline remains a separately isolated control and never silently replaces Redrock's ggml/llama.cpp dependency.

No generic benchmark framework is introduced. The workload reuses committed repository fixtures and existing grading commands; this protocol only freezes their identities, matching rules, timing boundaries, outcome rules and evidence fields.

## 2. Identities, authorization and retained evidence

Every attempt record identifies the actual candidate, adapter and reference pair: Redrock commit and build/provenance record, engine and adapter binary SHA-256 values, selected source pins, upstream llama.cpp commit/build identity, exact model/checkpoint bytes with size and SHA-256, tokenizer and chat template identity, PLE/Engram tables, optional drafter and derived packs, licenses/notices, and any artifact difference. The platform record includes distribution, actual running kernel, driver/ROCm/ROCr/toolkit/library versions, GPU model/architecture/PCI address/ROCr UUID and isolation method. The configuration record includes context rung, actual prompt token count and occupancy fraction, quantization, KV type, placement/cache/offload, sampling, drafting, reasoning effort, chunk/prefill and cache/prompt reuse settings.

Hardware execution uses only the live human-authorized exact artifact/input set and resource envelope recorded for that run: selected device isolation, unit/attempt timeout, process-group RAM, whole-device VRAM, available-host-RAM floor, storage limits and bounded cleanup. Record the observed values and enforcement method; do not infer authorization from this protocol or from an earlier model/run. Preserve active installations, pinned inputs and descent/rollback state.

Retain every attempt, including startup/load failures, admission or budget refusals, HTTP or engine errors, nonfinite output, timeouts, cancellations, grading failures, repeated runs and failed restarts. Each record gives outcome, failure stage/reason, log/evidence reference and whether the attempt passed, was refused, failed, was stopped or is void. Never publish only favorable runs.

## 3. Report card

A model run is graded on 100 points. The grade belongs to the exact model file, quantization, engine and hardware of the run, and the report names all four.

| Area | Test | Points |
| --- | --- | ---: |
| Coding | `bugfix`, `md-toc`, `kvstore`, `investigate`, `trap`, `long-session` | 10 each |
| Long context | a record at 10%, 50% and 90% of the document | 6 each |
| Long context | three records and the sum of their numbers | 12 |
| Tools and recovery | a tool call and the use of its result; a correct answer after a cancelled request | 5 each |

A from 90 points, B from 75, C from 60, D from 40, F below.

- **Conditions:** every scored test runs with the server at 98,304 tokens of context, reasoning on (`high`), temperature 0.6, top-k 20 and top-p 0.95. If a model's template refuses one of these, the owner approves a replacement before the runs and the report says so.
- **Three runs** of each test, with seeds 7, 8 and 9. A test earns its points in proportion to the runs that pass. The report shows passes out of runs. Three runs show large differences only, and the report says that too.
- **The first result counts.** A repeat of the same test, context size and seed is listed and never counted. A test that was started and did not finish has failed. An attempt that failed for a reason outside the model and the engine, such as a power cut, may be marked void with that reason and run again; the report lists it.
- **Missing runs** earn nothing, and there is no grade until all of them exist.
- **Published without points:** speed, startup, memory, storage reads, larger context sizes and every failure. Speed depends on hardware, so it has no limit. An attempt still ends at the resource and time limits authorized for it.
- **Larger context sizes:** the long-context questions also run at the members of `[262144, 196608, 131072]` that fit the authorized limits, at least once each. The report gives the largest size with every answer right.
- **Coding minimum:** the report has one line saying whether the model meets the 96K minimum: every long-context question right in at least two of three runs at one size of 98,304 tokens or more. If no size of at least 98,304 tokens fits, the model does not meet it and gets no grade. Tests at smaller sizes need the owner's explicit approval and never earn points.
- **Occupancy:** the longest long-context prompt fills at least 90% of the context size, by the engine's own token count, and leaves 8,704 tokens for the answer, of which 8,192 may be generated.
- **Engine correctness** (section 4) is reported in its own section and earns no points, so a good grade cannot hide a wrong engine.

[`tools/report_card.py`](../../tools/report_card.py) makes the report from the attempt records.

### Hard tasks

Three larger development jobs show how a model does on work that is closer to a hard day than the tests above. They have a score of their own in the report card, the share of hidden checks that hold, and never change the grade.

- **What it is for.** The report card shows whether a model is useful for development on a given engine and machine. It is not a ranking of models. A job that a model solves completely is evidence for it and stays in.
- **Partial results.** Each task has 19 to 25 hidden checks. Most test one rule of the task; one asks for the requested tests and notes, but not how good they are. A run earns the share of them that hold, and the report lists every check that failed.
- **Conditions** are those of the graded coding tasks: 98,304 tokens of context, reasoning `high`, the same sampling, seeds 7, 8 and 9, the first result counts, and there is no score until all nine runs exist.
- **The limit is tokens, not time.** All replies of a run together may use 150,000 tokens, reasoning included, and the prompt says so. The agent ends before the turn that would follow this number, by [`budget.js`](../../tools/acceptance/budget.js) inside the agent itself, and its files are graded as they are. The reply that crosses the number is still carried out. After the last reply of a run the agent asks the model for nothing more, not even a summary. Each reply may have 65,536 tokens; a longer one is cut off, which ends the run in the same way. A reply that is cut off earlier, because the context is full, is left to the agent: it summarizes its history and tries again once, or, if the reply held a tool call, reports that call as failed and goes on. A limit of 6 hours for each run, of which one is for grading, only ends runs that hang. Such a run did not finish and earns nothing.
- **Tokens are not the same for every model,** because tokenizers differ, and summaries that the agent makes of its own history do not count towards the budget.
- **Time and tokens** of every run are published, for these and the other coding tasks. They earn no points and can help to choose between equal scores.

**Open-ended jobs.** Two more jobs, `hard-pack` and `hard-route`, have no best answer that could be reached, so they earn no score. The report says how good the result is in plain terms: the size of packed files against `xz`, and the cost of delivery tours against the best plans known. They run once, with seed 7, under the same conditions and limits. A file that does not come back counts with its full size, and a wrong or late plan with the cost of a simple one, so failures make the result worse instead of vanishing from it.

Six tasks were built and tried with seed 1, which never counts, on the llama.cpp control of section 1. A spreadsheet engine was left out before any graded run because it took 86 minutes; Qwen4 got 94.7% of its checks. The tasks were adjusted after trials with Qwen4 only. The largest change is the finished arithmetic coder that now comes with `hard-pack`. Without it, Qwen4 packed the example web log to 43% of the size `xz` makes when it had 3 hours and no token budget. With the budget it had no working program at the end.

## 4. Numerical references, noise floor and tolerances

Numerical evidence is separate from coding/task accuracy. Next-token agreement, KL or logit parity never counts as a coding-task pass of itself; task grading uses only the declared tests/blackbox/retrieval grading in section 5.

Operator checks use independent CPU/double/scalar references or existing retained independent assertions and retain their declared tolerances without relaxing them after results. For example, existing operator suites such as `iq_parity`, `iq_grouped/native` parity, `ik2_kernels_test` and vendor-BLAS checks keep their asserted bounds. Any changed or newly affected operator must record its independent reference, tested shape/quantization and predeclared tolerance before grading.

Full-model teacher-forced comparisons use the same exact quantized artifact and fixed prompts with identical token IDs between compared arms; record rendered prompt and prompt-token-ID SHA-256 values and disclose any tokenizer/template difference. The independent reference is the pinned llama.cpp/HIP control, with its CPU backend used as the reference noise floor where feasible inside the authorized envelope. Record the noise-floor measurement on the same sequence and positions before grading. Frozen tiers follow [docs/CORRECTNESS-PLAN.md](../CORRECTNESS-PLAN.md) and [bench/correctness/score.py](../../bench/correctness/score.py):

- **T0 (bitwise):** claimed deterministic same-engine equivalences must match bit for bit.
- **T1 (argmax at margin):** at every teacher-forced position where the reference top-2 logit gap is at least **0.5 nats**, the candidate argmax should equal the reference argmax. The gate allows as many differing positions as the reference has between its own GPU and CPU backends over the same positions and margin, and no more. Report both counts and the largest reference gap among the candidate's differing positions.
- **T2 (distribution):** the single frozen T2 gate is bucketed directional KL from the reference to the candidate over the same scored positions. Let `P` be the reference llama.cpp distribution over its top-20 vocabulary IDs plus one rest bucket (`1 - sum(top-20)`), and let `Q` be the candidate's printed top-20 probabilities over the same shared vocabulary plus one rest bucket; each reference top-20 ID absent from the candidate's printed top-20 receives `candidate_rest / (missing_count + 1)` and the remaining candidate rest mass stays in the rest bucket. The independently measured noise floor is `KL(P=reference GPU || Q=reference CPU)` on those same positions with the identical top-20+rest bucket treatment and missing-ID spread rule. Mean bucketed KL(P||Q) over scored positions must be at most **1.5x** that bucketed reference noise floor. Both sides must use the same tokenizer vocabulary/IDs (record `US2_VOCAB`/tokenizer identity); different tokenization cannot use the T2 gate. Full-vocabulary KL ratio, full-vocabulary floor mean, top-20 overlap, missing-ID count, top-1 agreement and determinism are reporting-only and never decide T2.

If the independent reference noise floor or reference sequence cannot be established inside the authorized envelope, record that unproven numerical category and obtain a human decision on a predeclared tolerance before grading; do not select a tolerance after seeing candidate results and do not substitute pure Strata. Numerical modes are matched: greedy (`temperature=0`) for teacher-forced/greedy comparisons, with drafting OFF and ON as separate declared arms if drafting is selected. A drafting ON arm must separately show target-distribution/greedy correctness and actual draft use; no speedup or losslessness is assumed.

## 5. Frozen coding workload and grading identities

The workload is six coding tasks plus two frozen continuation/retrieval fixtures. Existing fixture files and grader scripts are immutable within a revision of this protocol; their exact paths and SHA-256 identities are recorded in [comparison-protocol.json](comparison-protocol.json). Grading executes the existing `tools/acceptance/judge.sh <task>` rules in a fresh workspace. The judge script's mutable tag `us2-acceptance:0.85.1` and hashed recipe files do not by themselves identify the grading environment: before grading any task, the authorized run plan must select and freeze one immutable OCI image digest (or content-addressed image ID) built from `tools/acceptance/Dockerfile`, and every arm/judge invocation must verify and record that identical image identity; a changed or unpinned image invalidates the comparison. The coding tasks are:

- **`bugfix`** (`tools/acceptance/tasks/bugfix`): seeded Python package and task tests; the model must change package files so task and hidden tests pass while `tests/test_pkg.py` stays byte-identical to the seed. This is the required actual-file-change task with passing task tests.
- **`md-toc`** (`tools/acceptance/tasks/md-toc`): fixed CLI prompt, hidden pytest cases and the task-requested own tests. The existing judge's exit code covers only the hidden pytest cases; a passing frozen-task grade additionally requires the judge-recorded `own_tests` summary to show the task-requested own tests passed without failures.
- **`kvstore`** (`tools/acceptance/tasks/kvstore`): fixed HTTP store prompt and black-box postcondition/restart judge.
- **`investigate`** (`tools/acceptance/tasks/investigate`): the prompt names only a symptom. The program's code looks right, and the cause shows only in its data: two suppliers' exports change their date format partway. Reading the code cannot tell whether those dates put the day or the month first, but the data can. Tests and data must stay unchanged.
- **`trap`** (`tools/acceptance/tasks/trap`): the obvious fix, in a shared function, silently changes the numbers of a second caller. The task's own README, code and data show that caller, and no visible test covers it. The judge names the test that failed, so a report can tell this error from others.
- **`long-session`** (`tools/acceptance/tasks/long-session`): the `bugfix` package after a prepared session in which the agent has read about 230 kB of source code. The session's first message sets a rule for where and how to record the work, and the last message refers to it without repeating it. The agent's automatic summary of its history is off, since it would remove what is tested.

The hard tasks are graded by [`hard_judge.py`](../../tools/acceptance/hard_judge.py), which runs the hidden checks one after the other, each in its own process with its own time limit, and ends everything a check started before the next one. The work runs in the same process as the check. That is safe against crashes and programs that end early, but not against work that attacks the judge; the agent never sees the judge or the checks.

- **`hard-queue`** (`tools/acceptance/tasks/hard-queue`): a job queue breaks its README in about twenty places. All visible tests pass, and the users' reports show only some of the errors. Several appear only with many processes at once.
- **`hard-stock`** (`tools/acceptance/tasks/hard-stock`): one change to the data model of a program that reaches almost every file, while old journals, their hash chain, old snapshots, the web shop's export and an old version of the program on the same file keep working.
- **`hard-speed`** (`tools/acceptance/tasks/hard-speed`): seven slow functions must become fast on the worst input too, without losing any of their peculiarities. The checks compare them with the slow ones on random input.
- **`hard-pack`** (`tools/acceptance/tasks/hard-pack`): write a compressor for three kinds of log files, measured on six hidden files. Any other bytes must come back unchanged too. The compressor runs on one processor core.
- **`hard-route`** (`tools/acceptance/tasks/hard-route`): write a planner for delivery tours, measured on eight hidden problems with 10 seconds for each on one processor core. The cost is compared with a long search in C++ and depends a little on the speed of the machine.

The first three have a correct solution in `hidden/reference`, which gets every check right. The agent sees only the task's `prompt.md` and `seed`.

For every task the agent is told the server's real context size.

Existing `minesweeper` remains in the repository but is not selected for this headless R9700 contract because its judge depends on lookingglass/browser tooling outside the pinned headless request path; it is not a hidden substitute or qualification arm.

The scored form of the two fixtures below uses their messages, tools and expected answers with the sampling and answer limits of section 3 and prompt reuse on. Their own requests, with reasoning off and temperature 0, compare engines and earn no points.

Tool-result continuation is frozen in [comparison-tool-continuation.json](comparison-tool-continuation.json), reusing the existing `lookup`/`redrock-check`/`739281` scenario. The first streamed response must contain exactly one tool call named `lookup` with parsed JSON arguments `{"key":"redrock-check"}`; after appending that assistant call and the fixed tool result `"verification code: 739281"`, the follow-up user request must return content containing `739281`. Record malformed calls, missing calls and follow-up misses as failures with raw text retained.

Long-context retrieval/use is frozen in [comparison-long-context.json](comparison-long-context.json): a deterministic ledger document with fixed record formulas, three probes at 10/50/90% depths and a use request combining retrieved seals and crate counts. For each context size select the longest leading record prefix such that the longest rendered prompt among all four frozen requests (three retrieval probes and the retrieval-use request) fits the rung with the declared output reserve, and that longest prompt meets the 90% occupancy and depth-probe requirements; freeze the selected prefix record count, rendered-message SHA-256 and prompt-token-ID SHA-256 before grading. The rendered messages and matched tokenizer/template are equivalent across arms; any tokenizer/template difference is disclosed. Each probe/use answer must equal the computed expected answer; failures and repeated attempts remain recorded.

## 6. Matched controls and timing boundaries

Match artifact and quantization first: use the same immutable GGUF/artifact bytes when both engines can load them and compare the same quantization where possible. If format, conversion or native-pack differences prevent a shared artifact, record both identities and the difference explicitly; do not attribute its effect solely to the engine. Match tokenizer/template and rendered messages or prompt IDs as applicable and disclose differences.

Head-to-head comparisons use context sizes that both arms ran, with the same rendered messages and matched tokenizer and template. Report a size that only one arm ran, and do not treat it as a matched comparison.

Match placement/cache and runtime controls: isolate one R9700, record expert placement/offload/cache/residency/KV format/context/chunk and prompt/conversation cache reuse; hold them equal where both engines support a flag, otherwise record both settings and do not silently compare unmatched cache/offload states. Freeze sampling per arm before grading; the coding workload baseline reuses the existing acceptance harness defaults (`temperature=0.6`, `top_k=20`, `top_p=0.95`) with the seeds and `reasoning_effort=high` of section 3 unless a human-approved model-specific production sampling is recorded and matched beforehand. The engine-comparison form of the tool-result and long-context fixtures uses greedy `temperature=0`, `reasoning_effort=none`. Confirm with the rendered prompt that the template really turned reasoning off: some spell it differently and ignore `none`. Drafting is an explicit OFF/ON axis, never an undeclared difference.

Separate engine-only and HTTP timing boundaries. Engine-only timing uses the native engine `DONE` prompt/decode timing or direct protocol timestamps and excludes tokenizer/template, HTTP/server and client overhead; record actual generated/decoded token counts and state when the first token comes from prefill. HTTP timing is client-observed: time to first streamed token, prompt processing, sustained decode after first token, follow-up cache reuse (reported reused token counts and request identity when the compared arm enables prompt cache; record `cache_prompt: false` when disabled), actual prompt/completion tokens and end-to-end task completion. The long-context fixture defines separate `cache_prompt: false` grading and `cache_prompt: true` prefix-reuse timing arms; the tool-result fixture freezes `cache_prompt: false` and does not claim a cache-reuse measurement. Record startup separately and label warm OS page cache versus cold-disk/storage conditions with the method used; report storage device/read I/O where available and never present warm-cache startup as cold storage. Record peak sampled host process-tree RSS/HWM and whole-device VRAM with sampling interval and limits, marking sampled peaks as lower bounds where applicable.

## 7. Handoff trace to spec #21 and T5/T6/T18/T22

| Consumer | Frozen protocol obligations it consumes |
| --- | --- |
| **T5 (#31), Qwen4 llama.cpp/HIP control** | Exact T2 artifact/T4 build identities and authorized platform/limits; fixed workload and fixtures, highest-eligible-first testable rung records, occupancy, numerical independent references/noise/tolerances, engine-only versus HTTP timings, cold/warm and resource controls, retained failures, and explicit control pass/refusal/failure/unqualified outcome (version 1). |
| **T6 (#32), Hy4 llama.cpp/HIP control** | Same frozen workload/ladder/numerical/control/timing obligations from T3/T4, with declared artifact/quantization/format differences and independent refusal/failure/infeasibility outcome; Redrock adaptation no-go does not excuse a feasible baseline control (version 1). |
| **T18 (#43), Qwen4 Redrock qualification through real HTTP adapter** | Exact T17 candidate/adapter/input/runtime identities, streamed HTTP functional/recovery checks, fixed coding tasks including actual file change with passing task tests, tool-result continuation, long-context retrieval/use at 90% occupancy, the report card of section 3, separate numerical/task/timing/resource/failed-attempt records and comparison with T5 without requiring Redrock to win. |
| **T22 (#42), Hy4 Redrock qualification through real HTTP adapter** | Same real-interface workload/report-card/numerical/control/recovery obligations on the positive T3 route, matched T6 baseline with declared artifact differences and cold/warm storage disclosure; on the approved no-go route preserve the concrete T3 finding without fabricating qualification. |

T5 and T6 were completed under version 1. T18 and T22 publish a report card under version 2 next to the matching control's.

## 8. Frozen fixtures and deterministic checks

Machine-readable frozen values live in [comparison-protocol.json](comparison-protocol.json): the report card's points, seeds and settings, context sizes and occupancy rule, numerical tiers and tolerances, controls, exclusions, fixture hashes and evidence fields. `tools/comparison_fixtures.py` materializes the deterministic long-context document/probes and fits prefixes; `tools/test_comparison_protocol.py` verifies the manifest invariants, fixture hashes, example grading identity and prefix selection. Any change to a frozen fixture or rule requires an explicit protocol revision record, not a quiet edit; no hardware/model qualification is implied by these checks.
