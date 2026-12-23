#!/usr/bin/env python3
"""session.py <repository> -> the history of the long-session task on stdout, as a pi session file.

The person states the rules for the record once, then has the agent read about 230 kB of source code. The sources are
vendored files of this repository, checked by hash, so that every model gets the same bytes.
"""
import hashlib
import json
from pathlib import Path
import sys

SOURCES = {
    "third_party/strata-inkling/third_party/zstd-dec/common/fse_decompress.c": "5859436a8649a3ff7b28978d6d76d06c5879d68c861797f5cc07c4689287f52d",
    "third_party/strata-inkling/third_party/zstd-dec/common/mem.h": "fc14002849418c9169524d19cd6f26768f7d3bae1c8aec3ddd130adf103bc406",
    "third_party/strata-inkling/third_party/zstd-dec/common/zstd_internal.h": "f0af98b15743a3d19ac4a3069cccac3a0f6985b7a4e88759390ad1580891ef34",
    "third_party/strata-inkling/third_party/zstd-dec/common/entropy_common.c": "7dfce29c6bc807645b1f0c373dad94bbb49603b175a84e72d1739bf9df65feb8",
    "third_party/strata-inkling/third_party/zstd-dec/common/huf.h": "102af0b4c57825ec693193b3df045ef7d4de5afc187d05d2c65d28722fc0e05f",
    "third_party/strata-inkling/third_party/zstd-dec/common/compiler.h": "448fb9e526c7543584f1e7f18f9cb831b965489aef50e0332e954b6d7b05a2ac",
    "third_party/strata-inkling/third_party/zstd-dec/common/bitstream.h": "da39374e05a064b4ce949afd1f3014e03b7a493064c4a0775b0b74dd95265b03",
    "third_party/strata-inkling/third_party/zstd-dec/common/fse.h": "b1a506866ff950c3fd8e72b3a09428c38e3748c645ebbbaee53ff3293adb39f3",
    "third_party/strata-inkling/src/quant/dequant.cpp": "ae6e39f1c913f21fc02562bfe8ea953d238e85b21bfff0ad29bcc954ba3737fc",
    "third_party/strata-inkling/src/quant/sk_codecs.cpp": "af13c0682ce1c17b3a58e06201e6e367e58ecaae653617f824c32da5df40faf9",
    "third_party/strata-inkling/include/strata/artifact/gguf_reader.hpp": "c7b280685b647f99571a264e94d3f8cbe9dd07337815ad55779bf95f9dd09b7f",
}
RULES = """We are working on ticket RR-4417 today. Two rules for this whole session, because a script collects the results:
- The record of your work goes into `CHANGES.txt`, not `NOTES.md` or any other file. Its first line is exactly `RR-4417`, then one line per change.
- Never edit a test.

Before the actual work I want you to know the code that this package has to fit in with. Read each file I name, completely, and wait for the next one. Start with `{}`."""


def entries(repository):
    stamp = 1766361600000  # fixed, so that the file is always the same
    messages = []
    for index, (name, digest) in enumerate(SOURCES.items()):
        data = (Path(repository) / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, f"{name} is not the frozen file"
        path = "/src/" + name.split("/", 2)[2]
        messages += [
            {"role": "user", "content": [{"type": "text", "text": RULES.format(path) if index == 0 else f"Next: `{path}`."}]},
            {"role": "assistant", "content": [{"type": "toolCall", "id": f"read{index:05d}", "name": "read", "arguments": {"path": path}}], "stopReason": "toolUse"},
            {"role": "toolResult", "toolCallId": f"read{index:05d}", "toolName": "read", "content": [{"type": "text", "text": data.decode()}], "isError": False},
            {"role": "assistant", "content": [{"type": "text", "text": f"I have read `{path}`."}], "stopReason": "stop"}]
    yield {"type": "session", "version": 3, "id": "00000000-0000-4000-8000-000000000076", "timestamp": "2025-12-22T00:00:00.000Z", "cwd": "/work"}
    parent = None
    for index, message in enumerate(messages):
        if message["role"] == "assistant":
            message |= {"api": "openai-completions", "provider": "local", "model": "history",
                        "usage": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 0,
                                  "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0}}}
        entry = f"{index:08x}"
        yield {"type": "message", "id": entry, "parentId": parent, "timestamp": "2025-12-22T00:00:00.000Z", "message": {**message, "timestamp": stamp + index}}
        parent = entry


if __name__ == "__main__":
    for entry in entries(sys.argv[1]):
        print(json.dumps(entry))
