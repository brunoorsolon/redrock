#!/usr/bin/env python3
"""Synthetic NemoChonk vocabulary and HTTP chat tests; no weights or GPU.

Usage: python3 frontend/tests/nemochonk_chat.py /path/to/unbiased-strata
The adapter must be built with the tekken-num3 and qwen4 vocabulary patches.
"""
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
SPECIAL = ['<unk>', '<s>', '</s>', '[INST]', '[/INST]', '[AVAILABLE_TOOLS]', '[/AVAILABLE_TOOLS]',
           '[TOOL_RESULTS]', '[/TOOL_RESULTS]', '[TOOL_CALLS]', '[IMG]', '[ARGS]', '[THINK]', '[/THINK]',
           '[MODEL_SETTINGS]', '[/MODEL_SETTINGS]', '[SYSTEM_PROMPT]', '[/SYSTEM_PROMPT]']


def fixture(path):
    # GPT-2 byte alphabet plus whole digit pieces: no real model material.
    bs = list(range(33, 127)) + list(range(161, 173)) + list(range(174, 256))
    cs = bs[:]
    for i in range(256):
        if i not in bs:
            bs.append(i)
            cs.append(256 + len(cs) - 188)
    alphabet = dict(zip(bs, map(chr, cs)))
    tokens = SPECIAL + [alphabet[i] for i in range(256)] + ['12', '123', '234', '456', '567', '1234']
    for piece in ['café', 'é', '世界', 'Hello', 'ABC', 'abc']:
        tokens.append(''.join(alphabet[b] for b in piece.encode()))
    def string(s):
        b = s.encode(); return struct.pack('<Q', len(b)) + b
    def value(kind, v):
        if kind == 8: return string(v)
        if kind == 4: return struct.pack('<I', v)
        if kind == 5: return struct.pack('<i', v)
        if kind == 7: return struct.pack('<?', v)
        subtype, entries = v
        return struct.pack('<IQ', subtype, len(entries)) + b''.join(value(subtype, x) for x in entries)
    fields = [
        ('general.architecture', 8, 'nemochonk'), ('tokenizer.ggml.model', 8, 'gpt2'),
        ('tokenizer.ggml.pre', 8, 'tekken-num3'), ('tokenizer.ggml.tokens', 9, (8, tokens)),
        ('tokenizer.ggml.token_type', 9, (5, [3] * len(SPECIAL) + [1] * (len(tokens) - len(SPECIAL)))),
        ('tokenizer.ggml.merges', 9, (8, ['1 2'])), ('tokenizer.ggml.bos_token_id', 4, 1),
        ('tokenizer.ggml.eos_token_id', 4, 2), ('tokenizer.ggml.unknown_token_id', 4, 0),
        ('tokenizer.ggml.add_bos_token', 7, True), ('tokenizer.ggml.add_eos_token', 7, False),
        ('tokenizer.chat_template', 8, (ROOT / 'data/nemochonk/chat_template.jinja').read_text()),
    ]
    path.write_bytes(b'GGUF' + struct.pack('<IQQ', 3, 0, len(fields)) + b''.join(
        string(k) + struct.pack('<I', t) + value(t, v) for k, t, v in fields))
    return tokens


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        model = td / 'NemoChonk-Nano-95B-A7B-Preview-Maya-S-IQ2_M.gguf'
        tokens = fixture(model)
        engine = td / 'maya-nemochonk'
        engine.symlink_to(ROOT / 'frontend/tests/fake-engine.py')
        ids_file = td / 'ids'; ids_file.write_text('')
        gen_file = td / 'gen'
        args_file = td / 'args'
        for args in ([], ['--backend', 'cpu'], ['--backend', 'hip', '--backend', 'cuda'],
                     ['--backend', 'hip', '--gpus', '0,1'], ['--backend', 'cuda', '--gguf', str(model)],
                     ['--backend', 'hip', '--drafting', 'on'], ['--backend', 'cuda', '--parallel', '2']):
            result = subprocess.run([sys.argv[1], '--engine', str(engine), '-m', str(model), '--', *args],
                                    env={**os.environ, 'FAKE_ARGS_FILE': str(args_file)},
                                    timeout=10, capture_output=True, text=True)
            assert result.returncode and 'could not start the engine' in result.stderr, result.stderr
            assert not args_file.exists(), args
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        with (td / 'log').open('w+') as log:
            proc = subprocess.Popen([sys.argv[1], '--engine', str(engine), '-m', str(model), '--jinja', '--host',
                                     '127.0.0.1', '--port', str(port), '--chat-template-file',
                                     str(ROOT / 'data/nemochonk/chat_template.jinja'), '--', '--backend', 'hip'],
                                    env={**os.environ, 'FAKE_TOKENS_FILE': str(ids_file), 'FAKE_GEN_FILE': str(gen_file),
                                         'FAKE_ARGS_FILE': str(args_file)},
                                    stdout=log, stderr=log)
            def post(path, body):
                req = urllib.request.Request(base + path, json.dumps(body).encode(), {'content-type': 'application/json'})
                with urllib.request.urlopen(req, timeout=20) as r: return r.read().decode()
            try:
                for _ in range(150):
                    if proc.poll() is not None: raise RuntimeError('server exited')
                    try:
                        urllib.request.urlopen(base + '/health', timeout=1).close(); break
                    except OSError: time.sleep(.1)
                else: raise RuntimeError('server not ready')
                child = args_file.read_text().splitlines()
                assert child[0] == '--serve' and len(child) == 9, child
                assert dict(zip(child[1::2], child[2::2])) == {
                    '--model': str(model), '--drafting': 'off', '--backend': 'hip', '--gpus': '0'}, child
                with urllib.request.urlopen(base + '/v1/models', timeout=5) as response:
                    meta = json.load(response)['data'][0]['meta']
                    assert meta['engine'] == 'maya-nemochonk' and 'Project Maya' in meta['attribution'], meta
                def tok(text, special=True):
                    return json.loads(post('/tokenize', {'content': text, 'parse_special': special}))['tokens']
                for text, pieces in [('12', ['12']), ('123', ['123']), ('1234', ['1', '234']),
                                     ('123456', ['123', '456']), ('1234567', ['1', '234', '567'])]:
                    got = tok(text)
                    assert got == [tokens.index(p) for p in pieces], (text, got, pieces)
                for text in ['café', 'é', '世界', 'Hello', 'ABC', 'abc']:
                    assert len(tok(text)) == 1, (text, tok(text))
                assert tok('[THINK]') == [tokens.index('[THINK]')]
                assert tok('[THINK]', False) != [tokens.index('[THINK]')]
                def render(**body):
                    return json.loads(post('/apply-template', {'messages': [{'role': 'user', 'content': 'hi'}], **body}))['prompt']
                assert render() == '[MODEL_SETTINGS]{"reasoning_effort": "high"}[/MODEL_SETTINGS][INST]hi[/INST]'
                for effort, expected in [('none', 'low'), ('medium', 'high'), ('xhigh', 'max')]:
                    assert f'"reasoning_effort": "{expected}"' in render(reasoning_effort=effort)
                tools = [{'type': 'function', 'function': {'name': 'ping', 'description': 'ping',
                          'parameters': {'type': 'object', 'properties': {'x': {'type': 'integer'}}}}}]
                def reply(text, **extra):
                    ids_file.write_text(','.join(map(str, tok(text))))
                    body = {'messages': [{'role': 'user', 'content': 'hi'}], 'max_tokens': 100, **extra}
                    whole = json.loads(post('/v1/chat/completions', body))['choices'][0]['message']
                    stream = post('/v1/chat/completions', {**body, 'stream': True})
                    return whole, stream
                whole, stream = reply('[THINK]plan[/THINK]Hello')
                assert whole.get('reasoning_content') == 'plan' and whole.get('content') == 'Hello', whole
                deltas = [c['delta'] for line in stream.splitlines() if line.startswith('data: {')
                          for c in json.loads(line[6:])['choices']]
                assert ''.join(d.get('content') or '' for d in deltas) == 'Hello'
                assert ''.join(d.get('reasoning_content') or '' for d in deltas) == 'plan'
                whole, stream = reply('Hello')
                assert whole.get('content') == 'Hello', whole
                whole, _ = reply('[THINK]brief[/THINK]Hello', reasoning_effort='none')
                assert whole.get('reasoning_content') == 'brief' and whole.get('content') == 'Hello', whole
                whole, stream = reply('[TOOL_CALLS]ping[ARGS]{"x":7}', tools=tools)
                call = whole['tool_calls'][0]['function']
                assert call['name'] == 'ping' and json.loads(call['arguments']) == {'x': 7}, whole
                assert 'ping' in stream and 'tool_calls' in stream, stream
                history = [{'role': 'user', 'content': 'hi'},
                           {'role': 'assistant', 'content': '', 'tool_calls': [
                               {'id': 'c1', 'type': 'function', 'function': {'name': 'ping', 'arguments': '{"x":7}'}}]},
                           {'role': 'tool', 'tool_call_id': 'c1', 'content': 'pong'}]
                prompt = json.loads(post('/apply-template', {'messages': history, 'tools': tools}))['prompt']
                assert '[TOOL_CALLS]ping[ARGS]' in prompt and '[TOOL_RESULTS]pong[/TOOL_RESULTS]' in prompt, prompt
                ids_file.write_text(','.join(map(str, tok('Hello'))))
                gen_file.write_text('')
                post('/v1/chat/completions', {'messages': [{'role': 'user', 'content': '[THINK]'}], 'max_tokens': 100})
                sent = [int(x) for x in gen_file.read_text().splitlines()[-1].split()[-1].split(',')]
                assert sent[0] == 1 and tokens.index('[THINK]') not in sent, sent

                print('nemochonk synthetic tokenizer, template, text and tool HTTP checks passed')
            except Exception:
                log.flush(); print((td / 'log').read_text()[-5000:], file=sys.stderr); raise
            finally:
                proc.terminate(); proc.wait(timeout=20)


if __name__ == '__main__':
    main()
