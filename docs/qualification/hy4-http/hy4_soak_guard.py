"""Read-only c34 admission, artifact provenance and experiment-only supervision."""

from contextlib import suppress
import importlib.util
import json
import os
from pathlib import Path
import stat
import socket
import subprocess as sp
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / 'frontend/tests'))

from owned_run import (_cgroup, _group_populated, _group_usage, _headroom, _identity,
                       _scratch, _usage)
from hy4_soak_workload import CONTEXT, need

spec = importlib.util.spec_from_file_location('hy4_http_historical', HERE / 'run.py')
historical = importlib.util.module_from_spec(spec)
spec.loader.exec_module(historical)
PIN = json.loads((HERE / 'identity.json').read_bytes())
MAPPED = json.loads((HERE / 'live-input-fds.json').read_bytes())['details']['mapped_libraries']
GIB = 1024**3
MIB = 1024**2
PORT = 41111
ROOT = Path('/mnt/storage/ai/redrock-hy4/soak-111')
ARTIFACTS = Path('/mnt/storage/ai/redrock-hy4')
PACKAGE = ARTIFACTS / 'build40-21/recipe-v8/runtime'
ENGINE = PACKAGE / 'bin/strata-hy4'
ADAPTER = ARTIFACTS / 'build42-21/adapter-v1/unbiased-strata'
ROCR = next(Path(p).parent for p in PIN['libraries'] if 'libhsa-runtime64' in p)
MODEL, = [Path(p['path']) for p in PIN['inputs'] if 'SQ-64' in p['file']]
ENGRAM, = [Path(p['path']) for p in PIN['inputs'] if 'Engram' in p['file']]
TEMP = {'MemoryMax': 64*GIB, 'MemorySwapMax': 0, 'TasksMax': 256}
CONTROLS = dict(zip(('memory.max', 'memory.swap.max', 'pids.max'), TEMP.values()))
STOP = {'whole_vram_bytes': 24*GIB, 'candidate_upper_bytes': 24*GIB,
        'available_bytes': 20*GIB, 'scratch_bytes': 9*GIB, 'disk_free_bytes': 12*GIB,
        'rss_gtt_upper_bytes': 60*GIB}
CAP = {'cgroup_memory_bytes': 72*GIB, 'whole_vram_bytes': 28*GIB, 'candidate_upper_bytes': 25*GIB,
       'available_bytes': 16*GIB, 'scratch_bytes': 10*GIB}
ADMISSION = {'seconds': 20, 'available_bytes': TEMP['MemoryMax'] + STOP['available_bytes'], 'whole_vram_bytes': 128*MIB, 'busy': 0}
TOLERANCE = {'private_bytes': 768*MIB, 'rss_bytes': 768*MIB, 'mapped_file_shmem_rss_bytes': 128*MIB,
             'threads': 4, 'fds': 8, 'group_bytes': 1536*MIB, 'vram_bytes': 256*MIB, 'gtt_bytes': 256*MIB}
TIMES = {'heartbeat_seconds': .1, 'heartbeat_gap_seconds': 1.0, 'external_watchdog_seconds': 2, 'detail_seconds': 1.0,
         'detail_gap_seconds': 5.0, 'terminal_seconds': 12, 'startup_seconds': 120, 'verify_seconds': 45,
         'cycle_seconds': 600, 'warmup_seconds': 600, 'window_seconds': 7900,
         'window_min_seconds': 7200, 'min_cycles': 10, 'teardown_seconds': 20,
         'baseline_return_seconds': 20, 'restart_admission_seconds': 90, 'replacement_seconds': 180}


def systemctl(*args, check=True):
    return sp.run(['systemctl', '--user', *args], text=True, capture_output=True, check=check, timeout=4)


