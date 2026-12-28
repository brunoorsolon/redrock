"""Frozen #111 turns, shared by live capture and offline replay."""

import math
import json
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'qwen4-rtx3080'))
import soak_workload as shared

CHAT, TOOL = shared.CHAT, shared.TOOL
CONTEXT = 98304
LEDGER = shared.LEDGER
HY_END = '<｜hy_end:opensource｜>'
USER = '<｜hy_start:opensource｜>user<｜hy_middle:opensource｜>'
DEADLINES = {'prepare': 5, 'refusal': 10, 'chat': 30, 'tool': 45,
             'completion': 90, 'prefill': 60, 'decode': 30}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def ids(tokens):
    need(isinstance(tokens, list) and tokens and all(type(t) is int and 0 <= t < 120832 for t in tokens),
         'missing or invalid Hy4 token IDs')
    return tokens


def chat(text, **settings):
    return shared.chat(text, **settings)


def stream_text(frames):
    return ''.join(shared.text(frame) for frame in frames)


def exchange(name, path, body, mode='prepare', *, prompt=None, reuse=None, rubric=None):
    spec = {'turn': name, 'path': path, 'mode': mode, 'body_sha256': shared.digest(body), 'rubric': rubric}
    raw = yield spec, body
    log = raw['native']
    payload = raw['response']
    if mode in ('prepare', 'refusal'):
        shared.no_native(log)
        if mode == 'refusal':
            error = payload['error']
            need(raw['status'] == 400 and error['type'] == 'exceed_context_size_error'
                 and error['n_prompt_tokens'] > error['n_ctx'] == CONTEXT, 'oversize did not refuse before dispatch')
        else:
            need(raw['status'] == 200 and 'error' not in payload, f'{name}: failed preparation')
        return payload

    need(raw['status'] == 200, f'{name}: HTTP {raw["status"]}')
    launches = shared.dispatch(log)
    terminals = shared.terminal_lines(log)
    need(len(launches) == len(terminals) == 1, f'{name}: missing or duplicate native dispatch/terminal')
    gen, done = shared.GEN.search(launches[0]), shared.DONE.search(terminals[0])
    need(gen and done and gen[1] == done[1] and gen[3] == done[3] and
         log.index(launches[0]) < log.index(terminals[0]), f'{name}: native task ownership mismatch')
    task, produced, count = map(int, done.groups()[:3])
    prefill_ms, decode_ms = map(float, done.groups()[3:5])
    finish, accepted, offered = done.groups()[5:8]
    cached = int(done[9])
    limit = min(body.get('max_tokens', body.get('n_predict')), CONTEXT - count - 1)
    need(int(gen[2]) == int(gen[4]) == limit and 0 <= produced <= limit
         and count == len(prompt) and 0 <= cached < count <= CONTEXT
         and accepted == offered == '0' and all(math.isfinite(x) and x >= 0 for x in (prefill_ms, decode_ms)),
         f'{name}: native budget/prompt/timing/draft mismatch')
    need(reuse is None or cached == reuse, f'{name}: native reused {cached}, expected {reuse}')
    frames, ended = shared.chunks(raw) if body.get('stream') else ([], False)
    content = stream_text(frames)
    outcome = {'task': task, 'prompt': count, 'produced': produced, 'reused': cached, 'finish': finish,
               'prefill_ms': prefill_ms, 'decode_ms': decode_ms, 'content': content}
    if mode in ('prefill', 'decode'):
        need(finish == 'cancel' and frames and not ended and shared.stop_point(mode, frames[-1])
             and not any(shared.stop_point(mode, frame) for frame in frames[:-1]), f'{name}: cancellation not exercised')
        need(raw['lines'][-1][0] <= raw['disconnect_ns'] <= raw['http_end_ns'] <= raw['native_observed_ns']
             and log.count(f"task {task}: cancelled by the client, stopping the engine's request") == 1,
             f'{name}: missing owned disconnect chronology')
        if mode == 'prefill':
            need(produced == 0 and not content and prefill_ms > 0 and decode_ms == 0
                 and frames[-1]['prompt_progress']['total'] == count, 'not a native prefill cancellation')
        else:
            need(produced > 0 and decode_ms > 0, 'not a native decode cancellation')
        return outcome
    need(produced > 0 and finish in ('stop', 'length'), f'{name}: unexpected native finish {finish}')
    if mode == 'completion':
        ends = [frame for frame in frames if frame.get('stop') is True]
        generated = ids([t for frame in frames for t in frame.get('tokens', [])])
        need(len(ends) == 1 and frames[-1] == ends[0] and len(generated) == produced
             and ends[0]['tokens_evaluated'] == count and ends[0]['tokens_predicted'] == produced
             and ends[0]['stop_type'] == ('limit' if finish == 'length' else 'eos')
             and ends[0]['timings']['cache_n'] == cached, f'{name}: HTTP/native completion mismatch')
        outcome['tokens'] = generated
    else:
        if body.get('stream'):
            need(ended and frames, f'{name}: missing chat stream terminal')
            need(len({frame['id'] for frame in frames}) == 1 and bool(frames[0]['id']), 'mixed chat stream IDs')
            usages = [frame for frame in frames if frame.get('usage')]
            need(len(usages) == 1 and usages[0] is frames[-1], 'missing final streaming usage')
            final = usages[0]
            terminal, = [c['finish_reason'] for frame in frames for c in frame['choices'] if c.get('finish_reason')]
            thought = any(c.get('delta', {}).get('reasoning_content') for f in frames for c in f['choices'])
        else:
            final = payload
            choice, = final['choices']
            terminal, msg = choice['finish_reason'], choice['message']
            outcome.update(content=msg.get('content') or '', message=msg)
            thought = bool(msg.get('reasoning_content'))
        usage = final['usage']
        need(usage['prompt_tokens'] == count and usage['completion_tokens'] == produced
             and usage['total_tokens'] == count + produced
             and usage.get('prompt_tokens_details', {}).get('cached_tokens', 0) == cached
             and terminal in (('stop', 'tool_calls') if finish == 'stop' and body.get('tools') else (finish,)),
             f'{name}: HTTP/native chat usage or finish mismatch')
        outcome['thought'] = thought
        outcome['tool_ok'] = terminal == 'tool_calls' and shared.tool_ok(outcome['message'])
    if rubric is not None:
        outcome['quality'] = ('pass' if (outcome['tool_ok'] if mode == 'tool' else finish == 'stop' and not outcome.get('tool_ok')
                              and not outcome.get('message', {}).get('tool_calls') and not outcome.get('thought') and outcome['content'].strip() == rubric) else 'miss')
    return outcome


