# Hardware and evidence rules

[Roadmap](README.md) · [Qualification policy](../qualification/README.md)

Use this guide only when an approved Redrock claim requires hardware. [Kopernik owns operator evaluation](../adr/0001-upstream-first.md). These examples describe evidence boundaries, not a host queue. A CUDA result cannot establish HIP performance or correct execution on AMD hardware.

## Choose a host

| Work | What the 20 GB RTX 3080 host (z20) can establish | What still requires the target |
|---|---|---|
| CPU checks | Source audits, fixture identity, deterministic replay, parser tests, fake-engine HTTP tests, card regeneration and builds with a compatible pinned toolchain | Device dispatch, actual model output and loaded runtime |
| [A · Endurance](A-reliability.md) | Fault-injection harness and a real Qwen4 CUDA soak | A separate persistent process on each claimed HIP configuration |
| [B · Prefix reuse](B-prefix.md) | Trace analysis, request lifecycle, Qwen4 control and opt-out tests | Hy4 state restoration, memory cost and latency on the R9700 |
| [C · Hy4.1](C-hy41.md) | Inspect artifacts, formats and templates; small CPU fixtures | R9700 reference and any native HIP candidate. The earlier Hy4 placement already peaked above 20 GiB. |
| [D · Mistral](D-mistral.md) | A separate llama.cpp CUDA compatibility experiment if memory and backend gates pass | R9700 fit and coding assessment. MXFP4 storage alone says nothing about native kernel support. |
| [E · Qwen4](E-qwen4.md) | **Original target for #87**; valid storage and cache comparisons on this host | A3000 runs for #65; separate SATA and NVMe decisions for #57 |
| [F · DeepSeek](F-deepseek.md) | Layout checks, budgeting and small supported operator tests | R9700 memory and I/O evidence, HIP fallback and grouped expert comparisons |
| [G · Concurrency](G-concurrency.md) | Protocol and failure tests; a CUDA result if the selected engine really admits overlapping requests | Every other advertised backend and device needs its own live test |

## Evidence behind the split

