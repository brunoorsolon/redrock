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


def fixture(path, arch='hy_v4_flash'):
    w = GGUFWriter()
    w.add('general.architecture', arch)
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
        (folder / 'Hy4.1-flash-IQ2_CH-00002-of-00002.gguf').write_bytes(b'synthetic companion')
        engine = folder / 'strata-hy41-gguf'
        engine.symlink_to(ROOT / 'frontend/tests/fake-engine.py')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        cmd = [str(adapter), '--engine', str(engine), '-m', str(model), '--jinja', '--port', str(port)]
        with open(folder / 'log', 'w+') as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=log,
                                    env={**os.environ, 'FAKE_TOKENS_FILE': str(folder / 'reply')})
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
            finally:
                proc.terminate()
                proc.wait(timeout=10)
        fixture(model, 'llama')
        invalid = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        assert invalid.returncode and 'general.architecture hy_v4_flash' in invalid.stderr, invalid.stderr
    print('Hy4.1 synthetic HTTP chat and vocabulary checks passed')


if __name__ == '__main__':
    main()
