#!/usr/bin/env python3
"""Offline #111 proof with an empty GPU namespace and the pinned CPU adapter."""

from copy import deepcopy
from pathlib import Path
import os
import subprocess as sp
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
                             'cgroup_peak_bytes': 72*g.GIB}.items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                g.guard({**baseline, field: value})
        with self.assertRaises(KeyError):
            g.guard({k: v for k, v in baseline.items() if k != 'vram_bytes'})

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

    def test_heartbeat_expiry_kills_only_named_scope(self):
        with tempfile.TemporaryDirectory() as st:
            m = g.Monitor(Path(st), None, 'fixture-owned.scope', None, None, time.monotonic() + 10)
            with patch.object(g, 'scope_kill') as kill:
                m.lease.start()
                m.lease.join(3)
                self.assertFalse(m.lease.is_alive())
                kill.assert_called_once_with('fixture-owned.scope')
                self.assertEqual(m.error, 'hardware heartbeat lost')


@unittest.skipUnless(os.environ.get('REDROCK_HY4_SOAK_CPU_TEST') == '1', 'requires pinned c34 CPU adapter and user cgroup')
class RealAdapterCPU(unittest.TestCase):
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
