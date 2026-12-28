#!/usr/bin/env python3
"""Standalone pre-live #108 launch, stop, status and replay. See soak.md."""

import argparse
from contextlib import contextmanager, suppress
import ctypes
import fcntl
import hashlib
import json
import mmap
import os
import re
from pathlib import Path
import resource
import select
import shutil
import signal
import socket
import stat
import struct
import subprocess as sp
import sys
import threading
import time

import soak_evidence as e
import soak_workload as w

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'frontend/tests'))
from mixed_turns import bounded_connection, identity  # noqa: E402
from owned_run import RunFailed, _cgroup, _fields, _group_usage, _headroom, _identity, _kb, _usage  # noqa: E402

ENV = {'HOME': str(Path.home()), 'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TZ': 'UTC',
       'CUDA_VISIBLE_DEVICES': e.GPU, 'CUDA_CACHE_DISABLE': '1', 'TMPDIR': '/nonexistent'}
SYSTEMD_TIMEOUT = 15
CAMPAIGN = Path.home() / '.local/share/redrock/evidence-108'
PYTHON = [sys.executable, '-EsB', str(HERE / 'soak.py')]
SHARD = '-00001-of-00002.gguf'
CHECKOUT_BASE = '9c3aefef178201be0c097e9b1368d300d1ae7b6d'
ce = e.ce
RECORDED_LIBS = HERE.parent / 'qwen4-cuda-control/build.json'
SOURCES = [HERE / name for name in ('soak.py', 'soak_evidence.py', 'soak_workload.py', 'corrected_endurance.py')] + [
    HERE.parent / 'comparison-tool-continuation.json', RECORDED_LIBS,
    ROOT / 'frontend/tests/mixed_turns.py', ROOT / 'frontend/tests/owned_run.py', HERE / 'memory-check/ram.c']


def command(argv, *, timeout=SYSTEMD_TIMEOUT, env=None):
    return sp.check_output(argv, timeout=timeout, text=True, env=env).strip()


def git(*args):
    return command(['/usr/bin/git', '-C', str(ROOT), *args])


def host():
    return {'name': os.uname().nodename, 'kernel': os.uname().release, 'arch': os.uname().machine,
            'boot': e.EPOCH.read_text().strip(), 'python': sys.version.split()[0]}


def sources():
    return {str(p.relative_to(ROOT)): e.sha_file(p) for p in SOURCES}


DIAGNOSTIC_HEAD = 'd07ddec1b835f3b7d73fd1c4d216df6faa38bc39'
DIAGNOSTIC_SOURCES = {str((HERE / file).relative_to(ROOT)): sha for file, sha in {
    'soak.py': 'daa5daf6d8572de5c487cc8986fac35eb4c86346b15ed4ab43e3553a62d21e1b',
    'soak_evidence.py': '545d448b563f3577fdd40fee423169a0c522ffd1df33c2a828cd9a052359f7ad',
    'soak_workload.py': '0446d12ba47296ace07ba4ce460fa66c3b9f788be47c442babcf49ba2ce2cebb',
}.items()}


def compatible_diagnostic(plan, current):
    expected = current | DIAGNOSTIC_SOURCES if plan.get('head') == DIAGNOSTIC_HEAD else current
    return plan.get('workload') == 'diagnostic-002' and plan.get('source') == expected


def inputs(qualified=None):
    pins = {k: (Path(p).expanduser(), sha) for k, (p, sha) in e.PIN.items()}
    if qualified is not None:
        exe = Path(qualified['binary'])
        e.need(exe.resolve(strict=True) == exe and exe.is_file() and exe.stat().st_nlink == 1
               and os.access(exe, os.X_OK), 'wrong canonical qualification executable')
        pins['engine'] = (exe, qualified['sha256'])
    pins['ngram'] = (pins['model'][0].with_name(pins['model'][0].name.replace(SHARD, '-00002-of-00002.gguf')), e.TABLE)
    libraries = e.read_json(RECORDED_LIBS.read_bytes())['host_libraries']
    pins.update({k: (Path(v['path']), v['sha256']) for k, v in libraries.items()})
    pins['libzstd.so.1'] = (Path('/usr/lib/libzstd.so.1'),
                           'a93dbe27817aef15efc5c75599234174a77b1897b1ecd60500cd5f205c54232e')
    return {role: dict(e.file_record(path), sha256=sha) for role, (path, sha) in pins.items()}


@contextmanager
def char_node(path, expected):
    fd = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        e.need(stat.S_ISCHR(st.st_mode), f'not an exact character device: {path}')
        identity = {'major': os.major(st.st_rdev), 'minor': os.minor(st.st_rdev),
                    'device': st.st_dev, 'inode': st.st_ino}
        e.need(all(identity.get(k) == v for k, v in expected.items()), f'device identity changed: {path}')
        yield fd, identity
    finally:
        os.close(fd)


def cuda_nodes():
    minors = []
    for path in Path('/proc/driver/nvidia/gpus').glob('*/information'):
        info = path.read_text()
        if re.findall(r'^GPU UUID:[ \t]*(\S+)$', info, re.M) == [e.GPU]:
            minors.extend(re.findall(r'^Device Minor:[ \t]*(\d+)$', info, re.M))
    e.need(len(minors) == 1, 'cannot resolve selected CUDA device minor')
    minor = int(minors[0])
    uvm, = [int(line.split()[0]) for line in Path('/proc/devices').read_text().splitlines()
            if line.split()[1:] == ['nvidia-uvm']]
    result = {}
    for path, major, number in ((f'/dev/nvidia{minor}', 195, minor), ('/dev/nvidiactl', 195, 255),
                                ('/dev/nvidia-uvm', uvm, 0)):
        with char_node(path, {'major': major, 'minor': number}) as (_, identity):
            result[path] = identity
    return result


def freeze(workload='diagnostic-002'):
    e.need(workload in ('diagnostic-002', ce.WORKLOAD), 'only corrected endurance may be newly frozen')
    qualified = None
    if workload == ce.WORKLOAD:
        qualified = ce.engine_pin(e.PIN['engine'][1])
        checkout = Path(qualified['source_checkout'])
        argv = ['/usr/bin/git', '-C', str(checkout)]
        e.need(checkout.resolve(strict=True) == checkout and command([*argv, 'rev-parse', '--show-toplevel']) == str(checkout)
               and command([*argv, 'rev-parse', 'HEAD']) == qualified['source']
               and not command([*argv, 'status', '--porcelain', '--untracked-files=normal']),
               'qualification source checkout is not the exact clean reviewed head')
    e.need(not git('status', '--porcelain', '--untracked-files=normal'), 'freeze needs a clean executable head')
    git('merge-base', '--is-ancestor', CHECKOUT_BASE, 'HEAD')
    pins = inputs(qualified) if qualified is not None else inputs()
    plan = {'schema': 1, 'mode': 'live', 'head': git('rev-parse', 'HEAD'), 'source': sources(), 'host': host(),
            'device': e.DEVICE, 'gpu': e.GPU, 'grant': e.GRANT, 'limits': e.limits(workload, e.VERIFY_FIRST), 'vram_policy': e.VRAM_POLICY, 'environment': ENV, 'inputs': pins,
            'command': e.command(pins), 'ram_command': e.ram_command(pins), 'cuda_nodes': cuda_nodes()}
    plan['workload'] = workload
    plan['cpu_closure'] = 1
    plan['admission'] = e.VERIFY_FIRST
    plan['historical'] = e.diagnostic_input(CAMPAIGN / '002', warm_chain=True)
    if qualified is not None:
        plan.update(qualified_engine=qualified, prerequisite_receipts=ce.prerequisites(CAMPAIGN))
    e.validate_plan(plan)
    return plan


