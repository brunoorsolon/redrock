"""Bounded CPU exercises. No accelerator, model, deployed adapter, or RAM checker is invoked."""

from contextlib import contextmanager
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import stat
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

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
            'device': {'identity': e.DEVICE, 'uuid': e.GPU, 'used_bytes': e.MIB, 'observed_ns': ns, 'activity': [0]*6, 'pcie_mb_s': [0, 0], 'clients': []}}


class Fixture:
    def __init__(self, path):
        self.path = path
        self.ns = 100
        self.trace = e.Trace(path / 'trace.jsonl')
        self.phase = None
        self.pair = None
        self.log = None
        self.task = 0
        self.number = 0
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

    def tick(self, increment=500_000_000, *, busy=False):
        self.ns += increment
        p = self.pair if self.phase in ('cache-preflight', 'warmup', 'window', 'first-reply', 'diagnostic') else None
        s = sample(self.ns-2, p)
        if self.plan.get('cpu_closure'):
            if self.phase in e.CPU_CLOSURE_PHASES:
                s['device'] = None
            elif self.phase == 'diagnostic-cleanup':
                s['device']['activity'][0] = 6
                s['post_gpu_activity'] = 'contended'
        if busy:
            s['device']['pcie_mb_s'] = [0, 11]
            s['pre_admission_activity'] = 'contended'
        self.emit('sample', sample=s)
        return s

    def ready(self, pid, filename):
        witness = self.tick()['begin_ns'] if self.plan.get('admission') else None
        self.server_payload = self.emit('payload', role='command', witness_ns=witness, scope_pids=[], port_checked=e.PORT)
        self.pair = {'adapter': {'pid': pid, 'ppid': 42, 'start_ticks': pid, 'exe': '/fake/adapter'},
                     'engine': {'pid': pid+1, 'ppid': pid, 'start_ticks': pid+1, 'exe': '/fake/engine'}}
        self.log = self.path / filename
        self.log.touch()
        self.emit('ready', pair=self.pair, command=self.plan['command'], startup='', startup_bytes=0, props={'chat_template': 'fixture',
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
                values = {'render-long': {'prompt': 'fixture ledger'}, 'tokenize-long': {'tokens': [17]*31241},
                          'render-prefill': {'prompt': 'fixture prefill'}, 'tokenize-prefill': {'tokens': [17]*62000},
                          'delimiter': {'tokens': [3]}, 'tokenize-extension': {'tokens': [18, 19, 20]},
                          'tokenize-edit': {'tokens': [18, 19, 21]},
                          **{k: {'prompt': '<|im_end|>\n<|im_start|>user\nReply with exactly: '+word+f' {self.number:03d}'}
                             for k, word in [('render-extension', 'onward'), ('render-edit', 'revised')]}}
                response = values[turn]
            elif mode == 'refusal':
                status, response = 400, {'error': {'type': 'exceed_context_size_error',
                                                    'n_prompt_tokens': w.CONTEXT+100, 'n_ctx': w.CONTEXT}}
            else:
                self.task += 1
                count, produced, reuse, finish = 40, 2, 0, 'stop'
                answer = {'after-refusal': 'accepted', 'after-prefill': 'recovered', 'after-decode': 'finished',
                          'extension': 'onward', 'edit': 'revised', 'tool-result': '739281'}.get(turn, 'ready')
                if turn == 'tool-result':
                    answer = str(int(answer) + self.number)
                elif turn not in ('first-reply', 'tool-call'):
                    answer += f' {self.number:03d}'
                if 'rubric' in spec:
                    answer = spec['rubric'] or 'not scored'
                if wrong or self.plan.get('workload') == e.ce.WORKLOAD and turn == 'format':
                    answer = 'wrong'
                if mode == 'completion':
                    count = len(body['prompt'])
                    reuse = {'extension': 31243, 'edit': 31245}.get(turn, 0)
                    if turn.startswith('reused-'):
                        reuse = 33000
                    produced = min(produced, body['n_predict'])
                    ids = [14, 3][:produced]
                    if turn in ('pin-cold-edit', 'pin-rewind-edit'):
                        ids = e.ce.EDIT_REFERENCE
                        produced, answer = len(ids), 'revised 001'
                    if turn == 'pin-rewind-extension':
                        reuse = 33850
                    if turn == 'pin-rewind-edit':
                        reuse = 0 if self.plan.get('test_cold_fallback') else 32768
                    chunks = [{'content': answer, 'tokens': ids}, {'stop': True, 'tokens': [],
                               'tokens_evaluated': count, 'tokens_predicted': produced, 'stop_type': 'eos'}]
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
                    if mode == 'tool' and ('rubric' not in spec or self.plan.get('test_tool_call')):
                        message['tool_calls'] = [{'id': 'tool-test', 'type': 'function', 'function': {
                            'name': 'lookup', 'arguments': '{"key":"redrock-check"}'}}]
                        choice['finish_reason'] = 'tool_calls'
                    response = {'choices': [choice], 'usage': {'prompt_tokens': count, 'completion_tokens': produced}}
                limit = body.get('max_tokens', body.get('n_predict'))
                log = (f'task {self.task}: GEN {limit} prompt={count} n_predict={limit}\n'
                       f'task {self.task}: DONE produced={produced} prompt={count} prompt_ms=9.0 '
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

    def cleanup(self, *, bad=False, stale=False):
        selected = self.tick()
        if stale:
            for _ in range(5):
                self.tick()
        self.cleanup_ns = self.emit('cleanup', server_payload=self.server_payload,
                  owned_left=[self.pair['engine']['pid']] if bad else [],
                  device_owned_left=[], known=[p['pid'] for p in self.pair.values()],
                  seconds=1, returncode=0, sample=selected)
        self.pair = None

    def record(self, *, wrong=False, early_fault=False, memory_difference=False, orphan=False, gap=False, extra_tail=False, final_vram=None, missing_final=False, teardown_vram=False,
               stale_cleanup=False, stale_closing=False, short_quiet=False, use_prequiet=False):
        reservation = self.emit('reservation', plan=w.digest(self.plan), attempt=self.path.name)
        start = self.emit('start', boot='cpu-only')
        verify_first = self.plan.get('admission') == e.VERIFY_FIRST
        if verify_first:
            self.stage('verify')
            verify = self.tick(busy=True)['begin_ns']
            self.emit('pins', inputs=self.plan['inputs'])
        self.stage('quiet')
        self.tick()
        if verify_first:
            self.tick(busy=True)
            if not short_quiet:
                self.tick()
        self.emit('baseline', sample=self.tick())
        if not verify_first:
            self.stage('verify')
            self.emit('pins', inputs=self.plan['inputs'])
        self.stage('opening')
        witness = (verify if use_prequiet else self.tick()['begin_ns']) if verify_first else None
        self.emit('payload', role='ram_command', witness_ns=witness, scope_pids=[])
        self.emit('ram', command=self.plan['ram_command'], output=RAM_OK, returncode=0)
        self.stage('launch')
        self.ready(100, 'soak.log')
        if self.plan.get('workload') == 'diagnostic-002':
            self.stage('diagnostic')
            self.tick()
            self.respond(w.diagnostic(self.plan['historical']))
            self.stage('diagnostic-cleanup')
            self.cleanup(stale=stale_cleanup)
        else:
            self.endurance(wrong, early_fault, orphan, gap)
        self.stage('closing')
        witness = self.tick()['begin_ns'] if self.plan.get('cpu_closure') else None
        if stale_closing:
            for _ in range(5):
                self.tick()
        self.emit('payload', role='ram_command', cleanup_ns=self.cleanup_ns, witness_ns=witness)
        output = RAM_OK.replace('0 wrong', '7 wrong') if memory_difference else RAM_OK
        self.emit('ram', command=self.plan['ram_command'], output=output, returncode=int(memory_difference))
        self.stage('finish')
        if teardown_vram:
            self.emit('guard-error', reason='contended', detail='foreign activity')
            self.emit('trip-teardown', device=dict(sample(self.ns)['device'], used_bytes=e.VRAM_LIMIT), complete=False)
        elif not missing_final:
            if final_vram is None:
                final = self.tick()
            else:
                final = sample(self.ns+1)
                final['device']['used_bytes'] = final_vram
                self.emit('sample', sample=final)
            self.emit('device-final', sample_ns=final['begin_ns'], scope_pids=[])
        if extra_tail:
            with (self.path/'restart.log').open('a') as raw:
                raw.write('task 999: GEN 32 prompt=66 n_predict=32\n')
        self.emit('end', started_ns=start, reservation_ns=reservation, failure=None, clean=True,
                  logs=e.log_digests(self.path))
        e.atomic(self.path / 'receipt.json', {'hash': self.trace.tail, 'seq': self.trace.index-1})

    def endurance(self, wrong, early_fault, orphan, gap):
        corrected = self.plan.get('workload') == e.ce.WORKLOAD
        graded = corrected or self.plan.get('workload') == 'endurance'
        if corrected:
            self.stage('cache-preflight')
            self.tick()
            self.respond(e.ce.challenge(self.plan['historical']), wrong=self.plan.get('test_cold_fallback', False))
        self.stage('warmup')
        self.tick()
        self.respond(w.cycle(0, graded=graded, representative=corrected))
        self.stage('window')
        begin = self.emit('window-start')
        self.emit('cycle-start', pair=self.pair, cycle=1)
        self.number = 1
        occupancy = self.respond(w.cycle(1, graded=graded, representative=corrected))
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
        self.respond(w.first_reply(graded=graded), wrong=wrong)
        self.stage('restart-cleanup')
        self.cleanup()


class TestSoak(unittest.TestCase):
    def test_corrected_report_coverage_and_no_artifact_promotion(self):
        for tool, fallback in ((True, False), (False, False), (True, True)):
            with self.subTest(tool=tool, fallback=fallback), tempfile.TemporaryDirectory() as name:
                path = Path(name)/'011'
                path.mkdir()
                fx = Fixture(path)
                fx.plan.update(workload=e.ce.WORKLOAD, cpu_closure=1, qualified_engine={'binary': '/fixture'},
                               test_tool_call=tool, test_cold_fallback=fallback,
                               limits={'CADENCE': 1, 'PHASE_SECONDS': {'cache-preflight': 550}},
                               historical={k: [17]*33871 for k in e.ce.HISTORY})
                (path/'plan.json').unlink()
                e.atomic(path/'plan.json', fx.plan)
                fx.record()
                with patch.object(e.ce, 'prerequisites'), patch.multiple(e, validate_plan=lambda _: None,
                        placement=lambda _: None, WINDOW=1, CYCLES=1, QUIET=.5,
                        TEMPLATE=__import__('hashlib').sha256(b'fixture').hexdigest()):
                    report = e.replay(path)
                    self.assertEqual(report['trusted'], not fallback, report.get('rejected'))
                    verdicts = report['verdicts']
                    self.assertEqual(verdicts['numeric_fidelity']['status'], 'unproven')
                    self.assertEqual(verdicts['engine_protocol_cache']['status'], 'pass' if tool and not fallback else 'unproven')
                    self.assertEqual(verdicts['operational_stability']['status'], 'incomplete' if fallback else 'pass')
                    if not fallback:
                        self.assertEqual(verdicts['model_capability']['coverage']['early']['format']['fresh']['miss'], 1)
                        self.assertNotIn('pin-cold-edit', verdicts['model_capability']['coverage']['warmup'])
                self.assertIsNone(verdicts['model_capability']['grade'])
        fake = dict(workload='diagnostic-002', trusted=True, window='passed', restart='passed', final_binary_cache='passed')
        self.assertEqual(e.ce.verdicts(fake)['operational_stability']['status'], 'incomplete')

    def test_cache_preflight_mismatch_blocks_retry_even_after_clean_closure(self):
        for error, reason in ((e.ce.PreflightMismatch('wrong reuse'), e.ce.PREFLIGHT_MISMATCH),
                              (soak.Stop('contended'), 'contended')):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as name:
                path = Path(name)/'011'
                path.mkdir()
                fx = Fixture(path)
                job = Mock(plan={'workload': e.ce.WORKLOAD, 'historical': {}},
                           workload=Mock(side_effect=error))
                with self.assertRaisesRegex(soak.Stop, reason):
                    soak.run_endurance(job, None, [])
                job.stage.assert_called_once_with('cache-preflight')
                start_ref = fx.emit('reservation', attempt=path.name, plan=w.digest(fx.plan), boot='cpu-only')
                started = fx.emit('start', boot='cpu-only')
                fx.stage('opening')
                fx.emit('payload', role='ram_command')
                fx.emit('ram', command=fx.plan['ram_command'], output=RAM_OK, returncode=0)
                fx.stage('launch')
                fx.ready(100, 'soak.log')
                fx.stage('cache-preflight')
                fx.emit('failure', reason=reason, detail=str(error))
                fx.stage('abort')
                fx.cleanup()
                fx.stage('closing')
                fx.emit('payload', role='ram_command', cleanup_ns=fx.cleanup_ns)
                fx.emit('ram', command=fx.plan['ram_command'], output=RAM_OK, returncode=0)
                # A later guard can override the end reason, not the earlier observed failure.
                fx.emit('end', started_ns=started, reservation_ns=start_ref, clean=True,
                        failure='contended', logs=e.log_digests(path))
                e.atomic(path/'receipt.json', {'hash': fx.trace.tail, 'seq': fx.trace.index-1})
                if reason == e.ce.PREFLIGHT_MISMATCH:
                    with self.assertRaisesRegex(ValueError, 'confirmed cache preflight mismatch'):
                        e.account(path, require_failure=True)
                else:
                    self.assertGreater(e.account(path, require_failure=True), 0)

    def test_operational_failure_is_distinct_from_missing_evidence(self):
        report = {'workload': e.ce.WORKLOAD, 'trusted': False, 'window': 'passed', 'restart': 'passed',
                  'final_binary_cache': 'passed', 'model_quality': {'early': {'format': {'fresh': {'pass': 1}}}}}
        verdicts = e.ce.verdicts(report)
        self.assertEqual(verdicts['operational_stability']['status'], 'incomplete')
        self.assertEqual(verdicts['model_capability']['evidence'], 'untrusted (partial or missing)')
        self.assertEqual(verdicts['engine_protocol_cache']['status'], 'unproven')
        for field, reason in (('vram_events', 'vram-limit'), ('failure_events', 'memory'),
                              ('failure_events', 'phase-stall'), ('failure_events', 'restart-process-exit')):
            row = e.ce.verdicts(dict(report, evidence_sealed=True, **{field: [{'reason': reason}]}))['operational_stability']
            self.assertEqual((row['status'], row['observed_failures'], row['evidence']),
                             ('observed failure', [reason], 'untrusted (sealed)'))

    def test_corrected_wrong_target_and_unbound(self):
        with patch.multiple(e.ce, SOURCE='', ENGINE_PR='', SHA=''), patch.object(soak, 'cuda_nodes') as cuda:
            with self.assertRaisesRegex(ValueError, 'not bound'):
                soak.freeze(e.ce.WORKLOAD)
            cuda.assert_not_called()
        for sha in (e.ce.DIAGNOSTIC_SHA, e.PIN['engine'][1]):
            with patch.multiple(e.ce, SOURCE='a'*40, ENGINE_PR='https://github.com/brunoorsolon/redrock/pull/136', SHA=sha):
                with self.assertRaisesRegex(ValueError, 'artifact cannot qualify'):
                    e.ce.engine_pin(e.PIN['engine'][1])
        with patch.multiple(e.ce, SOURCE='a'*40, ENGINE_PR='https://github.com/brunoorsolon/redrock/pull/136', SHA='b'*64):
            pin = e.ce.engine_pin(e.PIN['engine'][1])
            bad = dict(workload=e.ce.WORKLOAD, cpu_closure=1, admission=e.VERIFY_FIRST, qualified_engine=pin,
                       prerequisite_receipts=e.ce.RECEIPTS, inputs={'engine': {'path': '/tmp/not-qualified'}})
            with self.assertRaisesRegex(ValueError, 'wrong corrected endurance target'):
                e.validate_plan(bad)
        for mode, slot in ((e.ce.WORKLOAD, '010'), ('diagnostic-002', '011')):
            with self.assertRaisesRegex(ValueError, 'evidence slot'):
                soak.workload_slot({'workload': mode}, Path(slot))
        with tempfile.TemporaryDirectory() as name:
            (Path(name)/'008').mkdir()
            with self.assertRaisesRegex(ValueError, 'independently reviewed evidence changed'):
                e.ce.prerequisites(Path(name))

    def test_diagnostic_and_graded_endurance_remain_separate(self):
        for mode, warm in (('diagnostic-002', False), ('diagnostic-002', True), ('endurance', False)):
            with self.subTest(mode=mode, warm=warm), tempfile.TemporaryDirectory() as name:
                path = Path(name)
                fx = Fixture(path)
                fx.plan['workload'] = mode
                if mode == 'diagnostic-002':
                    fx.plan.update(head=soak.DIAGNOSTIC_HEAD, source=soak.sources() | soak.DIAGNOSTIC_SOURCES,
                                   limits=e.limits('diagnostic-002'))
                    fx.plan['historical'] = {'edit': [17]*33001, 'extension': [17]*33000+[20], 'historical_lines': []}
                    if warm:
                        fx.plan['cpu_closure'] = 1
                        fx.plan['historical']['long'] = [17]*33000
                (path/'plan.json').unlink()
                e.atomic(path/'plan.json', fx.plan)
                fx.record(wrong=mode == 'endurance')
                with patch.multiple(e, validate_plan=lambda _: None, placement=lambda _: None, WINDOW=1, CYCLES=1,
                                    CADENCE=1, QUIET=.5, TEMPLATE=__import__('hashlib').sha256(b'fixture').hexdigest()):
                    report = e.replay(path)
                self.assertTrue(report['trusted'], report.get('rejected'))
                if mode == 'diagnostic-002':
                    self.assertEqual((report['window'], report['restart']), ('unmeasured', 'unmeasured'))
                    self.assertEqual(report['cache_correctness'], 'matched on repeated probes')
                    on_disk = e.read_json((path/'plan.json').read_bytes())
                    self.assertTrue(soak.compatible_diagnostic(on_disk, soak.sources()))
                    self.assertFalse(e.diagnostic_clears_endurance([report]))
                    if warm:
                        self.assertTrue(report['post_measurement_gpu_activity'])
                        self.assertFalse(report['cache_diagnostic']['historical_reuse_reproduced'])
                        self.assertEqual(len([p for p in report['diagnostic_precursors']
                                              if p['turn'].startswith('warm-long-')]), 2)
                else:
                    self.assertEqual((report['window'], report['restart']), ('passed', 'passed'))
                    self.assertEqual(report['model_quality']['early']['tool-result']['incomparable']['skipped_tool_miss'], 1)
                    self.assertEqual(report['model_quality']['first-reply']['first-reply']['fresh']['miss'], 1)
                    fmt = report['quality_progression']['format-gold-followup/fresh'][0]
                    self.assertTrue(fmt['elapsed_s'] > 0 and fmt['cycle'] == 1 and fmt['grade'] == 'pass')
                    self.assertTrue(any(f[:2] == ['format-gold-followup', 'fresh'] for f in report['quality_followup']))

    def test_003_reconciliation_is_exact_and_never_a_replay_pass(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)/'003'
            path.mkdir()
            for filename in e.RECONCILED_003:
                (path/filename).write_text(filename)
            with patch.object(e, 'RECONCILED_003', {p.name: e.sha_file(p) for p in path.iterdir()}):
                self.assertEqual(e.account(path, diagnostic_retry=True), 237)
                self.assertFalse(e.replay(path)['trusted'])
                with self.assertRaises(ValueError):
                    e.account(path)
                (path/'soak.log').write_text('changed')
                with self.assertRaises(ValueError):
                    e.account(path, diagnostic_retry=True)

    def test_frozen_cadence_compatibility_and_trace_forecast(self):
        self.assertEqual(e.limits('diagnostic-002')['CADENCE'], 60)
        self.assertEqual(e.limits('endurance')['CADENCE'], 90)
        self.assertEqual({k:v for k,v in e.limits('endurance').items() if k != 'CADENCE'},
                         {k:v for k,v in e.limits('diagnostic-002').items() if k != 'CADENCE'})
        current = soak.sources()
        plan = dict(workload='diagnostic-002', head=soak.DIAGNOSTIC_HEAD, source=current | soak.DIAGNOSTIC_SOURCES)
        self.assertTrue(soak.compatible_diagnostic(plan, current))
        self.assertFalse(soak.compatible_diagnostic(dict(plan, head='unknown'), current))
        self.assertFalse(soak.compatible_diagnostic(dict(plan, source={}), current))
        cycles = -(-e.WINDOW // e.ENDURANCE_CADENCE)
        estimate = cycles*(1070913-97266+361000) + 239*e.MIB//10
        self.assertEqual(cycles, 80)
        self.assertGreater(e.FILE_BYTES-estimate, 60*e.MIB)

    def test_terminal_mismatch_is_not_a_quality_miss(self):
        driver = w.exchange('edit', '/completion', w.completion_body([1]), 'completion',
                            answer='target', graded=True, match_terminal=True)
        next(driver)
        log = ('task 3: GEN 32 prompt=1 n_predict=32\ntask 3: DONE produced=1 prompt=1 '
               'prompt_ms=1.0 decode_ms=1.0 finish=length drafts=0/0 reused=0\n')
        with self.assertRaisesRegex(ValueError, 'terminal mismatch'):
            driver.send({'native': log,
                         'response': None, 'status': 200, 'lines': [[1, 'data: {"content":"off rubric","tokens":[2]}'],
                         [2, 'data: {"stop":true,"tokens_evaluated":1,"tokens_predicted":1,"stop_type":"eos"}']]})
        driver = w.exchange('boundary', w.CHAT, w.chat('test'), 'chat', answer='target', graded=True, match_terminal=True)
        next(driver)
        with self.assertRaisesRegex(ValueError, 'terminal mismatch'):
            driver.send({'native': log, 'status': 200, 'response': {
                'choices': [{'finish_reason': 'stop', 'message': {'content': 'off rubric'}}],
                'usage': {'prompt_tokens': 1, 'completion_tokens': 1}}})

    def test_repeated_reuse_miss_holds_endurance(self):
        def report(fresh, reused):
            probes = [{'turn': f'{lane}-{i}', 'prompt_digest': 'same', 'reused': count, 'finish': 'stop',
                       'packets': [{'tokens': [1]}], 'quality': q} for lane, count, values in
                      [('fresh', 0, fresh), ('reused', 33844, reused)] for i, q in enumerate(values)]
            return {'trusted': True, 'diagnostic': 'completed', 'cache_diagnostic': e.probe_summary(probes)}
        self.assertFalse(e.diagnostic_clears_endurance([]))
        self.assertFalse(e.diagnostic_clears_endurance([report(['pass']*2, ['pass','miss'])]))
        good = report(['pass']*2, ['pass']*2)
        good['cache_diagnostic']['historical_reuse_reproduced'] = True
        self.assertTrue(e.diagnostic_clears_endurance([good]))
        drop = report(['pass']*2, ['miss']*2)
        fresh1, fresh2, reused1, reused2 = drop['cache_diagnostic']['observations']
        interleaved = [fresh1, reused1, fresh2, reused2]
        for p in interleaved:
            first = 265 if p['turn'].startswith('fresh-') else 760
            p['packets'] = [{'tokens': [first]}]
        diagnostic = e.probe_summary(interleaved)
        self.assertEqual(diagnostic['first_differing_id'], {'index': 0, 'fresh': 265, 'reused': 760})
        reused2['packets'] = [{'tokens': [761]}]
        unstable = e.probe_summary(interleaved)
        self.assertEqual(unstable['status'], 'inconclusive divergence')
        self.assertNotIn('first_differing_id', unstable)
        self.assertFalse(e.diagnostic_clears_endurance([dict(drop, cache_diagnostic=diagnostic)]))

    def test_replay_rejects_stale_selected_witness_despite_new_samples(self):
        for fault, expected in (('stale_cleanup', 'baseline/ownership cleanup not verified'),
                                ('stale_closing', 'missing fresh CPU closing witness')):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as name:
                path = Path(name)
                fx = Fixture(path)
                fx.plan.update(workload='diagnostic-002', cpu_closure=1,
                    historical={'edit': [17]*33001, 'extension': [17]*33000+[20], 'historical_lines': []})
                (path/'plan.json').unlink()
                e.atomic(path/'plan.json', fx.plan)
                fx.record(**{fault: True})
                with patch.multiple(e, validate_plan=lambda _: None, placement=lambda _: None, QUIET=.5,
                                    TEMPLATE=__import__('hashlib').sha256(b'fixture').hexdigest()):
                    result = e.replay(path)
                self.assertFalse(result['trusted'])
                self.assertIn(expected, result['rejected'])

    def test_runtime_reacquires_stale_cleanup_sample_after_tail_scan(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                job = soak.Job(path, {}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
            job.phase = 'diagnostic-cleanup'
            job.server_payload = job.start
            now = time.monotonic_ns()
            stale, fresh = sample(now-3*e.NS), sample(now)
            job.last_sample = now
            with patch.object(job, 'scope_pids', return_value=[]), \
                    patch.object(job, 'witness', side_effect=[stale, fresh]) as witness, \
                    patch.object(e, 'check_log_tail'):
                job.cleanup(fresh)
            self.assertEqual(witness.call_count, 2)
            row, = e.rows(job.trace.path)
            self.assertEqual(row['sample'], fresh)

    def test_verify_first_replay_requires_continuous_quiet_and_fresh_payload_witness(self):
        for fault in (None, 'short_quiet', 'use_prequiet'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as name:
                path = Path(name)
                fx = Fixture(path)
                fx.plan.update(workload='diagnostic-002', admission=e.VERIFY_FIRST, cpu_closure=1,
                    historical={'edit': [17]*33001, 'extension': [17]*33000+[20], 'historical_lines': []})
                (path/'plan.json').unlink()
                e.atomic(path/'plan.json', fx.plan)
                fx.record(**({fault: True} if fault else {}))
                with patch.multiple(e, validate_plan=lambda _: None, placement=lambda _: None, QUIET=.5,
                                    TEMPLATE=__import__('hashlib').sha256(b'fixture').hexdigest()):
                    result = e.replay(path)
                self.assertEqual(result['trusted'], fault is None, result.get('rejected'))

    def test_pin_dependency_probe_serializes_with_monitor_scope_check(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                job = soak.Job(path, {}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
            job.phase = 'verify'
            checked = []

            def monitor_scope():
                if job.lock.acquire(blocking=False):
                    try:
                        checked.append(job.scope_pids())
                    finally:
                        job.lock.release()
                else:
                    checked.append('serialized')

            def loader(argv, *, timeout, env):
                self.assertEqual(argv, ['/usr/bin/ldd', '/cpu-fixture'])
                self.assertEqual(timeout, 1)
                self.assertEqual(env['CUDA_VISIBLE_DEVICES'], '')
                monitor = threading.Thread(target=monitor_scope)
                monitor.start()
                monitor.join(timeout=1)
                self.assertFalse(monitor.is_alive())
                return 'fixture dependencies'

            with patch.object(job, 'scope_pids', return_value=[]) as scope, \
                    patch.object(soak, 'command', side_effect=loader) as command:
                self.assertEqual(job.pin_dependencies('/cpu-fixture'), 'fixture dependencies')
                self.assertEqual(scope.call_count, 2)
                monitor_scope()
                self.assertEqual(checked, ['serialized', []])
                scope.side_effect = [[], [123]]
                with self.assertRaisesRegex(ValueError, 'after dependency verification'):
                    job.pin_dependencies('/cpu-fixture')
                scope.side_effect = None
                scope.return_value = [123]
                with self.assertRaisesRegex(ValueError, 'before dependency verification'):
                    job.pin_dependencies('/cpu-fixture')
                self.assertEqual(command.call_count, 2)

    def test_pre_admission_guard_keeps_hard_limits_and_never_grants_payload(self):
        s = sample(time.monotonic_ns())
        s['device']['pcie_mb_s'] = [0, 11]
        self.assertEqual(e.pre_admission_guard(s), (None, 'contended'))
        s['available_bytes'] = e.RAM_CAP + e.AVAILABLE_TRIP - 1
        self.assertEqual(e.pre_admission_guard(s), ('headroom', 'contended'))
        for limit, reason in ((e.VRAM_TRIP, 'vram-early-trip'), (e.VRAM_LIMIT, 'vram-limit-observed')):
            s['device']['used_bytes'] = limit
            self.assertEqual(e.pre_admission_guard(s), (reason, None))
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                job = soak.Job(path, {'admission': e.VERIFY_FIRST}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
            job.sample = sample(time.monotonic_ns())
            with patch.object(job, 'scope_pids', return_value=[]), patch.object(soak.sp, 'Popen') as spawn:
                for phase, role in (('opening', 'ram_command'), ('launch', 'command')):
                    job.phase = phase
                    with self.assertRaisesRegex(ValueError, 'fresh empty quiet admission'):
                        job.launch(role, subprocess.DEVNULL)
                spawn.assert_not_called()

    def test_synthetic_replay_and_cpu_never_live(self):
        cases = [({}, True, 'passed'), ({'wrong': True}, False, 'passed'),
                 ({'early_fault': True}, False, 'unmeasured'), ({'memory_difference': True}, False, 'passed'),
                 ({'orphan': True}, False, 'passed'), ({'gap': True}, False, 'unmeasured'),
                 ({'extra_tail': True}, False, 'passed'), ({'missing_final': True}, False, 'passed'),
                 ({'final_vram': e.VRAM_LIMIT+e.MIB}, False, 'passed'), ({'teardown_vram': True}, False, 'passed')]
        for options, trusted, window in cases:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as name:
                path = Path(name)
                Fixture(path).record(**options)
                self.assertFalse(e.replay(path)['trusted'])  # no public fixture override
                with patch.multiple(e, validate_plan=lambda _: None, placement=lambda _: None,
                                    WINDOW=1, CYCLES=1, CADENCE=1, QUIET=.5,
                                    TEMPLATE=__import__('hashlib').sha256(b'fixture').hexdigest()):
                    report = e.replay(path)
                    self.assertEqual((report['trusted'], report['window']), (trusted, window), report.get('rejected'))
                    if 'final_vram' in options or 'teardown_vram' in options:
                        self.assertEqual(report['vram_events'][0]['reason'], 'vram-limit-observed')
                    if 'teardown_vram' in options:
                        self.assertEqual(report['failure_events'][0]['reason'], 'contended')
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
        s['device']['clients'] = [{'pid': 15, 'type': 'G', 'activity': [0]*6}]
        self.assertIsNone(e.guard(s, []))
        s['device']['clients'][0]['type'] = 'C'
        self.assertIsNone(e.guard(s, []))
        s['device']['pcie_mb_s'] = [9, 0]
        self.assertEqual(e.guard(s, []), 'contended')
        self.assertIsNone(e.guard(s, [27]))  # verified passive foreign handle; the owned job can transfer
        s['device']['clients'][0]['activity'] = [None]*6
        self.assertEqual(e.guard(s, [27]), 'activity-unattributed')
        s['device']['pcie_mb_s'] = [0, 0]
        s['device']['activity'][0] = 75
        self.assertEqual(e.guard(s, [27]), 'activity-unattributed')
        s['device']['activity'][0] = 0
        s['device']['clients'][0]['activity'] = [0]*6
        s['device']['clients'][0]['activity'][3] = 1
        self.assertEqual(e.guard(s, []), 'contended')
        self.assertIsNone(e.guard(s, [15]))
        s['device']['used_bytes'] = e.VRAM_TRIP
        self.assertEqual(e.guard(s, [15]), 'vram-early-trip')
        s['device']['used_bytes'] = e.VRAM_LIMIT
        self.assertEqual(e.guard(s, []), 'vram-limit-observed')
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
                with patch.object(soak, 'device_memory', side_effect=OSError('counter unavailable')), \
                        patch.object(job, 'observe_trip_teardown'):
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

    def test_teardown_observes_limit_after_early_trip_even_with_missing_activity(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)/'001'
            path.mkdir()
            with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                job = soak.Job(path, {}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
            job.phase = 'launch'
            now = time.monotonic_ns()
            devices = [dict(sample(now+i)['device'], used_bytes=n) for i, n in enumerate((e.VRAM_TRIP, e.VRAM_LIMIT, e.MIB))]
            readings = [('0', dev, []) for dev in devices]
            with patch.object(soak, 'device_memory', side_effect=readings), \
                    patch.object(soak, 'device_details', side_effect=[OSError('pmon missing'), devices[-1]]) as details, \
                    patch.object(job, 'scope_pids', return_value=[]), patch.object(job, 'emergency_kill', return_value=[]) as kill, \
                    patch.object(e, 'INTERVAL', 0):
                job.monitor()
            kill.assert_called_once()
            self.assertEqual(details.call_count, 2)  # early trip did not wait for pmon
            first, breach, final = list(e.rows(job.trace.path))
            self.assertEqual(first['reason'], 'vram-early-trip')
            self.assertEqual(e.vram_trip(breach['device']), 'vram-limit-observed')
            self.assertFalse(breach['complete'])
            self.assertTrue(final['complete'])

    def test_limit_breach_survives_signal_failure_and_continues_teardown_evidence(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                job = soak.Job(path, {}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
            job.phase = 'launch'
            now = time.monotonic_ns()
            high = dict(sample(now)['device'], used_bytes=e.VRAM_LIMIT)
            low = sample(now+1)['device']
            job.targets = [{'pid': 11}, {'pid': 22}]
            with patch.object(soak, 'device_memory', side_effect=[('0', high, []), ('0', low, [])]), \
                    patch.object(soak, 'device_details', return_value=low), \
                    patch.object(soak, 'safe_signal', side_effect=[ValueError('identity mismatch'), True]) as sig, \
                    patch.object(job, 'scope_pids', return_value=[]), patch.object(soak, 'watchdog_ready') as watchdog:
                job.monitor()
            self.assertEqual([call.args[0]['pid'] for call in sig.call_args_list], [22, 11])
            watchdog.assert_not_called()
            guard, error, teardown = list(e.rows(job.trace.path))
            self.assertEqual((guard['reason'], guard['device']['used_bytes']), ('vram-limit-observed', e.VRAM_LIMIT))
            self.assertEqual((error['event'], error['pid']), ('signal-error', 22))
            self.assertEqual(teardown['event'], 'trip-teardown')
            self.assertTrue(job.incomplete)
            with self.assertRaisesRegex(soak.Stop, 'unclean-teardown'):
                job.cleanup(sample(now), abort=True)

    def test_manual_stop_kills_before_blockable_phase_append(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                job = soak.Job(path, {}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
            job.phase = 'launch'
            job.sample = sample(time.monotonic_ns())
            live = job.sample
            (path/'stop').touch()
            child = subprocess.Popen(['/usr/bin/sleep', '10'])
            job.proc = child
            real_emit = job.emit
            def append(event, **fields):
                if event == 'phase':
                    self.assertEqual(child.wait(timeout=1), -9)
                    self.assertEqual(job.phase, 'abort')
                    self.assertIsNone(job.sample)
                    job.stop_event.set()
                return real_emit(event, **fields)
            try:
                with patch.object(soak, 'device_memory', return_value=('0', live['device'], [])), \
                        patch.object(soak, 'device_details'), patch.object(job, 'get_sample', return_value=('launch', live)), \
                        patch.object(job, 'emit', side_effect=append):
                    job.monitor()
                self.assertEqual([r['event'] for r in e.rows(job.trace.path)], ['phase'])
            finally:
                child.kill()
                child.wait(timeout=1)

    def test_owned_zombie_is_idempotent_but_foreign_live_identity_is_not(self):
        proc = subprocess.Popen(['/usr/bin/sleep', '10'])
        try:
            ident = soak.identity(proc.pid)
            with self.assertRaisesRegex(ValueError, 'mismatched process'):
                soak.safe_signal(dict(ident, start_ticks=ident['start_ticks']+1), soak.signal.SIGKILL)
            self.assertTrue(soak.safe_signal(ident, soak.signal.SIGKILL))
            os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
            with patch.object(soak.select, 'select', return_value=([], [], [])):
                self.assertFalse(soak.safe_signal(ident, soak.signal.SIGKILL))
                with self.assertRaisesRegex(ValueError, 'mismatched process'):
                    soak.safe_signal(dict(ident, start_ticks=ident['start_ticks']+1), soak.signal.SIGKILL)
        finally:
            proc.kill()
            proc.wait(timeout=2)

    def test_retired_gpu_residue_is_only_owned_during_cleanup(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            group = path/soak.unit(path)
            group.mkdir()
            for k, v in {'memory.max': e.RAM_CAP, 'memory.swap.max': 0, 'pids.max': 256}.items():
                (group/k).write_text(str(v))
            (group/'memory.stat').write_text('anon 0\n')
            (group/'cgroup.procs').write_text('')
            child = subprocess.Popen(['/usr/bin/sleep', '10'])
            try:
                ident = dict(soak.identity(child.pid), exe='/fake/engine')
                child.kill()
                os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
                original = sample(time.monotonic_ns())
                original['device']['clients'] = [{'pid': child.pid, 'type': 'C', 'activity': [26,3,None,None,None,None]}]
                original['device']['pcie_mb_s'] = [0,19]
                with patch.object(soak, '_cgroup', return_value=group), patch.object(soak, '_group_usage', return_value=original['group']):
                    job = soak.Job(path, {}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
                    job.phase = 'diagnostic-cleanup'
                    job.targets = [ident]
                    _, residue = job.get_sample(original['device'], time.monotonic_ns())
                    retired = e.retired_gpu(residue, job.phase, job.targets)
                    self.assertEqual(retired, {child.pid})
                    self.assertIsNone(e.guard(residue, [], retired=retired))
                    self.assertEqual(e.guard(residue, []), 'contended')  # cannot witness closing
                    with self.assertRaisesRegex(ValueError, 'unverified retired'):
                        e.retired_gpu(residue, 'closing', job.targets)
                    residue['device']['clients'].append({'pid': child.pid+1, 'type': 'C', 'activity': [1]*6})
                    self.assertEqual(e.guard(residue, [], retired=retired), 'contended')
                    job.targets = [dict(ident, start_ticks=ident['start_ticks']+1)]
                    _, reused = job.get_sample(original['device'], time.monotonic_ns())
                    self.assertEqual(reused['retired_clients'], [])
                    job.targets = [ident]
                    child.wait(timeout=1)
                    quiet = sample(time.monotonic_ns())
                    with patch.object(job, 'scope_pids', return_value=[]), patch.object(job, 'witness', return_value=quiet):
                        job.cleanup(quiet)
                    self.assertEqual(job.cleaned_pids, [child.pid])
                    self.assertEqual(list(e.rows(job.trace.path))[-1]['event'], 'cleanup')
            finally:
                child.kill()
                child.wait(timeout=1)

    def test_foreign_activity_stops_owned_process_and_keeps_abort_monitor(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                job = soak.Job(path, {}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
            job.phase = 'diagnostic'
            job.server_payload = job.start
            child = subprocess.Popen(['/usr/bin/sleep', '10'])
            job.proc = child
            try:
                def reading():
                    now = time.monotonic_ns()
                    s = sample(now)
                    s['boottime_delta_ns'] = job.boottime_delta
                    s['device']['clients'] = [{'pid': child.pid+1, 'type': 'C', 'activity': [30]*6}]
                    return s
                samples = [reading(), reading()]
                def get_sample(*_):
                    if job.phase == 'abort':
                        self.assertEqual(child.wait(timeout=1), -9)
                        job.stop_event.set()
                    return job.phase, samples.pop(0)
                with patch.object(soak, 'device_memory', side_effect=lambda: ('0', samples[0]['device'], [])), \
                        patch.object(soak, 'device_details'), patch.object(job, 'get_sample', side_effect=get_sample), \
                        patch.object(soak, 'watchdog_ready'):
                    job.monitor()
                events = list(e.rows(job.trace.path))
                self.assertEqual([x['event'] for x in events], ['phase', 'measurement-guard', 'sample'])
                self.assertEqual(events[1]['observed_phase'], 'diagnostic')
                self.assertEqual(job.measurement_error, 'contended')
                self.assertEqual(events[2]['sample']['post_gpu_activity'], 'contended')
            finally:
                child.kill()
                child.wait(timeout=1)

    def test_cpu_closure_monitor_never_calls_gpu_accessor(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                job = soak.Job(path, {}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
            job.phase = 'closing'
            host = sample(time.monotonic_ns())
            host['device'] = None
            host['boottime_delta_ns'] = job.boottime_delta
            with patch.object(soak, 'device_memory', side_effect=AssertionError('unexpected GPU read')) as gpu, \
                    patch.object(job, 'get_sample', return_value=('closing', host)), \
                    patch.object(soak, 'watchdog_ready', side_effect=job.stop_event.set):
                job.monitor()
            gpu.assert_not_called()
            self.assertIsNone(job.error)
            self.assertIsNone(job.sample['device'])

    def test_cpu_closure_keeps_host_and_vram_guards(self):
        s = sample(10)
        s['device']['activity'][0] = 6
        self.assertEqual(e.guard(s, []), 'contended')
        self.assertIsNone(e.guard(s, [], cpu_closure=True))
        s['device']['clients'] = [{'pid': 34, 'type': 'C', 'activity': [30]*6}]
        self.assertEqual(e.guard(s, [12]), 'contended')
        self.assertFalse(e.post_measurement('diagnostic', s))
        self.assertIsNone(e.guard(s, [], cpu_closure=True))
        s['group']['cgroup_swap_bytes'] = 1
        self.assertEqual(e.guard(s, [], cpu_closure=True), 'memory')
        s['device']['used_bytes'] = e.VRAM_LIMIT
        self.assertEqual(e.guard(s, [], cpu_closure=True), 'vram-limit-observed')

    def test_hard_workload_failure_closes_after_verified_cleanup(self):
        for closing_out in (RAM_OK, RAM_OK.replace('0 wrong', '7 wrong'), 'warning\n'+RAM_OK, '', None):
            with self.subTest(closing_out=closing_out), tempfile.TemporaryDirectory() as name:
                phase_calls = []
                path = Path(name)/'001'
                path.mkdir()
                with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                    job = soak.Job(path, {'inputs': {}, 'ram_command': ['/fake']}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
                seen = sample(10*e.NS)
                later = sample(time.monotonic_ns())
                later['device']['activity'][0] = 6
                host_only = dict(later, device=None)
                denied = PermissionError('cannot verify scope')
                def scope():
                    if closing_out is None:
                        raise denied
                    return []
                def launch(*args):
                    out = RAM_OK if job.phase == 'opening' else closing_out
                    phase_calls.append(job.phase)
                    return subprocess.Popen([sys.executable, '-EsB', '-c', 'import sys; sys.stdout.write(sys.argv[1])', out],
                                            stdout=subprocess.PIPE)
                with patch.object(e, 'QUIET', .5), patch.object(soak, 'verify_pins'), patch.object(soak, 'inputs', return_value={}), \
                        patch.object(job, 'monitor'), patch.object(job, 'scope_pids', side_effect=scope), \
                        patch.object(job, 'connect'), patch.object(job, 'witness', side_effect=[seen, later, later, later, later, host_only, host_only]), \
                        patch.object(job, 'launch', side_effect=launch), \
                        patch.object(soak, 'run_endurance', side_effect=ValueError('bad native terminal')):
                    job.boot = threading.Thread(target=lambda: None)
                    failure, clean = soak.run_job(job)
                events = list(e.rows(job.trace.path))
                if closing_out is None:
                    self.assertEqual(phase_calls, ['opening'])
                    self.assertFalse(clean)
                    self.assertFalse(any(x.get('phase') == 'closing' for x in events))
                    continue
                self.assertEqual(phase_calls, ['opening', 'closing'])
                self.assertLess(next(x['seq'] for x in events if x['event']=='cleanup'),
                                next(x['seq'] for x in events if x['event']=='ram' and x['phase']=='closing'))
                self.assertEqual((failure, clean), ('workload-or-admission', True) if closing_out == RAM_OK
                                 else ('closing-integrity', False))
                self.assertFalse(any(x.get('phase') == 'restart' for x in events))

    def test_amended_plan_is_exact(self):
        inputs = {k: {'path': k, 'sha256': sha} for k, (_, sha) in e.PIN.items()}
        inputs['model']['size'] = 15537914144
        inputs['ngram'] = {'path': 'ngram', 'size': 40960917696, 'sha256': e.TABLE}
        plan = dict(schema=1, mode='live', workload='endurance', grant=e.GRANT, limits=e.limits('endurance'), vram_policy=e.VRAM_POLICY,
                    host={'name': 'z20'}, gpu=e.GPU, device=e.DEVICE, inputs=inputs,
                    command=e.command(inputs), ram_command=e.ram_command(inputs))
        plan['cuda_nodes'] = {path: dict(major=major, minor=minor, inode=i, device=1)
                              for i, (path, major, minor) in enumerate((('/dev/nvidia0', 195, 0),
                                  ('/dev/nvidiactl', 195, 255), ('/dev/nvidia-uvm', 234, 0)), 1)}
        e.validate_plan(plan)
        with self.assertRaisesRegex(ValueError, 'device path'):
            e.validate_plan(dict(plan, cuda_nodes={('/dev/null' if p == '/dev/nvidia0' else p): v
                                                   for p, v in plan['cuda_nodes'].items()}))
        for altered in (dict(plan, vram_policy='unbound'), dict(plan, limits=dict(e.limits(), VRAM_LIMIT=20*e.GIB))):
            with self.assertRaisesRegex(ValueError, 'authorized live envelope'):
                e.validate_plan(altered)

    def test_observation_gap_and_staleness(self):
        self.assertTrue(e.fresh_observation(e.NS, 3*e.NS, 4*e.NS))
        self.assertFalse(e.fresh_observation(e.NS, 3*e.NS+1, 4*e.NS))
        self.assertFalse(e.fresh_observation(e.NS, 2*e.NS, 4*e.NS+1))
        self.assertFalse(e.fresh_observation(e.NS, e.NS, e.NS))

    def test_actions_recheck_under_lock_and_trace_failure_cannot_skip_kill(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)/'001'
            path.mkdir()
            with patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)):
                job = soak.Job(path, {}, e.Trace(path/'trace.jsonl'), time.monotonic_ns())
            job.phase = 'launch'
            job.sample = {'begin_ns': time.monotonic_ns()}

            @contextmanager
            def interrupted():
                job.error = 'contended'
                yield

            with patch.object(job, 'lock', interrupted()), patch.object(soak.sp, 'Popen') as launch:
                with self.assertRaisesRegex(soak.Stop, 'contended'):
                    job.launch('command', subprocess.DEVNULL)
                launch.assert_not_called()
            job.error = None
            with patch.object(job, 'emit', side_effect=OSError('disk failed')), patch.object(job, 'emergency_kill', return_value=[]) as kill:
                with self.assertRaises(OSError):
                    job.trip(soak.Stop('contended'))
                kill.assert_called_once()
                self.assertIsNone(job.sample)
                self.assertEqual(job.error, 'contended')
            job.error = None
            job.targets = []
            with patch.object(job, 'witness'), patch.object(job, 'lock', interrupted()), patch.object(soak, 'safe_signal') as sig:
                with self.assertRaisesRegex(soak.Stop, 'contended'):
                    job.cleanup(sample(1), fault=True)
                sig.assert_not_called()

    def test_stop_during_payload_append_and_pre_exec(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            path = root/'001'
            path.mkdir()
            plan = {'workload': 'diagnostic-002', 'command': ['/fake'], 'ram_command': ['/fake-ram']}
            e.atomic(path/'plan.json', plan)
            trace = e.Trace(path/'trace.jsonl')
            boot = e.EPOCH.read_text().strip()
            trace.emit('reservation', attempt=path.name, plan=w.digest(plan), boot=boot)
            start = trace.emit('start', boot=boot)
            with patch.object(soak, 'CAMPAIGN', root), patch.object(soak, '_cgroup', return_value=Path('/sys/fs/cgroup')/soak.unit(path)), \
                    patch.object(e, 'validate_plan'):
                job = soak.Job(path, plan, trace, start)
                job.phase = 'launch'
                job.sample = sample(time.monotonic_ns())
                offset = trace.size
                emit = job.emit

                def late_stop(*args, **kwargs):
                    stamp = emit(*args, **kwargs)
                    (path/'stop').touch()
                    return stamp

                with patch.object(job, 'emit', side_effect=late_stop), patch.object(soak.sp, 'Popen') as launch:
                    with self.assertRaisesRegex(soak.Stop, 'stopped'):
                        job.launch('command', subprocess.DEVNULL)
                    launch.assert_not_called()
                with patch.object(soak, 'sandbox_exec') as execute:
                    with self.assertRaisesRegex(ValueError, 'stopped before exec'):
                        soak.pre_exec(path, offset, trace.tail)
                    execute.assert_not_called()
                    cleanup = emit('cleanup')
                    offset = trace.size
                    trace.emit('payload', phase='closing', role='ram_command', cleanup_ns=cleanup,
                               witness_ns=time.monotonic_ns())
                    soak.pre_exec(path, offset, trace.tail)
                    self.assertEqual(execute.call_args.args[0], plan['ram_command'])

    def test_refusal_preparation_and_cross_cycle_stale_reply(self):
        body = {'messages': [], 'max_tokens': 32}
        err = {'error': {'type': 'exceed_context_size_error', 'n_prompt_tokens': w.CONTEXT+100, 'n_ctx': w.CONTEXT}}
        bad = 'task 3: GEN 32 prompt=100 n_predict=32\n'
        for mode, status in (('refusal', 400), ('prepare', 200)):
            driver = w.exchange('turn', w.CHAT, body, mode)
            next(driver)
            with self.assertRaisesRegex(ValueError, 'dispatch'):
                driver.send({'native': bad, 'status': status, 'response': err})
        a, b = w.cycle(0), w.cycle(1)
        self.assertNotEqual(next(a)[0]['body_sha256'], next(b)[0]['body_sha256'])
        raw = {'native': bad.replace('prompt=100', 'prompt=40') + 'task 3: DONE produced=2 prompt=40 '
               'prompt_ms=1.0 decode_ms=1.0 finish=stop drafts=0/0 reused=0\n', 'response': None, 'status': 200,
               'lines': [[1, 'data: {"id":"x","choices":[{"delta":{"content":"ready 000"},"finish_reason":"stop"}]}'],
                         [2, 'data: {"id":"x","choices":[],"usage":{"prompt_tokens":40,"completion_tokens":2}}'],
                         [3, 'data: [DONE]']]}
        next_a, _ = a.send(raw)
        self.assertEqual(next_a['turn'], 'render-long')
        with self.assertRaisesRegex(ValueError, 'wrong reply'):
            b.send(raw)
        c = w.cycle(0)
        next(c)
        with self.assertRaisesRegex(ValueError, 'dispatch/terminal mismatch'):
            c.send(dict(raw, native=raw['native'].replace('task 3: GEN', 'task 4: GEN')))

    def test_model_quality_miss_does_not_mask_protocol_and_tool_is_inert(self):
        body = w.completion_body([1])
        raw = {'native': 'task 3: GEN 32 prompt=1 n_predict=32\ntask 3: DONE produced=1 prompt=1 '
                         'prompt_ms=1.0 decode_ms=1.0 finish=length drafts=0/0 reused=0\n',
               'response': None, 'status': 200, 'lines': [[1, 'data: {"content":"off rubric","tokens":[2]}'],
                   [2, 'data: {"stop":true,"tokens_evaluated":1,"tokens_predicted":1}']]}
        driver = w.exchange('edit', '/completion', body, 'completion', answer='expected', graded=True)
        spec, _ = next(driver)
        with self.assertRaises(StopIteration) as done:
            driver.send(raw)
        self.assertEqual(done.exception.value, ([2], 'off rubric'))
        self.assertEqual(w.quality(spec, raw), 'miss')
        self.assertFalse(w.tool_ok({'tool_calls': [{'id': 'safe', 'type': 'function',
            'function': {'name':'lookup','arguments':'{"key":"other"}'}}]}))
        self.assertEqual(e.probe_summary([])['status'], 'incomparable native reuse')

    def test_durable_reservation_and_retention(self):
        e.check_retention(1, e.SLOT_BYTES)
        for args in ((e.SLOTS, 0), (0, e.RETAIN-e.SLOT_BYTES+1)):
            with self.assertRaises(ValueError):
                e.check_retention(*args)
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)/'001'
            directory.mkdir()
            t = e.Trace(directory/'trace.jsonl')
            reservation = t.emit('reservation', attempt='001', boot='fake')
            start = t.emit('start', boot='fake')
            with self.assertRaises(FileNotFoundError):
                e.account(directory)
            t.emit('end', started_ns=start, reservation_ns=reservation, clean=True, failure='contended')
            e.atomic(directory/'receipt.json', {'hash': t.tail, 'seq': t.index-1})
            self.assertGreaterEqual(e.account(directory), 1)
            self.assertEqual(soak.footprint(directory.parent)[0], [directory])
            (directory/'extraneous').touch()
            with self.assertRaisesRegex(ValueError, 'unexpected retained'):
                soak.footprint(directory.parent)

    def test_flush_directory_order_and_absolute_retry_charge(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)/'001'
            path.mkdir()
            seen = []
            sync = os.fsync

            def observe(fd):
                st = os.fstat(fd)
                seen.append((Path(os.readlink(f'/proc/self/fd/{fd}')).name, st.st_size, stat.S_ISDIR(st.st_mode)))
                sync(fd)

            with patch.object(e.os, 'fsync', observe):
                e.atomic(path/'plan.json', {'fake': True})
                trace = e.Trace(path/'trace.jsonl')
                with patch.object(e.time, 'monotonic_ns', return_value=10*e.NS):
                    reserved = trace.emit('reservation', attempt='001', boot='fake', plan=w.digest({'fake': True}))
            self.assertEqual([x[0] for x in seen], ['plan.json', '001', 'trace.jsonl', '001', Path(name).name])
            self.assertGreater(seen[0][1], 0)
            self.assertGreater(seen[2][1], 0)
            with patch.object(e.time, 'monotonic_ns', return_value=19*e.NS):
                started = trace.emit('start', boot='fake')
            with patch.object(e.time, 'monotonic_ns', return_value=25*e.NS):
                trace.emit('end', started_ns=started, reservation_ns=reserved, clean=True, failure='headroom')
            e.atomic(path/'receipt.json', {'hash': trace.tail, 'seq': trace.index-1})
            self.assertEqual(e.account(path), 15)
            self.assertNotIn('deadline_ns', next(e.rows(trace.path)))

    def test_recoverable_payload_requires_confirmed_cleanup_and_both_ram_checks(self):
        for mode in ('sealed', 'no-close', 'different', 'late-end', 'missing-log', 'changed-log', 'stale-cleanup'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as name:
                fixture = Fixture(Path(name))
                r = fixture.emit('reservation', attempt=fixture.path.name, boot='cpu', plan=w.digest(fixture.plan))
                start = fixture.emit('start', boot='cpu')
                fixture.stage('opening')
                fixture.emit('payload', role='ram_command')
                command = fixture.plan['ram_command']
                fixture.emit('ram', command=command, output=RAM_OK, returncode=0)
                fixture.stage('launch')
                server = fixture.emit('payload', role='command')
                log = fixture.path/'soak.log'
                log.write_text('adapter output\n')
                fixture.stage('abort')
                cleanup = fixture.emit('cleanup', server_payload=server, owned_left=[], device_owned_left=[])
                if mode == 'stale-cleanup':
                    fixture.stage('restart')
                    fixture.emit('payload', role='command')
                    (fixture.path/'restart.log').touch()
                fixture.stage('closing')
                fixture.emit('payload', role='ram_command', cleanup_ns=cleanup)
                if mode != 'no-close':
                    fixture.emit('ram', command=command, output=RAM_OK, returncode=int(mode == 'different'))
                if mode == 'late-end':
                    fixture.ns = r + 20000*e.NS
                fixture.emit('end', started_ns=start, reservation_ns=r, clean=True, failure='stopped',
                             logs=e.log_digests(fixture.path, persist=True))
                e.atomic(fixture.path/'receipt.json', {'hash': fixture.trace.tail, 'seq': fixture.trace.index-1})
                if mode == 'missing-log':
                    log.unlink()
                if mode == 'changed-log':
                    log.write_text('different bytes')
                if mode in ('sealed', 'late-end'):
                    self.assertEqual(e.account(fixture.path), 1 if mode == 'sealed' else 20001)
                else:
                    with self.assertRaises(ValueError):
                        e.account(fixture.path)

    def test_submission_never_starts_without_plan_and_preserves_ambiguous_submission(self):
        with tempfile.TemporaryDirectory() as name:
            location = Path(name)
            root, manifest = location/'campaign', location/'plan.json'
            plan = {'mode': 'cpu-fixture', 'workload': 'diagnostic-002'}
            e.atomic(manifest, plan)
            with patch.object(soak, 'CAMPAIGN', root), patch.object(e, 'validate_plan'), \
                    patch.object(soak, 'freeze', return_value=plan), patch.object(soak, 'command') as command:
                with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                    soak.submit(root, manifest, 'wrong digest')
                command.assert_not_called()
                self.assertEqual(e.account(root/'001'), 0)
                command.side_effect = ['inactive', subprocess.TimeoutExpired('systemd-run', 15)]
                with self.assertRaises(subprocess.TimeoutExpired):
                    soak.submit(root, manifest, w.digest(plan))
                args = command.call_args.args[0]
                for guard in ('--no-block', 'WatchdogSec=3s', 'MemorySwapMax=0', f'MemoryMax={e.RAM_CAP}',
                              f'TimeoutStartSec={e.START_SLACK}'):
                    self.assertIn(guard, args)
                self.assertFalse(any(arg.startswith('RuntimeMaxSec=') for arg in args))
                self.assertFalse((root/'002'/'receipt.json').exists())
                with self.assertRaises(FileNotFoundError):
                    e.account(root/'002')

    def test_corrected_submission_charges_only_after_admission(self):
        with tempfile.TemporaryDirectory() as name:
            location = Path(name)
            root, manifest = location/'campaign', location/'plan.json'
            root.mkdir(mode=0o700)
            for i in range(1, 11):
                (root/f'{i:03d}').mkdir()
            plan = {'workload': e.ce.WORKLOAD}
            e.atomic(manifest, plan)
            with patch.object(soak, 'CAMPAIGN', root), patch.object(e, 'validate_plan'), \
                    patch.object(soak, 'freeze', return_value=plan), patch.object(soak, 'command') as command, \
                    patch.object(e, 'account'), patch.object(e.ce, 'prerequisites'), patch.object(e.ce, 'SCRATCH', (location,)), \
                    patch.object(Path, 'glob', return_value=iter(())):
                command.return_value = 'active'
                with self.assertRaisesRegex(ValueError, 'still active'):
                    soak.submit(root, manifest, w.digest(plan))
                self.assertFalse((root/'011').exists())
                command.side_effect = ['inactive']*10 + [f'{e.RETAIN}\t{location}']
                with self.assertRaisesRegex(ValueError, 'aggregate'):
                    soak.submit(root, manifest, w.digest(plan))
                self.assertFalse((root/'011').exists())
                command.side_effect = ['inactive']*10 + [f'1\t{location}', subprocess.TimeoutExpired('systemd-run', 15)]
                with self.assertRaises(subprocess.TimeoutExpired):
                    soak.submit(root, manifest, w.digest(plan))
                args = command.call_args.args[0]
                self.assertIn('--unit=redrock-108-011.service', args)
                self.assertFalse(any(arg.startswith('RuntimeMaxSec=') for arg in args))
                self.assertFalse((root/'011'/'receipt.json').exists())

    def test_reconciled_001_requires_all_exact_files(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)/'001'
            path.mkdir()
            for filename in e.RECONCILED_001:
                (path/filename).write_text(filename)
            with patch.object(e, 'RECONCILED_001', {p.name: e.sha_file(p) for p in path.iterdir()}):
                self.assertEqual(e.account(path), 163)
                for file in path.iterdir():
                    original = file.read_bytes()
                    file.write_bytes(original + b'!')
                    with self.assertRaises(ValueError):
                        e.account(path)
                    file.write_bytes(original)
                (path/'soak.log').touch()
                with self.assertRaises(ValueError):
                    e.account(path)

    @unittest.skipUnless(os.environ.get('REDROCK_TEST_108_KERNEL') == '1', 'opt-in: kernel Landlock')
    def test_ram_like_sandbox_output_is_clean(self):
        code = ('import sys; from soak import sandbox_exec; '
                'sandbox_exec([sys.executable, "-EsB", "-c", "import sys; print(sys.argv[1], end=\'\')", sys.argv[1]])')
        for output, good in ((RAM_OK, True), (RAM_OK.replace('0 wrong', '1 wrong'), False)):
            result = subprocess.run([sys.executable, '-EsB', '-Wdefault', '-c', code, output],
                                    cwd=Path(__file__).parent, capture_output=True, text=True, timeout=5)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, output, ''))
            self.assertEqual(e.integrity(result.stdout + result.stderr, result.returncode), good)

    def test_ram_signatures_and_direct_read(self):
        self.assertTrue(e.integrity(RAM_OK, 0))
        for output, code in ((RAM_OK, 1), ('ram: NOT CHECKED: missing\n', 2), (RAM_OK.replace('40', '4'), 0),
                             (RAM_OK.replace('0 wrong', '1 wrong'), 0), (RAM_OK[:-1], 0)):
            self.assertFalse(e.integrity(output, code))

    @unittest.skipUnless(os.environ.get('REDROCK_TEST_108_KERNEL') == '1', 'opt-in: kernel/filesystem O_DIRECT')
    def test_direct_read(self):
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

    @unittest.skipUnless(os.environ.get('REDROCK_TEST_108_KERNEL') == '1', 'opt-in: x86-64 Landlock ABI >= 3')
    def test_sandbox_allows_only_exact_character_node(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            regular = path/'regular'
            regular.write_text('unchanged')
            link = path/'link'
            link.symlink_to(regular)
            node_link = path/'node-link'
            node_link.symlink_to('/dev/null')
            for invalid in (regular, node_link):
                with self.assertRaisesRegex(ValueError, 'not an exact character device'):
                    with soak.char_node(invalid, {'major': 1, 'minor': 3}):
                        self.fail('invalid rule target')
            with self.assertRaisesRegex(ValueError, 'device identity changed'):
                with soak.char_node('/dev/null', {'major': 1, 'minor': 5}):
                    self.fail('incorrect device number')
            child = '''import errno, os, sys
os.close(os.open('/dev/null', os.O_RDWR))
for path in ('/dev/zero', *sys.argv[1:]):
    try:
        os.close(os.open(path, os.O_RDWR))
    except OSError as error:
        assert error.errno == errno.EACCES, error
    else:
        raise AssertionError(path)
'''
            result = subprocess.run([sys.executable, '-B', '-c',
                'import sys; from soak import sandbox_exec; sandbox_exec([sys.executable, "-c", *sys.argv[1:]], '
                'writable_nodes={"/dev/null": {"major": 1, "minor": 3}})', child, str(regular), str(link)],
                cwd=Path(__file__).parent, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertEqual(regular.read_text(), 'unchanged')

    @unittest.skipUnless(os.environ.get('REDROCK_TEST_108_KERNEL') == '1', 'opt-in: kernel Landlock')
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
