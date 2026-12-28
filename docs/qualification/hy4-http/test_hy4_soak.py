#!/usr/bin/env python3
"""Offline #111 proof with an empty GPU namespace and the pinned CPU adapter."""

from copy import deepcopy
from pathlib import Path
import os
import subprocess as sp
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import hy4_soak as s
from hy4_soak import g, w
from owned_run import _cgroup, _group_populated, _identity
from soak_replay import read_trace


class Guards(unittest.TestCase):
    def test_safety_limits_fail_closed(self):
        baseline = {'vram_bytes': 0, 'available_bytes': 100*g.GIB, 'free_bytes': 20*g.GIB, 'scratch_bytes': 0,
                    'cgroup_peak_bytes': 50*g.GIB, 'cgroup_swap_bytes': 0,
                    'cgroup_memory_events': dict.fromkeys(('oom', 'oom_kill', 'max'), 0)}
        g.guard(baseline)
        for field, value in {'vram_bytes': 24*g.GIB, 'available_bytes': 19*g.GIB, 'free_bytes': 10*g.GIB,
                             'scratch_bytes': 9*g.GIB, 'cgroup_swap_bytes': 1,
                             'cgroup_peak_bytes': 64*g.GIB}.items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                g.guard({**baseline, field: value})
        with self.assertRaises(KeyError):
            g.guard({k: v for k, v in baseline.items() if k != 'vram_bytes'})

    def test_admission_reserves_tighter_full_cap_above_early_ram_trip(self):
        self.assertEqual(g.CAP['cgroup_memory_bytes'], 72*g.GIB)
        self.assertEqual(g.CONTROLS['memory.max'], 64*g.GIB)
        self.assertEqual(g.CONTROLS['memory.swap.max'], 0)
        self.assertEqual(g.ADMISSION['available_bytes'], g.CONTROLS['memory.max'] + 20*g.GIB)
        sample = {'vram_bytes': 59944960, 'busy': 0, 'available_bytes': 84*g.GIB,
                  'free_bytes': 20*g.GIB, 'scratch_bytes': 0}
        g.guard(sample, admitted=True)
        with self.assertRaises(ValueError):
            g.guard({**sample, 'available_bytes': 84*g.GIB - 1}, admitted=True)

    def test_replacement_busy_resets_frozen_quiet_span_without_splicing(self):
        base = {'vram_bytes': 59944960, 'available_bytes': 86*g.GIB, 'free_bytes': 20*g.GIB,
                'scratch_bytes': 0, 'clients': {}}

        def sample(span, at, busy, **changes):
            return span.observe(dict(base, at_ns=(1+at)*s.NS, busy=busy, **changes))

        span = s.QuietSpan(True)
        for at in range(17):
            self.assertEqual(sample(span, at, 0), 'waiting')
        self.assertEqual(sample(span, 17, 1), 'rejected-busy')
        for at in range(18, 38):
            self.assertEqual(sample(span, at, 0), 'waiting')
        self.assertEqual(sample(span, 38, 0), 'ready')
        span = s.QuietSpan(True)
        for at in range(91):
            self.assertEqual(sample(span, at, 1), 'rejected-busy')
        with self.assertRaisesRegex(ValueError, 'bounded wait'):
            sample(span, 91, 1)
        for reason, changes in (('foreign device', {'clients': {'other': {}}}), ('telemetry gap', {'at_ns': 3*s.NS})):
            span = s.QuietSpan(True)
            sample(span, 0, 0)
            with self.assertRaisesRegex(ValueError, reason):
                span.observe({**base, 'at_ns': 2*s.NS, 'busy': 1, **changes})
        with self.assertRaisesRegex(ValueError, 'not quiet'):
            sample(s.QuietSpan(False), 0, 1)

    def test_refused_or_truncated_trace_is_not_measurement(self):
        with tempfile.TemporaryDirectory() as st:
            path = Path(st) / 'trace.jsonl'
            trace = s.Trace(path)
            trace.emit('attempt', plan=s.frozen(), host='c34', boot_id='cpu-fixture', kernel='fixture')
            trace.emit('failure', stage='admission', reason='busy device')
            trace.out.close()
            self.assertEqual(s.replay(path)['interval']['failure'], 'failure: busy device')
            with path.open('w') as out:
                out.write('{"event":"attempt"}')
            self.assertFalse(s.replay(path)['interval']['passed'])

    def test_second_valid_tool_call_is_a_rubric_miss(self):
        body = w.chat('Continue', tools=w.TOOL['request']['tools'])
        turn = w.exchange('tool-result', w.CHAT, body, 'chat', prompt=[1], rubric='739281')
        next(turn)
        msg = {'content': '739281', 'tool_calls': [{'id': 'continued', 'type': 'function',
               'function': {'name': 'lookup', 'arguments': '{"key":"redrock-check"}'}}]}
        raw = {'status': 200, 'native': 'task 3: GEN 32 prompt=1 n_predict=32\n'
               'task 3: DONE produced=2 prompt=1 prompt_ms=3.0 decode_ms=5.0 finish=stop drafts=0/0 reused=0\n',
               'response': {'choices': [{'finish_reason': 'tool_calls', 'message': msg}],
                            'usage': {'prompt_tokens': 1, 'completion_tokens': 2, 'total_tokens': 3}}}
        with self.assertRaises(StopIteration) as done:
            turn.send(raw)
        self.assertEqual(done.exception.value['quality'], 'miss')

    def test_slow_detail_collection_does_not_hide_fast_guards(self):
        import threading
        with tempfile.TemporaryDirectory() as st, patch.dict(g.TIMES, heartbeat_gap_seconds=.3, detail_gap_seconds=2):
            directory = Path(st)/'attempt'
            directory.mkdir()
            entered = threading.Event()
            resume = threading.Event()
            pings = []
            vr = {'vram_bytes': 0, 'gtt_bytes': 0, 'busy': 0}

            def slow_clients(_):
                entered.set()
                resume.wait(2)
                return {}

            device = SimpleNamespace(quick=lambda: dict(vr), clients=slow_clients)
            m = g.Monitor(directory, device, 'fixture-owned.scope', lambda *_, **kw: None, {'clients': {}},
                          time.monotonic()+8, lease_ping=lambda: pings.append(time.monotonic_ns()))
            with patch.object(g, 'scope_kill') as kill:
                for worker in (m.thread, m.details, m.lease):
                    worker.start()
                try:
                    self.assertTrue(entered.wait(.5))
                    first = m.last['at_ns']
                    time.sleep(.45)
                    self.assertIsNone(m.error)
                    self.assertGreater(m.last['at_ns'], first)
                    self.assertFalse(pings, 'unvalidated detail must not renew external lease')
                    vr['vram_bytes'] = g.STOP['whole_vram_bytes']
                    m.thread.join(1)
                    kill.assert_called_once_with('fixture-owned.scope')
                    self.assertIn('whole-card VRAM early stop', m.error)
                finally:
                    m.stop.set()
                    resume.set()
                    for worker in (m.thread, m.details, m.lease):
                        worker.join(2)

    def test_planned_shutdown_drains_inflight_procfs_snapshot(self):
        import threading
        from soak_replay import COUNTERS
        with tempfile.TemporaryDirectory() as st:
            path = Path(st)/'attempt'
            path.mkdir()
            entered, release, armed = (threading.Event() for _ in range(3))
            adapter = {'pid': 15, 'ppid': 14, 'start_ticks': 1}
            engine = {'pid': 16, 'ppid': 15, 'start_ticks': 2}
            pair = {'adapter': adapter, 'engine': engine}
            events = []
            device = SimpleNamespace(quick=lambda: {'vram_bytes': 0, 'gtt_bytes': 0, 'busy': 0}, clients=lambda _: {})
            monitor = g.Monitor(path, device, 'fixture-owned.scope', lambda event, **kw: events.append(event),
                                {'clients': {}}, time.monotonic()+10)
            monitor.pair = pair
            exited = False

            def proc(ident):
                entered.set()
                if not release.wait(2):
                    raise RuntimeError('test did not release in-flight procfs sample')
                if exited:
                    raise FileNotFoundError('/proc/16/io')
                return {'identity': ident, **dict.fromkeys(COUNTERS, 0)}

            def teardown():
                nonlocal exited
                monitor.planned_shutdown()
                exited = True  # represents failure injection after the ownership handoff
                armed.set()

            with patch.object(g, 'pair_in', return_value=pair), patch.object(g, '_usage', side_effect=proc) as usage, \
                    patch.object(g, 'scope_kill') as kill:
                for worker in (monitor.thread, monitor.details, monitor.lease):
                    worker.start()
                # Preserve the last good witness while the next process walk is in flight.
                while monitor.last is None:
                    time.sleep(.005)
                monitor.detail = dict(monitor.last)
                shutdown = threading.Thread(target=teardown)
                try:
                    self.assertTrue(entered.wait(.5))
                    shutdown.start()
                    self.assertFalse(armed.wait(.05))
                    self.assertFalse(exited)
                    release.set()
                    self.assertTrue(armed.wait(.5))
                    time.sleep(1.05)  # next detail is teardown telemetry without procfs reads
                    shutdown.join(.5)
                    self.assertEqual(usage.call_count, 2)
                    self.assertTrue(monitor.closing)
                    self.assertNotIn('processes', monitor.detail)
                    self.assertIn('teardown-start', events)
                    self.assertIsNone(monitor.error)
                    kill.assert_not_called()
                finally:
                    monitor.stop.set()
                    release.set()
                    for worker in (monitor.thread, monitor.details, monitor.lease):
                        worker.join(2)

    def test_unplanned_procfs_exit_stops_scope(self):
        with tempfile.TemporaryDirectory() as st:
            path = Path(st)/'attempt'
            path.mkdir()
            device = SimpleNamespace(quick=lambda: {'vram_bytes': 0, 'gtt_bytes': 0, 'busy': 0}, clients=lambda _: {})
            monitor = g.Monitor(path, device, 'fixture-owned.scope', lambda *args, **kw: None,
                                {'clients': {}}, time.monotonic()+5)
            monitor.pair = pair = {'engine': {'pid': 16}}
            with patch.object(g, 'pair_in', return_value=pair), patch.object(g, '_usage', side_effect=FileNotFoundError('/proc/16/io')), \
                    patch.object(g, 'scope_kill') as kill:
                monitor.thread.start()
                monitor.details.start()
                try:
                    monitor.details.join(1)
                    self.assertIn('FileNotFoundError', monitor.error)
                    kill.assert_called_once_with('fixture-owned.scope')
                finally:
                    monitor.stop.set()
                    monitor.thread.join(1)
                    monitor.details.join(1)

    def test_cleanup_proves_empty_scope_then_waits_for_admission_margin(self):
        with tempfile.TemporaryDirectory() as st:
            path = Path(st)/'attempt'
            path.mkdir()
            device_rows = iter([{'vram_bytes': 0, 'gtt_bytes': 0, 'busy': busy} for busy in (69, 0, 0)])
            resources = iter({'available_bytes': ram*g.GIB, 'free_bytes': 100*g.GIB} for ram in (100, 83, 87))
            device = SimpleNamespace(quick=lambda: next(device_rows))
            trace = s.Trace(path/'trace.jsonl')
            lease = SimpleNamespace(payload=lambda active: None)
            run = s.Pair(path, 'original', device, {'vram_bytes': 0, 'gtt_bytes': 0}, trace, lease)
            run.monitor = g.Monitor(path, device, run.unit, run.emit, run.admitted, time.monotonic()+5)
            run.monitor.closing = True
            with patch.object(s, 'unit_state', return_value={'ActiveState': 'inactive', 'ControlGroup': ''}), \
                    patch.object(s, '_headroom', side_effect=resources), patch.object(g, 'scope_kill'), \
                    patch('threading.Thread.join'):
                run.close(injected=True)
            trace.out.close()
            rows = list(read_trace(trace.path))
            self.assertEqual([r['busy'] for r in rows if r['event'] == 'cleanup-observation'], [69, 0, 0])
            self.assertEqual(rows[-1]['sample']['available_bytes'], 87*g.GIB)
            self.assertTrue(rows[-1]['cleaned'])

    def test_only_verified_prelaunch_refusal_reconciles(self):
        with tempfile.TemporaryDirectory() as st:
            path = Path(st) / '001'
            path.mkdir()
            from soak_recovery import persist
            result = path / 'submission-result.json'
            persist(result, {'returncode': 1, 'stderr': 'bad service property'})
            state = {'ActiveState': 'inactive', 'LoadState': 'not-found', 'ControlGroup': '',
                     'ExecMainStartTimestampMonotonic': '0'}
            with patch.object(s, 'unit_state', return_value=state), patch.object(s.sp, 'run') as command:
                command.return_value.stdout = ''
                self.assertEqual(s.reconcile_refusal(path)['classification'], 'submission-refused')
                self.assertTrue(result.exists())
                command.return_value.stdout = '{"MESSAGE":"Started"}'
                with self.assertRaises(ValueError):
                    s.reconcile_refusal(path)
                (path/'trace.jsonl').touch()
                with self.assertRaises(ValueError):
                    s.reconcile_refusal(path)

    def test_heartbeat_expiry_kills_only_named_scope(self):
        with tempfile.TemporaryDirectory() as st:
            m = g.Monitor(Path(st), None, 'fixture-owned.scope', lambda *_, **kw: None, None, time.monotonic() + 10)
            with patch.object(g, 'scope_kill') as kill:
                m.lease.start()
                m.lease.join(3)
                self.assertFalse(m.lease.is_alive())
                kill.assert_called_once_with('fixture-owned.scope')
                self.assertEqual(m.error, 'hardware heartbeat lost')