def direct_hash(path, size, deadline, check):
    # The 56 GB of pins must not fill the 44 GiB experiment cgroup with newly charged file cache.
    sha = hashlib.sha256()
    align = os.sysconf('SC_PAGE_SIZE')
    bulk = size - size % align
    fd = os.open(path, os.O_RDONLY | os.O_DIRECT)
    try:
        with mmap.mmap(-1, e.MIB) as buffer:
            with memoryview(buffer) as data:
                for offset in range(0, bulk, len(data)):
                    check()
                    e.need(time.monotonic() < deadline, 'pin verification deadline')
                    want = min(len(data), bulk - offset)
                    got = os.preadv(fd, [data[:want]], offset)
                    e.need(got == want, 'short direct read while verifying pin')
                    sha.update(data[:got])
    finally:
        os.close(fd)
    with open(path, 'rb', buffering=0) as stream:
        stream.seek(bulk)
        tail = stream.read(align)
    e.need(len(tail) == size - bulk, 'pin size changed')
    sha.update(tail)
    return sha.hexdigest()


def verify_pins(job):
    plan, check = job.plan, job.check
    deadline = time.monotonic() + e.HASH_TIME
    pins = plan['inputs']
    e.need(pins == plan_inputs(plan), 'input inode/size/time changed since freeze')
    for role, item in pins.items():
        path = item['path']
        check()
        actual = (direct_hash(path, item['size'], deadline, check) if role in ('model', 'ngram')
                  else e.sha_file(path, deadline))
        e.need(actual == item['sha256'], f'content pin mismatch: {role}')
    allowed = {p['path'] for role, p in pins.items() if role not in ('model', 'ngram')}
    for role in ('engine', 'adapter', 'ram'):
        result = job.pin_dependencies(pins[role]['path'])
        for line in result.splitlines():
            line = line.strip()
            if line.startswith('linux-vdso.so.1 '):
                continue
            resolved = line.split(' => ')[-1].split(' (0x')[0]
            e.need(resolved.startswith('/') and str(Path(resolved).resolve(strict=True)) in allowed,
                   f'unpinned loaded dependency: {line}')
    e.need(pins == plan_inputs(plan), 'input identity changed during verification')


def plan_inputs(plan):
    return inputs(plan['qualified_engine']) if plan.get('workload') == ce.WORKLOAD else inputs()


def pmon_used(index, output):
    clients = []
    seen = False
    for line in output.splitlines():
        if line.startswith('#') or not line.strip():
            continue
        seen = True
        fields = line.split()
        e.need(len(fields) >= 10 and int(fields[0]) == index, 'malformed GPU client sample')
        if fields[1] == '-':
            e.need(not clients and all(v == '-' for v in fields[1:]), 'mixed empty GPU client row')
            continue
        pid, kind, *activity = fields[1:9]
        e.need(all(v == '-' or v.isdecimal() for v in activity), 'invalid GPU client utilization')
        clients.append({'pid': int(pid), 'type': kind, 'activity': [None if v == '-' else int(v) for v in activity]})
    e.need(seen, 'missing GPU client telemetry')
    return clients


