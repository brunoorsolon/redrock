#!/usr/bin/env python3
"""B2 exact-ID HTTP/line-protocol replay. The child scripts packets, not Hy4 state."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shlex
import signal
import socket
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hy4-prefix-b1"))
from replay import compare, digest, json_bytes, public_ids

CHUNK = 4096
CONTEXT = 98304


def cases():
    pairs = {name: (prev, ids) for name, prev, ids in public_ids()}
    a = pairs["equal-length"][0]
    b = pairs["code-to-tool-prompt"][1]
    for name, (prev, ids) in pairs.items():
        yield name + "-seed", prev, 8176 if name == "boundary-edit-511" else 0, None
        yield name, ids, 57 if name == "code-exact-extension" else 0, None
    for n in (2047, 2048, 2049):
        yield f"index-threshold-{n}", a[:n], n - 1 if n > 2047 else 0, None
    # New request after B cannot retrieve the first A, even if its full input is identical.
    yield "A", a, 2049, None
    yield "B", b, 0, None
    yield "A-again", a, 0, None
    yield "A-extension-after-rebuild", a + [15434], 8192, None
    for phase in ("prefill", "decode"):
        seed = a[:203] if phase == "prefill" else a[:205]
        # Prefill begins with stock live reuse, so the first PP is absolute, not 4096.
        prompt = a if phase == "prefill" else a[:208]
        # A prefill follow-up would extend both old and partial fwd if either survived.
        # Decode instead deliberately misses because a decode cancel need not empty fwd.
        follow = a[:4300] if phase == "prefill" else [3681, 26, 13]
        yield f"{phase}-cancel-seed", seed, 0, None
        yield f"{phase}-cancel", prompt, len(seed), phase
        yield f"{phase}-follow-up", follow, 0, None
    yield "non-qwen-opt-out-header", a[:10], 0, None


def lane_cases(lane):
    if lane == "rewind":
        # Same edited ID chains and decisions as the retained CPU slot-ledger check.
        references = Path(__file__).resolve().parents[1] / "hy4-hip-control" / "references"
        trace = subprocess.check_output([os.environ["B2_REWIND_TEST"], references, "--adapter-cases"], text=True)
        for line in trace.splitlines():
            name, start, ids = line.split()
            yield name, list(map(int, ids.split(","))), int(start), None
    else:
        yield from (case for case in cases() if lane == "history" or case[0] == lane)


def child(lane):
    # Every received line and emitted packet is written in order, not derived from HTTP.
    with open(os.environ["B2_WIRE"], "w", buffering=1) as log:
        def emit(line):
            log.write("> " + line + "\n")
            print(line, flush=True)

        def receive():
            line = input()
            log.write("< " + line + "\n")
            return line

        emit("INFO engine=b2-scripted batch_slots=0")
        emit(f"READY {CONTEXT} stop")
        for name, ids, start, phase in lane_cases(lane):
            parts = receive().split()
            assert parts[:2] == ["GEN", "8" if phase else "1"], (name, parts[:2])
            assert list(map(int, parts[-1].split(","))) == ids, name
            assert not any(key.startswith("cache_prompt=") for key in parts), name
            if start:
                emit(f"RESUME {start}")
            for end in range(start + CHUNK, len(ids) + CHUNK, CHUNK):
                done = min(end, len(ids))
                emit(f"PP {done} {len(ids)} 0 0")
                if phase == "prefill" or done == len(ids):
                    break
            if phase == "prefill":
                assert receive() == "STOP", name
                emit(f"DONE 0 {len(ids)} 0 0 cancel")  # actual Hy4 omits reused on this terminal
            elif phase == "decode":
                emit("T 9707")
                assert receive() == "STOP", name
                emit("T 1234")  # STOP may race an additional emitted token; must drain it
                emit(f"DONE 2 {len(ids)} 0 0 cancel 0 0 {start}")
            else:
                emit("T 9707")
                # Keep the mock terminal behind the adapter's own generation-limit STOP.
                assert receive() == "STOP", name
                emit(f"DONE 1 {len(ids)} 0 0 length 0 0 {start}")
        assert receive() == "QUIT"


@contextmanager
def server(binary, model, directory, lane):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    engine = directory / "b2-child"
    engine.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, "-B", str(Path(__file__).resolve()), "child", lane]) + "\n")
    engine.chmod(0o700)
    wire = directory / "wire"
    with (directory / "adapter.log").open("w+") as log:
        proc = subprocess.Popen([binary, "-m", model, "--engine", engine, "--host", "127.0.0.1", "--port", str(port)],
                                env={**os.environ, "B2_WIRE": str(wire)}, stdout=log, stderr=log,
                                start_new_session=True)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def request(path, body=None):
            return opener.open(urllib.request.Request(url + path, None if body is None else json_bytes(body),
                                                     {"Content-Type": "application/json"}), timeout=20)

        try:
            for _ in range(150):
                assert proc.poll() is None, "adapter exited"
                try:
                    with request("/health") as reply:
                        if reply.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                raise AssertionError("adapter not ready")
            yield request, wire
        except Exception:
            log.seek(0)
            print(log.read()[-6000:], file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                raise


def replay(binary, model, out):
    out.mkdir()
    results = {}
    lanes = ["history", "prefill-follow-up", "decode-follow-up"]
    if "B2_REWIND_TEST" in os.environ:
        lanes.append("rewind")
    for lane in lanes:
        fresh = lane.endswith("follow-up")
        directory = out / (f"fresh-{lane}" if fresh else lane)
        directory.mkdir()
        fixture = list(lane_cases(lane))
        with server(binary, model, directory, lane) as (request, wire):
            resident = []
            for name, ids, start, phase in fixture:
                body = dict(prompt=ids, n_predict=8 if phase else 1, temperature=0, return_tokens=True)
                if phase:
                    body.update(stream=True, return_progress=True)
                if name == "non-qwen-opt-out-header":
                    body["cache_prompt"] = False
                body_bytes = json_bytes(body)
                (directory / f"{name}.json").write_bytes(body_bytes)
                if fresh:
                    assert body_bytes == (out / "history" / f"{name}.json").read_bytes(), name
                observed = None
                with request("/completion", body) as reply:
                    if phase:
                        for line in reply:
                            if not line.startswith(b"data: {"):
                                continue
                            event = json.loads(line.removeprefix(b"data: "))
                            if phase == "prefill" and "prompt_progress" in event and event["prompt_progress"]["processed"]:
                                progress = event["prompt_progress"]
                                observed = [progress[k] for k in ("cache", "processed", "total")]
                                assert observed == [start, start + CHUNK, len(ids)], (name, event)
                                break
                            if phase == "decode" and event.get("tokens_predicted") == 1:
                                observed = event["tokens"]
                                assert observed == [9707], (name, event)
                                break
                        assert observed is not None, name
                    else:
                        got = json.load(reply)
                        observed = [got[k] for k in ("tokens", "stop_type", "tokens_evaluated", "tokens_predicted")]
                        assert observed == [[9707], "limit", len(ids), 1], (name, observed)
                        assert got["timings"]["cache_n"] == start, (name, got["timings"])
                        assert got["timings"]["prompt_n"] == len(ids) - start, (name, got["timings"])
                        if name.endswith("follow-up"):
                            if lane == "history":
                                results[name] = observed
                            else:
                                assert observed == results[name], name
                # The fake replies are NOT Hy4 outputs. A one-token cap forwards no
                # reply ID; the scripted two-token decode cancel models one forwarded ID.
                predicted = compare(resident, ids)
                if lane != "rewind":
                    assert predicted["predicted_stock_reuse"] == start, (name, predicted)
                resident = [] if phase == "prefill" else ids + ([9707] if phase == "decode" else [])
                print(json.dumps(dict(lane=lane, case=name, request_sha256=digest(json_bytes(body)),
                                      scripted_reuse=start, witness=observed, **predicted)))
        native = wire.read_text().splitlines()
        assert native[-1] == "< QUIT", lane
        assert sum(line.startswith("< GEN ") for line in native) == len(fixture)
        terminals = [line for line in native if line.startswith("> DONE ")]
        assert len(terminals) == len(fixture), terminals
        if lane == "rewind":
            assert len(fixture) == 5
            assert [line for line in native if line.startswith("> RESUME ")] == ["> RESUME 4096"]
            assert native[native.index("> RESUME 4096") + 1] == "> PP 4300 4300 0 0"
            assert terminals[-1] == "> DONE 1 4300 0 0 length 0 0 4096"
        for i, line in enumerate(native):
            if line.startswith("> DONE ") and " cancel" in line:
                assert native[i - 1] == ("> T 1234" if line.startswith("> DONE 2 ") else "< STOP"), line
                assert native[i + 1].startswith("< GEN "), line


if __name__ == "__main__":
    if sys.argv[1] == "child":
        child(sys.argv[2])
    else:
        binary, model, out = map(Path, sys.argv[1:])
        replay(binary.resolve(), model.resolve(), out.resolve())
