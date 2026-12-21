#!/usr/bin/env python3
"""Bounded, offline runs of the pinned llama.cpp/CUDA control (#67). Never downloads anything.

Every attempt is one process in its own systemd scope and leaves <out>/<label>.json and <label>.log, also when it fails
or is refused before its process starts.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
import comparison_fixtures as fixtures  # noqa: E402

GIB = 1024 ** 3
# The limits approved for #67.
VRAM_CAP, MEMORY_CAP, AVAILABLE_FLOOR, ATTEMPT_SECONDS = 19 * GIB, 44 * GIB, 8 * GIB, 900
INTERVAL = .05


class Gpu:
    """Whole-device memory through NVML; an attempt never sees another GPU."""
    def __init__(self, uuid):
        self.nvml = ctypes.CDLL("libnvidia-ml.so.1")
        assert self.nvml.nvmlInit_v2() == 0
        self.handle = ctypes.c_void_p()
        assert self.nvml.nvmlDeviceGetHandleByUUID(uuid.encode(), ctypes.byref(self.handle)) == 0, "unknown GPU UUID"

    def used(self):
        memory = (ctypes.c_ulonglong * 3)()
        assert self.nvml.nvmlDeviceGetMemoryInfo(self.handle, ctypes.byref(memory)) == 0
        return memory[2]


def available():
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024


class Refused(RuntimeError):
    """The host was not ready for an attempt, so its process was not started."""


class Attempt:
    def __init__(self, args, label, command, env=None):
        self.args, self.label = args, label
        args.out.mkdir(parents=True, exist_ok=True)
        assert not (args.out / f"{label}.json").exists(), f"{label} exists; keep earlier attempts and choose a new label"
        self.log_path = args.out / f"{label}.log"
        self.record = {"label": label, "command": [str(c) for c in command], "outcome": "incomplete",
                       "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                       "limits": {"device_vram": VRAM_CAP, "cgroup_memory": MEMORY_CAP, "swap": 0,
                                  "available_floor": AVAILABLE_FLOOR, "seconds": ATTEMPT_SECONDS}}
        environment = {"HOME": os.environ["HOME"], "PATH": "/usr/bin:/bin", "LC_ALL": "C",
                       "CUDA_VISIBLE_DEVICES": args.gpu, **(env or {})}
        self.record["environment"] = {k: v for k, v in environment.items() if k != "HOME"}
        session = {k: os.environ[k] for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}
        unit = f"redrock-67-{os.getpid()}-{label}.scope"
        self.command = ["systemd-run", "--user", "--scope", "--quiet", f"--unit={unit}",
                        "-p", f"MemoryMax={MEMORY_CAP}", "-p", "MemorySwapMax=0", "-p", f"RuntimeMaxSec={ATTEMPT_SECONDS + 30}",
                        "env", "-i", *(f"{k}={v}" for k, v in environment.items()), *map(str, command)]
        self.unit, self.spawn_env = unit, {**session, "PATH": "/usr/bin:/bin", "HOME": os.environ["HOME"]}
        self.stopped, self.violation = threading.Event(), None
        self.peak = {"device_vram": 0, "cgroup_memory": 0, "process_rss": 0, "process_rss_anon": 0, "disk_read": 0}

    def __enter__(self):
        stage = "admission"
        try:
            self.gpu = Gpu(self.args.gpu)
            self.baseline_vram, self.low_available = self.gpu.used(), available()
            self.start_available = self.low_available
            self.record["host_load_at_start"] = os.getloadavg()[0]
            if self.start_available <= AVAILABLE_FLOOR + 4 * GIB:
                raise Refused(f"available system memory {self.start_available / GIB:.2f} GiB is not above the "
                              f"{(AVAILABLE_FLOOR + 4 * GIB) / GIB:.0f} GiB needed to start")
            stage = "start"
            self.start = time.monotonic()
            self.log = self.log_path.open("w")
            self.process = subprocess.Popen(self.command, stdout=self.log, stderr=subprocess.STDOUT, env=self.spawn_env,
                                            start_new_session=True)
        except Exception as error:
            self.not_started(stage, error)
            raise
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.thread.start()
        return self

    def not_started(self, stage, error):
        """__exit__ does not run when __enter__ fails, so the refusal or start failure is recorded here."""
        reason = f"{type(error).__name__}: {error}"
        self.record.update(outcome="refused" if isinstance(error, Refused) else "failed", failure_stage=stage, failure=reason,
                           process_started=False, host_load_at_end=os.getloadavg()[0],
                           peak_bytes={"device_vram_before": getattr(self, "baseline_vram", None),
                                       "available_at_start": getattr(self, "start_available", None)})
        if getattr(self, "log", None):
            self.log.close()
        self.log_path.write_text(f"not started ({stage}): {reason}\n")
        (self.args.out / f"{self.label}.json").write_text(json.dumps(self.record, indent=2) + "\n")
        print(self.label, self.record["outcome"], reason, flush=True)

    def watch(self):
        try:
            self.enforce()
        except Exception as error:  # Without readings the limits are not enforced, so the attempt must not go on.
            self.violation = f"monitoring failed: {type(error).__name__}: {error}"
            self.kill(signal.SIGKILL)

    def enforce(self):
        cgroup = None
        while not self.stopped.is_set():
            try:
                if cgroup is None:
                    path = Path(f"/proc/{self.process.pid}/cgroup").read_text().strip().split("::")[-1]
                    if self.unit in path:
                        cgroup = Path("/sys/fs/cgroup" + path)
                if cgroup:
                    self.peak["cgroup_memory"] = max(self.peak["cgroup_memory"], int((cgroup / "memory.peak").read_text()))
                    status = dict(line.split(":", 1) for line in Path(f"/proc/{self.process.pid}/status").read_text().splitlines())
                    for key, field in (("process_rss", "VmRSS"), ("process_rss_anon", "RssAnon")):
                        if field in status:
                            self.peak[key] = max(self.peak[key], int(status[field].split()[0]) * 1024)
                    io = dict(line.split(": ") for line in Path(f"/proc/{self.process.pid}/io").read_text().splitlines())
                    self.peak["disk_read"] = max(self.peak["disk_read"], int(io["read_bytes"]))
            except (FileNotFoundError, ProcessLookupError, PermissionError, OSError):
                pass
            self.peak["device_vram"] = max(self.peak["device_vram"], self.gpu.used())
            self.low_available = min(self.low_available, available())
            if self.peak["device_vram"] > VRAM_CAP:
                self.violation = f"device memory above the {VRAM_CAP / GIB:.0f} GiB limit"
            elif self.low_available < AVAILABLE_FLOOR:
                self.violation = f"available system memory below {AVAILABLE_FLOOR / GIB:.0f} GiB"
            elif time.monotonic() - self.start > ATTEMPT_SECONDS:
                self.violation = f"attempt exceeded {ATTEMPT_SECONDS} seconds"
            if self.violation:
                self.kill(signal.SIGKILL)
                return
            self.stopped.wait(INTERVAL)

    def kill(self, sig):
        try:
            os.killpg(self.process.pid, sig)
        except ProcessLookupError:
            pass

    def __exit__(self, kind, error, trace):
        exit_code = self.process.poll()
        if exit_code is None:
            self.kill(signal.SIGTERM)
            try:
                self.process.wait(30)
            except subprocess.TimeoutExpired:
                self.kill(signal.SIGKILL)
                self.process.wait(30)
        self.stopped.set()
        self.thread.join()
        self.log.close()
        self.record.update(
            host_load_at_end=os.getloadavg()[0], seconds=round(time.monotonic() - self.start, 3), exit_code_before_teardown=exit_code, violation=self.violation,
            peak_bytes={**self.peak, "device_vram_before": self.baseline_vram,
                        "available_at_start": self.start_available, "available_lowest": self.low_available},
            sampling={"interval_seconds": INTERVAL, "note": "Sampled peaks are lower bounds; device memory covers the whole card; "
                      "cgroup memory is the kernel's own peak and includes file cache charged to the attempt."})
        self.record["process_started"] = True
        if error is not None or self.violation:
            self.record["outcome"] = "failed"
            self.record["failure_stage"] = "run"
            self.record["failure"] = self.violation or f"{kind.__name__}: {error}"
        elif self.record["outcome"] == "incomplete":
            self.record["outcome"] = "passed"
        (self.args.out / f"{self.label}.json").write_text(json.dumps(self.record, indent=2) + "\n")
        print(self.label, self.record["outcome"], self.record.get("failure", ""), flush=True)
        return isinstance(error, (RuntimeError, AssertionError, OSError))

    def run_to_end(self):
        code = self.process.wait()
        if code != 0:
            raise RuntimeError(f"exit code {code}: {self.log_path.read_text(errors='replace')[-600:]}")


class Server(Attempt):
    """llama-server on loopback: one slot, drafting off, everything on the selected GPU except the n-gram table."""
    def __init__(self, args, label, ctx, extra=()):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        super().__init__(args, label, [
            args.bin / "llama-server", "--offline", "-m", args.model, "--host", "127.0.0.1", "--port", port, "--jinja",
            "--parallel", 1, "--ctx-size", ctx, "--gpu-layers", 99, "--fit", "off", "--cache-type-k", "f16",
            "--cache-type-v", "f16", "--spec-type", "none", "--metrics", "--slots", "--alias", "qwen4", "--cache-ram", 0, *extra])
        self.record["context"] = ctx

    def ready(self):
        while True:
            if self.process.poll() is not None or self.violation:
                raise RuntimeError(f"server stopped before it was ready: {self.log_path.read_text(errors='replace')[-600:]}")
            try:
                with urlopen(self.url + "/health", timeout=1) as response:
                    if json.load(response).get("status") == "ok":
                        break
            except OSError:
                time.sleep(.05)
        self.record["startup_seconds"] = round(time.monotonic() - self.start, 3)
        return self

    def post(self, path, body):
        with urlopen(Request(self.url + path, json.dumps(body).encode(), {"Content-Type": "application/json"}),
                     timeout=ATTEMPT_SECONDS) as response:
            return json.load(response)

    def render(self, body):
        """The prompt the chat endpoint would build, with its token IDs."""
        prompt = self.post("/apply-template", body)["prompt"]
        return prompt, self.post("/tokenize", {"content": prompt, "add_special": True, "parse_special": True})["tokens"]

    def chat(self, body):
        """One streamed request: the message, the engine's own timings and what the client saw."""
        body = {**body, "stream": True, "stream_options": {"include_usage": True}, "timings_per_token": False}
        start, first, last, usage, timings, finish = time.monotonic(), None, None, None, None, None
        message = {"role": "assistant", "content": ""}
        calls = {}
        try:
            response = urlopen(Request(self.url + "/v1/chat/completions", json.dumps(body).encode(),
                                       {"Content-Type": "application/json"}), timeout=ATTEMPT_SECONDS)
        except HTTPError as error:
            raise RuntimeError(f"HTTP {error.code}: {error.read().decode(errors='replace')}") from error
        with response:
            for line in response:
                if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                    continue
                event = json.loads(line[6:])
                if "error" in event:
                    raise RuntimeError(f"stream error: {event['error']}")
                usage, timings = event.get("usage") or usage, event.get("timings") or timings
                for choice in event.get("choices", []):
                    finish, delta = choice.get("finish_reason") or finish, choice.get("delta", {})
                    if any(delta.get(key) for key in ("content", "reasoning_content", "tool_calls")):
                        last = time.monotonic()
                        first = first or last
                    message["content"] += delta.get("content") or ""
                    if delta.get("reasoning_content"):
                        message["reasoning_content"] = message.get("reasoning_content", "") + delta["reasoning_content"]
                    for call in delta.get("tool_calls", []):
                        target = calls.setdefault(call["index"], {"id": "", "type": "function",
                                                                 "function": {"name": "", "arguments": ""}})
                        target["id"] += call.get("id") or ""
                        for key in ("name", "arguments"):
                            target["function"][key] += call.get("function", {}).get(key) or ""
        end = time.monotonic()
        if calls:
            message["tool_calls"] = [calls[i] for i in sorted(calls)]
        tokens = (usage or {}).get("completion_tokens", 0)
        http = {"first_token_seconds": first and round(first - start, 4), "total_seconds": round(end - start, 4),
                "decode_tokens_per_second": round((tokens - 1) / (last - first), 2) if first and last > first and tokens > 1 else None}
        return {"message": message, "finish_reason": finish, "usage": usage, "engine_timings": timings, "http_timings": http}

    def finish(self):
        """Counters of the whole process: no draft token may have been offered."""
        with urlopen(self.url + "/metrics", timeout=10) as response:
            lines = [line.split() for line in response.read().decode().splitlines() if line and not line.startswith("#")]
        self.record["server_metrics"] = {name: float(value) for name, value in lines}
        drafts = {name: value for name, value in self.record["server_metrics"].items() if "spec_decode" in name}
        if not drafts or any(drafts.values()):
            raise RuntimeError(f"drafting is not provably off: {drafts}")


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