def watchdog_ready():
    addr = os.environ.get('NOTIFY_SOCKET')
    e.need(addr, 'systemd watchdog socket missing')
    if addr[0] == '@':
        addr = '\0' + addr[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.settimeout(.1)
        sock.sendto(b'WATCHDOG=1', addr)


def device_memory():
    query = ('index,uuid,name,compute_cap,memory.total,driver_version,memory.used,utilization.gpu,'
             'utilization.memory,utilization.encoder,utilization.decoder,utilization.jpeg,utilization.ofa')
    values = command(['/usr/bin/nvidia-smi', '-i', e.GPU, '--query-gpu=' + query,
                      '--format=csv,noheader,nounits'], timeout=.55, env=ENV).split(', ')
    index, uuid, name, cap, total, driver, used, *activity = values
    return index, {'uuid': uuid, 'identity': [name, cap, total, driver], 'used_bytes': int(used)*e.MIB,
                   'observed_ns': time.monotonic_ns()}, activity


def device_details(index, measured, activity):
    output = command(['/usr/bin/nvidia-smi', 'pmon', '-i', index, '-c', '1', '-s', 'um'], timeout=.55, env=ENV)
    traffic = command(['/usr/bin/nvidia-smi', 'dmon', '-i', index, '-c', '1', '-s', 't'], timeout=.55, env=ENV)
    row, = [line.split() for line in traffic.splitlines() if line.strip() and not line.startswith('#')]
    e.need(len(row) == 3 and row[0] == index, 'malformed device PCIe traffic sample')
    return {**measured, 'activity': list(map(int, activity)), 'pcie_mb_s': list(map(int, row[1:])),
            'clients': pmon_used(int(index), output)}


def pidexe(pid):
    return {**identity(pid), 'exe': os.readlink(f'/proc/{pid}/exe')}


def safe_signal(proc, sig):
    with suppress(ProcessLookupError, FileNotFoundError):
        fd = os.pidfd_open(proc['pid'])
        try:
            if select.select([fd], [], [], 0)[0]:
                return False
            current, state = _identity(proc['pid'])
            e.need(current['start_ticks'] == proc['start_ticks'] and current['ppid'] == proc['ppid'],
                   'refusing signal to mismatched process')
            if state == 'Z':
                return False
            signal.pidfd_send_signal(fd, sig)
            return True
        finally:
            os.close(fd)
    return False


def sandbox_exec(argv, check=lambda: None, *, writable_nodes=None, cpu_only=False):
    """The trusted adapter and ram.c can write inherited logs/pipes, not create scratch files."""
    # x86_64 Landlock ABI >= 3, including truncate; verify before any heavy command.
    e.need(os.uname().machine == 'x86_64', 'Landlock syscall ABI unverified')
    libc = ctypes.CDLL(None, use_errno=True)
    e.need(libc.syscall(444, 0, 0, 1) >= 3, 'Landlock ABI with truncate protection unavailable')
    bits = sum(1 << bit for bit in (1, 4, 5, *range(6, 13), 13, 14))
    attr = ctypes.c_uint64(bits)
    fd = libc.syscall(444, ctypes.byref(attr), ctypes.sizeof(attr), 0)
    e.need(fd >= 0, f'Landlock create failed: {ctypes.get_errno()}')
    try:
        for path, expected in (writable_nodes or {}).items():
            with char_node(path, expected) as (node, _):
                # WRITE_FILE only; IOCTL_DEV is not handled by this ruleset.
                # Linux's packed __u64 + __s32 ABI, without ctypes layout inference.
                rule = struct.pack('=Qi', 1 << 1, node)
                e.need(libc.syscall(445, fd, 1, ctypes.c_char_p(rule), 0) == 0,
                       f'Landlock exact device rule failed for {path}: {ctypes.get_errno()}')
        e.need(libc.prctl(38, 1, 0, 0, 0) == 0 and libc.syscall(446, fd, 0) == 0,
               f'Landlock write restriction failed: {ctypes.get_errno()}')
    finally:
        os.close(fd)
    resource.setrlimit(resource.RLIMIT_FSIZE, (e.FILE_BYTES, e.FILE_BYTES))
    check()
    os.execve(argv[0], argv, dict(ENV, CUDA_VISIBLE_DEVICES='') if cpu_only else ENV)


class Stop(ValueError):
    pass


class Job:
    def __init__(self, path, plan, trace, start):
        self.path, self.plan, self.trace, self.start = path, plan, trace, start
        self.group = _cgroup(os.getpid())
        e.need(self.group.name == unit(path) and self.group != Path('/sys/fs/cgroup'), 'not in its delegated service')
        self.lock = threading.RLock()
        self.phase = None
        self.phase_started = start
        self.quiet_span = None
        self.quiet_admitted = False
        self.pair = None
        self.proc = None
        self.incomplete = False
        self.measurement_error = None
        self.stop_event = threading.Event()
        self.error, self.sample, self.last_sample = None, None, None
        self.boottime_delta = time.clock_gettime_ns(time.CLOCK_BOOTTIME) - time.monotonic_ns()
        self.boot = threading.Thread(target=self.monitor, daemon=True)
        self.targets = []
        self.log = None
        self.log_offset = 0
        self.server_payload = self.cleaned_payload = None
        self.cleanup_ns = None
        self.cleaned_pids = []

    def emit(self, event, **fields):
        with self.lock:
            return self.trace.emit(event, phase=self.phase, **fields)

    def stage(self, name):
        with self.lock:
            self.check(ignore_stop=name in ('closing', 'finish'))
            self.phase = name
            self.sample = None
            self.phase_started = self.emit('phase')
            return self.phase_started

    def get_sample(self, device, began):
        # During warmup/window/reply the exact pair must stay present and in this unit.
        pair, phase, proc = self.pair, self.phase, self.proc
        processes = []
        owned = []
        if pair and phase in ('cache-preflight', 'warmup', 'window', 'first-reply', 'diagnostic'):
            for target in pair.values():
                e.need(pidexe(target['pid']) == target and _cgroup(target['pid']) == self.group,
                       'adapter/engine identity or scope changed')
                base = {k: v for k, v in target.items() if k != 'exe'}
                item = _usage(base)
                item['identity'] = target
                processes.append(item)
                owned.append(target['pid'])
        else:
            # Descendants may remain after the direct child has exited.
            if proc is not None:
                proc.poll()
            for pid in self.scope_pids():
                with suppress(ProcessLookupError, FileNotFoundError):
                    ident, state = _identity(pid)
                    if state == 'Z':
                        continue
                    try:
                        item = _usage(ident)
                    except (RunFailed, OSError):
                        now, state = _identity(pid)
                        if now != ident or state != 'Z':
                            raise
                        continue
                    processes.append(item)
                    owned.append(pid)
        retired = []
        if phase in e.CLEANUP_PHASES:
            clients = {client['pid'] for client in device['clients']}
            for target in self.targets:
                pid = target['pid']
                if pid in clients and pid not in owned:
                    with suppress(ProcessLookupError, FileNotFoundError):
                        current, state = _identity(pid)
                        if state == 'Z' and all(current[k] == target[k] for k in current):
                            retired.append(target)
        group = _group_usage(self.group)
        group['controls'] = {name: int((self.group / name).read_text())
                             for name in ('memory.max', 'memory.swap.max', 'pids.max')}
        group['anon_bytes'] = int(dict(line.split() for line in
                                       (self.group / 'memory.stat').read_text().splitlines())['anon'])
        meminfo = _fields(Path('/proc/meminfo'))
        sample = dict(begin_ns=began, device=device, **_headroom(self.path), processes=processes,
                      group=group, owned=sorted(set(owned)), retired_clients=retired, host_swap_bytes=_kb(meminfo, 'SwapTotal')
                      - _kb(meminfo, 'SwapFree'))
        sample['end_ns'] = time.monotonic_ns()
        sample['boottime_delta_ns'] = time.clock_gettime_ns(time.CLOCK_BOOTTIME) - time.monotonic_ns()
        return phase, sample

    def monitor(self):
        while not self.stop_event.is_set():
            began = time.monotonic_ns()
            with self.lock:
                sample = measured = None
                try:
                    # Read VRAM first, so later telemetry or freshness failures cannot hide a breach.
                    host_only = self.phase in e.CPU_CLOSURE_PHASES
                    if host_only:
                        phase, sample = self.get_sample(None, began)
                    else:
                        index, measured, activity = device_memory()
                        if failure := e.vram_trip(measured):
                            if self.server_payload is None or self.phase in ('abort', 'closing', 'finish'):
                                raise Stop(failure)
                            self.measurement_error = failure
                            phase = self.phase
                            self.abort_payload()
                            self.emit('measurement-guard', reason=failure, observed_phase=phase, device=measured)
                            if self.incomplete:
                                raise Stop(failure)
                            continue
                        phase, sample = self.get_sample(device_details(index, measured, activity), began)
                    observed = e.observation_ns(sample)
                    if not e.fresh_observation(self.last_sample or self.start, observed, time.monotonic_ns()):
                        raise Stop('telemetry-gap')
                    if abs(sample['boottime_delta_ns'] - self.boottime_delta) >= .1*e.NS:
                        raise Stop('host-suspended')
                    verify_first = self.plan.get('admission') == e.VERIFY_FIRST
                    phase_limits = self.plan.get('limits', {}).get('PHASE_SECONDS', e.PHASE_SECONDS)
                    if time.monotonic_ns() - self.phase_started > phase_limits[phase]*e.NS:
                        raise Stop('contended' if verify_first and phase == 'quiet' else 'phase-stall')
                    quiet = phase in ('quiet', 'verify')
                    retired = () if host_only else e.retired_gpu(sample, phase, self.targets)
                    post = not host_only and e.post_measurement(phase, sample)
                    activity = e.gpu_activity(sample, sample['owned'], quiet=quiet, retired=retired) if post else None
                    failure = (e.host_guard(sample) if host_only else
                               e.guard(sample, sample['owned'], quiet=quiet, retired=retired, cpu_closure=post))
                    if verify_first and phase in ('verify', 'quiet'):
                        e.need(self.proc is None and self.server_payload is None and not self.scope_pids(),
                               'payload present before admission')
                        failure, activity = e.pre_admission_guard(sample)
                        if activity:
                            sample['pre_admission_activity'] = activity
                        if phase == 'quiet':
                            self.quiet_span = e.quiet_span(self.quiet_span, sample)
                    if failure in e.ACTIVITY_STOPS and self.server_payload is not None:
                        # Stop the experiment before recording the event, then continue guarded CPU cleanup.
                        self.measurement_error = self.measurement_error or failure
                        self.abort_payload()
                        self.emit('measurement-guard', reason=failure, observed_phase=phase, sample=sample)
                        if self.incomplete:
                            raise Stop(failure)
                        continue
                    if failure:
                        raise Stop(failure)
                    if post and activity:
                        sample['post_gpu_activity'] = activity
                    if (self.path / 'stop').exists() and phase not in ('abort', 'closing', 'finish'):
                        self.abort_payload()
                        if self.incomplete:
                            raise Stop('stopped')
                        continue
                    self.emit('sample', sample=sample)
                    if not e.fresh_observation(self.last_sample or self.start, observed, time.monotonic_ns()):
                        raise Stop('telemetry-gap')
                    if not self.incomplete:
                        watchdog_ready()
                    self.last_sample = observed
                    self.sample = sample
                except Exception as error:
                    self.trip(error, sample, measured)
                    break
            self.stop_event.wait(max(0, e.INTERVAL - (time.monotonic_ns() - began)/e.NS))

        if self.error and self.phase not in e.CPU_CLOSURE_PHASES:
            self.observe_trip_teardown()

    def scope_pids(self):
        e.need(not any(entry.is_dir() for entry in self.group.iterdir()), 'unexpected nested attempt cgroup')
        return [int(pid) for pid in (self.group / 'cgroup.procs').read_text().split() if int(pid) != os.getpid()]

    def pin_dependencies(self, path):
        # Only the bounded loader probe shares the sampling lock, never content hashing.
        with self.lock:
            self.check()
            e.need(self.phase == 'verify' and self.proc is None and not self.scope_pids(),
                   'unexpected payload before dependency verification')
            result = command(['/usr/bin/ldd', path], timeout=1, env={**ENV, 'CUDA_VISIBLE_DEVICES': ''})
            e.need(not self.scope_pids(), 'unexpected payload after dependency verification')
            self.check()
            return result

    def observe_trip_teardown(self):
        deadline = time.monotonic_ns() + e.CLEAN*e.NS
        known = {p['pid'] for p in self.targets}
        previous = self.last_sample or self.start
        while time.monotonic_ns() < deadline:
            began = time.monotonic()
            measured = None
            try:
                index, measured, activity = device_memory()
                details = device_details(index, measured, activity)
                if self.proc is not None:
                    self.proc.poll()
                scope = self.scope_pids()
                clients = sorted(known.intersection(p['pid'] for p in details['clients']))
                fresh = e.fresh_observation(previous, measured['observed_ns'], time.monotonic_ns())
                complete = (time.monotonic_ns() < deadline and fresh and not scope and not clients
                            and not e.vram_trip(measured))
                self.emit('trip-teardown', device=details, scope_pids=scope, device_owned=clients, complete=complete)
                if complete:
                    return
                if not self.incomplete:
                    watchdog_ready()  # leave failed signaling to the systemd scope backstop
            except Exception as error:
                self.emit('trip-teardown', device=measured, complete=False, detail=str(error))
            if measured is not None:
                previous = measured['observed_ns']
            time.sleep(max(0, e.INTERVAL - (time.monotonic() - began)))
        self.emit('trip-teardown-incomplete')

    def trip(self, error, sample=None, measured=None):
        with self.lock:
            if self.error:
                return
            self.error = str(error) if isinstance(error, Stop) else 'telemetry-missing'
            self.sample = None
            errors = self.emergency_kill()  # never depend on evidence I/O to stop the payload
            self.emit('guard-error', reason=self.error, detail=str(error), sample=sample, device=measured)
            self.record_signal_errors(errors)

    def emergency_kill(self):
        errors = []
        for target in reversed(self.targets):
            try:
                safe_signal(target, signal.SIGKILL)
            except (OSError, ValueError, RuntimeError) as error:
                errors.append({'pid': target['pid'], 'detail': str(error)})
        if self.proc is not None:
            try:
                if self.proc.poll() is None:
                    self.proc.kill()  # direct child, not reaped
            except (OSError, ValueError, RuntimeError) as error:
                errors.append({'pid': self.proc.pid, 'detail': str(error)})
        self.incomplete |= bool(errors)
        return errors

    def record_signal_errors(self, errors):
        for error in errors:
            self.emit('signal-error', **error)

    def abort_payload(self):
        with self.lock:
            changed = self.phase != 'abort'
            if changed:
                self.phase = 'abort'
                self.sample = None
                self.phase_started = time.monotonic_ns()
            errors = self.emergency_kill()
            if changed:
                self.emit('phase')
            self.record_signal_errors(errors)

    def check(self, ignore_stop=False):
        if self.error:
            raise Stop(self.error)
        if self.measurement_error and not ignore_stop:
            raise Stop(self.measurement_error)
        if self.last_sample and time.monotonic_ns() - self.last_sample > e.GAP * e.NS:
            raise Stop('telemetry-gap')
        if not ignore_stop and (self.path / 'stop').exists():
            raise Stop('stopped')

    def witness(self, since, *, timeout=e.GAP, ignore_stop=False):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.lock:
                self.check(ignore_stop=ignore_stop)
                if self.sample and self.sample['begin_ns'] > since:
                    return self.sample
            time.sleep(.025)
        raise Stop('missing-witness')

    def launch(self, role, output):
        with self.lock:
            closing = self.phase == 'closing' and role == 'ram_command'
            e.need(not closing or (not self.incomplete and self.cleanup_ns is not None
                                   and self.cleaned_payload == self.server_payload),
                   'closing check without verified cleanup')
            self.check(ignore_stop=closing)
            e.need(self.sample, 'no usable launch-phase witness')
            if self.plan.get('admission') == e.VERIFY_FIRST and not closing:
                expected_role = {'opening': 'ram_command', 'launch': 'command', 'restart': 'command'}
                e.need(self.quiet_admitted and expected_role.get(self.phase) == role and not self.scope_pids()
                       and not self.sample['owned'] and not e.guard(self.sample, [], quiet=True),
                       'payload lacks fresh empty quiet admission')
            elif role == 'command':
                e.need(not e.gpu_activity(self.sample, self.sample['owned'], quiet=True), 'server launch lacks quiet admission')
            if closing:
                e.need(not self.scope_pids() and not self.sample['owned'] and not self.sample.get('retired_clients')
                       and self.sample['device'] is None,
                       'closing scope or device ownership not empty')
            if role == 'command':
                check_port()
            witness = self.sample['begin_ns']
            offset = self.trace.size
            stamp = self.emit('payload', role=role, witness_ns=witness,
                              cleanup_ns=self.cleanup_ns if closing else None,
                              scope_pids=[] if self.plan.get('admission') == e.VERIFY_FIRST and not closing else None,
                              port_checked=e.PORT if role == 'command' else None)
            self.check(ignore_stop=closing)
            e.need(self.sample and self.sample['begin_ns'] == witness and time.monotonic_ns() - witness < e.GAP*e.NS,
                   'no usable launch-phase witness')
            if closing:
                e.need(not self.scope_pids() and e.selected_witness_fresh(self.sample, time.monotonic_ns()),
                       'closing scope or selected witness changed during publication')
            if self.plan.get('admission') == e.VERIFY_FIRST and not closing:
                e.need(not self.scope_pids(), 'payload scope changed during publication')
            if role == 'command':
                self.server_payload = stamp
            self.proc = sp.Popen([*PYTHON, '_exec', str(self.path), str(offset), self.trace.tail],
                                 stdin=sp.DEVNULL, stdout=output, stderr=sp.STDOUT, env=ENV)
            return self.proc

    def ram(self):
        e.need(self.plan['inputs'] == plan_inputs(self.plan), 'file identity changed before RAM check')
        cmd = self.plan['ram_command']
        proc = self.launch('ram_command', sp.PIPE)
        try:
            out, _ = proc.communicate(timeout=e.RAM_TIME)
            out = out.decode('utf-8', 'replace')
        except sp.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate(timeout=e.CLEAN)
            self.emit('ram', command=cmd, output=out.decode('utf-8', 'replace'), returncode=proc.returncode,
                      incomplete=True)
            raise Stop('ram-timeout') from None
        finally:
            if proc.poll() is not None:
                with self.lock:
                    self.proc = None
        self.emit('ram', command=cmd, output=out, returncode=proc.returncode)
        if not e.integrity(out, proc.returncode):
            raise Stop('integrity')
        self.check(ignore_stop=self.phase == 'closing')

    def http(self, path, body, mode, *, timeout=e.REQUEST):
        started = time.monotonic_ns()
        lines, data, disconnect, status = [], None, None, None
        with bounded_connection(e.PORT, timeout) as conn:
            conn.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body),
                         {'Content-Type': 'application/json'})
            with conn.getresponse() as res:
                status = res.status
                if mode != 'prepare' and body is not None and body.get('stream') and status == 200:
                    e.need(res.getheader('Content-Type', '').startswith('text/event-stream'), 'SSE content type missing')
                    size = 0
                    while raw := res.readline(2*e.MIB):
                        self.check()
                        size += len(raw)
                        e.need(size < 2*e.MIB and raw.endswith(b'\n'), 'oversize or truncated SSE')
                        lines.append((time.monotonic_ns(), raw.decode()))
                        if raw.startswith(b'data: {') and w.stop_point(mode, json.loads(raw[6:])):
                            disconnect = time.monotonic_ns()
                            # Closing a partially read HTTPResponse is not sufficient with a kept-alive connection.
                            if conn.sock is not None:
                                conn.sock.shutdown(socket.SHUT_RDWR)
                            break
                else:
                    raw = res.read(2*e.MIB)
                    e.need(len(raw) < 2*e.MIB, 'oversize HTTP response')
                    data = json.loads(raw)
        return {'http_start_ns': started, 'http_end_ns': time.monotonic_ns(), 'status': status,
                'lines': lines, 'response': data, 'disconnect_ns': disconnect}

    def connect(self, log_name):
        e.need(self.plan['inputs'] == plan_inputs(self.plan), 'file identity changed before server launch')
        self.log = self.path / log_name
        with self.log.open('xb') as log:
            proc = self.launch('command', log)
        self.log_offset = 0
        deadline = time.monotonic() + e.STARTUP
        while time.monotonic() < deadline:
            self.check()
            if proc.poll() is not None:
                if self.phase == 'restart' and self.plan.get('workload') == ce.WORKLOAD:
                    raise Stop('restart-process-exit')
                raise ValueError('adapter exited before HTTP readiness')
            children = Path(f'/proc/{proc.pid}/task/{proc.pid}/children').read_text().split()
            if len(children) == 1:
                pair = {'adapter': pidexe(proc.pid), 'engine': pidexe(int(children[0]))}
                with self.lock:
                    self.targets = list(pair.values())
                if listen_owned(proc.pid):
                    try:
                        health = self.http('/health', None, 'prepare', timeout=1)
                    except (OSError, ValueError):
                        time.sleep(.1)
                        continue
                    if health['status'] == 200 and health['response']['status'] == 'ok':
                        props = self.http('/props', None, 'prepare', timeout=2)
                        e.need(props['status'] == 200 and w.CONTEXT == props['response']['default_generation_settings']['n_ctx']
                               and hashlib.sha256(props['response']['chat_template'].encode()).hexdigest()
                               == w.TEMPLATE, 'wrong serving properties')
                        for role, ident in pair.items():
                            e.need(ident['exe'] == self.plan['inputs'][role]['path'] and _cgroup(ident['pid']) == self.group,
                                   'live pair does not match pin or scope')
                        verify_mappings(pair, self.plan['inputs'])
                        with self.log.open('rb') as raw:
                            startup_bytes = raw.read(2*e.MIB)
                        e.need(len(startup_bytes) < 2*e.MIB and startup_bytes.endswith(b'\n'), 'incomplete startup log')
                        startup = startup_bytes.decode('utf-8', 'replace')
                        w.no_native(startup)
                        e.placement(startup)
                        self.log_offset = len(startup_bytes)
                        with self.lock:
                            self.pair = pair
                            self.emit('ready', pair=pair, command=self.plan['command'], props=props['response'],
                                      startup=startup, startup_bytes=self.log_offset)
                        return
            else:
                e.need(not children, 'unexpected extra engine children')
            time.sleep(.1)
        raise Stop('startup-timeout')

    def workload(self, generator):
        spec, body = next(generator)
        while True:
            self.check()
            pair = self.pair
            e.need({role: pidexe(ident['pid']) for role, ident in pair.items()} == pair
                   and listen_owned(pair['adapter']['pid']), 'request endpoint lost its owned pair')
            offset = self.log_offset
            self.emit('request', pair=pair, spec=spec)
            try:
                result = self.http(spec['path'], body, spec['mode'], timeout=w.deadline(spec['mode']))
            except Exception as error:
                self.emit('http-error', spec=spec, detail=str(error))
                if self.phase == 'cache-preflight' and isinstance(error, ValueError) and not isinstance(error, Stop):
                    raise ce.PreflightMismatch(str(error)) from error
                raise
            no_dispatch = spec['mode'] in ('prepare', 'refusal')
            deadline = time.monotonic() + (.1 if no_dispatch else e.CLEAN)
            while True:
                self.check()
                with self.log.open('rb') as raw:
                    raw.seek(offset)
                    data = raw.read(2*e.MIB)
                e.need(len(data) < 2*e.MIB, 'unbounded per-turn adapter log')
                complete = data.rsplit(b'\n', 1)[0] + b'\n' if b'\n' in data else b''
                log = complete.decode('utf-8', 'replace')
                if w.native(log) or (no_dispatch and w.dispatch(log)) or time.monotonic() >= deadline:
                    break
                time.sleep(.025)
            self.log_offset += len(complete)
            result.update(native=log, native_observed_ns=time.monotonic_ns(), log_byte_range=[offset, self.log_offset])
            e.need({role: pidexe(ident['pid']) for role, ident in pair.items()} == pair, 'live pair changed during turn')
            self.emit('result', pair=pair, spec=spec, raw=result)
            try:
                spec, body = generator.send(result)
            except StopIteration as end:
                return end.value

    def cleanup(self, baseline, *, fault=False, abort=False):
        begin = time.monotonic_ns()
        pair, proc = self.pair, self.proc
        known = [p['pid'] for p in self.targets]
        if fault:
            self.witness(begin)
            with self.lock:
                self.check()
                e.need(self.sample and pair and safe_signal(pair['engine'], signal.SIGKILL),
                       'could not inject owned engine failure')
                self.emit('fault', signal='SIGKILL', target=pair['engine'])
        if self.incomplete:
            raise Stop('unclean-teardown')
        if proc is not None and proc.poll() is None:
            if abort:
                self.record_signal_errors(self.emergency_kill())
            else:
                proc.terminate()
            try:
                proc.wait(timeout=e.CLEAN/2)
            except sp.TimeoutExpired:
                self.record_signal_errors(self.emergency_kill())
                proc.wait(timeout=e.CLEAN/4)
                if not abort:
                    raise Stop('unclean-teardown') from None
        e.need(proc is None or abort or fault or proc.returncode == 0, 'adapter did not exit cleanly')
        with self.lock:
            self.proc = None
            self.pair = None
        if self.incomplete:
            raise Stop('unclean-teardown')
        deadline = begin + e.CLEAN * e.NS
        while time.monotonic_ns() < deadline:
            with self.lock:
                left = self.scope_pids()
            if not left:
                # A monitor's short nvidia-smi helpers may share the cgroup; see a new full sample as well.
                sample = self.witness(time.monotonic_ns(), ignore_stop=True)
                owned_gpu = [p['pid'] for p in sample['device']['clients'] if p['pid'] in known]
                if (not owned_gpu and not sample['owned'] and not e.guard(sample, [], cpu_closure=True)
                        and e.match_baseline(baseline, sample)):
                    if not abort and self.server_payload is not None:
                        e.check_log_tail(self.log, self.log_offset)
                    with self.lock:
                        self.check(ignore_stop=True)
                        left = self.scope_pids()
                        now = time.monotonic_ns()
                        if not left and not self.incomplete and now < deadline and e.selected_witness_fresh(sample, now):
                            stamp = self.emit('cleanup', owned_left=left, device_owned_left=owned_gpu, known=known,
                                server_payload=self.server_payload, returncode=proc.returncode if proc is not None else None,
                                sample=sample, seconds=(now - begin)/e.NS)
                            e.need(e.selected_witness_fresh(sample, stamp)
                                   and e.selected_witness_fresh(sample, time.monotonic_ns()),
                                   'cleanup GPU witness expired during publication')
                            self.cleanup_ns = stamp
                            self.cleaned_payload = self.server_payload
                            self.cleaned_pids = known
                            self.targets = []
                            return
            time.sleep(.025)
        self.incomplete = True
        raise Stop('unclean-teardown')


