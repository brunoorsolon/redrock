#!/usr/bin/env python3
"""1017 packer and real adapter with synthetic GGUF shards and a fake native child."""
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
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TEMPLATE = ROOT / "data/dsv41/chat_template-unsloth-1017.jinja"
sys.path.insert(0, str(ROOT / "tools"))
from gguf_writer import GGUFWriter, TYPE_IDS, _Tensor
from strata_tokenizer import BYTE_TO_UNICODE

BOS, EOS, PAD = "<｜begin▁of▁sentence｜>", "<｜end▁of▁sentence｜>", "<｜▁pad▁｜>"
USER, ASSISTANT = "<｜User｜>", "<｜Assistant｜>"
TOKENS = [BOS, EOS, PAD, USER, ASSISTANT, "<｜System｜>", "<think>", "</think>",
          *BYTE_TO_UNICODE.values(), "ab"]


def fixture(folder):
    paths = [folder / f"1017-{i+1:05d}-of-00003.gguf" for i in range(3)]
    headers = [GGUFWriter() for _ in paths]
    meta, trunk, engram = headers
    for i, w in enumerate(headers):
        w.add("general.architecture", "deepseek41")
        w.add("split.no", i, "u16")
        w.add("split.count", len(paths), "u16")
        w.add("split.tensors.count", 7, "i32")
    for key, value in {
        "block_count": 1, "embedding_length": 32, "expert_count": 1, "expert_used_count": 1,
        "expert_feed_forward_length": 32, "embedding_length_per_layer_input": 32,
        "ple.layers": [0], "ple.ngram_size": 2, "ple.heads_per_ngram": 1, "ple.head_offsets": [0],
        "ple.head_vocab_sizes": [3], "ple.layer_multipliers": [1, 3], "engram.token_map": [0, 1, 2],
        "engram.pad_token_id": 2,
    }.items():
        meta.add(f"deepseek41.{key}", value)
    meta.add("tokenizer.ggml.model", "gpt2")
    meta.add("tokenizer.ggml.pre", "deepseek-v3")
    meta.add("tokenizer.ggml.tokens", TOKENS)
    meta.add("tokenizer.ggml.token_type", [3] * 8 + [1] * (len(TOKENS) - 8))
    meta.add("tokenizer.ggml.merges", ["a b"])
    for key, value in {"bos_token_id": 0, "eos_token_id": 1, "padding_token_id": 2}.items():
        meta.add(f"tokenizer.ggml.{key}", value, "u32")
    meta.add("tokenizer.ggml.add_bos_token", False)
    meta.add("tokenizer.chat_template", "{{ dict() }}")  # The packaged override must win.
    trunk.tensors.append(_Tensor("token_embd.weight", [32, len(TOKENS)], "F32", bytes(32 * len(TOKENS) * 4)))
    for role in ("gate", "up", "down"):
        trunk.tensors.append(_Tensor(f"blk.0.ffn_{role}_exps.weight", [32, 1, 1], "MXFP4", bytes(17)))
    for name in ("engram_gate", "engram_kv"):
        trunk.tensors.append(_Tensor(f"blk.0.{name}.weight", [32, 1], "F32", bytes(128)))
    engram.tensors.append(_Tensor("per_layer_token_embd.weight", [32, 3], "MXFP8", bytes(99)))
    with patch.dict(TYPE_IDS, {"MXFP4": 39, "MXFP8": 43}):
        for path, w in zip(paths, headers):
            w.write(path)
    return paths


def pack_check(folder, paths, engines):
    out = folder / "pack"
    args = [sys.executable, ROOT / "tools/dsv41/pack_gguf.py", "--model", folder, "--out", out, "--shards"]
    incomplete = subprocess.run([*args, *(p.name for p in paths[:-1])], capture_output=True, text=True, timeout=5)
    assert incomplete.returncode and "2 of the 3 shards" in incomplete.stderr, incomplete.stderr
    subprocess.run([*args, *(p.name for p in paths)], check=True, timeout=5)
    index = (out / "tensors.txt").read_text().splitlines()
    assert index[:3] == [f"file {i} {p.name}" for i, p in enumerate(paths)], index[:3]
    tensors = {parts[1]: parts[2:] for line in index[3:] if (parts := line.split())[0] == "t"}
    for role in ("w1", "w2", "w3"):
        ty, shard, offset, size, *shape = tensors[f"layers.0.ffn.experts.0.{role}.weight"]
        assert (ty, shard, size, shape) == ("MXFP4", "1", "17", ["1", "32"])
        assert int(offset) + 17 <= paths[1].stat().st_size
    ty, shard, offset, size, *shape = tensors["layers.0.engram.embed.weight"]
    assert (ty, shard, size, shape) == ("MXFP8", "2", "99", ["3", "32"])
    assert int(offset) + 99 <= paths[2].stat().st_size
    assert (out / "engram.bin").read_bytes()[:4] == b"DSE1"
    for engine in engines:
        cmd = [engine, "--pack", out, "--pack-info"]
        info = subprocess.check_output(cmd, text=True, timeout=5)
        assert "MXFP4" in info and "MXFP8" in info, info
    if engines:
        paths[2].rename(paths[2].with_suffix(".away"))
        try:
            for engine in engines:
                missing = subprocess.run([engine, "--pack", out, "--pack-info"], capture_output=True, text=True, timeout=5)
                assert missing.returncode and "MISSING" in missing.stdout, missing.stdout
        finally:
            paths[2].with_suffix(".away").rename(paths[2])
    return out


def adapter_check(adapter, folder, model, options, *, direct=False):
    native = folder / ("strata-dsv41-1214" if direct else "strata-dsv41")
    template = ROOT / "data/dsv41/chat_template-ista-1214.jinja" if direct else TEMPLATE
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

    expected = ["--serve", "--model", str(model)] if direct else ["--serve"]
    with (folder / "adapter.log").open("w+") as log:
        child = subprocess.Popen([adapter, "--engine", native, "-m", model, "--jinja", "--chat-template-file", template,
                                  "--port", str(port), "--", *options], stdout=log, stderr=log,
                                 env={**os.environ, "FAKE_ARGS_FILE": str(args), "FAKE_PLAN_FILE": str(plan),
                                      "FAKE_WIRE_FILE": str(wire)})
        try:
            def healthy():
                with request("/health") as response:
                    return json.load(response)["status"] == "ok"

            wait_for(healthy)
            with request("/props") as props:
                assert json.load(props)["engine"] == native.name
            assert args.read_text().splitlines() == [*expected, *options], args.read_text()
            assert tokens(BOS + USER + "ab" + ASSISTANT + "<think>") == [0, 3, len(TOKENS) - 1, 4, 6]
            messages = [{"role": "user", "content": "Hi"}]
            plain = {"messages": messages, "chat_template_kwargs": {"enable_thinking": False}}
            rendered = post("/apply-template", plain)["prompt"]
            assert rendered == BOS + USER + "Hi" + ASSISTANT + "</think>", rendered
            if direct:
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    parser.add_argument("--pack-info", type=Path, action="append", default=[])
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        paths = fixture(folder)
        pack = pack_check(folder, paths, args.pack_info)
        options = ["--pack", str(pack), "--max-context", "4096", "--dspark", "none", "--vision", "off", "--eos", "1"]
        adapter_check(args.adapter, folder, paths[0], options)
    print("1017 synthetic pack and adapter contract passed")


if __name__ == "__main__":
    main()
