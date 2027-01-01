#!/usr/bin/env python3
"""End-to-end CPU controls with a real adapter and a vocabulary-only GGUF."""

import argparse
import json
import os
from pathlib import Path
import re
import select
import signal
import sys
import unittest
from unittest.mock import patch

from mixed_turns import adapter_fixture, published_rows, rehearse, wait_for
from owned_run import RunFailed
from soak_recovery import MEMORY, RECOVERY_SOAK, fail_engine, first_reply, persist, recovery_rehearsal, sealed_prefix
from soak_replay import MIN_CYCLES, MIN_NS, read_trace, replay
from test_owned_run import fault_worker


def watchdog_detail(trace):
    # Public CI logs must not include trace payloads, commands, paths or arbitrary exception text.
    known = {
        "adapter/engine ownership changed", "sampling gap exceeded limit", "late sample",
        "resource sampling overran gap limit", "sample publication overran gap limit",
        "incomplete resource sample", "controller closed without completing the workload",
        "expected exactly one direct engine child", "time limit reached", "memory limit reached",
        "storage limit reached", "no-swap limit violated", "host headroom or scratch limit reached during teardown",
        "memory or no-swap limit violated during teardown", "watchdog did not exit within cleanup bound",
        "replacement idle occupancy differs from frozen baseline", "no replacement idle sample after first reply",
        "replacement memory outside frozen baseline tolerance", "adapter not ready", "incorrect first replacement reply",
    }

    def reason(value):
        if isinstance(value, str):
            if value in known:
                return value
            if match := re.match(r"^\[Errno ([0-9]{1,3})\]", value):
                return f"errno={match[1]}"
        return "detail redacted"

    detail = {}
    try:
        for row in read_trace(trace):
            event = row["event"]
            if event in {"refused", "sample-gap", "guard-failure", "cleanup-unconfirmed", "workload-error"}:
                detail[event] = reason(row.get("reason"))
            elif event == "teardown":
                code = row.get("adapter_returncode")
                detail[event] = {"adapter_returncode": code if type(code) is int else None,
                                 "cleaned": row.get("cleaned") is True,
                                 "survivors": bool(row.get("survivors")), "leaked": bool(row.get("leaked")),
                                 "guard_failure": reason(row["guard_failure"]) if row.get("guard_failure") else None}
    except (OSError, RuntimeError, ValueError, KeyError):
        detail["trace"] = "unavailable or incomplete"
    return detail or {"trace": "no watchdog failure records"}