def verify_pins():
    records = {}
    def digest(path, pin):
        st = path.stat()
        need(path.resolve(strict=True) == path, f'noncanonical pin: {path}')
        sha = historical.file_digest(path)
        need(st.st_size == pin.get('bytes', st.st_size) and sha == pin['sha256'], f'wrong pinned artifact: {path}')
        records[str(path)] = {'sha256': sha, **historical.pack_stat(path)}

    for path, pin in [(ADAPTER, PIN['adapter']), (ENGINE, PIN['engine']),
                      (PACKAGE / 'share/redrock/build.json', PIN['engine']['package_manifest']),
                      (ARTIFACTS / 'build42-21/adapter-v1.log', PIN['adapter']['build_log'])]:
        digest(path, pin)
    for what, path in PIN['tokenizer_template'].items():
        if what != 'adapter_chat_template_sha256':
            digest(ARTIFACTS / 'build40-21' / path['file'], path)
    for path, sha in PIN['libraries'].items():
        digest(Path(path), {'sha256': sha})
    need((ROCR / 'libhsa-runtime64.so.1').resolve(strict=True) in map(Path, PIN['libraries']), 'wrong ROCr soname link')
    for path in (MODEL, ENGRAM):
        records[str(path)] = historical.verify_pack(path, PIN)
    return records


def verify_runtime(pair, records):
    observed = {}
    for role, expected in (('adapter', ADAPTER), ('engine', ENGINE)):
        ident = pair[role]
        process = Path('/proc') / str(ident['pid'])
        exe = process / 'exe'
        need(os.readlink(exe) == str(expected) and historical.pack_stat(exe) == {
            k: v for k, v in records[str(expected)].items() if k != 'sha256'}, f'{role} exe differs from verified pin')
        libs = {}
        for line in (process / 'maps').read_text().splitlines():
            fields = line.split(maxsplit=5)
            if len(fields) != 6 or not fields[5].startswith('/') or 'x' not in fields[1]:
                continue
            path = fields[5]
            mapped = process / 'root' / path.lstrip('/')
            need(path in records and mapped.stat().st_ino == int(fields[4])
                 and historical.file_digest(mapped) == records[path]['sha256'], f'unpinned executable mapping: {path}')
            if path != str(expected):
                libs[path] = records[path]['sha256']
        need(libs == MAPPED[expected.name], f'{role} mapped library set differs from #42')
        observed[role] = {'exe': historical.pack_stat(exe), 'mapped': libs}
        if role == 'engine':
            opened = {}
            for fd in (process / 'fd').iterdir():
                with suppress(FileNotFoundError):
                    path = os.readlink(fd)
                    if path in (str(MODEL), str(ENGRAM)):
                        opened[path] = historical.pack_stat(fd)
            need(len(opened) == 2 and all(historical.matches_pack_stat(found, records[path])
                                         for path, found in opened.items()), 'engine did not open the exact immutable pair')
            observed[role]['opened'] = opened
        need(_identity(ident['pid'])[0] == ident, f'{role} changed while measuring runtime')
    return observed


def command(directory, unit, *, engine=ENGINE, model=MODEL, nodes=(), reuse=1, seconds=8300):
    env = {**historical.PLACEMENT, 'HY4_EXPERT_VRAM_GB': '9', 'LD_LIBRARY_PATH': str(ROCR),
           'ROCR_VISIBLE_DEVICES': PIN['platform']['rocr_uuid'], 'HIP_VISIBLE_DEVICES': '0',
           'LC_ALL': 'C', 'HOME': str(directory), 'TMPDIR': '/tmp', 'PATH': '/usr/bin:/bin'}
    return list(map(str, ['systemd-run', '--user', '--scope', '--quiet', f'--unit={unit}',
        *(x for k, v in TEMP.items() for x in ('-p', f'{k}={v}')),
        '-p', f'RuntimeMaxSec={seconds}', '-p', 'TimeoutStopSec=5', '-p', 'OOMPolicy=kill', '-p', 'IOAccounting=yes',
        '--', sys.executable, '-B', Path(__file__).resolve(), 'exec', unit,
        '/usr/bin/bwrap', '--unshare-pid', '--unshare-ipc', '--unshare-uts', '--die-with-parent',
        '--ro-bind', '/', '/', '--dev', '/dev',
        *(x for node in nodes for x in ('--dev-bind', node, node)), '--proc', '/proc',
        '--size', 64*MIB, '--tmpfs', '/tmp', '--chdir', '/tmp', '--clearenv',
        *(x for k, v in env.items() for x in ('--setenv', k, v)),
        ADAPTER, '--engine', engine, '-m', model, '--host', '127.0.0.1', '--port', PORT,
        '--alias', 'hy4', '--jinja', '--min-p', '0', '--repeat-penalty', '1',
        '--', '--engram', ENGRAM, '--ctx', CONTEXT, '--chunk', historical.CHUNK,
        '--draft', 'off', '--session-reuse', reuse]))


