"""Bounded CPU exercises. No accelerator, model, deployed adapter, or RAM checker is invoked."""

from copy import deepcopy
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import soak
import soak_evidence as e
import soak_workload as w

RAM_OK = 'ram: 40 passes of 14.0 GiB on the CPU, 8 threads, 39 s, 0 wrong blocks\n'


def sample(ns, pair=None):
    pids = [] if not pair else [pair[role]['pid'] for role in ('adapter', 'engine')]
    processes = [] if not pair else [dict(identity=pair[role], rss_bytes=e.MIB, private_bytes=100,
        mapped_file_shmem_rss_bytes=100, virtual_bytes=160, swap_bytes=0, read_bytes=101,
        write_bytes=9, threads=2, fds=7) for role in ('adapter', 'engine')]
    return {'begin_ns': ns, 'end_ns': ns+1, 'boottime_delta_ns': 0, 'host_swap_bytes': 0, 'available_bytes': 55*e.GIB,
            'free_bytes': 12*e.GIB, 'processes': processes, 'owned': pids,
            'group': {'controls': {'memory.max': e.RAM_CAP, 'memory.swap.max': 0, 'pids.max': 256},
                      'cgroup_current_bytes': e.MIB, 'cgroup_peak_bytes': e.MIB, 'cgroup_swap_bytes': 0,
                      'cgroup_io_stat': None, 'cgroup_memory_events': {'oom': 0, 'oom_kill': 0, 'max': 0},
                      'anon_bytes': 1024},
            'device': {'identity': e.DEVICE, 'uuid': e.GPU, 'used_bytes': e.MIB, 'util': 0, 'clients': []}}


