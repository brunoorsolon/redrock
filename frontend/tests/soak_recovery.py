#!/usr/bin/env python3
"""CPU-only post-window recovery rehearsal. The interval and recovery are separate results."""

import argparse
import json
import os
from pathlib import Path
import select
import signal
import time

from mixed_turns import (adapter_fixture, chat_turn, identity, occupancy, published_rows,
                         rehearse, require, wait_for)
from owned_run import MIB, RunFailed
from soak_replay import CPU_REHEARSAL, NS, _resources, read_trace, replay

MEMORY = ("private_bytes", "mapped_file_shmem_rss_bytes", "rss_bytes")
# Freeze a CPU-only memory budget wide enough for adapter allocator variation.
RECOVERY_SOAK = {**CPU_REHEARSAL, "growth": {**CPU_REHEARSAL["growth"], **dict.fromkeys(MEMORY, 16 * MIB)}}


def persist(path, value):
    with path.open("x") as output:
        json.dump(value, output, indent=2, allow_nan=False)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())


def sealed_prefix(path):
    for row in read_trace(path):
        yield row
        if row["event"] == "window-sealed":
            break


def fail_engine(run):
    engine = run.identity["engine"]
    fd = os.pidfd_open(engine["pid"])
    try:
        require(identity(engine["pid"]) == engine, "engine identity changed before failure injection")
        at = time.monotonic_ns()
        signal.pidfd_send_signal(fd, signal.SIGKILL)
        require(select.select([fd], [], [], run.limits.max_gap_seconds)[0], "injected engine did not exit")
        return {"at_ns": at, "exit_observed_at_ns": time.monotonic_ns(), "signal": "SIGKILL", "identity": engine}
    finally:
        os.close(fd)


def first_reply(adapter, vocabulary, directory, previous, evidence, *, wrong_reply=False, baseline=None, tolerance=None):
    with adapter_fixture(adapter, vocabulary, directory) as (run, fixture):
        evidence["identity"] = run.identity
        for role, new in run.identity.items():
            old = previous[role]
            require((new["pid"], new["start_ticks"]) != (old["pid"], old["start_ticks"]),
                    f"replacement reused {role} identity")
        evidence["readiness"] = next(row for row in published_rows(run.trace) if row["event"] == "fixture-start")
        # Match the final warm-up turn's prompt and reply, giving comparable idle occupancy without a second request.
        turn = "after-decode"
        result = chat_turn(fixture, 0, run.emit, turn, reply="Wrong first reply." if wrong_reply else None)
        require(result["observed"] == "reply", "incorrect first replacement reply")
        evidence["first_reply"] = result
        if baseline is not None:
            tokens = occupancy(result)
            require(tokens == baseline["occupancy"], "replacement idle occupancy differs from frozen baseline")
            sample = wait_for(lambda: next((row for row in published_rows(run.trace)
                                            if row["event"] == "sample" and row["at_ns"] > result["at_ns"]), None),
                              "no replacement idle sample after first reply")
            current = _resources(sample, run.identity)
            deltas = {role: {key: current[role][key] - baseline["resources"][role][key] for key in MEMORY}
                      for role in current}
            evidence["memory"] = {"sample": sample, "occupancy": tokens, "deltas": deltas}
            require(all(abs(delta) <= tolerance[key] for values in deltas.values() for key, delta in values.items()),
                    "replacement memory outside frozen baseline tolerance")


def recovery_rehearsal(adapter, vocabulary, directory, *, wrong_reply=False):
    """Use a new directory; retain interval.json, recovery.json and original/replacement traces."""
    directory.mkdir(mode=0o700)
    original, replacement = directory / "original", directory / "replacement"
    evidence = {"source": "cpu-rehearsal", "passed": False, "failure": None,
                "interval": "interval.json", "original_trace": "original/trace.jsonl",
                "replacement_trace": "replacement/trace.jsonl"}
    stage = "interval"
    try:
        try:
            with adapter_fixture(adapter, vocabulary, original, soak=RECOVERY_SOAK) as (run, fixture):
                rehearse(run, fixture)
                verdict = replay(sealed_prefix(run.trace))
                frozen = next(read_trace(run.trace))
                limits = frozen["limits"]
                settings = frozen["soak"]
                baseline = verdict["baseline"]
                persist(directory / "interval.json", verdict)
                shortfall = (f"incomplete interval: require {settings['min_duration_ns']} ns and "
                             f"{settings['min_cycles']} post-warm-up cycles")
                require(verdict["window_complete"] and baseline is not None and not verdict["passed"]
                        and verdict["failures"] == [shortfall] and not verdict["post_window"]["failures"],
                        f"original CPU interval did not seal cleanly: {verdict['failures']}")
                stage = "injection"
                evidence["injection"] = fail_engine(run)
                stage = "cleanup"
                # Wait for the watchdog to observe the real child loss, not an ordinary controller shutdown.
                wait_for(lambda: run.worker.poll() is not None, "no watchdog result after engine exit")
        except RunFailed:
            if stage != "cleanup":
                raise
        rows = list(read_trace(run.trace))
        teardown = next((row for row in rows if row["event"] == "teardown"), None)
        evidence["cleanup"] = teardown
        bound = int((limits["max_gap_seconds"] + limits["kill_seconds"]) * NS)
        elapsed = None if teardown is None else teardown["recorded_at_ns"] - evidence["injection"]["at_ns"]
        evidence.update(cleanup_elapsed_ns=elapsed, cleanup_bound_ns=bound)
        require(teardown is not None and teardown["cleaned"] is True and not teardown["survivors"]
                and not teardown["leaked"] and teardown["guard_failure"] is None
                and not any(row["event"] == "cleanup-unconfirmed" for row in rows), "owned cleanup failed or unconfirmed")
        require(evidence["injection"]["at_ns"] <= teardown["start_ns"] <= teardown["recorded_at_ns"]
                and elapsed <= bound, "owned cleanup outside frozen post-injection bound")
        stage = "replacement"
        tolerance = {key: settings["growth"][key] for key in MEMORY}
        evidence["memory_tolerance_bytes"] = tolerance
        first_reply(adapter, vocabulary, replacement, verdict["identity"], evidence, wrong_reply=wrong_reply,
                    baseline=baseline, tolerance=tolerance)
        evidence["passed"] = True
    except (OSError, RuntimeError, ValueError) as error:
        evidence["failure"] = {"stage": stage, "reason": str(error.__cause__ or error)}
    persist(directory / "recovery.json", evidence)
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    parser.add_argument("vocabulary", type=Path)
    parser.add_argument("attempt", type=Path, help="new directory for both traces and separate verdicts")
    args = parser.parse_args()
    result = recovery_rehearsal(args.adapter, args.vocabulary, args.attempt)
    print(json.dumps({key: result[key] for key in ("source", "passed", "failure")}, indent=2))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
