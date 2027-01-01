#!/usr/bin/env python3
"""Loopback HTTP admission and isolation over a BGEN child, with no model or GPU."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager
from functools import partial
from http.client import HTTPConnection
from itertools import zip_longest
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import traceback


ADAPTER, VOCAB = sys.argv[1:]
CHILD = Path(__file__).with_name("fake-engine.py").resolve()
POLY = "poly-bgen-v1"
STRATA = "strata-bgen-v1"
QWEN4 = "poly-qwen4-bgen-v1"
STARTUP = f"INFO context=64 batch_slots=2\nREADY 64 stop batch={POLY}\n"
DRAFT_ARGS = ["--lookup", "3"]
CHAT_STARTUP = STARTUP.replace("64", "2048").replace(POLY, QWEN4)
CHAT_ARGS = ["--jinja", "--reasoning-format", "deepseek", "--chat-template-file",
             str(CHILD.parent / "data/qwen4-chat-template.jinja")]
AUTH = {"Authorization": "Bearer batch-fixture-key"}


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
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=12)
                raise


@contextmanager
def post(port, path, body, headers=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json", **(headers or {})})
        yield conn
    finally:
        conn.close()


def get(port, path, *, headers=AUTH, status=200):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path, headers=headers)
        res = conn.getresponse()
        body = res.read()
        assert res.status == status, (path, res.status, body)
        return json.loads(body) if path != "/metrics" or status != 200 else body.decode()
    finally:
        conn.close()


def assert_capacity(port, requested, effective, context):
    props = get(port, "/props")
    assert props["total_slots"] == effective and props["requested_slots"] == requested, props
    assert props["default_generation_settings"]["n_ctx"] == props["context_per_slot"] == context, props
    assert props["shared_device_memory"] is (effective > 1) and props["shared_context_tokens"] is None, props
    assert props["generation_mode"] == ("bgen" if effective > 1 else "gen"), props
    for path in ("/health", "/v1/health"):
        health = get(port, path, headers={})
        assert health["status"] == "ok" and health["max_context"] == context, health


def assert_queue(port, busy, waiting, effective=2, context=64):
    # Scrape concurrently while slots are active; each queue-thread snapshot must agree with the gated wire state.
    def scrape(_):
        metrics = get(port, "/metrics")
        for name, value in (("processing", len(busy)), ("deferred", waiting)):
            assert re.search(rf"^llamacpp:requests_{name} {value}$", metrics, re.M), metrics
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(scrape, range(2)))
    slots = get(port, "/slots")
    assert slots == [{"id": i, "n_ctx": context, "is_processing": i in busy} for i in range(effective)], slots
    assert get(port, "/health")["busy"] is bool(busy)


def post_completion(port, prompt, tokens, *, stream=False, headers=None, **params):
    body = {"prompt": prompt, "max_tokens": tokens, "temperature": 0, "stream": stream, **params}
    if stream:
        body["stream_options"] = {"include_usage": True}
    return post(port, "/v1/completions", body, headers)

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


def one(port, prompt, budget, **kwargs):
    with completion(port, prompt, budget, **kwargs) as res:
        assert res.status == 200, (res.status, res.read())
        result = json.load(res)
        assert result["usage"]["completion_tokens"] == 1, result
        return result["choices"][0]["text"]


def admission(slot, token, *, continues=False, prompt=1, cached=0, finish="stop", protocol=POLY):
    if continues:
        finish = "length"
    reused = f"REUSED {cached}\n" if protocol == STRATA else ""
    telemetry = " chunk=1 experts_streamed=0" if protocol == STRATA else ""
    diagnostic = 'TTRACE {"kind":"request_done"}\n' if protocol == QWEN4 else ""
    return (f"RESUME {cached}\n{reused}T {token}\nDONE 1 {prompt} 1 1 {finish} 0 0 {cached} 1 1 0 0 0 1 0{telemetry}\n"
            f"{diagnostic}BADM {slot} {int(continues)}\n")


def check_overlap(root, protocol):
    admit = partial(admission, protocol=protocol)
    child_args = ["--max-context", "128", *(DRAFT_ARGS if protocol != STRATA else [])]
    first_opts = " cache_prompt=0" if protocol == QWEN4 else ""
    replay = (
        f">BGEN 0 55{first_opts} 9707\n" + admit(0, 9707) +  # 64 context - 1 prompt - 8 reserve
        ">BGEN 0 2 9707\n@finish-admission\n" + admit(0, 9707, continues=True) +
        ">BGEN 1 3 1879,1879\nRESUME 1\nBT 0 9707\n" +
        admit(1, 1879, continues=True, prompt=2, cached=1).removeprefix("RESUME 1\n") +
        "BT 1 1879\n@finish-first\nBDONE 0 2 length 1\n" +
        ">BGEN 0 1 11\nERR BGEN: no such free slot (--batch 2) or a bad max_new\n" +
        ">BGEN 0 1 11\n" + admit(0, 11) + "BT 1 1879\nBDONE 1 3 length 1\n"
    )
    log = root / "batch.log"
    args_file = root / "batch.args"
    with server(log, ["--parallel", "3", "--verbose", "--metrics", "--api-key", "batch-fixture-key", "-c", "4096",
                      "--", *child_args], FAKE_STARTUP=STARTUP.replace(POLY, protocol), FAKE_BATCH_ARG="3",
                FAKE_BATCH_REPLAY=replay, FAKE_BATCH_GATE_DIR=str(root), FAKE_ARGS_FILE=str(args_file)) as (port, _):
        assert args_file.read_text().splitlines() == ["--serve", *child_args, "--batch", "3"]
        assert "3 requested, 2 admitted; 64 context per sequence" in log.read_text()
        for path in ("/props", "/slots", "/metrics"):
            get(port, path, headers={}, status=401)
        assert_capacity(port, 3, 2, 64)
        assert_queue(port, set(), 0)
        with completion(port, [9707] * 64, 1, headers=AUTH) as too_long:
            assert too_long.status == 400 and "context per sequence" in json.load(too_long)["error"]["message"]
        with completion(port, "x" * (1024 * 1024), 1, headers=AUTH) as too_large:
            assert too_large.status == 400 and "exceeds 1048576 bytes" in json.load(too_large)["error"]["message"]
        lone_cache = {"cache_prompt": False} if protocol == QWEN4 else {}
        assert one(port, [9707], 1000, headers=AUTH, **lone_cache) == "Hello"
        with completion(port, [9707], 2, stream=True, headers=AUTH) as a:
            stream_a = events(a)
            with post_completion(port, [1879, 1879], 3, stream=True, headers=AUTH) as pending_b:
                wait_for_log(log, "defer task, id =")
                assert_queue(port, {0}, 1)
                (root / "finish-admission").touch()
                stream_b = events(pending_b.getresponse())
                # Neither can finish until the test opens the gate. Both have a BT, not merely an admission T.
                assert [next(texts(stream_a)), next(texts(stream_a))] == ["Hello", "Hello"]
                assert [next(texts(stream_b)), next(texts(stream_b))] == [" world", " world"]
                assert_queue(port, {0, 1}, 0)
                for _ in range(3):
                    with completion(port, [11], 1, headers=AUTH) as excess:
                        assert excess.status == 503 and "admission is full" in json.load(excess)["error"]["message"]
                (root / "finish-first").touch()
                end_a = list(stream_a)
                assert_finished(end_a, "length", 2, 1, 0)
                assert_queue(port, {1}, 0)
                if protocol != QWEN4:
                    until = deadline()
                    while True:
                        with completion(port, [11], 1, cache_prompt=False, headers=AUTH) as unsupported:
                            if unsupported.status == 501:
                                assert "cache_prompt=false" in json.load(unsupported)["error"]["message"]
                                break
                            assert unsupported.status == 503 and time.monotonic() < until
                        time.sleep(0.01)
                until = deadline()
                while True:
                    with completion(port, [11], 1, headers=AUTH) as refused:
                        if refused.status == 500:
                            assert "admission refused" in json.load(refused)["error"]["message"]
                            break
                        assert refused.status == 503 and time.monotonic() < until
                    time.sleep(0.01)
                assert one(port, [11], 1, headers=AUTH) == ","
                end_b = list(stream_b)
                assert list(texts(end_b)) == [" world"], end_b
                assert_finished(end_b, "length", 3, 2, 1)
                assert_queue(port, set(), 0)
    print(f"{protocol}: interleaved continued output, reduced capacity, bounded 503s, refusal, and slot reuse")


def native_events(res):
    return [json.loads(line[6:]) for line in res if line.startswith(b"data: ")]


def check_native_slot(root, stream):
    gate = root / f"finish-native-peer-{stream}"
    replay = (">BGEN 0 2 9707\n" + admission(0, 9707, continues=True) +
              ">BGEN 1 2 1879\n" + admission(1, 1879, continues=True) +
              f"BT 1 1879\nBDONE 1 2 length 1\n@{gate.name}\nBT 0 9707\nBDONE 0 2 length 1\n")
    with batch_server(root, f"native-slot-{stream}", replay) as (port, _):
        with completion(port, [9707], 2, stream=True) as a:
            stream_a = events(a)
            assert next(texts(stream_a)) == "Hello"
            body = {"prompt": [1879], "n_predict": 2, "temperature": 0, "stream": stream}
            with post(port, "/completion", body) as b:
                res = b.getresponse()
                assert res.status == 200, (res.status, res.read())
                parts = native_events(res) if stream else [json.load(res)]
                attribution = [(part["stop"], part["id_slot"]) for part in parts]
                assert attribution == ([(False, 1)] * 2 if stream else []) + [(True, 1)], attribution
                assert "".join(part["content"] for part in parts) == " world world", parts
            assert get(port, "/health")["busy"]
            gate.touch()
            assert list(texts(stream_a)) == ["Hello"]
    print(f"batch: native /completion reports slot 1 while slot 0 is active (stream={stream})")


def check_stops(root, stream_a):
    replay = (">BGEN 0 4 9707\n" + admission(0, 9707, continues=True) +
              ">BGEN 1 2 1879\nRESUME 0\nBT 0 1879\n" +
              admission(1, 11, continues=True).removeprefix("RESUME 0\n") +
              "BT 0 11\nBT 1 1879\nBDONE 1 2 length 1\n"
              ">BSTOP 0\nBT 0 9707\nBDONE 0 4 cancel 1\n")
    log = root / f"stops-{stream_a}.log"
    with server(log, ["--parallel", "3", "--verbose"], FAKE_STARTUP=STARTUP,
                FAKE_BATCH_ARG="3", FAKE_BATCH_REPLAY=replay) as (port, _):
        with post_completion(port, [9707], 4, stream=stream_a, stop=[" world,"]) as ca:
            wait_for_log(log, "BGEN slot=0")
            with completion(port, [1879], 2, stream=True, stop=[" world!"]) as b:
                bc = list(events(b))
                assert "".join(texts(bc)) == ", world", bc
                assert_finished(bc, "length", 2, 1, 0)
            a = ca.getresponse()
            assert a.status == 200, (a.status, a.read())
            ac = list(events(a)) if stream_a else [json.load(a)]
            assert "".join(texts(ac)) == "Hello", ac
            assert_finished(ac, "stop", 4, 1, 0)
    print("batch: split stop is hidden, unmatched stop prefix is flushed at length, and drained tokens count once")


def assert_finished(chunks, reason, n, prompt, cached):
    assert len({chunk["id"] for chunk in chunks}) == 1, chunks
    assert [choice["finish_reason"] for chunk in chunks for choice in chunk["choices"]
            if choice["finish_reason"] is not None] == [reason], chunks
    assert [chunk["usage"] for chunk in chunks if chunk.get("usage") is not None] == [{
        "completion_tokens": n, "prompt_tokens": prompt, "total_tokens": n + prompt,
        "prompt_tokens_details": {"cached_tokens": cached},
    }], chunks


def chat_body(owner, **params):
    return {"messages": [{"role": "user", "content": f"Check {owner}"}], "temperature": 0,
            "tools": [{"type": "function", "function": {"name": f"tool_{owner}", "parameters": {
                "type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"],
            }}}], **params}


def json_post(port, path, body):
    with post(port, path, body, AUTH) as conn:
        res = conn.getresponse()
        assert res.status == 200, (res.status, res.read())
        return json.load(res)


def assert_chat(parts, owner):
    assert "".join(p.get("content") or "" for p in parts) == f"Answer {owner}."
    assert "".join(p.get("reasoning_content") or "" for p in parts) == f"Plan {owner}."
    calls = [c for part in parts for c in part.get("tool_calls") or []]
    assert {c.get("index", 0) for c in calls} == {0}, calls
    ids = [c["id"] for c in calls if c.get("id")]
    assert len(ids) == 1, calls
    assert "".join(c["function"].get("name") or "" for c in calls) == f"tool_{owner}", calls
    arguments = "".join(c["function"].get("arguments") or "" for c in calls)
    assert json.loads(arguments) == {"value": f"result_{owner}"}, calls
    return ids[0]


def through_tool_call(stream):
    chunks = []
    for chunk in stream:
        chunks.append(chunk)
        if any(c["delta"].get("tool_calls") for c in chunk["choices"]):
            return chunks
    raise AssertionError("no streamed tool fragment before terminal gate")


def check_chat(root):
    path = "/v1/chat/completions"
    args = [*CHAT_ARGS, "--api-key", "batch-fixture-key"]
    # Use the actual template/tokenizer to obtain wire IDs without loading weights.
    with server(root / "chat-template.log", args, FAKE_CONTEXT="2048", FAKE_BATCH_ARG="") as (port, _):
        def tokenize(text):
            return json_post(port, "/tokenize", {"content": text})["tokens"]

        def prompt_ids(body):
            rendered = json_post(port, "/apply-template", body)["prompt"]
            return tokenize(rendered)

        a = chat_body("alpha", temperature=0.25, top_k=7, top_p=0.5, min_p=0, seed=17, cache_prompt=False)
        b = chat_body("beta", temperature=0.75, top_k=11, top_p=0.9, min_p=0, seed=29)
        b["messages"][0]["content"] += " with a second instruction"
        ap, bp = prompt_ids(a), prompt_ids(b)
        assert len(ap) != len(bp)
        # Start inside the thinking block opened by the template, then interleave tool argument pieces.
        def output_ids(owner):
            return tokenize(f"Plan {owner}.</think>Answer {owner}.<tool_call>\n<function=tool_{owner}>\n"
                            f"<parameter=value>\nresult_{owner}\n</parameter>\n</function>\n</tool_call>")

        eos, = tokenize("<|im_end|>")
        at, bt = output_ids("alpha") + [eos], output_ids("beta") + [eos]
        # One client-supplied continuation (a tool-result turn) with its own prior tool name and argument.
        follow = chat_body("alpha", max_tokens=1)
        follow["messages"] += [
            {"role": "assistant", "content": "Answer alpha.", "tool_calls": [
                {"id": "prior_alpha", "type": "function", "function": {"name": "tool_alpha",
                 "arguments": '{"value":"result_alpha"}'}}]},
            {"role": "tool", "tool_call_id": "prior_alpha", "content": "alpha tool confirmed"},
        ]
        fp = prompt_ids(follow)
        answer = tokenize("Confirmed")
        assert len(answer) == 1

    def wire(ids):
        return ",".join(map(str, ids))

    for stream_b in (True, False):
        gate = f"finish-chat-{stream_b}"
        replay = (
            f">BGEN 0 {len(at) + 1} temperature=0.25 top_p=0.5 top_k=7 seed=17 cache_prompt=0 {wire(ap)}\n"
            + admission(0, at[0], continues=True, prompt=len(ap))
            + f">BGEN 1 {len(bt) + 2} temperature=0.75 top_p=0.9 top_k=11 seed=29 {wire(bp)}\n"
            + f"RESUME 3\nBT 0 {at[1]}\n"
            + admission(1, bt[0], continues=True, prompt=len(bp), cached=3).removeprefix("RESUME 3\n")
            + "".join(f"BT {slot} {token}\n" for pair in zip_longest(at[2:], bt[1:])
                      for slot, token in enumerate(pair) if token is not None)
            + f"@{gate}\nBDONE 0 {len(at)} stop 1\n"
            + f">BGEN 0 1 {wire(fp)}\n" + admission(0, answer[0], prompt=len(fp), cached=5, finish="length")
            + f"BDONE 1 {len(bt)} stop 1\n"
        )
        with server(root / f"chat-{stream_b}.log", ["--parallel", "3", *args], FAKE_STARTUP=CHAT_STARTUP,
                    FAKE_BATCH_ARG="3", FAKE_BATCH_REPLAY=replay, FAKE_BATCH_GATE_DIR=str(root)) as (port, _):
            with post(port, path, a) as unauthorized:
                assert unauthorized.getresponse().status == 401
            with post(port, path, {**a, "max_tokens": len(at) + 1, "stream": True}, AUTH) as ca:
                ar = ca.getresponse()
                with post(port, path, {**b, "max_tokens": len(bt) + 2, "stream": stream_b}, AUTH) as cb:
                    a_events = events(ar)
                    ac = through_tool_call(a_events)
                    if stream_b:
                        b_events = events(cb.getresponse())
                        bc = through_tool_call(b_events)
                    (root / gate).touch()
                    ac += list(a_events)
                    until = deadline()
                    while True:
                        with post(port, path, follow, AUTH) as next_turn:
                            res = next_turn.getresponse()
                            if res.status == 200:
                                result = json.load(res)
                                break
                            assert res.status == 503 and time.monotonic() < until, (res.status, res.read())
                        time.sleep(0.01)
                    assert_finished([result], "length", 1, len(fp), 5)
                    message = result["choices"][0]["message"]
                    assert message["reasoning_content"] == "Confirmed", message
                    assert not message.get("content") and not message.get("tool_calls"), message
                    if stream_b:
                        bc += list(b_events)
                    else:
                        br = cb.getresponse()
                        assert br.status == 200, (br.status, br.read())
                        bc = [json.load(br)]
                    assert_finished(ac, "tool_calls", len(at), len(ap), 0)
                    assert_finished(bc, "tool_calls", len(bt), len(bp), 3)
                    assert ac[0]["id"] != bc[0]["id"]
                    aid = assert_chat([choice["delta"] for c in ac for choice in c["choices"]], "alpha")
                    bid = assert_chat([choice["delta" if stream_b else "message"] for c in bc
                                       for choice in c["choices"]], "beta")
                    assert aid != bid
    print("batch: authenticated chat streams/ordinary replies isolate sampling, reasoning, text, tool fragments, "
          "cache flags/counters and a tool-result continuation")


def check_serial_contention(root):
    log = root / "serial-contention.log"
    replay = (">GEN 3 9707\nT 9707\n@finish-serial\nT 9707\nDONE 2 1 1 1 length\n"
              ">GEN 2 1879\nT 1879\nDONE 1 1 1 1 length\n")
    with server(log, ["--verbose", "--metrics"], FAKE_BATCH_ARG="", FAKE_BATCH_REPLAY=replay,
                FAKE_BATCH_GATE_DIR=str(root)) as (port, _):
        with completion(port, [9707], 3, stream=True) as a:
            stream_a = events(a)
            assert next(texts(stream_a)) == "Hello"
            with post_completion(port, [1879], 2, stream=True) as pending_b:
                wait_for_log(log, "defer task, id =")
                assert_queue(port, {0}, 1, effective=1, context=4096)
                (root / "finish-serial").touch()
                assert next(texts(stream_a)) == "Hello"
                list(stream_a)
                assert list(texts(events(pending_b.getresponse()))) == [" world"]
    print("serial: a waiting second request is not admitted before the first terminal record")


def batch_server(root, name, replay, *, startup=STARTUP, fast=False, **env):
    log = root / f"{name}.log"
    wire = root / f"{name}.wire"
    return server(log, ["--parallel", "3", "--verbose"], FAKE_STARTUP=startup, FAKE_BATCH_ARG="3",
                  FAKE_BATCH_REPLAY=replay, FAKE_BATCH_GATE_DIR=str(root), FAKE_WIRE_FILE=str(wire),
                  **({"REDROCK_TEST_BATCH_TIMEOUTS": "1"} if fast else {}), **env)


def check_sampling_contract(root, protocol):
    replay = ">BGEN 0 2 9707\n" + admission(0, 9707, continues=True, protocol=protocol)
    if protocol == QWEN4:
        replay += (">BGEN 1 1 logit_bias=11:-100,1879:2.5,9707:-125 11\n" +
                   admission(1, 1879, finish="length", protocol=protocol))
    replay += "@release-peer\nBT 0 9707\nBDONE 0 2 length 1\n"
    with batch_server(root, "sampling", replay, startup=STARTUP.replace(POLY, protocol)) as (port, _):
        with completion(port, [9707], 2, stream=True) as peer:
            stream = events(peer)
            assert next(texts(stream)) == "Hello"
            with completion(port, [11], 1, stream=True, ignore_eos=True) as refused:
                assert refused.status == 501, (refused.status, refused.read())
                assert "ignore_eos" in json.load(refused)["error"]["message"]
            bias = {"11": False, "1879": 2.5, "9707": -125}
            if protocol == QWEN4:
                with completion(port, [11], 1, logit_bias={"11": 1e100}) as invalid:
                    assert invalid.status == 400, (invalid.status, invalid.read())
                    assert "logit_bias" in json.load(invalid)["error"]["message"]
                assert one(port, [11], 1, logit_bias=bias) == " world"
            else:
                with completion(port, [11], 1, logit_bias=bias) as refused:
                    assert refused.status == 501, (refused.status, refused.read())
                    assert "logit_bias" in json.load(refused)["error"]["message"]
            (root / "release-peer").touch()
            remaining = list(stream)
            assert list(texts(remaining)) == ["Hello"], remaining
            assert_finished(remaining, "length", 2, 1, 0)


def check_poly_request_seed(root, protocol):
    sampling = "temperature=0.5 top_k=7"
    replay = (f">BGEN 0 2 {sampling} seed=17 9707\n" + admission(0, 9707, continues=True, protocol=protocol) +
              (f">~BGEN 1 1 {sampling} seed=[1-9][0-9]* 1879\n" +
               admission(1, 1879, finish="length", protocol=protocol)) * 3 +
              "BT 0 9707\nBDONE 0 2 length 1\n")
    with batch_server(root, "seed", replay, startup=STARTUP.replace(POLY, protocol)) as (port, _):
        options = {"temperature": 0.5, "top_k": 7, "top_p": 1, "min_p": 0}
        with completion(port, [9707], 2, stream=True, seed=17, **options) as peer:
            stream = events(peer)
            assert next(texts(stream)) == "Hello"
            for seed in ({}, {"seed": 0}, {}):
                assert one(port, [1879], 1, **options, **seed) == " world"
            remaining = list(stream)
            assert list(texts(remaining)) == ["Hello"], remaining
            assert_finished(remaining, "length", 2, 1, 0)
        seeds = [int(m) for m in re.findall(r"seed=(\d+)", (root / "seed.wire").read_text())]
        assert len(seeds) == 4 and seeds[0] == 17, seeds
        assert all(0 < seed < 2**32 - 1 for seed in seeds[1:]), seeds


def check_admission_cancel(root):
    # While admission is quiet longer than the decode timeout, the active peer is not stalled by definition.
    replay = (">BGEN 0 3 9707\n" + admission(0, 9707, continues=True) +
              ">BGEN 1 3 1879\nRESUME 0\n@prefill-continues\nPP 1 1 1000 1.0\n"
              ">STOP\nBT 0 9707\nDONE 0 1 2200 0 cancel 0 0 0 0 0 0 0 0 1 0\nBADM 1 0\n"
              ">BGEN 1 1 11\n" + admission(1, 11) + "BT 0 9707\nBDONE 0 3 length 1\n")
    log = root / "admission-cancel.log"
    with batch_server(root, "admission-cancel", replay, fast=True) as (port, _):
        with completion(port, [9707], 3, stream=True) as a:
            stream_a = events(a)
            assert next(texts(stream_a)) == "Hello"
            with post_completion(port, [1879], 3):
                wait_for_log(log, "BGEN slot=1")
                time.sleep(2.2)
            wait_for_log(log, "cancel task, id_task =")
            (root / "prefill-continues").touch()
            assert one(port, [11], 1) == ","
            tail = list(stream_a)
            assert list(texts(tail)) == ["Hello", "Hello"], tail
            assert_finished(tail, "length", 3, 1, 0)
    print("batch: disconnect during long admission sends only STOP for that admission; peer and next owner complete")


def check_decode_and_queue_cancel(root, protocol):
    admit = partial(admission, protocol=protocol)
    replay = (">BGEN 0 4 9707\n" + admit(0, 9707, continues=True) +
              ">BGEN 1 3 1879\nRESUME 0\n@admit-peer\n" + admit(1, 1879, continues=True).removeprefix("RESUME 0\n") +
              ">BSTOP 0\n@finish-drain\nBT 0 9707\nBT 1 1879\nBDONE 0 2 cancel 1\n"
              ">BGEN 0 1 11\n" + admit(0, 11) + "BT 1 1879\nBDONE 1 3 length 1\n")
    log = root / "decode-cancel.log"
    with batch_server(root, "decode-cancel", replay, startup=STARTUP.replace(POLY, protocol)) as (port, _):
        with post_completion(port, [9707], 4, stream=True) as ca:
            assert next(texts(events(ca.getresponse()))) == "Hello"
            with completion(port, [1879], 3, stream=True) as b:
                ca.close()
                wait_for_log(log, "cancel task, id_task =")
                # Both native slots remain owned, but disconnect returned the first client's HTTP permit.
                with post_completion(port, [999], 1):
                    wait_for_log(log, "defer task, id =")
                until = deadline()
                while log.read_text().count("cancel task, id_task =") < 2:
                    assert time.monotonic() < until
                    time.sleep(0.01)
                (root / "admit-peer").touch()
                wire = root / "decode-cancel.wire"
                wait_for_log(wire, "BSTOP 0")
                with post_completion(port, [11], 1) as next_owner:
                    (root / "finish-drain").touch()
                    res = next_owner.getresponse()
                    assert res.status == 200, (res.status, res.read())
                    fresh = json.load(res)
                    assert list(texts([fresh])) == [","], fresh
                    assert_finished([fresh], "length", 1, 1, 0)
                tail = list(events(b))
                assert list(texts(tail)) == [" world"] * 3, tail
                assert_finished(tail, "length", 3, 1, 0)
                received = [json.loads(line) for line in wire.read_text().splitlines()]
                assert not any(event["direction"] == "in" and event["line"].endswith(" 999")
                               for event in received), received
    print(f"{protocol}: queued cancel never reaches child; decode cancel drains old tokens before reusing only its slot")


def child_pid(root, name):
    wire = root / f"{name}.wire"
    wait_for_log(wire, '"pid":')
    return json.loads(wire.read_text().splitlines()[0])["pid"]


def check_failed_child(root, change, reason, protocol=POLY):
    admit = partial(admission, protocol=protocol)
    replay = (">BGEN 0 4 9707\n" + admit(0, 9707, continues=True) +
              ">BGEN 1 4 1879\n" + admit(1, 1879, continues=True))
    if change == "stop-ignored":
        replay += ">BSTOP 0\nBT 0 9707\nBT 1 1879\n@never-finish\n"
    startup = STARTUP.replace(POLY, protocol)
    with batch_server(root, change, replay, startup=startup, fast=(change != "killed")) as (port, proc):
        with post_completion(port, [9707], 4, stream=True) as ca, ExitStack() as pending:
            a = ca.getresponse()
            assert next(texts(events(a))) == "Hello"
            b = pending.enter_context(completion(port, [1879], 4, stream=True))
            assert next(texts(events(b))) == " world"
            pid = child_pid(root, change)
            if change == "killed":
                os.kill(pid, signal.SIGKILL)
            elif change == "stop-ignored":
                ca.close()
                wait_for_log(root / f"{change}.wire", "BSTOP 0")
                queued = pending.enter_context(post_completion(port, [11], 1))
                wait_for_log(root / f"{change}.log", "defer task, id =")
                refused = queued.getresponse()
                assert refused.status == 503 and "unavailable" in json.load(refused)["error"]["message"]
            for res in ([b] if change == "stop-ignored" else [a, b]):
                body = res.read()
                assert b'"error"' in body and reason in body and b"[DONE]" not in body, body
        assert proc.wait(timeout=5) == 1
        assert not Path(f"/proc/{pid}").exists(), pid
    print(f"{protocol}: {change} explicitly fails interrupted work and reaps the child")
    if change == "killed":
        with server(root / "fresh.log", ["--parallel", "2", "--no-slots"], FAKE_STARTUP=startup, FAKE_BATCH_ARG="2",
                    FAKE_BATCH_REPLAY=">BGEN 0 1 11\n" + admit(0, 11)) as (port, _):
            assert_capacity(port, 2, 2, 64)
            get(port, "/slots", status=501)
            with completion(port, [11], 1, stream=True) as res:
                fresh = list(events(res))
                assert list(texts(fresh)) == [","], fresh
                assert_finished(fresh, "length", 1, 1, 0)
        print(f"{protocol}: fresh launch after child death serves only the new request")


def check_blocked_pipe(root):
    startup = STARTUP.replace("64", "60000")
    with batch_server(root, "blocked-pipe", "", startup=startup, fast=True, FAKE_BATCH_NO_READ="1") as (port, proc):
        with completion(port, [9707] * 50000, 1) as res:
            assert res.status == 503 and "could not write BGEN" in json.load(res)["error"]["message"]
        assert proc.wait(timeout=5) == 1
        assert not Path(f"/proc/{child_pid(root, 'blocked-pipe')}").exists()
    print("batch: a non-reading child cannot block a large BGEN write or shutdown")


def check_transport_loss(root):
    replay = (">BGEN 0 3 9707\n" + admission(0, 9707, continues=True) +
              ">BGEN 1 3 1879\n" + admission(1, 1879, continues=True) +
              "@inject-loss\nBT 5 9707\n")
    with server(root / "loss.log", ["--parallel", "3", "--metrics"], FAKE_STARTUP=STARTUP, FAKE_BATCH_ARG="3",
                FAKE_BATCH_REPLAY=replay, FAKE_BATCH_GATE_DIR=str(root)) as (port, proc):
        with completion(port, [9707], 3, stream=True) as a, completion(port, [1879], 3, stream=True) as b:
            assert next(texts(events(a))) == "Hello"
            assert next(texts(events(b))) == " world"
            (root / "inject-loss").touch()
            for res in (a, b):
                assert res.status == 200 and b"lost synchronization with batch child" in res.read()
            for path in ("/health", "/props", "/slots", "/metrics"):
                try:
                    get(port, path, status=503)
                except ConnectionError:
                    # No status is also valid once the adapter has closed its listener.
                    assert proc.wait(timeout=5) == 1
                    break
        assert proc.wait(timeout=5) == 1
    print("batch: malformed slot event fails both outstanding HTTP owners and retires the child")


def check_disconnect_with_busy_peer(root):
    # With a bounded poll, BSTOP is already on stdin by the midpoint of the peer's uninterrupted output.
    count = 80
    burst = "BT 0 9707\n" * (count // 2)
    replay = (f">BGEN 0 {count + 1} 9707\n" + admission(0, 9707, continues=True) +
              ">BGEN 1 4 1879\n" + admission(1, 1879, continues=True) + burst +
              ">BSTOP 1\nBDONE 1 1 cancel 1\n" + burst + f"BDONE 0 {count + 1} length 1\n"
              ">BGEN 0 1 11\n" + admission(0, 11))
    name = "busy-peer"
    with batch_server(root, name, replay, startup=STARTUP.replace("64", "128"),
                      FAKE_BATCH_REPLAY_DELAY_MS="60") as (port, _):
        with completion(port, [9707], count + 1, stream=True) as peer:
            stream = events(peer)
            assert next(texts(stream)) == "Hello"
            with post_completion(port, [1879], 4):
                assert next(texts(stream)) == "Hello"  # child sent BADM for the ordinary request
            log = root / f"{name}.log"
            until = time.monotonic() + 2.5
            while "cancel task, id_task =" not in log.read_text():
                assert time.monotonic() < until, "busy peer prevented disconnect polling"
                time.sleep(0.01)
            wait_for_log(root / f"{name}.wire", "BSTOP 1")
            tail = list(stream)
            assert list(texts(tail)) == ["Hello"] * (count - 1), tail
            assert_finished(tail, "length", count + 1, 1, 0)
        assert one(port, [11], 1) == ","
    print("batch: disconnected ordinary request stops while its peer keeps streaming")


def check_malformed_batch_event(root, fault):
    invalid_id = 2147483647  # valid wire integer, outside the fixture vocabulary
    protocol = STRATA if fault == "copy" else POLY
    startup = STARTUP.replace(POLY, protocol)
    admit = partial(admission, protocol=protocol)
    reply = admit(1, invalid_id if fault == "admission-token" else 1879, continues=True)
    if fault == "copy":
        reply = reply.removesuffix("BADM 1 1\n") + "ERR batch admission copy failed\n"
        reason = b"expected BADM after admission DONE"
    elif fault == "admission-cancel":
        reply = admit(1, 1879, finish="cancel")
        reason = b"unexpected admission cancellation"
    elif fault == "decode-cancel":
        reply += "BT 1 1879\nBDONE 1 2 cancel 1\n"
        reason = b"unexpected slot cancellation"
    else:
        if fault == "decode-token":
            reply += f"BT 1 {invalid_id}\n"
        reason = b"batch token is outside the vocabulary"
    replay = (">BGEN 0 3 9707\n" + admit(0, 9707, continues=True) +
              ">BGEN 1 3 1879\n@give-fault\n" + reply)
    with batch_server(root, fault, replay, startup=startup) as (port, proc):
        with completion(port, [9707], 3, stream=True) as peer:
            assert next(texts(events(peer))) == "Hello"
            with completion(port, [1879], 3, stream=True) as owner:
                pid = child_pid(root, fault)
                (root / "give-fault").touch()
                for res in (owner, peer):
                    body = res.read()
                    assert res.status == 200 and body.count(b'"error"') == 1 and reason in body, body
                    assert b"[DONE]" not in body and b'"finish_reason":"length"' not in body, body
                    if res is owner and fault not in ("decode-token", "decode-cancel"):
                        assert b" world" not in body, body  # an unconfirmed admission cannot publish its first token
        assert proc.wait(timeout=5) == 1
        assert not Path(f"/proc/{pid}").exists(), pid
    with batch_server(root, f"fresh-{fault}", ">BGEN 0 1 11\n" + admit(0, 11), startup=startup) as (port, _):
        assert one(port, [11], 1) == ","
    print(f"batch: {fault} fails both owners, reaps the child and permits a fresh launch")


def check_launch(root):
    args_file = root / "invalid.args"

    def reject(args, reason, *, started=False, **env):
        args_file.unlink(missing_ok=True)
        failed = subprocess.run(command(*args), capture_output=True, timeout=5, text=True,
                                env={**os.environ, "FAKE_ARGS_FILE": str(args_file), **env})
        assert failed.returncode and reason in failed.stderr, failed.stderr
        assert args_file.exists() == started, (args, started, failed.stderr)

    for value in ("", "0", "9", "-1", "2.5", "2x", "99999999999999999999"):
        reject([f"--parallel={value}"], "a count from 1 to 8")
    for args in (["--parallel"], ["--parallel", "--", "--batch", "2"],
                 ["--parallel", "2", "--parallel=2"], ["-np", "1", "--parallel", "2"]):
        reject(args, "specify --parallel once")
    for args in (["--", "--parallel", "2"], ["--parallel=1", "--", "--batch", "2"],
                 ["--parallel", "2", "--", "--slots=2"], ["--parallel", "2", "--", "--batch-mtp"],
                 ["--parallel", "2", "--", "--batch-groups", "2"]):
        reject(args, "adapter --parallel")
    reject(["--parallel", "2"], "does not support STRATA_BATCH_MTP", STRATA_BATCH_MTP="1")
    reject(["--parallel", "2", "--mmproj", "unused"], "text-only")
    reject(["--parallel", "2", "--host", "0.0.0.0"], "requires the loopback BGEN fixture",
           REDROCK_TEST_BATCH_TIMEOUTS="1")
    for name in ("strata-dsv41-1214", "maya-nemochonk", "strata-hy41-gguf"):
        native = root / name
        native.symlink_to(CHILD)
        reject(["--parallel", "2", "--engine", str(native)], "does not implement BGEN")
    for startup, reason in (("READY 4096 stop\n", "expected an explicit BGEN READY"),
                            ("READY 4096 stop multi=2\n", "unsupported child batch protocol"),
                            (STARTUP.replace("slots=2", "slots=1"), "engine admitted 1 of 3 requested slots"),
                            (STARTUP.replace("READY 64", "READY 32"), "contradictory startup capacity"),
                            (STARTUP.replace("64", "9"), "no room for a prompt and output")):
        reject(["--parallel", "3"], reason, started=True, FAKE_BATCH_ARG="3", FAKE_STARTUP=startup)
    print("parallel CLI: range and repeated settings, child option boundary, native serial-only children and handshake refusals")


def check_long_context(root):
    # The body exceeds the old 1 MiB fixture ceiling but fits the child's actual context.
    count = 180000
    prompt = [9707] * count
    replay = root / "long.replay"
    replay.write_text(f">BGEN 0 1 {','.join(map(str, prompt))}\n" + admission(0, 9707, prompt=count))
    startup = STARTUP.replace("64", "200000").replace("slots=2", "slots=8")
    with server(root / "long.log", ["--parallel=8"], FAKE_STARTUP=startup, FAKE_BATCH_ARG="8",
                FAKE_BATCH_REPLAY_FILE=str(replay)) as (port, _):
        assert_capacity(port, 8, 8, 200000)
        assert get(port, "/slots") == [{"id": i, "n_ctx": 200000, "is_processing": False} for i in range(8)]
        get(port, "/metrics", status=501)
        with completion(port, prompt, 1) as res:
            assert res.status == 200, (res.status, res.read())
            body = json.load(res)
            assert body["usage"]["prompt_tokens"] == count and body["choices"][0]["text"] == "Hello", body
    print("batch: 8 advertised slots and a 180,000-token completion over a body larger than 1 MiB")


def check_serial_defaults(root):
    for args in ([], ["--parallel", "1"]):
        log = root / "serial.log"
        args_file = root / "serial.args"
        replay = (">GEN 55 logit_bias=11:2.5 9707\nRESUME 0\nT 9707\nT 1879\nDONE 2 1 1 1 stop 1 2 0\n"
                  ">GEN 1 9707\nRESUME 1\nT 9707\nDONE 1 1 1 1 length 0 0 1\n")
        with server(log, [*args, "--", *DRAFT_ARGS], FAKE_BATCH_ARG="", FAKE_STARTUP=STARTUP,
                    FAKE_BATCH_REPLAY=replay, FAKE_ARGS_FILE=str(args_file), LLAMA_ARG_N_PARALLEL="8") as (port, _):
            assert args_file.read_text().splitlines() == ["--serve", *DRAFT_ARGS]
            assert_capacity(port, 1, 1, 64)
            first = json_post(port, "/completion", {"prompt": [9707], "n_predict": 1000, "temperature": 0,
                                                     "logit_bias": {"11": 2.5}})
            assert first["content"] == "Hello world" and first["tokens_predicted"] == 2, first
            timings = first["timings"]
            assert (timings["draft_n"], timings["draft_n_accepted"], timings["cache_n"]) == (2, 1, 0), timings
            with post(port, "/completion", {"prompt": [9707], "n_predict": 1, "temperature": 0, "stream": True}) as conn:
                res = conn.getresponse()
                assert res.status == 200, (res.status, res.read())
                parts = native_events(res)
                assert [(part["stop"], part["id_slot"]) for part in parts] == [(False, -1), (True, 0)]
                assert parts[-1]["timings"]["cache_n"] == 1, parts
    print("serial: default and explicit one retain GEN, draft options/counters, prompt reuse and bias forwarding")


def run_fixture(check, *args):
    name = f"{check.__name__}{args!r}" if args else check.__name__
    sys.stdout.write(f"running {name}\n")
    with tempfile.TemporaryDirectory(prefix=f"batch-http-{check.__name__}-") as tmp:
        try:
            check(Path(tmp), *args)
        except Exception:
            sys.stderr.write(f"failed {name}:\n{traceback.format_exc()}")
            raise


# Each case owns its temporary files and uses an OS-assigned loopback port. Overlap the
# slow deadline and cancellation cases without changing either their bounds or the CI cap.
cases = [
    (check_admission_cancel,),
    (check_failed_child, "stop-ignored", b"BSTOP did not reach BDONE"),
    (check_failed_child, "decode-silent", b"decode made no progress"),
    (check_blocked_pipe,),
    (check_launch,),
    (check_serial_defaults,),
    (check_serial_contention,),
    (check_long_context,),
    (check_native_slot, False),
    (check_native_slot, True),
    (check_stops, True),
    (check_stops, False),
    (check_chat,),
    (check_transport_loss,),
    (check_disconnect_with_busy_peer,),
    *((check_malformed_batch_event, fault) for fault in
      ("admission-token", "decode-token", "copy", "admission-cancel", "decode-cancel")),
    *((check, protocol) for protocol in (POLY, STRATA, QWEN4)
      for check in (check_overlap, check_sampling_contract, check_decode_and_queue_cancel)),
    *((check_poly_request_seed, protocol) for protocol in (POLY, QWEN4)),
    *((check_failed_child, "killed", b"batch child", protocol) for protocol in (POLY, STRATA, QWEN4)),
]
with ThreadPoolExecutor(max_workers=4) as pool:
    futures = [pool.submit(run_fixture, *case) for case in cases]
    try:
        for future in as_completed(futures):
            future.result()
    except BaseException:
        for future in futures:
            future.cancel()
        raise