def controls(group, unit):
    got = {name: int((group / name).read_text()) for name in CONTROLS}
    need(group.name == unit and got == CONTROLS, f'wrong kernel scope or controls: {group}: {got}')
    return got


class Device:
    def __init__(self):
        self.gpu = historical.run.Gpu(PIN['platform']['rocr_uuid'])
        root = self.gpu.path
        need(root.name == PIN['platform']['pci'] and os.uname().nodename == 'c34', 'not c34 R9700')
        need((root / 'vendor').read_text().strip() == '0x1002' and
             29*GIB < int((root / 'mem_info_vram_total').read_text()) < 32*GIB, 'wrong physical device')
        self.nodes = self.gpu.nodes
        self.devices = {p.stat().st_rdev for p in Path('/dev/dri').glob('*') if stat.S_ISCHR(p.stat().st_mode)
                        and (Path('/sys/dev/char') / f'{os.major(p.stat().st_rdev)}:{os.minor(p.stat().st_rdev)}'
                             / 'device').resolve() == root.resolve()}
        need(len(self.devices) >= 2 and len(self.nodes) == 3 and all(Path(n).is_char_device() for n in self.nodes),
             'incomplete GPU device identities')

    def quick(self):
        return {'vram_bytes': self.gpu.used(), 'gtt_bytes': self.gpu.used('gtt'),
                'busy': int((self.gpu.path / 'gpu_busy_percent').read_text())}

    def clients(self, owned):
        # Same-user DRM fdinfo (root/admin is intentionally unavailable). Whole-card telemetry is independent.
        found = {}
        for proc in Path('/proc').iterdir():
            if not proc.name.isdecimal() or int(proc.name) in owned:
                continue
            try:
                for fd in (proc / 'fd').iterdir():
                    with suppress(FileNotFoundError):
                        s = fd.stat()
                        if not stat.S_ISCHR(s.st_mode) or s.st_rdev not in self.devices:
                            continue
                        info = dict(line.split(':', 1) for line in (proc / 'fdinfo' / fd.name).read_text().splitlines()
                                    if ':' in line)
                        if 'drm-client-id' not in info:  # CPU sysfs monitor may have a non-DRM-initialized FD
                            continue
                        key = f'{proc.name}/{_identity(int(proc.name))[0]["start_ticks"]}/{info["drm-client-id"].strip()}'
                        found[key] = {k: v.strip() for k, v in info.items()
                                      if k.startswith(('drm-engine-', 'drm-cycles-', 'drm-resident-vram'))}
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
        return found


def guard(row, *, admitted=False):
    need(row['vram_bytes'] < STOP['whole_vram_bytes'], 'whole-card VRAM early stop')
    # Candidate cannot exceed total card usage, regardless of competing allocations.
    need(row['vram_bytes'] < STOP['candidate_upper_bytes'], 'candidate VRAM upper-bound early stop')
    need(row['available_bytes'] >= STOP['available_bytes'], 'host RAM early stop')
    need(row['free_bytes'] >= STOP['disk_free_bytes'], 'filesystem headroom early stop')
    if 'scratch_bytes' in row:
        need(row['scratch_bytes'] < STOP['scratch_bytes'], 'cumulative scratch early stop')
    if admitted:
        need(row['available_bytes'] >= ADMISSION['available_bytes'] and row['vram_bytes'] <= ADMISSION['whole_vram_bytes']
             and row['busy'] == ADMISSION['busy'], 'host/GPU not quiet with required admission margin')
    if 'cgroup_peak_bytes' in row:
        need(row['cgroup_peak_bytes'] < TEMP['MemoryMax'] and row['cgroup_swap_bytes'] == 0
             and not any(row['cgroup_memory_events'][k] for k in ('oom', 'oom_kill', 'max')), 'cgroup memory/swap trip')
    if 'processes' in row:
        need(sum(p['rss_bytes'] for p in row['processes']) + row['gtt_bytes'] < STOP['rss_gtt_upper_bytes']
             and not any(p['swap_bytes'] for p in row['processes']), 'native RSS/GTT or process swap trip')


