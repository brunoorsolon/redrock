#!/usr/bin/env python3
"""hard_judge.py CHECKS.py -> judge JSON for the work in the current directory; runs inside the grading image.

Every function check_* in CHECKS.py is one requirement of the task. They run one after the other, each in its own process with
its own time limit, and everything a check started is ended before the next one, so a crash or an endless loop costs one check.
The score is the share of them that hold. A check may return a number that says how good the result is, or (number, what went
wrong); the numbers are listed under "measured" and do not change the score.

The work runs in the same process as the check. The result travels beside its output, with a token that the work is not given,
so that a program that prints or ends early cannot pass by accident. This is no protection from work that attacks the judge."""
import ast
import ctypes
import json
import os
from pathlib import Path
import runpy
import secrets
import signal
import subprocess
import sys
import tempfile


def end_all():
    """Ends every process a check left behind. They become children of this process when their parents end."""
    while True:
        mine = []
        for entry in Path("/proc").glob("[0-9]*/stat"):
            try:
                parent = int(entry.read_text().rpartition(")")[2].split()[1])
            except (OSError, IndexError):
                continue
            if parent == os.getpid():
                mine.append(int(entry.parent.name))
        if not mine:
            return
        for pid in mine:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)


def one(path, name, seconds):
    """-> (what went wrong or None, the number it returned or None)"""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"}
    token, (reader, writer) = secrets.token_hex(16), os.pipe()
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen([sys.executable, __file__, path, name, str(writer)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors,
                                   env=env, pass_fds=(writer,))
        os.close(writer)
        try:
            process.communicate(token.encode(), timeout=seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            return f"no result after {seconds} s", None
        finally:
            end_all()
            with os.fdopen(reader, "rb") as file:
                sent = file.read()
        if process.returncode == 0 and sent.startswith(token.encode()):
            return json.loads(sent[len(token):])
        errors.seek(0)
        return ((errors.read().decode(errors="replace").strip().splitlines() or ["ended early"])[-1])[:200], None


def child(path, name, writer):
    token = sys.stdin.read()
    os.set_inheritable(writer, False)
    result = runpy.run_path(path)[name]()
    number, why = result if isinstance(result, tuple) else (result, None)
    os.write(writer, (token + json.dumps([why and why[:200], number])).encode())


if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    if len(sys.argv) == 4:
        child(sys.argv[1], sys.argv[2], int(sys.argv[3]))
        sys.exit()
    ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER, see end_all
    # Read, not imported: importing needs the work, which may be missing or broken.
    with open(sys.argv[1], encoding="utf-8") as file:
        body = ast.parse(file.read()).body
    seconds = next((a.value.value for a in body if isinstance(a, ast.Assign) and a.targets[0].id == "CHECK_SECONDS"), 30)
    results = {f.name: one(sys.argv[1], f.name, seconds) for f in body if isinstance(f, ast.FunctionDef) and f.name.startswith("check_")}
    failed = {n: why for n, (why, _) in results.items() if why}
    measured = {n: round(number, 4) for n, (_, number) in results.items() if number is not None}
    print(json.dumps({"pass": not failed, "score": round(1 - len(failed) / len(results), 4), "checks": len(results), "failed": failed, **({"measured": measured} if measured else {})}))
    sys.exit(bool(failed))
