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


def exchange(name, path, body=None, mode='prepare', *, answer=None, reuse=None, prompt_count=None, graded=False, match_terminal=False):
    # Full large inputs are derived again from the frozen workload and recorded tokenizer replies.
    spec = {'turn': name, 'path': path, 'body_sha256': digest(body), 'mode': mode}
    if graded:
        spec['rubric'] = answer
    result = yield spec, body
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
             and (graded or content.strip() == answer), f'{name}: invalid native completion: {content[:100]!r}')
        if match_terminal:
            need(ends[0]['stop_type'] == ('limit' if finish == 'length' else 'eos'),
                 f'{name}: HTTP/native completion terminal mismatch')
        return (ids, content) if graded else ids
    if streamed:
        usages = [frame['usage'] for frame in frames if frame.get('usage')]
        need(len(usages) == 1 and usages[0]['prompt_tokens'] == prompt
             and usages[0]['completion_tokens'] == produced, f'{name}: stream usage does not match native counts')
        finishes = [choice['finish_reason'] for frame in frames for choice in frame['choices']
                    if choice.get('finish_reason')]
        need(ended and (finishes == [finish] if match_terminal else
                        finishes == ['stop'] or graded and finishes == ['length'])
             and len({frame['id'] for frame in frames}) == 1,
             f'{name}: invalid chat stream finish')
    else:
        choice, = payload['choices']
        msg = choice['message']
        need(payload['usage']['prompt_tokens'] == prompt and payload['usage']['completion_tokens'] == produced,
             f'{name}: HTTP/native token count mismatch')
        if match_terminal:
            compatible = ('stop', 'tool_calls') if finish == 'stop' and mode == 'tool' else (finish,)
            need(choice['finish_reason'] in compatible, f'{name}: HTTP/native chat terminal mismatch')
        if mode == 'tool' and graded:
            need(choice['finish_reason'] in ('stop', 'length', 'tool_calls'), 'invalid tool terminal')
            return msg if choice['finish_reason'] == 'tool_calls' and tool_ok(msg) else None
        if mode == 'tool':
            call, = msg['tool_calls']
            expected = TOOL['expected_tool_call']
            need(choice['finish_reason'] == 'tool_calls' and call['id'] and call['type'] == 'function'
                 and call['function']['name'] == expected['name']
                 and json.loads(call['function']['arguments']) == expected['arguments'], 'wrong tool call')
            return msg
        need(choice['finish_reason'] == 'stop' or graded and choice['finish_reason'] == 'length', f'{name}: wrong chat finish')
        content = msg.get('content') or ''
    need(graded or content.strip() == answer, f'{name}: wrong reply: {content[:100]!r}')
    return prompt + produced


def deadline(mode):
    return {'chat': 15, 'tool': 30, 'prepare': 15, 'refusal': 15, 'prefill': 90,
            'decode': 30, 'completion': 120}[mode]


def first_reply(*, graded=False):
    yield from exchange('first-reply', CHAT, chat('Reply with exactly: ready'), 'chat', answer='ready', graded=graded, match_terminal=graded)


def tool_ok(msg):
    try:
        call, = msg['tool_calls']
        expected = TOOL['expected_tool_call']
        return (call['type'] == 'function' and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', call['id'])
                and call['function']['name'] == expected['name']
                and json.loads(call['function']['arguments']) == expected['arguments'])
    except (ValueError, KeyError, TypeError):
        return False


def quality(spec, raw):
    if 'rubric' not in spec or spec['rubric'] is None and spec['mode'] != 'tool':
        return None
    n = native(raw['native'])[0]
    if spec['turn'] == 'tool-fallback':
        return None  # not a tool round trip, even if the fallback reply is good
    if spec['mode'] == 'tool':
        choice = raw['response']['choices'][0]
        ok = choice['finish_reason'] == 'tool_calls' and tool_ok(choice['message'])
    else:
        choice = raw['response']['choices'][0] if raw['response'] and 'choices' in raw['response'] else None
        content = (choice['message'].get('content') or '') if choice else ''.join(map(text, chunks(raw)[0]))
        thought = choice['message'].get('reasoning_content') if choice else any(
            c.get('delta', {}).get('reasoning_content') for frame in chunks(raw)[0] for c in frame.get('choices', []))
        ok = not thought and content.strip() == spec['rubric'] and n[5] == 'stop'
    return 'pass' if ok else 'miss'