def group_pids(group):
    with suppress(FileNotFoundError):
        return [int(pid) for pid in (group / 'cgroup.procs').read_text().split()]
    return []


def scope_kill(unit):
    # Match the transient unit generated in this attempt; never name a host process.
    return systemctl('kill', '--kill-whom=all', '--signal=SIGKILL', unit, check=False)


def pair_in(pids, binaries):
    matching = {}
    for pid in pids:
        with suppress(FileNotFoundError, ProcessLookupError):
            exe = os.readlink(f'/proc/{pid}/exe')
            for role, path in binaries.items():
                if exe == str(path):
                    need(role not in matching, f'multiple {role} processes in scope')
                    matching[role] = _identity(pid)[0]
    if matching.keys() == binaries.keys():
        need(matching['engine']['ppid'] == matching['adapter']['pid'], 'unexpected engine parent')
        return matching
    return None


class SystemdLease:
    """The user manager can kill the controller even if all its threads are stopped."""

    def __init__(self):
        address = os.environ.get('NOTIFY_SOCKET', '')
        need(address and int(os.environ.get('WATCHDOG_USEC', '0')) == TIMES['external_watchdog_seconds']*1000000,
             'external controller watchdog not armed')
        self.address = '\0' + address[1:] if address.startswith('@') else address
        self.lock = threading.Lock()
        self.active = False
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.idle)

    def ping(self):
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK) as wire:
            wire.sendto(b'WATCHDOG=1', self.address)

    def idle(self):
        while not self.stop.wait(.1):
            with self.lock:
                if not self.active:
                    self.ping()

    def payload(self, active):
        with self.lock:
            self.active = active

    def __enter__(self):
        self.ping()
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()


