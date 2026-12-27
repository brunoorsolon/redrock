#!/usr/bin/env python3
"""Replay one ordered OwnedRun attempt. A replay result is not hardware provenance."""

import argparse
import json
from collections import deque
from math import isfinite
from pathlib import Path

NS = 10**9
MIN_NS = 120 * 60 * NS
MIN_CYCLES = 10
TURNS = ("short", "long", "extension", "edited-tail", "tool-call", "tool-result", "refusal",
         "after-refusal", "cancel-prefill", "after-prefill", "cancel-decode", "after-decode")
GROWTH = ("private_bytes", "mapped_file_shmem_rss_bytes", "rss_bytes", "fds", "threads")
COUNTERS = (*GROWTH, "virtual_bytes", "swap_bytes", "read_bytes", "write_bytes")
CPU_REHEARSAL = {"source": "cpu-rehearsal", "warmup_cycles": 1, "min_duration_ns": MIN_NS,
                 "min_cycles": MIN_CYCLES, "request_max_ns": 5 * NS, "first_token_max_ns": 5 * NS,
                 "growth": {key: (8 * 1024**2 if key.endswith("_bytes") else 2) for key in GROWTH}}
FAULTS = {"refused", "guard-failure", "sample-gap", "workload-error", "cleanup-unconfirmed"}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def count(value):
    need(type(value) is int and value >= 0, "expected a nonnegative integer")
    return value


def finite(value):
    if isinstance(value, float):
        need(isfinite(value), "nonfinite evidence")
    elif isinstance(value, dict):
        for item in value.values():
            finite(item)
    elif isinstance(value, list):
        for item in value:
            finite(item)
    return value


def identity(pair):
    need(pair.keys() == {"adapter", "engine"}, "expected only the owned adapter/child pair")
    adapter, engine = (pair[key] for key in ("adapter", "engine"))
    for proc in (adapter, engine):
        need(count(proc["pid"]) > 0 and count(proc["start_ticks"]) > 0, "missing process identity")
        count(proc["ppid"])
    need(engine["pid"] != adapter["pid"] and engine["ppid"] == adapter["pid"], "invalid adapter/child pair")
    return pair


def verify_cpu_cycle(number, exchanges):
    """Apply the existing fixture workload and its raw HTTP/native verifier to recorded exchanges."""
    from mixed_turns import CHAT, require, run_cycle, sse_json, streamed_text, verify

    pairs = iter(exchanges)

    class RecordedFixture:
        def exchange(self, kind, cycle, name, path, body):
            req, res = next(pairs)
            need((req["event"], req["cycle"], req["turn"], req["path"], req["body"], req["method"])
                 == (kind, cycle, name, path, body, "POST"), f"unexpected request for {name}: {path}")
            return req, res

        def prepare(self, cycle, name, path, body, key):
            _, res = self.exchange("prepare-request", cycle, name, path, body)
            need(res["status"] == 200 and not res["native"], f"failed preparation: {name}")
            return res["body"][key]

        def tokenize(self, emit, cycle, name, text, *, add_special=False):
            ids = self.prepare(cycle, name, "/tokenize", {"content": text, "add_special": add_special}, "tokens")
            require(isinstance(ids, list) and (ids or not text) and all(type(t) is int and t >= 0 for t in ids),
                    "invalid prepared tokens")
            return ids

        def turn(self, emit, cycle, name, path, body, expected, *, mode="reply", reply=None):
            text = reply if reply is not None else expected.get("content", "")
            ids = self.tokenize(emit, cycle, name, text) if text else []
            prompt = body.get("prompt")
            if path == CHAT:
                rendered = self.prepare(cycle, name, "/apply-template", body, "prompt")
                need(isinstance(rendered, str) and rendered, "missing chat template evidence")
                prompt = self.tokenize(emit, cycle, name, rendered, add_special=True)
            req, res = self.exchange("request", cycle, name, path, body)
            need((req["expected"], req["control"], req["planned_tokens"], req["expected_prompt"])
                 == (expected, mode, ids, prompt), f"request plan changed: {name}")
            previous = req["at_ns"]
            for row in res["native"]:
                stamp = count(row["at_ns"])
                need(previous <= stamp <= res["at_ns"], "native event outside its request or out of order")
                previous = stamp
                fields = row["line"].split()
                if fields[0] in {"DONE", "PP"}:
                    ms = [float(field) for field in fields[3:5]]
                    need(len(ms) == 2 and all(isfinite(x) and x >= 0 for x in ms), "nonfinite/invalid native timings")
            outcome = verify(req, res)
            need(outcome in {"reply", "tool-call", "context-refusal", "cancel-prefill", "cancel-decode"},
                 f"invalid workload outcome: {outcome}")
            chunks = [finite(sse_json(line.encode())) for line in res["sse"]]
            has_token = any(map(streamed_text, chunks))
            need(has_token == ("first_token_at_ns" in res), "missing or unexpected first-token evidence")
            if has_token:
                native = next(row for row in res["native"] if row["direction"] == "out" and row["line"].startswith("T "))
                need(native["at_ns"] <= res["first_token_at_ns"] <= res.get("disconnect_at_ns", res["at_ns"]),
                     "first-token observation conflicts with native or HTTP order")
            return res

    occupancy = run_cycle(RecordedFixture(), number, None)
    need(next(pairs, None) is None, "extra workload exchanges")
    return occupancy


