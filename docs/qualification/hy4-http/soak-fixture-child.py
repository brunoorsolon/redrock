#!/usr/bin/python3
"""CPU wire fixture for the pinned Hy4 adapter, never a hardware payload."""
import os, select, time

def line():
    out = b''
    while True:
        c = os.read(0, 1)
        if c in (b'', b'\n'):
            return out.decode()
        out += c

def emit(line):
    print(line, flush=True)

emit('INFO engine=fit-only drafter=none images=0')
emit('READY 98304 stop')
resident = []
while s := line():
    if s == 'QUIT':
        break
    if s == 'STOP':
        continue
    gen, budget, *rest = s.split()
    assert gen == 'GEN', s[:100]
    budget = int(budget)
    prompt = list(map(int,rest[-1].split(',')))
    n = len(prompt)
    reuse = len(resident) if len(resident) < n and prompt[:len(resident)] == resident else 0
    if reuse:
        emit(f'RESUME {reuse}')
    if n > 45000:
        emit(f'PP 4096 {n} 3 1000')
        assert select.select([0],[],[],4)[0] and line() == 'STOP'
        emit(f'DONE 0 {n} 3.0 0.0 cancel')
        resident = []
        continue
    emit(f'PP {n} {n} 3 1000')
    emit('T 9470')
    if budget == 512:
        assert select.select([0],[],[],4)[0] and line() == 'STOP'
        emit(f'DONE 1 {n} 3.0 4.0 cancel 0 0 {reuse}')
        resident = prompt
        continue
    if budget == 1:
        emit(f'DONE 1 {n} 3.0 4.0 length 0 0 {reuse}')
        resident = prompt
        continue
    emit('T 120008')
    emit(f'DONE 2 {n} 3.0 4.0 stop 0 0 {reuse}')
    resident = prompt + [9470]