class Monitor:
    def __init__(self, path, device, unit, emit, admitted, deadline, *, lease_ping=lambda: None):
        self.path, self.device, self.unit, self.emit = path, device, unit, emit
        self.lease_ping = lease_ping
        self.admitted, self.deadline = admitted, deadline
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.watch)
        self.details = threading.Thread(target=self.watch_details)
        self.lease = threading.Thread(target=self.watch_lease)
        self.group = self.pair = self.error = self.last = self.detail = None
        self.closing = False
        self.failure_lock = threading.Lock()
        self.detail_lock = threading.Lock()

    def trip(self, reason):
        with self.failure_lock:
            if self.error:
                return
            self.error = reason
        try:
            self.emit('trip', reason=reason, classification='interrupted' if 'foreign R9700' in reason or 'operator stop' in reason
                      else 'incomplete-telemetry' if any(k in reason for k in ('heartbeat', 'telemetry', 'collection gap'))
                      else 'guard-stop', stage='monitor')
        finally:
            scope_kill(self.unit)

    def watch_lease(self):
        start = time.monotonic_ns()
        while not self.stop.wait(.05):
            if self.error:
                return
            now = time.monotonic_ns()
            latest = self.last['at_ns'] if self.last else start
            detailed = self.detail['at_ns'] if self.detail else start
            if now - latest > TIMES['heartbeat_gap_seconds']*1e9:
                self.trip('hardware heartbeat lost')
                return
            if now - detailed > TIMES['detail_gap_seconds']*1e9:
                self.trip('detailed telemetry lost')
                return

    def watch(self):
        previous = time.monotonic_ns()
        try:
            while not self.stop.is_set() and not self.error:
                at = time.monotonic()
                need(not (self.path / 'stop').exists() or self.closing, 'operator stop')
                need(at < self.deadline or self.closing, 'payload phase duration exhausted')
                row = {**self.device.quick(), **_headroom(self.path), 'at_ns': time.monotonic_ns()}
                group = self.group
                if group is not None and _group_populated(group):
                    with suppress(FileNotFoundError):
                        controls(group, self.unit)
                        row.update(_group_usage(group))
                    need(self.closing or 'cgroup_peak_bytes' in row, 'cgroup telemetry disappeared')
                elif group is not None:
                    need(self.closing, 'owned scope unexpectedly emptied')
                need(time.monotonic_ns() - previous <= TIMES['heartbeat_gap_seconds']*1e9, 'hardware collection gap')
                self.emit('heartbeat', **row)
                guard(row)
                self.last = row
                previous = row['at_ns']
                detail = self.detail
                if not self.error and detail and time.monotonic_ns() - detail['at_ns'] <= TIMES['detail_gap_seconds']*1e9:
                    self.lease_ping()
                self.stop.wait(max(0, TIMES['heartbeat_seconds'] - (time.monotonic() - at)))
        except Exception as error:
            self.trip(f'{type(error).__name__}: {error}')

    def watch_details(self):
        clients = self.admitted['clients']
        try:
            while not self.stop.is_set() and not self.error:
                with self.detail_lock:
                    heartbeat = self.last
                    begin = time.monotonic_ns()
                    if heartbeat is None:
                        self.stop.wait(.01)
                        continue
                    group, pair = self.group, self.pair
                    pids = group_pids(group) if group is not None else []
                    active = self.device.clients(pids)
                    new = active.keys() - clients.keys()
                    changed = [key for key, counters in active.items() if key in clients and counters != clients[key]]
                    # No target desktop rendering on c34; static monitor handles are acceptable.
                    need(not new and not changed, f'foreign R9700 activity: new={sorted(new)}, changed={changed}')
                    detail = {**heartbeat, 'at_ns': begin, 'heartbeat_at_ns': heartbeat['at_ns'],
                              'scratch_bytes': _scratch(self.path.parent), 'clients': active, 'pids': pids}
                    if pair and not self.closing:
                        need(pair_in(pids, {'adapter': ADAPTER, 'engine': ENGINE}) == pair, 'owned pair changed')
                        detail['processes'] = [_usage(ident) for ident in pair.values()]
                    done = time.monotonic_ns()
                    need(done - begin <= TIMES['detail_gap_seconds']*1e9, 'detailed telemetry collection gap')
                    if not self.stop.is_set() and not self.error:
                        guard(detail)
                        self.emit('detail', **detail, collected_ns=done)
                        self.detail = detail
                self.stop.wait(max(0, TIMES['detail_seconds'] - (time.monotonic_ns()-begin)/1e9))
        except Exception as error:
            self.trip(f'{type(error).__name__}: {error}')

    def planned_shutdown(self):
        # Do not let a process-disappearance race invalidate a detail sample already in flight.
        need(self.detail_lock.acquire(timeout=TIMES['detail_gap_seconds']), 'planned shutdown could not drain detail sampling')
        try:
            self.check()
            self.emit('teardown-start', at_ns=time.monotonic_ns())
            self.closing = True
        finally:
            self.detail_lock.release()

    def check(self):
        need(not self.error and self.thread.is_alive() and self.details.is_alive(), self.error or 'monitor no longer running')
        now = time.monotonic_ns()
        need(self.last is not None and now - self.last['at_ns'] <= TIMES['heartbeat_gap_seconds']*1e9,
             'monitor heartbeat is stale')
        need(self.detail is not None and now - self.detail['at_ns'] <= TIMES['detail_gap_seconds']*1e9,
             'monitor details are stale')


if __name__ == '__main__':
    need(sys.argv[1] == 'exec', 'not a guarded exec')
    controls(_cgroup(os.getpid()), sys.argv[2])
    import resource
    resource.setrlimit(resource.RLIMIT_FSIZE, (256*MIB, 256*MIB))
    os.execv(sys.argv[3], sys.argv[3:])