def check_port():
    # Readiness separately verifies the listening socket belongs to the new adapter.
    with socket.socket() as test:
        test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        test.bind(('127.0.0.1', e.PORT))


def listen_owned(pid):
    address = f'0100007F:{e.PORT:04X}'
    lines = [line.split() for line in Path('/proc/net/tcp').read_text().splitlines()[1:]]
    inodes = [line[9] for line in lines if line[1] == address and line[3] == '0A']
    if len(inodes) != 1:
        return False
    for entry in Path(f'/proc/{pid}/fd').iterdir():
        with suppress(FileNotFoundError):
            if os.readlink(entry) == f'socket:[{inodes[0]}]':
                return True
    return False


def verify_mappings(pair, pins):
    allowed = {p['path'] for p in pins.values()}
    mapped = set()
    for proc in pair.values():
        for line in Path(f'/proc/{proc["pid"]}/maps').read_text().splitlines():
            parts = line.split(maxsplit=5)
            if 'x' in parts[1] and len(parts) == 6 and parts[-1].startswith('/'):
                e.need(str(Path(parts[-1]).resolve(strict=True)) in allowed, f'unpinned mapped executable: {parts[-1]}')
            if len(parts) == 6 and parts[-1].startswith('/'):
                mapped.add(parts[-1])
    e.need(all(pins[role]['path'] in mapped for role in ('engine', 'adapter', 'model', 'ngram')),
           'pair did not map pinned model/table and executables')


