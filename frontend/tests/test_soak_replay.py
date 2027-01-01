#!/usr/bin/env python3
"""One replay check: deterministic long evidence and a short real-adapter trace."""

import argparse
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import subprocess
import sys
import unittest

from owned_run import Limits
from soak_replay import COUNTERS, CPU_REHEARSAL, NS, TURNS, read_trace, replay

PAIR = {"adapter": {"pid": 101, "ppid": 90, "start_ticks": 10},
        "engine": {"pid": 102, "ppid": 101, "start_ticks": 11}}


def verify_synthetic(cycle, exchanges):
    for req, result in exchanges:
        wanted = f"answer for {cycle}/{req['turn']}"
        terminal = "cancel" if req["turn"].startswith("cancel-") else "refuse" if req["turn"] == "refusal" else "done"
        if result["body"] != wanted or result.get("native_terminal") != terminal:
            raise ValueError(f"incorrect reply or completion: {req['turn']}")
    return exchanges[-1][1]["occupied_tokens"]


def synthetic(cycles=10, seconds=7200):
    rows = []
    t = NS
    peak = 0

    def emit(event, **fields):
        nonlocal t
        t += 10
        rows.append({"event": event, "recorded_at_ns": t, **fields})

    def workload(event, **fields):
        emit(event, at_ns=t + 1, identity=PAIR, **fields)

    def sample(private):
        nonlocal peak
        procs = [{**dict.fromkeys(COUNTERS, 0), "identity": ident, "fds": 4, "threads": 2,
                  "private_bytes": private, "mapped_file_shmem_rss_bytes": 20, "rss_bytes": private + 20}
                 for ident in PAIR.values()]
        rss = sum(p["rss_bytes"] for p in procs)
        peak = max(peak, rss)
        emit("sample", at_ns=t + 1, collected_through_ns=t + 5, processes=procs, scope_rss_bytes=rss,
             sampled_scope_rss_peak_bytes=peak, device_peak_bytes=None, cgroup_peak_bytes=None,
             scratch_bytes=0, free_bytes=10**9, available_bytes=10**9)

    def cycle(number):
        workload("cycle-start", cycle=number)
        for turn in TURNS:
            workload("request", cycle=number, turn=turn)
            terminal = "cancel" if turn.startswith("cancel-") else "refuse" if turn == "refusal" else "done"
            first = {"first_token_at_ns": t} if turn in ("short", "cancel-decode") else {}
            workload("result", cycle=number, turn=turn, body=f"answer for {number}/{turn}",
                     native_terminal=terminal, occupied_tokens=42, **first)
        workload("cycle-end", cycle=number, occupancy=42)

    limits = asdict(Limits(seconds=8000, interval_seconds=50, max_gap_seconds=70))
    emit("attempt", schema=1, mode="cpu-fixture", host={"boot_id": "deterministic-demo"}, limits=limits,
         soak={**deepcopy(CPU_REHEARSAL), "source": "synthetic"})
    rows[0]["soak"]["growth"]["private_bytes"] = 10
    emit("admitted")
    emit("adapter-start", at_ns=t + 1, identity=PAIR["adapter"])
    sample(100)
    emit("owned-pair", at_ns=rows[-1]["at_ns"], identity=PAIR)
    workload("fixture-start")
    cycle(0)
    workload("window-start")
    start = rows[-1]["at_ns"]
    sample(100)
    for i in range(1, cycles + 1):
        for _ in range(11):
            t += (seconds * NS) // (12 * cycles)
            sample(104)
        cycle(i)
        t += (seconds * NS) // (12 * cycles) - 1000
        sample(110)
    t = start + seconds * NS - 1
    workload("window-end")
    sample(110)
    emit("window-sealed", sample_at_ns=rows[-1]["at_ns"], identity=PAIR)
    emit("teardown", start_ns=t + 1, cleaned=True, adapter_returncode=0, leaked=[], survivors=[], guard_failure=None,
         cgroup_populated=None, actions=[{"identity": PAIR["adapter"], "signal": "SIGTERM", "at_ns": t + 2, "sent": True}],
         last_host_sample={"at_ns": t + 3, "scratch_bytes": 0, "free_bytes": 10**9, "available_bytes": 10**9})
    return deepcopy(rows)