- [z20 record](../qualification/qwen4-rtx3080.md#setup): RTX 3080, 20,480 MiB, compute capability 8.6, 61.9 GiB system RAM, 512 GB SATA SSD. The recorded Qwen4 setup used 17.26 GiB whole-card at 131,072 context with 129,017 prompt tokens. This was a single-request greedy result, not a coding grade or evidence of spare room for two slots.
- [R9700 record](../qualification/r9700-coding.md): gfx1201, roughly 30 GiB exposed VRAM, 123 GiB host RAM and NVMe. The measured Hy4 HTTP setup peaked at 22.71 GiB on the device and 55.07 GiB in its host group. A smaller CUDA placement would be a different configuration.
- The [builder](../../tools/redrock.py) offers CUDA 86 for eligible engines including Qwen4, but selects HIP gfx1201 only for `strata-hy4` and `strata-ik2`. A retained CUDA source file or successful HIP cross-build is not a supported package or GPU result.
- [#81](../qualification/qwen4-rtx3080.md#does-the-output-repeat-81) found inconsistent CPU reads on z20. After a memory setting change and restart, a repeated check showed zero differences and short outputs repeated. That neither proves the cause nor repairs historical references. [#87](../qualification/qwen4-rtx3080.md#numerical-rerun-87) verified the repeated comparison; it did not requalify unrelated configurations.

## Hardware delivery and review

**Estimate the time; ask for approval of the run.** `/deliver` covers ordinary engineering, not live inference or downloads. Give an upfront estimate for preparation, measurement and recovery. Request one grant for the objective, host, inputs, configuration, resource limits and recoverable retries. Identify any one-time acquisition separately. Reuse a verified grant while it applies.

**An estimate is not a deadline.** Do not add a cumulative time budget, expire approval while waiting for the owner, or ask for renewal because the estimate elapsed. Report material changes to the estimate without pausing productive work. Stop at the agreed outcome, an evidenced stop condition or revocation. Honor explicit owner limits and external constraints. Keep required measurement durations, benchmark rules, stall detection and bounded shutdown separate from authorization.

**Classify limits before launch.** State the enforcement method and residual risk in the plan:

- **Hard controls** such as cgroup RAM and no-swap limits require verified enforcement on the experiment’s process group. A sampler cannot replace a required hard control.
- **Monitored limits** such as whole-card VRAM, available host RAM and disk reads use an early stop threshold. Record the baseline, sampling interval, margin for detection and cleanup, and observed peaks. Test the stop path. Sampling can miss transient overshoot; review the margin and response, not a guarantee of zero overshoot. Stop on a trip or lost telemetry. An observed breach cannot pass.

**Own recovery.** Reuse verified artifacts and previous measurements for the same configuration. Check live conditions and material differences rather than repeating qualification. For a recoverable failure, retain the attempt, verify cleanup, repair and rehearse offline, then refresh affected evidence and independent review. Reconcile prior attempts before retrying within the grant. After repeated failures, investigate the cause rather than looping. Retries never replace the first scored result. Never splice interrupted intervals into a passing soak.

**Review the requirement, not a preferred implementation.** A blocker needs a binding requirement, a demonstrated failure or a concrete safety risk. Cite the evidence and consequence. Replace an unsuitable agent-chosen mechanism within scope; keep optional improvements advisory. Continue independent work. Escalate only the decision that requires the owner, with evidence and a specific recommendation. Do not silently relax a grant, change a frozen comparison or expand a ticket.

## Desktop GPU and disk admission

**Exclusive means no competing GPU workload, not sole ownership of the device.** A desktop compositor, CoolerControl or another monitor holding an open handle is not by itself a blocker. Before launch, identify the target, restrict the experiment to it and sample utilization and VRAM over a quiet interval. Record the interval, idle baseline and available headroom against both candidate and whole-card limits. Defer on competing work, insufficient headroom or an unverifiable baseline. Monitor through teardown. If contention starts, stop only the experiment and mark the attempt interrupted, not a model failure.

**A physical read budget does not require cgroup `io.stat`.** For a diagnostic, a conservative upper bound is sufficient unless the approved plan explicitly requires attribution. To use Linux device counters:

1. Identify every physical disk backing the measured workload, including the model and runtime. Count each disk once, not its partitions or device-mapper layers as well. Immediately before the budgeted phase (server launch for a runtime-only cap), record each disk’s identity and sectors read, field 3 of `/sys/block/<disk>/stat`.
2. Monitor the sum of each disk’s increase from baseline multiplied by 512 bytes per sector. Set a stop threshold below the cap before launch, allowing for sampling delay, outstanding reads and shutdown. Monitor through cleanup and retain the final values. Defer or stop if coverage, counter continuity or sufficient stopping margin cannot be established.
3. Report the total as a **device-wide upper bound**, never as the experiment’s own reads. Unrelated I/O may trigger an early stop. Per-process `/proc/<pid>/io` can supplement the record but may miss exited workers. If a comparison needs attributed reads, use verified per-run accounting or leave that metric unmeasured.

Do not stop desktop services, evict other workloads or reconfigure the host to pass these checks. These rules do not grant hardware access, relax resource limits or replace stricter controls in an approved benchmark.

## Before measuring

1. Check live host, device identity, available RAM, group limits, disk space and other users of the machine. Historical values are not reservations. Confirm the [approved run](#hardware-delivery-and-review) and its resource limits. Keep acquisition outside builds and serving. Preserve the running kernel, installed engines, existing models, references and rollback inputs.
2. Record artifact and companion hashes, source, patches, engine and adapter binaries, runtime, driver, template and tokenizer, context and occupied tokens, placement, sampling, seeds, draft and cache state. Verify transferred files at the destination. Use an isolated evidence directory per configuration and attempt.
3. Budget loading, scratch, KV growth, pinned buffers, file cache and teardown. Maintain the agreed hard controls and monitoring through cleanup. Stop only the experiment’s own processes. A busy host is a deferral, not a failed model.
4. Time one workload at a time without competing builds or I/O. For causal comparisons vary one factor, interleave matched trials and publish median and range. Separate startup, native prefill, client time to first token, sustained decode, true reuse and end-to-end task time. Report cold-advised and uncontrolled page cache honestly.
5. Keep every failure, refusal and retry. Preserve first results under the [comparison protocol](../qualification/comparison-protocol.md). For an explicitly requested coding qualification, use the highest eligible occupied rung first down to 98,304. Smaller diagnostics require explicit approval and never qualify a coding model. This floor does not gate engine integration. Separate functional checks, stability, numerical agreement and coding quality. Existing device-specific functional tickets can have different floors.

Never pool seeds, fill a missing result with another device’s run or transfer a tolerance to different weights. An explicitly approved reference from another host, as in #65, must be identified as such. If artifacts, hardware or controls differ, compare **whole setups** rather than attributing the difference to one engine.
