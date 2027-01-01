#!/usr/bin/env python3
"""Linux supervision for trusted, small CPU fixtures (not a hardware guard)."""

from contextlib import suppress
import ctypes
from dataclasses import asdict, dataclass
import errno
import fcntl
import json
import math
import os
from pathlib import Path
import re
import resource
import select
import shutil
import signal
import subprocess
import sys
import time
import uuid

PROC = Path("/proc")
MIB = 1024**2
CGROUP = Path("/sys/fs/cgroup")
CPU_MODES = ("cpu-fixture", "guarded-cpu-fixture")


@dataclass(frozen=True)
class Limits:
    seconds: float = 30
    startup_seconds: float = 5
    interval_seconds: float = 0.1
    max_gap_seconds: float = 0.5
    grace_seconds: float = 1
    kill_seconds: float = 2
    rss_bytes: int = 384 * MIB
    address_space_bytes: int = 2048 * MIB  # per process, not aggregate
    cgroup_memory_bytes: int = 512 * MIB
    cgroup_tasks: int = 128
    scratch_bytes: int = 32 * MIB
    file_bytes: int = 8 * MIB  # per file, not a filesystem quota
    available_bytes: int = 128 * MIB
    free_bytes: int = 64 * MIB


class RunFailed(RuntimeError):
    pass


def watchdog_detail(trace):
    from soak_replay import read_trace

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
        "'Rss'", "'Private_Clean'", "'Private_Dirty'", "'Swap'", "'VmSize'", "'RssFile'", "'RssShmem'",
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


def _record(directory, record):
    # The controller and watchdog share append order, independently of event-origin timestamps.
    with (directory / "trace.jsonl").open("a") as trace:
        deadline = time.monotonic() + 0.1
        while True:
            try:
                fcntl.flock(trace, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.005)
        trace.write(json.dumps({**record, "recorded_at_ns": time.monotonic_ns()}) + "\n")
        trace.flush()


class OwnedRun:
    """One attempt in a new directory. Use adapter_pid, emit(event), and trace on return.

    Launch only a trusted CPU adapter/child fixture; keep all writable paths in the attempt.
    The watchdog outlives the controller on EOF and owns all signals. The controller must
    bound its own workload calls. Mode 'measurement' always refuses before launch.
    """

    def __init__(self, directory, command, *, mode, limits=Limits(), env=None, soak=None):
        self.directory = Path(directory).resolve()
        self.command = list(map(os.fspath, command))
        self.limits, self.env, self.mode, self.soak = limits, env, mode, soak
        self.trace = self.directory / "trace.jsonl"

    def emit(self, record):
        _record(self.directory, record)

    def __enter__(self):
        self.directory.mkdir(mode=0o700)
        guarded = self.mode == "guarded-cpu-fixture"
        self.emit({"event": "attempt", "schema": 1, "mode": self.mode, "limits": asdict(self.limits),
                   "command": self.command, "python": sys.version.split()[0],
                   **({"soak": self.soak} if self.soak is not None else {}),
                   "host": {"name": os.uname().nodename, "kernel": os.uname().release,
                            "arch": os.uname().machine, "boot_id": (PROC / "sys/kernel/random/boot_id").read_text().strip()},
                   "unmeasured": ["hard storage quota", "device"] + (
                       [] if guarded else ["aggregate hard memory", "hard no-swap"])})
        if self.mode not in CPU_MODES:
            self.emit({"event": "refused", "stage": "admission", "reason": "hardware guards unavailable in CPU supervisor"})
            raise RunFailed(f"measurement refused; see {self.trace}")
        try:
            _validate(self.limits, guarded=guarded)
            self.worker = subprocess.Popen([sys.executable, str(Path(__file__).resolve()),
                                            self.mode, json.dumps(asdict(self.limits)), *self.command],
                                           cwd=self.directory, env=self.env, stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, bufsize=0, start_new_session=True)
        except (ValueError, OSError) as exc:
            self.emit({"event": "refused", "stage": "admission", "reason": str(exc)})
            raise RunFailed(f"launch refused; see {self.trace}") from exc
        try:
            if select.select([self.worker.stdout], [], [], self.limits.startup_seconds)[0]:
                line = self.worker.stdout.readline()
                if line:
                    self.identity = json.loads(line)
                    self.adapter_pid = self.identity["adapter"]["pid"]
                    return self
        except BaseException:
            self._finish()
            raise
        self._finish()
        raise RunFailed(f"no owned adapter started; see {self.trace}")

    def request_window_seal(self):
        """Ask the watchdog for a verified observation after the published window end."""
        self.worker.stdin.write(b"S")

    def _finish(self, completed=False):
        if completed:
            with suppress(BrokenPipeError):
                self.worker.stdin.write(b"F")
        self.worker.stdin.close()
        self.worker.stdout.close()
        try:
            return self.worker.wait(timeout=self.limits.grace_seconds + self.limits.kill_seconds + 2)
        except subprocess.TimeoutExpired as exc:
            with suppress(OSError):
                self.emit({"event": "cleanup-unconfirmed", "reason": "watchdog did not exit within cleanup bound"})
            raise RunFailed(f"cleanup unconfirmed; see {self.trace}") from exc

    def __exit__(self, kind, error, tb):
        try:
            if error is not None:
                self.emit({"event": "workload-error", "reason": str(error)})
        finally:
            status = self._finish(completed=error is None)
        if status:
            raise RunFailed(f"watchdog failed ({status}); see {self.trace}") from error


