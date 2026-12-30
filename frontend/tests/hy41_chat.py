#!/usr/bin/env python3
"""Exercise the Hy4.1 vocabulary-only adapter with synthetic GGUF and fake child."""
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from gguf_writer import GGUFWriter
from strata_tokenizer import BYTE_TO_UNICODE


def fixture(path, arch='hy_v4_flash', shard=0):
    w = GGUFWriter()
    w.add('general.architecture', arch)
    w.add('split.no', shard, 'u16')
    w.add('split.count', 2, 'u16')
    w.add('tokenizer.ggml.model', 'gpt2')
    w.add('tokenizer.ggml.pre', 'hy_v4')
    tokens = ['<｜hy_start:6124c78e｜>', '<｜hy_middle:6124c78e｜>', '<｜hy_end:6124c78e｜>',
              '<think:6124c78e>', '</think:6124c78e>', *BYTE_TO_UNICODE.values()]
    w.add('tokenizer.ggml.tokens', tokens)
    w.add('tokenizer.ggml.token_type', [3] * 5 + [1] * 256)
    w.add('tokenizer.ggml.merges', ['a b'])
    w.add('tokenizer.ggml.bos_token_id', 0, 'u32')
    w.add('tokenizer.ggml.eos_token_id', 2, 'u32')
    w.add('tokenizer.ggml.add_bos_token', False)
    w.add('tokenizer.chat_template', (ROOT / 'data/hy41/angelslim-template.jinja').read_text())
    w.write(path)


def main():
    adapter = pathlib.Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        folder = pathlib.Path(tmp)
        model = folder / 'Hy4.1-flash-IQ2_CH-00001-of-00002.gguf'
        fixture(model)
        engram = folder / 'Hy4.1-flash-IQ2_CH-00002-of-00002.gguf'
        engram.write_bytes(b'synthetic companion')
        argv = folder / 'args'
        engine = folder / 'strata-hy41-gguf'
        engine.symlink_to(ROOT / 'frontend/tests/fake-engine.py')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        cmd = [str(adapter), '--engine', str(engine), '-m', str(model), '--jinja', '--port', str(port)]
        with open(folder / 'log', 'w+') as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=log,
                                    env={**os.environ, 'FAKE_TOKENS_FILE': str(folder / 'reply'), 'FAKE_ARGS_FILE': str(argv)})
            try:
                for _ in range(150):
                    if proc.poll() is not None:
                        log.seek(0)
                        raise AssertionError(log.read())
                    try:
                        urllib.request.urlopen(url + '/health', timeout=1).close()
                        break
                    except OSError:
                        time.sleep(.1)
                else:
                    raise AssertionError('server did not start')
                child = argv.read_text().splitlines()
                assert child[0] == '--serve' and len(child) == 13, child
                assert dict(zip(child[1::2], child[2::2])) == {
                    '--model': str(model), '--engram': str(engram), '--draft': 'off', '--session-reuse': '0',
                    '--conversation-cache-dir': 'off', '--gpu': '0'}, child
                def post(path, body):
                    req = urllib.request.Request(url + path, json.dumps(body).encode(), {'content-type': 'application/json'})
                    with urllib.request.urlopen(req, timeout=10) as response:
                        return json.load(response)
                for effort in ('high', 'low', 'max', 'no_think'):
                    result = post('/apply-template', {'messages': [{'role': 'user', 'content': 'hello'}],
                                                       'reasoning_effort': effort})
                    assert 'reasoning_effort:' + effort in result['prompt'], result
                ids = post('/tokenize', {'content': '<｜hy_start:6124c78e｜>hello', 'parse_special': True})['tokens']
                assert ids[0] == 0, ids
                assert post('/detokenize', {'tokens': ids})['content'] == '<｜hy_start:6124c78e｜>hello'
                answer_ids = post('/tokenize', {'content': 'hello', 'parse_special': False})['tokens']
                (folder / 'reply').write_text(','.join(map(str, answer_ids)))
                answer = post('/v1/chat/completions', {'model': 'fake', 'messages': [{'role': 'user', 'content': 'hi'}],
                                                        'reasoning_effort': 'no_think', 'max_tokens': 16})
                assert answer['choices'][0]['message']['content'] == 'hello', answer
                text = ('plan</think:6124c78e><tool_calls:6124c78e><tool_call:6124c78e>ping'
                        '<arg_key:6124c78e>x</arg_key:6124c78e><arg_value:6124c78e>7</arg_value:6124c78e>'
                        '</tool_call:6124c78e></tool_calls:6124c78e>')
                ids = post('/tokenize', {'content': text, 'parse_special': True})['tokens']
                (folder / 'reply').write_text(','.join(map(str, ids)))
                tools = [{'type': 'function', 'function': {'name': 'ping', 'description': 'ping',
                          'parameters': {'type': 'object', 'properties': {'x': {'type': 'integer'}}}}}]
                answer = post('/v1/chat/completions', {'messages': [{'role': 'user', 'content': 'hello'}],
                              'tools': tools, 'reasoning_effort': 'high', 'max_tokens': 512})
                message = answer['choices'][0]['message']
                assert message['reasoning_content'] == 'plan', message
                call = message['tool_calls'][0]['function']
                assert call['name'] == 'ping' and json.loads(call['arguments']) == {'x': 7}, message
            finally:
                proc.terminate()
                proc.wait(timeout=10)
        argv.unlink()
        def refuse(command):
            result = subprocess.run(command, capture_output=True, text=True, timeout=10,
                                    env={**os.environ, 'FAKE_ARGS_FILE': str(argv)})
            assert result.returncode and 'could not start the engine' in result.stderr, result.stderr
            assert not argv.exists(), 'invalid input reached the child'
        for option in ('--model', '--native', '--engram', '--session-reuse', '--draft', '--gpus'):
            refuse([*cmd, '--', option, '1'])
        refuse([str(engram) if x == str(model) else x for x in cmd])
        fixture(model, 'llama')
        refuse(cmd)
        fixture(model, shard=1)
        refuse(cmd)
        fixture(model)
        engram.unlink()
        refuse(cmd)
    print('Hy4.1 synthetic HTTP chat and vocabulary checks passed')


if __name__ == '__main__':
    main()
