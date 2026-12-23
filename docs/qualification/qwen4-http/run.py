#!/usr/bin/env python3
"""Bounded, offline runs of Redrock's Qwen4 engine behind its real HTTP adapter on the R9700 (#43). Never downloads anything.

run.py start|generate|tool|long|scored|coding ...   the commands, attempt records and grading of the llama.cpp control
                                                    (../qwen4-hip-control/run.py), which this configures
run.py interface ...                                what the control's commands do not ask: reasoning kept apart, limits,
                                                    refusals, prompt reuse, and a cancel while the prompt is still read
run.py identify --out FILE ...                      SHA-256 of every file under test
run.py collect <out> <dest>                         join every attempt's record into one file, with its log's SHA-256

--bin holds unbiased-strata and strata-poly-qwen4. Every attempt starts both, and ends them the way a service manager does.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "qwen4-hip-control"))
import run  # noqa: E402

run.ISSUE = 43
# #41's settings: drafting off as in the control; the engine otherwise fills the card up to its reserve.
ENGINE = ("--no-draft", "--lookup", 0, "--window", 1, "--vram-reserve-mib", 2048)
DONE = re.compile(r"DONE produced=(\d+) prompt=(\d+) prompt_ms=([\d.]+) decode_ms=([\d.]+) finish=(\w+) drafts=(\d+)/(\d+) reused=(\d+)")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class Server(run.Server):
    """unbiased-strata on loopback with the engine as its child; everything else as in #31."""
    def __init__(self, args, label, ctx, extra=(), **options):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        run.Attempt.__init__(self, args, label, [
            args.bin / "unbiased-strata", "--engine", args.bin / "strata-poly-qwen4", "-m", args.model, "--host", "127.0.0.1", "--port", self.port,
            "--jinja", "--alias", run.ALIAS, *extra, "--", "--ple-gguf", args.table, "--max-context", ctx, *ENGINE], **options)
        self.record["context"] = ctx

    def ready(self):
        super().ready()
        with run.urlopen(self.url + "/health", timeout=10) as response:
            allocated = json.load(response)["max_context"]
        require(allocated == self.record["context"], f"the engine allocated {allocated} tokens of context")
        return self

    def finish(self):
        """The engine's own account of every request: no draft token may have been offered. Then a clean end, as the
        next attempt is a restart: SIGTERM to the adapter only, which has to stop its engine and exit with 0."""
        requests = self.record["engine_requests"] = [
            {"produced": int(m[0]), "prompt": int(m[1]), "prompt_ms": float(m[2]), "decode_ms": float(m[3]), "finish": m[4],
             "drafts_accepted": int(m[5]), "drafts_offered": int(m[6]), "reused": int(m[7])}
            for m in DONE.findall(self.log_path.read_text(errors="replace"))]
        require(requests and not any(r["drafts_offered"] for r in requests), f"drafting is not provably off in {len(requests)} requests")
        adapter, = (int(pid) for pid in (self.cgroup / "cgroup.procs").read_text().split()
                    if Path(f"/proc/{pid}/comm").read_text().strip() == "unbiased-strata")
        start = time.monotonic()
        os.kill(adapter, signal.SIGTERM)
        self.record["exit_code_after_sigterm"] = code = self.process.wait(60)
        self.record["shutdown_seconds"] = round(time.monotonic() - start, 3)
        require(code == 0, f"exit code {code} after SIGTERM")