def _validate(limits, *, guarded):
    for key, value in asdict(limits).items():
        types = (int, float) if key.endswith("_seconds") else (int,)
        if type(value) not in types or (type(value) is float and not math.isfinite(value)) or value <= 0:
            raise ValueError(f"invalid limit: {key}")
    if not (limits.interval_seconds < limits.max_gap_seconds < limits.seconds
            and limits.startup_seconds <= limits.seconds
            and limits.rss_bytes < limits.address_space_bytes and limits.file_bytes < limits.scratch_bytes):
        raise ValueError("limits need positive time, memory and storage headroom")
    if guarded and (limits.cgroup_memory_bytes % os.sysconf("SC_PAGE_SIZE")
                    or not limits.rss_bytes < limits.cgroup_memory_bytes):
        raise ValueError("guarded fixture needs a page-aligned cgroup cap above its RSS tripwire")


def _identity(pid):
    # comm can contain spaces and parentheses; fields after it start at stat field 3.
    fields = (PROC / str(pid) / "stat").read_text(errors="replace").rsplit(")", 1)[1].split()
    return {"pid": pid, "ppid": int(fields[1]), "start_ticks": int(fields[19])}, fields[0]


def _processes():
    for path in PROC.iterdir():
        if path.name.isdecimal():
            with suppress(FileNotFoundError, ProcessLookupError, PermissionError):
                yield _identity(int(path.name))


def _scope(owner):
    children = {}
    for ident, state in _processes():
        if state != "Z":
            children.setdefault(ident["ppid"], []).append(ident)
    family = []
    pending = list(children.get(owner, ()))
    seen = {owner}
    while pending:
        ident = pending.pop()
        if ident["pid"] not in seen:
            seen.add(ident["pid"])
            family.append(ident)
            pending.extend(children.get(ident["pid"], ()))
    return family


def _fields(path):
    return dict(line.split(":", 1) for line in path.read_text().splitlines() if ":" in line)


def _kb(fields, key):
    return int(fields[key].split()[0]) * 1024


def _usage(ident):
    path = PROC / str(ident["pid"])
    # Recheck the identity on both sides of the counters, never attribute a reused PID.
    actual, state = _identity(ident["pid"])
    if actual != ident or state == "Z":
        raise RunFailed(f"process identity changed: {ident}")
    status = _fields(path / "status")
    smaps = _fields(path / "smaps_rollup")
    io = _fields(path / "io")
    result = {"identity": ident, "fds": len(list((path / "fd").iterdir())), "threads": int(status["Threads"]),
              "rss_bytes": _kb(smaps, "Rss"), "private_bytes": _kb(smaps, "Private_Clean") + _kb(smaps, "Private_Dirty"),
              "mapped_file_shmem_rss_bytes": _kb(status, "RssFile") + _kb(status, "RssShmem"),
              "virtual_bytes": _kb(status, "VmSize"), "swap_bytes": _kb(smaps, "Swap"),
              "read_bytes": int(io["read_bytes"]), "write_bytes": int(io["write_bytes"])}
    actual, state = _identity(ident["pid"])
    if actual != ident or state == "Z":
        raise RunFailed(f"process identity changed: {ident}")
    return result