def ids_digest(tokens):
    return digest(",".join(map(str, tokens)))


def evict(paths):
    """Drop only these files from the page cache, for a cold start without touching the rest of the host."""
    for path in paths:
        fd = os.open(path, os.O_RDONLY)
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        os.close(fd)


def shards(model):
    return [model, model.with_name(model.name.replace("00001-of", "00002-of"))]


def start(args):
    """Load, answer one short request and stop; with --cold, from storage."""
    if args.cold:
        evict(shards(args.model))
    with Server(args, args.label, args.ctx) as server:
        server.record["storage"] = "cold: both model files evicted from the page cache" if args.cold else "warm page cache, not controlled"
        server.ready()
        with urlopen(server.url + "/props", timeout=10) as response:
            props = json.load(response)
        server.record["chat_template_sha256"] = digest(props["chat_template"])
        server.record["answer"] = server.chat({"messages": [{"role": "user", "content": "Reply with exactly: ready"}],
                                               "reasoning_effort": "none", "temperature": 0, "max_tokens": 32})
        server.finish()


def generate(args):
    """256 generated tokens after a short prompt."""
    with Server(args, args.label, args.ctx) as server:
        server.ready()
        server.record["runs"] = [server.chat({
            "messages": [{"role": "user", "content": "Count from 1 to 1000, printing every integer in order."}],
            "reasoning_effort": "none", "temperature": 0, "max_tokens": 256, "cache_prompt": False}) for _ in range(3)]
        server.finish()


