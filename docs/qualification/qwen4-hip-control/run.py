#!/usr/bin/env python3
"""Bounded, offline runs of the pinned llama.cpp/HIP control on the R9700 (#31). Never downloads anything.

Every attempt is one process tree in its own systemd scope, with a read-only root and only the AMD device nodes. It
leaves <out>/<label>.json and <label>.log, also when it fails or is refused before its process starts. The exit status is
nonzero unless every attempt passed.
Adapted from the CUDA control's runner (#67).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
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
# The limits the owner approved for #31.
VRAM_CAP, MEMORY_CAP, AVAILABLE_FLOOR = 28 * GIB, 72 * GIB, 16 * GIB
ATTEMPT_SECONDS, CODING_SECONDS = 900, 5400
IDLE_VRAM = 2 * GIB  # more than this before the start means that something else is using the card
INTERVAL = .05
ISSUE, ALIAS = 31, "qwen4"  # hy4-hip-control/control.py replaces these and the limits above for #32


class Gpu:
    """Whole-device memory from the kernel driver, for the card with this ROCr UUID."""
    def __init__(self, uuid):
        found = [p.parent for p in Path("/sys/bus/pci/drivers/amdgpu").glob("0000:*/unique_id") if "GPU-" + p.read_text().strip() == uuid]
        assert len(found) == 1, "unknown GPU UUID"
        self.path = found[0]
        # ROCr finds no GPU at all unless it can open the render node of every AMD GPU in the kernel's list, also one that
        # ROCR_VISIBLE_DEVICES then hides. So the integrated GPU's node is exposed too; only the mask keeps it unused.
        minors = [line.split()[1] for node in Path("/sys/class/kfd/kfd/topology/nodes").glob("*/properties")
                  for line in node.read_text().splitlines() if line.startswith("drm_render_minor ")]
        self.nodes = ["/dev/kfd", *(f"/dev/dri/renderD{minor}" for minor in sorted(minors) if minor != "0")]

    def used(self, kind="vram"):
        return int((self.path / f"mem_info_{kind}_used").read_text())


def available():
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024


class Refused(RuntimeError):
    """The host was not ready for an attempt, so its process was not started."""


class Attempt:
    unsuccessful = []  # labels, for the exit status: __exit__ records an error instead of raising it
    streams = {}  # ../qwen4-r9700/run.py (#41) talks to its engine through pipes instead of only logging it

    def __init__(self, args, label, command, env=None, gpu=True, seconds=None):
        seconds = seconds or ATTEMPT_SECONDS
        self.args, self.label, self.seconds = args, label, seconds
        args.out.mkdir(parents=True, exist_ok=True)
        assert not (args.out / f"{label}.json").exists(), f"{label} exists; keep earlier attempts and choose a new label"
        self.log_path, self.gpu = args.out / f"{label}.log", Gpu(args.gpu)
        self.record = {"label": label, "command": [str(c) for c in command], "outcome": "incomplete",
                       "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kernel": os.uname().release,
                       "limits": {"device_vram": VRAM_CAP, "cgroup_memory": MEMORY_CAP, "swap": 0,
                                  "available_floor": AVAILABLE_FLOOR, "seconds": seconds}}
        environment = {"HOME": os.environ["HOME"], "PATH": "/usr/bin:/bin", "LC_ALL": "C",
                       "ROCR_VISIBLE_DEVICES": args.gpu, "HIP_VISIBLE_DEVICES": "0", **(env or {})}
        self.record["environment"] = {k: v for k, v in environment.items() if k != "HOME"}
        devices = self.gpu.nodes if gpu else []
        self.record["devices"] = devices
        self.unit = f"redrock-{ISSUE}-{os.getpid()}-{label}.scope"
        self.command = ["systemd-run", "--user", "--scope", "--quiet", f"--unit={self.unit}",
                        "-p", f"MemoryMax={MEMORY_CAP}", "-p", "MemorySwapMax=0", "-p", f"RuntimeMaxSec={seconds + 30}",
                        # HIP crashes while creating its first queue when it cannot write to /tmp.
                        "bwrap", "--die-with-parent", "--ro-bind", "/", "/", "--tmpfs", "/tmp", "--ro-bind", args.bin, args.bin,
                        "--bind", args.out, args.out, "--dev", "/dev",
                        *(part for device in devices for part in ("--dev-bind", device, device)),
                        "env", "-i", *(f"{k}={v}" for k, v in environment.items()), *command]
        self.command = list(map(str, self.command))
        self.stopped, self.violation, self.cgroup = threading.Event(), None, None
        self.peak = dict.fromkeys(("device_vram", "device_gtt", "cgroup_memory", "process_rss", "process_rss_anon", "disk_read"), 0)

    def __enter__(self):
        stage = "admission"
        try:
            self.baseline_vram, self.start_available = self.gpu.used(), available()
            self.low_available = self.start_available
            self.record["host_load_at_start"] = os.getloadavg()[0]
            if self.start_available <= AVAILABLE_FLOOR + 4 * GIB:
                raise Refused(f"only {self.start_available / GIB:.2f} GiB of system memory available")
            if self.baseline_vram > IDLE_VRAM:
                raise Refused(f"{self.baseline_vram / GIB:.2f} GiB of device memory already in use")
            stage, self.start = "start", time.monotonic()
            self.log = self.log_path.open("w")
            self.process = subprocess.Popen(self.command, **{"stdout": self.log, "stderr": self.log, **self.streams}, start_new_session=True)
        except Exception as error:  # __exit__ does not run when __enter__ fails
            reason = f"{type(error).__name__}: {error}"
            self.record.update(outcome="refused" if isinstance(error, Refused) else "failed", failure_stage=stage,
                               failure=reason, process_started=False)
            self.log_path.write_text(f"not started ({stage}): {reason}\n")
            self.save()
            raise
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.thread.start()
        return self

    def save(self):
        if self.record["outcome"] != "passed":
            self.unsuccessful.append(self.label)
        (self.args.out / f"{self.label}.json").write_text(json.dumps(self.record, indent=2) + "\n")
        print(self.label, self.record["outcome"], self.record.get("failure", "")[:600], flush=True)

    def watch(self):
        try:
            self.enforce()
        except Exception as error:  # Without readings the limits are not enforced, so the attempt must not go on.
            self.violation = f"monitoring failed: {type(error).__name__}: {error}"
            self.kill(signal.SIGKILL)

    def processes(self):
        """Memory and reads summed over the attempt's processes; one that has just ended is skipped."""
        total = dict.fromkeys(("process_rss", "process_rss_anon", "disk_read"), 0)
        for pid in (self.cgroup / "cgroup.procs").read_text().split():
            try:
                fields = dict(line.split(":", 1) for name in ("status", "io") for line in Path(f"/proc/{pid}/{name}").read_text().splitlines())
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
            for key, field, unit in (("process_rss", "VmRSS", 1024), ("process_rss_anon", "RssAnon", 1024), ("disk_read", "read_bytes", 1)):
                total[key] += int(fields.get(field, "0").split()[0]) * unit
        return {**total, "cgroup_memory": int((self.cgroup / "memory.peak").read_text())}

    def enforce(self):
        while not self.stopped.is_set():
            try:
                if self.cgroup is None:
                    path = Path(f"/proc/{self.process.pid}/cgroup").read_text().strip().split("::")[-1]
                    if self.unit in path:
                        self.cgroup = Path("/sys/fs/cgroup" + path)
                if self.cgroup:
                    for key, value in self.processes().items():
                        self.peak[key] = max(self.peak[key], value)
            except (FileNotFoundError, ProcessLookupError, PermissionError, OSError):
                pass  # the attempt has ended
            for kind in ("vram", "gtt"):
                self.peak[f"device_{kind}"] = max(self.peak[f"device_{kind}"], self.gpu.used(kind))
            self.low_available = min(self.low_available, available())
            if self.peak["device_vram"] > VRAM_CAP:
                self.violation = f"device memory above the {VRAM_CAP / GIB:.0f} GiB limit"
            elif self.low_available < AVAILABLE_FLOOR:
                self.violation = f"available system memory below {AVAILABLE_FLOOR / GIB:.0f} GiB"
            elif time.monotonic() - self.start > self.seconds:
                self.violation = f"attempt exceeded {self.seconds} seconds"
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
        deadline = time.monotonic() + 30
        while self.gpu.used() > self.baseline_vram + GIB // 4 and time.monotonic() < deadline:
            time.sleep(.1)  # the driver returns the memory a moment after the process has gone
        self.stopped.set()
        self.thread.join()
        self.log.close()
        self.record.update(
            host_load_at_end=os.getloadavg()[0], seconds=round(time.monotonic() - self.start, 3), process_started=True,
            exit_code_before_teardown=exit_code, violation=self.violation,
            peak_bytes={**self.peak, "device_vram_before": self.baseline_vram, "device_vram_after": self.gpu.used(),
                        "available_at_start": self.start_available, "available_lowest": self.low_available},
            sampling={"interval_seconds": INTERVAL, "note": "Sampled peaks are lower bounds; device memory covers the whole card, "
                      "desktop included; cgroup memory is the kernel's own peak and includes file cache charged to the attempt."})
        if error is not None or self.violation:
            self.record.update(outcome="failed", failure_stage="run", failure=self.violation or f"{kind.__name__}: {error}")
        elif self.record["outcome"] == "incomplete":
            self.record["outcome"] = "passed"
        self.save()
        return isinstance(error, (RuntimeError, AssertionError, OSError, subprocess.SubprocessError))

    def run_to_end(self):
        code = self.process.wait()
        if code != 0:
            raise RuntimeError(f"exit code {code}: {self.log_path.read_text(errors='replace')[-600:]}")


