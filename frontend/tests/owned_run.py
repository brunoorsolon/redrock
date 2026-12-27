#!/usr/bin/env python3
"""Linux supervision for trusted, small CPU fixtures (not a hardware guard)."""

from contextlib import suppress
import ctypes
from dataclasses import asdict, dataclass
import fcntl
import json
import math
import os
from pathlib import Path
import resource
import select
import shutil
import signal
import subprocess
import sys
import time

PROC = Path("/proc")
MIB = 1024**2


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
    scratch_bytes: int = 32 * MIB
    file_bytes: int = 8 * MIB  # per file, not a filesystem quota
    available_bytes: int = 128 * MIB
    free_bytes: int = 64 * MIB


class RunFailed(RuntimeError):
    pass


def _record(directory, record):
    # The controller and watchdog share append order, independently of event-origin timestamps.
    with (directory / "trace.jsonl").open("a") as trace:
        fcntl.flock(trace, fcntl.LOCK_EX)
        trace.write(json.dumps({**record, "recorded_at_ns": time.monotonic_ns()}) + "\n")
        trace.flush()


class OwnedRun:
    """One attempt in a new directory. Use adapter_pid, emit(event), and trace on return.

    Launch only a trusted CPU adapter/child fixture; keep all writable paths in the attempt.
    The watchdog outlives the controller on EOF and owns all signals. The controller must
    bound its own workload calls. Mode 'measurement' always refuses before launch.
    """

    def __init__(self, directory, command, *, mode, limits=Limits(), env=None):
        self.directory = Path(directory).resolve()
        self.command = list(map(os.fspath, command))
        self.limits, self.env, self.mode = limits, env, mode
        self.trace = self.directory / "trace.jsonl"

    def emit(self, record):
        _record(self.directory, record)

    def __enter__(self):
        self.directory.mkdir(mode=0o700)
        self.emit({"event": "attempt", "schema": 1, "mode": self.mode, "limits": asdict(self.limits),
                   "command": self.command, "python": sys.version.split()[0],
                   "host": {"name": os.uname().nodename, "kernel": os.uname().release,
                            "arch": os.uname().machine, "boot_id": (PROC / "sys/kernel/random/boot_id").read_text().strip()},
                   "unmeasured": ["aggregate hard memory", "hard no-swap", "hard storage quota", "device"]})
        if self.mode != "cpu-fixture":
            self.emit({"event": "refused", "stage": "admission", "reason": "hardware guards unavailable in CPU supervisor"})
            raise RunFailed(f"measurement refused; see {self.trace}")
        try:
            _validate(self.limits)
            self.worker = subprocess.Popen([sys.executable, str(Path(__file__).resolve()),
                                            json.dumps(asdict(self.limits)), *self.command],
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

    def _finish(self, completed=False):
        if completed:
            with suppress(BrokenPipeError):
                self.worker.stdin.write(b"F")
        self.worker.stdin.close()
        self.worker.stdout.close()
        try:
            return self.worker.wait(timeout=self.limits.grace_seconds + self.limits.kill_seconds + 2)
        except subprocess.TimeoutExpired as exc:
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


def _validate(limits):
    for key, value in asdict(limits).items():
        if type(value) not in ((int,) if key.endswith("_bytes") else (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"invalid limit: {key}")
    if not (limits.interval_seconds < limits.max_gap_seconds < limits.seconds
            and limits.startup_seconds <= limits.seconds
            and limits.rss_bytes < limits.address_space_bytes and limits.file_bytes < limits.scratch_bytes):
        raise ValueError("limits need positive time, memory and storage headroom")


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


def _teardown(adapter, adapter_identity, limits, graceful):
    start = time.monotonic_ns()
    owner = os.getpid()
    grace = time.monotonic() + (limits.grace_seconds if graceful else 0)
    deadline = grace + limits.kill_seconds
    actions, survivors = [], []
    attempted = set()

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

    if graceful and adapter_identity is not None:
        send(adapter_identity, signal.SIGTERM)
    leaked = []
    while True:
        # ECHILD from the dedicated subreaper also proves no orphaned descendants.
        if _reap(adapter):
            return dict(cleaned=True, actions=actions, survivors=[], leaked=leaked, start_ns=start,
                        adapter_returncode=adapter.returncode)
        if time.monotonic() >= grace:
            survivors = _scope(owner)
            for ident in survivors:
                if graceful and ident not in leaked:
                    leaked.append(ident)
                if ident["ppid"] == owner:
                    send(ident, signal.SIGKILL)
        if time.monotonic() >= deadline:
            return dict(cleaned=False, actions=actions, survivors=survivors, leaked=leaked, start_ns=start,
                        adapter_returncode=adapter.returncode, reason="owned children not reaped by deadline")
        time.sleep(0.01)


def _worker(limits, command):
    directory = Path.cwd()
    adapter = adapter_identity = None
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
        headroom = _headroom(directory)
        if (headroom["available_bytes"] < limits.available_bytes + limits.rss_bytes
                or headroom["free_bytes"] < limits.free_bytes + limits.scratch_bytes):
            raise RunFailed(f"insufficient host headroom: {headroom}")
        emit("admitted", supervisor=_identity(owner)[0], **headroom,
             protection="cpu-fixture: pidfd/subreaper, per-process RLIMIT_AS and per-file RLIMIT_FSIZE; sampled aggregate limits")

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
            try:
                family = _scope(owner)
                samples = [_usage(ident) for ident in family]
                headroom = _headroom(directory)
                scratch = _scratch(directory)
            except (OSError, KeyError, ValueError, RunFailed) as exc:
                emit("sample-gap", previous_at_ns=last, at_ns=at, reason=str(exc))
                raise RunFailed("incomplete resource sample") from exc
            done = time.monotonic_ns()
            if (done - last) / 1e9 > limits.max_gap_seconds:
                emit("sample-gap", previous_at_ns=last, at_ns=done, reason="resource sampling overran gap limit")
                raise RunFailed("sampling gap exceeded limit")
            rss = sum(sample["rss_bytes"] for sample in samples)
            peak = max(peak, rss)
            emit("sample", at_ns=at, collected_through_ns=done, processes=samples, scratch_bytes=scratch,
                 scope_rss_bytes=rss, sampled_scope_rss_peak_bytes=peak, cgroup_peak_bytes=None,
                 device_peak_bytes=None, **headroom)
            last = at
            engines = [ident for ident in family if ident["ppid"] == adapter.pid]
            if adapter_identity not in family or (pair and engines != [pair["engine"]]):
                raise RunFailed("adapter/engine ownership changed")
            elapsed = (time.monotonic_ns() - start) / 1e9
            if not pair and (len(engines) > 1 or elapsed >= limits.startup_seconds):
                raise RunFailed("expected exactly one direct engine child")
            if elapsed >= limits.seconds:
                raise RunFailed("time limit reached")
            if rss >= limits.rss_bytes or headroom["available_bytes"] < limits.available_bytes:
                raise RunFailed("memory limit reached")
            if scratch >= limits.scratch_bytes or headroom["free_bytes"] < limits.free_bytes:
                raise RunFailed("storage limit reached")
            if any(sample["swap_bytes"] for sample in samples):
                raise RunFailed("no-swap limit violated")
            if not pair and len(engines) == 1:
                pair = {"adapter": adapter_identity, "engine": engines[0]}
                emit("owned-pair", identity=pair, at_ns=at)
                print(json.dumps(pair), flush=True)
            # Do not let a dead controller look like it completed the workload.
            if select.select([sys.stdin], [], [], 0)[0]:
                if os.read(sys.stdin.fileno(), 1) != b"F":
                    raise RunFailed("controller closed without completing the workload")
                if not pair:
                    raise RunFailed("stopped without an observed adapter/engine pair")
                failed = False
                break
            delay = min(limits.interval_seconds - (time.monotonic_ns() - at) / 1e9,
                        limits.seconds - (time.monotonic_ns() - start) / 1e9)
            select.select([sys.stdin], [], [], max(0, delay))
    except Exception as exc:
        emit("refused" if adapter is None else "guard-failure", stage=stage, reason=str(exc))
    finally:
        if adapter is not None:
            try:
                result = _teardown(adapter, adapter_identity, limits, not failed)
            except Exception as exc:
                result = dict(cleaned=False, reason=str(exc))
            emit("teardown", **result)
            if not failed and adapter.returncode != 0:
                emit("guard-failure", stage="teardown", reason=f"adapter did not exit cleanly ({adapter.returncode})")
            failed = failed or not result["cleaned"] or bool(result.get("leaked")) or adapter.returncode != 0
    return int(failed)


if __name__ == "__main__":
    sys.exit(_worker(Limits(**json.loads(sys.argv[1])), sys.argv[2:]))
