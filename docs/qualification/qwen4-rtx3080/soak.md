# z20 Qwen4 reliability pilot (#108): pre-live runbook

**No live result.** The harness is for the qualified CUDA 86 RTX 3080 setup only. CPU fixtures do not qualify the GPU, the workload, or either hardware phase. Keep the issue open until the independent review and the live evidence are complete. No engine/server changes, replacement artifacts, installs, machine configuration, or other hosts are in scope.

## Offline proof and review

From the exact draft head, in an isolated checkout:

```sh
python3 -B docs/qualification/qwen4-rtx3080/test_soak.py -v
python3 -B -m unittest discover -s frontend/tests -p test_soak_replay.py -v
git diff --check d923fdf2cbe94331cca86bdafeacdfcd85a1bea8..HEAD
```

The first command exercises fake HTTP cancellation, kernel write restrictions against tiny fake files, direct reads of a tiny fake file, GPU/telemetry guards, integrity signatures, elapsed reservations and scratch accounting, and deterministic synthetic replay with wrong restart reply, premature fault, orphan, closing differences, sample gap and corrupt evidence controls. The synthetic time and workload data cannot pass the live CLI. The existing replay regressions check the #104 seam. These commands do not execute the qualified adapter, the model, `ram.c`, or a GPU workload.

