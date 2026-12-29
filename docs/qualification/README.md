# Redrock qualification policy

**A wrong answer fails that task. It does not, by itself, prove an engine defect.** Test whether Redrock executes the selected model faithfully and keeps serving correctly. Measure how useful that model is on the tested setup separately. Apply this distinction when designing, implementing, reviewing and interpreting tests for every model and backend.

## Reproducing historical inputs

The host-specific launchers, grading queues and endurance controllers are retired. [The last tree with the campaign code](https://github.com/brunoorsolon/redrock/tree/3b8dfcbf068cd2af910655c145af05402aacb85a) preserves their paths. For exact replay use the revision and hashes in each attempt or receipt; later fixes do not change earlier results. Old commands and grants are not current instructions.

Run `python3 bench/correctness/verify_references.py` with NumPy to check all three sets of prompt IDs, forced answer IDs and top-20 distributions and reproduce the recorded GPU versus CPU bucketed KL means. Four long sequences have no CPU counterpart. This verifies stored data, not a new binary.

The [comparison protocol](comparison-protocol.md) pins [the original grading document](../CORRECTNESS-PLAN.md) by hash. It is not a current plan. Scoring uses retained IDs and distributions. To regenerate long text inputs for the Qwen4 CUDA, Qwen4 HIP or Hy4 HIP control, use a full local Redrock clone with Git supporting `--no-lazy-fetch`. Run [`python3 docs/qualification/reference_text.py`](reference_text.py) to check and print each control’s recorded SHA-256. For the original paths and text, call `reference_text(control)` in that module with a control name such as `hy4-hip-control`. A shallow checkout or source archive may lack that history.

## When to use this policy

Follow the [upstream-first decision](../adr/0001-upstream-first.md). Redrock checks the integration or defect being changed. A full grade, context sweep or soak is not a default merge gate. Kopernik owns new operator evaluations. The guidance below interprets retained campaigns and applies when a targeted diagnostic or explicitly requested evaluation needs it.

## Report four independent results

Use four rows in the existing report, not four new test campaigns. Name the exact configuration, evidence and limits of each claim. Mark missing or inconclusive evidence explicitly; a narrow ticket need not run unrelated tests.

| Question | Evidence | Result |
|---|---|---|
| Numerical fidelity | Affected operators, fixed token sequences, independent same-weight references and tolerances declared before measurement | Pass, fail or unproven for the tested path |
| Engine and protocol correctness | Actual placement, template and token IDs, request ownership, native events versus HTTP, cache state, limits and cancellation | Pass, fail or unproven; show cache correctness separately when tested |
| Operational stability | Process continuity, resource trends, latency, request completion, cleanup and separate restart evidence | Pass, fail or incomplete for the observed interval |
| Model capability on this setup | Coding, retrieval, tool use and instruction following; successes, attempts and missing results by task | Existing grade only for a complete eligible suite; otherwise report observations without a grade |

A strong grade cannot excuse a leak or corrupt state. A low grade can rule out a coding recommendation without ruling out correct execution. Report a harness failure or missing integrity check as an evidence problem, not a result about the model. Never infer a pass from absence of a detected fault.

## Choose a test that can answer the question

- **Live sessions:** exercise representative multi-turn work. For example, inspect a small project, request a change, return a test failure through a tool, revise an earlier instruction and continue after cancellation. Check that the right request completes, its stream and usage agree with native events, and the next turn uses the intended context. Use public or authorized inputs.
- **Controlled stress:** use long ledgers, boundary edits and interrupted requests to isolate specific mechanisms. Label these probes separately from routine coding traffic. Demand exact results from deterministic fixtures, token rendering and protocol invariants. A generated phrase is not a request identifier.
- **Frozen scoring:** keep the [comparison protocol](comparison-protocol.md), exact answers, fixtures, first-result rules, grading thresholds and required demonstrations intact. A missed tool call still misses the task. If the task requires a working tool round trip, a miss leaves that path unproved; use a separate controlled check to isolate the adapter, not to replace the score.

## Decide whether to continue a soak

| Observation | Action |
|---|---|
| The model explains instead of quoting, chooses the wrong tool, writes incorrect code or reaches the requested output limit with a valid terminal event | Record the task outcome and continue. Do not retry for a better answer. |
| A quality miss prevents a later step, such as a tool result | Record the missing coverage. Exercise the path with a predeclared valid conversation if available. Never invent a successful model call or count an unexercised required step as complete. |
| The adapter drops a valid native call, routes another request’s tokens, or returns confirmed stale state | Stop and preserve the trace as a correctness failure. |
| Unexpected process replacement, stall, nonfinite output, failed recovery, safety trip or loss of required monitoring | Stop safely. Distinguish an observed failure from an incomplete or untrusted measurement. Verify cleanup and required integrity checks even on abort when safe. |

For [endurance](../roadmap/A-reliability.md), report quality by request type, fresh versus reused state and early versus late cycles, with denominators. Investigate sustained degradation or systematic errors. Do not turn a universal accuracy percentage or perfect streak into a stability gate. Keep the agreed duration, completed cycles and independent restart check.

## Attribute a suspected regression

1. Preserve the failing request, evidence of the preceding state and native output before parsing. Check the client, authoritative template, special tokens, response budget and finish reason first.
2. For cache tests, replay identical rendered token IDs with verified fresh state and with the original history. Match weights, binary, placement, context, sampling and output limits; verify actual recomputed and reused counts. Use greedy decoding for a deterministic diagnostic. A cache flag alone is not proof.
3. If both paths miss, the miss alone does not implicate reuse or exonerate shared code. If only reuse diverges, isolate the first difference and check repeatability against the declared equivalence rule. Enforce exact equality where promised. Otherwise quantify normal variation before attributing a defect. If unresolved, report **unproven**, not success or corruption.
4. For cross-engine attribution, use an independent reference with the same weights and matched inputs where possible. Different quantizations, templates or placements compare whole configurations. A sampled answer difference alone cannot establish numerical failure.

Preserve original attempts, grades and verdicts under their recorded rules. Version revised workloads before new runs. Follow the [hardware and evidence rules](../roadmap/evidence.md); this policy grants no hardware access.
