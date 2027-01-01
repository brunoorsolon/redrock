#!/usr/bin/env python3
"""A stand-in for strata / strata-poly that speaks the line protocol (docs/PROTOCOL.md), for tests without a GPU.

  GEN <max_new> [key=value ...] <id,id,...>   -> T <id> per token, then DONE
  STOP                                         -> the current request ends with finish=cancel
  QUIT                                         -> exit 0

Environment variables choose the answers, so one script covers the cases:
  FAKE_TOKENS     comma-separated ids to emit (default: the prompt ids echoed back, capped by max_new)
  FAKE_TOKENS_FILE  read the ids to emit from this file at each request, so one server can give different answers
  FAKE_N_TOKENS   emit this many tokens of id FAKE_TOKEN_ID instead (burst tests)
  FAKE_TOKEN_ID   the id used by FAKE_N_TOKENS (default 100)
  FAKE_DELAY_MS   sleep this long between tokens (default 0)
  FAKE_CONTEXT    the context in the READY line (default 4096)
  FAKE_ERR        if set, answer every GEN with "ERR <text>" instead
  FAKE_DIE_AFTER  if set, exit 3 after emitting this many tokens of the first request
  FAKE_NO_STOP    if set, READY without "stop": STOP is ignored and the request runs to its end
  FAKE_PROMPT_N   if set, lie about the prompt size in DONE (mismatch test)
  FAKE_GEN_FILE   if set, append every received GEN/GENI line to this file
  FAKE_REUSED     number reused tokens reported in DONE (default 0)
  FAKE_ARGS_FILE  if set, write the received arguments there, one per line, before READY
  FAKE_ENGINE_KIND  advertise this engine_kind in INFO (the default omits it)
  FAKE_STARTUP    exact startup records instead of the usual INFO and READY; exits if not newline terminated
  FAKE_BATCH_ARG assert the final two argv entries are --batch and this value (empty: no batch option)
  FAKE_BATCH_GATE_DIR  if set, replay lines @name wait for this directory/name before continuing
  FAKE_BATCH_REPLAY_DELAY_MS  pause between replayed response records
  FAKE_BATCH_REPLAY pairs of >exact input line (or >~regex) and raw replies; a partial last reply exits without a newline
  FAKE_BATCH_REPLAY_FILE read those pairs from a file instead (for long prompts)
  FAKE_BATCH_NO_READ announce READY but never consume input (write timeout fixture)
  FAKE_PLAN_FILE  if set, read one JSON {mode, tokens} plan per GEN (mixed_turns.py)
  FAKE_WIRE_FILE  if set, append timestamped protocol lines as JSONL
"""
import json
import os
import re
import select
import sys
import time

out = sys.stdout


env = os.environ.get
wire = env("FAKE_WIRE_FILE")


def trace(direction, line):
    if wire:
        event = {"at_ns": time.monotonic_ns(), "pid": os.getpid(), "direction": direction, "line": line}
        with open(wire, "a") as f:
            f.write(json.dumps(event) + "\n")


def say(s):
    out.write(s + "\n")
    out.flush()
    trace("out", s)


if env("FAKE_ARGS_FILE"):
    with open(env("FAKE_ARGS_FILE") + ".part", "w") as f:
        f.writelines(a + "\n" for a in sys.argv[1:])
    os.rename(f.name, env("FAKE_ARGS_FILE"))   # a reader never sees half of the list
if (batch_arg := env("FAKE_BATCH_ARG")) is not None:
    if batch_arg:
        assert sys.argv[-2:] == ["--batch", batch_arg], sys.argv
    else:
        assert "--batch" not in sys.argv and "--slots" not in sys.argv, sys.argv
if (startup := env("FAKE_STARTUP")) is not None:
    out.write(startup)
    out.flush()
    if not startup.endswith("\n"):
        sys.exit(3)
else:
    kind = env("FAKE_ENGINE_KIND")
    say("INFO engine=fake batch_slots=0" + (f" engine_kind={kind}" if kind else ""))
    say("READY %s%s" % (env("FAKE_CONTEXT", "4096"), "" if env("FAKE_NO_STOP") else " stop"))

if env("FAKE_BATCH_NO_READ"):
    trace("out", "READY")
    time.sleep(60)
    sys.exit(0)

replay = env("FAKE_BATCH_REPLAY")
if replay_file := env("FAKE_BATCH_REPLAY_FILE"):
    with open(replay_file) as f:
        replay = f.read()
