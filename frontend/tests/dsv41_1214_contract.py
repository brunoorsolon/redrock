#!/usr/bin/env python3
"""1214 direct GGUF adapter contract with synthetic shards and a fake child."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from dsv41_contract import fixture, BOS, USER, ASSISTANT, TOKENS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TEMPLATE = ROOT / "data/dsv41/chat_template-ista-1214.jinja"

def adapter_check(adapter, folder, model, engram):
    native = folder / "strata-dsv41-1214"
    native.symlink_to(HERE / "fake-engine.py")
    args, plan, wire = (folder / name for name in ("args", "plan", "wire"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"

    def request(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url + path, data=data, headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=5)

    def post(path, body):
        with request(path, body) as response:
            return json.load(response)

    def tokens(text):
        return post("/tokenize", {"content": text, "parse_special": True, "add_special": False})["tokens"]

    def reply(text, mode="reply"):
        plan.write_text(json.dumps({"mode": mode, "tokens": tokens(text)}))

    def observed(word):
        return any(event["direction"] == "in" and event["line"] == word
                   for event in map(json.loads, wire.read_text().splitlines()))

    def wait_for(ready):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and child.poll() is None:
            try:
                if ready():
                    return
            except OSError:
                pass
            time.sleep(.025)
        raise AssertionError("adapter or native protocol did not become ready")

    options = ["--engram", str(engram), "--max-context", "4096", "--dspark", "none", "--vision", "off",
               "--suffix-lookahead", "off", "--eos", "1"]
    with (folder / "adapter.log").open("w+") as log:
        child = subprocess.Popen([adapter, "--engine", native, "-m", model, "--jinja", "--chat-template-file", TEMPLATE,
                                  "--port", str(port), "--", *options], stdout=log, stderr=log,
                                 env={**os.environ, "FAKE_ARGS_FILE": str(args), "FAKE_PLAN_FILE": str(plan),
                                      "FAKE_WIRE_FILE": str(wire)})
        try:
            def healthy():
                with request("/health") as response:
                    return json.load(response)["status"] == "ok"

            wait_for(healthy)
            with request("/props") as props:
                assert json.load(props)["engine"] == "strata-dsv41-1214"
            assert args.read_text().splitlines() == ["--serve", "--model", str(model), *options], args.read_text()
            assert tokens(BOS + USER + "ab" + ASSISTANT + "<think>") == [0, 3, len(TOKENS) - 1, 4, 6]
            messages = [{"role": "user", "content": "Hi"}]
            plain = {"messages": messages, "chat_template_kwargs": {"enable_thinking": False}}
            rendered = post("/apply-template", plain)["prompt"]
            assert rendered == BOS + USER + "Hi" + ASSISTANT + "</think>", rendered
            default = post("/apply-template", {"messages": messages})["prompt"]
            medium = post("/apply-template", {"messages": messages, "chat_template_kwargs": {"reasoning_effort": "medium"}})["prompt"]
            none = post("/apply-template", {"messages": messages, "reasoning_effort": "none"})["prompt"]
            assert "Reasoning Effort: 75 " in default and default.endswith(ASSISTANT + "<think>"), default
            assert medium == default, medium
            assert none == rendered, none
            tool = {"type": "function", "function": {"name": "look", "parameters": {"type": "object",
                    "properties": {"city": {"type": "string"}}, "required": ["city"]}}}
            chat = {"messages": messages, "tools": [tool], "max_tokens": 512, "stream": True}
            dsml = ('<｜DSML｜ calls>\n<｜DSML｜ invoke name="look">\n'
                    '<｜DSML｜ parameter name="city" string="true">Paris</｜DSML｜ parameter>\n'
                    '</｜DSML｜ invoke>\n</｜DSML｜ calls>')
            reply("Checking</think>\n\n" + dsml)
            with request("/v1/chat/completions", chat) as stream:
                events = [line.decode().strip() for line in stream if line.startswith(b"data: ")]
            assert events[-1] == "data: [DONE]", events[-3:]
            choices = [c for event in events[:-1] for c in json.loads(event[6:])["choices"]]
            assert choices[-1]["finish_reason"] == "tool_calls", choices[-1]
            assert "".join(c["delta"].get("reasoning_content") or "" for c in choices) == "Checking"
            calls = [t for c in choices for t in (c["delta"].get("tool_calls") or [])]
            assert "".join(t["function"].get("name") or "" for t in calls) == "look", calls
            assert json.loads("".join(t["function"].get("arguments") or "" for t in calls)) == {"city": "Paris"}, calls
            history_calls = [{"id": call_id, "type": "function", "function": {
                              "name": "look", "arguments": json.dumps({"city": city})}}
                             for call_id, city in (("call1", "Paris"), ("call2", "Lyon"))]
            history = [*messages, {"role": "assistant", "tool_calls": history_calls},
                       {"role": "tool", "tool_call_id": "call2", "content": "Lyon result"},
                       {"role": "tool", "tool_call_id": "call1", "content": "Paris result"},
                       {"role": "user", "content": "Continue"}]
            prompt = post("/apply-template", {"messages": history, "tools": [tool]})["prompt"]
            assert 'string="true">Paris</｜DSML｜ parameter>' in prompt, prompt
            assert "<tool_result>Paris result</tool_result>\n\n<tool_result>Lyon result</tool_result>\n\nContinue" in prompt, prompt

            reply("x", mode="decode")
            with request("/v1/chat/completions", {**plain, "max_tokens": 512, "stream": True}) as stream:
                for line in stream:
                    if line.startswith(b"data: {") and any(c["delta"].get("content") == "x"
                                                          for c in json.loads(line[6:])["choices"]):
                        break
                else:
                    raise AssertionError("no content before closing stream")
            wait_for(lambda: observed("STOP"))
            reply("Okay")
            recovered = post("/v1/chat/completions", {**plain, "max_tokens": 16})["choices"][0]
            assert recovered["message"]["content"] == "Okay" and recovered["finish_reason"] == "stop", recovered
        except BaseException:
            log.seek(0)
            print(log.read()[-6000:], file=sys.stderr)
            raise
        finally:
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
    assert child.returncode == 0 and observed("QUIT"), "adapter did not shut down the child"


def negative_check(adapter, folder, paths, engram):
    native = folder / "strata-dsv41-1214"
    args = folder / "negative-args"
    base = [str(adapter), "--engine", str(native), "-m"]
    options = ["--engram", str(engram)]
    cases = [
        (paths[1], options, "first shard"),
        (engram, options, "first shard"),
        (paths[0], [], "--engram"),
        (paths[0], ["--engram"], "--engram"),
        (paths[0], options * 2, "--engram"),
        (paths[0], options + ["--model", str(paths[0])], "remove --model"),
        (paths[0], options + ["--model", str(paths[1])], "remove --model"),
        (paths[0], options + ["--native", str(paths[0])], "remove --native"),
        (paths[0], options + ["--pack", str(folder)], "remove --pack"),
        (paths[0], options + ["--parallel", "2"], "remove --parallel"),
    ]
    for model, extra, message in cases:
        args.unlink(missing_ok=True)
        result = subprocess.run([*base, str(model), "--", *extra], capture_output=True, text=True,
                                timeout=10, env={**os.environ, "FAKE_ARGS_FILE": str(args)})
        assert result.returncode and message in result.stderr, (result.returncode, result.stderr)
        assert not args.exists(), "invalid input started native child"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        paths = fixture(folder)
        engram = folder / "1214-engram.gguf"
        engram.write_bytes(b"not a model")
        adapter_check(args.adapter, folder, paths[0], engram)
        negative_check(args.adapter, folder, paths, engram)
    print("1214 synthetic direct GGUF adapter contract passed")


if __name__ == "__main__":
    main()
