#!/usr/bin/env python3
"""Opt-in offline shape/HTTP probe: synthesize a tensor-free GGUF before running the pinned adapter."""

import argparse
import json
from pathlib import Path
import socket
import struct
import sys

import soak
import soak_evidence as e
import soak_workload as w
from mixed_turns import wait_for
from owned_run import OwnedRun

sys.path.insert(0, str(soak.ROOT / 'tools'))
from gguf_reader import GGUFFile  # noqa: E402


def vocab_only(source, out):
    reader = GGUFFile.__new__(GGUFFile)
    with source.open('rb', buffering=0) as raw:
        class Bounded:
            def read(self, n):
                e.need(0 <= n <= 16*e.MIB - raw.tell(), 'metadata read exceeds offline bound')
                got = raw.read(n)
                e.need(len(got) == n, 'truncated GGUF metadata')
                return got
        fh = Bounded()
        magic, version, tensors, count = struct.unpack('<4sIQQ', fh.read(24))
        e.need(magic == b'GGUF' and version == 3 and tensors > 0 and 0 < count <= 1024, 'unexpected GGUF header')
        metadata = []
        stats = {}
        for _ in range(count):
            at = raw.tell()
            key = reader._str(fh)
            value = reader._value(fh)
            if key.startswith(('tokenizer.', 'qwen4exp.')) or key == 'general.architecture':
                end = raw.tell()
                raw.seek(at)
                metadata.append(fh.read(end-at))
                stats[key] = value
        e.need(stats['tokenizer.ggml.pre'] == 'qwen4' and len(stats['tokenizer.ggml.tokens']) == 248320,
               'not the pinned Qwen4 tokenizer')
        read_through = raw.tell()
    with out.open('xb') as dst:
        dst.write(struct.pack('<4sIQQ', magic, version, 0, len(metadata)))
        dst.writelines(metadata)
        dst.write(bytes((-dst.tell()) % 32))
    return read_through


def probe(directory):
    adapter, sha = e.PIN['adapter']
    adapter = Path(adapter).expanduser().resolve(strict=True)
    e.need(e.sha_file(adapter) == sha, 'qualified adapter binary mismatch')
    source = Path(e.PIN['model'][0]).expanduser()
    e.need(source.stat().st_size == 15537914144, 'qualified model metadata path/size mismatch')
    directory.mkdir(mode=0o700)
    vocab = directory/'vocab-only.gguf'
    metadata_bytes = vocab_only(source, vocab)
    plan, wire = directory/'fake-plan.json', directory/'fake-wire.jsonl'
    plan.write_text('{"mode":"reply","tokens":[]}')
    fake = directory/'strata-poly-qwen4'
    fake.symlink_to(soak.ROOT/'frontend/tests/fake-engine.py')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    e.PORT = port
    command = [adapter, '--engine', fake, '-m', vocab, '--host', '127.0.0.1', '--port', str(port),
               '--jinja', '--parallel', '1', '--', '--max-context', str(w.CONTEXT)]
    client = type('Client', (), {'check': lambda _: None})()
    with OwnedRun(directory/'cpu', command, mode='cpu-fixture', env={**soak.ENV, 'CUDA_VISIBLE_DEVICES': '',
                  'FAKE_CONTEXT': str(w.CONTEXT), 'FAKE_PLAN_FILE': str(plan), 'FAKE_WIRE_FILE': str(wire)}) as run:
        def http(path, body=None, mode='prepare'):
            return soak.Job.http(client, path, body, mode, timeout=5)

        def ready():
            try:
                return http('/health')['status'] == 200
            except OSError:
                return False

        wait_for(ready, 'fake adapter not ready')
        props = http('/props')['response']
        e.need(props['default_generation_settings']['n_ctx'] == w.CONTEXT, 'wrong fake context')
        log = directory/'cpu'/'adapter.log'
        lengths = {}
        before_log = log.stat().st_size
        before_wire = wire.read_bytes()
        for turn, body in [('long', w.long_body(1)), ('prefill', w.prefill_body(1))]:
            rendered = http('/apply-template', body)['response']['prompt']
            ids = http('/tokenize', {'content': rendered, 'add_special': True, 'parse_special': True})['response']['tokens']
            lengths[turn] = len(ids)
        msgs = [*w.long_body(1)['messages'], {'role': 'assistant', 'content': 'ready 001'},
                {'role': 'user', 'content': 'Reply with exactly: revised 001'}]
        multi = http('/apply-template', w.chat('', messages=msgs))['response']['prompt']
        tail = w.authoritative_tail(multi, 'revised 001', '')
        tail_tokens = http('/tokenize', {'content': tail, 'add_special': False, 'parse_special': True})['response']['tokens']
        multi_tokens = http('/tokenize', {'content': multi, 'add_special': True, 'parse_special': True})['response']['tokens']
        e.need(multi_tokens[-len(tail_tokens):] == tail_tokens, 'authoritative tail token boundary differs')
        reply = http(w.CHAT, w.chat('word ' * (w.CONTEXT + 1024)), 'refusal')
        reply['native'] = log.read_bytes()[before_log:].decode()
        check = w.exchange('oversize', w.CHAT, {}, 'refusal')
        next(check)
        try:
            check.send(reply)
        except StopIteration:
            pass
        e.need(wire.read_bytes() == before_wire, 'prep/refusal wrote a native dispatch')
        token_ids = http('/tokenize', {'content': 'ready 001', 'add_special': False})['response']['tokens']
        plan.write_text(json.dumps({'mode': 'reply', 'tokens': token_ids}))
        body = {'prompt': [token_ids[0]], 'n_predict': 32, 'temperature': 0, 'return_tokens': True, 'stream': True}
        offset = log.stat().st_size
        result = http('/completion', body, 'completion')
        result['native'] = log.read_bytes()[offset:].decode()
        validate = w.exchange('native', '/completion', body, 'completion', answer='ready 001', prompt_count=1)
        next(validate)
        try:
            validate.send(result)
        except StopIteration as done:
            e.need(done.value == token_ids, 'native completion token IDs changed')
        e.need(28000 <= lengths['long'] <= 50000 and 50000 <= lengths['prefill'] <= 75000, 'probe workload outside frozen range')
        print(json.dumps({'metadata_prefix_bytes': metadata_bytes, 'tensors': 0, 'prompt_tokens': lengths,
                          'refusal_status': reply['status'], 'native_dispatch_terminal': 'paired',
                          'token_ids': token_ids, 'multi_ids_digest': w.digest(multi_tokens),
                          'tail_ids': len(tail_tokens), 'adapter_pid': run.adapter_pid}, sort_keys=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fresh_directory', type=Path)
    probe(parser.parse_args().fresh_directory.resolve())