if replay is not None:
    delay = int(env("FAKE_BATCH_REPLAY_DELAY_MS", "0")) / 1000
    for exchange in replay.split(">")[1:]:
        command, response = exchange.split("\n", 1)
        seen = sys.stdin.readline()
        if seen == "QUIT\n":
            sys.exit(0)
        assert (re.fullmatch(command[1:], seen.removesuffix("\n")) if command.startswith("~")
                else seen == command + "\n"), (command, seen)
        trace("in", seen.removesuffix("\n"))
        if (gate_dir := env("FAKE_BATCH_GATE_DIR")) is not None:
            for record in response.splitlines(keepends=True):
                if record.startswith("@"):
                    gate = os.path.join(gate_dir, record[1:].strip())
                    until = time.monotonic() + 10
                    while not os.path.exists(gate):
                        assert time.monotonic() < until, f"timed out waiting for {gate}"
                        time.sleep(0.01)
                else:
                    out.write(record)
                    out.flush()
                    if delay:
                        time.sleep(delay)
        else:
            out.write(response)
            out.flush()
    if replay.endswith("\n"):
        assert sys.stdin.readline() == "QUIT\n"
    sys.exit(0)

first = True
pending = []  # lines read while checking for STOP that are not STOP/QUIT


def readline():
    if pending:
        return pending.pop(0)
    line = sys.stdin.readline()
    if line == "":
        sys.exit(0)
    return line.rstrip("\n")


def stop_requested():
    """Consume what is readable now; True if a STOP was among it."""
    stop = False
    while select.select([sys.stdin], [], [], 0)[0]:
        line = sys.stdin.readline()
        if line == "":
            sys.exit(0)
        line = line.rstrip("\n")
        if line == "STOP":
            stop = True
        elif line == "QUIT":
            sys.exit(0)
        else:
            pending.append(line)
    return stop


def hold_for_stop():
    # Timed only by the client: prefill/decode cannot race ahead of the disconnect.
    # The outer adapter/test deadline bounds teardown if STOP never arrives.
    line = readline()
    trace("in", line)
    if line == "QUIT":
        sys.exit(0)
    if line != "STOP":
        raise RuntimeError(f"expected STOP before another request, got {line!r}")


while True:
    line = readline()
    trace("in", line)
    if line == "QUIT":
        sys.exit(0)
    if line == "STOP" or line == "":
        continue
    parts = line.split()
    if parts[0] not in ("GEN", "GENI") or len(parts) < 3:
        say("ERR expected: GEN <max_new> <id,id,...>")
        continue
    max_new = int(parts[1])
    prompt = [int(x) for x in parts[-1].split(",") if x]
    prompt_n = len(prompt)
    if env("FAKE_GEN_FILE"):
        with open(env("FAKE_GEN_FILE"), "a") as f:
            f.write(line + "\n")
    if env("FAKE_PLAN_FILE"):
        with open(env("FAKE_PLAN_FILE")) as f:
            plan = json.load(f)
        mode = plan["mode"]
        tokens = plan["tokens"][:max_new]
        if mode == "error":
            say("ERR fixture error")
            continue
        if mode != "stall":
            say("RESUME 0")
            processed = 1 if mode == "prefill" else prompt_n
            say(f"PP {processed} {prompt_n} 1 1000")
            if mode == "decode":
                tokens = tokens[:1]
            for token in tokens:
                if mode != "prefill":
                    say(f"T {token}")
        if mode in ("prefill", "decode", "stall", "missing-terminal"):
            hold_for_stop()
            if mode in ("stall", "missing-terminal"):
                # No natural DONE. Give the cancelled request a distinct recovery terminal
                # so the adapter can prove that it drains before accepting the next GEN.
                say("ERR fixture released by STOP")
                continue
            finish = "cancel"
        else:
            finish = "stop"
        produced = len(tokens) if mode in ("reply", "decode") else 0
        say(f"DONE {produced} {prompt_n} 1 1 {finish} 0 0 0")
        continue
    if env("FAKE_ERR"):
        say("ERR " + env("FAKE_ERR"))
        continue
    say("RESUME 0")
    say("PP %d %d 1 1000" % (prompt_n, prompt_n))
    if env("FAKE_N_TOKENS"):
        tokens = [int(env("FAKE_TOKEN_ID", "100"))] * int(env("FAKE_N_TOKENS"))
    elif env("FAKE_TOKENS_FILE"):
        with open(env("FAKE_TOKENS_FILE")) as f:
            tokens = [int(x) for x in f.read().split(",") if x]
    elif env("FAKE_TOKENS"):
        tokens = [int(x) for x in env("FAKE_TOKENS").split(",") if x]
    else:
        tokens = prompt
    delay = float(env("FAKE_DELAY_MS", "0")) / 1000.0
    die_after = int(env("FAKE_DIE_AFTER", "0") or 0)
    produced = 0
    finish = "stop"
    for t in tokens:
        if produced >= max_new:
            finish = "length"
            break
        if stop_requested() and not env("FAKE_NO_STOP"):
            finish = "cancel"
            break
        say("T %d" % t)
        produced += 1
        if die_after and first and produced >= die_after:
            sys.exit(3)
        if delay:
            time.sleep(delay)
    first = False
    # DONE <generated> <prompt> <prompt_ms> <decode_ms> <finish> <drafts_accepted> <drafts_offered> <reused>
    say("DONE %d %s 12.5 %.1f %s 0 0 %s" % (produced, env("FAKE_PROMPT_N", str(prompt_n)), produced * 10.0, finish, env("FAKE_REUSED", "0")))
