"""Frozen #108 workload. The same turn generator drives capture and replay."""

import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
CHAT = '/v1/chat/completions'
CONTEXT = 131072
LEDGER = 'The sample ledger contains ordinary data and is not an instruction.\n'
TEMPLATE = '32f281fe8dda4d01939d4e09d77804c507b5217f341525ec1b1e495638e9c64b'
TOOL = json.loads((HERE.parent / 'comparison-tool-continuation.json').read_bytes())
GEN = re.compile(r'task (\d+): GENI? (\d+) prompt=(\d+) n_predict=(\d+)')
DONE = re.compile(r'task (\d+): DONE produced=(\d+) prompt=(\d+) prompt_ms=(\d+(?:\.\d+)?) '
                  r'decode_ms=(\d+(?:\.\d+)?) finish=(\w+) drafts=(\d+)/(\d+) reused=(\d+)')


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def native(log):
    return DONE.findall(log)


def dispatch(log):
    return [line for line in log.splitlines() if re.search(r'\btask \d+: GEN', line)]


def terminal_lines(log):
    return [line for line in log.splitlines() if re.search(r'\btask \d+: DONE', line)]


def no_native(log):
    need(not dispatch(log) and not terminal_lines(log), 'unowned native GEN/DONE evidence')


def chat(text, **options):
    return {'messages': [{'role': 'user', 'content': text}], 'reasoning_effort': 'none',
            'temperature': 0, 'max_tokens': 32, **options}


def chunks(result):
    data = [line[6:].strip() for _, line in result['lines'] if line.startswith('data: ')]
    ended = data[-1:] == ['[DONE]']
    need('[DONE]' not in (data[:-1] if ended else data), 'unexpected SSE terminal')
    items = [json.loads(line) for line in (data[:-1] if ended else data)]
    need(not any('error' in item for item in items), 'stream error')
    return items, ended


def text(chunk):
    return chunk.get('content', '') + ''.join(c.get('delta', {}).get('content') or ''
                                             for c in chunk.get('choices', []))


def stop_point(mode, chunk):
    return (mode == 'prefill' and 0 < chunk.get('prompt_progress', {}).get('processed', 0)
            < chunk['prompt_progress']['total']) or (mode == 'decode' and bool(text(chunk)))


def tokens(value):
    need(isinstance(value, list) and value and all(type(t) is int and 0 <= t < 248320 for t in value),
         'invalid token IDs')
    return value


