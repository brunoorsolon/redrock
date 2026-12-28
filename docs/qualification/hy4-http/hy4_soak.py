#!/usr/bin/env python3
"""Capture or replay the separately authorized c34 Hy4 endurance and recovery."""

import argparse
from contextlib import suppress
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess as sp
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / 'frontend/tests'))
from mixed_turns import bounded_connection
from owned_run import _cgroup, _group_populated, _headroom, _identity, _scratch
from soak_recovery import fail_engine, persist
from soak_replay import _resources, finite, read_trace
import hy4_soak_guard as g
import hy4_soak_workload as w
from hy4_soak_workload import need, shared

NS = 10**9
PLAN = {'schema': 1, 'source': 'c34-r9700-hy4-hip', 'scope_controls': g.CONTROLS, 'admission': g.ADMISSION,
        'limits': {'trip': g.STOP, 'authorized': g.CAP}, 'time': g.TIMES, 'tolerance': g.TOLERANCE,
        'turn_deadlines_seconds': w.DEADLINES, 'context': w.CONTEXT, 'warmup_cycles': 1,
        'equal_occupancy': 'fixed one-token idle request, compare a subsequent sample before any new work',
        'workload': '111-hy4-v1', 'payload_path': str(g.ROOT), 'port': g.PORT, 'trace_file_max_bytes': 512*g.MIB,
        'scratch_attempt_reserve_bytes': 2*g.GIB,
        'unmeasured': ['numerical fidelity', 'graded coding suite', 'other configurations',
        'exact candidate-only VRAM (whole-card upper bound)', 'root-only foreign DRM counters',
        'same-shaped stale HTTP text under a new ID where native token payload is not exposed',
        'physical read cap (none authorized)', 'unattributed I/O where cgroup io.stat is unavailable',
        'sub-sample excursions', 'global cache state']}
INPUTS = [Path(__file__), HERE / 'hy4_soak_guard.py', HERE / 'hy4_soak_workload.py',
          HERE / 'run.py', HERE / 'identity.json', HERE / 'live-input-fds.json',
          HERE.parent / 'qwen4-hip-control/run.py', HERE.parent / 'qwen4-http/run.py',
          HERE.parent / 'qwen4-rtx3080/soak_workload.py', HERE.parent / 'comparison-tool-continuation.json',
          *(REPO / f'frontend/tests/{name}.py' for name in ('mixed_turns', 'owned_run', 'soak_replay', 'soak_recovery'))]


def frozen():
    return {**PLAN, 'files': {str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest() for p in INPUTS}}


class Trace:
    def __init__(self, path):
        import threading
        self.path, self.lock = path, threading.Lock()
        self.out = path.open('x', buffering=1)
        self.size = 0

    def emit(self, event, **fields):
        with self.lock:
            line = json.dumps({'event': event, **fields, 'recorded_at_ns': time.monotonic_ns()}, allow_nan=False) + '\n'
            self.size += len(line)
            need(self.size < PLAN['trace_file_max_bytes'], 'bounded trace size exhausted')
            self.out.write(line)

    def sync(self):
        with self.lock:
            os.fsync(self.out.fileno())


def check_stop(directory):
    need(not (directory / 'stop').exists(), 'operator stop')


def listen_owned(pid):
    address = f'0100007F:{g.PORT:04X}'
    rows = (line.split() for line in Path('/proc/net/tcp').read_text().splitlines()[1:])
    found = [line[9] for line in rows if line[1] == address and line[3] == '0A']
    if len(found) != 1:
        return False
    for fd in (Path('/proc') / str(pid) / 'fd').iterdir():
        with suppress(FileNotFoundError):
            if os.readlink(fd) == f'socket:[{found[0]}]':
                return True
    return False


def check_port():
    with socket.socket() as test:
        test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        test.bind(('127.0.0.1', g.PORT))


def http(path, body, mode, check=lambda: None):
    lines, disconnect, first = [], None, None
    begin = time.monotonic_ns()
    timeout = w.DEADLINES[mode]
    with bounded_connection(g.PORT, timeout) as conn:
        conn.request('GET' if body is None else 'POST', path, body=None if body is None else json.dumps(body),
                     headers={'Content-Type': 'application/json'})
        wire = conn.sock
        response = conn.getresponse()
        status = response.status
        payload = None
        if status == 200 and mode != 'prepare' and body is not None and body.get('stream'):
            try:
                total = 0
                while chunk := response.readline(256*1024):
                    check()
                    total += len(chunk)
                    need(total < 2*g.MIB and chunk.endswith(b'\n'), f'unbounded or partial SSE response: {chunk[:160]!r}')
                    line = chunk.decode('utf-8').rstrip('\r\n')
                    now = time.monotonic_ns()
                    if line:
                        lines.append([now, line])
                    if line.startswith('data: ') and line[6:] != '[DONE]':
                        item = json.loads(line[6:])
                        if first is None and (shared.text(item) or item.get('tokens')):
                            first = now
                        if shared.stop_point(mode, item):
                            disconnect = time.monotonic_ns()
                            wire.shutdown(socket.SHUT_RDWR)
                            break
            finally:
                response.close()
        else:
            with response:
                data = response.read(2*g.MIB)
                need(len(data) < 2*g.MIB, 'unbounded HTTP response')
                payload = json.loads(data)
    return {'status': status, 'response': payload, 'lines': lines, 'disconnect_ns': disconnect,
            'http_start_ns': begin, 'http_end_ns': time.monotonic_ns(), 'first_token_at_ns': first}


def placement(log):
    need(all(line in log for line in ('Radeon AI PRO R9700 gfx1201', 'ctx 98304 (init 98304) chunk 4096:',
         'engine info: arch=hy4flash', 'engine info: backend=hip', 'engine info: drafter=none',
         'engine info: session_reuse=1', 'engine info: vocab=120832', 'engine info: images=0',
         'engine ready: context 98304 tokens', '(52.00 GB) in host RAM computed by 8 CPU threads', '9.66 GB VRAM')),
         'effective Hy4 engine placement differs from the frozen configuration')
    shared.no_native(log)


def props_ok(props):
    need(props['engine'] == 'strata-hy4' and props['total_slots'] == 1 and not any(props['modalities'].values())
         and props['default_generation_settings']['n_ctx'] == w.CONTEXT
         and hashlib.sha256(props['chat_template'].encode()).hexdigest() ==
         g.PIN['tokenizer_template']['adapter_chat_template_sha256'], 'wrong live adapter/template/context')


