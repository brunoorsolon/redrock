#!/usr/bin/env python3
"""Qwen4 token IDs through the front end's vocabulary-only load, without weights or a GPU.

  frontend/tests/qwen4_tokens.py <unbiased-strata> <Qwen tokenizer-compat directory>

The binary must be built from `python3 tools/redrock.py qwen4-source` (-DSTRATA_GGML_DIR=<prepared>/llama.cpp).
The directory holds Qwen4-35B-A3B's tokenizer-compat/tokenizer.json at the revision data/qwen4-tokens.json names;
its digest is checked. From it this builds a vocabulary-only GGUF laid out like the selected ISTA-DASLab shard's
embedded vocabulary (pre-tokenizer "qwen4", added tokens CONTROL, [PAD] UNUSED up to 248320), serves it with the fake
engine, and compares /tokenize and /detokenize with IDs frozen from Qwen's own tiktoken tokenizer. The same vocabulary
labelled as plain Qwen3.5 ("qwen35", merges not ignored) must miss the whole-piece cases.
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FROZEN = json.loads((HERE / "data/qwen4-tokens.json").read_text())
VOCAB_SIZE = 248320   # tokenization_qwen4.py: 248044 base tokens + 276 special/reserved slots
EOS, PAD = 248046, 248044
GGUF_PY = ROOT / "third_party/llama.cpp/gguf-py"   # the patch leaves gguf-py identical to the base


def vocab_gguf(tokenizer_json, pre, path):
    if str(GGUF_PY) not in sys.path:
        sys.path.insert(0, str(GGUF_PY))
    sys.dont_write_bytecode = True   # bytecode caches would leave the dependency unclean for tools/redrock.py
    import gguf
    t = json.loads(tokenizer_json)
    model = t["model"]
    assert model["type"] == "BPE" and model["ignore_merges"] is True
    tokens = {i: s for s, i in model["vocab"].items()} | {a["id"]: a["content"] for a in t["added_tokens"]}
    assert sorted(tokens) == list(range(len(tokens))) and len(tokens) < VOCAB_SIZE
    added = {a["id"] for a in t["added_tokens"]}
    types = [gguf.TokenType.CONTROL if i in added else gguf.TokenType.NORMAL for i in range(len(tokens))]
    pads = range(len(tokens), VOCAB_SIZE)
    w = gguf.GGUFWriter(path, arch="qwen4exp")
    w.add_tokenizer_model("gpt2")
    w.add_tokenizer_pre(pre)
    w.add_token_list([tokens[i] for i in range(len(tokens))] + [f"[PAD{i}]" for i in pads])
    w.add_token_types(types + [gguf.TokenType.UNUSED] * len(pads))
    w.add_token_merges(model["merges"])
    w.add_eos_token_id(EOS)
    w.add_pad_token_id(PAD)
    w.add_add_bos_token(False)
    w.add_add_eos_token(False)
    w.write_header_to_file()
    w.write_kv_data_to_file()
    w.close()


def post(url, path, body):
    request = urllib.request.Request(url + path, json.dumps(body).encode(), {"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def serve_and_tokenize(binary, model, log):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    server = subprocess.Popen([binary, "--engine", HERE / "fake-engine.py", "-m", model, "--host", "127.0.0.1",
                               "--port", str(port), "--alias", "fake", "--", "--max-context", "4096"],
                              stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(150):
            if server.poll() is not None:
                raise RuntimeError(f"server exited with {server.returncode}; see {log.name}")
            try:
                urllib.request.urlopen(url + "/health", timeout=1).close()
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError(f"server did not become healthy; see {log.name}")
        results = []
        for case in FROZEN["cases"]:
            ids = post(url, "/tokenize", {"content": case["text"], "parse_special": case["parse_special"]})["tokens"]
            results.append((ids, post(url, "/detokenize", {"tokens": ids})["content"]))
        return results
    finally:
        server.terminate()
        server.wait(timeout=30)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    binary, compat = sys.argv[1], Path(sys.argv[2])
    raw = (compat / "tokenizer.json").read_bytes()
    expected = FROZEN["reference"]["sha256"]["tokenizer-compat/tokenizer.json"]
    if hashlib.sha256(raw).hexdigest() != expected:
        sys.exit(f"{compat / 'tokenizer.json'}: SHA-256 differs from the pinned reference {expected}")
    failed = 0
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as work:
        runs = {}
        for pre in ("qwen4", "qwen35"):
            model = Path(work) / f"vocab-{pre}.gguf"
            vocab_gguf(raw, pre, model)
            with open(Path(work) / f"server-{pre}.log", "w") as log:
                try:
                    runs[pre] = serve_and_tokenize(binary, model, log)
                except RuntimeError as error:
                    print(f"FAIL {pre}: {error}\n{Path(log.name).read_text()}")
                    return 1
        for case, (ids, text), (alias_ids, _) in zip(FROZEN["cases"], runs["qwen4"], runs["qwen35"]):
            checks = [("ids", ids == case["ids"]), ("decode", text == case["text"])]
            if case.get("alias_must_differ"):
                checks.append(("qwen35 alias misses it", alias_ids != case["ids"]))
            bad = [name for name, ok in checks if not ok]
            failed += bool(bad)
            detail = f" got {ids} decoded {text!r}, qwen35 alias {alias_ids}" if bad else ""
            print(f"{'FAIL' if bad else 'ok  '} {case['name']}{': ' + ', '.join(bad) if bad else ''}{detail}")
    print(f"{len(FROZEN['cases']) - failed}/{len(FROZEN['cases'])} Qwen4 tokenizer cases match the frozen reference")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
