# Owned CPU fixture attempts

```sh
python3 frontend/tests/test_owned_run.py -v
python3 frontend/tests/mixed_turns.py <cpu-adapter> <vocabulary-only.gguf> <new-attempt-directory>
```

The latter runs two mixed cycles against one real loopback adapter and the fake engine. The third argument is a **new directory**, not a trace file. It retains `trace.jsonl`, `adapter.log`, the latest fake plan, and the complete native wire log. Failed attempts are not overwritten. Use a new directory for the next attempt.

## Controller interface

Use `with OwnedRun(directory, command, mode="cpu-fixture", limits=Limits(...), env=env) as run:`. Supply a trusted, small CPU fixture with exactly one direct engine child, bound all workload calls, and keep the fixture's writable paths inside the exclusive attempt directory (the runner sets cwd and `TMPDIR`). After the first complete in-budget sample of the pair, `run.adapter_pid` and `run.identity` are available. Feed `run.emit` to `run_cycle` or emit related JSON events yourself. Use `run.trace` after return or `RunFailed`; keep the original attempt on failure. A normal controller exit requests graceful cleanup. An exception, control-pipe EOF without completion, or guard trip requests immediate cleanup. This interface neither evaluates an uninterrupted verdict nor performs a restart.

The supervisor is a private Linux child subreaper; it takes no external PID, process-group name, or systemd unit as an ownership claim. It sends `SIGTERM` to the verified adapter for graceful exit, then uses pidfds to signal only its own direct children after revalidation, including adopted descendants that detached from the adapter. It reaps until the kernel reports no children or the cleanup deadline expires. `cleaned: true` means the scope is gone, **not** that the workload or graceful cleanup passed. `leaked` records survivors of the graceful window even if forced cleanup succeeds. `cleaned: false` or `cleanup-unconfirmed` is never evidence of recovery.

## Evidence and bounds

The JSONL starts with `attempt` (schema, limits, command, kernel and boot identity), followed by admission/refusal, lifecycle, sample, and workload events. File order and `recorded_at_ns` establish append order across emitters. `at_ns`, when present, is event-origin monotonic time, not necessarily append order. Use the `owned-pair` identities (`pid`, `start_ticks` in this boot; `ppid` describes the observed relationship) and raw per-process samples to compare time series. Samples include process private resident pages, file/shared resident pages, RSS, virtual size, swap, FDs, threads, and kernel read/write byte counters; RSS summed across the observed scope can double-count shared pages. Scope RSS peak is sampled, not a kernel high-water mark. Missing/late samples are explicit `sample-gap` failures, not zero readings. The teardown row includes identities, attempted signals, final status, and leaks/survivors; the trace may be incomplete on evidence I/O failure or forced supervisor loss.

CPU limits use admission headroom, no observed swap, elapsed-time and sampled RSS/scratch/host floors, plus inherited per-process address-space and per-file size rlimits. These are **not** a hard aggregate memory limit, a swap prohibition, a quota, or containment of untrusted commands. Very short resource spikes and pages shared with other workloads are not precisely measurable here. No user systemd instance or delegated cgroup is needed for CPU CI. Any mode other than `cpu-fixture` refuses before launch; group and device peaks are explicitly unmeasured. An actual measurement needs a separate authorized host integration that verifies inputs/runtime and kernel identity and proves hard aggregate memory, no-swap, and storage protections with headroom, device telemetry, and a bounded deadline before launching. Do not select CPU mode to bypass that admission.
