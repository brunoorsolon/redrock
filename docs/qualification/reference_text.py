"""Recreate the recorded long prompts without treating live documentation as test data."""
import hashlib
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
REVISIONS = {
    'qwen4-cuda-control': 'bf19858630f143d0b21912a72a4f8a8a831a4ef0',
    'qwen4-hip-control': '741a5ff8065b921a0cd56f0ce5ffd3ca1c61d784',
    'hy4-hip-control': '0bb260c65ae3b98bf2c70717396abdce797868e0',
}


def reference_text(control):
    revision = REVISIONS[control]
    summary = json.loads((HERE / control / 'references/summary.json').read_text())
    record = summary['sequences']['text-4k']
    try:
        text = '\n\n'.join(subprocess.check_output(
            ['git', '--no-lazy-fetch', 'show', f'{revision}:{path}'], cwd=HERE, encoding='utf-8'
        ) for path in record['source'])
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f'Regenerating {control} inputs requires a full local Redrock clone with {revision}') from error
    if hashlib.sha256(text.encode()).hexdigest() != record['text_sha256']:
        raise ValueError(f'Long reference text differs from the frozen {control} input')
    return record['source'], text


if __name__ == '__main__':
    for control in REVISIONS:
        _, text = reference_text(control)
        print(control, hashlib.sha256(text.encode()).hexdigest())