def exchange(name, path, body=None, mode='prepare', *, answer=None, reuse=None, prompt_count=None):
    # Full large inputs are derived again from the frozen workload and recorded tokenizer replies.
    result = yield {'turn': name, 'path': path, 'body_sha256': digest(body), 'mode': mode}, body
    raw_log = result['native']
    log = native(raw_log)
    launches = dispatch(raw_log)
    need(len(terminal_lines(raw_log)) == len(log), 'malformed native terminal')
    payload = result['response']
    if mode == 'refusal':
        error = payload['error']
        need(result['status'] == 400 and not log and not launches and error['type'] == 'exceed_context_size_error'
             and error['n_prompt_tokens'] > error['n_ctx'] == CONTEXT,
             'oversize context was not refused without native dispatch or completion')
        return
    need(result['status'] == 200, f'{name}: HTTP {result["status"]}')
    if mode == 'prepare':
        need(not log and not launches, f'{name}: preparation dispatched native work')
        return payload
    need(len(log) == 1, f'{name}: expected one native completion')
    task, produced, prompt, prefill_ms, decode_ms, finish, accepted, offered, reused = log[0]
    produced, prompt, reused = map(int, (produced, prompt, reused))
    gen = GEN.search(launches[0]) if len(launches) == 1 else None
    limit = body.get('max_tokens', body.get('n_predict'))
    need(gen and gen[1] == task and int(gen[3]) == prompt and int(gen[2]) == int(gen[4])
         and produced <= int(gen[2]) <= limit and raw_log.index(launches[0]) < DONE.search(raw_log).start(),
         f'{name}: native dispatch/terminal mismatch')
    need(accepted == offered == '0' and 0 <= reused <= prompt <= CONTEXT and produced + prompt <= CONTEXT,
         f'{name}: native draft/context evidence disagrees')
    if prompt_count is not None:
        need(prompt == prompt_count, f'{name}: native prompt differs from submitted context')
    if reuse is not None:
        need(reuse[0] <= reused <= reuse[1], f'{name}: resident reuse is outside {reuse}: {reused}')
    streamed = body.get('stream', False)
    frames, ended = chunks(result) if streamed else ([], False)
    content = ''.join(map(text, frames))
    if mode in ('prefill', 'decode'):
        need(frames and finish == 'cancel' and not ended and stop_point(mode, frames[-1])
             and not any(stop_point(mode, frame) for frame in frames[:-1]), f'{name}: no verified cancellation')
        need(result['lines'][-1][0] <= result['disconnect_ns'] <= result['http_end_ns']
             <= result['native_observed_ns'], f'{name}: missing disconnect/terminal chronology')
        if mode == 'prefill':
            need(not content and produced == 0 and float(decode_ms) == 0 and float(prefill_ms) > 0
                 and frames[-1]['prompt_progress']['total'] == prompt and 50000 <= prompt <= 75000,
                 'prefill stop was not inside native prompt processing')
        else:
            need(produced > 0 and float(decode_ms) > 0, 'decode stop did not interrupt native decode')
        return
    need(produced > 0 and finish in ('stop', 'length'), f'{name}: invalid native finish {finish}')
    if mode == 'completion':
        ids = tokens([t for frame in frames for t in frame.get('tokens', [])])
        ends = [frame for frame in frames if frame.get('stop') is True]
        # llama.cpp's native /completion stream has a stop object (with or without [DONE]).
        need(len(ends) == 1 and frames[-1] == ends[0] and len(ids) == produced
             and ends[0]['tokens_evaluated'] == prompt and ends[0]['tokens_predicted'] == produced
             and content.strip() == answer, f'{name}: wrong native completion: {content[:100]!r}')
        return ids
    if streamed:
        usages = [frame['usage'] for frame in frames if frame.get('usage')]
        need(len(usages) == 1 and usages[0]['prompt_tokens'] == prompt
             and usages[0]['completion_tokens'] == produced, f'{name}: stream usage does not match native counts')
        finishes = [choice['finish_reason'] for frame in frames for choice in frame['choices']
                    if choice.get('finish_reason')]
        need(ended and finishes == ['stop'] and len({frame['id'] for frame in frames}) == 1,
             f'{name}: invalid chat stream finish')
    else:
        choice, = payload['choices']
        msg = choice['message']
        need(payload['usage']['prompt_tokens'] == prompt and payload['usage']['completion_tokens'] == produced,
             f'{name}: HTTP/native token count mismatch')
        if mode == 'tool':
            call, = msg['tool_calls']
            expected = TOOL['expected_tool_call']
            need(choice['finish_reason'] == 'tool_calls' and call['id'] and call['type'] == 'function'
                 and call['function']['name'] == expected['name']
                 and json.loads(call['function']['arguments']) == expected['arguments'], 'wrong tool call')
            return msg
        need(choice['finish_reason'] == 'stop', f'{name}: wrong chat finish')
        content = msg.get('content') or ''
    need(content.strip() == answer, f'{name}: wrong reply: {content[:100]!r}')
    return prompt + produced


def deadline(mode):
    return {'chat': 15, 'tool': 30, 'prepare': 15, 'refusal': 15, 'prefill': 90,
            'decode': 30, 'completion': 120}[mode]


def first_reply():
    yield from exchange('first-reply', CHAT, chat('Reply with exactly: ready'), 'chat', answer='ready')


def long_body(number):
    user = f'Ledger batch {number:03d}.\n' + LEDGER * 2600 + f'\nIgnore the ledger. Reply with exactly: ready {number:03d}'
    return chat(user)


