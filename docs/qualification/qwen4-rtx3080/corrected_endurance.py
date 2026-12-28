"""Frozen corrected #108 endurance admission and verdicts (not stock qualification)."""

from pathlib import Path
import re

import soak_workload as w

WORKLOAD = 'corrected-endurance-v1'
# Separate engine PR's reviewed Linux-CI-green head, packaged for z20 CUDA 86.
SOURCE = '28070e71b6a662317aee10aac5a2e0317168c8e7'
ENGINE_PR = 'https://github.com/brunoorsolon/redrock/pull/136'
SHA = '2506f78eba0d43257024e5b185bd72afeeea031542de2b1c944b00b66bc244cf'
BUILD = Path('/var/tmp/redrock-108-qualification-build.1jLoQM')
SOURCE_CHECKOUT = BUILD/'src'
SCRATCH = (BUILD, Path('/tmp/redrock-deliver-95.R4d4fs'), *map(Path, (
    '/var/tmp/redrock-108-correction.P169VD', '/var/tmp/redrock-108-guard.io53WL',
    '/var/tmp/redrock-108-engine-pr.on1fSC', '/var/tmp/redrock-108-engine-build.Xa87wR',
    '/var/tmp/redrock-95-review-worktrees.iTBruF', '/var/tmp/redrock-108-review-136.ldUZXk',
)))
PREFLIGHT_MISMATCH = 'cache-preflight-mismatch'
FIRST_SLOT = 11
LAST_SLOT = 13
EDIT_REFERENCE = [265, 24574, 220, 15, 15, 16, 248046]
HISTORY = {
    'long': '4cb9268aea72206182ee69b5992724b63afdc8563877a8f7f95d58a52294f946',
    'extension': '0a8df30a59a87fc7ccb39d6d8a0edaff9cfd9f04a02704461f23a429d91e3bd1',
    'edit': '15cb2962159f846cbb508dfcd508b930bc717c568abc4868d5d288010b96c6d0',
}


def slot(name):
    return name in tuple(f'{n:03d}' for n in range(FIRST_SLOT, LAST_SLOT + 1))
DIAGNOSTIC_SHA = '3fd6eaea4da105e39c9cd91e5961b3fa475e808d8bfe08eaeaa29992af3da2bc'
PINNED = {
    '008': ('e39e126215a4814f788434bcc07b2bbd3e2c1890cb7a07706ce5a9660fe6446b', {
        'plan.json': 'a2ea1def29fc10243e1cb0c31cd09cf7b9b55dbe6466d9ddc98bea2766ac84a2',
        'receipt.json': 'fce51a957179a570668c2f7dad9a40ea674a73886be4f52fff0e79e64281963e',
        'soak.log': 'ec579cd184b39893540ad2cf8b382bfd9a0e128987d7c5886f780be1bc68f9af',
        'trace.jsonl': '9d740f06a7612150141fb0826ae50f75b40f81686660df43cc2bb3457f616de5',
    }),
    '009': ('64bdb0019f8ff3688decadc69083b38276d7cd512d21b16455d00e7f59ccbc9e', {
        'plan.json': '2ae0be2366baeaf0b4d0d908a10cca81179a4b5a1cc6cd83554b6875a07fb5ca',
        'receipt.json': '0e99cfade974ef3bc1978046ddf9dd2f3d05ba7a0370d9c3eea571b618b9e7c0',
        'trace.jsonl': '18a83f37b667a961929c734697d6d101a301d4b683b605f1f5db754a74222868',
        'engine-cold.log': 'db58fb63f6a020e08c4187ca2c2037913dddb3bd8ea22039fc617852d165a50a',
        'engine-deep.log': '531f197bbfa54d0cf065deaf8748b3a6a542647b776cec35068c0204a1915eb2',
        'engine-periodic.log': 'c40a0591d50416d3170ee90cf40e14728dbff3bc92232604aa36d84c50f574f7',
        'engine-split.log': '36ffd0af31cbe01e4ed8bdecb887db94f468cfcbfe39fa57cbe527972411f175',
    }),
    '010': ('c6cd40ce1576b8a8e35e2f58cf4abe8cc6697a28dd495a9391960cf5c2ecfd88', {
        'plan.json': '356978847f12fa3f5cd6f9d3c9d07b76b271d087a9ea0cfd79355aa0b4fc73a0',
        'receipt.json': '5129a68b5a7081091adca58ab25ea965312f83a5349a80608df5a3ecdb91c390',
        'soak.log': '6e74aac02d5700b954dcfa5c976ac9f5c9f5fda823f410c56b2897750f9f1730',
        'trace.jsonl': '20f7bbeb1d7116157e74635a249927d9e95bb181ce3bf3550ce98939bbe59f32',
    }),
}
RECEIPTS = {name: files['receipt.json'] for name, (_, files) in PINNED.items()}


def engine_pin(stock_sha):
    w.need(re.fullmatch(r'[0-9a-f]{40}', SOURCE) and int(SOURCE, 16)
           and re.fullmatch(r'[0-9a-f]{64}', SHA) and int(SHA, 16)
           and re.fullmatch(r'https://github\.com/brunoorsolon/redrock/pull/[1-9]\d*', ENGINE_PR)
           and not ENGINE_PR.endswith('/132'), 'reviewed engine PR/source/build pins are not bound')
    exe = BUILD/f'candidate-{SOURCE[:10]}'/'runtime/bin/strata-poly-qwen4'
    w.need(SHA not in (stock_sha, DIAGNOSTIC_SHA,
                       '15c0cacf8b2d664e8fb4934daa8ba018682bde78bea616881da2e5fddba059a1')
           and SOURCE != 'dc9b10057b5a3eed961bb196254f88839bf4f35b',
           'stock or diagnostic artifact cannot qualify endurance')
    return {'source': SOURCE, 'pr': ENGINE_PR, 'binary': str(exe), 'sha256': SHA,
            'source_checkout': str(SOURCE_CHECKOUT), 'scratch': list(map(str, SCRATCH))}