class LifecycleReplay(unittest.TestCase):
    def test_requires_continuous_replacement_and_live_resources(self):
        # Synthetic time/resource witness; the real-adapter test exercises the exchange verifier separately.
        from json import dumps
        from soak_replay import COUNTERS
        with tempfile.TemporaryDirectory() as st, patch.dict(g.TIMES, window_min_seconds=2, min_cycles=1), \
                patch.dict(g.ADMISSION, seconds=1), patch.object(s, 'playback') as playback:
            path = Path(st) / 'trace.jsonl'
            fixture = []
            at = 0

            def row(event, phase=None, **fields):
                nonlocal at
                at += 1000000
                fixture.append(dict(event=event, recorded_at_ns=at, **({'phase': phase} if phase else {}), **{'at_ns': at, **fields}))
                return fixture[-1]

            def write(rows):
                path.write_text(''.join(dumps(r) + '\n' for r in rows))

            row('attempt', plan=s.frozen(), host='c34', boot_id='synthetic-replay', kernel='fixture')
            row('pins', inputs={})
            original = {'adapter': {'pid': 15, 'ppid': 14, 'start_ticks': 1},
                        'engine': {'pid': 16, 'ppid': 15, 'start_ticks': 2}}
            replacement = {'adapter': {'pid': 25, 'ppid': 24, 'start_ticks': 3},
                           'engine': {'pid': 26, 'ppid': 25, 'start_ticks': 4}}
            host = {'vram_bytes': 0, 'gtt_bytes': 0, 'busy': 0, 'available_bytes': 100*g.GIB,
                    'free_bytes': 20*g.GIB, 'scratch_bytes': 0, 'clients': {}}
            group = {'cgroup_peak_bytes': 0, 'cgroup_current_bytes': 0, 'cgroup_swap_bytes': 0,
                     'cgroup_memory_events': dict.fromkeys(('oom', 'max', 'oom_kill'), 0)}

            def sample(phase, pair=None):
                sample = dict(host, **group)
                hb = row('heartbeat', phase, **sample)
                sample['heartbeat_at_ns'] = hb['at_ns']
                sample['at_ns'] = at + 1000000
                if pair:
                    sample['processes'] = [dict(identity=ident, **dict.fromkeys(COUNTERS, 0)) for ident in pair.values()]
                row('detail', phase, **sample, collected_ns=sample['at_ns'])
                return sample

            def launch(phase, pair):
                unit = f'redrock111-001-{phase}.scope'
                busy_values = (0, 1, 0, 0, 0) if phase == 'replacement' else (0, 0, 0)
                for index, busy in enumerate(busy_values):
                    at_ns = at + 1000000
                    row('quiet', phase, **dict(host, at_ns=at_ns, busy=busy))
                    if busy:
                        row('quiet-span-rejected', phase, sample_at_ns=at_ns, reason='sampled nonzero GPU busy')
                    if index != len(busy_values) - 1:
                        advance(.5)
                row('admitted', phase, sample=dict(host, at_ns=at_ns))
                sample(phase)
                duration = 8300 if phase == 'original' else g.TIMES['replacement_seconds']
                row('launch', phase, unit=unit, payload_seconds=duration,
                    command=g.command(g.ROOT/'001', unit, nodes=('/dev/kfd', '/dev/dri/renderD128', '/dev/dri/renderD129'), seconds=duration+30))
                row('kernel-guards', phase, controls=g.CONTROLS, cgroup='/owned/' + unit)
                row('ready', phase, pair=pair, startup='', log_end=0, runtime={}, props={})
                sample(phase, pair)
                return unit

            def advance(seconds):
                nonlocal at
                at += int(seconds*s.NS)

            def exchange(phase, number, pair):
                spec = {'turn': 'synthetic'}
                row('request', phase, cycle=number, pair=pair, spec=spec)
                row('result', phase, cycle=number, pair=pair, spec=spec, raw={'log_byte_range': [0, 0], 'native': '', 'lines': [], 'response': None})

            expected = {'occupancy': 29, 'cache': 'matched', 'quality': {}}
            original_unit = launch('original', original)
            row('cycle-start', 'original', cycle=0)
            exchange('original', 0, original)
            baseline = sample('original', original)
            row('cycle-end', 'original', cycle=0, summary=expected, idle=baseline)
            row('window-start', pair=original)
            row('cycle-start', 'original', cycle=1)
            for _ in range(3):
                advance(.75)
                sample('original', original)
            exchange('original', 1, original)
            idle = sample('original', original)
            row('cycle-end', 'original', cycle=1, summary=expected, idle=idle)
            boundary = at
            idle = sample('original', original)
            row('window-end', witness=idle, pair=original, at_ns=boundary)
            with patch.object(s, 'verify_pins_evidence'), patch.object(s, 'verify_runtime_evidence'), \
                    patch.object(s, 'props_ok'), patch.object(s, 'placement'):
                playback.side_effect = [expected, expected]
                write(fixture)
                sealed = s.replay(path, sealed=True)['interval']
                self.assertTrue(sealed['passed'], sealed['failure'])
                row('verdict-persisted', sha256=w.shared.digest(sealed))
                row('teardown-start', 'original')
                row('injection', identity=original['engine'], signal='SIGKILL', exit_observed_at_ns=at+1000000)
                fault = at
                sample('original')
                row('cleanup', 'original', cleaned=True, failure=None, monitor_error=None, start_ns=fault,
                    elapsed_ns=1000000, sample=host, unit=original_unit)
                replacement_unit = launch('replacement', replacement)
                exchange('replacement', 'recovery', replacement)
                reply = {'quality': 'pass', 'content': 'ready'}
                row('first-replacement-reply', reply=reply)
                exchange('replacement', 'recovery-idle', replacement)
                idle = sample('replacement', replacement)
                row('replacement-baseline', idle=idle, occupancy=29,
                    deltas=s.compare_idle(baseline, idle, original, replacement, absolute=True))
                row('teardown-start', 'replacement')
                sample('replacement')
                row('cleanup', 'replacement', cleaned=True, failure=None, monitor_error=None, start_ns=at,
                    elapsed_ns=1000000, sample=host, unit=replacement_unit)
                row('completed')
                for change in (None, 'stream', 'process', 'terminal', 'replacement-stale-idle', 'window-stale-idle', 'cleanup-busy', 'cleanup-survivor', 'quiet-spliced'):
                    altered = deepcopy(fixture)
                    if change == 'stream':
                        altered = [r for r in altered if not (r.get('phase') == 'replacement' and r['event'] == 'heartbeat')]
                    if change == 'process':
                        next(r for r in altered if r.get('phase') == 'replacement' and 'processes' in r).pop('processes')
                    if change == 'terminal':
                        next(r for r in altered if r.get('phase') == 'replacement' and r['event'] == 'cleanup')['recorded_at_ns'] += 2*s.NS
                        altered[-1]['recorded_at_ns'] += 2*s.NS
                    if change in ('cleanup-busy', 'cleanup-survivor'):
                        cleanup = next(r for r in altered if r['event'] == 'cleanup' and r['phase'] == 'original')
                        if change == 'cleanup-busy':
                            cleanup['sample']['busy'] = 69
                        else:
                            cleanup['cleaned'] = False
                    if change == 'quiet-spliced':
                        samples = [r for r in altered if r['event'] == 'quiet' and r['phase'] == 'replacement']
                        altered.remove(samples[-1])
                        admission = next(r for r in altered if r['event'] == 'admitted' and r['phase'] == 'replacement')
                        admission['sample']['at_ns'] = samples[-2]['at_ns']
                    if change and change.endswith('stale-idle'):
                        event, phase = ('replacement-baseline', 'replacement') if change.startswith('replacement') else ('window-end', 'original')
                        target = next(r for r in altered if r['event'] == event)
                        stamp = target['idle' if phase == 'replacement' else 'witness']['at_ns']
                        record = next(r for r in altered if r['event'] == 'detail' and r['at_ns'] == stamp)
                        key = 'idle' if phase == 'replacement' else 'witness'
                        earlier = [r for r in altered if r['event'] == 'heartbeat' and r.get('phase') == phase
                                   and r['at_ns'] < record['heartbeat_at_ns']][-1]
                        record['heartbeat_at_ns'] = target[key]['heartbeat_at_ns'] = earlier['at_ns']
                    write(altered)
                    playback.side_effect = [expected, expected, reply, {'prompt': 29, 'produced': 1}]
                    report = s.replay(path)
                    if change == 'window-stale-idle':
                        self.assertFalse(report['interval']['passed'], report)
                        self.assertIn('telemetry seal', report['interval']['failure'])
                    else:
                        self.assertTrue(report['interval']['passed'], report)
                        self.assertEqual(report['recovery']['passed'], change is None, (change, report))
                        if change == 'quiet-spliced':
                            self.assertEqual(report['recovery']['failure'], 'insufficient quiet evidence')
                        elif change:
                            self.assertRegex(report['recovery']['failure'], 'telemetry|process/cgroup|heartbeat source|incomparable memory|not yet admissible|teardown failed|insufficient quiet evidence')


