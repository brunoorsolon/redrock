#!/usr/bin/env python3
"""CPU supervision failure paths, using only small processes launched by this test."""

from contextlib import contextmanager
from dataclasses import replace
import errno
from itertools import product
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
from unittest.mock import Mock, patch

import owned_run
from owned_run import Limits, MIB, OwnedRun, RunFailed, _identity, _signal

COMMAND = [sys.executable, "-c", """
import signal, subprocess, sys, time

engine_code = '''
import time
from pathlib import Path
allocated = None
until = time.monotonic() + 15
while time.monotonic() < until:
    if allocated is None and Path('grow').is_file():
        allocated = bytearray(int(Path('grow').read_text()) * 1024**2)
    if Path('write').is_file() and not Path('scratch').exists():
        Path('scratch').write_bytes(b'x' * (2 * 1024**2))
    time.sleep(.01)
'''
finishing = False
def request_finish(*_):
    global finishing
    finishing = True

# The watchdog can see the engine before Popen returns; defer work until child is bound.
signal.signal(signal.SIGTERM, request_finish)
child = subprocess.Popen([sys.executable, '-c', engine_code], start_new_session=True)
def finish():
    if sys.argv[1] == 'write-on-term':
        for i in range(3):
            with open(f'teardown-{i}', 'wb') as f:
                f.write(b'x' * (400 * 1024))
    if sys.argv[1] != 'leak':
        child.terminate()
        child.wait(timeout=.5)
    sys.exit(0)
until = time.monotonic() + 15
while not finishing and time.monotonic() < until:
    time.sleep(.01)
if finishing:
    finish()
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


@contextmanager
def fault_worker(source):
    launch = subprocess.Popen

    def substitute(command, **kwargs):
        code = f"import sys; sys.path.insert(0, {str(Path(__file__).parent.resolve())!r})\n" \
               "import owned_run\n" + source + "\n" \
               "sys.exit(owned_run._worker(owned_run.Limits(**owned_run.json.loads(sys.argv[2])), sys.argv[3:], guarded=False))"
        return launch([command[0], "-c", code, *command[2:]], **kwargs)

    with patch("owned_run.subprocess.Popen", side_effect=substitute):
        yield


def observe_adapter_exit():
    # Separate adapter exit from sampling its newly adopted child. The grace clock still runs.
    return fault_worker("""
real_signal = owned_run._signal

def observe_exit(owner, ident, sig):
    if sig != owned_run.signal.SIGTERM:
        return real_signal(owner, ident, sig)
    fd = owned_run.os.pidfd_open(ident['pid'])
    try:
        sent = real_signal(owner, ident, sig)
        assert sent and owned_run.select.select([fd], [], [], .2)[0], 'adapter did not exit'
    finally:
        owned_run.os.close(fd)
    return sent

owned_run._signal = observe_exit
""")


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

    def test_guarded_mode_does_not_fall_back_when_scope_launcher_is_missing(self):
        run = OwnedRun(self.path / "no-systemd", [*COMMAND, "normal"], mode="guarded-cpu-fixture",
                       limits=LIMITS, env={**os.environ, "PATH": ""})
        with self.assertRaises(RunFailed), run:
            self.fail("started without required kernel guards")
        self.assertIn("systemd-run", wait_event(run, "refused")["reason"])
        self.assertFalse(any(r["event"] == "adapter-start" for r in records(run.trace)))

    @contextmanager
    def clean_fixture(self, run):
        try:
            with run:
                yield
        except RunFailed as exc:
            summary = [(r["event"], r.get("reason"), r.get("guard_failure"), r.get("adapter_returncode"))
                       for r in records(run.trace) if r["event"] in ("guard-failure", "teardown", "cleanup-unconfirmed")]
            self.fail(f"{exc}; synthetic teardown summary: {str(summary[-4:])[:800]}")

    def test_clean_run_reports_guard_resources_and_ordered_workload(self):
        run = self.run_fixture()
        with self.clean_fixture(run):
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

    def test_clean_finish_during_engine_spawn(self):
        run = self.run_fixture()
        spawn = "child = subprocess.Popen([sys.executable, '-c', engine_code], start_new_session=True)"
        run.command[2] = run.command[2].replace(spawn, """
def spawn_engine():
    engine = subprocess.Popen([sys.executable, '-c', engine_code], start_new_session=True)
    until = time.monotonic() + 1
    while not globals().get('finishing') and time.monotonic() < until:
        time.sleep(.005)
    assert globals().get('finishing'), 'no SIGTERM before child assignment'
    return engine
child = spawn_engine()
""")
        self.assertIn("child = spawn_engine()", run.command[2])
        # Observe exit directly here; the existing clean case covers teardown sampling.
        with observe_adapter_exit(), self.clean_fixture(run):
            wait_event(run, "owned-pair")
        stop = wait_event(run, "teardown")
        self.assertTrue(stop["cleaned"])
        self.assertEqual(stop["adapter_returncode"], 0)
        self.assertEqual(stop["leaked"], [])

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
                        (run.directory / marker).write_text("48")
                    wait_event(run, "teardown")
                failure = wait_event(run, "guard-failure")
                self.assertEqual(failure["reason"], f"{label} limit reached")
                self.assertTrue(wait_event(run, "teardown")["cleaned"])

    def test_leaked_detached_engine_is_reaped_without_signaling_sentinel(self):
        sentinel = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], start_new_session=True)
        self.addCleanup(sentinel.wait, 2)
        self.addCleanup(sentinel.kill)
        with observe_adapter_exit(), self.assertRaises(RunFailed), self.run_fixture(mode="leak") as run:
            pair = wait_event(run, "owned-pair")["identity"]
            child_fd = os.pidfd_open(pair["engine"]["pid"])
            self.addCleanup(os.close, child_fd)
        self.assertTrue(select.select([child_fd], [], [], 0)[0], "detached child still alive")
        result = wait_event(run, "teardown")
        self.assertIsNone(result["guard_failure"], owned_run.watchdog_detail(run.trace))
        self.assertEqual(result["adapter_returncode"], 0)
        self.assertTrue(result["cleaned"])
        self.assertEqual([(p["pid"], p["start_ticks"]) for p in result["leaked"]],
                         [(pair["engine"]["pid"], pair["engine"]["start_ticks"])])
        self.assertEqual({a["identity"]["pid"] for a in result["actions"] if a["sent"]},
                         {p["pid"] for p in pair.values()})
        self.assertIsNone(sentinel.poll())

    def test_teardown_resamples_adopted_engine_from_stale_scope(self):
        for over_limit in (False, True):
            with self.subTest(over_limit=over_limit):
                run = self.run_fixture(name=f"adopt-{over_limit}", mode="leak")
                with fault_worker(f"""
real_scope, real_signal, real_usage = owned_run._scope, owned_run._signal, owned_run._usage
stale = []
engine_pid = None

def signal_after_snapshot(owner, ident, sig):
    global engine_pid
    if sig != owned_run.signal.SIGTERM:
        return real_signal(owner, ident, sig)
    stale.extend(real_scope(owner))
    engine_pid, = (p['pid'] for p in stale if p['ppid'] == ident['pid'])
    fd = owned_run.os.pidfd_open(ident['pid'])
    try:
        sent = real_signal(owner, ident, sig)
        assert sent and owned_run.select.select([fd], [], [], .6)[0], 'adapter did not exit'
    finally:
        owned_run.os.close(fd)
    return sent

def first_stale_scope(owner):
    if stale:
        snapshot = stale[:]
        stale.clear()
        return snapshot
    return real_scope(owner)

def sample(ident):
    usage = real_usage(ident)
    if {over_limit!r} and ident['pid'] == engine_pid and ident['ppid'] == owned_run.os.getpid():
        usage['rss_bytes'] = 1 << 40
    return usage

owned_run._signal = signal_after_snapshot
owned_run._scope = first_stale_scope
owned_run._usage = sample
"""):
                    with self.assertRaises(RunFailed), run:
                        pair = wait_event(run, "owned-pair")["identity"]
                result = wait_event(run, "teardown")
                self.assertTrue(result["cleaned"])
                self.assertEqual({a["identity"]["pid"] for a in result["actions"] if a["sent"]},
                                 {p["pid"] for p in pair.values()})
                if over_limit:
                    self.assertIn("memory or no-swap limit violated during teardown", result["guard_failure"])
                    self.assertGreaterEqual(result["last_scope_sample"]["scope_rss_bytes"], 1 << 40)
                else:
                    self.assertIsNone(result["guard_failure"])
                    self.assertEqual({p["pid"] for p in result["leaked"]}, {pair["engine"]["pid"]})

    def test_teardown_missing_counters_require_exit_proof(self):
        owner = os.getpid()
        ident = {"pid": owner + 1, "start_ticks": 101, "ppid": owner}
        failures = (ProcessLookupError(errno.ESRCH, "synthetic missing mm"), KeyError("VmSize"))
        for failure, exited in product(failures, (True, False)):
            with self.subTest(failure=failure, exited=exited), patch.multiple(owned_run,
                    _reap=Mock(side_effect=[False, True]), _scope=Mock(return_value=[ident]),
                    _identity=Mock(return_value=(ident, "R")), _usage=Mock(side_effect=failure),
                    _signal=Mock(return_value=True), _headroom=Mock(return_value={
                        "available_bytes": 1 << 60, "free_bytes": 1 << 60})), \
                    patch("owned_run.os.pidfd_open", return_value=123) as pidfd_open, \
                    patch("owned_run.os.close") as close, \
                    patch("owned_run.select.select", return_value=([123] if exited else [], [], [])) as poll:
                result = owned_run._teardown(Mock(returncode=0), ident, LIMITS, True, self.path, None)
                self.assertTrue(result["cleaned"])
                pidfd_open.assert_called_once_with(ident["pid"])
                close.assert_called_once_with(123)
                poll.assert_called_once()
                self.assertEqual(poll.call_args.args[0], [123])
                self.assertLessEqual(poll.call_args.args[3], .01)
                if exited:
                    self.assertIsNone(result["guard_failure"])
                else:
                    self.assertEqual(str(failure), result["guard_failure"])

    def test_scratch_guard_checks_final_snapshot_after_fast_clean_exit(self):
        run = self.run_fixture(mode="write-on-term")
        with fault_worker("real_signal = owned_run._signal\n"
                          "def delay_after_term(owner, ident, sig):\n"
                          "    sent = real_signal(owner, ident, sig)\n"
                          "    if sig == owned_run.signal.SIGTERM:\n"
                          "        with owned_run.suppress(ProcessLookupError):\n"
                          "            fd = owned_run.os.pidfd_open(ident['pid'])\n"
                          "            try: owned_run.select.select([fd], [], [], .6)\n"
                          "            finally: owned_run.os.close(fd)\n"
                          "    return sent\n"
                          "owned_run._signal = delay_after_term"):
            with self.assertRaises(RunFailed), run:
                pass
        stop = wait_event(run, "teardown")
        self.assertTrue(stop["cleaned"])
        self.assertEqual(stop["adapter_returncode"], 0)
        self.assertIn("scratch limit reached during teardown", stop["guard_failure"])
        self.assertGreaterEqual(stop["last_host_sample"]["scratch_bytes"], run.limits.scratch_bytes)

    def test_pre_ready_exit_records_failure_and_reaps(self):
        run = OwnedRun(self.path / "exit", [sys.executable, "-c", "raise SystemExit(4)"],
                       mode="cpu-fixture", limits=LIMITS)
        with self.assertRaises(RunFailed), run:
            self.fail("launcher returned before it owned a pair")
        wait_event(run, "guard-failure")
        stop = wait_event(run, "teardown")
        self.assertTrue(stop["cleaned"])
        self.assertEqual(stop["adapter_returncode"], 4)
        self.assertFalse(any(r["event"] == "owned-pair" for r in records(run.trace)))

    def test_missing_counter_before_readiness_is_not_a_zero_sample(self):
        run = self.run_fixture()
        with fault_worker("def unavailable(_): raise PermissionError('synthetic proc counter denial')\n"
                          "owned_run._usage = unavailable"):
            with self.assertRaises(RunFailed), run:
                self.fail("launcher returned without complete counters")
        self.assertIn("counter denial", wait_event(run, "sample-gap")["reason"])
        self.assertFalse(any(r["event"] == "sample" for r in records(run.trace)))
        self.assertTrue(wait_event(run, "teardown")["cleaned"])

    def test_signal_refuses_stale_or_foreign_identity(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
        self.addCleanup(child.wait, 2)
        self.addCleanup(child.kill)
        ident, _ = _identity(child.pid)
        self.assertFalse(_signal(os.getpid(), {**ident, "start_ticks": ident["start_ticks"] + 1}, signal.SIGKILL))
        self.assertFalse(_signal(os.getppid(), ident, signal.SIGKILL))
        self.assertIsNone(child.poll())

    def test_final_cleanup_failure_records_owned_survivor(self):
        run = self.run_fixture(mode="leak")
        with fault_worker("real_signal = owned_run._signal\n"
                          "def deny_kill(owner, ident, sig):\n"
                          "    if sig == owned_run.signal.SIGKILL: raise PermissionError('synthetic signal denial')\n"
                          "    return real_signal(owner, ident, sig)\n"
                          "owned_run._signal = deny_kill"):
            with self.assertRaises(RunFailed), run:
                engine = run.identity["engine"]
                child_fd = os.pidfd_open(engine["pid"])
                self.addCleanup(os.close, child_fd)
                def kill_survivor():
                    if not select.select([child_fd], [], [], 0)[0]:
                        signal.pidfd_send_signal(child_fd, signal.SIGKILL)
                        self.assertTrue(select.select([child_fd], [], [], 2)[0])

                self.addCleanup(kill_survivor)
        self.assertFalse(select.select([child_fd], [], [], 0)[0], "survivor was not live at failure")
        stop = wait_event(run, "teardown")
        self.assertFalse(stop["cleaned"])
        self.assertEqual([(p["pid"], p["start_ticks"]) for p in stop["survivors"]],
                         [(engine["pid"], engine["start_ticks"])])
        self.assertLess((stop["recorded_at_ns"] - stop["start_ns"]) / 1e9, 2)
        self.assertLessEqual(stop["start_ns"], stop["survivors_sampled_at_ns"])
        self.assertLessEqual(stop["survivors_sampled_at_ns"], stop["recorded_at_ns"])
        self.assertTrue(any("signal denial" in a.get("error", "") for a in stop["actions"]))

    @unittest.skipUnless(os.environ.get("REDROCK_TEST_SYSTEMD_GUARDS") == "1", "requires opt-in user cgroup scope")
    def test_kernel_no_swap_and_hard_memory(self):
        limits = replace(LIMITS, cgroup_memory_bytes=64 * MIB, rss_bytes=63 * MIB,
                         interval_seconds=.25, max_gap_seconds=.75)
        run = OwnedRun(self.path / "guarded", [*COMMAND, "normal"], mode="guarded-cpu-fixture", limits=limits)
        with self.assertRaises(RunFailed), run:
            guards = wait_event(run, "kernel-guards")
            cgroup = Path(guards["cgroup"])
            self.assertEqual((cgroup / "memory.swap.max").read_text().strip(), "0")
            self.assertEqual((cgroup / "memory.max").read_text().strip(), str(64 * MIB))
            # Charge a single large allocation rapidly enough to hit the hard cap, regardless of sampling.
            (run.directory / "grow").write_text("96")
            wait_event(run, "teardown")
        data = records(run.trace)
        self.assertTrue(any(r.get("cgroup_memory_events", {}).get("oom_kill", 0) > 0 for r in data))
        self.assertTrue(data[-1]["cleaned"])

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
