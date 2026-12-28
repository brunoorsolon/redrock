#!/usr/bin/env python3
"""Score paired full-vocabulary rows emitted by the isolated Hy4 controls."""

import argparse
import ast
import json
import math
from pathlib import Path
import struct
import sys

VOCAB = 120832
CEILINGS = {"cpu-to-hip": 0.02, "hip-to-hip": 0.0002}


def row(path, index):
    with path.open("rb") as f:
        if f.read(8) != b"\x93NUMPY\x01\x00":
            raise ValueError(f"not a NumPy v1 array: {path}")
        length, = struct.unpack("<H", f.read(2))
        header = ast.literal_eval(f.read(length).decode("ascii").strip())
        n, vocab = header["shape"]
        if (header["descr"] != "<f4" or header["fortran_order"] is not False
                or vocab != VOCAB or not 0 <= index < n
                or path.stat().st_size != f.tell() + n * VOCAB * 4):
            raise ValueError(f"wrong dtype, row or shape: {path} (row {index})")
        f.seek(index * VOCAB * 4, 1)
        return struct.unpack(f"<{VOCAB}f", f.read(VOCAB * 4))


def log_softmax(values):
    if not all(map(math.isfinite, values)):
        raise ValueError("nonfinite logits")
    peak = max(values)
    log_sum = math.log(math.fsum(math.exp(x - peak) for x in values))
    return [x - peak - log_sum for x in values]


def top_two(values):
    first, second = sorted(range(len(values)), key=lambda i: (-values[i], i))[:2]
    return {"argmax": first, "margin": values[first] - values[second]}


def score(reference, actual):
    p, q = map(log_softmax, (reference, actual))
    kl = math.fsum(math.exp(a) * (a - b) for a, b in zip(p, q, strict=True))
    return dict(kl_nats=max(0.0, kl), reference=top_two(reference), actual=top_two(actual))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=CEILINGS)
    parser.add_argument("reference", type=Path)
    parser.add_argument("actual", type=Path)
    parser.add_argument("row", nargs="+", help="absolute-position:reference-row:actual-row")
    args = parser.parse_args()
    ceiling = CEILINGS[args.mode]
    passed = True
    for spec in args.row:
        position, ref_index, got_index = map(int, spec.split(":"))
        result = score(row(args.reference, ref_index), row(args.actual, got_index))
        ok = result["kl_nats"] <= ceiling
        passed &= ok
        print(json.dumps(dict(position=position, ceiling_nats=ceiling, passed=ok, **result)))
    return 0 if passed else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, SyntaxError, KeyError, TypeError, struct.error) as error:
        sys.exit(f"invalid logit evidence: {error}")
