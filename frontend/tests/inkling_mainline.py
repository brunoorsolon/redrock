#!/usr/bin/env python3
"""Synthetic Inkling GGUF + real HTTP adapter. Optionally probe CUDA Poly dispatch before GPU initialization."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
from gguf_writer import GGUFWriter
from strata_tokenizer import BYTE_TO_UNICODE

USER, MODEL, SYSTEM = "<|message_user|>", "<|message_model|>", "<|message_system|>"
TEXT, END, EOS, BOS = "<|content_text|>", "<|end_message|>", "<|content_model_end_sampling|>", "<|begin_of_text|>"
THINK, INVOKE = "<|content_thinking|>", "<|content_invoke_tool_json|>"
SPECIALS = [USER, MODEL, SYSTEM, TEXT, END, EOS, BOS, THINK, INVOKE]


def encoded(text):
    return "".join(BYTE_TO_UNICODE[b] for b in text.encode())


# Byte-level vocabulary with two whole pieces that have no matching merge rules.
TOKENS = [*SPECIALS, *BYTE_TO_UNICODE.values(), "kwargs", encoded("a\u0301")]
TEMPLATE = """{%- set effort = reasoning_effort if reasoning_effort is defined and reasoning_effort is not none else 0.9 -%}
{{- '<|message_system|><|content_text|>Thinking effort level: ' ~ (0 if effort == 'none' else effort) ~ '<|end_message|>' -}}
{%- for m in messages -%}
{{- ('<|message_user|>' if m.role == 'user' else '<|message_model|>') ~ '<|content_text|>' ~ m.content ~ '<|end_message|>' -}}
{%- endfor -%}
{#- The full Inkling template also renders <|content_thinking|> and <|content_invoke_tool_json|>. -#}
"""


def fixture(path, template, arch="inkling2_loop", pre="inkling2"):
    w = GGUFWriter()
    w.add("general.architecture", arch)
    w.add("tokenizer.ggml.model", "gpt2")
    w.add("tokenizer.ggml.pre", pre)
    w.add("tokenizer.ggml.tokens", TOKENS)
    w.add("tokenizer.ggml.token_type", [3] * len(SPECIALS) + [1] * (len(TOKENS) - len(SPECIALS)))
    w.add("tokenizer.ggml.merges", ["a b"])
    w.add("tokenizer.ggml.bos_token_id", TOKENS.index(BOS), "u32")
    w.add("tokenizer.ggml.eos_token_id", TOKENS.index(EOS), "u32")
    w.add("tokenizer.ggml.add_bos_token", False)
    w.add("tokenizer.chat_template", template)
    for key, value in {"block_count": 24, "embedding_length": 32, "vocab_size": len(TOKENS),
                       "expert_count": 1, "expert_used_count": 1, "expert_feed_forward_length": 32}.items():
        w.add(f"{arch}.{key}", value, "u32")
    w.add(f"{arch}.attention.layer_norm_rms_epsilon", 1e-5, "f32")
    # Deliberately omit attention.head_count. Only the native Inkling geometry loader reaches its refusal.
    return w.write(path)


def dispatch(engine, model):
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": ""}
    for args, reason in [((), "unsupported model: attention.head_count"),
                         (("--ple-gguf", str(model)), "--ple-gguf is supported only for qwen4exp")]:
        r = subprocess.run([engine, "--model", model, "--serve", "--no-draft", *args], input="",
                           capture_output=True, text=True, timeout=5, env=env)
        assert r.returncode and reason in r.stdout + r.stderr and "READY " not in r.stdout, r
    print("CUDA package selected Inkling geometry; refused incomplete fixture and Qwen4-only PLE")


def http(adapter, directory, model, name):
    child_path = directory / name
    child_path.symlink_to(HERE / "fake-engine.py")
    argv, wire = directory / "argv", directory / "wire"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    poly = name == "strata-poly-qwen4"
    options = ["--max-context", "4096", "--no-draft"] if poly else []
    base = [adapter, "--engine", child_path, "-m", model, "--jinja", "--host", "127.0.0.1", "--port", str(port)]
    answer = [TOKENS.index(encoded(c)) for c in "Okay"] + [TOKENS.index(END)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_")}
    env.update(FAKE_ARGS_FILE=str(argv), FAKE_WIRE_FILE=str(wire), FAKE_TOKENS=",".join(map(str, answer)))
    if not poly:
        env["FAKE_ENGINE_KIND"] = "ik2"
    if poly:
        refused = subprocess.run([*base, "--", "--model", directory / "other.gguf"], env=env,
                                 capture_output=True, text=True, timeout=5)
        assert refused.returncode and "-m selects the model" in refused.stderr and not argv.exists(), refused

    def post(path, body=None):
        req = Request(url + path, json.dumps(body).encode() if body is not None else None,
                      {"Content-Type": "application/json"})
        return urlopen(req, timeout=3)

    def data(path, body=None):
        with post(path, body) as response:
            return json.load(response)

    def tokens(text, **kwargs):
        return data("/tokenize", {"content": text, "parse_special": True, **kwargs})["tokens"]

    with (directory / "log").open("w+") as log:
        child = subprocess.Popen([*base, "--", *(options if poly else ["--model", str(model), *options])],
                                 env=env, stdout=log, stderr=log)
        try:
            for _ in range(120):
                assert child.poll() is None, "adapter exited during startup"
                try:
                    if data("/health")["status"] == "ok":
                        break
                except OSError:
                    pass
                time.sleep(.025)
            else:
                raise AssertionError("adapter did not become ready")
            assert argv.read_text().splitlines() == ["--serve", "--model", str(model), *options]
            props = data("/props")
            assert props["engine"] == name, props["engine"]
            assert not props["modalities"]["vision"]
            messages = [{"role": "user", "content": "Hi"}]
            # Inkling's explicit effort must win even if a generic thinking flag is also present.
            body = {"messages": messages, "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": True}}
            rendered = SYSTEM + TEXT + "Thinking effort level: 0" + END + USER + TEXT + "Hi" + END
            prompt = rendered + MODEL + TEXT
            assert data("/apply-template", body)["prompt"] == prompt
            numeric = {"messages": messages, "chat_template_kwargs": {"reasoning_effort": 0.2}}
            assert data("/apply-template", numeric)["prompt"] == rendered.replace(": 0", ": 0.2")
            assert tokens(USER + "kwargs" + TEXT + "a\u0301" + END, add_special=True) == [
                TOKENS.index(t) for t in (USER, "kwargs", TEXT, encoded("a\u0301"), END)]
            prompt_ids = tokens(prompt, add_special=True)
            with post("/v1/chat/completions", {**body, "stream": True, "max_tokens": 16, "cache_prompt": False}) as r:
                events = [line.decode().strip() for line in r if line.startswith(b"data: ")]
            assert events[-1] == "data: [DONE]", events
            choices = [c for e in events[:-1] for c in json.loads(e[6:])["choices"]]
            assert choices[-1]["finish_reason"] == "stop", choices[-1]
            assert "".join(c["delta"].get("content") or "" for c in choices) == "Okay", choices
            picture = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "unused"}}]}]
            try:
                data("/v1/chat/completions", {"messages": picture})
            except HTTPError as e:
                assert "image input is not supported" in json.load(e)["error"]["message"]
            else:
                raise AssertionError("text-only adapter accepted an image")
        except BaseException:
            log.seek(0)
            print(log.read()[-6000:], file=sys.stderr)
            raise
        finally:
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
    incoming = [e["line"] for e in map(json.loads, wire.read_text().splitlines()) if e["direction"] == "in"]
    gen, quit_ = incoming
    assert gen.split()[0:2] == ["GEN", "16"] and quit_ == "QUIT" and child.returncode == 0, incoming
    assert ("cache_prompt=0" in gen.split()) == poly, gen
    assert gen.split()[-1] == ",".join(map(str, prompt_ids)), gen
    if poly:
        refused = subprocess.run([*base, "--mmproj", model, "--", *options], env=env,
                                 capture_output=True, text=True, timeout=5)
        assert refused.returncode and "mainline Inkling GGUF serving is text-only" in refused.stderr, refused


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    parser.add_argument("--cuda-engine", type=Path)
    parser.add_argument("--template", type=Path, help="optional published Inkling Jinja source, no weights needed")
    args = parser.parse_args()
    template = args.template.read_text() if args.template else TEMPLATE
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for arch, name in [("inkling2_loop", "strata-poly-qwen4"), ("inkling2", "strata-ik2")]:
            directory = folder / arch
            directory.mkdir()
            model = fixture(directory / "vocab.gguf", template, arch)
            if args.cuda_engine and arch == "inkling2_loop":
                dispatch(args.cuda_engine, model)
            http(args.adapter, directory, model, name)
    print("Inkling mainline and old-layout CPU adapter fixtures passed")


if __name__ == "__main__":
    main()