def find(rows, event, **fields):
    return next(row for row in rows if row["event"] == event and all(row.get(k) == v for k, v in fields.items()))


class ReplayTest(unittest.TestCase):
    def test_idle_eligibility_follows_collection_not_publication(self):
        for event, fields in (("cycle-start", {"cycle": 2}), ("window-end", {})):
            for private, overlaps in ((110, False), (111, False), (111, True)):
                for late in ((True,) if overlaps else (False, True)):
                    with self.subTest(event=event, private=private, overlaps=overlaps, late=late):
                        rows = synthetic()
                        boundary = find(rows, event, **fields)
                        index = rows.index(boundary)
                        stamp = boundary["at_ns"]
                        previous = rows[index - 1]
                        self.assertEqual(previous["event"], "sample")
                        for key in ("at_ns", "collected_through_ns", "recorded_at_ns"):
                            previous[key] -= 10  # Make room for a second observation before cycle-start.
                        observation = deepcopy(previous)
                        observation.update(at_ns=stamp - 4, collected_through_ns=stamp + (1 if overlaps else -2),
                                           recorded_at_ns=boundary["recorded_at_ns"] + 1 if late else stamp - 1)
                        engine = observation["processes"][1]
                        delta = private - engine["private_bytes"]
                        engine["private_bytes"] = private
                        engine["rss_bytes"] += delta
                        observation["scope_rss_bytes"] += delta
                        peak = max(observation["scope_rss_bytes"], observation["sampled_scope_rss_peak_bytes"])
                        observation["sampled_scope_rss_peak_bytes"] = peak
                        rows.insert(index + late, observation)
                        for sample in (r for r in rows[index + 2:] if r["event"] == "sample"):
                            sample["sampled_scope_rss_peak_bytes"] = max(sample["sampled_scope_rss_peak_bytes"], peak)
                        report = replay(rows, verify_cycle=verify_synthetic)
                        start = find(rows, "window-start")["at_ns"]
                        trends = [item for item in report["idle_trend"] if item["at_ns"] == observation["at_ns"]]
                        if private == 111 and not overlaps:
                            self.assertFalse(report["window_complete"], report)
                            self.assertEqual(report["duration_ns"], 0)
                            self.assertEqual(report["failures"], ["idle growth exceeds frozen tolerance: engine private_bytes"])
                            self.assertLess(report["verified_progress_ns"], observation["at_ns"] - start)
                            self.assertEqual(report["post_window"]["failures"], [])
                        else:
                            self.assertTrue(report["passed"], report["failures"])
                        if overlaps:
                            self.assertEqual(trends, [])
                        else:
                            self.assertEqual([item["cycle"] for item in trends], [1 if event == "cycle-start" else 10])

    def test_only_final_idle_sample_can_arrive_after_window_end(self):
        rows = synthetic()
        end = find(rows, "window-end")
        index = rows.index(end)
        last_idle = rows.pop(index - 1)
        last_idle["recorded_at_ns"] = end["recorded_at_ns"] + 1
        rows.insert(index, last_idle)
        unsealed = replay(rows[:index + 1], verify_cycle=verify_synthetic)
        self.assertFalse(unsealed["passed"])
        self.assertEqual(unsealed["failures"], ["missing watchdog coverage after window end"])
        self.assertEqual(unsealed["duration_ns"], 0)
        report = replay(rows, verify_cycle=verify_synthetic)
        self.assertTrue(report["passed"], report["failures"])
        self.assertEqual(report["idle_trend"][-1]["at_ns"], last_idle["at_ns"])
        last_idle["collected_through_ns"] = end["at_ns"] + 1
        report = replay(rows, verify_cycle=verify_synthetic)
        self.assertFalse(report["window_complete"])
        self.assertEqual(report["failures"], ["missing comparable idle telemetry"])

    def test_gate_and_corruption(self):
        valid = synthetic()
        report = replay(valid, verify_cycle=verify_synthetic)
        self.assertTrue(report["passed"], report["failures"])
        self.assertEqual(report["cycles"], 10)
        self.assertEqual(report["duration_ns"], 7200 * NS)
        self.assertEqual(report["idle_trend"][-1]["growth"]["engine"]["private_bytes"], 10)
        self.assertEqual(report["baseline"]["occupancy"], 42)
        self.assertEqual(report["sample_gaps"], [])
        self.assertGreater(report["latency"]["first_token_max_ns"], 0)

        def check(rows, message):
            result = replay(rows, verify_cycle=verify_synthetic)
            self.assertFalse(result["passed"], result)
            self.assertIn(message, result["failures"][0])
            return result

        check(synthetic(seconds=7199), "incomplete interval")
        check(synthetic(cycles=9), "incomplete interval")
        prefix = replay(valid[:-1], verify_cycle=verify_synthetic)
        self.assertEqual(prefix, {**report, "post_window": {"teardown_confirmed": False, "failures": []}})
        self.assertTrue(report["post_window"]["teardown_confirmed"])
        incomplete = check(valid[:-4], "missing window end")
        self.assertEqual(incomplete["duration_ns"], 0)
        self.assertGreater(incomplete["verified_progress_ns"], 0)
        check(valid[:-2], "missing watchdog coverage")
        rows = deepcopy(valid)
        rows[-3].update(event="sample-gap", at_ns=rows[-4]["at_ns"] - 1, reason="late pre-boundary gap")
        check(rows, "late pre-boundary gap")
        rows = deepcopy(valid)
        rows[-3]["at_ns"] = rows[-4]["at_ns"] - 1
        rows[-3]["processes"][1]["identity"] = {**PAIR["engine"], "start_ticks": 90}
        check(rows, "identity missing or replaced")
        rows = deepcopy(valid)
        rows[-1].update(event="guard-failure", reason="later cleanup failed")
        later = replay(rows, verify_cycle=verify_synthetic)
        self.assertEqual(later, {**prefix, "post_window": {"teardown_confirmed": False,
                                                           "failures": ["guard-failure: later cleanup failed"]}})
        rows = deepcopy(valid)
        rows[0]["soak"]["source"] = "cpu-rehearsal"
        check(rows, "bounded CPU rehearsal")
        rows = deepcopy(valid)
        rows[0]["mode"] = "measurement"
        check(rows, "hardware measurements are not admitted")
        rows = deepcopy(valid)
        del rows[0]["soak"]
        check(rows, "soak")
        rows = deepcopy(valid)
        rows[0]["soak"]["min_cycles"] = 2
        check(rows, "weakens the uninterrupted gate")

        def change(event, fields, update, message):
            rows = deepcopy(valid)
            find(rows, event, **fields).update(update)
            check(rows, message)

        change("result", {"cycle": 1, "turn": "short"}, {"body": "answer for 0/short"}, "incorrect reply")
        change("result", {"cycle": 1, "turn": "short"}, {"body": "wrong"}, "incorrect reply")
        change("result", {"cycle": 1, "turn": "long"}, {"timeout_at_ns": 1}, "timeout request")
        change("result", {"cycle": 1, "turn": "after-decode"}, {"body": "stale follow-up"}, "after-decode")
        change("result", {"cycle": 1, "turn": "long"}, {"native_terminal": None}, "completion")
        change("result", {"cycle": 1, "turn": "long"}, {"body": {"number": float("nan")}}, "nonfinite")
        change("result", {"cycle": 1, "turn": "short"}, {"at_ns": NS + 1}, "publication bounds")
        rows = deepcopy(valid)
        prior = find(rows, "request", cycle=1, turn="short")["at_ns"]
        find(rows, "result", cycle=1, turn="short")["at_ns"] = prior - 1
        check(rows, "timestamps went backwards")
        change("cycle-start", {"cycle": 3}, {"cycle": 2}, "duplicate or misplaced")
        change("result", {"cycle": 1, "turn": "short"}, {"turn": "refusal"}, "unmatched")
        rows = deepcopy(valid)
        find(rows, "teardown")["leaked"] = [PAIR["engine"]]
        failed_cleanup = replay(rows, verify_cycle=verify_synthetic)
        self.assertEqual(failed_cleanup, {**prefix, "post_window": {"teardown_confirmed": False,
                                                                   "failures": ["incomplete interval or unsuccessful teardown"]}})
        change("cycle-end", {"cycle": 1}, {"occupancy": 43}, "occupancy not backed")

        rows = deepcopy(valid)
        find(rows, "result", cycle=1, turn="after-decode")["occupied_tokens"] = 43
        find(rows, "cycle-end", cycle=1)["occupancy"] = 43
        check(rows, "occupancy differs")
        rows = deepcopy(valid)
        find(rows, "result", cycle=1, turn="long")["identity"] = deepcopy(PAIR)
        find(rows, "result", cycle=1, turn="long")["identity"]["engine"]["start_ticks"] += 1
        check(rows, "ownership changed")
        rows = deepcopy(valid)
        samples = [r for r in rows if r["event"] == "sample"]
        samples[2]["processes"][1]["identity"] = {**PAIR["engine"], "start_ticks": 90}
        check(rows, "identity missing or replaced")
        rows = deepcopy(valid)
        rows[0]["soak"]["growth"]["private_bytes"] = 9
        growing = check(rows, "growth exceeds")
        self.assertLess(growing["verified_progress_ns"], growing["idle_trend"][-1]["at_ns"] - find(rows, "window-start")["at_ns"])
        rows = deepcopy(valid)
        rows[0]["soak"]["first_token_max_ns"] = 1
        check(rows, "latency bound")
        rows = deepcopy(valid)
        first = find(rows, "result", cycle=1, turn="short")
        rows.remove(first)
        check(rows, "unexpected request")
        rows = deepcopy(valid)
        samples = [r for r in rows if r["event"] == "sample"]
        rows.remove(samples[3])
        gap = check(rows, "telemetry gap")
        self.assertEqual(len(gap["sample_gaps"]), 1)
        self.assertGreater(gap["verified_progress_ns"], 0)
        self.assertEqual(gap["duration_ns"], 0)
        rows = deepcopy(valid)
        ix = rows.index(find(rows, "request", cycle=1, turn="short"))
        rows[ix:ix + 2] = rows[ix:ix + 2][::-1]
        check(rows, "unmatched")
        rows = deepcopy(valid)
        find(rows, "result", cycle=1, turn="short")["recorded_at_ns"] = find(rows, "request", cycle=1, turn="short")["recorded_at_ns"]
        check(rows, "arrival order")
        for event, reason in (("guard-failure", "adapter exited"), ("sample-gap", "missing telemetry"),
                              ("workload-error", "unexpected fault")):
            rows = deepcopy(valid)
            find(rows, "result", cycle=1, turn="long").update(event=event, reason=reason)
            check(rows, reason)