class QuietSpan:
    def __init__(self, replacement):
        self.replacement = replacement
        self.first = self.previous = self.start = None

    def observe(self, sample):
        at = sample['at_ns']
        g.guard(sample)
        need(sample['available_bytes'] >= g.ADMISSION['available_bytes']
             and sample['vram_bytes'] <= g.ADMISSION['whole_vram_bytes'], 'host/GPU lacks admission headroom')
        if self.previous is not None:
            need(sample['clients'] == self.previous['clients'], 'foreign device activity during quiet admission')
            need(0 < at - self.previous['at_ns'] <= NS, 'quiet admission telemetry gap')
        self.previous = sample
        if self.first is None:
            self.first = at
        limit = g.TIMES['restart_admission_seconds'] if self.replacement else g.ADMISSION['seconds'] + 2
        need(at - self.first <= limit*NS, 'quiet admission exhausted its bounded wait')
        if sample['busy'] != g.ADMISSION['busy']:
            need(self.replacement, 'host/GPU not quiet with required admission margin')
            self.start = None
            return 'rejected-busy'
        if self.start is None:
            self.start = at
        return 'ready' if at - self.start >= g.ADMISSION['seconds']*NS else 'waiting'


def quiet(directory, device, trace, label):
    check_port()
    span = QuietSpan(label == 'replacement')
    while True:
        check_stop(directory)
        at = time.monotonic()
        sample = {**device.quick(), **_headroom(directory), 'scratch_bytes': _scratch(directory.parent),
                  'clients': device.clients([]), 'at_ns': time.monotonic_ns()}
        trace.emit('quiet', phase=label, **sample)
        disposition = span.observe(sample)
        if disposition == 'rejected-busy':
            trace.emit('quiet-span-rejected', phase=label, sample_at_ns=sample['at_ns'], reason='sampled nonzero GPU busy')
        elif disposition == 'ready':
            trace.emit('admitted', phase=label, sample=sample)
            return sample
        time.sleep(max(0, .25 - (time.monotonic() - at)))


def idle_after(sample, after):
    return after < sample['heartbeat_at_ns'] <= sample['at_ns'] and 'processes' in sample


def at_cleanup_baseline(sample, admitted, *, admit_replacement=False):
    if not all(sample[key] <= admitted[key] + g.TOLERANCE[key] for key in ('vram_bytes', 'gtt_bytes')):
        return False
    return not admit_replacement or (sample['busy'] == g.ADMISSION['busy'] and
           sample['vram_bytes'] <= g.ADMISSION['whole_vram_bytes'] and sample['available_bytes'] >= g.ADMISSION['available_bytes'])


class Pair:
    def __init__(self, directory, label, device, admitted, trace, lease=None):
        self.dir, self.label, self.device, self.admitted, self.trace = directory, label, device, admitted, trace
        self.lease = lease
        self.unit = f'redrock111-{directory.name}-{label}.scope'
        self.emit = lambda event, **fields: trace.emit(event, phase=label, **fields)
        self.path = directory / f'{label}.log'
        self.proc = self.monitor = self.identity = None
        self.offset = 0
        self.task = -1
        self.http_ids = set()
        self.limits = argparse.Namespace(max_gap_seconds=g.TIMES['teardown_seconds']/2)

    def check(self):
        self.monitor.check()
        check_stop(self.dir)
        need(self.proc is not None and self.proc.poll() is None, 'owned scope process exited')

    def owned(self):
        self.check()
        need(all(_identity(p['pid'])[0] == p and _cgroup(p['pid']) == self.monitor.group
                 for p in self.identity.values()) and listen_owned(self.identity['adapter']['pid']),
             'HTTP endpoint lost its owned pair')

    def open(self, pins):
        start = time.monotonic()
        startup = start + g.TIMES['startup_seconds']
        duration = 8300 if self.label == 'original' else g.TIMES['replacement_seconds']
        argv = g.command(self.dir, self.unit, nodes=self.device.nodes, seconds=duration + 30)
        self.lease.payload(True)
        self.monitor = g.Monitor(self.dir, self.device, self.unit, self.emit, self.admitted, start + duration,
                                 lease_ping=self.lease.ping)
        self.monitor.thread.start()
        self.monitor.details.start()
        self.monitor.lease.start()
        while self.monitor.detail is None and not self.monitor.error and time.monotonic() < start + 1:
            time.sleep(.01)
        self.monitor.check()
        self.emit('launch', at_ns=time.monotonic_ns(), unit=self.unit, command=argv, payload_seconds=duration)
        check_port()
        with self.path.open('xb') as log:
            self.proc = sp.Popen(argv, stdin=sp.DEVNULL, stdout=log, stderr=sp.STDOUT)
        while time.monotonic() < startup:
            self.check()
            group = _cgroup(self.proc.pid)
            if group.name == self.unit:
                if self.monitor.group is None:
                    self.monitor.group = group
                    self.emit('kernel-guards', cgroup=str(group), controls=g.controls(group, self.unit))
                pair = g.pair_in(g.group_pids(group), {'adapter': g.ADAPTER, 'engine': g.ENGINE})
                if pair and listen_owned(pair['adapter']['pid']):
                    health = http('/health', None, 'prepare')
                    if health['status'] == 200 and health['response']['status'] == 'ok':
                        self.identity = self.monitor.pair = pair
                        break
            time.sleep(.05)
        need(self.identity is not None, 'owned startup readiness timeout')
        self.owned()
        props = http('/props', None, 'prepare')['response']
        props_ok(props)
        runtime = g.verify_runtime(self.identity, pins)
        self.owned()
        self.idle_sample(time.monotonic_ns())
        startup_log = self.tail()
        placement(startup_log)
        self.emit('ready', at_ns=time.monotonic_ns(), pair=self.identity, runtime=runtime,
                  props=props, log_end=self.offset, startup=startup_log)

    def tail(self, *, update=True):
        with self.path.open('rb') as log:
            log.seek(self.offset)
            data = log.read(2*g.MIB)
        need(len(data) < 2*g.MIB, 'unbounded adapter log between exchanges')
        complete = data[:data.rfind(b'\n')+1]
        if update:
            self.offset += len(complete)
        return complete.decode('utf-8', 'replace')

    def drive(self, gen, cycle):
        deadline = time.monotonic() + g.TIMES['cycle_seconds']
        spec, body = next(gen)
        while True:
            self.owned()
            need(time.monotonic() < deadline, 'cycle exceeded frozen time limit')
            at = time.monotonic_ns()
            self.emit('request', cycle=cycle, pair=self.identity, spec=spec, at_ns=at)
            raw = http(spec['path'], body, spec['mode'], self.check)
            no_native = spec['mode'] in ('prepare', 'refusal')
            wait = time.monotonic() + (.025 if no_native else g.TIMES['terminal_seconds'])
            start_offset = self.offset
            while True:
                self.check()
                log = self.tail(update=False)
                if shared.terminal_lines(log) or time.monotonic() >= wait:
                    break
                time.sleep(.025)
            raw.update(native=self.tail(), native_observed_ns=time.monotonic_ns(),
                       log_byte_range=[start_offset, self.offset])
            self.owned()
            self.emit('result', cycle=cycle, pair=self.identity, spec=spec, raw=raw, at_ns=time.monotonic_ns())
            self.task = exchange_identity(raw, self.task, self.http_ids)
            try:
                spec, body = gen.send(raw)
            except StopIteration as done:
                return done.value

    def idle_sample(self, after):
        deadline = time.monotonic() + g.TIMES['detail_gap_seconds']
        while time.monotonic() < deadline:
            self.owned()
            sample = self.monitor.detail
            if sample and idle_after(sample, after):
                return sample
            time.sleep(.025)
        raise ValueError('missing equal occupancy idle sample')

    def close(self, graceful=False, injected=False):
        begin = time.monotonic_ns()
        if not self.monitor.closing:
            if graceful:
                self.monitor.planned_shutdown()
            else:
                self.emit('teardown-start', at_ns=begin)
                self.monitor.closing = True
        failure = None
        known = [p['pid'] for p in (self.identity or {}).values()]
        try:
            if self.proc is not None:
                if graceful and self.proc.poll() is None:
                    system = g.systemctl('kill', '--kill-whom=all', '--signal=SIGTERM', self.unit, check=False)
                    need(system.returncode == 0, f'could not terminate owned scope: {system.stderr}')
                elif not injected:
                    g.scope_kill(self.unit)
                try:
                    self.proc.wait(timeout=5)
                except sp.TimeoutExpired:
                    g.scope_kill(self.unit)
                    self.proc.wait(timeout=5)
                if graceful:
                    shared.no_native(self.tail())
        except Exception as error:
            failure = str(error)
        finally:
            g.scope_kill(self.unit)
            sample = None
            deadline = time.monotonic() + g.TIMES['baseline_return_seconds']
            while time.monotonic() < deadline:
                pop = (self.monitor.group is not None and _group_populated(self.monitor.group))
                state = unit_state(self.unit)
                empty = not pop and not state['ControlGroup'] and state['ActiveState'] in ('inactive', 'failed')
                if empty and (self.proc is None or self.proc.poll() is not None):
                    self.lease.payload(False)
                sample = {**self.device.quick(), **_headroom(self.dir), 'scratch_bytes': _scratch(self.dir.parent),
                          'at_ns': time.monotonic_ns()}
                self.emit('cleanup-observation', **sample, empty=empty)
                if empty and at_cleanup_baseline(sample, self.admitted, admit_replacement=injected):
                    break
                time.sleep(.1)
            else:
                empty = False
            self.monitor.stop.set()
            for worker in (self.monitor.thread, self.monitor.details, self.monitor.lease):
                worker.join(timeout=3)
            need(not any(worker.is_alive() for worker in (self.monitor.thread, self.monitor.details, self.monitor.lease)),
                 'hardware monitor did not stop')
            try:
                g.guard(sample)
            except Exception as error:
                failure = failure or str(error)
            elapsed = time.monotonic_ns() - begin
            clean = bool(empty and not any(Path(f'/proc/{pid}').exists() for pid in known)
                         and elapsed <= g.TIMES['teardown_seconds']*NS)
            self.emit('cleanup', start_ns=begin, elapsed_ns=elapsed, cleaned=clean, failure=failure,
                      monitor_error=self.monitor.error, returncode=self.proc.returncode if self.proc else None,
                      sample=sample, unit=self.unit)
        need(clean and not failure and not self.monitor.error, 'scoped teardown or monitor failed')