def tool(args):
    fixture = fixtures.load_tool_fixture()
    with Server(args, args.label, args.ctx) as server:
        server.ready()
        first = server.chat(fixture["request"])
        server.record["first"] = first
        calls = first["message"].get("tool_calls", [])
        expected = fixture["expected_tool_call"]
        if len(calls) != 1 or calls[0]["function"]["name"] != expected["name"] or \
                json.loads(calls[0]["function"]["arguments"]) != expected["arguments"]:
            raise RuntimeError(f"wrong tool call: {calls}")
        followup = {k: v for k, v in fixture["followup"].items() if k not in ("messages", "expected_content_substring")}
        second = server.post("/v1/chat/completions", {**followup, "tools": fixture["request"]["tools"], "messages": [
            *fixture["request"]["messages"], first["message"],
            {"role": "tool", "tool_call_id": calls[0]["id"], "content": fixture["tool_result_content"]},
            *fixture["followup"]["messages"]]})
        server.record["second"] = second
        if fixture["followup"]["expected_content_substring"] not in (second["choices"][0]["message"].get("content") or ""):
            raise RuntimeError("the continuation lost the tool result")
        server.finish()


def long_context(args):
    """The frozen retrieval fixture at one context size, graded without prompt cache, then timed with it."""
    fixture = fixtures.load_long_context_fixture()
    request = {k: v for k, v in fixture["request"].items() if k not in ("method", "stream", "cache_prompt")}
    if args.cold:
        evict(shards(args.model))
    with Server(args, args.label, args.ctx, ["--ubatch-size", args.ubatch]) as server:
        server.ready()

        def body(text):
            return {**request, "messages": [{"role": "user", "content": text}]}

        def tokens(count):
            # Skip tokenizing documents that cannot fit: every record takes more than 40 tokens (about 65 were measured).
            if count * 40 > args.ctx:
                return count * 40
            return max(len(server.render(body(text))[1]) for text in fixtures.rendered_prompts(fixture, count).values())

        count, longest = fixtures.fit_record_count(fixture, args.ctx, tokens)
        texts = fixtures.rendered_prompts(fixture, count)
        server.record.update(prefix_record_count=count, longest_prompt_tokens=longest, occupancy=longest / args.ctx,
                             fixture_fit_seconds=round(time.monotonic() - server.start - server.record["startup_seconds"], 1))
        wrong = []
        for cached in (False, True):
            results = server.record["with_prompt_cache" if cached else "without_prompt_cache"] = []
            for query in fixtures.probe_queries(fixture, count):
                prompt, ids = server.render(body(texts[query["name"]]))
                result = server.chat({**body(texts[query["name"]]), "cache_prompt": cached})
                result.update(name=query["name"], expected=query["answer"], prompt_sha256=digest(prompt),
                              prompt_ids_sha256=ids_digest(ids), prompt_tokens=len(ids),
                              correct=result["message"]["content"].strip() == query["answer"])
                results.append(result)
                if not result["correct"]:
                    wrong.append(f"{query['name']} ({'cached' if cached else 'uncached'}): {result['message']['content']!r}")
        # The graded answers are too short to time decoding at this occupancy.
        text = fixtures.document_text(fixture, count) + "\n\nIgnore the ledger. Count from 1 to 1000, printing every integer in order."
        server.record["decode_at_full_context"] = server.chat({**body(text), "max_tokens": 256, "cache_prompt": True})
        server.finish()
        if wrong:
            raise RuntimeError("wrong answers: " + "; ".join(wrong))