class Fixture:
    def __init__(self, path):
        self.path = path
        self.ns = 100
        self.trace = e.Trace(path / 'trace.jsonl')
        self.phase = None
        self.pair = None
        self.log = None
        self.task = 0
        self.plan = {'mode': 'cpu-fixture', 'host': {'boot': 'cpu-only'}, 'command': ['/fake/adapter'],
                     'ram_command': ['/fake/never-run', 'fake-file', '14', '40', '8'],
                     'inputs': {role: {'path': f'/fake/{role}'} for role in ('adapter', 'engine')}}
        e.atomic(path / 'plan.json', self.plan)

    def emit(self, event, **fields):
        self.ns += 100
        with patch.object(e.time, 'monotonic_ns', return_value=self.ns):
            return self.trace.emit(event, phase=self.phase, **fields)

    def stage(self, name):
        self.phase = name
        self.emit('phase')

    def tick(self, increment=500_000_000):
        self.ns += increment
        p = self.pair if self.phase in ('warmup', 'window', 'first-reply') else None
        s = sample(self.ns-2, p)
        self.emit('sample', sample=s)
        return s

    def ready(self, pid, filename):
        self.pair = {'adapter': {'pid': pid, 'ppid': 42, 'start_ticks': pid, 'exe': '/fake/adapter'},
                     'engine': {'pid': pid+1, 'ppid': pid, 'start_ticks': pid+1, 'exe': '/fake/engine'}}
        self.log = self.path / filename
        self.log.touch()
        self.emit('ready', pair=self.pair, command=self.plan['command'], props={'chat_template': 'fixture',
                  'default_generation_settings': {'n_ctx': w.CONTEXT}})

    def respond(self, generator, *, wrong=False):
        spec, body = next(generator)
        while True:
            turn, mode = spec['turn'], spec['mode']
            at = self.emit('request', pair=self.pair, spec=spec)
            status, response, chunks, done, disconnected = 200, None, [], False, False
            offset = self.log.stat().st_size
            log = ''
            if mode == 'prepare':
                values = {'render-long': {'prompt': 'fixture ledger'}, 'tokenize-long': {'tokens': [17]*33000},
                          'delimiter': {'tokens': [3]}, 'tokenize-extension': {'tokens': [18, 19, 20]},
                          'tokenize-edit': {'tokens': [18, 19, 21]}}
                response = values[turn]
            elif mode == 'refusal':
                status, response = 400, {'error': {'type': 'exceed_context_size_error',
                                                    'n_prompt_tokens': w.CONTEXT+100, 'n_ctx': w.CONTEXT}}
            else:
                self.task += 1
                count, produced, reuse, finish = 40, 2, 0, 'stop'
                answer = {'after-refusal': 'accepted', 'after-prefill': 'recovered', 'after-decode': 'finished',
                          'extension': 'onward', 'edit': 'revised', 'tool-result': '739281'}.get(turn, 'ready')
                if wrong:
                    answer = 'wrong'
                if mode == 'completion':
                    count = len(body['prompt'])
                    reuse = {'extension': 33002, 'edit': 33004}.get(turn, 0)
                    chunks = [{'content': answer, 'tokens': [14, 3]}, {'stop': True, 'tokens': [],
                               'tokens_evaluated': count, 'tokens_predicted': produced}]
                elif mode == 'prefill':
                    produced, count, finish, disconnected = 0, 62000, 'cancel', True
                    chunks = [{'choices': [], 'prompt_progress': {'processed': 2048, 'total': count}}]
                elif mode == 'decode':
                    finish, disconnected = 'cancel', True
                    chunks = [{'choices': [{'delta': {'content': '1'}}]}]
                elif body.get('stream'):
                    chunks = [{'id': 'test', 'choices': [{'delta': {'content': answer}, 'finish_reason': None}]},
                              {'id': 'test', 'choices': [{'delta': {}, 'finish_reason': 'stop'}]},
                              {'id': 'test', 'choices': [], 'usage': {'prompt_tokens': count,
                                                                      'completion_tokens': produced}}]
                    done = True
                else:
                    message = {'role': 'assistant', 'content': answer}
                    choice = {'finish_reason': 'stop', 'message': message}
                    if mode == 'tool':
                        message['tool_calls'] = [{'id': 'tool-test', 'type': 'function', 'function': {
                            'name': 'lookup', 'arguments': '{"key":"redrock-check"}'}}]
                        choice['finish_reason'] = 'tool_calls'
                    response = {'choices': [choice], 'usage': {'prompt_tokens': count, 'completion_tokens': produced}}
                log = (f'task {self.task}: DONE produced={produced} prompt={count} prompt_ms=9.0 '
                       f'decode_ms={0 if mode == "prefill" else 8}.0 finish={finish} drafts=0/0 reused={reuse}\n')
                with self.log.open('a') as stream:
                    stream.write(log)
            lines = [(at+10+i, 'data: '+json.dumps(c)+'\n') for i, c in enumerate(chunks)]
            if done:
                lines.append((at+20, 'data: [DONE]\n'))
            raw = dict(http_start_ns=at+1, http_end_ns=at+50, native_observed_ns=at+55,
                       status=status, response=response, lines=lines, native=log,
                       log_byte_range=[offset, self.log.stat().st_size], disconnect_ns=at+40 if disconnected else None)
            self.emit('result', pair=self.pair, spec=spec, raw=raw)
            try:
                spec, body = generator.send(raw)
            except StopIteration as finished:
                return finished.value
            except ValueError:
                if wrong:
                    return
                raise

    def cleanup(self, *, bad=False):
        self.emit('cleanup', owned_left=[self.pair['engine']['pid']] if bad else [],
                  device_owned_left=[], known=[p['pid'] for p in self.pair.values()],
                  seconds=1, returncode=0, sample=self.tick())
        self.pair = None

    def record(self, *, wrong=False, early_fault=False, memory_difference=False, orphan=False, gap=False):
        self.emit('reservation', plan=w.digest(self.plan), attempt=self.path.name)
        start = self.emit('start', boot='cpu-only')
        self.stage('quiet')
        self.tick()
        self.emit('baseline', sample=self.tick())
        self.stage('verify')
        self.emit('pins', inputs=self.plan['inputs'])
        self.stage('opening')
        self.emit('ram', command=self.plan['ram_command'], output=RAM_OK, returncode=0)
        self.stage('launch')
        self.ready(100, 'soak.log')
        self.stage('warmup')
        self.tick()
        self.respond(w.cycle(0))
        self.stage('window')
        begin = self.emit('window-start')
        self.emit('cycle-start', pair=self.pair, cycle=1)
        occupancy = self.respond(w.cycle(1))
        idle = self.ns
        self.emit('cycle-end', cycle=1, pair=self.pair, occupancy=occupancy,
                  idle_since_ns=idle, sample=self.tick(3*e.NS if gap else e.NS))
        self.tick()
        if not early_fault:
            self.emit('window-seal', pair=self.pair, cycles=1, boundary_ns=begin)
        self.stage('fault')
        self.emit('fault', signal='SIGKILL', target=self.pair['engine'])
        self.cleanup(bad=orphan)
        self.stage('restart')
        self.ready(200, 'restart.log')
        self.stage('first-reply')
        self.tick()
        self.respond(w.first_reply(), wrong=wrong)
        self.stage('restart-cleanup')
        self.cleanup()
        self.stage('closing')
        output = RAM_OK.replace('0 wrong', '7 wrong') if memory_difference else RAM_OK
        self.emit('ram', command=self.plan['ram_command'], output=output, returncode=int(memory_difference))
        self.stage('finish')
        self.emit('end', started_ns=start, failure=None, clean=True,
                  logs={name:e.sha_file(self.path / name) for name in ('soak.log', 'restart.log')})
        e.atomic(self.path / 'receipt.json', {'hash': self.trace.tail, 'seq': self.trace.index-1})


