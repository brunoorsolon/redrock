#!/usr/bin/env python3
"""Loopback HTTP admission over a negotiated BGEN child, with no model or GPU."""

from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


ADAPTER, VOCAB = sys.argv[1:]
CHILD = Path(__file__).with_name("fake-engine.py").resolve()
STARTUP = "INFO context=64 batch_slots=2\nREADY 64 stop batch=poly-bgen-v1\n"


def command(*args):
    return [ADAPTER, "--engine", str(CHILD), "-m", VOCAB, "--port", "0", "--host", "127.0.0.1", *args]


def deadline():
    return time.monotonic() + 5


def wait_for_log(log, marker):
    until = deadline()
    while marker not in log.read_text():
        assert time.monotonic() < until, marker
        time.sleep(0.01)


@contextmanager
def server(log, args, **env):
    with log.open("w") as output, subprocess.Popen(
        command(*args), env={**os.environ, **env}, stdout=output, stderr=output,
    ) as proc:
        try:
            until = deadline()
            while time.monotonic() < until and proc.poll() is None:
                match = re.search(r"listening on http://127\.0\.0\.1:(\d+), context", log.read_text())
                if match:
                    yield int(match[1]), proc
                    return
                time.sleep(0.02)
            raise AssertionError("HTTP adapter did not start")
        except Exception:
            print(log.read_text(), file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=12)


@contextmanager
def post_completion(port, prompt, tokens, *, stream=False):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        body = {"prompt": prompt, "max_tokens": tokens, "temperature": 0, "stream": stream}
        if stream:
            body["stream_options"] = {"include_usage": True}
        conn.request("POST", "/v1/completions", json.dumps(body), {"Content-Type": "application/json"})
        yield conn
    finally:
        conn.close()


@contextmanager
def completion(*args, **kwargs):
    with post_completion(*args, **kwargs) as conn:
        yield conn.getresponse()


def events(res):
    assert res.status == 200, (res.status, res.read())
    while True:
        line = res.readline()
        assert line, "SSE disconnected before [DONE]"
        if line.startswith(b"data: "):
            data = line[6:].strip()
            if data == b"[DONE]":
                assert not res.read().strip()
                return
            yield json.loads(data)


def texts(stream):
    return (choice["text"] for event in stream for choice in event.get("choices", []) if choice.get("text"))


def one(port, prompt, budget):
    with completion(port, prompt, budget) as res:
        assert res.status == 200, (res.status, res.read())
        result = json.load(res)
        assert result["usage"]["completion_tokens"] == 1, result
        return result["choices"][0]["text"]


def admission(slot, token, *, continues=False):
    finish = "length" if continues else "stop"
    return (f"RESUME 0\nT {token}\nDONE 1 1 1 1 {finish} 0 0 0 1 1 0 0 0 1 0\n"
            f"BADM {slot} {int(continues)}\n")


def check_overlap(root, expected_single):
    replay = (
        ">BGEN 0 55 9707\n" + admission(0, 9707) +  # 64 context - 1 prompt - 8 reserve
        ">BGEN 0 3 9707\n@finish-admission\n" + admission(0, 9707, continues=True) +
        ">BGEN 1 3 1879\nRESUME 0\nBT 0 9707\n" + admission(1, 1879, continues=True).removeprefix("RESUME 0\n") +
        "BT 1 1879\n@finish-first\nBDONE 0 2 stop 1\n" +
        ">BGEN 0 1 11\nERR BGEN: no such free slot (--batch 2) or a bad max_new\n" +
        ">BGEN 0 1 11\n" + admission(0, 11) + "BDONE 1 2 stop 1\n"
    )
    log = root / "batch.log"
    with server(log, ["--test-http-batch", "--verbose"], FAKE_STARTUP=STARTUP, FAKE_BATCH_ARG="3",
                FAKE_BATCH_REPLAY=replay, FAKE_BATCH_GATE_DIR=str(root)) as (port, _):
        assert "3 requested, 2 admitted; 64 context per sequence" in log.read_text()
        with completion(port, [9707] * 64, 1) as too_long:
            assert too_long.status == 400 and "context per sequence" in json.load(too_long)["error"]["message"]
        with completion(port, "x" * (1024 * 1024), 1) as too_large:
            assert too_large.status == 400 and "exceeds 1 MiB" in json.load(too_large)["error"]["message"]
        assert one(port, [9707], 1000) == expected_single
        with completion(port, [9707], 3, stream=True) as a:
            stream_a = events(a)
            with post_completion(port, [1879], 3, stream=True) as pending_b:
                wait_for_log(log, "defer task, id =")
                (root / "finish-admission").touch()
                stream_b = events(pending_b.getresponse())
                # Neither can finish until the test opens the gate. Both have a BT, not merely an admission T.
                assert [next(texts(stream_a)), next(texts(stream_a))] == ["Hello", "Hello"]
                assert [next(texts(stream_b)), next(texts(stream_b))] == [" world", " world"]
                for _ in range(3):
                    with completion(port, [11], 1) as excess:
                        assert excess.status == 503 and "admission is full" in json.load(excess)["error"]["message"]
                (root / "finish-first").touch()
                end_a = list(stream_a)
                assert end_a[-1]["usage"]["completion_tokens"] == 2, end_a
                until = deadline()
                while True:
                    with completion(port, [11], 1) as refused:
                        if refused.status == 500:
                            assert "admission refused" in json.load(refused)["error"]["message"]
                            break
                        assert refused.status == 503 and time.monotonic() < until
                    time.sleep(0.01)
                assert one(port, [11], 1) == ","
                end_b = list(stream_b)
                assert end_b[-1]["usage"]["completion_tokens"] == 2, end_b
    print("batch: interleaved continued output, reduced capacity, bounded 503s, refusal, and slot reuse")