class Server(Attempt):
    """llama-server on loopback: one slot, drafting off, everything on the selected GPU except the n-gram table."""
    def __init__(self, args, label, ctx, extra=(), **options):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        super().__init__(args, label, [
            args.bin / "llama-server", "--offline", "-m", args.model, "--host", "127.0.0.1", "--port", self.port, "--jinja",
            "--parallel", 1, "--ctx-size", ctx, "--ubatch-size", args.ubatch, "--gpu-layers", 99, "--fit", "off", "--cache-type-k", "f16",
            "--cache-type-v", "f16", "--spec-type", "none", "--metrics", "--slots", "--alias", ALIAS, "--cache-ram", 0, *extra], **options)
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
        self.record["device_vram_ready"] = self.gpu.used()
        return self

    def post(self, path, body):
        with urlopen(Request(self.url + path, json.dumps(body).encode(), {"Content-Type": "application/json"}),
                     timeout=self.seconds) as response:
            return json.load(response)

    def render(self, body):
        """The prompt the chat endpoint would build, with its token IDs."""
        prompt = self.post("/apply-template", body)["prompt"]
        return prompt, self.post("/tokenize", {"content": prompt, "add_special": True, "parse_special": True})["tokens"]

    def chat(self, body, cancel_after=None, on_line=None):
        """One streamed request: the message, the engine's own timings and what the client saw."""
        body = {**body, "stream": True, "stream_options": {"include_usage": True}}
        start, first, last, usage, timings, finish, pieces = time.monotonic(), None, None, None, None, None, 0
        message, calls = {"role": "assistant", "content": ""}, {}
        try:
            response = urlopen(Request(self.url + "/v1/chat/completions", json.dumps(body).encode(),
                                       {"Content-Type": "application/json"}), timeout=self.seconds)
        except HTTPError as error:
            raise RuntimeError(f"HTTP {error.code}: {error.read().decode(errors='replace')}") from error
        with response:
            for line in response:
                if on_line is not None:
                    on_line(line)
                if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                    continue
                event = json.loads(line[6:])
                if "error" in event:
                    raise RuntimeError(f"stream error: {event['error']}")
                usage, timings = event.get("usage") or usage, event.get("timings") or timings
                for choice in event.get("choices", []):
                    finish, delta = choice.get("finish_reason") or finish, choice.get("delta", {})
                    if any(delta.get(key) for key in ("content", "reasoning_content", "tool_calls")):
                        last, pieces = time.monotonic(), pieces + 1
                        first = first or last
                    message["content"] += delta.get("content") or ""
                    if delta.get("reasoning_content"):
                        message["reasoning_content"] = message.get("reasoning_content", "") + delta["reasoning_content"]
                    for call in delta.get("tool_calls", []):
                        target = calls.setdefault(call["index"], {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                        target["id"] += call.get("id") or ""
                        for key in ("name", "arguments"):
                            target["function"][key] += call.get("function", {}).get(key) or ""
                if cancel_after and pieces >= cancel_after:
                    break  # leaving the block closes the connection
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


def start(args):
    """Load, answer one short request and stop; with --cold, from storage."""
    if args.cold:  # Drop only these files from the page cache, for a cold start without touching the rest of the host.
        for path in (args.model, args.model.with_name(args.model.name.replace("00001-of", "00002-of"))):
            fd = os.open(path, os.O_RDONLY)
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            os.close(fd)
    with Server(args, args.label, args.ctx) as server:
        server.record["storage"] = "cold: both model files evicted from the page cache" if args.cold else "warm page cache, not controlled"
        server.ready()
        with urlopen(server.url + "/props", timeout=10) as response:
            props = json.load(response)
        server.record["chat_template_sha256"] = digest(props["chat_template"])
        server.record["build_info"] = props.get("build_info")
        server.record["answer"] = server.chat({"messages": [{"role": "user", "content": "Reply with exactly: ready"}],
                                               "reasoning_effort": "none", "temperature": 0, "max_tokens": 32})
        server.finish()


COUNT = "Count from 1 to 1000, printing every integer in order."


def generate(args):
    """256 generated tokens after a short prompt, three times."""
    with Server(args, args.label, args.ctx) as server:
        server.ready()
        server.record["runs"] = [server.chat({"messages": [{"role": "user", "content": COUNT}], "reasoning_effort": "none",
                                              "temperature": 0, "max_tokens": 256, "cache_prompt": False}) for _ in range(3)]
        server.finish()


def tool(args):
    """The frozen tool call and continuation, then a cancelled request followed by a clean one."""
    fixture = fixtures.load_tool_fixture()
    with Server(args, args.label, args.ctx) as server:
        server.ready()
        first = server.record["first"] = server.chat(fixture["request"])
        calls, expected = first["message"].get("tool_calls", []), fixture["expected_tool_call"]
        if len(calls) != 1 or calls[0]["function"]["name"] != expected["name"] or \
                json.loads(calls[0]["function"]["arguments"]) != expected["arguments"]:
            raise RuntimeError(f"wrong tool call: {calls}")
        followup = {k: v for k, v in fixture["followup"].items() if k not in ("messages", "expected_content_substring")}
        second = server.record["second"] = server.post("/v1/chat/completions", {
            **followup, "tools": fixture["request"]["tools"], "messages": [
                *fixture["request"]["messages"], first["message"],
                {"role": "tool", "tool_call_id": calls[0]["id"], "content": fixture["tool_result_content"]},
                *fixture["followup"]["messages"]]})
        if fixture["followup"]["expected_content_substring"] not in (second["choices"][0]["message"].get("content") or ""):
            raise RuntimeError("the continuation lost the tool result")
        ask = {"reasoning_effort": "none", "temperature": 0}
        cancelled = server.record["cancelled"] = server.chat({**ask, "messages": [{"role": "user", "content": COUNT}], "max_tokens": 4096}, 20)
        after = server.record["after_cancel"] = server.chat({**ask, "messages": [{"role": "user", "content": "Reply with exactly: ready"}], "max_tokens": 32})
        if cancelled["finish_reason"] or after["message"]["content"].strip() != "ready":
            raise RuntimeError(f"no clean answer after a cancelled request: {after['message']['content']!r}")
        server.finish()


SCORED = ("tool", "recovery", "retrieval-10", "retrieval-50", "retrieval-90", "retrieval-use")


def scored(args):
    """Protocol version 2: the tool, recovery and long-context tests as models are used, reasoning on, once per seed."""
    rules = fixtures.load_manifest()["report_card"]
    fixture, ledger = fixtures.load_tool_fixture(), fixtures.load_long_context_fixture()
    settings = {**rules["sampling"], "cache_prompt": True}
    names = [name for name in SCORED if not args.only or name in args.only]
    with Server(args, args.label, args.ctx) as server:
        results = server.record["scored"] = []
        server.ready()

        def ask(seed, text, test, cancel_after=None):
            return server.chat({**settings, "seed": seed, "max_tokens": rules["max_tokens"][test], "messages": [{"role": "user", "content": text}]}, cancel_after)

        def attempt(test, seed, action):
            entry = {"test": test, "context": args.ctx, "seed": seed, "passed": False}
            results.append(entry)  # before the request, so that a test that never ends counts as failed
            action(entry, seed)

        def tool_call(entry, seed):
            request = {**settings, "seed": seed, "max_tokens": rules["max_tokens"]["tool"], "tools": fixture["request"]["tools"]}
            first = entry["first"] = server.chat({**request, "messages": fixture["request"]["messages"]})
            calls, expected = first["message"].get("tool_calls", []), fixture["expected_tool_call"]
            try:
                right = len(calls) == 1 and calls[0]["function"]["name"] == expected["name"] and \
                    json.loads(calls[0]["function"]["arguments"]) == expected["arguments"]
            except ValueError:
                right = False
            if right:
                second = entry["second"] = server.chat({**request, "messages": [
                    *fixture["request"]["messages"], first["message"],
                    {"role": "tool", "tool_call_id": calls[0]["id"], "content": fixture["tool_result_content"]}, *fixture["followup"]["messages"]]})
                entry["passed"] = fixture["followup"]["expected_content_substring"] in second["message"]["content"]

        def recovery(entry, seed):
            cancelled = entry["cancelled"] = ask(seed, COUNT, "recovery", 20)
            after = entry["after_cancel"] = ask(seed, "Reply with exactly: ready", "recovery")
            entry["passed"] = not cancelled["finish_reason"] and after["message"]["content"].strip() == "ready"

        for test, action in (("tool", tool_call), ("recovery", recovery)):
            for seed in args.seeds if test in names else ():
                attempt(test, seed, action)

        def tokens(count):
            if count * 40 > args.ctx:  # as in long_context()
                return count * 40
            return max(len(server.render({**settings, "messages": [{"role": "user", "content": text}]})[1])
                       for text in fixtures.rendered_prompts(ledger, count).values())

        if any(name.startswith("retrieval") for name in names):
            count, longest = fixtures.fit_record_count(ledger, args.ctx, tokens, rules["long_context_output_reserve_tokens"])
            server.record.update(prefix_record_count=count, longest_prompt_tokens=longest, occupancy=longest / args.ctx)
            texts = fixtures.rendered_prompts(ledger, count)
            for query in fixtures.probe_queries(ledger, count):
                def question(entry, seed):
                    entry["expected"] = query["answer"]
                    result = ask(seed, texts[query["name"]], query["name"])
                    entry.update(result, passed=result["message"]["content"].strip() == query["answer"])
                for seed in args.seeds if query["name"] in names else ():
                    attempt(query["name"], seed, question)
        server.finish()


def long_context(args, frozen=None):
    """The frozen retrieval fixture at one context size, graded without prompt cache, then timed with it."""
    fixture = fixtures.load_long_context_fixture()
    request = {k: v for k, v in fixture["request"].items() if k not in ("method", "stream", "cache_prompt")}
    with Server(args, args.label, args.ctx) as server:
        server.ready()

        def body(text):
            return {**request, "messages": [{"role": "user", "content": text}]}

        def tokens(count):
            # Skip tokenizing documents that cannot fit: every record takes more than 40 tokens (about 65 were measured).
            if count * 40 > args.ctx:
                return count * 40
            return max(len(server.render(body(text))[1]) for text in fixtures.rendered_prompts(fixture, count).values())

        if frozen is None:
            count, longest = fixtures.fit_record_count(fixture, args.ctx, tokens)
        else:
            count, longest = frozen["prefix_record_count"], frozen["longest_prompt_tokens"]
        texts = fixtures.rendered_prompts(fixture, count)
        server.record.update(prefix_record_count=count, longest_prompt_tokens=longest, occupancy=longest / args.ctx,
                             fixture_fit_seconds=round(time.monotonic() - server.start - server.record["startup_seconds"], 1))
        wrong = []
        for cached in (False, True):
            if cached and args.graded_only:
                continue
            results = server.record["with_prompt_cache" if cached else "without_prompt_cache"] = []
            for query in fixtures.probe_queries(fixture, count):
                if args.only and query["name"] not in args.only:
                    continue
                if args.replay and not cached and results:
                    break
                prompt, ids = server.render(body(texts[query["name"]]))
                identity = {"prompt_sha256": digest(prompt), "prompt_ids_sha256": digest(",".join(map(str, ids))), "prompt_tokens": len(ids)}
                if frozen is not None and any(identity[key] != frozen["requests"][query["name"]][key] for key in identity):
                    raise RuntimeError("long timing prompt differs from freeze")
                result = server.chat({**body(texts[query["name"]]), "cache_prompt": cached})
                result.update(name=query["name"], expected=query["answer"], **identity,
                              correct=result["message"]["content"].strip() == query["answer"])
                results.append(result)
                if not result["correct"]:
                    wrong.append(f"{query['name']} ({'cached' if cached else 'uncached'}): {result['message']['content']!r}")
        if not args.graded_only:  # The graded answers are too short to time decoding at this occupancy.
            text = fixtures.document_text(fixture, count) + "\n\nIgnore the ledger. " + COUNT
            server.record["decode_at_full_context"] = server.chat({**body(text), "max_tokens": 256, "cache_prompt": True})
        server.finish()
        if wrong:
            raise RuntimeError("wrong answers: " + "; ".join(wrong))


def coding(args, run_harness=subprocess.run):
    """One frozen coding task through the unchanged acceptance harness, which runs its agent in a rootless Podman container."""
    workload = fixtures.load_manifest()["workload"]
    if args.task in workload["hard_tasks"] and args.seed is None:
        raise SystemExit(f"{args.task} needs --seed: its limits belong to protocol version 2")
    work = args.out / "coding" / args.label
    work.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "tools/acceptance", work)
    for name, expected in {**workload["runner_files"], **{**workload["coding_tasks"], **workload["hard_tasks"]}[args.task]["files"]}.items():
        assert fixtures.sha256_file(work / Path(name).relative_to("tools/acceptance")) == expected, f"{name} is not the frozen file"
    settings, result, limit = {}, None, workload["hard_seconds"] if args.task in workload["hard_tasks"] else CODING_SECONDS
    if args.seed is not None:  # protocol version 2; without a seed, the run is the one of version 1
        settings = {"SEED": str(args.seed), "CTX": str(args.ctx), "REPOSITORY": str(ROOT)}
        if args.task in workload["hard_tasks"]:
            settings.update(MAX_TOKENS=str(workload["hard_reply_tokens"]), TOKEN_BUDGET=str(workload["hard_token_budget"]))
        result = {"test": args.task, "context": args.ctx, "seed": args.seed, "passed": False}
    with Server(args, args.label, args.ctx, seconds=limit) as server:
        server.record.update(task=args.task, grading_image=args.image)
        if result:
            server.record["scored"] = [result]
        server.ready()
        (work / "models.tsv").write_text(f"{ALIAS}\t{server.port}\n")
        containers = work / "containers.log"
        environment = {**{k: os.environ[k] for k in ("HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")},
                       "GRADING_IMAGE": args.image, "GRADING_LOG": str(containers),
                       "PATH": f"{Path(__file__).resolve().parent / 'docker-shim'}:/usr/bin:/bin", "TMUX_TMPDIR": str(work),
                       "THINKING": "high", "TIMEOUT_S": str(limit - (3600 if args.task in workload["hard_tasks"] else 120)), **settings}
        try:
            harness = run_harness([work / "run-task.sh", ALIAS, args.task], env=environment, capture_output=True, text=True, timeout=limit)
        finally:
            subprocess.run(["tmux", "kill-server"], env=environment, capture_output=True)
            server.record["containers"] = containers.read_text().splitlines() if containers.exists() else []
        server.record["harness_output"] = (harness.stdout + harness.stderr)[-2000:]
        run, = (work / "runs").iterdir()
        meta = server.record["harness"] = json.loads((run / "meta.json").read_text())
        server.record["harness_run"] = str(run.relative_to(args.out))
        server.finish()
        if not meta["finished"]:
            raise RuntimeError(f"the agent did not finish: exit {meta['pi_exit']}, last reply {meta['last_stop']}, errors {meta['errors'][-1:]}")
        if result and "checks" in meta["judge"]:  # the larger tasks, where some of the checks may hold
            result["holds"] = [meta["judge"]["checks"] - len(meta["judge"]["failed"]), meta["judge"]["checks"]]
        own = meta["judge"].get("own_tests", "1 passed")
        if harness.returncode or not meta["judge"].get("pass") or " passed" not in own or "failed" in own or "error" in own:
            raise RuntimeError(f"task not passed: {meta['judge']}")
        if result:
            result["passed"] = True


def bench(args, extra=()):
    """Engine-only speed, without the HTTP server."""
    with Attempt(args, args.label, [args.bin / "llama-bench", "--offline", "-m", args.model, "-ngl", 99, "-p", "512,4096,16384", "-n", 128,
                                    "-ub", args.ubatch, "-r", 3, "-o", "json", *extra]) as attempt:
        attempt.run_to_end()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    for name, action in (("start", start), ("generate", generate), ("tool", tool), ("long", long_context), ("scored", scored), ("coding", coding), ("bench", bench)):
        command = commands.add_parser(name, help=action.__doc__)
        command.set_defaults(action=action)
        add_common(command)
        command.add_argument("--label", required=True)
        command.add_argument("--ctx", type=int, default=8192)
        if name == "start":
            command.add_argument("--cold", action="store_true")
        if name == "long":
            command.add_argument("--only", nargs="*", help="run only these questions, for sizes that do not fit one attempt's time")
            timing = command.add_mutually_exclusive_group()
            timing.add_argument("--graded-only", action="store_true", help="leave out the prompt-reuse and decode timings")
            timing.add_argument("--replay", action="store_true", help="ask only the first question without prompt cache, then all of them in order "
                                "with it, for sizes where four fresh prompts do not fit one attempt's time")
        if name == "scored":
            command.add_argument("--only", nargs="*", choices=SCORED, help="run only these tests")
            command.add_argument("--seeds", nargs="*", type=int, default=fixtures.load_manifest()["report_card"]["seeds"])
        if name == "coding":
            command.add_argument("--task", choices=(*fixtures.load_manifest()["workload"]["coding_tasks"], *fixtures.load_manifest()["workload"]["hard_tasks"]), required=True)
            command.add_argument("--seed", type=int, help="a run for the report card, told its real context size")
            command.add_argument("--image", required=True, help="the frozen grading image ID")
    args = parser.parse_args()
    args.action(args)
    sys.exit(1 if Attempt.unsuccessful else 0)


def add_common(command):
    command.add_argument("--gpu", required=True, help="ROCr UUID (GPU-...)")
    command.add_argument("--bin", type=lambda p: Path(p).resolve(), required=True)
    command.add_argument("--model", type=lambda p: Path(p).absolute(), required=True)
    command.add_argument("--out", type=lambda p: Path(p).resolve(), required=True)
    command.add_argument("--ubatch", type=int, default=512)


if __name__ == "__main__":
    main()