def _cgroup(pid):
    entry, = [line[3:] for line in (PROC / str(pid) / "cgroup").read_text().splitlines() if line.startswith("0::/")]
    return CGROUP / entry.lstrip("/")


def _controls(group, unit, limits):
    if group.name != unit:
        raise RunFailed("process is not in this attempt's transient scope")
    expected = {"memory.max": limits.cgroup_memory_bytes, "memory.swap.max": 0, "pids.max": limits.cgroup_tasks}
    actual = {name: int((group / name).read_text()) for name in expected}
    if actual != expected:
        raise RunFailed(f"kernel did not apply the requested cgroup controls: {actual}")
    return actual


def _guard_exec(unit, limits, command):
    # The fixture cannot exec until its own live kernel limits are verified.
    _controls(_cgroup(os.getpid()), unit, limits)
    os.execvpe(command[0], command, os.environ)


def _group_populated(group):
    with suppress(FileNotFoundError):  # systemd can remove the empty cgroup before this check
        events = dict(line.split() for line in (group / "cgroup.events").read_text().splitlines())
        return int(events["populated"]) != 0
    return False


def _group_usage(group):
    io_stat = None  # The user unit need not have the io controller; per-process counters are still required.
    with suppress(FileNotFoundError):
        io_stat = (group / "io.stat").read_text().splitlines()
    return {"cgroup_current_bytes": int((group / "memory.current").read_text()),
            "cgroup_peak_bytes": int((group / "memory.peak").read_text()),
            "cgroup_swap_bytes": int((group / "memory.swap.current").read_text()),
            "cgroup_memory_events": {key: int(count) for key, count in
                                     (line.split() for line in (group / "memory.events").read_text().splitlines())},
            "cgroup_io_stat": io_stat}


def _headroom(directory):
    return {"available_bytes": _kb(_fields(PROC / "meminfo"), "MemAvailable"),
            "free_bytes": shutil.disk_usage(directory).free}


def _scratch(directory):
    def raise_error(error):
        raise error

    return sum((Path(root) / name).lstat().st_blocks * 512
               for root, dirs, files in os.walk(directory, onerror=raise_error)
               for name in dirs + files)


def _signal(owner, ident, sig):
    # Only signal a current direct child of this dedicated subreaper. A pidfd pins
    # the receiver across the identity check and the actual signal.
    with suppress(ProcessLookupError, FileNotFoundError):
        fd = os.pidfd_open(ident["pid"])
        try:
            actual, state = _identity(ident["pid"])
            if actual == ident and ident["ppid"] == owner and state != "Z":
                signal.pidfd_send_signal(fd, sig)
                return True
        finally:
            os.close(fd)
    return False


def _reap(adapter):
    while True:
        try:
            pid, status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return True
        if pid == 0:
            return False
        if pid == adapter.pid:
            adapter.returncode = os.waitstatus_to_exitcode(status)


