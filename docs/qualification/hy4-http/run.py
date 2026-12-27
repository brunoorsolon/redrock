#!/usr/bin/env python3
"""Run Hy4 through Redrock's real HTTP adapter, reusing the #43 proof workflow."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import time

QUAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(QUAL / "qwen4-hip-control"))
import run  # noqa: E402

add_common = run.add_common
spec = importlib.util.spec_from_file_location("qwen4_http", QUAL / "qwen4-http/run.py")
http = importlib.util.module_from_spec(spec)
spec.loader.exec_module(http)
require = http.require
run.ISSUE, run.ALIAS, run.ATTEMPT_SECONDS = 42, "hy4", 3540
# Trip at 24 GiB whole-device, leaving 1 GiB for allocation/sampling latency below the candidate cap.
run.VRAM_CAP = 24 * run.GIB
run.IDLE_VRAM = 128 * 1024**2
run.CODING_SECONDS = 5340
CHUNK = 4096
PLACEMENT = {
    "OMP_NUM_THREADS": "8", "HY4_CPU_THREADS": "8", "HY4_CPU_EXPERTS": "1",
    "HY4_RAM_BUDGET_GB": "52", "HY4_KV_HOST": "0",
    "HY4_KV_NO_GROW": "1", "HY4_ENGRAM_ODIRECT": "1",
}
RETRIEVAL = tuple(test for test in run.SCORED if test.startswith("retrieval-"))


class Server(http.Server):
    def __init__(self, args, label, ctx, extra=(), **options):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.fixture = args.mode == "fit"
        self.engram = args.model.with_name("Hy4-Flash-Engram-Q8.strata")
        self.gtt_baseline = None
        self.samples = None
        self.requests = 0
        self.slice = None
        self.slice_started = False
        cache = int(not (self.fixture or args.mode in ("cold", "retrieval") or args.no_reuse or args.graded_only))
        engine = args.fit_engine if self.fixture else args.bin / "strata-hy4"
        run.Attempt.__init__(self, args, label, [
            args.bin / "unbiased-strata", "--engine", engine, "-m", args.model,
            "--host", "127.0.0.1", "--port", self.port, "--alias", run.ALIAS, "--jinja", "--min-p", "0", "--repeat-penalty", "1",
            "--", "--engram", self.engram, "--ctx", ctx, "--chunk", CHUNK,
            "--draft", "off", "--session-reuse", cache,
        ], env={**PLACEMENT, "HY4_EXPERT_VRAM_GB": str(args.expert_vram), "LD_LIBRARY_PATH": str(args.rocr)},
            gpu=not self.fixture, **options)
        self.peak.update(swap=0, host_model_proxy=0)
        self.record.update(context=ctx, session_reuse=bool(cache), fixture_only=self.fixture,
                           runner_sha256=run.digest(Path(__file__).read_bytes()), shared_runner_sha256=run.digest(Path(run.__file__).read_bytes()))
        self.record["limits"].update(candidate_authorized=25 * run.GIB, device_authorized=28 * run.GIB, host_model_tiers=60 * run.GIB,
                                     available_start_floor=75 * run.GIB, deadline=args.deadline)
        if args.expected_seconds:
            self.record["deadline_admission_estimate_seconds"] = args.expected_seconds
        if args.mode == "coding":
            self.slice = self.unit.removesuffix(".scope").replace("-", "") + ".slice"
            self.command.insert(4, f"--slice={self.slice}")

    def __enter__(self):
        try:
            pin = Path(__file__).with_name("identity.json").read_bytes()
            self.identity = json.loads(pin)
            self.record["identity_sha256"] = run.digest(pin)
            require(file_digest(self.args.bin / "unbiased-strata") == self.identity["adapter"]["sha256"], "adapter binary differs from freeze")
            self.inputs = {str(path): verify_pack(path, self.identity) for path in (self.args.model, self.engram)}
            self.record["verified_inputs"] = list(self.inputs.values())
            if not self.fixture:
                require(int(time.time()) + (self.args.expected_seconds or self.seconds) + 60 < self.args.deadline,
                        "insufficient time before mission deadline")
                require(file_digest(self.args.bin / "strata-hy4") == self.identity["engine"]["sha256"], "engine binary differs from freeze")
                rocr = self.args.rocr / "libhsa-runtime64.so.1"
                repaired = next(value for path, value in self.identity["libraries"].items() if Path(path).name.startswith("libhsa-runtime64.so"))
                require(file_digest(rocr) == repaired, "selected ROCr differs from freeze")
                self.check_scratch()
                require(run.available() >= 75 * run.GIB, "below 75 GiB start headroom")
                require(int((self.gpu.path / "gpu_busy_percent").read_text()) == 0, "R9700 is busy")
                self.gtt_baseline = self.gpu.used("gtt")
                if self.args.mode == "cold":
                    for path in (self.args.model, self.engram):
                        with path.open("rb") as file:
                            os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
                    self.record["storage"] = "targeted POSIX_FADV_DONTNEED on both inputs; no global page-cache drop"
                else:
                    self.record["storage"] = "uncontrolled OS cache; native Engram direct I/O"
        except (OSError, RuntimeError) as error:
            self.record.update(outcome="refused", failure_stage="admission", failure=str(error), process_started=False)
            self.log_path.write_text(f"not started: {error}\n")
            self.save()
            raise
        if self.slice:
            try:
                subprocess.run(["busctl", "--user", "call", "org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                "org.freedesktop.systemd1.Manager", "StartTransientUnit", "ssa(sv)a(sa(sv))",
                                self.slice, "fail", "2", "MemoryMax", "t", str(run.MEMORY_CAP), "MemorySwapMax", "t", "0", "0"],
                               check=True, stdout=subprocess.DEVNULL, timeout=5)
                self.slice_started = True
                self.record["coding_slice"] = self.slice
                self.args.slice, self.args.port = self.slice, self.port
                return super().__enter__()
            except BaseException as error:
                if not (self.args.out / f"{self.label}.json").exists():
                    self.record.update(outcome="failed", failure_stage="isolation", failure=f"coding slice: {error}")
                    self.log_path.touch()
                    self.save()
                raise
        return super().__enter__()

    def stop_slice(self):
        if self.slice_started:
            subprocess.run(["systemctl", "--user", "stop", self.slice], capture_output=True, timeout=15, check=True)

    def kill(self, sig):
        super().kill(sig)
        subprocess.run(["systemctl", "--user", "stop", "--no-block", self.slice or self.unit], capture_output=True, timeout=5)

    def processes(self):
        data = super().processes()
        group = self.cgroup.parent if self.slice else self.cgroup
        if self.slice:
            require(group.name == self.slice, "coding processes lack their shared resource slice")
            data["cgroup_memory"] = int((group / "memory.peak").read_text())
        require(int((group / "memory.max").read_text()) == run.MEMORY_CAP, "cgroup memory cap missing")
        require(int((group / "memory.swap.max").read_text()) == 0, "cgroup swap not disabled")
        data["swap"] = int((group / "memory.swap.current").read_text())
        if not self.fixture:
            data["host_model_proxy"] = data["process_rss"] + max(0, self.gpu.used("gtt") - self.gtt_baseline)
        self.samples = data
        return data

    def ready(self):
        super().ready()
        require(self.cgroup is not None and self.samples is not None, "no live scope telemetry")
        props = json.load(run.urlopen(self.url + "/props", timeout=10))
        require(props["engine"] == "strata-hy4" and props["total_slots"] == 1 and not any(props["modalities"].values()),
                "adapter is not the selected one-slot Hy4 text server")
        self.record["chat_template_sha256"] = run.digest(props["chat_template"])
        require(self.record["chat_template_sha256"] == self.identity["tokenizer_template"]["adapter_chat_template_sha256"], "effective chat template differs from freeze")
        self.record["build_info"] = props["build_info"]
        if not self.fixture:
            self.inspect_runtime()
        return self

    def inspect_runtime(self):
        found = {}
        for pid in (self.cgroup / "cgroup.procs").read_text().split():
            process = Path("/proc") / pid
            name = (process / "comm").read_text().strip()
            if name not in ("unbiased-strata", "strata-hy4"):
                continue
            libraries = {}
            for line in (process / "maps").read_text().splitlines():
                fields = line.split(maxsplit=5)
                if len(fields) != 6 or not fields[5].startswith("/") or ".so" not in Path(fields[5]).name:
                    continue
                path = Path(fields[5])
                if str(path) not in libraries:
                    # Linux maps reports the superblock device; Btrfs stat reports a subvolume device.
                    mapped_path = process / "root" / path.relative_to("/")
                    require(mapped_path.stat().st_ino == int(fields[4]), f"mapped library changed on disk: {path}")
                    value = file_digest(mapped_path)
                    require(value == self.identity["libraries"].get(str(path)), f"unexpected mapped library {path}")
                    libraries[str(path)] = value
            require(libraries, f"no libraries observed for {name}")
            found[name] = libraries
            if name == "strata-hy4":
                opened = {}
                for fd in (process / "fd").iterdir():
                    try:
                        path = os.readlink(fd)
                        if path in self.inputs:
                            opened[path] = pack_stat(fd)
                    except FileNotFoundError:
                        continue
                self.record["engine_input_fds"] = opened
                require(all(matches_pack_stat(opened.get(path), pin) for path, pin in self.inputs.items()),
                        "native process did not open the acquisition-pinned pair")
                require(any(Path(path).name.startswith("libhsa-runtime64.so") for path in libraries), "repaired ROCr not mapped")
        require(found.keys() == {"unbiased-strata", "strata-hy4"}, "did not observe both real processes")
        self.record["mapped_libraries"] = found

    def chat(self, body, cancel_after=None):
        self.requests += 1
        raw = self.args.out / f"{self.label}.stream-{self.requests}.sse"
        with raw.open("xb", buffering=0) as stream:
            return super().chat({**body, "return_progress": True}, cancel_after, on_line=stream.write)

    def enforce(self):
        columns = ("device_vram", "device_gtt", "available", "cgroup_memory", "process_rss", "host_model_proxy", "disk_read", "swap")
        with (self.args.out / f"{self.label}.samples.tsv").open("x", buffering=1) as log:
            log.write("elapsed_s\t" + "\t".join(columns) + "\n")
            previous = 0.0
            while not self.stopped.is_set() and self.process.poll() is None:
                elapsed = time.monotonic() - self.start
                if self.cgroup is None:
                    try:
                        path = Path(f"/proc/{self.process.pid}/cgroup").read_text().strip().split("::")[-1]
                    except FileNotFoundError:
                        if self.process.poll() is not None:
                            break
                        raise
                    if self.unit in path:
                        self.cgroup = Path("/sys/fs/cgroup" + path)
                    else:
                        require(elapsed < 3, "attempt scope was not established")
                values = {"device_vram": self.gpu.used(), "device_gtt": self.gpu.used("gtt"), "available": run.available()}
                if self.cgroup:
                    try:
                        values.update(self.processes())
                    except FileNotFoundError:
                        if self.process.poll() is not None:
                            break
                        raise
                for key in self.peak.keys() & values.keys():
                    self.peak[key] = max(self.peak[key], values[key])
                self.low_available = min(self.low_available, values["available"])
                log.write(f"{elapsed:.3f}\t" + "\t".join(str(values.get(k, "")) for k in columns) + "\n")
                require(values["device_vram"] <= run.VRAM_CAP, "device memory above 24 GiB trip point")
                require(values["available"] >= run.AVAILABLE_FLOOR, "available system memory below 16 GiB")
                require(not values.get("swap"), "cgroup swap detected")
                require(values.get("host_model_proxy", 0) <= 60 * run.GIB, "host model-tier RSS+GTT bound exceeded")
                require(elapsed < self.seconds and time.time() < self.args.deadline - 45, "attempt deadline reached")
                if elapsed - previous >= 15:
                    self.check_scratch()
                    previous = elapsed
                self.stopped.wait(run.INTERVAL)

    def check_scratch(self):
        size = subprocess.check_output(["du", "-sB1", self.args.scratch], text=True, timeout=5).split()[0]
        require(int(size) <= 16 * run.GIB, "scratch near authorized 17 GiB ceiling")

    def save(self):
        if self.args.mode == "coding" and not getattr(self.args, "coding_harness_started", False) and "scored" in self.record:
            self.record["not_started_scored"] = self.record.pop("scored")
        peak = self.record.get("peak_bytes")
        if peak and peak["device_vram_after"] > self.baseline_vram + run.GIB // 4:
            self.record.update(outcome="failed", failure_stage="teardown", failure="VRAM did not return to baseline")
        try:
            self.stop_slice()
        except subprocess.SubprocessError as error:
            self.record.update(outcome="failed", failure_stage="teardown", failure=f"coding slice cleanup: {error}")
        super().save()


def pack_stat(path):
    info = path.stat()
    return {"bytes": info.st_size, "device": info.st_dev, "inode": info.st_ino, "mode": oct(stat.S_IMODE(info.st_mode)),
            "mtime_ns": info.st_mtime_ns, "ctime_ns": info.st_ctime_ns}


def matches_pack_stat(observed, pin):
    return observed is not None and observed["mode"] == "0o400" and all(observed[key] == pin[key] for key in observed)


def verify_pack(path, identity):
    match = next((entry for entry in identity["inputs"] if entry["path"] == str(path)), None)
    require(match is not None and not path.is_symlink() and matches_pack_stat(pack_stat(path), match),
            f"not the acquisition-verified file: {path}")
    return match


def file_digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def collect(args):
    records = []
    for path in sorted(args.out.glob("*.json")):
        record = json.loads(path.read_text())
        if record.get("fixture_only") and "startup_seconds" in record:
            record["fit_adapter_startup_seconds"] = record.pop("startup_seconds")
        attachments = [path.with_suffix(".log"), *args.out.glob(f"{path.stem}.stream-*.sse"), *args.out.glob(f"{path.stem}.samples.tsv"),
                       args.out / f"{path.stem}.bridge.log"]
        if "harness_run" in record:
            attachments.extend(args.out / record["harness_run"] / name for name in
                               ("pi.jsonl", "pi.log", "judge.json", "judge.err", "meta.json", "harness-notes.txt"))
        record["evidence_sha256"] = {str(p.relative_to(args.out)): file_digest(p) for p in attachments if p.is_file()}
        records.append(record)
    records.sort(key=lambda r: r["started"])
    args.dest.write_text(json.dumps(records, indent=1).replace(str(Path.home()), "~") + "\n")


def long_timing(args):
    frozen = json.loads(args.freeze.read_text())
    require(frozen["context"] == args.ctx and frozen["sampling"] == {"temperature": 0, "reasoning_effort": "none"},
            "long timing requires the same rung's greedy prompt freeze")
    run.long_context(args, frozen=frozen)


def settings():
    return {**run.fixtures.load_manifest()["report_card"]["sampling"], "min_p": 0, "repeat_penalty": 1}


def prompt_identity(server, body):
    prompt, ids = server.render(body)
    effort = body.get("reasoning_effort")
    suffix = "<think:opensource></think:opensource>" if effort == "none" else "<think:opensource>"
    require(prompt.endswith(suffix), f"template did not apply {effort}: {prompt[-160:]!r}")
    return {"prompt_sha256": run.digest(prompt), "prompt_ids_sha256": run.digest(",".join(map(str, ids))),
            "prompt_tokens": len(ids), "message_sha256": run.digest(json.dumps(body["messages"], ensure_ascii=False))}


def fit(args):
    fixture = run.fixtures.load_long_context_fixture()
    rules = run.fixtures.load_manifest()["report_card"]
    off = {"temperature": 0, "reasoning_effort": "none"}
    budget = fixture["input_builder"]["output_reserve_tokens"] if args.greedy else rules["long_context_output_reserve_tokens"]
    sampling = off if args.greedy else settings()
    with Server(args, args.label, args.ctx, seconds=120) as server:
        server.ready()

        def identify(text):
            return prompt_identity(server, {**sampling, "messages": [{"role": "user", "content": text}]})

        def tokens(count):
            if count * 40 > args.ctx:  # Every ledger record has more than 40 tokens, as in #43.
                return count * 40
            return max(identify(text)["prompt_tokens"] for text in run.fixtures.rendered_prompts(fixture, count).values())

        count, largest = run.fixtures.fit_record_count(fixture, args.ctx, tokens, budget)
        frozen = {"context": args.ctx, "output_reserve": budget, "sampling": sampling, "prefix_record_count": count,
                  "longest_prompt_tokens": largest, "occupancy": largest / args.ctx,
                  "requests": {name: identify(text) for name, text in run.fixtures.rendered_prompts(fixture, count).items()}}
        server.record["frozen"] = frozen
        args.freeze.open("x").write(json.dumps(frozen, indent=2) + "\n")


def retrieval(args):
    """Run one frozen request. One server per attempt so a failure cannot omit later questions."""
    fixture = run.fixtures.load_long_context_fixture()
    rules = run.fixtures.load_manifest()["report_card"]
    frozen = json.loads(args.freeze.read_text())
    count = frozen["prefix_record_count"]
    expected = next(query["answer"] for query in run.fixtures.probe_queries(fixture, count) if query["name"] == args.test)
    text = run.fixtures.rendered_prompts(fixture, count)[args.test]
    body = {**frozen["sampling"], "messages": [{"role": "user", "content": text}], "seed": args.seed,
            "max_tokens": rules["max_tokens"][args.test], "cache_prompt": False}
    with Server(args, args.label, args.ctx) as server:
        server.record.update(freeze_sha256=run.digest(args.freeze.read_bytes()), occupancy=frozen["occupancy"],
                             prefix_record_count=count, longest_prompt_tokens=frozen["longest_prompt_tokens"])
        server.ready()
        identity = prompt_identity(server, body)
        require(frozen["context"] == args.ctx and identity == frozen["requests"][args.test], "rendered prompt changed after freeze")
        entry = {"test": args.test, "context": args.ctx, "seed": args.seed, "expected": expected, "passed": False, **identity}
        server.record["scored"] = [entry]
        entry.update(server.chat(body))
        require(entry["usage"]["prompt_tokens"] == identity["prompt_tokens"], "request token count differs from the frozen prompt")
        require(entry["engine_timings"]["cache_n"] == 0, "fresh retrieval unexpectedly reused a prefix")
        entry["passed"] = entry["message"]["content"].strip() == expected
        server.finish()
        require(entry["passed"], f"wrong answer: {entry['message']['content'][:300]!r}")


def coding(args):
    def harness(command, *, env, **options):
        path = args.out / f".{args.label}.sock"
        scope = ["systemd-run", "--user", "--scope", "--quiet", f"--slice={args.slice}"]
        # The networkless agent has only this socket, forwarded to the one actual adapter port.
        with (args.out / f"{args.label}.bridge.log").open("w") as log:
            bridge = subprocess.Popen([*scope, f"--unit={args.slice.removesuffix('.slice')}-bridge", "socat",
                                       f"UNIX-LISTEN:{path},fork,mode=0600", f"TCP:127.0.0.1:{args.port}"],
                                      stdout=log, stderr=log)
            expires = time.monotonic() + 5
            while not (path.exists() and stat.S_ISSOCK(path.stat().st_mode)):
                require(bridge.poll() is None and time.monotonic() < expires, "coding socket did not start")
                time.sleep(.05)
            env.update(PATH=f"{Path(__file__).resolve().parent / 'docker-shim'}:{env['PATH']}",
                       HY4_CODING_SLICE=args.slice, HY4_CODING_PORT=str(args.port), HY4_CODING_SOCKET=str(path))
            args.coding_harness_started = True
            return subprocess.run([*scope, *command], env=env, **options)

    run.coding(args, run_harness=harness)


def storage(args):
    with Server(args, args.label, args.ctx) as server:
        server.ready()
        body = {"messages": [{"role": "user", "content": "Reply with exactly: ready"}],
                "reasoning_effort": "none", "temperature": 0, "max_tokens": 32, "cache_prompt": False}
        answer = server.record["answer"] = server.chat(body)
        server.finish()
        require(answer["message"]["content"].strip() == "ready", "adapter did not answer after startup")


def main():
    run.Server = http.Server = Server
    parser = argparse.ArgumentParser(description=__doc__)
    if sys.argv[1:2] == ["collect"]:
        parser.add_argument("out", type=Path)
        parser.add_argument("dest", type=Path)
        collect(parser.parse_args(sys.argv[2:]))
        return 0
    parser.add_argument("mode", choices=("fit", "retrieval", "interface", "tool", "scored", "coding", "cold", "warm", "generate", "long"))
    add_common(parser)
    parser.add_argument("--rocr", type=Path, required=True)
    parser.add_argument("--scratch", type=lambda p: Path(p).resolve(), help="bounded build/evidence root (default: parent of --out)")
    parser.add_argument("--deadline", type=int, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--ctx", type=int, required=True)
    parser.add_argument("--expert-vram", type=int, choices=(9,), default=9)
    parser.add_argument("--freeze", type=Path)
    parser.add_argument("--fit-engine", type=Path, default=Path(__file__).with_name("fit-child.py"))
    parser.add_argument("--no-reuse", action="store_true", help="disable native session reuse for timing/functional checks")
    parser.add_argument("--greedy", action="store_true", help="fit: use the unscored greedy comparison settings")
    parser.add_argument("--test", choices=RETRIEVAL)
    parser.add_argument("--only", nargs="+", choices=run.SCORED)
    timing = parser.add_mutually_exclusive_group()
    timing.add_argument("--graded-only", action="store_true", help="long: only the uncached timing arm, never scored")
    timing.add_argument("--replay", action="store_true", help="long: first fresh probe, then all probes with prompt reuse enabled")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--seeds", nargs="+", type=int, default=[7, 8, 9])
    parser.add_argument("--task")
    parser.add_argument("--expected-seconds", type=int, help="documented mission admission estimate for a larger task, not its workload limit")
    parser.add_argument("--image")
    args = parser.parse_args()
    args.scratch = args.scratch or args.out.parent
    if not re.fullmatch(r"[a-z0-9-]+", args.label) or not args.out.is_relative_to(args.scratch):
        parser.error("use a simple attempt label and an evidence directory inside the bounded scratch root")
    if args.mode == "scored" and (not args.only or any(test not in ("tool", "recovery") for test in args.only)):
        parser.error("use retrieval with a frozen prompt for retrieval tests")
    if args.mode in ("fit", "retrieval", "long") and not args.freeze:
        parser.error("fit, retrieval and long timing require --freeze")
    if args.mode == "retrieval" and (args.test is None or args.seed is None):
        parser.error("retrieval requires --test and --seed")
    if args.mode == "coding" and (not args.task or not args.image or args.seed is None):
        parser.error("coding requires --task, --image and --seed")
    workload = run.fixtures.load_manifest()["workload"]
    if args.expected_seconds is not None and (args.mode != "coding" or args.task not in workload["hard_tasks"] or
                                              not 0 < args.expected_seconds <= workload["hard_seconds"]):
        parser.error("an estimate is only for a larger task and cannot exceed its frozen time limit")
    actions = {"fit": fit, "retrieval": retrieval, "interface": http.interface, "tool": run.tool,
               "scored": run.scored, "coding": coding, "cold": storage, "warm": storage, "generate": run.generate,
               "long": long_timing}
    actions[args.mode](args)
    return bool(run.Attempt.unsuccessful)


if __name__ == "__main__":
    sys.exit(main())