def run_job(job):
    baseline = None
    checkpoints = []
    opening = False
    reason = None
    clean = False
    try:
        verify_first = job.plan.get('admission') == e.VERIFY_FIRST
        start = job.stage('verify' if verify_first else 'quiet')
        job.boot.start()
        if verify_first:
            job.witness(start)
            verify_pins(job)
            job.emit('pins', inputs=job.plan['inputs'])
            start = job.stage('quiet')
            while True:
                last = job.witness(start)
                with job.lock:
                    job.check()
                    current = job.sample
                    now = time.monotonic_ns()
                    if (current is not None and job.quiet_span is not None
                            and e.observation_ns(current) - job.quiet_span[0] >= e.QUIET*e.NS
                            and e.selected_witness_fresh(current, now)
                            and now - job.phase_started <= e.ADMISSION_WAIT*e.NS):
                        baseline = current
                        job.emit('baseline', sample=baseline)
                        opening_phase = job.stage('opening')
                        job.quiet_admitted = True
                        break
                start = last['begin_ns']
        else:
            baseline = legacy_admission(job, start)
            opening_phase = job.stage('opening')
        job.witness(opening_phase)
        job.ram()
        opening = True
        job.witness(job.stage('launch'))
        job.connect('soak.log')
        if job.plan.get('workload') == 'diagnostic-002':
            job.stage('diagnostic')
            job.workload(w.diagnostic(job.plan['historical']))
            job.stage('diagnostic-cleanup')
            job.cleanup(baseline)
        else:
            run_endurance(job, baseline, checkpoints)
        clean = True
    except Exception as error:
        reason = (str(error) if isinstance(error, Stop) else
                  'stopped' if (job.path / 'stop').exists() else 'workload-or-admission')
        with job.lock:
            observed_phase = job.phase
            refused = observed_phase in ('quiet', 'verify') and not opening and job.proc is None
            if not job.error and not refused:
                job.abort_payload()
            detail = str(error.__cause__) if reason == ce.PREFLIGHT_MISMATCH else str(error)
            job.emit('failure', reason=reason, detail=detail, observed_phase=observed_phase)
        if refused:
            with job.lock:
                clean = not job.incomplete and not job.scope_pids() if verify_first else True
        elif not job.error and not job.incomplete and baseline is not None:
            try:
                job.cleanup(baseline, abort=True)
                clean = not job.incomplete
            except Exception as cleanup_error:
                job.emit('failure', reason='cleanup-unconfirmed', detail=str(cleanup_error))
    finally:
        reason, clean = finish_job(job, baseline, opening, reason, clean)
    return reason, clean