class RecoveryTests(unittest.TestCase):
    def run_rehearsal(self, name, **options):
        path = self.directory / name
        result = recovery_rehearsal(self.adapter, self.vocabulary, path, **options)
        self.assertIn("injection", result, result["failure"])
        verdict_path = path / "interval.json"
        trace = path / "original/trace.jsonl"
        verdict = json.loads(verdict_path.read_text())
        rows = list(sealed_prefix(trace))
        self.assertEqual(rows[-1]["event"], "window-sealed")
        self.assertLess(rows[-1]["recorded_at_ns"], result["injection"]["at_ns"])
        self.assertEqual(verdict, replay(rows))
        self.assertTrue(verdict["window_complete"])
        self.assertFalse(verdict["passed"])
        self.assertEqual(verdict["cycles"], 2)
        self.assertLess(verdict["duration_ns"], MIN_NS)
        self.assertEqual(len(verdict["failures"]), 1)
        self.assertTrue(verdict["failures"][0].startswith("incomplete interval:"), verdict["failures"])
        self.assertEqual(rows[0]["soak"]["min_duration_ns"], MIN_NS)
        self.assertEqual(rows[0]["soak"]["min_cycles"], MIN_CYCLES)
        self.assertEqual(verdict, self.frozen_verdict)
        self.assertEqual(result, json.loads((path / "recovery.json").read_text()))
        return path, result, verdict, rows[0]["soak"]["growth"]

    def setUp(self):
        if not hasattr(self, "directory"):
            self.skipTest("requires --adapter BINARY VOCABULARY NEW_DIR")
        self.frozen_verdict = None
        fail = fail_engine

        def observe_persisted_verdict(run):
            self.frozen_verdict = json.loads((run.directory.parent / "interval.json").read_text())
            return fail(run)

        self.fail_original = observe_persisted_verdict

    def test_sealed_interval_then_clean_recovery(self):
        with patch("soak_recovery.fail_engine", side_effect=self.fail_original):
            path, result, verdict, growth = self.run_rehearsal("clean")
        if not result["passed"]:
            stage = result["failure"]["stage"]
            attempt = "replacement" if stage == "replacement" else "original"
            self.fail(f"{stage} failed: {watchdog_detail(path / attempt / 'trace.jsonl')}")
        self.assertTrue(result["cleanup"]["cleaned"])
        self.assertFalse(result["cleanup"]["survivors"])
        self.assertLessEqual(result["cleanup_elapsed_ns"], result["cleanup_bound_ns"])
        self.assertEqual(result["memory_tolerance_bytes"], {key: growth[key] for key in MEMORY})
        self.assertEqual(result["memory"]["occupancy"], verdict["baseline"]["occupancy"])
        self.assertEqual(result["readiness"]["health"]["status"], 200)
        rows = list(read_trace(path / result["replacement_trace"]))
        reply, = [row for row in rows if row["event"] == "result"]
        request, = [row for row in rows if row["event"] == "request"]
        self.assertEqual(reply["observed"], "reply")
        self.assertLess(result["readiness"]["at_ns"], request["at_ns"])
        for role in ("adapter", "engine"):
            self.assertNotEqual(result["identity"][role], verdict["identity"][role])
            before = verdict["baseline"]["resources"][role]
            current, = [p for p in result["memory"]["sample"]["processes"] if p["identity"] == result["identity"][role]]
            for key in MEMORY:
                self.assertLessEqual(abs(current[key] - before[key]), growth[key])

    def test_failed_cleanup_has_live_survivor(self):
        fd = None

        def fail_with_stopped_adapter(run):
            nonlocal fd
            fd = os.pidfd_open(run.adapter_pid)
            signal.pidfd_send_signal(fd, signal.SIGSTOP)
            (run.directory / "deny-kill").write_text(json.dumps(run.identity["adapter"]))
            return self.fail_original(run)

        try:
            with fault_worker("real_signal = owned_run._signal\n"
                              "marker = owned_run.Path('deny-kill')\n"
                              "def deny_kill(owner, ident, sig):\n"
                              "    if sig == owned_run.signal.SIGKILL and marker.exists() and ident == "
                              "owned_run.json.loads(marker.read_text()):\n"
                              "        raise PermissionError('synthetic signal denial')\n"
                              "    return real_signal(owner, ident, sig)\n"
                              "owned_run._signal = deny_kill"), patch("soak_recovery.fail_engine", fail_with_stopped_adapter):
                path, result, verdict, _ = self.run_rehearsal("cleanup-failed")
            self.assertFalse(result["passed"])
            self.assertEqual(result["failure"]["stage"], "cleanup")
            self.assertFalse(result["cleanup"]["cleaned"])
            self.assertEqual(result["cleanup"]["survivors"], [verdict["identity"]["adapter"]])
            self.assertFalse(select.select([fd], [], [], 0)[0], "cleanup did not leave a real survivor")
            self.assertFalse((path / "replacement").exists())
        finally:
            if fd is not None:
                try:
                    if not select.select([fd], [], [], 0)[0]:
                        signal.pidfd_send_signal(fd, signal.SIGCONT)
                        if not select.select([fd], [], [], 1)[0]:
                            signal.pidfd_send_signal(fd, signal.SIGKILL)
                    self.assertTrue(select.select([fd], [], [], 2)[0])
                finally:
                    os.close(fd)

    def test_incorrect_first_reply(self):
        with patch("soak_recovery.fail_engine", side_effect=self.fail_original):
            path, result, _, _ = self.run_rehearsal("wrong-reply", wrong_reply=True)
        self.assertFalse(result["passed"])
        self.assertTrue(result["cleanup"]["cleaned"])
        self.assertEqual(result["failure"], {"stage": "replacement", "reason": "wrong reply"})
        trace = path / result["replacement_trace"]
        detail = watchdog_detail(trace)
        self.assertEqual(detail["workload-error"], "detail redacted")
        self.assertTrue(detail["teardown"]["cleaned"])
        reply, = [row for row in read_trace(trace) if row["event"] == "result"]
        self.assertEqual(reply["status"], 200)
        self.assertEqual(reply["body"]["choices"][0]["message"]["content"], "Wrong first reply.")

    def test_mid_window_replacement_cannot_rescue_interval(self):
        path = self.directory / "mid-window"
        path.mkdir(mode=0o700)
        trace = path / "original/trace.jsonl"
        replacement = path / "replacement"
        prefix = []

        def interrupt(run):
            prefix.extend(published_rows(run.trace))
            persist(path / "injection.json", fail_engine(run))
            wait_for(lambda: run.worker.poll() is not None, "no watchdog result after engine exit")

        with self.assertRaises(RunFailed):
            with adapter_fixture(self.adapter, self.vocabulary, trace.parent, soak=RECOVERY_SOAK) as (run, fixture):
                rehearse(run, fixture, after_first_cycle=interrupt)
        rows = list(read_trace(trace))
        verdict = replay(rows)
        persist(path / "interval.json", verdict)
        self.assertTrue(any(row["event"] == "guard-failure" for row in rows))
        self.assertFalse(any(row["event"] in {"window-end", "window-sealed"} for row in rows))
        self.assertEqual(verdict["cycles"], 1)
        self.assertEqual(verdict["duration_ns"], 0)
        self.assertFalse(verdict["window_complete"])
        self.assertFalse(verdict["passed"])
        self.assertTrue(verdict["failures"])
        evidence = {}
        first_reply(self.adapter, self.vocabulary, replacement, verdict["identity"], evidence)
        persist(path / "replacement-reply.json", evidence)
        self.assertEqual(evidence["first_reply"]["observed"], "reply")
        self.assertNotEqual(evidence["identity"], verdict["identity"])
        self.assertEqual(replay(read_trace(trace)), verdict)

        # Omit the original failure and rebase the genuine replacement exchange just inside the open window.
        self.assertEqual(replay(prefix)["failures"], ["incomplete trace (missing window end)"])
        exchanges = [row for row in read_trace(replacement / "trace.jsonl")
                     if row["event"] in {"prepare-request", "prepare-result", "request", "result"}]
        start = prefix[-1]["recorded_at_ns"] + 1
        shift = start + 2 - exchanges[0]["at_ns"]
        start_row = {"event": "cycle-start", "cycle": 2, "identity": verdict["identity"],
                     "at_ns": start, "recorded_at_ns": start + 1}
        for row in exchanges:
            row.update(cycle=2, at_ns=row["at_ns"] + shift, recorded_at_ns=row["recorded_at_ns"] + shift)
            for native in row.get("native", []):
                native["at_ns"] += shift
        spliced = replay([*prefix, start_row, *exchanges])
        self.assertFalse(spliced["passed"])
        self.assertEqual(spliced["cycles"], 1)
        self.assertEqual(spliced["failures"], ["ownership changed or workload outside window"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", required=True, nargs=3, metavar=("BINARY", "VOCABULARY", "NEW_DIR"))
    args, unittest_args = parser.parse_known_args()
    RecoveryTests.adapter, RecoveryTests.vocabulary, RecoveryTests.directory = map(Path, args.adapter)
    RecoveryTests.directory.mkdir(mode=0o700)
    unittest.main(argv=[sys.argv[0], *unittest_args])