def tokenize(name, text, *, special=False):
    result = yield from exchange('tokenize-' + name, '/tokenize',
                                 {'content': text, 'add_special': special, 'parse_special': True})
    return ids(result['tokens'])


def render(name, body):
    rendered = yield from exchange('render-' + name, '/apply-template', body)
    return rendered['prompt']


def chat_turn(name, body, *, mode='chat', rubric=None, reuse=None):
    prompt = yield from tokenize(name, (yield from render(name, body)), special=True)
    if mode == 'prefill':
        need(49000 <= len(prompt) <= 74000, 'prefill cancellation prompt outside frozen range')
    return (yield from exchange(name, CHAT, body, mode, prompt=prompt, rubric=rubric, reuse=reuse))


def complete(name, prompt, *, rubric=None, reuse=None, budget=24):
    body = {**shared.completion_body(prompt), 'n_predict': budget,
            'response_fields': ['content', 'tokens', 'stop', 'tokens_evaluated', 'tokens_predicted', 'stop_type', 'timings']}
    return (yield from exchange(name, '/completion', body, 'completion', prompt=prompt, reuse=reuse, rubric=rubric))


def first_reply():
    return (yield from chat_turn('first-reply', chat('Reply with exactly: ready', max_tokens=8), rubric='ready', reuse=0))


def cache_lanes(number, *, repeat=''):
    batch = f'{number:03d}'
    body = chat(f'Batch {batch}.\n' + LEDGER * 1050 + f'\nReply with exactly: ready {batch}')
    rendered = yield from render('long' + repeat, body)
    prefix = yield from tokenize('long' + repeat, rendered, special=True)
    need(10000 <= len(prefix) <= 18000, 'long prompt outside frozen range')
    first = yield from complete('long' + repeat, prefix, rubric=f'ready {batch}', reuse=0)
    delimiter = yield from tokenize('delimiter' + repeat, HY_END)
    need(delimiter == [120025], 'wrong Hy4 turn delimiter')
    resident = prefix + (first['tokens'][:-1] if first['finish'] == 'stop' else first['tokens'])
    resident_count = len(prefix) + len(first['tokens']) - 1

    def tail(name, word):
        instruction = f'Reply with exactly: {word} {batch}'
        msgs = [*body['messages'], {'role': 'assistant', 'content': first['content']},
                {'role': 'user', 'content': instruction}]
        rendered = yield from render(name, chat('', messages=msgs))
        head, sep, suffix = rendered.rpartition(USER + instruction)
        need(sep and head.endswith(HY_END), 'could not locate the authoritative Hy4 rendered tail')
        return (yield from tokenize(name, HY_END + sep + suffix))

    extension = resident + (yield from tail('extension' + repeat, 'onward'))
    edit = resident + (yield from tail('edit' + repeat, 'revised'))
    need(extension != edit and len(extension) > len(resident) and len(edit) > len(resident), 'not distinct extensions')
    # The final emitted token has not been forwarded. Only prompt + generated[:-1] can be resident.
    reused = yield from complete('extension' + repeat, extension, rubric=f'onward {batch}', reuse=resident_count)
    fallback = yield from complete('edited-tail' + repeat, edit, rubric=f'revised {batch}', reuse=0)
    yield from chat_turn('cache-reset' + repeat, chat('Reply with exactly: reset'), reuse=0)
    fresh = yield from complete('fresh-extension' + repeat, extension, reuse=0)
    yield from chat_turn('edit-reset' + repeat, chat('Reply with exactly: reset'), reuse=0)
    fresh_edit = yield from complete('fresh-edit' + repeat, edit, reuse=0)
    return [(shared.digest(extension), reused['tokens'], fresh['tokens']),
            (shared.digest(edit), fallback['tokens'], fresh_edit['tokens'])], {'long': first, 'extension': reused, 'edited-tail': fallback}