def diagnose(args):
    """Not graded: the fixture's last question (retrieve three seals, then add) at a chosen length, without and with reasoning."""
    fixture = fixtures.load_long_context_fixture()
    with Server(args, args.label, args.ctx) as server:
        server.ready()
        query = fixtures.probe_queries(fixture, args.records)[-1]
        text = fixtures.rendered_prompts(fixture, args.records)[query["name"]]
        server.record.update(diagnostic=True, prefix_record_count=args.records, expected=query["answer"], runs=[])
        for effort, limit in (("none", 64), ("low", 2048)):
            result = server.chat({"messages": [{"role": "user", "content": text}], "temperature": 0, "reasoning_effort": effort,
                                  "max_tokens": limit, "cache_prompt": True})
            result.update(reasoning_effort=effort, correct=result["message"]["content"].strip() == query["answer"])
            server.record["runs"].append(result)
        server.finish()


def bench(args):
    """Engine-only speed, without the HTTP server."""
    with Attempt(args, args.label, [args.bin / "llama-bench", "--offline", "-m", args.model, "-ngl", 99, "-p", "512,4096,16384", "-n", 128,
                                    "-ub", args.ubatch, "-r", 3, "-o", "json"]) as attempt:
        attempt.run_to_end()


def execute(args):
    """Any other command (the logits dump) under the same limits."""
    with Attempt(args, args.label, args.command, dict(pair.split("=", 1) for pair in args.env)) as attempt:
        attempt.run_to_end()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    for name, action in (("start", start), ("generate", generate), ("tool", tool), ("long", long_context), ("bench", bench),
                         ("diagnose", diagnose),
                         ("exec", execute)):
        command = commands.add_parser(name)
        command.set_defaults(action=action)
        command.add_argument("--gpu", required=True, help="GPU UUID (GPU-...) from nvidia-smi -L")
        command.add_argument("--bin", type=lambda p: Path(p).resolve(), required=True)
        command.add_argument("--model", type=lambda p: Path(p).absolute(), required=True)
        command.add_argument("--out", type=lambda p: Path(p).resolve(), required=True)
        command.add_argument("--label", required=True)
        command.add_argument("--ctx", type=int, default=8192)
        command.add_argument("--ubatch", type=int, default=512)
        command.add_argument("--cold", action="store_true")
        if name == "diagnose":
            command.add_argument("--records", type=int, required=True)
        if name == "exec":
            command.add_argument("--env", action="append", default=[])
            command.add_argument("command", nargs="+")
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