def exchange_identity(raw, prev, seen):
    log = raw['native']
    if match := shared.DONE.search(log):
        task = int(match[1])
        need(prev < task, 'native task was reused or arrived out of order')
        prev = task
    lines = raw['lines']
    if lines:
        frames, _ = shared.chunks(raw)
        ids = {frame['id'] for frame in frames if 'id' in frame}
    else:
        ids = {raw['response']['id']} if isinstance(raw['response'], dict) and 'id' in raw['response'] else set()
    need(len(ids) <= 1 and not seen.intersection(ids), 'replayed or mixed HTTP response identity')
    seen.update(ids)
    return prev


def idle_control():
    return (yield from w.chat_turn('idle-control', w.chat('Reply with exactly: ready', max_tokens=1), reuse=0))


def compare_idle(base, now, old, new, *, absolute=False):
    a, b = _resources(base, old), _resources(now, new)
    diffs = {role: {k: b[role][k] - a[role][k] for k in ('private_bytes', 'rss_bytes',
              'mapped_file_shmem_rss_bytes', 'threads', 'fds')} for role in a}
    diffs['scope'] = {key: now[field] - base[field] for key, field in
                      (('group_bytes', 'cgroup_current_bytes'), ('vram_bytes', 'vram_bytes'), ('gtt_bytes', 'gtt_bytes'))}
    for role, counters in diffs.items():
        for key, delta in counters.items():
            need((abs(delta) if absolute else delta) <= g.TOLERANCE[key], f'{role} {key} exceeds equal-occupancy tolerance: {delta}')
    return diffs


