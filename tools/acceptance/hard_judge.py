#!/usr/bin/env python3
"""hard_judge.py CHECKS.py -> judge JSON for the work in the current directory; runs inside the grading image.

Every function check_* in CHECKS.py is one requirement of the task. Each runs in its own process with its own time limit, so
one crash or endless loop costs one check. The score is the share of them that hold. A check may also return a number that says
how good the result is; these are listed under "measured" and do not change the score."""
import ast
import concurrent.futures
import json
import os
import runpy
import subprocess
import sys


def one(path, name, seconds):
    """-> (what went wrong or None, the number it returned or None)"""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"}
    try:
        done = subprocess.run([sys.executable, __file__, path, name], capture_output=True, text=True, errors="replace", timeout=seconds, env=env)
    except subprocess.TimeoutExpired:
        return f"no result after {seconds} s", None
    # The marker keeps a program that ends the process early from passing.
    word, _, number = (done.stdout.splitlines() or [""])[-1].partition(" ")
    if done.returncode == 0 and word == "HOLDS":
        return None, float(number) if number else None
    return ((done.stderr.strip().splitlines() or ["ended early"])[-1])[:200], None


if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    if len(sys.argv) == 3:
        number = runpy.run_path(sys.argv[1])[sys.argv[2]]()
        print("\nHOLDS" if number is None else f"\nHOLDS {number}")
        sys.exit()
    # Read, not imported: importing needs the work, which may be missing or broken.
    with open(sys.argv[1], encoding="utf-8") as file:
        body = ast.parse(file.read()).body
    seconds = next((a.value.value for a in body if isinstance(a, ast.Assign) and a.targets[0].id == "CHECK_SECONDS"), 30)
    names = [f.name for f in body if isinstance(f, ast.FunctionDef) and f.name.startswith("check_")]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results = dict(zip(names, pool.map(lambda n: one(sys.argv[1], n, seconds), names)))
    failed = {n: why for n, (why, _) in results.items() if why}
    measured = {n: round(number, 4) for n, (_, number) in results.items() if number is not None}
    print(json.dumps({"pass": not failed, "score": round(1 - len(failed) / len(names), 4), "checks": len(names), "failed": failed, **({"measured": measured} if measured else {})}))
    sys.exit(bool(failed))