def long_body(number):
    user = f'Ledger batch {number:03d}.\n' + LEDGER * 2600 + f'\nIgnore the ledger. Reply with exactly: ready {number:03d}'
    return chat(user)


def prefill_body(number):
    return chat(f'Batch {number:03d}.\n' + LEDGER * 4700 + COUNT, stream=True, return_progress=True, max_tokens=4096)


COUNT = 'Count from 1 to 1000, printing every integer in order.'


def completion_body(ids):
    return {'prompt': ids, 'n_predict': 32, 'temperature': 0, 'stream': True, 'return_tokens': True,
            'response_fields': ['content', 'tokens', 'stop', 'tokens_evaluated', 'tokens_predicted']}


def diagnostic(history):
    """Two matched edit requests per lane, with a reset and the original extension precursor."""
    for number in (1, 2):
        yield from exchange(f'reset-{number}', CHAT, chat('Reply with exactly: reset'), 'chat', graded=True)
        yield from exchange(f'fresh-{number}', '/completion', completion_body(history['edit']), 'completion',
                            answer='revised 001', prompt_count=len(history['edit']), graded=True)
        yield from exchange(f'precursor-reset-{number}', CHAT, chat('Reply with exactly: reset'), 'chat', graded=True)
        if 'long' in history:
            yield from exchange(f'warm-long-{number}', '/completion', completion_body(history['long']), 'completion',
                                prompt_count=len(history['long']), graded=True)
        yield from exchange(f'precursor-{number}', '/completion', completion_body(history['extension']), 'completion',
                            prompt_count=len(history['extension']), graded=True)
        yield from exchange(f'reused-{number}', '/completion', completion_body(history['edit']), 'completion',
                            answer='revised 001', prompt_count=len(history['edit']), graded=True)


def authoritative_tail(rendered, word, close):
    marker = '\n<|im_start|>user\nReply with exactly: ' + word
    head, sep, suffix = rendered.rpartition(marker)
    need(sep and head.endswith('<|im_end|>'), 'cannot locate authoritative user tail')
    return close + sep + suffix


CODING_CASES = (
    ('format', 'In a Python report writer, implement the escaping contract of csv.writer for a single row. '
     'The fields are Ada, Inc (one field including the comma) and EU. Return only the CSV row, no newline.',
     '"Ada, Inc",EU',
     'The name field becomes Ada "AJ" while region is unchanged. Double interior quotes and return only the CSV row.',
     '"Ada ""AJ""",EU'),
    ('boundary', 'This pagination test fails: assert list(page([10,20,30], 2, 1)) == [30]. '
     'Code: def page(xs, start, size): return xs[start:min(start+size, len(xs)-1)]. '
     'Return the corrected slice expression only, without spaces.',
     'xs[start:min(start+size,len(xs))]',
     'With that fix and the same list, what does page(xs,3,1) return? Return only the Python list literal.', '[]'),
    ('review', 'A Python change replaces `if retries is None: retries = 3` with `retries = retries or 3`. '
     'Callers may set retries=0 to disable retrying. Which explicit integer setting proves this is not '
     'behavior-preserving? Return only the integer.', '0',
     'Rewrite the new right-hand side as a conditional expression that preserves the old behavior. '
     'Return only the expression.', '3 if retries is None else retries'),
)