def run(directory, expected, lease):
    trace = Trace(directory / 'trace.jsonl')
    original = replacement = None
    stage = 'verify'
    pair = None
    trace.emit('attempt', plan=frozen(), utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
               host=os.uname().nodename, kernel=os.uname().release,
               boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
    try:
        need(shared.digest(frozen()) == expected, 'freeze digest does not match reviewed launch')
        start = time.monotonic()
        pins = g.verify_pins()
        need(time.monotonic() - start <= g.TIMES['verify_seconds'], 'artifact verification exceeded phase bound')
        device = g.Device()
        trace.emit('pins', inputs=pins, nodes=device.nodes)
        stage = 'admission'
        original = Pair(directory, 'original', device, quiet(directory, device, trace, 'original'), trace, lease)
        pair, stage = original, 'startup'
        pair.open(pins)
        stage = 'warmup'
        begun = time.monotonic_ns()
        trace.emit('cycle-start', phase='original', cycle=0, at_ns=begun)
        warm = pair.drive(w.cycle(0), 0)
        baseline = pair.idle_sample(time.monotonic_ns())
        need(time.monotonic_ns() - begun <= g.TIMES['warmup_seconds']*NS, 'warm-up exceeded frozen phase bound')
        trace.emit('cycle-end', phase='original', cycle=0, summary=warm, idle=baseline)
        start = time.monotonic_ns()
        trace.emit('window-start', at_ns=start, pair=pair.identity)
        stage = 'interval'
        cycle = 0
        while time.monotonic_ns() - start < g.TIMES['window_min_seconds']*NS or cycle < g.TIMES['min_cycles']:
            cycle += 1
            now = time.monotonic_ns()
            need(now - start <= (g.TIMES['window_seconds'] - g.TIMES['cycle_seconds'])*NS,
                 'no bounded time left to complete another full cycle')
            trace.emit('cycle-start', phase='original', cycle=cycle, at_ns=now)
            summary = pair.drive(w.cycle(cycle), cycle)
            idle = pair.idle_sample(time.monotonic_ns())
            need(summary['occupancy'] == warm['occupancy'], 'idle control occupancy changed')
            compare_idle(baseline, idle, pair.identity, pair.identity)
            trace.emit('cycle-end', phase='original', cycle=cycle, summary=summary, idle=idle)
        end = time.monotonic_ns()
        witness = pair.idle_sample(end)
        trace.emit('window-end', at_ns=end, witness=witness, pair=pair.identity)
        trace.sync()
        stage = 'seal'
        verdict = replay(trace.path, sealed=True)
        persist(directory / 'interval.json', verdict['interval'])
        trace.emit('verdict-persisted', sha256=shared.digest(verdict['interval']))
        trace.sync()
        need(verdict['interval']['passed'], f'original verdict rejected: {verdict["interval"]}')
        stage = 'injection'
        pair.owned()
        pair.monitor.planned_shutdown()
        fault = fail_engine(pair)
        trace.emit('injection', **fault)
        stage = 'original-cleanup'
        pair.close(injected=True)
        pair = None
        stage = 'restart-admission'
        replacement = Pair(directory, 'replacement', device, quiet(directory, device, trace, 'replacement'), trace, lease)
        pair, stage = replacement, 'restart'
        pair.open(pins)
        need(all(pair.identity[role] != original.identity[role] for role in pair.identity), 'replacement identity unchanged')
        reply = pair.drive(w.first_reply(), 'recovery')
        trace.emit('first-replacement-reply', reply=reply)
        need(reply['quality'] == 'pass', 'first replacement reply incorrect')
        fixed = pair.drive(idle_control(), 'recovery-idle')
        need(fixed['produced'] == 1 and fixed['prompt'] == warm['occupancy'], 'replacement idle occupancy differs')
        idle = pair.idle_sample(time.monotonic_ns())
        delta = compare_idle(baseline, idle, original.identity, pair.identity, absolute=True)
        trace.emit('replacement-baseline', idle=idle, deltas=delta, occupancy=fixed['prompt'])
        stage = 'replacement-cleanup'
        pair.close(graceful=True)
        pair = None
        trace.emit('completed')
    except Exception as error:
        trace.emit('failure', stage=stage, reason=(pair.monitor.error if pair and pair.monitor and pair.monitor.error
                                                  else f'{type(error).__name__}: {error}'),
                   classification=('refused' if stage in ('verify', 'admission', 'restart-admission') else 'interrupted'
                                   if 'foreign R9700' in str(error) or 'operator stop' in str(error) else 'failed'))
        if pair is not None and pair.monitor is not None and not pair.monitor.stop.is_set():
            try:
                pair.close()
            except Exception as cleanup:
                trace.emit('cleanup-error', reason=str(cleanup))
    finally:
        trace.sync()
        trace.out.close()
    result = replay(trace.path)
    persist(directory / 'replay.json', result)
    return int(not (result['interval']['passed'] and result['recovery']['passed']))


def verify_runtime_evidence(runtime, inputs):
    for role, exe in (('engine', g.ENGINE), ('adapter', g.ADAPTER)):
        data = runtime[role]
        need(data['exe'] == {k: v for k, v in inputs[str(exe)].items() if k != 'sha256'}
             and data['mapped'] == g.MAPPED[exe.name], f'{role} live runtime pin mismatch')
    opened = runtime['engine']['opened']
    need(opened.keys() == {str(g.MODEL), str(g.ENGRAM)} and
         all(g.historical.matches_pack_stat(observed, inputs[path]) for path, observed in opened.items()),
         'live model+companion descriptor mismatch')


def verify_pins_evidence(inputs):
    for path, digest in {**g.PIN['libraries'], str(g.ADAPTER): g.PIN['adapter']['sha256'],
                         str(g.ENGINE): g.PIN['engine']['sha256'],
                         str(g.PACKAGE / 'share/redrock/build.json'): g.PIN['engine']['package_manifest']['sha256']}.items():
        need(inputs[path]['sha256'] == digest, f'unexpected artifact digest: {path}')
    for pin in g.PIN['inputs']:
        need(inputs[pin['path']] == pin, 'immutable acquisition pin changed')


def playback(rows, generator, pair, phase, cycle):
    it = iter(rows)
    spec, body = next(generator)
    for request in it:
        result = next(it)
        need(request['event'] == 'request' and result['event'] == 'result' and request['spec'] == result['spec'] == spec
             and request['pair'] == result['pair'] == pair and request['phase'] == result['phase'] == phase
             and request['cycle'] == result['cycle'] == cycle, 'turn/result provenance mismatch')
        raw = result['raw']
        begin, end, terminal = (raw[key] for key in ('http_start_ns', 'http_end_ns', 'native_observed_ns'))
        need(request['at_ns'] <= request['recorded_at_ns'] <= begin <= end <= terminal <= result['at_ns']
             <= result['recorded_at_ns'] and end - begin <= (w.DEADLINES[spec['mode']] + .1)*NS
             and (terminal - end) <= (g.TIMES['terminal_seconds'] + 1)*NS, f'invalid bounded request chronology: {spec["turn"]}')
        times = [at for at, _ in raw['lines']]
        need(times == sorted(times) and all(begin <= at <= end for at in times), 'SSE times outside request')
        first = raw['first_token_at_ns']
        if spec['mode'] != 'prepare' and body.get('stream') and raw['status'] == 200:
            entries = [(at, json.loads(line[6:])) for at, line in raw['lines'] if line.startswith('data: ') and line[6:] != '[DONE]']
            tokens = [at for at, item in entries if shared.text(item) or item.get('tokens')]
            need(first == (tokens[0] if tokens else None), 'first token is not backed by HTTP evidence')
        try:
            spec, body = generator.send(raw)
        except StopIteration as done:
            need(next(it, None) is None, 'unexpected extra exchange')
            return done.value
    raise ValueError('incomplete cycle or recovery request')


def replay(path, *, sealed=False):
    interval = {'passed': False, 'cycles': 0, 'duration_seconds': 0, 'failure': None, 'cache': {}, 'scores': {},
                'resources': {}, 'idle': [], 'cache_controls': {}, 'latency': {}, 'startup_seconds': None}
    recovery = {'passed': False, 'failure': None, 'old_cleanup': None, 'replacement_cleanup': None}
    report_fault = None
    report = {'interval': interval, 'recovery': recovery}
    pairs, ready, launches, admits, quiets, heart, details, offsets, tasks, ids, cleanups = ({} for _ in range(11))
    detail_rows, rows, baseline, start, end, cycle, cycle_begin, fault = {}, [], None, None, None, None, None, None
    prior_heartbeat = {}
    rejected_spans = {}
    quiet_ready = {}
    exit_boundaries = {}

    def covered(phase, witness):
        need(phase in heart and phase in details and
             0 <= witness - heart[phase] <= g.TIMES['heartbeat_gap_seconds']*NS and
             0 <= witness - details[phase] <= g.TIMES['detail_gap_seconds']*NS,
             f'{phase} missing/broken telemetry at phase boundary')
    pins = None
    first_cycle = 0
    old_sealed = verdict_persisted = False
    try:
        events = iter(read_trace(path))
        meta = next(events)
        need(meta['event'] == 'attempt' and meta['host'] == 'c34' and meta['boot_id'] and meta['kernel']
             and meta['plan'] == frozen(), 'unexpected frozen plan or host provenance')
        previous = meta['recorded_at_ns']
        for row in events:
            finite(row)
            received, ev, phase = row['recorded_at_ns'], row['event'], row.get('phase')
            at = row.get('at_ns', received)
            need(previous < received and meta['recorded_at_ns'] < at <= received, 'event order or timestamp mismatch')
            previous = received
            if ev in ('failure', 'trip', 'cleanup-error'):
                report_fault = f'{ev}: {row["reason"]}'
                break
            if ev == 'pins':
                need(pins is None and not launches, 'unexpected pins')
                pins = row['inputs']
                verify_pins_evidence(pins)
            elif ev == 'quiet':
                need(pins is not None and phase not in admits and (phase == 'original' or recovery['old_cleanup']),
                     'unbound quiet observation')
                need(phase not in rejected_spans, 'missing rejected quiet span receipt')
                span = quiets.setdefault(phase, QuietSpan(phase == 'replacement'))
                quiet_ready[phase] = span.observe(row) == 'ready'
                if row['busy'] != g.ADMISSION['busy']:
                    rejected_spans[phase] = at
            elif ev == 'quiet-span-rejected':
                need(rejected_spans.pop(phase, None) == row['sample_at_ns'] and
                     row['reason'] == 'sampled nonzero GPU busy', 'unbacked quiet rejection receipt')
            elif ev == 'admitted':
                previous_quiet = quiets[phase].previous
                need(quiet_ready[phase] and phase not in rejected_spans
                     and all(row['sample'][k] == v for k, v in previous_quiet.items()
                             if k not in ('event', 'phase', 'recorded_at_ns')) and received - previous_quiet['at_ns'] <= NS,
                     'insufficient quiet evidence')
                admits[phase] = row
            elif ev == 'launch':
                need(phase in admits and phase not in launches and at - admits[phase]['sample']['at_ns'] <= NS
                     and phase in ('original', 'replacement'), 'launch without fresh admission')
                unit = row['unit']
                parts = unit.removesuffix('.scope').split('-')
                need(len(parts) == 3 and parts[0] == 'redrock111' and parts[1].isdecimal() and parts[2] == phase,
                     'unrecognized payload scope name')
                actual = row['command'].copy()
                expected = g.command(g.ROOT / parts[1], unit,
                                     nodes=('/dev/kfd', '/dev/dri/renderD128', '/dev/dri/renderD129'),
                                     seconds=row['payload_seconds']+30)
                index = actual.index('--') + 1
                need(Path(actual[index]).is_absolute() and Path(actual[index+2]).name == 'hy4_soak_guard.py',
                     'unrecognized guard executable')
                actual[index], actual[index+2] = expected[index], expected[index+2]
                need(actual == expected, 'payload command differs from freeze')
                covered(phase, received)
                need(row['payload_seconds'] == (8300 if phase == 'original' else g.TIMES['replacement_seconds']),
                     'payload duration differs from freeze')
                launches[phase] = row
            elif ev == 'kernel-guards':
                need(row['controls'] == g.CONTROLS and Path(row['cgroup']).name == launches[phase]['unit'],
                     'kernel controls or scope missing')
                launches[phase]['guarded'] = True
            elif ev in ('heartbeat', 'detail'):
                need(phase in admits and phase not in cleanups, 'unowned samples')
                g.guard(row)
                if ev == 'heartbeat':
                    if phase in heart:
                        gap = (at - heart[phase])/NS
                        need(0 < gap <= g.TIMES['heartbeat_gap_seconds'], 'hardware sample gap')
                        if phase == 'original' and end is None:
                            interval['max_heartbeat_gap_seconds'] = max(interval.get('max_heartbeat_gap_seconds', 0), gap)
                    if phase in pairs and at >= ready[phase] and phase not in exit_boundaries:
                        need('cgroup_peak_bytes' in row and 'cgroup_current_bytes' in row,
                             'owned live heartbeat missing hard-cgroup telemetry')
                    heart[phase] = at
                    prior_heartbeat[row['at_ns']] = phase
                else:
                    need(row['clients'].keys() <= admits[phase]['sample']['clients'].keys() and
                         all(value == admits[phase]['sample']['clients'][key] for key, value in row['clients'].items()),
                         'foreign device client changed')
                    need(at <= row['collected_ns'] <= received, 'telemetry collection timestamp mismatch')
                    need(prior_heartbeat.get(row['heartbeat_at_ns']) == phase and
                         0 <= at - row['heartbeat_at_ns'] <= g.TIMES['heartbeat_gap_seconds']*NS,
                         'detail sample lacks its fresh heartbeat source')
                    if phase in details:
                        gap = (at - details[phase])/NS
                        need(0 < gap <= g.TIMES['detail_gap_seconds'], 'resource detail sample gap')
                        if phase == 'original' and end is None:
                            interval['max_detail_gap_seconds'] = max(interval.get('max_detail_gap_seconds', 0), gap)
                    details[phase] = at
                    if phase in pairs and at >= ready[phase] and phase not in exit_boundaries:
                        need('processes' in row and 'cgroup_peak_bytes' in row,
                             'owned live detail missing required process/cgroup evidence')
                    if 'processes' in row and phase in pairs:
                        resources = _resources(row, pairs[phase])
                        detail_rows[at] = {k: v for k, v in row.items() if k not in ('event', 'phase', 'recorded_at_ns', 'collected_ns')}
                        if phase == 'original' and end is None:
                            for role, values in resources.items():
                                stat = interval['resources'].setdefault(role, {})
                                for key, value in values.items():
                                    if key in ('read_bytes', 'write_bytes'):
                                        need(value >= stat.get(key, 0), 'process I/O counter went backwards')
                                    stat[key] = max(stat.get(key, 0), value)
                if phase == 'original' and end is None:
                    for key in ('vram_bytes', 'gtt_bytes', 'cgroup_peak_bytes', 'cgroup_swap_bytes', 'scratch_bytes'):
                        if key in row:
                            interval['resources'][key] = max(interval['resources'].get(key, 0), row[key])
                    room = row['available_bytes']
                    interval['resources']['min_available_bytes'] = min(interval['resources'].get('min_available_bytes', room), room)
            elif ev == 'ready':
                launch = launches[phase]
                need(launch['guarded'] is True and phase not in pairs and 0 < at - launch['at_ns'] <= g.TIMES['startup_seconds']*NS,
                     'readiness lacks bounded owned launch')
                covered(phase, received)
                from soak_replay import identity
                pairs[phase] = identity(row['pair'])
                props_ok(row['props'])
                verify_runtime_evidence(row['runtime'], pins)
                placement(row['startup'])
                need(len(row['startup'].encode()) == row['log_end'], 'startup log range differs')
                ready[phase] = at
                offsets[phase], tasks[phase], ids[phase] = row['log_end'], -1, set()
                if phase == 'original':
                    interval['startup_seconds'] = (at - launch['at_ns'])/NS
                else:
                    need(fault and recovery['old_cleanup'] and all(pairs['original'][r] != row['pair'][r] for r in row['pair']),
                         'replacement did not follow cleaned old pair')
                    recovery['startup_seconds'] = (at - launch['at_ns'])/NS
            elif ev == 'cycle-start':
                need(phase == 'original' and phase in ready and cycle is None and not rows and end is None
                     and row['cycle'] == first_cycle and (first_cycle == 0 or start), 'unexpected cycle start')
                cycle, cycle_begin = row['cycle'], at
            elif ev in ('request', 'result'):
                need(phase in ready and phase not in cleanups and (cycle is not None and cycle == row['cycle'] if phase == 'original'
                     else old_sealed and row['cycle'] in ('recovery', 'recovery-idle')), 'unowned workload event')
                rows.append(row)
                if ev == 'result':
                    raw = row['raw']
                    a, b = raw['log_byte_range']
                    need(a == offsets[phase] and b == a + len(raw['native'].encode()), 'discontinuous raw adapter log')
                    offsets[phase] = b
                    tasks[phase] = exchange_identity(raw, tasks[phase], ids[phase])
            elif ev == 'cycle-end':
                need(phase == 'original' and cycle == row['cycle'] and rows and detail_rows.get(row['idle']['at_ns']) == row['idle']
                     and rows[0]['recorded_at_ns'] >= cycle_begin and idle_after(row['idle'], rows[-1]['recorded_at_ns'])
                     and received - cycle_begin <= g.TIMES['cycle_seconds']*NS, 'cycle duration, occupancy or evidence missing')
                summary = playback(rows, w.cycle(cycle), pairs[phase], phase, cycle)
                need(summary == row['summary'], 'cycle summary changed on replay')
                sample = row['idle']
                if cycle == 0:
                    baseline = sample, summary['occupancy']
                need(baseline[1] == summary['occupancy'], 'idle control occupancy differs')
                interval['idle'].append({'cycle': cycle, 'sample_ns': sample['at_ns'], 'growth':
                                          compare_idle(baseline[0], sample, pairs[phase], pairs[phase])})
                if cycle:
                    interval['cycles'] += 1
                    cache = summary['cache']
                    interval['cache'][cache] = interval['cache'].get(cache, 0) + 1
                    age = 'early' if received - start < 3600*NS else 'late'
                    for name, (grade, reused) in summary['quality'].items():
                        bucket = interval['scores'].setdefault(name, {}).setdefault(age, {}).setdefault(
                            'reused' if reused else 'fresh', {'pass': 0, 'miss': 0})
                        bucket[grade] += 1
                    for turn in rows[1::2]:
                        raw = turn['raw']
                        name = turn['spec']['turn']
                        match = shared.DONE.search(raw['native'])
                        if match is None:
                            continue
                        vals = interval['latency'].setdefault(name, {'http_seconds': [], 'ttft_seconds': [],
                                                                      'prefill_ms': [], 'decode_ms': []})
                        vals['http_seconds'].append((raw['http_end_ns'] - raw['http_start_ns'])/NS)
                        if raw['first_token_at_ns'] is not None:
                            vals['ttft_seconds'].append((raw['first_token_at_ns'] - raw['http_start_ns'])/NS)
                        vals['prefill_ms'].append(float(match[4]))
                        vals['decode_ms'].append(float(match[5]))
                        if name.startswith(('extension', 'edited-tail', 'fresh-extension', 'fresh-edit')):
                            interval['cache_controls'].setdefault(name, []).append({'prompt': int(match[3]), 'reused': int(match[9])})
                first_cycle += 1
                rows, cycle = [], None
            elif ev == 'window-start':
                need(start is None and first_cycle == 1 and cycle is None and row['pair'] == pairs['original'],
                     'window lacks one complete warm-up')
                start = at
            elif ev == 'window-end':
                need(start and end is None and cycle is None and row['pair'] == pairs['original'] and
                     detail_rows.get(row['witness']['at_ns']) == row['witness'] and idle_after(row['witness'], at)
                     and row['witness']['at_ns'] <= received,
                     'no live telemetry seal after window')
                covered('original', received)
                end = at
                interval['duration_seconds'] = (end - start)/NS
                need(g.TIMES['window_min_seconds'] <= interval['duration_seconds'] <= g.TIMES['window_seconds']
                     and interval['cycles'] >= g.TIMES['min_cycles'], 'uninterrupted phase duration/cycles insufficient')
                interval['passed'] = old_sealed = True
                interval['identity'] = pairs['original']
                if sealed:
                    break
            elif ev == 'verdict-persisted':
                need(old_sealed and not verdict_persisted and row['sha256'] == shared.digest(interval),
                     'the sealed verdict was not preserved before injection')
                verdict_persisted = True
            elif ev == 'injection':
                need(old_sealed and verdict_persisted and fault is None and row['identity'] == pairs['original']['engine'] and
                     row['signal'] == 'SIGKILL' and end < at <= row['exit_observed_at_ns'] <= received,
                     'intentional failure did not target the sealed old engine')
                fault = at
                exit_boundaries['original'] = at
            elif ev == 'first-replacement-reply':
                reply = playback(rows, w.first_reply(), pairs['replacement'], 'replacement', 'recovery')
                need(reply == row['reply'], 'first replacement reply changed on replay')
                recovery['first_reply'] = reply['content']
                recovery['first_reply_quality'] = reply['quality']
                rows = []
            elif ev == 'replacement-baseline':
                replacement = pairs['replacement']
                fixed = playback(rows, idle_control(), replacement, 'replacement', 'recovery-idle')
                need(recovery.get('first_reply_quality') == 'pass' and fixed['prompt'] == row['occupancy'] == baseline[1]
                     and fixed['produced'] == 1 and detail_rows.get(row['idle']['at_ns']) == row['idle']
                     and idle_after(row['idle'], rows[-1]['recorded_at_ns']), 'wrong first reply or incomparable memory')
                recovery['deltas'] = compare_idle(baseline[0], row['idle'], pairs['original'], replacement, absolute=True)
                need(row['deltas'] == recovery['deltas'], 'replacement memory calculations differ')
                rows = []
            elif ev == 'teardown-start':
                need(phase in pairs and phase not in cleanups, 'unknown cleanup scope')
                covered(phase, received)
                exit_boundaries[phase] = at
            elif ev == 'cleanup-observation':
                g.guard(row)
            elif ev == 'cleanup':
                covered(phase, received)
                need(phase in exit_boundaries and launches[phase]['unit'] == row['unit'], 'missing or incorrect teardown boundary')
                need(row['cleaned'] and row['failure'] is None and row['monitor_error'] is None
                     and 0 <= row['elapsed_ns'] <= g.TIMES['teardown_seconds']*NS,
                     'scoped teardown failed')
                g.guard(row['sample'])
                need(at_cleanup_baseline(row['sample'], admits[phase]['sample'], admit_replacement=phase == 'original'),
                     'device memory did not return to baseline or replacement is not yet admissible')
                cleanups[phase] = row
                if phase == 'original':
                    need(fault and row['start_ns'] >= fault and received - fault <= 2*g.TIMES['teardown_seconds']*NS,
                         'old scope cleanup exceeded injection cleanup bound')
                    recovery['old_cleanup'] = row['elapsed_ns']/NS
                else:
                    recovery['replacement_cleanup'] = row['elapsed_ns']/NS
            elif ev == 'completed':
                need(old_sealed and all(recovery.get(key) is not None for key in ('old_cleanup', 'replacement_cleanup', 'deltas'))
                     and not rows and next(events, None) is None, 'incomplete recovery or appended evidence')
                recovery['passed'] = True
                break
            else:
                raise ValueError(f'unknown event {ev}')
        if report_fault:
            raise ValueError(report_fault)
        need(old_sealed, 'no complete uninterrupted interval')
        if not sealed:
            need(recovery['passed'], 'no complete independent recovery')
    except (ValueError, KeyError, TypeError, RuntimeError, StopIteration, IndexError, OSError, AttributeError) as error:
        (recovery if old_sealed else interval)['failure'] = str(error) or 'missing evidence'
    if not sealed:
        retained = retention_summary(path)
        report.update(retained)
    return report


def retention_summary(path):
    """Keep observations after a failed gate without using them to rescue a verdict."""
    summary = {'faults': [], 'cleanup_observations': {}, 'io': {}, 'observed_progress': {}, 'rejected_quiet_spans': []}
    start = end = attempt = None
    try:
        for row in read_trace(path):
            at, event, phase = row['recorded_at_ns'], row['event'], row.get('phase')
            if event == 'attempt':
                attempt = at
            if event == 'window-start':
                start = at
            if event == 'window-end':
                end = at
            if event in ('failure', 'trip', 'cleanup-error'):
                end = end or at
                summary['faults'].append({k: row[k] for k in ('event', 'phase', 'classification', 'stage', 'reason', 'recorded_at_ns')
                                          if k in row})
            if event == 'quiet-span-rejected':
                summary['rejected_quiet_spans'].append(row)
            if event == 'cycle-end' and row['cycle']:
                summary['observed_progress']['complete_post_warmup_cycles'] = row['cycle']
            if event == 'cleanup':
                summary['cleanup_observations'][phase] = row
            if event == 'detail':
                io = summary['io'].setdefault(phase, {'per_process': {}, 'cgroup_io_stat': None})
                for process in row.get('processes', []):
                    ident = process['identity']
                    io['per_process'][f"{ident['pid']}/{ident['start_ticks']}"] = {
                        key: process[key] for key in ('read_bytes', 'write_bytes')}
                if row.get('cgroup_io_stat') is not None:
                    io['cgroup_io_stat'] = row['cgroup_io_stat']
            if event == 'first-replacement-reply':
                summary['observed_first_replacement_reply'] = row['reply']
        if attempt is not None:
            summary['observed_progress']['attempt_elapsed_seconds'] = (at - attempt)/NS
        if start is not None:
            summary['observed_progress']['interval_elapsed_seconds'] = max(0, ((end or at) - start)/NS)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        summary['retention_error'] = str(exc)
    return summary


def unit_state(unit):
    info = g.systemctl('show', unit, '-p', 'LoadState,ActiveState,ControlGroup,ExecMainStartTimestampMonotonic', check=False)
    fields = dict(line.split('=', 1) for line in info.stdout.splitlines())
    need(fields.keys() >= {'LoadState', 'ActiveState', 'ControlGroup'}, f'cannot inspect unit {unit}')
    return fields


def reconcile_refusal(path):
    submission = json.loads((path / 'submission-result.json').read_text())
    unit = f'redrock111-{path.name}-controller.service'
    state = unit_state(unit)
    need(type(submission.get('returncode')) is int and submission['returncode'] != 0
         and submission.get('stderr')
         and state['LoadState'] == 'not-found' and state['ActiveState'] == 'inactive'
         and not state['ControlGroup'] and state.get('ExecMainStartTimestampMonotonic') == '0'
         and not (path / 'trace.jsonl').exists()
         and not any((path / name).exists() for name in ('controller.log', 'original.log', 'replacement.log')),
         f'submission is not a verified pre-service refusal: {path}')
    # File absence alone is not proof: a previously started service can be unloaded.
    journal = sp.run(['journalctl', '--user', f'--user-unit={unit}', '--no-pager', '-o', 'json'],
                     capture_output=True, text=True, timeout=5, check=True)
    need(not journal.stdout.strip(), f'unit start has journal evidence: {path}')
    value = {'classification': 'submission-refused', 'returncode': submission['returncode'],
             'unit': unit, 'state': state, 'journal_entries': 0}
    receipt = path / 'submission-refusal.json'
    if receipt.exists():
        need(json.loads(receipt.read_text()) == value, 'different pre-service reconciliation')
    else:
        persist(receipt, value)
    return value


def reconcile_external_cleanup(path, rows):
    """Verify an independent witness without changing the historical verdict."""
    receipt = json.loads((path / 'externally-observed-cleanup.json').read_text())
    original = next(row for row in rows if row['event'] == 'launch')
    admitted = next(row for row in rows if row['event'] == 'admitted')['sample']
    roles = next(row for row in rows if row['event'] == 'ready')['pair']
    controller = f'redrock111-{path.name}-controller.service'
    units = {controller, original['unit'], f'redrock111-{path.name}-replacement.scope'}
    need(receipt['trace_sha256'] == g.historical.file_digest(path/'trace.jsonl')
         and receipt['scope_states'].keys() == units and receipt['owned_pids_absent'] == roles
         and not any(row['event'] == 'completed' for row in rows)
         and sum(row['event'] == 'launch' for row in rows) == 1, 'unreconciled prior scope')
    if path.name == '001':
        need(receipt['classification'] == 'incomplete-harness-telemetry' and receipt['stage'] == 'warmup'
             and any('Watchdog timeout' in line for line in receipt['journal'][controller])
             and not any(row['event'] in ('window-start', 'injection') for row in rows), 'unreconciled warm-up watchdog')
        report = json.loads((path / 'replay-offline.json').read_text())
        need(not report['interval']['passed'], 'unexpected successful first verdict')
    else:
        need(path.name == '003' and receipt['classification'] == 'replacement-admission-headroom'
             and receipt['stage'] == 'original-cleanup' and sum(row['event'] == 'injection' for row in rows) == 1,
             'unreconciled recovery admission')
        report = json.loads((path / 'replay.json').read_text())
        cleanup = report['cleanup_observations']['original']
        need(report['interval']['passed'] and cleanup['cleaned'] is False and cleanup['monitor_error'] is None
             and cleanup['sample']['available_bytes'] < rows[0]['plan']['admission']['available_bytes'],
             'unreconciled failed recovery verdict')
    need(all(unit_state(u)['ActiveState'] in ('inactive', 'failed') and not unit_state(u)['ControlGroup'] for u in units)
         and not any(Path(f'/proc/{p["pid"]}').exists() for p in roles.values()), 'old controller/scope or PID alive')
    samples = receipt['post_cleanup_samples']
    need(len(samples) >= 10 and all(not row['busy'] and all(row[k] <= admitted[k] + g.TOLERANCE[k]
             for k in ('vram_bytes', 'gtt_bytes')) for row in samples), 'old device baseline not restored')
    need(not report['recovery']['passed'], 'external cleanup cannot upgrade the recovery verdict')


def prior_cleanup_confirmed(path, launched, cleaned):
    controller = unit_state(f'redrock111-{path.name}-controller.service')
    return ((path / 'replay.json').is_file() and launched == cleaned and
            controller['ActiveState'] in ('inactive', 'failed') and not controller['ControlGroup'] and
            all(state['ActiveState'] in ('inactive', 'failed') and not state['ControlGroup']
                for state in map(unit_state, launched)))


def submit(expected):
    need(expected == shared.digest(frozen()), 'reviewed digest does not match local plan')
    g.ROOT.mkdir(mode=0o700, exist_ok=True)
    need(g.ROOT.stat().st_mode & 0o777 == 0o700 and g.ROOT.resolve() == g.ROOT, 'unsafe evidence root')
    with (g.ROOT / 'submit.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        prior = sorted(p for p in g.ROOT.iterdir() if p.is_dir())
        for path in prior:
            if not (path / 'trace.jsonl').exists():
                reconcile_refusal(path)
                continue
            rows = list(read_trace(path / 'trace.jsonl'))
            if (path / 'externally-observed-cleanup.json').exists():
                reconcile_external_cleanup(path, rows)
                continue
            launched = {r['unit'] for r in rows if r['event'] == 'launch'}
            cleaned = {r['unit'] for r in rows if r['event'] == 'cleanup' and r['cleaned'] and not r['failure']}
            need(prior_cleanup_confirmed(path, launched, cleaned), f'prior attempt has no reconciled cleanup: {path}')
        need(_scratch(g.ROOT) + PLAN['scratch_attempt_reserve_bytes'] <= g.CAP['scratch_bytes'],
             'cumulative scratch has no room for one more owned attempt')
        d = g.ROOT / f'{len(prior)+1:03d}'
        d.mkdir(mode=0o700)
        unit = f'redrock111-{d.name}-controller.service'
        cmd = ['systemd-run', '--user', f'--unit={unit}', '-p', 'Type=exec', '-p', 'UMask=0077',
               '-p', f'WatchdogSec={g.TIMES["external_watchdog_seconds"]}s',
               '-p', 'WatchdogSignal=SIGKILL', '-p', 'NotifyAccess=main',
               '-p', f'StandardOutput=append:{d}/controller.log', '-p', f'StandardError=append:{d}/controller.log',
               '--', sys.executable, '-B', str(Path(__file__).resolve()), '_run', str(d), expected]
        head = sp.check_output(['git', '-C', REPO, 'rev-parse', 'HEAD'], text=True, timeout=5).strip()
        persist(d / 'submission.json', {'command': cmd, 'freeze': expected, 'head': head,
                                        'utc': time.strftime('%FT%TZ', time.gmtime())})
        try:
            proc = sp.run(cmd, capture_output=True, text=True, timeout=10)
        except (OSError, sp.TimeoutExpired) as error:
            persist(d / 'submission-result.json', {'error': str(error), 'disposition': 'verify whether service started'})
            raise
        persist(d / 'submission-result.json', {'returncode': proc.returncode, 'stderr': proc.stderr})
        if proc.returncode:
            reconcile_refusal(d)
        print(d)
        return proc.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    sub.add_parser('plan')
    sub.add_parser('inspect')
    sub.add_parser('submit').add_argument('reviewed_digest')
    sub.add_parser('replay').add_argument('trace', type=Path)
    run_parser = sub.add_parser('_run')
    run_parser.add_argument('directory', type=Path)
    run_parser.add_argument('reviewed_digest')
    args = parser.parse_args()
    if args.operation == 'plan':
        print(json.dumps({'freeze': shared.digest(frozen()), 'plan': frozen()}, indent=2))
    elif args.operation == 'inspect':
        device = g.Device()
        pins = g.verify_pins()
        print(json.dumps({'pins': pins, 'nodes': device.nodes, 'quiet': device.quick(), 'clients': device.clients([]),
                          'headroom': _headroom(g.ROOT.parent)}, indent=2))
    elif args.operation == 'submit':
        return submit(args.reviewed_digest)
    elif args.operation == '_run':
        need(os.environ.get('INVOCATION_ID') and args.directory.parent == g.ROOT, 'detached service required')
        with g.SystemdLease() as lease:
            return run(args.directory, args.reviewed_digest, lease)
    else:
        report = replay(args.trace)
        print(json.dumps(report, indent=2))
        return int(not (report['interval']['passed'] and report['recovery']['passed']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