@unittest.skipUnless(os.environ.get('REDROCK_HY4_SOAK_CPU_TEST') == '1', 'requires pinned c34 CPU adapter and user cgroup')
class RealAdapterCPU(unittest.TestCase):
    def test_external_lease_survives_frozen_controller(self):
        import signal
        with tempfile.TemporaryDirectory() as st, sp.Popen(['/usr/bin/sleep', '18']) as sentinel:
            directory = Path(st)
            unit = f'redrock111-stop-test-{os.getpid()}'
            env = {**os.environ, 'PYTHONPATH': str(s.HERE)}
            worker = """
import subprocess, sys, time
from pathlib import Path
import hy4_soak as s
from hy4_soak import g
root, unit = Path(sys.argv[1]), sys.argv[2] + '.scope'
(root/'attempt').mkdir()
with g.SystemdLease() as lease:
    lease.payload(True)
    device = type('Device', (), {'quick': lambda _: dict(vram_bytes=0, gtt_bytes=0, busy=0),
                                 'clients': lambda _, pids: {}})()
    m = g.Monitor(root/'attempt', device, unit, lambda event, **kw: print(event, kw.get('reason', ''), flush=True) if event == 'trip' else None, {'clients': {}}, time.monotonic()+14, lease_ping=lease.ping)
    m.thread.start()
    m.details.start()
    payload = subprocess.Popen(['systemd-run','--user','--scope','--quiet','--unit='+unit,
        '-p','RuntimeMaxSec=14', '--', 'bwrap','--die-with-parent','--unshare-pid','--ro-bind','/','/',
        '/usr/bin/sleep','13'])
    until = time.monotonic()+4
    while time.monotonic()<until:
        group = g._cgroup(payload.pid)
        if group.name == unit and len(g.group_pids(group)) >= 2 and m.detail:
            (root/'group').write_text(str(group))
            break
        time.sleep(.025)
    payload.wait(14)
"""
            args = ['systemd-run', '--user', f'--unit={unit}', '-p', 'Type=exec', '-p', 'WatchdogSec=2s',
                    '-p', 'WatchdogSignal=SIGKILL', '-p', 'NotifyAccess=main',
                    '--setenv', f'PYTHONPATH={env["PYTHONPATH"]}', '--', sys.executable, '-B', '-c', worker, str(directory), unit]
            sp.run(args, check=True, capture_output=True, timeout=5)
            try:
                until = time.monotonic() + 6
                while not (directory/'group').exists() and time.monotonic() < until:
                    time.sleep(.025)
                group = Path((directory/'group').read_text())
                self.assertTrue(_group_populated(group))
                pid = int(g.systemctl('show', unit+'.service', '-p', 'MainPID', '--value').stdout)
                fd = os.pidfd_open(pid)
                try:
                    signal.pidfd_send_signal(fd, signal.SIGSTOP)
                finally:
                    os.close(fd)
                until = time.monotonic() + 5
                while (_group_populated(group) or g.systemctl('show', unit+'.service', '-p', 'Result', '--value').stdout.strip() != 'watchdog') and time.monotonic() < until:
                    time.sleep(.05)
                self.assertEqual(g.systemctl('show', unit+'.service', '-p', 'Result', '--value').stdout.strip(), 'watchdog')
                self.assertFalse(_group_populated(group))
                self.assertIsNone(sentinel.poll())
            finally:
                g.scope_kill(unit+'.scope')
                g.systemctl('stop', unit+'.service', check=False)
                sentinel.terminate()

    def test_early_vram_trip_stops_only_owned_cpu_scope(self):
        with tempfile.TemporaryDirectory() as st:
            directory = Path(st)
            unit = f'redrock111-trip-{os.getpid()}.scope'
            args = ['systemd-run', '--user', '--scope', '--quiet', f'--unit={unit}', '-p', 'RuntimeMaxSec=15',
                    *(part for k, v in g.TEMP.items() for part in ('-p', f'{k}={v}')), '--', '/usr/bin/sleep', '14']
            with sp.Popen(['/usr/bin/sleep', '14']) as sentinel, sp.Popen(args) as payload:
                rows = []
                device = SimpleNamespace(quick=lambda: {'vram_bytes': g.STOP['whole_vram_bytes'],
                                                        'gtt_bytes': 0, 'busy': 1}, clients=lambda _: {})
                monitor = g.Monitor(directory, device, unit, lambda event, **fields: rows.append((event, fields)),
                                    {'clients': {}}, time.monotonic() + 10)
                deadline = time.monotonic() + 3
                try:
                    while time.monotonic() < deadline:
                        group = _cgroup(payload.pid)
                        if group.name == unit:
                            break
                        time.sleep(.02)
                    self.assertEqual(group.name, unit)
                    monitor.group = group
                    monitor.thread.start()
                    monitor.thread.join(6)
                    self.assertFalse(monitor.thread.is_alive())
                    self.assertIn('whole-card VRAM early stop', monitor.error)
                    self.assertIn('trip', [event for event, _ in rows])
                    self.assertNotEqual(payload.wait(timeout=4), 0)
                    self.assertFalse(_group_populated(group))
                    self.assertIsNone(sentinel.poll())
                finally:
                    g.scope_kill(unit)
                    sentinel.terminate()

    def test_capture_replay_native_paths_and_scoped_cleanup(self):
        with tempfile.TemporaryDirectory() as st:
            directory = Path(st)
            unit = f'redrock111-fixture-{os.getpid()}.scope'
            args = g.command(directory, unit, engine='/tmp/fixture-engine', seconds=45)
            i = args.index('--chdir')
            args[i:i] = ['--ro-bind', str(s.HERE / 'soak-fixture-child.py'), '/tmp/fixture-engine']
            trace = s.Trace(directory / 'trace.jsonl')
            f = s.Pair(directory, 'fixture', None, None, trace)
            f.path = directory / 'adapter.log'
            sentinel = sp.Popen(['/usr/bin/sleep', '40'])
            group = pair = None
            try:
                with f.path.open('wb') as log:
                    f.proc = sp.Popen(args, stdout=log, stderr=log)
                until = time.monotonic() + 10
                self.assertFalse(any('/dev/dri/render' in arg or arg == '/dev/kfd' for arg in args))
                while time.monotonic() < until:
                    self.assertIsNone(f.proc.poll(), f.path.read_text())
                    group = _cgroup(f.proc.pid)
                    pair = g.pair_in(g.group_pids(group), {'adapter': g.ADAPTER, 'engine': Path('/usr/bin/python3').resolve()})
                    if pair and s.listen_owned(pair['adapter']['pid']) and s.http('/health', None, 'prepare')['status'] == 200:
                        break
                    time.sleep(.05)
                else:
                    self.fail('CPU guarded adapter did not become ready')
                self.assertEqual(g.controls(group, unit), g.CONTROLS)
                with self.assertRaises(ValueError):
                    g.controls(group, 'wrong.scope')
                f.identity = pair
                f.monitor = SimpleNamespace(check=lambda: None, group=group)
                s.props_ok(s.http('/props', None, 'prepare')['response'])
                w.shared.no_native(f.tail())
                result = f.drive(w.cycle(0), 0)
                self.assertEqual(result['cache'], 'matched')
                self.assertEqual(result['quality']['tool-call'][0], 'miss')
                self.assertEqual(result['quality']['edited-tail'][1], 0)
                self.assertGreater(result['quality']['extension'][1], 12000)
                self.assertIn('tool-fixture-result', result['quality'])
                rows = list(read_trace(trace.path))
                self.assertEqual(result, s.playback(rows, w.cycle(0), pair, 'fixture', 0))
                self.assertFalse(s.replay(trace.path)['interval']['passed'])
                for name, old, bad in (
                    ('extension', 'reused=12636', 'reused=0'),
                    ('edited-tail', 'reused=0', 'reused=12636'),
                    ('cancel-prefill', 'finish=cancel', 'finish=stop'),
                    ('cancel-decode', 'DONE', 'MISSING'),
                    ('after-refusal', 'finish=stop', 'finish=nonfinite'),
                ):
                    with self.subTest(turn=name), self.assertRaises(ValueError):
                        altered = deepcopy(rows)
                        raw = next(r['raw'] for r in altered if r['event'] == 'result' and r['spec']['turn'] == name)
                        self.assertIn(old, raw['native'])
                        raw['native'] = raw['native'].replace(old, bad)
                        s.playback(altered, w.cycle(0), pair, 'fixture', 0)
                self.assertEqual(s.fail_engine(f)['identity'], pair['engine'])
                self.assertIsNone(sentinel.poll())
            finally:
                g.scope_kill(unit)
                if f.proc:
                    f.proc.wait(timeout=8)
                deadline = time.monotonic() + 4
                while group and _group_populated(group) and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertFalse(group and _group_populated(group))
                for proc in (pair or {}).values():
                    with self.assertRaises(FileNotFoundError):
                        _identity(proc['pid'])
                self.assertIsNone(sentinel.poll())
                sentinel.terminate()
                sentinel.wait(timeout=3)
                trace.out.close()


if __name__ == '__main__':
    unittest.main()
