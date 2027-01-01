#!/usr/bin/env python3
"""CPU mixed-turn fixture; use a vocabulary-only GGUF, never a live engine.

CLI owns one throwaway adapter. For a managed fixture, start the real adapter
with fake-engine.py, FAKE_PLAN_FILE and a fresh FAKE_WIRE_FILE, then construct
Fixture(port, adapter_pid, plan, wire) and call run_cycle repeatedly. Exclusive
loopback endpoint only: neither the native protocol nor the plan multiplexes.
The emit callback receives ordered JSON-serializable HTTP and native evidence,
not a soak verdict. Keep one Fixture per attempt and use distinct cycle numbers.
/apply-template and /tokenize derive reference tokens without native work. Negative
controls withhold the normal terminal until the disconnect, then release the
request with ERR so recovery is tested on the same pair.
"""

import argparse
from contextlib import contextmanager, suppress
import http.client
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time

from owned_run import OwnedRun, watchdog_detail

HERE = Path(__file__).resolve().parent
CHAT = "/v1/chat/completions"
BOUND = 5
FAULT_BOUND = 1
TOOL = {"type": "function", "function": {"name": "read_file", "parameters": {
    "type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def wait_for(poll, detail):
    deadline = time.monotonic() + BOUND
    while time.monotonic() < deadline:
        value = poll()
        if value:
            return value
        time.sleep(0.01)
    raise RuntimeError(detail)


def identity(pid):
    # The comm field can include spaces and parentheses. The remaining fields start at field 3.
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    require(fields[0] != "Z", f"PID {pid} is a zombie")
    return {"pid": pid, "ppid": int(fields[1]), "start_ticks": int(fields[19])}


@contextmanager
def bounded_connection(port, timeout):
    deadline = time.monotonic_ns() + int(timeout * 1e9)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    timer = None
    try:
        conn.connect()
        sock = conn.sock  # keep it even if HTTPConnection hands ownership to the response

        def expire():
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

        timer = threading.Timer(max(0, (deadline - time.monotonic_ns()) / 1e9), expire)
        timer.start()
        yield conn
        if time.monotonic_ns() >= deadline:
            raise TimeoutError("HTTP request deadline expired")
    except (OSError, EOFError, http.client.HTTPException) as error:
        if isinstance(error, TimeoutError) or time.monotonic_ns() >= deadline:
            raise TimeoutError("HTTP request deadline expired", deadline) from error
        raise
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
        conn.close()


class Fixture:
    def __init__(self, port, adapter_pid, plan, wire):
        self.port = port
        self.plan = Path(plan)
        self.wire = Path(wire)
        self.startup = [json.loads(line) for line in self.wire.read_text().splitlines()]
        ready, = [e for e in self.startup if e["direction"] == "out" and e["line"].startswith("READY ")]
        engine_pid = ready["pid"]
        self.pair = self.identities(adapter_pid, engine_pid)
        self.offset = self.wire.stat().st_size

    @staticmethod
    def identities(adapter_pid, engine_pid):
        pair = {"adapter": identity(adapter_pid), "engine": identity(engine_pid)}
        require(pair["engine"]["ppid"] == adapter_pid, "native process is not the adapter's child")
        return pair

    def current_pair(self):
        return self.identities(self.pair["adapter"]["pid"], self.pair["engine"]["pid"])

    def native_since_request(self, *, consume=False):
        with self.wire.open("rb") as f:
            f.seek(self.offset)
            events = []
            while (line := f.readline()).endswith(b"\n"):
                events.append(json.loads(line))
                if consume:
                    self.offset = f.tell()
            return events

    def turn(self, emit, cycle, name, path, body, expected, *, mode="reply", reply=None):
        # The fixture that injects a stale reply still expects the *current* reply.
        text = reply if reply is not None else expected.get("content", "")
        ids = self.tokenize(emit, cycle, name, text) if text else []
        prompt = body.get("prompt")
        if path == CHAT:
            rendered = self.prepare(emit, cycle, name, "/apply-template", body, "prompt", str)
            prompt = self.tokenize(emit, cycle, name, rendered, add_special=True)
        request = {"cycle": cycle, "turn": name, "path": path, "body": body, "expected": expected,
                   "control": mode, "planned_tokens": ids, "expected_prompt": prompt}
        before = self.current_pair()
        require(before == self.pair, "adapter/native identity changed before request")
        require(not self.native_since_request(), "unowned native traffic before request")
        self.plan.write_text(json.dumps({"mode": "reply" if mode == "stale" else mode, "tokens": ids}))
        started = time.monotonic_ns()
        emit({"event": "request", "at_ns": started, "identity": before, "method": "POST", **request})
        result = {"event": "result", "cycle": cycle, "turn": name, "sse": []}
        timeout = FAULT_BOUND if mode in ("stall", "missing-terminal") else BOUND
        try:
            with bounded_connection(self.port, timeout) as conn:
                conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
                with conn.getresponse() as response:
                    result["status"] = response.status
                    result["content_type"] = response.getheader("Content-Type")
                    if body.get("stream") and response.status == 200:
                        while line := response.readline():
                            result["sse"].append(line.decode())
                            chunk = sse_json(line)
                            if streamed_text(chunk) and "first_token_at_ns" not in result:
                                result["first_token_at_ns"] = time.monotonic_ns()
                            if (mode == "prefill" and chunk.get("prompt_progress")
                                    or mode == "decode" and streamed_text(chunk)):
                                result["disconnect_at_ns"] = time.monotonic_ns()
                                break
                    else:
                        raw = response.read()
        except TimeoutError as error:
            result["timeout_at_ns"] = time.monotonic_ns()
            result["deadline_at_ns"] = error.args[1]
        else:
            if not (body.get("stream") and result["status"] == 200):
                result["body"] = json.loads(raw)
        finally:
            try:
                if mode != "refusal":
                    wait_for(lambda: any(is_terminal(e) for e in self.native_since_request()),
                             f"{name}: no native terminal after the client closed")
                result["native"] = self.native_since_request(consume=True)
                result["identity"] = self.current_pair()
                require(result["identity"] == self.pair, "adapter/native identity changed during request")
                times = [started, *(e["at_ns"] for e in result["native"])]
                require(times == sorted(times), "native events precede request or arrived out of order")
                result["observed"] = verify(request, result)
            except Exception as error:
                result["failure"] = str(error)
                raise
            finally:
                if "native" not in result:
                    result["native"] = self.native_since_request()
                result["at_ns"] = time.monotonic_ns()
                emit(result)
        return result

    def prepare(self, emit, cycle, name, path, body, key, value_type):
        request = {"cycle": cycle, "turn": name, "method": "POST", "path": path, "body": body}
        before = self.current_pair()
        require(before == self.pair and not self.native_since_request(), "fixture changed before preparation")
        emit({"event": "prepare-request", "at_ns": time.monotonic_ns(), "identity": before, **request})
        result = {"event": "prepare-result", "cycle": cycle, "turn": name, "path": path}
        try:
            with bounded_connection(self.port, BOUND) as conn:
                conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
                with conn.getresponse() as response:
                    result["status"] = response.status
                    raw = response.read()
            result["body"] = json.loads(raw)
            value = result["body"].get(key)
            result["identity"] = self.current_pair()
            result["native"] = self.native_since_request()
            require(result["identity"] == self.pair and not result["native"], "preparation dispatched native work")
            require(result["status"] == 200 and isinstance(value, value_type), f"invalid preparation: {path}")
            if key == "tokens":
                require((not body["content"] or value) and all(type(token) is int and token >= 0 for token in value),
                        f"{name}: invalid token IDs returned by fixture tokenizer")
            return value
        except Exception as error:
            result["failure"] = str(error)
            raise
        finally:
            if "native" not in result:
                result["native"] = self.native_since_request()
            emit({"at_ns": time.monotonic_ns(), **result})

    def tokenize(self, emit, cycle, name, text, *, add_special=False):
        return self.prepare(emit, cycle, name, "/tokenize", {"content": text, "add_special": add_special},
                            "tokens", list)


def sse_json(line):
    return json.loads(line[6:]) if line.startswith(b"data: {") else {}


def streamed_text(chunk):
    return "".join(choice.get("delta", {}).get("content") or "" for choice in chunk.get("choices", []))


def is_terminal(event):
    return event["direction"] == "out" and event["line"].startswith(("DONE ", "ERR "))


def native_tokens(events):
    return [int(e["line"][2:]) for e in events if e["direction"] == "out" and e["line"].startswith("T ")]


def verify(request, result):
    path, body, expected, mode, ids = (request[key] for key in
                                       ("path", "body", "expected", "control", "planned_tokens"))
    native = result["native"]
    status = result.get("status")
    response = result.get("body", {})
    if mode == "refusal":
        require(status == 400 and "exceeds the available context size" in response["error"]["message"]
                and not native, "context refusal must not dispatch native work")
        return "context-refusal"

    require(all(e["pid"] == result["identity"]["engine"]["pid"] for e in native), "foreign native traffic")
    terminal = [e for e in native if is_terminal(e)]
    require(len(terminal) == 1 and terminal[0] == native[-1], "expected exactly one final native terminal")
    incoming = [e["line"] for e in native if e["direction"] == "in"]
    interrupted = mode in ("prefill", "decode", "stall", "missing-terminal")
    require(len(incoming) == 1 + interrupted and native[0]["direction"] == "in"
            and incoming[0].startswith("GEN ") and (not interrupted or incoming[1] == "STOP"),
            "native request ownership mismatch")
    gen = incoming[0].split()
    prompt = list(map(int, gen[-1].split(",")))
    require(int(gen[1]) == body.get("max_tokens", body.get("n_predict")), "native generation limit mismatch")
    require(prompt == request["expected_prompt"], "native prompt differs from expected HTTP prompt tokens")
    tokens = native_tokens(native)
    require(tokens == (ids[:1] if mode == "decode" else [] if mode in ("error", "prefill", "stall") else ids),
            "native reply tokens do not match the fixture plan")
    done = terminal[0]["line"].split()
    if mode == "error":
        require(done == ["ERR", "fixture", "error"] and status == 500
                and response["error"]["message"] == "engine: fixture error", "engine error not correlated")
        return "engine-error"
    if interrupted:
        # The scheduled deadline bounds the wait; it is not the observed socket-close timestamp.
        require(native[-2]["line"] == "STOP" and status == 200, "no STOP for the interrupted stream")
        chunks = [sse_json(line.encode()) for line in result["sse"]]
        content = "".join(map(streamed_text, chunks))
        require(not any(line.strip() == "data: [DONE]" for line in result["sse"]), "unexpected HTTP terminal")
        if mode in ("stall", "missing-terminal"):
            require("timeout_at_ns" in result and content == expected["content"]
                    and terminal[0]["line"] == "ERR fixture released by STOP", "wrong timeout signature")
            return "missing-terminal" if content else "stalled-response"
        require(result.get("disconnect_at_ns", float("inf")) <= native[-2]["at_ns"]
                and done[0] == "DONE" and done[5] == "cancel", "disconnect missing native cancellation")
        if mode == "prefill":
            progress = next(c["prompt_progress"] for c in chunks if c.get("prompt_progress"))
            require(not content and 0 < progress["processed"] < progress["total"] == len(prompt),
                    "prefill cancel was not inside prompt processing")
        else:
            require(content == expected["content"], "decode cancel missing expected first content")
    else:
        require(done[0] == "DONE" and done[5] == "stop" and status == 200 and "timeout_at_ns" not in result,
                "expected a completed reply")
    require(int(done[1]) == len(tokens) and int(done[2]) == len(prompt), "native terminal counts disagree")
    if interrupted:
        return f"cancel-{mode}"

    if body.get("stream"):
        lines = [line.strip() for line in result["sse"] if line.startswith("data: ")]
        require(lines and lines[-1] == "data: [DONE]" and lines.count("data: [DONE]") == 1,
                "stream missing its final [DONE]")
        chunks = [sse_json(line.encode()) for line in lines[:-1]]
        finishes = [choice["finish_reason"] for chunk in chunks for choice in chunk["choices"]
                    if choice.get("finish_reason")]
        require(finishes == ["stop"] and len({chunk["id"] for chunk in chunks}) == 1,
                "stream finish or completion ID mismatch")
        content = "".join(map(streamed_text, chunks))
    elif path == CHAT:
        require(response["usage"]["prompt_tokens"] == len(prompt)
                and response["usage"]["completion_tokens"] == len(tokens), "chat usage and native counts differ")
        choice, = response["choices"]
        message = choice["message"]
        if "tool" in expected:
            call, = message["tool_calls"]
            function = call["function"]
            require(choice["finish_reason"] == "tool_calls" and call["id"] and call["type"] == "function"
                    and [function["name"], json.loads(function["arguments"])] == expected["tool"], "wrong tool call")
            return "tool-call"
        require(choice["finish_reason"] == "stop", "wrong chat finish")
        content = message["content"]
    else:
        require(response["stop"] and response["tokens_evaluated"] == len(prompt)
                and response["tokens_predicted"] == len(tokens), "raw completion and native counts differ")
        content = response["content"]
    if content != expected["content"]:
        require(mode == "stale" and content == expected["previous"], "wrong reply")
        return "stale-reply"
    require(mode != "stale", "stale control did not trigger")
    return "reply"


def chat_turn(fixture, cycle, emit, name, *, messages=None, mode="reply", expected=None, reply=None, **options):
    body = {"model": "fake", "messages": messages or [{"role": "user", "content": f"Check {cycle}: {name}."}],
            "max_tokens": 64, "temperature": 0, "reasoning_effort": "off", **options}
    return fixture.turn(emit, cycle, name, CHAT, body, expected or {"content": f"Result {cycle}: {name}."},
                        mode=mode, reply=reply)


def occupancy(result):
    done = result["native"][-1]["line"].split()
    return int(done[1]) + int(done[2])


def run_cycle(fixture, cycle, emit, *, controls=False):
    """Run one serial mixed cycle; raise on unexpected evidence; emit failures too."""
    answer = lambda name: f"Result {cycle}: {name}."

    def chat(name, **options):
        return chat_turn(fixture, cycle, emit, name, **options)

    chat("short", stream=True)
    # Token arrays make the *native* extension and edit exact, independent of chat-template suffixes.
    prefix = fixture.tokenize(emit, cycle, "long", f"Review report {cycle}.\n" + "Check the source tree.\n" * 100)

    def complete(name, prompt):
        return fixture.turn(emit, cycle, name, "/completion", {"prompt": prompt, "n_predict": 64, "temperature": 0},
                            {"content": answer(name)})

    generated = native_tokens(complete("long", prefix)["native"])
    resident = prefix + generated
    tail = fixture.tokenize(emit, cycle, "extension", "Summarize failures.")
    edit = fixture.tokenize(emit, cycle, "edited-tail", "Summarize warnings.")
    require(generated and tail and edit and tail[:len(edit)] != edit and edit[:len(tail)] != tail,
            "expected a nonempty extension of resident tokens and a divergent edit")
    complete("extension", resident + tail)
    complete("edited-tail", resident + edit)

    path = f"report-{cycle}.txt"
    messages = [{"role": "user", "content": f"Read {path}."}]
    tool = chat("tool-call", messages=messages, tools=[TOOL], expected={"tool": ["read_file", {"path": path}]},
                reply=f"<tool_call>\n<function=read_file>\n<parameter=path>\n{path}\n</parameter>\n</function>\n</tool_call>")
    message = tool["body"]["choices"][0]["message"]
    chat("tool-result", messages=messages + [message, {"role": "tool", "tool_call_id": message["tool_calls"][0]["id"],
                                                       "content": f"Contents of {path}: all checks green."}], tools=[TOOL])
    chat("refusal", messages=[{"role": "user", "content": "word " * 5000}], mode="refusal",
         expected={"error": "exceeds the available context size"})
    chat("after-refusal")
    chat("cancel-prefill", mode="prefill", stream=True, return_progress=True, expected={"content": ""})
    chat("after-prefill")
    chat("cancel-decode", mode="decode", stream=True, expected={"content": "Hello"}, reply="Hello world")
    last = chat("after-decode")
    if controls:
        chat("engine-error", mode="error", expected={"error": "engine: fixture error"})
        chat("after-error")
        chat("stale", mode="stale", expected={"content": answer("stale"), "previous": answer("after-error")},
             reply=answer("after-error"))
        chat("after-stale")
        chat("stall", mode="stall", stream=True, expected={"content": ""})
        chat("after-stall")
        chat("missing-terminal", mode="missing-terminal", stream=True, expected={"content": answer("missing-terminal")})
        chat("after-missing-terminal")
    return occupancy(last)


def published_rows(path):
    # The watchdog may be appending the last line.
    return map(json.loads, path.read_bytes().split(b"\n")[:-1])


def rehearse(run, fixture, *, after_first_cycle=None):
    """Record an explicitly short CPU interval without changing the replay gate."""
    def mark(event, **fields):
        stamp = time.monotonic_ns()
        run.emit({"event": event, "at_ns": stamp, "identity": fixture.current_pair(), **fields})
        return stamp

    def cycle(number):
        mark("cycle-start", cycle=number)
        occupancy = run_cycle(fixture, number, run.emit)
        mark("cycle-end", cycle=number, occupancy=occupancy)

    def idle():
        # Allow a full periodic watchdog observation between workload boundaries.
        time.sleep(run.limits.interval_seconds * 2)

    cycle(0)
    mark("window-start")
    idle()
    cycle(1)
    idle()
    if after_first_cycle is not None:
        after_first_cycle(run)
    cycle(2)
    idle()
    boundary = mark("window-end")
    run.request_window_seal()

    def witnessed():
        return any(row["event"] == "window-sealed" and row["sample_at_ns"] >= boundary
                   for row in published_rows(run.trace))

    wait_for(witnessed, "no watchdog observation after the window boundary")


@contextmanager
def adapter_fixture(adapter, vocabulary, attempt, *, mode="cpu-fixture", soak=None):
    attempt = attempt.resolve()
    with tempfile.TemporaryDirectory() as shim:
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        engine = Path(shim) / "strata-poly-qwen4"
        engine.symlink_to(HERE / "fake-engine.py")
        plan, wire = attempt / "plan", attempt / "wire"
        env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_")}
        env.update(FAKE_PLAN_FILE=str(plan), FAKE_WIRE_FILE=str(wire))
        command = [adapter.resolve(), "--engine", engine, "-m", vocabulary.resolve(), "--jinja",
                   "--chat-template-file", HERE / "data/qwen4-chat-template.jinja",
                   "--host", "127.0.0.1", "--port", str(port), "--alias", "fake", "--", "--max-context", "4096"]
        with OwnedRun(attempt, command, env=env, mode=mode, soak=soak) as run:
            def ready():
                try:
                    with bounded_connection(port, 0.25) as conn:
                        conn.request("GET", "/health")
                        with conn.getresponse() as response:
                            if response.status == 200:
                                body = json.load(response)
                                if body["status"] == "ok":
                                    return {"status": response.status, "body": body}
                except OSError:
                    return None

            health = wait_for(ready, "adapter not ready")
            fixture = Fixture(port, run.adapter_pid, plan, wire)
            require(fixture.pair == run.identity, "HTTP fixture identity differs from owned pair")
            run.emit({"event": "fixture-start", "at_ns": time.monotonic_ns(),
                      "identity": fixture.pair, "native": fixture.startup, "health": health})
            yield run, fixture


def main():
    from soak_replay import CPU_REHEARSAL

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    parser.add_argument("vocabulary", type=Path)
    parser.add_argument("attempt", type=Path, help="new attempt directory for trace.jsonl and fixture output")
    parser.add_argument("--guarded", action="store_true", help="require hard limits in a transient user cgroup")
    parser.add_argument("--soak-rehearsal", action="store_true", help="record a short, nonqualifying replay interval")
    args = parser.parse_args()
    mode = "guarded-cpu-fixture" if args.guarded else "cpu-fixture"
    try:
        with adapter_fixture(args.adapter, args.vocabulary, args.attempt, mode=mode,
                             soak=CPU_REHEARSAL if args.soak_rehearsal else None) as (run, fixture):
            if args.soak_rehearsal:
                rehearse(run, fixture)
            else:
                for cycle in (1, 2):
                    run_cycle(fixture, cycle, run.emit, controls=cycle == 2)
    except (OSError, RuntimeError, ValueError):
        print(f"CPU fixture failed: {watchdog_detail(args.attempt / 'trace.jsonl')}", file=sys.stderr)
        return 1
    label = "bounded CPU soak rehearsal" if args.soak_rehearsal else "mixed turns"
    print(f"{label}: two cycles on one adapter/engine pair; trace: {run.trace}")


if __name__ == "__main__":
    raise SystemExit(main())