def _teardown(adapter, adapter_identity, limits, graceful, directory, group):
    start = time.monotonic_ns()
    owner = os.getpid()
    grace = time.monotonic() + (limits.grace_seconds if graceful else 0)
    deadline = grace + limits.kill_seconds
    actions, leaked = [], []
    attempted = set()
    guard_failure = None
    last_host = last_scope = None

    def send(ident, sig):
        key = ident["pid"], ident["start_ticks"], sig
        if key in attempted:
            return
        attempted.add(key)
        record = {"at_ns": time.monotonic_ns(), "identity": ident, "signal": sig.name}
        try:
            record["sent"] = _signal(owner, ident, sig)
        except OSError as exc:
            record.update(sent=False, error=str(exc))
        actions.append(record)

    def teardown_usage(ident):
        try:
            return _usage(ident)
        except (OSError, KeyError) as exc:
            if isinstance(exc, OSError) and exc.errno != errno.ESRCH:
                raise
            # Procfs can lose the mm and its fields before stat shows exit. Verify the pidfd's identity first.
            try:
                fd = os.pidfd_open(ident["pid"])
            except ProcessLookupError:
                return None
            try:
                try:
                    actual, state = _identity(ident["pid"])
                except (ProcessLookupError, FileNotFoundError):
                    return None
                if actual["start_ticks"] != ident["start_ticks"] or state == "Z":
                    return None
                timeout = 0 if guard_failure else max(0, min(.01, grace - time.monotonic()))
                if select.select([fd], [], [], timeout)[0]:
                    return None
            finally:
                os.close(fd)
            raise

    def check_resources(family, empty):
        nonlocal last_host, last_scope, guard_failure
        try:
            last_host = {"at_ns": time.monotonic_ns(), **_headroom(directory), "scratch_bytes": _scratch(directory)}
            if (last_host["scratch_bytes"] >= limits.scratch_bytes or last_host["free_bytes"] < limits.free_bytes
                    or last_host["available_bytes"] < limits.available_bytes):
                raise RunFailed("host headroom or scratch limit reached during teardown")
        except (OSError, KeyError, ValueError, RunFailed) as exc:
            guard_failure = guard_failure or str(exc)
        if empty:
            return
        try:
            samples = []
            for ident in family:
                try:
                    if group is not None:
                        if _cgroup(ident["pid"]) != group:
                            raise RunFailed("owned process left its guarded scope during teardown")
                    elif (sample := teardown_usage(ident)) is not None:
                        samples.append(sample)
                except (OSError, RunFailed) as exc:
                    try:
                        actual, state = _identity(ident["pid"])
                    except (ProcessLookupError, FileNotFoundError):
                        continue
                    if actual["start_ticks"] != ident["start_ticks"] or state == "Z":
                        continue
                    if (group is not None or not isinstance(exc, RunFailed) or ident["ppid"] == owner
                            or actual != {**ident, "ppid": owner}):
                        raise
                    # An orphan can become our direct child after the teardown scope scan.
                    if (sample := teardown_usage(actual)) is not None:
                        samples.append(sample)
            if group is not None:
                try:
                    controls = _controls(group, group.name, limits)
                    usage = _group_usage(group)
                except FileNotFoundError:
                    if _reap(adapter):
                        return
                    raise
                last_scope = {"at_ns": time.monotonic_ns(), "controls": controls, **usage}
                rss, swap = usage["cgroup_current_bytes"], usage["cgroup_swap_bytes"]
            else:
                rss = sum(sample["rss_bytes"] for sample in samples)
                swap = sum(sample["swap_bytes"] for sample in samples)
                last_scope = {"at_ns": time.monotonic_ns(), "scope_rss_bytes": rss, "scope_swap_bytes": swap}
            if rss >= limits.rss_bytes or swap:
                raise RunFailed("memory or no-swap limit violated during teardown")
        except (OSError, KeyError, ValueError, RunFailed) as exc:
            guard_failure = guard_failure or str(exc)

    if graceful and adapter_identity is not None:
        send(adapter_identity, signal.SIGTERM)
    while True:
        empty = _reap(adapter)  # ECHILD from the dedicated subreaper includes adopted orphans.
        snapshot_at = time.monotonic_ns()
        family = [] if empty else _scope(owner)
        if graceful or empty:
            check_resources(family, empty)
        if not empty and (guard_failure or time.monotonic() >= grace):
            for ident in family:
                if graceful and not guard_failure and ident not in leaked:
                    leaked.append(ident)
                if ident["ppid"] == owner:
                    send(ident, signal.SIGKILL)
        if empty or time.monotonic() >= deadline:
            if not empty and _reap(adapter):
                empty = True
                check_resources([], True)
            populated = _group_populated(group) if group is not None else None
            cleaned = empty and not populated
            reason = None if cleaned else ("transient scope still populated" if empty else
                                           "cleanup unconfirmed: owned children not all reaped by deadline")
            return dict(cleaned=cleaned, actions=actions, survivors=[] if empty else family,
                        survivors_sampled_at_ns=None if empty else snapshot_at, leaked=leaked, start_ns=start,
                        adapter_returncode=adapter.returncode, guard_failure=guard_failure,
                        last_host_sample=last_host, last_scope_sample=last_scope, cgroup_populated=populated, reason=reason)
        time.sleep(0.01)


