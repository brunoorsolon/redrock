"""#108 frozen envelope, durable ledger, deterministic evidence verdict."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

import corrected_endurance as ce
from soak_workload import (CONTEXT, TEMPLATE, completion_body, cycle, deadline, diagnostic, digest, first_reply,
                           native, need, no_native, quality, text, tokens)

GIB = 1024**3
MIB = 1024**2
NS = 10**9
GPU = 'GPU-81c383ac-6537-0a43-cf95-47a50b07d46c'
DEVICE = ['NVIDIA GeForce RTX 3080', '8.6', '20480', '620.85.02']
VRAM_TRIP = 18 * GIB
VRAM_LIMIT = 19 * GIB
VRAM_POLICY = 'owner-amended:monitored-whole-card-v1'
RAM_CAP = 44 * GIB
RAM_TRIP = 42 * GIB
AVAILABLE_TRIP = 9 * GIB
DEVICE_BASELINE = 64 * MIB
HOST_BASELINE = 2 * GIB
WINDOW = 7200
CYCLES = 10
INTERVAL = .5
GAP = 2
QUIET = 10
REQUEST = 120
CADENCE = 60  # frozen diagnostic schema (d07ddec)
ENDURANCE_CADENCE = 90
CYCLE_LIMIT = 240
GROWTH = {'fds': 8, 'threads': 8, 'private_bytes': 512*MIB, 'rss_bytes': GIB,
          'mapped_file_shmem_rss_bytes': GIB}
STARTUP = 120
RAM_TIME = 120
HASH_TIME = 480
CLEAN = 20
START_SLACK = 10
PHASE_SECONDS = {'quiet': QUIET + 2*GAP, 'verify': HASH_TIME + 60,
                 'opening': RAM_TIME+CLEAN+GAP, 'closing': RAM_TIME+CLEAN+GAP,
                 'launch': STARTUP+2*GAP, 'restart': STARTUP+2*GAP, 'warmup': CYCLE_LIMIT,
                 'window': WINDOW+CYCLE_LIMIT+GAP, 'diagnostic': 1100, 'fault': CLEAN+GAP,
                 'abort': CLEAN+GAP, 'diagnostic-cleanup': CLEAN+GAP, 'restart-cleanup': CLEAN+GAP,
                 'first-reply': 15+CLEAN+GAP, 'finish': CLEAN+GAP}
GRANT = 'redrock-108-owner-override:z20-cuda86-131072/no-cumulative-expiry'
FILE_BYTES = 192 * MIB
SLOTS = 8
RETAIN = 10 * GIB
# Each attempt has at most six fixed files and one directory. Keep a filesystem margin.
SLOT_BYTES = 1280 * MIB - MIB
FILES = {'plan.json', 'trace.jsonl', 'receipt.json', 'soak.log', 'restart.log', 'stop'}
PORT = 41680
UNIT_PREFIX = 'redrock-108-'
EPOCH = Path('/proc/sys/kernel/random/boot_id')
PIN = {
    'engine': ('~/redrock-candidates/qwen4-cuda86-080c577/runtime/bin/strata-poly-qwen4',
               '93c482d25525ee5a8136abcbbbb0c07f0327803fb1ed9bdc41fa9dc6f417b949'),
    'adapter': ('~/redrock-candidates/qwen4-adapter-4152f98/build/unbiased-strata',
                '0588c447d71cfc5775fe0f421c9daf968f9f5fa6e02fbee2eee737c77e46ae9a'),
    'model': ('~/.local/share/redrock/models/ISTA-DASLab@Qwen4-35B-A3B-GSQ-RCO-GGUF@'
              '5ad37d0645bfce69cab202c1077fad1243e25bed/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf',
              '6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033'),
    'ram': ('~/.local/share/redrock/evidence-87.lpf4vx/ram',
            'd52d0aa721f6cd8b888396c537daff3da87e49f8ab02267ab1b0ccdd20d80ca3'),
}
TABLE = '7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49'
RAM_RESULT = re.compile(r'ram: 40 passes of 14\.0 GiB on the CPU, 8 threads, \d+ s, (\d+) wrong blocks\n')
RECOVERABLE = {'contended', 'headroom', 'stopped'}


VERIFY_FIRST = 'verify-first-v1'
ADMISSION_WAIT = 30


def limits(workload='diagnostic-002', admission=None):
    result = {key: globals()[key] for key in ('WINDOW', 'CYCLES', 'CYCLE_LIMIT', 'STARTUP', 'RAM_TIME', 'HASH_TIME',
            'INTERVAL', 'GAP', 'QUIET', 'REQUEST', 'CADENCE', 'GROWTH', 'CLEAN', 'RETAIN',
            'SLOTS', 'FILE_BYTES', 'START_SLACK',
            'SLOT_BYTES', 'VRAM_TRIP', 'VRAM_LIMIT', 'RAM_CAP', 'RAM_TRIP', 'AVAILABLE_TRIP',
            'DEVICE_BASELINE', 'HOST_BASELINE', 'PHASE_SECONDS')}
    if workload in ('endurance', ce.WORKLOAD):
        result['CADENCE'] = ENDURANCE_CADENCE
    if admission == VERIFY_FIRST:
        result['PHASE_SECONDS'] = {**PHASE_SECONDS, 'quiet': ADMISSION_WAIT}
    if workload == ce.WORKLOAD:
        result['PHASE_SECONDS']['cache-preflight'] = 550
        result['corrected_slots'] = [ce.FIRST_SLOT, ce.LAST_SLOT]
    return result


def strict_dict(pairs):
    out = {}
    for key, value in pairs:
        need(key not in out, f'duplicate JSON key {key}')
        out[key] = value
    return out


def read_json(data):
    return json.loads(data, object_pairs_hook=strict_dict,
                      parse_constant=lambda value: need(False, f'non-finite JSON: {value}'))


def sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic(path, value):
    # Exclusive durable records; a truncated write is an unrecoverable reservation.
    with path.open('xb') as stream:
        stream.write((json.dumps(value, sort_keys=True, allow_nan=False) + '\n').encode())
        stream.flush()
        os.fsync(stream.fileno())
    sync_dir(path.parent)


def file_record(path):
    path = Path(path).resolve(strict=True)
    st = path.stat()
    need(stat.S_ISREG(st.st_mode), f'not a file: {path}')
    return {'path': str(path), 'device': st.st_dev, 'inode': st.st_ino, 'size': st.st_size,
            'mtime_ns': st.st_mtime_ns, 'ctime_ns': st.st_ctime_ns}


def sha_file(path, deadline=None):
    sha = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while data := stream.read(MIB):
            if deadline is not None:
                need(time.monotonic() < deadline, 'pin verification deadline')
            sha.update(data)
    return sha.hexdigest()


def command(inputs):
    return [inputs['adapter']['path'], '--engine', inputs['engine']['path'], '-m', inputs['model']['path'],
            '--host', '127.0.0.1', '--port', str(PORT), '--jinja', '--parallel', '1', '--alias', 'qwen4',
            '--', '--max-context', str(CONTEXT), '--no-draft', '--lookup', '0', '--window', '1',
            '--vram-reserve-mib', '2048']


def ram_command(inputs):
    return [inputs['ram']['path'], inputs['model']['path'], '14', '40', '8']


def integrity(output, code):
    match = RAM_RESULT.fullmatch(output)
    return code == 0 and bool(match) and int(match[1]) == 0


class Trace:
    def __init__(self, path):
        self.path = path
        self.tail = '0' * 64
        self.index = 0
        self.size = 0

    def emit(self, event, **fields):
        row = dict(event=event, seq=self.index, prev=self.tail, ns=time.monotonic_ns(), **fields)
        if event == 'end':
            row['elapsed_ns'] = row['ns'] - row['reservation_ns'] if row['started_ns'] else 0
        chain = digest(row)
        raw = (json.dumps(dict(row, hash=chain), separators=(',', ':'), allow_nan=False) + '\n').encode()
        need(self.size + len(raw) <= FILE_BYTES, 'trace byte limit')
        with self.path.open('ab' if self.index else 'xb') as stream:
            stream.write(raw)
            stream.flush()
            if event in ('reservation', 'start', 'window-seal', 'end'):
                os.fsync(stream.fileno())
        if not self.index:
            sync_dir(self.path.parent)
            sync_dir(self.path.parent.parent)
        self.index += 1
        self.tail = chain
        self.size += len(raw)
        return row['ns']


def rows(path):
    prev, ns, size = '0' * 64, 0, 0
    with path.open('rb') as stream:
        for seq, raw in enumerate(stream):
            size += len(raw)
            need(raw.endswith(b'\n') and size <= FILE_BYTES, 'incomplete/oversize trace')
            row = read_json(raw)
            chain = row.pop('hash')
            need(type(row['ns']) is int and row['ns'] > ns and row['prev'] == prev and row['seq'] == seq
                 and digest(row) == chain, 'trace chain or chronology damaged')
            prev, ns = chain, row['ns']
            yield dict(row, hash=chain)


LOG_NAMES = {'launch': 'soak.log', 'restart': 'restart.log'}


def log_digests(directory, *, persist=False):
    hashes = {}
    for name in LOG_NAMES.values():
        path = directory / name
        if path.exists():
            if persist:
                with path.open('rb') as raw:
                    os.fsync(raw.fileno())
            hashes[name] = sha_file(path)
    if persist:
        sync_dir(directory)
    return hashes


# Independently reconciled attempt 001 at 37ee70f72b73: the only payload was opening RAM.
# Exit 0/zero differences followed the exact Python 3.14 warning; later cleanup and baseline
# were confirmed. Bind the entire sealed evidence, not a class of warning-prefixed results.
RECONCILED_001 = {
    'plan.json': 'a50aec66b9d42e2b3db690ef45b71d4675e355d59e5171c45e11bf535d5e255a',
    'trace.jsonl': '9e797368af5cec6516db3ee95d3cae12587e7c5e7e0494e764bc8f4ccd48d4f0',
    'receipt.json': '686531a3766354052b63f5367c5972354c6672475f3ae5e0c1e3acce49c617a6',
}


# Owner-authorized continuation, not a passed cleanup, integrity check or replay.
RECONCILED_002 = {
    'plan.json': '3de516b1cddab374a869bf1d95cb296a8488f8b11bf43290302eb8222e1dfcb4',
    'trace.jsonl': '7dc96913993fe732938fae23ea6407edd99637331ebf7e3de26424e5b44d232c',
    'receipt.json': '12664f6782c74bfa1bd26d65c41a181e10f2c6e265e0d19624a4f8a980c4b6ee',
    'soak.log': '8e38728ac44bbd1232b28050284344a3413240d15f513fb104f610d13ae5cd56',
}


# 003 stopped on a retired owned client. The independently observed later idle baseline
# does not replace closing RAM. Only this sealed record may precede a fresh diagnostic.
RECONCILED_003 = {
    'plan.json': '0b2a342e0f70fa22665b5f32c1119d099c9e4222c56fbf8bf15462ad914abbba',
    'trace.jsonl': '9a504a4fa6de98365aa3a92542fcf2d7c78b3a279d30ed1680182690869645d3',
    'receipt.json': '0e934f3249b9dbc28063eb8436695a8f94f062e0996cb6d8e980c7887eb9d944',
    'soak.log': '0975bde2719be99a56fcc79e58722eb5e515d5ca8f41e8cab9e1e5f4d0b252cd',
}


# 005 is not trusted: confirmed regression in workload, but no closing RAM.
RECONCILED_005 = {
    'plan.json': 'c986960e47d4c0c92552021afc157ff0f9d13c0a3951d4b03f951510f381326b',
    'trace.jsonl': '2996c72aaa5945eb9967c2d04b9ae5a3c520d55b6dd997f7d77e48370598d107',
    'receipt.json': '2335e47abebfde84edf215c7d6cb580279e7c518c54b701bd9a2b129295eec26',
    'soak.log': '75b07e120717da6ca0b1a62f7dbbc5adaa0d1b1bd98b683249c09fcfa37b1089',
}


def retained_matches(directory, expected):
    return {p.name for p in directory.iterdir()} == expected.keys() and all(
        (path := directory / name).is_file() and not path.is_symlink() and path.stat().st_size <= 2*MIB
        and sha_file(path) == value for name, value in expected.items())


EDIT_002 = '15cb2962159f846cbb508dfcd508b930bc717c568abc4868d5d288010b96c6d0'


def diagnostic_input(directory, *, warm_chain=False):
    need(directory.name == '002' and retained_matches(directory, RECONCILED_002), 'historical 002 differs')
    events = [row for row in rows(directory / 'trace.jsonl') if row.get('phase') == 'window']
    by_turn = {row['spec']['turn']: row for row in events if row['event'] == 'result'}
    ids = lambda turn: tokens(by_turn[turn]['raw']['response']['tokens'])
    generation = [t for _, line in by_turn['long']['raw']['lines'] if line.startswith('data: {')
                  for t in read_json(line[6:]).get('tokens', [])]
    prefix = ids('tokenize-long')
    resident = prefix + tokens(generation)
    edit, extension = resident + ids('tokenize-edit'), resident + ids('tokenize-extension')
    requests = {row['spec']['turn']: row['spec']['body_sha256'] for row in events if row['event'] == 'request'}
    need(digest(completion_body(edit)) == requests['edit'] == EDIT_002
         and digest(completion_body(extension)) == requests['extension'], 'historical request digest mismatch')
    old = by_turn['edit']['raw']
    terminal, = native(old['native'])
    history = {'edit': edit, 'extension': extension, 'edit_digest': EDIT_002, 'historical_reused': int(terminal[-1]),
               'historical_finish': terminal[5], 'historical_lines': old['lines']}
    if warm_chain:
        need(digest(completion_body(prefix)) == requests['long'], 'historical long request digest mismatch')
        history.update(long=prefix, long_digest=requests['long'], historical_chain_reuse={
            turn: int(native(by_turn[turn]['raw']['native'])[0][-1]) for turn in ('long', 'extension', 'edit')})
    return history


def account(directory, *, diagnostic_retry=False, require_failure=False):
    """Check eligibility to continue; return rounded elapsed seconds for reporting only."""
    if directory.name == '001' and retained_matches(directory, RECONCILED_001):
        return 163
    if directory.name == '002' and retained_matches(directory, RECONCILED_002):
        return 205
    if diagnostic_retry and directory.name in ('003', '005'):
        match, seconds = (RECONCILED_003, 237) if directory.name == '003' else (RECONCILED_005, 330)
        if retained_matches(directory, match):
            return seconds
    trace = iter(rows(directory / 'trace.jsonl'))
    reserve = next(trace)
    need(reserve['event'] == 'reservation' and reserve['attempt'] == directory.name, 'wrong reservation')
    tail = reserve
    started = pending_ram = opening = closing = cleanup = latest = None
    preflight_mismatch = False
    logs = set()
    plan_path = directory / 'plan.json'
    plan = read_json(plan_path.read_bytes()) if plan_path.exists() else None
    if plan is not None:
        need(reserve['plan'] == digest(plan), 'retained plan mismatch')
    for row in trace:
        device = row_device(row)
        need(not device or not vram_trip(device), 'observed VRAM trip; no automatic retry')
        event = row['event']
        if event == 'start':
            need(started is None and row['boot'] == reserve['boot']
                 and row['ns'] - reserve['ns'] < START_SLACK * NS, 'duplicate or late start')
            started = row['ns']
        elif event == 'payload':
            need(started and plan is not None and not pending_ram and not closing, 'invalid payload order')
            phase = row['phase']
            if row['role'] == 'command':
                need(opening and ((phase == 'launch' and latest is None) or
                     (phase == 'restart' and logs == {'soak.log'} and cleanup is not None)),
                     'server payload lacks opening check or prior cleanup')
                latest, cleanup = row['ns'], None
                logs.add(LOG_NAMES[phase])
            else:
                need(row['role'] == 'ram_command' and ((phase == 'opening' and not opening and latest is None)
                     or (phase == 'closing' and opening and cleanup is not None and row['cleanup_ns'] == cleanup)),
                     'RAM payload out of order')
                pending_ram = phase
        elif event == 'ram':
            need(pending_ram == row['phase'] and plan is not None and row['command'] == plan['ram_command']
                 and integrity(row['output'], row['returncode']), 'RAM order, difference or incomplete check; no retry')
            if pending_ram == 'opening':
                opening = row['ns']
            else:
                closing = row['ns']
            pending_ram = None
        elif event == 'failure' and row.get('reason') == ce.PREFLIGHT_MISMATCH:
            preflight_mismatch = True
        elif event == 'cleanup':
            need(opening and not pending_ram and not closing and row['server_payload'] == latest
                 and row['ns'] > (latest or opening) and row['owned_left'] == row['device_owned_left'] == [],
                 'cleanup does not follow latest payload')
            cleanup = row['ns']
        tail = row
    receipt = read_json((directory / 'receipt.json').read_bytes())
    need(receipt == {'hash': tail['hash'], 'seq': tail['seq']} and tail['event'] == 'end', 'unsealed ledger')
    need(tail['started_ns'] == started and tail['reservation_ns'] == reserve['ns']
         and tail['elapsed_ns'] == (tail['ns'] - reserve['ns'] if started else 0), 'invalid elapsed time')
    need(tail['clean'] is True
         and not pending_ram and (not opening or (cleanup and closing)),
         'cleanup/time/integrity accounting not established')
    need(not preflight_mismatch and tail['failure'] != ce.PREFLIGHT_MISMATCH,
         'confirmed cache preflight mismatch; no automatic retry')
    need(tail['failure'] in RECOVERABLE or tail['failure'] == 'workload-or-admission' and closing
         or tail['failure'] is None and closing or (started is None and tail['failure'] == 'refused'),
         'previous attempt is not automatically retryable')
    need(not require_failure or tail['failure'] is not None, 'completed corrected batch; do not retry')
    retained = log_digests(directory)
    need(set(retained) == logs and retained == tail.get('logs', {}), 'retry raw adapter log missing or changed')
    # Time from submission is charged too; rounding is upwards.
    return (tail['elapsed_ns'] + NS - 1) // NS


def check_retention(count, allocated):
    need(0 <= count < SLOTS and 0 <= allocated and allocated + SLOT_BYTES <= RETAIN,
         'retained evidence budget exhausted')


def placement(log):
    signals = ('10240 of 10240 routed experts in VRAM', 'engine info: expert_slots=10240',
               'engine info: context=131072', 'engine info: reserve_mib=2048', 'engine info: sessions=1',
               'engine info: batch_slots=0', 'engine info: conversation_cache_mib=0')
    need(all(signal in log for signal in signals), 'qualified all-expert placement not observed')
    free = re.findall(r'engine info: vram_free_mib=(\d+)\b', log)
    need(len(free) == 1 and int(free[0]) >= 2560, 'unverified post-load free VRAM')


def pair_ok(pair):
    adapter, engine = pair['adapter'], pair['engine']
    return (set(pair) == {'adapter', 'engine'} and engine['ppid'] == adapter['pid'] != engine['pid']
            and all(type(p[key]) is int and p[key] > 0 for p in (adapter, engine)
                    for key in ('pid', 'ppid', 'start_ticks')))


def fresh_observation(previous, observed, now):
    return 0 < observed - previous <= GAP*NS and 0 <= now - observed <= GAP*NS


def vram_trip(dev):
    need(dev['identity'] == DEVICE and dev['uuid'] == GPU and type(dev['used_bytes']) is int
         and 0 <= dev['used_bytes'] <= 20480*MIB, 'invalid whole-card VRAM observation')
    if dev['used_bytes'] >= VRAM_LIMIT:
        return 'vram-limit-observed'
    if dev['used_bytes'] >= VRAM_TRIP:
        return 'vram-early-trip'
    return None


CLEANUP_PHASES = {'abort', 'fault', 'diagnostic-cleanup', 'restart-cleanup'}


def retired_gpu(sample, phase, targets):
    retired = sample.get('retired_clients', [])
    clients = {c['pid'] for c in sample['device']['clients']}
    need(not retired or phase in CLEANUP_PHASES and all(
        ident in targets and ident['pid'] in clients and ident['pid'] not in sample['owned'] for ident in retired),
        'unverified retired GPU client')
    return {ident['pid'] for ident in retired}


def gpu_activity(sample, owned, *, quiet=False, retired=()):
    dev = sample['device']
    trip = vram_trip(dev)
    if trip:
        return trip
    need(len(dev['activity']) == 6
         and all(type(v) is int and 0 <= v <= 100 for v in dev['activity'])
         and len(dev['pcie_mb_s']) == 2 and all(type(v) is int and v >= 0 for v in dev['pcie_mb_s']),
         'invalid device telemetry')
    unknown = foreign = False
    for p in dev['clients']:
        readings = p['activity']
        need(type(p['pid']) is int and p['pid'] > 0 and p['type'] in ('G', 'C', 'C+G', 'G+C')
             and len(readings) == 6 and all(v is None or 0 <= v <= 100 for v in readings), 'invalid GPU client telemetry')
        if p['pid'] not in owned and p['pid'] not in retired:
            unknown |= any(v is None for v in readings)
            foreign |= any(v is not None and v > 0 for v in readings)
    # Device-wide media is never ours. PCIe/SM may be ours only if foreign activity is measurable.
    busy = max(dev['activity'][:2]) > 5 or max(dev['pcie_mb_s']) > 8
    if foreign or any(dev['activity'][2:]) or ((quiet or not (owned or retired)) and busy):
        return 'contended'
    if unknown and busy:
        return 'activity-unattributed'
    if quiet and dev['used_bytes'] > 512*MIB:
        return 'contended'
    return None


CPU_CLOSURE_PHASES = {'closing', 'finish'}
ACTIVITY_STOPS = {'contended', 'activity-unattributed'}


def post_measurement(phase, sample):
    return phase in ('abort', 'closing', 'finish') or phase in CLEANUP_PHASES and not sample['owned']


def guard(sample, owned, *, quiet=False, retired=(), cpu_closure=False):
    activity = gpu_activity(sample, owned, quiet=quiet, retired=retired)
    if activity and not (cpu_closure and activity in ACTIVITY_STOPS):
        return activity
    return host_guard(sample, quiet=quiet)


def pre_admission_guard(sample):
    """No payload: preserve soft activity without relaxing any resource guard."""
    need(not sample['owned'] and not sample['processes'] and not sample.get('retired_clients'),
         'unexpected payload in pre-admission scope')
    activity = gpu_activity(sample, [], quiet=True)
    failure = activity if activity and activity not in ACTIVITY_STOPS else host_guard(sample, quiet=True)
    return failure, activity if activity in ACTIVITY_STOPS else None


def quiet_span(span, sample):
    if sample.get('pre_admission_activity'):
        return None
    used = sample['device']['used_bytes']
    if span is not None:
        first, low, high = span
        low, high = min(low, used), max(high, used)
        if high - low <= DEVICE_BASELINE:
            return first, low, high
    return observation_ns(sample), used, used


def host_guard(sample, *, quiet=False):
    need(type(sample['host_swap_bytes']) is int and sample['host_swap_bytes'] >= 0, 'missing host swap reading')
    if sample['available_bytes'] < (RAM_CAP + AVAILABLE_TRIP if quiet else AVAILABLE_TRIP):
        return 'headroom'
    if sample['free_bytes'] < (SLOT_BYTES if quiet else 64 * MIB):
        return 'headroom'
    cgroup = sample['group']
    need(cgroup['controls'] == {'memory.max': RAM_CAP, 'memory.swap.max': 0, 'pids.max': 256},
         'hard kernel controls missing')
    for key in ('cgroup_current_bytes', 'cgroup_peak_bytes', 'cgroup_swap_bytes'):
        need(type(cgroup[key]) is int and cgroup[key] >= 0, f'invalid {key}')
    if (cgroup['cgroup_peak_bytes'] >= RAM_TRIP or cgroup['cgroup_current_bytes'] >= RAM_TRIP
            or cgroup['cgroup_swap_bytes'] or any(p['swap_bytes'] for p in sample['processes'])
            or any(cgroup['cgroup_memory_events'][key] for key in ('oom', 'oom_kill', 'max'))):
        return 'memory'
    return None


def match_baseline(baseline, sample):
    return (sample['device']['used_bytes'] <= baseline['device']['used_bytes'] + DEVICE_BASELINE
            and sample['available_bytes'] >= baseline['available_bytes'] - HOST_BASELINE
            and sample['group']['anon_bytes'] <= baseline['group']['anon_bytes'] + HOST_BASELINE)


def replay(directory):
    """Regrade success strictly. Any interrupted or malformed trace is not a pass."""
    report = {'window': 'unmeasured', 'restart': 'unmeasured', 'integrity': 'unmeasured', 'trusted': False}
    if directory.name == '001' and retained_matches(directory, RECONCILED_001):
        return dict(report, rejected='historical opening output rejected', elapsed_seconds=162.743770744)
    if directory.name == '005' and retained_matches(directory, RECONCILED_005):
        return dict(report, rejected='historical post-workload activity stop; no closing RAM check')
    if directory.name == '002' and retained_matches(directory, RECONCILED_002):
        return dict(report, rejected='historical incomplete cleanup and no closing RAM check', elapsed_seconds=204.988049875)
    try:
        _replay(directory, report)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, StopIteration, OverflowError) as error:
        report['rejected'] = str(error) or 'incomplete trace'
        try:
            report.update(failed_batch(directory))
        except (OSError, StopIteration, ValueError, KeyError, TypeError):
            pass  # corrupted or unsealed traces do not supply separate status evidence
    if ce.slot(directory.name):
        report['verdicts'] = ce.verdicts(report)
        report['observation_evidence'] = report['verdicts']['operational_stability']['evidence']
    return report


def observation_ns(sample):
    return sample['end_ns'] if sample['device'] is None else sample['device']['observed_ns']


def selected_witness_fresh(sample, now):
    return 0 <= now - observation_ns(sample) <= GAP*NS


def row_device(row):
    return (row.get('sample') or {}).get('device') or row.get('device')


def failed_batch(directory):
    plan = read_json((directory / 'plan.json').read_bytes())
    validate_plan(plan)
    trace = iter(rows(directory / 'trace.jsonl'))
    reserve = next(trace)
    need(reserve['event'] == 'reservation' and reserve['attempt'] == directory.name
         and reserve['plan'] == digest(plan), 'foreign reservation')
    checks, failures, vram_events, post_activity = {}, [], [], []
    phase = None
    teardown = None
    tail = reserve
    for tail in trace:
        device = row_device(tail)
        if activity := (tail.get('sample') or {}).get('post_gpu_activity'):
            post_activity.append({'phase': tail['phase'], 'ns': tail['ns'], 'reason': activity, 'device': device})
        if device:
            try:
                trip = vram_trip(device)
            except (KeyError, TypeError, ValueError):
                trip = None
            if trip:
                vram_events.append({'event': tail['event'], 'phase': tail.get('phase'), 'ns': tail['ns'],
                                    'reason': trip, 'used_bytes': device['used_bytes']})
        if tail['event'] == 'trip-teardown':
            teardown = {k: tail[k] for k in ('ns', 'complete', 'scope_pids', 'device_owned', 'device', 'detail') if k in tail}
        if tail['event'] == 'phase':
            phase = tail['phase']
        elif tail['event'] == 'ram':
            need(tail['phase'] == phase and phase in ('opening', 'closing') and phase not in checks
                 and tail['command'] == plan['ram_command'], 'mismatched integrity phase')
            checks[phase] = 'passed' if integrity(tail['output'], tail['returncode']) else 'failed/incomplete'
        elif tail['event'] in ('failure', 'refused', 'guard-error', 'signal-error', 'measurement-guard'):
            failures.append({k: tail[k] for k in ('event', 'phase', 'observed_phase', 'reason', 'detail', 'pid', 'sample', 'device') if k in tail})
    result = {'failure_events': failures, 'vram_events': vram_events, 'trip_teardown': teardown,
              'post_measurement_gpu_activity': post_activity}
    receipt = directory / 'receipt.json'
    result['evidence_sealed'] = (tail['event'] == 'end' and receipt.exists()
                                 and read_json(receipt.read_bytes()) == {'hash': tail['hash'], 'seq': tail['seq']})
    if result['evidence_sealed']:
        result['ram_checks'] = {stage: checks.get(stage, 'unmeasured') for stage in ('opening', 'closing')}
    return result


def _replay(directory, report):
    plan = read_json((directory / 'plan.json').read_bytes())
    validate_plan(plan)
    corrected = plan.get('workload') == ce.WORKLOAD
    need(ce.slot(directory.name) if corrected else directory.name not in ('009', '010')
         and not ce.slot(directory.name), 'workload in wrong evidence slot')
    if corrected:
        ce.prerequisites(directory.parent)
        report.update(workload=ce.WORKLOAD, qualified_engine=plan['qualified_engine'])
    graded = corrected or plan.get('workload') == 'endurance'
    source = iter(rows(directory / 'trace.jsonl'))
    r = next(source)
    need(r['event'] == 'reservation' and r['plan'] == digest(plan) and r['attempt'] == directory.name,
         'foreign reservation')
    start = next(source)
    need(start['event'] == 'start' and start['boot'] == plan['host']['boot'], 'foreign start')
    last_sample = None
    last_boottime_delta = None
    all_samples = []
    sample_by_stamp, sample_phase = {}, {}
    logpos = 0
    logstream = None
    server_payload = cleanup_ns = None
    pair = verified_pair = None
    tasks = set()
    phases = []
    latencies = {}
    scores, progression = {}, {}
    cpu_closure = plan.get('cpu_closure') == 1
    verify_first = plan.get('admission') == VERIFY_FIRST
    post_activity = []
    window_start = None
    report['model_quality'] = scores
    if graded:
        report['quality_progression'] = progression
    probes = []
    number = 0

    def take(event, phase):
        nonlocal last_sample, last_boottime_delta
        for row in source:
            if row['event'] != 'sample':
                need(row['event'] == event and row.get('phase') == phase,
                     f'expected {phase}/{event}, got {row.get("phase")}/{row["event"]}: {row.get("detail", "")}')
                return row
            s = row['sample']
            owned = s['owned']
            need(row['phase'] == (phases[-1] if event == 'phase' else phase), 'foreign sample phase')
            quiet = row['phase'] in ('quiet', 'verify')
            host_only = cpu_closure and row['phase'] in CPU_CLOSURE_PHASES and s['device'] is None
            retired = () if host_only else retired_gpu(s, row['phase'], list((verified_pair or {}).values()))
            post = cpu_closure and not host_only and post_measurement(row['phase'], s)
            if post:
                observed_activity = gpu_activity(s, owned, quiet=quiet, retired=retired)
                need(observed_activity == s.get('post_gpu_activity'), 'post-workload GPU observation mismatch')
                if observed_activity:
                    post_activity.append({'phase': row['phase'], 'ns': s['device']['observed_ns'],
                                          'reason': observed_activity, 'device': s['device']})
            if verify_first and row['phase'] in ('verify', 'quiet'):
                stop, activity = pre_admission_guard(s)
                need(activity == s.get('pre_admission_activity'), 'pre-admission activity mismatch')
            else:
                stop = host_guard(s) if host_only else guard(s, owned, quiet=quiet, retired=retired, cpu_closure=post)
            need(not stop, f'guard trip in trace: {stop}')
            need(all(p['identity']['pid'] in owned for p in s['processes']), 'unowned process sample')
            observed = observation_ns(s)
            need(start['ns'] <= s['begin_ns'] <= observed <= s['end_ns'] <= row['ns'], 'sample chronology')
            need(fresh_observation(last_sample or start['ns'], observed, row['ns']), 'telemetry gap or stale reading')
            if last_sample is not None:
                need(abs(s['boottime_delta_ns'] - last_boottime_delta) < .1*NS, 'host suspended during batch')
            last_sample, last_boottime_delta = observed, s['boottime_delta_ns']
            if pair and row['phase'] in ('cache-preflight', 'warmup', 'window', 'first-reply', 'diagnostic'):
                need([p['identity'] for p in s['processes']] == [pair['adapter'], pair['engine']], 'sample not from pair')
            for proc in s['processes']:
                for key in ('rss_bytes', 'private_bytes', 'mapped_file_shmem_rss_bytes', 'virtual_bytes',
                            'swap_bytes', 'read_bytes', 'write_bytes', 'fds', 'threads'):
                    need(type(proc[key]) is int and proc[key] >= 0, f'missing process metric {key}')
            all_samples.append((row['phase'], s))
            sample_by_stamp[s['begin_ns']] = s
            sample_phase[s['begin_ns']] = row['phase']
        raise ValueError(f'missing {phase}/{event}')

    def phase(name):
        row = take('phase', name)
        phases.append(name)
        return row['ns']

    def exchange(gen, stage):
        nonlocal logpos
        try:
            spec, _ = next(gen)
            while True:
                request = take('request', stage)
                need(request['spec'] == spec and request['pair'] == pair, 'request/pair differs from workload')
                result = take('result', stage)
                need(result['spec'] == spec and result['pair'] == pair, 'response/pair differs from request')
                raw = result['raw']
                need(request['ns'] <= raw['http_start_ns'] <= raw['http_end_ns'] <= raw['native_observed_ns']
                     <= result['ns'] and raw['http_end_ns'] - raw['http_start_ns'] <= deadline(spec['mode']) * NS
                     and result['ns'] - request['ns'] <= (deadline(spec['mode']) + CLEAN) * NS,
                     'HTTP/native chronology or latency limit')
                stamps = [at for at, _ in raw['lines']]
                need(stamps == sorted(stamps) and all(raw['http_start_ns'] <= at <= raw['http_end_ns']
                                                      for at in stamps), 'SSE chronology invalid')
                a, b = raw['log_byte_range']
                need(a == logpos and a <= b <= FILE_BYTES and b-a < 2*MIB, 'invalid log offsets')
                logstream.seek(a)
                segment = logstream.read(b-a)
                need(len(segment) == b-a and (not segment or segment.endswith(b'\n'))
                     and segment.decode('utf-8', 'replace') == raw['native'], 'native trace does not match log')
                logpos = b
                matches = native(raw['native'])
                for match in matches:
                    need(match[0] not in tasks, 'reused native task ID')
                    tasks.add(match[0])
                if matches:
                    label = spec['turn']
                    period = ('early' if number <= 5 else 'late') if stage == 'window' else stage
                    if label == 'tool-fallback':
                        counts = scores.setdefault(period, {}).setdefault('tool-result', {}).setdefault('incomparable', {})
                        counts['skipped_tool_miss'] = counts.get('skipped_tool_miss', 0) + 1
                    if stage == 'cache-preflight':
                        report.setdefault('final_binary_cache_observations', []).append({
                            'turn': label, 'body_sha256': spec['body_sha256'], 'reused': int(matches[0][-1]),
                            'prompt': int(matches[0][2]), 'finish': matches[0][5],
                            'ids': [t for _, line in raw['lines'] if line.startswith('data: {')
                                    for t in read_json(line[6:]).get('tokens', [])] if label.endswith('-edit') else None})
                    if stage != 'cache-preflight' and (grade := quality(spec, raw)) is not None:
                        reused = int(matches[0][-1])
                        prompt = int(matches[0][2])
                        lane = 'fresh' if reused < 16 else 'reused' if 2*reused >= prompt else 'incomparable'
                        counts = scores.setdefault(period, {}).setdefault(label, {}).setdefault(lane, {'pass': 0, 'miss': 0})
                        counts[grade] += 1
                        if stage == 'window':
                            key = f'{label}/{lane}'
                            progression.setdefault(key, []).append({'cycle': number,
                                'elapsed_s': (result['ns'] - window_start)/NS, 'grade': grade,
                                'prompt_tokens': prompt, 'reused_tokens': reused})
                    if stage == 'diagnostic' and label.startswith(('fresh-', 'reused-', 'precursor-', 'warm-long-')):
                        probes.append({'turn': label, 'prompt_digest': spec['body_sha256'], 'reused': int(matches[0][-1]),
                                       'finish': matches[0][5], 'quality': quality(spec, raw),
                                       'packets': [read_json(line[6:]) for _, line in raw['lines'] if line.startswith('data: {')]})
                    first = [at for at, msg in raw['lines'] if msg.startswith('data: {') and text(json.loads(msg[6:]))]
                    latencies.setdefault(label, []).append([(first[0] - raw['http_start_ns']) if first else None,
                        raw['http_end_ns'] - raw['http_start_ns'], float(matches[0][3]), float(matches[0][4])])
                spec, _ = gen.send(raw)
        except StopIteration as end:
            return end.value

    def pins():
        phase('verify')
        need(take('pins', 'verify')['inputs'] == plan['inputs'], 'pins not verified')
        if verify_first:
            need(any(name == 'verify' for name, _ in all_samples), 'missing pin-phase telemetry')

    if verify_first:
        pins()
    quiet_phase = phase('quiet')
    baseline_row = take('baseline', 'quiet')
    baseline = baseline_row['sample']
    quiet = [s for p, s in all_samples if p == 'quiet']
    if verify_first:
        span = None
        for s in quiet:
            need(s['begin_ns'] > quiet_phase, 'quiet witness predates admission')
            span = quiet_span(span, s)
        need(span is not None and quiet[-1] == baseline
             and observation_ns(baseline) - span[0] >= QUIET*NS
             and baseline_row['ns'] - quiet_phase <= ADMISSION_WAIT*NS
             and selected_witness_fresh(baseline, baseline_row['ns']), 'missing continuous quiet admission')
    else:
        need(quiet and quiet[-1]['begin_ns'] - quiet[0]['begin_ns'] >= QUIET * NS and baseline in quiet
             and max(s['device']['used_bytes'] for s in quiet) - min(s['device']['used_bytes'] for s in quiet)
             <= DEVICE_BASELINE, 'quiet baseline missing/unstable')
        pins()
    def admission_payload(name, role):
        payload = take('payload', name)
        need(payload['role'] == role, f'{name} payload mismatch')
        if verify_first:
            witness = sample_by_stamp.get(payload['witness_ns'])
            need(witness is not None and sample_phase.get(witness['begin_ns']) == name
                 and witness['end_ns'] <= payload['ns'] and selected_witness_fresh(witness, payload['ns'])
                 and not witness['owned'] and not guard(witness, [], quiet=True)
                 and payload.get('scope_pids') == []
                 and (role != 'command' or payload.get('port_checked') == PORT),
                 'missing fresh empty quiet payload admission')
        return payload

    phase('opening')
    if verify_first:
        need(next(s for p, s in reversed(all_samples) if p == 'quiet') == baseline,
             'quiet sample changed after admission baseline')
    admission_payload('opening', 'ram_command')
    row = take('ram', 'opening')
    need(row['command'] == plan['ram_command'] and integrity(row['output'], row['returncode']), 'opening RAM failure')
    report['integrity'] = 'opening passed; closing unmeasured'
    phase('launch')

    def ready(name):
        nonlocal logpos, server_payload, verified_pair
        payload = admission_payload(name, 'command')
        server_payload = payload['ns']
        row = take('ready', name)
        pair = row['pair']
        need(pair_ok(pair) and row['command'] == plan['command'], 'unowned or different server')
        for role, p in pair.items():
            need(p['exe'] == plan['inputs'][role]['path'], 'process executable mismatch')
        startup = row['startup']
        no_native(startup)
        name_on_disk = 'soak.log' if name == 'launch' else 'restart.log'
        logpos = row['startup_bytes']
        need(type(logpos) is int and 0 <= logpos < 2*MIB, 'invalid startup log range')
        with (directory / name_on_disk).open('rb') as raw:
            prefix = raw.read(logpos)
            need(len(prefix) == logpos and (not prefix or prefix.endswith(b'\n'))
                 and prefix.decode('utf-8', 'replace') == startup, 'startup evidence mismatch')
        placement(startup)
        props = row['props']
        need(props['default_generation_settings']['n_ctx'] == CONTEXT
             and hashlib.sha256(props['chat_template'].encode()).hexdigest() == TEMPLATE, 'wrong context/template')
        verified_pair = pair
        return pair

    def window():
        nonlocal number, window_start
        cadence = plan.get('limits', {}).get('CADENCE', CADENCE)
        phase('window')
        boundary = window_start = take('window-start', 'window')['ns']
        number, checkpoints = 0, []
        while True:
            number += 1
            begin = take('cycle-start', 'window')
            need(begin['cycle'] == number and begin['pair'] == pair, 'cycle order changed')
            occupancy = exchange(cycle(number, graded=graded, representative=corrected), 'window')
            end = take('cycle-end', 'window')
            sample = end['sample']
            need(end['cycle'] == number and end['pair'] == pair and end['occupancy'] == occupancy
                 and sample_by_stamp.get(sample['begin_ns']) == sample
                 and sample['begin_ns'] >= end['idle_since_ns'] >= begin['ns']
                 and cadence * NS <= end['ns'] - begin['ns'] <= CYCLE_LIMIT * NS, 'cycle or idle sample mismatch')
            checkpoints.append((occupancy, sample))
            if end['ns'] - boundary >= WINDOW * NS and number >= CYCLES:
                break
        seal = take('window-seal', 'window')
        need(seal['pair'] == pair and seal['cycles'] == number and seal['boundary_ns'] == boundary
             and all_samples[-1][1]['begin_ns'] >= end['ns'], 'window seal not independently witnessed')
        return checkpoints, number, boundary, seal

    def cleanup(name, cleaned):
        nonlocal cleanup_ns
        result = take('cleanup', name)
        sample = result['sample']
        need(result['owned_left'] == [] and result['device_owned_left'] == [] and 0 <= result['seconds'] <= CLEAN
             and result['server_payload'] == server_payload and result['known'] == [p['pid'] for p in cleaned.values()]
             and (name == 'fault' or result['returncode'] == 0)
             and not sample['owned'] and not sample.get('retired_clients')
             and not guard(sample, [], cpu_closure=cpu_closure)
             and match_baseline(baseline, sample) and sample_by_stamp.get(sample['begin_ns']) == sample
             and sample_phase.get(sample['begin_ns']) == name
             and sample['end_ns'] <= result['ns'] and selected_witness_fresh(sample, result['ns'])
             and not set(result['known']).intersection(p['pid'] for p in sample['device']['clients']),
             f'{name}: baseline/ownership cleanup not verified')
        cleanup_ns = result['ns']

    def endurance(original):
        nonlocal pair, logstream
        with (directory / 'soak.log').open('rb') as logstream:
            if corrected:
                before = phase('cache-preflight')
                exchange(ce.challenge(plan['historical']), 'cache-preflight')
            warm = phase('warmup')
            if corrected:
                need(warm - before <= plan['limits']['PHASE_SECONDS']['cache-preflight'] * NS
                     and any(name == 'cache-preflight' for name, _ in all_samples), 'cache preflight unmeasured')
                report['final_binary_cache'] = 'passed'
            exchange(cycle(0, graded=graded, representative=corrected), 'warmup')
            checkpoints, count, boundary, seal = window()
        window_growth(checkpoints)
        report.update(window='passed', cycles=count, window_seconds=(seal['ns'] - boundary)/NS)
        phase('fault')
        action = take('fault', 'fault')
        need(action['target'] == pair['engine'] and action['signal'] == 'SIGKILL', 'wrong intentional fault')
        pair = None
        cleanup('fault', original)
        check_log_tail(directory / 'soak.log', logpos)
        phase('restart')
        pair = ready('restart')
        need(all(pair[role]['start_ticks'] > original[role]['start_ticks'] for role in pair), 'restart pair not new')
        tasks.clear()
        phase('first-reply')
        with (directory / 'restart.log').open('rb') as logstream:
            exchange(first_reply(graded=graded), 'first-reply')
        phase('restart-cleanup')
        replacement, pair = pair, None
        cleanup('restart-cleanup', replacement)
        check_log_tail(directory / 'restart.log', logpos)
        report['restart'] = 'passed'
        return replacement

    pair = ready('launch')
    original = pair
    if plan.get('workload') == 'diagnostic-002':
        phase('diagnostic')
        before = len(all_samples)
        with (directory / 'soak.log').open('rb') as logstream:
            exchange(diagnostic(plan['historical']), 'diagnostic')
        phase('diagnostic-cleanup')
        replacement, pair = pair, None
        if cpu_closure:
            need(any(phase_name == 'diagnostic' for phase_name, _ in all_samples[before:]),
                 'missing in-workload diagnostic samples')
        cleanup('diagnostic-cleanup', replacement)
        check_log_tail(directory / 'soak.log', logpos)
        edits = [p for p in probes if p['turn'].startswith(('fresh-', 'reused-'))]
        expected_reuse = plan['historical'].get('historical_reused', 33844)
        report.update(diagnostic='completed', cache_diagnostic=probe_summary(edits, expected_reuse),
                      historical_edit=plan['historical']['historical_lines'])
        if 'long' in plan['historical']:
            report['diagnostic_precursors'] = [p for p in probes if p not in edits]
            report['cache_diagnostic']['historical_reuse_reproduced'] = all(
                p['reused'] == expected_reuse for p in edits if p['turn'].startswith('reused-'))
    else:
        replacement = endurance(original)
    closing_start = phase('closing')
    payload = take('payload', 'closing')
    need(payload['role'] == 'ram_command' and payload['cleanup_ns'] == cleanup_ns, 'closing payload mismatch')
    if cpu_closure:
        witness = sample_by_stamp.get(payload['witness_ns'])
        need(witness is not None and witness['device'] is None and not witness['owned']
             and sample_phase.get(witness['begin_ns']) == 'closing'
             and cleanup_ns < closing_start < witness['begin_ns'] <= witness['end_ns'] <= payload['ns']
             and selected_witness_fresh(witness, payload['ns']), 'missing fresh CPU closing witness')
    row = take('ram', 'closing')
    need(row['command'] == plan['ram_command'] and integrity(row['output'], row['returncode']), 'closing RAM failure')
    report['integrity'] = 'opening and closing passed'
    finish = phase('finish')
    final = take('device-final', 'finish')
    sample = sample_by_stamp.get(final['sample_ns'])
    need(sample is not None and finish < sample['begin_ns'] <= final['ns']
         and final['ns'] - observation_ns(sample) <= GAP*NS and final['scope_pids'] == [] and not sample['owned']
         and (sample['device'] is None if cpu_closure else sample['device'] is not None
              and not {p['pid'] for p in replacement.values()}.intersection(p['pid'] for p in sample['device']['clients'])
              and match_baseline(baseline, sample)), 'final teardown witness missing or unsafe')
    end = take('end', 'finish')
    need(end['clean'] is True and end['failure'] is None and end['started_ns'] == start['ns']
         and end['reservation_ns'] == r['ns'] and end['elapsed_ns'] == end['ns'] - r['ns']
         and 0 < start['ns'] - r['ns'] < START_SLACK*NS,
         'invalid batch accounting')
    need(next(source, None) is None and read_json((directory / 'receipt.json').read_bytes())
         == {'hash': end['hash'], 'seq': end['seq']}, 'receipt does not seal this attempt')
    expected_logs = {'soak.log'} if plan.get('workload') == 'diagnostic-002' else set(LOG_NAMES.values())
    need(set(end['logs']) == expected_logs and log_digests(directory) == end['logs'],
         'raw adapter log damaged')
    times = [observation_ns(s) for _, s in all_samples]
    report.update(trusted=True, infrastructure='passed', post_measurement_gpu_activity=post_activity, model_quality=scores, quality_followup=quality_followup(scores),
                  cache_correctness=report.get('cache_diagnostic', {}).get('status', 'not established by endurance'),
                  elapsed_seconds=end['elapsed_ns']/NS, sampled_device_peak=max(s['device']['used_bytes'] for _, s in all_samples if s['device'] is not None),
                  cgroup_peak=max(s['group']['cgroup_peak_bytes'] for _, s in all_samples),
                  min_available=min(s['available_bytes'] for _, s in all_samples),
                  host_swap_peak=max(s['host_swap_bytes'] for _, s in all_samples),
                  process_trends=trends(all_samples), max_sample_gap_ns=max(b-a for a, b in zip(times, times[1:])), latency=latencies,
                  unmeasured=['unsampled GPU transients', 'exact I/O of already exited processes'] +
                  (['GPU during CPU-only closing and final host witness'] if cpu_closure else []) + (
                      ['attributed cgroup I/O'] if any(s['group']['cgroup_io_stat'] is None for _, s in all_samples) else []))


def quality_followup(scores):
    findings = []
    early, late = (scores.get(period, {}) for period in ('early', 'late'))
    for turn in sorted(early.keys() | late.keys()):
        a, b = early.get(turn, {}), late.get(turn, {})
        for lane in sorted(a.keys() | b.keys()):
            first, last = a.get(lane, {}), b.get(lane, {})
            en = first.get('pass', 0) + first.get('miss', 0)
            ln = last.get('pass', 0) + last.get('miss', 0)
            if lane == 'incomparable' or not en or not ln:
                findings.append([turn, lane, 'unmatched: missing early, late, or comparable reuse'])
            elif en < 3 or ln < 3:
                findings.append([turn, lane, 'insufficient matched observations'])
            elif last['miss']/ln - first['miss']/en >= .25:
                findings.append([turn, lane, 'investigate repeated late misses'])
            if any(n >= 3 and data.get('miss', 0) == n for n, data in ((en, first), (ln, last))):
                findings.append([turn, lane, 'investigate systematic rubric misses'])
    return findings


def diagnostic_clears_endurance(reports):
    trusted = [r for r in reports if r.get('trusted') and r.get('diagnostic') == 'completed']
    # A two-for-two fresh success and two comparable reused misses require investigation.
    # Keep one-off/different greedy sequences inconclusive, not proof of cache corruption.
    cleared = False
    for report in trusted:
        diagnostic = report['cache_diagnostic']
        observations = diagnostic['observations']
        if diagnostic['status'] != 'incomparable native reuse' and all(
                p['quality'] == ('pass' if p['turn'].startswith('fresh-') else 'miss') for p in observations):
            return False
        cleared |= (diagnostic.get('historical_reuse_reproduced', False)
                    and diagnostic['status'] == 'matched on repeated probes'
                    and len(observations) == 4 and all(p['quality'] == 'pass' for p in observations))
    return cleared


def probe_summary(probes, historical_reused=33844):
    fresh = [p for p in probes if p['turn'].startswith('fresh-')]
    reused = [p for p in probes if p['turn'].startswith('reused-')]
    comparable = (len(fresh) == len(reused) == 2 and len({p['prompt_digest'] for p in probes}) == 1
                  and all(p['reused'] < 16 for p in fresh)
                  and all(p['reused'] >= historical_reused - 2048 for p in reused))
    def outputs(lane):
        return [(p['finish'], tuple(t for frame in p['packets'] for t in frame.get('tokens', []))) for p in lane]

    fresh_outputs, reused_outputs = outputs(fresh), outputs(reused)
    stable = comparable and len(set(fresh_outputs)) == len(set(reused_outputs)) == 1
    status = ('matched on repeated probes' if stable and fresh_outputs == reused_outputs else
              'inconclusive divergence' if comparable else 'incomparable native reuse')
    result = {'status': status, 'observations': probes}
    if stable:
        a, b = fresh_outputs[0][1], reused_outputs[0][1]
        for i in range(max(len(a), len(b))):
            left, right = a[i] if i < len(a) else None, b[i] if i < len(b) else None
            if left != right:
                result['first_differing_id'] = {'index': i, 'fresh': left, 'reused': right}
                break
    return result


def check_log_tail(path, offset):
    with path.open('rb') as raw:
        raw.seek(offset)
        for line in raw:
            no_native(line.decode('utf-8', 'replace'))


def window_growth(checkpoints):
    first_occupancy, first = checkpoints[0]
    for occupancy, sample in checkpoints:
        need(occupancy['idle_occupancy'] == first_occupancy['idle_occupancy']
             and abs(occupancy['long_prompt'] - first_occupancy['long_prompt']) <= 4, 'unequal idle occupancy')
        for old, new in zip(first['processes'], sample['processes'], strict=True):
            for field, growth in GROWTH.items():
                need(new[field] <= old[field] + growth, f'unbounded idle growth: {field}')


def trends(samples):
    result = {}
    for phase, sample in samples:
        if phase not in ('warmup', 'window', 'first-reply'):
            continue
        for p in sample['processes']:
            record = result.setdefault(phase, {}).setdefault(str(p['identity']['pid']), {})
            for k, v in p.items():
                if k == 'identity':
                    continue
                if k not in record:
                    record[k] = {'first': v, 'last': v, 'peak': v}
                else:
                    record[k].update(last=v, peak=max(record[k]['peak'], v))
    return result


def validate_plan(plan):
    need('cpu_closure' not in plan or type(plan['cpu_closure']) is int and plan['cpu_closure'] == 1,
         'unknown CPU closure policy')
    need(plan.get('workload') in ('diagnostic-002', 'endurance', ce.WORKLOAD), 'unknown workload')
    corrected = plan['workload'] == ce.WORKLOAD
    if corrected:
        pin = ce.engine_pin(PIN['engine'][1])
        need(plan.get('qualified_engine') == pin and plan.get('prerequisite_receipts') == ce.RECEIPTS
             and plan.get('cpu_closure') == 1 and plan.get('admission') == VERIFY_FIRST
             and plan['inputs']['engine']['path'] == pin['binary'], 'wrong corrected endurance target or prerequisites')
        need(all(digest(completion_body(tokens(plan['historical'][turn]))) == sha
                 for turn, sha in ce.HISTORY.items()), 'wrong frozen historical cache preflight')
    if plan['workload'] == 'diagnostic-002':
        history = plan['historical']
        need(digest(completion_body(tokens(history['edit']))) == history['edit_digest'] == EDIT_002,
             'invalid historical diagnostic digest')
        if 'long' in history:
            need(digest(completion_body(tokens(history['long']))) == history['long_digest']
                 == '4cb9268aea72206182ee69b5992724b63afdc8563877a8f7f95d58a52294f946',
                 'invalid historical long digest')
    need(plan['schema'] == 1 and plan['mode'] == 'live' and plan.get('admission') in (None, VERIFY_FIRST) and plan['limits'] == limits(plan['workload'], plan.get('admission'))
         and plan.get('vram_policy') == VRAM_POLICY and plan['grant'] == GRANT and plan['host']['name'] == 'z20' and plan['gpu'] == GPU and plan['device'] == DEVICE,
         'plan is not the authorized live envelope')
    nodes = plan.get('cuda_nodes', {})
    card = set(nodes) - {'/dev/nvidiactl', '/dev/nvidia-uvm'}
    need(len(nodes) == 3 and len(card) == 1, 'invalid CUDA character-node set')
    path, = card
    for name, major, minor in ((path, 195, nodes[path]['minor']), ('/dev/nvidiactl', 195, 255),
                               ('/dev/nvidia-uvm', nodes['/dev/nvidia-uvm']['major'], 0)):
        item = nodes[name]
        need(set(item) == {'major', 'minor', 'device', 'inode'}
             and all(type(v) is int and v >= 0 for v in item.values())
             and item['major'] == major and item['minor'] == minor and item['inode'] > 0,
             'invalid CUDA character-node identity')
    need(path == f"/dev/nvidia{nodes[path]['minor']}" and nodes[path]['minor'] < 254
         and nodes['/dev/nvidia-uvm']['major'] > 0, 'invalid CUDA device path')
    for role, (_, sha) in PIN.items():
        need(plan['inputs'][role]['sha256'] == (pin['sha256'] if corrected and role == 'engine' else sha),
             f'wrong {role} pin')
    inputs = plan['inputs']
    need(inputs['ngram']['sha256'] == TABLE and inputs['model']['size'] == 15537914144
         and inputs['ngram']['size'] == 40960917696 and plan['command'] == command(inputs)
         and plan['ram_command'] == ram_command(inputs), 'wrong shard or exact command')
