# z20 Qwen4 reliability pilot (#108): pre-live runbook

**No live result.** The harness is for the qualified CUDA 86 RTX 3080 setup only. CPU fixtures do not qualify the GPU, the workload, or either hardware phase. Keep the issue open until the independent review and the live evidence are complete. No engine/server changes, replacement artifacts, installs, machine configuration, or other hosts are in scope.

## Offline proof and review

From the exact draft head, in an isolated checkout:

```sh
python3 -B docs/qualification/qwen4-rtx3080/test_soak.py -v  # also in ci/validate.sh
REDROCK_TEST_108_KERNEL=1 python3 -B docs/qualification/qwen4-rtx3080/test_soak.py -v
# Optional on z20 only; uses pinned adapter + fake child, never passes the input GGUF to either:
T=$(mktemp -d /tmp/redrock-108-vocab.XXXXXX)
timeout 35 python3 -B docs/qualification/qwen4-rtx3080/probe_soak_vocab.py "$T/proof"
python3 -B -m unittest discover -s frontend/tests -p test_soak_replay.py -v
git diff --check d923fdf2cbe94331cca86bdafeacdfcd85a1bea8..HEAD
```

The portable tests exercise launch/fault races, failure to persist guard diagnostics, fake HTTP cancellation, activity versus passive contexts, durable absolute time and retry accounting, stale replies and a false refusal with GEN. Synthetic replay covers wrong restart reply, premature fault, orphan, closing differences, sample gaps and corrupt evidence; it cannot pass the live CLI. O_DIRECT and Landlock tests need the documented kernel/filesystem opt-in. The optional z20 probe reads at most 16 MiB of GGUF metadata from the pinned path, writes a zero-tensor vocabulary file, then runs the pinned adapter and only the fake child. It exercises template/tokenization, HTTP 400 without GEN, and a native completion with matched GEN/DONE on the real HTTP path. None of these commands loads model weights, runs `ram.c`, or starts a GPU workload.