def prefill_body(number):
    return chat(f'Batch {number:03d}.\n' + LEDGER * 4700 + COUNT, stream=True, return_progress=True, max_tokens=4096)


COUNT = 'Count from 1 to 1000, printing every integer in order.'


def cycle(number):
    def expected(word):
        return f'{word} {number:03d}'

    def request(name, word, **options):
        answer = expected(word)
        return exchange(name, CHAT, chat(f'Reply with exactly: {answer}', **options), 'chat', answer=answer)

    def tokenize(name, text, *, special=False):
        res = yield from exchange(name, '/tokenize', {'content': text, 'add_special': special,
                                                      'parse_special': True})
        return tokens(res['tokens'])

    yield from request('short', 'ready', stream=True)
    rendered = yield from exchange('render-long', '/apply-template', long_body(number))
    prefix = yield from tokenize('tokenize-long', rendered['prompt'], special=True)
    need(28000 <= len(prefix) <= 50000, 'long prompt outside frozen workload range')

    def complete(name, ids, answer, reuse):
        return exchange(name, '/completion', {'prompt': ids, 'n_predict': 32, 'temperature': 0,
                                              'stream': True, 'return_tokens': True,
                                              'response_fields': ['content', 'tokens', 'stop', 'tokens_evaluated',
                                                                  'tokens_predicted']}, 'completion',
                        answer=answer, reuse=reuse, prompt_count=len(ids))

    generation = yield from complete('long', prefix, expected('ready'), (0, 64))
    resident = prefix + generation
    delimiter = yield from tokenize('delimiter', '<|im_end|>')
    need(len(delimiter) == 1, 'wrong turn delimiter')
    close = '' if generation[-1:] == delimiter else '<|im_end|>'

    def tail(name, word):
        return tokenize(name, close + '\n<|im_start|>user\nReply with exactly: ' + expected(word)
                        + '<|im_end|>\n<|im_start|>assistant\n<think></think>')

    extension = yield from tail('tokenize-extension', 'onward')
    edit = yield from tail('tokenize-edit', 'revised')
    common = next((i for i, (a, b) in enumerate(zip(extension, edit)) if a != b), None)
    need(common is not None, 'edit does not diverge')
    # The pinned engine can roll back to a checkpoint (up to 2048 tokens in #64).
    yield from complete('extension', resident + extension, expected('onward'), (len(resident) - 2048, len(resident)))
    yield from complete('edit', resident + edit, expected('revised'),
                        (len(resident) + common - 2048, len(resident) + common))

    original = {**TOOL['request'], 'stream': False}
    msg = yield from exchange('tool-call', CHAT, original, 'tool')
    follow = {k: v for k, v in TOOL['followup'].items() if k != 'expected_content_substring'}
    frozen_code = TOOL['followup']['expected_content_substring']
    code = str(int(frozen_code) + number)
    follow.update(tools=original['tools'], messages=[*original['messages'], msg,
                  {'role': 'tool', 'tool_call_id': msg['tool_calls'][0]['id'],
                   'content': TOOL['tool_result_content'].replace(frozen_code, code)}, *follow['messages']])
    yield from exchange('tool-result', CHAT, follow, 'chat', answer=code)
    yield from exchange('oversize', CHAT, chat('word ' * (CONTEXT + 1024)), 'refusal')
    yield from request('after-refusal', 'accepted')
    long_stop = prefill_body(number)
    rendered = yield from exchange('render-prefill', '/apply-template', long_stop)
    prefill_ids = yield from tokenize('tokenize-prefill', rendered['prompt'], special=True)
    need(50000 <= len(prefill_ids) <= 75000, 'stop prefill outside frozen workload range')
    yield from exchange('stop-prefill', CHAT, long_stop, 'prefill', reuse=(0, 64), prompt_count=len(prefill_ids))
    yield from request('after-prefill', 'recovered')
    yield from exchange('stop-decode', CHAT, chat(COUNT, stream=True, max_tokens=4096), 'decode')
    final = yield from request('after-decode', 'finished')
    return {'long_prompt': len(prefix), 'idle_occupancy': final}