def cycle(number):
    scores = {}

    def score(name, body, **kwargs):
        scores[name] = yield from chat_turn(name, body, **kwargs)
        return scores[name]

    batch = f'{number:03d}'
    yield from score('short', chat(f'Reply with exactly: ready {batch}', stream=True), rubric=f'ready {batch}')
    comparisons, controls = yield from cache_lanes(number)
    scores.update(controls)
    cache = 'matched' if all(a == b for _, a, b in comparisons) else 'inconclusive'
    if cache == 'inconclusive':
        yield from chat_turn('repeat-reset', chat('Reply with exactly: reset'), reuse=0)
        repeats, _ = yield from cache_lanes(number, repeat='-repeat')
        current, repeat = comparisons[0], repeats[0]
        need(not (current[1] != current[2] and current == repeat),
             'repeatable greedy divergence between identical fresh and reused Hy4 requests')
    original = {**TOOL['request'], 'stream': False}
    attempt = yield from score('tool-call', original, mode='tool', rubric='lookup')
    if attempt['tool_ok']:
        msg = attempt['message']
        lane = 'tool-result'
    else:
        call = TOOL['expected_tool_call']
        msg = {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'hy4-fixture', 'type': 'function',
                'function': {'name': call['name'], 'arguments': json.dumps(call['arguments'])}}]}
        lane = 'tool-fixture-result'
    follow = {k: v for k, v in TOOL['followup'].items() if k != 'expected_content_substring'}
    code = str(int(TOOL['followup']['expected_content_substring']) + number)
    follow.update(tools=original['tools'], messages=[*original['messages'], msg,
                  {'role': 'tool', 'tool_call_id': msg['tool_calls'][0]['id'], 'content': 'verification code: ' + code},
                  *follow['messages']])
    yield from score(lane, follow, rubric=code)
    yield from exchange('oversize', CHAT, chat('word ' * (CONTEXT + 1024)), 'refusal')
    yield from score('after-refusal', chat(f'Reply with exactly: accepted {batch}'), rubric=f'accepted {batch}')
    yield from chat_turn('cancel-prefill', chat(f'Batch {batch}.\n' + LEDGER * 4500 + shared.COUNT,
                         stream=True, return_progress=True, max_tokens=512), mode='prefill', reuse=0)
    yield from score('after-prefill', chat(f'Reply with exactly: recovered {batch}'), rubric=f'recovered {batch}')
    yield from chat_turn('cancel-decode', chat(shared.COUNT, stream=True, max_tokens=512), mode='decode')
    yield from score('after-decode', chat(f'Reply with exactly: finished {batch}'), rubric=f'finished {batch}')
    name, question, answer, followup, expected = shared.CODING_CASES[number % len(shared.CODING_CASES)]
    prior = yield from score(name, chat(question, max_tokens=96), rubric=answer)
    messages = [{'role': 'user', 'content': question}, {'role': 'assistant', 'content': prior['content']},
                {'role': 'user', 'content': followup}]
    yield from score(name + '-followup', chat('', messages=messages, max_tokens=96), rubric=expected)
    idle = yield from chat_turn('idle-control', chat('Reply with exactly: ready', max_tokens=1), reuse=0)
    need(idle['produced'] == 1, 'idle occupancy not reached')
    return {'occupancy': idle['prompt'], 'cache': cache, 'quality': {
        k: [v['quality'], v['reused']] for k, v in scores.items()}}