def replay(rows, *, verify_cycle=verify_cpu_cycle):
    """Validate arrival order, then evaluate one complete attempt; never rebaseline after a fault.

    verify_cycle(number, exchanges) must independently verify the expected workload and return
    actual idle occupancy. Only synthetic tests may replace the CPU verifier here.
    """
    report = {"passed": False, "source": None, "duration_ns": 0, "verified_progress_ns": 0, "cycles": 0,
              "window_complete": False, "identity": None, "failures": [], "sample_gaps": [], "max_sample_gap_ns": None,
              "post_window": {"teardown_confirmed": False, "failures": []},
              "latency": {"request_max_ns": None, "first_token_max_ns": None},
              "baseline": None, "idle_trend": [], "resource_peaks": {"cgroup_peak_bytes": None,
                                                                     "device_peak_bytes": None}}
    try:
        _replay(rows, verify_cycle, report)
    except (ValueError, KeyError, TypeError, IndexError, StopIteration, RuntimeError, OverflowError, AttributeError) as exc:
        failures = report["post_window"]["failures"] if report["window_complete"] else report["failures"]
        failures.append(str(exc) or "missing expected evidence")
    report["passed"] = report["window_complete"] and not report["failures"]
    return report


def _replay(rows, verify_cycle, report):
    records = iter(rows)
    attempt = finite(next(records))
    need(attempt["event"] == "attempt" and attempt["schema"] == 1, "expected initial OwnedRun attempt")
    frozen_at = arrival = count(attempt["recorded_at_ns"])
    need(isinstance(attempt["host"]["boot_id"], str) and attempt["host"]["boot_id"], "missing boot identity")
    settings = attempt["soak"]
    source = report["source"] = settings["source"]
    guarded = attempt["mode"] == "guarded-cpu-fixture"
    need(attempt["mode"] in {"cpu-fixture", "guarded-cpu-fixture"} and source in {"cpu-rehearsal", "synthetic"},
         "unsupported evidence provenance (hardware measurements are not admitted)")
    need(count(settings["warmup_cycles"]) == 1 and count(settings["min_duration_ns"]) >= MIN_NS
         and count(settings["min_cycles"]) >= MIN_CYCLES, "frozen window weakens the uninterrupted gate")
    growth = settings["growth"]
    need(growth.keys() == set(GROWTH), "incomplete frozen growth limits")
    for limit in growth.values():
        count(limit)
    for key in report["latency"]:
        need(count(settings[key]) > 0, f"invalid frozen {key}")
    limits = attempt["limits"]
    times = (limits[key] for key in ("interval_seconds", "max_gap_seconds", "seconds", "startup_seconds"))
    interval, max_gap, deadline, startup = [value * NS if type(value) in (float, int) else 0 for value in times]
    need(0 < interval < max_gap < deadline and 0 < startup <= deadline, "invalid frozen sampling limits")
    for key in ("rss_bytes", "cgroup_memory_bytes", "cgroup_tasks", "available_bytes", "free_bytes", "scratch_bytes"):
        need(count(limits[key]) > 0, f"invalid frozen {key}")

    def host_limits(observation):
        need(count(observation["available_bytes"]) >= limits["available_bytes"]
             and count(observation["free_bytes"]) >= limits["free_bytes"]
             and count(observation["scratch_bytes"]) < limits["scratch_bytes"], "host or scratch limit violated")

    pair = adapter = launch = sample = start = end = pending = None
    exchanges = []
    idle_spans, idle = deque(), deque()
    cycle = None
    done = -1
    occupancy = workload_time = None
    admitted = None
    fixture_started = kernel_guards = teardown = False
    last_sample = None
    verified_idle_at = None
    rss_peak = group_peak = 0

    def gap(previous, stamp):
        length = stamp - previous
        if not report["window_complete"]:
            report["max_sample_gap_ns"] = max(report["max_sample_gap_ns"] or 0, length)
        if length > max_gap:
            if not report["window_complete"]:
                report["sample_gaps"].append({"previous_at_ns": previous, "at_ns": stamp, "gap_ns": length})
            raise ValueError("telemetry gap exceeds frozen limit")

    def compare_idle():
        nonlocal verified_idle_at
        while idle_spans:
            lower, upper, number, tokens = idle_spans[0]
            while idle and idle[0]["at_ns"] < lower:
                idle.popleft()
            # Keep the latest sample provisional while a controller boundary could still overlap it.
            while idle and (idle[0]["at_ns"] < sample["at_ns"] if upper is None
                            else idle[0]["collected_through_ns"] <= upper):
                trend = {**idle.popleft(), "cycle": number, "occupancy": tokens}
                resources = trend["resources"]
                if report["baseline"] is None:
                    report["baseline"] = trend
                baseline = report["baseline"]
                need(tokens == baseline["occupancy"], "idle occupancy differs from frozen baseline")
                deltas = {role: {key: resources[role][key] - baseline["resources"][role][key] for key in GROWTH}
                          for role in ("adapter", "engine")}
                report["idle_trend"].append({**trend, "growth": deltas})
                for role, counters in deltas.items():
                    for key, delta in counters.items():
                        need(delta <= growth[key], f"idle growth exceeds frozen tolerance: {role} {key}")
                verified_idle_at = trend["at_ns"]
                report["verified_progress_ns"] = verified_idle_at - start
            # Samples cannot overlap each other: only the watchdog can retire a closed span.
            if upper is None or sample["at_ns"] < upper:
                return
            need(verified_idle_at is not None, "missing comparable idle telemetry")
            gap(verified_idle_at, upper)
            verified_idle_at = None
            idle_spans.popleft()
        idle.clear()

    def close_idle(boundary):
        lower, _, number, tokens = idle_spans[-1]
        idle_spans[-1] = (lower, boundary, number, tokens)
        compare_idle()

    for row in records:
        finite(row)
        event = row["event"]
        recorded = count(row["recorded_at_ns"])
        need(recorded > arrival, "trace arrival order is not strictly increasing")
        arrival = recorded
        stamp = count(row.get("at_ns", recorded))
        need(frozen_at < stamp <= recorded, "event timestamp is outside this attempt's publication bounds")
        if event in FAULTS:
            if end is not None and stamp <= end:
                report["window_complete"] = False
                report["duration_ns"] = 0
                report["verified_progress_ns"] = min(report["verified_progress_ns"], max(0, stamp - start - 1))
            if event == "sample-gap" and not report["window_complete"]:
                report["sample_gaps"].append(row)
            raise ValueError(f"{event}: {row['reason']}")
        need(not teardown, "unexpected event after teardown")
        if event == "admitted":
            need(admitted is None and launch is None, "duplicate or late admission")
            admitted = recorded
        elif event == "adapter-start":
            need(admitted is not None and launch is None and row["at_ns"] > admitted,
                 "adapter started again or without admission")
            adapter, launch = row["identity"], stamp
        elif event == "kernel-guards":
            expected = {"memory.max": limits["cgroup_memory_bytes"], "memory.swap.max": 0, "pids.max": limits["cgroup_tasks"]}
            need(guarded and launch is not None and not kernel_guards and row["controls"] == expected,
                 "guarded scope controls missing or changed")
            kernel_guards = True
        elif event == "sample":
            need(launch is not None, "sample before adapter start")
            through = count(row["collected_through_ns"])
            previous = launch if sample is None else sample["collected_through_ns"]
            need(previous <= row["at_ns"] <= through <= recorded and (sample is None or sample["at_ns"] < stamp),
                 "resource observations out of monotonic order")
            gap(launch if sample is None else sample["at_ns"], recorded)
            need(recorded - launch < deadline, "sampling exceeded frozen watchdog deadline")
            sample = row
            rss = sum(count(p["rss_bytes"]) for p in row["processes"])
            need(rss == count(row["scope_rss_bytes"]) < limits["rss_bytes"]
                 and all(count(p["swap_bytes"]) == 0 for p in row["processes"]), "scope memory/no-swap limit violated")
            host_limits(row)
            need(row["device_peak_bytes"] is None, "CPU trace contains untrusted device evidence")
            peak = count(row["sampled_scope_rss_peak_bytes"])
            need(peak == max(rss_peak, rss), "invalid scope RSS peak")
            rss_peak = peak
            if end is None or through <= end:
                report["resource_peaks"]["scope_rss_bytes"] = peak
            if guarded and (kernel_guards or pair is not None):
                peak = count(row["cgroup_peak_bytes"])
                need(count(row["cgroup_current_bytes"]) < limits["rss_bytes"] and peak < limits["cgroup_memory_bytes"]
                     and count(row["cgroup_swap_bytes"]) == 0
                     and all(count(row["cgroup_memory_events"][key]) == 0 for key in ("oom", "oom_kill", "max")),
                     "cgroup memory/no-swap limit violated")
                need(peak >= group_peak, "cgroup peak went backwards")
                group_peak = peak
                if end is None or through <= end:
                    report["resource_peaks"]["cgroup_peak_bytes"] = group_peak
            else:
                need(row["cgroup_peak_bytes"] is None, "unexpected cgroup evidence")
            if pair is not None:
                resources = _resources(row, pair)
                if last_sample is not None:
                    need(all(resources[role][key] >= last_sample[role][key] for role in resources
                             for key in ("read_bytes", "write_bytes")), "process I/O counters went backwards")
                last_sample = resources
                if idle_spans:
                    idle.append({"at_ns": stamp, "collected_through_ns": through, "resources": resources,
                                 "scope_rss_bytes": rss, "cgroup_peak_bytes": row["cgroup_peak_bytes"],
                                 "cgroup_io_stat": row.get("cgroup_io_stat")})
                    compare_idle()
        elif event == "window-sealed":
            need(end is not None and not idle_spans and not report["window_complete"] and sample["at_ns"] >= end
                 and row["sample_at_ns"] == sample["at_ns"] and row["identity"] == pair
                 and sample["collected_through_ns"] <= stamp and stamp - sample["at_ns"] <= max_gap,
                 "missing verified watchdog coverage after window end")
            report["verified_progress_ns"] = report["duration_ns"] = end - start
            report["window_complete"] = True
            if report["duration_ns"] < settings["min_duration_ns"] or report["cycles"] < settings["min_cycles"]:
                report["failures"].append(f"incomplete interval: require {settings['min_duration_ns']} ns and "
                                          f"{settings['min_cycles']} post-warm-up cycles")
            elif source == "cpu-rehearsal":
                report["failures"].append("bounded CPU rehearsal cannot qualify an uninterrupted soak")
        elif event == "owned-pair":
            need(pair is None and sample is not None and adapter == row["identity"]["adapter"]
                 and row["at_ns"] == sample["at_ns"] and (not guarded or kernel_guards)
                 and recorded - launch < startup, "unexpected ownership transition")
            pair = report["identity"] = identity(row["identity"])
            last_sample = _resources(sample, pair)
        elif event == "teardown":
            need(report["window_complete"], "missing watchdog coverage after window end")
            need(count(row["start_ns"]) >= sample["collected_through_ns"] and row["start_ns"] <= recorded
                 and row["cleaned"] is True and type(row["adapter_returncode"]) is int and row["adapter_returncode"] == 0
                 and row["leaked"] == row["survivors"] == [] and row["guard_failure"] is None
                 and row["cgroup_populated"] is (False if guarded else None), "incomplete interval or unsuccessful teardown")
            action, = row["actions"]
            need(action["signal"] == "SIGTERM" and action["identity"] == pair["adapter"] and action["sent"] is True
                 and row["start_ns"] <= count(action["at_ns"]) <= recorded, "missing verified end-of-attempt shutdown")
            host = row["last_host_sample"]
            need(action["at_ns"] <= count(host["at_ns"]) <= recorded, "missing final teardown observation")
            host_limits(host)
            teardown = report["post_window"]["teardown_confirmed"] = True
        else:
            need(pair is not None and row["identity"] == pair and end is None, "ownership changed or workload outside window")
            need(row["at_ns"] > (workload_time if workload_time is not None else launch),
                 "workload timestamps went backwards")
            need(stamp - launch < deadline, "workload exceeded frozen watchdog deadline")
            if event == "fixture-start":
                need(not fixture_started and done == -1 and cycle is None, "duplicate or late fixture start")
                fixture_started = True
            elif event == "window-start":
                need(start is None and done == 0 and cycle is None, "window does not follow one completed warm-up")
                start = stamp
                idle_spans.append((stamp, None, done, occupancy))
            elif event == "cycle-start":
                need(fixture_started and cycle is None and count(row["cycle"]) == done + 1
                     and (start is not None or done == -1), "duplicate or misplaced cycle start")
                if start is not None:
                    close_idle(stamp)
                cycle = row["cycle"]
            elif event in {"request", "prepare-request"}:
                need(cycle is not None and row["cycle"] == cycle and pending is None, "unexpected request")
                pending = row
            elif event in {"result", "prepare-result"}:
                need(pending is not None and row["cycle"] == cycle and row["turn"] == pending["turn"]
                     and event == ("result" if pending["event"] == "request" else "prepare-result")
                     and (event == "result" or row["path"] == pending["path"]), "unmatched request result")
                need("failure" not in row and "timeout_at_ns" not in row, "failed/timeout request: " + row["turn"])
                _latency(pending, row, settings, report, post_warmup=start is not None)
                exchanges.append((pending, row))
                pending = None
            elif event == "cycle-end":
                need(cycle is not None and row["cycle"] == cycle and pending is None, "cycle ended with missing completion")
                need(tuple(req["turn"] for req, _ in exchanges if req["event"] == "request") == TURNS,
                     "cycle lacks distinct expected turns or follow-ups")
                seen = count(verify_cycle(cycle, exchanges))
                need(seen > 0 and seen == count(row["occupancy"]), "idle occupancy not backed by workload evidence")
                done, cycle, occupancy = cycle, None, seen
                report["cycles"] = done
                exchanges.clear()
                if start is not None:
                    idle_spans.append((stamp, None, done, occupancy))
            elif event == "window-end":
                need(start is not None and cycle is None and done > 0, "window ended without a complete interval")
                close_idle(stamp)
                end = stamp
            else:
                raise ValueError(f"unknown evidence event: {event}")
            workload_time = stamp
    need(end is not None, "incomplete trace (missing window end)")
    need(report["window_complete"], "missing watchdog coverage after window end")