def _worker(limits, command, *, guarded):
    directory = Path.cwd()
    adapter = adapter_identity = group = None
    failed = True
    stage = "admission"
    owner = os.getpid()
    emit = lambda event, **fields: _record(directory, {"event": event, **fields})
    try:
        # PR_SET_CHILD_SUBREAPER: detached descendants stay ours even after setsid/double-fork.
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(36, 1, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "could not become a child subreaper")
        fd = os.pidfd_open(owner)
        try:
            signal.pidfd_send_signal(fd, 0)
        finally:
            os.close(fd)
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        headroom = _headroom(directory)
        memory_budget = limits.cgroup_memory_bytes if guarded else limits.rss_bytes
        if (headroom["available_bytes"] < limits.available_bytes + memory_budget
                or headroom["free_bytes"] < limits.free_bytes + limits.scratch_bytes):
            raise RunFailed(f"insufficient host headroom: {headroom}")
        emit("admitted", supervisor=_identity(owner)[0], **headroom, reserved_memory_bytes=memory_budget,
             protection="pidfd/subreaper, RLIMIT_AS and RLIMIT_FSIZE; kernel scope required" if guarded else
             "pidfd/subreaper, RLIMIT_AS and RLIMIT_FSIZE; sampled aggregate limits")
        unit = None
        if guarded:
            unit = f"redrock-fixture-{uuid.uuid4().hex}.scope"
            command = ["systemd-run", "--user", "--scope", "--quiet", f"--unit={unit}",
                       "-p", f"MemoryMax={limits.cgroup_memory_bytes}", "-p", "MemorySwapMax=0",
                       "-p", f"TasksMax={limits.cgroup_tasks}", "-p", "OOMPolicy=continue",
                       "-p", "IOAccounting=yes", "--", sys.executable,
                       str(Path(__file__).resolve()), "guard-exec", unit, json.dumps(asdict(limits)), *command]

        def fixture_limits():
            resource.setrlimit(resource.RLIMIT_AS, (limits.address_space_bytes,) * 2)
            resource.setrlimit(resource.RLIMIT_FSIZE, (limits.file_bytes,) * 2)

        stage = "startup"
        start = time.monotonic_ns()
        with (directory / "adapter.log").open("xb") as log:
            adapter = subprocess.Popen(command, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                                       env={**os.environ, "TMPDIR": str(directory)}, preexec_fn=fixture_limits)
        adapter_identity, _ = _identity(adapter.pid)
        emit("adapter-start", identity=adapter_identity, at_ns=start)
        pair = None
        last = start
        peak = 0
        seal_requested = sealed = False
        stage = "monitor"
        while True:
            at = time.monotonic_ns()
            elapsed = (at - start) / 1e9
            gap = (at - last) / 1e9
            if gap > limits.max_gap_seconds:
                emit("sample-gap", previous_at_ns=last, at_ns=at, seconds=gap, reason="late sample")
                raise RunFailed("sampling gap exceeded limit")
            if elapsed >= limits.seconds:
                raise RunFailed("time limit reached")
            _reap(adapter)
            if adapter.returncode is not None:
                raise RunFailed(f"adapter exited before teardown ({adapter.returncode})")
            group_data = {"cgroup_peak_bytes": None}
            try:
                family = _scope(owner)
                engines = [ident for ident in family if ident["ppid"] == adapter.pid]
                if guarded and (engines or group is not None):
                    seen = _cgroup(adapter.pid)
                    controls = _controls(seen, unit, limits)
                    if (group is not None and seen != group
                            or any(_cgroup(ident["pid"]) != seen for ident in family)):
                        raise RunFailed("owned process left its guarded scope")
                    if group is None:
                        group = seen
                        emit("kernel-guards", cgroup=str(group), controls=controls)
                    group_data = _group_usage(group)
                samples = [_usage(ident) for ident in family]
                headroom = _headroom(directory)
                scratch = _scratch(directory)
            except (OSError, KeyError, ValueError, RunFailed) as exc:
                emit("sample-gap", previous_at_ns=last, at_ns=at, seconds=(time.monotonic_ns() - last) / 1e9,
                     reason=str(exc), **group_data)
                raise RunFailed("incomplete resource sample") from exc
            done = time.monotonic_ns()
            if (done - last) / 1e9 > limits.max_gap_seconds:
                emit("sample-gap", previous_at_ns=last, at_ns=done, reason="resource sampling overran gap limit")
                raise RunFailed("sampling gap exceeded limit")
            rss = sum(sample["rss_bytes"] for sample in samples)
            peak = max(peak, rss)
            emit("sample", at_ns=at, collected_through_ns=done, processes=samples, scratch_bytes=scratch,
                 scope_rss_bytes=rss, sampled_scope_rss_peak_bytes=peak, device_peak_bytes=None,
                 **group_data, **headroom)
            last = at
            if adapter_identity not in family or (pair and engines != [pair["engine"]]):
                raise RunFailed("adapter/engine ownership changed")
            processed = time.monotonic_ns()
            if (processed - at) / 1e9 > limits.max_gap_seconds:
                emit("sample-gap", previous_at_ns=at, at_ns=processed, reason="sample publication overran gap limit")
                raise RunFailed("sampling gap exceeded limit")
            elapsed = (processed - start) / 1e9
            if not pair and (len(engines) > 1 or elapsed >= limits.startup_seconds):
                raise RunFailed("expected exactly one direct engine child")
            if elapsed >= limits.seconds:
                raise RunFailed("time limit reached")
            if (max(rss, group_data.get("cgroup_current_bytes", 0)) >= limits.rss_bytes
                    or headroom["available_bytes"] < limits.available_bytes
                    or (group_data["cgroup_peak_bytes"] or 0) >= limits.cgroup_memory_bytes):
                raise RunFailed("memory limit reached")
            if scratch >= limits.scratch_bytes or headroom["free_bytes"] < limits.free_bytes:
                raise RunFailed("storage limit reached")
            if group_data.get("cgroup_swap_bytes", 0) or any(sample["swap_bytes"] for sample in samples):
                raise RunFailed("no-swap limit violated")
            if not pair and len(engines) == 1:
                pair = {"adapter": adapter_identity, "engine": engines[0]}
                emit("owned-pair", identity=pair, at_ns=at)
                print(json.dumps(pair), flush=True)
            if seal_requested and not sealed:
                emit("window-sealed", sample_at_ns=at, identity=pair)
                sealed = True
            # Do not let a dead controller look like it completed the workload.
            if select.select([sys.stdin], [], [], 0)[0]:
                control = os.read(sys.stdin.fileno(), 1)
                if control == b"S" and pair and not seal_requested:
                    seal_requested = True
                elif control == b"F" and pair and (not seal_requested or sealed):
                    failed = False
                    break
                elif not control:
                    raise RunFailed("controller closed without completing the workload")
                else:
                    raise RunFailed("invalid workload completion or seal request")
            delay = min(limits.interval_seconds - (time.monotonic_ns() - at) / 1e9,
                        limits.seconds - (time.monotonic_ns() - start) / 1e9)
            select.select([sys.stdin], [], [], max(0, delay))
    except Exception as exc:
        emit("refused" if adapter is None else "guard-failure", stage=stage, reason=str(exc))
    finally:
        if adapter is not None:
            try:
                result = _teardown(adapter, adapter_identity, limits, not failed, directory, group)
            except Exception as exc:
                result = dict(cleaned=False, reason=str(exc))
            emit("teardown", **result)
            if not failed and adapter.returncode != 0:
                emit("guard-failure", stage="teardown", reason=f"adapter did not exit cleanly ({adapter.returncode})")
            failed = (failed or not result["cleaned"] or bool(result.get("leaked"))
                      or bool(result.get("guard_failure")) or adapter.returncode != 0)
    return int(failed)


if __name__ == "__main__":
    if sys.argv[1] == "guard-exec":
        _guard_exec(sys.argv[2], Limits(**json.loads(sys.argv[3])), sys.argv[4:])
    if sys.argv[1] not in CPU_MODES:
        sys.exit("Only CPU fixture modes are supported")
    sys.exit(_worker(Limits(**json.loads(sys.argv[2])), sys.argv[3:], guarded=sys.argv[1] == "guarded-cpu-fixture"))