def legacy_admission(job, start):
    first = job.witness(start)
    last = first
    low = high = first['device']['used_bytes']
    while last['begin_ns'] - first['begin_ns'] < e.QUIET*e.NS:
        last = job.witness(last['begin_ns'])
        used = last['device']['used_bytes']
        low, high = min(low, used), max(high, used)
        if high - low > e.DEVICE_BASELINE:
            raise Stop('contended')
    baseline = last
    job.emit('baseline', sample=baseline)
    job.stage('verify')
    verify_pins(job)
    job.emit('pins', inputs=job.plan['inputs'])
    return baseline


def run_endurance(job, baseline, checkpoints):
    corrected = job.plan.get('workload') == ce.WORKLOAD
    if corrected:
        entered = job.stage('cache-preflight')
        try:
            job.workload(ce.challenge(job.plan['historical']))
        except ce.PreflightMismatch as error:
            raise Stop(ce.PREFLIGHT_MISMATCH) from error
        job.witness(entered)
    job.stage('warmup')
    warmup = time.monotonic_ns()
    job.workload(w.cycle(0, graded=True, representative=corrected))
    e.need(time.monotonic_ns() - warmup <= e.CYCLE_LIMIT*e.NS, 'warmup limit')
    job.stage('window')
    cadence = job.plan['limits']['CADENCE']
    boundary = job.emit('window-start')
    n = 0
    while True:
        n += 1
        began = job.emit('cycle-start', cycle=n, pair=job.pair)
        occupancy = job.workload(w.cycle(n, graded=True, representative=corrected))
        idle = time.monotonic_ns()
        sample = job.witness(max(idle, began + cadence*e.NS), timeout=cadence+e.GAP)
        e.need(time.monotonic_ns() - began <= e.CYCLE_LIMIT*e.NS, 'cycle timeout')
        checkpoints.append((occupancy, sample))
        e.window_growth(checkpoints)
        end = job.emit('cycle-end', cycle=n, pair=job.pair, occupancy=occupancy, idle_since_ns=idle, sample=sample)
        if end - boundary >= e.WINDOW*e.NS and n >= e.CYCLES:
            break
    job.witness(end)
    job.emit('window-seal', cycles=n, pair=job.pair, boundary_ns=boundary)
    job.stage('fault')
    job.cleanup(baseline, fault=True)
    job.witness(job.stage('restart'))
    job.connect('restart.log')
    job.stage('first-reply')
    job.workload(w.first_reply(graded=True))
    job.stage('restart-cleanup')
    job.cleanup(baseline)