Inspect [the original setup](../qwen4-rtx3080.md#setup), [#87's records](numerical-repeat/README.md), the [desktop admission policy](../../roadmap/evidence.md#desktop-gpu-and-disk-admission), the exact manifest and commands, stop latency, watchdog and cleanup, btrfs/direct-read behavior and runtime library resolution. The `ram` binary is the installed #87 evidence binary; its recorded path/argv come from the #87 attempts and the pre-live pin is the SHA-256 of that small local executable. If its provenance cannot be confirmed from the recorded `ram.c` and #87 attempt, do not launch. Never substitute another binary or infer a pass from the historical output.

## Freeze and authorize (stat only)

Keep a clean checkout at the reviewed SHA for the entire job. Freeze is not admission; it only takes stats, checks executable source identity and reports the digest of the proposed manifest. Use an evidence path outside the checkout. Keep earlier plan files.

```sh
S=docs/qualification/qwen4-rtx3080/soak.py
P=/absolute/private-directory/108-reviewed-plan.json
R="$HOME/.local/share/redrock/evidence-108"       # the one durable z20 campaign root
python3 -EsB "$S" freeze "$P"
```

Review the printed plan digest, exact head, source file hashes, kernel/boot ID, qualified model/companion, adapter, engine and runtime dependency pins, `ram.c` command, and all frozen limits. Software preflight is required at that exact head before the owner explicitly authorizes this exact plan digest. An inode, runtime, reboot or executable change requires a new frozen manifest and appropriate independent review; do not lower or work around the gates.

**VRAM admission is conditional.** `19 GiB` is the approved whole-card ceiling, `18 GiB` the trip, leaving `1024 MiB` for observation/shutdown; the pinned command already has the qualified `2048 MiB` reserve. #64 observed about 17.26 GiB at 131072, which is not an allocation bound for this workload. RTX 3080 reports MIG N/A; sampled telemetry is not a hard VRAM quota. The owner must independently verify that 1024 MiB covers allocation bursts and stopping latency for this exact configuration. If that cannot be established from accepted evidence, **do not launch**. Passing the flag is an explicit attestation, not a way to manufacture margin evidence. Do not acquire another artifact, run a calibration under this offline phase, or reconfigure the host to make admission pass.

## Live handoff (do not run during offline implementation)

```sh
# Only after independent exact-head offline proof and separate owner authorization for this plan and margin:
python3 -EsB "$S" launch "$R" "$P" --approve-plan '<owner-approved digest>' --verified-vram-margin-mib 1024
A="$R/001"          # use the attempt path printed by launch; never reuse an attempt
python3 -EsB "$S" status "$A"
python3 -EsB "$S" stop "$A"   # only when requesting a stop: persistent, owned attempt only
# After the service terminates:
python3 -EsB "$S" replay "$A"
```

`launch`, `stop`, and `status` return independently of the workload. The transient user service has its own wall limit, kill-on-watchdog, group memory and no-swap limits; z20's user manager reported lingering enabled. If the manager is missing or these controls cannot be read back, do not use an unguarded foreground run. If an emergency requires service termination, use only `systemctl --user stop redrock-108-<attempt-number>.service`; this can make closing integrity/cleanup unconfirmed and the reservation non-retryable. Never kill a foreign process, stop desktop services, or remove/reset the ledger to get another window.

Quiet means at least 10 seconds on the identified card, ≤5% device utilization, ≤512 MiB idle VRAM and ≤64 MiB fluctuation. Known-owned clients are distinguished by membership and pair identity; foreign compute, active graphics, or unverifiable client activity interrupts/refuses the experiment. Idle graphics handles alone do not refuse it. Sampling is nominally 0.5 s, and gaps over 2 s (or a suspend) invalidate the run. The independent user-service watchdog is 3 s. Startup requires ≥53 GiB available; the run stops below 9 GiB, with ≥1 GiB margin over the 8 GiB floor. Hard controls are `memory.max=44 GiB`, `memory.swap.max=0` and `pids.max=256`; the memory trip is 42 GiB. If `io.stat` is absent, live per-process read/write counters are still required. Device peaks are sampled, process I/O ends at each process's last sample, and cgroup page cache is not claimed to have been evicted.

One slot reserves 9600 s before scheduling from a campaign maximum of 14400 s. It includes pin verification, both RAM checks, startup/warm-up, ≥7200 uninterrupted seconds and ≥10 cycles, bounded restart, and teardown. A reboot or killed worker cannot refund an unsealed reservation. The durable ledger charges monotonic time through cleanup; retry is not automatic and requires a recoverable, sealed disposition and another complete reservation. Opening or closing RAM differences block retry; report them to the owner. During an unsafe interruption the closing check can remain unmeasured rather than resume an unsafe workload, making that attempt untrusted. Keep all refusals even when the previous reservation blocks the next start. An exhausted record slot budget does not allow creating a new root.

Eight bounded slots retain attempts below 10 GiB aggregate. Each has only fixed-name files and an allocation reservation under 1280 MiB; service payloads cannot create/write/truncate files except via inherited bounded log descriptors (Landlock and `RLIMIT_FSIZE`), and the main JSONL writer separately byte-bounds output. No cache directories or output files outside the attempt are needed. Pin checking uses aligned direct reads for full model/table content under the guards, and verifies the recorded pin identities immediately before start; no file is downloaded, evicted, or replaced. Quiet/guards are monitored during pin checks too.

## Workload and evidence

The manifest binds [the workload source](soak_workload.py) and [the tool fixture](../comparison-tool-continuation.json). Temperature is zero, 131072 context, one slot, stock FP16 placement and drafting off. `/completion` token arrays extend the exact submitted prompt plus the exact streamed native token IDs; the edited tail diverges from that same resident prefix. Native reuse permits the checkpoint rollback range measured in #64 (2048 tokens) and is retained, not claimed as reuse of every token. Every cycle covers a short stream, a 32–48k-token fresh long turn, extension, edit, tool round trip, oversize refusal, prefill cancellation observed inside progress before text, decode cancellation after text, and distinct checked follow-ups. Native `DONE` task, counts, finish/reuse and zero drafts are tied to the exact pair and raw log byte ranges. Oversize refusal must not dispatch a native completion. The frozen HTTP limits range from 15 s to 120 s by turn; a cycle is at most 240 s with a 60 s minimum cadence. At equal final idle occupancy it compares descriptors/threads (+8), private RSS (+512 MiB), and whole/mapped RSS (+1 GiB) against the first measured cycle.

The worker seals the window and its post-boundary resource witness before sending intentional SIGKILL to the *owned engine PID*. No injected restart rescues an incomplete interval. Cleanup is bounded to 20 s; require no experiment PIDs on the device or in its unit other than the controller, baseline VRAM +64 MiB and baseline host available/anonymous cgroup memory within 2 GiB. Start one new owned pair, check its first reply and clean it up. Run the exact #87 command immediately before the first launch and after measurement cleanup: first 14 GiB of part one, 40 passes, 8 threads, zero differences. Stdout, status and argv are retained; opening failure blocks launch and closing failure leaves even an otherwise passing result untrusted.

Keep the original `plan.json`, `trace.jsonl`, `soak.log`, `restart.log`, and `receipt.json`, plus `stop` where present. After termination publish the raw traces and log digests with replay output and list all prior refusals/failures; don't publish reconstructed replacements. The receipt and record chain detect corruption and truncation, not a hostile writer who can replace the whole evidence directory. Replay on the same executable source revision; it recomputes request hashes from the frozen workload and raw preparation responses, checks evidence order and identity, and reports latency, gaps, trends, window, recovery and integrity separately. A failure may leave later stages unmeasured. No CUDA result establishes HIP behavior.