def prerequisites(root):
    import soak_evidence as e
    for name, (digest, files) in PINNED.items():
        path = root/name
        w.need(e.retained_matches(path, files), f'{name}: independently reviewed evidence changed')
        plan = e.read_json((path/'plan.json').read_bytes())
        w.need(w.digest(plan) == digest, f'{name}: wrong prerequisite plan')
        records = iter(e.rows(path/'trace.jsonl'))
        reserve = end = next(records)
        ram = []
        for end in records:
            if end['event'] == 'ram':
                ram.append(end)
        seal = e.read_json((path/'receipt.json').read_bytes())
        w.need(reserve['attempt'] == name and reserve['plan'] == digest
               and end['event'] == 'end' and end['clean'] is True and end['failure'] is None
               and seal == {'hash': end['hash'], 'seq': end['seq']}
               and end['logs'] == {n: h for n,h in files.items() if n.endswith('.log')}
               and [r['phase'] for r in ram] == ['opening', 'closing']
               and all(r['command'] == plan['ram_command'] and e.integrity(r['output'], r['returncode']) for r in ram),
               f'{name}: missing clean reviewed seal or RAM checks')
        if name == '010':
            w.need(plan['head'] == '05dfc8926f70ddf13301d3220d34cd034297c1a2'
                   and plan['prerequisite_receipts'] == {k: RECEIPTS[k] for k in ('008', '009')}
                   and plan['inputs']['engine']['sha256'] == DIAGNOSTIC_SHA,
                   '010: wrong reviewed guard or engine provenance')
    return RECEIPTS


class PreflightMismatch(ValueError):
    pass


def challenge(history):
    """One exact cold and prepared comparison before ordinary warm-up."""
    try:
        yield from _challenge(history)
    except (ValueError, KeyError, TypeError) as error:
        raise PreflightMismatch(str(error)) from error


def _challenge(history):
    for lane, chain in (('cold', [('edit', 0)]),
                        ('rewind', [('long', 0), ('extension', 33850), ('edit', 32768)])):
        yield from w.exchange(f'pin-{lane}-reset', w.CHAT, w.chat('Reply with exactly: reset'), 'chat',
                              graded=True, match_terminal=True)
        for turn, reused in chain:
            body = w.completion_body(history[turn])
            exchange = w.exchange(f'pin-{lane}-{turn}', '/completion', body, 'completion',
                                  answer='revised 001' if turn == 'edit' else None,
                                  reuse=(reused, reused), prompt_count=len(body['prompt']), graded=True)
            raw = yield next(exchange)
            try:
                exchange.send(raw)
            except StopIteration as result:
                ids, _ = result.value
            else:
                raise ValueError('incomplete historical exchange')
            (terminal,) = w.native(raw['native'])
            w.need(int(w.GEN.search(w.dispatch(raw['native'])[0])[2]) == 32, 'wrong historical GEN cap')
            if turn == 'edit':
                w.need(ids == EDIT_REFERENCE and w.quality({'turn': turn, 'mode': 'completion',
                       'rubric': 'revised 001'}, raw) == 'pass' and terminal[5] == 'stop',
                       f'{lane}: historical edit differs from exact reviewed reference')


def verdicts(report):
    trusted = report.get('trusted') is True and report.get('workload') == WORKLOAD
    cache = trusted and report.get('final_binary_cache') == 'passed'
    evidence = ('trusted' if trusted else 'untrusted (sealed)' if report.get('evidence_sealed')
                else 'untrusted (partial or missing)')
    failures = report.get('failure_events', [])
    mismatch = any(event.get('reason') == PREFLIGHT_MISMATCH for event in failures)
    observed = {event['reason'] for event in failures
                if event.get('reason') in ('memory', 'phase-stall', 'startup-timeout', 'restart-process-exit')}
    observed.update(event['reason'] for event in report.get('vram_events', []))
    scores = report.get('model_quality', {})
    tool_coverage = any(counts.get('pass', 0) + counts.get('miss', 0) for period in ('early', 'late')
                        for counts in scores.get(period, {}).get('tool-result', {}).values())
    return {
        'numeric_fidelity': {'status': 'unproven', 'reason': 'no independent same-weight numerical reference'},
        'engine_protocol_cache': {'status': 'pass' if cache and tool_coverage else 'unproven',
            'cache': 'exact historical edit on this binary' if cache else 'unproven',
            'tool_round_trip': 'observed' if trusted and tool_coverage else 'unproved',
            'observed_mismatch': mismatch, 'evidence': evidence},
        'operational_stability': {'status': 'observed failure' if observed else
            'pass' if trusted and report.get('window') == report.get('restart') == 'passed' else 'incomplete',
            'observed_failures': sorted(observed), 'evidence': evidence,
            'window': report.get('window'), 'restart': report.get('restart')},
        'model_capability': {'status': 'observations only' if scores else 'unmeasured', 'grade': None,
                             'coverage': scores, 'followup': report.get('quality_followup', []), 'evidence': evidence},
    }