def finish_job(job, baseline, opening, reason, clean):
    if opening and clean:
        try:
            job.witness(job.stage('closing'), ignore_stop=True)
            job.ram()
        except Exception as error:
            clean = False
            reason = 'closing-integrity'
            job.emit('failure', reason=reason, detail=str(error))
    if clean and not job.error and (opening or job.plan.get('admission') != e.VERIFY_FIRST):
        try:
            sample = job.witness(job.stage('finish'), ignore_stop=True)
            with job.lock:
                job.check(ignore_stop=True)
                scope = job.scope_pids()
                e.need(baseline is not None and not scope and not sample['owned'] and sample['device'] is None
                       and not e.host_guard(sample), 'final host teardown witness missing or unsafe')
                job.emit('device-final', sample_ns=sample['begin_ns'], scope_pids=scope)
        except Exception as error:
            clean = False
            reason = job.error or 'final-teardown-unconfirmed'
            job.emit('failure', reason=reason, detail=str(error))
    job.stop_event.set()
    if job.boot.ident is not None:
        job.boot.join(e.CLEAN + e.GAP if job.error else e.GAP)
    reason = job.error or reason or job.measurement_error
    if job.error and opening:
        clean = False
    e.need(not job.boot.is_alive(), 'monitor did not stop; reservation remains charged')
    return reason, clean


def unit(directory):
    return e.UNIT_PREFIX + directory.name + '.service'


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    e.sync_dir(path.parent)
    st = path.lstat()
    e.need(path == path.resolve() and st.st_uid == os.getuid() and st.st_mode & 0o777 == 0o700
           and path.is_dir() and not path.is_relative_to(ROOT), 'use a private directory outside the checkout')
    return path


def footprint(root):
    dirs = []
    allocated = 0
    for item in root.iterdir():
        if item.name == 'lock' and item.is_file() and not item.is_symlink():
            continue
        e.need(item.is_dir() and not item.is_symlink() and item.name.isdecimal(), 'foreign file in campaign directory')
        used = item.stat().st_blocks * 512
        for record in item.iterdir():
            st = record.lstat()
            allowed = ce.PINNED['009'][1] if item.name == '009' else e.FILES
            e.need(record.name in allowed and record.is_file() and not record.is_symlink()
                   and st.st_nlink == 1 and st.st_size <= e.FILE_BYTES, 'unexpected retained evidence file')
            used += max(st.st_size, st.st_blocks * 512)
        e.need(used <= e.SLOT_BYTES, 'attempt allocation exceeds its bound')
        allocated += used
        dirs.append(item)
    return sorted(dirs), allocated


@contextmanager
def locked(root):
    with (root / 'lock').open('ab') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def prior_units(dirs):
    for old in dirs:
        state = command(['/usr/bin/systemctl', '--user', 'show', '-p', 'ActiveState', '--value', unit(old)])
        e.need(state in ('inactive', 'failed'), 'previous batch service is still active or unknown')


def corrected_capacity(root, dirs, used):
    e.need(ce.FIRST_SLOT <= len(dirs)+1 <= ce.LAST_SLOT
           and [d.name for d in dirs] == [f'{n:03d}' for n in range(1, len(dirs)+1)],
           'corrected endurance requires all prior slots in order and a free corrected slot')
    prior_units(dirs)
    ce.prerequisites(root)
    for old in dirs[:7]:
        e.account(old, diagnostic_retry=True)  # schedule reconciliation only; does not regrade 001–007
    for old in dirs[10:]:
        e.account(old, require_failure=True)
        previous = e.read_json((old/'plan.json').read_bytes())
        e.need(previous.get('workload') == ce.WORKLOAD, 'foreign corrected attempt')
    roots = (*ce.SCRATCH, *sorted(Path('/tmp').glob('redrock-108-*')))
    e.need(all(p.is_dir() and p.resolve(strict=True) == p for p in roots), 'missing or aliased scratch root')
    sizes = command(['/usr/bin/du', '--summarize', '--block-size=1', '--', *map(str, roots)]).splitlines()
    e.need(len(sizes) == len(roots) and used + sum(int(line.split(None, 1)[0]) for line in sizes)
           + e.SLOT_BYTES <= e.RETAIN, 'aggregate retained evidence and scratch exceed bound')


def submit(root, plan_path, candidate_digest):
    e.need(root == CAMPAIGN, f'use the single cumulative campaign root: {CAMPAIGN}')
    root = private_directory(root)
    with locked(root):
        dirs, used = footprint(root)
        e.need(plan_path.stat().st_size <= e.MIB, 'oversize run plan')
        candidate = e.read_json(plan_path.read_bytes())
        corrected = candidate.get('workload') == ce.WORKLOAD
        if corrected:
            e.validate_plan(candidate)
            e.need(candidate_digest == w.digest(candidate), 'exact plan/head digest mismatch')
            corrected_capacity(root, dirs, used)
            e.need(candidate == freeze(ce.WORKLOAD), 'exact plan/head digest mismatch')
        else:
            e.need(candidate.get('workload') == 'diagnostic-002' and len(dirs) < e.SLOTS
                   and [d.name for d in dirs] == [f'{n:03d}' for n in range(1, len(dirs)+1)]
                   and used + e.SLOT_BYTES <= e.RETAIN, 'no bounded stock diagnostic slot remains')
        path = root / f'{len(dirs)+1:03d}'
        path.mkdir(mode=0o700)
        trace = e.Trace(path / 'trace.jsonl')
        submitted = False
        reservation = None
        plan = None
        try:
            plan = candidate
            e.atomic(path / 'plan.json', plan)
            if not corrected:
                e.validate_plan(plan)
                e.need(candidate_digest == w.digest(plan) and plan == freeze(plan['workload']), 'exact plan/head digest mismatch')
                prior_units(dirs)
                e.check_retention(len(dirs), used)
                for old in dirs:
                    e.account(old, diagnostic_retry=True)
            reservation = trace.emit('reservation', attempt=path.name, plan=candidate_digest,
                                     boot=e.EPOCH.read_text().strip())
            e.need(time.monotonic_ns() - reservation < e.START_SLACK*e.NS, 'reservation expired before submission')
            submitted = True
            command(['/usr/bin/systemd-run', '--user', '--no-block', '--quiet', f'--unit={unit(path)}',
                     '-p', 'UnsetEnvironment=LD_PRELOAD LD_LIBRARY_PATH LD_AUDIT',
                     '-p', 'Type=exec', '-p', f'TimeoutStartSec={e.START_SLACK}',
                     '-p', f'TimeoutStopSec={e.CLEAN}',
                     '-p', 'KillMode=control-group', '-p', 'Restart=no', '-p', 'OOMPolicy=kill',
                     '-p', 'WatchdogSec=3s', '-p', 'WatchdogSignal=SIGKILL', '-p', 'TimeoutAbortSec=2s',
                     '-p', 'NotifyAccess=main', '-p', 'LimitCORE=0',
                     '-p', f'MemoryMax={e.RAM_CAP}', '-p', 'MemorySwapMax=0', '-p', 'TasksMax=256',
                     '-p', 'StandardOutput=null', '-p', 'StandardError=null',
                     *PYTHON, '_job', str(path), candidate_digest])
        except Exception as error:
            # Refusals before submission have no worker; after an ambiguous submit preserve reservation.
            if submitted:
                raise
            if not trace.index:
                reservation = trace.emit('reservation', attempt=path.name, plan=w.digest(plan) if plan is not None else None,
                                         boot=e.EPOCH.read_text().strip())
            trace.emit('refused', detail=str(error))
            trace.emit('end', started_ns=None, reservation_ns=reservation, clean=True, failure='refused')
            e.atomic(path / 'receipt.json', {'hash': trace.tail, 'seq': trace.index-1})
            raise
    return path