def _resources(sample, pair):
    processes = sample["processes"]
    need(len(processes) == 2, "missing or additional processes in owned scope")
    resources = {}
    for role, ident in pair.items():
        matches = [p for p in processes if p["identity"] == ident]
        need(len(matches) == 1, f"owned {role} identity missing or replaced in sample")
        resources[role] = {key: count(matches[0][key]) for key in COUNTERS}
    return resources


def _latency(request, result, settings, report, *, post_warmup):
    begin, end = request["at_ns"], result["at_ns"]
    latencies = {"request_max_ns": end - begin}
    if "first_token_at_ns" in result:
        first = count(result["first_token_at_ns"])
        need(begin <= first <= end, "first token outside request")
        latencies["first_token_max_ns"] = first - begin
    for key, elapsed in latencies.items():
        if post_warmup:
            report["latency"][key] = max(report["latency"][key] or 0, elapsed)
        need(elapsed <= settings[key], f"frozen latency bound exceeded: {key}")


def read_trace(path):
    with Path(path).open() as trace:
        for line in trace:
            need(line.endswith("\n"), "truncated JSONL record")
            yield json.loads(line, object_pairs_hook=_unique_keys)


def _unique_keys(items):
    obj = dict(items)
    need(len(items) == len(obj), "duplicate JSON field in evidence")
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    report = replay(read_trace(args.trace))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(not report["passed"] or bool(report["post_window"]["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