def check_adapter(adapter, vocabulary, attempt):
    fixture = subprocess.run([sys.executable, str(Path(__file__).with_name("mixed_turns.py")), "--soak-rehearsal",
                              adapter, vocabulary, attempt], timeout=30)
    if fixture.returncode:
        raise SystemExit(fixture.returncode)  # mixed_turns already printed redacted watchdog diagnostics
    rows = list(read_trace(Path(attempt) / "trace.jsonl"))
    result = replay(rows)
    assert not result["passed"] and result["cycles"] == 2 and result["source"] == "cpu-rehearsal", result
    assert result["duration_ns"] > 0 and result["latency"]["first_token_max_ns"] > 0, result
    assert len(result["failures"]) == 1 and result["failures"][0].startswith("incomplete interval: require"), result
    print(f"real CPU trace: {result['cycles']} validated cycles in {result['duration_ns']} ns, incomplete by design")
    for turn in ("short", "after-decode"):
        corrupt = deepcopy(rows)
        raw = find(corrupt, "result", cycle=1, turn=turn)
        if turn == "short":
            raw["native"].pop()
        else:
            raw["body"]["choices"][0]["message"]["content"] = "stale"
        result = replay(corrupt)
        assert not result["passed"] and result["cycles"] == 0, result
        assert any(text in result["failures"][0] for text in ("native terminal", "wrong reply")), result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", nargs=3, metavar=("BINARY", "VOCABULARY", "NEW_DIR"))
    args, unittest_args = parser.parse_known_args()
    if not unittest.main(argv=[sys.argv[0], *unittest_args], exit=False).result.wasSuccessful():
        sys.exit(1)
    if args.adapter:
        check_adapter(*args.adapter)
