#!/usr/bin/env python3
"""CPU supervision failure paths, using only small processes launched by this test."""

from dataclasses import replace
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from owned_run import Limits, MIB, OwnedRun, RunFailed

COMMAND = [sys.executable, "-c", """
import signal, subprocess, sys, time

engine_code = '''
import time
from pathlib import Path
allocated = None
while True:
    if allocated is None and Path('grow').is_file():
        allocated = bytearray(48 * 1024**2)
    if Path('write').is_file() and not Path('scratch').exists():
        Path('scratch').write_bytes(b'x' * (2 * 1024**2))
    time.sleep(.01)
'''
child = subprocess.Popen([sys.executable, '-c', engine_code], start_new_session=True)
def finish(*_):
    if sys.argv[1] != 'leak':
        child.terminate()
        child.wait(timeout=.5)
    sys.exit(0)
signal.signal(signal.SIGTERM, finish)
while True:
    time.sleep(.01)
"""]
LIMITS = Limits(seconds=5, startup_seconds=2, interval_seconds=.05, max_gap_seconds=.45,
                grace_seconds=.25, kill_seconds=.75, rss_bytes=48 * MIB, address_space_bytes=128 * MIB,
                scratch_bytes=1 * MIB, file_bytes=512 * 1024)


def records(trace):
    return [json.loads(line) for line in trace.read_bytes().splitlines(keepends=True) if line.endswith(b"\n")]


def wait_event(run, event):
    until = time.monotonic() + 4
    while time.monotonic() < until:
        for item in records(run.trace):
            if item["event"] == event:
                return item
        time.sleep(.01)
    raise AssertionError(f"missing {event}: {records(run.trace)}")


class OwnedRunTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)

    def run_fixture(self, name="run", mode="normal", **limits):
        return OwnedRun(self.path / name, [*COMMAND, mode], mode="cpu-fixture", limits=replace(LIMITS, **limits))

    def test_refused_attempts_are_retained_without_launch(self):
        attempts = [self.run_fixture("memory", available_bytes=2**60),
                    self.run_fixture("disk", free_bytes=2**60),
                    self.run_fixture("invalid", interval_seconds=0),
                    OwnedRun(self.path / "measurement", COMMAND, mode="measurement")]
        for run in attempts:
            with self.subTest(run=run.directory.name):
                with self.assertRaises(RunFailed), run:
                    self.fail("refused command ran")
                self.assertEqual([r["event"] for r in records(run.trace)], ["attempt", "refused"])
                self.assertFalse((run.directory / "adapter.log").exists())
        with self.assertRaises(FileExistsError), attempts[0]:
            self.fail("overwrote a failed attempt")

    def test_clean_run_reports_guard_resources_and_ordered_workload(self):
        with self.run_fixture() as run:
            identity = wait_event(run, "owned-pair")["identity"]
            self.assertEqual(identity["adapter"]["pid"], run.adapter_pid)
            self.assertEqual(identity["engine"]["ppid"], run.adapter_pid)
            run.emit({"event": "fixture-mark"})
        data = records(run.trace)
        self.assertEqual([r["recorded_at_ns"] for r in data], sorted(r["recorded_at_ns"] for r in data))
        self.assertIn("fixture-mark", [r["event"] for r in data])
        self.assertTrue(data[-1]["cleaned"])
        self.assertEqual(data[-1]["leaked"], [])
        self.assertEqual(data[-1]["actions"][0]["identity"], identity["adapter"])
        samples = [r for r in data if r["event"] == "sample"]
        self.assertGreaterEqual(len(samples), 2)
        self.assertIsNone(samples[-1]["device_peak_bytes"])
        self.assertGreater(samples[-1]["sampled_scope_rss_peak_bytes"], 0)
        for process in samples[-1]["processes"]:
            self.assertIn(process["identity"], identity.values())
            for key in ("fds", "threads", "rss_bytes", "private_bytes", "mapped_file_shmem_rss_bytes"):
                self.assertGreater(process[key], 0)
            for key in ("read_bytes", "write_bytes"):
                self.assertGreaterEqual(process[key], 0)
            self.assertEqual(process["swap_bytes"], 0)

    def test_trip_limits_and_reap(self):
        for label, marker, limits in [("memory", "grow", {}), ("time", None, {"seconds": 1, "startup_seconds": .8}),
                                      ("storage", "write", {"file_bytes": 3 * MIB, "scratch_bytes": 4 * MIB})]:
            with self.subTest(label=label):
                with self.assertRaises(RunFailed), self.run_fixture(label, **limits) as run:
                    wait_event(run, "owned-pair")
                    if marker == "write":
                        # Stay below the per-file cap, but cross the aggregate scratch tripwire.
                        (run.directory / "existing").write_bytes(b"x" * (2 * MIB))
                    if marker:
                        (run.directory / marker).touch()
                    wait_event(run, "teardown")
                failure = wait_event(run, "guard-failure")
                self.assertEqual(failure["reason"], f"{label} limit reached")
                self.assertTrue(wait_event(run, "teardown")["cleaned"])

    def test_leaked_detached_engine_is_reaped_without_signaling_sentinel(self):
        sentinel = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], start_new_session=True)
        self.addCleanup(sentinel.wait, 2)
        self.addCleanup(sentinel.kill)
        with self.assertRaises(RunFailed), self.run_fixture(mode="leak") as run:
            pair = wait_event(run, "owned-pair")["identity"]
            child_fd = os.pidfd_open(pair["engine"]["pid"])
            self.addCleanup(os.close, child_fd)
        self.assertTrue(select.select([child_fd], [], [], 0)[0], "detached child still alive")
        result = wait_event(run, "teardown")
        self.assertTrue(result["cleaned"])
        self.assertEqual([(p["pid"], p["start_ticks"]) for p in result["leaked"]],
                         [(pair["engine"]["pid"], pair["engine"]["start_ticks"])])
        self.assertEqual({a["identity"]["pid"] for a in result["actions"] if a["sent"]},
                         {p["pid"] for p in pair.values()})
        self.assertIsNone(sentinel.poll())

    def test_controller_death_still_reaps_owned_scope(self):
        run = self.run_fixture()
        controller = subprocess.run([sys.executable, "-c", """
import json, os, sys
from owned_run import Limits, OwnedRun
with OwnedRun(sys.argv[1], sys.argv[3:], mode='cpu-fixture', limits=Limits(**json.loads(sys.argv[2]))):
    os._exit(7)
""", run.directory, json.dumps(vars(run.limits)), *run.command], cwd=Path(__file__).parent, timeout=4)
        self.assertEqual(controller.returncode, 7)
        self.assertTrue(wait_event(run, "teardown")["cleaned"])
        self.assertIn("controller closed", wait_event(run, "guard-failure")["reason"])

    def test_sampling_gap_fails_closed(self):
        with self.assertRaises(RunFailed), self.run_fixture() as run:
            wait_event(run, "owned-pair")
            run.worker.send_signal(signal.SIGSTOP)
            try:
                time.sleep(LIMITS.max_gap_seconds + .15)
            finally:
                run.worker.send_signal(signal.SIGCONT)
            wait_event(run, "teardown")
        self.assertGreater(wait_event(run, "sample-gap")["seconds"], LIMITS.max_gap_seconds)
        self.assertTrue(wait_event(run, "teardown")["cleaned"])

    def test_cleanup_timeout_is_explicit_and_resumed_watchdog_reaps(self):
        run = self.run_fixture()
        with self.assertRaisesRegex(RunFailed, "cleanup unconfirmed"), run:
            wait_event(run, "owned-pair")
            run.worker.send_signal(signal.SIGSTOP)
            self.addCleanup(run.worker.wait, 4)
            self.addCleanup(run.worker.send_signal, signal.SIGCONT)
        self.assertEqual(records(run.trace)[-1]["event"], "cleanup-unconfirmed")
        run.worker.send_signal(signal.SIGCONT)
        self.assertTrue(wait_event(run, "teardown")["cleaned"])
        self.assertNotEqual(run.worker.wait(timeout=2), 0)


if __name__ == "__main__":
    unittest.main()
