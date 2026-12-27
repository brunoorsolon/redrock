#!/usr/bin/python3
"""READY-only child for recording the actual adapter's tokenizer/template without loading weights."""

import sys

ctx = int(sys.argv[sys.argv.index("--ctx") + 1])
print("INFO engine=fit-only drafter=none images=0", flush=True)
print(f"READY {ctx} stop", flush=True)
for line in sys.stdin:
    if line == "QUIT\n":
        break
    print("ERR fit-only child does not generate", flush=True)
