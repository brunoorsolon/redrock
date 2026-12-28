#!/usr/bin/env python3
"""Offline request fixtures for qwen4-cache-replay.md. Import cases() and wire(); no client or model access."""

import hashlib
import json

_LEDGER = [13, 198, 760, 5887, 45366, 5435, 18541, 795, 321, 369, 524, 449, 7359]
_END = [13, 271, 12139, 279, 45366, 13, 17308, 440, 6681, 25, 5354, 220, 15, 15, 16,
        248046, 198, 248045, 74455, 198, 248068, 248069]


def wire(body):
    """The HTTP JSON bytes, without a trailing newline."""
    return json.dumps(body, sort_keys=True, separators=(',', ':')).encode('utf-8')


def _completion(ids, stream=True, **extra):
    return dict(prompt=ids, temperature=0, n_predict=32, stream=stream, return_tokens=True, **extra)


def _chat(label, stream, reuse, extension=False):
    ledger = 'Entry: the lamp is on. The reading is unchanged.\n'
    messages = [
        dict(role='system', content='Keep a synthetic maintenance ledger. Reply with the requested label only.'),
        dict(role='user', content=ledger * 260 + f'Label: {label}.\n' + ledger * 220 + 'What is the label?'),
    ]
    if extension:
        # Fixed conversation history, not whatever the earlier request happened to generate.
        messages += [dict(role='assistant', content=label), dict(role='user', content='Repeat the label once.')]
    return dict(messages=messages, temperature=0, max_tokens=32, stream=stream, cache_prompt=reuse,
                chat_template_kwargs={'enable_thinking': False})


def cases():
    """Return new {case: (HTTP path, body dict)} fixtures on each call."""
    long = (
        [248045, 8678, 198, 24342, 286, 4879, 369, 716, 310, 974, 13, 248046, 198, 248045, 846, 198,
         58800, 1341, 6937, 220, 15, 15, 16]
        + _LEDGER * 2600 + _END
    )
    extension = long + [2232, 220, 15, 15, 16, 248046, 198, 248045, 846, 198, 20206, 440, 6681,
                        25, 75509, 220, 15, 15, 16, 248046, 198, 248045, 74455, 198, 248068, 248069]
    edit = extension[:33859] + [30687, 220, 15, 15, 16, 248046, 198, 248045, 74455, 198, 248068, 248069]
    completion = {
        'long': _completion(long, response_fields=['content', 'tokens', 'stop', 'tokens_evaluated', 'tokens_predicted']),
        'extension': _completion(extension, response_fields=['content', 'tokens', 'stop', 'tokens_evaluated', 'tokens_predicted']),
        'edit': _completion(edit, response_fields=['content', 'tokens', 'stop', 'tokens_evaluated', 'tokens_predicted']),
        'park-a': _completion([12139] + _LEDGER * 87 + _END, stream=False),
        'park-b': _completion([17308] + _LEDGER * 97 + _END, stream=False),
        'park-c': _completion([24342] + _LEDGER * 107 + _END, stream=False),
        'cancel': _completion(long[:], return_progress=True),
        'after-cancel': _completion(long[:2048] + [30687] + _END, stream=False),
    }
    chat = {
        'chat-prime': _chat('amber', stream=False, reuse=True),
        'chat-a': _chat('amber', stream=False, reuse=False),
        'chat-b': _chat('cobalt', stream=True, reuse=False),
        'chat-next': _chat('cobalt', stream=True, reuse=True, extension=True),
    }
    return {**{k: ('/completion', v) for k, v in completion.items()},
            **{k: ('/v1/chat/completions', v) for k, v in chat.items()}}


if __name__ == '__main__':
    fixtures = cases()
    for name, length, digest in (
        ('long', 33845, '4cb9268aea72206182ee69b5992724b63afdc8563877a8f7f95d58a52294f946'),
        ('extension', 33871, '0a8df30a59a87fc7ccb39d6d8a0edaff9cfd9f04a02704461f23a429d91e3bd1'),
        ('edit', 33871, '15cb2962159f846cbb508dfcd508b930bc717c568abc4868d5d288010b96c6d0'),
    ):
        path, body = fixtures[name]
        assert path == '/completion' and len(body['prompt']) == length and hashlib.sha256(wire(body)).hexdigest() == digest, name
        print(f'{name}: {length} IDs, SHA-256 {digest}')
    long, extension, edit = (fixtures[name][1]['prompt'] for name in ('long', 'extension', 'edit'))
    assert extension[:len(long)] == long
    assert extension[:33859] == edit[:33859] and extension[33859] != edit[33859]
    print(f'extension/edit first difference at 33859: {extension[33859]} != {edit[33859]}')
    a, b, c = (fixtures[name][1]['prompt'] for name in ('park-a', 'park-b', 'park-c'))
    assert [len(a), len(b), len(c)] == [1154, 1284, 1414] and len({a[0], b[0], c[0]}) == 3
    cancel, after = (fixtures[name][1]['prompt'] for name in ('cancel', 'after-cancel'))
    assert cancel == long and len(after) == 2071 and cancel[:2048] == after[:2048] and cancel[2048] != after[2048]
    print('eviction: three disjoint first IDs; cancellation: follow-up shares exactly 2048 IDs')