class TestSoak(unittest.TestCase):
    def test_synthetic_replay_and_cpu_never_live(self):
        cases = [({}, True, 'passed'), ({'wrong': True}, False, 'passed'),
                 ({'early_fault': True}, False, 'unmeasured'), ({'memory_difference': True}, False, 'passed'),
                 ({'orphan': True}, False, 'passed'), ({'gap': True}, False, 'unmeasured')]
        for options, trusted, window in cases:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as name:
                path = Path(name)
                Fixture(path).record(**options)
                self.assertFalse(e.replay(path)['trusted'])  # no public fixture override
                with patch.multiple(e, validate_plan=lambda _: None, WINDOW=1, CYCLES=1, CADENCE=1, QUIET=.5,
                                    TEMPLATE=__import__('hashlib').sha256(b'fixture').hexdigest()):
                    report = e.replay(path)
                    self.assertEqual((report['trusted'], report['window']), (trusted, window), report.get('rejected'))
                    if not trusted:
                        continue
                    self.assertEqual(report, e.replay(path))
                    with (path / 'restart.log').open('a') as raw:
                        raw.write('corruption')
                    self.assertFalse(e.replay(path)['trusted'])
                    trace = path / 'trace.jsonl'
                    trace.write_bytes(trace.read_bytes()[:-2])
                    self.assertFalse(e.replay(path)['trusted'])

    def test_guard_and_baseline(self):
        s = sample(1)
        self.assertIsNone(e.guard(s, [], quiet=True))
        s['device']['clients'] = [{'pid': 15, 'type': 'G', 'sm': 0}]
        self.assertIsNone(e.guard(s, []))
        s['device']['clients'][0]['type'] = 'C'
        self.assertEqual(e.guard(s, []), 'contended')
        self.assertIsNone(e.guard(s, [15]))
        s['device']['used_bytes'] = e.VRAM_TRIP
        self.assertEqual(e.guard(s, [15]), 'vram')
        s['device']['used_bytes'] = 1
        s['group']['cgroup_swap_bytes'] = 4096
        self.assertEqual(e.guard(s, [15]), 'memory')
        del s['group']['controls']['memory.max']
        with self.assertRaisesRegex(ValueError, 'controls'):
            e.guard(s, [15])
        with self.assertRaisesRegex(ValueError, 'missing GPU'):
            soak.pmon_used(0, '# no rows')
        self.assertEqual(soak.pmon_used(0, '0 - - - - - - - - - -'), [])
        baseline = sample(1)
        moved = deepcopy(baseline)
        moved['group']['anon_bytes'] += e.HOST_BASELINE + 1
        self.assertFalse(e.match_baseline(baseline, moved))

    def test_missing_telemetry_stops_only_owned_cpu_child(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)/'001'
            path.mkdir()
            trace = e.Trace(path/'trace.jsonl')
            child = subprocess.Popen(['/usr/bin/sleep', '3'])
            foreign = subprocess.Popen(['/usr/bin/sleep', '3'])
            try:
                with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                    job = soak.Job(path, {}, trace, time.monotonic_ns())
                job.proc = child
                with patch.object(job, 'get_sample', side_effect=OSError('counter unavailable')):
                    job.monitor()
                self.assertEqual(child.wait(timeout=1), -9)
                self.assertIsNone(foreign.poll())
                row, = e.rows(trace.path)
                self.assertEqual((row['event'], row['reason']), ('guard-error', 'telemetry-missing'))
            finally:
                child.terminate()
                foreign.terminate()
                child.wait(timeout=1)
                foreign.wait(timeout=1)

    def test_durable_reservation_and_retention(self):
        e.check_budget(10, 1, e.SLOT_BYTES)
        for args in ((e.TOTAL-e.BATCH+1, 0, 0), (0, e.SLOTS, 0), (0, 0, e.RETAIN-e.SLOT_BYTES+1)):
            with self.assertRaises(ValueError):
                e.check_budget(*args)
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)/'001'
            directory.mkdir()
            t = e.Trace(directory/'trace.jsonl')
            t.emit('reservation', attempt='001')
            start = t.emit('start')
            with self.assertRaises(FileNotFoundError):
                e.account(directory)
            t.emit('end', started_ns=start, clean=True, failure='contended')
            e.atomic(directory/'receipt.json', {'hash': t.tail, 'seq': t.index-1})
            self.assertGreaterEqual(e.account(directory), 1)
            self.assertEqual(soak.footprint(directory.parent)[0], [directory])
            (directory/'extraneous').touch()
            with self.assertRaisesRegex(ValueError, 'unexpected retained'):
                soak.footprint(directory.parent)

    def test_submission_never_starts_without_plan_and_preserves_ambiguous_submission(self):
        with tempfile.TemporaryDirectory() as name:
            location = Path(name)
            root, manifest = location/'campaign', location/'plan.json'
            plan = {'mode': 'cpu-fixture'}
            e.atomic(manifest, plan)
            with patch.object(soak, 'CAMPAIGN', root), patch.object(e, 'validate_plan'), \
                    patch.object(soak, 'freeze', return_value=plan), patch.object(soak, 'command') as command:
                with self.assertRaisesRegex(ValueError, 'not authorized'):
                    soak.submit(root, manifest, 'wrong digest', 1024)
                command.assert_not_called()
                self.assertEqual(e.account(root/'001'), 0)
                command.side_effect = ['inactive', subprocess.TimeoutExpired('systemd-run', 15)]
                with self.assertRaises(subprocess.TimeoutExpired):
                    soak.submit(root, manifest, w.digest(plan), 1024)
                args = command.call_args.args[0]
                for guard in ('--no-block', 'WatchdogSec=3s', 'MemorySwapMax=0', f'MemoryMax={e.RAM_CAP}'):
                    self.assertIn(guard, args)
                self.assertFalse((root/'002'/'receipt.json').exists())
                with self.assertRaises(FileNotFoundError):
                    e.account(root/'002')

    def test_ram_signatures_and_direct_read(self):
        self.assertTrue(e.integrity(RAM_OK, 0))
        for output, code in ((RAM_OK, 1), ('ram: NOT CHECKED: missing\n', 2), (RAM_OK.replace('40', '4'), 0),
                             (RAM_OK.replace('0 wrong', '1 wrong'), 0), (RAM_OK[:-1], 0)):
            self.assertFalse(e.integrity(output, code))
        # Bounded fake disk file; Btrfs on z20 supports O_DIRECT, including the unaligned final tail handling.
        with tempfile.TemporaryDirectory(dir=Path.home()) as name:
            path = Path(name)/'pin'
            path.write_bytes(b'abc'*3001)
            self.assertEqual(soak.direct_hash(path, path.stat().st_size, time.monotonic()+2, lambda: None),
                             e.sha_file(path))

    def test_bounded_http_cancel(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                self.wfile.write(b'data: {"prompt_progress":{"processed":2,"total":5}}\n\n')
            def log_message(self, *_):
                pass
        fixture = type('Client', (), {'check': lambda _: None})()
        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            handle = threading.Thread(target=server.handle_request)
            handle.start()
            with patch.object(e, 'PORT', server.server_port):
                data = soak.Job.http(fixture, '/fixture', {'stream': True}, 'prefill', timeout=1)
            handle.join(timeout=2)
        self.assertIsNotNone(data['disconnect_ns'])
        self.assertEqual(len(data['lines']), 1)

    def test_sandbox_cannot_create_or_truncate(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            present = directory/'present'
            present.write_text('leave me alone')
            for path in (present, directory/'new'):
                child = subprocess.run([sys.executable, '-B', '-c',
                    'from soak import sandbox_exec; import sys; sandbox_exec(["/usr/bin/truncate", "-s", "0", sys.argv[1]])',
                    str(path)], cwd=Path(__file__).parent, capture_output=True, timeout=5)
                self.assertNotEqual(child.returncode, 0)
                self.assertIn(b'Permission denied', child.stderr)
            self.assertEqual(present.read_text(), 'leave me alone')
            self.assertFalse((directory/'new').exists())


if __name__ == '__main__':
    unittest.main()