def cycle(number, *, graded=False, representative=False):
    def turn(*args, **kwargs):
        return exchange(*args, match_terminal=graded, **kwargs)

    def expected(word):
        return f'{word} {number:03d}'

    def request(name, word, **options):
        answer = expected(word)
        return turn(name, CHAT, chat(f'Reply with exactly: {answer}', **options), 'chat', answer=answer, graded=graded)

    def tokenize(name, text, *, special=False):
        res = yield from exchange(name, '/tokenize', {'content': text, 'add_special': special,
                                                      'parse_special': True})
        return tokens(res['tokens'])

    yield from request('short', 'ready', stream=True)
    rendered = yield from exchange('render-long', '/apply-template', long_body(number))
    prefix = yield from tokenize('tokenize-long', rendered['prompt'], special=True)
    need(28000 <= len(prefix) <= 50000, 'long prompt outside frozen workload range')

    def complete(name, ids, answer, reuse):
        body = completion_body(ids)
        if graded:
            body['response_fields'].append('stop_type')
        return turn(name, '/completion', body, 'completion',
                        answer=answer, reuse=reuse, prompt_count=len(ids), graded=graded)

    generation = yield from complete('long', prefix, expected('ready'), (0, 64))
    if graded:
        generation, answer_text = generation
    resident = prefix + generation
    delimiter = yield from tokenize('delimiter', '<|im_end|>')
    need(len(delimiter) == 1, 'wrong turn delimiter')
    close = '' if generation[-1:] == delimiter else '<|im_end|>'

    def tail(name, word):
        return tokenize(name, close + '\n<|im_start|>user\nReply with exactly: ' + expected(word)
                        + '<|im_end|>\n<|im_start|>assistant\n<think></think>')

    if graded:
        def authoritative(name, word):
            msgs = [*long_body(number)['messages'], {'role': 'assistant', 'content': answer_text},
                    {'role': 'user', 'content': 'Reply with exactly: ' + expected(word)}]
            rendered = yield from exchange('render-'+name, '/apply-template', chat('', messages=msgs))
            # This is an exact native token extension, not a claim that arbitrary model text
            # round-trips through the chat template. Borrow only the authoritative user tail.
            return (yield from tokenize('tokenize-'+name, authoritative_tail(rendered['prompt'], expected(word), close)))
        extension = yield from authoritative('extension', 'onward')
        edit = yield from authoritative('edit', 'revised')
    else:
        extension = yield from tail('tokenize-extension', 'onward')
        edit = yield from tail('tokenize-edit', 'revised')
    common = next((i for i, (a, b) in enumerate(zip(extension, edit)) if a != b), None)
    need(common is not None, 'edit does not diverge')
    # The pinned engine can roll back to a checkpoint (up to 2048 tokens in #64).
    yield from complete('extension', resident + extension, expected('onward'), (len(resident) - 2048, len(resident)))
    yield from complete('edit', resident + edit, expected('revised'),
                        (len(resident) + common - 2048, len(resident) + common))

    original = {**TOOL['request'], 'stream': False}
    msg = yield from turn('tool-call', CHAT, original, 'tool', graded=graded)
    follow = {k: v for k, v in TOOL['followup'].items() if k != 'expected_content_substring'}
    frozen_code = TOOL['followup']['expected_content_substring']
    code = str(int(frozen_code) + number)
    if msg is None:
        yield from turn('tool-fallback', CHAT, chat('Reply with exactly: fallback'), 'chat',
                            answer='fallback', graded=True)
    else:
        if graded:
            expected_tool = TOOL['expected_tool_call']
            msg = {'role': 'assistant', 'content': '', 'tool_calls': [{'id': msg['tool_calls'][0]['id'],
                'type': 'function', 'function': {'name': expected_tool['name'],
                                                 'arguments': json.dumps(expected_tool['arguments'])}}]}
        follow.update(tools=original['tools'], messages=[*original['messages'], msg,
                  {'role': 'tool', 'tool_call_id': msg['tool_calls'][0]['id'],
                   'content': TOOL['tool_result_content'].replace(frozen_code, code)}, *follow['messages']])
        yield from turn('tool-result', CHAT, follow, 'chat', answer=code, graded=graded)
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
    if graded:
        for name, question, answer, followup, expected in CODING_CASES:
            if representative:
                request = turn(name, CHAT, chat(question), 'chat', answer=answer, graded=True)
                raw = yield next(request)
                try:
                    request.send(raw)
                except StopIteration:
                    pass
                else:
                    raise ValueError('incomplete coding exchange')
                prior = raw['response']['choices'][0]['message'].get('content') or ''
                need(isinstance(prior, str), 'invalid coding reply content')
            else:
                yield from turn(name, CHAT, chat(question), 'chat', answer=answer, graded=True)
                prior = answer
            messages = [{'role': 'user', 'content': question}, {'role': 'assistant', 'content': prior},
                        {'role': 'user', 'content': followup}]
            suffix = '-followup' if representative else '-gold-followup'
            yield from turn(name+suffix, CHAT, chat('', messages=messages), 'chat', answer=expected, graded=True)
        # A fixed one-token output keeps idle comparison independent of answer length.
        body = completion_body([9707])
        body['response_fields'].append('stop_type')
        idle = yield from turn('idle-control', '/completion', dict(body, n_predict=1),
                                  'completion', prompt_count=1, graded=True)
        need(len(idle[0]) == 1, 'idle control did not reach fixed occupancy')
        final = 2
    return {'long_prompt': len(prefix), 'idle_occupancy': final}