def check_serial_contention(root):
    log = root / "serial-contention.log"
    replay = (">GEN 3 9707\nT 9707\n@finish-serial\nT 9707\nDONE 2 1 1 1 length\n"
              ">GEN 2 1879\nT 1879\nDONE 1 1 1 1 length\n")
    with server(log, ["--verbose"], FAKE_BATCH_ARG="", FAKE_BATCH_REPLAY=replay,
                FAKE_BATCH_GATE_DIR=str(root)) as (port, _):
        with completion(port, [9707], 3, stream=True) as a:
            stream_a = events(a)
            assert next(texts(stream_a)) == "Hello"
            with post_completion(port, [1879], 2, stream=True) as pending_b:
                wait_for_log(log, "defer task, id =")
                (root / "finish-serial").touch()
                assert next(texts(stream_a)) == "Hello"
                list(stream_a)
                assert list(texts(events(pending_b.getresponse()))) == [" world"]
    print("serial: a waiting second request is not admitted before the first terminal record")


def check_transport_loss(root):
    replay = (">BGEN 0 3 9707\n" + admission(0, 9707, continues=True) +
              ">BGEN 1 3 1879\n" + admission(1, 1879, continues=True) +
              "@inject-loss\nBT 5 9707\n")
    with server(root / "loss.log", ["--test-http-batch"], FAKE_STARTUP=STARTUP, FAKE_BATCH_ARG="3",
                FAKE_BATCH_REPLAY=replay, FAKE_BATCH_GATE_DIR=str(root)) as (port, proc):
        with completion(port, [9707], 3, stream=True) as a, completion(port, [1879], 3, stream=True) as b:
            assert next(texts(events(a))) == "Hello"
            assert next(texts(events(b))) == " world"
            (root / "inject-loss").touch()
            for res in (a, b):
                assert res.status == 200 and b"lost synchronization with batch child" in res.read()
        assert proc.wait(timeout=5) == 1
    print("batch: malformed slot event fails both outstanding HTTP owners and retires the child")


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    refused = subprocess.run(command("--test-http-batch", "--host", "0.0.0.0"), capture_output=True, timeout=5)
    assert refused.returncode == 2 and b"requires the loopback text fixture" in refused.stderr
    with server(root / "serial.log", [], FAKE_BATCH_ARG="", FAKE_TOKENS="9707", FAKE_CONTEXT="64",
                FAKE_GEN_FILE=str(root / "gen")) as (port, _):
        single = one(port, [9707], 1000)
        assert single == "Hello" and (root / "gen").read_text() == "GEN 55 9707\n"
    print("serial: lone request uses GEN without requesting batch slots")
    failed = subprocess.run(command("--test-http-batch"), capture_output=True, timeout=5,
                            env={**os.environ, "FAKE_BATCH_ARG": "3", "FAKE_STARTUP": STARTUP.replace("slots=2", "slots=1")})
    assert failed.returncode == 1 and b"engine admitted 1 of 3 requested slots" in failed.stderr, failed.stderr
    check_serial_contention(root)
    check_overlap(root, single)
    check_transport_loss(root)
    with server(root / "fresh.log", ["--test-http-batch"], FAKE_STARTUP=STARTUP, FAKE_BATCH_ARG="3",
                FAKE_BATCH_REPLAY=">BGEN 0 1 11\n" + admission(0, 11)) as (port, _):
        assert one(port, [11], 1) == ","
    print("batch: a fresh process serves a new request after transport loss")
