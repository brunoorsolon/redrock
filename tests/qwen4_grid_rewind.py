#!/usr/bin/env python3
"""Emit the three public #108 request bodies, or drive the CPU cache test with them."""

import argparse
import hashlib
import json
import subprocess


def fixture():
    # Synthetic ledger: https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8133223205
    prefix = [248045, 8678, 198, 24342, 286, 4879, 369, 716, 310, 974, 13, 248046, 198,
              248045, 846, 198, 58800, 1341, 6937, 220, 15, 15, 16]
    row = [13, 198, 760, 5887, 45366, 5435, 18541, 795, 321, 369, 524, 449, 7359]
    answer = [220, 15, 15, 16, 248046, 198, 248045, 74455, 198, 248068, 248069]
    long = prefix + row * 2600 + [13, 271, 12139, 279, 45366, 13, 17308, 440, 6681, 25, 5354] + answer
    extension = long + [2232, *answer[:7], 846, 198, 20206, 440, 6681, 25, 75509] + answer
    edit = extension[:33859] + [30687] + answer
    return long, extension, edit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', help='path to the qwen4_conversations_test executable')
    args = parser.parse_args()
    prompts = fixture()
    bodies = []
    for ids, expected in zip(prompts, (
        '4cb9268aea72206182ee69b5992724b63afdc8563877a8f7f95d58a52294f946',
        '0a8df30a59a87fc7ccb39d6d8a0edaff9cfd9f04a02704461f23a429d91e3bd1',
        '15cb2962159f846cbb508dfcd508b930bc717c568abc4868d5d288010b96c6d0',
    )):
        body = dict(prompt=ids, temperature=0, n_predict=32, stream=True, return_tokens=True,
                    response_fields=['content', 'tokens', 'stop', 'tokens_evaluated', 'tokens_predicted'])
        wire = json.dumps(body, sort_keys=True, separators=(',', ':'))
        if hashlib.sha256(wire.encode()).hexdigest() != expected:
            raise ValueError(f'wrong frozen request digest for {expected}')
        bodies.append(wire)
    if args.test:
        data = ''.join(f'{len(ids)} {" ".join(map(str, ids))}\n' for ids in prompts)
        subprocess.run([args.test, '--frozen'], input=data, text=True, timeout=30, check=True)
    else:
        print('\n'.join(bodies))


if __name__ == '__main__':
    main()