def interface(args):
    """One server, one check after the other, reasoning off and temperature 0 where nothing else is said."""
    off = {"reasoning_effort": "none", "temperature": 0}
    user = lambda text: [{"role": "user", "content": text}]  # noqa: E731
    ready = {**off, "max_tokens": 32, "messages": user("Reply with exactly: ready")}
    with Server(args, args.label, args.ctx) as server:
        checks = server.record["checks"] = {}
        server.ready()

        def check(name, holds, evidence):
            checks[name] = {"holds": bool(holds), "evidence": evidence}

        plain = server.chat(ready)
        check("streamed_text", plain["message"] == {"role": "assistant", "content": "ready"} and plain["finish_reason"] == "stop", plain)
        whole = server.post("/v1/chat/completions", ready)["choices"][0]
        check("whole_reply_equals_streamed", whole["message"].get("content") == plain["message"]["content"], whole)

        body = {"max_tokens": 4096, "temperature": 0, "reasoning_effort": "high", "messages": user("What is 17 * 23? Reply with the number only.")}
        thought = server.chat(body)
        text = thought["message"]
        check("reasoning_kept_apart", text.get("reasoning_content") and text["content"].strip() == "391" and
              not any(mark in text["content"] + text["reasoning_content"] for mark in ("<think>", "</think>", "<|im_")), thought)

        short = server.chat({**off, "max_tokens": 16, "messages": user(run.COUNT)})
        check("output_limit", short["finish_reason"] == "length" and short["usage"]["completion_tokens"] == 16, short)

        text = "alpha " * (args.ctx + 100)
        try:
            server.chat({**off, "max_tokens": 16, "messages": user(text)})
            refusal = "no error"
        except RuntimeError as error:
            refusal = str(error)[:400]
        check("prompt_above_context_refused", "HTTP 400" in refusal and "exceed" in refusal, refusal)
        after = server.chat(ready)
        check("answer_after_refusal", after["message"]["content"] == "ready", after)

        ledger = run.fixtures.load_long_context_fixture()
        document = run.fixtures.document_text(ledger, args.ctx // 100)
        first = server.chat({**off, "max_tokens": 32, "messages": user(document + "\n\nReply with exactly: ready")})
        again = server.chat({**off, "max_tokens": 32, "messages": [*user(document + "\n\nReply with exactly: ready"), first["message"], *user("Now reply with exactly: done")]})
        reused = again["engine_timings"].get("cache_n", 0)
        check("follow_up_reuses_prompt", reused >= .9 * first["usage"]["prompt_tokens"] and again["message"]["content"].strip() == "done",
              {"first": first, "follow_up": again})

        # A client that leaves while the prompt is still read: another first line, so that nothing is reused.
        url, start = run.Request(server.url + "/v1/chat/completions", json.dumps({**off, "stream": True, "max_tokens": 32, "messages": user("Another ledger.\n" + document)}).encode(),
                                 {"Content-Type": "application/json"}), time.monotonic()
        try:
            with run.urlopen(url, timeout=2) as response:
                response.read(1)
                time.sleep(1)
        except OSError:
            pass
        left, clean = time.monotonic(), server.chat(ready)
        check("answer_after_cancel_while_reading", clean["message"]["content"] == "ready",
              {"left_after_seconds": round(left - start, 2), "next_answer_after_seconds": round(time.monotonic() - left, 2), "answer": clean})
        server.finish()
        ends = [r["finish"] for r in server.record["engine_requests"]]
        check("cancel_reached_engine", "cancel" in ends, ends)
        wrong = [name for name, c in checks.items() if not c["holds"]]
        require(not wrong, f"checks failed: {wrong}")


def identify(args):
    files = {"adapter": args.bin / "unbiased-strata", "engine": args.bin / "strata-poly-qwen4", "model": args.model, "table": args.table}
    found = {}
    for name, path in files.items():
        with open(path, "rb") as file:
            found[name] = {"file": path.name, "bytes": path.stat().st_size, "sha256": hashlib.file_digest(file, "sha256").hexdigest()}
    libraries = sorted({line.split()[2] for name in ("adapter", "engine") for line in
                        subprocess.run(["ldd", files[name]], capture_output=True, text=True, check=True).stdout.splitlines() if "=> /" in line})
    found["libraries"] = {os.path.realpath(p): hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in libraries}
    args.out.write_text(json.dumps(found, indent=2) + "\n")


def collect(args):
    records = [{**json.loads(p.read_text()), "log_sha256": run.digest(p.with_suffix(".log").read_bytes())} for p in args.out.glob("*.json")]
    records.sort(key=lambda r: r["started"])
    args.dest.write_text(json.dumps(records, indent=1).replace(str(Path.home()), "~") + "\n")


def add_common(command, base=run.add_common):
    base(command)
    command.add_argument("--table", type=lambda p: Path(p).resolve(), required=True, help="the n-gram table")


run.Server, run.add_common = Server, add_common

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("interface", "identify", "collect"):
        run.main()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    command = parser.add_subparsers(dest="mode", required=True).add_parser(mode)
    if mode == "collect":
        command.add_argument("out", type=Path)
        command.add_argument("dest", type=Path)
    else:
        add_common(command)
    if mode == "interface":
        command.add_argument("--label", required=True)
        command.add_argument("--ctx", type=int, default=98304)
    args = parser.parse_args()
    globals()[mode](args)
    sys.exit(1 if run.Attempt.unsuccessful else 0)