Inspect [the original setup](../qwen4-rtx3080.md#setup), [#87's records](numerical-repeat/README.md), the [desktop admission policy](../../roadmap/evidence.md#desktop-gpu-and-disk-admission), the exact manifest and commands, stop latency, watchdog and cleanup, btrfs/direct-read behavior and runtime library resolution. The `ram` binary is the installed #87 evidence binary; its recorded path/argv come from the #87 attempts and the pre-live pin is the SHA-256 of that small local executable. If its provenance cannot be confirmed from the recorded `ram.c` and #87 attempt, do not launch. Never substitute another binary or infer a pass from the historical output.

## Freeze and authorize (stat only)

Keep a clean checkout at the reviewed SHA for the entire job. Freeze is not admission; it only takes stats, checks executable source identity and reports the digest of the proposed manifest. Use an evidence path outside the checkout. Keep earlier plan files.

```sh
S=docs/qualification/qwen4-rtx3080/soak.py
P=/absolute/private-directory/108-reviewed-plan.json
R="$HOME/.local/share/redrock/evidence-108"       # the one durable z20 campaign root
python3 -EsB "$S" freeze "$P"
```

Review the printed plan digest, exact head, source file hashes, kernel/boot ID, qualified model/companion, adapter, engine and runtime dependency pins, `ram.c` command, and frozen limits. The manifest binds the existing #108 grant (`redrock-108/8125671451:z20-cuda86-131072/14400s`). The digest is an integrity binding, not a second signature or grant. An inode, runtime, reboot or executable change requires a fresh manifest; review affected executable or envelope changes before live use.

### VRAM gate: launch is blocked at this head

The approved whole-card ceiling is 19 GiB (19,456 MiB); the sampled trip is 18 GiB (18,432 MiB). The seven exact-context #64 runs used 17,669–17,677 MiB including about 407 MiB idle. They include startup, 129K retrieval, and prefill/decode cancellation. This leaves 755 MiB below the trip and 1,779 MiB below the ceiling at the historical high sample. A simple idle-baseline shift to today's allowed 512 MiB gives 17,782 MiB, still 650 MiB below the trip, **but is only a comparison, not a transient allocation bound**. The read-only pmon observation (~42 ms) is not a worst case: each of the three device queries has a bounded timeout, the monitor rejects gaps over 2 s, immediately signals owned processes on a trip, and the 3 s service watchdog is a separate backstop. None bounds how fast CUDA can allocate, how long VRAM takes to return, or unobserved foreign allocations.

At pinned `080c577`, `src/poly/engine.cpp:4475–4525` allocates scratch/cache at load and can premap the entire KV context when all experts are cached and free space covers full KV + an arena piece + reserve. `cover()` returns without growing already-mapped rows and `lend_prompt()` does not lend when all experts are cached. #64's adapter logs verify all 10,240 experts resident, 131072 context, 2048 MiB reserve, no batch slots or conversation cache, and 2,838 MiB free at ready for the functional run. This harness records and checks those placement signals (at least 2560 MiB free); the pinned READY log does **not** prove KV rows or prompt work state. In particular `alloc()` at lines 5089–5095 can set `work_lent_` before the first prompt independent of `all_cached()`, so the initial long prompt may enter `take_prompt()` at lines 3495–3544, whose quarter reserve is just 512 MiB (20,480−512 = 19,968 MiB, already above the approved cap). Context, one slot, request length and decode caps bound workload shape, not that allocation or CUDA first-use workspace. Driver MIG is N/A; no verified hard whole-card VRAM enclosure was found on z20 and a user cgroup does not provide one.

Consequently `VRAM_BOUND_ESTABLISHED` is false in this candidate and cannot be bypassed with a runtime flag. The in-envelope route is independently demonstrating a maximum startup and first-use allocation (including work/VMM rounding, any lazy CUDA workspace, and cleanup latency) for these exact binaries/argv and the accepted idle envelope, then reviewing the resulting executable guard. CUDA MPS offers per-client device-memory limits, not the desktop whole-card limit: unrelated contexts and MPS server allocations are outside the client limit, and MPS would change execution, scheduling and ownership from #64. MPS, a larger reserve, changed placement, allocator instrumentation, or calibration would require separate scope and review; none is a workaround for this draft. No live run is required or permitted to obtain this worker's evidence.

## Live handoff (do not run during offline implementation)

```sh
# Handoff only: at this head the VRAM gate refuses before submission.
# Once the margin blocker is resolved at an independently reviewed executable head,
# refreeze and use its exact manifest digest under the existing objective grant:
python3 -EsB "$S" launch "$R" "$P" --plan-digest '<digest printed by freeze>'
A="$R/001"          # use the attempt path printed by launch; never reuse an attempt
python3 -EsB "$S" status "$A"
python3 -EsB "$S" stop "$A"   # only when requesting a stop: persistent, owned attempt only
# After the service terminates:
python3 -EsB "$S" replay "$A"
```

`launch`, `stop`, and `status` return independently of the workload. The transient user service has its own wall limit, kill-on-watchdog, group memory and no-swap limits; z20's user manager reported lingering enabled. If the manager is missing or these controls cannot be read back, do not use an unguarded foreground run. If an emergency requires service termination, use only `systemctl --user stop redrock-108-<attempt-number>.service`; this can make closing integrity/cleanup unconfirmed and the reservation non-retryable. Never kill a foreign process, stop desktop services, or remove/reset the ledger to get another window.

Quiet means at least 10 seconds on the identified card, ≤5% device utilization, ≤512 MiB idle VRAM and ≤64 MiB fluctuation. Known-owned clients are distinguished by membership and pair identity. Passive contexts (graphics, compute or monitor) are not blockers by type. Per-client SM/memory/media activity, whole-device media activity and PCIe traffic are checked. Measurably inactive foreign contexts do not cause owned PCIe transfers to be flagged; busy device counters with missing foreign activity attribution stop as unverifiable, separately from detected contention. NVML cannot prove attribution for every copy/graphics operation, and one idle sample is not admission. Sampling is nominally 0.5 s, and gaps over 2 s (or a suspend) invalidate the run. The independent user-service watchdog is 3 s. Startup requires ≥53 GiB available; the run stops below 9 GiB, with ≥1 GiB margin over the 8 GiB floor. Hard controls are `memory.max=44 GiB`, `memory.swap.max=0` and `pids.max=256`; the memory trip is 42 GiB. If `io.stat` is absent, live per-process read/write counters are still required. Device peaks are sampled, process I/O ends at each process's last sample, and cgroup page cache is not claimed to have been evicted.

One slot reserves 9600 s before scheduling from a campaign maximum of 14400 s. It includes pin verification, both RAM checks, startup/warm-up, ≥7200 uninterrupted seconds and ≥10 cycles, bounded restart, and teardown. The reservation file and campaign directory are fsynced before submission. A service start after the 10 s reservation horizon is refused; the manager runtime is reduced by the start allowance and cleanup bound, so a delayed start does not move the absolute deadline. A reboot or killed worker cannot refund an unsealed reservation. Sealed elapsed charges start at reservation, include submission and teardown, and round up; retry requires a recoverable seal and another complete reservation. If a payload started, retry requires opening RAM evidence, cleanup after the latest authorized adapter payload, a closing RAM check tied to that cleanup, and intact raw adapter logs flushed before sealing. Ordinary payloads recheck the stop marker and witness after trace publication and immediately before exec; only the deliberate closing RAM check may ignore stop after verified cleanup and within its reserved time. Opening or closing RAM differences block retry; report them to the owner. During an unsafe interruption the closing check can remain unmeasured rather than resume an unsafe workload, making that attempt untrusted. Keep all refusals even when the previous reservation blocks the next start. An exhausted record slot budget does not allow creating a new root.

Eight bounded slots retain attempts below 10 GiB aggregate. Each has only fixed-name files and an allocation reservation under 1280 MiB; service payloads cannot create/write/truncate files except via inherited bounded log descriptors (Landlock and `RLIMIT_FSIZE`), and the main JSONL writer separately byte-bounds output. No cache directories or output files outside the attempt are needed. Pin checking uses aligned direct reads for full model/table content under the guards, and verifies the recorded pin identities immediately before start; no file is downloaded, evicted, or replaced. Quiet/guards are monitored during pin checks too.

## Workload and evidence

The manifest binds [the workload source](soak_workload.py) and [the tool fixture](../comparison-tool-continuation.json). Temperature is zero, 131072 context, one slot, stock FP16 placement and drafting off. `/completion` token arrays extend the exact submitted prompt plus the exact streamed native token IDs; the edited tail diverges from that same resident prefix. Native reuse permits the checkpoint rollback range measured in #64 (2048 tokens) and is retained, not claimed as reuse of every token. Every cycle covers a short stream, a bounded 28–50k-token fresh long turn, extension, edit, tool round trip, oversize refusal, prefill cancellation within verified 50–75k-token progress before text, decode cancellation after text, and checked follow-ups. Fixed-width cycle markers make expected text distinct without changing final idle occupancy; tool continuations also change the expected code. Native `GEN` and `DONE` task, counts, finish/reuse and zero drafts are tied to the exact pair and raw log byte ranges. Preparation and oversize refusal may not dispatch GEN, even when no DONE follows. The frozen HTTP limits range from 15 s to 120 s by turn; a cycle is at most 240 s with a 60 s minimum cadence. At equal final idle occupancy it compares descriptors/threads (+8), private RSS (+512 MiB), and whole/mapped RSS (+1 GiB) against the first measured cycle.

The worker seals the window and its post-boundary resource witness before sending intentional SIGKILL to the *owned engine PID*. No injected restart rescues an incomplete interval. Cleanup is bounded to 20 s; require no experiment PIDs on the device or in its unit other than the controller, baseline VRAM +64 MiB and baseline host available/anonymous cgroup memory within 2 GiB. Start one new owned pair, check its first reply and clean it up. Run the exact #87 command immediately before the first launch and after measurement cleanup: first 14 GiB of part one, 40 passes, 8 threads, zero differences. Stdout, status and argv are retained; opening failure blocks launch and closing failure leaves even an otherwise passing result untrusted.

Keep the original `plan.json`, `trace.jsonl`, `soak.log`, `restart.log`, and `receipt.json`, plus `stop` where present. After termination publish the raw traces and log digests with replay output and list all prior refusals/failures; don't publish reconstructed replacements. The receipt and record chain detect corruption and truncation, not a hostile writer who can replace the whole evidence directory. Replay on the same executable source revision; it recomputes request hashes from the frozen workload and raw preparation responses, checks evidence order and identity, rejects unowned GEN/DONE in startup and any unconsumed log tail, and reports latency, gaps, trends, window, recovery and integrity separately. A failure may leave later stages unmeasured. No CUDA result establishes HIP behavior.