def worker(path, candidate_digest):
    e.need(path.parent == CAMPAIGN and _cgroup(os.getpid()).name == unit(path), 'invalid worker scope')
    plan = e.read_json((path / 'plan.json').read_bytes())
    workload_slot(plan, path)
    trace = e.Trace(path / 'trace.jsonl')
    reserve, = e.rows(trace.path)
    e.need(reserve['event'] == 'reservation'
           and candidate_digest == reserve['plan'] == w.digest(plan)
           and reserve['boot'] == e.EPOCH.read_text().strip() and plan == freeze(plan['workload'])
           and 0 <= time.monotonic_ns() - reserve['ns'] < e.START_SLACK*e.NS,
           'stale reservation or altered executable/policy')
    trace.index, trace.tail, trace.size = 1, reserve['hash'], trace.path.stat().st_size
    started = trace.emit('start', boot=reserve['boot'], utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
    e.need(int(os.environ.get('WATCHDOG_USEC', '0')) == 3_000_000, 'independent sampling watchdog is not active')
    e.need(started - reserve['ns'] < e.START_SLACK*e.NS, 'service missed reservation start horizon')
    job = Job(path, plan, trace, started)
    reason, clean = run_job(job)
    logs = e.log_digests(path, persist=True)
    trace.emit('end', phase=job.phase, started_ns=started, reservation_ns=reserve['ns'],
               clean=clean, failure=reason, logs=logs)
    e.atomic(path / 'receipt.json', {'hash': trace.tail, 'seq': trace.index-1})
    return int(bool(reason) or not clean)


def workload_slot(plan, path):
    workload = plan.get('workload')
    e.need(ce.slot(path.name) if workload == ce.WORKLOAD else workload == 'diagnostic-002'
           and path.name in {f'{i:03d}' for i in range(1, e.SLOTS+1)},
           'workload may not execute in this evidence slot')


def pre_exec(path, offset, chain):
    e.need(path.parent == CAMPAIGN and _cgroup(os.getpid()).name == unit(path),
           'refusing non-campaign or unadmitted executable')
    plan = e.read_json((path / 'plan.json').read_bytes())
    e.validate_plan(plan)
    workload_slot(plan, path)
    trace = e.rows(path / 'trace.jsonl')
    try:
        reserve, start = next(trace), next(trace)
    finally:
        trace.close()
    e.need(reserve['event'] == 'reservation' and reserve['plan'] == w.digest(plan)
           and reserve['attempt'] == path.name and reserve['boot'] == start['boot'] == e.EPOCH.read_text().strip()
           and start['event'] == 'start' and 0 < start['ns'] - reserve['ns'] < e.START_SLACK*e.NS,
           'missing intact active reservation')
    # Read the exact launch record without walking an hours-long trace in the child.
    e.need(0 < offset < e.FILE_BYTES, 'invalid payload record offset')
    with (path / 'trace.jsonl').open('rb') as raw:
        raw.seek(offset)
        payload = e.read_json(raw.readline(e.MIB))
    role, phase = payload['role'], payload['phase']
    e.need(payload.pop('hash') == chain == w.digest(payload) and payload['event'] == 'payload'
           and role == {'opening': 'ram_command', 'closing': 'ram_command', 'launch': 'command',
                        'restart': 'command'}.get(phase), 'invalid payload record')
    if phase == 'closing':
        e.need(start['ns'] < payload['cleanup_ns'] < payload['witness_ns'], 'closing lacks cleanup authorization')

    def check():
        now = time.monotonic_ns()
        e.need(start['ns'] <= payload['witness_ns'] <= payload['ns'] <= now
               and now - payload['witness_ns'] < e.GAP*e.NS and not (path / 'receipt.json').exists(),
               'expired payload witness or reservation')
        e.need(phase == 'closing' or not (path / 'stop').exists(), 'payload stopped before exec')

    check()
    nodes = plan['cuda_nodes'] if role == 'command' else None
    if nodes is not None:
        e.need(nodes == cuda_nodes(), 'CUDA device identities changed since freeze')
    sandbox_exec(plan[role], check, writable_nodes=nodes, cpu_only=role == 'ram_command')


def main():
    args = sys.argv[1:]
    if args[0:1] == ['_exec']:
        pre_exec(Path(args[1]), int(args[2]), args[3])
    if args[0:1] == ['_job']:
        return worker(Path(args[1]), args[2])
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='operation', required=True)
    freeze_parser = subs.add_parser('freeze', help='stat-only candidate and workload manifest')
    freeze_parser.add_argument('plan', type=Path)
    freeze_parser.add_argument('--workload', choices=['diagnostic-002', ce.WORKLOAD], default='diagnostic-002')
    launch = subs.add_parser('launch', help='submit exactly one independently authorized batch')
    launch.add_argument('root', type=Path)
    launch.add_argument('plan', type=Path)
    launch.add_argument('--plan-digest', required=True, help='bind the exact reviewed manifest; not an approval signature')
    for name in ('status', 'stop', 'replay'):
        subs.add_parser(name).add_argument('attempt', type=Path)
    arg = parser.parse_args(args)
    if arg.operation != 'replay':
        signal.alarm(105)  # interrupted submission leaves an unsealed, non-retryable reservation
    if arg.operation == 'freeze':
        e.need(not arg.plan.resolve().is_relative_to(CAMPAIGN), 'save proposed plans outside the campaign')
        plan = freeze(arg.workload)
        e.atomic(arg.plan, plan)
        print(w.digest(plan))
    elif arg.operation == 'launch':
        print(submit(arg.root.absolute(), arg.plan, arg.plan_digest))
    elif arg.operation == 'status':
        print(command(['/usr/bin/systemctl', '--user', 'show', '-p', 'ActiveState', '-p', 'SubState',
                       '-p', 'Result', unit(arg.attempt)]))
        print('sealed' if (arg.attempt / 'receipt.json').exists() else 'unsealed')
    elif arg.operation == 'stop':
        e.need(arg.attempt.absolute().parent == CAMPAIGN and arg.attempt.is_dir()
               and arg.attempt.name.isdecimal() and not arg.attempt.is_symlink(), 'invalid attempt')
        plan = e.read_json((arg.attempt / 'plan.json').read_bytes())
        workload_slot(plan, arg.attempt)
        e.need(plan['source'] == sources() and not (arg.attempt / 'receipt.json').exists(),
               'only an unsealed attempt from this guard can be stopped')
        if not (arg.attempt / 'stop').exists():
            e.atomic(arg.attempt / 'stop', {'requested_ns': time.monotonic_ns()})
    else:
        plan_path = arg.attempt / 'plan.json'
        if plan_path.is_file():
            plan = e.read_json(plan_path.read_bytes())
            historical = (arg.attempt.name == '001' and e.retained_matches(arg.attempt, e.RECONCILED_001)
                          or arg.attempt.name == '002' and e.retained_matches(arg.attempt, e.RECONCILED_002)
                          or arg.attempt.name == '005' and e.retained_matches(arg.attempt, e.RECONCILED_005))
            current = sources()
            e.need(historical or plan.get('source') == current or compatible_diagnostic(plan, current),
                   'use the exact executable evidence revision for replay')
        result = e.replay(arg.attempt)
        print(json.dumps(result, indent=2, sort_keys=True))
        return int(not result['trusted'])
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, sp.SubprocessError) as error:
        sys.exit(str(error))
